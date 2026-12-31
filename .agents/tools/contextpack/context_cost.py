#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Budget gate for the context an agent must read, per task class.

Why this is a gate and not a report
    Context is the one resource in this repo that grows silently: every new
    section in the pack, every new "must read first" line, is a tax on every
    future task. The rule this enforces is the one the plan states: a task's
    required reading must stay under 40 KB (a hard red line at 64 KB), and the
    unconditional set - what an agent loads before it knows what the task is -
    must stay well under a single task budget.

What counts
    Only files an agent actually loads to do the job: the repo rules, one skill
    body, and the pack sections that skill needs. Everything else is on-demand
    and is not charged. Sizes are bytes of UTF-8; the token estimate is a rough
    `bytes / 3` for Chinese-heavy text, and is printed only to make the tradeoff
    visible, never asserted on.

Usage
    python .agents/tools/contextpack/context_cost.py
    python .agents/tools/contextpack/context_cost.py --json
    python .agents/tools/contextpack/context_cost.py --explain product
    python .agents/tools/contextpack/context_cost.py --write-baseline   # record sizes to out/

Growth attribution
    When out/context_baseline.json exists (written by --write-baseline, never
    committed), the report names any block that grew more than 5% since then and
    by how much. That is advisory only: it prints a diff, it does not change the
    exit code, so a stale baseline on one machine cannot turn the gate red. The
    point is that "which block grew" is answered by the report instead of by
    bisecting a 40 KB JSON by hand.

Exit codes
    0 every class is inside budget
    1 at least one class is over its FAIL budget
    2 the pack could not be read
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT / "docs" / "AI_CONTEXT.json"
# Advisory growth baseline. Lives under out/ on purpose: per-machine, not committed,
# so a different clone's measurements never make the gate flaky.
BASELINE = ROOT / "out" / "context_baseline.json"
GROWTH_THRESHOLD = 0.05

WARN_KB = 32
FAIL_KB = 40
RED_LINE_KB = 64
# The unconditional set is loaded before the task is known, so it gets a
# tighter cap derived from the task budget, not picked by feel:
#   40 KB task budget - 12 KB skill body - 4 KB slack = 24 KB.
# If it exceeds that, a single task can no longer afford its own skill.
ALWAYS_WARN_KB = 20
ALWAYS_FAIL_KB = 24

# Per-block caps. The class budgets above police the *sum*, which tells nobody
# which block grew: when `always` finally goes red, the report says "you read too
# much" and no one knows what to delete. Each block that grows with feature count
# gets its own ceiling, sized from what it holds today plus about one feature of
# room. The first block to hit its ceiling is then the one that has to move down
# a layer (always -> on-demand index -> per-demo sidecar).
BLOCK_CAPS = {
    # (warn bytes, fail bytes); today's size in the comment
    "always_inject.platform": (3072, 4608),        # 2,348 B
    "always_inject.board": (8192, 10240),          # 6,965 B
    "on_demand_index.commands": (2560, 3584),      # 1,958 B
    # Passing this one is the trigger for the sidecar in the plan: demos go to
    # docs/context/demos/<slug>.json instead of growing the index forever.
    "on_demand_index.demos": (2048, 3072),         # 1,402 B
    # One entry per capability row, so it grows with the product, not with the
    # session. At the ceiling the answer is to split the table by domain
    # (screen/sound/services) rather than to drop the block.
    "on_demand_index.capabilities": (10240, 12288),  # 8,584 B
}

ALWAYS = [
    ("file", "AGENTS.md"),
    # What every session needs before it knows the task: who the board is,
    # how it is built, and the hard constraints. Pinmap and the AT golden
    # samples are deliberately *not* here - they only matter once the task is
    # known to be a hardware one, so they are charged to `hil` instead.
    ("pack", "always_inject.platform"),
    ("pack", "always_inject.board.identity"),
    ("pack", "always_inject.board.build"),
    ("pack", "always_inject.board.board_constraints"),
]

# One entry per task class the repo actually sees. Adding a class is cheap;
# growing one past budget requires deleting something else first.
CLASSES = {
    "nav": ("回答'东西在哪'", [
        ("file", "AGENTS.md"),
        ("pack", "always_inject.platform"),
        ("pack", "always_inject.board.identity"),
        ("pack", "on_demand_index.docs"),
    ]),
    "single": ("单点操作（编译/烧录/日志/AT）", [
        ("file", "AGENTS.md"),
        ("skill", "lsdk-flash"),
        ("pack", "always_inject.board.build"),
    ]),
    # docs/product/README.md is deliberately not charged: it is the page a
    # non-programmer reads, and the agent doing the work already has the same
    # workflow in the skill. Charging both counted the same instructions twice.
    "product": ("产品轨（不懂代码的想法）", [
        ("file", "AGENTS.md"),
        ("skill", "lsdk-idea"),
    ]),
    "feature": ("新增功能（demo/AT 命令/开关）", [
        ("file", "AGENTS.md"),
        ("skill", "lsdk-new-feature"),
        ("pack", "always_inject.board.build"),
        ("file", ".agents/AGENT_CONTRACT.md"),
    ]),
    "hil": ("硬件在环验证", [
        ("file", "AGENTS.md"),
        ("skill", "lsdk-flash"),
        ("pack", "always_inject.board.golden_samples"),
    ]),
}


