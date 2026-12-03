"""Artifacts API: store, version and read Markdown/HTML artifacts (specs/004-artifacts).

Content is returned as JSON to the authenticated app and is never served as text/html
from this origin; the web UI renders HTML inside a sandboxed iframe.
"""

import uuid
from datetime import datetime
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.auth import get_current_user
from src.core.database import get_db, settings
from src.models.all_models import (
    Artifact,
    ArtifactSourceEnum,
    ArtifactTypeEnum,
    ArtifactVersion,
    User,
)
from src.services import artifact_service as svc

router = APIRouter()

_READ_CHUNK = 256 * 1024
_EXTENSIONS = {
    ".md": ArtifactTypeEnum.MARKDOWN,
    ".markdown": ArtifactTypeEnum.MARKDOWN,
    ".html": ArtifactTypeEnum.HTML,
    ".htm": ArtifactTypeEnum.HTML,
}


class ArtifactOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    type: ArtifactTypeEnum
    source: ArtifactSourceEnum
    source_conversation_id: uuid.UUID | None
    cron_job_name: str | None
    current_version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, a: Artifact) -> "ArtifactOut":
        return cls(
            id=a.id,
            title=a.title,
            description=a.description,
            type=a.type,
            source=a.source,
            source_conversation_id=a.source_conversation_id,
            cron_job_name=a.cron_job_name,
            current_version=a.current_version,
            created_at=a.created_at,
            updated_at=a.updated_at,
        )


class VersionOut(BaseModel):
    version: int
    # A version's own format: an artifact can switch between Markdown and HTML.
    type: ArtifactTypeEnum
    size_bytes: int
    created_by: ArtifactSourceEnum
    note: str | None
    created_at: datetime

    @classmethod
    def of(cls, v: ArtifactVersion) -> "VersionOut":
        return cls(
            version=v.version,
            type=svc.version_type(v),
            size_bytes=v.size_bytes,
            created_by=v.created_by,
            note=v.note,
            created_at=v.created_at,
        )


class ArtifactDetailOut(ArtifactOut):
    versions: list[VersionOut]


class ContentOut(BaseModel):
    id: uuid.UUID
    version: int
    type: ArtifactTypeEnum
    content: str


class CreateIn(BaseModel):
    title: str = Field(min_length=1, max_length=svc.TITLE_MAX)
    type: ArtifactTypeEnum
    content: str = Field(min_length=1)
    description: str | None = Field(default=None, max_length=svc.DESCRIPTION_MAX)


class VersionIn(BaseModel):
    content: str = Field(min_length=1)
    note: str | None = Field(default=None, max_length=svc.NOTE_MAX)
    # Switch the artifact's format from this version on; the current format when omitted.
    type: ArtifactTypeEnum | None = None


class RestoreIn(BaseModel):
    version: int = Field(ge=1)


class UpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=svc.TITLE_MAX)
    description: str | None = Field(default=None, max_length=svc.DESCRIPTION_MAX)


def _http(e: svc.ArtifactError) -> HTTPException:
    if isinstance(e, svc.ArtifactNotFound):
        return HTTPException(status_code=404, detail="Artifact not found")
    if isinstance(e, svc.ArtifactTooLarge):
        return HTTPException(status_code=413, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


async def _detail(db: AsyncSession, user: User, artifact: Artifact) -> ArtifactDetailOut:
    rows = await svc.versions(db, user.id, artifact.id)
    return ArtifactDetailOut(
        **ArtifactOut.of(artifact).model_dump(), versions=[VersionOut.of(v) for v in rows]
    )


async def _read_text(file: UploadFile) -> str:
    limit = settings.ARTIFACT_MAX_KB * 1024
    data = bytearray()
    while part := await file.read(_READ_CHUNK):
        data.extend(part)
        if len(data) > limit:
            raise HTTPException(
                status_code=413,
                detail=f"Artifact is larger than {settings.ARTIFACT_MAX_KB // 1024} MB",
            )
    try:
        return bytes(data).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=415, detail="File is not UTF-8 text") from None


