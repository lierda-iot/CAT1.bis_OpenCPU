#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check the board capability contract against the files it claims to describe.

What it is for
    `docs/product/board-contract.md` is the one page a non-programmer reads
    before wishing for something: what this board can do, what it cannot, and
    what it costs. Prose goes stale silently, so every numeric claim carries
    the file it came from plus a literal that file must still contain. This
    checker re-reads those files and fails when a claim no longer matches, so
    the page cannot drift away from the code it describes.

Claim rows live between the `facts` markers and look like this:

    | 屏幕 | 360x360 | examples/.../demo_battery_ui.c | 360x360 GC9B72 |

Columns: what, value for humans, source file (repo-relative), literal the file
must contain. The checker never parses C - it only asks "is this string still
in that file", which is enough to catch a panel swap or a renamed API.

Usage
    python .agents/tools/product/boardcontract.py --check
    python .agents/tools/product/boardcontract.py --check --json

Exit codes
    0  every claim still matches its source
    1  at least one claim drifted, or a source file is gone
    2  the contract file or its facts block is missing
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "docs" / "product" / "board-contract.md"
BEGIN = "<!-- facts:begin -->"
END = "<!-- facts:end -->"


class ContractError(Exception):
    pass


def _rel(path):
    try:
        return str(Path(path).resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def parse_claims(text):
    """Return [(what, value, source, needle)] from the facts block."""
    if BEGIN not in text or END not in text:
        raise ContractError("契约里找不到 facts 块（%s / %s）" % (BEGIN, END))
    block = text.split(BEGIN, 1)[1].split(END, 1)[0]
    claims = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        if cells[0] in ("项", "项目", "what") or set(cells[0]) <= set("-: "):
            continue
        claims.append((cells[0], cells[1], cells[2], cells[3]))
    return claims


def check(contract=CONTRACT):
    path = Path(contract)
    if not path.is_file():
        raise ContractError("找不到契约文件：%s" % _rel(path))
    text = path.read_text(encoding="utf-8")
    claims = parse_claims(text)
    if not claims:
        raise ContractError("facts 块里没有任何断言行")

    items = []
    for what, value, source, needle in claims:
        src = ROOT / source
        if not src.is_file():
            items.append((what, "FAIL", "依据文件不在了：%s" % source))
            continue
        try:
            body = src.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            items.append((what, "FAIL", "读不了依据文件（%s）：%s" % (exc, source)))
            continue
        if needle in body:
            items.append((what, "PASS", "%s ← %s" % (value, source)))
        else:
            items.append((what, "FAIL",
                          "「%s」里找不到「%s」；契约写的值可能已经过时（%s）"
                          % (source, needle, value)))

    fails = [i for i in items if i[1] == "FAIL"]
    return {
        "ok": not fails,
        "path": _rel(path),
        "claims": len(claims),
        "fails": len(fails),
        "items": items,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="校验板级能力契约与代码是否一致")
    parser.add_argument("--check", action="store_true", help="校验（默认动作）")
    parser.add_argument("--contract", default=str(CONTRACT), help="契约文件路径")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        report = check(args.contract)
    except ContractError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for what, status, detail in report["items"]:
            mark = "OK  " if status == "PASS" else "FAIL"
            print("[%s] %-12s %s" % (mark, what, detail))
        print("--")
        print("结果：%s（%d 条断言，%d 条对不上）"
              % ("PASS" if report["ok"] else "FAIL", report["claims"], report["fails"]))
        print("契约：%s" % report["path"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