def read_pack():
    if not PACK.is_file():
        print("找不到 %s；先跑 python .agents/tools/contextpack/gen_context.py --all" % PACK, file=sys.stderr)
        raise SystemExit(2)
    with PACK.open(encoding="utf-8") as handle:
        return json.load(handle)


def pick(pack, dotted):
    node = pack
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            raise KeyError(dotted)
        node = node[key]
    return node


def measure(pack, items):
    rows = []
    total = 0
    for kind, value in items:
        if kind == "pack":
            try:
                size = len(json.dumps(pick(pack, value), ensure_ascii=False).encode("utf-8"))
            except KeyError:
                size = 0
            label = "AI_CONTEXT.json:" + value
        elif kind == "skill":
            path = ROOT / ".agents" / "skills" / value / "SKILL.md"
            size = path.stat().st_size if path.is_file() else 0
            label = ".agents/skills/%s/SKILL.md" % value
        else:
            path = ROOT / value
            size = path.stat().st_size if path.is_file() else 0
            label = value
        rows.append((label, size))
        total += size
    return total, rows


def kb(n):
    return n / 1024.0


def judge(total, warn_kb, fail_kb):
    if kb(total) > fail_kb:
        return "FAIL"
    if kb(total) > warn_kb:
        return "WARN"
    return "OK"


def measure_blocks(pack):
    """Size every capped block; a missing block is a bug, not a zero."""
    rows = []
    for dotted, (warn, fail) in BLOCK_CAPS.items():
        try:
            size = len(json.dumps(pick(pack, dotted), ensure_ascii=False).encode("utf-8"))
        except KeyError:
            size = -1
        if size < 0:
            rows.append((dotted, 0, warn, fail, "MISSING"))
        elif size > fail:
            rows.append((dotted, size, warn, fail, "FAIL"))
        elif size > warn:
            rows.append((dotted, size, warn, fail, "WARN"))
        else:
            rows.append((dotted, size, warn, fail, "OK"))
    return rows


def load_baseline(path=BASELINE):
    """{block: bytes} from a recorded baseline, or {} when none / unreadable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    blocks = data.get("blocks") if isinstance(data, dict) else None
    return blocks if isinstance(blocks, dict) else {}


def write_baseline(blocks, path=BASELINE):
    """Record current block sizes. Advisory input; never read by a gate's verdict."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(
        {"schema": "lsdk-context-baseline/1",
         "blocks": {dotted: size for dotted, size, _w, _f, _st in blocks}},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def growth_notes(blocks, baseline, threshold=GROWTH_THRESHOLD):
    """Blocks that grew past `threshold` since the baseline, biggest first."""
    notes = []
    for dotted, size, _warn, _fail, _status in blocks:
        old = baseline.get(dotted)
        if not isinstance(old, int) or old <= 0:
            continue
        delta = size - old
        if delta > 0 and delta > old * threshold:
            notes.append((dotted, old, size, delta))
    return sorted(notes, key=lambda note: -note[3])


