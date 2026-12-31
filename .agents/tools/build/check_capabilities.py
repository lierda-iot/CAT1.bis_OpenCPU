#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check that the capability table tells the truth about the tree.

docs/product/capabilities.md answers the question a writer asks first: "what can
this board already do?" A table like that rots faster than anything else - a switch
gets renamed, a demo is merged away, a case id is split - and the reader has no way
to know. So every claim in it is checked against the tree, in both directions:

  * forwards  - what the table says exists, exists: the switch is in config with
                the stated default, the demo directory is there, the document it
                links resolves, the L0 case id it cites is registered;
  * backwards - every demo directory in the tree is named in the table, so a new
                capability cannot be added and left out of the reference.

Usage
    python .agents/tools/build/check_capabilities.py            # human report
    python .agents/tools/build/check_capabilities.py --json

Exit codes
    0 every claim holds and the table covers the tree
    1 a claim is false, or a demo is missing from the table
"""
import argparse
import json
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
PAGE = ROOT / "docs/product/capabilities.md"
PROJECT = ROOT / "examples/L_CT4IT02_1698W"
CONFIG = PROJECT / "config"
DEMO_SRC = PROJECT / "demo/src"
L0_DIR = PROJECT / "tests/autotest/l0"
APPS_DIR = ROOT / "docs/product/apps"
CARD_DIR = ROOT / "docs/product/capabilities"

SWITCH_RE = re.compile(r"(?:HWDEMO|APP)_[A-Z0-9_]+|LVGL_SCRSHOT_EN")
ARCHIVE_RE = re.compile(r"apps/([a-z0-9-]+)/README\.md")
GRADES = ("积木", "单页", "完整产品")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
CODE_RE = re.compile(r"`([^`]+)`")
LIMITS_BEGIN = "<!-- limits:begin -->"
LIMITS_END = "<!-- limits:end -->"


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def config_defaults():
    """Switch name -> default value, as written in the project config."""
    defaults = {}
    for line in read(CONFIG).splitlines():
        match = re.match(
            r"^((?:HWDEMO|APP)_[A-Z0-9_]+|LVGL_SCRSHOT_EN)\s*\?=\s*(\S+)", line)
        if match:
            defaults[match.group(1)] = match.group(2)
    return defaults


def l0_case_ids():
    ids = set()
    for path in sorted(L0_DIR.glob("*.py")):
        ids.update(re.findall(r'Case\("(l0_[a-z0-9_]+)"', read(path)))
    return ids


def demo_dirs():
    if not DEMO_SRC.is_dir():
        return []
    return sorted(p.name for p in DEMO_SRC.iterdir() if p.is_dir())


def table_rows(text):
    """Rows of any markdown table that names a compile switch.

    Cells are split on unescaped pipes only: switches such as
    `HWDEMO_BOOT_SPLASH_MODE=gif\|static` spell their choices with an escaped
    pipe inside a cell, and splitting on it silently turned one row into eight.
    """
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        if not re.search(r"(?:HWDEMO|APP)_[A-Z0-9_]+|LVGL_SCRSHOT_EN|BUILD_MODE=app", line):
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        rows.append(cells)
    return rows


def limit_rows(text):
    """Rows of the "cannot do / degrade" table between the limits markers.

    This table is the answer to "can the board do X?" before a task writes code,
    so it must not be mistaken for the capability table: its rows have three
    columns and no compile switch.  Kept in the same page because the page is
    what writers open first; the markers keep the two parsers apart.
    """
    if LIMITS_BEGIN not in text or LIMITS_END not in text:
        return None
    block = text.split(LIMITS_BEGIN, 1)[1].split(LIMITS_END, 1)[0]
    rows = []
    for line in block.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if all(set(cell) <= set("-: ") for cell in cells):
            continue
        if cells and cells[0] in ("想要", "做不到"):
            continue
        rows.append(cells)
    return rows


def check_limits(text):
    """Validate the limits table: 3 columns and a link that resolves."""
    rows = limit_rows(text)
    if rows is None:
        return ["limits table markers missing: %s ... %s" % (LIMITS_BEGIN, LIMITS_END)], 0
    issues = []
    for row in rows:
        if len(row) != 3:
            issues.append("malformed limits row (expected 3 columns): %s"
                          % " | ".join(row)[:90])
            continue
        what, _current, source = row
        links = LINK_RE.findall(source)
        if not links:
            issues.append("limits row %r has no evidence link" % what[:40])
            continue
        for link in links:
            if link.startswith(("http://", "https://")):
                continue
            target = (PAGE.parent / link.split("#")[0]).resolve()
            if not target.is_file():
                issues.append("limits row %r links to a missing file: %s"
                              % (what[:40], link))
    return issues, len(rows)


def public_link_issues(text):
    """Links from the public capability page must stay in the public tree."""
    issues = []
    for target in LINK_RE.findall(text):
        if target.startswith(("http://", "https://", "#")):
            continue
        path = target.split("#")[0].replace("\\", "/")
        if "internal" in path.split("/"):
            issues.append("public capability page links to an internal path: %s" % target)
    return issues


def card_coverage_issues(text):
    """Every ability card on disk has to be reachable from the capability page."""
    cards = sorted(CARD_DIR.glob("*.md")) if CARD_DIR.is_dir() else []
    issues = []
    for card in cards:
        pattern = r"\]\((?:\./)?capabilities/" + re.escape(card.name) + r"(?:#[^)]*)?\)"
        if not re.search(pattern, text):
            issues.append("capability card %s is not linked from %s" % (card.name, PAGE.name))
    return issues, len(cards)


def archive_pages():
    """slug -> {acceptance, shot} for every delivered app page."""
    pages = {}
    if not APPS_DIR.is_dir():
        return pages
    for entry in sorted(APPS_DIR.iterdir()):
        if not entry.is_dir() or entry.name.startswith("_"):
            continue
        readme = entry / "README.md"
        if not readme.is_file():
            continue
        text = read(readme)
        if "<!-- meta" not in text:
            continue
        block = text.split("<!-- meta", 1)[1].split("-->", 1)[0]
        meta = {}
        for line in block.splitlines():
            if ":" in line:
                key, value = line.split(":", 1)
                meta[key.strip()] = value.strip()
        pages[entry.name] = {"acceptance": meta.get("acceptance", "-"),
                             "shot": meta.get("shot", "-")}
    return pages


def check():
    text = read(PAGE)
    if not text:
        return ["capability page missing: docs/product/capabilities.md"], {"rows": 0}

    defaults = config_defaults()
    case_ids = l0_case_ids()
    archives = archive_pages()
    issues, stats = [], {"rows": 0, "switches": 0, "cases": 0, "docs": 0, "demos": 0,
                         "grades": {grade: 0 for grade in GRADES}, "archives": len(archives),
                         "limits": 0}
    limited, limit_count = check_limits(text)
    issues.extend(limited)
    stats["limits"] = limit_count
    issues.extend(public_link_issues(text))
    card_issues, card_count = card_coverage_issues(text)
    issues.extend(card_issues)
    stats["cards"] = card_count

    for cells in table_rows(text):
        if len(cells) < 7:
            issues.append("malformed row (expected 7 columns): %s" % " | ".join(cells)[:90])
            continue
        stats["rows"] += 1
        capability, switch_cell, default_cell, where_cell, _conflict, evidence_cell, grade = cells[:7]

        # 0. the grade is one of three words, and it is backed by an archive page
        if grade not in GRADES:
            issues.append("%s: grade %r is not one of %s" % (capability[:40], grade, "/".join(GRADES)))
        else:
            stats["grades"][grade] += 1
        linked = ARCHIVE_RE.findall(where_cell)
        if grade == "完整产品":
            if not linked:
                issues.append("%s: claims 完整产品 but links no archive page" % capability[:40])
            for slug in linked:
                page = archives.get(slug)
                if page is None:
                    issues.append("%s: 完整产品 points at apps/%s, which has no archive page"
                                  % (capability[:40], slug))
                elif page["acceptance"] in ("", "-") or page["shot"] in ("", "-"):
                    issues.append("%s: 完整产品 points at apps/%s, which has no %s"
                                  % (capability[:40], slug,
                                     "acceptance" if page["acceptance"] in ("", "-") else "screenshot"))
        elif grade == "积木" and linked:
            issues.append("%s: graded 积木 but links a delivery archive (%s)"
                          % (capability[:40], linked[0]))

        # 1. the switches it names exist, and the stated default is the real one
        named = SWITCH_RE.findall(switch_cell)
        if not named:
            # The product shell is the one capability that is not a compile
            # switch: it is the app-mode build itself.
            if "BUILD_MODE=app" in switch_cell:
                continue
            issues.append("row names no switch: %s" % capability[:60])
            continue
        for name in named:
            stats["switches"] += 1
            if name not in defaults:
                issues.append("%s: switch %s is not in the project config" % (capability[:40], name))
        primary = named[0]
        stated = re.match(r"^(\*\*)?([a-z0-9]+)", default_cell)
        if primary in defaults and stated:
            want, got = stated.group(2), defaults[primary]
            if want in ("y", "n") and want != got:
                issues.append("%s: says %s defaults to %s, config says %s"
                              % (capability[:40], primary, want, got))
        # `NAME=a|b` spells the allowed values; the default must be one of them
        for name, allowed in re.findall(r"(HWDEMO_[A-Z0-9_]+)=([a-z]+)\|([a-z]+)", switch_cell):
            if defaults.get(name) not in allowed:
                issues.append("%s: %s default %s is outside the stated choices"
                              % (capability[:40], name, defaults.get(name)))

        # 2. the landing point exists
        for token in CODE_RE.findall(where_cell):
            if token.startswith("demo_") and (DEMO_SRC / token).is_dir():
                stats["demos"] += 1
            elif token.startswith("demo_") and "/" in token:
                rel = token.split("/")[0]
                if not (DEMO_SRC / rel).is_dir():
                    issues.append("%s: names %s, which is not a demo directory" % (capability[:40], token))
        for target in LINK_RE.findall(where_cell):
            if target.startswith(("http://", "https://")):
                continue
            path = (PAGE.parent / target.split("#")[0]).resolve()
            if not path.exists():
                issues.append("%s: link target does not exist: %s" % (capability[:40], target))
            else:
                stats["docs"] += 1

        # 3. the evidence it cites is registered
        for token in CODE_RE.findall(evidence_cell):
            if not token.startswith("l0_"):
                continue
            stats["cases"] += 1
            if token not in case_ids:
                issues.append("%s: cites %s, which no L0 module registers"
                              % (capability[:40], token))

    for name in demo_dirs():
        if name not in text:
            issues.append("demo %s exists in the tree but the page never mentions it" % name)

    # every delivered app has to be reachable from the capability page
    for slug in sorted(archives):
        if "apps/%s/README.md" % slug not in text:
            issues.append("archive docs/product/apps/%s exists but no capability row links it" % slug)
    return issues, stats


def main(argv=None):
    parser = argparse.ArgumentParser(description="verify the capability reference against the tree")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    issues, stats = check()
    if args.json:
        print(json.dumps({"issues": issues, "stats": stats}, ensure_ascii=False, indent=2))
        return 1 if issues else 0

    print("capability reference: %(rows)d rows, %(limits)d limits, %(cards)d cards, "
          "%(switches)d switches, %(cases)d case ids, %(docs)d documents, "
          "%(demos)d demo dirs, %(archives)d app archives" % stats)
    print("grades: " + ", ".join("%s %d" % (grade, stats["grades"][grade]) for grade in GRADES))
    if issues:
        for issue in issues:
            print("FAIL %s" % issue)
        print("== %d issue(s) ==" % len(issues))
        return 1
    print("OK: every switch, default, directory, document and case id in the table is real, "
          "and every demo in the tree is in the table")
    return 0


if __name__ == "__main__":
    sys.exit(main())
