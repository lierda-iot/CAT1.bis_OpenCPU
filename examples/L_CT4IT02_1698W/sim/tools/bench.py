#!/usr/bin/env python3
"""Frame-time baseline for the host simulator.

Runs every compiled app screen twice and reports the second run: two runs that
disagree by more than a few percent mean the machine was busy, and the number is
not worth writing down.

Two numbers per screen:

  idle/uS   what the loop costs when nothing is dirty.  A small number here means
            the renderer is not doing work it was not asked to do.
  full/uS   what a full 360x360 render costs, forced with --invalidate.  This is
            the frame the dirty-rect work in the plan (O1/O2) is measured against.

Usage, from examples/L_CT4IT02_1698W/sim:

    python tools/bench.py                      # all screens, writes out/p2-frametime.txt
    python tools/bench.py --frames 300         # longer sample
    python tools/bench.py --selftest           # parser only, no exe needed

The report records the compiler, backend and size, and is meant to be re-run on
the machine that cares - absolute microseconds from one box are not a budget for
another.
Exit codes: 0 ok, 2 environment or argument problem.
"""

from __future__ import annotations

import argparse
import platform
import re
import subprocess
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SIM = SIM_DIR / "build" / "sim.exe"
DEFAULT_OUT = SIM_DIR / "out" / "p2-frametime.txt"

SCREENS = ("time", "baji", "attuition", "salary", "positioning", "mp3")
TIMING_RE = re.compile(
    r"timing frames=(?P<frames>\d+) build_us=(?P<build>\d+) "
    r"first_frame_us=(?P<first>\d+) steady_us=(?P<steady>[0-9.]+)"
)


class BenchError(Exception):
    pass


def parse_timing(text: str) -> dict[str, float]:
    match = TIMING_RE.search(text)
    if match is None:
        raise BenchError("no timing line in the simulator output")
    return {
        "frames": int(match.group("frames")),
        "build_us": int(match.group("build")),
        "first_frame_us": int(match.group("first")),
        "steady_us": float(match.group("steady")),
    }


def run_once(sim: Path, screen: str, frames: int) -> dict[str, float]:
    base = ["--headless", "--scene", "app", "--screen", screen]
    idle = parse_timing(
        _capture(sim, base + ["--timing", "--frames", str(frames)])
    )
    full = parse_timing(
        _capture(sim, base + ["--timing", "--invalidate", "--frames", str(frames)])
    )
    return {
        "idle_first_us": idle["first_frame_us"],
        "idle_steady_us": idle["steady_us"],
        "full_first_us": full["first_frame_us"],
        "full_steady_us": full["steady_us"],
    }


def _capture(sim: Path, args: list[str]) -> str:
    completed = subprocess.run([str(sim), *args], capture_output=True, text=True)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise BenchError(f"simulator exited {completed.returncode} for {' '.join(args)}"
                         + (f"\n{detail}" if detail else ""))
    return completed.stdout


def measure(sim: Path, screens: tuple[str, ...], frames: int, repeat: int) -> list[dict]:
    """Sample each screen `repeat` times and keep the fastest full-frame run.

    Taking the minimum rather than the last run is deliberate: a busy machine can
    only make a frame slower, never faster, so the fastest sample is the closest
    thing to the screen's own cost.  The spread across samples is reported so a
    noisy row can be recognised instead of trusted.
    """
    rows = []
    for screen in screens:
        samples = [run_once(sim, screen, frames) for _ in range(max(repeat, 1))]
        best = min(samples, key=lambda s: s["full_steady_us"])
        row = {"screen": screen}
        row.update(best)
        row["spread_pct"] = _spread(
            min(s["full_steady_us"] for s in samples),
            max(s["full_steady_us"] for s in samples),
        )
        rows.append(row)
    return rows


def _spread(a: float, b: float) -> float:
    high = max(a, b)
    low = min(a, b)
    if high <= 0.0:
        return 0.0
    return (high - low) * 100.0 / high


