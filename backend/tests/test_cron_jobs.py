import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

from src.core.database import async_session_factory
from src.models.all_models import CronJobState
from src.services import cron_service as cron_module
from src.services.cron_service import (
    CronService,
    JobAlreadyRunning,
    JobResult,
    _JobDef,
    cron_service,
)
from tests.agent_helpers import call, run_turn, use_script


def job_call(tool: str, **args) -> AIMessage:
    """Like agent_helpers.call, for tools whose argument is itself called `name`."""
    return AIMessage(content="", tool_calls=[{"name": tool, "args": args, "id": "c1"}])


@pytest.fixture
def dms(monkeypatch) -> list[str]:
    sent: list[str] = []

    async def fake_dm(text: str) -> None:
        sent.append(text)

    monkeypatch.setattr(cron_module, "send_slack_dm", fake_dm)
    return sent


async def _state(name: str) -> CronJobState | None:
    async with async_session_factory() as db:
        return await db.get(CronJobState, name)


def _service() -> CronService:
    service = CronService()

    @service.register("0 7 * * *", name="news", tz="Asia/Ho_Chi_Minh")
    async def news() -> JobResult:
        """Morning news.

        Longer details that are not part of the description.
        """
        return JobResult("the news")

    @service.register("0 * * * *", name="broken")
    async def broken() -> JobResult:
        raise RuntimeError("kaboom")

    @service.register("0 * * * *", name="quiet")
    async def quiet() -> None:
        return None

    return service


async def test_run_records_state_and_delivers_output(dms):
    service = _service()

    result = await service.run("news", "ui")

    assert result.text == "the news"
    assert dms == ["the news"]
    state = await _state("news")
    assert state.last_status == "ok" and state.last_trigger == "ui"
    assert state.last_output == "the news" and state.last_error is None
    assert state.last_duration_ms is not None and state.last_run_at is not None


async def test_failing_job_is_recorded_as_error_without_a_dm(dms):
    service = _service()

    result = await service.run("broken", "schedule")

    assert not result.ok
    assert dms == []
    state = await _state("broken")
    assert state.last_status == "error" and state.last_error == "RuntimeError: kaboom"


async def test_job_without_output_sends_nothing(dms):
    await _service().run("quiet", "schedule")
    assert dms == []
    assert (await _state("quiet")).last_status == "ok"


async def test_a_running_job_cannot_be_started_twice(dms):
    service = CronService()
    release = asyncio.Event()

    @service.register("0 * * * *", name="slow")
    async def slow() -> JobResult:
        await release.wait()
        return JobResult("done")

    task = service.start_background("slow", "ui")
    with pytest.raises(JobAlreadyRunning):
        service.start_background("slow", "chat")
    assert (await service.describe("slow")).running

    release.set()
    await task
    assert not (await service.describe("slow")).running
    service.start_background("slow", "ui")  # free again
    await service.drain()


async def test_pause_persists_and_hides_next_run_but_manual_runs_still_work(dms):
    service = _service()

    await service.set_enabled("news", False)
    info = await service.describe("news")
    assert not info.enabled and info.next_run_at is None

    await service.run("news", "ui")
    assert dms == ["the news"]

    await service.set_enabled("news", True)
    info = await service.describe("news")
    assert info.enabled and info.next_run_at is not None


async def test_job_info_uses_job_timezone_and_first_docstring_paragraph():
    service = _service()

    info = await service.describe("news")

    assert info.description == "Morning news."
    assert info.timezone == "Asia/Ho_Chi_Minh"
    assert info.next_run_at.utcoffset() == timedelta(hours=7)
    assert (info.next_run_at.hour, info.next_run_at.minute) == (7, 0)


async def test_start_resets_interrupted_runs_and_applies_pause(dms):
    service = _service()
    await cron_module._save_state("news", last_status="running", enabled=False)

    await service.start()
    try:
        state = await _state("news")
        assert state.last_status == "error" and state.last_error == "interrupted by restart"
        assert service.scheduler.get_job("news").next_run_time is None  # paused
        assert service.scheduler.get_job("quiet").next_run_time is not None
    finally:
        service.scheduler.shutdown(wait=False)


async def test_every_registered_job_returns_a_result_shape():
    names = {job.name for job in cron_service.jobs()}
    assert {"daily_news_digest", "daily_task_digest", "hourly_task_reminder"} <= names
    hidden = {job.name for job in cron_service.jobs() if not job.agent_visible}
    assert hidden == {"prune_agent_checkpoints", "prune_artifact_versions", "rag_digest_sweep"}


# --- REST API -------------------------------------------------------------------


