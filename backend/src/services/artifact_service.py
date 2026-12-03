"""Artifacts: viewable Markdown/HTML documents with immutable versions.

The only code that touches artifact rows or blobs; the API, agent tools and cron jobs
all go through here. Metadata lives in Postgres, each version's content is one blob in
the file store at artifacts/{artifact_id}/v{n}/index.{md,html} (the path layout leaves
room for multi-file versions later).

Every function is scoped to a user: another user's artifact is ArtifactNotFound.
Functions that write commit the session themselves, because the blob and the row must
succeed together: the blob is written first, and deleted again if the commit fails
(an orphaned blob is harmless, a row without its blob is not).
"""

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import delete as sql_delete
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import async_session_factory, settings
from src.core.logging import logger
from src.models.all_models import (
    Artifact,
    ArtifactSourceEnum,
    ArtifactTypeEnum,
    ArtifactVersion,
    utcnow,
)
from src.services.rag.storage import StorageError, get_file_store

TITLE_MAX = 200
DESCRIPTION_MAX = 500
NOTE_MAX = 200

_FILES = {
    ArtifactTypeEnum.MARKDOWN: ("index.md", "text/markdown; charset=utf-8"),
    ArtifactTypeEnum.HTML: ("index.html", "text/html; charset=utf-8"),
}


class ArtifactError(Exception):
    """A problem whose message is safe to show the user or the model."""


class ArtifactNotFound(ArtifactError):
    def __init__(self, artifact_id: uuid.UUID | str, version: int | None = None):
        what = f"artifact {artifact_id}" + (f" version {version}" if version else "")
        super().__init__(f"No {what}")


class ArtifactTooLarge(ArtifactError):
    """Content is over ARTIFACT_MAX_KB."""


class EditMatchError(ArtifactError):
    """edit()'s old_text matched zero or several times."""


@dataclass
class ArtifactContent:
    artifact: Artifact
    version: ArtifactVersion
    content: str


def storage_key(artifact_id: uuid.UUID, version: int, type_: ArtifactTypeEnum) -> str:
    return f"artifacts/{artifact_id}/v{version}/{_FILES[type_][0]}"


def version_type(version: ArtifactVersion) -> ArtifactTypeEnum:
    """A version's own format, from its file name.

    An artifact can switch between Markdown and HTML (artifact.type is the current
    version's format), so older versions must be rendered by their own type.
    """
    for type_, (name, _mime) in _FILES.items():
        if version.storage_key.endswith("/" + name):
            return type_
    raise ValueError(f"Unknown artifact file: {version.storage_key}")


def artifact_url(artifact_id: uuid.UUID, version: int | None = None) -> str:
    """Link to the artifact's page in the web app (for Slack and the extension)."""
    url = f"{settings.PUBLIC_APP_URL.rstrip('/')}/artifacts/{artifact_id}"
    return f"{url}?v={version}" if version else url


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _encode(content: str) -> bytes:
    data = content.encode("utf-8")
    if len(data) > settings.ARTIFACT_MAX_KB * 1024:
        raise ArtifactTooLarge(f"Artifact is larger than {settings.ARTIFACT_MAX_KB // 1024} MB")
    if not data.strip():
        raise ArtifactError("Artifact content is empty")
    return data


def _clean_title(title: str) -> str:
    title = " ".join(title.split())
    if not title:
        raise ArtifactError("Artifact title is empty")
    return title[:TITLE_MAX]


def _clip(value: str | None, limit: int) -> str | None:
    value = (value or "").strip()
    return value[:limit] or None


async def _owned(
    db: AsyncSession, user_id: uuid.UUID, artifact_id: uuid.UUID, *, lock: bool = False
) -> Artifact:
    query = select(Artifact).where(Artifact.id == artifact_id, Artifact.user_id == user_id)
    if lock:
        # Serialises version numbering when a cron run and an edit land together.
        query = query.with_for_update()
    artifact = await db.scalar(query)
    if artifact is None:
        raise ArtifactNotFound(artifact_id)
    return artifact


async def _version(db: AsyncSession, artifact_id: uuid.UUID, version: int) -> ArtifactVersion:
    row = await db.scalar(
        select(ArtifactVersion).where(
            ArtifactVersion.artifact_id == artifact_id, ArtifactVersion.version == version
        )
    )
    if row is None:
        raise ArtifactNotFound(artifact_id, version)
    return row


