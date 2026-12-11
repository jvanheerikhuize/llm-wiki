# Specifications Index

> **Auto-generated from `.specs/records/`.** Do not hand-edit files in `specs/`; update the atomic records in `.specs/records/` and re-render.

## Topological Build & Reading Order

| Spec | Tier | Status | Readiness | Depends On | Title |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [`SPC-0001`](SPC-0001.md) | `skeleton` | `active` | **100%** | — | Declarative manifest, source ingestion, and deterministic lint skeleton |
| [`SPC-0002`](SPC-0002.md) | `feature` | `active` | **100%** | SPC-0001 | Ranked search, claim verification, and interactive knowledge graph visualization |
| [`SPC-0003`](SPC-0003.md) | `feature` | `active` | **100%** | SPC-0002 | BM25 ranked retrieval, read-time confidence decay, budgeted context packs, and golden evaluation |
| [`SPC-0004`](SPC-0004.md) | `feature` | `active` | **100%** | SPC-0003 | Tool server, candidate judgement, and reusable target-repository scaffolding |

## Open Assumptions (Provisional Grounds)

- **`ASM-0001`**: Three fixed confidence bands (0.75 high, 0.45 medium, 0.30 unsourced cap) accurately separate trustworthy and provisional pages
