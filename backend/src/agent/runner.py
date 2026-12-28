"""Run the agent for one user turn and stream it as NDJSON events.

The run executes in a background task that writes events to a queue; the HTTP
response only drains the queue. A client disconnect therefore stops the stream but
not the run, which finishes and saves its results (see contracts/chat-stream.md).
"""

import asyncio
import uuid
from typing import Any, AsyncIterator

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from src.agent.checkpointer import get_checkpointer
from src.agent.context import AgentContext
from src.agent.demo import demo_model
from src.agent.events import (
    stored_output,
    tool_call_events,
    tool_result_events,
)
from src.agent.history import load_history
from src.agent.middleware import MAX_STEPS, build_middleware
from src.agent.plan import PLAN_TOOL, PlanTracker
from src.agent.subagent import delegate_task
from src.agent.tools import TOOLS
from src.core.database import async_session_factory
from src.core.logging import logger
from src.models.all_models import Message, PlatformEnum, SenderEnum, UserSettings
from src.providers.factory import get_chat_provider
from src.services.conversation_service import resolve_conversation, touch
from src.services.settings_service import get_user_settings

# Strong references so background runs are not garbage-collected mid-flight.
_background_runs: set[asyncio.Task] = set()
# The run in flight for each conversation, so the user can stop it.
_active_runs: dict[uuid.UUID, "AgentRun"] = {}


def build_model(user_settings: UserSettings) -> BaseChatModel:
    """The user's configured chat model, or the scripted demo model without an API key."""
    provider = get_chat_provider(user_settings.chat_provider, user_settings.chat_model)
    if not provider.api_key:
        logger.info(f"No API key for {provider.provider_name}; using the demo model")
        return demo_model()
    return provider.get_langchain_llm(
        streaming=True, reasoning_level=user_settings.reasoning_level or "off"
    )


MAIN_TOOLS = [*TOOLS, delegate_task]


def build_agent(model: BaseChatModel):
    return create_agent(
        model,
        MAIN_TOOLS,
        context_schema=AgentContext,
        middleware=build_middleware(plan=True),
        checkpointer=get_checkpointer(),
    )


# ---------------------------------------------------------------------------
# Stream mapping
# ---------------------------------------------------------------------------


def _reasoning_text(block: dict) -> str:
    """Reasoning text of one streamed block, across provider formats.

    Anthropic and Gemini: {"type": "thinking", "thinking": ...}. OpenAI Responses API:
    {"type": "reasoning", "summary": [{"type": "summary_text", "text": ..., "index": n}]},
    where a new summary part (index > 0) starts with an empty text: a paragraph break.
    LangChain's standard v1 blocks: {"type": "reasoning", "reasoning": ...}.
    """
    text = block.get("thinking") or block.get("reasoning") or ""
    for part in block.get("summary") or []:
        if not isinstance(part, dict):
            continue
        if part.get("text"):
            text += part["text"]
        elif part.get("index"):
            text += "\n\n"
    return text


def _content_deltas(content: Any) -> list[dict]:
    """Text/thinking deltas from a streamed chunk (string or provider content blocks)."""
    if isinstance(content, str):
        return [{"type": "text", "delta": content}] if content else []
    events = []
    for block in content or []:
        if isinstance(block, str):
            events.append({"type": "text", "delta": block})
        elif isinstance(block, dict):
            kind = block.get("type")
            if kind in ("text", "output_text") and block.get("text"):
                events.append({"type": "text", "delta": block["text"]})
            elif kind in ("thinking", "reasoning"):
                if text := _reasoning_text(block):
                    events.append({"type": "thinking", "delta": text})
    return events


def _with_parent(block: dict, event: dict) -> dict:
    # A subagent's step names the delegate_task call it ran under; a main step names
    # the plan item it was filed under.
    for key in ("parent_id", "plan_item_id"):
        if event.get(key):
            block[key] = event[key]
    return block


def _stamp(event: dict, plan_item_id: str | None) -> dict:
    return {**event, "plan_item_id": plan_item_id} if plan_item_id else event


def _is_top_level(meta: dict) -> bool:
    """True for stream chunks of the main agent, not of a subagent run inside a tool.

    A subagent's model node is also called "model". LangGraph 1.2 already keeps a nested
    graph's tokens out of the parent stream (no subgraphs=True), so this is a guard: if
    that changes, only the checkpoint namespace ("tools:…|model:…") tells them apart.
    """
    return "|" not in (meta.get("langgraph_checkpoint_ns") or "")


