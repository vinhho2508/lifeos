"""Daily news digest: fetch topic sources, dedupe, summarize, render for Slack."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.core.logging import logger
from src.services.news.briefing import TopicItems, render_briefing, render_headlines, summarize
from src.services.news.sources import (
    HackerNewsFrontPage,
    NewsItem,
    NewsSource,
    TinyFishSearchSource,
)

MAX_ITEMS_PER_TOPIC = 25


@dataclass
class NewsTopic:
    name: str
    # Prefix for the item ids the model sees (t1, t2, ... / f1, f2, ...).
    key: str
    sources: list[NewsSource] = field(default_factory=list)
    max_items: int = MAX_ITEMS_PER_TOPIC


NEWS_TOPICS: list[NewsTopic] = [
    NewsTopic(
        "Tech & AI",
        key="t",
        sources=[
            TinyFishSearchSource("AI model release OR launch"),
            TinyFishSearchSource("technology industry news"),
            TinyFishSearchSource("startup funding round"),
            HackerNewsFrontPage(limit=15),
        ],
    ),
    NewsTopic(
        "Markets & Finance",
        key="f",
        sources=[
            TinyFishSearchSource("stock market today"),
            TinyFishSearchSource("Federal Reserve interest rates inflation"),
            TinyFishSearchSource("bitcoin crypto market"),
            TinyFishSearchSource("VN-Index chứng khoán", location="VN", language="vi"),
        ],
    ),
]


@dataclass
class NewsDigest:
    text: str
    ok: bool
    used_fallback: bool
    # Item count per source name, or the error for sources that failed.
    source_stats: dict[str, int | str] = field(default_factory=dict)


def normalize_url(url: str) -> str:
    """Key for dedup: lowercase host, no fragment, tracking params or trailing slash."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    host = parts.netloc.lower().removeprefix("www.")
    return urlunsplit(("https", host, parts.path.rstrip("/"), urlencode(query), ""))


def merge_items(batches: Sequence[list[NewsItem]], limit: int) -> list[NewsItem]:
    """Round-robin across sources so no single source fills the cap, deduped by URL."""
    seen: set[str] = set()
    merged: list[NewsItem] = []
    longest = max((len(b) for b in batches), default=0)
    for i in range(longest):
        for batch in batches:
            if i >= len(batch):
                continue
            key = normalize_url(batch[i].url)
            if key in seen:
                continue
            seen.add(key)
            merged.append(batch[i])
            if len(merged) >= limit:
                return merged
    return merged


async def gather_topics(
    topics: Sequence[NewsTopic], stats: dict[str, int | str] | None = None
) -> list[TopicItems]:
    stats = {} if stats is None else stats
    sources = [s for topic in topics for s in topic.sources]
    results = await asyncio.gather(*(s.fetch() for s in sources), return_exceptions=True)
    by_source = dict(zip((id(s) for s in sources), results, strict=True))

    gathered = []
    for topic in topics:
        batches, failed = [], []
        for source in topic.sources:
            result = by_source[id(source)]
            if isinstance(result, BaseException):
                logger.warning(f"News source {source.name} failed: {type(result).__name__}")
                stats[source.name] = f"error: {type(result).__name__}: {result}"[:200]
                failed.append(source.name)
            else:
                stats[source.name] = len(result)
                batches.append(result)
        items = merge_items(batches, topic.max_items)
        for n, item in enumerate(items, 1):
            item.id = f"{topic.key}{n}"
        gathered.append(TopicItems(name=topic.name, items=items, failed_sources=failed))
    return gathered


async def build_news_digest(
    *,
    provider_name: str,
    model: str,
    today: date,
    topics: Sequence[NewsTopic] = NEWS_TOPICS,
    use_llm: bool = True,
) -> NewsDigest:
    stats: dict[str, int | str] = {}
    gathered = await gather_topics(topics, stats)
    title = f"🗞️ Daily briefing — {today.strftime('%a %d %b %Y')}"

    if not any(t.items for t in gathered):
        return NewsDigest(
            "⚠️ Couldn't fetch any news right now.", ok=False, used_fallback=True, source_stats=stats
        )

    if use_llm:
        try:
            briefing = await summarize(gathered, today.isoformat(), provider_name, model)
            return NewsDigest(
                render_briefing(briefing, gathered, title),
                ok=True,
                used_fallback=False,
                source_stats=stats,
            )
        except Exception as e:
            logger.warning(f"News briefing LLM step failed ({type(e).__name__}); using headlines")
    return NewsDigest(
        render_headlines(gathered, title), ok=True, used_fallback=True, source_stats=stats
    )
