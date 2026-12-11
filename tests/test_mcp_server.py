"""Unit tests for the stdlib stdio MCP server."""
from __future__ import annotations

import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS_DIR = Path(__file__).resolve().parent.parent / "knowledge" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import _common  # noqa: E402
import mcp_server  # noqa: E402
import scaffold  # noqa: E402


class McpServerReadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.verdicts_path = Path(self.tmp.name) / "verdicts.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_initialize_and_read_only_drops_write_tools(self):
        ro = mcp_server.Server(read_only=True, verdicts_path=self.verdicts_path, today=dt.date(2026, 12, 11))
        rw = mcp_server.Server(read_only=False, verdicts_path=self.verdicts_path, today=dt.date(2026, 12, 11))

        init = mcp_server.dispatch(ro, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "clientInfo": {"name": "test"}},
        })
        self.assertEqual(init["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(init["result"]["serverInfo"]["name"], "llm-wiki")

        ro_names = {t["name"] for t in mcp_server.dispatch(ro, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
        rw_names = {t["name"] for t in mcp_server.dispatch(rw, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
        self.assertNotIn("propose_update", ro_names)
        self.assertNotIn("judge", ro_names)
        self.assertIn("propose_update", rw_names)
        self.assertIn("judge", rw_names)

        denied = mcp_server.dispatch(ro, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "propose_update", "arguments": {"id": "llm-wiki-pattern", "title": "X"}},
        })
        self.assertEqual(denied["error"]["code"], mcp_server.INVALID_PARAMS)
        self.assertIn("--read-only", denied["error"]["message"])

    def test_read_tools_and_resources(self):
        srv = mcp_server.Server(read_only=True, verdicts_path=self.verdicts_path, today=dt.date(2026, 12, 11))

        s_res = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search", "arguments": {"query": "Karpathy wiki", "limit": 3}},
        })["result"]
        self.assertFalse(s_res["isError"])
        self.assertGreater(len(s_res["structuredContent"]["hits"]), 0)

        c_res = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "context", "arguments": {"query": "Karpathy wiki", "budget": 600}},
        })["result"]
        self.assertFalse(c_res["isError"])
        self.assertGreater(len(c_res["structuredContent"]["entries"]), 0)

        g_res = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "get", "arguments": {"id": "llm-wiki-pattern"}},
        })["result"]
        self.assertFalse(g_res["isError"])
        self.assertEqual(g_res["structuredContent"]["id"], "llm-wiki-pattern")

        st_res = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "status", "arguments": {}},
        })["result"]
        self.assertFalse(st_res["isError"])
        self.assertGreater(len(st_res["structuredContent"]["rows"]), 0)

        cand_res = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "candidates", "arguments": {"neighbours": 1}},
        })["result"]
        self.assertFalse(cand_res["isError"])
        self.assertGreater(len(cand_res["structuredContent"]["pairs"]), 0)

        ev_res = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 6, "method": "tools/call",
            "params": {"name": "eval", "arguments": {}},
        })["result"]
        self.assertFalse(ev_res["isError"])
        self.assertGreaterEqual(ev_res["structuredContent"]["summary"]["success_at_1"], 0.8)

        resources = mcp_server.dispatch(srv, {"jsonrpc": "2.0", "id": 7, "method": "resources/list"})["result"]["resources"]
        uris = {r["uri"] for r in resources}
        self.assertIn("kb://agents", uris)
        self.assertIn("kb://page/llm-wiki-pattern", uris)

        read_res = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 8, "method": "resources/read",
            "params": {"uri": "kb://page/llm-wiki-pattern"},
        })["result"]
        self.assertIn("llm-wiki-pattern", read_res["contents"][0]["text"])

        missing = mcp_server.dispatch(srv, {
            "jsonrpc": "2.0", "id": 9, "method": "resources/read",
            "params": {"uri": "kb://page/does-not-exist"},
        })
        self.assertEqual(missing["error"]["code"], mcp_server.RESOURCE_NOT_FOUND)

    def test_stdio_framing_and_error_handling(self):
        lines = [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            "{bad json",
            json.dumps([{"jsonrpc": "2.0", "id": 2, "method": "ping"}]),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "unknown/method"}),
        ]
        stdin = io.StringIO("\n".join(lines) + "\n")
        stdout = io.StringIO()
        rc = mcp_server.serve(stdin=stdin, stdout=stdout, read_only=True, verdicts_path=self.verdicts_path)
        self.assertEqual(rc, 0)
        responses = [json.loads(line) for line in stdout.getvalue().strip().splitlines()]
        self.assertEqual(len(responses), 4)  # notification emits no response
        self.assertEqual(responses[0]["result"], {})
        self.assertEqual(responses[1]["error"]["code"], mcp_server.PARSE_ERROR)
        self.assertEqual(responses[2]["error"]["code"], mcp_server.INVALID_REQUEST)
        self.assertEqual(responses[3]["error"]["code"], mcp_server.METHOD_NOT_FOUND)


class McpServerWriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "repo"
        self.target.mkdir()
        self.kb_dir = scaffold.scaffold_target(self.target, include_workflow=False)
        # Seed one source and one concept page inside the isolated KB.
        (self.kb_dir / "wiki" / "sources" / "src-a.md").write_text(
            "---\n"
            "id: src-a\n"
            "title: Source A\n"
            "type: source\n"
            "status: verified\n"
            "confidence: 0.9\n"
            "sources: []\n"
            "origin: raw/src-a.txt\n"
            "media_type: text\n"
            "created: 2026-12-01\n"
            "updated: 2026-12-01\n"
            "last_verified: 2026-12-01\n"
            "---\n\n# Source A\n\nPrimary evidence about [[concept-a]].\n",
            encoding="utf-8",
        )
        (self.kb_dir / "wiki" / "concepts" / "concept-a.md").write_text(
            "---\n"
            "id: concept-a\n"
            "title: Concept A\n"
            "type: concept\n"
            "status: draft\n"
            "confidence: 0.25\n"
            "sources: []\n"
            "created: 2026-12-01\n"
            "updated: 2026-12-01\n"
            "---\n\n# Concept A\n\nInitial draft referencing [[src-a]].\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_propose_update_validates_and_stages_without_committing(self):
        verdicts_path = self.kb_dir / "_state" / "verdicts.json"
        with mock.patch.object(_common, "KB_ROOT", self.kb_dir), \
             mock.patch.object(_common, "MANIFEST", self.kb_dir / "manifest.yaml"):
            srv = mcp_server.Server(read_only=False, verdicts_path=verdicts_path, today=dt.date(2026, 12, 11))

            # Reject unsourced high confidence.
            bad_conf = mcp_server.dispatch(srv, {
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "propose_update", "arguments": {"id": "concept-a", "confidence": 0.9}},
            })["result"]
            self.assertTrue(bad_conf["isError"])

            # Reject dangling wikilink.
            bad_link = mcp_server.dispatch(srv, {
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "propose_update", "arguments": {"id": "concept-a", "body": "See [[ghost-page]]."}},
            })["result"]
            self.assertTrue(bad_link["isError"])

            # Valid staged update with source + verify.
            ok = mcp_server.dispatch(srv, {
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {
                    "name": "propose_update",
                    "arguments": {
                        "id": "concept-a",
                        "sources": ["src-a"],
                        "confidence": 0.85,
                        "verify": True,
                        "verify_note": "Checked against src-a",
                        "body": "# Concept A\n\nVerified claim backed by [[src-a]].\n",
                    },
                },
            })["result"]
            self.assertFalse(ok["isError"])
            self.assertFalse(ok["structuredContent"]["committed"])

            reloaded = _common.parse_page(self.kb_dir / "wiki" / "concepts" / "concept-a.md")
            self.assertEqual(reloaded.frontmatter["status"], "verified")
            self.assertEqual(reloaded.frontmatter["confidence"], 0.85)
            self.assertEqual(reloaded.frontmatter["last_verified"], "2026-12-11")
            self.assertIn("Verified claim", reloaded.body)
            self.assertIn("Checked against src-a", (self.kb_dir / "log.md").read_text(encoding="utf-8"))

            # Stage a pair judgement via MCP judge tool.
            j_res = mcp_server.dispatch(srv, {
                "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {
                    "name": "judge",
                    "arguments": {"a": "src-a", "b": "concept-a", "verdict": "overlap", "agreement": "agree"},
                },
            })["result"]
            self.assertFalse(j_res["isError"])
            self.assertFalse(j_res["structuredContent"]["committed"])
            self.assertTrue(verdicts_path.is_file())


if __name__ == "__main__":
    unittest.main()
