---
title: Embeddings fail loudly without an API key instead of using fake vectors
author: Vinhhh
date: 2026-11-28
standing: true
id: l-8edebba2
scope: repo
status: active
src: init-review
---

## Decided
- Placeholder vectors silently polluted retrieval, so missing keys now raise a clear error.
- In the code: Only OpenAI text-embedding-3-small is supported; never reintroduce the [0.1]*1536 placeholder. Embedding model is stored per document.

_From PR #26 here, Oct 13._
