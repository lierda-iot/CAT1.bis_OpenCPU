#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate, check and export the four-section handoff card.

What it is for
    A non-programmer works in bursts: they ask for something, disappear for a
    few days, then come back with "where were we". The handoff card answers that
    in four short sections - what got done, where the evidence is, the at most
    two things they must do next, and what is still unverified. It is written to
    `out/statuscard/` and can be embedded into `verdict.json` under `handoff`, so
    the next session reads data instead of asking the user to remember.

Rules the checker enforces
    * all four sections present and filled,
    * "下一步要你做什么" has one or two items, each starting with an action,
    * the whole card stays short (warn above 200 Chinese characters, fail above
      400): a card that needs scrolling is not a card,
    * the delivery health block names all four lines - Build / Host tests /
      Device tests / Unverified - and the first three take only PASS, FAIL or
      NOT RUN. "It compiled" is not device evidence, so the block exists to stop
      one being written as the other; a card without it is warned, a card with a
      bogus value fails,
    * "证据在哪" uses one of the two accepted shapes - `文件：<path>` or
      `命令：<cmd> -> <output>`; free text only warns, and existence plus the
      command whitelist are checked by `.agents/tools/product/check_claims.py`,
    * no absolute paths, no hard-coded COM numbers (AGENTS.md red lines).

Usage
    python .agents/tools/product/statuscard.py --new
    python .agents/tools/product/statuscard.py out/statuscard/20261124-101500.md
    python .agents/tools/product/statuscard.py out/statuscard/20261124-101500.md --json
    python .agents/tools/product/statuscard.py out/statuscard/20261124-101500.md \
        --merge out/vibe-20261124-101500/verdict.json

Exit codes
    0  the card is complete
    1  something is missing or inconsistent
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

KEYS = {"DONE": "这次做完了什么", "EVID": "证据在哪",
        "NEXT": "下一步要你做什么", "RISK": "风险与未验证",
        "CHECK": "四行体检"}
ORDER = ("DONE", "EVID", "NEXT", "RISK")
# The health block is optional in the body but machine-checked when present:
# old cards stay valid, and a card that claims progress has to say which kind.
HEALTH = ("Build", "Host tests", "Device tests")
HEALTH_STATES = ("PASS", "FAIL", "NOT RUN")
UNVERIFIED = "Unverified"
ACTION_STARTS = ("按", "看", "拍", "插", "拔", "确认", "选择", "告诉", "试", "换",
                 "放", "连", "摸", "说", "打开", "关闭", "等", "读", "把")
EVID_ITEM_RE = re.compile(
    r"^\s*[-*]\s*(画面|文件|截图|日志|命令|证据|执行|记录)\s*[:：]\s*(.+)$")
CMD_OUTPUT_RE = re.compile(r"(?:->|→)\s*\S+")
PATHISH_RE = re.compile(r"[A-Za-z0-9_.\-]+\.[A-Za-z0-9]{2,4}\b|[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-/]+")

TEMPLATE = """# 状态卡：{title}

> 四段，每段一两句话。写完请用户看一眼，下次回来从这里接着做。
> 校验：python .agents/tools/product/statuscard.py <本文件>

## 这次做完了什么

> 写一句用户能看懂的话（不要写文件名、不要写退出码）。

## 证据在哪

> 两种写法，二选一（或都写）：
> - 文件：out/evidence/20261124/screen.jpg
> - 命令：python .agents/tools/gates/check_all.py -> ALL_GATES_PASS
> 机器 PASS 另需匹配执行记录：执行：out/wish-example/receipt.json#record-id
> 同节填写 Run: <轮次> 与 Intent: <需求卡 SHA256>，文件或命令本身不证明执行。

## 下一步要你做什么

> 最多两件事，动词开头。例：1. 按需求卡中约定的操作，确认画面有没有变化。

## 风险与未验证

> 还没验什么就写什么；没有就写「无」。

## 四行体检

- Build: NOT RUN
- Host tests: NOT RUN
- Device tests: NOT RUN
- Unverified: 写清还没验什么；都验了就写「无」
"""


def scaffold(out_dir, title):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = Path(out_dir) / ("%s.md" % stamp)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        print("已存在，未覆盖：%s" % target, file=sys.stderr)
        return 2
    target.write_text(TEMPLATE.format(title=title), encoding="utf-8")
    print("已生成状态卡：%s" % target)
    print("下一步：填四段，然后 python .agents/tools/product/statuscard.py %s" % target)
    return 0


def _check_health(body):
    """Parse the four-line delivery block. Returns (items, values)."""
    found = {}
    for line in body.splitlines():
        match = re.match(r"^\s*[-*]?\s*(Build|Host tests|Device tests|Unverified)\s*[:：]\s*(.*)$",
                         line.strip())
        if match:
            found[match.group(1)] = match.group(2).strip()

    items = []
    missing = [name for name in HEALTH + (UNVERIFIED,) if name not in found]
    if missing:
        items.append(("四行体检", "FAIL", "缺这几行：%s" % " / ".join(missing)))
        return {"items": items, "values": found}

    bad = []
    for name in HEALTH:
        value = found[name].upper()
        if value not in HEALTH_STATES:
            bad.append("%s=%s" % (name, found[name] or "空"))
    if bad:
        items.append(("四行体检", "FAIL",
                      "这几种值只认 PASS / FAIL / NOT RUN：%s" % "、".join(bad)))
    elif not found[UNVERIFIED]:
        items.append(("四行体检", "FAIL",
                      "Unverified 不能空：没验的写清楚，都验了就写「无」"))
    else:
        summary = "、".join("%s%s" % (name, found[name].upper()) for name in HEALTH)
        items.append(("四行体检", "PASS", "%s；未验：%s" % (summary, found[UNVERIFIED])))
    return {"items": items, "values": found}


