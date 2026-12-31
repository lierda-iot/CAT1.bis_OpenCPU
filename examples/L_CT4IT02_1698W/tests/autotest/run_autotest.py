#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L_CT4IT02_1698W autotest orchestrator.

Single entry point for the automated test line. Levels:

    --level static    L0 contract/static assertions            (seconds)
    --level host      L0 + L1 Unity host unit tests            (needs host gcc)
    --level artifact  L0 + L2 build-artifact self-checks       (needs gccout)
    --level smoke     L0 + L1 smoke + L2 (commit gate, no hardware)
    --level full      L0 + L2 + L3 hardware-in-the-loop        (needs module)
                      --with-burn additionally runs the flash case

L1 is not part of --level full: the host unit-test line is hardware
independent and already covered by smoke/host, so full focuses on the
artifact self-check plus the hardware-in-the-loop layer.

Exit codes: 0 all clear, 2 usage/environment error, 3 test failure.
A failing result outranks an environment error when both occur.

Every run writes report.json (machine readable), summary.md (one-line
digest) and process-log.md (detailed step-by-step evidence, including the
L3 serial transcripts under evidence/).

Usage:
    python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level smoke
    python .../run_autotest.py --level static --report out/my-run
    python .../run_autotest.py --level host --cc <宿主 gcc 路径>
    python .../run_autotest.py --level full [--with-burn] [--port COMx] [--pkg f.binpkg]
