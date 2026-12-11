---
id: SPC-0003
title: BM25 ranked retrieval, read-time confidence decay, budgeted context packs, and golden evaluation
status: active
tier: feature
depends_on: [SPC-0002]
requirements: [REQ-0006, REQ-0007, REQ-0008]
---

## Purpose
Upgrade corpus retrieval from substring matching to field-weighted BM25 ranking with read-time confidence decay, add token-budgeted provenance-rich context pack assembly, and establish an honest golden-query evaluation command and regression test suite.
