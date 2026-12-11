"""kb eval — evaluate BM25 retrieval and context packs against a golden query set.

Computes rank metrics (`success_at_1`, `mrr`, `recall_at_3`, `recall_at_5`),
pack metrics (`recall_at_pack`, `mean_pack_entries`, `budget_bound`), graph
density (`link_neighbourhood`, `neighbourhood_over_pack`), win-safety metrics
(`median_rank1_margin`, `thin_at_1`), and coverage (`uncovered_entries`,
`unresolved`).

Usage:
    python tools/kb.py eval [--golden path/to/golden.json] [--budget 2000] [--json]
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path
from typing import Any, Callable

from _common import KB_ROOT, load_manifest
from context import DEFAULT_CONTEXT_BUDGET, context_pack
from search import build_documents, rank

GOLDEN_FILE = KB_ROOT / "_eval" / "golden.json"
THIN_RANK1_MARGIN = 0.20
NEIGHBOURHOOD_PACK_RATIO_LIMIT = 2.0


def load_golden(path: Path | str | None = None) -> list[dict[str, Any]]:
    """Load the versioned golden query fixture. Missing file returns empty list."""
    target = GOLDEN_FILE if path is None else Path(path)
    if not target.is_file():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: could not load {target}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    queries: list[dict[str, Any]] = []
    for q in data.get("queries", []):
        if not isinstance(q, dict) or not q.get("query") or not q.get("expect"):
            continue
        queries.append({
            "query": str(q["query"]),
            "expect": str(q["expect"]),
            "also_ok": [str(x) for x in (q.get("also_ok") or [])],
        })
    return queries


def _rank1_margin(hits: list[dict[str, Any]], acceptable: set[str]) -> float | None:
    """Relative lead of rank 1 over rank 2, or None when rank 1 is not acceptable."""
    if not hits or hits[0]["id"] not in acceptable:
        return None
    top = float(hits[0].get("score", 0.0))
    if len(hits) < 2 or top <= 0.0:
        return 1.0
    runner_up = float(hits[1].get("score", 0.0))
    return round((top - runner_up) / top, 4)


def mean_link_neighbourhood(docs: list[dict[str, Any]]) -> float:
    """Mean undirected 1-hop wikilink degree across live pages."""
    live = {d["id"] for d in docs}
    if not live:
        return 0.0
    adjacent: dict[str, set[str]] = collections.defaultdict(set)
    for d in docs:
        src = d["id"]
        for target in d.get("links") or []:
            if target in live and target != src:
                adjacent[src].add(target)
                adjacent[target].add(src)
    return round(sum(len(adjacent[n]) for n in live) / len(live), 2)


def eval_report(
    golden: list[dict[str, Any]] | None = None,
    docs: list[dict[str, Any]] | None = None,
    rank_fn: Callable[[str], list[dict[str, Any]]] | None = None,
    pack_fn: Callable[[str], dict[str, Any]] | None = None,
    budget: int = DEFAULT_CONTEXT_BUDGET,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Score retrieval and context-pack delivery against a golden query set."""
    manifest = manifest or load_manifest()
    golden = load_golden() if golden is None else golden
    docs = build_documents(manifest=manifest) if docs is None else docs
    if rank_fn is None:
        def rank_fn(q: str) -> list[dict[str, Any]]:
            return rank(q, docs=docs, manifest=manifest)
    if pack_fn is None:
        def pack_fn(q: str) -> dict[str, Any]:
            return context_pack(q, budget=budget, docs=docs, manifest=manifest)

    known = {d["id"] for d in docs}
    rows: list[dict[str, Any]] = []

    for g in golden:
        hits = rank_fn(g["query"])
        ids = [h["id"] for h in hits]
        acceptable = {g["expect"], *g["also_ok"]}
        position = ids.index(g["expect"]) + 1 if g["expect"] in ids else None
        acceptable_rank = next(
            (i + 1 for i, pid in enumerate(ids) if pid in acceptable), None
        )
        pack = pack_fn(g["query"])
        packed_ids = [e["id"] for e in pack["entries"]]
        in_pack = next(
            (i + 1 for i, pid in enumerate(packed_ids) if pid in acceptable), None
        )
        rows.append({
            "query": g["query"],
            "expect": g["expect"],
            "also_ok": g["also_ok"],
            "rank": position,
            "reciprocal_rank": round(1.0 / position, 4) if position else 0.0,
            "acceptable_rank": acceptable_rank,
            "top": ids[:5],
            "rank1_margin": _rank1_margin(hits, acceptable),
            "pack_size": len(packed_ids),
            "in_pack": in_pack,
            "budget_bound": bool(pack.get("budget_bound", False)),
            "unresolved": sorted(pid for pid in acceptable if pid not in known),
        })

    n = len(rows)

    def share(pred) -> float:
        return round(sum(1 for r in rows if pred(r)) / n, 4) if n else 0.0

    margins = sorted(
        r["rank1_margin"] for r in rows if r["rank1_margin"] is not None
    )
    thin = sum(1 for m in margins if m < THIN_RANK1_MARGIN)
    neighbourhood = mean_link_neighbourhood(docs)
    total_packed = sum(r["pack_size"] for r in rows)
    mean_pack = round(total_packed / n, 2) if n else 0.0
    named = {
        pid
        for g in golden
        for pid in (g["expect"], *g["also_ok"])
    }

    return {
        "summary": {
            "queries": n,
            "entries": len(docs),
            "success_at_1": share(lambda r: r["rank"] == 1),
            "mrr": round(sum(r["reciprocal_rank"] for r in rows) / n, 4) if n else 0.0,
            "recall_at_3": share(
                lambda r: r["acceptable_rank"] is not None and r["acceptable_rank"] <= 3
            ),
            "recall_at_5": share(
                lambda r: r["acceptable_rank"] is not None and r["acceptable_rank"] <= 5
            ),
            "recall_at_pack": share(lambda r: r["in_pack"] is not None),
            "pack_budget": budget,
            "mean_pack_entries": mean_pack,
            "budget_bound": share(lambda r: r["budget_bound"]),
            "link_neighbourhood": neighbourhood,
            "neighbourhood_over_pack": (
                round(neighbourhood / (total_packed / n), 2)
                if n and total_packed else 0.0
            ),
            "median_rank1_margin": (
                round(margins[len(margins) // 2], 4) if margins else 0.0
            ),
            "thin_at_1": round(thin / len(margins), 4) if margins else 0.0,
            "rank1_hits": len(margins),
            "uncovered_entries": sorted(known - named),
            "unresolved": sorted({pid for r in rows for pid in r["unresolved"]}),
        },
        "queries": rows,
    }


def run(
    golden_path: str | None = None,
    budget: int = DEFAULT_CONTEXT_BUDGET,
    as_json: bool = False,
) -> int:
    golden = load_golden(golden_path)
    if not golden:
        print(f"no golden queries found at {golden_path or GOLDEN_FILE}", file=sys.stderr)
        return 1

    report = eval_report(golden=golden, budget=budget)
    if as_json:
        print(json.dumps(report, indent=2))
        return 0

    s = report["summary"]
    print(f"# Retrieval eval — {s['queries']} queries over {s['entries']} pages\n")
    print(f"  success@1          {s['success_at_1']:.3f}")
    print(f"  MRR                {s['mrr']:.3f}")
    print(f"  recall@3           {s['recall_at_3']:.3f}")
    print(f"  recall@5           {s['recall_at_5']:.3f}")
    print(f"  recall@pack        {s['recall_at_pack']:.3f}  "
          f"(budget={s['pack_budget']}, mean={s['mean_pack_entries']} pages, "
          f"budget_bound={s['budget_bound']:.1%})")
    print(f"  rank1 margin       median={s['median_rank1_margin']:.3f}, "
          f"thin(<{THIN_RANK1_MARGIN:.0%})={s['thin_at_1']:.1%} of {s['rank1_hits']} wins")
    print(f"  link neighbourhood {s['link_neighbourhood']} "
          f"(ratio={s['neighbourhood_over_pack']})")
    if s["unresolved"]:
        print(f"  UNRESOLVED         {', '.join(s['unresolved'])}")
    if s["uncovered_entries"]:
        print(f"  uncovered ({len(s['uncovered_entries'])}): "
              f"{', '.join(s['uncovered_entries'][:10])}"
              f"{' …' if len(s['uncovered_entries']) > 10 else ''}")

    misses = [r for r in report["queries"] if r["rank"] != 1]
    if misses:
        print(f"\nMisses / non-rank-1 ({len(misses)}):")
        for r in misses:
            pos = f"#{r['rank']}" if r["rank"] else "#-"
            print(f"  {pos:<4} {r['query']!r} -> want {r['expect']}, "
                  f"got {', '.join(r['top'][:3])}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kb eval")
    ap.add_argument("--golden", default=None, help="path to golden.json fixture")
    ap.add_argument("--budget", type=int, default=DEFAULT_CONTEXT_BUDGET,
                    help=f"context pack token budget (default: {DEFAULT_CONTEXT_BUDGET})")
    ap.add_argument("--json", action="store_true", dest="as_json", help="emit JSON")
    ns = ap.parse_args(argv)
    return run(golden_path=ns.golden, budget=ns.budget, as_json=ns.as_json)


if __name__ == "__main__":
    raise SystemExit(main())