def render(rows: list[dict], frames: int, sim: Path, repeat: int) -> str:
    lines = [
        "# Host frame time, six app screens",
        "",
        f"frames per run : {frames} (fastest of {repeat} run(s), see spread)",
        f"backend        : sdl, 360x360 RGB565",
        f"build          : {platform.system()} {platform.machine()}, "
        f"python {platform.python_version()}",
        f"simulator      : {sim.name}",
        "",
        "idle = nothing dirty (the loop alone); full = --invalidate every frame.",
        "",
        "| screen | idle first us | idle steady us | full first us | full steady us | spread |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| {screen} | {idle_first_us:.0f} | {idle_steady_us:.1f} | "
            "{full_first_us:.0f} | {full_steady_us:.1f} | {spread:.1f}% |".format(
                screen=row["screen"],
                idle_first_us=row["idle_first_us"],
                idle_steady_us=row["idle_steady_us"],
                full_first_us=row["full_first_us"],
                full_steady_us=row["full_steady_us"],
                spread=row.get("spread_pct", 0.0),
            )
        )
    lines += [
        "",
        "Notes:",
        "",
        "- These are host microseconds, not device milliseconds. They compare screens",
        "  and revisions on one machine; they are not a device budget.",
        "- A spread above ~20% means the box was busy; re-run before trusting the row.",
        "- The device refresh is 16 ms (lv_conf.h), so any full-frame number below",
        "  16000 us still leaves the panel as the bottleneck on this host.",
        "",
    ]
    return "\n".join(lines)


def selftest() -> int:
    sample = ("panel=gc9b72 shape=round size=360x360 backend=sdl\n"
              "timing frames=100 build_us=585 first_frame_us=1429 steady_us=17.0\n")
    parsed = parse_timing(sample)
    assert parsed["frames"] == 100, parsed
    assert parsed["build_us"] == 585, parsed
    assert parsed["first_frame_us"] == 1429, parsed
    assert abs(parsed["steady_us"] - 17.0) < 1e-9, parsed
    try:
        parse_timing("panel=x\n")
    except BenchError:
        pass
    else:
        raise AssertionError("a missing timing line must raise")
    # A spread is symmetric and never negative.
    assert _spread(10.0, 10.0) == 0.0
    assert abs(_spread(10.0, 12.0) - (2.0 / 12.0 * 100.0)) < 1e-9
    # Displayed paths are sim-relative and carry no drive letter or leading slash.
    for sample in (SIM_DIR / "out" / "p2-frametime.txt", Path("out/x.txt")):
        shown = display_path(sample)
        assert ":" not in shown and not shown.startswith("/"), shown
        assert shown.endswith("p2-frametime.txt") or shown.endswith("x.txt"), shown
    print("[bench] selftest ok")
    return 0


def display_path(path: Path) -> str:
    """Relative to sim/, with forward slashes: the same shape run.py prints.

    A path in a message outlives the machine it was produced on; the repository
    rule is no absolute paths, and this is the one place bench printed one.
    """
    try:
        return path.resolve().relative_to(SIM_DIR).as_posix()
    except ValueError:
        return path.name


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="host frame-time baseline")
    parser.add_argument("--sim", type=Path, default=DEFAULT_SIM)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--frames", type=int, default=120)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--screens", nargs="*", default=list(SCREENS))
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.sim.is_file():
        print(f"[bench] no simulator at {args.sim}; build it first", file=sys.stderr)
        return 2
    if args.frames < 2:
        print("[bench] --frames needs at least 2", file=sys.stderr)
        return 2

    try:
        rows = measure(args.sim, tuple(args.screens), args.frames, args.repeat)
    except BenchError as error:
        print(f"[bench] {error}", file=sys.stderr)
        return 2

    report = render(rows, args.frames, args.sim, args.repeat)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(report)
    print(f"[bench] written: {display_path(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
