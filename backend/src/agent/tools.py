"""Tools the agent can call.

Every tool returns (content, artifact):
- content: compact text the model reads.
- artifact: structured data for the UI and history ({summary, output, ...}); the
  runner turns it into tool_result / citation / image stream blocks.

Tools raise ToolError for problems the model should see and can recover from.
"""

import asyncio
import json
import re
import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from langchain.tools import ToolRuntime, tool
from sqlalchemy import select

from src.agent.context import AgentContext
from src.core.database import async_session_factory
from src.models.all_models import DocStatusEnum, Document, StatusEnum, Task
from src.services import task_service
from src.services.cron_service import JobAlreadyRunning, JobInfo, JobNotFound, cron_service
from src.services.image_generation import image_service
from src.services.rag.embeddings import EmbeddingsNotConfigured
from src.services.rag.search import hybrid_search

Status = Literal["TODO", "WORKING", "DONE"]


class ToolError(Exception):
    """An error whose message is safe to show to the model and the user."""


def _local_iso(value: datetime | None, tz: str) -> str | None:
    return value.astimezone(ZoneInfo(tz)).isoformat(timespec="minutes") if value else None


def _task_dict(task: Task, tz: str) -> dict:
    return {
        "id": str(task.id),
        "title": task.title,
        "status": task.status.value,
        "due_date": _local_iso(task.due_date, tz),
    }


def _parse_due(value: str | None, tz: str) -> datetime | None:
    try:
        return task_service.parse_due_date(value, tz)
    except ValueError:
        raise ToolError(f"due_date '{value}' is not ISO-8601 (e.g. 2026-10-10T09:00)")


def _parse_task_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ToolError(f"task_id '{value}' is not a valid id; use an id from list_tasks")


def _parse_document_ids(values: list[str] | None) -> list[uuid.UUID] | None:
    if not values:
        return None
    try:
        return [uuid.UUID(v) for v in values]
    except ValueError:
        raise ToolError("document_ids must be ids returned by list_documents")


def _hit_label(hit: dict) -> str:
    parts = [hit["source_name"]]
    if hit["page"] is not None:
        parts.append(f"p.{hit['page']}")
    if hit["heading_path"]:
        parts.append(hit["heading_path"])
    return " · ".join(parts)


@tool(response_format="content_and_artifact")
async def search_documents(
    query: str,
    runtime: ToolRuntime[AgentContext],
    k: int = 5,
    document_ids: list[str] | None = None,
):
    """Search the user's uploaded documents for passages relevant to the query.

    Use this whenever the user asks about the content of their documents, notes or
    files. Pass document_ids (from list_documents) to search only specific documents.
    Cite the returned sources in your answer.
    """
    k = max(1, min(k, 10))
    try:
        results = await hybrid_search(
            runtime.context.user_id, query, k, _parse_document_ids(document_ids)
        )
    except EmbeddingsNotConfigured:
        raise ToolError("Document search is not configured (no embedding API key).")

    hits = [r.as_citation() for r in results]
    summary = f"{len(hits)} passage{'s' if len(hits) != 1 else ''} found"
    if not hits:
        return (
            "No passages in the user's documents match this query.",
            {"summary": summary, "output": []},
        )

    content = "\n\n".join(
        f"[{i}] {_hit_label(h)} (score {h['score']}):\n{h['chunk_text']}"
        for i, h in enumerate(hits, 1)
    )
    return content, {"summary": summary, "output": hits, "citations": hits}


@tool(response_format="content_and_artifact")
async def list_documents(runtime: ToolRuntime[AgentContext]):
    """List the documents in the user's knowledge base, newest first.

    Use this to answer what documents the user has, or to find the id of a named
    document before searching only within it.
    """
    async with async_session_factory() as db:
        docs = (
            await db.scalars(
                select(Document)
                .where(Document.user_id == runtime.context.user_id)
                .order_by(Document.created_at.desc())
                .limit(100)
            )
        ).all()
        data = [
            {
                "id": str(d.id),
                "name": d.filename,
                "status": d.status.value,
                "chunks": d.chunk_count,
                **({"url": d.source_url} if d.source_url else {}),
            }
            for d in docs
        ]
    ready = sum(d["status"] == DocStatusEnum.READY.value for d in data)
    summary = f"{len(data)} document{'s' if len(data) != 1 else ''} ({ready} searchable)"
    if not data:
        return "The user has no documents yet.", {"summary": summary, "output": []}
    return json.dumps(data), {"summary": summary, "output": data}


