"""Nearest-neighbour candidate blocking and two-axis pair judgement.

Surfaces pairs of wiki pages that may restate or contradict each other without
deciding automatically:
  - `kb candidates [--neighbours N] [--all] [--json]`
  - `kb judge <a> <b> duplicate|overlap|distinct [--agreement agree|contradict] [--note "..."]`

Verdicts are stored in `_state/verdicts.json`, bound to the SHA-256 content
digest of each page's title + body. Metadata-only updates (such as re-verifying
a page) keep standing judgements intact; editing either page's title or body
reopens the pair automatically.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from _common import KB_ROOT, Page, iter_pages, load_manifest
from search import tokenize

NEIGHBOURS = 3
MIN_CANDIDATE_TOKENS = 20
VERDICTS = ("duplicate", "overlap", "distinct")
AGREEMENTS = ("agree", "contradict")
VERDICTS_FILE = KB_ROOT / "_state" / "verdicts.json"

CANDIDATES_CAVEAT = (
    "These are candidates, not duplicates — read both pages in full and record "
    "your call with `kb judge <a> <b> duplicate|overlap|distinct "
    "--agreement agree|contradict`. Leaving `--agreement` unset keeps the pair "
    "in the queue until checked for contradiction."
)


def claim_text(fm: dict[str, Any], body: str) -> str:
    """Return the claim-bearing text (title + body), excluding volatile metadata."""
    return f"{fm.get('title', '')} {body}"


def content_digest(fm: dict[str, Any], body: str) -> str:
    """Short SHA-256 digest of a page's claim-bearing text."""
    return hashlib.sha256(claim_text(fm, body).encode("utf-8")).hexdigest()[:12]


def verdict_key(a: str, b: str) -> str:
    """Order-independent canonical key for a page pair."""
    return " :: ".join(sorted((a, b)))


def _verdicts_path(verdicts_path: Path | None = None) -> Path:
    return Path(verdicts_path) if verdicts_path is not None else VERDICTS_FILE


