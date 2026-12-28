# Contract: `POST /chat/stream`

## Auth

One of:

- `Authorization: Bearer <JWT>` (web app; Chrome extension in backend mode)
- `X-Service-Token: <SLACK_SERVICE_TOKEN>` (Slack bot; maps to `ALLOWED_USER_EMAIL`)

Missing or invalid → `401`. `GET /chat/history` uses the same auth.

## Request

```json
{ "message": "what's overdue? mark the first one done", "platform": "WEB" }
```

## Response

`200`, `Content-Type: application/x-ndjson`. One JSON object per line. Every line has `type`; any other fields depend on the type. Clients MUST ignore unknown types and unknown fields.

| `type`        | Fields                                                                     | Notes                                                                                         |
| ------------- | -------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `text`        | `delta`                                                                    | Appended to the current text block.                                                           |
| `thinking`    | `delta`                                                                    | Provider reasoning (summaries), when the model can reason and the user's `reasoning_level` isn't `off`. Anthropic/Gemini thinking and OpenAI reasoning summaries all arrive as this. |
| `plan`        | `items`: `[{id, content, status}]`, `status` = `pending`/`in_progress`/`completed` | The agent's plan, a full snapshot each time it changes (specs/006). Comes from the `write_todos` tool, which is **not** streamed as a `tool_call`/`tool_result`. `id`s stay stable while an item's text is unchanged. Stored as one `plan` block, first in the message. |
| `segment_end` | `kind` (`narration`), `plan_item_id`?                                      | The model step that just ended called tools, so the text it streamed (since the last step) was narration, not the answer; that text and its `thinking` belong to plan item `plan_item_id`. Sent before the step's `tool_call`s, only when the step streamed text or thinking. Stored text becomes a `narration` block. |
| `tool_call`   | `id`, `name`, `input`, `plan_item_id`?                                     | `plan_item_id`: the plan item in progress when the call was made (absent without a plan, or with several items in progress). Its `tool_result` carries the same. Sent once the call's arguments are complete (not streamed partially). String arguments over 1000 chars are shortened to a 200-char preview + `…[N chars]` (here and in the stored message). |
| `tool_result` | `id`, `name`, `status` (`ok`/`error`), `summary`, `output`                 | `summary` is one human-readable line; `output` may be large. Slack shows `summary` only.      |
| `citation`    | `tool_call_id`, `document_id`, `chunk_text`, `source_name`, `page`?, `heading_path`? | Sent after a `search_documents` result, one per chunk the model may cite. `tool_call_id` names the step that found it. |
| `image`       | `url`, `alt`                                                               | Sent after `generate_image` succeeds.                                                         |
| `artifact`    | `id`, `version`, `title`, `artifact_type` (`markdown`/`html`), `url`, `preview`? | Sent after `create_artifact`/`edit_artifact`/`rewrite_artifact` succeeds. `url` opens the web view; `preview` (first 500 chars) only for Markdown. See `specs/004-artifacts`. |
| `tool_call` / `tool_result` with `parent_id` | as above, plus `parent_id` | A subagent's step, run under the `delegate_task` call whose `id` is `parent_id`. These arrive between that call's `tool_call` and `tool_result`. They are stored with `parent_id`, never replayed to the model, and clients nest them under the parent's card (Slack skips them). The subagent's own text is not streamed. Its document citations arrive as normal top-level `citation` events after the parent's `tool_result`. See `specs/005-subagents`. |
| `error`       | `message`, `retryable`                                                     | Sanitized; no stack traces or keys.                                                           |
| `done`        | `run_id`, `stop_reason` (`end_turn`/`max_steps`/`error`/`stopped`), `steps`, `usage` | Always the last line. `usage` = `{input_tokens, output_tokens}` when the provider reports it. `stopped`: the user called `POST /chat/conversations/{id}/stop`; what was done so far is kept. |

### Example

