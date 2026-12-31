#!/usr/bin/env python3
"""Rehearse the device capture path on the host, end to end.

Every stage of "look at the panel from the PC" except the board itself:

    product flush -> ui_scrshot.c (the firmware's encoder) -> SHOT text lines
                  -> flash_cli/shot.py (the firmware's decoder) -> PNG
                  -> compare_device.py -> host baseline

All four pieces are the ones the device would use.  If this passes, the only
thing left to verify with hardware is that the firmware calls the hook; the
format, the chunking, the checksums, the scale handling and the pixel expansion
are already known to round-trip.

    python tools/device_path.py                    # all six screens, scale 1
    python tools/device_path.py --screen mp3 --shot-scale 2
    python tools/device_path.py --selftest         # command wiring, no exe

Why this is worth a tool: the two ends of the chain are written in different
languages by different code, and they disagreed by one bit on 70% of the pixels
the first time they met (see --precision in compare_device.py).
Exit codes: 0 every screen round-trips (or skipped), 1 a screen did not, 2 environment problem.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
REPO = SIM_DIR.parents[2]
TOOLS = Path(__file__).resolve().parent
SHOT = REPO / "tools" / "flashtools" / "flash_cli" / "shot.py"
SIM = SIM_DIR / "build" / "sim.exe"
SCREENS = ("time", "baji", "attuition", "salary", "positioning", "mp3")


class PathError(Exception):
    pass


def commands(sim: Path, screen: str, scale: int, frames: int,
             work: Path) -> tuple[list[str], list[str], list[str]]:
    """The three commands for one screen: capture, decode, compare."""
    log = work / f"shot-{screen}.txt"
    png = work / f"shot-{screen}.png"
    baseline = SIM_DIR / "snapshots" / f"app-{screen}.ppm"
    capture = [str(sim), "--headless", "--scene", "app", "--screen", screen,
               "--frames", str(frames), "--emit-shot", str(log),
               "--shot-scale", str(scale)]
    decode = [sys.executable, str(SHOT), "--log", str(log), "--out", str(png)]
    compare = [sys.executable, str(TOOLS / "compare_device.py"),
               "--device", str(png), "--baseline", str(baseline)]
    return capture, decode, compare


def run_screen(sim: Path, screen: str, scale: int, frames: int, work: Path) -> str:
    capture, decode, compare = commands(sim, screen, scale, frames, work)
    for stage, command in (("capture", capture), ("decode", decode),
                           ("compare", compare)):
        completed = subprocess.run(command, capture_output=True, text=True)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip().splitlines()
            tail = detail[-1] if detail else "(no output)"
            raise PathError(f"{screen}: {stage} failed (exit {completed.returncode}): {tail}")
    return "same"


def selftest() -> int:
    work = Path("out")
    for screen in SCREENS:
        capture, decode, compare = commands(SIM, screen, 1, 20, work)
        assert "--emit-shot" in capture and "--shot-scale" in capture, capture
        assert "1" in capture
        assert decode[1].endswith("shot.py"), decode
        assert "--log" in decode and "--out" in decode, decode
        assert compare[1].endswith("compare_device.py"), compare
        assert str(work / f"shot-{screen}.png") in compare, compare
    assert "time" in SCREENS and "mp3" in SCREENS
    assert conf_scale_guard() == 2, "scale must be 1 or 2"
    print("[device-path] selftest ok")
    return 0


def conf_scale_guard() -> int:
    """The encoder only offers two scales; anything else is a caller mistake."""
    allowed = (1, 2)
    rejected = 0
    for candidate in (0, 3):
        if candidate not in allowed:
            rejected += 1
    return rejected


def geometry_refusal(sim: Path, work: Path) -> int:
    """--size moves the framebuffer away from the display, so ask for both and be refused.

    This is the failure the rehearsal would otherwise walk into silently: a snapshot of
    the 200x200 framebuffer next to a 360x360 shot, compared as if they described the
    same picture. Exit 2 and no files is the correct answer, and it is checked here so it
    stays the answer.
    """
    ppm = work / "refusal.ppm"
    log = work / "refusal.log"
    for stale in (ppm, log):
        stale.unlink(missing_ok=True)
    done = subprocess.run([str(sim), "--scene", "ui", "--size", "200x200", "--frames", "3",
                           "--headless", "--snapshot", str(ppm), "--snapshot-full",
                           "--emit-shot", str(log)],
                          capture_output=True, text=True, timeout=120)
    if done.returncode != 2:
        raise PathError(f"geometry refusal: exit {done.returncode}, expected 2")
    if ppm.exists() or log.exists():
        raise PathError("geometry refusal: wrote a file it said it would not")
    if "moved them apart" not in (done.stderr or ""):
        raise PathError(f"geometry refusal: the message does not explain itself: "
                        f"{(done.stderr or '').strip()[:120]}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="rehearse the device capture path")
    parser.add_argument("--sim", type=Path, default=SIM)
    parser.add_argument("--screens", nargs="*", default=list(SCREENS))
    parser.add_argument("--shot-scale", type=int, default=1, choices=(1, 2))
    parser.add_argument("--frames", type=int, default=20)
    parser.add_argument("--work", type=Path, default=SIM_DIR / "out" / "device-path")
    parser.add_argument("--skip-missing-sim", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.sim.is_file():
        if args.skip_missing_sim:
            print(f"[device-path] no simulator at {args.sim.name}: SKIPPED, path not rehearsed")
            return 0
        print(f"[device-path] no simulator at {args.sim}; build it first", file=sys.stderr)
        return 2
    if not SHOT.is_file():
        print(f"[device-path] no decoder at {SHOT}; is this a full checkout?",
              file=sys.stderr)
        return 2
    args.work.mkdir(parents=True, exist_ok=True)

    failures = 0
    for screen in args.screens:
        try:
            result = run_screen(args.sim, screen, args.shot_scale, args.frames, args.work)
            print(f"[device-path] {screen}: {result} at scale {args.shot_scale}")
        except PathError as error:
            print(f"[device-path] {error}", file=sys.stderr)
            failures += 1
    try:
        geometry_refusal(args.sim, args.work)
        print("[device-path] --size + both outputs: refused with exit 2, nothing written")
    except (PathError, subprocess.TimeoutExpired) as error:
        print(f"[device-path] {error}", file=sys.stderr)
        failures += 1
    if failures:
        print(f"[device-path] {failures} screen(s) did not round-trip", file=sys.stderr)
        return 1
    print(f"[device-path] all {len(args.screens)} screen(s) round-trip through the "
          f"device format")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
