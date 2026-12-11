---
id: REQ-0011
title: Clean target-repository scaffolding and self-contained identity
status: active
because: [FCT-0001, FCT-0009]
---

## Statement
The scaffolding operation MUST support initializing a clean, empty knowledge base inside an external target repository directory without overwriting an existing destination, copying the manifest, generated schema and templates, toolchain, ingestion adapters, agent contract, empty directory structure, and validation workflow while excluding demonstration corpus pages. Repository configuration, packaging, workflows, and documentation MUST use self-contained paths and branding with no stale upstream framework directory references.

## Acceptance
- Given an empty target repository directory
- When target-repository scaffolding is invoked and the scaffolded copy's strict lint check is executed
- Then the target directory contains a working, empty knowledge base with zero demonstration pages, passes strict lint, refuses to overwrite on a second run, and contains no stale upstream framework directory paths
