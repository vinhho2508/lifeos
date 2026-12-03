"""delegate_task: the main agent hands subtasks to subagents (src/agent/subagent.py).

The scripted model is shared by the main agent and its subagents (they reuse the
run's model), so script steps are numbered across both, in call order.
"""

import uuid

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.agent import tools
from src.agent.history import assistant_blocks_to_messages
from src.agent.subagent import (
    INCOMPLETE_MARK,
    MAX_SUBAGENTS_PER_RUN,
    SUBAGENT_MAX_STEPS,
    SUBAGENT_TOOLS,
)
from src.services import task_service
from tests.agent_helpers import assistant_messages, call, run_turn, text_of, use_script


def _calls(*specs) -> AIMessage:
    """One model step with several (parallel) tool calls: (name, id, args)."""
    return AIMessage(
        content="",
        tool_calls=[{"name": n, "args": a, "id": i} for n, i, a in specs],
    )


def _session():
    from src.core.database import async_session_factory

    return async_session_factory()


def _last_tool_message(messages) -> ToolMessage:
    return next(m for m in reversed(messages) if isinstance(m, ToolMessage))


async def test_delegate_runs_subagent_and_returns_its_report(owner, monkeypatch):
    async with _session() as db:
        await task_service.create_task(db, owner.id, "Renew passport")

    def main_reads_report(messages):
        result = _last_tool_message(messages)
        assert result.name == "delegate_task"
        assert "SUBAGENT-REPORT: 1 open task" in result.content
        return AIMessage(content="You have one open task.")

    model = use_script(
        monkeypatch,
        call("delegate_task", "d1", brief="List the user's open tasks and report them."),
        # subagent
        call("list_tasks", "s1"),
        AIMessage(content="SUBAGENT-REPORT: 1 open task (Renew passport)."),
        # main again
        main_reads_report,
    )

    events = await run_turn(owner, "go through my tasks")

    # The subagent starts fresh: its first input is just the brief.
    sub_first = model.calls[1]
    assert [type(m) for m in sub_first] == [SystemMessage, HumanMessage]
    assert "research subagent" in sub_first[0].content
    assert "open tasks" in sub_first[1].content

    nested = [e for e in events if e.get("parent_id")]
    assert [(e["type"], e["id"]) for e in nested] == [("tool_call", "s1"), ("tool_result", "s1")]
    assert all(e["parent_id"] == "d1" for e in nested)

    top = [(e["type"], e.get("id")) for e in events if not e.get("parent_id")]
    assert top[:2] == [("tool_call", "d1"), ("tool_result", "d1")]
    result = next(e for e in events if e["type"] == "tool_result" and e["id"] == "d1")
    assert result["status"] == "ok"
    assert result["summary"] == "Done in 2 steps · 1 tool call"

    # The subagent's own text never streams into the main reply.
    assert text_of(events) == "You have one open task."
    assert "SUBAGENT-REPORT" not in text_of(events)
    assert events[-1]["steps"] == 2  # main agent steps only

    [message] = await assistant_messages(owner)
    stored = [(b["type"], b["id"], b.get("parent_id")) for b in message.content[:4]]
    assert stored == [
        ("tool_call", "d1", None),
        ("tool_call", "s1", "d1"),
        ("tool_result", "s1", "d1"),
        ("tool_result", "d1", None),
    ]


async def test_parallel_delegates_are_capped_per_run(owner, monkeypatch):
    extra = MAX_SUBAGENTS_PER_RUN + 1
    briefs = [f"brief-{i}" for i in range(extra)]

    def subagent_or_main(messages):
        first = next(m for m in messages if isinstance(m, HumanMessage))
        if first.content in briefs:
            return AIMessage(content=f"report for {first.content}")
        results = [m for m in messages if isinstance(m, ToolMessage)]
        assert len(results) == extra
        return AIMessage(content="Compared.")

    use_script(
        monkeypatch,
        _calls(*[("delegate_task", f"d{i}", {"brief": b}) for i, b in enumerate(briefs)]),
        *[subagent_or_main] * (MAX_SUBAGENTS_PER_RUN + 1),
    )

    events = await run_turn(owner, "compare these four links")

    results = {e["id"]: e for e in events if e["type"] == "tool_result" and not e.get("parent_id")}
    assert len(results) == extra
    errors = [r for r in results.values() if r["status"] == "error"]
    assert len(errors) == 1
    assert "at most 3 subtasks" in errors[0]["summary"]
    reports = sorted(r["output"] for r in results.values() if r["status"] == "ok")
    assert len(reports) == MAX_SUBAGENTS_PER_RUN
    assert all(r.startswith("report for brief-") for r in reports)
    assert text_of(events) == "Compared."


