# Feature Specification: Daily News Digest, TinyFish Service & Scheduled Jobs Management

**Feature Branch**: `tasks/daily_news`
**Created**: 2026-11-28
**Status**: Design agreed (grilling session), not yet implemented
**Input**: "I want to add a daily get news task", plus integrating TinyFish into the app, a UI page to manage scheduled jobs with a manual trigger, and triggering jobs from chat (web, Slack, extension).

Delivered as **one PR**.

## Problem Statement

- There is no news digest. The closest job, `crypto_price_update` (`backend/src/services/cron_jobs.py`), fetches prices from an external API and DMs them; news should follow the same fetch → format → DM shape.
- Jobs are code-only (`@cron_service.register`) with no visibility: no way to see when they last ran, whether they failed, to pause one, or to run one now.
- `AsyncIOScheduler()` is built without a timezone, and the container clock is UTC, so `daily_task_digest` at `"0 9 * * *"` actually fires at 16:00 in Vietnam.
- The app has no web search or clean page fetch. Knowledge-base URL ingest (`services/rag/fetch.py`) fetches raw HTML with `httpx`.

## Decisions

| # | Decision | Chosen | Rejected and why |
|---|---|---|---|
| 1 | News source | TinyFish Search (`domain_type=news`) for topics + Hacker News front page | RSS: duplicates TinyFish coverage and needs feed maintenance (can be added later as another `NewsSource`). NewsAPI-style APIs: key + quota. |
| 2 | TinyFish scope | Reusable service `services/tinyfish.py` (search + fetch) | Inline in the news job: knowledge-base ingest will reuse `fetch` later. |
| 3 | Digest style | LLM briefing, with a raw-headline fallback | Raw headlines only: duplicates and no "trend" view. |
| 4 | Timezone | Per-job `tz` on `register()`, default from `Settings.CRON_TIMEZONE` | Hardcoded UTC cron. Reading `UserSettings.timezone` with an hourly check: more moving parts. |
| 5 | Time | News at 07:00 `Asia/Ho_Chi_Minh`; `daily_task_digest` moves to 09:00 local through the same default | — |
| 6 | Topics | Defined in code (`NEWS_TOPICS`); global plus one Vietnam-markets query; English briefing | Topics in DB or Settings: not needed until they change often. |
| 7 | Source abstraction | `NewsSource` protocol; one failing source does not sink a topic | Flat code: makes adding RSS or new sources harder. |
| 8 | LLM output | Structured `Briefing` (Pydantic) referencing input item IDs; our renderer builds links | Free-text Slack markdown: hallucinated URLs, format drift. |
| 9 | Digest history | **None.** DM only. | `news_digests` table: the user doesn't need news history. Accepted cost: ongoing stories may repeat on consecutive days; no double-send guard across multiple replicas. |
| 10 | Manual runs and testing | `scripts/run_news_digest.py` (`--dry-run`, `--no-llm`) + network-free tests | — |
| 11 | Jobs UI | View, Run now, Pause/Resume, persisted **latest** run state | Editing cron expressions in the UI: conflicts with code definitions. Schedules stay code-only. |
| 12 | Schedule overrides | None: no override columns | Overriding cron in the DB: same conflict with code as #11. |
| 13 | Chat tools | `list_scheduled_jobs`, `run_scheduled_job`, `set_scheduled_job_enabled` | Trigger only: the model would guess job names, and you couldn't ask "did it run?". |
| 14 | Chat-triggered output | Shown in the chat **and** a Slack DM copy | Slack only: you'd switch apps for what you asked for in the chat. |
| 15 | Delivery | One PR | Stacked PRs. |

## Architecture

### 1. TinyFish service — `backend/src/services/tinyfish.py`

Generic client with no news-specific code.

- REST: `GET https://api.search.tinyfish.ai` (search) and `POST https://api.fetch.tinyfish.ai` (fetch), with the `X-API-Key` header. Search and fetch are free. Verify parameter names against https://docs.tinyfish.ai/search-api before implementing.
- `Settings.TINYFISH_API_KEY: str = ""`. An empty key means the service is disabled: `is_enabled()` returns False, and callers log and skip (same as `send_slack_dm`).
- API:
  ```python
  async def search(query, *, domain_type="web", recency_minutes=None, include_domains=None,
                   exclude_domains=None, location=None, language=None, page=0) -> list[SearchResult]
  async def fetch(urls, *, format="markdown") -> list[FetchResult]   # per-URL error field
  class TinyFishError(Exception)
  ```
- `SearchResult`: `title, url, snippet, site_name, publisher, date`. `FetchResult`: `url, text, title, error`.
- Timeouts with `httpx.AsyncClient`; HTTP and parse errors raise `TinyFishError`.
- **Later (not in this PR):** knowledge-base URL ingest uses `fetch(format="markdown")` as an alternative backend inside `rag/ingest.py:_load_original` and stores the page as `text/markdown`.

