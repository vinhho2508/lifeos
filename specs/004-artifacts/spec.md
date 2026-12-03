# Feature Specification: Artifacts — store and view Markdown/HTML documents

**Feature Branch**: `feat/artifact`
**Created**: 2026-12-02
**Status**: Implemented (Chrome extension card blocked; see Other clients)
**Input**: "I want this app to support store / view artifact like Claude artifact or relevant", settled through a design interview (decisions below).

Delivered in **four phases** (one PR each, or one stacked series): backend + storage → agent tools → web UI → cron + other clients.

## Problem Statement

- Chat answers are plain message text. A report, comparison table or small interactive page built in chat can't be viewed on its own, revised in place or found again later.
- `daily_news_digest` (`backend/src/services/cron_jobs.py`) returns `JobResult` text that ends up under the job's "Last output" and in a Slack DM. There's no viewable archive of past briefings.
- There's nowhere to keep your own Markdown/HTML notes or pages, apart from the knowledge base, which is for RAG and doesn't display them.

## Decisions

| # | Decision | Chosen | Rejected and why |
|---|---|---|---|
| 1 | Sources | Chat agent tool, cron jobs (same service), and manual upload/paste in the web UI | Agent only: cron output and your own pages would have no home. |
| 2 | Content types | **Markdown** and **HTML** | SVG/Mermaid: extra renderers, deferred. React/JSX: needs in-browser transpiling and an import map; much more work. |
| 3 | Storage | Metadata in Postgres, content in the existing `FileStore` (`services/rag/storage.py`: local disk or S3) | Content as Postgres TEXT: simpler, but you chose the file store so bundles can come later. |
| 4 | Versioning | Immutable versions; every change adds `v{n+1}` | Overwrite: the agent could wipe out a good version. |
| 5 | Files per version | **One file now**, keys laid out as `artifacts/{artifact_id}/v{n}/{path}` so bundles need no migration later | Bundles in v1: need a file-serving route and origin isolation. |
| 6 | HTML sandbox | `<iframe srcdoc sandbox="allow-scripts">` (no `allow-same-origin`) + injected CSP allowing scripts/styles from jsdelivr, unpkg, cdnjs only, `connect-src 'none'` | Open network: injected page could send its content anywhere. Fully offline: no chart libraries. LifeOS data bridge: bigger attack surface, deferred. |
| 7 | Web UI | Chat card → resizable right panel (Preview / Source / versions) + `/artifacts` library + `/artifacts/:id` full page | Library only: you'd have to leave the chat to look. Inline iframe in the bubble: cramped. |
| 8 | Agent tools | `create_artifact`, `edit_artifact` (exact-match replace), `rewrite_artifact`, `list_artifacts`, `read_artifact` | Rewrite only: slow and lossy on long HTML with small models (default GPT-5.4 nano). |
| 9 | Streaming | **None.** Panel opens when the tool result arrives | Live `artifact_delta` from `tool_call_chunks`: differs across 3 providers; riskiest part. |
| 10 | Slack / extension | Title + link to `{PUBLIC_APP_URL}/artifacts/:id`; Markdown also gets a ~500-char preview | Full render in the extension: own build and CSP. |
| 11 | Cron output | One artifact per job, **a version per run** (the version picker is the archive) | Artifact per run: ~365 library items a year. |
| 12 | Lifecycle | Artifacts outlive conversations (`source_conversation_id` → NULL). Deleting an artifact deletes every blob. Cron artifacts keep the last 90 versions; others keep all | Cascade with chats: you'd lose the thing you made by tidying chats. |
| 13 | Knowledge base | **Not indexed** in v1; `list_artifacts(query)` matches title/description | Embedding each version: cost on every cron run and edit. |
| 14 | Manual authoring | Upload `.md`/`.html` or paste; rename, delete, restore a version, plain-textarea source edit (save = new version) | CodeMirror: ~150 KB bundle for one user. |
| 15 | Size limit | `ARTIFACT_MAX_KB = 2048` per version, enforced in the service | — |

## Data model

New migration `backend/migrations/versions/0006_artifacts.py`.

