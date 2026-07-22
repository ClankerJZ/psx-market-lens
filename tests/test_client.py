import httpx
import pytest

from psx_scraper.client import PSXClient


def test_client_calls_documented_poc_routes():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.content.decode()))
        if request.url.path == "/symbols":
            return httpx.Response(200, json=[{"symbol": "ABC"}])
        return httpx.Response(200, text="<table></table>")

    client = PSXClient(transport=httpx.MockTransport(handler))
    assert client.symbols() == [{"symbol": "ABC"}]
    assert client.market_watch() == "<table></table>"
    assert client.historical("2026-07-21") == "<table></table>"
    assert seen == [
        ("GET", "/symbols", ""),
        ("GET", "/market-watch", ""),
        ("POST", "/historical", "date=2026-07-21"),
    ]


def test_client_does_not_follow_cross_origin_redirects():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.host == "dps.psx.com.pk":
            return httpx.Response(307, headers={"Location": "https://example.invalid/capture"})
        return httpx.Response(200, text="escaped origin boundary")

    client = PSXClient(transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):
        client.market_watch()

    assert seen == ["https://dps.psx.com.pk/market-watch"]
