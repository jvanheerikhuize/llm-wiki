#!/usr/bin/env python3
"""Serve the LLM Wiki knowledge base to any MCP client over stdio.

    python3 knowledge/tools/mcp_server.py [--read-only]
    python3 knowledge/tools/kb.py mcp [--read-only]

Speaks the Model Context Protocol (JSON-RPC 2.0 over newline-delimited stdio)
using only the Python standard library and the sibling `knowledge/tools/`
modules. Nothing except MCP messages is written to stdout; diagnostics go to
stderr.

Writes are staged proposals only: `propose_update` and `judge` edit files in
the working tree and never commit, keeping git review as the durable write
gate. Pass `--read-only` to omit and reject all write tools.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import _common  # noqa: E402
import candidates  # noqa: E402
import context  # noqa: E402
import eval_cmd  # noqa: E402
import search  # noqa: E402
import verify  # noqa: E402

SERVER_NAME = "llm-wiki"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26"]
LATEST_PROTOCOL = PROTOCOL_VERSIONS[0]

INSTRUCTIONS = (
    "A file-based domain wiki organised into sources, entities, and concepts.\n\n"
    "Start a task with `context` to get a token-budgeted, provenance-carrying "
    "brief of the most relevant wiki pages. Use `search` for BM25 ranked hits "
    "with read-time confidence decay, `get` to read a page in full, `status` "
    "for verification health and standing contradictions, and `candidates` to "
    "review nearest-neighbour pairs for paraphrases or contradictions.\n\n"
    "Write tools (`propose_update` and `judge`) stage edits in the working tree "
    "and never commit; git review remains the durable write gate."
)

RESOURCE_PREFIX = "kb://page/"
AGENTS_URI = "kb://agents"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
RESOURCE_NOT_FOUND = -32002


class ToolError(Exception):
    """Tool-level error returned inside the tool result with `isError: true`."""


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def log(message: str) -> None:
    """Write diagnostics to stderr only (stdout is reserved for JSON-RPC)."""
    print(f"[{SERVER_NAME}] {message}", file=sys.stderr, flush=True)


def _int(args: dict[str, Any], key: str, default: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise ToolError(f"{key} must be an integer, got {args.get(key)!r}")
    return value


def _optional_type(args: dict[str, Any], manifest: dict[str, Any]) -> list[str] | None:
    raw = args.get("type")
    if raw is None:
        return None
    t = str(raw).strip()
    valid = list(manifest["page_types"].keys())
    if t not in valid:
        raise ToolError(f"type must be one of: {', '.join(valid)}")
    return [t]


def _require_page(page_id: str, manifest: dict[str, Any]) -> _common.Page:
    for p in _common.iter_pages(manifest):
        if p.id == page_id:
            return p
    raise ToolError(f"no page with id '{page_id}' — run `search` to find the right id")


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(_common.KB_ROOT))
    except ValueError:
        return str(path)


def _prepend_log(operation: str, title: str, detail: str, today: dt.date, manifest: dict[str, Any]) -> None:
    log_path = _common.KB_ROOT / manifest["paths"]["log"]
    if not log_path.is_file():
        return
    entry = f"\n## [{today.isoformat()}] {operation} | {title}\n{detail}\n"
    text = log_path.read_text(encoding="utf-8")
    marker = "\n## ["
    idx = text.find(marker)
    if idx != -1:
        updated = text[:idx] + entry + text[idx:]
    else:
        updated = text.rstrip() + "\n" + entry
    log_path.write_text(updated, encoding="utf-8")


def _write_page(page: _common.Page, fm: dict[str, Any], body: str) -> None:
    dumped = yaml.safe_dump(fm, sort_keys=False, allow_unicode=True).strip()
    content = f"---\n{dumped}\n---\n{body.lstrip('\n')}"
    if not content.endswith("\n"):
        content += "\n"
    page.path.write_text(content, encoding="utf-8")


# --- Server -----------------------------------------------------------------


class Server:
    def __init__(
        self,
        *,
        read_only: bool = False,
        verdicts_path: Path | None = None,
        today: dt.date | None = None,
    ):
        self.read_only = read_only
        self.verdicts_path = verdicts_path
        self.today = today
        self.tools = self._build_tools()

    def _now(self) -> dt.date:
        return self.today or dt.date.today()

    def _build_tools(self) -> dict[str, dict[str, Any]]:
        manifest = _common.load_manifest()
        page_types = list(manifest["page_types"].keys())
        statuses = list(manifest["base_fields"]["status"].get("enum", ["draft", "verified", "stale", "disputed"]))

        read_tools = [
            {
                "name": "context",
                "title": "Token-budgeted context pack",
                "description": (
                    "Assemble a paste-ready, token-budgeted context pack of the most "
                    "relevant wiki pages with confidence, decay, and provenance metadata."
                ),
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "task or topic query"},
                        "budget": {
                            "type": "integer",
                            "description": f"approximate token budget (default {context.DEFAULT_CONTEXT_BUDGET})",
                        },
                        "limit": {"type": "integer", "description": "max pages to consider (0 = no cap)"},
                        "type": {"type": "string", "enum": page_types, "description": "filter to one page type"},
                    },
                    "required": ["query"],
                },
                "handler": self.tool_context,
            },
            {
                "name": "search",
                "title": "BM25 ranked search",
                "description": (
                    "Field-weighted BM25 search across the wiki, nudged by page type and "
                    "read-time decayed effective confidence."
                ),
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "search query"},
                        "limit": {"type": "integer", "description": "max hits (default 10; 0 = all)"},
                        "type": {"type": "string", "enum": page_types, "description": "filter to one page type"},
                    },
                    "required": ["query"],
                },
                "handler": self.tool_search,
            },
            {
                "name": "get",
                "title": "Read one wiki page",
                "description": "Return a wiki page's full markdown, parsed frontmatter, and effective confidence.",
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "page id (filename stem)"},
                    },
                    "required": ["id"],
                },
                "handler": self.tool_get,
            },
            {
                "name": "status",
                "title": "Verification health and standing contradictions",
                "description": "Sweep every wiki page's verification health and surface standing contradictions.",
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "type": {"type": "string", "enum": page_types, "description": "filter to one page type"},
                        "state": {
                            "type": "string",
                            "enum": list(verify._ORDER),
                            "description": "filter to one verification state",
                        },
                    },
                },
                "handler": self.tool_status,
            },
            {
                "name": "candidates",
                "title": "Paraphrase and contradiction candidate pairs",
                "description": (
                    "Return nearest-neighbour page pairs for human or agent review. "
                    "Record conclusions with `judge` along both overlap (`verdict`) and "
                    "agreement (`agree`|`contradict`) axes."
                ),
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "neighbours": {
                            "type": "integer",
                            "description": f"nearest neighbours per page (default {candidates.NEIGHBOURS})",
                        },
                        "include_judged": {
                            "type": "boolean",
                            "description": "include pairs already settled on both axes",
                        },
                    },
                },
                "handler": self.tool_candidates,
            },
            {
                "name": "eval",
                "title": "Golden retrieval evaluation",
                "description": "Evaluate BM25 retrieval quality (Hit@1, Hit@3, MRR, margin) against _eval/golden.json.",
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
                "inputSchema": {"type": "object", "properties": {}},
                "handler": self.tool_eval,
            },
        ]

        write_tools = [
            {
                "name": "propose_update",
                "title": "Propose a staged page edit (not committed)",
                "description": (
                    "Stage a validated edit to an existing wiki page in the working tree "
                    "for human review. Never commits: git stays the review gate."
                ),
                "annotations": {
                    "readOnlyHint": False,
                    "destructiveHint": False,
                    "idempotentHint": True,
                    "openWorldHint": False,
                },
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "description": "page id to edit"},
                        "title": {"type": "string", "description": "replacement page title"},
                        "status": {"type": "string", "enum": statuses},
                        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                        "sources": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "replacement list of source page ids (each must exist)",
                        },
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "body": {"type": "string", "description": "replacement markdown body"},
                        "verify": {"type": "boolean", "description": "stamp last_verified to today"},
                        "verify_note": {
                            "type": "string",
                            "description": "with verify: what was checked and against which sources",
                        },
                    },
                    "required": ["id"],
                },
                "handler": self.tool_propose_update,
            },
            {
                "name": "judge",
                "title": "Record a two-axis pair judgement (staged, not committed)",
                "description": (
                    "Stage a verdict (`duplicate`, `overlap`, `distinct`) and optional "
                    "agreement (`agree`, `contradict`) for a candidate pair in _state/verdicts.json."
                ),
                "annotations": {
                    "readOnlyHint": False,
                    "destructiveHint": False,
                    "idempotentHint": True,
                    "openWorldHint": False,
                },
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "string", "description": "first page id"},
                        "b": {"type": "string", "description": "second page id"},
                        "verdict": {"type": "string", "enum": list(candidates.VERDICTS)},
                        "agreement": {"type": "string", "enum": list(candidates.AGREEMENTS)},
                        "note": {"type": "string", "description": "short rationale stored with the verdict"},
                    },
                    "required": ["a", "b", "verdict"],
                },
                "handler": self.tool_judge,
            },
        ]

        self._write_tool_names = {t["name"] for t in write_tools}
        selected = read_tools if self.read_only else read_tools + write_tools
        return {t["name"]: t for t in selected}

    # --- Tool handlers ------------------------------------------------------

    def tool_context(self, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        query = str(args.get("query") or "").strip()
        if not query:
            raise ToolError("query is required")
        manifest = _common.load_manifest()
        pack = context.context_pack(
            query,
            budget=_int(args, "budget", context.DEFAULT_CONTEXT_BUDGET),
            types=_optional_type(args, manifest),
            limit=_int(args, "limit", 0),
            manifest=manifest,
            today=self._now(),
        )
        return pack["text"], {k: v for k, v in pack.items() if k != "text"}

    def tool_search(self, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        query = str(args.get("query") or "").strip()
        if not query:
            raise ToolError("query is required")
        manifest = _common.load_manifest()
        limit = _int(args, "limit", 10)
        hits = search.rank(
            query,
            types=_optional_type(args, manifest),
            manifest=manifest,
            today=self._now(),
        )
        if limit > 0:
            hits = hits[:limit]
        slim = [{k: v for k, v in h.items() if k != "body"} for h in hits]
        if not slim:
            return "(no matches)", {"query": query, "hits": []}
        lines = []
        for i, h in enumerate(slim, 1):
            lines.append(f"{i:2}. {h['score']:6.2f}  [{h['type']}] {h['id']} — {h['title']}")
            band = _common.confidence_band(h["effective_confidence"], manifest)
            lines.append(
                f"      {h['path']}  ·  confidence: {h['effective_confidence']:.2f} ({band})"
                f"  ·  last_verified: {h.get('last_verified') or 'never'}"
            )
            if h.get("snippet"):
                lines.append(f"      … {h['snippet']}")
        return "\n".join(lines), {"query": query, "hits": slim}

    def tool_get(self, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        page_id = str(args.get("id") or "").strip()
        if not page_id:
            raise ToolError("id is required")
        manifest = _common.load_manifest()
        page = _require_page(page_id, manifest)
        eff, decayed_by, age = _common.effective_confidence(page.frontmatter, manifest, today=self._now())
        return page.path.read_text(encoding="utf-8"), {
            "id": page.id,
            "type": page.type,
            "path": _rel(page.path),
            "frontmatter": page.frontmatter,
            "effective_confidence": eff,
            "decayed_by": decayed_by,
            "age_days": age,
            "body": page.body,
        }

    def tool_status(self, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        manifest = _common.load_manifest()
        report = verify.sweep_status(
            manifest=manifest,
            today=self._now(),
            verdicts_path=self.verdicts_path,
        )
        rows = report["rows"]
        wanted_type = _optional_type(args, manifest)
        if wanted_type:
            rows = [r for r in rows if r["type"] in wanted_type]
        wanted_state = args.get("state")
        if wanted_state:
            if wanted_state not in verify._ORDER:
                raise ToolError(f"state must be one of: {', '.join(verify._ORDER)}")
            rows = [r for r in rows if r["state"] == wanted_state]
        if not rows:
            return "no pages match", {"rows": [], "counts": {}, "contradictions": report["contradictions"]}
        lines = [f"{r['state']:<12} {r['id']:<34} {r['note']}" for r in rows]
        counts = {s: sum(1 for r in rows if r["state"] == s) for s in verify._ORDER}
        summary = ", ".join(f"{counts[s]} {s}" for s in verify._ORDER if counts[s])
        lines.append(f"\nsummary: {summary}")
        return "\n".join(lines), {
            "rows": rows,
            "counts": {k: v for k, v in counts.items() if v},
            "attention": report["attention"],
            "contradictions": report["contradictions"],
        }

    def tool_candidates(self, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        neighbours = _int(args, "neighbours", candidates.NEIGHBOURS)
        if neighbours < 1:
            raise ToolError("neighbours must be at least 1")
        include_judged = bool(args.get("include_judged", False))
        pairs, skipped = candidates.candidate_pairs(
            neighbours=neighbours,
            include_judged=include_judged,
            verdicts_path=self.verdicts_path,
        )
        text = candidates.format_candidates(pairs, neighbours)
        return text, {"neighbours": neighbours, "pairs": pairs, "too_short": skipped}

    def tool_eval(self, _args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        if not eval_cmd.GOLDEN_FILE.is_file():
            raise ToolError(f"golden fixture not found: {_rel(eval_cmd.GOLDEN_FILE)}")
        report = eval_cmd.eval_report(eval_cmd.load_golden())
        s = report["summary"]
        text = (
            f"queries: {s['queries']}  "
            f"success@1: {s['success_at_1']:.3f}  "
            f"recall@3: {s['recall_at_3']:.3f}  "
            f"MRR: {s['mrr']:.3f}  "
            f"median_rank1_margin: {s['median_rank1_margin']}"
        )
        return text, report

    def tool_judge(self, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        verdict = str(args.get("verdict") or "").strip()
        if verdict not in candidates.VERDICTS:
            raise ToolError(f"verdict must be one of: {', '.join(candidates.VERDICTS)}")
        agreement = str(args.get("agreement") or "").strip() or None
        if agreement and agreement not in candidates.AGREEMENTS:
            raise ToolError(f"agreement must be one of: {', '.join(candidates.AGREEMENTS)}")
        a_id = str(args.get("a") or "").strip()
        b_id = str(args.get("b") or "").strip()
        if not a_id or not b_id:
            raise ToolError("both a and b are required")
        manifest = _common.load_manifest()
        a_page = _require_page(a_id, manifest)
        b_page = _require_page(b_id, manifest)
        try:
            record = candidates.record_verdict(
                a_page,
                b_page,
                verdict,
                note=args.get("note"),
                agreement=agreement,
                verdicts_path=self.verdicts_path,
                today=self._now(),
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from None
        vpath = self.verdicts_path or candidates.VERDICTS_FILE
        agreed = f" ({agreement})" if agreement else ""
        text = f"recorded (staged, not committed): {record['a']} <-> {record['b']} = {verdict}{agreed}"
        return text, {
            "a": record["a"],
            "b": record["b"],
            "verdict": verdict,
            "agreement": agreement,
            "file": _rel(vpath),
            "committed": False,
        }

    def tool_propose_update(self, args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        page_id = str(args.get("id") or "").strip()
        if not page_id:
            raise ToolError("id is required")
        manifest = _common.load_manifest()
        all_pages = list(_common.iter_pages(manifest))
        by_id = {p.id: p for p in all_pages}
        page = by_id.get(page_id)
        if page is None:
            raise ToolError(f"no page with id '{page_id}' — run `search` to find the right id")

        fm = dict(page.frontmatter)
        changed: set[str] = set()
        today = self._now()

        if "title" in args:
            title = str(args["title"]).strip()
            if not title:
                raise ToolError("title cannot be empty")
            fm["title"] = title
            changed.add("title")

        if "sources" in args:
            srcs = args["sources"]
            if not isinstance(srcs, list):
                raise ToolError("sources must be a list of source page ids")
            cleaned_srcs = [str(s).strip() for s in srcs if str(s).strip()]
            source_ids = {p.id for p in all_pages if p.type == "source"}
            for sid in cleaned_srcs:
                if sid not in source_ids:
                    raise ToolError(f"unknown source page '{sid}' — refusing to cite a missing source")
            fm["sources"] = cleaned_srcs
            changed.add("sources")

        if "tags" in args:
            tags = args["tags"]
            if not isinstance(tags, list):
                raise ToolError("tags must be a list of strings")
            fm["tags"] = [str(t).strip() for t in tags if str(t).strip()]
            changed.add("tags")

        valid_statuses = set(manifest["base_fields"]["status"].get("enum", ["draft", "verified", "stale", "disputed"]))
        if "status" in args:
            st = str(args["status"]).strip()
            if st not in valid_statuses:
                raise ToolError(f"status must be one of: {', '.join(sorted(valid_statuses))}")
            fm["status"] = st
            changed.add("status")

        if "confidence" in args:
            raw_conf = args["confidence"]
            if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)):
                raise ToolError(f"confidence must be a number in [0.0, 1.0], got {raw_conf!r}")
            conf = float(raw_conf)
            if not (0.0 <= conf <= 1.0):
                raise ToolError("confidence must be between 0.0 and 1.0")
            fm["confidence"] = round(conf, 3)
            changed.add("confidence")

        verify_note = args.get("verify_note")
        if verify_note is not None and not args.get("verify"):
            raise ToolError("verify_note requires verify: true")
        if args.get("verify"):
            fm["last_verified"] = today.isoformat()
            changed.add("last_verified")
            if "status" not in args:
                fm["status"] = "verified"
                changed.add("status")

        new_body = page.body
        if "body" in args and args["body"] is not None:
            body_str = str(args["body"])
            if not body_str.strip():
                raise ToolError("body cannot be empty — omit it to leave the body unchanged")
            dangling = [t for t in _common.WIKILINK_RE.findall(body_str) if t not in by_id]
            if dangling:
                raise ToolError(
                    f"dangling wikilink(s): {', '.join(sorted(set(dangling)))} — refusing to break links"
                )
            new_body = body_str
            changed.add("body")

        if not changed:
            raise ToolError("nothing to change — pass title, status, confidence, sources, tags, body, or verify")

        # Enforce manifest confidence policy on non-source pages
        pol = manifest["confidence_policy"]
        effective_sources = fm.get("sources") or []
        if page.type != "source" and not effective_sources:
            cap = float(pol["unsourced_confidence_cap"])
            if float(fm.get("confidence", 0.0) or 0.0) > cap:
                raise ToolError(f"unsourced page confidence cannot exceed {cap}")
            if fm.get("status") == "verified":
                raise ToolError("unsourced page cannot be marked 'verified'")

        fm["updated"] = today.isoformat()
        _write_page(page, fm, new_body)

        changed_list = sorted(changed)
        detail = f"Staged {', '.join(changed_list)} on [[{page.id}]] via MCP `propose_update`."
        if verify_note:
            detail += f" Verify note: {verify_note}"
        _prepend_log("verify" if args.get("verify") else "update", page.id, detail, today, manifest)

        rel = _rel(page.path)
        log(f"staged {', '.join(changed_list)} on {rel}")
        text = (
            f"Staged {', '.join(changed_list)} on {rel}.\n\n"
            "The change is in the working tree and has NOT been committed. Review with:\n"
            f"    git diff -- {rel}"
        )
        return text, {
            "id": page.id,
            "path": rel,
            "changed": changed_list,
            "committed": False,
            "review": f"git diff -- {rel}",
        }

    # --- Resources ----------------------------------------------------------

    def list_resources(self) -> list[dict[str, Any]]:
        manifest = _common.load_manifest()
        resources: list[dict[str, Any]] = []
        agents_md = _common.KB_ROOT / "AGENTS.md"
        if agents_md.is_file():
            resources.append({
                "uri": AGENTS_URI,
                "name": "AGENTS.md",
                "title": "Agent contract",
                "description": "How this knowledge base is structured and maintained.",
                "mimeType": "text/markdown",
            })
        for p in _common.iter_pages(manifest):
            title = str(p.frontmatter.get("title", p.id))
            resources.append({
                "uri": RESOURCE_PREFIX + p.id,
                "name": p.id,
                "title": f"{title} ({p.type})",
                "description": f"{p.type} · status={p.frontmatter.get('status', '?')}",
                "mimeType": "text/markdown",
            })
        return resources

    def read_resource(self, uri: str) -> dict[str, Any]:
        if uri == AGENTS_URI:
            path = _common.KB_ROOT / "AGENTS.md"
            if not path.is_file():
                raise RpcError(RESOURCE_NOT_FOUND, f"resource not found: {uri}")
            return {"uri": uri, "mimeType": "text/markdown", "text": path.read_text(encoding="utf-8")}
        if not uri.startswith(RESOURCE_PREFIX):
            raise RpcError(RESOURCE_NOT_FOUND, f"resource not found: {uri}")
        page_id = uri[len(RESOURCE_PREFIX):]
        manifest = _common.load_manifest()
        for p in _common.iter_pages(manifest):
            if p.id == page_id:
                return {"uri": uri, "mimeType": "text/markdown", "text": p.path.read_text(encoding="utf-8")}
        raise RpcError(RESOURCE_NOT_FOUND, f"resource not found: {uri}")

    # --- JSON-RPC dispatch --------------------------------------------------

    def initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        requested = params.get("protocolVersion")
        version = requested if requested in PROTOCOL_VERSIONS else LATEST_PROTOCOL
        client = (params.get("clientInfo") or {}).get("name", "unknown client")
        log(f"{client} connected, protocol {version}{' (read-only)' if self.read_only else ''}")
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {
                "name": SERVER_NAME,
                "title": "LLM Wiki knowledge base",
                "version": SERVER_VERSION,
            },
            "instructions": INSTRUCTIONS,
        }

    def call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        tool = self.tools.get(name)
        if tool is None:
            if name in self._write_tool_names:
                raise RpcError(INVALID_PARAMS, f"tool '{name}' is disabled: server is running --read-only")
            raise RpcError(INVALID_PARAMS, f"unknown tool: {name!r}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise RpcError(INVALID_PARAMS, "arguments must be an object")
        try:
            text, structured = tool["handler"](arguments)
        except ToolError as exc:
            return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        except (OSError, ValueError) as exc:
            log(f"{name} failed: {type(exc).__name__}: {exc}")
            return {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}
        return {
            "content": [{"type": "text", "text": text}],
            "structuredContent": structured,
            "isError": False,
        }

    def handle(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return self.initialize(params)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [{k: v for k, v in t.items() if k != "handler"} for t in self.tools.values()]}
        if method == "tools/call":
            return self.call_tool(params)
        if method == "resources/list":
            return {"resources": self.list_resources()}
        if method == "resources/templates/list":
            return {
                "resourceTemplates": [
                    {
                        "uriTemplate": RESOURCE_PREFIX + "{id}",
                        "name": "Wiki page",
                        "title": "Wiki page by id",
                        "description": "One wiki page addressed by its id.",
                        "mimeType": "text/markdown",
                    }
                ]
            }
        if method == "resources/read":
            uri = params.get("uri")
            if not uri:
                raise RpcError(INVALID_PARAMS, "uri is required")
            return {"contents": [self.read_resource(str(uri))]}
        raise RpcError(METHOD_NOT_FOUND, f"method not found: {method}")


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def dispatch(server: Server, message: Any) -> dict[str, Any] | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(None, INVALID_REQUEST, "expected a JSON-RPC 2.0 object")
    method = message.get("method")
    if not isinstance(method, str):
        return _error(message.get("id"), INVALID_REQUEST, "missing method")
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return _error(message.get("id"), INVALID_PARAMS, "params must be an object")

    is_notification = "id" not in message
    try:
        result = server.handle(method, params)
    except RpcError as exc:
        if is_notification:
            return None
        return _error(message["id"], exc.code, str(exc))
    except Exception as exc:  # pragma: no cover - defensive boundary
        log(f"{method} raised {type(exc).__name__}: {exc}")
        if is_notification:
            return None
        return _error(message["id"], INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")

    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}


def serve(
    stdin=None,
    stdout=None,
    *,
    read_only: bool = False,
    verdicts_path: Path | None = None,
    today: dt.date | None = None,
) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    server = Server(read_only=read_only, verdicts_path=verdicts_path, today=today)
    log(f"serving {_common.KB_ROOT} over stdio ({len(server.tools)} tools, protocol {LATEST_PROTOCOL})")
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response = _error(None, PARSE_ERROR, f"invalid JSON: {exc}")
        else:
            if isinstance(message, list):
                response = _error(None, INVALID_REQUEST, "batch requests are not supported")
            else:
                response = dispatch(server, message)
        if response is None:
            continue
        stdout.write(json.dumps(response) + "\n")
        stdout.flush()
    log("stdin closed, exiting")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Serve the LLM Wiki knowledge base over MCP (stdio).")
    ap.add_argument(
        "--read-only", action="store_true",
        help="expose only read tools; omit and reject propose_update and judge",
    )
    ns = ap.parse_args(argv)
    try:
        return serve(read_only=ns.read_only)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
