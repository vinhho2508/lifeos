"""LLM briefing and Slack rendering.

The model only returns headlines, one-line explanations and the ids of the input items
it used; every link in the message is looked up from those ids, so the model can never
invent a URL.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from src.providers.factory import get_chat_provider
from src.services.news.sources import NewsItem

FALLBACK_HEADLINES = 8
MAX_STORIES = 5
SNIPPET_CHARS = 220


class Story(BaseModel):
    headline: str = Field(description="The story in at most 90 characters, in English")
    why_it_matters: str = Field(description="One sentence on why it matters")
    item_ids: list[str] = Field(description="Ids of the input items this story is based on")


class TopicBriefing(BaseModel):
    topic: str = Field(description="The topic name, exactly as given")
    trend: str = Field(description="One line: the trend of the day for this topic")
    stories: list[Story] = Field(description="The 3 to 5 most significant stories")


class Briefing(BaseModel):
    topics: list[TopicBriefing]


@dataclass
class TopicItems:
    """One topic's deduplicated items after fetching its sources."""

    name: str
    items: list[NewsItem] = field(default_factory=list)
    failed_sources: list[str] = field(default_factory=list)


def _item_line(item: NewsItem) -> str:
    meta = [item.publisher or "unknown source"]
    if item.score is not None:
        meta.append(f"HN {item.score} pts")
    if item.published_at:
        meta.append(item.published_at)
    line = f"[{item.id}] {item.title} ({', '.join(meta)})"
    if item.snippet:
        snippet = " ".join(item.snippet.split())[:SNIPPET_CHARS]
        line += f"\n    {snippet}"
    return line


def build_prompt(topics: Sequence[TopicItems], today: str) -> str:
    sections = []
    for topic in topics:
        if topic.items:
            lines = "\n".join(_item_line(item) for item in topic.items)
            sections.append(f"## {topic.name}\n{lines}")
    return (
        f"You are writing a short morning news briefing for {today}.\n"
        "For each topic below, pick the 3 to 5 most significant stories from its items.\n"
        "- Several items covering the same event are ONE story: list all their ids.\n"
        "- Rank by real-world significance. 'HN n pts' is how much engineers care.\n"
        "- headline: at most 90 characters. why_it_matters: one plain sentence.\n"
        "- trend: one line on the theme that connects the day's stories.\n"
        "- Write everything in English, including stories from Vietnamese sources.\n"
        "- Only use ids that appear in the items; never invent facts beyond them.\n"
        "- topic must equal the section name exactly.\n\n" + "\n\n".join(sections)
    )


async def summarize(
    topics: Sequence[TopicItems], today: str, provider_name: str, model: str
) -> Briefing:
    """Ask the chat model for a Briefing; raises when unavailable or invalid."""
    provider = get_chat_provider(provider_name, model)
    if not provider.api_key:
        raise RuntimeError(f"no API key for chat provider '{provider_name}'")
    llm = provider.get_langchain_llm(streaming=False).with_structured_output(Briefing)
    result = await llm.ainvoke(build_prompt(topics, today))
    if not isinstance(result, Briefing):
        result = Briefing.model_validate(result)
    return result


def _escape(text: str) -> str:
    """Escape text for Slack mrkdwn (and keep it out of link syntax)."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "¦")


def _link(url: str, label: str) -> str:
    return f"<{url.replace('>', '%3E').replace('|', '%7C')}|{_escape(label)}>"


def _source_label(item: NewsItem) -> str:
    if item.score is not None:
        return f"HN {item.score} pts"
    return item.publisher or "source"


def _headline_lines(topic: TopicItems) -> list[str]:
    return [
        f"• {_link(item.url, item.title)}"
        + (f" — {_escape(_source_label(item))}" if item.publisher or item.score else "")
        for item in topic.items[:FALLBACK_HEADLINES]
    ]


def _empty_line(topic: TopicItems) -> str:
    return "_No news could be fetched for this topic._"


def render_briefing(briefing: Briefing, topics: Sequence[TopicItems], title: str) -> str:
    """Render the model's briefing; topics it got wrong fall back to raw headlines."""
    by_name = {t.topic.strip().lower(): t for t in briefing.topics}
    lines = [f"*{_escape(title)}*"]
    for index, topic in enumerate(topics):
        lines += ["", f"*{_escape(topic.name)}*"]
        if not topic.items:
            lines.append(_empty_line(topic))
            continue
        tb = by_name.get(topic.name.lower())
        if tb is None and index < len(briefing.topics):
            tb = briefing.topics[index]
        items = {item.id: item for item in topic.items}
        stories = []
        for story in (tb.stories if tb else [])[:MAX_STORIES]:
            sources = list(dict.fromkeys(i for i in story.item_ids if i in items))
            if not sources:
                continue
            links = ", ".join(_link(items[i].url, _source_label(items[i])) for i in sources[:3])
            stories.append(
                f"• *{_escape(story.headline.strip())}* — "
                f"{_escape(story.why_it_matters.strip())} ({links})"
            )
        if not stories:
            lines += _headline_lines(topic)
            continue
        if tb and tb.trend.strip():
            lines.append(f"_Trend: {_escape(tb.trend.strip())}_")
        lines += stories
    return "\n".join(lines)


def render_headlines(topics: Sequence[TopicItems], title: str) -> str:
    """Plain top headlines per topic, used when the LLM step is off or fails."""
    lines = [f"*{_escape(title)}*"]
    for topic in topics:
        lines += ["", f"*{_escape(topic.name)}*"]
        lines += _headline_lines(topic) if topic.items else [_empty_line(topic)]
    return "\n".join(lines)
