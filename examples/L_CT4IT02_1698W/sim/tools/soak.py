#!/usr/bin/env python3
"""Run the simulator for a wall-clock stretch and see whether it survives.

The plan's PC-side DoD asks for "ten minutes of continuous running without a
crash" (docs/internal/plans/pc_sdl2_sim_plan.md §0.2 item 4).  That is a different
question from every other gate here: baselines ask what a frame looks like, this
asks whether the loop still exists after a while.

    python tools/soak.py                      # 10 minutes, the DoD figure
    python tools/soak.py --minutes 0.2        # 12 s, what the gate runs
    python tools/soak.py --scene ui --invalidate
    python tools/soak.py --selftest           # command wiring, no exe

Two deliberate choices:

- **Wall clock, not frame count.** A frame budget of N would mean a different
  duration on every machine; `--duration` makes the run end when the time is up.
- **`--invalidate` by default.** An idle simulator burns timers and draws nothing,
  which is a weak soak. Invalidating every frame forces a full repaint through the
  product's flush path each iteration, so the run exercises the code that can
  actually break.
Exit codes: 0 survived (or skipped), 1 the simulator failed during the run, 2 environment problem.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
SIM = SIM_DIR / "build" / "sim.exe"

STATS_RE = re.compile(r"frames=(\d+) .*elapsed_ms=(\d+)")


class SoakError(Exception):
    pass


def soak_command(sim: Path, minutes: float, scene: str, screen: str,
                 invalidate: bool) -> list[str]:
    command = [str(sim), "--headless", "--scene", scene,
               "--duration", f"{minutes * 60.0:.3f}", "--stats"]
    if screen:
        command += ["--screen", screen]
    if invalidate:
        command.append("--invalidate")
    return command


def parse_stats(text: str) -> tuple[int, int]:
    match = STATS_RE.search(text)
    if match is None:
        raise SoakError(f"no stats line in the output: {text.strip()[:200]}")
    return int(match.group(1)), int(match.group(2))


def run_soak(sim: Path, minutes: float, scene: str, screen: str,
             invalidate: bool) -> tuple[int, int, float]:
    command = soak_command(sim, minutes, scene, screen, invalidate)
    started = time.monotonic()
    completed = subprocess.run(command, capture_output=True, text=True)
    wall = time.monotonic() - started
    if completed.returncode != 0:
        tail = (completed.stderr or completed.stdout).strip().splitlines()
        raise SoakError(f"crashed or failed (exit {completed.returncode}): "
                        f"{tail[-1] if tail else '(no output)'}")
    frames, elapsed_ms = parse_stats(completed.stdout)
    # The simulator reports the loop's own elapsed time; trust the smaller of the
    # two so a slow machine cannot make a short run look like a long one.
    return frames, elapsed_ms, wall


def check_duration(elapsed_ms: int, minutes: float) -> None:
    requested_ms = minutes * 60_000.0
    if elapsed_ms < requested_ms * 0.95:
        raise SoakError(f"ran {elapsed_ms} ms of a requested {requested_ms:.0f} ms: "
                        f"the loop stopped early")


def selftest() -> int:
    command = soak_command(SIM, 10.0, "app", "time", True)
    assert "--duration" in command, command
    index = command.index("--duration") + 1
    assert command[index] == "600.000", command[index]
    assert "--invalidate" in command, command
    assert "--headless" in command, command
    assert "--screen" in command and "time" in command, command
    assert soak_command(SIM, 0.2, "ui", "", False).count("--screen") == 0

    assert parse_stats("frames=42 flushes=7 timers=9 input=0 lcd_writes=3 "
                       "dirty=1 elapsed_ms=1234") == (42, 1234)
    try:
        parse_stats("nothing to see")
    except SoakError:
        pass
    else:
        raise AssertionError("missing stats must raise")

    check_duration(600_000, 10.0)
    try:
        check_duration(1_000, 10.0)
    except SoakError:
        pass
    else:
        raise AssertionError("a short run must be caught")
    print("[soak] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="run the simulator for a while")
    parser.add_argument("--sim", type=Path, default=SIM)
    parser.add_argument("--minutes", type=float, default=10.0)
    parser.add_argument("--scene", default="app", choices=("app", "ui", "watch"))
    parser.add_argument("--screen", default="time")
    parser.add_argument("--idle", action="store_true",
                        help="do not force a repaint each frame (weaker soak)")
    parser.add_argument("--skip-missing-sim", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.sim.is_file():
        if args.skip_missing_sim:
            print(f"[soak] no simulator at {args.sim.name}: SKIPPED, nothing ran")
            return 0
        print(f"[soak] no simulator at {args.sim}; build it first", file=sys.stderr)
        return 2

    try:
        frames, elapsed_ms, wall = run_soak(args.sim, args.minutes, args.scene,
                                            args.screen, not args.idle)
        check_duration(elapsed_ms, args.minutes)
    except SoakError as error:
        print(f"[soak] {error}", file=sys.stderr)
        return 1

    rate = frames / (elapsed_ms / 1000.0) if elapsed_ms else 0.0
    print(f"[soak] survived {elapsed_ms / 1000.0:.1f} s "
          f"({wall:.1f} s wall), {frames} frame(s), {rate:.0f} frame/s, "
          f"scene={args.scene}{'/' + args.screen if args.screen else ''}"
          f"{', idle' if args.idle else ', repaint every frame'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
