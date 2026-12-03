"""artifact_service: versions, edits, restore, scoping, deletion and cron pruning."""

import asyncio
from pathlib import Path

import pytest

from src.core.database import async_session_factory, settings
from src.models.all_models import ArtifactSourceEnum, ArtifactTypeEnum, Conversation
from src.services import artifact_service as svc

MD = ArtifactTypeEnum.MARKDOWN
HTML = ArtifactTypeEnum.HTML
AGENT = ArtifactSourceEnum.AGENT


def _blob(key: str) -> Path:
    return Path(settings.UPLOAD_DIR).resolve() / key


async def _create(user, content="# Hello\n\nworld", **kw):
    async with async_session_factory() as db:
        artifact, version = await svc.create(
            db,
            user.id,
            title=kw.pop("title", "Notes"),
            type=kw.pop("type", MD),
            content=content,
            source=kw.pop("source", AGENT),
            **kw,
        )
        return artifact, version


async def _read(user, artifact_id, version=None) -> svc.ArtifactContent:
    async with async_session_factory() as db:
        return await svc.read(db, user.id, artifact_id, version)


async def test_create_stores_v1_in_file_store(owner):
    artifact, version = await _create(owner)

    assert artifact.current_version == 1
    assert version.version == 1
    assert version.storage_key == f"artifacts/{artifact.id}/v1/index.md"
    assert _blob(version.storage_key).read_text() == "# Hello\n\nworld"
    found = await _read(owner, artifact.id)
    assert found.content == "# Hello\n\nworld"


async def test_html_artifact_uses_html_key(owner):
    artifact, version = await _create(owner, "<h1>x</h1>", type=ArtifactTypeEnum.HTML)
    assert version.storage_key.endswith("/v1/index.html")


async def test_new_version_keeps_old_ones(owner):
    artifact, _ = await _create(owner, "one")
    async with async_session_factory() as db:
        _, v2 = await svc.add_version(db, owner.id, artifact.id, "two", created_by=AGENT)

    assert v2.version == 2
    assert (await _read(owner, artifact.id)).content == "two"
    assert (await _read(owner, artifact.id, 1)).content == "one"


async def test_unchanged_content_adds_no_version(owner):
    artifact, _ = await _create(owner, "same")
    async with async_session_factory() as db:
        a, v = await svc.add_version(db, owner.id, artifact.id, "same", created_by=AGENT)
    assert (a.current_version, v.version) == (1, 1)


async def test_edit_replaces_exactly_one_match(owner):
    artifact, _ = await _create(owner, "color: red; size: big")
    async with async_session_factory() as db:
        _, v2 = await svc.edit(db, owner.id, artifact.id, "red", "blue", created_by=AGENT)
    assert v2.version == 2
    assert (await _read(owner, artifact.id)).content == "color: blue; size: big"


@pytest.mark.parametrize(
    ("old", "message"), [("green", "not found"), ("o", "matches"), ("", "empty")]
)
async def test_edit_rejects_zero_or_many_matches(owner, old, message):
    artifact, _ = await _create(owner, "color: red; too: two")
    async with async_session_factory() as db:
        with pytest.raises(svc.EditMatchError, match=message):
            await svc.edit(db, owner.id, artifact.id, old, "x", created_by=AGENT)
    assert (await _read(owner, artifact.id)).version.version == 1


async def test_restore_adds_a_copy_as_newest_version(owner):
    artifact, _ = await _create(owner, "first")
    async with async_session_factory() as db:
        await svc.add_version(db, owner.id, artifact.id, "second", created_by=AGENT)
        _, v3 = await svc.restore(db, owner.id, artifact.id, 1)

    assert v3.version == 3
    assert v3.note == "Restored from v1"
    assert (await _read(owner, artifact.id)).content == "first"


async def test_size_and_empty_limits(owner, monkeypatch):
    monkeypatch.setattr(settings, "ARTIFACT_MAX_KB", 1)
    with pytest.raises(svc.ArtifactTooLarge):
        await _create(owner, "x" * 1025)
    with pytest.raises(svc.ArtifactError, match="empty"):
        await _create(owner, "   ")
    async with async_session_factory() as db:
        assert await svc.list_(db, owner.id) == []


async def test_other_users_artifact_is_not_found(owner, other_user):
    artifact, _ = await _create(owner)
    async with async_session_factory() as db:
        with pytest.raises(svc.ArtifactNotFound):
            await svc.read(db, other_user.id, artifact.id)
        with pytest.raises(svc.ArtifactNotFound):
            await svc.add_version(db, other_user.id, artifact.id, "x", created_by=AGENT)
        with pytest.raises(svc.ArtifactNotFound):
            await svc.delete(db, other_user.id, artifact.id)
        assert await svc.list_(db, other_user.id) == []


