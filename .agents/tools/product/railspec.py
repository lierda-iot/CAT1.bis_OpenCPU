#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared text rules for the product rail: intent card, acceptance sheet, status card.

The product rail serves people who do not write code. Its three artifacts are
plain Markdown on purpose - a non-programmer can read, fill and diff them - so
the only machine-checkable part is their *shape and wording*. That is what this
module provides:

  * section splitting that ignores template hints (HTML comments and "> " lines),
  * "is this answer actually filled in" (placeholders are not answers),
  * the term-leak dictionary (technical words a user should not have to know),
  * the repo red lines that apply to every artifact we ask a human to write:
    no absolute paths, no hard-coded COM numbers.

Why one module
    The plan (V4 §3.3 C12) rejects "each checker grows its own regexes". Until
    `.agents/tools/lsdk_paths.py` lands, this file is the single implementation
    for the whole product rail: intent_card.py, acceptance.py and statuscard.py
    all import from here and never compile their own path pattern.

Scope
    Pure standard library, no I/O beyond reading the file it is given and the
    board `config` when an intent card names a build switch. No hardware.
"""
import io
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # .agents/tools/product/railspec.py -> repo root
BOARD_CONFIG = ROOT / "examples/L_CT4IT02_1698W/config"

# --- red lines (AGENTS.md) -------------------------------------------------
# A drive-letter path. The negative lookahead keeps UNC (`\\\\host\\share`) and
# already-escaped text out of the match; `python`/`COMx` placeholders pass.
ABS_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/](?![\\/])")
# fixed COM numbers are machine-specific; COMx is the documented placeholder.
FIXED_COM_RE = re.compile(r"\bCOM(?!x\b)\d+\b", re.IGNORECASE)

# --- template noise --------------------------------------------------------
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_PLACEHOLDER_RE = re.compile(r"^(?:<[^>]*>|\.\.\.|…|todo|tbd)$", re.IGNORECASE)

# --- intent card vocabulary ------------------------------------------------
OBSERVABLE_VERBS = (
    "看到", "看见", "显示", "出现", "亮", "闪烁", "听到", "声音", "变化",
    "翻页", "自动", "持续", "停留", "震动", "熄灭", "切换到", "进入", "打印",
)
VAGUE_ONLY = ("正常", "流畅", "稳定", "好用", "合理", "没问题", "可以",
              "运行", "感觉", "很", "都", "也", "挺", "不卡", "快", "不错")

# Words that mean the user is making a technical decision for the assistant.
# Warning only: knowing these words is not a defect, letting the user carry the
# decision is.
TERM_LEAK = (
    (re.compile(r"\bMODEMPKG\b|\bMODEM\b(?!\s*是)"), "MODEM/MODEMPKG", "板子型号与底包由仓库和丝印决定"),
    (re.compile(r"\bbinpkg\b|\bbin\b(?=\s*文件)"), "binpkg", "产物打包方式由工具决定"),
    (re.compile(r"(?:^|\s)-D\s*[A-Z]"), "-D 编译宏", "编译宏由开关表推导"),
    (re.compile(r"\bexit\s*code\b|\b退出码\b"), "exit code", "退出码由 agent 读，用户只需结论"),
    (re.compile(r"\bGATES?\b|\bcheck_all\b"), "GATES/check_all", "门禁名对用户没有意义"),
    (re.compile(r"\bmake\b\s+[A-Za-z]"), "make 命令", "构建命令由 agent 执行"),
    (re.compile(r"\bCOM\d", re.IGNORECASE), "固定串口号", "端口按描述识别，不写死"),
)

SWITCH_RE = re.compile(r"\b((?:APP|HWDEMO)_[A-Z0-9_]+_EN)\b")
ASSET_RE = re.compile(
    r"(?<![\w/])((?:[\w.-]+/)*[\w.-]+\.(?:png|jpg|jpeg|bmp|gif|ppm|rgb565|ttf|otf|wav|mp3))\b",
    re.IGNORECASE,
)

DECLARED_LATER = ("后补", "稍后", "待提供", "还没")

# "No asset needed" is a decision, not a missing answer: a progress bar made of
# colour blocks and the existing font must not be pushed into naming a file.
# Deliberately excludes a bare "没有素材" - that is usually a gap, which the
# WARN about falling back to repo defaults already covers.
NO_ASSET = ("不需要素材", "不用素材", "不要素材", "无素材", "色块",
            "不要图", "不用图", "只用文字")

MAX_CARD_BYTES = 8192


class RailError(Exception):
    """A usage or input problem (exit code 2), not a validation failure."""


def read_text(path):
    p = Path(path)
    if not p.is_file():
        raise RailError("找不到文件：%s" % path)
    try:
        with io.open(p, encoding="utf-8") as handle:
            text = handle.read()
    except UnicodeDecodeError:
        raise RailError("文件不是 UTF-8：%s（请用 UTF-8 保存）" % path)
    if len(text.encode("utf-8")) > MAX_CARD_BYTES:
        raise RailError("文件超过 %d 字节，请精简：%s" % (MAX_CARD_BYTES, path))
    return text


def strip_noise(text):
    """Drop HTML comments and blockquote hint lines, keep everything else.

    The templates explain themselves in "> " lines. Without this, a brand-new
    blank card would look "filled" because the hints are text.
    """
    text = _COMMENT_RE.sub("", text)
    kept = []
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            continue
        kept.append(line)
    return "\n".join(kept)


def split_sections(text, keys):
    """Return {key: body} for "## <key> ..." headings, in file order.

    `keys` maps a normalized key to the prefix that starts it, e.g.
    {"Q1": "Q1", "NOT": "明确不做"}. A heading matches when its text starts with
    the prefix (so "## Q1 用户一开机看到什么" matches key "Q1").
    """
    sections = {}
    current = None
    buffer = []
    for line in strip_noise(text).splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            matched = None
            for key, prefix in keys.items():
                if heading.startswith(prefix):
                    matched = key
                    break
            if current is not None:
                sections[current] = "\n".join(buffer).strip()
            current = matched
            buffer = []
            continue
        if current is not None:
            buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer).strip()
    return sections


def is_filled(body):
    """True when the section carries an answer rather than a placeholder."""
    if not body:
        return False
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith(">"):
            continue
        line = line.lstrip("-*").strip()
        if not line:
            continue
        if _PLACEHOLDER_RE.match(line):
            continue
        if len(line) >= 2:
            return True
    return False


def red_lines(body, where):
    """Return FAIL items for absolute paths and hard-coded COM numbers."""
    items = []
    for match in ABS_PATH_RE.finditer(body):
        items.append((where, "FAIL", "出现绝对路径 %r；请写仓库内相对路径" % match.group(0)))
    for match in FIXED_COM_RE.finditer(body):
        items.append((where, "FAIL", "出现固定串口号 %r；请写 COMx" % match.group(0)))
    return items


def term_leaks(body, where):
    """Return WARN items for technical words a user should not need."""
    items = []
    seen = set()
    for pattern, label, hint in TERM_LEAK:
        if pattern.search(body) and label not in seen:
            seen.add(label)
            items.append((where, "WARN", "提到 %s —— %s，交给 AI 决定即可" % (label, hint)))
    return items


def observable(answer):
    """True when the sentence describes something the user can see or hear."""
    return any(verb in answer for verb in OBSERVABLE_VERBS)


def vague_only(answer):
    stripped = answer
    for verb in OBSERVABLE_VERBS:
        stripped = stripped.replace(verb, "")
    for word in VAGUE_ONLY:
        stripped = stripped.replace(word, "")
    return not stripped.strip(" ，。、；：,.;:\t-")


def cjk_len(text):
    return sum(1 for ch in strip_noise(text) if "\u4e00" <= ch <= "\u9fff")


def known_switches():
    """Build switches declared by the board config (`NAME ?= n` lines)."""
    names = set()
    if not BOARD_CONFIG.is_file():
        return names
    for line in io.open(BOARD_CONFIG, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"([A-Z][A-Z0-9_]*)\s*[?:+]?=", line)
        if match:
            names.add(match.group(1))
    return names


def check_switches(body, where):
    """Every APP_*/HWDEMO_* switch named in the card must exist in config."""
    items = []
    if not BOARD_CONFIG.is_file():
        return [("config", "WARN", "未找到板级 config，跳过开关校验")]
    known = known_switches()
    for name in sorted(set(SWITCH_RE.findall(body))):
        if name not in known:
            items.append((where, "FAIL", "开关 %s 在板级 config 里不存在（是不是记错了）" % name))
    return items


def check_assets(body, where):
    """Asset paths in the card must exist, unless the card says "后补"."""
    items = []
    if any(word in body for word in DECLARED_LATER):
        return items
    for raw in sorted(set(ASSET_RE.findall(body))):
        candidate = (ROOT / raw).resolve()
        if not candidate.is_file():
            items.append((where, "FAIL", "素材不存在：%s（不想现在给就写「后补」）" % raw))
    return items


def summarize(items):
    """(fails, warns) from an item list of (where, status, detail)."""
    fails = [i for i in items if i[1] == "FAIL"]
    warns = [i for i in items if i[1] == "WARN"]
    return fails, warns


def dump_report(name, path, items, extra=None):
    """The JSON envelope every product-rail tool returns."""
    fails, warns = summarize(items)
    output = {
        "artifact": name,
        "path": str(path).replace("\\", "/"),
        "verdict": "FAIL" if fails else "PASS",
        "items": [{"where": w, "status": s, "detail": d} for w, s, d in items],
        "fails": len(fails),
        "warnings": len(warns),
    }
    if extra:
        output.update(extra)
    return {"ok": not fails, "output": output}