def check_evidence(body):
    """Form-level check for the "证据在哪" section.

    Only two shapes count as evidence: a `文件：` / `画面：` style bullet that
    names a path, and a `命令：` bullet with a `-> key output` tail. Free text is
    a warning, not a failure - a card written before the screenshot was copied
    must still be readable. Whether the path exists and the command belongs to
    the whitelist is the ledger's job (`.agents/tools/product/check_claims.py`).
    """
    items = []
    bullets = []
    for line in body.splitlines():
        match = EVID_ITEM_RE.match(line.strip())
        if not match:
            continue
        label, value = match.group(1), match.group(2).strip()
        bullets.append((label, value))
        if label == "命令":
            if CMD_OUTPUT_RE.search(value):
                items.append(("证据", "PASS", "命令：%s" % value))
            else:
                items.append(("证据", "WARN",
                              "命令证据要带「-> 关键输出」：%s" % value))
        elif PATHISH_RE.search(value):
            items.append(("证据", "PASS", "%s：%s" % (label, value)))
        else:
            items.append(("证据", "WARN", "自由文本无法核对：%s" % value))
    if not bullets:
        items.append(("证据", "WARN",
                      "「证据在哪」还没有可核对的「文件：」或「命令：」行"))
    return items


def check(path):
    text = spec.read_text(path)
    sections = spec.split_sections(text, KEYS)
    items = []
    filled = {}
    for key in ORDER:
        body = sections.get(key, "")
        filled[key] = spec.is_filled(body)
        if key not in sections:
            items.append((KEYS[key], "FAIL", "这一段不见了（标题要写成「## %s」）" % KEYS[key]))
        elif not spec.is_filled(body):
            items.append((KEYS[key], "FAIL", "这一段是空的"))
        else:
            items.append((KEYS[key], "PASS", "已填写"))

    next_items = []
    for line in sections.get("NEXT", "").splitlines():
        line = line.strip()
        match = re.match(r"^(?:[-*]|\d+[.)])\s*(.+)$", line)
        if match:
            next_items.append(match.group(1).strip())
    if filled.get("NEXT"):
        if not next_items:
            items.append(("下一步", "WARN", "没有编号/项目符号，用户可能不知道有几件事"))
        elif len(next_items) > 2:
            items.append(("下一步", "FAIL", "列了 %d 件事，最多两件；挑最要紧的两件" % len(next_items)))
        else:
            bad = [t for t in next_items if not t.startswith(ACTION_STARTS)]
            if bad:
                items.append(("下一步", "WARN", "这几条不是动词开头：%s" % "；".join(bad)))
            else:
                items.append(("下一步", "PASS", "%d 件事，动词开头" % len(next_items)))

    length = spec.cjk_len(text)
    if length > 400:
        items.append(("篇幅", "FAIL", "全文 %d 个汉字，超过 400；状态卡必须一眼看完" % length))
    elif length > 200:
        items.append(("篇幅", "WARN", "全文 %d 个汉字，建议压到 200 以内" % length))
    else:
        items.append(("篇幅", "PASS", "%d 个汉字" % length))

    items.extend(spec.red_lines(text, "红线"))
    leaks = spec.term_leaks(text, "术语")
    items.extend(leaks)

    items.extend(check_evidence(sections.get("EVID", "")))

    health = _check_health(sections.get("CHECK", ""))
    if "CHECK" not in sections:
        items.append(("四行体检", "WARN",
                      "没有四行体检：Build / Host tests / Device tests / Unverified"))
    else:
        items.extend(health["items"])

    fails, warns = spec.summarize(items)
    handoff = {
        "path": _rel(path),
        "sections": {KEYS[k]: sections.get(k, "").strip() for k in ORDER},
        "next": next_items,
    }
    report = spec.dump_report("statuscard", path, items, {
        "handoff": handoff,
        "cjk_length": length,
        "health": health["values"],
        "verdict": "FAIL" if fails else "PASS",
    })
    return report


def _rel(path):
    p = Path(path).resolve()
    try:
        return str(p.relative_to(spec.ROOT)).replace("\\", "/")
    except ValueError:
        return p.name


def merge(path, verdict_path):
    target = Path(verdict_path)
    if not target.is_file():
        raise spec.RailError("找不到 verdict 文件：%s" % verdict_path)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise spec.RailError("verdict 不是合法 JSON（%s）：%s" % (exc, verdict_path))
    report = check(path)
    data["handoff"] = report["output"]["handoff"]
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("已写入 handoff：%s" % target)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成/校验/导出状态卡（四段）")
    parser.add_argument("card", nargs="?", help="状态卡 Markdown 路径")
    parser.add_argument("--new", action="store_true", help="生成一张空白状态卡")
    parser.add_argument("--title", default="未命名任务")
    parser.add_argument("--out", default="out/statuscard")
    parser.add_argument("--merge", metavar="VERDICT", help="把四段写进 verdict.json 的 handoff")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.new:
            return scaffold(args.out, args.title)
        if not args.card:
            parser.error("需要给出状态卡路径，或使用 --new")
        if args.merge:
            report = merge(args.card, args.merge)
        else:
            report = check(args.card)
    except spec.RailError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    out = report["output"]
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for item in out["items"]:
            mark = {"PASS": "OK  ", "WARN": "WARN", "FAIL": "FAIL"}[item["status"]]
            print("[%s] %-14s %s" % (mark, item["where"], item["detail"]))
        print("--")
        print("结果：%s（%d 项失败，%d 项提醒）" % (out["verdict"], out["fails"], out["warnings"]))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
