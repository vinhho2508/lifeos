"""Code-defined cron jobs.

Each job returns a JobResult; cron_service delivers its text (Slack DM, and the chat
reply when the chat agent triggered the run). Schedules use settings.CRON_TIMEZONE
unless a job passes tz=.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select

from src.core.database import async_session_factory, settings
from src.core.logging import logger
from src.models.all_models import ArtifactTypeEnum, StatusEnum, Task, User
from src.services.cron_service import JobResult, cron_service
from src.services.settings_service import get_user_settings
from src.services.slack_markdown import slack_to_markdown_document

NEWS_ARTIFACT_TITLE = "Daily briefing"

_DUMMY_MESSAGES = [
    "🌟 Hey, you're doing great! Keep it up!",
    "💡 Pro tip: Take a 5-minute walk. Your brain will thank you.",
    "🎲 Random fact: Octopuses have three hearts.",
    "☕ Coffee break? You deserve it.",
    "🚀 Reminder: You're capable of amazing things.",
    "🌈 Did you know? Honey never spoils.",
    "✨ Small steps every day lead to big results.",
    "🐱 Meow. That is all.",
]


async def _get_user() -> User | None:
    async with async_session_factory() as db:
        result = await db.execute(select(User).where(User.email == settings.ALLOWED_USER_EMAIL))
        return result.scalar_one_or_none()


@cron_service.register("0 * * * *", name="hourly_task_reminder")
async def hourly_task_reminder() -> JobResult:
    """Remind me about overdue tasks that haven't been reminded yet."""
    async with async_session_factory() as db:
        now = datetime.now(UTC)
        result = await db.execute(
            select(Task).where(
                Task.due_date <= now,
                Task.reminder_sent.is_(False),
            )
        )
        tasks = result.scalars().all()
        for task in tasks:
            task.reminder_sent = True
        await db.commit()

    if not tasks:
        return JobResult(text=None)
    logger.info(f"Sending {len(tasks)} reminder(s).")
    return JobResult("\n".join(f"⏰ Reminder: *{task.title}* is due!" for task in tasks))


@cron_service.register("0 9 * * *", name="daily_task_digest")
async def daily_task_digest() -> JobResult:
    """Morning summary of my TODO and in-progress tasks."""
    user = await _get_user()
    if not user:
        return JobResult("daily_task_digest: no user found.", ok=False)

    async with async_session_factory() as db:
        result = await db.execute(
            select(Task).where(
                Task.user_id == user.id,
                Task.status.in_([StatusEnum.TODO, StatusEnum.WORKING]),
            )
        )
        tasks = result.scalars().all()

    if not tasks:
        return JobResult("🌅 Good morning! You have no pending tasks. Enjoy your day!")

    lines = ["🌅 Good morning! Here are your pending tasks:"]
    for task in tasks:
        icon = "⬜" if task.status == StatusEnum.TODO else "🔄"
        lines.append(f"{icon} *{task.title}*")
    return JobResult("\n".join(lines))


@cron_service.register("0 7 * * *", name="daily_news_digest")
async def daily_news_digest() -> JobResult:
    """Morning briefing of tech & AI and markets news (TinyFish news search + Hacker News)."""
    from src.services.news.digest import build_news_digest

    user = await _get_user()
    provider_name, model = "openai", "gpt-5.4-nano"
    if user:
        async with async_session_factory() as db:
            user_settings = await get_user_settings(db, user.id)
            provider_name, model = user_settings.chat_provider, user_settings.chat_model

    digest = await build_news_digest(
        provider_name=provider_name,
        model=model,
        today=datetime.now(ZoneInfo(settings.CRON_TIMEZONE)).date(),
    )
    logger.info(f"News digest sources: {digest.source_stats} (fallback={digest.used_fallback})")
    text = digest.text
    if user and digest.ok:
        if link := await _save_digest_artifact(user, digest.text):
            text += f"\n\n<{link}|Open in LifeOS>"
    return JobResult(text, ok=digest.ok)


async def _save_digest_artifact(user: User, slack_text: str) -> str | None:
    """Add today's briefing as a new version of the one "Daily briefing" artifact.

    Returns its link. A failure is logged and never blocks the digest itself.
    """
    from src.services import artifact_service

    today = datetime.now(ZoneInfo(settings.CRON_TIMEZONE)).date()
    try:
        artifact, version = await artifact_service.upsert_cron(
            user.id,
            "daily_news_digest",
            title=NEWS_ARTIFACT_TITLE,
            type=ArtifactTypeEnum.MARKDOWN,
            content=slack_to_markdown_document(slack_text),
            note=today.strftime("%a %d %b %Y"),
        )
    except Exception:
        logger.exception("Could not save the news digest as an artifact")
        return None
    return artifact_service.artifact_url(artifact.id, version.version)


@cron_service.register(
    "45 3 * * *", name="prune_artifact_versions", agent_visible=False, internal=True
)
async def prune_artifact_versions() -> JobResult:
    """Drop old versions of artifacts that scheduled jobs keep updating."""
    from src.services import artifact_service

    removed = await artifact_service.prune_cron_versions(settings.ARTIFACT_CRON_KEEP_VERSIONS)
    if removed:
        logger.info(f"Pruned {removed} old artifact version(s)")
    return JobResult(text=None)


@cron_service.register("0 */6 * * *", name="crypto_price_update")
async def crypto_price_update() -> JobResult:
    """Top 10 crypto prices with 24h change (CoinGecko)."""
    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(
                "https://api.coingecko.com/api/v3/coins/markets",
                params={
                    "vs_currency": "usd",
                    "order": "market_cap_desc",
                    "per_page": 10,
                    "page": 1,
                },
                timeout=30.0,
            )
            response.raise_for_status()
            coins = response.json()
        except Exception as e:
            logger.error(f"Failed to fetch crypto prices: {e}")
            return JobResult(
                "⚠️ Could not fetch crypto prices right now. Try again later!", ok=False
            )

    lines = ["📊 *Crypto Update (Top 10)*"]
    for i, coin in enumerate(coins, 1):
        symbol = coin["symbol"].upper()
        price = coin["current_price"]
        change = coin["price_change_percentage_24h"]
        change_str = f"{change:+.2f}%" if change is not None else "N/A"
        if change is not None and change > 0:
            emoji = "🟢"
        elif change is not None and change < 0:
            emoji = "🔴"
        else:
            emoji = "⚪"
        lines.append(f"{i}. {coin['name']} ({symbol}): ${price:,.2f} {emoji} {change_str}")
    return JobResult("\n".join(lines))


@cron_service.register(
    "30 3 * * *", name="prune_agent_checkpoints", agent_visible=False, internal=True
)
async def prune_agent_checkpoints() -> None:
    """Delete agent checkpoint threads older than the retention window."""
    from src.agent.checkpointer import prune_old_threads

    await prune_old_threads()


@cron_service.register("*/5 * * * *", name="rag_digest_sweep", agent_visible=False, internal=True)
async def rag_digest_sweep() -> None:
    """Resume document digests that are waiting or were interrupted."""
    from src.services.rag.ingest import sweep_pending

    await sweep_pending()


# @cron_service.register("* * * * *", name="random_message")
# async def random_message() -> JobResult:
#     """Send a random fun message every minute."""
#     return JobResult(random.choice(_DUMMY_MESSAGES))
