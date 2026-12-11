---
id: REQ-0009
title: Nearest-neighbour candidate blocking and two-axis pair judgement
status: active
because: [FCT-0004, FCT-0007]
---

## Statement
The toolchain MUST provide a candidate-blocking operation that computes each wiki page's nearest neighbours by token overlap (unioned in both directions) and lists unjudged, stale, duplicate, or contradicting pairs without deciding on them automatically. It MUST also provide a judgement operation that records two independent axes per pair—overlap verdict (`duplicate`, `overlap`, `distinct`) and optional agreement (`agree`, `contradict`)—bound to the content digest of both pages' claims so edits to either page reopen the pair while metadata-only updates do not, and standing contradictions MUST be surfaced during corpus verification.

## Acceptance
- Given a corpus of wiki pages with shared vocabulary
- When the candidate operation is run, a pair is judged along both overlap and agreement axes, and one page's body is later edited
- Then settled agreeing distinct or overlapping pairs leave the default candidate queue, contradicting pairs remain surfaced in verification, and editing either page marks the verdict stale and returns the pair to the queue