@tool(response_format="content_and_artifact")
async def create_task(
    title: str,
    runtime: ToolRuntime[AgentContext],
    description: str | None = None,
    due_date: str | None = None,
):
    """Create a task on the user's board.

    Only call this when the user asks to add a task, to-do or reminder.
    due_date is ISO-8601 in the user's local time (e.g. 2026-10-10T09:00), or omitted.
    """
    if not title.strip():
        raise ToolError("title must not be empty")
    tz = runtime.context.timezone
    due = _parse_due(due_date, tz)
    async with async_session_factory() as db:
        task = await task_service.create_task(
            db, runtime.context.user_id, title.strip(), description, due
        )
        data = _task_dict(task, tz)
    when = f" due {data['due_date']}" if data["due_date"] else ""
    return json.dumps(data), {"summary": f"Created '{data['title']}'{when}", "output": data}


@tool(response_format="content_and_artifact")
async def list_tasks(
    runtime: ToolRuntime[AgentContext],
    status: Status | None = None,
    overdue_only: bool = False,
    limit: int = 20,
):
    """List the user's tasks, soonest due first.

    Filter by status, or set overdue_only to get tasks past their due date that are
    not done. Use the returned ids for update_task.
    """
    tz = runtime.context.timezone
    async with async_session_factory() as db:
        tasks = await task_service.list_tasks(
            db,
            runtime.context.user_id,
            status=StatusEnum(status) if status else None,
            overdue_only=overdue_only,
            limit=max(1, min(limit, 50)),
        )
        data = [_task_dict(t, tz) for t in tasks]
    label = "overdue task" if overdue_only else "task"
    summary = f"{len(data)} {label}{'s' if len(data) != 1 else ''}"
    return json.dumps(data), {"summary": summary, "output": data}


@tool(response_format="content_and_artifact")
async def update_task(
    task_id: str,
    runtime: ToolRuntime[AgentContext],
    status: Status | None = None,
    due_date: str | None = None,
    title: str | None = None,
):
    """Update one of the user's tasks: change its status, due date or title.

    task_id must come from list_tasks or create_task; never guess it.
    due_date is ISO-8601 in the user's local time.
    """
    if status is None and due_date is None and not title:
        raise ToolError("nothing to update; pass status, due_date or title")
    tz = runtime.context.timezone
    task_uuid = _parse_task_id(task_id)
    due = _parse_due(due_date, tz)
    async with async_session_factory() as db:
        task = await task_service.get_task(db, runtime.context.user_id, task_uuid)
        if task is None:
            raise ToolError(f"no task with id {task_id}; call list_tasks to find it")
        task = await task_service.update_task(
            db,
            task,
            title=title,
            status=StatusEnum(status) if status else None,
            due_date=due,
        )
        data = _task_dict(task, tz)

    changes = []
    if status:
        changes.append(f"status {status}")
    if due:
        changes.append(f"due {data['due_date']}")
    if title:
        changes.append("title")
    summary = f"Updated '{data['title']}': {', '.join(changes)}"
    return json.dumps(data), {"summary": summary, "output": data}


@tool(response_format="content_and_artifact")
async def generate_image(prompt: str):
    """Generate an image from a text prompt.

    Use this when the user asks for a picture, image, diagram, or visual
    representation of something. The image is shown to the user automatically.
    """
    url = await image_service.generate_image(prompt)
    if not url:
        raise ToolError("image generation failed")
    # The URL can be a multi-megabyte data URL, so it never goes to the model or tool output.
    return (
        "The image was generated and is already displayed to the user.",
        {
            "summary": "Generated an image",
            "output": {"alt": prompt},
            "image": {"url": url, "alt": prompt},
        },
    )


# How long run_scheduled_job waits for the job before replying "still running".
JOB_WAIT_SECONDS = 90.0


