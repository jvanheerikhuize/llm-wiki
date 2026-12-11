# LLM Wiki — Technology Stack Reference

This document lives **outside** the epistemic specification corpus (`.specs/records/`) so that all assumptions (`ASM`), facts (`FCT`), questions (`QST`), requirements (`REQ`), and specifications (`SPC`) remain 100% technology-stack-neutral.

Spec-Blueprint: asdlc-meta-specs@latest
Design-System: asdlc-meta-designsystem@latest

---

## Current Knowledge Base Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **CLI & Toolchain** | **Python 3.10+** + **`PyYAML`** + **`jsonschema`** (`knowledge/tools/kb.py`) | Zero-service command-line toolchain (`scaffold` incl. `--to <target-repo>`, `new`, `ingest`, `search` (BM25 + read-time decay), `context` (token-budgeted pack), `eval` (golden retrieval metrics), `candidates` / `judge` (nearest-neighbour paraphrase & contradiction review), `mcp` (stdlib stdio MCP server), `index`, `lint`, `verify`, `viz`, `purge`). |
| **Agent Tool Server** | **Python stdlib JSON-RPC 2.0 over stdio** (`knowledge/tools/mcp_server.py`) | Model Context Protocol (MCP) stdio server exposing read tools (`context`, `search`, `get`, `status`, `candidates`, `eval`), page/contract resources (`kb://agents`, `kb://page/<id>`), and staged non-committed write tools (`propose_update`, `judge`), with `--read-only` to drop all write tools. |
| **Manifest & Schema** | **`knowledge/manifest.yaml`** -> **`knowledge/_schema/frontmatter.schema.json`** | Single source of truth generating Draft 2020-12 JSON Schema and page templates (`knowledge/_templates/*.md`). |
| **Binary Ingestion Adapters** | **`plaintext`** (stdlib), **`markitdown`** (Microsoft MarkItDown), **`docling`** (IBM Docling) | Pluggable extraction pipeline (`knowledge/ingest/adapters/`) converting raw documents into SHA-256-linked `wiki/sources/*.md` pages. |
| **Static Site Visualization** | **`mkdocs-material`** + **`pymdown-extensions`** + **`mkdocs-redirects`** + **`3d-force-graph`** | Primary static knowledge graph and searchable wiki published to GitHub Pages root (`/`). |
| **Design System & Spec Dashboard** | **ASDLC Meta-DesignSystem** (`asdlc-meta-designsystem@latest`) + **ASDLC Meta-Specs** (`asdlc-meta-specs@latest`) | `<ui-stat-tile>` KPI strip, `<ui-chip>` 2D/3D graph view switcher and `<ui-badge>` in `knowledge/wiki/index.md`; `tokens.css` and `mkdocs-theme.css` site-wide, with `assets/theme-sync.js` mirroring the palette to `data-theme` + bolted-on specification dashboard at `/specs/`. |

---

## Directory Layout

- `.specs/records/` — Hidden atomic epistemic specification records (`ASM`, `FCT`, `QST`, `REQ`, `SPC`).
- `specs/` — Auto-generated agent-facing specifications (`specs/README.md`, `specs/SPC-0001.md`, `specs/SPC-0002.md`, `specs/SPC-0003.md`, `specs/SPC-0004.md`).
- `knowledge/manifest.yaml` — Declarative knowledge base schema, confidence & decay policy, lint toggles, and adapter priority.
- `knowledge/tools/` — `kb.py` CLI and subcommands (`scaffold.py`, `new.py`, `ingest_cmd.py`, `search.py`, `context.py`, `eval_cmd.py`, `candidates.py`, `mcp_server.py`, `lint.py`, `verify.py`, `viz.py`, `purge.py`, `mkdocs_hooks.py`).
- `knowledge/_state/verdicts.json` — Content-digest-bound two-axis pair judgements (`verdict` + `agreement`) written by `kb judge` / MCP `judge`.
- `knowledge/_eval/golden.json` — Versioned task-shaped golden query fixture for `kb eval` and retrieval regression tests (`tests/`).
- `knowledge/raw/` — Immutable ingested source artifacts.
- `knowledge/wiki/` — Interlinked wiki pages (`sources/`, `entities/`, `concepts/`, `index.md`, `tags.md`).
