# Feature Specification: Subagents — the main agent delegates complex subtasks

**Feature Branch**: `feat/multi_agents`
**Created**: 2026-12-03
**Status**: Implemented
**Input**: "support main agent spawn subagent to resolve a complex tasks", settled through a design interview (decisions below).

## Problem Statement

The chat agent is a single LangChain `create_agent` loop capped at a fixed number of model calls. Complex requests use up that budget and fill the main context with raw tool output. Examples are "compare these three articles" and a multi-step investigation across documents and tasks.

## Decisions

| # | Decision | Chosen | Rejected and why |
|---|---|---|---|
| 1 | Shape | One generic `delegate_task(brief)` tool. The subagent runs with a fresh context and returns a report | Named specialists: more prompts to maintain for one user. Plan-and-execute orchestrator: a much bigger architectural change. |
| 2 | Parallelism | Parallel `delegate_task` calls in one model step, at most **3 per run**. Further calls return a tool error | Sequential: slow for fan-out. Uncapped: cost and rate-limit blowups. |
| 3 | Subagent tools | **Read-only**: `search_documents`, `list_documents`, `list_tasks`, `list_artifacts`, `read_artifact`, `fetch_url`, `list_scheduled_jobs`. No `delegate_task`, so no recursion | Writes: parallel subagents could duplicate tasks or race on an artifact. Every change stays with the main agent. |
| 4 | UI visibility | Subagent `tool_call`/`tool_result` events stream with `parent_id` and are stored. The web UI nests them collapsed under the delegate card. The subagent's own text is not streamed | Opaque card: long silent waits. Full stream: noisy and interleaved. |
| 5 | Budgets | Subagent: 6 model calls. `delegate_task` timeout: 300 s. Main agent `MAX_STEPS` 8 → 10. On the step cap the subagent returns what it has, marked `[incomplete: step limit]`. Its last allowed step is told to write the report | Tighter caps run out on deep research. Looser ones risk turns of about 10 minutes. |
| 6 | Model | The same model object as the main run (works with the demo model too) | Cheaper-sibling mapping or a new setting: more to maintain. |
| 7 | Return | Text report capped at 6000 chars. The subagent's `search_documents` hits surface as the delegate call's top-level citations | Structured JSON: brittle across providers. |
| 8 | History | Nested blocks are skipped on replay. `delegate_task` results replay up to 4000 chars (others: 500) so follow-ups can build on the report | Auto-saving reports as artifacts: clutters the library. |
| 9 | When to delegate | Conservative prompt rule: only fan-out over 2+ independent sources, or deep multi-step research. Never what one or two tool calls answer. Briefs must stand alone | Aggressive delegation: slower and costlier for simple asks. |

## Design

- `backend/src/agent/subagent.py`: `delegate_task`, `run_subagent`, `SUBAGENT_TOOLS` and the subagent prompt. The subagent is `create_agent` with the shared middleware (`build_middleware(prompt, max_steps)`) and no checkpointer. It runs inside the tool call and streams its steps through the tool's `runtime.stream_writer`.
- `backend/src/agent/events.py`: message → stream-event mapping, shared by the main run and subagents.
- `backend/src/agent/runner.py`: adds `"custom"` to the stream modes and forwards `parent_id` events. Main-agent text is only taken from top-level chunks, as a guard. LangGraph 1.2 already keeps nested tokens out of the parent stream.
- `AgentContext` carries the run's `model`, a mutable `RunBudget` (subagent count) and `is_subagent`.
- Contract: `specs/002-agent-loop/contracts/chat-stream.md` (`parent_id`).
- Clients: the web UI nests steps in `ToolStepBlock`. Slack skips nested steps and shows one "Ran subtask" line. The Chrome extension only reads text and is unaffected.

## Tests

`backend/tests/test_agent_subagents.py` covers the report round-trip, nested events, no text leak, persistence, the per-run cap with parallel calls, the step limit with a partial report, citation bubbling, no write tools, and history replay. `slack_bot/tests/test_stream_format.py` covers nested steps collapsing into one line.