def report(explain=None):
    pack = read_pack()
    out = {"always": {}, "classes": {}, "budgets": {"warn_kb": WARN_KB, "fail_kb": FAIL_KB,
                                                    "red_line_kb": RED_LINE_KB},
           "red_lines": []}
    worst = 0
    total, rows = measure(pack, ALWAYS)
    status = judge(total, ALWAYS_WARN_KB, ALWAYS_FAIL_KB)
    out["always"] = {"bytes": total, "status": status, "items": rows,
                     "budget_kb": [ALWAYS_WARN_KB, ALWAYS_FAIL_KB]}
    if status == "FAIL":
        worst = 1

    for name, (desc, items) in CLASSES.items():
        total, rows = measure(pack, items)
        status = judge(total, WARN_KB, FAIL_KB)
        out["classes"][name] = {"desc": desc, "bytes": total, "status": status,
                                "items": rows}
        if status == "FAIL":
            worst = 1

    blocks = measure_blocks(pack)
    out["blocks"] = [{"path": p, "bytes": b, "warn": w, "fail": f, "status": st}
                     for p, b, w, f, st in blocks]
    if any(st in ("FAIL", "MISSING") for _, _, _, _, st in blocks):
        worst = 1

    # Single-document red line: a doc an agent may be told to read must stay
    # under RED_LINE_KB on its own, no matter which class pulled it in.
    for label, size in [r for node in out["classes"].values() for r in node["items"]] + \
                       out["always"]["items"]:
        if size > RED_LINE_KB * 1024 and label not in out["red_lines"]:
            out["red_lines"].append(label)
            worst = 1

    if explain:
        node = out["always"] if explain == "always" else out["classes"].get(explain)
        if not node:
            print("未知任务类：%s（可选：always/%s）" % (explain, "/".join(CLASSES)), file=sys.stderr)
            return 1
        print("%s  %d B (%.1f KB)" % (explain, node["bytes"], kb(node["bytes"])))
        for label, size in sorted(node["items"], key=lambda r: -r[1]):
            print("  %7d B  %5.1f%%  %s" % (size, 100.0 * size / max(node["bytes"], 1), label))
        return 0

    print("%-28s %9s %8s  %s" % ("class", "bytes", "~tokens", "status"))
    for label, node in [("always (loaded before the task)", out["always"])] + \
                       [("%s - %s" % (k, v["desc"]), v) for k, v in out["classes"].items()]:
        line = "%-28s %9d %8d  %s" % (label[:28], node["bytes"], node["bytes"] // 3, node["status"])
        if node is out["always"]:
            line += "  (budget %d/%d KB)" % tuple(node["budget_kb"])
        print(line)
    print("--")
    print("%-32s %9s %8s  %s" % ("block (each has its own cap)", "bytes", "cap", "status"))
    for dotted, size, warn, fail, status in blocks:
        print("%-32s %9d %8d  %s" % (dotted[:32], size, fail, status))
    print("--")
    print("预算：任务类 %d KB 警告 / %d KB 失败（红线 %d KB）；常驻集 %d / %d KB"
          % (WARN_KB, FAIL_KB, RED_LINE_KB, ALWAYS_WARN_KB, ALWAYS_FAIL_KB))
    for dotted, size, warn, fail, status in blocks:
        if status == "FAIL":
            print("块超限：%s 已 %d B（上限 %d B）——按计划下沉一层，不要只删几个字"
                  % (dotted, size, fail))
        elif status == "MISSING":
            print("块缺失：%s 在 pack 里找不到" % dotted)
    # Advisory only: a recorded baseline explains growth, it never changes the verdict.
    baseline = load_baseline()
    if baseline:
        notes = growth_notes(blocks, baseline)
        print("--")
        if notes:
            print("增长归因（相对 out/context_baseline.json，>%d%% 才列出；仅提示，不改结论）："
                  % int(GROWTH_THRESHOLD * 100))
            for dotted, old, size, delta in notes:
                print("  %-32s +%d B  (%d -> %d)" % (dotted, delta, old, size))
        else:
            print("增长归因：相对基线无明显增长（out/context_baseline.json）")
    for label in out["red_lines"]:
        print("红线：%s 超过 %d KB，单文档必须拆分" % (label, RED_LINE_KB))
    print("结果：%s" % ("FAIL" if worst else "PASS"))
    return worst


def main(argv=None):
    parser = argparse.ArgumentParser(description="按任务类核算上下文预算")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--explain", metavar="CLASS", help="展开某一类的构成（always/nav/single/product/feature/hil）")
    parser.add_argument("--write-baseline", action="store_true",
                        help="把当前各块字节数记到 out/context_baseline.json（不入库，advisory）")
    args = parser.parse_args(argv)
    if args.write_baseline:
        pack = read_pack()
        target = write_baseline(measure_blocks(pack))
        print("[context] baseline written to %s (%d blocks)"
              % (target.relative_to(ROOT), len(BLOCK_CAPS)))
        return 0
    if args.json:
        pack = read_pack()
        data = {"always": {}, "classes": {}, "blocks": [
            {"path": p, "bytes": n, "warn": w, "fail": f, "status": st}
            for p, n, w, f, st in measure_blocks(pack)]}
        total, rows = measure(pack, ALWAYS)
        data["always"] = {"bytes": total, "status": judge(total, ALWAYS_WARN_KB, ALWAYS_FAIL_KB), "items": rows}
        for name, (desc, items) in CLASSES.items():
            total, rows = measure(pack, items)
            data["classes"][name] = {"desc": desc, "bytes": total,
                                     "status": judge(total, WARN_KB, FAIL_KB), "items": rows}
        print(json.dumps(data, ensure_ascii=False, indent=2))
        statuses = [v["status"] for v in [data["always"]] + list(data["classes"].values())]
        statuses += [blk["status"] for blk in data["blocks"]]
        return 1 if any(st in ("FAIL", "MISSING") for st in statuses) else 0
    return report(args.explain)


if __name__ == "__main__":
    sys.exit(main())
