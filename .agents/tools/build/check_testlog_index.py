#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""证据索引门：testlog 目录与 README 必须一一对应。

为什么需要
    `examples/L_CT4IT02_1698W/tests/testlog/` 里有 31 份真机日志，文件名是
    「日期_主题_结论」。没有索引时，下一次排查只能靠猜文件名；有了索引但不同步，
    索引就会指向已经被删掉的日志——两种都是"证据在，但用不上"。

规则（双向）
    * 目录里的每个 `.txt` / `.log` 必须在 README 中被点名；
    * README 里提到的每个 `*.txt` / `*.log` 必须真的存在。

用法：
    python .agents/tools/build/check_testlog_index.py
    python .agents/tools/build/check_testlog_index.py --json

退出码：0 一致；1 不一致；2 用法/IO 错误。
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTLOG = ROOT / "docs" / "internal" / "examples" / "L_CT4IT02_1698W" / "tests" / "testlog"
README = TESTLOG / "README.md"
SUFFIXES = (".txt", ".log")
NAME_RE = re.compile(r"[0-9A-Za-z_.\-]+\.(?:txt|log)")


def index_files():
    if not TESTLOG.is_dir():
        return []
    return sorted(p.name for p in TESTLOG.iterdir()
                  if p.is_file() and p.suffix.lower() in SUFFIXES)


def check():
    """(missing, stale) — files not mentioned, and mentions not on disk."""
    files = index_files()
    if not README.is_file():
        return files, ["README.md 不存在"]
    text = README.read_text(encoding="utf-8")
    missing = [name for name in files if name not in text]
    stale = sorted({name for name in NAME_RE.findall(text)
                    if name not in set(files)})
    return missing, stale


def main(argv=None):
    parser = argparse.ArgumentParser(description="testlog 索引一致性检查")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        missing, stale = check()
    except OSError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"missing": missing, "stale": stale},
                         ensure_ascii=False, indent=2))
    else:
        for name in missing:
            print("[FAIL] 未登记：%s" % name)
        for name in stale:
            print("[FAIL] 索引指向不存在的文件：%s" % name)
        print("--")
        print("日志 %d 份｜未登记 %d｜失效条目 %d"
              % (len(index_files()), len(missing), len(stale)))

    return 1 if (missing or stale) else 0


if __name__ == "__main__":
    sys.exit(main())
