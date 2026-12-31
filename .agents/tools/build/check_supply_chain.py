#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""供应链门：workflow 钉扎 + 密钥模式扫描。

两条规则，两种严重度（遵循本仓「只有当前干净的门才 FAIL」的纪律）：

  * workflow 的 `uses:` 没有钉到 40 位 commit SHA  -> WARN
    基线里还有 2 条浮动 tag（checkout@v4 / setup-python@v5）。钉扎必须用
    **核对过的** SHA；猜一个 40 位十六进制比留着 tag 更危险，所以本门只报，
    不替你填。
  * 跟踪文件里出现疑似密钥/令牌                         -> FAIL
    基线是干净的，所以这项现在就 FAIL。

用法：
    python .agents/tools/build/check_supply_chain.py
    python .agents/tools/build/check_supply_chain.py --strict    # WARN 也算失败
    python .agents/tools/build/check_supply_chain.py --json

退出码：0 无 FAIL；1 有 FAIL（或 --strict 下有 WARN）；2 用法/IO 错误。
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_DIR = ROOT / ".github" / "workflows"

USES_RE = re.compile(r"^\s*-?\s*uses:\s*['\"]?([^'\"\s#]+)")
FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

SECRET_PATTERNS = {
    "GitHub token": re.compile(r"(?:ghp_|github_pat_)[A-Za-z0-9_]{20,}"),
    "AWS access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
}

# 生成物、vendor 解压结果与本地内部计划不进扫描：它们要么不是文本，
# 要么是每台机器重新生成的，扫描只会带来噪音。
SKIP_DIR_PARTS = {".git", "out", "dist", "__pycache__", ".pytest_cache"}
SKIP_PREFIXES = (
    "tools/toolchain/",
    "tools/flashtools/FlashToolCLI_",
    "docs/internal/",
    # Vendored upstream: its test keys and fake credentials are part of the
    # release we imported, not something this repository authored. Scanning it
    # only produces noise that trains people to ignore the gate.
    "components/thirdparty/",
)
# First-party files that intentionally contain a sample certificate. Each entry
# needs a reason; if the reason stops being true, delete the entry.
ALLOW_HITS = {
    "examples/demo/src/demo_http.c": "演示用自签证书，不是真实凭据",
    "examples/demo/src/demo_ssl2.c": "演示用自签证书，不是真实凭据",
}
MAX_BYTES = 2 * 1024 * 1024


def is_pinned(ref):
    """`owner/repo@<40 hex>` is the only accepted form."""
    if "@" not in ref:
        return False
    return bool(FULL_SHA_RE.fullmatch(ref.rsplit("@", 1)[1]))


def scan_workflows():
    """[(path, line, level, detail)] for every `uses:` in the workflow dir."""
    issues = []
    if not WORKFLOW_DIR.is_dir():
        return issues
    for path in sorted(WORKFLOW_DIR.glob("*.y*ml")):
        rel = path.relative_to(ROOT).as_posix()
        for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1):
            match = USES_RE.match(line)
            if not match:
                continue
            ref = match.group(1)
            if ref.startswith("./"):
                continue
            if ref.startswith("docker://"):
                if "@sha256:" not in ref:
                    issues.append((rel, number, "WARN",
                                   "docker action 未用 digest 钉扎：%s" % ref))
                continue
            if not is_pinned(ref):
                issues.append((rel, number, "WARN",
                               "action 未钉到 40 位 commit SHA：%s" % ref))
    return issues


def tracked_files():
    raw = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT,
                         capture_output=True, check=True).stdout
    return [name for name in raw.decode("utf-8", "replace").split("\0") if name]


def scan_secrets(paths=None):
    """[(path, line, level, detail)] for secret-like strings in tracked files."""
    hits = []
    for rel in paths if paths is not None else tracked_files():
        if any(part in rel.split("/") for part in SKIP_DIR_PARTS):
            continue
        if rel.startswith(SKIP_PREFIXES):
            continue
        if rel in ALLOW_HITS:
            continue
        path = ROOT / rel
        try:
            if not path.is_file() or path.stat().st_size > MAX_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for label, pattern in SECRET_PATTERNS.items():
            match = pattern.search(text)
            if match:
                line = text.count("\n", 0, match.start()) + 1
                hits.append((rel, line, "FAIL", "疑似 %s" % label))
    return hits


def main(argv=None):
    parser = argparse.ArgumentParser(description="供应链检查：action 钉扎 + 密钥模式")
    parser.add_argument("--strict", action="store_true", help="WARN 也算失败")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        issues = scan_workflows() + scan_secrets()
    except (OSError, subprocess.CalledProcessError) as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    fails = [item for item in issues if item[2] == "FAIL"]
    warns = [item for item in issues if item[2] == "WARN"]

    if args.json:
        print(json.dumps({
            "fail": [{"file": f, "line": n, "detail": d} for f, n, _, d in fails],
            "warn": [{"file": f, "line": n, "detail": d} for f, n, _, d in warns],
        }, ensure_ascii=False, indent=2))
    else:
        for path, number, level, detail in issues:
            print("[%s] %s:%d %s" % (level, path, number, detail))
        print("--")
        print("workflows：%d 条未钉扎（WARN）｜密钥模式：%d 处（FAIL）"
              % (len(warns), len(fails)))

    if fails:
        return 1
    if args.strict and warns:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
