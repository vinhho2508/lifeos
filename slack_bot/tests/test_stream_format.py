import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stream_format import deltas_to_text


def ndjson(*events) -> str:
    return "".join(json.dumps(e) + "\n" for e in events)


def test_tool_steps_show_summary_not_output():
    raw = ndjson(
        {"type": "tool_call", "id": "c1", "name": "list_tasks", "input": {}},
        {
            "type": "tool_result",
            "id": "c1",
            "name": "list_tasks",
            "status": "ok",
            "summary": "3 tasks",
            "output": [{"id": "secret-id", "title": "x"}],
        },
        {"type": "text", "delta": "You have "},
        {"type": "text", "delta": "3 tasks."},
        {"type": "done", "stop_reason": "end_turn"},
    )

    text = deltas_to_text(raw)

    assert text == "🔧 Listed tasks: 3 tasks\nYou have 3 tasks."
    assert "secret-id" not in text


def test_running_tool_and_partial_line():
    raw = ndjson(
        {"type": "tool_call", "id": "c1", "name": "search_documents", "input": {}}
    )
    raw += '{"type": "tool_res'  # partial line still arriving

    assert deltas_to_text(raw) == "⏳ Searched documents…"


def test_error_result_and_error_event():
    raw = ndjson(
        {"type": "tool_call", "id": "c1", "name": "update_task", "input": {}},
        {
            "type": "tool_result",
            "id": "c1",
            "status": "error",
            "summary": "no task with id x",
        },
        {
            "type": "error",
            "message": "The assistant failed (RateLimitError). Please try again.",
        },
    )

    assert deltas_to_text(raw) == (
        "⚠️ Updated task: no task with id x\n\n"
        "⚠️ The assistant failed (RateLimitError). Please try again."
    )


def test_artifact_shows_link_and_markdown_preview():
    raw = ndjson(
        {"type": "tool_call", "id": "c1", "name": "create_artifact", "input": {}},
        {
            "type": "tool_result",
            "id": "c1",
            "status": "ok",
            "summary": "Created 'Q&A <plan>' (v1)",
        },
        {
            "type": "artifact",
            "id": "a1",
            "version": 1,
            "title": "Q&A <plan>",
            "artifact_type": "markdown",
            "url": "https://lifeos.test/artifacts/a1?v=1",
            "preview": "# Plan\n\n" + "\n".join(f"- step {i}" for i in range(1, 9)),
        },
        {"type": "text", "delta": "Here it is."},
    )

    assert deltas_to_text(raw) == (
        "🔧 Created artifact: Created 'Q&A <plan>' (v1)\n\n"
        "📄 <https://lifeos.test/artifacts/a1?v=1|Q&amp;A &lt;plan&gt; (v1)>\n"
        "> # Plan\n> - step 1\n> - step 2\n> - step 3\n> - step 4\n> - step 5\n> …\n"
        "Here it is."
    )


def test_html_artifact_has_link_only():
    raw = ndjson(
        {
            "type": "artifact",
            "id": "a1",
            "version": 2,
            "title": "Chart",
            "artifact_type": "html",
            "url": "https://lifeos.test/artifacts/a1?v=2",
        },
    )
    assert deltas_to_text(raw) == "📄 <https://lifeos.test/artifacts/a1?v=2|Chart (v2)>"


def test_subagent_steps_collapse_into_the_delegate_line():
    raw = ndjson(
        {"type": "tool_call", "id": "d1", "name": "delegate_task", "input": {"brief": "b"}},
        {"type": "tool_call", "id": "s1", "name": "fetch_url", "parent_id": "d1"},
        {
            "type": "tool_result",
            "id": "s1",
            "name": "fetch_url",
            "status": "ok",
            "summary": "Read Example",
            "parent_id": "d1",
        },
    )
    assert deltas_to_text(raw) == "⏳ Ran subtask…"

    raw += ndjson(
        {
            "type": "tool_result",
            "id": "d1",
            "name": "delegate_task",
            "status": "ok",
            "summary": "Done in 2 steps · 1 tool call",
        },
    )
    assert deltas_to_text(raw) == "🔧 Ran subtask: Done in 2 steps · 1 tool call"


def test_plan_shows_as_checklist_and_narration_ends_its_line():
    raw = ndjson(
        {
            "type": "plan",
            "items": [
                {"id": "1", "content": "Find notes", "status": "in_progress"},
                {"id": "2", "content": "Summarize", "status": "pending"},
            ],
        },
        {"type": "text", "delta": "Searching your notes."},
        {"type": "segment_end", "kind": "narration", "plan_item_id": "1"},
        {"type": "tool_call", "id": "c1", "name": "search_documents", "input": {}},
        {
            "type": "tool_result",
            "id": "c1",
            "name": "search_documents",
            "status": "ok",
            "summary": "2 passages found",
            "output": [],
        },
        {
            "type": "plan",
            "items": [
                {"id": "1", "content": "Find notes", "status": "completed"},
                {"id": "2", "content": "Summarize", "status": "completed"},
            ],
        },
        {"type": "text", "delta": "Here is the summary."},
    )

    text = deltas_to_text(raw)

    assert text.startswith("☑ Find notes\n☑ Summarize\n\n")
    assert "Searching your notes.\n🔧 Searched documents: 2 passages found" in text
    assert text.endswith("Here is the summary.")