async def _load(key: str) -> str:
    try:
        data = await get_file_store().get(key)
    except StorageError as e:
        raise ArtifactError(str(e)) from e
    except FileNotFoundError:
        logger.error(f"Artifact blob missing: {key}")
        raise ArtifactError("The artifact's content is missing from storage") from None
    return data.decode("utf-8")


async def _delete_blobs(keys: list[str]) -> None:
    store = get_file_store()
    for key in keys:
        try:
            await store.delete(key)
        except Exception as e:  # best effort: an orphaned blob is harmless
            logger.warning(f"Could not delete artifact blob {key}: {e!r}")


async def _append(
    db: AsyncSession,
    artifact: Artifact,
    content: str,
    *,
    created_by: ArtifactSourceEnum,
    note: str | None,
    type: ArtifactTypeEnum | None = None,
) -> ArtifactVersion:
    """Add the next version to a locked artifact and commit. Unchanged content adds none.

    type switches the artifact's format (Markdown <-> HTML) from this version on.
    """
    data = _encode(content)
    digest = _sha256(data)
    new_type = type or artifact.type
    if artifact.current_version:
        current = await _version(db, artifact.id, artifact.current_version)
        if current.sha256 == digest and new_type == artifact.type:
            await db.commit()  # release the row lock
            return current

    artifact.type = new_type
    number = artifact.current_version + 1
    key = storage_key(artifact.id, number, artifact.type)
    try:
        await get_file_store().put(key, data, _FILES[artifact.type][1])
    except StorageError as e:
        await db.rollback()
        raise ArtifactError(str(e)) from e

    row = ArtifactVersion(
        artifact_id=artifact.id,
        version=number,
        storage_key=key,
        size_bytes=len(data),
        sha256=digest,
        created_by=created_by,
        note=_clip(note, NOTE_MAX),
    )
    db.add(row)
    artifact.current_version = number
    artifact.updated_at = utcnow()
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        await _delete_blobs([key])
        raise
    return row


async def create(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    title: str,
    type: ArtifactTypeEnum,
    content: str,
    source: ArtifactSourceEnum,
    description: str | None = None,
    conversation_id: uuid.UUID | None = None,
    cron_job_name: str | None = None,
    note: str | None = None,
) -> tuple[Artifact, ArtifactVersion]:
    _encode(content)  # validate before creating the row
    artifact = Artifact(
        user_id=user_id,
        title=_clean_title(title),
        description=_clip(description, DESCRIPTION_MAX),
        type=type,
        source=source,
        source_conversation_id=conversation_id,
        cron_job_name=cron_job_name,
        current_version=0,
    )
    db.add(artifact)
    await db.flush()
    version = await _append(db, artifact, content, created_by=source, note=note)
    return artifact, version


async def add_version(
    db: AsyncSession,
    user_id: uuid.UUID,
    artifact_id: uuid.UUID,
    content: str,
    *,
    created_by: ArtifactSourceEnum,
    note: str | None = None,
    type: ArtifactTypeEnum | None = None,
) -> tuple[Artifact, ArtifactVersion]:
    """Add a version with new content; type, when given, also changes the format."""
    artifact = await _owned(db, user_id, artifact_id, lock=True)
    version = await _append(db, artifact, content, created_by=created_by, note=note, type=type)
    return artifact, version


async def edit(
    db: AsyncSession,
    user_id: uuid.UUID,
    artifact_id: uuid.UUID,
    old_text: str,
    new_text: str,
    *,
    created_by: ArtifactSourceEnum,
    note: str | None = None,
) -> tuple[Artifact, ArtifactVersion]:
    """Replace the one occurrence of old_text in the current version."""
    if not old_text:
        raise EditMatchError("old_text is empty")
    artifact = await _owned(db, user_id, artifact_id, lock=True)
    current = await _version(db, artifact.id, artifact.current_version)
    content = await _load(current.storage_key)
    matches = content.count(old_text)
    if matches != 1:
        await db.rollback()
        if matches == 0:
            raise EditMatchError(
                "old_text was not found in the current version; "
                "read the artifact and copy the text exactly"
            )
        raise EditMatchError(
            f"old_text matches {matches} places; include more surrounding text so it matches once"
        )
    version = await _append(
        db, artifact, content.replace(old_text, new_text, 1), created_by=created_by, note=note
    )
    return artifact, version


