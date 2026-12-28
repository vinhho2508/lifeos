"""Map LangChain agent messages to chat-stream events (see contracts/chat-stream.md).

Shared by the main run (runner.py) and subagent runs (subagent.py), whose events
are the same shape plus a parent_id naming the delegate_task call they belong to.
"""

import json
from typing import Any

from langchain_core.messages import AIMessage, ToolMessage

# Tool-call arguments longer than this (e.g. an artifact's full HTML) are shortened in the
# stream and the stored message; the run itself still gets the full arguments.
TOOL_INPUT_MAX_CHARS = 1000
TOOL_INPUT_PREVIEW_CHARS = 200

STORED_OUTPUT_MAX_CHARS = 4096
# A subagent's report is the whole point of its tool result, so keep more of it.
STORED_OUTPUT_MAX_CHARS_BY_TOOL = {"delegate_task": 8000}


def compact_input(args: dict) -> dict:
    """Tool-call arguments for the UI and history, with long strings cut to a preview."""
    out = {}
    for key, value in (args or {}).items():
        if isinstance(value, str) and len(value) > TOOL_INPUT_MAX_CHARS:
            value = f"{value[:TOOL_INPUT_PREVIEW_CHARS]}…[{len(value)} chars]"
        out[key] = value
    return out


def stored_output(output: Any, tool_name: str | None = None) -> Any:
    limit = STORED_OUTPUT_MAX_CHARS_BY_TOOL.get(tool_name or "", STORED_OUTPUT_MAX_CHARS)
    text = json.dumps(output, default=str)
    return output if len(text) <= limit else text[:limit] + "…"


def tool_call_events(message: AIMessage) -> list[dict]:
    return [
        {
            "type": "tool_call",
            "id": call["id"],
            "name": call["name"],
            "input": compact_input(call["args"]),
        }
        for call in message.tool_calls
    ]


def tool_result_events(message: ToolMessage) -> list[dict]:
    artifact = message.artifact if isinstance(message.artifact, dict) else {}
    status = "error" if message.status == "error" else "ok"
    events = [
        {
            "type": "tool_result",
            "id": message.tool_call_id,
            "name": message.name,
            "status": status,
            "summary": artifact.get("summary") or ("Tool failed" if status == "error" else "Done"),
            "output": artifact.get("output", message.content),
        }
    ]
    for hit in artifact.get("citations", []):
        events.append(
            {
                "type": "citation",
                # The step that found it: clients show citations inside that step.
                "tool_call_id": message.tool_call_id,
                "document_id": hit["document_id"],
                "chunk_text": hit["chunk_text"],
                "source_name": hit["source_name"],
                "page": hit.get("page"),
                "heading_path": hit.get("heading_path"),
            }
        )
    if image := artifact.get("image"):
        events.append({"type": "image", "url": image["url"], "alt": image.get("alt", "")})
    if card := artifact.get("lifeos_artifact"):
        events.append({"type": "artifact", **card})
    return events


def message_text(content: Any) -> str:
    """Plain text of a final AIMessage (string or provider content blocks)."""
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") in ("text", "output_text"):
            parts.append(block.get("text") or "")
    return "".join(parts)
