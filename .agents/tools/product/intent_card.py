#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate (or scaffold) a product intent card.

What it is for
    The product rail starts with six questions a non-programmer can answer:
    what appears on screen, how the user operates it, what survives power loss,
    what shows on error, which assets are used, and how *they* will judge the
    result. `docs/product/PRODUCT_INTENT_CARD.md` is the human template; this
    script is the machine half - it refuses cards that are blank, that describe
    an unobservable result, that name assets or build switches which do not
    exist, or that quietly put a machine-specific path / COM number in a
    document we will later send to a colleague.

What it deliberately does NOT do
    It does not decide whether the idea is good, whether the level is L0/L2/L3,
    or whether the board can do it. Those are `scan_reuse.py` / a human call.
    A card that passes here means "the request is complete enough to plan".

Usage
    python .agents/tools/product/intent_card.py --new docs/product/intent/my-idea.md
    python .agents/tools/product/intent_card.py docs/product/intent/my-idea.md
    python .agents/tools/product/intent_card.py docs/product/intent/my-idea.md --json
    python .agents/tools/product/intent_card.py docs/product/intent/my-idea.md --strict

Exit codes
    0  the card is usable (warnings allowed; --strict turns warnings into 1)
    1  the card is missing something a user can fix by editing it
    2  usage or I/O problem (missing file, not UTF-8, unreadable)
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import railspec as spec

KEYS = {"Q1": "Q1", "Q2": "Q2", "Q3": "Q3", "Q4": "Q4", "Q5": "Q5",
        "Q6": "Q6", "NOT": "明确不做"}
QUESTION_NAMES = {
    "Q1": "一开机看到什么",
    "Q2": "用户怎么操作",
    "Q3": "关电再开要记住什么",
    "Q4": "出错时用户看到什么",
    "Q5": "用什么素材",
    "Q6": "我怎么判断这次做对了",
}

TEMPLATE = """# 产品需求卡：{title}

> 填这张卡不需要懂代码。六问都有答案就可以开工；拿不准的写「要你建议」，
> 由 AI 给一个保守默认并说明理由。
> 校验：python .agents/tools/product/intent_card.py <本文件>

## Q1 用户一开机看到什么

> 例：屏幕中间出现我们公司的 logo，底色是白色；2 秒后进入首页。

## Q2 用户怎么操作

> 例：短按本板 PWRKEY 切换页面；具体点按、长按行为按这次功能约定，不假定有方向键。

## Q3 关电再开要记住什么

> 例：记住当前页面和音量。没有就写「什么都不记」。

## Q4 出错时用户看到什么

> 例：屏幕显示「设备未连接」并自动重试；没有特殊要求就写「保持黑屏」。

## Q5 用什么素材

> 可以是图片、字体、声音或文案。现在没有就写「后补」。

## Q6 我怎么判断这次做对了

> 每条都要能被看到或听到，例：
> - 看到：开机 2 秒内出现我给的图，没有 Lierda 字样
> - 听到：按键时有「滴」一声

## 明确不做

> 例：不做触摸、不做联网、不改其他页面。
"""


def scaffold(path, title):
    target = Path(path)
    if target.exists():
        print("已存在，未覆盖：%s" % target, file=sys.stderr)
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(TEMPLATE.format(title=title), encoding="utf-8")
    print("已生成需求卡：%s" % target)
    print("下一步：用任意编辑器填六问，然后跑 python .agents/tools/product/intent_card.py %s" % target)
    return 0


def acceptance_sentences(body):
    sentences, current = [], []
    for raw in body.splitlines():
        line = raw.strip()
        bullet = re.match(r"^(?:[-*]\s+|\d+[.)]\s+)(.*)$", line)
        if bullet or not line:
            if current:
                sentences.append(" ".join(current))
                current = []
        if line:
            current.append(bullet.group(1).strip() if bullet else line)
    if current:
        sentences.append(" ".join(current))
    return sentences


