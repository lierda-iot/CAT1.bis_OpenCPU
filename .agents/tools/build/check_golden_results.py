#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""黄金任务台账门：六个任务都要有记录，每条记录都要可核对。

它不判断"回答好不好"——那是人工按五列比对的事；它只保证台账没有烂掉：
  * 任务表里的每个 ID 都至少有一条结果；
  * 结果里的 ID 都在任务表里；
  * 日期、结论、失败模式、证据四列都不空；
  * 结论不是 NOT RUN 时，证据必须是存在的路径（自由文本只提醒）。

为什么 NOT RUN 只提醒不判红：首次回归需要人工开新会话，不能因为"还没跑"
就把整仓门禁锁死；但每条 NOT RUN 都会打印出来，评审看得见。

用法：
    python .agents/tools/build/check_golden_results.py
    python .agents/tools/build/check_golden_results.py --json

退出码：0 台账结构完整；1 有缺口；2 用法/IO 错误。
"""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
TASKS = ROOT / "docs" / "development" / "golden-tasks.md"
RESULTS = ROOT / "docs" / "development" / "golden-results.md"

CONCLUSIONS = ("PASS", "FAIL", "NOT RUN")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ID_RE = re.compile(r"^G\d+$")
PATHISH_RE = re.compile(r"[A-Za-z0-9_.\-]+\.[A-Za-z0-9]{2,4}\b|[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-/]+")
EMPTY_EVIDENCE = ("", "—", "-", "无")


def _rows(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


def task_ids(text):
    return [cells[0] for cells in _rows(text) if cells and ID_RE.match(cells[0])]


def result_rows(text):
    out = []
    for cells in _rows(text):
        if len(cells) >= 5 and ID_RE.match(cells[1]):
            out.append(cells[:5])
    return out


def check(tasks_text, results_text):
    """(items) where each item is (where, level, detail)."""
    items = []
    ids = task_ids(tasks_text)
    if not ids:
        return [("任务表", "FAIL", "没有 G1..G<n> 行")]

    results = result_rows(results_text)
    if not results:
        return [("台账", "FAIL", "没有结果行")]

    seen = set()
    for date, task, conclusion, failure, evidence in results:
        seen.add(task)
        if task not in ids:
            items.append((task, "FAIL", "任务表里没有这个 ID"))
        if not DATE_RE.match(date):
            items.append((task, "FAIL", "日期要写 YYYY-MM-DD：%s" % date))
        if conclusion not in CONCLUSIONS:
            items.append((task, "FAIL", "结论只认 PASS / FAIL / NOT RUN：%s" % conclusion))
            continue
        if not failure:
            items.append((task, "FAIL", "失败模式不能空；没有就写「无」"))
        if not evidence:
            items.append((task, "FAIL", "证据不能空；NOT RUN 可写 —"))
            continue
        if conclusion == "NOT RUN":
            items.append((task, "WARN", "仍是 NOT RUN：%s" % failure))
            continue
        if evidence in EMPTY_EVIDENCE:
            items.append((task, "FAIL", "%s 必须给证据路径" % conclusion))
        elif PATHISH_RE.search(evidence):
            if not (ROOT / evidence).exists():
                items.append((task, "FAIL", "证据文件不存在：%s" % evidence))
        else:
            items.append((task, "WARN", "证据是自由文本，建议换成路径：%s" % evidence))

    for task in ids:
        if task not in seen:
            items.append((task, "FAIL", "任务表有，但台账里没有记录"))

    if not any(level == "FAIL" for _, level, _ in items):
        items.append(("台账", "PASS", "%d 个任务都有记录" % len(ids)))
    return items


def main(argv=None):
    parser = argparse.ArgumentParser(description="黄金任务台账检查")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        tasks_text = TASKS.read_text(encoding="utf-8")
        results_text = RESULTS.read_text(encoding="utf-8")
    except OSError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    items = check(tasks_text, results_text)
    fails = [item for item in items if item[1] == "FAIL"]
    warns = [item for item in items if item[1] == "WARN"]

    if args.json:
        print(json.dumps({"items": [
            {"where": w, "status": s, "detail": d} for w, s, d in items
        ], "fails": len(fails), "warnings": len(warns)}, ensure_ascii=False, indent=2))
    else:
        for where, level, detail in items:
            print("[%s] %-6s %s" % (level, where, detail))
        print("--")
        print("台账：%d 项失败，%d 项提醒" % (len(fails), len(warns)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
