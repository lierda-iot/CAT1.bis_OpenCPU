#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only block catalog derived from existing capability truth.

A block is one capability row or one app/demo directory that is not represented
by a capability row.  Nothing here invents facts: switches, defaults, L0 case
names and documents are read from `docs/product/capabilities.md`, the project
config and the existing checker.  `docs/generated/BLOCKS.json` is a generated
view (on demand, never an always-injected block).

Usage:
    python .agents/tools/catalog/catalog.py --write
    python .agents/tools/catalog/catalog.py --check
    python .agents/tools/catalog/catalog.py --brief
    python .agents/tools/catalog/catalog.py --id quiz --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROJECT = "L_CT4IT02_1698W"
PAGE = ROOT / "docs" / "product" / "capabilities.md"
OUT = ROOT / "docs" / "generated" / "BLOCKS.json"
SCHEMA = "lsdk-block-catalog/1"
DIR_RE = re.compile(r"\b(?:app|demo)_[a-z0-9_]+\b")
L0_RE = re.compile(r"`(l0_[a-z0-9_]+)`")

# Import the existing parsers rather than coding a second capability parser.
sys.path.insert(0, str(ROOT / ".agents" / "tools" / "build"))
sys.path.insert(0, str(ROOT / ".agents" / "tools" / "contextpack"))
import check_capabilities as checker  # noqa: E402
import gen_context  # noqa: E402


def actual_dirs(root=ROOT):
    base = Path(root) / "examples" / PROJECT
    found = []
    for part in ("app/src", "demo/src"):
        folder = base / part
        if folder.is_dir():
            for child in sorted(folder.iterdir()):
                if child.is_dir() and child.name.split("_", 1)[0] in ("app", "demo"):
                    found.append(child.name)
    return sorted(set(found))


def _dir_kind(name):
    if name.startswith("app_"):
        return "app"
    if name.startswith("demo_"):
        return "demo"
    return "capability"


def _inferred_switches(root, directory):
    """Find a conventional switch for a directory that has no capability row."""
    slug = directory.split("_", 1)[1].upper()
    defaults = checker.config_defaults()
    candidates = ("APP_%s_EN" % slug, "HWDEMO_%s_EN" % slug)
    found = [name for name in candidates if name in defaults]
    return found


