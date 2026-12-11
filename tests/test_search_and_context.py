"""Unit tests for BM25 search and token-budgeted context packs."""
from __future__ import annotations

import datetime
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "knowledge" / "tools"))

import _common  # noqa: E402
import context  # noqa: E402
import kb  # noqa: E402
import search  # noqa: E402


MANIFEST = {
    "confidence_policy": {
        "unsourced_confidence_cap": 0.3,
        "verified_max_age_days": 180,
        "stale_after_days": 365,
        "decay_grace_days": 180,
        "decay_half_life_days": 180,
        "decay_floor": 0.1,
        "bands": [
            {"label": "high", "min": 0.75},
            {"label": "medium", "min": 0.45},
            {"label": "low", "min": 0.0},
        ],
    }
}


def _page(pid: str, title: str, ptype: str, body: str, **fm_extra) -> _common.Page:
    fm = {
        "id": pid,
        "title": title,
        "type": ptype,
        "status": "verified",
        "confidence": 0.8,
        "sources": ["src-1"],
        "created": "2026-10-01",
        "updated": "2026-10-01",
        "last_verified": "2026-10-01",
        **fm_extra,
    }
    return _common.Page(path=Path(f"wiki/{ptype}s/{pid}.md"), frontmatter=fm, body=body)


class TestBM25Search(unittest.TestCase):
    def setUp(self):
        self.today = datetime.date(2026, 12, 11)
        self.pages = [
            _page(
                "hybrid-fusion",
                "Hybrid Fusion",
                "concept",
                "Combine BM25 lexical scoring with dense vector similarity using reciprocal rank fusion.",
                tags=["retrieval", "bm25"],
            ),
            _page(
                "vector-index",
                "Vector Index",
                "concept",
                "Hierarchical navigable small world graphs accelerate approximate nearest neighbor search.",
                tags=["ann", "vectors"],
            ),
            _page(
                "bm25-paper",
                "BM25 Reference Paper",
                "source",
                "Original probabilistic relevance model for lexical ranking with term saturation.",
                tags=["bm25"],
            ),
        ]
        self.docs = search.build_documents(pages=self.pages, manifest=MANIFEST)

    def test_bm25_ranks_exact_multi_term_match_first(self):
        hits = search.rank("reciprocal rank fusion lexical", docs=self.docs, manifest=MANIFEST, today=self.today)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["id"], "hybrid-fusion")

    def test_type_filter_restricts_results_without_changing_scores(self):
        all_hits = search.rank("bm25 lexical", docs=self.docs, manifest=MANIFEST, today=self.today)
        only_sources = search.rank("bm25 lexical", types=["source"], docs=self.docs, manifest=MANIFEST, today=self.today)
        self.assertEqual([h["id"] for h in only_sources], ["bm25-paper"])
        by_id = {h["id"]: h["score"] for h in all_hits}
        self.assertEqual(only_sources[0]["score"], by_id["bm25-paper"])

    def test_read_time_decay_breaks_ties_in_favor_of_fresh_page(self):
        body = "Identical text about quantum calibration procedures and tolerance checks."
        fresh = _page("fresh-note", "Calibration Note", "concept", body, confidence=0.9, last_verified="2026-11-01")
        aged = _page("aged-note", "Calibration Note", "concept", body, confidence=0.9, last_verified="2023-01-01")
        docs = search.build_documents(pages=[aged, fresh], manifest=MANIFEST)
        hits = search.rank("quantum calibration tolerance", docs=docs, manifest=MANIFEST, today=self.today)
        self.assertEqual([h["id"] for h in hits], ["fresh-note", "aged-note"])
        self.assertEqual(hits[0]["decayed_by"], 0.0)
        self.assertGreater(hits[1]["decayed_by"], 0.0)
        self.assertGreater(hits[0]["score"], hits[1]["score"])

    def test_confidence_never_outranks_strong_bm25_relevance(self):
        strong = _page(
            "exact-target",
            "Cross-Encoder Reranking",
            "concept",
            "Cross-encoder reranking scores query-document pairs jointly for top-k precision.",
            confidence=0.2,
            last_verified="2022-01-01",
        )
        weak = _page(
            "weak-mention",
            "General Notes",
            "concept",
            "A brief passing mention of reranking in an otherwise unrelated page about cooking and gardening.",
            confidence=1.0,
            last_verified="2026-12-01",
        )
        docs = search.build_documents(pages=[weak, strong], manifest=MANIFEST)
        hits = search.rank("cross-encoder reranking precision", docs=docs, manifest=MANIFEST, today=self.today)
        self.assertEqual(hits[0]["id"], "exact-target")


