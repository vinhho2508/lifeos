---
title: No npm workspaces; shared theme imported by relative path instead
author: Vinhhh
date: 2026-11-28
standing: true
id: l-a867c71d
scope: repo
status: active
src: init-review
touches:
  - packages/ui-theme/theme.css
---

## Decided
- CI and per-app lockfiles install each app independently, so workspaces would break that setup.
- In the code: Don't add npm workspaces. Import packages/ui-theme/theme.css via relative path from both the web app and the Chrome extension.

_From PR #24 here, Oct 13._
