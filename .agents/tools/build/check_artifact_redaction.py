#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Artifact redaction scanner (V9-06, stage 1).

WHY
    vibe.py already scrubs its own verdict.json, but other evidence writers
    (status cards, test logs, future scripts) have no common check. This
    scanner looks for machine-specific strings in those artifacts.

SAFETY
    Strictly read-only. It NEVER prints the offending line - a scanner that
    echoes the secret into a log is not a fix. Only the repo-relative path,
    the line number and the finding category are reported.

STAGE 1 SCOPE
    New file only, NOT registered in GATES. Default mode is 'warn': findings
    are reported honestly but do not turn an existing tree red. Use --mode
    fail once the historical artifacts have been scrubbed. Rollback = delete
    this file.

USAGE
    python .agents/tools/build/check_artifact_redaction.py
    python .agents/tools/build/check_artifact_redaction.py --mode fail
    python .agents/tools/build/check_artifact_redaction.py --json
    python .agents/tools/build/check_artifact_redaction.py --selftest

EXIT
    0 clean, or findings reported in warn mode, or selftest passed
    1 findings in fail mode, or selftest failed
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# Same shape as .agents/tools/validate_toolkit.py: COMx is the only allowed
# placeholder, so a real fixed port matches and the placeholder does not.
ABS_PATH = re.compile(r"[A-Za-z]:[\\/]")
FIXED_COM = re.compile(r"\bCOM(?!x\b)\d+\b", re.IGNORECASE)
HOME_HINT = re.compile(r"(?i)(?:[\\/]Users[\\/]|[\\/]home[\\/])[A-Za-z0-9._-]+[\\/]")

PATTERNS = (
    (ABS_PATH, "absolute_path"),
    (FIXED_COM, "fixed_com_port"),
    (HOME_HINT, "home_directory"),
)
TARGETS = (
    "out/**/verdict.json",
    "out/statuscard/*.md",
    "examples/L_CT4IT02_1698W/tests/testlog/*.log",
)
MAX_PRINTED = 20


def scan_line(text):
    """Pure function: categories found in one line (never returns the text)."""
    return [kind for pattern, kind in PATTERNS if pattern.search(text)]


def findings(root=ROOT):
    out = []
    for pattern in TARGETS:
        for path in sorted(root.glob(pattern)):
            if not path.is_file():
                continue
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            relative = path.relative_to(root).as_posix()
            for number, line in enumerate(lines, 1):
                for kind in scan_line(line):
                    out.append({"file": relative, "line": number, "kind": kind})
    return out


def selftest():
    # Built by concatenation so this file itself contains no fixed port or
    # machine-specific path literal.
    clean = "COMx placeholder, .agents/tools/build/x.py, 12 tests OK"
    bad_path = "C:" + "\\" + "Users\\probe\\out\\verdict.json"
    bad_port = "COM" + "32"
    cases = [
        ("clean text", scan_line(clean), []),
        ("absolute path + home dir", scan_line(bad_path),
         ["absolute_path", "home_directory"]),
        ("fixed port", scan_line(bad_port), ["fixed_com_port"]),
        ("COMx is allowed", scan_line("port COMx by description"), []),
    ]
    failed = 0
    for name, got, expected in cases:
        ok = got == expected
        failed += 0 if ok else 1
        print("[%s] %s -> %s" % ("OK" if ok else "FAIL", name, got))
    print("-- selftest: %d cases, %d failed" % (len(cases), failed))
    return 0 if failed == 0 else 1


def main():
    parser = argparse.ArgumentParser(
        description="Scan evidence artifacts for machine-specific strings."
    )
    parser.add_argument("--mode", choices=("warn", "fail"), default="warn")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()

    if args.selftest:
        return selftest()

    found = findings()
    if args.json:
        print(json.dumps({
            "mode": args.mode,
            "count": len(found),
            "findings": found,
        }, ensure_ascii=False, indent=2))
    else:
        print("== artifact redaction: %d patterns, %d finding(s), mode=%s =="
              % (len(TARGETS), len(found), args.mode))
        for item in found[:MAX_PRINTED]:
            # Deliberately no offending text, only location + category.
            print("[%s] %s:%d %s"
                  % ("FAIL" if args.mode == "fail" else "WARN",
                     item["file"], item["line"], item["kind"]))
        if len(found) > MAX_PRINTED:
            print("... %d more (use --json for the full list)"
                  % (len(found) - MAX_PRINTED))
        print("-- result: %s" % ("RED" if found and args.mode == "fail" else "OK"))
    return 1 if found and args.mode == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