@pytest.fixture
def test_job(monkeypatch):
    """Register a fast fake job on the global service for API and agent tests."""
    cron_service.jobs()  # load the real jobs first

    async def ping() -> JobResult:
        """Says pong."""
        return JobResult("pong")

    monkeypatch.setitem(
        cron_service._jobs, "ping", _JobDef(func=ping, cron_expr="0 7 * * *", name="ping")
    )
    return "ping"


async def test_cron_jobs_api_requires_auth(client):
    assert (await client.get("/cron-jobs/")).status_code == 401


async def test_list_run_and_pause_via_api(client, auth_headers, test_job, dms):
    listed = (await client.get("/cron-jobs/", headers=auth_headers)).json()
    ping = next(j for j in listed if j["name"] == "ping")
    assert ping["description"] == "Says pong." and ping["enabled"] is True
    assert ping["next_run_at"] is not None

    response = await client.post("/cron-jobs/ping/run", headers=auth_headers)
    assert response.status_code == 202 and response.json()["running"] is True
    await cron_service.drain()
    assert dms == ["pong"]

    listed = (await client.get("/cron-jobs/", headers=auth_headers)).json()
    ping = next(j for j in listed if j["name"] == "ping")
    assert ping["last_status"] == "ok" and ping["last_output"] == "pong"
    assert ping["last_trigger"] == "ui"

    response = await client.patch("/cron-jobs/ping", json={"enabled": False}, headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["enabled"] is False and response.json()["next_run_at"] is None


async def test_run_conflicts_and_unknown_jobs(client, auth_headers, monkeypatch):
    cron_service.jobs()
    release = asyncio.Event()

    async def slow() -> JobResult:
        await release.wait()
        return JobResult(None)

    monkeypatch.setitem(
        cron_service._jobs, "slow", _JobDef(func=slow, cron_expr="0 7 * * *", name="slow")
    )

    assert (await client.post("/cron-jobs/slow/run", headers=auth_headers)).status_code == 202
    assert (await client.post("/cron-jobs/slow/run", headers=auth_headers)).status_code == 409
    release.set()
    await cron_service.drain()

    assert (await client.post("/cron-jobs/nope/run", headers=auth_headers)).status_code == 404
    response = await client.patch("/cron-jobs/nope", json={"enabled": False}, headers=auth_headers)
    assert response.status_code == 404


# --- Chat agent tools -----------------------------------------------------------


async def test_agent_lists_jobs_without_internal_ones(owner, monkeypatch, test_job):
    use_script(monkeypatch, call("list_scheduled_jobs", "c1"), AIMessage(content="Here."))

    events = await run_turn(owner, "what jobs do I have?")

    result = next(e for e in events if e["type"] == "tool_result")
    names = {job["name"] for job in result["output"]}
    assert "ping" in names and "daily_news_digest" in names
    assert "rag_digest_sweep" not in names and "prune_agent_checkpoints" not in names


async def test_agent_runs_a_job_and_gets_its_output(owner, monkeypatch, test_job, dms):
    model = use_script(
        monkeypatch, job_call("run_scheduled_job", name="ping"), AIMessage(content="pong!")
    )

    events = await run_turn(owner, "run ping now")

    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] != "error" and result["output"] == {"text": "pong"}
    assert model.calls[1][-1].content == "pong"  # the model sees the output
    assert dms == ["pong"]  # and a copy goes to Slack
    assert (await _state("ping")).last_trigger == "chat"


async def test_agent_cannot_run_hidden_jobs(owner, monkeypatch, dms):
    use_script(
        monkeypatch,
        job_call("run_scheduled_job", name="rag_digest_sweep"),
        AIMessage(content="Can't."),
    )

    events = await run_turn(owner, "run the sweep")

    result = next(e for e in events if e["type"] == "tool_result")
    assert result["status"] == "error" and "no scheduled job named" in result["summary"]
    assert await _state("rag_digest_sweep") is None


async def test_agent_pauses_a_job(owner, monkeypatch, test_job):
    use_script(
        monkeypatch,
        job_call("set_scheduled_job_enabled", name="ping", enabled=False),
        AIMessage(content="Paused."),
    )

    await run_turn(owner, "pause ping")

    assert (await _state("ping")).enabled is False


async def test_hourly_reminder_returns_combined_text_and_marks_tasks(owner):
    from src.services import task_service
    from src.services.cron_jobs import hourly_task_reminder

    async with async_session_factory() as db:
        past = datetime.now(UTC) - timedelta(hours=1)
        await task_service.create_task(db, owner.id, "Pay rent", due_date=past)
        await task_service.create_task(db, owner.id, "Call mom", due_date=past)

    first = await hourly_task_reminder()
    second = await hourly_task_reminder()

    assert "*Pay rent*" in first.text and "*Call mom*" in first.text
    assert second.text is None
