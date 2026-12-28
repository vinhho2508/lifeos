# Feature Specification: Execution Visibility (plan, reasoning, step results) and Chat UI polish

**Feature Branch**: `feat/improve_thinking`
**Created**: 2026-12-03
**Status**: Implemented on `feat/improve_thinking` (see Implementation notes)
**Input**: "I don't know what the whole execution plan is, what the agent is thinking, or the results of each step; everything is just 'thinking'. Moreover the chat UI is ugly."

## Problem Statement

- **No real thinking.** `ChatAnthropic` / `ChatOpenAI` are built without extended thinking or reasoning summaries (`backend/src/providers/*.py`), so `_content_deltas` never receives thinking blocks. What the user sees as "thinking" is `ThinkingAnimation`, a placeholder for an empty bubble.
- **No plan.** The agent calls tools one by one; nothing records intent, so there is nothing to show up front.
- **Hidden results.** Every step is a collapsed-by-default `StepCard` with a one-line summary; expanding shows raw JSON. Citations render as loose chips detached from the search that found them.
- **Ugly UI.** A turn is a stack of identical grey boxes; assistant text is full-width; markdown typography is thin.

## Decisions

### D1 — Explicit plan via a todo tool
Add LangChain v1 `TodoListMiddleware` (`write_todos`) to the main agent's middleware. The prompt tells the agent to:
- write a plan for any multi-step request, and skip it for single-tool requests;
- keep item status current (`pending → in_progress → completed`);
- mark the last item `completed` **before** writing the final answer (needed by D5's placement heuristic).

Subagents do **not** plan; their steps stay nested under the `delegate_task` card.

### D2 — Reasoning = native reasoning where supported + narration everywhere
- Turn on provider reasoning where the model supports it (OpenAI reasoning summaries, Anthropic extended thinking, Gemini 2.5 thought summaries), driven by D7.
- The prompt asks the agent to write **one visible sentence before each tool batch** (narration). This works on every model.
- Reasoning blocks are shown collapsed and attached to the step they led to, never as a free-floating "Thinking" card.
- The model list is unchanged for now (cleaning up models that can't reason is a separate decision).

### D3 — Layout: plan is the spine
- The plan checklist sits at the top of the assistant turn.
- Each step, narration line and reasoning block is filed under the plan item that was `in_progress` when it happened. The active item is expanded; finished items collapse to one status line.
- Steps that don't map to any item go in a small **"Other steps"** group, without guessing.
- The final answer renders below the plan.
- Turns with no plan (and old conversations) fall back to a plain step list.

### D4 — Step results: visible summary + typed renderers
- A one-line header is always visible: tool label + summary, styled as an error (with the message) on failure.
- When expanded, the step shows a typed view:
  - `search_documents` → hit cards (source, page, snippet); citations move here
  - `list_tasks` / `create_task` / `update_task` → task rows (title, due, status)
  - `list_documents` → file list
  - scheduled-job tools → name, enabled state, last run
  - artifact tools → existing `ArtifactCard`
  - anything else → formatted JSON, with the raw input behind a "Details" toggle
- The final answer has a short **Sources** footer built from the turn's citations.

### D5 — Stream protocol (update `specs/002-agent-loop/contracts/chat-stream.md`)
- `{"type": "plan", "items": [{"id", "content", "status"}]}`: the full snapshot, sent on every `write_todos`. `write_todos` `tool_call`/`tool_result` events are **not** streamed. The recorder keeps only the latest plan block.
- Every step event (`tool_call`, `tool_result`, `thinking`, narration) carries `plan_item_id`, stamped by the **runner** from the item currently `in_progress`. Grouping is decided on the backend and stored, so a reload matches what was seen live.
- `{"type": "segment_end", "kind": "narration", "plan_item_id"}` is sent when a model step finishes **with** tool calls. The recorder converts the preceding text block into a `narration` block, so storage is always exact.
- **Live placement heuristic (frontend):** if a plan exists and some item isn't `completed`, streaming text appears under the active item; otherwise it appears in the answer area. No-plan turns may show a small jump when a narration line folds into the step list.
- **Slack** (`slack_bot/src/stream_format.py`) renders the plan as one checklist line (☐ ◐ ☑) that it rewrites in place, and ignores `segment_end`.

### D6 — History replay (`backend/src/agent/history.py`)
- `narration` blocks → replayed as plain assistant text, in order.
- The last `plan` → replayed as one compact text line, e.g. `Plan: ☑ find Q3 notes · ☑ list tasks · ☐ draft summary (not done)`, so "finish the rest" works.
- `thinking` stays UI-only (not replayed), as today.
- Old conversations: no migration; they render with the D3 fallback.

### D7 — Per-user reasoning level
- New `UserSettings.reasoning_level`: `off | low | medium | high`, default `low` (Alembic migration). Edited on `SettingsPage` under the model picker.
- A capability table next to `AVAILABLE_PROVIDERS` declares per model whether it supports reasoning and maps each level to provider parameters (OpenAI `effort`, Anthropic `budget_tokens` of about 1k/4k/12k with `max_tokens` raised to match, Gemini `thinking_budget`). The runner never hardcodes model names.
- Models without reasoning: the control is disabled with "This model doesn't support reasoning"; narration still applies.
- `off` drops reasoning blocks but keeps the plan and narration.
- Slack and the Chrome extension use the same per-user setting.
- **Before coding:** check current langchain-openai / langchain-anthropic / langchain-google-genai reasoning parameter names against upstream docs (Exa); do not rely on memory.

### D8 — Chat UI polish (keep the HeroUI theme)
- Replace the identical stacked boxes with the D3/D4 structure.
- Center the message column at about 720px max width.
- Improve markdown typography in `TextBlock` (headings, lists, code, tables).
- Message actions: **copy** and **stop** only. Retry and editing earlier messages are later work.

## Delivery — three stacked PRs

1. **Execution protocol (backend + Slack)**: D1, D5, D6, narration prompt, contract doc. Tests use `scripted_model` (deterministic); add a multi-step case to `agent_smoke_eval.py`.
2. **Reasoning**: D2 provider wiring, D7 capability table, column, migration and Settings control. Unit tests for the settings each provider/level is built with; one live smoke run per provider whose key is available.
3. **Chat UI**: D3, D4, D8, plus the fallback for old messages. Verified by running the app and driving it in Chrome: screenshots of a multi-step turn, a one-step turn, an old conversation and mobile width.

## Out of scope / later
- Plan mode (propose → approve → execute) on top of D1.
- A per-message "Think harder" composer toggle on top of D7.
- Removing models that can't reason from the model list.
- Retry and editing earlier messages.

## Implementation notes

- **Where things live:** `backend/src/agent/plan.py` (PlanTracker, plan line), `runner.py` (plan/segment_end events, stamping, TurnRecorder, stop), `history.py` (replay), `providers/models.py` (reasoning capability table), `frontend/src/components/Chat/turn.ts` (delta → blocks → layout), `ContentBlocks/PlanView.tsx`, `Activity.tsx`, `ResultView.tsx`.
- **Plan robustness:** models sometimes drop finished items when they rewrite the list, so completed items missing from a later snapshot are kept in place. A step whose plan update finishes the work (nothing left in progress) is filed under the item it just completed. If the model calls a tool for an item it never marked `in_progress`, the step is filed under the item that was in progress (the prompt asks it not to do this; small models sometimes still do).
- **Step budget:** `MAX_STEPS` raised from 10 to 15 and the recursion limit to `6 * MAX_STEPS + 10`, because plan updates take steps and the plan middleware adds graph nodes.
- **Reasoning parameters** were taken from the installed langchain-openai 1.6.7, langchain-anthropic 1.7.5 and langchain-google-genai 4.4.0 sources (the versions the app runs), not from web docs.
- **Stop:** `POST /chat/conversations/{id}/stop` cancels the run; the turn keeps what it finished and ends with `stop_reason: "stopped"`.
- **Verified:** backend tests (`tests/test_agent_plan.py` and the existing suite), the live OpenAI smoke eval with reasoning `low` (7/7, including a new multi-step `plan` case), a live multi-step turn and a live stop against the dev server, and the frontend layout logic replayed on recorded live streams. The UI has not been checked by eye in a browser yet.
