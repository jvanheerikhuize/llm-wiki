---
id: FCT-0005
title: Read-time confidence decay lowers effective trust without mutating stored pages
status: active
evidence: Proven in archived knowledge-base retrieval and verification workflows where stored confidence stays immutable on disk and decays on read past the verification window.
---

A recorded confidence score reflects how thoroughly a page was verified at the time it was checked, not how fresh that verification remains today. Applying time-based decay at read time past a configured grace window prevents unreviewed pages from outranking freshly verified ones while preserving the author's original score without silent file edits; re-verification restores full stored confidence.
