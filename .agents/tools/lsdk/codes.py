#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One vocabulary for "can this page be seen on the host, and if not, why not".

The probe writes five statuses; the answers people need are five words. Keeping the
mapping in one module is what makes a new probe status a gate failure instead of an
`unknown` that quietly spreads through every answer.

    links       -> runs         能链上、能出帧
    missing     -> needs_shim   缺 shim 符号（宿主没有的硬件调用）
    no-compile  -> no_compile   固件代码在宿主工具链下编不过
    too-big     -> too_big      内存装不下
    collides    -> collides     与别的页抢同一块资源

`unknown` is not in the probe: it is what a missing or unrecognised status becomes,
and it is intentionally not a synonym for "fine".
"""

from __future__ import annotations

from . import redact

STATUS_CODE = {
    "links": "runs",
    "missing": "needs_shim",
    "no-compile": "no_compile",
    "too-big": "too_big",
    "collides": "collides",
}

CODE_MEANING = {
    "runs": "能链上、能出帧",
    "needs_shim": "缺 shim 符号（宿主没有的硬件调用）",
    "no_compile": "固件代码在宿主工具链下编不过",
    "too_big": "内存装不下",
    "collides": "与别的页抢同一块资源",
    "unknown": "探针没给结论",
}

# The refusals that make a page impossible on the host *as it is*, as opposed to a page
# nobody has wired yet. `needs_shim` is a to-do; `too_big` and `collides` are facts.
HARD_CODES = ("too_big", "collides")
SOFT_CODES = ("needs_shim", "no_compile")


def refusal(entry: dict) -> dict:
    """(code, meaning, detail) for one `demo_probe.json` entry.

    One function, because three callers ask the same question in three different words:
    `caps --audit` prints a table, `ask` explains a missing frame, and the gate compares
    the table against the registry.
    """
    status = str((entry or {}).get("status", ""))
    code = STATUS_CODE.get(status, "unknown") if status else "unknown"
    detail = ""
    if code == "needs_shim":
        symbols = entry.get("undefined") or []
        detail = "%d 个未定义符号" % len(symbols) if symbols else "缺 shim 符号"
    elif code == "too_big":
        detail = "%s KB" % entry.get("kb") if entry.get("kb") else "超出内存"
    elif code == "no_compile":
        errors = entry.get("error") or []
        # The probe records the compiler's own line, which starts with an absolute
        # temp path. Portable before printing: this text ends up in answers and tables.
        detail = redact.scrub(errors[0][:80]) if errors else "编译失败"
    elif code == "collides":
        detail = "与别的页抢资源"
    return {"code": code, "meaning": CODE_MEANING[code], "detail": detail}
