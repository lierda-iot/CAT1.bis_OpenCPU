#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Link/path integrity check for the LSDK skills toolkit.

Verifies that every repo path referenced by the skills actually exists:
  1. Markdown relative links  [text](path)         -> resolved against the file
  2. Backtick-quoted repo paths `tools/...` etc.   -> resolved against repo root

Skips volatile/artifact dirs (gccout/, out/) and anything containing a
placeholder (<...>). Exits 0 when clean, 1 when dangling references remain.
"""

import os
import re
import sys

SKILLS = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(SKILLS))  # .../cat1.bis_opencpu_internal

PREFIXES = ("tools/", "docs/", "examples/", "config/", "rules/",
            "components/", ".workbuddy/", "Makefile", "build.bat")
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")
BACKTICK = re.compile(r"`([^`]+)`")


def is_candidate(token):
    if token.startswith(("http://", "https://", "mailto:", "#")):
        return False
    if "<" in token or ">" in token:  # placeholders like gccout/<工程名>/
        return False
    if "*" in token:  # glob patterns like lsdk-*/SKILL.md
        return False
    if token.startswith(("gccout/", "out/")):  # volatile artifact dirs
        return False
    return token.startswith(PREFIXES) or "/" in token and token.split("/")[0] in (
        "tools", "docs", "examples", "config", "rules", "components", ".workbuddy")


def main():
    problems = []
    checked = 0
    for dirpath, dirs, names in os.walk(SKILLS):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in sorted(names):
            if n.startswith(".") or not n.endswith(".md"):
                continue
            path = os.path.join(dirpath, n)
            rel = os.path.relpath(path, SKILLS)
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
                token = m.group(1).strip()
                if not is_candidate(token):
                    continue
                # trim trailing punctuation that is not part of the path
                token = token.rstrip(".,;:)（(，。；：）")
                if not token:
                    continue
                resolved = os.path.normpath(os.path.join(REPO_ROOT, token))
                checked += 1
                if not os.path.exists(resolved):
                    problems.append("%s: missing repo path -> %s" % (rel, token))

    print("== checked %d references ==" % checked)
    for p in problems:
        print("  - %s" % p)
    print("== result: %s ==" % ("PASS" if not problems else "FAIL (%d)" % len(problems)))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
