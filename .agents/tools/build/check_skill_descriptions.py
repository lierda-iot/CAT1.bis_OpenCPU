#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""技能描述门：每个技能都要能被"选中"，而不只是存在。

与已有两道门的分工
    `skill links`  查链接能不能打开；
    `skill toolkit` 查工具与目录结构；
    本门查第三件事：`SKILL.md` 的 frontmatter 是否有 `name` / `description`，
    描述是否包含触发语（"当用户……使用" / "Use ... "），以及是否登记在
    `.agents/skills/README.md`。结构正确但描述为空，等于永远选不中。

用法：
    python .agents/tools/build/check_skill_descriptions.py
    python .agents/tools/build/check_skill_descriptions.py --json

退出码：0 通过；1 有问题；2 用法/IO 错误。
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILLS_DIR = ROOT / ".agents" / "skills"
INDEX = SKILLS_DIR / "README.md"
MIN_DESCRIPTION = 40

# H5: each SKILL.md should open with a "最短读集（≤4 条，按顺序）" block so an
# agent reads a bounded set of pages instead of the whole skill tree. Advisory
# (WARN) until every skill is equipped, per the plan's "WARN first" contract.
READSET_HEADING = "最短读集"
READSET_MAX = 4
HEADING_RE = re.compile(r"^(#{1,6})\s")
READSET_HEADING_RE = re.compile(r"^#{1,6}\s*.*" + READSET_HEADING)
ITEM_RE = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+\S")
FORBID_RE = re.compile(r"禁止先读")


def readset_stats(text):
    """(has_section, item_count, has_forbid) for the '最短读集' section.

    Item count stops at the next heading, so the section's list is what is
    measured, not the rest of the file.
    """
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if READSET_HEADING_RE.match(ln):
            start = i
            break
    if start is None:
        return (False, 0, False)
    count = 0
    has_forbid = False
    for ln in lines[start + 1:]:
        if HEADING_RE.match(ln):
            break
        if ITEM_RE.match(ln):
            count += 1
        if FORBID_RE.search(ln):
            has_forbid = True
    return (True, count, has_forbid)



def frontmatter(text):
    """Parse the leading `---` block into {key: value} for single-line keys."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"')
    return fields


def check():
    """[(skill, level, detail)] for every problem found."""
    problems = []
    if not SKILLS_DIR.is_dir():
        return [("-", "FAIL", ".agents/skills 目录不存在")]
    index_text = INDEX.read_text(encoding="utf-8") if INDEX.is_file() else ""
    if not index_text:
        problems.append(("-", "FAIL", ".agents/skills/README.md 不存在或为空"))

    for entry in sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir()):
        skill = entry.name
        doc = entry / "SKILL.md"
        if not doc.is_file():
            problems.append((skill, "FAIL", "缺少 SKILL.md"))
            continue
        text = doc.read_text(encoding="utf-8")
        fields = frontmatter(text)
        name = fields.get("name", "")
        description = fields.get("description", "")
        english = fields.get("description_en", "")
        if not name:
            problems.append((skill, "FAIL", "frontmatter 缺少 name"))
        elif name != skill:
            problems.append((skill, "FAIL", "name=%s 与目录名不一致" % name))
        if not description:
            problems.append((skill, "FAIL", "frontmatter 缺少 description"))
        elif len(description) < MIN_DESCRIPTION:
            problems.append((skill, "FAIL",
                             "description 太短（%d 字），不足以被选中" % len(description)))
        elif not ("使用" in description or re.search(r"\bUse\b", english)):
            problems.append((skill, "WARN",
                             "description 没有触发语（当用户……使用 / Use ...）"))
        if not english:
            problems.append((skill, "WARN", "缺少 description_en"))
        if index_text and skill not in index_text:
            problems.append((skill, "FAIL", "未登记在 .agents/skills/README.md"))
        has_rs, n_rs, has_forbid = readset_stats(text)
        if not has_rs:
            problems.append((skill, "WARN",
                             "缺少「最短读集（≤4 条，按顺序）」段"))
        elif n_rs == 0:
            problems.append((skill, "WARN", "最短读集没有条目"))
        elif n_rs > READSET_MAX:
            problems.append((skill, "WARN",
                             "最短读集有 %d 条（上限 %d）" % (n_rs, READSET_MAX)))
        elif not has_forbid:
            problems.append((skill, "WARN",
                             "最短读集缺「禁止先读」提示"))
    return problems


def selftest():
    """Negative case for the readset parser: bad input must be flagged."""
    five = "## 最短读集（≤4 条，按顺序）\n\n1. a\n2. b\n3. c\n4. d\n5. e\n"
    four = "## 最短读集（≤4 条，按顺序）\n\n1. a\n2. b\n3. c\n4. d\n\n> 禁止先读：x\n"
    none = "# title\n\n## 其他\n\n1. a\n"
    checks = [
        ("four_ok", readset_stats(four), (True, 4, True)),
        ("five_over", readset_stats(five), (True, 5, False)),
        ("none", readset_stats(none), (False, 0, False)),
    ]
    bad = [name for name, got, want in checks if got != want]
    for name, got, want in checks:
        print("%-10s got=%s want=%s %s" % (name, got, want,
                                           "OK" if got == want else "FAIL"))
    print("--")
    print("selftest: %s" % ("PASS" if not bad else "FAIL " + ",".join(bad)))
    return 0 if not bad else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="技能描述与索引检查")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--selftest", action="store_true",
                        help="run the readset parser against synthetic fixtures")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    try:
        problems = check()
    except OSError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    fails = [p for p in problems if p[1] == "FAIL"]
    warns = [p for p in problems if p[1] == "WARN"]

    if args.json:
        print(json.dumps({"fail": fails, "warn": warns},
                         ensure_ascii=False, indent=2))
    else:
        for skill, level, detail in problems:
            print("[%s] %s %s" % (level, skill, detail))
        print("--")
        print("FAIL %d｜WARN %d" % (len(fails), len(warns)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
