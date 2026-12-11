"""Unit tests for nearest-neighbour candidate blocking and two-axis judgement."""
from __future__ import annotations

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "knowledge" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import _common  # noqa: E402
import candidates  # noqa: E402
import verify  # noqa: E402


def _make_page(pid: str, title: str, body: str, *, ptype: str = "concept", sources=None, last_verified="2026-12-01"):
    fm = {
        "id": pid,
        "title": title,
        "type": ptype,
        "status": "verified" if sources else "draft",
        "confidence": 0.8 if sources else 0.3,
        "sources": sources or [],
        "created": "2026-12-01",
        "updated": "2026-12-01",
    }
    if last_verified:
        fm["last_verified"] = last_verified
    return _common.Page(path=Path(f"/tmp/{pid}.md"), frontmatter=fm, body=body)


class CandidatesAndJudgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.verdicts_path = Path(self.tmp.name) / "verdicts.json"
        self.p_alpha = _make_page(
            "alpha-retrieval",
            "BM25 Ranked Retrieval",
            (
                "BM25 term frequency inverse document frequency ranking scores wiki pages "
                "across title identifier metadata body fields while applying read time "
                "confidence decay so older unverified claims rank below fresh verified notes "
                "without editing files on disk."
            ),
            sources=["src-1"],
        )
        self.p_beta = _make_page(
            "beta-paraphrase",
            "Term Frequency Scoring and Decay",
            (
                "Term frequency and inverse document frequency ranking evaluates wiki pages "
                "across title metadata and body fields using read time confidence decay so "
                "stale claims rank lower than freshly verified notes without mutating files."
            ),
            sources=["src-1"],
        )
        self.p_gamma = _make_page(
            "gamma-gardening",
            "Tomato Pruning Schedule",
            (
                "Prune indeterminate tomato suckers in early morning sunlight using clean shears "
                "to improve airflow across garden beds and reduce fungal blight during humid summer "
                "weeks while watering steadily at the roots."
            ),
            sources=["src-1"],
        )
        self.pages = [self.p_alpha, self.p_beta, self.p_gamma]

    def tearDown(self):
        self.tmp.cleanup()

    def test_nearest_neighbour_surfaces_paraphrase_pair(self):
        pairs, skipped = candidates.candidate_pairs(
            neighbours=1, pages=self.pages, verdicts_path=self.verdicts_path, min_tokens=10
        )
        self.assertEqual(skipped, [])
        pair_ids = [(p["a"], p["b"]) for p in pairs]
        self.assertIn(("alpha-retrieval", "beta-paraphrase"), pair_ids)
        self.assertEqual(pair_ids[0], ("alpha-retrieval", "beta-paraphrase"))

    def test_settled_agreeing_pair_drops_out_and_edit_reopens_it(self):
        candidates.record_verdict(
            self.p_alpha,
            self.p_beta,
            "overlap",
            agreement="agree",
            note="Complementary pages",
            verdicts_path=self.verdicts_path,
            today=dt.date(2026, 12, 11),
        )
        pairs, _ = candidates.candidate_pairs(
            neighbours=1, pages=self.pages, verdicts_path=self.verdicts_path, min_tokens=10
        )
        self.assertNotIn(("alpha-retrieval", "beta-paraphrase"), [(p["a"], p["b"]) for p in pairs])

        # Metadata-only update (last_verified) must NOT reopen the verdict.
        self.p_alpha.frontmatter["last_verified"] = "2026-12-11"
        pairs_meta, _ = candidates.candidate_pairs(
            neighbours=1, pages=self.pages, verdicts_path=self.verdicts_path, min_tokens=10
        )
        self.assertNotIn(("alpha-retrieval", "beta-paraphrase"), [(p["a"], p["b"]) for p in pairs_meta])

        # include_judged=True returns the settled pair.
        all_pairs, _ = candidates.candidate_pairs(
            neighbours=1, include_judged=True, pages=self.pages, verdicts_path=self.verdicts_path, min_tokens=10
        )
        hit = next(p for p in all_pairs if (p["a"], p["b"]) == ("alpha-retrieval", "beta-paraphrase"))
        self.assertEqual(hit["verdict"], "overlap")
        self.assertEqual(hit["agreement"], "agree")
        self.assertFalse(hit["verdict_stale"])

        # Editing the body reopens the pair and marks verdict_stale.
        self.p_beta.body += " Added a new claim about vector embeddings."
        reopened, _ = candidates.candidate_pairs(
            neighbours=1, pages=self.pages, verdicts_path=self.verdicts_path, min_tokens=10
        )
        reopened_hit = next(p for p in reopened if (p["a"], p["b"]) == ("alpha-retrieval", "beta-paraphrase"))
        self.assertTrue(reopened_hit["verdict_stale"])

    def test_half_judged_and_duplicate_stay_in_queue(self):
        candidates.record_verdict(
            self.p_alpha,
            self.p_beta,
            "distinct",
            agreement=None,
            note="First pass",
            verdicts_path=self.verdicts_path,
        )
        pairs, _ = candidates.candidate_pairs(
            neighbours=1, pages=self.pages, verdicts_path=self.verdicts_path, min_tokens=10
        )
        hit = next(p for p in pairs if (p["a"], p["b"]) == ("alpha-retrieval", "beta-paraphrase"))
        self.assertIsNone(hit["agreement"])

        # Re-judging with note=None preserves the earlier note.
        rec = candidates.record_verdict(
            self.p_alpha,
            self.p_beta,
            "duplicate",
            agreement="agree",
            note=None,
            verdicts_path=self.verdicts_path,
        )
        self.assertEqual(rec["note"], "First pass")
        pairs_dup, _ = candidates.candidate_pairs(
            neighbours=1, pages=self.pages, verdicts_path=self.verdicts_path, min_tokens=10
        )
        self.assertIn(("alpha-retrieval", "beta-paraphrase"), [(p["a"], p["b"]) for p in pairs_dup])

    def test_standing_contradiction_surfaces_in_verify_sweep(self):
        candidates.record_verdict(
            self.p_alpha,
            self.p_beta,
            "overlap",
            agreement="contradict",
            note="Disagree on decay floor",
            verdicts_path=self.verdicts_path,
        )
        contras = candidates.standing_contradictions(pages=self.pages, verdicts_path=self.verdicts_path)
        self.assertEqual(len(contras), 1)
        self.assertEqual((contras[0]["a"], contras[0]["b"]), ("alpha-retrieval", "beta-paraphrase"))

        sweep = verify.sweep_status(
            pages=self.pages,
            verdicts_path=self.verdicts_path,
            today=dt.date(2026, 12, 11),
        )
        self.assertEqual(sweep["counts"]["contradicted"], 2)
        self.assertGreaterEqual(sweep["attention"], 2)


if __name__ == "__main__":
    unittest.main()
