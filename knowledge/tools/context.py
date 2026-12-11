"""kb context — token-budgeted context pack with provenance and reach reporting.

Assembles ranked wiki pages best-first up to a configurable token budget,
trimming the boundary page at a paragraph break so the pack never overshoots.
Reports stored vs. read-time decayed confidence, stopping reason (budget,
limit, or matches), and query reach (reachable vs. unreachable pages).

Usage:
    python tools/kb.py context <query> [--budget 2000] [--type T] [--limit N] [--json]
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from typing import Any

from _common import load_manifest
from search import _parse_types, build_documents, rank

CHARS_PER_TOKEN = 4
DEFAULT_CONTEXT_BUDGET = 2000
TRIM_MARKER = "\n\n_(trimmed to fit the context budget)_"


def est_tokens(text: str) -> int:
    """Cheap character-based token estimate — no external tokenizer required."""
    return max(1, -(-len(text) // CHARS_PER_TOKEN))


def _trim_to_tokens(body: str, budget: int) -> str:
    """Cut a page body to a token budget at the last paragraph break that fits.

    Charges `TRIM_MARKER` against the same budget so the assembled pack never
    overshoots its configured token limit.
    """
    limit = budget * CHARS_PER_TOKEN - len(TRIM_MARKER)
    if limit <= 0:
        return ""
    head = body[:limit]
    cut = head.rfind("\n\n")
    if cut > limit // 3:
        head = head[:cut]
    return head.rstrip() + TRIM_MARKER


def _retrievable(docs: list[dict[str, Any]], types: list[str] | set[str] | None) -> int:
    if not types:
        return len(docs)
    allowed = set(types)
    return sum(1 for d in docs if d["type"] in allowed)


def context_pack(
    query: str,
    budget: int = DEFAULT_CONTEXT_BUDGET,
    types: list[str] | set[str] | None = None,
    limit: int | None = None,
    docs: list[dict[str, Any]] | None = None,
    manifest: dict[str, Any] | None = None,
    today: datetime.date | None = None,
) -> dict[str, Any]:
    """Build a paste-ready, token-budgeted context pack for a query."""
    manifest = manifest or load_manifest()
    docs = build_documents(manifest=manifest) if docs is None else docs
    hits = rank(query, types=types, docs=docs, manifest=manifest, today=today)

    retrievable = _retrievable(docs, types)
    reachable = len(hits)
    unreachable = max(0, retrievable - reachable)

    limited_out = 0
    if limit is not None and limit > 0:
        limited_out = max(0, len(hits) - limit)
        hits = hits[:limit]

    sections: list[str] = []
    used = 0
    included: list[dict[str, Any]] = []
    trimmed: list[str] = []

    for hit in hits:
        conf_str = f"{hit['effective_confidence']}"
        if hit["decayed_by"] > 0:
            conf_str = (
                f"{hit['effective_confidence']} "
                f"(recorded as {hit['confidence']}, aged {hit['age_days']}d)"
            )
        header = (
            f"### {hit['id']}  ({hit['type']}) — {hit['title']}\n"
            f"> status: {hit['status'] or 'unknown'} · "
            f"confidence: {conf_str} · "
            f"last verified: {hit['last_verified'] or 'never'} · "
            f"source: {hit['path']} · relevance: {hit['score']}\n\n"
        )
        header_tokens = est_tokens(header)
        remaining = budget - used - header_tokens
        if remaining <= 0:
            break

        body = hit["body"].strip()
        if est_tokens(body) > remaining:
            body = _trim_to_tokens(body, remaining)
            if not body:
                break
            trimmed.append(hit["id"])

        sections.append(header + body + "\n")
        used += header_tokens + est_tokens(body)
        included.append(hit)

    omitted = hits[len(included):]
    head = (
        f"# Context for: {query}\n\n"
        f"{len(included)} page{'' if len(included) == 1 else 's'} from the "
        f"knowledge base, most relevant first, ~{used} tokens "
        f"(budget {budget}).\n"
    )
    if omitted:
        remaining_count = len(omitted) + limited_out
        advice = "." if unreachable > remaining_count else " or narrow the query."
        head += (
            f"Stopped on budget, not on matches: the next page "
            f"({omitted[0]['id']}, relevance {omitted[0]['score']}) did not "
            f"fit, and {remaining_count} ranked match"
            f"{'' if remaining_count == 1 else 'es'} remain. Raise --budget{advice}\n"
        )
    elif limited_out:
        head += (
            f"Stopped on --limit, not on budget: {limited_out} further "
            f"ranked match{'' if limited_out == 1 else 'es'} were not considered.\n"
        )
    elif included:
        head += "Stopped on matches, not on budget: nothing else scored.\n"

    if unreachable:
        head += (
            f"Reach: {reachable} of {retrievable} retrievable pages score "
            f"above zero; {unreachable} "
            f"{'shares' if unreachable == 1 else 'share'} no term with this "
            f"query, so no budget returns {'it' if unreachable == 1 else 'them'} "
            f"— only different words do.\n"
        )
    head += "\n"

    return {
        "query": query,
        "budget": budget,
        "tokens": used,
        "entries": [{k: v for k, v in h.items() if k != "body"} for h in included],
        "trimmed": trimmed,
        "budget_bound": bool(omitted),
        "omitted": len(omitted) + limited_out,
        "limited_out": limited_out,
        "next_omitted": omitted[0]["id"] if omitted else None,
        "retrievable": retrievable,
        "reachable": reachable,
        "unreachable": unreachable,
        "reach": round(reachable / retrievable, 3) if retrievable else 0.0,
        "text": head + "\n".join(sections) if sections else head + "(no matches)\n",
    }


def run(
    query: str,
    budget: int = DEFAULT_CONTEXT_BUDGET,
    types: list[str] | None = None,
    limit: int | None = None,
    as_json: bool = False,
) -> int:
    if not query.strip():
        print("usage: kb context <query> [--budget N] [--type T] [--limit N] [--json]",
              file=sys.stderr)
        return 2
    if budget <= 0:
        print("error: --budget must be a positive integer", file=sys.stderr)
        return 2

    pack = context_pack(
        query,
        budget=budget,
        types=_parse_types(types),
        limit=limit,
    )
    if as_json:
        print(json.dumps(pack, indent=2))
        return 0
    print(pack["text"], end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kb context")
    ap.add_argument("query", nargs="+", help="query to assemble context for")
    ap.add_argument("--budget", type=int, default=DEFAULT_CONTEXT_BUDGET,
                    help=f"token budget (default: {DEFAULT_CONTEXT_BUDGET})")
    ap.add_argument("--type", action="append", dest="types",
                    help="filter by page type (repeatable or comma-separated)")
    ap.add_argument("--limit", type=int, default=None, help="maximum pages to consider")
    ap.add_argument("--json", action="store_true", dest="as_json", help="emit JSON")
    ns = ap.parse_args(argv)
    return run(
        " ".join(ns.query),
        budget=ns.budget,
        types=ns.types,
        limit=ns.limit,
        as_json=ns.as_json,
    )


if __name__ == "__main__":
    raise SystemExit(main())
