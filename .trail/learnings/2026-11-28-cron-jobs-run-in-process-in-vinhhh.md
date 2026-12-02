---
title: "Cron jobs run in-process in the backend, replacing the separate worker"
author: Vinhhh
date: 2026-11-28
standing: true
id: l-4506f3c7
scope: repo
status: active
src: init-review
touches:
  - backend/src/services/cron_jobs.py
---

## Decided
- The old standalone reminder worker was broken and unused; one scheduler inside the backend is simpler.
- In the code: Add jobs in backend/src/services/cron_jobs.py with @register(cron_expr, name) and restart backend. No migrations needed.

_From PR #9 here, May 8._
