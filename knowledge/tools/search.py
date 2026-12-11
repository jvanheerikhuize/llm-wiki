"""kb search — BM25 ranked search over frontmatter and body with read-time decay.

Scores every wiki page against a query using field-weighted Okapi BM25
(id, title, metadata, body) gently modulated by page type and read-time
decayed effective confidence. Pure stdlib + PyYAML, zero index files.

Usage:
    python tools/kb.py search <query> [--type concept,entity] [--limit N] [--json]
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import math
import re
import sys
from typing import Any

from _common import KB_ROOT, effective_confidence, iter_pages, load_manifest

BM25_K1 = 1.5
BM25_B = 0.75

# A term in the identifier or title says more about what a page covers than the
# same term mentioned once in the body. Weighting repeats the field's tokens.
FIELD_WEIGHTS = {"id": 3, "title": 3, "meta": 2, "body": 1}

# Gentle preference for synthesized wiki pages over raw source wrappers on ties.
TYPE_WEIGHTS = {
    "concept": 1.0,
    "entity": 1.0,
    "source": 0.9,
}

_WORD = re.compile(r"[a-z0-9][a-z0-9_.-]*")


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens, dropping single characters and punctuation edges."""
    return [
        t.strip(".-_")
        for t in _WORD.findall(str(text).lower())
        if len(t.strip(".-_")) > 1
    ]


