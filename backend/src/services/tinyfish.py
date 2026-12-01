"""TinyFish Search and Fetch REST client (https://docs.tinyfish.ai).

Generic on purpose: news sources use `search`, and knowledge-base URL ingest can use
`fetch` to get clean markdown. Both endpoints need an `X-API-Key`; with no key the
client is disabled and every call raises TinyFishDisabled.
"""

import json
from dataclasses import dataclass
from typing import Literal

import httpx

from src.core.database import settings

SEARCH_URL = "https://api.search.tinyfish.ai"
FETCH_URL = "https://api.fetch.tinyfish.ai"
TIMEOUT = 30.0
# Fetch renders pages in a browser; JavaScript-heavy pages can take a while.
FETCH_TIMEOUT = 120.0
MAX_FETCH_URLS = 10

DomainType = Literal["web", "news", "research_paper"]
FetchFormat = Literal["markdown", "html", "json"]


class TinyFishError(Exception):
    """A TinyFish request failed; the message is safe to log and show."""


class TinyFishDisabled(TinyFishError):
    """No TINYFISH_API_KEY is configured."""


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str | None = None
    site_name: str | None = None
    # News results (domain_type="news") also carry publisher and date.
    publisher: str | None = None
    date: str | None = None
    position: int | None = None


@dataclass
class FetchResult:
    url: str
    final_url: str | None = None
    title: str | None = None
    text: str | None = None
    language: str | None = None
    published_date: str | None = None
    # Set when this URL failed; other URLs in the same request may still succeed.
    error: str | None = None


def _error_message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error") or {}
        message = error.get("message") if isinstance(error, dict) else str(error)
    except (ValueError, AttributeError):
        message = None
    return f"TinyFish returned HTTP {response.status_code}" + (f": {message}" if message else "")


class TinyFishClient:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.api_key = settings.TINYFISH_API_KEY if api_key is None else api_key
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    async def _request(self, method: str, url: str, *, timeout: float, **kwargs) -> dict:
        if not self.enabled:
            raise TinyFishDisabled("TinyFish is not configured (TINYFISH_API_KEY is empty).")
        headers = {"X-API-Key": self.api_key}
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=timeout) as client:
                response = await client.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as e:
            raise TinyFishError(f"TinyFish request failed: {type(e).__name__}") from None
        if response.status_code >= 400:
            raise TinyFishError(_error_message(response))
        try:
            data = response.json()
        except ValueError:
            raise TinyFishError("TinyFish returned a non-JSON response.") from None
        if not isinstance(data, dict):
            raise TinyFishError("TinyFish returned an unexpected response.")
        return data

    async def search(
        self,
        query: str,
        *,
        domain_type: DomainType = "web",
        recency_minutes: int | None = None,
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
        location: str | None = None,
        language: str | None = None,
        purpose: str | None = None,
        page: int = 0,
    ) -> list[SearchResult]:
        params: dict[str, str | int] = {"query": query, "domain_type": domain_type}
        optional = {
            "recency_minutes": recency_minutes,
            "include_domains": ",".join(include_domains) if include_domains else None,
            "exclude_domains": ",".join(exclude_domains) if exclude_domains else None,
            "location": location,
            "language": language,
            "purpose": purpose,
            "page": page or None,
        }
        params.update({k: v for k, v in optional.items() if v is not None})

        data = await self._request("GET", SEARCH_URL, params=params, timeout=TIMEOUT)
        results = []
        for raw in data.get("results") or []:
            if not isinstance(raw, dict) or not raw.get("url") or not raw.get("title"):
                continue
            results.append(
                SearchResult(
                    title=str(raw["title"]),
                    url=str(raw["url"]),
                    snippet=raw.get("snippet"),
                    site_name=raw.get("site_name"),
                    publisher=raw.get("publisher"),
                    date=raw.get("date"),
                    position=raw.get("position"),
                )
            )
        return results

    async def fetch(
        self,
        urls: list[str],
        *,
        format: FetchFormat = "markdown",
        purpose: str | None = None,
        ttl: int | None = None,
    ) -> list[FetchResult]:
        """Fetch up to 10 URLs; failed URLs come back with `error` set instead of raising."""
        if not urls:
            return []
        if len(urls) > MAX_FETCH_URLS:
            raise TinyFishError(f"TinyFish fetches at most {MAX_FETCH_URLS} URLs per request.")
        body: dict = {"urls": urls, "format": format}
        if purpose:
            body["purpose"] = purpose
        if ttl is not None:
            body["ttl"] = ttl

        data = await self._request("POST", FETCH_URL, json=body, timeout=FETCH_TIMEOUT)
        results = []
        for raw in data.get("results") or []:
            if not isinstance(raw, dict) or not raw.get("url"):
                continue
            text = raw.get("text")
            results.append(
                FetchResult(
                    url=str(raw["url"]),
                    final_url=raw.get("final_url"),
                    title=raw.get("title"),
                    text=text if isinstance(text, str) or text is None else json.dumps(text),
                    language=raw.get("language"),
                    published_date=raw.get("published_date"),
                )
            )
        for raw in data.get("errors") or []:
            if isinstance(raw, dict) and raw.get("url"):
                results.append(FetchResult(url=str(raw["url"]), error=str(raw.get("error"))))
        return results


def get_tinyfish() -> TinyFishClient:
    """The client configured from settings; tests monkeypatch this."""
    return TinyFishClient()
