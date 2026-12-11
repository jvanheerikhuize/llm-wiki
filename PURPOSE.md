# Purpose

**Problem:** Projects and agents working on external domains need a persistent, file-based reference wiki of sources, entities, and concepts with ranked search, confidence decay, contradiction review, and wikilink traversal — without running a database or vector service.

**Audience:** Developers, researchers, and AI coding agents who need a reusable, scaffoldable domain-wiki template with a deterministic CLI and stdio MCP interface.

**Key constraints:** Must be searchable (BM25 ranking with read-time confidence decay), support wikilinks for navigation, auto-generate schema and templates from a canonical manifest, expose a read-only-capable stdio MCP server, and scaffold cleanly into target repositories.

**Success metric:** A user or agent can scaffold a clean knowledge base into any repository, ingest sources, retrieve a token-budgeted context pack or BM25-ranked page via CLI or MCP, and review paraphrase/contradiction candidates without hunting through scattered docs.
