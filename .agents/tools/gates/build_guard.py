#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reject documented `build.bat` command lines that are too long to build.

Why this exists (measured 2026-11-03, Windows 10 + PowerShell 5.1 + bundled
msys64, `build.bat -n build` dry runs):

make re-exports every command-line assignment (`NAME=VALUE`) through MAKEFLAGS
into the sub-make started by the root `_build_core` rule. Once that text grows
past roughly 183 characters the sub-make can no longer fork its recipe shell:
it prints one `make[1]: /bin/sh: Command not found` per `$(shell ...)` call
instead. `components/basePkg` queries the partition tables with grep/sed, so
those queries all return empty, `CONFIG_APP_BURN_ADDR` / `BURN_SIZE` /
`DEFAULT_FS_END_ADDR` are never defined, and `mem_map.h` fails with three
`undeclared` errors. The compile errors are a symptom; the cause is the length
of the command line, and nothing in the message says so.

The sweep, one probe variable of varying length on an otherwise fixed command:

    demo-table bytes | noise lines | outcome
    -----------------+-------------+---------------------
    182              | 1           | builds normally
    184              | 16          | fatal, bogus errors

It is the total, not the count: 12 assignments / 135 bytes builds, while 3
assignments / 210 bytes already fails. `PROJECT`, `MODEM`, `MODEMPKG` and
`BUILD_MODE` are exempt because they are short and genuinely identify the
build; everything else belongs in the environment, where MAKEFLAGS never sees
it. This tool keeps future docs, skills and scripts on the safe side instead of
letting the next person lose half an hour to a cryptic error.

Usage:
    python .agents/tools/gates/build_guard.py --check          # lint the repo, exit 1 on abuse
    python .agents/tools/gates/build_guard.py --self-test      # parse-rule assertions only
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# Measured fatal at 184 bytes, safe at 182. The budget keeps a margin so a
# near-miss cannot silently become a failure on another machine.
LIMIT_BYTES = 176

# These four also travel through MAKEFLAGS, but they are short, they identify
# the build, and tools/scripts legitimately construct them.
IDENTIFIERS = ("PROJECT", "MODEM", "MODEMPKG", "BUILD_MODE")

# `NAME=VALUE` where VALUE stays inside what a Makefile variable can hold.
ASSIGNMENT = re.compile(r"(?<![\w-])([A-Z][A-Z0-9_]*)=([A-Za-z0-9_./=\\-]*)")
BUILD_ENTRY = re.compile(r"build\.bat", re.IGNORECASE)
ALLOW_MARKER = "build-guard: allow-file"

TEXT_SUFFIXES = (".md", ".py", ".bat", ".ps1", ".txt", ".mdc", ".yaml", ".yml")
# Generated trees, vendor copies and build output cannot carry a documented
# command that a human copies, and scanning them costs ~200 MB of reads.
SKIP_DIRS = {".git", ".worktrees", "out", "gccout", "dist", "node_modules",
             "__pycache__", "msys64", "toolchain", "thirdparty", "7z"}
MAX_FILE_BYTES = 1 << 20          # comdb.txt dumps are 5 MB of symbols


def demoted(params):
    """Assignments that must move to the environment, and their byte cost."""
    kept, moved, size = [], [], 0
    for name, value in params:
        if name in IDENTIFIERS:
            kept.append(name + "=" + value)
            continue
        moved.append(name + "=" + value)
        size += len(name) + 1 + len(value) + 1        # NAME=VALUE plus separator
    return kept, moved, size


def scan_line(line):
    """Return (kept, moved, bytes) for one command line, or None if not ours."""
    if not BUILD_ENTRY.search(line):
        return None
    params = ASSIGNMENT.findall(line)
    if not params:
        return None
    return demoted(params)


def iter_sources(root):
    """Tracked plus new files when git answers, otherwise a pruned walk.

    `git ls-files` is faster than walking this tree on Windows and is exactly
    the right scope: the guard protects what ships."""
    import subprocess
    try:
        listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root,
                                capture_output=True, timeout=120)
        if listed.returncode == 0:
            for name in listed.stdout.decode("utf-8", "replace").split("\0"):
                if not name or not name.lower().endswith(TEXT_SUFFIXES):
                    continue
                path = root / name
                if path.is_file():
                    yield path
            return
    except (OSError, subprocess.SubprocessError):
        pass
    import os
    for parent, names, files in os.walk(root):
        names[:] = sorted(name for name in names if name not in SKIP_DIRS)
        for name in sorted(files):
            if not name.lower().endswith(TEXT_SUFFIXES):
                continue
            path = Path(parent) / name
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            yield path


def lint(root):
    """Return (violations, scanned) with one entry per over-long command."""
    violations, scanned = [], 0
    for path in iter_sources(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if ALLOW_MARKER in text:
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), 1):
            found = scan_line(line)
            if not found:
                continue
            kept, moved, size = found
            if size > LIMIT_BYTES:
                violations.append(dict(file=path.relative_to(root).as_posix(),
                                       line=number, bytes=size, moved=moved,
                                       kept=kept))
    return violations, scanned


def self_test():
    """Pin the parse rules so a refactor cannot quietly weaken the gate."""
    cases = [
        (".\\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 "
         "MODEMPKG=F9D_A BUILD_MODE=demo", 0, []),
        (".\\build.bat all PROJECT=p MODEM=m APP_BOOT_SPLASH_EN=1", 21,
         ["APP_BOOT_SPLASH_EN"]),
        (".\\build.bat all BOOT_ASSET_TAG=" + "a" * 64, 80,
         ["BOOT_ASSET_TAG"]),
        ("python tools/flashtools/flash_cli/flash.py --verify", None, []),
    ]
    for line, size, moved in cases:
        found = scan_line(line)
        if size is None:
            assert found is None, line
            continue
        assert found is not None, line
        assert found[2] == size, (line, found[2], size)
        assert [value.split("=", 1)[0] for value in found[1]] == moved, line
    # A single long value is enough to cross the budget on its own.
    _, moved, size = demoted([("BOOT_SPLASH_ASSET", "out/" + "x" * 160)])
    assert moved and size > LIMIT_BYTES
    return len(cases)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="lint the repository (default when no flag is given)")
    parser.add_argument("--self-test", action="store_true",
                        help="also assert the parse rules")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit", type=int, default=LIMIT_BYTES,
                        help="byte budget for non-identifier assignments")
    args = parser.parse_args(argv)
    if args.self_test:
        cases = self_test()
        if not args.check:
            print("self-test: %d parse cases OK" % cases)
            return 0
    violations, scanned = lint(ROOT)
    over = [item for item in violations if item["bytes"] > args.limit]
    if args.json:
        print(json.dumps(dict(ok=not over, scanned=scanned, limit=args.limit,
                              violations=over), ensure_ascii=False, indent=2))
    else:
        print("== build_guard: %d files, budget %d bytes ==" % (scanned, args.limit))
        for item in over:
            print("%s:%d  %d bytes of command-line assignments"
                  % (item["file"], item["line"], item["bytes"]))
            print("   move to the environment: " + " ".join(item["moved"]))
        if over:
            print("== result: FAIL (%d over-long build.bat line(s)) ==" % len(over))
            print("   longest documented command lines are never executed; they")
            print("   are copied. Keep only %s on the command line and pass the"
                  % "/".join(IDENTIFIERS))
            print("   rest as environment variables (see lsdk-build skills).")
        else:
            print("== result: PASS ==")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
