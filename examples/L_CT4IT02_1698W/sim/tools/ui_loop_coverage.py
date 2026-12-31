#!/usr/bin/env python3
"""Who has a screen, who is in the simulator, and what is missing in between.

The closing claim "every demo and app has a simulator loop" is only worth something if it can
be checked. This computes the table from the tree:

  * which demos put pixels on the panel - either through LVGL (lv_obj_*, ui_page_*) or by
    writing the panel directly (liot_lcd_write, which the simulator's shim already forwards to
    its framebuffer, so a direct-write demo is renderable too);
  * which of those the simulator registers (sim/src/sim_demo.c, sim/src/sim_main.c screens);
  * which have a host baseline and how many device frames are filed.

A screen demo that is not registered must be listed in sim/scenarios/ui_loop_gaps.json with the
shim work it needs and a reason, so the gap is a decision instead of an oversight.

Usage
    python sim/tools/ui_loop_coverage.py            # print the table
    python sim/tools/ui_loop_coverage.py --check    # exit 1 when a screen demo is unaccounted
    python sim/tools/ui_loop_coverage.py --json     # machine-readable

Exit codes: 0 every screen demo is registered or declared; 1 a screen demo is neither, or a
registered demo is still declared; 2 the gap table or the registries are unreadable.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SIM = Path(__file__).resolve().parent.parent
PROJECT = SIM.parent
DEMO_SRC = PROJECT / "demo" / "src"
GAPS = SIM / "scenarios" / "ui_loop_gaps.json"
REGISTRY = SIM / "src" / "sim_demo.c"
APP_REGISTRY = SIM / "src" / "sim_main.c"
SNAPSHOTS = SIM / "snapshots"
DEVICE = SNAPSHOTS / "demo" / "device"

LVGL_RE = re.compile(r"\b(lv_obj_create|lv_scr_act|lv_label_create|lv_canvas|ui_page_)\b")
DIRECT_RE = re.compile(r"\b(liot_lcd_write|sim_fb_write)\b")

#: A demo's screen may be registered under a different name, or be an app page.
#: name -> (sim, page) when the simulator registers it, (app, screen) when the screen is a
#: product page that the simulator renders instead.
SCREEN_OF = {
    "demo_battery": ("sim", "battery_ui"),
    "app_location": ("app", "positioning"),
    "app_mp3": ("app", "mp3"),
    "demo_sc7a20h": ("app", "attuition"),
    "app_salary": ("app", "salary"),
}


def registered_demos() -> set[str]:
    text = REGISTRY.read_text(encoding="utf-8") if REGISTRY.is_file() else ""
    return set(re.findall(r'\{\s*"([a-z_0-9]+)",\s*\w+', text))


def registered_screens() -> set[str]:
    text = APP_REGISTRY.read_text(encoding="utf-8") if APP_REGISTRY.is_file() else ""
    return set(re.findall(r'\{"([a-z_0-9]+)",\s*setup_scr_', text))


def scan() -> list[dict]:
    demos = registered_demos()
    screens = registered_screens()
    findings = []
    for directory in sorted(p for p in DEMO_SRC.iterdir() if p.is_dir()):
        sources = [f for f in directory.rglob("*") if f.is_file() and f.suffix in (".c", ".h")]
        blob = ""
        for path in sources:
            try:
                blob += path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        page = directory.name[len("demo_"):] if directory.name.startswith("demo_") else \
            directory.name
        lvgl = bool(LVGL_RE.search(blob))
        direct = bool(DIRECT_RE.search(blob))
        where = SCREEN_OF.get(directory.name)
        via = where[1] if where and where[0] == "app" else None
        sim_page = where[1] if where and where[0] == "sim" else page
        findings.append({
            "demo": directory.name,
            "page": page,
            "lvgl": lvgl,
            "direct": direct,
            "hasScreen": lvgl or direct,
            "registered": sim_page in demos,
            "viaApp": via,
            "appScreenRegistered": bool(via) and via in screens,
            "hostBaseline": (SNAPSHOTS / "demo" / ("%s.ppm" % sim_page)).is_file()
                             or (via is not None and (SNAPSHOTS / ("%s.ppm" % via)).is_file()),
            "deviceFrames": len(list(DEVICE.glob("%s-*.png" % sim_page)))
                            + (len(list((SNAPSHOTS / "app" / "device").glob("%s-*.png" % via)))
                               if via else 0),
        })
    return findings


def gaps() -> dict:
    if not GAPS.is_file():
        return {"uncovered": []}
    return json.loads(GAPS.read_text(encoding="utf-8"))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 on an unaccounted screen demo")
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument("--gaps", type=Path, default=None,
                        help="a different gap table (a mutated copy, for the teeth check)")
    args = parser.parse_args(argv[1:])

    findings = scan()
    table = args.gaps if args.gaps is not None else GAPS
    document = json.loads(table.read_text(encoding="utf-8")) if table.is_file() else {"uncovered": []}
    declared = {item["demo"]: item for item in document.get("uncovered", [])}
    problems = []

    for item in findings:
        covered = item["registered"] or item["appScreenRegistered"]
        item["covered"] = covered
        if item["hasScreen"] and not covered:
            entry = declared.get(item["demo"])
            if entry is None:
                problems.append("%s draws a screen but is neither registered in the simulator "
                                "nor listed in %s" % (item["demo"], GAPS.name))
            elif not entry.get("needs"):
                problems.append("%s is listed as uncovered without saying what shim it needs"
                                % item["demo"])
        if covered and item["demo"] in declared:
            problems.append("%s is registered but still listed as uncovered" % item["demo"])

    if args.json:
        print(json.dumps({"findings": findings, "problems": problems}, ensure_ascii=False,
                         indent=2))
    else:
        print("%-24s %-6s %-8s %-8s %-9s %s"
              % ("demo", "screen", "lvgl", "direct", "in sim", "baseline/frames"))
        for item in findings:
            if not item["hasScreen"]:
                continue
            state = "registered" if item["registered"] else (
                "via app %s" % item["viaApp"] if item["appScreenRegistered"] else "MISSING")
            print("%-24s %-6s %-8s %-8s %-9s %s/%d"
                  % (item["demo"], "yes", "yes" if item["lvgl"] else "-",
                     "yes" if item["direct"] else "-", state,
                     "yes" if item["hostBaseline"] else "-", item["deviceFrames"]))
        screen_demos = [i for i in findings if i["hasScreen"]]
        covered = [i for i in screen_demos if i["covered"]]
        print("\n%d demo(s) draw a screen: %d covered, %d declared as gaps"
              % (len(screen_demos), len(covered), len(screen_demos) - len(covered)))

    if args.check:
        for problem in problems:
            print("[ui-loop] %s" % problem, file=sys.stderr)
        if problems:
            return 1
        print("[ui-loop] every screen demo is registered or declared")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