async def restore(
    db: AsyncSession,
    user_id: uuid.UUID,
    artifact_id: uuid.UUID,
    version: int,
    *,
    created_by: ArtifactSourceEnum = ArtifactSourceEnum.MANUAL,
) -> tuple[Artifact, ArtifactVersion]:
    """Make an old version current by adding a copy of it as the newest version."""
    artifact = await _owned(db, user_id, artifact_id, lock=True)
    old = await _version(db, artifact.id, version)
    content = await _load(old.storage_key)
    new = await _append(
        db,
        artifact,
        content,
        created_by=created_by,
        note=f"Restored from v{version}",
        type=version_type(old),  # an old version comes back in its own format
    )
    return artifact, new


async def read(
    db: AsyncSession, user_id: uuid.UUID, artifact_id: uuid.UUID, version: int | None = None
) -> ArtifactContent:
    artifact = await _owned(db, user_id, artifact_id)
    row = await _version(db, artifact.id, version or artifact.current_version)
    return ArtifactContent(artifact, row, await _load(row.storage_key))


async def get(db: AsyncSession, user_id: uuid.UUID, artifact_id: uuid.UUID) -> Artifact:
    return await _owned(db, user_id, artifact_id)


async def versions(
    db: AsyncSession, user_id: uuid.UUID, artifact_id: uuid.UUID
) -> list[ArtifactVersion]:
    await _owned(db, user_id, artifact_id)
    rows = await db.scalars(
        select(ArtifactVersion)
        .where(ArtifactVersion.artifact_id == artifact_id)
        .order_by(ArtifactVersion.version.desc())
    )
    return list(rows)


async def list_(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    query: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Artifact]:
    stmt = select(Artifact).where(Artifact.user_id == user_id)
    if query and query.strip():
        pattern = f"%{query.strip()}%"
        stmt = stmt.where(or_(Artifact.title.ilike(pattern), Artifact.description.ilike(pattern)))
    stmt = stmt.order_by(Artifact.updated_at.desc()).limit(max(1, min(limit, 200)))
    return list(await db.scalars(stmt.offset(max(0, offset))))


async def rename(
    db: AsyncSession,
    user_id: uuid.UUID,
    artifact_id: uuid.UUID,
    *,
    title: str | None = None,
    description: str | None = None,
) -> Artifact:
    artifact = await _owned(db, user_id, artifact_id)
    if title is not None:
        artifact.title = _clean_title(title)
    if description is not None:
        artifact.description = _clip(description, DESCRIPTION_MAX)
    artifact.updated_at = utcnow()
    await db.commit()
    return artifact


async def delete(db: AsyncSession, user_id: uuid.UUID, artifact_id: uuid.UUID) -> None:
    """Delete the artifact and every version. Rows go first so no row outlives its blob."""
    artifact = await _owned(db, user_id, artifact_id, lock=True)
    keys = list(
        await db.scalars(
            select(ArtifactVersion.storage_key).where(ArtifactVersion.artifact_id == artifact.id)
        )
    )
    await db.delete(artifact)
    await db.commit()
    await _delete_blobs(keys)


async def upsert_cron(
    user_id: uuid.UUID,
    job_name: str,
    *,
    title: str,
    type: ArtifactTypeEnum,
    content: str,
    note: str | None = None,
) -> tuple[Artifact, ArtifactVersion]:
    """The one artifact a cron job keeps for a user, with a new version for this run."""
    async with async_session_factory() as db:
        artifact = await db.scalar(
            select(Artifact)
            .where(Artifact.user_id == user_id, Artifact.cron_job_name == job_name)
            .with_for_update()
        )
        if artifact is None:
            return await create(
                db,
                user_id,
                title=title,
                type=type,
                content=content,
                source=ArtifactSourceEnum.CRON,
                cron_job_name=job_name,
                note=note,
            )
        version = await _append(
            db, artifact, content, created_by=ArtifactSourceEnum.CRON, note=note
        )
        return artifact, version


async def prune_cron_versions(keep: int | None = None) -> int:
    """Drop all but the newest `keep` versions of every cron artifact; returns how many."""
    keep = keep if keep is not None else settings.ARTIFACT_CRON_KEEP_VERSIONS
    keep = max(1, keep)
    async with async_session_factory() as db:
        stale = (
            await db.execute(
                select(ArtifactVersion.id, ArtifactVersion.storage_key)
                .join(Artifact, Artifact.id == ArtifactVersion.artifact_id)
                .where(
                    Artifact.cron_job_name.is_not(None),
                    ArtifactVersion.version <= Artifact.current_version - keep,
                )
            )
        ).all()
        if not stale:
            return 0
        await db.execute(
            sql_delete(ArtifactVersion).where(ArtifactVersion.id.in_([row.id for row in stale]))
        )
        await db.commit()
    await _delete_blobs([row.storage_key for row in stale])
    return len(stale)