async def test_subagent_step_limit_returns_partial_report(owner, monkeypatch):
    def main_reads_partial(messages):
        result = _last_tool_message(messages)
        assert result.content.startswith(INCOMPLETE_MARK)
        assert "Checked the first list." in result.content
        return AIMessage(content="I only got partway.")

    sub_steps = [
        AIMessage(
            content="Checked the first list.",
            tool_calls=[{"name": "list_tasks", "args": {}, "id": "s0"}],
        )
    ] + [call("list_tasks", f"s{i}") for i in range(1, SUBAGENT_MAX_STEPS)]
    model = use_script(
        monkeypatch,
        call("delegate_task", "d1", brief="Keep listing tasks forever."),
        *sub_steps,
        main_reads_partial,
    )

    events = await run_turn(owner, "dig through everything")

    result = next(e for e in events if e["type"] == "tool_result" and e["id"] == "d1")
    assert result["status"] == "ok"
    assert result["summary"].startswith("Stopped at the step limit")
    assert text_of(events) == "I only got partway."
    # The subagent's last allowed step is told to write its report.
    last_sub_call = model.calls[SUBAGENT_MAX_STEPS]
    assert "This is your last step" in last_sub_call[0].content


async def test_subagent_citations_surface_in_the_main_turn(owner, monkeypatch):
    class FakeHit:
        def as_citation(self):
            return {
                "document_id": str(uuid.uuid4()),
                "source_name": "lease.pdf",
                "chunk_text": "Pets need a 500 deposit.",
                "score": 0.9,
                "page": 3,
                "heading_path": None,
                "ordinal": 0,
            }

    async def fake_search(*args, **kwargs):
        return [FakeHit()]

    monkeypatch.setattr(tools, "hybrid_search", fake_search)
    use_script(
        monkeypatch,
        call("delegate_task", "d1", brief="What does the lease say about pets?"),
        call("search_documents", "s1", query="pets"),
        AIMessage(content="Pets need a 500 deposit (lease.pdf p.3)."),
        AIMessage(content="A 500 deposit."),
    )

    events = await run_turn(owner, "pets?")

    citations = [e for e in events if e["type"] == "citation"]
    assert len(citations) == 1
    assert citations[0]["source_name"] == "lease.pdf"
    assert not citations[0].get("parent_id")


async def test_subagent_cannot_write_or_delegate(owner, monkeypatch):
    names = {t.name for t in SUBAGENT_TOOLS}
    assert "delegate_task" not in names
    assert not names & {
        "create_task",
        "update_task",
        "create_artifact",
        "edit_artifact",
        "rewrite_artifact",
        "run_scheduled_job",
        "set_scheduled_job_enabled",
        "generate_image",
    }

    # Even a hallucinated call never reaches a write tool: it is not bound.
    use_script(
        monkeypatch,
        call("delegate_task", "d1", brief="Add a task."),
        call("create_task", "s1", title="Sneaky"),
        AIMessage(content="I could not add it."),
        AIMessage(content="Done."),
    )

    events = await run_turn(owner, "add a task via a subtask")

    nested = next(e for e in events if e["type"] == "tool_result" and e["id"] == "s1")
    assert nested["status"] == "error"
    async with _session() as db:
        assert await task_service.list_tasks(db, owner.id) == []


def test_history_skips_subagent_steps_and_keeps_more_of_the_report():
    report = "x" * 5000
    blocks = [
        {"type": "tool_call", "id": "d1", "name": "delegate_task", "input": {"brief": "b"}},
        {"type": "tool_call", "id": "s1", "name": "list_tasks", "input": {}, "parent_id": "d1"},
        {
            "type": "tool_result",
            "id": "s1",
            "name": "list_tasks",
            "status": "ok",
            "summary": "0 tasks",
            "output": [],
            "parent_id": "d1",
        },
        {
            "type": "tool_result",
            "id": "d1",
            "name": "delegate_task",
            "status": "ok",
            "summary": "Done",
            "output": report,
        },
        {"type": "text", "text": "Summary."},
    ]

    messages = assistant_blocks_to_messages(blocks)

    assert [type(m) for m in messages] == [AIMessage, ToolMessage, AIMessage]
    assert [c["id"] for c in messages[0].tool_calls] == ["d1"]
    assert messages[1].tool_call_id == "d1"
    assert 4000 <= len(messages[1].content) < 4100