def check(path, strict=False):
    text = spec.read_text(path)
    sections = spec.split_sections(text, KEYS)
    items = []

    missing = [k for k in ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6") if not spec.is_filled(sections.get(k))]
    if missing:
        names = "、".join("%s %s" % (k, QUESTION_NAMES[k]) for k in missing)
        items.append(("六问", "FAIL", "还没回答：%s" % names))
    else:
        items.append(("六问", "PASS", "六问都有答案"))

    q6 = sections.get("Q6", "")
    answers = acceptance_sentences(q6)
    observable = [a for a in answers if spec.observable(a)]
    if not answers:
        items.append(("验收句", "FAIL", "Q6 没有写任何判断依据"))
    elif not observable:
        items.append(("验收句", "FAIL",
                      "Q6 里没有可观察的判据（要能说出「看到/听到/出现」什么），"
                      "现在写的是：%s" % "；".join(answers[:3])))
    else:
        vague = [a for a in observable if spec.vague_only(a)]
        if vague:
            items.append(("验收句", "WARN",
                          "这几条太笼统，建议补上具体现象：%s" % "；".join(vague)))
        else:
            items.append(("验收句", "PASS", "%d 条可观察判据" % len(observable)))

    items.append(_assets(sections.get("Q5", "")))
    items.extend(spec.check_switches(text, "开关"))

    not_body = sections.get("NOT", "")
    words = [w for w in not_body.replace("，", ",").split(",") if w.strip()]
    if not spec.is_filled(not_body):
        items.append(("明确不做", "FAIL", "「明确不做」是空的；写「暂无」也算空"))
    elif len(words) <= 1 and not_body.strip() in ("暂无", "无", "没有", "还没想好"):
        items.append(("明确不做", "FAIL", "「明确不做」只写了「%s」，等于没写" % not_body.strip()))
    else:
        items.append(("明确不做", "PASS", "已列出边界"))

    items.extend(spec.red_lines(text, "红线"))
    leaks = spec.term_leaks(text, "术语")
    items.extend(leaks)
    if not leaks:
        items.append(("术语", "PASS", "没有让用户承担技术决策"))

    report = spec.dump_report("intent-card", path, items,
                             {"questions": QUESTION_NAMES,
                              "filled": sorted(k for k in QUESTION_NAMES if spec.is_filled(sections.get(k)))})
    fails, warns = spec.summarize(items)
    if strict and warns:
        report["ok"] = False
        report["output"]["verdict"] = "FAIL"
        report["output"]["strict"] = True
    return report


def _assets(body):
    if not body:
        return ("素材", "FAIL", "Q5 是空的；没有素材就写「后补」")
    declared = any(word in body for word in spec.DECLARED_LATER)
    problems = spec.check_assets(body, "素材")
    if problems:
        return problems[0]
    if declared:
        return ("素材", "PASS", "声明了后补，开工前再收")
    # "I need no asset at all" is a complete answer, not a missing one: a
    # progress bar drawn from colour blocks must not be nagged into inventing a
    # file name. Saying nothing is still a WARN - that is a gap, not a decision.
    if any(word in body for word in spec.NO_ASSET):
        return ("素材", "PASS", "明确说不需要素材，全部用现有字库/色块")
    names = sorted(set(spec.ASSET_RE.findall(body)))
    if not names:
        return ("素材", "WARN", "没写具体文件，也没写「后补」；AI 会用仓库自带默认素材")
    return ("素材", "PASS", "素材都在：%s" % "、".join(names))


def render(report, verbose):
    out = report["output"]
    for item in out["items"]:
        mark = {"PASS": "OK  ", "WARN": "WARN", "FAIL": "FAIL"}[item["status"]]
        print("[%s] %-8s %s" % (mark, item["where"], item["detail"]))
    print("--")
    print("结果：%s（%d 项失败，%d 项提醒）" % (out["verdict"], out["fails"], out["warnings"]))
    if out.get("strict") and not out["fails"]:
        print("说明：--strict 把 %d 项提醒计为失败。" % out["warnings"])
    if verbose and out["verdict"] == "FAIL":
        print("修法：改这张卡再跑一次；不需要懂代码，按提示补句子即可。")


def main(argv=None):
    parser = argparse.ArgumentParser(description="校验（或生成）产品需求卡")
    parser.add_argument("card", nargs="?", help="需求卡 Markdown 路径")
    parser.add_argument("--new", metavar="PATH", help="生成一张空白需求卡到 PATH")
    parser.add_argument("--title", default="未命名想法", help="--new 时写进标题")
    parser.add_argument("--strict", action="store_true", help="把 WARN 也当作失败")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(argv)

    try:
        if args.new:
            return scaffold(args.new, args.title)
        if not args.card:
            parser.error("需要给出需求卡路径，或使用 --new PATH")
        report = check(args.card, strict=args.strict)
    except spec.RailError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        render(report, verbose=True)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
