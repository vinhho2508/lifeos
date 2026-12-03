---
title: Long tool-call arguments are shortened before they reach the stream and stored chat history
author: Vinhhh
date: 2026-12-02
branch: feat/artifact
id: l-f4f3a1d4
scope: repo
status: active
src: agent
touches:
  - backend/src/agent/context.py
  - backend/src/agent/demo.py
  - backend/src/agent/history.py
  - backend/src/agent/middleware.py
  - backend/src/agent/runner.py
  - backend/src/agent/tools.py
  - backend/src/api/router.py
  - backend/src/core/database.py
  - backend/src/models/all_models.py
  - backend/tests/conftest.py
---

## Decided
Tool-call arguments longer than 1000 characters are cut to a 200-character preview plus a "…[N chars]" marker in the streamed tool_call event and in the saved assistant message. The running agent still receives the full arguments.

Why: artifact tools pass a whole Markdown/HTML document as an argument. Saved in full, it would be replayed in every later turn's history (last 20 messages), bloating each model call, and streamed to every client.
Artifact support in the extension was left out of specs/004-artifacts until the files are restored. Fix: add `!chrome_extension/src/lib/` to .gitignore and commit the original api.ts/storage.ts from whoever has them.

In the code: .gitignore line `lib/`; chrome_extension/sidepanel/components/ChatPanel.tsx imports; `git check-ignore -v chrome_extension/src/lib/api.ts` shows the match.
Both connection pools test a connection before handing it out. A chat turn failed with "The assistant failed (OperationalError)": LangGraph's checkpointer pool handed back a connection Postgres had already closed while it sat idle (the Mac slept / Docker's network dropped it), and the run died on its first query.

## Watch out
Don't rely on stored tool_call inputs to recover content. Artifact content lives in the artifact store; the model gets it back with read_artifact.

In the code: backend/src/agent/runner.py `_compact_input`, `TOOL_INPUT_MAX_CHARS`, `TOOL_INPUT_PREVIEW_CHARS`; tests in backend/tests/test_agent_artifacts.py.
The root .gitignore has a Python-style `lib/` rule. It also matches chrome_extension/src/lib/, where the side panel's API client and storage helpers live (ChatPanel imports sendChatMessage, getChatHistory, createTask from '@/lib/api' and settings helpers from '@/lib/storage'). Those files were never committed, so a fresh checkout of the extension fails to build, and changes to how it reads the chat stream (e.g. showing artifact cards) can't be made from the repo.
A new pool or engine needs the same setting, or the first request after an idle spell fails.

In the code: backend/src/agent/checkpointer.py passes check=AsyncConnectionPool.check_connection; backend/src/core/database.py creates the engine with pool_pre_ping=True. The log line to look for is "psycopg.OperationalError: consuming input failed: server closed the connection unexpectedly".
