"""Golden retrieval regression tests run against the real knowledge/wiki store.

Harvested from archived knowledge-base/tests/test_retrieval_golden.py and
adapted to llm-wiki's BM25 ranker, token-budgeted context pack, and
knowledge/_eval/golden.json fixture.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "knowledge" / "tools"))

import eval_cmd  # noqa: E402
import search  # noqa: E402

# Conservative regression floors set well below the honest baseline so they
# catch real breakage without locking in noise from corpus growth.
FLOOR_SUCCESS_AT_1 = 0.55
FLOOR_MRR = 0.65
FLOOR_RECALL_AT_5 = 0.75
FLOOR_RECALL_AT_PACK = 0.70
MIN_MEAN_PACK_ENTRIES = 2.0
# A query that restates its own page's slug/title tests the tokenizer, not retrieval.
MAX_TITLE_OVERLAP = 0.60


def id_only_ranker(docs):
    """Degraded ranker that sees only the page identifier (no title, meta, or body)."""
    stripped = [
        {**d, "tokens": search.tokenize(d["id"].replace("-", " "))}
        for d in docs
    ]
    return lambda query: search.rank(query, docs=stripped)


class GoldenSetTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.golden = eval_cmd.load_golden()
        cls.docs = search.build_documents()
        cls.report = eval_cmd.eval_report(golden=cls.golden, docs=cls.docs)
        cls.summary = cls.report["summary"]


class TestGoldenSetIsUsable(GoldenSetTestCase):
    def test_the_set_exists_and_is_big_enough_to_average(self):
        self.assertGreaterEqual(len(self.golden), 20, "golden set has shrunk")

    def test_every_expectation_names_a_real_page(self):
        self.assertEqual(
            self.summary["unresolved"], [],
            "golden.json expects page IDs that do not exist — fix or remove them",
        )

    def test_no_query_appears_twice(self):
        queries = [g["query"] for g in self.golden]
        self.assertEqual(len(queries), len(set(queries)))

    def test_no_page_quotes_a_golden_query(self):
        for doc in self.docs:
            haystack = " ".join(doc["body"].lower().split())
            for g in self.golden:
                self.assertNotIn(
                    " ".join(g["query"].lower().split()), haystack,
                    f"{doc['id']} quotes golden query {g['query']!r}",
                )

    def test_no_query_restates_its_own_page_title(self):
        by_id = {d["id"]: d for d in self.docs}
        for g in self.golden:
            doc = by_id.get(g["expect"])
            if doc is None:
                continue
            slug_tokens = set(search.tokenize(doc["id"].replace("-", " ")))
            query_tokens = set(search.tokenize(g["query"]))
            overlap = len(slug_tokens & query_tokens) / len(slug_tokens) if slug_tokens else 0.0
            self.assertLessEqual(
                overlap, MAX_TITLE_OVERLAP,
                f"query {g['query']!r} reuses {overlap:.0%} of the words in "
                f"{g['expect']!r} — phrase it as a natural question",
            )


class TestRetrievalMeetsItsFloor(GoldenSetTestCase):
    def _diagnosis(self) -> str:
        misses = [
            f"  #{r['rank'] or '-'} {r['query']!r} -> want {r['expect']}, got {', '.join(r['top'][:3])}"
            for r in self.report["queries"] if r["rank"] != 1
        ]
        s = self.summary
        lines = ["retrieval fell below floor. Run `python3 knowledge/tools/kb.py eval`."]
        if s["uncovered_entries"]:
            lines.append(f"  uncovered pages ({len(s['uncovered_entries'])}): {', '.join(s['uncovered_entries'])}")
        if s["thin_at_1"]:
            lines.append(
                f"  {s['thin_at_1']:.0%} of {s['rank1_hits']} rank-1 wins had margin < "
                f"{eval_cmd.THIN_RANK1_MARGIN:.0%}."
            )
        return "\n".join(lines + misses)

    def test_success_at_1(self):
        self.assertGreaterEqual(self.summary["success_at_1"], FLOOR_SUCCESS_AT_1, self._diagnosis())

    def test_mean_reciprocal_rank(self):
        self.assertGreaterEqual(self.summary["mrr"], FLOOR_MRR, self._diagnosis())

    def test_recall_at_5(self):
        self.assertGreaterEqual(self.summary["recall_at_5"], FLOOR_RECALL_AT_5, self._diagnosis())

    def test_recall_at_pack(self):
        self.assertGreaterEqual(self.summary["recall_at_pack"], FLOOR_RECALL_AT_PACK, self._diagnosis())

    def test_the_pack_is_still_more_than_one_entry(self):
        self.assertGreaterEqual(self.summary["mean_pack_entries"], MIN_MEAN_PACK_ENTRIES)


class TestRankMetricsCannotSeeTheBudget(GoldenSetTestCase):
    def test_sweeping_the_budget_moves_the_pack_and_not_the_ranking(self):
        tight = eval_cmd.eval_report(golden=self.golden, docs=self.docs, budget=120)["summary"]
        roomy = eval_cmd.eval_report(golden=self.golden, docs=self.docs, budget=6000)["summary"]
        self.assertGreater(roomy["recall_at_pack"], tight["recall_at_pack"])
        self.assertGreater(roomy["mean_pack_entries"], tight["mean_pack_entries"])
        for metric in ("recall_at_3", "recall_at_5", "success_at_1", "mrr"):
            self.assertEqual(tight[metric], roomy[metric], f"{metric} must not depend on budget")


class TestTheScoreCannotSeeHowSafeItIs(GoldenSetTestCase):
    def test_margin_is_reported_only_for_wins(self):
        for r in self.report["queries"]:
            top_is_right = bool(r["top"]) and r["top"][0] in {r["expect"], *r["also_ok"]}
            if top_is_right:
                self.assertIsNotNone(r["rank1_margin"])
                self.assertGreaterEqual(r["rank1_margin"], 0.0)
                self.assertLessEqual(r["rank1_margin"], 1.0)
            else:
                self.assertIsNone(r["rank1_margin"])

    def test_a_hairline_win_scores_the_same_as_a_comfortable_one(self):
        margins = [r["rank1_margin"] for r in self.report["queries"] if r["rank1_margin"] is not None]
        self.assertTrue(margins)
        self.assertGreater(max(margins) - min(margins), 0.20)
        hits = sum(1 for r in self.report["queries"] if r["rank"] == 1)
        self.assertEqual(round(hits / len(self.golden), 4), self.summary["success_at_1"])

    def test_uncovered_entries_are_named_not_just_counted(self):
        named = {g["expect"] for g in self.golden}
        named |= {n for g in self.golden for n in g["also_ok"]}
        live = {d["id"] for d in self.docs}
        self.assertEqual(sorted(live - named), self.summary["uncovered_entries"])


class TestTheSetCanStillFail(GoldenSetTestCase):
    def test_a_ranker_that_ignores_bodies_falls_below_the_floor(self):
        degraded = eval_cmd.eval_report(
            golden=self.golden, docs=self.docs, rank_fn=id_only_ranker(self.docs)
        )["summary"]
        self.assertLess(degraded["success_at_1"], FLOOR_SUCCESS_AT_1)
        self.assertLess(degraded["mrr"], FLOOR_MRR)

    def test_the_live_ranker_beats_the_degraded_one_by_a_wide_margin(self):
        degraded = eval_cmd.eval_report(
            golden=self.golden, docs=self.docs, rank_fn=id_only_ranker(self.docs)
        )["summary"]
        self.assertGreater(self.summary["mrr"] - degraded["mrr"], 0.20)


if __name__ == "__main__":
    unittest.main()