### 2. News digest — `backend/src/services/news/`

```python
@dataclass
class NewsItem:
    id: str              # short prompt ID: t3, f7, hn2
    title: str
    url: str
    publisher: str | None
    published_at: datetime | None
    snippet: str | None
    score: int | None    # HN points

class NewsSource(Protocol):
    name: str
    async def fetch(self) -> list[NewsItem]
```

Sources:

- `TinyFishSearchSource(query, domain_type="news", recency_minutes=1440, location=None, language="en")`
- `HackerNewsFrontPage(limit=15)` reads `https://hn.algolia.com/api/v1/search?tags=front_page` and keeps the top items by `points`. HN discussion links are used when a story has no URL.

Topics (`NEWS_TOPICS`, in code):

```python
NewsTopic("Tech & AI", sources=[
    TinyFishSearchSource("AI model release OR launch"),
    TinyFishSearchSource("technology industry news"),
    TinyFishSearchSource("startup funding round"),
    HackerNewsFrontPage(limit=15),
])
NewsTopic("Markets & Finance", sources=[
    TinyFishSearchSource("stock market today"),
    TinyFishSearchSource("Federal Reserve interest rates inflation"),
    TinyFishSearchSource("bitcoin crypto market"),
    TinyFishSearchSource("VN-Index chứng khoán", location="VN", language="vi"),
])
```

Pipeline (`build_news_digest() -> JobResult`):

1. Fetch every source concurrently (`asyncio.gather(..., return_exceptions=True)`). Failures are logged per source.
2. Per topic: dedupe by normalised URL, cap at about 25 items, and assign IDs.
3. If every source for every topic failed, return `ok=False` and "⚠️ Couldn't fetch news right now."
4. LLM step, following the `services/nlp.py` pattern. Provider and model come from the user's `UserSettings` (`get_chat_provider(...).get_langchain_llm(streaming=False).with_structured_output(Briefing)`).
   ```python
   class Story(BaseModel):
       headline: str          # ≤ 90 chars, merged story
       why_it_matters: str    # one sentence
       item_ids: list[str]
   class TopicBriefing(BaseModel):
       topic: str
       trend: str             # one-line trend of the day
       stories: list[Story]   # 3–5
   class Briefing(BaseModel):
       topics: list[TopicBriefing]
   ```
   Prompt: group duplicate coverage into one story, rank by significance (HN points count as an interest signal), and write in English, including for Vietnamese inputs.
5. Render to Slack mrkdwn: `• *headline* — why (<url|Publisher>, <url|HN 412 pts>)`. Unknown `item_id`s are dropped, and so is a story left with no valid sources. URLs always come from `NewsItem`, never from the model.
6. Fallback: if there's no API key, or the LLM raises or fails validation, render the top ~8 raw headlines per topic with the same renderer helpers, and log a warning.

Registered as `@cron_service.register("0 7 * * *", name="daily_news_digest")`, inheriting `CRON_TIMEZONE`.

### 3. Job runtime — `backend/src/services/cron_service.py`

**Produce/deliver split.** Jobs return a result. They no longer call `send_slack_dm` directly.

```python
@dataclass
class JobResult:
    text: str | None     # None means nothing to deliver (e.g. no overdue tasks)
    ok: bool = True

@cron_service.register(cron_expr, name=None, tz=None, agent_visible=True, internal=False)
```

- Every existing job in `cron_jobs.py` is refactored to return `JobResult`. `hourly_task_reminder` returns the combined reminder text and still flips `reminder_sent`.
- `prune_agent_checkpoints` and `rag_digest_sweep` are `internal=True, agent_visible=False`.
- `tz` falls back to `Settings.CRON_TIMEZONE` (default `"UTC"`; set it to `Asia/Ho_Chi_Minh` in `.env`). It is passed to `add_job(timezone=ZoneInfo(...))`.
- **Run wrapper** `run_job(name, trigger: "schedule" | "ui" | "chat") -> JobResult`:
  - refuses if the job is already `running` and returns "already running since …";
  - records `running` and then `ok` or `error` with duration, error and output text;
  - delivers: a Slack DM for every trigger, when `text` is set. The chat trigger also returns the text to the caller.
  - Manual triggers (`ui`, `chat`) ignore `enabled`. Pause stops only the schedule.
- **Pause/Resume:** `set_enabled(name, enabled)` persists the flag and calls `scheduler.pause_job` or `resume_job` live.
- **Startup:** register jobs from code, load `cron_job_states`, pause jobs with `enabled=false`, and reset any row stuck at `running` to `error: interrupted by restart`. Rows for job names that are no longer registered are ignored.
- Schedules are **code-only**. There is no UI or DB override.

