---
id: FCT-0006
title: Token-budgeted context assembly and golden query evaluation measure what agents actually receive
status: active
evidence: Proven in archived knowledge-base retrieval experiments showing that rank metrics (top-1, MRR, recall@k) cannot detect context-pack shrinkage under a fixed token budget or thin rank-1 margins.
---

Rank metrics measure where an entry lands in a sorted list, whereas a context pack stops on a token budget and trims boundary entries. Measuring pack recall, mean pack size, query reach, rank-1 margin, and uncovered pages against a task-shaped golden query fixture detects both retrieval regressions and silent budget erosion before they degrade agent answers.
