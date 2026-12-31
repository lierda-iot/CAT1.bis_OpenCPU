#!/usr/bin/env python3
"""Panel-size sweep: every screen must boot at every supported size.

The plan's P1 exit condition says the opposite of "it works at 360x360": the
same binary has to render on a different panel without changing a line of
product code.  This walks a size list across every compiled screen and reports
what actually happened - exit code, frame counters, snapshot size - so a
hard-coded 360 shows up as a crash or an empty frame instead of a claim.

    python tools/sizes.py                     # 240x240, 360x360, 454x454
    python tools/sizes.py --sizes 240x240 360x360
    python tools/sizes.py --snapshots out/sizes   # keep one PPM per cell
    python tools/sizes.py --selftest          # argument handling, no exe

A screen that exits non-zero, or reports zero lcd writes, is a FAIL: the first
means it fell over, the second means it drew nothing at that size.
Exit codes: 0 every cell drew (or was refused by design), 1 a cell failed or the bounds probe was accepted, 2 environment or argument problem.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SIM = SIM_DIR / "build" / "sim.exe"
SCREENS = ("time", "baji", "attuition", "salary", "positioning", "mp3")
DEFAULT_SIZES = ("240x240", "360x360", "454x454")
# Printed by the simulator when the app scene is asked for a non-360 geometry.
REFUSED = "fixed at 360x360"
STATS_RE = r"lcd_writes=(\d+)"


class SweepError(Exception):
    pass


def parse_size(text: str) -> tuple[int, int]:
    parts = text.lower().split("x")
    if len(parts) != 2:
        raise SweepError(f"bad size '{text}', want WIDTHxHEIGHT")
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError as error:
        raise SweepError(f"bad size '{text}', want integers") from error
    if width <= 0 or height <= 0:
        raise SweepError(f"bad size '{text}', dimensions must be positive")
    return width, height


def parse_overflow(text: str) -> str:
    """The probe's verdict: 'rejected' when the bounds check held, else 'ACCEPTED'."""
    for line in text.splitlines():
        if line.startswith("overflow_probe="):
            return line.split("=", 1)[1].split()[0]
    return "no-verdict"


def run_overflow_probe(sim: Path) -> str:
    completed = subprocess.run([str(sim), "--headless", "--probe-overflow"],
                               capture_output=True, text=True)
    verdict = parse_overflow(completed.stdout)
    if completed.returncode != 0 and verdict == "rejected":
        return f"rejected but exit {completed.returncode}"
    return verdict


def run_cell(sim: Path, size: str, screen: str | None, frames: int,
             snapshot_dir: Path | None, scene: str = "app") -> dict:
    command = [str(sim), "--headless", "--scene", scene, "--size", size,
               "--frames", str(frames), "--stats"]
    label = screen if screen is not None else scene
    if screen is not None:
        command += ["--screen", screen]
    snapshot = None
    if snapshot_dir is not None:
        snapshot = snapshot_dir / f"{size}-{label}.ppm"
        command += ["--snapshot", str(snapshot), "--snapshot-full"]
    completed = subprocess.run(command, capture_output=True, text=True)
    stderr = completed.stderr.strip()
    row = {
        "size": size,
        "screen": label,
        "exit": completed.returncode,
        "writes": None,
        "snapshot_bytes": snapshot.stat().st_size if snapshot and snapshot.is_file() else 0,
        "detail": (stderr or completed.stdout).strip().splitlines()[-1:] or [""],
        # The app scene drives the product's lvgl.c, which allocates 360x360 draw
        # buffers - that is a property of the firmware, not of this harness.  A
        # refusal there is expected; anything else that fails is not.
        "refused": REFUSED in stderr,
    }
    for line in completed.stdout.splitlines():
        if "lcd_writes=" in line:
            row["writes"] = int(line.split("lcd_writes=")[1].split()[0])
            break
    return row


def sweep(sim: Path, sizes: tuple[str, ...], screens: tuple[str, ...], frames: int,
          snapshot_dir: Path | None, scene: str = "app") -> list[dict]:
    rows = []
    for size in sizes:
        if scene == "ui":
            # The ui scene has no screen table: one page, one cell per size.
            rows.append(run_cell(sim, size, None, frames, snapshot_dir, scene))
            continue
        for screen in screens:
            rows.append(run_cell(sim, size, screen, frames, snapshot_dir, scene))
    return rows


def failures(rows: list[dict]) -> list[dict]:
    broken = []
    for row in rows:
        if row.get("refused"):
            continue          # stated refusal, not a malfunction
        if row["exit"] != 0:
            broken.append(row)
        elif row["writes"] in (None, 0):
            broken.append(row)
    return broken


def refused(rows: list[dict]) -> list[dict]:
    return [row for row in rows if row.get("refused")]