### 4. Data model — migration `0005_cron_job_states`

```python
class CronJobState(Base):
    __tablename__ = "cron_job_states"
    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(20))   # running | ok | error
    last_duration_ms: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_output: Mapped[str | None] = mapped_column(Text)
    last_trigger: Mapped[str | None] = mapped_column(String(20))  # schedule | ui | chat
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
```

Latest state only, with no run history.

### 5. REST API — `backend/src/api/cron_jobs.py`

Guarded by `get_current_user` (not the "first user" pattern).

| Method | Path | Behaviour |
|---|---|---|
| `GET` | `/cron-jobs` | All registered jobs: `name, description (docstring), cron_expr, timezone, next_run_at, enabled, internal, last_run_at, last_status, last_duration_ms, last_error, last_output, last_trigger` |
| `POST` | `/cron-jobs/{name}/run` | Starts a background run (`trigger="ui"`) → `202`; `409` if already running; `404` for an unknown name |
| `PATCH` | `/cron-jobs/{name}` | `{ "enabled": bool }` → updated job |

### 6. Frontend — `/scheduled-jobs`

- `frontend/src/pages/ScheduledJobsPage.tsx` inside the existing `Page` layout; route in `App.tsx`; nav entries in `components/Layout/Sidebar.tsx` and `MobileNav.tsx`.
- `frontend/src/services/cronJobsApi.ts` and types in `src/types`.
- One row per job: name, description, schedule, timezone, next run (local), enabled toggle, last run (time, status badge, duration, trigger) and a **Run now** button.
- Expanding a row shows `last_output` or `last_error`.
- Pausing an `internal` job asks for confirmation.
- After Run now, the page polls `GET /cron-jobs` until the status leaves `running`.
- Follow `DESIGN.md` for styling.

### 7. Chat agent tools — `backend/src/agent/tools.py`

The tools work across web, Slack and the Chrome extension through the shared agent. They only see `agent_visible` jobs.

- `list_scheduled_jobs()` returns name, description, schedule, timezone, next run (in the user's timezone), enabled and last status/time/error.
- `run_scheduled_job(name)` calls `run_job(name, trigger="chat")` and waits up to **90s**, then returns the output text so the agent shows it in the conversation. The Slack DM copy is still sent. On timeout it returns "still running; it will DM you when done", and the run continues.
- `set_scheduled_job_enabled(name, enabled)` pauses or resumes. The system prompt asks the model to confirm before pausing.
- Unknown or hidden names raise `ToolError`.

## Manual run — `backend/scripts/run_news_digest.py`

Run from `backend/` so `.env` loads.

- `python scripts/run_news_digest.py --dry-run` prints per-source item counts and the rendered text, without sending a DM.
- `--no-llm` forces the raw-headline renderer.
- Without flags, it runs the real job and sends the DM.

## Testing — `backend/tests/`

No network in tests.

- `test_tinyfish.py`: `httpx.MockTransport` checks the query params and the `X-API-Key` header, response parsing, that a missing key means disabled, and that HTTP errors raise `TinyFishError`.
- `test_news_digest.py`:
  - HN Algolia fixture parsing;
  - URL dedup and the per-topic cap;
  - one failing source doesn't sink a topic, and all failing gives `ok=False`;
  - the renderer drops unknown IDs and stories with no sources;
  - the LLM step uses a stub returning a fixed `Briefing`, and a stub that raises, which triggers the fallback.
- `test_cron_jobs.py` (DB):
  - the run wrapper records `ok`, `error` and duration;
  - a concurrent run is refused;
  - pause persists and manual runs ignore it;
  - startup resets `running`;
  - delivery calls the Slack DM (faked) for every trigger.
- `test_cron_jobs_api.py`: auth is required, `GET` lists jobs, `POST run` returns `202`/`409`/`404`, `PATCH` sets enabled.
- Agent tools go through `scripted_model` (`agent_helpers.use_script`): list, run (returns the output), pause, and a hidden job giving a `ToolError`.

## Configuration

| Var | Default | Note |
|---|---|---|
| `TINYFISH_API_KEY` | `""` | Get one at https://agent.tinyfish.ai/api-keys. Empty disables TinyFish sources. |
| `CRON_TIMEZONE` | `"UTC"` | Set to `Asia/Ho_Chi_Minh`. |

Document both in `specs/001-lifeos-assistant/quickstart.md` and `AGENTS.md`.

## Out of Scope / Later

- Knowledge-base URL ingest via TinyFish Fetch.
- RSS sources.
- Editing schedules in the UI (rejected: conflicts with code definitions).
- Storing news history, cross-day story dedup, and a guard against double sends from multiple replicas.
- Configurable topics or delivery hour in Settings.
- TinyFish web automation and monitors (paid).
