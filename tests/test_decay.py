"""Unit tests for read-time confidence decay in knowledge/tools/_common.py."""
from __future__ import annotations

import datetime
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "knowledge" / "tools"))

import _common  # noqa: E402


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


class TestReadTimeConfidenceDecay(unittest.TestCase):
    def test_no_decay_within_grace_window(self):
        today = datetime.date(2026, 12, 11)
        fm = {"confidence": 0.9, "last_verified": "2026-07-01"}  # 163 days ago
        eff, decayed_by, age = _common.effective_confidence(fm, MANIFEST, today=today)
        self.assertEqual(eff, 0.9)
        self.assertEqual(decayed_by, 0.0)
        self.assertEqual(age, 163)

    def test_half_life_decay_after_grace_window(self):
        today = datetime.date(2026, 12, 11)
        # 360 days ago = 180d grace + 180d (1 half-life) => 0.8 * 0.5 = 0.4
        anchor = (today - datetime.timedelta(days=360)).isoformat()
        fm = {"confidence": 0.8, "last_verified": anchor}
        eff, decayed_by, age = _common.effective_confidence(fm, MANIFEST, today=today)
        self.assertEqual(eff, 0.4)
        self.assertEqual(decayed_by, 0.4)
        self.assertEqual(age, 360)

    def test_decay_respects_floor(self):
        today = datetime.date(2026, 12, 11)
        fm = {"confidence": 0.9, "last_verified": "2020-01-01"}
        eff, decayed_by, _ = _common.effective_confidence(fm, MANIFEST, today=today)
        self.assertEqual(eff, 0.1)
        self.assertEqual(decayed_by, 0.8)

    def test_low_stored_confidence_never_rises_to_floor(self):
        today = datetime.date(2026, 12, 11)
        fm = {"confidence": 0.05, "last_verified": "2020-01-01"}
        eff, decayed_by, _ = _common.effective_confidence(fm, MANIFEST, today=today)
        self.assertEqual(eff, 0.05)
        self.assertEqual(decayed_by, 0.0)

    def test_anchor_falls_back_from_last_verified_to_updated_to_created(self):
        today = datetime.date(2026, 12, 11)
        anchor = (today - datetime.timedelta(days=360)).isoformat()
        eff_upd, _, age_upd = _common.effective_confidence(
            {"confidence": 0.8, "updated": anchor, "created": "2020-01-01"},
            MANIFEST,
            today=today,
        )
        self.assertEqual(eff_upd, 0.4)
        self.assertEqual(age_upd, 360)

        eff_crt, _, age_crt = _common.effective_confidence(
            {"confidence": 0.8, "created": anchor},
            MANIFEST,
            today=today,
        )
        self.assertEqual(eff_crt, 0.4)
        self.assertEqual(age_crt, 360)

    def test_read_time_decay_never_mutates_page_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            page_path = Path(tmp) / "aged-page.md"
            original = (
                "---\n"
                "id: aged-page\n"
                "title: Aged Page\n"
                "type: concept\n"
                "status: verified\n"
                "confidence: 0.9\n"
                "sources: [s1]\n"
                "created: 2024-01-01\n"
                "updated: 2024-01-01\n"
                "last_verified: 2024-01-01\n"
                "---\n\nBody text.\n"
            )
            page_path.write_text(original, encoding="utf-8")
            page = _common.parse_page(page_path)
            eff, decayed_by, _ = _common.effective_confidence(
                page.frontmatter, MANIFEST, today=datetime.date(2026, 12, 11)
            )
            self.assertLess(eff, 0.9)
            self.assertGreater(decayed_by, 0.0)
            self.assertEqual(page_path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
