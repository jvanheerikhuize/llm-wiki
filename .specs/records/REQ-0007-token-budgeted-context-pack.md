---
id: REQ-0007
title: Token-budgeted context pack with provenance and reach reporting
status: active
because: [FCT-0004, FCT-0005, FCT-0006]
---

## Statement
The toolchain MUST assemble a paste-ready context pack ordered by ranked relevance up to a configurable token budget. Each included page MUST carry provenance showing its type, status, effective confidence (including recorded confidence when aged), last verification date, relative source path, and relevance score. When the next ranked page exceeds the remaining budget, the assembler MUST trim it at a paragraph boundary within the budget rather than overshooting, and the pack header MUST report the stopping reason (budget, limit, or match exhaustion) and query reach (reachable versus unreachable pages).

## Acceptance
- Given a populated corpus and a query with a finite token budget
- When the context assembly operation runs
- Then total assembled tokens do not exceed the budget, boundary entries are trimmed cleanly with a marker, aged entries display both effective and recorded confidence, and stopping reason plus query reach are reported
