#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read one section of the machine-readable context pack instead of the whole file.

Why this exists
    `docs/AI_CONTEXT.json` is ~20 KB. An agent that loads it whole spends that
    budget on every task, including tasks that only need the board block. This
    tool is the cheap door: `ctx.py board` prints the 8 KB you usually need,
    `ctx.py --list` prints a 15-line map, and the whole file stays available for
    the rare case that actually needs it.

    The pack also stopped storing every demo's `.c` list (it cost 5 KB and had
    no reader); `ctx.py demo <name>` expands it on demand from the tree, so no
    information is lost - it just stopped being paid for up front.

Usage
    python .agents/tools/contextpack/ctx.py                  # section map + sizes
    python .agents/tools/contextpack/ctx.py board            # board block (JSON)
    python .agents/tools/contextpack/ctx.py platform
    python .agents/tools/contextpack/ctx.py demos
    python .agents/tools/contextpack/ctx.py demo demo_battery
    python .agents/tools/contextpack/ctx.py build|commands|identity|golden|skills|specs|docs
    python .agents/tools/contextpack/ctx.py --json board     # same, but always JSON

Exit codes
    0 printed        1 unknown section / missing pack        2 file could not be parsed
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]  # .agents/tools/contextpack/ctx.py -> repo root
PACK = ROOT / "docs" / "AI_CONTEXT.json"

SECTIONS = {
    "board": ("always_inject", "board"),
    "platform": ("always_inject", "platform"),
    "build": ("always_inject", "board", "build"),
    "switches": ("always_inject", "board", "switches"),
    "commands": ("on_demand_index", "commands"),
    "identity": ("always_inject", "board", "identity"),
    "golden": ("always_inject", "board", "golden_samples"),
    "pinmap": ("always_inject", "board", "pinmap"),
    "demos": ("on_demand_index", "demos"),
    "specs": ("on_demand_index", "specs"),
    "skills": ("on_demand_index", "skills"),
    "docs": ("on_demand_index", "docs"),
    "capabilities": ("on_demand_index", "capabilities"),
    "limits": ("on_demand_index", "limits"),
    "catalog": None,   # separate generated file; handled in main()
}


def load():
    if not PACK.is_file():
        print("找不到 %s；先跑 python .agents/tools/contextpack/gen_context.py --all" % PACK, file=sys.stderr)
        raise SystemExit(1)
    with PACK.open(encoding="utf-8") as handle:
        return json.load(handle)


def pick(pack, path):
    node = pack
    for key in path:
        if not isinstance(node, dict) or key not in node:
            raise KeyError(".".join(path))
        node = node[key]
    return node


def size_of(node):
    return len(json.dumps(node, ensure_ascii=False).encode("utf-8"))


def show_map(pack):
    on_disk = PACK.stat().st_size
    print("docs/AI_CONTEXT.json  %d B on disk  (schema %s)"
          % (on_disk, pack.get("schema_version", "?")))
    print("%-10s %8s  %s" % ("section", "bytes", "path"))
    for name, path in SECTIONS.items():
        if path is None:
            continue
        try:
            node = pick(pack, path)
        except KeyError:
            continue
        print("%-10s %8d  %s" % (name, size_of(node), ".".join(path)))
    print("\n读一块就够时用：python .agents/tools/contextpack/ctx.py board")
    print("要清单不要内容时用：python .agents/tools/contextpack/ctx.py demos")
    print("看预算与构成：python .agents/tools/contextpack/context_cost.py --explain board")


def expand_demo(pack, name):
    demos = pick(pack, ("on_demand_index", "demos"))
    folder = ROOT / demos.get("dir", "") / name
    if not folder.is_dir():
        print("没有这个 demo：%s" % name, file=sys.stderr)
        print("可选：%s" % " ".join(d["name"] for d in demos.get("demos", [])), file=sys.stderr)
        return 1
    files = sorted(str(p.relative_to(ROOT)).replace("\\", "/") for p in folder.rglob("*.c"))
    print(json.dumps({"name": name, "dir": str(folder.relative_to(ROOT)).replace("\\", "/"),
                      "c_files": files}, ensure_ascii=False, indent=2))
    return 0


