#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根布局门：仓库根只放"入口 + 源码 + 资产目录"，产物别混进来。

为什么需要
    根目录是最容易被临时命令污染的地方（`MODEM=NT26F9D0/` 这种把参数当路径
    建出来的空目录、`gccout*/`、`dist/`、随手放的图片）。它们不该进索引，
    但一旦被跟踪，就会出现在每次 clone、每次评审和每个 AI 的目录列表里。
    本门只查**已跟踪**的路径：本机未跟踪的产物由 `.gitignore` 负责。

白名单
    允许的根目录与根文件在 ALLOWED 里；LEGACY 是已知历史遗留，先报不判红，
    谁清理谁把条目从这里删掉。

用法：
    python .agents/tools/infra/check_root_layout.py
    python .agents/tools/infra/check_root_layout.py --json

退出码：0 通过；1 有未登记根条目；2 用法/IO 错误。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

ALLOWED = {
    # 源码与资产目录
    "components", "config", "docs", "examples", "rules", "tools",
    # AI 与编辑器入口、CI
    ".agents", ".codegraph", ".cursor", ".github",
    # 根文件
    ".gitattributes", ".gitignore", "AGENTS.md", "CLAUDE.md", "GEMINI.md",
    "LICENSE", "Makefile", "README.md", "README_ZH.md", "release.json",
    "build.bat",
}

LEGACY = {
    "mp3.png": "来源不明、全仓无引用；待确认归属后移入 .agents/tools/assets 或删除",
}


def tracked_root_entries():
    raw = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT,
                         capture_output=True, check=True).stdout
    names = set()
    for entry in raw.decode("utf-8", "replace").split("\0"):
        if entry:
            names.add(entry.split("/", 1)[0])
    return sorted(names)


def check(entries):
    """(unknown, legacy_present) for the given root entry names."""
    unknown = [name for name in entries if name not in ALLOWED]
    legacy = [name for name in unknown if name in LEGACY]
    unknown = [name for name in unknown if name not in LEGACY]
    return unknown, legacy


def main(argv=None):
    parser = argparse.ArgumentParser(description="根目录布局检查")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        entries = tracked_root_entries()
    except (OSError, subprocess.CalledProcessError) as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    unknown, legacy = check(entries)

    if args.json:
        print(json.dumps({"unknown": unknown, "legacy": legacy},
                         ensure_ascii=False, indent=2))
    else:
        for name in unknown:
            print("[FAIL] 根目录出现未登记条目：%s" % name)
        for name in legacy:
            print("[INFO] 历史遗留（先不判红）：%s — %s" % (name, LEGACY[name]))
        print("--")
        print("根条目 %d 个｜未登记 %d｜遗留 %d"
              % (len(entries), len(unknown), len(legacy)))

    return 1 if unknown else 0


if __name__ == "__main__":
    sys.exit(main())
