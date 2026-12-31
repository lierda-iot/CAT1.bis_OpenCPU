#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check the derived block catalog's claims against the tree.

`catalog.py` derives the catalog; this gate checks the saved `BLOCKS.json` is
current and that every claim in it (switch, directory, document, L0 case) still
resolves.  It does not create a second capability table.

Usage:
    python .agents/tools/catalog/check_blocks.py --check
    python .agents/tools/catalog/check_blocks.py --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / ".agents" / "tools" / "build"))
sys.path.insert(0, str(ROOT / ".agents" / "tools" / "contextpack"))
import catalog  # noqa: E402
import check_capabilities as checker  # noqa: E402


def check(root=ROOT):
    root = Path(root)
    issues = []
    target = root / "docs" / "generated" / "BLOCKS.json"
    if not target.is_file():
        return ["docs/generated/BLOCKS.json is missing; run catalog.py --write"]
    try:
        saved = json.loads(target.read_text(encoding="utf-8"))
        current = catalog.scan(root)
    except (OSError, ValueError) as exc:
        return ["cannot read catalog: %s" % exc]
    if saved != current:
        issues.append("BLOCKS.json drifted from the tree; run catalog.py --write")
    defaults = checker.config_defaults()
    actual = set(catalog.actual_dirs(root))
    ids, seen_dirs = set(), set()
    blocks = saved.get("blocks", []) if isinstance(saved, dict) else []
    if not blocks:
        issues.append("catalog has no blocks")
    for block in blocks:
        block_id = block.get("id")
        if not isinstance(block_id, str) or not block_id:
            issues.append("block without id: %r" % (block,))
            continue
        if block_id in ids:
            issues.append("duplicate block id: %s" % block_id)
        ids.add(block_id)
        if block.get("source") not in ("capability-row", "directory"):
            issues.append("%s: unknown source %r" % (block_id, block.get("source")))
        for name in block.get("switches", []):
            if name not in defaults:
                issues.append("%s: switch %s is not in the project config" % (block_id, name))
        for name in block.get("dirs", []):
            if name not in actual:
                issues.append("%s: directory %s does not exist" % (block_id, name))
            seen_dirs.add(name)
        doc = block.get("doc")
        if doc:
            target_doc = (root / "docs" / "product" / doc.split("#")[0]).resolve()
            if not target_doc.exists():
                issues.append("%s: doc target does not exist: %s" % (block_id, doc))
    for directory in sorted(actual - seen_dirs):
        issues.append("directory %s is not in the catalog" % directory)
    return issues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(argv)
    issues = check(args.root)
    if args.json:
        print(json.dumps({"ok": not issues, "issues": issues}, ensure_ascii=False, indent=2))
    elif issues:
        for issue in issues:
            print("FAIL: %s" % issue)
        print("== %d issue(s) ==" % len(issues))
    else:
        print("OK: block catalog matches the tree")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
