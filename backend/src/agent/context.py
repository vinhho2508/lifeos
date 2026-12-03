import uuid
from dataclasses import dataclass, field
from typing import Any

from src.models.all_models import PlatformEnum


@dataclass
class RunBudget:
    """Mutable per-run counters shared by the main agent and its subagents."""

    subagents_started: int = 0


@dataclass(frozen=True)
class AgentContext:
    """Server-side facts injected into every tool call and the system prompt.

    Never exposed to the model as tool parameters, so the model cannot act as
    another user or pick its own timezone.
    """

    user_id: uuid.UUID
    timezone: str
    platform: PlatformEnum
    run_id: uuid.UUID
    # The chat the run belongs to; artifacts the agent creates link back to it.
    conversation_id: uuid.UUID | None = None
    # The run's chat model; subagents spawned by delegate_task reuse it.
    model: Any = None
    budget: RunBudget = field(default_factory=RunBudget)
    # True inside a subagent run, which may not spawn subagents of its own.
    is_subagent: bool = False
