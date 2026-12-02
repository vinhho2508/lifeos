---
title: Frontend image builds from repo root because app shares a theme package
author: Vinhhh
date: 2026-11-28
standing: true
id: l-68954087
scope: repo
status: active
src: init-review
touches:
  - packages/ui-theme/theme.css
---

## Watch out
- The web app imports the shared theme folder outside its own directory, so a build context limited to the frontend folder would miss it.
- In the code: Build frontend/Dockerfile with context = repo root (not ./frontend). Theme is packages/ui-theme/theme.css, imported by relative CSS path.

_From PR #29 here, Oct 13._
