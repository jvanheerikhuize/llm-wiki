---
id: FCT-0008
title: Tool-server writes stay staged in the working tree and can be disabled via read-only mode
status: active
evidence: Proven in archived knowledge-base agent integrations where exposing retrieval, inspection, and staged proposal operations over a structured tool protocol prevented shell-scraping while keeping version-control review as the durable write gate.
---

Exposing knowledge-base operations through a structured request-response tool interface lets agents query, inspect, and propose updates without parsing unstructured command output. Separating read operations from write operations allows a strict read-only mode that drops all mutating tools, while write operations in default mode stage validated edits in the working tree without committing so human review remains the durable gate.
