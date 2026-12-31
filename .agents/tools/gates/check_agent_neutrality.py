#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agent-neutrality gate: the shared path must work for every client.

Why this exists
    `.agents/skills/lsdk-dsh-vibe/` is an adapter for one client (its tools are
    `lsdk_install`, `lsdk_status`, ...). Everything else - `AGENTS.md`, the
    shared contract, the other skills, the development guides, the product
    capability pages - is the path any agent is expected to walk with only a
    shell and a file reader. One copied DSH tool call into a shared skill makes
    that skill unusable outside DSH, and nothing else would notice: the skill
    still parses and its links still resolve.

What counts
    * DSH-only tool names (`lsdk_install`, `lsdk_status`, ...) in any scanned
      file are a violation - outside the adapter they cannot be executed.
    * "DSH" / "DeepSeek Harness" is allowed in client lists and in the adapter
      index row (a list of supported clients is not a dependency).
    * Adapter files (`lsdk-dsh-vibe/`) and history (`docs/internal/analysis/**`,
      `docs/internal/product-concepts/**`, `docs/internal/**`) are out of scope.

Usage
    python .agents/tools/gates/check_agent_neutrality.py
    python .agents/tools/gates/check_agent_neutrality.py --json
    python .agents/tools/gates/check_agent_neutrality.py --root <dir>   # tests only

Exit codes: 0 clean, 1 violation, 2 usage/IO problem.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# Files that make up the shared path every agent is handed.  Missing files are
# skipped (a fresh checkout may not have every optional page); a broken read is
# reported as an environment error rather than silently ignored.
SCAN_GLOBS = (
    "AGENTS.md",
    ".agents/README.md",
    ".agents/AGENT_CONTRACT.md",
    ".agents/AGENT_CONTRACT_AUTHORING.md",
    ".agents/skills/lsdk-*/SKILL.md",
    "docs/development/*.md",
    "docs/product/README.md",
    "docs/product/capabilities.md",
    "docs/product/capabilities/*.md",
)

EXCLUDED_PARTS = {
    "lsdk-dsh-vibe",      # the client adapter itself
}
EXCLUDED_PREFIXES = (
    "docs/internal/analysis/",
    "docs/internal/product-concepts/",
    "docs/internal/",
)

TOOL_RE = re.compile(
    r"\blsdk_(?:install|status|device|configure|pack|catalog)\b")
CLIENT_WORDS = ("Codex", "Claude Code", "Cursor", "Copilot", "Gemini CLI",
                "Trae", "Windsurf", "Cline", "Roo", "DeepSeek Harness")
CLIENT_RE = re.compile(r"DeepSeek Harness|\bDSH\b")


def scanned_files(root):
    """Return scanned paths in a deterministic order."""
    root = Path(root)
    found = []
    for pattern in SCAN_GLOBS:
        for path in root.glob(pattern):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if any(part in EXCLUDED_PARTS for part in path.parts):
                continue
            if any(rel.startswith(prefix) for prefix in EXCLUDED_PREFIXES):
                continue
            if path not in found:
                found.append(path)
    return sorted(found)


def allowed_client_line(line):
    """True when a client name appears in a list/table row, not a dependency.

    * a client-list paragraph mentions at least three clients;
    * the discovery table row starts with `| DeepSeek Harness |`;
    * the adapter's own row in a skill index names `lsdk-dsh-vibe`.
    """
    if "lsdk-dsh-vibe" in line:
        return True
    if line.lstrip().startswith("| DeepSeek Harness |"):
        return True
    return sum(1 for name in CLIENT_WORDS if name in line) >= 3


def violations_in(text, rel):
    """Find violations in one file's text; returns [(rel, line_no, kind, line)]."""
    out = []
    for number, line in enumerate(text.splitlines(), 1):
        if TOOL_RE.search(line):
            out.append((rel, number, "dsh-tool", line.strip()))
        elif CLIENT_RE.search(line) and not allowed_client_line(line):
            out.append((rel, number, "dsh-dependency", line.strip()))
    return out


def check(root=ROOT):
    root = Path(root)
    files = scanned_files(root)
    problems = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SystemExit("cannot read %s: %s" % (path, exc))
        problems.extend(violations_in(text, path.relative_to(root).as_posix()))
    return files, problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(ROOT),
                        help="repository root to scan (tests only)")
    parser.add_argument("--json", action="store_true", help="machine readable")
    args = parser.parse_args(argv)
    try:
        files, problems = check(args.root)
    except SystemExit as exc:
        if args.json:
            print(json.dumps({"ok": False, "output": [], "error": str(exc),
                              "hint": ""}, ensure_ascii=False))
        else:
            print("FAIL: %s" % exc)
        return 2
    if args.json:
        print(json.dumps({
            "ok": not problems,
            "output": {"files": len(files), "violations": [
                {"file": rel, "line": line, "kind": kind, "text": text}
                for rel, line, kind, text in problems]},
            "error": "" if not problems else "%d DSH dependency(ies) in the shared path" % len(problems),
            "hint": "" if not problems else "move DSH-only content to .agents/skills/lsdk-dsh-vibe/ "
                    "or reword the client list",
        }, ensure_ascii=False))
    elif problems:
        print("FAIL: %d DSH dependency(ies) in the shared path" % len(problems))
        for rel, line, kind, text in problems:
            print("  %s:%d [%s] %s" % (rel, line, kind, text[:160]))
        print("  hint: DSH-only tools belong in .agents/skills/lsdk-dsh-vibe/; "
              "client lists may name DeepSeek Harness.")
    else:
        print("PASS: %d file(s) scanned; no DSH dependency in the shared path" % len(files))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
