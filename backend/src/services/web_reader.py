"""Read one web page as text for the agent's fetch_url tool.

TinyFish Fetch is used when it is configured: it renders JavaScript and returns clean
markdown. Otherwise, or when TinyFish fails, the page is fetched directly with the
knowledge-base fetcher, which refuses private and local addresses (also after redirects),
and its main content is extracted with the same parsers URL ingest uses.
"""

import asyncio
import logging
from dataclasses import dataclass
from urllib.parse import urlsplit

from src.services.rag import parsers
from src.services.rag.fetch import FetchError, check_public, fetch_url, validate_url
from src.services.tinyfish import TinyFishDisabled, TinyFishError, get_tinyfish

logger = logging.getLogger(__name__)


class ReadError(Exception):
    """The page could not be read; the message is safe to show the user and the model."""


@dataclass
class Page:
    url: str
    title: str | None
    text: str
    via: str  # "tinyfish" | "direct"


async def _via_tinyfish(url: str) -> Page | None:
    try:
        results = await get_tinyfish().fetch([url], format="markdown")
    except TinyFishDisabled:
        return None
    except TinyFishError as e:
        logger.warning("TinyFish fetch failed for %s, fetching directly: %s", url, e)
        return None
    for result in results:
        if result.error:
            logger.warning("TinyFish could not fetch %s: %s", url, result.error)
        elif result.text and result.text.strip():
            return Page(result.final_url or url, result.title, result.text, "tinyfish")
    return None


def _extract(data: bytes, content_type: str) -> tuple[str | None, str]:
    if content_type == parsers.MIME_PDF or data.startswith(b"%PDF-"):
        mime = parsers.MIME_PDF
    elif content_type in (parsers.MIME_TEXT, parsers.MIME_MARKDOWN):
        mime = content_type
    elif content_type in ("", parsers.MIME_HTML, "application/xhtml+xml"):
        mime = parsers.MIME_HTML
    else:
        raise ReadError(f"Unsupported content type: {content_type}.")
    try:
        sections = parsers.parse(data, mime)
    except parsers.ParseError as e:
        raise ReadError(str(e)) from None
    title = None
    if mime == parsers.MIME_HTML:
        title = parsers.html_title(data.decode("utf-8", errors="replace"))
    return title, "\n\n".join(s.text for s in sections)


async def _direct(url: str) -> Page:
    try:
        fetched = await fetch_url(url)
    except FetchError as e:
        raise ReadError(str(e)) from None
    title, text = await asyncio.to_thread(_extract, fetched.data, fetched.content_type)
    return Page(fetched.url, title, text, "direct")


async def read_page(url: str) -> Page:
    try:
        url = validate_url(url)
        # TinyFish fetches from its own network, but a private or local host is never a
        # page to read, so the same check applies before the URL is handed over.
        await check_public(urlsplit(url).hostname)
    except FetchError as e:
        raise ReadError(str(e)) from None
    return await _via_tinyfish(url) or await _direct(url)
