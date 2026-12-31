#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Keep this repository a producer, not a third packer.

The two app centres already implement packaging: `lsdk-dsh-app-center` has
`lib/pack.js` (shared with the `lsdk_pack` tool) plus `scripts/pack-firmware.mjs`,
and `lsdk-app-center` has `tools/pack_app.py`. Both emit the same `.lsdkapp` zip
(`app.json` + `firmware/app.binpkg`).

A third implementation here would be a third chance to drift, so this gate
forbids *writing* archives under `.agents/tools/apps/`:

    zipfile.ZipFile(..., "w" / "a" / "x")     a packer
    shutil.make_archive(...)                  a packer
    a vendored pack_app.py / pack-firmware.mjs

Reading is allowed: `release_pack.py` opens the dsh bundle to read its
SHA256SUMS, which is a check, not a packer.

What this gate deliberately does not police: writing `app.json`, `receipt.json`
or `index.json`. Those are the producer's own facts (identity, evidence,
ledger). The line is drawn at the archive itself.

Usage
    python .agents/tools/apps/check_policy.py            # scan .agents/tools/apps/*.py
    python .agents/tools/apps/check_policy.py --selftest # the matcher, on synthetic sources

Exit codes: 0 nothing forbidden found, 1 a forbidden construct is present, 2 usage or I/O problem.
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

APPS_DIR = Path(__file__).resolve().parent
WRITE_MODES = ("w", "a", "x")
VENDORED = ("pack_app.py", "pack-firmware.mjs", "pack_app.mjs")


def zip_write_offence(source: str, name: str) -> str:
    """Return a reason when `source` writes a zip, else an empty string."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return "%s does not parse: %s" % (name, exc.msg)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            attribute = getattr(func, "attr", None)
            base = getattr(getattr(func, "value", None), "id", "")
            if base == "zipfile" and attribute == "ZipFile":
                mode = ""
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                    mode = str(node.args[1].value)
                for keyword in node.keywords:
                    if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                        mode = str(keyword.value.value)
                if any(flag in mode for flag in WRITE_MODES):
                    return "%s writes a zip (ZipFile mode=%r) at line %d" % (
                        name, mode, node.lineno)
            if base == "shutil" and attribute == "make_archive":
                return "%s calls shutil.make_archive at line %d" % (name, node.lineno)
    return ""


def scan(directory: Path) -> list:
    problems = []
    for path in sorted(directory.glob("*.py")):
        problems = problems + [reason for reason in
                               [zip_write_offence(path.read_text(encoding="utf-8", errors="replace"),
                                                  path.name)] if reason]
    for name in VENDORED:
        if (directory / name).is_file():
            problems.append("%s is vendored here; the centres own the packer" % name)
    return problems


def selftest() -> int:
    checks = 0
    assert zip_write_offence("import zipfile", "t.py") == ""
    assert "writes a zip" in zip_write_offence(
        "import zipfile\nzipfile.ZipFile('a.zip', 'w')", "t.py")
    assert "writes a zip" in zip_write_offence(
        "import zipfile\nzipfile.ZipFile('a.zip', mode='a')", "t.py")
    assert zip_write_offence("import zipfile\nzipfile.ZipFile('a.zip').read('x')", "t.py") == ""
    assert "make_archive" in zip_write_offence(
        "import shutil\nshutil.make_archive('a', 'zip', 'd')", "t.py")
    assert "does not parse" in zip_write_offence("def broken(:", "t.py")
    checks += 6
    print("[policy] selftest: %d checks OK" % checks)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="No third packer in this repository")
    parser.add_argument("--dir", default=str(APPS_DIR))
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    directory = Path(args.dir)
    if not directory.is_dir():
        print("[policy] no such directory: %s" % directory, file=sys.stderr)
        return 2
    problems = scan(directory)
    if problems:
        print("[policy] forbidden packer constructs under %s:" % directory.name)
        for reason in problems:
            print("       " + reason)
        return 1
    print("[policy] %s: no zip writing, no vendored packer (the centres pack)"
          % directory.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
