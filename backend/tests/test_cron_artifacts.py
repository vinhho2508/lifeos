"""Cron jobs and artifacts: the news digest keeps one artifact with a version per run,
and old cron versions are pruned."""

import pytest

from src.core.database import async_session_factory, settings
from src.models.all_models import ArtifactSourceEnum
from src.services import artifact_service, cron_jobs
from src.services.news import digest as digest_module
from src.services.news.digest import NewsDigest
from src.services.slack_markdown import slack_to_markdown_document

SLACK_DIGEST = (
    "*🗞️ Daily briefing — Wed 03 Dec 2026*\n\n"
    "*Tech &amp; AI*\n"
    "_Trend: agents everywhere_\n"
    "• *Big launch* — matters (<https://a.example/x|Verge>, <https://b.example|HN 300>)\n"
    "• *Second* — ok (<https://c.example|Reuters>)\n\n"
    "*Markets &amp; Finance*\n"
    "_No news could be fetched for this topic._"
)


def test_slack_digest_becomes_a_markdown_document():
    assert slack_to_markdown_document(SLACK_DIGEST) == (
        "# 🗞️ Daily briefing — Wed 03 Dec 2026\n\n"
        "## Tech & AI\n\n"
        "_Trend: agents everywhere_\n\n"
        "- **Big launch** — matters ([Verge](https://a.example/x), [HN 300](https://b.example))\n"
        "- **Second** — ok ([Reuters](https://c.example))\n\n"
        "## Markets & Finance\n\n"
        "_No news could be fetched for this topic._\n"
    )


@pytest.fixture
def digest_text(monkeypatch) -> dict:
    """Make build_news_digest return {"text": ..., "ok": ...} without any network."""
    state = {"text": SLACK_DIGEST, "ok": True}

    async def fake_build(**_kwargs) -> NewsDigest:
        return NewsDigest(state["text"], ok=state["ok"], used_fallback=False)

    monkeypatch.setattr(digest_module, "build_news_digest", fake_build)
    return state


async def _artifacts(user):
    async with async_session_factory() as db:
        return await artifact_service.list_(db, user.id)


async def test_news_digest_keeps_one_artifact_with_a_version_per_run(
    owner, digest_text, monkeypatch
):
    monkeypatch.setattr(settings, "PUBLIC_APP_URL", "https://lifeos.test")

    first = await cron_jobs.daily_news_digest()
    digest_text["text"] = SLACK_DIGEST.replace("Second", "Third")
    second = await cron_jobs.daily_news_digest()

    [artifact] = await _artifacts(owner)
    assert artifact.title == cron_jobs.NEWS_ARTIFACT_TITLE
    assert artifact.source == ArtifactSourceEnum.CRON
    assert artifact.current_version == 2
    assert first.text.startswith(SLACK_DIGEST)
    assert first.text.endswith(f"<https://lifeos.test/artifacts/{artifact.id}?v=1|Open in LifeOS>")
    assert second.text.endswith("?v=2|Open in LifeOS>")
    async with async_session_factory() as db:
        found = await artifact_service.read(db, owner.id, artifact.id)
    assert found.content.startswith("# 🗞️ Daily briefing")
    assert "**Third**" in found.content


async def test_failed_digest_saves_no_artifact(owner, digest_text):
    digest_text.update(text="⚠️ Couldn't fetch any news right now.", ok=False)

    result = await cron_jobs.daily_news_digest()

    assert result.ok is False
    assert "Open in LifeOS" not in result.text
    assert await _artifacts(owner) == []


async def test_artifact_failure_still_delivers_the_digest(owner, digest_text, monkeypatch):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("storage down")

    monkeypatch.setattr(artifact_service, "upsert_cron", broken)

    result = await cron_jobs.daily_news_digest()

    assert result.ok is True
    assert result.text == SLACK_DIGEST


async def test_prune_job_uses_the_keep_setting(owner, monkeypatch):
    monkeypatch.setattr(settings, "ARTIFACT_CRON_KEEP_VERSIONS", 2)
    for day in range(4):
        artifact, _ = await artifact_service.upsert_cron(
            owner.id, "job", title="Job", type=cron_jobs.ArtifactTypeEnum.MARKDOWN, content=f"{day}"
        )

    result = await cron_jobs.prune_artifact_versions()

    assert result.text is None
    async with async_session_factory() as db:
        versions = [v.version for v in await artifact_service.versions(db, owner.id, artifact.id)]
    assert versions == [4, 3]


def test_prune_job_is_internal():
    from src.services.cron_service import cron_service

    job = cron_service.get("prune_artifact_versions")
    assert job.internal and not job.agent_visible