class TestContextPack(unittest.TestCase):
    def setUp(self):
        self.today = datetime.date(2026, 12, 11)
        long_body = "\n\n".join(
            [f"Paragraph {i}: retrieval budgeting and token packing details for agents." for i in range(1, 12)]
        )
        self.pages = [
            _page("alpha-pack", "Alpha Pack", "concept", long_body, confidence=0.9, last_verified="2023-01-01"),
            _page("beta-pack", "Beta Pack", "concept", long_body, confidence=0.8, last_verified="2026-11-01"),
            _page("unrelated", "Unrelated Page", "entity", "Completely orthogonal topic about astronomy."),
        ]
        self.docs = search.build_documents(pages=self.pages, manifest=MANIFEST)

    def test_budget_is_never_exceeded_and_boundary_is_trimmed(self):
        pack = context.context_pack(
            "alpha retrieval budgeting",
            budget=160,
            docs=self.docs,
            manifest=MANIFEST,
            today=self.today,
        )
        self.assertLessEqual(pack["tokens"], 160)
        self.assertTrue(pack["entries"])
        self.assertTrue(pack["trimmed"])
        self.assertIn(context.TRIM_MARKER.strip(), pack["text"])
        self.assertTrue(pack["budget_bound"])
        self.assertIn("Stopped on budget, not on matches", pack["text"])

    def test_aged_entry_reports_both_effective_and_recorded_confidence(self):
        pack = context.context_pack(
            "alpha retrieval budgeting",
            budget=800,
            docs=self.docs,
            manifest=MANIFEST,
            today=self.today,
        )
        self.assertIn("recorded as 0.9, aged", pack["text"])

    def test_reach_and_stop_on_matches_reported(self):
        pack = context.context_pack(
            "retrieval budgeting",
            budget=5000,
            docs=self.docs,
            manifest=MANIFEST,
            today=self.today,
        )
        self.assertEqual(pack["retrievable"], 3)
        self.assertEqual(pack["reachable"], 2)
        self.assertEqual(pack["unreachable"], 1)
        self.assertFalse(pack["budget_bound"])
        self.assertIn("Stopped on matches, not on budget", pack["text"])
        self.assertIn("Reach: 2 of 3 retrievable pages score above zero", pack["text"])

    def test_limit_stopping_reason(self):
        pack = context.context_pack(
            "retrieval budgeting",
            budget=5000,
            limit=1,
            docs=self.docs,
            manifest=MANIFEST,
            today=self.today,
        )
        self.assertEqual(len(pack["entries"]), 1)
        self.assertEqual(pack["limited_out"], 1)
        self.assertIn("Stopped on --limit, not on budget", pack["text"])

    def test_cli_json_endpoints_work_against_real_store(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = kb.main(["search", "hybrid", "bm25", "--limit", "3", "--json"])
        self.assertEqual(rc, 0)
        results = json.loads(buf.getvalue())
        self.assertGreaterEqual(len(results), 1)
        self.assertLessEqual(len(results), 3)

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = kb.main(["context", "hybrid", "bm25", "--budget", "400", "--json"])
        self.assertEqual(rc2, 0)
        pack = json.loads(buf2.getvalue())
        self.assertLessEqual(pack["tokens"], 400)
        self.assertGreaterEqual(len(pack["entries"]), 1)


if __name__ == "__main__":
    unittest.main()
