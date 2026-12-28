"""Execution visibility: plan events, narration, step stamping, reasoning, stop
(specs/006-execution-visibility)."""

import asyncio
import uuid

from langchain_core.messages import AIMessage, ToolMessage

from src.agent import runner
from src.agent.history import assistant_blocks_to_messages
from src.agent.plan import PlanTracker, plan_line
from src.agent.runner import _content_deltas, start_run, stop_run
from src.models.all_models import PlatformEnum
from src.providers.anthropic import AnthropicProvider
from src.providers.gemini import GeminiProvider
from src.providers.openai import OpenAIProvider
from src.services import task_service
from tests.agent_helpers import assistant_messages, run_turn, use_script


def todos(*statuses: str, items=("Check tasks", "Write summary")) -> dict:
    return {
        "name": "write_todos",
        "args": {
            "todos": [{"content": c, "status": s} for c, s in zip(items, statuses, strict=True)]
        },
        "id": f"plan_{uuid.uuid4().hex[:6]}",
    }


def plan_script():
    return [
        AIMessage(
            content="Checking your tasks first.",
            tool_calls=[
                todos("in_progress", "pending"),
                {"name": "list_tasks", "args": {}, "id": "c1"},
            ],
        ),
        AIMessage(content="", tool_calls=[todos("completed", "completed")]),
        AIMessage(content="You have no tasks."),
    ]


# ---------------------------------------------------------------------------
# Stream
# ---------------------------------------------------------------------------


async def test_plan_is_streamed_as_plan_events_not_tool_steps(owner, monkeypatch):
    use_script(monkeypatch, *plan_script())

    events = await run_turn(owner, "catch me up")

    assert all(e.get("name") != "write_todos" for e in events)
    plans = [e for e in events if e["type"] == "plan"]
    assert [[i["status"] for i in p["items"]] for p in plans] == [
        ["in_progress", "pending"],
        ["completed", "completed"],
    ]
    assert [i["id"] for i in plans[0]["items"]] == ["1", "2"]


async def test_steps_and_narration_are_filed_under_the_active_item(owner, monkeypatch):
    use_script(monkeypatch, *plan_script())

    events = await run_turn(owner, "catch me up")

    kinds = [e["type"] for e in events]
    # The plan comes first, then the narration is closed, then the step runs.
    assert kinds.index("plan") < kinds.index("segment_end") < kinds.index("tool_call")
    segment = next(e for e in events if e["type"] == "segment_end")
    assert segment == {"type": "segment_end", "kind": "narration", "plan_item_id": "1"}
    call = next(e for e in events if e["type"] == "tool_call")
    result = next(e for e in events if e["type"] == "tool_result")
    assert call["plan_item_id"] == result["plan_item_id"] == "1"


async def test_turn_is_stored_with_plan_and_narration_blocks(owner, monkeypatch):
    use_script(monkeypatch, *plan_script())

    await run_turn(owner, "catch me up")

    [message] = await assistant_messages(owner)
    blocks = message.content
    assert [b["type"] for b in blocks] == ["plan", "narration", "tool_call", "tool_result", "text"]
    assert [i["status"] for i in blocks[0]["items"]] == ["completed", "completed"]
    assert blocks[1] == {
        "type": "narration",
        "text": "Checking your tasks first.",
        "plan_item_id": "1",
    }
    assert blocks[2]["plan_item_id"] == "1"
    # The message text is the answer only, without the narration.
    assert message.text == "You have no tasks."


async def test_turn_without_plan_is_unchanged(owner, monkeypatch):
    use_script(
        monkeypatch,
        AIMessage(content="", tool_calls=[{"name": "list_tasks", "args": {}, "id": "c1"}]),
        AIMessage(content="Nothing due."),
    )

    events = await run_turn(owner, "what's due?")

    assert [e["type"] for e in events][:2] == ["tool_call", "tool_result"]
    assert "plan_item_id" not in events[0]
    assert not any(e["type"] in ("plan", "segment_end") for e in events)


async def test_plan_is_replayed_on_the_next_turn(owner, monkeypatch):
    use_script(monkeypatch, *plan_script())
    await run_turn(owner, "catch me up")

    model = use_script(monkeypatch, AIMessage(content="Sure."))
    await run_turn(owner, "what did you check?")

    replayed = model.calls[0]
    ai_texts = [m.content for m in replayed if isinstance(m, AIMessage) and m.content]
    assert "Checking your tasks first." in ai_texts
    assert ai_texts[-1].startswith("Plan: ☑ Check tasks · ☑ Write summary\n\nYou have no tasks.")
    # The plan tool is never replayed as a call.
    assert all(c["name"] != "write_todos" for m in replayed for c in getattr(m, "tool_calls", []))


# ---------------------------------------------------------------------------
# Plan tracker and history
# ---------------------------------------------------------------------------


def test_plan_ids_stay_stable_and_new_items_get_new_ids():
    plan = PlanTracker()
    plan.update_from_call(todos("in_progress", "pending")["args"])
    event = plan.update_from_call(
        todos("completed", "in_progress", "pending", items=("Check tasks", "Search", "Write"))[
            "args"
        ]
    )
    assert [(i["id"], i["content"]) for i in event["items"]] == [
        ("1", "Check tasks"),
        ("3", "Search"),
        ("4", "Write"),
    ]
    assert plan.active_id == "3"


def test_completed_items_dropped_by_a_rewrite_are_kept():
    plan = PlanTracker()
    plan.update_from_call(todos("in_progress", "pending")["args"])
    plan.update_from_call(todos("completed", "in_progress")["args"])
    event = plan.update_from_call({"todos": [{"content": "Write summary", "status": "completed"}]})
    assert [(i["id"], i["status"]) for i in event["items"]] == [
        ("1", "completed"),
        ("2", "completed"),
    ]
    # The step that finished the plan is filed under the item it completed.
    assert plan.active_id is None
    assert plan.step_item_id(updated_this_step=True) == "2"
    assert plan.step_item_id(updated_this_step=False) is None