class TurnRecorder:
    """Accumulates stream events into stored content blocks for one assistant message."""

    def __init__(self, message_id: uuid.UUID):
        self.message_id = message_id
        self.blocks: list[dict] = []

    def apply(self, event: dict) -> None:
        kind = event["type"]
        last = self.blocks[-1] if self.blocks else None
        if kind == "text":
            if last and last["type"] == "text":
                last["text"] += event["delta"]
            else:
                self.blocks.append({"type": "text", "text": event["delta"]})
        elif kind == "thinking":
            if last and last["type"] == "thinking":
                last["thinking"] += event["delta"]
            else:
                self.blocks.append({"type": "thinking", "thinking": event["delta"]})
        elif kind == "tool_call":
            block = {
                "type": "tool_call",
                "id": event["id"],
                "name": event["name"],
                "input": event["input"],
            }
            self.blocks.append(_with_parent(block, event))
        elif kind == "tool_result":
            block = {
                "type": "tool_result",
                "id": event["id"],
                "name": event["name"],
                "status": event["status"],
                "summary": event["summary"],
                "output": stored_output(event["output"], event["name"]),
            }
            self.blocks.append(_with_parent(block, event))
        elif kind == "plan":
            plan = next((b for b in self.blocks if b["type"] == "plan"), None)
            if plan is None:
                # First, where it renders, and out of the way of segment_end's walk.
                self.blocks.insert(0, {"type": "plan", "items": event["items"]})
            else:
                plan["items"] = event["items"]
        elif kind == "segment_end":
            self._end_segment(event.get("plan_item_id"))
        elif kind == "citation":
            self.blocks.append({k: v for k, v in event.items()})
        elif kind == "image":
            self.blocks.append({"type": "image", "url": event["url"], "alt": event.get("alt", "")})
        elif kind == "artifact":
            self.blocks.append({k: v for k, v in event.items()})

    def _end_segment(self, plan_item_id: str | None) -> None:
        """The model step that just ended called tools: its text was narration.

        Its text and thinking are the trailing text/thinking blocks; file them under
        the plan item the step worked on.
        """
        for i in range(len(self.blocks) - 1, -1, -1):
            block = self.blocks[i]
            if block["type"] == "text":
                block = {"type": "narration", "text": block["text"]}
            elif block["type"] != "thinking":
                break
            if plan_item_id:
                block["plan_item_id"] = plan_item_id
            self.blocks[i] = block

    @property
    def plain_text(self) -> str:
        return "".join(b["text"] for b in self.blocks if b["type"] == "text")

    async def save(self) -> None:
        async with async_session_factory() as db:
            message = await db.get(Message, self.message_id)
            if message is None:
                return
            # Assign new objects: SQLAlchemy does not track in-place JSON mutation.
            message.content = [dict(b) for b in self.blocks]
            message.text = self.plain_text
            await db.commit()


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


class AgentRun:
    def __init__(self, run_id: uuid.UUID, conversation_id: uuid.UUID | None = None):
        self.run_id = run_id
        self.conversation_id = conversation_id
        self.queue: asyncio.Queue[dict | None] = asyncio.Queue()
        self.task: asyncio.Task | None = None
        self.user_id: uuid.UUID | None = None

    async def events(self) -> AsyncIterator[dict]:
        while (event := await self.queue.get()) is not None:
            yield event


