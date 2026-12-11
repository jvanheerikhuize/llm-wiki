"""Fact-check scaffolding: assemble a page's claims next to its cited sources.

Truth is an agent judgement, so this tool does the *bookkeeping* around it:
  - loads a wiki page and every source it cites (from wiki/sources/ -> raw/)
  - prints an inspection report the agent (or a human) checks claim-by-claim
  - enforces the scoring caps from manifest.yaml so a "verified" stamp can't
    lie about coverage.

Usage:
  python tools/kb.py verify <page-id>      one page + its sources, for fact-checking
  python tools/kb.py verify --all [--strict]  sweep every page's verification health
"""
from __future__ import annotations

import datetime as dt
import sys

from _common import KB_ROOT, effective_confidence, iter_pages, load_manifest, parse_page


def find_page(page_id: str):
    for p in iter_pages():
        if p.id == page_id:
            return p
    return None


def run(page_id: str) -> int:
    m = load_manifest()
    page = find_page(page_id)
    if page is None:
        print(f"no page with id '{page_id}'", file=sys.stderr)
        return 2

    eff, decayed_by, age = effective_confidence(page.frontmatter, m)
    conf_display = f"{page.frontmatter.get('confidence')}"
    if decayed_by > 0:
        conf_display += f" (effective={eff}, aged {age}d)"
    print(f"# Verify: {page.id}\n")
    print(f"status={page.frontmatter.get('status')}  "
          f"confidence={conf_display}  "
          f"last_verified={page.frontmatter.get('last_verified')}\n")

    srcs = page.frontmatter.get("sources") or []
    if not srcs:
        cap = m["confidence_policy"]["unsourced_confidence_cap"]
        print(f"!! No sources cited. Confidence must be <= {cap}. "
              f"Cannot be marked 'verified'.\n")

    print("## Cited sources")
    src_pages = {p.id: p for p in iter_pages() if p.type == "source"}
    for sid in srcs:
        sp = src_pages.get(sid)
        if sp is None:
            print(f"- [[{sid}]] -- MISSING source page!")
            continue
        origin = sp.frontmatter.get("origin", "?")
        print(f"- [[{sid}]] origin={origin}")

    print("\n## Checklist for the agent")
    print("1. Read each cited source above from raw/.")
    print("2. For every claim on this page, confirm a source supports it.")
    print("3. Annotate unsupported claims; move them out or lower confidence.")
    print("4. Set confidence per the rubric in AGENTS.md sec.5 (respect caps).")
    print("5. If all claims hold: set status=verified, last_verified=today.")
    print("6. Append a `verify` line to log.md.")
    return 0


def _parse_date(v):
    try:
        return dt.date.fromisoformat(str(v))
    except (ValueError, TypeError):
        return None


# Sweep states, ordered most-actionable first. The first five mirror the failures
# `kb lint --strict` and standing contradictions gate on; `unverified`/`ok` are informational.
_ORDER = ["contradicted", "reverify", "no-date", "stale", "unsourced", "unverified", "ok"]
_ATTENTION = {"contradicted", "reverify", "no-date", "stale", "unsourced"}


def _page_state(page, pol, today):
    """Classify one page's verification health -> (state, human note)."""
    fm = page.frontmatter
    status = fm.get("status")
    srcs = fm.get("sources") or []
    lv = _parse_date(fm.get("last_verified"))
    updated = _parse_date(fm.get("updated"))

    if page.type != "source" and not srcs:
        return "unsourced", "no sources cited — cannot be verified"
    if status == "verified":
        if lv is None:
            return "no-date", "status=verified but no last_verified date"
        age = (today - lv).days
        if age > pol["verified_max_age_days"]:
            return "reverify", f"verified {age}d ago (> {pol['verified_max_age_days']}d)"
        return "ok", f"verified {age}d ago"
    if updated and lv is None and (today - updated).days > pol["stale_after_days"]:
        return "stale", f"untouched {(today - updated).days}d, never verified"
    return "unverified", f"status={status or '?'}, not yet verified"


def sweep_status(
    manifest: dict | None = None,
    today: dt.date | None = None,
    pages=None,
    verdicts_path=None,
) -> dict:
    """Return structured verification health and standing contradictions."""
    from candidates import standing_contradictions

    m = manifest or load_manifest()
    pol = m["confidence_policy"]
    today = today or dt.date.today()
    page_list = list(pages) if pages is not None else list(iter_pages(m))
    contradictions = standing_contradictions(pages=page_list, verdicts_path=verdicts_path)
    contradicted_by: dict[str, list[str]] = {}
    for c in contradictions:
        contradicted_by.setdefault(c["a"], []).append(c["b"])
        contradicted_by.setdefault(c["b"], []).append(c["a"])

    rows = []
    for p in page_list:
        if p.id in contradicted_by:
            others = ", ".join(sorted(contradicted_by[p.id]))
            state, note = "contradicted", f"judged to contradict {others}"
        else:
            state, note = _page_state(p, pol, today)
        rows.append({"state": state, "id": p.id, "type": p.type, "note": note})
    rows.sort(key=lambda r: (_ORDER.index(r["state"]), r["id"]))
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in _ORDER}
    attention = sum(counts[s] for s in _ATTENTION)
    return {
        "rows": rows,
        "counts": counts,
        "attention": attention,
        "contradictions": contradictions,
    }


def run_all(strict: bool = False) -> int:
    """Sweep every page's verification health, most-actionable first.

    Complements the pass/fail `kb lint`: this is the triage view a human or agent
    reads to see *which* pages to re-verify next. `--strict` exits non-zero when
    any page needs attention, so a scheduled run can flag drift over time.
    """
    report = sweep_status()
    rows = report["rows"]
    counts = report["counts"]
    attention = report["attention"]

    print(f"# Verify sweep — {len(rows)} pages\n")
    for r in rows:
        print(f"{r['state']:<12} {r['id']:<34} {r['note']}")

    summary = ", ".join(f"{counts[s]} {s}" for s in _ORDER if counts[s])
    print(f"\nsummary: {summary}  ({attention} need attention)")

    if strict and attention:
        print(f"\nFAIL: {attention} page(s) need attention (--strict).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--all" in args:
        sys.exit(run_all(strict="--strict" in args))
    if not args:
        print("usage: verify.py <page-id> | verify.py --all [--strict]", file=sys.stderr)
        sys.exit(2)
    sys.exit(run(args[0]))
