#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Documentation gate for `docs/` (implements docs/doc-conventions.md R1-R12).

Why this exists
---------------
The repository had two fake-green failures (2026-11-24, measured):
  1. `docs/README.md` linked a file that does not exist and named a directory
     that does not exist, while the only link checker (`check_links.py`) walks
     `.agents/` only - so the index could rot with every gate green.
  2. Plans accumulated in `docs/internal/plans/` with no expiry and no rule
     turning their conclusions into searchable facts.

Ten checks, mapped to the conventions:
  D1  index registration      every docs/**/*.md (except internal/) is listed
  D2  reverse index           every path listed in docs/README.md exists
  D3  links                   relative links resolve (docs FAIL, rest WARN)
  D4  red lines               no absolute path, no fixed COM number
  D5  header fields           per-directory required blockquote fields
  D6  size                    single doc <= 64 KB, portal <= 16 KB
  D7  empty scaffolding       a heading tower with no prose
  D8  plan expiry             plans older than 90 days and still active
  D9  root markdown           root only ships the whitelisted entry files
  D10 unverified markers      report-only counter for "未验证"

Severity discipline: only rules that are currently clean are FAIL. Rules with
baseline debt (legacy links under examples/, plans without header fields) are
WARN so the gate cannot be trained into being ignored; `--strict` promotes
them to FAIL once the debt is burned down.

Usage
    python .agents/tools/check_docs.py            # gate mode, exit 1 on FAIL
    python .agents/tools/check_docs.py --strict   # WARN counts as FAIL
    python .agents/tools/check_docs.py --json     # machine output