async def _execute(
    run: AgentRun,
    model: BaseChatModel,
    context: AgentContext,
    input_messages: list,
    recorder: TurnRecorder,
) -> None:
    agent = build_agent(model)
    steps = 0
    usage = {"input_tokens": 0, "output_tokens": 0}
    stop_reason = "end_turn"
    plan = PlanTracker()
    # The plan item each tool call was filed under, to stamp its result the same way.
    call_items: dict[str, str | None] = {}
    # Whether the current model step has streamed text or thinking yet.
    step_has_content = False

    def emit(event: dict) -> None:
        recorder.apply(event)
        run.queue.put_nowait(event)

    try:
        async for mode, chunk in agent.astream(
            {"messages": input_messages},
            context=context,
            config={
                "configurable": {"thread_id": str(run.run_id)},
                # Each step runs several graph nodes (model, tools, middleware hooks).
                "recursion_limit": 6 * MAX_STEPS + 10,
                # LangSmith: conversation_id groups a conversation's turns into one Thread.
                "run_name": "lifeos-agent",
                "tags": [context.platform.value],
                "metadata": {
                    "conversation_id": str(run.conversation_id),
                    "run_id": str(run.run_id),
                    "user_id": str(context.user_id),
                    "platform": context.platform.value,
                },
            },
            stream_mode=["messages", "updates", "custom"],
        ):
            if mode == "messages":
                message, meta = chunk
                if (
                    meta.get("langgraph_node") == "model"
                    and _is_top_level(meta)
                    and isinstance(message, AIMessageChunk)
                ):
                    for event in _content_deltas(message.content):
                        step_has_content = True
                        emit(event)
                continue
            if mode == "custom":
                # A subagent's tool step, already shaped as a stream event (subagent.py).
                if isinstance(chunk, dict) and chunk.get("parent_id"):
                    emit(chunk)
                continue

            for node, update in chunk.items():
                messages = update.get("messages", []) if isinstance(update, dict) else []
                if node == "model":
                    for m in messages:
                        if not isinstance(m, AIMessage):
                            continue
                        steps += 1
                        for key in usage:
                            usage[key] += (m.usage_metadata or {}).get(key, 0)
                        # Plan first: this step's narration and calls belong to the
                        # item its write_todos call just marked in progress.
                        plan_calls = [c for c in m.tool_calls if c["name"] == PLAN_TOOL]
                        updated = False
                        if len(plan_calls) == 1:
                            if event := plan.update_from_call(plan_calls[0]["args"]):
                                updated = True
                                emit(event)
                        item_id = plan.step_item_id(updated)
                        if m.tool_calls and step_has_content:
                            segment = {"type": "segment_end", "kind": "narration"}
                            emit(_stamp(segment, item_id))
                        step_has_content = False
                        for event in tool_call_events(m):
                            if event["name"] == PLAN_TOOL:
                                continue
                            call_items[event["id"]] = item_id
                            emit(_stamp(event, item_id))
                elif node == "tools":
                    for m in messages:
                        if not isinstance(m, ToolMessage) or m.name == PLAN_TOOL:
                            continue
                        item_id = call_items.get(m.tool_call_id)
                        for event in tool_result_events(m):
                            if event["type"] == "tool_result":
                                event = _stamp(event, item_id)
                            emit(event)
                elif node.startswith("ModelCallLimitMiddleware") and messages:
                    stop_reason = "max_steps"
                    emit(
                        {
                            "type": "text",
                            "delta": f"\n\nI stopped after {MAX_STEPS} steps without finishing. "
                            "Could you narrow the request?",
                        }
                    )
                else:
                    continue
                await recorder.save()
    except asyncio.CancelledError:
        # The user pressed stop (stop_run): keep what was done so far.
        stop_reason = "stopped"
    except Exception as exc:
        logger.exception(f"Agent run {run.run_id} failed")
        stop_reason = "error"
        run.queue.put_nowait(
            {
                "type": "error",
                "message": f"The assistant failed ({type(exc).__name__}). Please try again.",
                "retryable": True,
            }
        )
    finally:
        if _active_runs.get(run.conversation_id) is run:
            del _active_runs[run.conversation_id]
        try:
            await recorder.save()
        except Exception:
            logger.exception(f"Failed to save agent run {run.run_id}")
        run.queue.put_nowait(
            {
                "type": "done",
                "run_id": str(run.run_id),
                "stop_reason": stop_reason,
                "steps": steps,
                "usage": usage,
            }
        )
        run.queue.put_nowait(None)


async def start_run(
    user_id: uuid.UUID,
    text: str,
    platform: PlatformEnum,
    conversation_id: uuid.UUID | None = None,
) -> AgentRun:
    """Save the user's message, then run the agent in the background.

    Raises ConversationNotFound if conversation_id is not one of the user's. Without a
    conversation_id the user's latest conversation is used (created if none exists).
    """
    async with async_session_factory() as db:
        conversation = await resolve_conversation(db, user_id, conversation_id)
        run = AgentRun(uuid.uuid4(), conversation.id)
        user_settings = await get_user_settings(db, user_id)
        history = await load_history(db, conversation.id)
        touch(conversation, text)
        user_message = Message(
            user_id=user_id,
            conversation_id=conversation.id,
            sender=SenderEnum.USER,
            platform=platform,
            text=text,
            content=[{"type": "text", "text": text}],
        )
        db.add(user_message)
        await db.flush()
        assistant_message = Message(
            user_id=user_id,
            conversation_id=conversation.id,
            sender=SenderEnum.ASSISTANT,
            platform=platform,
            text="",
            content=[],
        )
        db.add(assistant_message)
        await db.commit()
        model = build_model(user_settings)
        run.user_id = user_id
        context = AgentContext(
            user_id=user_id,
            timezone=user_settings.timezone,
            platform=platform,
            run_id=run.run_id,
            conversation_id=conversation.id,
            model=model,
        )

    run.task = asyncio.create_task(
        _execute(
            run,
            model,
            context,
            history + [HumanMessage(content=text)],
            TurnRecorder(assistant_message.id),
        )
    )
    _background_runs.add(run.task)
    run.task.add_done_callback(_background_runs.discard)
    _active_runs[conversation.id] = run
    return run


def stop_run(user_id: uuid.UUID, conversation_id: uuid.UUID) -> bool:
    """Stop the user's run in flight in this conversation; False if there is none.

    The run ends with stop_reason "stopped" and keeps the steps finished so far.
    """
    run = _active_runs.get(conversation_id)
    if run is None or run.user_id != user_id or run.task is None or run.task.done():
        return False
    run.task.cancel()
    return True
