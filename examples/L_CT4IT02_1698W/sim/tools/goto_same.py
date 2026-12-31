#!/usr/bin/env python3
"""The frame you arrive at must be the frame you would have built.

The product reaches a page by animating to it (ui_load_scr_animation, the same call the
menu's click handlers make). The simulator can also build a page directly (--screen X).
If those two disagree, every baseline becomes a statement about the path taken rather
than about the page, and the "same screen" claim in the plan collapses into "it looked
fine when I took the picture".

So: snapshot each screen twice - once directly, once after navigating to it from the time
page - and require the two PPM files to be byte-identical.

    python sim/tools/goto_same.py --check     # six screens, exit 1 on any difference
    python sim/tools/goto_same.py --list      # the numbers, including the time screen
    python sim/tools/goto_same.py --selftest  # the comparison itself

The clock is pinned with --time on both runs. Without it the time page differs from
itself for a reason that has nothing to do with navigation (the hands move), and a real
drift would be buried in the noise.

Measured 2026-11-28: five static screens are byte-identical either way; the time page
only matches once its clock is pinned, which is exactly the difference this check exists
to keep visible.

Exit codes: 0 every screen matches, 1 a screen differs, 2 no simulator or bad arguments.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
SIM_DIR = TOOLS.parent
EXE = SIM_DIR / "build" / "sim.exe"
WORK = SIM_DIR / "out" / "goto-same"
SCREENS = ("time", "baji", "attuition", "salary", "positioning", "mp3")
CLOCK = "10:08:30"
FRAMES = 20


def snapshot(exe: Path, screen: str, goto: str | None, path: Path) -> tuple[int, bytes]:
    """(exit code, PPM bytes) for one run; empty bytes when the file was not written."""
    argv = [str(exe), "--scene", "app", "--screen", screen, "--frames", str(FRAMES),
            "--time", CLOCK, "--headless", "--snapshot", str(path), "--snapshot-full"]
    if goto is not None:
        argv += ["--goto", goto]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return 126, b""
    return done.returncode, path.read_bytes() if path.is_file() else b""


def compare(name: str, direct: bytes, via_goto: bytes) -> list[str]:
    """Problems for one screen. Separate from the runs so it can be unit-tested."""
    if not direct or not via_goto:
        return [f"{name}: a run produced no frame (direct {len(direct)} B, "
                f"navigated {len(via_goto)} B)"]
    if direct != via_goto:
        first = next((index for index, (a, b) in enumerate(zip(direct, via_goto))
                      if a != b), min(len(direct), len(via_goto)))
        return [f"{name}: the navigated frame differs from the direct one "
                f"({len(direct)} B vs {len(via_goto)} B, first difference at byte {first})"]
    return []


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12] if data else "-"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="direct frame vs navigated frame")
    parser.add_argument("--check", action="store_true", help="fail on any difference")
    parser.add_argument("--list", action="store_true", help="print the numbers")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--sim", type=Path, default=EXE)
    parser.add_argument("--screens", nargs="*", default=list(SCREENS))
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.sim.is_file():
        print(f"[goto-same] no simulator at {args.sim}; build it first", file=sys.stderr)
        return 2

    WORK.mkdir(parents=True, exist_ok=True)
    rows, failures = [], 0
    for name in args.screens:
        direct_path = WORK / f"{name}-direct.ppm"
        via_path = WORK / f"{name}-navigated.ppm"
        code_a, direct = snapshot(args.sim, name, None, direct_path)
        code_b, via = snapshot(args.sim, "time", name, via_path)
        problems = []
        if code_a != 0 or code_b != 0:
            problems.append(f"{name}: the simulator exited {code_a}/{code_b}")
        problems += compare(name, direct, via)
        rows.append((name, direct, via, problems))
        failures += bool(problems)
        for path in (direct_path, via_path):
            path.unlink(missing_ok=True)

    if args.list or not args.check:
        for name, direct, via, problems in rows:
            print(f"{name:12} direct {len(direct):>7} B {digest(direct)}  "
                  f"navigated {len(via):>7} B {digest(via)}  "
                  f"{'SAME' if not problems else 'DIFF'}")
            for problem in problems:
                print(f"    ! {problem}")

    if args.check:
        if failures:
            for name, _a, _b, problems in rows:
                for problem in problems:
                    print(f"[goto-same] {problem}", file=sys.stderr)
            return 1
        print(f"[goto-same] {len(rows)} screen(s): the navigated frame is byte-identical "
              f"to the directly built one (clock pinned at {CLOCK})")
    return 0


def selftest() -> int:
    good = b"P6\n2 1\n255\n" + bytes(range(12))
    assert compare("x", good, good) == []

    # One byte in the payload is enough: this is a pixel-level claim, not a size claim.
    changed = bytearray(good)
    changed[-1] ^= 0xFF
    problems = compare("x", good, bytes(changed))
    assert problems and "first difference at byte" in problems[0], problems
    assert problems[0].startswith("x: the navigated frame differs"), problems

    # A run that wrote nothing must not read as agreement.
    assert compare("x", b"", good), compare("x", b"", good)
    assert compare("x", good, b""), compare("x", good, b"")

    # Same length, different bytes is the interesting case: a size check would pass it.
    flipped = good[:-1] + bytes([good[-1] ^ 0x01])
    assert len(flipped) == len(good)
    assert compare("x", good, flipped), "a same-size difference was not noticed"

    # Two empty frames are still an error, not a match.
    assert compare("x", b"", b""), compare("x", b"", b"")

    assert SCREENS == ("time", "baji", "attuition", "salary", "positioning", "mp3"), SCREENS
    assert digest(b"") == "-"
    print("[goto-same] selftest ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