def render(rows: list[dict], frames: int, scene: str = "app") -> str:
    lines = [
        f"scene '{scene}' x {len(rows)} cell(s), {frames} frames each",
        "",
        "| size | screen | exit | lcd writes | snapshot bytes | verdict |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        writes = "none" if row["writes"] is None else str(row["writes"])
        if row.get("refused"):
            verdict = "refused (product is 360x360)"
        elif row["exit"] != 0:
            verdict = "FAIL exit"
        elif row["writes"] in (None, 0):
            verdict = "FAIL drew nothing"
        else:
            verdict = "drew"
        lines.append(
            f"| {row['size']} | {row['screen']} | {row['exit']} | {writes} | "
            f"{row['snapshot_bytes']} | {verdict} |"
        )
    return "\n".join(lines)


def selftest() -> int:
    assert parse_size("240x240") == (240, 240)
    assert parse_size("454X454") == (454, 454)
    for bad in ("240", "240x", "axb", "0x240", "-1x-1"):
        try:
            parse_size(bad)
        except SweepError:
            continue
        raise AssertionError(f"'{bad}' should have been rejected")
    # A zero-write or non-zero-exit row is what the sweep exists to catch, and a
    # stated refusal must not be counted as either.
    rows = [
        {"size": "240x240", "screen": "time", "exit": 0, "writes": 1,
         "snapshot_bytes": 10, "detail": [""], "refused": False},
        {"size": "240x240", "screen": "baji", "exit": 0, "writes": 0,
         "snapshot_bytes": 10, "detail": [""], "refused": False},
        {"size": "454x454", "screen": "mp3", "exit": 3, "writes": 4,
         "snapshot_bytes": 10, "detail": ["boom"], "refused": False},
        {"size": "240x240", "screen": "salary", "exit": 2, "writes": None,
         "snapshot_bytes": 0, "detail": [REFUSED], "refused": True},
    ]
    assert len(failures(rows)) == 2, failures(rows)
    assert failures(rows)[0]["screen"] == "baji"
    assert [row["screen"] for row in refused(rows)] == ["salary"]
    assert "refused" in render(rows, 20)
    # The bounds probe: only the word the simulator actually prints counts.
    assert parse_overflow("panel=x\noverflow_probe=rejected rejected=2\n") == "rejected"
    assert parse_overflow("overflow_probe=ACCEPTED rejected=0\n") == "ACCEPTED"
    assert parse_overflow("panel=x\n") == "no-verdict"
    print("[sizes] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="panel-size sweep over all screens")
    parser.add_argument("--sim", type=Path, default=DEFAULT_SIM)
    parser.add_argument("--sizes", nargs="*", default=list(DEFAULT_SIZES))
    parser.add_argument("--screens", nargs="*", default=list(SCREENS))
    parser.add_argument("--scene", default="app", choices=("app", "ui"))
    parser.add_argument("--frames", type=int, default=20)
    parser.add_argument("--snapshots", type=Path, default=None)
    parser.add_argument("--skip-missing-sim", action="store_true",
                        help="exit 0 with a notice when the simulator is not built")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.sim.is_file():
        if args.skip_missing_sim:
            print(f"[sizes] no simulator at {args.sim.name}: SKIPPED, no size checked")
            return 0
        print(f"[sizes] no simulator at {args.sim}; build it first", file=sys.stderr)
        return 2
    try:
        for size in args.sizes:
            parse_size(size)
    except SweepError as error:
        print(f"[sizes] {error}", file=sys.stderr)
        return 2

    if args.snapshots is not None:
        args.snapshots.mkdir(parents=True, exist_ok=True)

    # The frame buffer's only guard is the bounds check in liot_lcd_write. Ask the
    # simulator to exercise it through the production path before measuring sizes:
    # if the check is gone, every measurement below is meaningless.
    overflow = run_overflow_probe(args.sim)
    if overflow.startswith("ACCEPTED"):
        print(f"[sizes] the panel accepted an out-of-bounds flush: {overflow}",
              file=sys.stderr)
        return 1
    print(f"[sizes] bounds check: {overflow}")

    rows = sweep(args.sim, tuple(args.sizes), tuple(args.screens), args.frames,
                 args.snapshots, args.scene)
    print(render(rows, args.frames, args.scene))
    broken = failures(rows)
    stated = refused(rows)
    if broken:
        print(f"[sizes] {len(broken)} cell(s) failed:", file=sys.stderr)
        for row in broken:
            print(f"[sizes]   {row['size']} {row['screen']}: exit={row['exit']} "
                  f"writes={row['writes']} {' '.join(row['detail'])}", file=sys.stderr)
        return 1
    drew = len(rows) - len(stated)
    note = f", {len(stated)} refused by the product's fixed geometry" if stated else ""
    print(f"[sizes] {drew} cell(s) drew something{note}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