def _serialize_meta(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(str(v) for v in value)
    if isinstance(value, dict):
        return " ".join(f"{k} {v}" for k, v in value.items())
    return str(value)


def _rel_path(path) -> str:
    try:
        return str(path.relative_to(KB_ROOT))
    except ValueError:
        return str(path.name)


def build_documents(
    pages=None,
    manifest: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Convert wiki pages into tokenized document records for BM25 ranking."""
    manifest = manifest or load_manifest()
    if pages is None:
        pages = list(iter_pages(manifest))
    docs: list[dict[str, Any]] = []
    for p in pages:
        fm = p.frontmatter or {}
        meta = " ".join(
            _serialize_meta(v)
            for k, v in fm.items()
            if k not in ("id", "title", "created", "updated", "last_verified", "confidence", "checksum")
        )
        fields = {
            "id": p.id.replace("-", " "),
            "title": str(fm.get("title", "")),
            "meta": meta,
            "body": p.body,
        }
        tokens: list[str] = []
        for field_name, weight in FIELD_WEIGHTS.items():
            tokens.extend(tokenize(fields[field_name]) * weight)
        docs.append({
            "id": p.id,
            "type": p.type,
            "path": p.path,
            "rel_path": _rel_path(p.path),
            "frontmatter": fm,
            "body": p.body,
            "links": p.links(),
            "tokens": tokens,
        })
    return docs


def _confidence_multiplier(effective_conf: float) -> float:
    """Gentle confidence nudge in [0.85, 1.10]: reorders near-ties, never outranks relevance."""
    clamped = max(0.0, min(1.0, float(effective_conf)))
    return 0.85 + 0.25 * clamped


def snippet(body: str, terms: set[str], width: int = 160) -> str:
    """Return the first prose line mentioning any query term, or the first non-empty line."""
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("---", "|", "#")):
            continue
        if terms & set(tokenize(stripped)):
            return stripped[:width] + ("…" if len(stripped) > width else "")
    for line in body.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(("---", "#")):
            return stripped[:width] + ("…" if len(stripped) > width else "")
    return ""


def rank(
    query: str,
    types: list[str] | set[str] | None = None,
    docs: list[dict[str, Any]] | None = None,
    manifest: dict[str, Any] | None = None,
    today: datetime.date | None = None,
) -> list[dict[str, Any]]:
    """Rank wiki pages against a query with BM25, type weight, and decayed confidence.

    Corpus statistics (`n`, `avgdl`, `df`) are computed across all `docs` so a
    page's score stays comparable regardless of caller type filters.
    Returns hits scoring above zero, best first.
    """
    q = tokenize(query)
    manifest = manifest or load_manifest()
    docs = build_documents(manifest=manifest) if docs is None else docs
    if not q or not docs:
        return []

    allowed_types = set(types) if types else None
    n = len(docs)
    avgdl = (sum(len(d["tokens"]) for d in docs) / n) or 1.0
    q_unique = set(q)
    df: collections.Counter[str] = collections.Counter()
    counts: list[collections.Counter[str]] = []
    for doc in docs:
        c = collections.Counter(doc["tokens"])
        counts.append(c)
        for term in q_unique:
            if c[term]:
                df[term] += 1

    today = today or datetime.date.today()
    hits: list[dict[str, Any]] = []
    for doc, c in zip(docs, counts):
        if allowed_types and doc["type"] not in allowed_types:
            continue
        dl = len(doc["tokens"]) or 1
        base = 0.0
        matched: list[str] = []
        for term in q:
            f = c[term]
            if not f:
                continue
            matched.append(term)
            idf = math.log(1.0 + (n - df[term] + 0.5) / (df[term] + 0.5))
            base += idf * (f * (BM25_K1 + 1.0)) / (
                f + BM25_K1 * (1.0 - BM25_B + BM25_B * dl / avgdl)
            )
        if base <= 0.0:
            continue

        fm = doc["frontmatter"]
        stored_conf = float(fm.get("confidence", 0.0) or 0.0)
        eff_conf, decayed_by, age_days = effective_confidence(fm, manifest, today=today)
        score = base * TYPE_WEIGHTS.get(doc["type"], 1.0) * _confidence_multiplier(eff_conf)
        hits.append({
            "id": doc["id"],
            "title": str(fm.get("title", doc["id"])),
            "type": doc["type"],
            "status": str(fm.get("status", "")),
            "path": doc["rel_path"],
            "confidence": round(stored_conf, 3),
            "effective_confidence": eff_conf,
            "decayed_by": decayed_by,
            "age_days": age_days,
            "last_verified": str(fm.get("last_verified") or ""),
            "score": round(score, 3),
            "bm25": round(base, 3),
            "matched": sorted(set(matched)),
            "snippet": snippet(doc["body"], q_unique),
            "body": doc["body"],
        })

    hits.sort(key=lambda h: (-h["score"], h["id"]))
    return hits


def _parse_types(raw: list[str] | None) -> list[str] | None:
    if not raw:
        return None
    out: list[str] = []
    for item in raw:
        for part in item.split(","):
            part = part.strip()
            if part:
                out.append(part)
    return out or None


def run(
    query: str,
    types: list[str] | None = None,
    limit: int | None = None,
    as_json: bool = False,
) -> int:
    if not query.strip():
        print("usage: kb search <query> [--type T] [--limit N] [--json]", file=sys.stderr)
        return 2

    hits = rank(query, types=_parse_types(types))
    if limit is not None and limit > 0:
        hits = hits[:limit]

    if as_json:
        payload = [{k: v for k, v in h.items() if k != "body"} for h in hits]
        print(json.dumps(payload, indent=2))
        return 0

    if not hits:
        print(f"no matches for '{query}'")
        return 0

    for h in hits:
        conf_note = f"conf={h['effective_confidence']}"
        if h["decayed_by"] > 0:
            conf_note += f"<-{h['confidence']}"
        line = f"{h['id']}  ({h['title']} · {h['type']} · {conf_note} · score={h['score']})"
        if h["snippet"]:
            line += f"\n    {h['snippet']}"
        print(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kb search")
    ap.add_argument("query", nargs="+", help="search query terms")
    ap.add_argument("--type", action="append", dest="types",
                    help="filter by page type (repeatable or comma-separated)")
    ap.add_argument("--limit", type=int, default=None, help="maximum results to return")
    ap.add_argument("--json", action="store_true", dest="as_json", help="emit JSON")
    ns = ap.parse_args(argv)
    return run(" ".join(ns.query), types=ns.types, limit=ns.limit, as_json=ns.as_json)


if __name__ == "__main__":
    raise SystemExit(main())
