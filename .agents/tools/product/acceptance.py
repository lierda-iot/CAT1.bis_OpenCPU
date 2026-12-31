#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate and check the four-question user acceptance sheet.

What it is for
    The product rail ends with a human decision, so the artifact is a sheet a
    non-programmer fills in: did you see it, did the keys react, did it survive
    a power cycle, does it still hold on a second board. Each question has a
    checkbox and an evidence slot. This script writes the sheet and checks that
    the answers are consistent - a ticked "I saw it" with no picture, or an
    evidence path that does not exist, is exactly the false green the whole
    plan is trying to remove.

Checkbox states (the only three values allowed)
    [ ]  not done yet          -> the sheet is incomplete, not a failure
    [x]  I checked it          -> requires evidence (a path that exists, or a
                                  one-line observation for the key/sound cases)
    [—]  not applicable / not verified -> requires a reason

Usage
    python .agents/tools/product/acceptance.py --new --title "开机显示公司 logo"
    python .agents/tools/product/acceptance.py out/acceptance/20261124-101500.md
    python .agents/tools/product/acceptance.py out/acceptance/20261124-101500.md --json
    python .agents/tools/product/acceptance.py out/acceptance/20261124-101500.md --summary

Exit codes
    0  the sheet is complete and consistent (verdict PASS)
    1  a question is still unanswered, or an answer is inconsistent
    2  usage / I/O problem
"""
import argparse
import datetime
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import railspec as spec

KEYS = {"A1": "1 ", "A2": "2 ", "A3": "3 ", "A4": "4 ", "CONC": "结论"}
NAMES = {"A1": "看得见", "A2": "按得动", "A3": "断电还记得", "A4": "换板成立"}

CHECKBOX_RE = re.compile(r"^\s*[-*]\s*\[([ xX—–-])\]\s*(.*)$")
EVIDENCE_RE = re.compile(r"^\s*[-*]?\s*(证据|理由|说明)\s*[:：]\s*(.*)$")
UI_SOURCE_RE = re.compile(r"^\s*[-*]\s*UI 来源\s*[:：]\s*(.*)$", re.MULTILINE)
UI_REUSE_RE = re.compile(r"(?:demo|应用)\s*[:：]\s*([^\s，,；;]+)")
UI_OFFICIAL = ("新做", "复用", "部分复用")

TEMPLATE = """# 用户验收单：{title}

> 这张单子只问四件事，由你（用户）判断，AI 只负责把画面和证据准备好。
> 勾选只有三种：`[ ]` 还没做、`[x]` 我确认了、`[—]` 不适用/没验。
> 勾了 `[x]` 就要在「证据：」后面写清看什么；写路径的话文件要真的在。
> 校验：python .agents/tools/product/acceptance.py <本文件>

- 任务：{title}
- 这次装到板子上的是：{build}
- UI 来源：未申报
- 生成时间：{stamp}

## 1 看得见

- [ ] 屏幕上出现了我描述的画面
- 证据：

## 2 按得动

{actions}
- 证据：

## 3 断电还记得

- [ ] 拔电 5 秒再上电，要保留的东西还在
- 证据：

## 4 换板成立

- [ ] 换一块同型板仍然成立
- 证据：

## 结论