"""
import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PORTAL = DOCS / "README.md"
CONVENTIONS = DOCS / "doc-conventions.md"
PLAN_DIR = DOCS / "internal" / "plans"
INTERNAL = DOCS / "internal"

SIZE_DOC = 64 * 1024
SIZE_PORTAL = 16 * 1024
PLAN_TTL_DAYS = 90

ROOT_MD_WHITELIST = {
    "AGENTS.md", "CLAUDE.md", "GEMINI.md", "README.md", "README_ZH.md",
}

# Link checking scopes. `docs/` is enforced; everything else is reported so the
# existing (vendor / demo-owned) debt cannot block unrelated work.
LINK_FAIL_DIRS = ("docs",)
LINK_WARN_DIRS = ("examples", "tools", "rules", "config")
LINK_SKIP_DIRS = (".git", "out", "gccout", "dist", "node_modules",
                  "toolchain", "components", ".agents", "docs/internal")

MD_LINK = re.compile(r"\]\(\s*<?([^)>\s]+)>?\s*\)")
FENCE = re.compile(r"^```.*?^```", re.S | re.M)
HEADING = re.compile(r"^#{1,6}\s+(.*)$", re.M)
ABS_PATH = re.compile(r"[A-Za-z]:\\")
FIXED_COM = re.compile(r"\bCOM([0-9]{1,3})\b")
SMALL_COM = re.compile(r"\bCOM[1-9]\b")


def read(path):
    return path.read_text(encoding="utf-8", errors="replace")


def rel(path):
    return path.relative_to(ROOT).as_posix()


def strip_fences(text):
    return FENCE.sub("", text)


def docs_pages():
    """docs/**/*.md except docs/internal/** (process docs are not indexed).

    The portal itself is excluded: it is the index, not an entry in it.
    """
    out = []
    for p in sorted(DOCS.rglob("*.md")):
        if INTERNAL in p.parents or p == INTERNAL or p == PORTAL:
            continue
        out.append(p)
    return out


def all_repo_md():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames
                       if d not in {".git", "out", "gccout", "dist",
                                    "node_modules", "__pycache__"}]
        for n in sorted(filenames):
            if n.endswith(".md"):
                yield Path(dirpath) / n


def resolve_link(base_dir, target):
    """Resolve a markdown target to an absolute path; None when not a path.

    Line anchors (`#L120`) are fragments, not path segments - strip them.
    """
    if target.startswith(("http://", "https://", "mailto:", "#")):
        return None
    target = target.split("#", 1)[0]
    if not target or "<" in target or ">" in target or "*" in target:
        return None
    target = target.replace("/", os.sep)
    return (base_dir / target).resolve()


def portal_targets():
    """Paths registered in the portal, resolved to repo-relative strings."""
    if not PORTAL.exists():
        return set()
    found = set()
    text = read(PORTAL)
    for m in MD_LINK.finditer(text):
        resolved = resolve_link(DOCS, m.group(1))
        if resolved is not None:
            found.add(resolved)
    for m in re.finditer(r"`(docs/[^`]+\.md)`", text):
        found.add((ROOT / m.group(1)).resolve())
    return found


def d1_missing_index(pages):
    registered = portal_targets()
    missing = [rel(p) for p in pages if p.resolve() not in registered]
    return missing


def d2_phantom():
    registered = portal_targets()
    dead = []
    for p in sorted(registered):
        if not p.exists():
            dead.append(p.relative_to(ROOT).as_posix() if ROOT in p.parents
                        else str(p))
    return dead


def d3_links():
    fail, warn = [], []
    for path in all_repo_md():
        r = rel(path)
        if any(r.startswith(s + "/") or r == s for s in LINK_SKIP_DIRS):
            continue
        text = strip_fences(read(path))
        for m in MD_LINK.finditer(text):
            resolved = resolve_link(path.parent, m.group(1))
            if resolved is None:
                continue
            if resolved.exists():
                continue
            item = "%s -> %s" % (r, m.group(1))
            top = r.split("/", 1)[0]
            if top in LINK_FAIL_DIRS:
                fail.append(item)
            elif top in LINK_WARN_DIRS or "/" not in r:
                warn.append(item)
    return fail, warn


def d4_redlines(pages):
    bad = []
    for p in pages:
        text = strip_fences(read(p))
        for i, line in enumerate(text.splitlines(), 1):
            if ABS_PATH.search(line):
                bad.append("%s:%d absolute path" % (rel(p), i))
            for m in FIXED_COM.finditer(line):
                if m.group(0) not in ("COMx",):
                    bad.append("%s:%d fixed COM number %s"
                               % (rel(p), i, m.group(0)))
                    break
    return bad


HEADER_RULES = {
    "docs/reference": (("来源", "source"), ("日期", "date")),
    "docs/hardware": (("适用", "applies-to"), ("最后核对", "verified-on")),
    "docs/development": (("适用", "applies-to"),),
    "docs/analysis": (("状态", "status"), ("日期", "date")),
    "docs/guides": (("给谁看", "audience"), ("下一步", "next-step")),
    "docs/internal/plans": (("状态", "status"), ("范围", "scope"),
                            ("起草", "drafted")),
}


def d5_headers():
    fail, warn = [], []
    if not DOCS.exists():
        return fail, warn
    for path in sorted(DOCS.rglob("*.md")):
        r = rel(path)
        rule = None
        for prefix, fields in HEADER_RULES.items():
            if r.startswith(prefix + "/"):
                rule = (prefix, fields)
                break
        if rule is None:
            continue
        head = "\n".join(read(path).splitlines()[:30])
        missing = [label for marker, label in rule[1]
                   if ("> %s：" % marker) not in head
                   and ("> %s:" % marker) not in head]
        if not missing:
            continue
        item = "%s missing header: %s" % (r, ", ".join(missing))
        (warn if rule[0] == "docs/internal/plans" else fail).append(item)
    return fail, warn


def d6_size(pages):
    bad = []
    for p in pages:
        size = p.stat().st_size
        limit = SIZE_PORTAL if p == PORTAL else SIZE_DOC
        if size > limit:
            bad.append("%s %d B > %d B" % (rel(p), size, limit))
    return bad


def d7_scaffolding(pages):
    bad = []
    for p in pages:
        text = read(p)
        body = HEADING.sub("", strip_fences(text))
        body = "\n".join(ln for ln in body.splitlines()
                         if ln.strip() and not ln.lstrip().startswith(">"))
        if p.stat().st_size < 400 or len(body.strip()) < 120:
            bad.append("%s (%d B prose)" % (rel(p), len(body.strip())))
    return bad


def d8_expired_plans(today=None):
    today = today or _dt.date.today()
    out = []
    if not PLAN_DIR.exists():
        return out
    for p in sorted(PLAN_DIR.glob("*.md")):
        text = read(p)
        head = "\n".join(text.splitlines()[:25])
        if "已作废" in head or "已完成" in head:
            continue
        m = re.search(r">\s*起草[:：]\s*(\d{4})-(\d{2})-(\d{2})", head)
        if not m:
            out.append("%s: no draft date, TTL unknown" % rel(p))
            continue
        started = _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        age = (today - started).days
        if age > PLAN_TTL_DAYS:
            out.append("%s: %d days old (>%d), not distilled yet"
                       % (rel(p), age, PLAN_TTL_DAYS))
    return out


def d9_root_md():
    bad = []
    for p in sorted(ROOT.glob("*.md")):
        if p.name not in ROOT_MD_WHITELIST:
            bad.append(p.name)
    return bad


def d10_unverified(pages):
    hits = {}
    for p in pages:
        n = read(p).count("未验证")
        if n:
            hits[rel(p)] = n
    return hits


class Result:
    def __init__(self, rid, title, level, items, extra=""):
        self.rid, self.title, self.level = rid, title, level
        self.items, self.extra = items, extra

    @property
    def ok(self):
        return not self.items


def d11_internal_tracked():
    """docs/internal may exist locally but must never be tracked (not shipped)."""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "docs/internal"],
                           capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return []
    if r.returncode != 0:
        return []
    return [line for line in r.stdout.splitlines() if line.strip()]


def check(strict=False):
    pages = docs_pages()
    results = []

    items = d1_missing_index(pages)
    results.append(Result("D1", "index registration", "FAIL", items,
                          "%d pages" % len(pages)))

    items = d2_phantom()
    results.append(Result("D2", "reverse index", "FAIL", items,
                          "%d entries" % len(portal_targets())))

    fail, warn = d3_links()
    results.append(Result("D3a", "links in docs/", "FAIL", fail))
    results.append(Result("D3b", "links elsewhere", "WARN", warn))

    items = d4_redlines(pages)
    results.append(Result("D4", "red lines", "FAIL", items))

    fail, warn = d5_headers()
    results.append(Result("D5a", "headers", "FAIL", fail))
    results.append(Result("D5b", "plan headers", "WARN", warn))

    items = d6_size(pages)
    results.append(Result("D6", "size budget", "FAIL", items))

    items = d7_scaffolding(pages)
    results.append(Result("D7", "empty scaffolding", "WARN", items))

    items = d8_expired_plans()
    results.append(Result("D8", "plan expiry", "WARN", items))

    items = d9_root_md()
    results.append(Result("D9", "root markdown", "FAIL", items))

    hits = d10_unverified(pages)
    results.append(Result("D10", "unverified markers", "INFO",
                          ["%s: %d" % kv for kv in sorted(hits.items())]))

    items = d11_internal_tracked()
    results.append(Result("D11", "internal is untracked", "FAIL", items,
                          "not shipped in git-based releases"))

    if strict:
        for r in results:
            if r.level == "WARN":
                r.level = "FAIL"
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description="docs/ convention gate")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--strict", action="store_true",
                    help="promote WARN rules to FAIL")
    ap.add_argument("--verbose", "-v", action="store_true",
                    help="print every offending item")
    args = ap.parse_args(argv)

    results = check(strict=args.strict)
    failed = [r for r in results if r.level == "FAIL" and not r.ok]
    warned = [r for r in results if r.level == "WARN" and not r.ok]
    ok = not failed

    if args.json:
        payload = {
            "ok": ok,
            "strict": args.strict,
            "rules": [{"id": r.rid, "title": r.title, "level": r.level,
                       "ok": r.ok, "extra": r.extra, "items": r.items}
                      for r in results],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    print("== check_docs: docs/ conventions (R1-R12) ==")
    for r in results:
        if r.level == "INFO":
            print("[INFO] %-4s %-22s %s"
                  % (r.rid, r.title, ", ".join(r.items) or "0"))
            continue
        status = "PASS" if r.ok else r.level
        detail = r.extra if r.ok else "%d issue(s)" % len(r.items)
        print("[%s] %-4s %-22s %s" % (status, r.rid, r.title, detail))
        if not r.ok and (r.level == "FAIL" or args.verbose):
            for item in r.items[:20]:
                print("        - %s" % item)
            if len(r.items) > 20:
                print("        ... %d more" % (len(r.items) - 20))

    tail = ""
    if warned:
        tail = " (%d warning(s))" % len(warned)
    print("== result: %s%s ==" % ("PASS" if ok else "FAIL", tail))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
