from dataclasses import dataclass, field
from datetime import date

import httpx

from src.services.news import digest as digest_module
from src.services.news.briefing import Briefing, Story, TopicBriefing, TopicItems, render_briefing
from src.services.news.digest import NewsTopic, build_news_digest, merge_items, normalize_url
from src.services.news.sources import HackerNewsFrontPage, NewsItem

TODAY = date(2026, 11, 28)


@dataclass
class FakeSource:
    name: str
    items: list[NewsItem] = field(default_factory=list)
    error: Exception | None = None

    async def fetch(self) -> list[NewsItem]:
        if self.error:
            raise self.error
        return self.items


def _item(n: int, host: str = "news.example", **kw) -> NewsItem:
    return NewsItem(title=f"Story {n}", url=f"https://{host}/{n}", publisher="Example", **kw)


async def _build(topics, **kw):
    kw.setdefault("use_llm", False)
    return await build_news_digest(
        provider_name="openai", model="m", today=TODAY, topics=topics, **kw
    )


def test_normalize_url_ignores_tracking_params_fragment_host_case_and_slash():
    a = normalize_url("https://WWW.Example.com/a/?utm_source=x&id=1#top")
    assert a == normalize_url("http://example.com/a?id=1")


def test_merge_items_round_robins_sources_dedupes_and_caps():
    press = [_item(i) for i in range(1, 5)]
    hn = [_item(1), _item(10, host="hn.example"), _item(11, host="hn.example")]

    merged = merge_items([press, hn], limit=4)

    # Story 1 appears in both sources once; HN gets a slot before press fills the cap.
    assert [i.url for i in merged] == [
        "https://news.example/1",
        "https://news.example/2",
        "https://hn.example/10",
        "https://news.example/3",
    ]


async def test_hacker_news_source_parses_and_sorts_by_points():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["tags"] == "front_page"
        return httpx.Response(
            200,
            json={
                "hits": [
                    {"objectID": "1", "title": "Low", "url": "https://a.example", "points": 10},
                    {"objectID": "2", "title": "Ask HN: no url", "url": None, "points": 300},
                    {"objectID": "3", "title": "", "points": 999},
                ]
            },
        )

    items = await HackerNewsFrontPage(transport=httpx.MockTransport(handler)).fetch()

    assert [(i.title, i.score) for i in items] == [("Ask HN: no url", 300), ("Low", 10)]
    assert items[0].url == "https://news.ycombinator.com/item?id=2"


async def test_one_failing_source_does_not_sink_the_topic():
    topic = NewsTopic(
        "Tech",
        key="t",
        sources=[FakeSource("bad", error=RuntimeError("down")), FakeSource("good", [_item(1)])],
    )

    result = await _build([topic])

    assert result.ok and result.used_fallback
    assert "<https://news.example/1|Story 1>" in result.text
    assert result.source_stats["good"] == 1
    assert result.source_stats["bad"].startswith("error: RuntimeError")


async def test_all_sources_failing_reports_failure():
    topic = NewsTopic("Tech", key="t", sources=[FakeSource("bad", error=RuntimeError("down"))])

    result = await _build([topic])

    assert not result.ok
    assert "Couldn't fetch any news" in result.text


async def test_llm_briefing_is_rendered_with_links_from_source_items(monkeypatch):
    seen = {}

    async def fake_summarize(topics, today, provider_name, model):
        seen["ids"] = [i.id for i in topics[0].items]
        return Briefing(
            topics=[
                TopicBriefing(
                    topic="Tech",
                    trend="Models everywhere",
                    stories=[
                        Story(
                            headline="Big launch",
                            why_it_matters="It matters",
                            item_ids=["t1", "t2"],
                        ),
                        Story(headline="Invented", why_it_matters="Made up", item_ids=["t99"]),
                    ],
                )
            ]
        )

    monkeypatch.setattr(digest_module, "summarize", fake_summarize)
    hn = _item(2, host="hn.example", score=412)
    topic = NewsTopic(
        "Tech", key="t", sources=[FakeSource("a", [_item(1)]), FakeSource("hn", [hn])]
    )

    result = await _build([topic], use_llm=True)

    assert seen["ids"] == ["t1", "t2"]
    assert not result.used_fallback
    assert "_Trend: Models everywhere_" in result.text
    assert (
        "• *Big launch* — It matters "
        "(<https://news.example/1|Example>, <https://hn.example/2|HN 412 pts>)"
    ) in result.text
    # A story whose ids don't exist is dropped rather than shown without sources.
    assert "Invented" not in result.text


async def test_llm_failure_falls_back_to_headlines(monkeypatch):
    async def broken(*args, **kwargs):
        raise ValueError("bad structured output")

    monkeypatch.setattr(digest_module, "summarize", broken)
    topic = NewsTopic("Tech", key="t", sources=[FakeSource("a", [_item(1)])])

    result = await _build([topic], use_llm=True)

    assert result.ok and result.used_fallback
    assert "<https://news.example/1|Story 1>" in result.text


def test_topic_with_no_valid_stories_falls_back_to_its_headlines():
    item = _item(1)
    item.id = "t1"
    topics = [TopicItems(name="Tech", items=[item])]
    briefing = Briefing(topics=[TopicBriefing(topic="Tech", trend="x", stories=[])])

    text = render_briefing(briefing, topics, "Title")

    assert "<https://news.example/1|Story 1>" in text


def test_rendering_escapes_slack_control_characters():
    item = NewsItem(title="A <b> & | c", url="https://x.example/a|b", publisher="P", id="t1")
    briefing = Briefing(
        topics=[
            TopicBriefing(
                topic="Tech",
                trend="t",
                stories=[Story(headline="<!channel>", why_it_matters="a & b", item_ids=["t1"])],
            )
        ]
    )

    text = render_briefing(briefing, [TopicItems(name="Tech", items=[item])], "Title")

    assert "<!channel>" not in text
    assert "*&lt;!channel&gt;* — a &amp; b (<https://x.example/a%7Cb|P>)" in text


def test_slack_output_converts_to_markdown_for_chat():
    from src.services.slack_markdown import slack_to_markdown

    text = "*Tech &amp; AI*\n• *Big [beta] launch* — why (<https://x.example/a|Reuters>)"

    assert slack_to_markdown(text) == (
        "**Tech & AI**\n• **Big [beta] launch** — why ([Reuters](https://x.example/a))"
    )