_SLACK_LINK = re.compile(r"<(https?://[^|>\s]+)\|([^>]+)>")
_SLACK_BOLD = re.compile(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])")


def slack_to_markdown(text: str) -> str:
    """Job output is Slack mrkdwn; chat clients render standard Markdown."""

    def link(m: re.Match) -> str:
        label = m.group(2).replace("[", "\\[").replace("]", "\\]")
        return f"[{label}]({m.group(1)})"

    text = _SLACK_LINK.sub(link, text)
    text = _SLACK_BOLD.sub(r"**\1**", text)
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _visible_job(name: str):
    try:
        job = cron_service.get(name)
    except JobNotFound:
        job = None
    if job is None or not job.agent_visible:
        raise ToolError(f"no scheduled job named '{name}'; call list_scheduled_jobs")
    return job


def _job_dict(info: JobInfo, tz: str) -> dict:
    data = {
        "name": info.name,
        "description": info.description,
        "schedule": f"{info.cron_expr} ({info.timezone})",
        "enabled": info.enabled,
        "next_run": _local_iso(info.next_run_at, tz),
        "last_run": _local_iso(info.last_run_at, tz),
        "last_status": info.last_status,
    }
    if info.last_error:
        data["last_error"] = info.last_error
    return data


@tool(response_format="content_and_artifact")
async def list_scheduled_jobs(runtime: ToolRuntime[AgentContext]):
    """List the user's scheduled jobs (daily news, task digest, reminders, crypto prices...).

    Shows each job's schedule, whether it is paused, its next run and how its last run
    went. Use the returned names for run_scheduled_job and set_scheduled_job_enabled.
    """
    tz = runtime.context.timezone
    jobs = [_job_dict(j, tz) for j in await cron_service.list_jobs() if j.agent_visible]
    summary = f"{len(jobs)} scheduled job{'s' if len(jobs) != 1 else ''}"
    return json.dumps(jobs), {"summary": summary, "output": jobs}


@tool(response_format="content_and_artifact")
async def run_scheduled_job(name: str, runtime: ToolRuntime[AgentContext]):
    """Run a scheduled job right now and return its output, e.g. "get me the news now".

    The output is also sent to the user's Slack DM. Show the returned text to the user
    as-is (it is already formatted); do not summarize it away.
    """
    _visible_job(name)
    try:
        task = cron_service.start_background(name, "chat")
    except JobAlreadyRunning as e:
        raise ToolError(str(e))
    try:
        result = await asyncio.wait_for(asyncio.shield(task), JOB_WAIT_SECONDS)
    except TimeoutError:
        message = f"'{name}' is still running; its output will arrive in Slack when done."
        return message, {"summary": f"Started {name} (still running)", "output": None}

    if not result.ok:
        info = await cron_service.describe(name)
        detail = info.last_error or result.text or "unknown error"
        raise ToolError(f"'{name}' failed: {detail}")
    text = slack_to_markdown(result.text) if result.text else f"'{name}' ran with no output."
    return text, {"summary": f"Ran {name}", "output": {"text": text}}


@tool(response_format="content_and_artifact")
async def set_scheduled_job_enabled(name: str, enabled: bool, runtime: ToolRuntime[AgentContext]):
    """Pause (enabled=false) or resume (enabled=true) a scheduled job's schedule.

    Confirm with the user before pausing. Paused jobs can still be run manually.
    """
    _visible_job(name)
    await cron_service.set_enabled(name, enabled)
    data = _job_dict(await cron_service.describe(name), runtime.context.timezone)
    summary = f"{'Resumed' if enabled else 'Paused'} {name}"
    return json.dumps(data), {"summary": summary, "output": data}


TOOLS = [
    search_documents,
    list_documents,
    create_task,
    list_tasks,
    update_task,
    generate_image,
    list_scheduled_jobs,
    run_scheduled_job,
    set_scheduled_job_enabled,
]

# Per-tool timeouts in seconds; image generation and job runs are much slower than DB tools.
TOOL_TIMEOUTS = {"generate_image": 120.0, "run_scheduled_job": JOB_WAIT_SECONDS + 10}
DEFAULT_TOOL_TIMEOUT = 20.0
