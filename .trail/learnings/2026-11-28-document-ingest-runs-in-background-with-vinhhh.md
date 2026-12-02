---
title: Document ingest runs in background with status column as the queue
author: Vinhhh
date: 2026-11-28
standing: true
id: l-af00e90e
scope: repo
status: active
src: init-review
---

## Decided
- Uploads return immediately and a periodic sweep resumes stuck documents, avoiding a separate queue system.
- In the code: Upload returns 202; documents.status (UPLOADED/DIGESTING/ERROR) drives the in-process asyncio worker (2 concurrent). Sweep at startup and every 5 min resumes UPLOADED and DIGESTING stuck >10 min.

_From PR #26 here, Oct 13._
