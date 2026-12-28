"""Rebuild model input from the messages table.

Stored assistant content is a list of UI blocks (text, tool_call, tool_result, ...).
Replay turns them back into LangChain messages, keeping every tool call paired with
its result: Anthropic and Gemini reject a tool call without a matching result.
"""

import json
import uuid

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.plan import plan_line
from src.core.logging import logger
from src.models.all_models import Message, SenderEnum

HISTORY_LIMIT = 20
TOOL_OUTPUT_REPLAY_CHARS = 500
# A subagent's report is what later turns build on ("expand on the second finding").
TOOL_OUTPUT_REPLAY_CHARS_BY_TOOL = {"delegate_task": 4000}


def _truncate(text: str, limit: int = TOOL_OUTPUT_REPLAY_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + "…[truncated]"


def _tool_result_text(block: dict) -> str:
    if block.get("status") == "error":
        return f"Error: {block.get('summary', 'tool failed')}"
    output = block.get("output")
    text = output if isinstance(output, str) else json.dumps(output, default=str)
    limit = TOOL_OUTPUT_REPLAY_CHARS_BY_TOOL.get(block.get("name", ""), TOOL_OUTPUT_REPLAY_CHARS)
    return _truncate(text, limit)


def assistant_blocks_to_messages(blocks: list[dict]) -> list[BaseMessage]:
    """Convert one stored assistant turn into AIMessage/ToolMessage pairs."""
    out: list[BaseMessage] = []
    text = ""
    calls: list[dict] = []
    results: dict[str, dict] = {}
    plan_items: list[dict] = []

    def flush() -> None:
        nonlocal text, calls, results
        paired = [c for c in calls if c.get("id") in results]
        for c in calls:
            if c.get("id") not in results:
                logger.warning(f"Dropping unpaired tool call {c.get('id')} from history")
        if text or paired:
            out.append(
                AIMessage(
                    content=text,
                    tool_calls=[
                        {"name": c["name"], "args": c.get("input") or {}, "id": c["id"]}
                        for c in paired
                    ],
                )
            )
        for c in paired:
            result = results[c["id"]]
            out.append(
                ToolMessage(
                    content=_tool_result_text(result),
                    tool_call_id=c["id"],
                    name=c["name"],
                    status="error" if result.get("status") == "error" else "success",
                )
            )
        text, calls, results = "", [], {}

    for block in blocks or []:
        if block.get("parent_id"):
            # A subagent's step: not a call the main agent made. Its report is already
            # in the parent delegate_task result.
            continue
        kind = block.get("type")
        if kind == "plan":
            plan_items = block.get("items") or []
        elif kind in ("text", "narration"):  # narration: the text of a tool-calling step
            if calls:  # text after a tool step starts the next model step
                flush()
            text += block.get("text", "")
        elif kind == "tool_call" and block.get("id"):
            if results:  # a call after results starts the next model step
                flush()
            calls.append(block)
        elif kind == "tool_result" and block.get("id"):
            results[block["id"]] = block
        # thinking, image, citation and artifact blocks are UI-only and not replayed;
        # the tool_result already gives the model an artifact's id and version
    flush()
    if plan_items:
        # The turn's final plan, so "finish the rest" works on a later turn.
        line = plan_line(plan_items)
        last = out[-1] if out else None
        if isinstance(last, AIMessage) and not last.tool_calls:
            out[-1] = AIMessage(content=f"{line}\n\n{last.content}")
        else:
            out.append(AIMessage(content=line))
    return out


def messages_to_langchain(rows: list[Message]) -> list[BaseMessage]:
    out: list[BaseMessage] = []
    for row in rows:
        if row.sender == SenderEnum.USER:
            if row.text:
                out.append(HumanMessage(content=row.text))
        else:
            out.extend(assistant_blocks_to_messages(row.content or []))
    # Providers require the conversation to start with a user turn.
    while out and not isinstance(out[0], HumanMessage):
        out.pop(0)
    return out


async def load_history(
    db: AsyncSession, conversation_id: uuid.UUID, exclude_ids: set[uuid.UUID] | None = None
) -> list[BaseMessage]:
    """Last HISTORY_LIMIT messages of one conversation, oldest first."""
    query = select(Message).where(Message.conversation_id == conversation_id)
    if exclude_ids:
        query = query.where(Message.id.not_in(exclude_ids))
    query = query.order_by(Message.timestamp.desc()).limit(HISTORY_LIMIT)
    rows = list((await db.execute(query)).scalars().all())
    rows.reverse()
    return messages_to_langchain(rows)
