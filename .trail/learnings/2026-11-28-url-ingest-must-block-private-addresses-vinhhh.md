---
title: "URL ingest must block private addresses, including after redirects"
author: Vinhhh
date: 2026-11-28
standing: true
id: l-65c161fb
scope: repo
status: active
src: init-review
---

## Watch out
- Fetching user-supplied URLs is an SSRF risk, so only public IPs are allowed and rechecked on each redirect.
- In the code: Keep the public-IP check on every redirect hop; cap fetch at 10 MB / 15 s.

_From PR #26 here, Oct 13._
