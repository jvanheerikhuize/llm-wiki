"""Batch ingest must never discard an inbox file that raw/ does not hold."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "knowledge" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import scaffold  # noqa: E402


class BatchIngestNameClashTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.kb = scaffold.scaffold_target(Path(self.tmp.name), subdir="knowledge", name="T")
        self.inbox_file = self.kb / "inbox" / "report.txt"
        self.raw_file = self.kb / "raw" / "report.txt"
        self.inbox_file.write_text("first version\n")
        first = self._ingest()
        self.assertEqual(first.returncode, 0, msg=first.stdout + first.stderr)

    def tearDown(self):
        self.tmp.cleanup()

    def _ingest(self):
        return subprocess.run(
            [sys.executable, "tools/kb.py", "ingest"],
            cwd=self.kb, capture_output=True, text=True, check=False,
        )

    def test_different_content_stays_in_inbox_and_fails(self):
        self.inbox_file.write_text("revised version\n")
        proc = self._ingest()
        self.assertEqual(proc.returncode, 1, msg=proc.stdout + proc.stderr)
        self.assertIn("different file with that name", proc.stdout)
        self.assertEqual(self.inbox_file.read_text(), "revised version\n")
        self.assertEqual(self.raw_file.read_text(), "first version\n")

    def test_identical_content_is_skipped_and_cleared(self):
        self.inbox_file.write_text("first version\n")
        proc = self._ingest()
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("1 skipped", proc.stdout)
        self.assertFalse(self.inbox_file.exists())
        self.assertEqual(self.raw_file.read_text(), "first version\n")


if __name__ == "__main__":
    unittest.main()