def load_verdicts(verdicts_path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load standing judgements keyed by canonical pair key."""
    path = _verdicts_path(verdicts_path)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"warning: ignoring unreadable {path.name}: {exc}", file=sys.stderr)
        return {}
    return {
        verdict_key(v["a"], v["b"]): v
        for v in data.get("verdicts", [])
        if isinstance(v, dict) and v.get("a") and v.get("b")
    }


def save_verdicts(
    verdicts: dict[str, dict[str, Any]],
    verdicts_path: Path | None = None,
) -> Path:
    """Persist standing judgements sorted deterministically."""
    path = _verdicts_path(verdicts_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "verdicts": [verdicts[k] for k in sorted(verdicts)],
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def record_verdict(
    a_page: Page,
    b_page: Page,
    verdict: str,
    *,
    note: str | None = None,
    agreement: str | None = None,
    verdicts_path: Path | None = None,
    today: dt.date | None = None,
) -> dict[str, Any]:
    """Record a two-axis judgement bound to both pages' current content digests."""
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of: {', '.join(VERDICTS)}")
    if agreement is not None and agreement not in AGREEMENTS:
        raise ValueError(f"agreement must be one of: {', '.join(AGREEMENTS)}")
    if a_page.id == b_page.id:
        raise ValueError("a page cannot be judged against itself")

    verdicts = load_verdicts(verdicts_path)
    key = verdict_key(a_page.id, b_page.id)
    previous = verdicts.get(key, {})

    first, second = sorted((a_page, b_page), key=lambda p: p.id)
    today = today or dt.date.today()
    record: dict[str, Any] = {
        "a": first.id,
        "b": second.id,
        "verdict": verdict,
        "judged": today.isoformat(),
        "a_digest": content_digest(first.frontmatter, first.body),
        "b_digest": content_digest(second.frontmatter, second.body),
        "note": previous.get("note", "") if note is None else note,
    }
    if agreement:
        record["agreement"] = agreement
    verdicts[key] = record
    save_verdicts(verdicts, verdicts_path)
    return record


def _candidate_docs(
    pages: list[Page] | None = None,
    *,
    min_tokens: int = MIN_CANDIDATE_TOKENS,
) -> tuple[list[dict[str, Any]], list[str]]:
    docs: list[dict[str, Any]] = []
    skipped: list[str] = []
    page_iter = pages if pages is not None else list(iter_pages(load_manifest()))
    for page in page_iter:
        tokens = set(tokenize(claim_text(page.frontmatter, page.body)))
        if len(tokens) < min_tokens:
            skipped.append(page.id)
            continue
        docs.append({
            "id": page.id,
            "type": page.type,
            "title": str(page.frontmatter.get("title", page.id)),
            "fm": page.frontmatter,
            "body": page.body,
            "tokens": tokens,
            "links": set(page.links()),
        })
    return docs, skipped


def neighbour_pairs(
    neighbours: int = NEIGHBOURS,
    *,
    docs: list[dict[str, Any]] | None = None,
    pages: list[Page] | None = None,
    min_tokens: int = MIN_CANDIDATE_TOKENS,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Compute each page's nearest neighbours by token-set Jaccard, unioned both ways."""
    skipped: list[str] = []
    if docs is None:
        docs, skipped = _candidate_docs(pages=pages, min_tokens=min_tokens)

    sims: dict[tuple[int, int], tuple[float, int]] = {}
    for i, a in enumerate(docs):
        for j in range(i + 1, len(docs)):
            b = docs[j]
            shared = len(a["tokens"] & b["tokens"])
            if not shared:
                continue
            sims[(i, j)] = (shared / len(a["tokens"] | b["tokens"]), shared)

    adjacent: dict[int, list[tuple[float, int]]] = collections.defaultdict(list)
    for (i, j), (score, _shared) in sims.items():
        adjacent[i].append((score, j))
        adjacent[j].append((score, i))

    keep: set[tuple[int, int]] = set()
    limit = max(neighbours, 0)
    for i, neighbourhood in adjacent.items():
        neighbourhood.sort(key=lambda item: (-item[0], docs[item[1]]["id"]))
        for _, j in neighbourhood[:limit]:
            keep.add((min(i, j), max(i, j)))

    pairs: list[dict[str, Any]] = []
    for i, j in keep:
        a, b = docs[i], docs[j]
        score, shared = sims[(i, j)]
        pairs.append({
            "a": a["id"],
            "b": b["id"],
            "a_type": a["type"],
            "b_type": b["type"],
            "a_title": a["title"],
            "b_title": b["title"],
            "similarity": round(score, 3),
            "shared_tokens": shared,
            "linked": (b["id"] in a["links"]) or (a["id"] in b["links"]),
        })
    pairs.sort(key=lambda p: (-p["similarity"], p["a"], p["b"]))
    return pairs, skipped


def candidate_pairs(
    neighbours: int = NEIGHBOURS,
    *,
    include_judged: bool = False,
    pages: list[Page] | None = None,
    verdicts_path: Path | None = None,
    min_tokens: int = MIN_CANDIDATE_TOKENS,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return candidate pairs with standing verdict state attached."""
    docs, skipped = _candidate_docs(pages=pages, min_tokens=min_tokens)
    pairs, _ = neighbour_pairs(neighbours=neighbours, docs=docs)
    digests = {d["id"]: content_digest(d["fm"], d["body"]) for d in docs}
    verdicts = load_verdicts(verdicts_path)

    out: list[dict[str, Any]] = []
    for p in pairs:
        v = verdicts.get(verdict_key(p["a"], p["b"]))
        p["verdict"] = v.get("verdict") if v else None
        p["agreement"] = v.get("agreement") if v else None
        p["judged"] = v.get("judged", "") if v else ""
        p["note"] = v.get("note", "") if v else ""
        p["verdict_stale"] = bool(v) and not (
            v.get("a_digest") == digests.get(v.get("a"))
            and v.get("b_digest") == digests.get(v.get("b"))
        )
        settled = bool(
            v
            and not p["verdict_stale"]
            and p["verdict"] in ("distinct", "overlap")
            and p["agreement"] == "agree"
        )
        if settled and not include_judged:
            continue
        out.append(p)
    return out, skipped


def standing_contradictions(
    pages: list[Page] | None = None,
    *,
    verdicts_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return pairs currently judged as contradicting whose content digests still match."""
    page_list = pages if pages is not None else list(iter_pages(load_manifest()))
    digests = {p.id: content_digest(p.frontmatter, p.body) for p in page_list}
    out: list[dict[str, Any]] = []
    for v in load_verdicts(verdicts_path).values():
        if v.get("agreement") != "contradict":
            continue
        a, b = v.get("a"), v.get("b")
        if a not in digests or b not in digests:
            continue
        if v.get("a_digest") != digests[a] or v.get("b_digest") != digests[b]:
            continue
        out.append({
            "a": a,
            "b": b,
            "verdict": v.get("verdict", ""),
            "judged": v.get("judged", ""),
            "note": v.get("note", ""),
        })
    out.sort(key=lambda item: (item["a"], item["b"]))
    return out


def _find_page(page_id: str, pages: list[Page] | None = None) -> Page | None:
    page_list = pages if pages is not None else list(iter_pages(load_manifest()))
    for p in page_list:
        if p.id == page_id:
            return p
    return None


def format_candidates(pairs: list[dict[str, Any]], neighbours: int) -> str:
    if not pairs:
        return f"no unjudged candidate pairs at {neighbours} neighbour(s) per page"
    lines: list[str] = []
    for p in pairs:
        tags: list[str] = []
        if p["linked"]:
            tags.append("already linked")
        if p["verdict"]:
            stale = " — TEXT CHANGED SINCE" if p["verdict_stale"] else ""
            tags.append(f"judged {p['verdict']} {p['judged']}{stale}")
        if p["agreement"] == "contradict":
            tags.append("CONTRADICTION standing — reconcile them")
        elif p["verdict"] and not p["agreement"] and not p["verdict_stale"]:
            tags.append("never checked for contradiction")
        suffix = f"  ({'; '.join(tags)})" if tags else ""
        lines.append(f"{p['similarity']:.2f}  {p['a']} <-> {p['b']}{suffix}")
        lines.append(f"      a: [{p['a_type']}] {p['a_title']}")
        lines.append(f"      b: [{p['b_type']}] {p['b_title']}")
    fresh = sum(1 for p in pairs if not p["verdict"])
    again = sum(1 for p in pairs if p["verdict_stale"])
    split = f" ({fresh} never judged, {again} reopened by edit)"
    lines.append(f"\n{len(pairs)} pair(s) to judge{split}.\n{CANDIDATES_CAVEAT}")
    return "\n".join(lines)


def run_candidates(
    neighbours: int = NEIGHBOURS,
    *,
    include_judged: bool = False,
    as_json: bool = False,
    verdicts_path: Path | None = None,
) -> int:
    if neighbours < 1:
        print("neighbours must be at least 1", file=sys.stderr)
        return 2
    pairs, skipped = candidate_pairs(
        neighbours=neighbours,
        include_judged=include_judged,
        verdicts_path=verdicts_path,
    )
    if as_json:
        print(json.dumps({
            "neighbours": neighbours,
            "pairs": pairs,
            "too_short": skipped,
        }, indent=2))
        return 0
    print(format_candidates(pairs, neighbours))
    return 0


def run_judge(
    a_id: str,
    b_id: str,
    verdict: str,
    *,
    agreement: str | None = None,
    note: str | None = None,
    verdicts_path: Path | None = None,
) -> int:
    pages = list(iter_pages(load_manifest()))
    a_page = _find_page(a_id, pages)
    if a_page is None:
        print(f"no page with id '{a_id}'", file=sys.stderr)
        return 2
    b_page = _find_page(b_id, pages)
    if b_page is None:
        print(f"no page with id '{b_id}'", file=sys.stderr)
        return 2
    try:
        record = record_verdict(
            a_page,
            b_page,
            verdict,
            note=note,
            agreement=agreement,
            verdicts_path=verdicts_path,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    agreed = f" ({agreement})" if agreement else ""
    print(f"recorded: {record['a']} <-> {record['b']} = {verdict}{agreed}")
    if agreement == "contradict":
        print("next: reconcile the two pages, then re-judge with --agreement agree")
    elif verdict == "duplicate":
        print("next: merge the duplicate pages; pair stays in `kb candidates` until resolved")
    elif not agreement:
        print("note: half-judged (no --agreement); pair stays in `kb candidates` until checked")
    return 0


def main_candidates(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="kb candidates",
        description="Nearest-neighbour page pairs for paraphrase and contradiction review.",
    )
    ap.add_argument(
        "-n", "--neighbours", type=int, default=NEIGHBOURS,
        help=f"nearest neighbours per page (default {NEIGHBOURS})",
    )
    ap.add_argument(
        "--all", action="store_true",
        help="include pairs already settled on both axes",
    )
    ap.add_argument("--json", action="store_true", help="emit JSON payload")
    ns = ap.parse_args(argv)
    return run_candidates(ns.neighbours, include_judged=ns.all, as_json=ns.json)


def main_judge(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="kb judge",
        description="Record a two-axis judgement for a candidate page pair.",
    )
    ap.add_argument("a", help="first page id")
    ap.add_argument("b", help="second page id")
    ap.add_argument("verdict", choices=VERDICTS, help="overlap verdict")
    ap.add_argument(
        "--agreement", choices=AGREEMENTS, default=None,
        help="whether both pages can be true (omit if not checked)",
    )
    ap.add_argument("--note", default=None, help="short rationale stored with the verdict")
    ns = ap.parse_args(argv)
    return run_judge(ns.a, ns.b, ns.verdict, agreement=ns.agreement, note=ns.note)
