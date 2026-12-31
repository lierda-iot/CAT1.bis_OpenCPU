#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate a selection of catalog blocks before touching the build.

Reuses `.agents/tools/build/check_app_combo.py` (the checked-in mirror of the Makefile
`$(error)` rules) and the generated block catalog; it does not create a second
set of conflict rules.  Nothing compiles, flashes or writes the tree.

Usage:
    python .agents/tools/catalog/validate.py --blocks quiz --mode app --json
    python .agents/tools/catalog/validate.py --blocks quiz,pomodoro --mode app
    python .agents/tools/catalog/validate.py --blocks app_salary --mode app \
        --switch APP_MP3_HEADLESS_EN=y

Exit codes: 0 no blockers, 1 blockers or unknown subject, 2 usage/IO.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / ".agents" / "tools" / "build"))
import catalog  # noqa: E402
import check_app_combo as combo  # noqa: E402


def _board_registry(root):
    path = Path(root) / ".agents" / "tools" / "contextpack" / "platforms.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _mode_of(block):
    for name in block.get("switches", []):
        if name.startswith("APP_"):
            return "app"
        if name.startswith("HWDEMO_"):
            return "demo"
    kinds = {catalog._dir_kind(d) for d in block.get("dirs", [])}
    if kinds == {"app"}:
        return "app"
    if kinds == {"demo"}:
        return "demo"
    return None


def validate_selection(root, block_ids, mode=None, board=None, overrides=()):
    root = Path(root)
    document = catalog.scan(root)
    by_id = {item["id"]: item for item in document["blocks"]}
    blockers, warnings, questions = [], [], []
    switches = {}
    inferred_modes = set()
    for block_id in block_ids:
        block = by_id.get(block_id)
        if block is None:
            blockers.append({"code": "unknown-block", "cause": "no block named %r in catalog" % block_id,
                             "next": "python .agents/tools/catalog/catalog.py --brief",
                             "question": "你想用哪个已有能力？请从目录里选，或先给它建 manifest。"})
            continue
        inferred = _mode_of(block)
        if inferred:
            inferred_modes.add(inferred)
        for name in block.get("switches", []):
            switches[name] = "y"
    if mode is None:
        if len(inferred_modes) == 1:
            mode = next(iter(inferred_modes))
        elif len(inferred_modes) > 1:
            blockers.append({"code": "mixed-build-modes", "cause": "selection mixes app and demo switches",
                             "next": "separate app-mode and demo-mode products (BUILD_MODE is one value)",
                             "question": "这次要编 app 还是 demo 模式？"})
        elif switches:
            mode = "app" if any(k.startswith("APP_") for k in switches) else "demo"
    if mode not in ("app", "demo"):
        blockers.append({"code": "mode-unknown", "cause": "cannot infer BUILD_MODE for this selection",
                         "next": "pass --mode app|demo",
                         "question": "这个产品是 app 模式还是 demo 模式？"})
        return {"ok": False, "mode": mode, "blocks": list(block_ids), "switches": switches,
                "blockers": blockers, "warnings": warnings, "questions": questions}
    for item in overrides:
        if "=" not in item:
            blockers.append({"code": "bad-switch", "cause": "override must be NAME=VALUE: %r" % item,
                             "next": "use --switch NAME=y", "question": None})
            continue
        name, value = item.split("=", 1)
        switches[name.strip()] = value.strip()

    # Board is a separate fact: unknown board is a question, not a default.
    registry = _board_registry(root)
    board_id = board or (registry or {}).get("default_board")
    if registry is not None:
        if board_id not in registry.get("boards", {}):
            blockers.append({"code": "unknown-board", "cause": "board %r is not registered" % board_id,
                             "next": "use one of: " + ", ".join(sorted(registry["boards"])),
                             "question": "这一版烧到哪块板？请确认板卡型号/丝印。"})
        elif board and board_id not in registry.get("boards", {}):
            blockers.append({"code": "unknown-board", "cause": "unregistered board %r" % board_id,
                             "next": ".agents/tools/contextpack/platforms.json"})

    findings = []
    combo.rule(mode, switches, findings)
    for finding in findings:
        entry = {"code": "combo:" + finding.get("rule", "?"),
                 "cause": finding.get("message", ""), "next": finding.get("makefile", "-")}
        if finding.get("level") == "FAIL":
            blockers.append(entry)
        else:
            warnings.append(entry)
    return {"ok": not blockers, "mode": mode, "board": board_id,
            "blocks": list(block_ids), "switches": switches, "blockers": blockers,
            "warnings": warnings, "questions": questions}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--blocks", required=True, help="comma-separated catalog block ids")
    parser.add_argument("--mode", choices=("app", "demo"))
    parser.add_argument("--board", default=None)
    parser.add_argument("--switch", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(argv)
    try:
        result = validate_selection(args.root, [x.strip() for x in args.blocks.split(",") if x.strip()],
                                    args.mode, args.board, args.switch)
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("mode=%s board=%s blocks=%s switches=%s"
              % (result.get("mode"), result.get("board"), ",".join(result.get("blocks", [])),
                 ",".join("%s=%s" % item for item in sorted(result.get("switches", {}).items()))))
        for item in result["blockers"]:
            print("BLOCKER [%s] %s" % (item["code"], item["cause"]))
            if item.get("next"):
                print("  next: %s" % item["next"])
        for item in result["warnings"]:
            print("WARN [%s] %s" % (item["code"], item["cause"]))
        print("PASS" if result["ok"] else "FAIL")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
