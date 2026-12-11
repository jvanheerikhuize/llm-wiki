# LLM Wiki

A **persistent, file-based domain knowledge base** implementing Andrej Karpathy's
["LLM wiki"](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)
pattern: external sources are *compiled once* into an interlinked markdown wiki
and kept current by an agent — rather than re-derived from scratch on every query (RAG).

Everything lives in [`knowledge/`](knowledge/). It is plain files —
no database, no server, no infrastructure. Humans read it in any editor, on
GitHub, or on the [published wiki site](https://jvanheerikhuize.github.io/llm-wiki/);
agents read and maintain it through one entry point (`knowledge/AGENTS.md`)
or over stdio MCP (`knowledge/tools/mcp_server.py`).

## Why

> "The tedious part of maintaining a knowledge base is not the reading or the
> thinking — it's the bookkeeping." — Karpathy

That bookkeeping is exactly what an agent does well. This repo gives the agent a
**schema**, a **toolchain**, and a **contract** so the wiki stays consistent,
sourced, and trustworthy over time.

## Layout

| Path | Role |
|------|------|
| `knowledge/manifest.yaml` | **Single source of truth.** Defines page types, fields, confidence & decay policy, ingestion + viz config. |
| `knowledge/AGENTS.md` | **Single entry point** for any agent — vendor-neutral contract of how to read/write the KB. |
| `knowledge/index.md` | Human/agent catalog, auto-rebuilt from page frontmatter. |
| `knowledge/log.md` | Append-only change log. |
| `knowledge/inbox/` | Drop-zone for new files. `kb ingest` (no args) empties it into `raw/`. |
| `knowledge/raw/` | Immutable ingested source artifacts. Never edited. |
| `knowledge/wiki/` | The LLM-maintained wiki: `sources/`, `entities/`, `concepts/`. |
| `knowledge/_schema/` | JSON Schema generated from the manifest. |
| `knowledge/_templates/` | Page templates generated from the manifest. |
| `knowledge/_state/` | Content-bound pair judgements (`verdicts.json`) for `kb candidates` / `kb judge`. |
| `knowledge/_eval/` | Golden query fixture (`golden.json`) for `kb eval`. |
| `knowledge/ingest/` | Pluggable binary-ingestion adapters (plaintext, MarkItDown, Docling). |
| `knowledge/tools/` | The `kb` CLI and stdlib stdio `mcp_server.py`. |

## Quickstart

```bash
pip install -e ".[all]"          # or just: pip install pyyaml jsonschema
cd knowledge

python3 tools/kb.py scaffold      # regenerate schema + templates from manifest
python3 tools/kb.py scaffold --to /path/to/repo  # initialize a clean KB in a target repo
python3 tools/kb.py new <type> <id> [--title "..."]  # stamp a new page from its template
python3 tools/kb.py search <term> # BM25 ranked search with read-time confidence decay
python3 tools/kb.py context <query> --budget 4000 # token-budgeted context pack
python3 tools/kb.py eval          # evaluate retrieval against _eval/golden.json
python3 tools/kb.py candidates    # nearest-neighbour pairs for paraphrase/contradiction review
python3 tools/kb.py judge <a> <b> overlap --agreement agree
python3 tools/kb.py mcp [--read-only]  # serve over stdio MCP (JSON-RPC 2.0)
python3 tools/kb.py ingest        # drop file(s) in inbox/, then batch-ingest them all
python3 tools/kb.py ingest <file> # or convert one explicit binary/text source
python3 tools/kb.py index         # rebuild index.md from frontmatter
python3 tools/kb.py lint --strict # deterministic health checks
python3 tools/kb.py verify <id>   # assemble a page + sources for fact-checking
python3 tools/kb.py viz           # regenerate mkdocs.yml + the Mermaid graph
mkdocs build                      # render the static visualization site
```

## The `kb` operations

- **scaffold** — regenerate `_schema/` and `_templates/` from `manifest.yaml`, or pass `--to <target-repo>` to initialize a clean, empty KB inside another repository.
- **new** — stamp a page from `_templates/<type>.md` with `id`, today's dates, and `status: draft` pre-filled.
- **search** — field-weighted BM25 ranked search with read-time confidence decay and excerpts.
- **context** — assemble a token-budgeted, provenance-carrying context pack for a task.
- **eval** — evaluate BM25 retrieval (Hit@1, Hit@3, MRR, margin) against `_eval/golden.json`.
- **candidates** / **judge** — nearest-neighbour candidate blocking and two-axis (overlap + agreement) verdict ledger bound to content digests.
- **mcp** — stdlib JSON-RPC 2.0 stdio MCP server (`--read-only` drops write tools; `propose_update` and `judge` stage edits in the working tree without committing).
- **ingest** — with no args, batch-ingest everything dropped in `inbox/` (copy into `raw/`, convert, scaffold a `source` page, clear the inbox); with a path, ingest that one file. Auto-uses a local `.venv` for the optional adapters, so a single command "just works".
- **index** — rebuild the catalog blocks in `index.md`.
- **lint** — schema, broken-link, orphan, unsourced, confidence-cap, and staleness checks.
- **verify** — assemble a page with its cited sources so an agent can fact-check it, or sweep all pages and standing contradictions with `--all`.
- **viz** — emit `mkdocs.yml` + a confidence-colored Mermaid link graph.
- **purge** — empty the KB back to a clean state (dry-run by default; `--yes` to apply, `--raw`/`--wiki` to scope one layer).

## Confidence & fact-checking

Every page carries a `confidence` (0–1), a `status`
(`draft`/`verified`/`stale`/`disputed`), and `last_verified`. The policy in
`manifest.yaml` caps unsourced claims, ages out verifications, and bands
confidence (high/medium/low) — enforced deterministically by `lint` and
judged at the claim level by `verify`. See `AGENTS.md` §5.

## Design

See [`PLAN.md`](PLAN.md) for the research and plan, and
[`SOLUTION.md`](SOLUTION.md) for the solution design and how each requirement is met.

## License

MIT — see [LICENSE](LICENSE).

## Specifications

Epistemic specification records live in `.specs/records/` and render to [`specs/README.md`](specs/README.md).

---
