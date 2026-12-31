#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Link/path integrity check for the LSDK agent toolkit under `.agents/`.

Verifies that every repo path referenced by the agent toolkit actually exists:
  1. Markdown relative links  [text](path)         -> resolved against the file
  2. Backtick-quoted repo paths `tools/...` etc.   -> resolved against repo root

Skips volatile/artifact dirs (gccout/, out/), anything containing a
placeholder (<...>) or a glob (*), and any path git ignores - an extracted
toolchain or generated package is legitimately absent from a fresh clone, so its
absence says nothing about the reference. Exits 0 when clean, 1 when dangling
references remain.

Usage
    python .agents/tools/check_links.py
"""
import os
import re
import subprocess
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # .agents/
REPO_ROOT = os.path.dirname(HOME)                                    # repo root

PREFIXES = ("tools/", "docs/", "examples/", "config/", "rules/",
            "components/", ".agents/", "Makefile", "build.bat", "AGENTS.md")
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")
BACKTICK = re.compile(r"`([^`]+)`")
ROOTS = ("tools", "docs", "examples", "config", "rules", "components", ".agents")


def is_git_ignored(rel_path):
    """True when git ignores this path (so a clone will not have it).

    `tools/toolchain/gcc/` and `dist/` are gitignored build products. A skill
    may legitimately name them, but they only exist after extraction/build - a
    fresh checkout must not be reported as having a dead reference.
    """
    try:
        proc = subprocess.run(["git", "check-ignore", "-q", rel_path],
                              cwd=REPO_ROOT, capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False           # no git: fall back to the plain existence test
    return proc.returncode == 0


def is_candidate(token):
    if token.startswith(("http://", "https://", "mailto:", "#")):
        return False
    if "<" in token or ">" in token:      # placeholders like gccout/<BOARD>/
        return False
    if "*" in token:                      # glob patterns like lsdk-*/SKILL.md
        return False
    if token.startswith(("gccout/", "out/")):   # volatile artifact dirs
        return False
    return token.startswith(PREFIXES) or ("/" in token
                                          and token.split("/")[0] in ROOTS)


def main():
    problems = []
    checked = 0
    for dirpath, dirs, names in os.walk(HOME):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
        for n in sorted(names):
            if n.startswith(".") or not n.endswith(".md"):
                continue
            path = os.path.join(dirpath, n)
            rel = os.path.relpath(path, HOME).replace("\\", "/")
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
            # 1. markdown links (relative to the file's directory)
            for m in MD_LINK.finditer(text):
                target = m.group(1)
                if target.startswith(("http", "#")):
                    continue
                resolved = os.path.normpath(os.path.join(dirpath, target))
                checked += 1
                if not os.path.exists(resolved):
                    problems.append("%s: dead markdown link -> %s" % (rel, target))
            # 2. backtick repo paths (relative to repo root)
            for m in BACKTICK.finditer(text):
                token = m.group(1).strip().rstrip(".,;:)")
                if not token or not is_candidate(token):
                    continue
                resolved = os.path.normpath(os.path.join(REPO_ROOT, token))
                checked += 1
                if not os.path.exists(resolved) and not is_git_ignored(token):
                    problems.append("%s: missing repo path -> %s" % (rel, token))

    print("== checked %d references ==" % checked)
    for p in problems:
        print("  - %s" % p)
    print("== result: %s ==" % ("PASS" if not problems else "FAIL (%d)" % len(problems)))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
