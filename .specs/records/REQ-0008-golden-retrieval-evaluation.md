---
id: REQ-0008
title: Golden query retrieval evaluation and automated regression floors
status: active
because: [FCT-0004, FCT-0006]
---

## Statement
The toolchain MUST evaluate retrieval quality against a versioned golden query fixture containing task-shaped questions and expected page identifiers, reporting top-1 accuracy, mean reciprocal rank, recall at 3 and 5, recall at context pack, mean pack entry count, budget-bound share, link-neighbourhood ratio, median rank-1 margin, thin-win share, uncovered pages, and unresolved expectations. Automated tests MUST guard fixture integrity (no unresolved targets, no duplicate queries, no self-quoting, no excessive title overlap), retrieval floors, budget-sweep independence from rank metrics, and sensitivity against a degraded title-only ranker.

## Acceptance
- Given a versioned golden query fixture and the live corpus
- When the evaluation command and automated regression suite execute
- Then all summary metrics are computed accurately and the test suite fails if fixture integrity, retrieval floors, or degraded-ranker separation are violated