def scan(root=ROOT):
    root = Path(root)
    page = root / "docs" / "product" / "capabilities.md"
    if not page.is_file():
        raise FileNotFoundError(str(page))
    text = page.read_text(encoding="utf-8")
    raw_rows = [cells for cells in checker.table_rows(text) if len(cells) >= 7]
    # Same parsing rules and id algorithm as gen_context.scan_capabilities, but
    # rooted at the caller's tree rather than the module's REPO constant.
    entries, seen, grades = [], {}, {}
    for cells in raw_rows:
        capability, switch_cell, default_cell, where_cell, conflict, evidence, grade = [
            cell.strip() for cell in cells[:7]]
        switches = checker.SWITCH_RE.findall(switch_cell)
        demos = [tok for tok in checker.CODE_RE.findall(where_cell) if tok.startswith("demo_")]
        docs = [tok for tok in checker.LINK_RE.findall(where_cell)
                if not tok.startswith(("http://", "https://"))]
        cases = [tok for tok in checker.CODE_RE.findall(evidence) if tok.startswith("l0_")]
        demo = demos[0].split("/")[0] if demos else None
        base = gen_context._capability_id(switches, demo)
        if base in seen:
            seen[base] += 1
            suffix = gen_context._slug(switches)
            base = "%s-%s" % (base, suffix) if suffix and suffix != base else \
                "%s-%d" % (base, seen[base])
        else:
            seen[base] = 1
        entries.append({"id": base, "what": gen_context._short_title(capability),
                        "switches": switches, "default": default_cell.replace("**", ""),
                        "grade": grade, "doc": docs[0] if docs else None,
                        "evidence": cases,
                        "conflicts": None if conflict in ("", "-", "—") else conflict,
                        "demo": demo})
        grades[grade] = grades.get(grade, 0) + 1
    actual = set(actual_dirs(root))
    covered = set()
    blocks = []
    for row, entry in zip(raw_rows, entries):
        where = row[3]
        dirs = sorted({name for name in DIR_RE.findall(where) if name in actual})
        covered.update(dirs)
        kind = _dir_kind(dirs[0]) if len(dirs) == 1 else (
            "mixed" if dirs else "capability")
        blocks.append({
            "id": entry["id"],
            "kind": kind,
            "what": entry["what"],
            "description": row[0],
            "grade": entry.get("grade"),
            "switches": list(entry.get("switches") or []),
            "default": entry.get("default"),
            "dirs": dirs,
            "doc": entry.get("doc"),
            "evidence": list(entry.get("evidence") or []),
            "conflicts": entry.get("conflicts"),
            "source": "capability-row",
        })
    # Directories not covered by any capability row are still discoverable;
    # mark them explicitly as needing a manifest rather than guessing facts.
    for directory in sorted(actual - covered):
        switches = _inferred_switches(root, directory)
        blocks.append({
            "id": directory,
            "kind": _dir_kind(directory),
            "what": directory,
            "description": "",
            "grade": None,
            "switches": switches,
            "default": None,
            "dirs": [directory],
            "doc": None,
            "evidence": [],
            "conflicts": None,
            "source": "directory",
            "needs_manifest": True,
        })
    blocks.sort(key=lambda item: (item["id"]))
    return {"schema": SCHEMA, "source": "docs/product/capabilities.md",
            "generated_by": ".agents/tools/catalog/catalog.py", "count": len(blocks),
            "blocks": blocks}


def canonical(document):
    return json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def write(root=ROOT, out=None):
    root = Path(root)
    target = Path(out) if out else root / "docs" / "generated" / "BLOCKS.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    document = scan(root)
    target.write_text(canonical(document), encoding="utf-8")
    return document, target


def brief_lines(document, limit=None):
    rows = document.get("blocks", [])
    if limit is not None:
        rows = rows[:int(limit)]
    lines = ["%-30s %-10s %-34s %s" % ("id", "kind", "switch", "what")]
    for block in rows:
        lines.append("%-30s %-10s %-34s %s"
                     % (block["id"], block["kind"], ",".join(block["switches"]) or "-",
                        (block.get("what") or "")[:52]))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="write docs/generated/BLOCKS.json")
    parser.add_argument("--check", action="store_true", help="compare generated file with tree")
    parser.add_argument("--brief", action="store_true", help="one line per block")
    parser.add_argument("--id", help="one block id, JSON")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(argv)
    try:
        if args.id:
            doc = scan(args.root)
            block = next((item for item in doc["blocks"] if item["id"] == args.id), None)
            if block is None:
                print("unknown block: %s" % args.id, file=sys.stderr)
                return 1
            print(json.dumps(block, ensure_ascii=False, indent=2))
            return 0
        if args.write:
            doc, target = write(args.root)
            print("wrote %d blocks to %s" % (doc["count"], target.relative_to(Path(args.root))))
            return 0
        if args.check:
            target = Path(args.root) / "docs" / "generated" / "BLOCKS.json"
            if not target.is_file():
                print("FAIL: %s is missing; run --write" % target, file=sys.stderr)
                return 1
            current = scan(args.root)
            stored = json.loads(target.read_text(encoding="utf-8"))
            if current != stored:
                print("FAIL: catalog drift; regenerate with python .agents/tools/catalog/catalog.py --write",
                      file=sys.stderr)
                return 1
            print("OK: block catalog matches the tree (%d blocks)" % current["count"])
            return 0
        doc = scan(args.root)
        if args.brief:
            print("\n".join(brief_lines(doc, args.limit)))
            print("\n%d blocks; details: python .agents/tools/catalog/catalog.py --id <id>" % doc["count"])
            return 0
        print(json.dumps(doc, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
