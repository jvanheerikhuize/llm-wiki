"""Generate the KB's structure from manifest.yaml, or scaffold a clean copy into a target repo.

Local mode (idempotent):
  python3 knowledge/tools/kb.py scaffold
  Produces inside the current KB root:
    - directory skeleton (raw/, wiki/<folder> per page type, _schema/, _templates/)
    - _schema/frontmatter.schema.json  (JSON Schema, oneOf per page type)
    - _templates/<type>.md             (starter page per type)

Target-repo mode:
  python3 knowledge/tools/kb.py scaffold --to /path/to/target-repo [--dir knowledge] [--name "My Wiki"]
  Initializes a clean, empty knowledge base inside another repository without
  copying demonstration corpus pages and without overwriting an existing directory.

Never hand-edit generated schema or template files; edit manifest.yaml and re-run.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml

from _common import KB_ROOT, load_manifest

TYPE_MAP = {"string": "string", "number": "number", "array": "array", "boolean": "boolean"}
SCHEMA_ID = "https://llm-wiki.local/knowledge/frontmatter.schema.json"


def _field_schema(spec: dict[str, Any]) -> dict[str, Any]:
    js: dict[str, Any] = {"type": TYPE_MAP.get(spec.get("type", "string"), "string")}
    if js["type"] == "array":
        js["items"] = {"type": "string"}
    if "enum" in spec:
        js["enum"] = spec["enum"]
    if "min" in spec:
        js["minimum"] = spec["min"]
    if "max" in spec:
        js["maximum"] = spec["max"]
    if "desc" in spec:
        js["description"] = spec["desc"]
    return js


def build_schema(m: dict[str, Any]) -> dict[str, Any]:
    base = m["base_fields"]
    branches = []
    for tname, tspec in m["page_types"].items():
        props, required = {}, []
        for fname, fspec in {**base, **tspec.get("fields", {})}.items():
            props[fname] = _field_schema(fspec)
            if fspec.get("required"):
                required.append(fname)
        props["type"] = {"const": tname}
        branches.append({
            "title": tspec["title"],
            "type": "object",
            "properties": props,
            "required": sorted(set(required)),
            "additionalProperties": True,
        })
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": f"{m['name']} — page frontmatter",
        "description": "GENERATED from manifest.yaml. Do not edit by hand.",
        "oneOf": branches,
    }


def build_template(tname: str, tspec: dict[str, Any], m: dict[str, Any]) -> str:
    fields = {**m["base_fields"], **tspec.get("fields", {})}
    lines = ["---"]
    defaults = {
        "id": f"REPLACE-ME-{tname}", "title": "REPLACE ME", "type": tname,
        "status": "draft", "confidence": 0.0, "sources": "[]",
        "created": "YYYY-MM-DD", "updated": "YYYY-MM-DD",
    }
    for fname, fspec in fields.items():
        if fname in defaults:
            val = defaults[fname]
        elif fspec.get("type") == "array":
            val = "[]"
        else:
            val = f"# {fspec.get('desc', '')}"
        req = "" if fspec.get("required") else "   # optional"
        lines.append(f"{fname}: {val}{req}")
    lines.append("---")
    lines.append(f"\n# {{{{title}}}}\n")
    lines.append(f"> {tspec['purpose']}\n")
    lines.append("<!-- Body: human-readable prose. Link related pages by "
                 "wrapping their id in double brackets. Cite sources inline. -->\n")
    return "\n".join(lines)


def _clean_index(m: dict[str, Any]) -> str:
    lines = [
        "---",
        f"title: {m['name']} — Index",
        "description: Auto-rebuilt catalog of wiki pages grouped by type.",
        "---",
        "",
        f"# {m['name']}",
        "",
        "Run `python3 tools/kb.py index` to rebuild these lists from `wiki/` frontmatter.",
        "",
    ]
    for tspec in m["page_types"].values():
        folder = tspec["folder"]
        lines.append(f"## {tspec['title']}s")
        lines.append("")
        lines.append(f"<!-- kb:{folder}:start -->")
        lines.append("- _(none yet)_")
        lines.append(f"<!-- kb:{folder}:end -->")
        lines.append("")
    return "\n".join(lines)


def _clean_log() -> str:
    return (
        "---\n"
        "title: Activity Log\n"
        "description: Append-only, chronological record of KB operations. Newest at top.\n"
        "---\n\n"
        "# Log\n\n"
        "Format: `## [YYYY-MM-DD] operation | Title` followed by a short note.\n"
    )


def _workflow_yaml(subdir: str) -> str:
    return (
        "name: kb-validate\n\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "  pull_request:\n"
        "  workflow_dispatch:\n\n"
        "jobs:\n"
        "  lint:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - uses: actions/setup-python@v5\n"
        "        with:\n"
        '          python-version: "3.12"\n'
        "      - run: pip install pyyaml jsonschema\n"
        "      - name: kb lint --strict\n"
        f"        working-directory: {subdir}\n"
        "        run: python3 tools/kb.py lint --strict\n"
        "      - name: kb verify --all\n"
        f"        working-directory: {subdir}\n"
        "        run: python3 tools/kb.py verify --all\n"
    )


def scaffold_local(
    kb_root: Path | None = None,
    manifest: dict[str, Any] | None = None,
    *,
    quiet: bool = False,
) -> int:
    root = kb_root or KB_ROOT
    if manifest is None:
        manifest = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    paths = manifest["paths"]

    # 1. directories
    (root / paths["raw"]).mkdir(parents=True, exist_ok=True)
    for tspec in manifest["page_types"].values():
        (root / paths["wiki"] / tspec["folder"]).mkdir(parents=True, exist_ok=True)
    schema_dir = root / paths["schema"]
    tpl_dir = root / paths["templates"]
    schema_dir.mkdir(parents=True, exist_ok=True)
    tpl_dir.mkdir(parents=True, exist_ok=True)

    # 2. JSON Schema
    schema_path = schema_dir / "frontmatter.schema.json"
    schema_path.write_text(json.dumps(build_schema(manifest), indent=2) + "\n", encoding="utf-8")
    if not quiet:
        print(f"generated {schema_path.relative_to(root)}")

    # 3. templates
    for tname, tspec in manifest["page_types"].items():
        tp = tpl_dir / f"{tname}.md"
        tp.write_text(build_template(tname, tspec, manifest), encoding="utf-8")
        if not quiet:
            print(f"generated {tp.relative_to(root)}")

    if not quiet:
        print("scaffold complete.")
    return 0


def _copy_py_tree(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.iterdir()):
        if item.name == "__pycache__" or item.suffix == ".pyc":
            continue
        target = dst / item.name
        if item.is_dir():
            _copy_py_tree(item, target)
        else:
            shutil.copy2(item, target)


def scaffold_target(
    target_repo: Path,
    *,
    subdir: str = "knowledge",
    name: str | None = None,
    include_workflow: bool = True,
) -> Path:
    """Initialize a clean, empty knowledge base inside an external target repository."""
    target_repo = Path(target_repo).resolve()
    if not target_repo.is_dir():
        raise FileNotFoundError(f"target repo does not exist: {target_repo}")

    dest = target_repo / subdir
    if dest.exists():
        raise FileExistsError(f"refusing to overwrite existing path: {dest}")

    dest.mkdir(parents=True, exist_ok=False)

    # 1. Clean manifest with target repo name
    kb_name = name or f"{target_repo.name} Knowledge Base"
    raw_manifest = (KB_ROOT / "manifest.yaml").read_text(encoding="utf-8")
    safe_name = kb_name.replace('"', '\\"')
    updated_manifest = re.sub(
        r'^name:\s*.*$',
        f'name: "{safe_name}"',
        raw_manifest,
        count=1,
        flags=re.MULTILINE,
    )
    (dest / "manifest.yaml").write_text(updated_manifest, encoding="utf-8")
    target_manifest = yaml.safe_load(updated_manifest)

    # 2. Agent contract, inbox, empty index + log, empty raw/ and wiki/ folders
    agents_src = KB_ROOT / "AGENTS.md"
    if agents_src.is_file():
        shutil.copy2(agents_src, dest / "AGENTS.md")

    inbox_dir = dest / target_manifest["paths"]["inbox"]
    inbox_dir.mkdir(parents=True, exist_ok=True)
    inbox_readme = KB_ROOT / "inbox" / "README.md"
    if inbox_readme.is_file():
        shutil.copy2(inbox_readme, inbox_dir / "README.md")
    (inbox_dir / ".gitkeep").write_text("", encoding="utf-8")

    (dest / target_manifest["paths"]["raw"]).mkdir(parents=True, exist_ok=True)
    (dest / target_manifest["paths"]["raw"] / ".gitkeep").write_text("", encoding="utf-8")

    for tspec in target_manifest["page_types"].values():
        folder = dest / target_manifest["paths"]["wiki"] / tspec["folder"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ".gitkeep").write_text("", encoding="utf-8")

    (dest / target_manifest["paths"]["index"]).write_text(_clean_index(target_manifest), encoding="utf-8")
    (dest / target_manifest["paths"]["log"]).write_text(_clean_log(), encoding="utf-8")

    # 3. Toolchain + ingestion adapters (never demo corpus pages)
    _copy_py_tree(KB_ROOT / "tools", dest / "tools")
    if (KB_ROOT / "ingest").is_dir():
        _copy_py_tree(KB_ROOT / "ingest", dest / "ingest")

    # 4. Generate schema and templates inside target KB
    scaffold_local(dest, target_manifest, quiet=True)

    # 5. Optional CI validation workflow (do not overwrite existing workflow)
    if include_workflow:
        wf_dir = target_repo / ".github" / "workflows"
        wf_dir.mkdir(parents=True, exist_ok=True)
        wf_path = wf_dir / "kb-validate.yml"
        if not wf_path.exists():
            wf_path.write_text(_workflow_yaml(subdir), encoding="utf-8")

    return dest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="kb scaffold",
        description="Regenerate schema/templates locally or initialize a clean KB in a target repo.",
    )
    ap.add_argument("--to", dest="target", default=None, help="target repository path")
    ap.add_argument("--dir", dest="subdir", default="knowledge", help="subfolder inside target repo (default: knowledge)")
    ap.add_argument("--name", default=None, help="display name for the scaffolded knowledge base")
    ap.add_argument("--no-workflow", action="store_true", help="skip writing .github/workflows/kb-validate.yml")
    ns = ap.parse_args(argv or [])

    if ns.target is None:
        return scaffold_local(KB_ROOT, load_manifest())

    try:
        dest = scaffold_target(
            Path(ns.target),
            subdir=ns.subdir,
            name=ns.name,
            include_workflow=not ns.no_workflow,
        )
    except (FileNotFoundError, FileExistsError) as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(f"scaffolded clean knowledge base into {dest}")
    print(f"next: read {dest / 'AGENTS.md'} and run `python3 {ns.subdir}/tools/kb.py lint --strict`")
    print(f"mcp:  register `python3 {ns.subdir}/tools/mcp_server.py` (or `--read-only`) in .mcp.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