```
{"type":"tool_call","id":"call_1","name":"list_tasks","input":{"overdue_only":true}}
{"type":"tool_result","id":"call_1","name":"list_tasks","status":"ok","summary":"2 overdue tasks","output":[{"id":"…","title":"Pay rent","due_date":"2026-10-03T09:00:00+07:00"}]}
{"type":"tool_call","id":"call_2","name":"update_task","input":{"task_id":"…","status":"DONE"}}
{"type":"tool_result","id":"call_2","name":"update_task","status":"ok","summary":"Marked 'Pay rent' done","output":{"id":"…","status":"DONE"}}
{"type":"text","delta":"Done — 'Pay rent' is marked complete. "}
{"type":"text","delta":"You still have 'Renew passport' overdue."}
{"type":"done","run_id":"…","stop_reason":"end_turn","steps":3,"usage":{"input_tokens":1834,"output_tokens":96}}
```

### Example with a plan (specs/006)

```
{"type":"text","delta":"I'll check your tasks first."}
{"type":"plan","items":[{"id":"1","content":"Check tasks","status":"in_progress"},{"id":"2","content":"Write summary","status":"pending"}]}
{"type":"segment_end","kind":"narration","plan_item_id":"1"}
{"type":"tool_call","id":"call_1","name":"list_tasks","input":{},"plan_item_id":"1"}
{"type":"tool_result","id":"call_1","name":"list_tasks","status":"ok","summary":"2 tasks","output":[…],"plan_item_id":"1"}
{"type":"plan","items":[{"id":"1","content":"Check tasks","status":"completed"},{"id":"2","content":"Write summary","status":"completed"}]}
{"type":"text","delta":"You have two tasks due this week: …"}
{"type":"done","run_id":"…","stop_reason":"end_turn","steps":3,"usage":{…}}
```

Stored blocks of that turn: `plan`, `narration` (with `plan_item_id`), `tool_call`, `tool_result`, `text`.
Later turns replay `narration` as assistant text and the final plan as one line
(`Plan: ☑ Check tasks · ☑ Write summary`); `thinking` is never replayed.

## Stop

`POST /chat/conversations/{id}/stop` → `204` if a run of the caller's was in flight there (its
stream then ends with `done` / `stop_reason: "stopped"`), `404` otherwise.

## Compatibility

- Additive over the current stream: `text`, `thinking` and `image` are unchanged.
- `delta` is now optional on non-text types; the web `ContentDelta` type must make it optional.
- Clients that predate this change render tool steps without pairing. Slack's `deltas_to_text` must switch from printing `output` to printing `summary`.

## Removed

`POST /chat/` (non-streaming) is deleted.

## Tool schemas (model-facing)

```text
search_documents(query: str, k: int = 5) -> [{document_id, source_name, chunk_text, score}]
create_task(title: str, description: str | None = None, due_date: str | None = None)  # ISO-8601 with offset
    -> {id, title, status, due_date}
list_tasks(status: "TODO"|"WORKING"|"DONE" | None = None, overdue_only: bool = False, limit: int = 20)
    -> [{id, title, status, due_date}]
update_task(task_id: str, status: ... | None = None, due_date: str | None = None, title: str | None = None)
    -> {id, title, status, due_date}
generate_image(prompt: str) -> {url, alt}
create_artifact(title: str, type: "markdown"|"html", content: str, description: str | None = None)
    -> {id, version, title, type}
edit_artifact(artifact_id: str, old_text: str, new_text: str) -> {id, version, title, type}
rewrite_artifact(artifact_id: str, content: str, note: str | None = None) -> {id, version, title, type}
list_artifacts(query: str | None = None, limit: int = 20)
    -> [{id, title, type, source, current_version, updated_at}]
read_artifact(artifact_id: str, version: int | None = None) -> header JSON + content (model only)
fetch_url(url: str) -> {url, title, chars, via}; the model gets header JSON + page markdown
```

`user_id` is never a tool parameter. Dates in tool output are rendered in the user's timezone.
