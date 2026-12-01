import json

import httpx
import pytest

from src.services.tinyfish import TinyFishClient, TinyFishDisabled, TinyFishError


def _client(handler) -> TinyFishClient:
    return TinyFishClient("test-key", transport=httpx.MockTransport(handler))


async def test_search_sends_key_and_params_and_parses_news_results():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = request.headers
        seen["params"] = dict(request.url.params)
        return httpx.Response(
            200,
            json={
                "query": "ai",
                "results": [
                    {
                        "position": 1,
                        "title": "Model launched",
                        "url": "https://news.example/a",
                        "snippet": "A new model",
                        "site_name": "news.example",
                        "publisher": "Example News",
                        "date": "2026-11-27",
                    },
                    {"position": 2, "title": "no url"},
                ],
                "total_results": 2,
                "page": 0,
            },
        )

    results = await _client(handler).search(
        "ai", domain_type="news", recency_minutes=1440, location="VN", language="vi"
    )

    assert seen["headers"]["x-api-key"] == "test-key"
    assert seen["params"] == {
        "query": "ai",
        "domain_type": "news",
        "recency_minutes": "1440",
        "location": "VN",
        "language": "vi",
    }
    [result] = results
    assert result.title == "Model launched" and result.publisher == "Example News"
    assert result.date == "2026-11-27"


async def test_missing_key_disables_the_client():
    client = TinyFishClient("")
    assert not client.enabled
    with pytest.raises(TinyFishDisabled):
        await client.search("anything")


async def test_http_errors_raise_with_the_api_message():
    def handler(request):
        return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED", "message": "bad key"}})

    with pytest.raises(TinyFishError, match="HTTP 401: bad key"):
        await _client(handler).search("x")


async def test_network_errors_raise_tinyfish_error():
    def handler(request):
        raise httpx.ConnectError("boom")

    with pytest.raises(TinyFishError, match="ConnectError"):
        await _client(handler).search("x")


async def test_fetch_posts_urls_and_returns_per_url_errors():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://a.example", "title": "A", "text": "# A", "format": "markdown"}
                ],
                "errors": [{"url": "https://b.example", "error": "timeout"}],
            },
        )

    ok, failed = await _client(handler).fetch(["https://a.example", "https://b.example"])

    assert seen["method"] == "POST"
    assert seen["body"] == {
        "urls": ["https://a.example", "https://b.example"],
        "format": "markdown",
    }
    assert ok.text == "# A" and ok.error is None
    assert failed.url == "https://b.example" and failed.error == "timeout"


async def test_fetch_rejects_more_than_ten_urls():
    with pytest.raises(TinyFishError, match="at most 10"):
        await _client(lambda r: httpx.Response(200, json={})).fetch(
            [f"https://x{i}.example" for i in range(11)]
        )