- [ ] 我认为这次做对了
- 说明：
"""

DEFAULT_ACTIONS = ("按需求卡 Q2 的本机操作逐项确认（未提供需求卡时先补卡）",)

ACTION_COLUMN_HINT = ("落到本机", "本机实际", "实际动作", "本机")


def _render_actions(actions):
    return "\n".join("- [ ] %s" % a for a in actions)


def _clean(cell):
    cell = cell.strip()
    cell = re.sub(r"\*\*(.+?)\*\*", r"\1", cell)
    cell = re.sub(r"`([^`]*)`", r"\1", cell)
    return cell.strip(" |")


def _is_action(text):
    """Rows that say "this is not needed" are information, not a key to press."""
    return not text.startswith(("不需要", "无需", "不做", "无需翻页"))


def actions_from_card(card_text):
    """The user-facing actions, as the card already translated them.

    The card carries the hardware correction (one key, no arrows) in a table
    whose last column says what happens on this board. Using that column means
    the acceptance sheet asks for presses the device actually has. Falls back to
    the bullets under "怎么操作" and finally to the generic trio.
    """
    section = _section(card_text, ("Q2",))
    if section:
        rows = [line for line in section.splitlines() if line.strip().startswith("|")]
        if len(rows) >= 3:
            header = [_clean(c) for c in rows[0].strip().strip("|").split("|")]
            target = None
            for idx, name in enumerate(header):
                if any(hint in name for hint in ACTION_COLUMN_HINT):
                    target = idx
                    break
            if target is not None:
                picked = []
                for line in rows[2:]:
                    cells = [_clean(c) for c in line.strip().strip("|").split("|")]
                    if target < len(cells) and cells[target] and \
                            not set(cells[target]) <= set("-: ") and \
                            _is_action(cells[target]):
                        picked.append(cells[target])
                if picked:
                    return picked
    section = _section(card_text, ("Q2",))
    if section:
        bullets = []
        for line in section.splitlines():
            match = re.match(r"^\s*[-*]\s+(.+)$", line)
            if match:
                bullets.append(_clean(match.group(1)))
        if bullets:
            return bullets
    return list(DEFAULT_ACTIONS)


def _section(text, prefixes):
    """Body of the first "## Q<n> ..." heading that starts with one of prefixes."""
    collected = None
    out = []
    for line in text.splitlines():
        if line.startswith("## "):
            if collected is None:
                head = line[3:].strip()
                if any(head.startswith(p) for p in prefixes):
                    collected = head
                    continue
            else:
                break
        elif collected is not None:
            if line.startswith("### ") or line.startswith("## "):
                # A sub-section may still be useful for the fallback bullets; stop
                # at the next heading so the table is read before it.
                continue
            out.append(line)
    return "\n".join(out).strip()


def slugify(title):
    ascii_part = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return ascii_part[:40]


def scaffold(out_dir, title, build, actions):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = Path(out_dir) / ("%s-%s.md" % (stamp, slugify(title)) if slugify(title) else "%s.md" % stamp)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        print("已存在，未覆盖：%s" % target, file=sys.stderr)
        return 2
    body = TEMPLATE.format(title=title, build=build or "未烧录",
                           stamp=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                           actions=_render_actions(actions))
    target.write_text(body, encoding="utf-8")
    print("已生成验收单：%s" % target)
    print("下一步：装好固件后逐条勾选，再跑 python .agents/tools/product/acceptance.py %s" % target)
    return 0


def parse(body):
    """(checks, evidence) for one section body."""
    checks = []
    evidence = []
    for line in body.splitlines():
        match = CHECKBOX_RE.match(line)
        if match:
            checks.append((match.group(1).lower().replace("—", "-"), match.group(2).strip()))
            continue
        match = EVIDENCE_RE.match(line)
        if match:
            evidence.append((match.group(1), match.group(2).strip()))
    return checks, evidence


def _evidence_ok(text):
    """An evidence slot is usable when it names something observable."""
    if not text:
        return False, "证据是空的"
    if text.strip() in ("无", "没有", "无证据", "未提供"):
        return False, "证据写了「%s」，等于没有" % text.strip()
    looks_like_path = bool(re.search(r"[./]", text)) and not text.endswith("。")
    if looks_like_path:
        candidate = (spec.ROOT / text.split("#", 1)[0]).resolve()
        try:
            candidate.relative_to(spec.ROOT.resolve())
        except ValueError:
            return False, "证据必须在仓库内"
        if not candidate.exists():
            return False, "证据文件不存在：%s" % text
    return True, ""


def check_ui_source(text):
    """(level, detail) for the "UI 来源" declaration.

    A demo page plus an acceptance sheet is how a test shell becomes a shipped
    product without anyone deciding it should. Reuse is allowed here - this
    repository's demos are product seeds, not throwaway harnesses - but reuse
    must name the demo and list three concrete changes. A missing declaration is
    a warning, not a failure: sheets written before this field existed stay
    readable, and only a self-contradictory answer is a failure.
    """
    match = UI_SOURCE_RE.search(text)
    value = (match.group(1).strip() if match else "")
    if not value or value in ("未申报", "待定"):
        return "WARN", "没有申报 UI 来源（新做 / 复用 demo:<名称>；改动：…）"
    if value.startswith("新做"):
        return "PASS", "UI 为新做"
    if not value.startswith(("复用", "部分复用")):
        return "FAIL", "UI 来源只认：新做 / 复用 demo:<名称> / 部分复用 demo:<名称>"
    found = UI_REUSE_RE.search(value)
    if not found:
        return "FAIL", "写了复用但没写 demo 名称（demo:<名称>）"
    if "改动" not in value:
        return "FAIL", "复用 demo 必须写清改动的三处（改动：a、b、c）"
    changes = [item for item in re.split(
        r"[、,，/;；]", value.split("改动", 1)[1].lstrip("：: ")) if item.strip()]
    if len(changes) < 3:
        return "FAIL", "复用只写了 %d 处改动，至少 3 处" % len(changes)
    return "PASS", "复用 %s，申报了 %d 处改动" % (found.group(1), len(changes))


def check(path):
    text = spec.read_text(path)
    sections = spec.split_sections(text, KEYS)
    items = []
    states = {}

    for key in ("A1", "A2", "A3", "A4"):
        body = sections.get(key, "")
        checks, evidence = parse(body)
        if key not in sections:
            items.append((NAMES[key], "FAIL", "这一问整段不见了（标题要写成「## %s %s」）"
                          % (KEYS[key].strip(), NAMES[key])))
            states[key] = "missing"
            continue
        if not checks:
            items.append((NAMES[key], "FAIL", "没有勾选项；请保留模板里的 `- [ ]` 行"))
            states[key] = "missing"
            continue
        state = "none"
        if any(c[0] == "x" for c in checks):
            state = "x"
        elif any(c[0] == "-" for c in checks):
            state = "na"
        states[key] = state

        if state == "x":
            note = evidence[0][1] if evidence else ""
            ok, why = _evidence_ok(note)
            if ok:
                items.append((NAMES[key], "PASS", "已确认，证据：%s" % note))
            else:
                items.append((NAMES[key], "FAIL", "勾了但%s" % why))
        elif state == "na":
            note = evidence[0][1] if evidence else ""
            if note:
                items.append((NAMES[key], "WARN", "标记为未验/不适用：%s" % note))
            else:
                items.append((NAMES[key], "FAIL", "标了 [—] 就要写理由"))
        else:
            items.append((NAMES[key], "WARN", "还没有勾选，这次不算验过"))

    items.append(("UI 来源",) + check_ui_source(text))

    conc_checks, conc_ev = parse(sections.get("CONC", ""))
    conc_ok = any(c[0] == "x" for c in conc_checks)
    note = conc_ev[0][1] if conc_ev else ""
    if not sections.get("CONC"):
        items.append(("结论", "FAIL", "缺少「## 结论」"))
    elif conc_ok and not note:
        items.append(("结论", "FAIL", "勾了「做对了」但「说明」是空的：写一句为什么"))
    elif conc_ok:
        items.append(("结论", "PASS", note))
    elif note:
        items.append(("结论", "WARN", "写了说明但还没勾「我认为这次做对了」"))
    else:
        # A sheet nobody has touched yet is not a failure - it is unfinished work.
        items.append(("结论", "WARN", "还没勾「我认为这次做对了」"))

    items.extend(spec.red_lines(text, "红线"))
    fails, warns = spec.summarize(items)

    evidence_state = {k: states.get(k, "missing") for k in NAMES}
    if fails:
        verdict = "FAIL"
    elif all(evidence_state[k] == "x" for k in ("A1", "A2", "A3")) and \
            evidence_state["A4"] in ("x", "na") and conc_ok:
        verdict = "PASS"
    else:
        verdict = "NOT VERIFIED"

    report = spec.dump_report("acceptance", path, items, {
        "verdict": verdict,
        "answered": evidence_state,
        "summary": summarise(evidence_state, conc_ok),
    })
    return report


def summarise(states, conc_ok):
    lines = []
    lines.append("看得见：%s" % {"x": "已确认", "na": "未验", "none": "还没勾", "missing": "缺"}[states["A1"]])
    lines.append("按得动：%s" % {"x": "已确认", "na": "未验", "none": "还没勾", "missing": "缺"}[states["A2"]])
    lines.append("断电还记得：%s" % {"x": "已确认", "na": "未验", "none": "还没勾", "missing": "缺"}[states["A3"]])
    lines.append("换板成立：%s" % {"x": "已确认", "na": "未验", "none": "还没勾", "missing": "缺"}[states["A4"]])
    lines.append("结论：%s" % ("已确认做对了" if conc_ok else "未确认"))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成/校验用户验收单（四问）")
    parser.add_argument("sheet", nargs="?", help="验收单 Markdown 路径")
    parser.add_argument("--new", action="store_true", help="生成一张空白验收单")
    parser.add_argument("--title", default="未命名任务")
    parser.add_argument("--build", help="这次装到板子上的包（版本/日期/或 sha8）")
    parser.add_argument("--from-card", help="从需求卡生成第 2 栏动作（推荐）")
    parser.add_argument("--action", action="append",
                        help="手动指定一个动作，可重复；给了就不再问 UP/DOWN/OK")
    parser.add_argument("--up", help="兼容旧用法：UP 键的动作")
    parser.add_argument("--down", help="兼容旧用法：DOWN 键的动作")
    parser.add_argument("--ok", help="兼容旧用法：OK 键的动作")
    parser.add_argument("--out", default="out/acceptance", help="--new 的输出目录")
    parser.add_argument("--summary", action="store_true", help="只打印人话结论")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.new:
            title = args.title
            if args.from_card:
                card_text = spec.read_text(args.from_card)
                if title == "未命名任务":
                    first = card_text.splitlines()[0] if card_text else ""
                    title = first.lstrip("# ").split("：", 1)[-1].strip() or title
                actions = actions_from_card(card_text)
            elif args.action:
                actions = list(args.action)
            elif args.up or args.down or args.ok:
                actions = [args.up or DEFAULT_ACTIONS[0],
                           args.down or DEFAULT_ACTIONS[1],
                           args.ok or DEFAULT_ACTIONS[2]]
            else:
                actions = list(DEFAULT_ACTIONS)
            return scaffold(args.out, title, args.build, actions)
        if not args.sheet:
            parser.error("需要给出验收单路径，或使用 --new")
        report = check(args.sheet)
    except spec.RailError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    out = report["output"]
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.summary:
        for line in out["summary"]:
            print(line)
        print("总体：%s" % out["verdict"])
    else:
        for item in out["items"]:
            mark = {"PASS": "OK  ", "WARN": "WARN", "FAIL": "FAIL"}[item["status"]]
            print("[%s] %-10s %s" % (mark, item["where"], item["detail"]))
        print("--")
        for line in out["summary"]:
            print(line)
        print("总体：%s" % out["verdict"])
    return 0 if out["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