def show_capabilities(pack, brief=False, wanted=None, unsupported=False):
    """Capabilities are asked for, so they get a cheap answer form.

    The block is ~9 KB of JSON. An agent with one question ("can this board show
    a photo?") should not pay for the other twenty-six rows, so this prints one
    line per capability, or a single entry when asked for by id.  The limits
    table (what the board cannot do, or only by degrading) is separate: ask for
    it before promising a requirement.
    """
    block = pick(pack, SECTIONS["capabilities"])
    entries = block.get("entries", [])
    if unsupported:
        limits = pick(pack, SECTIONS["limits"]).get("limits", [])
        if not limits:
            print("没有 limits 数据（先重生成：python .agents/tools/contextpack/gen_context.py --all）",
                  file=sys.stderr)
            return 1
        if wanted:
            for limit in limits:
                if limit.get("id") == wanted:
                    print(json.dumps(limit, ensure_ascii=False, indent=2))
                    return 0
            print("没有这条限制：%s" % wanted, file=sys.stderr)
            return 1
        for limit in limits:
            print("%-8s %-34s %s  [%s]" % (limit.get("id", "?"),
                                           limit.get("what", ""),
                                           limit.get("current", ""),
                                           limit.get("source") or "-"))
        print("\n%d 条做不到/只能降级；依据在 docs/product/capabilities.md §9" % len(limits))
        return 0
    if wanted:
        for entry in entries:
            if entry.get("id") == wanted:
                print(json.dumps(entry, ensure_ascii=False, indent=2))
                return 0
        print("没有这个能力：%s" % wanted, file=sys.stderr)
        print("可选：%s" % " ".join(e.get("id", "?") for e in entries),
              file=sys.stderr)
        return 1
    if not brief:
        print(json.dumps(block, ensure_ascii=False, indent=2))
        return 0
    print("%-24s %-34s %-8s %s" % ("id", "switch", "grade", "what"))
    for entry in entries:
        switches = ",".join(entry.get("switches") or []) or "-"
        print("%-24s %-34s %-8s %s" % (entry.get("id", "?"), switches,
                                      entry.get("grade", "?"),
                                      entry.get("what", "")[:48]))
    print("\n%d 条；详情用：python .agents/tools/contextpack/ctx.py capabilities --id <id>"
          % len(entries))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="按块读取机读上下文包")
    parser.add_argument("section", nargs="?", help="board/platform/build/commands/identity/golden/"
                                                  "pinmap/demos/specs/skills/docs/capabilities/catalog/demo")
    parser.add_argument("name", nargs="?", help="配合 demo 使用：demo 名")
    parser.add_argument("--json", action="store_true", help="总是输出 JSON")
    parser.add_argument("--brief", action="store_true",
                        help="capabilities：一行一条，别整块吞")
    parser.add_argument("--unsupported", action="store_true",
                        help="capabilities：只看做不到/只能降级项")
    parser.add_argument("--id", help="capabilities：只看这一条")
    args = parser.parse_args(argv)

    try:
        pack = load()
    except json.JSONDecodeError as exc:
        print("pack 不是合法 JSON：%s" % exc, file=sys.stderr)
        return 2

    if not args.section:
        show_map(pack)
        return 0
    if args.section == "capabilities" and not args.json:
        return show_capabilities(pack, args.brief, args.id, args.unsupported)
    if args.section == "demo":
        if not args.name:
            parser.error("demo 需要名字，例：ctx.py demo demo_battery")
        return expand_demo(pack, args.name)
    if args.section == "catalog":
        target = ROOT / "docs" / "generated" / "BLOCKS.json"
        if not target.is_file():
            print("找不到 %s；先跑 python .agents/tools/catalog/catalog.py --write" % target, file=sys.stderr)
            return 1
        data = json.loads(target.read_text(encoding="utf-8"))
        if args.id:
            for block in data.get("blocks", []):
                if block.get("id") == args.id:
                    print(json.dumps(block, ensure_ascii=False, indent=2))
                    return 0
            print("没有这个块：%s" % args.id, file=sys.stderr)
            return 1
        if args.brief:
            for block in data.get("blocks", []):
                print("%-28s %-10s %-34s %s" % (block.get("id", "?"), block.get("kind", "?"),
                                                ",".join(block.get("switches") or []) or "-",
                                                block.get("what", "")))
            return 0
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    if args.section not in SECTIONS:
        print("未知 section：%s（可选：%s）" % (args.section, "/".join(SECTIONS)), file=sys.stderr)
        return 1
    try:
        node = pick(pack, SECTIONS[args.section])
    except KeyError as exc:
        print("pack 里没有 %s（生成器版本与文档不一致）" % exc, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(node, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(node, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