```python
class ArtifactTypeEnum(enum.Enum):
    MARKDOWN = "markdown"
    HTML = "html"

class ArtifactSourceEnum(enum.Enum):
    AGENT = "agent"
    MANUAL = "manual"
    CRON = "cron"

class Artifact(Base):
    __tablename__ = "artifacts"
    id: uuid (pk)
    user_id: uuid FK users.id, index
    title: str(200)
    description: str(500) | None
    type: ArtifactTypeEnum               # the current version's format; a new version may switch it (see below)
    source: ArtifactSourceEnum
    source_conversation_id: uuid | None  FK conversations.id ON DELETE SET NULL
    cron_job_name: str(100) | None       # unique (user_id, cron_job_name) where not null
    current_version: int                 # highest version number; the "live" one
    created_at, updated_at: tz-aware datetime

class ArtifactVersion(Base):
    __tablename__ = "artifact_versions"
    id: uuid (pk)
    artifact_id: uuid FK artifacts.id ON DELETE CASCADE
    version: int                         # 1, 2, 3 … ; unique (artifact_id, version)
    storage_key: str                     # artifacts/{artifact_id}/v{n}/index.html | index.md
    size_bytes: int
    sha256: str(64)                      # skip a no-op version when content is unchanged
    created_by: ArtifactSourceEnum       # who made this version (agent edit of a manual artifact, etc.)
    note: str(200) | None                # "Restored from v3", tool summary, cron run date
    created_at: tz-aware datetime
```

- **Restoring** v3 creates a new version whose content is v3's, with `note="Restored from v3"`. History is never rewritten.
- **Version numbers are allocated** with `SELECT … FOR UPDATE` on the artifact row, so concurrent writes (a cron run while you edit) can't collide.
- **Blob first, then row**: write the blob, then commit the row. If the commit fails, delete the blob (best effort). An orphaned blob is harmless; a row without a blob is not.

## Switching format (Markdown ↔ HTML)

Added after launch. A new version may change an artifact's format, e.g. when the user asks the agent to turn a Markdown report into an HTML page. Before this, `rewrite_artifact` stored HTML under a Markdown artifact and it was rendered as Markdown.

- `artifact.type` is the **current** version's format. Each version's own format comes from its file name (`index.md` / `index.html`, via `artifact_service.version_type`), so no migration was needed.
- `add_version(..., type=)`, `POST /artifacts/{id}/versions {type?}` and `rewrite_artifact(type?)` switch the format. `restore` brings an old version back in its own format. The same content in a new format still adds a version.
- `GET /content` returns the version's `type`, and every entry in `versions[]` carries `type`. The viewer renders, labels and downloads by the **shown** version's type, and a hand edit is saved in that version's format.
- `edit_artifact` never changes the format.

## Backend

### Service — `backend/src/services/artifact_service.py`

The only code that touches artifact rows or blobs. API routes, agent tools and cron jobs all call it.

```python
class ArtifactError(Exception)          # message safe for the user/model
class ArtifactNotFound(ArtifactError)
class EditMatchError(ArtifactError)     # old_text matched 0 or >1 times

async def create(db, user_id, *, title, type, content, source,
                 description=None, conversation_id=None, cron_job_name=None) -> Artifact
async def add_version(db, user_id, artifact_id, content, *, created_by, note=None) -> ArtifactVersion
async def edit(db, user_id, artifact_id, old_text, new_text, *, created_by) -> ArtifactVersion
async def restore(db, user_id, artifact_id, version) -> ArtifactVersion
async def read(db, user_id, artifact_id, version=None) -> tuple[Artifact, ArtifactVersion, str]
async def list_(db, user_id, *, query=None, limit=50, offset=0) -> list[Artifact]
async def rename(db, user_id, artifact_id, *, title=None, description=None) -> Artifact
async def delete(db, user_id, artifact_id) -> None        # deletes rows, then every version blob
async def upsert_cron(user_id, job_name, *, title, type, content, note) -> ArtifactVersion
async def prune_cron_versions(keep=90) -> int
```

- Functions that write commit the session themselves (blob and row must succeed together).
- Every function takes `user_id` and filters by it. Another user's id returns `ArtifactNotFound`, never 403 (per the learning "Document routes must be scoped to the logged-in user").
- Content is UTF-8 text. Over `ARTIFACT_MAX_KB` → `ArtifactTooLarge` (HTTP 413); empty → `ArtifactError`.
- `edit`: `content.count(old_text)` must be exactly 1. Zero matches: error that says so and suggests `read_artifact`. Two or more: error asking for more surrounding text.
- Unchanged sha256 → return the current version and add none.
- `StorageError` from the file store passes through as `ArtifactError` with the same safe message.

### API — `backend/src/api/artifacts.py`, all behind `get_current_user`

