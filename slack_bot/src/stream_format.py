"""Render the backend's NDJSON chat stream as Slack message text."""

import json

TOOL_LABELS = {
    "search_documents": "Searched documents",
    "create_task": "Created task",
    "list_tasks": "Listed tasks",
    "update_task": "Updated task",
    "generate_image": "Generated image",
    "create_artifact": "Created artifact",
    "edit_artifact": "Edited artifact",
    "rewrite_artifact": "Rewrote artifact",
    "list_artifacts": "Listed artifacts",
    "read_artifact": "Read artifact",
    "fetch_url": "Read web page",
    "delegate_task": "Ran subtask",
}

PLAN_MARKS = {"completed": "☑", "in_progress": "◐", "pending": "☐"}

# Markdown artifacts carry a preview; Slack shows its first lines as a quote.
PREVIEW_LINES = 6


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _artifact_text(event: dict) -> str:
    title = _escape(event.get("title") or "Artifact")
    version = event.get("version")
    label = f"{title} (v{version})" if version else title
    url = event.get("url")
    lines = [f"📄 <{url}|{label}>" if url else f"📄 {label}"]
    preview = [
        line for line in (event.get("preview") or "").splitlines() if line.strip()
    ]
    lines += [f"> {_escape(line)}" for line in preview[:PREVIEW_LINES]]
    if len(preview) > PREVIEW_LINES:
        lines.append("> …")
    return "\n" + "\n".join(lines) + "\n"


def _plan_text(items: list[dict]) -> str:
    lines = [
        f"{PLAN_MARKS.get(item.get('status', ''), '☐')} {_escape(item.get('content', ''))}"
        for item in items
    ]
    return "\n".join(lines) + "\n\n" if lines else ""


def deltas_to_text(raw: str) -> str:
    """Convert the stream received so far into Slack text.

    `raw` is everything read from the response; a trailing partial line is ignored
    until the rest of it arrives. Tool steps show one line with the result summary,
    never the raw tool output. The plan, when the agent wrote one, is a checklist at
    the top that updates as the agent works.
    """
    parts: list[str] = []
    plan: list[dict] = []
    pending_tools: dict[str, str] = {}
    for line in raw.split("\n")[:-1]:  # the last element is "" or a partial line
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = event.get("type")
        if event.get("parent_id"):
            continue  # a subagent's step; its delegate_task line sums it up
        if kind == "text":
            parts.append(event.get("delta", ""))
        elif kind == "plan":
            plan = event.get("items") or []
        elif kind == "segment_end":
            parts.append("\n")  # narration, then this step's tool lines
        elif kind == "image":
            parts.append(
                f"\n🖼️ <{event.get('url', '')}|{event.get('alt') or 'image'}>\n"
            )
        elif kind == "artifact":
            parts.append(_artifact_text(event))
        elif kind == "tool_call":
            pending_tools[event.get("id", "")] = event.get("name", "tool")
        elif kind == "tool_result":
            name = pending_tools.pop(event.get("id", ""), event.get("name", "tool"))
            icon = "🔧" if event.get("status") == "ok" else "⚠️"
            label = TOOL_LABELS.get(name, name)
            parts.append(f"{icon} {label}: {event.get('summary', '')}\n")
        elif kind == "error":
            parts.append(f"\n⚠️ {event.get('message', 'Something went wrong.')}\n")
    # Tools still running show as in progress.
    for name in pending_tools.values():
        parts.append(f"⏳ {TOOL_LABELS.get(name, name)}…\n")
    return (_plan_text(plan) + "".join(parts)).strip()
