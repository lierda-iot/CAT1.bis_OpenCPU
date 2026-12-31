#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""新功能挂载完整性检查器（LSDK）。

解决的问题：AI / 开发者新增一个 demo 功能时，最容易漏掉的不是源码，而是
「把源码接进构建与验证体系」——工程 Makefile 的 demo 段要逐个显式加 .o，
漏加一个就表现为「编译通过但功能不存在」或「链接报未定义符号」。

两类用法：

    # 1. 审计模式：列出工程里所有 demo 功能及其接入状态
    python check_feature_wiring.py [--project L_CT4IT02_1698W] [--json]

    # 2. 单功能检查：新功能开发过程中逐个条目自检
    python check_feature_wiring.py --feature demo_kv [--project L_CT4IT02_1698W]

退出码：
    0  全部检查项通过
    1  存在未接入/缺失项（输出里逐条列出并给出修复建议）
    2  用法或环境错误（找不到工程目录 / Makefile）
"""

from __future__ import print_function

import argparse
import io
import json
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
EXAMPLES_DIR = os.path.join(REPO_ROOT, "examples")

# 单测目录与构建无关，统计 .c 时必须排除
EXCLUDE_DIRS = {"test", "tests", "out", "build", "doc", "docs"}


def _walk_files(root):
    """Relative paths of every file under root, so nested modules are scanned."""
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            yield os.path.relpath(os.path.join(dirpath, name), root)


def _read(path):
    with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _rel(path, start):
    return os.path.relpath(path, start).replace("\\", "/")


def wildcard_mounted(mk_text, feature):
    """判断功能目录是否被 CUSTOM_SRC_DIRS 通配编译（此时无需逐个写 .o）。

    只看显式 .o 会把「整目录通配编译」的功能误判为缺 .o，因此先解析
    `CUSTOM_SRC_DIRS +=` 行（含续行），再解析其中引用的变量（如
    `$(DEMO_LVGL_PHOTO_LFS_DIR)`）是否指向该功能目录。
    """
    lines = mk_text.splitlines()
    entries, i = [], 0
    while i < len(lines):
        line = lines[i]
        if "CUSTOM_SRC_DIRS" in line and "+=" in line:
            block = line
            while block.rstrip().endswith("\\") and i + 1 < len(lines):
                i += 1
                block += " " + lines[i]
            entries.append(block)
        i += 1
    for entry in entries:
        if feature in entry:
            return True
        for var in re.findall(r"\$\(([A-Za-z0-9_]+)\)", entry):
            m = re.search(r"^\s*%s\s*(?::=|=)\s*(.+)$" % re.escape(var),
                          mk_text, re.M)
            if m and feature in m.group(1):
                return True
    return False


def load_makefiles(proj_dir):
    """拼接工程内所有构建脚本文本。

    只扫工程根目录的 `Makefile` / `*.mk`，排除 `tests/` 与各 demo 的 `test/`
    （那是宿主测试构建，与固件挂载无关），避免 .o 覆盖检查误判。
    """
    chunks = []
    root_mk = os.path.join(proj_dir, "Makefile")
    if os.path.isfile(root_mk):
        chunks.append(_read(root_mk))
    for name in sorted(os.listdir(proj_dir)):
        if not name.endswith(".mk"):
            continue
        chunks.append(_read(os.path.join(proj_dir, name)))
    return "\n".join(chunks)


def collect_sources(feature_dir):
    """收集功能目录下参与编译的 .c（排除 test/ 等辅助目录）。"""
    sources = []
    for root, dirs, files in os.walk(feature_dir):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDE_DIRS]
        for name in files:
            if name.endswith(".c"):
                sources.append(os.path.join(root, name))
    return sorted(sources)


def collect_headers(feature_dir):
    headers = []
    for root, dirs, files in os.walk(feature_dir):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDE_DIRS]
        for name in files:
            if name.endswith(".h"):
                headers.append(os.path.join(root, name))
    return sorted(headers)


def makefile_arm(mk_text, feature, context=2):
    """取出工程 Makefile 中提及该功能的行及少量上下文。

    不做 ifeq/endif 配对切片：挂载块里常嵌套 `ifeq` 条件编译（可选资源、可选
    后端），配对会在内层 endif 提前收尾，导致 -I/-D 判断误报。这里改用命中行
    的上下文窗口，用于「挂载块是否自带 -I / -D」的粗判；.o 覆盖检查另用全文
    搜索，避免条件编译分支漏判。
    """
    lines = mk_text.splitlines()
    hits = set()
    for i, ln in enumerate(lines):
        if feature in ln:
            for j in range(max(0, i - context), min(len(lines), i + context + 1)):
                hits.add(j)
    return [lines[i] for i in sorted(hits)]


def audit(project):
    """审计工程下所有 demo 功能的接入状态。"""
    proj_dir = os.path.join(EXAMPLES_DIR, project)
    mk_path = os.path.join(proj_dir, "Makefile")
    tests_mk = os.path.join(proj_dir, "tests", "Makefile")
    if not os.path.isdir(proj_dir):
        return None, "project dir not found: examples/%s" % project
    mk_text = load_makefiles(proj_dir)
    tests_text = _read(tests_mk) if os.path.isfile(tests_mk) else ""

    demo_root = os.path.join(proj_dir, "demo", "src")
    if not os.path.isdir(demo_root):
        return None, "demo source dir not found: examples/%s/demo/src" % project

    rows = []
    for name in sorted(os.listdir(demo_root)):
        feature_dir = os.path.join(demo_root, name)
        if not os.path.isdir(feature_dir):
            continue
        sources = collect_sources(feature_dir)
        if not sources:
            continue  # 纯资源/头文件的目录不算功能
        rel_dir = "demo/src/%s" % name
        wired = name in mk_text
        arm = makefile_arm(mk_text, name) if wired else []
        arm_text = "\n".join(arm)
        # .o 覆盖检查用全文：挂载块常被条件编译切成多段，切片会漏判
        obj_ok, missing = True, []
        for src in sources:
            obj = os.path.splitext(os.path.basename(src))[0] + ".o"
            if obj not in mk_text:
                obj_ok = False
                missing.append(obj)
        wildcard = wildcard_mounted(mk_text, name)
        if missing and wildcard:
            # 整目录通配编译时无需逐个写 .o，降级为提示而非缺失
            obj_ok, missing = True, []
        has_inc = ("-I" in arm_text) if wired else False
        has_def = ("-D" in arm_text) if wired else False
        host_test = rel_dir in tests_text
        has_test_dir = os.path.isdir(os.path.join(feature_dir, "test"))
        rows.append({
            "feature": name,
            "sources": len(sources),
            "wired": wired,
            "objects_complete": obj_ok,
            "missing_objects": missing,
            "include_flag": has_inc,
            "define_flag": has_def,
            "host_test_registered": host_test,
            "has_test_dir": has_test_dir,
        })
    return rows, None


def check_feature(project, feature):
    """单功能逐项检查，返回 [(item, status, detail, fix)]。"""
    proj_dir = os.path.join(EXAMPLES_DIR, project)
    mk_path = os.path.join(proj_dir, "Makefile")
    cfg_path = os.path.join(proj_dir, "config")
    tests_mk = os.path.join(proj_dir, "tests", "Makefile")
    autotest_dir = os.path.join(proj_dir, "tests", "autotest")
    if not os.path.isdir(proj_dir):
        return None, "project dir not found: examples/%s" % project

    # A feature is either a hardware demo (demo/src/demo_<x>) or an app
    # (app/src/app_<x>). The layer plan moved every upper-layer page to app/, so
    # the golden path has to know both layouts; the switch prefix follows the
    # directory it found.
    slug = feature[len("demo_"):] if feature.startswith("demo_") else feature
    feature_dir = os.path.join(proj_dir, "demo", "src", feature)
    rel_dir = "demo/src/%s" % feature
    switch = "HWDEMO_%s_EN" % slug.upper()
    if os.path.isdir(feature_dir):
        pass
    else:
        app_feature = "app_%s" % slug
        app_dir = os.path.join(proj_dir, "app", "src", app_feature)
        if not os.path.isdir(app_dir):
            return None, (
                "feature dir not found: examples/%s/demo/src/%s or "
                "examples/%s/app/src/%s" % (project, feature, project,
                                            app_feature))
        feature_dir = app_dir
        rel_dir = "app/src/%s" % app_feature
        switch = "APP_%s_EN" % slug.upper()

    mk_text = load_makefiles(proj_dir)
    cfg_text = _read(cfg_path) if os.path.isfile(cfg_path) else ""
    tests_text = _read(tests_mk) if os.path.isfile(tests_mk) else ""
    auto_text = ""
    if os.path.isdir(autotest_dir):
        # L0 cases live in autotest/l0/<subsystem>.py since the split, so the
        # scan has to descend or every new feature looks unregistered.
        for name in sorted(_walk_files(autotest_dir)):
            base = os.path.basename(name)
            in_l0_package = name.split(os.sep)[0] == "l0"
            if base.endswith(".py") and (base.startswith("cases_") or in_l0_package):
                auto_text += _read(os.path.join(autotest_dir, name))

    sources = collect_sources(feature_dir)
    headers = collect_headers(feature_dir)
    arm = makefile_arm(mk_text, os.path.basename(feature_dir))
    arm_text = "\n".join(arm)

    items = []

    def add(name, ok, detail, fix):
        items.append((name, "PASS" if ok else "FAIL", detail, fix))

    add("源码目录存在 .c", bool(sources),
        "%d 个 .c（排除 test/）" % len(sources),
        "在 examples/%s/%s 下放置实现文件" % (project, rel_dir))

    seam = [h for h in headers if h.endswith("_core.h")]
    add("可宿主测的 core seam", bool(seam),
        _rel(seam[0], REPO_ROOT) if seam else "无 *_core.h",
        "把纯逻辑抽到 <feature>_core.h/.c，固件侧只留胶水层，"
        "使 L1 Unity 可在宿主机编译运行")

    wired = os.path.basename(feature_dir) in mk_text
    add("工程 Makefile 已挂载", wired,
        "找到挂载块" if wired else "Makefile 中未出现 %s" % feature,
        "在 examples/%s/Makefile 的对应段加：\n"
        "      ifeq ($(%s), y)\n"
        "      CUSTOM_COBJSTEMP += $(%s)/%s/<file>.o\n"
        "      CFLAGS_INC += -I $(%s)/%s\n"
        "      CFLAGS_DEFS += -D%s\n"
        "      endif" % (project, switch,
                      "APP_DIR" if rel_dir.startswith("app/") else "DEMO_DIR",
                      os.path.basename(feature_dir),
                      "APP_DIR" if rel_dir.startswith("app/") else "DEMO_DIR",
                      os.path.basename(feature_dir), switch))

    missing = []
    for src in sources:
        obj = os.path.splitext(os.path.basename(src))[0] + ".o"
        if obj not in mk_text:
            missing.append(obj)
    add("每个 .c 都有对应 .o", not missing,
        "全部覆盖（%d 个）" % len(sources) if not missing
        else "缺少 %s" % ", ".join(missing),
        "demo 模式不使用通配，逐个补 CUSTOM_COBJSTEMP += ... .o")

    add("挂载块带 -I 头文件路径", "-I" in arm_text,
        "已声明" if "-I" in arm_text else "缺 CFLAGS_INC",
        "补 CFLAGS_INC += -I $(%s)/%s"
        % ("APP_DIR" if rel_dir.startswith("app/") else "DEMO_DIR",
           os.path.basename(feature_dir)))

    add("挂载块带 -D 宏开关", "-D" in arm_text,
        "已声明" if "-D" in arm_text else "缺 CFLAGS_DEFS",
        "补 CFLAGS_DEFS += -D%s" % switch)

    add("config 声明开关默认值", switch in cfg_text,
        "config 中含 %s" % switch if switch in cfg_text
        else "config 中未声明 %s" % switch,
        "在 examples/%s/config 加 %s ?= n（默认关闭，"
        "避免影响既有固件体积）" % (project, switch))

    add("宿主测试已登记", rel_dir in tests_text,
        "tests/Makefile MODULE_MAP 已含" if rel_dir in tests_text
        else "tests/Makefile MODULE_MAP 未含 %s" % rel_dir,
        "在 examples/%s/tests/Makefile 的 MODULE_MAP 追加\n"
        "      MODULE_MAP += <key>:%s/test" % (project, rel_dir))

    has_test_dir = os.path.isdir(os.path.join(feature_dir, "test"))
    add("自带 test/ 三件套", has_test_dir,
        "test/ 存在" if has_test_dir else "无 test/ 目录",
        "建 test/ 目录：Makefile + test_<core>.c + README.md，"
        "复用 Unity（components/thirdparty/unity）")

    add("autotest 有用例引用", feature in auto_text,
        "cases_l*.py 中提及" if feature in auto_text
        else "cases_l*.py 中未提及 %s" % feature,
        "在 tests/autotest/l0/ 对应子系统模块加契约用例（挂载/开关/AT 注册），"
        "必要时在 cases_l2_artifact.py 加产物断言")

    return items, None


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="检查新功能是否完整接入构建与验证体系")
    parser.add_argument("--project", default="L_CT4IT02_1698W",
                        help="工程名（examples 下的目录名）")
    parser.add_argument("--feature", default=None,
                        help="单个功能目录名（如 demo_kv）；缺省为审计全部")
    parser.add_argument("--json", action="store_true",
                        help="以 JSON 输出审计结果")
    args = parser.parse_args(argv)

    if args.feature:
        items, err = check_feature(args.project, args.feature)
        if err:
            sys.stderr.write("ERROR: %s\n" % err)
            return 2
        print("== 功能接入检查：examples/%s/demo/src/%s ==" % (
            args.project, args.feature))
        fails = 0
        for name, status, detail, fix in items:
            print("[%s] %s" % (status, name))
            print("      现状：%s" % detail)
            if status == "FAIL":
                fails += 1
                print("      修复：%s" % fix)
        print("\n合计 %d 项，失败 %d 项" % (len(items), fails))
        return 0 if fails == 0 else 1

    rows, err = audit(args.project)
    if err:
        sys.stderr.write("ERROR: %s\n" % err)
        return 2
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0 if all(r["wired"] for r in rows) else 1

    print("== 功能挂载审计：examples/%s ==" % args.project)
    print("%-28s %-4s %-6s %-6s %-6s %-6s" % (
        "feature", "src", "wired", "objs", "-I/-D", "host"))
    orphans = 0
    for r in rows:
        if not r["wired"]:
            orphans += 1
        print("%-28s %-4d %-6s %-6s %-6s %-6s" % (
            r["feature"], r["sources"],
            "yes" if r["wired"] else "NO",
            "ok" if r["objects_complete"] else "MISS",
            "%s/%s" % ("y" if r["include_flag"] else "n",
                       "y" if r["define_flag"] else "n"),
            "yes" if r["host_test_registered"] else "no"))
    print("\n共 %d 个功能，其中 %d 个未接入工程 Makefile（孤儿功能）" % (
        len(rows), orphans))
    for r in rows:
        if not r["wired"]:
            print("  孤儿：%s（%d 个 .c，test 目录：%s）" % (
                r["feature"], r["sources"],
                "有" if r["has_test_dir"] else "无"))
        elif not r["objects_complete"]:
            print("  缺 .o：%s → %s" % (
                r["feature"], ", ".join(r["missing_objects"])))
    return 0 if orphans == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
