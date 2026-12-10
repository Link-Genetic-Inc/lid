"""Unit tests for the LinkID Python client SDK."""

from unittest import TestCase
from unittest.mock import patch

import httpx
from linkid.client import LinkIdClient, MetadataResolution, RedirectResolution
from linkid.errors import ErrorCode, LinkIdError, NotFoundError, ValidationError

RESOLVER = "https://resolver.linkgenetic.com"
VALID_ID = "linkid:7e96f229-21c3-4a3d-a6cf-ef7d8dd70f24"
VALID_RAW_ID = "7e96f229-21c3-4a3d-a6cf-ef7d8dd70f24"
INVALID_ID = "not-a-linkid"


class TestLinkIdClient(TestCase):
    def setUp(self):
        self.client = LinkIdClient(resolver=RESOLVER)

    def tearDown(self):
        self.client.close()

    def test_constructor_sets_resolver(self):
        assert self.client.resolver == RESOLVER

    def test_resolve_raises_on_invalid_id(self):
        with self.assertRaises(ValidationError):
            self.client.resolve(INVALID_ID)

    def test_resolve_returns_redirect_on_3xx(self):
        mock_response = httpx.Response(
            status_code=302,
            headers={
                "location": "https://example.com/resource",
                "x-linkid-resolver": RESOLVER,
            },
            request=httpx.Request("GET", f"{RESOLVER}/resolve/{VALID_RAW_ID}"),
        )

        with patch.object(self.client._http, "request", return_value=mock_response):
            result = self.client.resolve(VALID_ID)
            assert isinstance(result, RedirectResolution)
            assert result.target_uri == "https://example.com/resource"
            assert result.link_id == VALID_RAW_ID

    def test_resolve_returns_metadata_on_200(self):
        mock_response = httpx.Response(
            status_code=200,
            json={
                "linkId": VALID_RAW_ID,
                "targetUri": "https://example.com",
                "contentType": "text/html",
            },
            headers={"x-linkid-resolver": RESOLVER},
            request=httpx.Request("GET", f"{RESOLVER}/resolve/{VALID_RAW_ID}"),
        )

        with patch.object(self.client._http, "request", return_value=mock_response):
            result = self.client.resolve(VALID_ID, metadata=True)
            assert isinstance(result, MetadataResolution)
            assert result.data["targetUri"] == "https://example.com"

    def test_resolve_raises_not_found_on_404(self):
        mock_response = httpx.Response(
            status_code=404,
            json={"error": "not found"},
            request=httpx.Request("GET", f"{RESOLVER}/resolve/{VALID_RAW_ID}"),
        )

        with patch.object(self.client._http, "request", return_value=mock_response):
            with self.assertRaises(NotFoundError) as exc_info:
                self.client.resolve(VALID_ID)
            assert exc_info.exception.code == ErrorCode.NOT_FOUND

    def test_register_is_explicitly_unsupported(self):
        with self.assertRaisesRegex(ValidationError, "not supported"):
            self.client.register("https://example.com/doc.pdf")

    def test_resolve_caches_historical_timestamps_separately(self):
        client = LinkIdClient(resolver=RESOLVER, caching=True)
        try:
            def fake_request(method, url, **kwargs):
                at = (kwargs.get("params") or {}).get("at", "")
                target = (
                    "https://records.example/2020"
                    if at == "2020-01-01"
                    else "https://records.example/2024"
                )
                return httpx.Response(
                    status_code=200,
                    json={"id": VALID_RAW_ID, "status": "active", "target_url": target},
                    headers={"x-linkid-resolver": RESOLVER},
                    request=httpx.Request(method, url),
                )

            with patch.object(client._http, "request", side_effect=fake_request) as mock_req:
                r1 = client.resolve(VALID_ID, timestamp="2020-01-01")
                r2 = client.resolve(VALID_ID, timestamp="2024-06-01")
                r1_cached = client.resolve(VALID_ID, timestamp="2020-01-01")

                assert isinstance(r1, MetadataResolution)
                assert isinstance(r2, MetadataResolution)
                assert isinstance(r1_cached, MetadataResolution)
                assert r1.data["target_url"] == "https://records.example/2020"
                assert r2.data["target_url"] == "https://records.example/2024"
                assert r1_cached.data["target_url"] == "https://records.example/2020"
                assert mock_req.call_count == 2
        finally:
            client.close()

    def test_register_validates_target_uri(self):
        client = LinkIdClient(resolver=RESOLVER, api_key="test-key")
        with self.assertRaisesRegex(ValidationError, "not supported"):
            client.register("not-a-url")
        client.close()


class TestLinkIdError(TestCase):
    def test_has_error_code(self):
        err = LinkIdError("not found", ErrorCode.NOT_FOUND)
        assert err.code == ErrorCode.NOT_FOUND

    def test_is_exception(self):
        err = LinkIdError("test", ErrorCode.NETWORK_ERROR)
        assert isinstance(err, Exception)

    def test_not_found_stores_link_id(self):
        err = NotFoundError("abc123" * 6)
        assert err.link_id == "abc123" * 6
        assert err.code == ErrorCode.NOT_FOUND
