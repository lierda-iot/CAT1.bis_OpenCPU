#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gate: the public showcase generator stays a single version-free file.

Why
    The gallery is now maintained through one canonical generator:
    examples/L_CT4IT02_1698W/tools/showcase/build_sdk_showcase.py
    Historical builders live in docs/internal. A copied build_sdk_showcase_vN.py
    could silently resurrect the old import chain (v17 used shared + v4 -> v2).
    This read-only gate keeps the public boundary honest.

Checks
    * examples/.../tools/showcase contains exactly one .py: build_sdk_showcase.py
    * the canonical generator imports no build_sdk_showcase_v* module
    * no tracked file is named build_sdk_showcase_v*.py

Exit codes: 0 clean; 1 layout regression; 2 usage/IO error.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GENERATOR_DIR = ROOT / "examples" / "L_CT4IT02_1698W" / "tools" / "showcase"
CANONICAL = GENERATOR_DIR / "build_sdk_showcase.py"


def check() -> list[str]:
    problems: list[str] = []
    if not CANONICAL.is_file():
        problems.append("missing canonical generator: %s"
                        % CANONICAL.relative_to(ROOT).as_posix())
        return problems
    if not GENERATOR_DIR.is_dir():
        problems.append("missing generator directory")
        return problems
    python_files = sorted(p.name for p in GENERATOR_DIR.iterdir()
                          if p.is_file() and p.suffix == ".py")
    if python_files != [CANONICAL.name]:
        problems.append("public generator directory must contain only "
                        "%s, found: %s" % (CANONICAL.name, ", ".join(python_files)))
    text = CANONICAL.read_text(encoding="utf-8")
    if "build_sdk_showcase_v" in text:
        problems.append("canonical generator still references build_sdk_showcase_v*")
    proc = subprocess.run(["git", "ls-files", "--",
                           "examples/L_CT4IT02_1698W/tools/showcase"],
                          cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        problems.append("git ls-files failed: %s" % (proc.stderr.strip()[:200] or proc.returncode))
    else:
        versioned = [p for p in proc.stdout.splitlines()
                     if Path(p).name.startswith("build_sdk_showcase_v")
                     and p.endswith(".py")]
        if versioned:
            problems.append("tracked versioned generators: " + ", ".join(versioned))
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        problems = check()
    except OSError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"ok": not problems, "problems": problems},
                         ensure_ascii=False, indent=2))
    elif problems:
        print("FAIL:")
        for problem in problems:
            print("  - " + problem)
    else:
        print("PASS: single showcase generator build_sdk_showcase.py")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
