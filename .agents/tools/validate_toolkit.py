#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate the LSDK agent toolkit under `.agents/` (skills + shared rules).

Layout (single source of truth for every AI client)::

    .agents/
      README.md            skill table (carries every skill's version)
      AGENT_CONTRACT.md    conventions every skill obeys
      SKILL_TEMPLATE.md    authoring standard
      tools/               this validator + the link checker
      skills/lsdk-*/SKILL.md  (+ optional references/, scripts/)

Checks, in order:
  1. YAML front-matter: required fields (incl. `license`), skill naming,
     name == directory name, description length + ASCII trigger words, both
     a Chinese and an English non-scope clause, compatibility as a scalar string
  2. SKILL.md body: no cross-skill references (dangling pointer when a client
     loads a single skill), size limit
  3. README.md skill table: version column matches each SKILL.md version
  4. every .md/.py under `.agents/`: no absolute paths, no hardcoded COM numbers
  5. every skill carries an `agents/openai.yaml` projection with its three keys
     and `default_prompt: "$<skill-name>"`

Rules 1-3 target the intersection of the Agent Skills open spec that Codex /
Claude Code / Cursor / Copilot / Gemini CLI / Cline / Roo all rely on.

Usage
    python .agents/tools/validate_toolkit.py
Exit codes
    0 PASS   1 at least one problem
"""
import os
import re
import sys

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # .agents/
SKILLS = os.path.join(HOME, "skills")

# drive-letter absolute path: a single letter followed by ':' then \ or /,
# not part of a URL scheme (https://...) and not preceded by a letter.
ABS_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?![\\/])")
# hardcoded COM number; COMx placeholder is allowed
FIXED_COM = re.compile(r"\bCOM(?!x\b)\d+\b", re.IGNORECASE)
REQUIRED = ["name", "description", "description_en", "version", "license",
            "compatibility"]
# Agent Skills open spec limits
MAX_DESC = 1024
MAX_COMPAT = 500
MAX_BYTES = 12000
# every skill must state what it does NOT cover, in both languages: with no
# non-scope clause a client happily routes unrelated requests into it (对标 A5)
NOSCOPE_ZH = "不包含"
NOSCOPE_EN = "Does not cover"
# per-skill client projection (P0-10); some clients discover skills here instead
# of via SKILL.md, and skip a skill silently when this file is missing/broken
PROJECTION = "agents/openai.yaml"
PROJECTION_KEYS = ["display_name", "short_description", "default_prompt"]
PROJECTION_LINE = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*):[ \t]*(.*)$')
# any mention of another skill inside a SKILL.md body is a dangling pointer for
# clients that only load that one skill
CROSS_REF = re.compile(r"lsdk-[a-z-]+")
# README skill table: link cell immediately followed by the version cell
README_VERSION = re.compile(r"\((?:skills/)?(lsdk-[a-z-]+)/SKILL\.md\)\s*\|\s*([^\s|]+)\s*\|")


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
        # [ \t] instead of \s: a literal "\s" right after "key:" would look like
        # a Windows drive path to the absolute-path check below
        m = re.match(r"^%s:[ \t]*(.*)$" % re.escape(key), line)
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
    path = os.path.join(HOME, "README.md")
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


def check_agents_projections(skill_names):
    """Every skill needs an `agents/openai.yaml` projection.

    Some clients read that directory instead of (or in addition to) SKILL.md,
    and silently ignore a skill whose projection is absent or broken. The values
    mirror the SKILL.md front-matter, so they can never drift on their own
    (对标 A6, P0-10).
    """
    problems = []
    for name in sorted(skill_names):
        rel = "skills/%s/%s" % (name, PROJECTION)
        path = os.path.join(HOME, "skills", name, "agents", "openai.yaml")
        if not os.path.isfile(path):
            problems.append("%s: missing projection; generate it from SKILL.md" % rel)
            continue
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
        seen = {}
        for i, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            m = PROJECTION_LINE.match(line)
            if not m:
                problems.append("%s:%d not a `key: value` line: %r" % (rel, i, line))
                continue
            key, value = m.group(1), m.group(2)
            seen[key] = value
            if not value.startswith('"'):
                problems.append("%s:%d %r value must be a double-quoted scalar"
                                % (rel, i, key))
        for key in PROJECTION_KEYS:
            if key not in seen:
                problems.append("%s: missing key %r" % (rel, key))
        expected = '"$%s"' % name
        if "default_prompt" in seen and seen["default_prompt"] != expected:
            problems.append("%s: default_prompt %s != %s"
                            % (rel, seen["default_prompt"], expected))
        print("[OK] %s" % rel)
    return problems


def collect_files():
    """Every .md/.py under the agent home: skills, shared rules and tools."""
    out = []
    for dirpath, dirs, names in os.walk(HOME):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
        for n in names:
            if n.startswith("."):
                continue
            if n.endswith(".md") or n.endswith(".py"):
                out.append(os.path.join(dirpath, n))
    return sorted(out)


def main():
    failures = []
    files = collect_files()
    skills_abs = os.path.abspath(SKILLS) + os.sep
    skill_mds = [f for f in files
                 if f.endswith("SKILL.md") and os.path.abspath(f).startswith(skills_abs)]
    print("== scanned files: %d (SKILL.md: %d) ==" % (len(files), len(skill_mds)))

    seen = set()
    versions = {}
    for f in skill_mds:
        with open(f, "r", encoding="utf-8") as fh:
            text = fh.read()
        rel = os.path.relpath(f, HOME).replace("\\", "/")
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
        desc = fm.get("description", "")
        if len(desc) > MAX_DESC:
            failures.append("%s: description too long (%d > %d)"
                            % (rel, len(desc), MAX_DESC))
        if desc and not re.search(r"[A-Za-z]{3,}", desc):
            failures.append("%s: description has no ASCII trigger words" % rel)
        desc_en = fm.get("description_en", "")
        if desc and NOSCOPE_ZH not in desc:
            failures.append("%s: description lacks a Chinese non-scope clause (%r)"
                            % (rel, NOSCOPE_ZH))
        if desc_en and NOSCOPE_EN not in desc_en:
            failures.append("%s: description_en lacks an English non-scope clause (%r)"
                            % (rel, NOSCOPE_EN))
        kind = fm_kind(raw_frontmatter(text), "compatibility")
        if kind == "list":
            failures.append("%s: compatibility must be a scalar string, not a YAML list"
                            % rel)
        elif kind == "scalar" and len(fm.get("compatibility", "")) > MAX_COMPAT:
            failures.append("%s: compatibility too long (%d > %d)"
                            % (rel, len(fm.get("compatibility", "")), MAX_COMPAT))
        for m in CROSS_REF.finditer(body_after_frontmatter(text)):
            if m.group(0) != nm:
                failures.append("%s: cross-skill reference -> %s" % (rel, m.group(0)))
        size = len(text.encode("utf-8"))
        if size > MAX_BYTES:
            failures.append("%s: SKILL.md too large (%d bytes)" % (rel, size))
        versions[nm] = fm.get("version", "")
        print("[OK] %s (name=%s, %d bytes)" % (rel, nm, size))

    failures.extend(check_readme_versions(versions))
    failures.extend(check_agents_projections(versions))

    for f in files:
        with open(f, "r", encoding="utf-8") as fh:
            text = fh.read()
        rel = os.path.relpath(f, HOME).replace("\\", "/")
        for i, line in enumerate(text.splitlines(), 1):
            if ABS_PATH.search(line):
                failures.append("%s:%d absolute path: %s" % (rel, i, line.strip()[:80]))
            if FIXED_COM.search(line):
                failures.append("%s:%d hardcoded COM: %s" % (rel, i, line.strip()[:80]))

    print("== result: %s ==" % ("PASS" if not failures else "FAIL (%d)" % len(failures)))
    for f in failures:
        print("  - %s" % f)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
