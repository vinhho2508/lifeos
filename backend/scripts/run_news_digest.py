"""Run the daily news digest now, for tuning queries and the prompt.

Uses the real sources (TinyFish needs TINYFISH_API_KEY) and the chat provider and
model from your settings.

    cd backend
    python -m scripts.run_news_digest --dry-run           # print instead of sending a DM
    python -m scripts.run_news_digest --dry-run --no-llm  # raw headlines, no LLM call
    python -m scripts.run_news_digest                     # real run: DMs you and records it
"""

import argparse
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from src.core.database import async_session_factory, settings
from src.services.cron_jobs import _get_user
from src.services.cron_service import cron_service
from src.services.news.digest import build_news_digest
from src.services.settings_service import get_user_settings


async def dry_run(use_llm: bool) -> None:
    provider_name, model = "openai", "gpt-5.4-nano"
    try:
        user = await _get_user()
        if user:
            async with async_session_factory() as db:
                user_settings = await get_user_settings(db, user.id)
                provider_name, model = user_settings.chat_provider, user_settings.chat_model
    except OSError as e:
        print(f"(database unavailable: {type(e).__name__}; using {provider_name}/{model})")

    digest = await build_news_digest(
        provider_name=provider_name,
        model=model,
        today=datetime.now(ZoneInfo(settings.CRON_TIMEZONE)).date(),
        use_llm=use_llm,
    )
    print("Sources:")
    for name, stat in digest.source_stats.items():
        print(f"  {name}: {stat}")
    print(f"\nok={digest.ok} fallback={digest.used_fallback} llm={provider_name}/{model}\n")
    print(digest.text)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print instead of DMing")
    parser.add_argument("--no-llm", action="store_true", help="raw headlines only (dry run)")
    args = parser.parse_args()

    if args.dry_run:
        await dry_run(use_llm=not args.no_llm)
    else:
        result = await cron_service.run("daily_news_digest", "ui")
        print(result.text)


if __name__ == "__main__":
    asyncio.run(main())
