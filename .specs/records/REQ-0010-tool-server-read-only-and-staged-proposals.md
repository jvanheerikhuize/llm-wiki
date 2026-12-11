---
id: REQ-0010
title: Structured tool server with read-only mode and staged update proposals
status: active
because: [FCT-0003, FCT-0006, FCT-0008]
---

## Statement
The toolchain MUST provide a zero-external-service request-response tool server over standard input/output that exposes read operations for ranked search, budgeted context packs, full page retrieval, verification status, candidate pairs, and retrieval evaluation, alongside readable page and contract resources. In default mode it MUST also expose staged write operations to propose validated page edits and record pair judgements directly in the working tree without committing, and when started in read-only mode it MUST omit and reject all write tools.

## Acceptance
- Given a client speaking the request-response tool protocol against the knowledge base
- When the server runs in default mode and in read-only mode
- Then default mode serves all read tools, resources, and staged non-committed write proposals with input and policy validation, while read-only mode omits write tools from discovery and rejects write calls with a protocol error
