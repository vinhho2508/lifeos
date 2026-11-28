"""News sources: each returns NewsItems; a failing source never sinks the digest."""

from dataclasses import dataclass, field
from typing import Protocol

import httpx

from src.services.tinyfish import TinyFishClient, get_tinyfish

HN_FRONT_PAGE_URL = "https://hn.algolia.com/api/v1/search"
HN_ITEM_URL = "https://news.ycombinator.com/item?id={id}"


@dataclass
class NewsItem:
    title: str
    url: str
    publisher: str | None = None
    published_at: str | None = None
    snippet: str | None = None
    # Community interest signal (Hacker News points); None for press results.
    score: int | None = None
    source: str = ""
    # Short prompt id (e.g. "t3"), assigned per topic after dedup.
    id: str = ""


class NewsSource(Protocol):
    @property
    def name(self) -> str: ...

    async def fetch(self) -> list[NewsItem]: ...


@dataclass
class TinyFishSearchSource:
    """TinyFish news search for one query over the last `recency_minutes`."""

    query: str
    location: str | None = None
    language: str | None = "en"
    recency_minutes: int = 1440
    limit: int = 10
    client: TinyFishClient | None = field(default=None, repr=False, compare=False)

    @property
    def name(self) -> str:
        return f"tinyfish:{self.query}"

    async def fetch(self) -> list[NewsItem]:
        client = self.client or get_tinyfish()
        results = await client.search(
            self.query,
            domain_type="news",
            recency_minutes=self.recency_minutes,
            location=self.location,
            language=self.language,
            purpose="Daily news briefing: the most significant stories of the last day",
        )
        return [
            NewsItem(
                title=r.title.strip(),
                url=r.url,
                publisher=r.publisher or r.site_name,
                published_at=r.date,
                snippet=r.snippet,
                source=self.name,
            )
            for r in results[: self.limit]
        ]


@dataclass
class HackerNewsFrontPage:
    """The current Hacker News front page, highest points first (Algolia API, no key)."""

    limit: int = 15
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False, compare=False)

    @property
    def name(self) -> str:
        return "hackernews"

    async def fetch(self) -> list[NewsItem]:
        async with httpx.AsyncClient(transport=self.transport, timeout=20.0) as client:
            response = await client.get(
                HN_FRONT_PAGE_URL, params={"tags": "front_page", "hitsPerPage": 50}
            )
            response.raise_for_status()
            hits = response.json().get("hits") or []

        items = []
        for hit in hits:
            title = (hit.get("title") or "").strip()
            if not title or not hit.get("objectID"):
                continue
            items.append(
                NewsItem(
                    title=title,
                    url=hit.get("url") or HN_ITEM_URL.format(id=hit["objectID"]),
                    publisher="Hacker News",
                    published_at=hit.get("created_at"),
                    score=int(hit.get("points") or 0),
                    source=self.name,
                )
            )
        items.sort(key=lambda item: item.score or 0, reverse=True)
        return items[: self.limit]
