"""In-process cron scheduler for code-defined jobs.

Schedules live only in code (`@cron_service.register`). The database keeps each job's
pause flag and latest run (`cron_job_states`), so the jobs page and the chat tools can
show what happened and pause or run a job.

Jobs *produce* a JobResult; `run` *delivers* it: every run's text goes to the Slack DM,
and chat-triggered runs also hand it back to the caller.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from slack_sdk.web.async_client import AsyncWebClient
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from src.core.database import async_session_factory, settings
from src.core.logging import logger
from src.models.all_models import CronJobState, utcnow

Trigger = Literal["schedule", "ui", "chat"]
MAX_OUTPUT_CHARS = 20_000


@dataclass
class JobResult:
    # Text to deliver; None means nothing to send (e.g. no overdue tasks).
    text: str | None = None
    ok: bool = True


JobFunc = Callable[[], Awaitable[JobResult | None]]


@dataclass
class _JobDef:
    func: JobFunc
    cron_expr: str
    name: str
    tz: str | None = None
    # Hidden from the chat agent's job tools when False.
    agent_visible: bool = True
    # Maintenance jobs; the UI asks for confirmation before pausing them.
    internal: bool = False

    @property
    def timezone(self) -> str:
        return self.tz or settings.CRON_TIMEZONE

    @property
    def description(self) -> str:
        doc = (self.func.__doc__ or "").strip()
        return " ".join(doc.split("\n\n", 1)[0].split())

    def trigger(self) -> CronTrigger:
        return CronTrigger(**_parse_cron(self.cron_expr), timezone=ZoneInfo(self.timezone))


@dataclass
class JobInfo:
    name: str
    description: str
    cron_expr: str
    timezone: str
    internal: bool
    agent_visible: bool
    enabled: bool
    running: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_status: str | None
    last_duration_ms: int | None
    last_error: str | None
    last_output: str | None
    last_trigger: str | None


class JobNotFound(LookupError):
    pass


class JobAlreadyRunning(RuntimeError):
    def __init__(self, name: str, since: datetime):
        super().__init__(f"'{name}' is already running (started {since.isoformat()})")
        self.since = since


def _parse_cron(expr: str) -> dict:
    """Parse a standard 5-field cron expression into APScheduler kwargs."""
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError(
            f"Invalid cron expression '{expr}': expected 5 fields (min hour day month dow)"
        )
    minute, hour, day, month, day_of_week = parts
    return {
        "minute": minute,
        "hour": hour,
        "day": day,
        "month": month,
        "day_of_week": day_of_week,
    }


async def _save_state(name: str, **values) -> None:
    values["updated_at"] = utcnow()
    stmt = insert(CronJobState).values(name=name, **values)
    stmt = stmt.on_conflict_do_update(index_elements=[CronJobState.name], set_=values)
    async with async_session_factory() as db:
        await db.execute(stmt)
        await db.commit()


async def _load_states() -> dict[str, CronJobState]:
    async with async_session_factory() as db:
        rows = (await db.scalars(select(CronJobState))).all()
    return {row.name: row for row in rows}


class CronService:
    def __init__(self, autoload: bool = False):
        self._jobs: dict[str, _JobDef] = {}
        self._running: dict[str, datetime] = {}
        self._background: set[asyncio.Task] = set()
        self._autoload = autoload
        self.scheduler: AsyncIOScheduler | None = None

    def register(
        self,
        cron_expr: str,
        name: str | None = None,
        *,
        tz: str | None = None,
        agent_visible: bool = True,
        internal: bool = False,
    ):
        """Decorator registering an async job that returns a JobResult (or None).

        Usage:
            @cron_service.register("0 7 * * *", name="daily_news_digest")
            async def daily_news_digest() -> JobResult:
                ...
        """
        _parse_cron(cron_expr)  # fail at import time on a bad expression

        def decorator(func: JobFunc) -> JobFunc:
            job_name = name or func.__name__
            self._jobs[job_name] = _JobDef(
                func=func,
                cron_expr=cron_expr,
                name=job_name,
                tz=tz,
                agent_visible=agent_visible,
                internal=internal,
            )
            logger.info(f"Registered cron job '{job_name}' with schedule '{cron_expr}'")
            return func

        return decorator

    def _ensure_loaded(self) -> None:
        if self._autoload:
            self._autoload = False
            from src.services import cron_jobs  # noqa: F401  (runs the @register decorators)

    def jobs(self) -> list[_JobDef]:
        self._ensure_loaded()
        return list(self._jobs.values())

    def get(self, name: str) -> _JobDef:
        self._ensure_loaded()
        try:
            return self._jobs[name]
        except KeyError:
            raise JobNotFound(name) from None

    async def start(self) -> None:
        self._ensure_loaded()
        # Runs cut off by a restart would otherwise look "running" forever.
        async with async_session_factory() as db:
            await db.execute(
                update(CronJobState)
                .where(CronJobState.last_status == "running")
                .values(last_status="error", last_error="interrupted by restart")
            )
            await db.commit()
        states = await _load_states()

        self.scheduler = AsyncIOScheduler(timezone=ZoneInfo(settings.CRON_TIMEZONE))
        for job in self._jobs.values():
            self.scheduler.add_job(
                self._scheduled_run,
                trigger=job.trigger(),
                args=[job.name],
                id=job.name,
                replace_existing=True,
                misfire_grace_time=3600,
            )
            paused = job.name in states and not states[job.name].enabled
            if paused:
                self.scheduler.pause_job(job.name)
            logger.info(
                f"Scheduled job '{job.name}' -> {job.cron_expr} ({job.timezone})"
                + (" [paused]" if paused else "")
            )
        self.scheduler.start()
        logger.info(f"Cron scheduler started with {len(self._jobs)} job(s).")

    async def _scheduled_run(self, name: str) -> None:
        try:
            await self.run(name, "schedule")
        except JobAlreadyRunning as e:
            logger.warning(f"Skipping scheduled run: {e}")

    def _claim(self, name: str) -> tuple[_JobDef, datetime]:
        job = self.get(name)
        if name in self._running:
            raise JobAlreadyRunning(name, self._running[name])
        started = utcnow()
        self._running[name] = started
        return job, started

    async def run(self, name: str, trigger: Trigger) -> JobResult:
        """Run a job now, record its state and deliver its output."""
        job, started = self._claim(name)
        return await self._execute(job, trigger, started)

    def start_background(self, name: str, trigger: Trigger) -> asyncio.Task:
        """Claim the job synchronously (so a double trigger fails fast), run it in a task."""
        job, started = self._claim(name)
        task = asyncio.create_task(self._execute(job, trigger, started))
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    async def drain(self) -> None:
        """Wait for background runs (tests and shutdown)."""
        while self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)

    async def _execute(self, job: _JobDef, trigger: Trigger, started: datetime) -> JobResult:
        t0 = time.monotonic()
        try:
            await _save_state(
                job.name,
                last_status="running",
                last_run_at=started,
                last_trigger=trigger,
                last_error=None,
            )
            logger.info(f"Running job '{job.name}' (trigger: {trigger})")
            error = None
            try:
                result = await job.func() or JobResult()
                if not result.ok:
                    error = (result.text or "the job reported a failure")[:2000]
            except Exception as e:
                logger.exception(f"Job '{job.name}' failed")
                result = JobResult(text=None, ok=False)
                error = f"{type(e).__name__}: {e}"[:2000]

            if result.text:
                await send_slack_dm(result.text)
            await _save_state(
                job.name,
                last_status="ok" if error is None else "error",
                last_duration_ms=int((time.monotonic() - t0) * 1000),
                last_error=error,
                last_output=result.text[:MAX_OUTPUT_CHARS] if result.text else None,
            )
            return result
        finally:
            self._running.pop(job.name, None)

    async def set_enabled(self, name: str, enabled: bool) -> None:
        """Pause or resume a job's schedule; manual runs ignore this flag."""
        self.get(name)
        await _save_state(name, enabled=enabled)
        if self.scheduler and self.scheduler.get_job(name):
            if enabled:
                self.scheduler.resume_job(name)
            else:
                self.scheduler.pause_job(name)

    async def list_jobs(self) -> list[JobInfo]:
        states = await _load_states()
        return [self._info(job, states.get(job.name)) for job in self.jobs()]

    async def describe(self, name: str) -> JobInfo:
        job = self.get(name)
        return self._info(job, (await _load_states()).get(name))

    def _info(self, job: _JobDef, state: CronJobState | None) -> JobInfo:
        enabled = state.enabled if state else True
        next_run = None
        if enabled:
            next_run = job.trigger().get_next_fire_time(None, datetime.now(ZoneInfo(job.timezone)))
        running = job.name in self._running
        return JobInfo(
            name=job.name,
            description=job.description,
            cron_expr=job.cron_expr,
            timezone=job.timezone,
            internal=job.internal,
            agent_visible=job.agent_visible,
            enabled=enabled,
            running=running,
            next_run_at=next_run,
            last_run_at=state.last_run_at if state else None,
            last_status="running" if running else (state.last_status if state else None),
            last_duration_ms=state.last_duration_ms if state else None,
            last_error=state.last_error if state else None,
            last_output=state.last_output if state else None,
            last_trigger=state.last_trigger if state else None,
        )


cron_service = CronService(autoload=True)


async def send_slack_dm(text: str) -> None:
    """Send a direct message to the configured Slack user."""
    token = settings.SLACK_BOT_TOKEN
    user_id = getattr(settings, "SLACK_DM_USER_ID", None)
    if not token or not user_id:
        logger.warning("Slack DM skipped: SLACK_BOT_TOKEN or SLACK_DM_USER_ID not configured.")
        return

    client = AsyncWebClient(token=token)
    try:
        await client.chat_postMessage(channel=user_id, text=text)
        logger.info(f"Slack DM sent to {user_id}")
    except Exception as e:
        logger.error(f"Failed to send Slack DM: {e}")
