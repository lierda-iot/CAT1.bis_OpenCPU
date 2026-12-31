#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate the LSDK skills toolkit (scans only this directory, non-recursive
into dot-dirs).

Checks, in order:
  1. YAML front-matter: required fields, skill naming, name == directory name,
     description length + ASCII trigger words, compatibility as a scalar string
  2. SKILL.md body: no cross-skill references (dangling pointer when a client
     loads a single skill), size limit
  3. README.md skill table: version column matches each SKILL.md version
  4. every .md/.py: no absolute paths, no hardcoded COM numbers

Rules 1-3 are the "agent skills open spec" intersection that Codex / Claude
Code / Cursor / Copilot / Gemini CLI / Cline / Roo all rely on.
"""
import os
import re
import sys

SKILLS = os.path.dirname(os.path.abspath(__file__))

# drive-letter absolute path: a single letter followed by ':' then \ or /,
# not part of a URL scheme (https://...) and not preceded by a letter.
ABS_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?![\\/])")
# hardcoded COM number; COMx placeholder is allowed
FIXED_COM = re.compile(r"\bCOM(?!x\b)\d+\b", re.IGNORECASE)
REQUIRED = ["name", "description", "description_en", "version", "compatibility"]
# Agent Skills open spec limits
MAX_DESC = 1024
MAX_COMPAT = 500
MAX_BYTES = 12000
# any mention of another skill inside a SKILL.md body is a dangling pointer for
# clients that only load that one skill
CROSS_REF = re.compile(r"lsdk-[a-z-]+")
# README skill table: link cell immediately followed by the version cell
README_VERSION = re.compile(r"\((lsdk-[a-z-]+)/SKILL\.md\)\s*\|\s*([^\s|]+)\s*\|")


def parse_frontmatter(text):
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    data = {}
    key = None
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if m:
            key = m.group(1)
            data[key] = m.group(2).strip()
        elif key and line.startswith("  "):
            data[key] += " " + line.strip()
    return data


def raw_frontmatter(text):
    """Return the raw front-matter block (without the --- fences)."""
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    return text[3:end]


def fm_kind(raw, key):
    """'list' when `key:` is followed by YAML list items, 'scalar' when the value
    sits on the key line, 'missing' when the key is absent."""
    if raw is None:
        return "missing"
    lines = raw.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^%s:\s*(.*)$" % re.escape(key), line)
        if not m:
            continue
        if m.group(1).strip():
            return "scalar"
        for nxt in lines[i + 1:]:
            if nxt.startswith("  ") and nxt.strip():
                return "list"
            if nxt and not nxt.startswith(" "):
                break
        return "scalar"
    return "missing"


def body_after_frontmatter(text):
    end = text.find("\n---", 3)
    return text[end + 4:] if end >= 0 else text


def check_readme_versions(versions):
    """README.md skill table must list every skill with its current version."""
    problems = []
    path = os.path.join(SKILLS, "README.md")
    if not os.path.isfile(path):
        return ["README.md missing; cannot cross-check skill versions"]
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    listed = {m.group(1): m.group(2) for m in README_VERSION.finditer(text)}
    for name, ver in sorted(versions.items()):
        if name not in listed:
            problems.append("README.md: skill table has no version cell for %s" % name)
        elif listed[name] != ver:
            problems.append("README.md: %s version %r != SKILL.md %r"
                            % (name, listed[name], ver))
    for name in sorted(listed):
        if name not in versions:
            problems.append("README.md: lists unknown skill %s" % name)
    return problems


def main():
    failures = []
    files = []
    for dirpath, dirs, names in os.walk(SKILLS):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            if n.startswith("."):
                continue
            if n.endswith(".md") or n.endswith(".py"):
                files.append(os.path.join(dirpath, n))
    files.sort()
    skill_mds = [f for f in files if f.endswith("SKILL.md")]
    print("== scanned files: %d (SKILL.md: %d) ==" % (len(files), len(skill_mds)))

    seen = set()
    versions = {}
    for f in skill_mds:
        with open(f, "r", encoding="utf-8") as fh:
            text = fh.read()
        rel = os.path.relpath(f, SKILLS)
        fm = parse_frontmatter(text)
        if fm is None:
            failures.append("%s: no YAML front-matter" % rel)
            continue
        for k in REQUIRED:
            if not fm.get(k):
                failures.append("%s: missing front-matter field %r" % (rel, k))
        nm = fm.get("name", "")
        if not re.match(r"^lsdk-[a-z-]+$", nm):
            failures.append("%s: bad skill name %r" % (rel, nm))
        if nm in seen:
            failures.append("%s: duplicate skill name %r" % (rel, nm))
        seen.add(nm)
        # name must equal its parent directory name: Copilot / Cline / Roo drop
        # mismatching skills silently, with no error message
        parent = os.path.basename(os.path.dirname(f))
        if nm and nm != parent:
            failures.append("%s: name %r != directory %r" % (rel, nm, parent))
        # description: length cap + ASCII trigger words for non-Chinese clients
        desc = fm.get("description", "")
        if len(desc) > MAX_DESC:
            failures.append("%s: description too long (%d > %d)"
                            % (rel, len(desc), MAX_DESC))
        if desc and not re.search(r"[A-Za-z]{3,}", desc):
            failures.append("%s: description has no ASCII trigger words" % rel)
        # compatibility must be a scalar string (<=500) per the open spec
        kind = fm_kind(raw_frontmatter(text), "compatibility")
        if kind == "list":
            failures.append("%s: compatibility must be a scalar string, not a YAML list" % rel)
        elif kind == "scalar" and len(fm.get("compatibility", "")) > MAX_COMPAT:
            failures.append("%s: compatibility too long (%d > %d)"
                            % (rel, len(fm.get("compatibility", "")), MAX_COMPAT))
        # body must not point at another skill
        for m in CROSS_REF.finditer(body_after_frontmatter(text)):
            if m.group(0) != nm:
                failures.append("%s: cross-skill reference -> %s" % (rel, m.group(0)))
        size = len(text.encode("utf-8"))
        if size > MAX_BYTES:
            failures.append("%s: SKILL.md too large (%d bytes)" % (rel, size))
        versions[nm] = fm.get("version", "")
        print("[OK] %s (name=%s, %d bytes)" % (rel, nm, size))

    failures.extend(check_readme_versions(versions))

    for f in files:
        with open(f, "r", encoding="utf-8") as fh:
            text = fh.read()
        rel = os.path.relpath(f, SKILLS)
        for i, line in enumerate(text.splitlines(), 1):
            if ABS_PATH.search(line):
                failures.append("%s:%d absolute path: %s" % (rel, i, line.strip()[:80]))
            m = FIXED_COM.search(line)
            if m:
                failures.append("%s:%d hardcoded COM: %s" % (rel, i, line.strip()[:80]))
    print("== result: %s ==" % ("PASS" if not failures else "FAIL (%d)" % len(failures)))
    for f in failures:
        print("  - %s" % f)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
