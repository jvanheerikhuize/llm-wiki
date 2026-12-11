---
id: REQ-0006
title: Term-frequency ranked search with read-time confidence decay
status: active
because: [FCT-0003, FCT-0004, FCT-0005]
---

## Statement
The search operation MUST score pages using field-weighted term-frequency and inverse-document-frequency ranking (BM25) across identifier, title, metadata, and body text, modulated gently by page type and read-time decayed effective confidence without mutating stored page files. It MUST support filtering by page type, limiting result count, and emitting structured machine-readable output.

## Acceptance
- Given a corpus of wiki pages with varying verification ages and confidence scores
- When a query is executed against the search operation
- Then pages are ranked by BM25 relevance nudged by decayed effective confidence, stored files remain unmodified, and optional type filters and result limits are honored
