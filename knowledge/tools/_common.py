"""Shared helpers: locate the KB root, load the manifest, parse frontmatter.

Only dependency is PyYAML. Everything else is stdlib so the KB stays
"no infra": a checkout + Python is enough to scaffold, lint, and score.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# tools/ lives directly under the KB root (.asdlc/knowledge/).
KB_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = KB_ROOT / "manifest.yaml"

FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")


def load_manifest() -> dict[str, Any]:
    with MANIFEST.open() as fh:
        return yaml.safe_load(fh)


@dataclass
class Page:
    path: Path
    frontmatter: dict[str, Any]
    body: str

    @property
    def id(self) -> str:
        return self.frontmatter.get("id", self.path.stem)

    @property
    def type(self) -> str:
        return self.frontmatter.get("type", "")

    def links(self) -> list[str]:
        return WIKILINK_RE.findall(self.body)


def _coerce_dates(value):
    """YAML parses ISO dates into date objects; the schema (and JSON) want
    strings. Normalise date/datetime back to ISO-8601 strings recursively."""
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _coerce_dates(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_coerce_dates(v) for v in value]
    return value


def parse_page(path: Path) -> Page:
    text = path.read_text(encoding="utf-8")
    m = FM_RE.match(text)
    if not m:
        return Page(path=path, frontmatter={}, body=text)
    fm = _coerce_dates(yaml.safe_load(m.group(1)) or {})
    return Page(path=path, frontmatter=fm, body=m.group(2))


def wiki_dir() -> Path:
    return KB_ROOT / load_manifest()["paths"]["wiki"]


def iter_pages(manifest: dict | None = None):
    """Yield every markdown page under wiki/."""
    manifest = manifest or load_manifest()
    root = KB_ROOT / manifest["paths"]["wiki"]
    for p in sorted(root.rglob("*.md")):
        # Skip generated views, not pages: `_`-prefixed artifacts, the generated
        # homepage (wiki/index.md, the site-root knowledge graph), and the
        # generated tag index (wiki/tags.md, Material's tags plugin surface).
        if p.name.startswith("_") or p.name in ("index.md", "tags.md"):
            continue
        yield parse_page(p)


def confidence_band(value: float, manifest: dict) -> str:
    for band in manifest["confidence_policy"]["bands"]:
        if value >= band["min"]:
            return band["label"]
    return "low"


def _parse_iso_date(value: Any) -> datetime.date | None:
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value))
    except (ValueError, TypeError):
        return None


def effective_confidence(
    fm: dict[str, Any],
    manifest: dict[str, Any] | None = None,
    today: datetime.date | None = None,
) -> tuple[float, float, int]:
    """Compute read-time decayed confidence without mutating stored files.

    Stored `confidence` records how well a page was checked when it was last
    verified. Past `decay_grace_days` from the most recent anchor date
    (`last_verified`, falling back to `updated`, then `created`), the effective
    score decays exponentially with `decay_half_life_days` toward `decay_floor`
    (never exceeding stored confidence). Re-verification restores the full
    stored score.

    Returns `(effective, decayed_by, age_days)`.
    """
    try:
        stored = float(fm.get("confidence", 0.0) or 0.0)
    except (ValueError, TypeError):
        return 0.0, 0.0, 0

    pol = (manifest or load_manifest()).get("confidence_policy", {})
    grace = int(pol.get("decay_grace_days", pol.get("verified_max_age_days", 180)))
    half_life = float(pol.get("decay_half_life_days", 180))
    floor = float(pol.get("decay_floor", 0.1))

    today = today or datetime.date.today()
    anchor = None
    for key in ("last_verified", "updated", "created"):
        anchor = _parse_iso_date(fm.get(key))
        if anchor is not None:
            break

    if anchor is None:
        return round(stored, 3), 0.0, 0

    age = max(0, (today - anchor).days)
    if age <= grace or half_life <= 0 or stored <= 0.0:
        return round(stored, 3), 0.0, age

    overdue = age - grace
    decayed = stored * (0.5 ** (overdue / half_life))
    effective = round(max(min(stored, floor), decayed), 3)
    decayed_by = round(max(0.0, stored - effective), 3)
    return effective, decayed_by, age