async def test_list_filters_by_title_and_description(owner):
    await _create(owner, title="Weekly report", description="numbers")
    await _create(owner, title="Recipe", description="Pasta for the WEEKend")
    await _create(owner, title="Other")
    async with async_session_factory() as db:
        titles = {a.title for a in await svc.list_(db, owner.id, query="week")}
    assert titles == {"Weekly report", "Recipe"}


async def test_delete_removes_rows_and_every_blob(owner):
    artifact, v1 = await _create(owner, "one")
    async with async_session_factory() as db:
        _, v2 = await svc.add_version(db, owner.id, artifact.id, "two", created_by=AGENT)
        await svc.delete(db, owner.id, artifact.id)
        assert await svc.list_(db, owner.id) == []

    assert not _blob(v1.storage_key).exists()
    assert not _blob(v2.storage_key).exists()


async def test_artifact_outlives_its_conversation(owner):
    async with async_session_factory() as db:
        conversation = Conversation(user_id=owner.id)
        db.add(conversation)
        await db.commit()
    artifact, _ = await _create(owner, conversation_id=conversation.id)

    async with async_session_factory() as db:
        await db.delete(await db.get(Conversation, conversation.id))
        await db.commit()

    found = await _read(owner, artifact.id)
    assert found.artifact.source_conversation_id is None


async def test_concurrent_versions_get_distinct_numbers(owner):
    artifact, _ = await _create(owner, "base")

    async def write(i: int) -> int:
        async with async_session_factory() as db:
            _, v = await svc.add_version(db, owner.id, artifact.id, f"v{i}", created_by=AGENT)
            return v.version

    numbers = await asyncio.gather(*(write(i) for i in range(5)))
    assert sorted(numbers) == [2, 3, 4, 5, 6]


async def test_upsert_cron_keeps_one_artifact_per_job(owner):
    a1, v1 = await svc.upsert_cron(owner.id, "daily", title="Daily", type=MD, content="day 1")
    a2, v2 = await svc.upsert_cron(owner.id, "daily", title="Daily", type=MD, content="day 2")

    assert a1.id == a2.id
    assert (v1.version, v2.version) == (1, 2)
    assert a1.source == ArtifactSourceEnum.CRON


async def test_prune_keeps_newest_cron_versions_only(owner):
    for day in range(5):
        artifact, _ = await svc.upsert_cron(
            owner.id, "daily", title="Daily", type=MD, content=f"day {day}"
        )
    manual, _ = await _create(owner, "m1")
    async with async_session_factory() as db:
        for i in range(3):
            await svc.add_version(db, owner.id, manual.id, f"m{i + 2}", created_by=AGENT)

    assert await svc.prune_cron_versions(keep=2) == 3

    async with async_session_factory() as db:
        kept = [v.version for v in await svc.versions(db, owner.id, artifact.id)]
        manual_kept = [v.version for v in await svc.versions(db, owner.id, manual.id)]
    assert kept == [5, 4]
    assert manual_kept == [4, 3, 2, 1]
    assert not _blob(f"artifacts/{artifact.id}/v1/index.md").exists()
    assert (await _read(owner, artifact.id)).content == "day 4"


async def test_add_version_can_switch_format_and_restore_switches_back(owner):
    artifact, v1 = await _create(owner, "# Report")
    async with async_session_factory() as db:
        artifact, v2 = await svc.add_version(
            db, owner.id, artifact.id, "<h1>Report</h1>", created_by=AGENT, type=HTML
        )

    assert artifact.type == HTML
    assert v2.storage_key == f"artifacts/{artifact.id}/v2/index.html"
    assert svc.version_type(v1) == MD
    assert svc.version_type(v2) == HTML
    assert (await _read(owner, artifact.id)).artifact.type == HTML

    async with async_session_factory() as db:
        artifact, v3 = await svc.restore(db, owner.id, artifact.id, 1)
    assert artifact.type == MD
    assert v3.storage_key.endswith("/v3/index.md")
    assert (await _read(owner, artifact.id)).content == "# Report"


async def test_same_content_in_a_new_format_is_a_new_version(owner):
    artifact, _ = await _create(owner, "plain text")
    async with async_session_factory() as db:
        artifact, v2 = await svc.add_version(
            db, owner.id, artifact.id, "plain text", created_by=AGENT, type=HTML
        )
    assert v2.version == 2
    assert artifact.type == HTML