| Method | Path | Notes |
|---|---|---|
| GET | `/artifacts?query=&limit=&offset=` | List, newest `updated_at` first. No content. |
| POST | `/artifacts` | JSON `{title, type, content, description?}` (paste). |
| POST | `/artifacts/upload` | Multipart `file` (+ optional `title`, `type`). Type from extension (`.md`, `.markdown`, `.html`, `.htm`) or explicit `type`; must be UTF-8. |
| GET | `/artifacts/{id}` | Metadata + version list (no content). |
| GET | `/artifacts/{id}/content?version=` | `{version, type, content}`. Defaults to `current_version`. |
| POST | `/artifacts/{id}/versions` | `{content, note?}`: source edit from the UI. |
| POST | `/artifacts/{id}/restore` | `{version}` |
| PATCH | `/artifacts/{id}` | `{title?, description?}` |
| DELETE | `/artifacts/{id}` | 204 |

- Content is returned as JSON to the authenticated SPA, never served as `text/html` from the API origin. Nothing renders artifact HTML on the app's own origin.
- Pydantic schemas live next to the router, following `api/documents.py`.

### Settings — `backend/src/core/database.py`

```python
ARTIFACT_MAX_KB: int = 2048
ARTIFACT_CRON_KEEP_VERSIONS: int = 90
PUBLIC_APP_URL: str = "http://localhost:5173"   # links from Slack/extension; no trailing slash
```

## Agent tools — `backend/src/agent/tools.py`

**Naming clash**: LangChain calls a tool's structured second return value its "artifact" (`response_format="content_and_artifact"`). Code should say "the tool's artifact dict" for that and "LifeOS artifact" in comments where it's ambiguous.

| Tool | Args | Model sees | Tool's artifact dict |
|---|---|---|---|
| `create_artifact` | `title, type: Literal["markdown","html"], content, description?` | `{"id","version":1,"title"}` + "Shown to the user in a side panel." | `summary`, `output` (id/version/title/type), and **`lifeos_artifact`: `{id, version, title, type}`** |
| `edit_artifact` | `artifact_id, old_text, new_text` | `{"id","version","title"}` | same |
| `rewrite_artifact` | `artifact_id, content, note?` | same | same |
| `list_artifacts` | `query?, limit=20` | id, title, type, current_version, updated_at (user tz) | summary/output |
| `read_artifact` | `artifact_id, version?` | content, truncated to ~30k chars with a note | summary/output without content |