"""

import argparse
import datetime
import json
import platform
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common
import l0 as cases_l0_contract
import cases_l1_host
import cases_l2_artifact
import cases_l3_hil

# Layer -> case module. Order matters: L0 runs first in every level.
LAYER_MODULES = [
    ("L0", cases_l0_contract),
    ("L1", cases_l1_host),
    ("L2", cases_l2_artifact),
    ("L3", cases_l3_hil),
]

LEVELS = {
    "static":   {"layers": ["L0"]},
    "host":     {"layers": ["L0", "L1"], "l1_mode": "all"},
    "artifact": {"layers": ["L0", "L2"]},
    "smoke":    {"layers": ["L0", "L1", "L2"], "l1_mode": "smoke"},
    "full":     {"layers": ["L0", "L2", "L3"]},
}

EXIT_PASS = 0
EXIT_ENV = 2
EXIT_FAIL = 3

# Manual checks the harness cannot automate (closed-loop report 6.4: the
# speaker must audibly produce the tone). Surfaced in the report so a green
# run is never misread as "audibly proven" (优化计划 A4).
#
# A check only applies when the demo it talks about is in the built image:
# "listen for the 1 kHz tone" on a battery-only firmware reads as a failed
# manual gate even though there is no tone path at all (2026-10-21).
MANUAL_CHECKS = [
    {
        "id": "audio_audible",
        "summary": "1 kHz 单音可从扬声器听到，AT+TONEVOL=30 后音量明显下降",
        "source": "manual check, measured 2026-10-15 (AT+TONEVOL=30 lowers the tone)",
        "automated": False,
        "requires_demo": "tone",
    },
    {
        "id": "battery_bench_voltage",
        "summary": "万用表核对：PIN96 对地 ≈ vadc、VBAT ≈ vadc × 2、关断态 baseline ≈ 0 mV",
        "source": "examples/L_CT4IT02_1698W/demo/src/demo_battery/docs/demo_battery.md §8",
        "automated": False,
        "requires_demo": "battery",
    },
    {
        "id": "button_press_matrix",
        "summary": "短按只打印 short press；按住 ≥2 s 软关机；按键开机保持 3 s 不关机；"
                   "上电 30 s 内无自发 short/long 日志",
        "source": "examples/L_CT4IT02_1698W/demo/src/demo_button/docs/demo_button_pwrkey.md §4",
        "automated": False,
        "requires_demo": "button",
    },
]


def _manual_checks(demos):
    """Return (applicable, omitted) manual checks for the built image.

    `demos` is the demo set the linked image contains
    (cases_l2_artifact.linked_demo_names()), or None when it cannot be
    determined -- no .map, e.g. --level static on a clean tree. Unknown is
    never treated as absent: the check is kept and flagged instead."""
    if demos is None:
        return [dict(mc, applicability="unverified (no .map; build first to filter)")
                for mc in MANUAL_CHECKS], []
    applicable, omitted = [], []
    for mc in MANUAL_CHECKS:
        need = mc.get("requires_demo")
        if need and need not in demos:
            omitted.append({
                "id": mc["id"],
                "reason": "requires the '%s' demo, which this image does not "
                          "link (linked: %s)" % (need, ", ".join(sorted(demos)) or "none"),
            })
            continue
        applicable.append(dict(mc, applicability="linked demo: %s" % need))
    return applicable, omitted


def _scrub(value, ctx):
    """Redact machine-identifying strings when --scrub is set (优化计划 B4)."""
    if not ctx.scrub or not value:
        return value
    text = str(value)
    for desc in (common.AT_PORT_DESC, common.LOG_PORT_DESC, common.QDL_PORT_DESC):
        text = text.replace(desc, desc)
    text = re.sub(r"\bCOM\d+\b", common.AT_PORT_DESC, text)
    text = text.replace(str(common.REPO_ROOT), "<repo>")
    text = re.sub(r"[A-Za-z]:[\\/][^\s\"']+", "<path>", text)
    text = text.replace(platform.node(), "<host>")
    return text


@dataclass
class Context:
    level: str
    l1_mode: str = "all"
    build_log: str = ""
    cc: str = ""
    l1_timeout: int = 900
    port: str = ""        # L3: AT port override (default: by description)
    pkg: str = ""         # L3: .binpkg for the burn case (default: gccout)
    with_burn: bool = False   # L3: enable the flash case (writes flash)
    ack_burn: bool = False    # L3: explicit authorization ack (优化计划 A3)
    sanitize: bool = False    # L1: add -fsanitize=address,undefined (优化计划 B2)
    scrub: bool = False       # report: scrub COM/paths/hostname (优化计划 B4)
    at_port: str = ""     # L3: resolved AT port (filled by the pre-check)
    fw: str = ""          # L3: firmware version read via AT+CGMR
    l3_env_error: str = ""    # L3: pre-check/gate failure (env_error)
    evidence: dict = field(default_factory=dict)  # case_id -> [Step]
    evidence_dir: str = ""    # raw evidence files for process-log.md


def _collect_cases(level):
    spec = LEVELS[level]
    cases = []
    for layer, module in LAYER_MODULES:
        if layer in spec["layers"]:
            cases.extend(module.CASES)
    return cases


def _exit_code(results):
    # fail OR infra_error is a test/defect failure (exit 3); error (env) is
    # exit 2 (plan 7.3 / 优化计划 A3). Failing outranks an environment error.
    if any(r.result in (common.FAIL, common.INFRA_ERROR) for r in results):
        return EXIT_FAIL
    if any(r.result == common.ERROR for r in results):
        return EXIT_ENV
    return EXIT_PASS


def _exit_reason(code):
    return {
        EXIT_PASS: "all clear",
        EXIT_ENV: "environment error (see error cases)",
        EXIT_FAIL: "test/defect failure (see fail/infra_error cases)",
    }[code]


def _layer_rollup(results):
    rollup = []
    for layer in ("L0", "L1", "L2", "L3"):
        rows = [r for r in results if r.layer == layer]
        if not rows:
            continue
        counts = dict((k, sum(1 for r in rows if r.result == k))
                      for k in common.RESULTS)
        parts = ["%d %s" % (counts[k], k) for k in common.RESULTS if counts[k]]
        rollup.append((layer, ", ".join(parts) if parts else "no cases"))
    return rollup


def _git_snapshot():
    """Return (branch, commit, dirty) for the report, empty on failure.

    git is optional: absence or a non-repo must never block a run."""
    try:
        import subprocess as sp
        def _g(*args):
            return sp.run(["git", *args], capture_output=True, text=True,
                          timeout=10, cwd=str(common.REPO_ROOT))
        b = _g("rev-parse", "--abbrev-ref", "HEAD")
        branch = b.stdout.strip() if b.returncode == 0 else ""
        c = _g("rev-parse", "--short", "HEAD")
        commit = c.stdout.strip() if c.returncode == 0 else ""
        d = _g("status", "--porcelain")
        dirty = bool(d.stdout.strip()) if d.returncode == 0 else None
        return branch, commit, dirty
    except Exception:
        return "", "", None


def _write_report(report_dir, level, results, ctx, started_at, finished_at):
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    counts = dict((k, sum(1 for r in results if r.result == k))
                  for k in common.RESULTS)
    class_counts = {}
    for r in results:
        fc = common.failure_class(r.result)
        class_counts[fc] = class_counts.get(fc, 0) + 1
    run_id = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    branch, commit, dirty = _git_snapshot()
    demos = cases_l2_artifact.linked_demo_names()
    manual_checks, manual_omitted = _manual_checks(demos)
    payload = {
        "run_id": run_id,
        "level": level,
        "project": "L_CT4IT02_1698W",
        "env": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "gccout": _scrub(str(common.GCCOUT_DIR), ctx),
            "at_port": _scrub(ctx.at_port, ctx),
            "fw": ctx.fw,
            "with_burn": ctx.with_burn,
            "ack_burn": ctx.ack_burn,
            "warn_ack_missing": ctx.with_burn and not ctx.ack_burn,
            "git_branch": branch,
            "git_commit": commit,
            "git_dirty": dirty,
        },
        "summary": {
            "total": len(results),
            "passed": counts[common.PASS],
            "failed": counts[common.FAIL],
            "warned": counts[common.WARN],
            "skipped": counts[common.SKIP],
            "env_errors": counts[common.ERROR],
            "infra_errors": counts[common.INFRA_ERROR],
            "started_at": started_at.isoformat(timespec="seconds"),
            "finished_at": finished_at.isoformat(timespec="seconds"),
            "duration_ms": int((finished_at - started_at).total_seconds() * 1000),
            "failure_class_counts": class_counts,
        },
        "manual_checks": manual_checks,
        "manual_checks_omitted": manual_omitted,
        "cases": [
            {"id": r.id, "layer": r.layer, "result": r.result,
             "failure_class": common.failure_class(r.result),
             "skip_reason": _scrub(r.detail, ctx) if r.result == common.SKIP else None,
             "duration_ms": r.duration_ms, "detail": _scrub(r.detail, ctx),
             "steps": [
                 {"name": s.name, "action": _scrub(s.action, ctx),
                  "expect": _scrub(s.expect, ctx), "actual": _scrub(s.actual, ctx),
                  "ok": s.ok}
                 for s in (r.steps or [])
             ]}
            for r in results
        ],
    }
    report_json = report_dir / "report.json"
    report_json.write_text(json.dumps(payload, indent=2, ensure_ascii=True),
                           encoding="utf-8")

    lines = []
    lines.append("# autotest summary - level=%s run=%s" % (level, run_id))
    lines.append("")
    lines.append("| case | layer | result | class | ms | detail |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for r in results:
        detail = _scrub(r.detail, ctx)
        detail = detail.replace("|", "\\|").replace("\n", " ")
        lines.append("| %s | %s | %s | %s | %d | %s |" % (
            r.id, r.layer, r.result, common.failure_class(r.result),
            r.duration_ms, detail))
    lines.append("")
    for layer, text in _layer_rollup(results):
        lines.append("- %s: %s" % (layer, text))
    lines.append("")
    lines.append("exit: %d (%s)" % (_exit_code(results), _exit_reason(_exit_code(results))))
    lines.append("")
    lines.append("## 人工确认项（未纳入退出码）")
    lines.append("")
    if manual_checks:
        for mc in manual_checks:
            lines.append("- `%s`：%s（出处：%s）" % (mc["id"], mc["summary"], mc["source"]))
    else:
        lines.append("- （无：本次镜像未链入需要人工确认的 demo）")
    for mc in manual_omitted:
        lines.append("- ~~`%s`~~ 不适用：%s" % (mc["id"], mc["reason"]))
    summary_md = report_dir / "summary.md"
    summary_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _write_junit(report_dir, level, results, ctx, started_at, finished_at, run_id)
    return report_json, summary_md


def _write_junit(report_dir, level, results, ctx, started_at, finished_at, run_id):
    """Write a JUnit XML report consumable by CI (优化计划 A2).

    test_fail -> <failure>, env_error -> <error>, skip -> <skipped>,
    warn/infra_error -> <failure> (both should gate)."""
    from xml.sax.saxutils import escape
    hostname = platform.node() or "unknown"
    if ctx.scrub:
        hostname = "<scrubbed>"
    total_ms = int((finished_at - started_at).total_seconds() * 1000)
    suite_attrs = 'tests="%d" failures="%d" errors="%d" skipped="%d" time="%.3f"' % (
        len(results),
        sum(1 for r in results if r.result in (common.FAIL, common.INFRA_ERROR, common.WARN)),
        sum(1 for r in results if r.result == common.ERROR),
        sum(1 for r in results if r.result == common.SKIP),
        total_ms / 1000.0,
    )
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<testsuite name="L_CT4IT02_1698W autotest (%s)" %s hostname="%s">'
             % (escape(level), suite_attrs, escape(hostname))]
    lines.append('<properties><property name="project" value="L_CT4IT02_1698W"/>'
                 '<property name="at_port" value="%s"/>'
                 '<property name="fw" value="%s"/>'
                 '<property name="with_burn" value="%s"/></properties>'
                 % (escape(_scrub(ctx.at_port or "", ctx)), escape(ctx.fw or ""),
                    "true" if ctx.with_burn else "false"))
    for r in results:
        detail = _scrub(r.detail or "", ctx)
        if r.result == common.SKIP:
            body = "<skipped message=%s/>" % _junit_attr(detail.splitlines()[0] if detail else "")
        elif r.result == common.ERROR:
            body = "<error message=%s>%s</error>" % (
                _junit_attr("environment error"), escape(detail))
        elif r.result in (common.FAIL, common.INFRA_ERROR):
            body = "<failure message=%s>%s</failure>" % (
                _junit_attr(r.result), escape(detail))
        else:
            body = ""
        lines.append('<testcase classname="L_CT4IT02_1698W.%s" name="%s" time="%.3f">%s</testcase>'
                     % (escape(r.layer), escape(r.id), r.duration_ms / 1000.0, body))
    lines.append("</testsuite>")
    junit_path = report_dir / "junit.xml"
    junit_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return junit_path


def _junit_attr(text):
    from xml.sax.saxutils import quoteattr
    return quoteattr(text or "")


# Raw evidence files written by the cases (report_dir/evidence/).
_EVIDENCE_FILES = {
    "l1_host_unity": "l1_host_unity.log",
    "hil_boot_log": "hil_boot_log.log",
    "hil_battery_adc": "hil_battery_adc.log",
    "hil_tonevol_matrix": "hil_tonevol_matrix.log",
    "hil_burn_full": "hil_burn_full.log",
}
_EVIDENCE_MAX_LINES = 120


def _md_cell(text):
    """Escape a value for a markdown table cell (newlines -> <br>)."""
    return (text or "").replace("\r", "").replace("|", "\\|").replace("\n", "<br>")


def _md_code_block(text, max_lines=_EVIDENCE_MAX_LINES):
    lines = (text or "").splitlines()
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines.append("... (%d more lines; see the raw evidence file)"
                     % (len((text or "").splitlines()) - max_lines))
    return "```text\n" + "\n".join(lines) + "\n```"


def _write_process_log(report_dir, level, results, ctx, started_at, run_id):
    """Detailed process-log report (markdown, Chinese).

    Renders every case's expect-vs-actual step table (all layers) plus the
    raw evidence, so a run can be reviewed (and filed) without re-running."""
    path = Path(report_dir) / "process-log.md"
    code = _exit_code(results)
    lines = []
    lines.append("# L_CT4IT02_1698W autotest 过程日志报告")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("| --- | --- |")
    lines.append("| run_id | %s |" % run_id)
    lines.append("| level | %s |" % level)
    lines.append("| 开始时间 | %s |" % started_at.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("| 结束时间 | %s |" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("| 平台 | %s |" % platform.platform())
    lines.append("| Python | %s |" % platform.python_version())
    if ctx.at_port:
        lines.append('| AT 端口 | %s（按描述 "%s" 识别，未写死 COM 号） |'
                     % (ctx.at_port, common.AT_PORT_DESC))
    else:
        lines.append("| AT 端口 | 未识别 |")
    if ctx.fw:
        lines.append("| 固件版本 | %s |" % ctx.fw)
    lines.append("| burn 用例 | %s |" % (
        "启用（--with-burn，全量烧录、不带 --erase）" if ctx.with_burn else "未启用"))
    lines.append("| 报告目录 | %s |" % report_dir)
    lines.append("")
    lines.append("## 1. 执行总览")
    lines.append("")
    lines.append("| 用例 | 层 | 结果 | 耗时(ms) | 说明 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for r in results:
        lines.append("| %s | %s | %s | %d | %s |" % (
            r.id, r.layer, r.result.upper(), r.duration_ms, _md_cell(r.detail)))
    lines.append("")
    for layer, text in _layer_rollup(results):
        lines.append("- %s：%s" % (layer, text))
    lines.append("")
    lines.append("退出码：%d（%s）" % (code, _exit_reason(code)))
    lines.append("")
    lines.append("## 2. 关键测试过程（全部层级）")
    lines.append("")
    all_results = results
    if not all_results:
        lines.append("（本层未运行）")
    for r in all_results:
        steps = r.steps or []
        if not steps:
            continue
        lines.append("### %s — %s（%d ms）" % (r.id, r.result.upper(), r.duration_ms))
        lines.append("")
        lines.append("- 结论：%s" % _md_cell(r.detail))
        lines.append("")
        lines.append("**步骤记录（期望 vs 实际）**")
        lines.append("")
        lines.append("| # | 步骤 | 动作/命令 | 期望 | 实际 | 判定 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for i, s in enumerate(steps, 1):
            lines.append("| %d | %s | %s | %s | %s | %s |" % (
                i, _md_cell(s.name), _md_cell(s.action), _md_cell(s.expect),
                _md_cell(s.actual), "PASS" if s.ok else "FAIL"))
        ev_name = _EVIDENCE_FILES.get(r.id)
        if ev_name:
            ev_path = Path(ctx.evidence_dir) / ev_name
            if ev_path.is_file():
                lines.append("")
                lines.append("**原始证据**（`evidence/%s`）：" % ev_name)
                lines.append("")
                lines.append(_md_code_block(
                    ev_path.read_text(encoding="utf-8", errors="replace")))
        lines.append("")
    lines.append("## 3. 失败分类与复现")
    lines.append("")
    lines.append("- 失败分类（计划文档 6.4）：`env_error` 环境/操作问题"
                 "（端口缺失、被占用、burn probe 窗口期、USB 重枚举超时）→ 退出码 2；"
                 "`test_fail` 固件行为不符断言（AT 回显错误、boot 日志缺行、音量值不对）"
                 "→ 退出码 3；`infra_error` 脚本自身缺陷。")
    lines.append("- 复现命令：`python examples/L_CT4IT02_1698W/tests/autotest/"
                 "run_autotest.py --level %s%s`"
                 % (level, " --with-burn" if ctx.with_burn else ""))
    lines.append("- 安全约定：burn 用例不带 `--erase`，RF 校准 NV 区永不被擦；"
                 "burn 默认关闭，仅 `--with-burn` 显式启用。")
    lines.append("- 前两条开机日志（`standalone demo start` / `AT ready`）"
                 "在 USB 重枚举期间必然丢失，不断言（闭环文档 6.2）。")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="run_autotest.py",
        description="L_CT4IT02_1698W automated test line (see tests/autotest/README.md)")
    parser.add_argument("--level", default="smoke",
                        choices=["static", "host", "artifact", "smoke", "full"],
                        help="test level to run (default: smoke)")
    parser.add_argument("--report", default="",
                        help="report directory (default: autotest/out/autotest-<timestamp>)")
    parser.add_argument("--build-log", default="",
                        help="build log file; enables L2 resource/build-end checks")
    parser.add_argument("--cc", default="",
                        help="host compiler for L1 (default: gcc/cc on PATH)")
    parser.add_argument("--l1-timeout", type=int, default=900,
                        help="L1 make timeout in seconds (default: 900)")
    parser.add_argument("--with-burn", action="store_true",
                        help="L3: also run the flash case (writes flash, never with --erase)")
    parser.add_argument("--ack-burn", action="store_true",
                        help="L3: explicit ack for this burn (优化计划 A3; without it the run records a warn)")
    parser.add_argument("--sanitize", action="store_true",
                        help="L1: add -fsanitize=address,undefined to the host compiler (优化计划 B2)")
    parser.add_argument("--scrub", action="store_true",
                        help="scrub COM numbers / absolute paths / hostname from reports (优化计划 B4)")
    parser.add_argument("--port", default="",
                        help='L3: AT port override (default: auto-detect "Lierda At Port")')
    parser.add_argument("--pkg", default="",
                        help="L3: .binpkg for the burn case (default: gccout product)")
    args = parser.parse_args(argv)

    spec = LEVELS[args.level]
    if args.with_burn and "L3" not in spec["layers"]:
        print("note: --with-burn only affects levels that include L3 (full); ignored here")

    started_at = datetime.datetime.now()
    run_id = started_at.strftime("%Y%m%d-%H%M%S")
    report_dir = args.report or str(common.AUTOTEST_DIR / "out" / ("autotest-" + run_id))
    evidence_dir = str(Path(report_dir) / "evidence")

    ctx = Context(level=args.level,
                  l1_mode=spec.get("l1_mode", "all"),
                  build_log=args.build_log,
                  cc=args.cc,
                  l1_timeout=args.l1_timeout,
                  port=args.port,
                  pkg=args.pkg,
                  with_burn=args.with_burn,
                  ack_burn=args.ack_burn,
                  sanitize=args.sanitize,
                  scrub=args.scrub,
                  evidence_dir=evidence_dir)
    if args.port:
        ctx.at_port = args.port
    if args.with_burn and not args.ack_burn:
        print("note: --with-burn without --ack-burn; the burn case runs but "
              "records a warn (优化计划 A3)")

    print("== autotest level=%s run=%s ==" % (args.level, run_id))

    if "L3" in spec["layers"]:
        ok, at_port, reason = cases_l3_hil.precheck(ctx)
        if ok:
            ctx.at_port = at_port
            print('[pre] L3 env ok: at port %s (matched by description "%s")'
                  % (at_port, common.AT_PORT_DESC))
        else:
            ctx.l3_env_error = reason
            print("[pre] L3 env error: %s" % reason)
            print("[pre] all L3 cases will be reported as env_error (exit 2)")

    cases = _collect_cases(args.level)
    results = []
    for case in cases:
        result = common.run_case(case, ctx)
        results.append(result)
        print("[%s] %-34s %-6s (%d ms) %s" % (
            result.layer, result.id, result.result, result.duration_ms,
            result.detail.splitlines()[0] if result.detail else ""))

    print("")
    print("== summary ==")
    for layer, text in _layer_rollup(results):
        print("%s: %s" % (layer, text))
    code = _exit_code(results)
    print("exit: %d (%s)" % (code, _exit_reason(code)))

    report_json, summary_md = _write_report(report_dir, args.level, results,
                                            ctx, started_at,
                                            datetime.datetime.now())
    process_md = _write_process_log(report_dir, args.level, results, ctx,
                                    started_at, run_id)
    print("report: %s" % report_json)
    print("summary: %s" % summary_md)
    junit_path = Path(report_dir) / "junit.xml"
    print("junit: %s" % junit_path)
    print("process log: %s" % process_md)
    return code


if __name__ == "__main__":
    sys.exit(main())
