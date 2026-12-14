# Brief: llm-wiki

Persistent, file-based domain knowledge base (Karpathy's "LLM wiki" pattern): sources are compiled once into an
interlinked Markdown wiki that an agent keeps current. Plain files, a CLI, a stdio MCP server and a published site.

## Map
```text
llm-wiki/
├── knowledge/AGENTS.md         single entry point for agents; read before touching knowledge/
├── knowledge/manifest.yaml     single source of truth: page types, fields, confidence and decay policy
├── knowledge/wiki/             the wiki pages
├── knowledge/raw/              immutable ingested sources
├── knowledge/inbox/            sources waiting to be ingested
├── knowledge/tools/kb.py       CLI: lint, index, scaffold, viz, search, ingest, verify
├── knowledge/tools/mcp_server.py  stdio MCP server
├── knowledge/index.md          catalog rebuilt from page frontmatter
├── .specs/records/             spec records: the source of truth for behaviour
├── TECH_STACK.md               stack and design-system binding
└── tests/                      retrieval, decay, MCP, search and scaffold tests
```

## Check
`python3 knowledge/tools/kb.py lint --strict`

## Do not edit
1. `knowledge/index.md`: `python3 knowledge/tools/kb.py index`.
2. `knowledge/_schema/`, `knowledge/_templates/`: `kb.py scaffold`; `knowledge/mkdocs.yml`: `kb.py viz`.
3. `knowledge/raw/`: never edited. `specs/`: rendered from `.specs/records/`.

## Rules
1. Cross-reference with `[[topic]]` wikilinks; every claim cites its source.
2. Records stay stack-agnostic; the design system is `asdlc-meta-designsystem@latest`.
