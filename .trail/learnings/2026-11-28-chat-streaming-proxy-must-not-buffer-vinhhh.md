---
title: Chat streaming proxy must not buffer responses or time out early
author: Vinhhh
date: 2026-11-28
standing: true
id: l-4ee1c399
scope: repo
status: active
src: init-review
---

## Watch out
- The chat stream is line-delimited JSON; buffering in nginx would hold back events. Dev proxy behaviour had to be matched in production.
- In the code: In frontend/docker/nginx.conf keep proxy_buffering off for /api/*, 300s timeout, 25 MB upload limit.

_From PR #29 here, Oct 13._
