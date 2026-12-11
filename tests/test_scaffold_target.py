"""Unit tests for clean target-repository scaffolding."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent.parent / "knowledge" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import scaffold  # noqa: E402


class ScaffoldTargetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "my-domain-repo"
        self.target.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_scaffold_target_creates_clean_working_kb_and_refuses_overwrite(self):
        dest = scaffold.scaffold_target(self.target, subdir="knowledge", name="My Domain Wiki")
        self.assertEqual(dest, self.target / "knowledge")

        # Expected files exist.
        self.assertTrue((dest / "manifest.yaml").is_file())
        self.assertTrue((dest / "AGENTS.md").is_file())
        self.assertTrue((dest / "_schema" / "frontmatter.schema.json").is_file())
        self.assertTrue((dest / "_templates" / "concept.md").is_file())
        self.assertTrue((dest / "tools" / "kb.py").is_file())
        self.assertTrue((dest / "tools" / "mcp_server.py").is_file())
        self.assertTrue((dest / "tools" / "candidates.py").is_file())
        self.assertTrue((self.target / ".github" / "workflows" / "kb-validate.yml").is_file())

        # No demo pages or stale .asdlc/knowledge references copied.
        wiki_pages = list((dest / "wiki").rglob("*.md"))
        self.assertEqual(wiki_pages, [])
        raw_files = [p for p in (dest / "raw").iterdir() if p.name != ".gitkeep"]
        self.assertEqual(raw_files, [])
        manifest_text = (dest / "manifest.yaml").read_text(encoding="utf-8")
        self.assertIn('name: "My Domain Wiki"', manifest_text)
        self.assertNotIn(".asdlc/knowledge", manifest_text)

        # Strict lint and verify pass inside the freshly scaffolded KB.
        lint_proc = subprocess.run(
            [sys.executable, "tools/kb.py", "lint", "--strict"],
            cwd=dest,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(lint_proc.returncode, 0, msg=lint_proc.stdout + lint_proc.stderr)

        verify_proc = subprocess.run(
            [sys.executable, "tools/kb.py", "verify", "--all", "--strict"],
            cwd=dest,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(verify_proc.returncode, 0, msg=verify_proc.stdout + verify_proc.stderr)

        # Second run refuses to overwrite.
        with self.assertRaises(FileExistsError):
            scaffold.scaffold_target(self.target, subdir="knowledge")


if __name__ == "__main__":
    unittest.main()
