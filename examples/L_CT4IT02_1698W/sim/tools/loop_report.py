#!/usr/bin/env python3
"""One command that shows the whole host-side closed loop at once.

The simulator already judges three different things, each with its own tool:

  * baselines.py      - does every pinned surface still render the same pixels
  * screens.py        - is the screen that was asked for really the one on the panel,
                        with the expected widgets and label texts inside 360x360
  * demo_scene.py     - does every demo page behave (its checks, the handshake, the
                        reference frame)

Each is a gate and each is runnable alone, which is right for CI but awkward when a
person wants to answer "is the demo/app loop green right now, and where is it thin".
This tool runs the three, keeps their verdicts, and writes one matrix - it judges
nothing itself, so it cannot disagree with the gates.

    python sim/tools/loop_report.py                  # print the matrix
    python sim/tools/loop_report.py --out out/report/loop-report.md
    python sim/tools/loop_report.py --json out/report/loop-report.json

Exit codes: 0 every layer passed; 1 at least one layer failed; 2 a tool is missing.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
TOOLS = SIM_DIR / "tools"
SNAPSHOTS = SIM_DIR / "snapshots"

#: Which surfaces each layer covers. Kept here rather than derived, because the
#: mapping is a design statement: pixels cover everything, structure only the app
#: screens, behaviour only the demo pages.
APP_SCREENS = ("time", "baji", "attuition", "salary", "positioning", "mp3")
DEMO_PAGES = ("pomodoro", "quiz", "tetris",
              "audio_meter", "battery_ui", "keymon")

#: (layer, script, argv, how many surfaces it judges and which)
LAYERS = (
    ("pixels", "baselines.py", ("--check",), None),
    ("structure", "screens.py", ("--check",), None),
    ("navigation", "goto_same.py", ("--check",), None),
    ("behaviour", "demo_scene.py", ("--check",), None),
)

SAME_RE = re.compile(r"^\[baselines\] ([\w.-]+): same")
OK_RE = re.compile(r"^\[demo\] ok\s+(.+)$")
FAIL_RE = re.compile(r"^\[demo\] FAIL\s+(.+)$")
# screens.py names each screen that builds no widgets in the host build.
# Screen names may carry digits (mp3), which [a-z_]+ silently dropped.
BARE_RE = re.compile(r"^\[screens\] note\s+([a-z_0-9]+): builds no widgets")


def run_layer(script: str, argv: tuple[str, ...]) -> tuple[int, str]:
    path = TOOLS / script
    if not path.is_file():
        return 2, "missing %s" % path.name
    completed = subprocess.run([sys.executable, str(path), *argv],
                               cwd=str(SIM_DIR), capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
    return completed.returncode, (completed.stdout or "") + (completed.stderr or "")


def summarise(code: int, output: str) -> dict:
    same = [m.group(1) for m in (SAME_RE.match(line) for line in output.splitlines()) if m]
    ok = [m.group(1) for m in (OK_RE.match(line.strip()) for line in output.splitlines()) if m]
    failed = [m.group(1) for m in (FAIL_RE.match(line.strip()) for line in output.splitlines()) if m]
    bare = [m.group(1) for m in (BARE_RE.match(line.strip()) for line in output.splitlines()) if m]
    tail = [line for line in output.strip().splitlines() if line.strip()]
    return {"exit": code, "same": same, "ok": ok, "failed": failed, "bare": bare,
            "last": tail[-1].strip() if tail else ""}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None, help="write the matrix as markdown")
    parser.add_argument("--json", type=Path, default=None, help="write the matrix as JSON")
    args = parser.parse_args(argv[1:])

    results = {}
    failures = 0
    missing = False
    for name, script, layer_argv, _ in LAYERS:
        code, output = run_layer(script, layer_argv)
        results[name] = summarise(code, output)
        if code == 2:
            missing = True
        if code != 0:
            failures += 1

    rows = ["| 层 | 判定 | 覆盖 | 结果 |", "| --- | --- | --- | --- | --- |"]
    for name, script, layer_argv, _ in LAYERS:
        info = results[name]
        if name == "pixels":
            # The sheet is reported on the same layer; count it apart so the number
            # matches the baselines a reader can list.
            sheet = any("preview-sheet" in line for line in info["same"])
            baselines = len(info["same"]) - (1 if sheet else 0)
            covered = ("%d 条基线 + 一览图" % baselines) if info["exit"] == 0 else "—"
        elif name == "structure":
            covered = "%d 个 app 屏 + 菜单" % len(APP_SCREENS) if info["exit"] == 0 else "—"
            if info["exit"] == 0 and info["bare"]:
                # "all screens match" would read as "all screens verified"; these build
                # nothing on the host, so say which and how many.
                covered += "，其中 %d 屏不建控件（%s）" % (len(info["bare"]),
                                                          ", ".join(info["bare"]))
        elif name == "navigation":
            covered = "%d 个 app 屏（导航 == 直接构造）" % len(APP_SCREENS) if info["exit"] == 0 else "—"
        else:
            page_checks = len(info["ok"])
            covered = "%d 项检查全过" % page_checks if info["exit"] == 0 else "—"
        verdict = "pass" if info["exit"] == 0 else "**FAIL**"
        rows.append("| %s（`%s`） | %s | %s | %s |"
                    % (name, script, verdict, covered, info["last"]))

    rows.append("")
    rows.append("## surfaces x layers")
    rows.append("")
    rows.append("| surface | pixels | structure | navigation | behaviour |")
    rows.append("| --- | --- | --- | --- | --- |")
    for screen in APP_SCREENS:
        rows.append("| app/%s | yes | yes | yes | - |" % screen)
    for page in DEMO_PAGES:
        rows.append("| demo/%s | yes | - | - | yes |" % page)
    # The menu is the seventh structure entry: screens.py pins it and swipes it.
    rows.append("| menu | yes | yes | - | - |")
    rows.append("| sim / ui / watch | yes | - | - | - |")

    if results["behaviour"]["failed"]:
        rows.append("")
        rows.append("失败的行为检查：" + "、".join(results["behaviour"]["failed"]))

    markdown = ["# 宿主闭环报告", "",
                "由 `sim/tools/loop_report.py` 生成；判定全部来自三个门禁本身，本工具不另作判断。", ""]
    markdown += rows
    text = "\n".join(markdown) + "\n"

    print(text)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print("[loop] wrote %s" % args.out)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"layers": results, "surfaces": {
            "app_screens": list(APP_SCREENS), "demo_pages": list(DEMO_PAGES)}},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("[loop] wrote %s" % args.json)

    if missing:
        # A missing tool is the environment, not a verdict: say so with 2 so a caller
        # can tell "the loop is red" from "the loop could not run".
        print("[loop] a layer tool is missing", file=sys.stderr)
        return 2
    if failures:
        print("[loop] %d layer(s) failed" % failures, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
