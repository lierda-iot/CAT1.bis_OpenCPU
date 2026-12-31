#!/usr/bin/env python3
"""Derive - and check - the bench build for every screen whose frame we want.

P1 of the visual plan is "one bench build per screen, then capture": the shipped artefacts
are product builds and do not carry the screenshot command, so each screen needs its own
`BUILD_MODE=app` build with its switches plus LVGL_SCRSHOT_EN=y. That switch list already
lives in matrix.json, which is what the app centre ships from - so the derivation belongs
there rather than in a document that can drift:

    python tools/pack/device_pass.py --plan            # per-screen build + flash + capture
    python tools/pack/device_pass.py --plan --json     # the same, machine readable
    python tools/pack/device_pass.py --check           # exit 1 if the mapping no longer holds

The screen-to-artefact mapping is the part that can rot: rename an artefact and its screen
would silently build the wrong firmware. --check fails on a missing artefact, a missing
switch, or a screen with no mapping.

Exit codes: 0 the plan holds; 1 the mapping or a switch is broken; 2 matrix.json is missing.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import hardware_policy as hardware

PACK = Path(__file__).resolve().parent
PROJECT = PACK.parent.parent
SIM = PROJECT / "sim"
MATRIX = PACK / "matrix.json"

#: The six app screens that have a host baseline, and the artefact whose switches build
#: the screen. Order follows the product's menu ring, as everything else here does.
SCREENS = (
    ("time", "app.watchface"),
    ("baji", "app.baji"),
    ("attuition", "app.attitude"),
    ("salary", "app.salary"),
    ("positioning", "app.map"),
    ("mp3", "app.mp3"),
)

#: The default app needs no APP_* switch - it is what BUILD_MODE=app builds when nothing
#: else is asked for - so its matrix row legitimately has an empty switch list.
DEFAULT_ARTIFACT = "app.baji"

#: The eight demo pages with a host baseline. Their artefact id is demo.<page>, which the
#: check verifies rather than assumes.
DEMO_SCREENS = (
    "progress_bar", "pomodoro", "quiz",
    "tetris", "audio_meter", "battery_ui", "keymon",
)

#: Display demos with no host page at all: their only frame is the one the board takes, so
#: the capture is filed as evidence rather than compared with a baseline. battery_ui and
#: audio_meter used to be here and are now in DEMO_SCREENS - they gained host pages, and a
#: check below fails if one comes back without a baseline or leaves with one.
P3_SCREENS = (
    "lcd", "sc7a20h", "location", "photo_lfs",
    "boot_splash", "salary",
)

#: The screenshot command is not in any product build; the bench build adds it.
SHOT_SWITCH = "LVGL_SCRSHOT_EN=y"
BOARD = ("PROJECT=L_CT4IT02_1698W",)


def load_matrix() -> dict:
    return json.loads(MATRIX.read_text(encoding="utf-8"))


def artifacts_by_id(matrix: dict) -> dict:
    return {row["id"]: row for row in matrix.get("artifacts", [])}


def build_command(row: dict) -> list[str]:
    variant = hardware.variant_for_row(row)
    switches = list(row.get("switches", [])) + [SHOT_SWITCH]
    return ["build.bat", "all", *BOARD, *variant.build_args,
            "BUILD_MODE=%s" % row.get("buildMode", "app"),
            *switches]


def package_name(row: dict) -> str:
    return "%s_%s_%s.binpkg" % (row["kind"], row["name"], row["version"])


def plan(matrix: dict, kind: str = "app") -> list[dict]:
    by_id = artifacts_by_id(matrix)
    steps = []
    pairs = list(SCREENS) if kind in ("app", "all") else []
    if kind in ("demo", "all"):
        pairs += [(page, "demo." + page) for page in DEMO_SCREENS]
    if kind in ("p3", "all"):
        pairs += [(page, "demo." + page) for page in P3_SCREENS]
    for screen, artifact in pairs:
        row = by_id.get(artifact)
        if row is None:
            steps.append({"screen": screen, "artifact": artifact, "problem": "no such artefact"})
            continue
        steps.append({
            "screen": screen,
            "artifact": artifact,
            "title": row.get("title", ""),
            "build": build_command(row),
            "package": package_name(row),
            "flash": ["python", "tools/flashtools/flash_cli/flash.py",
                      "<packages>/" + package_name(row), "--verify", "--post-check"],
            "capture": ["python", "sim/tools/device_capture.py", "--screen", screen,
                        "--work", "out/captured"],
            "ingest": ["python", "sim/tools/ingest_device_frames.py",
                       "--work", "out/captured", "--kind", artifact.split(".")[0]],
        })
    return steps


def check(steps: list[dict]) -> list[str]:
    """The mapping's own contract: artefact exists, switches exist, screen has a baseline."""
    problems = []
    baseline_dir = SIM / "snapshots"
    for step in steps:
        if "problem" in step:
            problems.append("%s: %s (%s)" % (step["screen"], step["problem"], step["artifact"]))
            continue
        is_demo = step["artifact"].startswith("demo.")
        baseline = (baseline_dir / "demo" / ("%s.ppm" % step["screen"])) if is_demo \
            else (baseline_dir / ("app-%s.ppm" % step["screen"]))
        in_p3 = step["screen"] in P3_SCREENS and is_demo
        if in_p3:
            # The whole point of P3 is that no host page exists. If one appears, the frame
            # stops being evidence-only and becomes comparable - which is P2's job.
            if baseline.is_file():
                problems.append("%s: has a host baseline now, so it belongs to --kind demo"
                                % step["screen"])
        elif not baseline.is_file():
            problems.append("%s: no host baseline %s" % (step["screen"], baseline.name))
        if is_demo and step["artifact"] != "demo." + step["screen"]:
            problems.append("%s: artefact %s does not name the page"
                            % (step["screen"], step["artifact"]))
        if SHOT_SWITCH not in step["build"]:
            problems.append("%s: the build has no %s" % (step["screen"], SHOT_SWITCH))
        # App artefacts are selected by APP_*_EN (except the default one, which needs no
        # switch at all); demo artefacts by HWDEMO_*_EN.
        wanted_prefix = "HWDEMO_" if is_demo else "APP_"
        names_switch = any(token.startswith(wanted_prefix) for token in step["build"])
        if not names_switch and step["artifact"] != DEFAULT_ARTIFACT:
            problems.append("%s: the build names no %s switch" % (step["screen"], wanted_prefix))
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true", help="print the per-screen plan")
    parser.add_argument("--json", type=Path, default=None, help="write the plan as JSON")
    parser.add_argument("--check", action="store_true", help="exit 1 if the mapping is broken")
    parser.add_argument("--markers", action="store_true",
                        help="print 'app=N demo=N p3=N all=N' for the document to quote")
    parser.add_argument("--kind", choices=("app", "demo", "p3", "all"), default="app",
                        help="which family to plan (default app)")
    args = parser.parse_args(argv[1:])

    if not MATRIX.is_file():
        print("[pass] no matrix at %s" % MATRIX, file=sys.stderr)
        return 2
    steps = plan(load_matrix(), args.kind)
    problems = check(steps)

    if args.markers:
        # The plan quotes these numbers, so they are printed in the shape a marker line
        # can hold and an L0 case can compare - a hand-written "P3 有 9 页" went stale for
        # three rounds before anyone noticed.
        matrix = load_matrix()
        counts = {kind: len(plan(matrix, kind)) for kind in ("app", "demo", "p3", "all")}
        print("app=%d demo=%d p3=%d all=%d"
              % (counts["app"], counts["demo"], counts["p3"], counts["all"]))
        return 0

    if args.check:
        for problem in problems:
            print("[pass] %s" % problem, file=sys.stderr)
        if problems:
            return 1
        if args.kind == "p3":
            print("[pass] %d evidence-only screen(s) map to an artefact with its switches, "
                  "and none of them has a host baseline" % len(steps))
        else:
            print("[pass] %d screen(s) map to an artefact with its switches, and every one "
                  "has a host baseline" % len(steps))
        return 0

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"screens": steps, "problems": problems},
                                        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.plan or not (args.json is not None):
        for step in steps:
            if "problem" in step:
                print("[pass] %s: %s" % (step["screen"], step["problem"]))
                continue
            print("## %s  (%s)" % (step["screen"], step["artifact"]))
            print("   build   %s" % " ".join(step["build"]))
            print("   flash   %s" % " ".join(step["flash"]))
            print("   capture %s" % " ".join(step["capture"]))
            print("   ingest  %s" % " ".join(step["ingest"]))
    if problems:
        for problem in problems:
            print("[pass] %s" % problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
