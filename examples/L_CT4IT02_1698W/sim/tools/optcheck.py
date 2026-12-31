#!/usr/bin/env python3
"""Do the same sources render the same pixels at a different -O level?

This is not curiosity.  When a device frame and a host frame differ, one of the
suspects is "the host compiler decided differently" - and until that is ruled
out, every discrepancy costs time to triage.  The cheap way to rule it out is to
build the simulator twice, render the same eight frames, and compare bytes.

    python tools/optcheck.py               # -O0 vs -O2, all eight baselines
    python tools/optcheck.py --levels 2 s  # -O2 vs -Os
    python tools/optcheck.py --selftest     # command wiring only, no compiler

Each level gets its own object tree and executable name (build.py --opt), because
sharing objects between levels would answer the question with the wrong answer.

What a mismatch would mean: the rendering depends on undefined behaviour or on
floating-point contraction, and then the host can never be the reference for a
device by itself - the comparison would need a tolerance.  What a match means:
for these eight frames, the pixel path is deterministic at source level, so a
device/host difference is the device's or the platform layer's.
Exit codes: 0 byte-identical (or skipped), 1 the frames differ, 2 environment problem.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
TOOLS = Path(__file__).resolve().parent
WORK = SIM_DIR / "out" / "optcheck"

sys.path.insert(0, str(TOOLS))
import baselines  # noqa: E402  (single source of truth for what to render)


class CheckError(Exception):
    pass


def exe_for(level: str) -> Path:
    name = "sim.exe" if sys.platform.startswith("win") else "sim"
    suffix = "" if level == "2" else f"-o{level}"
    stem = name[:-4] if name.endswith(".exe") else name
    tail = ".exe" if name.endswith(".exe") else ""
    return SIM_DIR / "build" / f"{stem}{suffix}{tail}"


def build_command(level: str) -> list[str]:
    return [sys.executable, str(TOOLS / "build.py"), "--opt", level]


def render_command(exe: Path, entry, snapshot: Path) -> list[str]:
    _, entry_args, _ = entry
    return [str(exe), *entry_args, "--headless", "--snapshot", str(snapshot), "--snapshot-full"]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render_all(level: str, entries) -> dict[str, Path]:
    exe = exe_for(level)
    if not exe.is_file():
        raise CheckError(f"no executable at {exe}: run tools/build.py --opt {level}")
    folder = WORK / f"o{level}"
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for entry in entries:
        name = entry[0]
        path = folder / f"{name}.ppm"
        completed = subprocess.run(render_command(exe, entry, path),
                                   capture_output=True, text=True)
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout).strip().splitlines()
            raise CheckError(f"{level}/{name}: render failed: "
                             f"{tail[-1] if tail else completed.returncode}")
        out[name] = path
    return out


def compare(left: dict[str, Path], right: dict[str, Path]) -> int:
    different = 0
    print(f"{'frame':16} {'sha256 (first 12)':14} {'left':14} right")
    for name in left:
        a, b = digest(left[name]), digest(right[name])
        same = a == b
        if not same:
            different += 1
        print(f"{name:16} {'same' if same else 'DIFFERS':14} {a[:12]:14} {b[:12]}")
    return different


def selftest() -> int:
    entries = baselines.ENTRIES
    assert len(entries) >= 8, len(entries)
    # By name: the baseline table is append-ordered and a new entry at the front used to
    # change what this test was measuring without saying so.
    probe = next(entry for entry in entries if entry[0] == "ui")
    for level in ("0", "2", "s"):
        command = build_command(level)
        assert command[-2:] == ["--opt", level], command
        exe = exe_for(level)
        assert exe.name == ("sim.exe" if level == "2" else f"sim-o{level}.exe"), exe.name
        assert "o2" not in exe.name or level == "2", exe.name
        render = render_command(exe, probe, WORK / "probe.ppm")
        assert render[0].endswith(exe.name), render
        assert "--snapshot" in render and "--headless" in render, render
        assert render[1:3] == ["--scene", "ui"], render
    # Distinct levels must not share an executable, or the test measures itself.
    names = {exe_for(level).name for level in ("0", "2", "s")}
    assert len(names) == 3, names
    print("[optcheck] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="-O level vs rendered pixels")
    parser.add_argument("--levels", nargs=2, default=["0", "2"],
                        choices=("0", "1", "2", "3", "s"))
    parser.add_argument("--build", action="store_true",
                        help="build both levels first (a full -O0 build is ~70 s)")
    parser.add_argument("--skip-missing", action="store_true",
                        help="exit 0 with an explicit note when a level has not been "
                             "built (a clean checkout has only the default level)")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    missing = [level for level in args.levels if not exe_for(level).is_file()]
    if missing:
        message = (f"no executable for -O{missing[0]}: build it with "
                   f"tools/build.py --opt {missing[0]}")
        if args.skip_missing:
            print(f"[optcheck] {message}: SKIPPED, no level compared")
            return 0
        print(f"[optcheck] {message}", file=sys.stderr)
        return 2

    try:
        if args.build:
            for level in args.levels:
                print(f"[optcheck] building -O{level} ...")
                completed = subprocess.run(build_command(level),
                                           capture_output=True, text=True)
                if completed.returncode != 0:
                    tail = (completed.stderr or completed.stdout).strip().splitlines()
                    raise CheckError(f"build -O{level} failed: "
                                     f"{tail[-1] if tail else completed.returncode}")
                print(f"[optcheck] {completed.stdout.strip().splitlines()[-1]}")
        left = render_all(args.levels[0], baselines.ENTRIES)
        right = render_all(args.levels[1], baselines.ENTRIES)
    except CheckError as error:
        print(f"[optcheck] {error}", file=sys.stderr)
        return 2

    print(f"[optcheck] -O{args.levels[0]} vs -O{args.levels[1]}")
    different = compare(left, right)
    if different:
        print(f"[optcheck] {different} of {len(left)} frame(s) differ: the pixel path "
              f"depends on the optimisation level", file=sys.stderr)
        return 1
    print(f"[optcheck] all {len(left)} frame(s) byte-identical across -O"
          f"{args.levels[0]} and -O{args.levels[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