@router.get("", response_model=list[ArtifactOut])
async def list_artifacts(
    query: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rows = await svc.list_(db, user.id, query=query, limit=limit, offset=offset)
    return [ArtifactOut.of(a) for a in rows]


@router.post("", response_model=ArtifactDetailOut, status_code=201)
async def create_artifact(
    body: CreateIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    try:
        artifact, _ = await svc.create(
            db,
            user.id,
            title=body.title,
            type=body.type,
            content=body.content,
            description=body.description,
            source=ArtifactSourceEnum.MANUAL,
        )
    except svc.ArtifactError as e:
        raise _http(e) from None
    return await _detail(db, user, artifact)


@router.post("/upload", response_model=ArtifactDetailOut, status_code=201)
async def upload_artifact(
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=svc.TITLE_MAX),
    type: ArtifactTypeEnum | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    name = PurePosixPath((file.filename or "upload").replace("\\", "/")).name
    suffix = PurePosixPath(name).suffix.lower()
    kind = type or _EXTENSIONS.get(suffix)
    if kind is None:
        raise HTTPException(
            status_code=415, detail="Unsupported file type; use .md, .markdown, .html or .htm"
        )
    content = await _read_text(file)
    try:
        artifact, _ = await svc.create(
            db,
            user.id,
            title=title or PurePosixPath(name).stem or "Untitled",
            type=kind,
            content=content,
            source=ArtifactSourceEnum.MANUAL,
        )
    except svc.ArtifactError as e:
        raise _http(e) from None
    return await _detail(db, user, artifact)


@router.get("/{artifact_id}", response_model=ArtifactDetailOut)
async def get_artifact(
    artifact_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        artifact = await svc.get(db, user.id, artifact_id)
    except svc.ArtifactError as e:
        raise _http(e) from None
    return await _detail(db, user, artifact)


@router.get("/{artifact_id}/content", response_model=ContentOut)
async def get_content(
    artifact_id: uuid.UUID,
    version: int | None = Query(default=None, ge=1),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        found = await svc.read(db, user.id, artifact_id, version)
    except svc.ArtifactError as e:
        raise _http(e) from None
    return ContentOut(
        id=found.artifact.id,
        version=found.version.version,
        type=svc.version_type(found.version),
        content=found.content,
    )


@router.post("/{artifact_id}/versions", response_model=ArtifactDetailOut, status_code=201)
async def add_version(
    artifact_id: uuid.UUID,
    body: VersionIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        artifact, _ = await svc.add_version(
            db,
            user.id,
            artifact_id,
            body.content,
            created_by=ArtifactSourceEnum.MANUAL,
            note=body.note or "Edited by hand",
            type=body.type,
        )
    except svc.ArtifactError as e:
        raise _http(e) from None
    return await _detail(db, user, artifact)


@router.post("/{artifact_id}/restore", response_model=ArtifactDetailOut, status_code=201)
async def restore_version(
    artifact_id: uuid.UUID,
    body: RestoreIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        artifact, _ = await svc.restore(db, user.id, artifact_id, body.version)
    except svc.ArtifactError as e:
        raise _http(e) from None
    return await _detail(db, user, artifact)


@router.patch("/{artifact_id}", response_model=ArtifactOut)
async def update_artifact(
    artifact_id: uuid.UUID,
    body: UpdateIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        artifact = await svc.rename(
            db, user.id, artifact_id, title=body.title, description=body.description
        )
    except svc.ArtifactError as e:
        raise _http(e) from None
    return ArtifactOut.of(artifact)


@router.delete("/{artifact_id}", status_code=204)
async def delete_artifact(
    artifact_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        await svc.delete(db, user.id, artifact_id)
    except svc.ArtifactError as e:
        raise _http(e) from None
    return Response(status_code=204)
