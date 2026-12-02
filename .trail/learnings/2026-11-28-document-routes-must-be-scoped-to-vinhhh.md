---
title: Document routes must be scoped to the logged-in user
author: Vinhhh
date: 2026-11-28
standing: true
id: l-1706240f
scope: repo
status: active
src: init-review
---

## Watch out
- Uploads used to attach to the first user in the table, leaking data across users.
- In the code: All /documents routes require auth and filter by owner; return 404 (not 403) for other users' documents.

_From PR #26 here, Oct 13._