def test_parallel_or_malformed_plans_do_not_stamp():
    plan = PlanTracker()
    plan.update_from_call(todos("in_progress", "in_progress")["args"])
    assert plan.active_id is None
    assert plan.update_from_call({"todos": [{"content": "x", "status": "doing"}]}) is None
    assert plan.update_from_call({"todos": "nope"}) is None


def test_plan_line_marks_unfinished_items():
    items = [
        {"content": "A", "status": "completed"},
        {"content": "B", "status": "in_progress"},
        {"content": "C", "status": "pending"},
    ]
    assert plan_line(items) == "Plan: ☑ A · ◐ B (not done) · ☐ C (not done)"


def test_unfinished_turn_replays_plan_as_its_own_message():
    blocks = [
        {"type": "plan", "items": [{"id": "1", "content": "A", "status": "in_progress"}]},
        {"type": "tool_call", "id": "c1", "name": "list_tasks", "input": {}},
        {"type": "tool_result", "id": "c1", "name": "list_tasks", "status": "ok", "output": []},
    ]
    messages = assistant_blocks_to_messages(blocks)
    assert isinstance(messages[1], ToolMessage)
    assert messages[-1].content == "Plan: ◐ A (not done)"


# ---------------------------------------------------------------------------
# Reasoning
# ---------------------------------------------------------------------------


def test_reasoning_deltas_from_each_provider_format():
    openai = [
        {"type": "reasoning", "summary": [{"index": 0, "type": "summary_text", "text": "Hm"}]},
        {"type": "reasoning", "summary": [{"index": 1, "type": "summary_text", "text": ""}]},
    ]
    assert _content_deltas(openai) == [
        {"type": "thinking", "delta": "Hm"},
        {"type": "thinking", "delta": "\n\n"},
    ]
    anthropic = [{"type": "thinking", "thinking": "Let me see", "index": 0}]
    assert _content_deltas(anthropic) == [{"type": "thinking", "delta": "Let me see"}]
    # An empty first summary part (a new reasoning item) adds nothing.
    empty = [{"type": "reasoning", "summary": [{"index": 0, "type": "summary_text", "text": ""}]}]
    assert _content_deltas(empty) == []


def test_providers_turn_reasoning_on_only_for_models_that_can_reason(monkeypatch):
    from src.core.database import settings

    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setattr(settings, key, "test-key")
    openai = OpenAIProvider("gpt-5.4-nano").get_langchain_llm(reasoning_level="medium")
    assert openai.reasoning == {"effort": "medium", "summary": "auto"}
    assert OpenAIProvider("gpt-5.4-nano").get_langchain_llm(reasoning_level="off").reasoning is None

    claude = AnthropicProvider("claude-sonnet-4-20250514").get_langchain_llm(reasoning_level="low")
    assert claude.thinking == {"type": "enabled", "budget_tokens": 1024}
    assert claude.max_tokens > 1024
    old = AnthropicProvider("claude-3-haiku-20240307").get_langchain_llm(reasoning_level="high")
    assert old.thinking is None

    gemini = GeminiProvider("gemini-2.5-flash").get_langchain_llm(reasoning_level="high")
    assert gemini.thinking_budget == 12000 and gemini.include_thoughts is True
    flash2 = GeminiProvider("gemini-2.0-flash").get_langchain_llm(reasoning_level="high")
    assert not flash2.include_thoughts


async def test_reasoning_level_setting_is_validated(client, auth_headers):
    got = (await client.get("/settings", headers=auth_headers)).json()
    assert got["settings"]["reasoning_level"] == "low"
    assert "gpt-5.4-nano" in got["reasoning_models"]["openai"]

    ok = await client.put("/settings", json={"reasoning_level": "high"}, headers=auth_headers)
    assert ok.status_code == 200
    assert ok.json()["settings"]["reasoning_level"] == "high"

    bad = await client.put("/settings", json={"reasoning_level": "max"}, headers=auth_headers)
    assert bad.status_code == 422


# ---------------------------------------------------------------------------
# Stop
# ---------------------------------------------------------------------------


async def test_stop_ends_the_run_and_keeps_finished_steps(owner, monkeypatch):
    started = asyncio.Event()

    async def slow_list(*args, **kwargs):
        started.set()
        await asyncio.sleep(30)
        return []

    monkeypatch.setattr(task_service, "list_tasks", slow_list)
    use_script(
        monkeypatch,
        AIMessage(content="Looking.", tool_calls=[{"name": "list_tasks", "args": {}, "id": "c1"}]),
        AIMessage(content="never reached"),
    )

    run = await start_run(owner.id, "what's due?", PlatformEnum.WEB)
    await asyncio.wait_for(started.wait(), timeout=5)
    assert not stop_run(uuid.uuid4(), run.conversation_id)  # someone else's run
    assert stop_run(owner.id, run.conversation_id)
    events = [e async for e in run.events()]

    assert events[-1]["type"] == "done"
    assert events[-1]["stop_reason"] == "stopped"
    assert run.conversation_id not in runner._active_runs
    [message] = await assistant_messages(owner)
    assert [b["type"] for b in message.content] == ["narration", "tool_call"]


async def test_stop_endpoint_404s_without_a_run(client, auth_headers):
    created = (await client.post("/chat/conversations", headers=auth_headers)).json()
    response = await client.post(f"/chat/conversations/{created['id']}/stop", headers=auth_headers)
    assert response.status_code == 404
