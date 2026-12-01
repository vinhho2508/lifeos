"""Scheduled jobs: list, run now, pause/resume. Schedules themselves are code-only."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.core.auth import get_current_user
from src.models.all_models import User
from src.services.cron_service import JobAlreadyRunning, JobInfo, JobNotFound, cron_service

router = APIRouter()


class CronJobOut(BaseModel):
    name: str
    description: str
    cron_expr: str
    timezone: str
    internal: bool
    enabled: bool
    running: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_status: str | None
    last_duration_ms: int | None
    last_error: str | None
    last_output: str | None
    last_trigger: str | None

    @classmethod
    def of(cls, info: JobInfo) -> "CronJobOut":
        return cls(**{name: getattr(info, name) for name in cls.model_fields})


class UpdateCronJobRequest(BaseModel):
    enabled: bool


def _job_or_404(name: str):
    try:
        return cron_service.get(name)
    except JobNotFound:
        raise HTTPException(status_code=404, detail=f"No scheduled job named '{name}'") from None


@router.get("/", response_model=list[CronJobOut])
async def list_cron_jobs(user: User = Depends(get_current_user)):
    return [CronJobOut.of(info) for info in await cron_service.list_jobs()]


@router.post("/{name}/run", status_code=202, response_model=CronJobOut)
async def run_cron_job(name: str, user: User = Depends(get_current_user)):
    _job_or_404(name)
    try:
        cron_service.start_background(name, "ui")
    except JobAlreadyRunning as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    return CronJobOut.of(await cron_service.describe(name))


@router.patch("/{name}", response_model=CronJobOut)
async def update_cron_job(
    name: str, req: UpdateCronJobRequest, user: User = Depends(get_current_user)
):
    _job_or_404(name)
    await cron_service.set_enabled(name, req.enabled)
    return CronJobOut.of(await cron_service.describe(name))
