"""Reading a web page for the agent: TinyFish first, direct fetch as the fallback, private
addresses refused either way, and the fetch_url tool on top."""

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from src.services import web_reader
from src.services.rag import fetch
from src.services.tinyfish import FetchResult, TinyFishDisabled, TinyFishError
from tests.agent_helpers import call, run_turn, use_script

HTML = (
    b"<!DOCTYPE html><html><head><title>Hacker News</title></head><body><article>"
    b"<h1>Top stories</h1><p>A new compiler makes builds ten times faster, says its "
    b"author, in a long post about caching and incremental parsing.</p>"
    b"<p>Another story about databases and the trade-offs of write-ahead logging.</p>"
    b"</article></body></html>"
)


class FakeTinyFish:
    def __init__(self, results=None, error: Exception | None = None):
        self.results = results or []
        self.error = error
        self.calls: list[list[str]] = []

    async def fetch(self, urls, **_kwargs):
        self.calls.append(urls)
        if self.error:
            raise self.error
        return self.results


@pytest.fixture
def public_dns(monkeypatch):
    async def resolve(_host):
        return ["93.184.216.34"]

    monkeypatch.setattr(fetch, "_resolve", resolve)


@pytest.fixture
def direct(monkeypatch):
    """Serve HTML for any direct fetch and record the URLs asked for."""
    asked: list[str] = []

    async def fake_fetch_url(url):
        asked.append(url)
        return fetch.Fetched(url, HTML, "text/html")

    monkeypatch.setattr(web_reader, "fetch_url", fake_fetch_url)
    return asked


def use_tinyfish(monkeypatch, client):
    monkeypatch.setattr(web_reader, "get_tinyfish", lambda: client)
    return client


async def test_tinyfish_markdown_is_used_when_configured(monkeypatch, public_dns, direct):
    client = use_tinyfish(
        monkeypatch,
        FakeTinyFish(
            [
                FetchResult(
                    url="https://news.ycombinator.com/news",
                    final_url="https://news.ycombinator.com/news",
                    title="Hacker News",
                    text="1. Show HN: a thing",
                )
            ]
        ),
    )

    page = await web_reader.read_page("https://news.ycombinator.com/news")

    assert (page.title, page.text, page.via) == ("Hacker News", "1. Show HN: a thing", "tinyfish")
    assert client.calls == [["https://news.ycombinator.com/news"]]
    assert direct == []


@pytest.mark.parametrize(
    "client",
    [
        FakeTinyFish(error=TinyFishDisabled("no key")),
        FakeTinyFish(error=TinyFishError("HTTP 500")),
        FakeTinyFish([FetchResult(url="https://example.com/", error="blocked")]),
    ],
    ids=["disabled", "failed", "url-error"],
)
async def test_falls_back_to_a_direct_fetch(monkeypatch, public_dns, direct, client):
    use_tinyfish(monkeypatch, client)

    page = await web_reader.read_page("https://example.com/")

    assert page.via == "direct"
    assert page.title  # trafilatura picks the <title> or the main heading
    assert "ten times faster" in page.text
    assert direct == ["https://example.com/"]


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254"])
async def test_private_addresses_are_refused_before_tinyfish(monkeypatch, direct, address):
    async def resolve(_host):
        return [address]

    monkeypatch.setattr(fetch, "_resolve", resolve)
    client = use_tinyfish(monkeypatch, FakeTinyFish([]))

    with pytest.raises(web_reader.ReadError, match="private or local"):
        await web_reader.read_page("http://internal.example/")
    assert client.calls == [] and direct == []


async def test_non_http_urls_are_refused():
    with pytest.raises(web_reader.ReadError, match="http"):
        await web_reader.read_page("file:///etc/passwd")


async def test_fetch_url_tool_gives_the_model_the_page(owner, monkeypatch, public_dns):
    use_tinyfish(
        monkeypatch,
        FakeTinyFish(
            [FetchResult(url="https://example.com/", title="Example", text="hello " * 10_000)]
        ),
    )
    model = use_script(
        monkeypatch,
        call("fetch_url", "c1", url="https://example.com/"),
        AIMessage(content="It says hello."),
    )

    events = await run_turn(owner, "summarise https://example.com/")

    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "ok"
    assert result["summary"] == "Read Example"
    assert result["output"] == {
        "url": "https://example.com/",
        "title": "Example",
        "chars": 60_000,
        "via": "tinyfish",
    }
    message = next(m for m in model.calls[1] if isinstance(m, ToolMessage))
    assert "<page_content>" in message.content
    assert "[truncated: 60000 chars in total]" in message.content


async def test_fetch_url_tool_error_reaches_the_model(owner, monkeypatch):
    use_script(
        monkeypatch,
        call("fetch_url", "c1", url="ftp://example.com/"),
        AIMessage(content="I can't read that."),
    )

    events = await run_turn(owner, "read ftp://example.com/")

    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "error"
    assert "http" in result["summary"]