- Add `conversation_id: uuid.UUID | None` to `AgentContext` (`agent/context.py`, which today has only `user_id, timezone, platform, run_id`) and set it where the runner builds the context, so agent artifacts get `source_conversation_id`.
- Content never goes into `output` (`_stored_output` would persist it into `messages.content`); only ids and titles do.
- Docstrings tell the model when to use them: substantial standalone content (reports, tables, pages, >~40 lines, things you'll revise). Not short answers. Prefer `edit_artifact` for small changes. Call `read_artifact` before editing an artifact made outside this conversation.
- `TOOL_TIMEOUTS`: default is fine (DB + file store).
- Demo/scripted model (`agent/demo.py`): add one scripted `create_artifact` call so the keyless demo shows the feature.

- `create_artifact`, `edit_artifact` and `rewrite_artifact` produce the same result shape, so all three open the panel.
- The system prompt (`agent/middleware.py`) tells the model to put substantial standalone content in artifacts and to reply with a one-line summary.

### Stream + history — `backend/src/agent/runner.py`, `history.py`

- **Tool-call inputs are compacted.** String arguments over 1000 chars become a 200-char preview + `…[N chars]` in the `tool_call` event and the stored message. Otherwise every `create_artifact` would save the full HTML into `messages.content` and replay it in the next 20 turns of history. The run itself still gets the full arguments.

Mirrors the existing `image` event:

- `_tool_result_events`: if the tool's artifact dict has `lifeos_artifact`, append `{"type": "artifact", "id", "version", "title", "artifact_type", "url", "preview"?}` after the `tool_result`.
- `RunRecorder.add`: persist an `{"type": "artifact", …}` block.
- `history.py`: `artifact` blocks are UI-only and not replayed (like image/citation); the model already has the ids from the tool result text.
- Update `specs/002-agent-loop/contracts/chat-stream.md` with the new event.

## Web UI — `frontend/`

### Types and API

- `types/index.ts`: `ArtifactBlock {type:'artifact'; id; version; title; artifact_type:'markdown'|'html'}`, added to `ContentBlock`. `Artifact`, `ArtifactVersion`, `ArtifactContent` interfaces.
- `services/artifactsApi.ts`: one function per route, same style as `documentsApi.ts`.

### Components — `components/Artifacts/`

- **`ArtifactRenderer`** `{type, content}`. This is the only place content is rendered.
  - Markdown: `ReactMarkdown` + `remarkGfm` + the code renderer `TextBlock` uses (extract a shared `markdownComponents`). **No `rehype-raw`**, so raw HTML inside Markdown stays inert.
  - HTML: `<iframe sandbox="allow-scripts" srcdoc={wrap(content)} referrerPolicy="no-referrer" />`, where `wrap` puts the CSP meta tag first in `<head>` (creating `<head>` if missing):
    ```
    default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com;
    style-src 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com https://fonts.googleapis.com;
    font-src https://fonts.gstatic.com data:; img-src data: blob: https:; media-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'
    ```
    No `allow-same-origin`, `allow-popups`, `allow-top-navigation` or `allow-forms`. A meta CSP the artifact adds itself can only make things stricter.
  - Never `dangerouslySetInnerHTML` for artifact HTML.
  - **The meta tag goes at the very start** (after a leading doctype only), never after a searched-for `<head>`: that tag could sit inside a comment (`<!-- <head> -->`), which would comment the policy out. Implemented in `components/Artifacts/sandbox.ts`.
  - `'unsafe-eval'` is allowed because common chart/templating libraries need it; it stays inside the opaque-origin sandbox.
  - The opaque origin also means `localStorage`/`sessionStorage`/cookies throw inside artifacts; the `create_artifact` docstring tells the model.
  - **Verified in headless Chrome** (harness built from the real `sandbox.ts`): fetch blocked by `connect-src`, a non-allowlisted script blocked, Chart.js from jsdelivr loads, parent `localStorage` unreachable (`SecurityError`, origin `null`), and both the comment-`<head>` trick and an artifact declaring its own permissive CSP stay blocked.
- **`ArtifactViewer`**: header (title, version picker `v3 · 2 Dec 07:00 · cron`, Preview/Source toggle, Copy, Download, Open full page, Restore when viewing an old version), body = renderer or `<pre>` source. "Edit" switches Source to a textarea; Save → `POST /versions`.
- **`ArtifactPanel`**: right-hand, resizable (drag handle, width saved in localStorage), close button, wraps `ArtifactViewer`. On narrow screens it's a full-screen overlay.
- **`ArtifactBlock`** (in `Chat/ContentBlocks/`): a card with icon by type, title, "v2", click → open panel. `MessageBubble` renders it.

### Chat behaviour

- `ChatPage` holds `openArtifact: {id, version} | null`.
- When a streamed `artifact` event arrives in the **live** response, open the panel on that id/version. Older messages don't auto-open.
- The card opens the version it recorded, and the version picker reaches the rest.

### Pages and routes

- `pages/ArtifactsPage.tsx` at `/artifacts`: search box, list (title, type chip, source chip, updated, version count), "New" → dialog with **Upload file** / **Paste** (title, type select, textarea). Row actions: rename, delete (confirm dialog).
- `pages/ArtifactPage.tsx` at `/artifacts/:id`: full-width `ArtifactViewer`, `?v=` selects a version. This is the URL Slack and the extension link to.
- Sidebar nav entry "Artifacts" in `components/Layout`.

## Cron — `backend/src/services/cron_jobs.py`

- `daily_news_digest`: after `build_news_digest`, if `digest.ok` and a user exists, call `artifact_service.upsert_cron(user.id, "daily_news_digest", title="Daily briefing", type=MARKDOWN, content=<markdown>, note=<date>)`, then append `\n\n<{PUBLIC_APP_URL}/artifacts/{id}?v={n}|Open in LifeOS>` to the `JobResult` text. A failed artifact write logs and still returns the digest; the DM must not depend on it.
- The digest text is Slack mrkdwn. **Chosen:** convert it with `slack_to_markdown_document` (`services/slack_markdown.py`, where `slack_to_markdown` moved from `agent/tools.py`). It makes line structure explicit: bold first line → `#`, bold lines → `##`, `•` → `-`, other lines → paragraphs, because Markdown joins single newlines. That avoids a second renderer to keep in sync with `render_briefing`.
- New internal job `prune_artifact_versions` (`internal=True`, `agent_visible=False`, daily at `"45 3 * * *"`, after `prune_agent_checkpoints`): `prune_cron_versions(settings.ARTIFACT_CRON_KEEP_VERSIONS)`. It deletes old version rows and their blobs; `current_version` is never pruned.

## Other clients

- **Slack** (`slack_bot/src/stream_format.py`): `TOOL_LABELS` for the five tools; on `artifact` event, append `\n📄 <{PUBLIC_APP_URL}/artifacts/{id}?v={version}|{title}>\n`. The URL comes from the event (add `url` to the event server-side) so the bot needs no new setting. Markdown preview: the backend adds `preview` (first ~500 chars) for Markdown artifacts, and the bot shows it as a quote.
- **Chrome extension** (`chrome_extension/sidepanel/`): render the `artifact` block as a link card opening `url` in a new tab, plus the preview for Markdown.
  - **Not done.** The extension's stream parser (`chrome_extension/src/lib/api.ts`, with `storage.ts`) was never committed: the root `.gitignore` rule `lib/` matches it. So the extension does not build from the repo, and there's no parser to extend. Restore those files (and un-ignore the folder) first.
- So the `artifact` stream event carries: `id, version, title, artifact_type, url, preview?`.

## Security notes

- **Threat**: artifact HTML is written by an agent that reads untrusted web content (news, URL ingest), so a prompt injection could plant script.
- **Contained**: the sandbox without `allow-same-origin` gives an opaque origin. The script can't read the app's localStorage/JWT, cookies or DOM, and can't call the API as you.
- **Contained**: CSP `connect-src 'none'` + `form-action 'none'` + scripts only from 3 CDNs block fetch/XHR/beacons/form posts.
- **Accepted residual risk**: `img-src https:` (needed for images in reports) and the frame navigating itself (`location = "https://x/?d=…"`, which CSP can't block) can still leak **the artifact's own content**. Nothing else is reachable from the sandbox, and it's a single-user app. Revisit `img-src` if artifacts ever hold sensitive data.
- **Residual risk**: the CDN allowlist hosts arbitrary npm packages, so "only CDNs" limits where code is loaded from, not what it does. The protection comes from `connect-src 'none'`.
- **Markdown**: rendered without raw HTML; `react-markdown` already sanitises link protocols (`javascript:` is dropped).
- **Upload**: file is decoded as UTF-8 (reject otherwise), size-capped before reading fully, and the extension/type is checked against the allowlist. The `LocalFileStore` path check already guards keys, and keys are built server-side from UUIDs only.

## Testing

Backend (`backend/tests/`, network-free; local file store in a tmp dir):

- `test_artifact_service.py`: create → v1; add_version → v2; unchanged content → no new version; edit with 0/1/2 matches; restore adds a version with a note; size cap; other user's id → not found; delete removes all blobs; prune keeps the newest 90 and the current one; concurrent `add_version` gets distinct numbers.
- `test_artifacts_api.py`: each route, including multipart upload (md/html/bad extension/non-UTF-8) and user scoping.
- Agent (`agent_helpers.use_script`/`run_turn`): a scripted `create_artifact` turn emits `tool_result` then `artifact` and persists the block; `edit_artifact` mismatch comes back to the model as a tool error; history replay skips artifact blocks.
- Cron: `daily_news_digest` with a stubbed digest makes v1, then v2 on a second run under the same artifact; artifact failure still returns the digest.
- Slack: `test_stream_format.py` case for the `artifact` event.

Frontend: `ArtifactRenderer` puts the CSP meta tag first in `<head>` (with and without an existing `<head>`) and the iframe has exactly `sandbox="allow-scripts"`.

Manual check (`/run`): ask the chat for "an HTML page with a Chart.js bar chart of my tasks by status". Check that the panel opens, the chart renders from jsdelivr, a `fetch('https://example.com')` in the page is blocked (console), and editing the title colour via chat produces v2 with v1 still viewable.

## Phases

1. **Backend + storage**: models, migration 0006, `artifact_service`, API, settings, service/API tests.
2. **Agent**: five tools, `artifact` stream event + persistence + history skip, demo script, chat-stream contract doc, agent tests.
3. **Web UI**: types/API client, renderer, viewer, panel, chat card + auto-open, library and full-page routes, nav.
4. **Cron + clients**: news digest → artifact, prune job, Slack and extension link cards, `PUBLIC_APP_URL` in docker-compose/README.

## Out of scope (later)

Multi-file bundles (served from an isolated origin) · React/JSX, SVG, Mermaid · live streaming into the panel · knowledge-base indexing · a postMessage bridge to LifeOS data · public sharing links · CodeMirror editor.
