#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""固件包路径解析 —— `flash_log_cli.py` 与 `flash_log_gui.py` 共用的纯逻辑。

为什么需要它
------------
两个入口都在**调用者当前目录**校验 `--pkg`，而真正干活的
`flash.py` 是以 `cwd=<仓库根>` 启动的（它靠这个 cwd 定位烧录引擎目录
`FlashToolCLI_*/`）。同一个相对路径因此被两个不同基准各解析一次：校验通过，
烧录却报 `ERROR: package not found`。实测（2026-10-26）：在 `tools/flashtools/`
下执行 `--pkg ../../gccout/<工程>/<...>.binpkg`，CLI 校验通过，子进程打印
`package not found: <repo>\\..\\..\\gccout\\...` 并以退出码 1 结束（在打开串口
之前就退出了，未接触设备）。

修法很小：**只解析一次**，把折叠过 `..` 的绝对路径交给子进程——
`flash.py` 中的 `Path(...).absolute()` 对绝对路径不再改变结果
（`Path.absolute()` 保留 `..` 不折叠，`Path.resolve()` 折叠，后者才是可跨 cwd
传递的形式）。

解析规则
--------
1. 展开 `~` 与 `%VAR%` / `$VAR`（`expandvars` + `expanduser`）；
2. 绝对路径：只按它自己解析；
3. 相对路径：先按**调用者当前目录**解析；那里没有该文件时，再按**仓库根**
   解析（这样在任意子目录里都能写 `--pkg gccout/<工程>/<...>.binpkg`）。
   两处都有同名文件时以当前目录为准；两条都落空则报错，并列出尝试过的位置；
4. 命中项必须是文件（目录给出专门提示），且后缀为 `.binpkg`（大小写不敏感）。

本模块只依赖标准库，不 import pyserial，可直接宿主单测（见
`tools/flashtools/flash_cli/tests/test_pkgpath.py`）。
"""

import os
from pathlib import Path

PKG_SUFFIX = ".binpkg"

#: 解析基准的标识，出现在返回值与提示信息里。
SRC_ABSOLUTE = "absolute"
SRC_CWD = "cwd"
SRC_REPO_ROOT = "repo-root"

#: 调用方按基准打印的说明（中文提示用）。
SOURCE_LABEL = {
    SRC_ABSOLUTE: "绝对路径",
    SRC_CWD: "当前目录",
    SRC_REPO_ROOT: "仓库根",
}


class PkgPathError(Exception):
    """固件包路径无法解析成一个可用的 .binpkg 文件。"""


def _expand(raw):
    return Path(os.path.expandvars(str(raw).strip())).expanduser()


def _tried_hint(tried):
    lines = ["  已尝试的位置:"]
    lines += ["    [%s] %s" % (SOURCE_LABEL.get(src, src), path)
              for src, path in tried]
    lines.append("  提示: 可直接给绝对路径；包也可以放在仓库外的任意目录。")
    return "\n".join(lines)


def resolve_pkg_path(raw, cwd=None, repo_root=None):
    """把用户给的 `--pkg` 解析成一个存在的 `.binpkg` 绝对路径。

    参数
    ----
    raw       用户原样传入的路径字符串（可以是绝对路径、相对路径、含 `~`/`%VAR%`）。
    cwd       解析相对路径的第一基准，默认 `Path.cwd()`。
    repo_root 解析相对路径的第二基准（回退用），默认不启用。

    返回
    ----
    `(path, source)`：`path` 为已折叠 `..` 的绝对 `Path`；`source` 是
    `SRC_ABSOLUTE` / `SRC_CWD` / `SRC_REPO_ROOT` 之一，供调用方按需提示。

    异常
    ----
    `PkgPathError`：未提供路径、文件不存在、命中目录、或后缀不是 `.binpkg`。
    """
    if raw is None or not str(raw).strip():
        raise PkgPathError("未提供固件包路径（--pkg 为空）")

    pkg = _expand(raw)
    cwd = Path(cwd) if cwd is not None else Path.cwd()

    if pkg.is_absolute():
        candidates = [(SRC_ABSOLUTE, pkg)]
    else:
        candidates = [(SRC_CWD, cwd / pkg)]
        if repo_root is not None:
            candidates.append((SRC_REPO_ROOT, Path(repo_root) / pkg))

    tried = [(src, path.resolve()) for src, path in candidates]

    files = [(src, path) for src, path in tried if path.is_file()]
    if not files:
        dirs = [(src, path) for src, path in tried if path.is_dir()]
        if dirs:
            raise PkgPathError(
                "这是一个目录，不是 .binpkg 文件: %s\n%s" % (dirs[0][1], _tried_hint(tried)))
        raise PkgPathError(
            "固件包不存在或不可读: %s\n%s" % (str(raw).strip(), _tried_hint(tried)))

    src, path = files[0]
    if path.suffix.lower() != PKG_SUFFIX:
        raise PkgPathError(
            "文件后缀不是 %s（实际为 %s）: %s\n%s"
            % (PKG_SUFFIX, path.suffix or "(无后缀)", path, _tried_hint(tried)))
    return path, src
