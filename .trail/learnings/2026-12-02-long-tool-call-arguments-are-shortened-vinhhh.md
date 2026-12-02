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

## Watch out
Don't rely on stored tool_call inputs to recover content. Artifact content lives in the artifact store; the model gets it back with read_artifact.

In the code: backend/src/agent/runner.py `_compact_input`, `TOOL_INPUT_MAX_CHARS`, `TOOL_INPUT_PREVIEW_CHARS`; tests in backend/tests/test_agent_artifacts.py.
