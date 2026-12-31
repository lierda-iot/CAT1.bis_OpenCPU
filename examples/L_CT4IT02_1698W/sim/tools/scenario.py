#!/usr/bin/env python3
"""Run a scenario file: every step twice, then check what the file claims.

A scenario is a JSON file naming simulator runs and the relations between them.
Each run executes twice, so determinism is checked on every scenario rather than
whenever someone remembers, and every snapshot is kept (or compared) as a PPM.

    {"name": "smoke",
     "runs": [
        {"id": "ui-tap", "scene": "ui", "frames": 6, "tap": "180,180"},
        {"id": "watch-10", "scene": "watch", "frames": 3, "time": "10:08:30"},
        {"id": "watch-3", "scene": "watch", "frames": 3, "time": "03:00:00"}
     ],
     "expect": [
        {"different": ["watch-10", "watch-3"]},
        {"same": ["ui-tap", "ui-tap"]}
     ]}

Why two runs and not one: a single frame proves the code runs, not that it is
reproducible. The plan's D6 makes the virtual clock the only time source, and
this is where that claim gets tested.

`--selftest` exercises the parser and the relation checker on synthetic data, so
the gate suite can hold this tool without an exe.

Exit codes: 0 all expectations held, 1 a claim failed, 2 usage or environment.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import snapshot

SIM_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SIM = SIM_DIR / "build" / ("sim.exe" if os.name == "nt" else "sim")

ALLOWED_RUN_KEYS = {"id", "scene", "screen", "goto", "frames", "size", "tap", "slide",
                    "key", "time"}
ALLOWED_TOP_KEYS = {"name", "description", "runs", "expect"}
ALLOWED_EXPECT_KEYS = {"same", "different"}


class ScenarioError(Exception):
    pass


def load_scenario(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ScenarioError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ScenarioError(f"{path}: invalid JSON at line {error.lineno}: {error.msg}") from error
    validate(data)
    return data


def validate(data: object) -> None:
    if not isinstance(data, dict):
        raise ScenarioError("a scenario must be a JSON object")
    unknown = set(data) - ALLOWED_TOP_KEYS
    if unknown:
        # Silently ignoring an unknown key is how a typo becomes a green run.
        raise ScenarioError(f"unknown scenario key(s): {', '.join(sorted(unknown))}")
    runs = data.get("runs")
    if not isinstance(runs, list) or not runs:
        raise ScenarioError("'runs' must be a non-empty list")
    seen: set[str] = set()
    for index, run in enumerate(runs):
        if not isinstance(run, dict):
            raise ScenarioError(f"run {index} must be an object")
        unknown = set(run) - ALLOWED_RUN_KEYS
        if unknown:
            raise ScenarioError(f"run {index}: unknown key(s): {', '.join(sorted(unknown))}")
        run_id = run.get("id")
        if not isinstance(run_id, str) or not run_id:
            raise ScenarioError(f"run {index} needs a non-empty 'id'")
        if run_id in seen:
            raise ScenarioError(f"duplicate run id '{run_id}'")
        seen.add(run_id)
        if not isinstance(run.get("scene"), str):
            raise ScenarioError(f"run '{run_id}' needs a 'scene'")
        frames = run.get("frames", 6)
        if not isinstance(frames, int) or frames < 1:
            raise ScenarioError(f"run '{run_id}': 'frames' must be a positive integer")
    expect = data.get("expect", [])
    if not isinstance(expect, list):
        raise ScenarioError("'expect' must be a list")
    for index, claim in enumerate(expect):
        if not isinstance(claim, dict) or len(claim) != 1:
            raise ScenarioError(f"expect {index} must be an object with exactly one key")
        kind = next(iter(claim))
        if kind not in ALLOWED_EXPECT_KEYS:
            raise ScenarioError(f"expect {index}: unknown relation '{kind}'")
        pair = claim[kind]
        if not isinstance(pair, list) or len(pair) != 2:
            raise ScenarioError(f"expect {index}: '{kind}' takes a pair of run ids")
        for run_id in pair:
            if run_id not in seen:
                raise ScenarioError(f"expect {index}: unknown run id '{run_id}'")


def sim_arguments(run: dict) -> list[str]:
    args = ["--scene", run["scene"], "--frames", str(run.get("frames", 6))]
    if run.get("tap_first"):
        args += ["--tap-first"]
    for key in ("screen", "goto", "size", "tap", "time"):
        if run.get(key) is not None:
            args += [f"--{key}", str(run[key])]
    # "slide" may be one gesture or a list of them: a list walks the menu ring,
    # one screen per gesture.
    slides = run.get("slide")
    if slides is not None:
        if isinstance(slides, str):
            slides = [slides]
        elif not isinstance(slides, list):
            raise ScenarioError(f"'slide' must be a string or a list, got {type(slides).__name__}")
        for value in slides:
            args += ["--slide", str(value)]
    # "key" walks the same ring through the arrow-key path, so a claim can say
    # "the keyboard lands where the finger does" instead of assuming it.
    presses = run.get("key")
    if presses is not None:
        if isinstance(presses, str):
            presses = [presses]
        elif not isinstance(presses, list):
            raise ScenarioError(f"'key' must be a string or a list, got {type(presses).__name__}")
        for value in presses:
            if value not in ("next", "prev"):
                raise ScenarioError(f"'key' takes 'next' or 'prev', not '{value}'")
            args += ["--key", str(value)]
    return args


def execute(sim: Path, args: list[str], out: Path) -> None:
    command = [str(sim), "--headless", "--snapshot", str(out), *args, "--snapshot-full"]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise ScenarioError(
            f"simulator exited {completed.returncode} for {' '.join(args)}"
            + (f"\n{detail}" if detail else "")
        )
    if not out.is_file():
        raise ScenarioError(f"no snapshot produced for {' '.join(args)}")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_relations(results: dict[str, Path], claims: list[dict]) -> list[str]:
    """Return one line per claim, or per failure. Empty list means all held."""
    lines: list[str] = []
    for claim in claims:
        kind = next(iter(claim))
        first_id, second_id = claim[kind]
        first = results[first_id]
        second = results[second_id]
        if kind == "same":
            equal = digest(first) == digest(second)
            verdict = "held" if equal else "FAILED"
            lines.append(f"[scenario] same {first_id} == {second_id}: {verdict}")
            if not equal:
                lines.append(f"  {first_id} {digest(first)[:16]} {second_id} {digest(second)[:16]}")
        else:
            equal = digest(first) == digest(second)
            verdict = "held" if not equal else "FAILED"
            lines.append(f"[scenario] different {first_id} != {second_id}: {verdict}")
            if equal:
                lines.append("  both frames are byte-identical; the claim cannot hold")
    return lines


def run_scenario(sim: Path, scenario: dict, keep: Path | None) -> int:
    runs = scenario["runs"]
    if keep is not None:
        keep.mkdir(parents=True, exist_ok=True)
    failures = 0
    first_runs: dict[str, Path] = {}
    # One directory for the whole scenario: the frames have to outlive the loop
    # for the relations to be checked, and a kept copy is just that plus a name.
    with tempfile.TemporaryDirectory(prefix="sim-scenario-") as temporary:
        root = Path(temporary)
        for run in runs:
            run_id = run["id"]
            args = sim_arguments(run)
            first = root / f"{run_id}.first.ppm"
            second = root / f"{run_id}.second.ppm"
            try:
                execute(sim, args, first)
                execute(sim, args, second)
            except ScenarioError as error:
                print(f"[scenario] {run_id}: {error}", file=sys.stderr)
                return 2
            identical = digest(first) == digest(second)
            width, height, _ = snapshot.read_ppm(first)
            status = "deterministic" if identical else "NON-DETERMINISTIC"
            print(f"[scenario] {run_id}: {width}x{height} {status} ({' '.join(args)})")
            if not identical:
                failures += 1
                diff = snapshot.diff_frames(snapshot.read_ppm(first), snapshot.read_ppm(second))
                print(
                    f"  two runs differ: {diff['different_pixels']} pixel(s), bbox {diff['bbox']}",
                    file=sys.stderr,
                )
            if keep is not None:
                kept = keep / f"{run_id}.ppm"
                kept.write_bytes(first.read_bytes())
                first_runs[run_id] = kept
            else:
                first_runs[run_id] = first

        lines = check_relations(first_runs, scenario.get("expect", []))
        for line in lines:
            print(line)
            if line.endswith("FAILED"):
                failures += 1

    if failures:
        print(f"[scenario] {failures} claim(s) failed")
        return 1
    print(f"[scenario] {scenario.get('name', 'scenario')}: all claims held")
    return 0


# ------------------------------------------------------------------ selftest


def selftest() -> int:
    failures: list[str] = []

    def check(name: str, condition: bool) -> None:
        if not condition:
            failures.append(name)

    def rejects(name: str, payload: object) -> None:
        try:
            validate(payload)
        except ScenarioError:
            return
        failures.append(f"should reject {name}")

    good = {
        "name": "t",
        "runs": [{"id": "a", "scene": "ui"}, {"id": "b", "scene": "ui", "frames": 2}],
        "expect": [{"different": ["a", "b"]}],
    }
    validate(good)
    check("accepts a valid scenario", True)
    rejects("unknown top key", {"runs": [{"id": "a", "scene": "ui"}], "runz": []})
    rejects("empty runs", {"runs": []})
    rejects("unknown run key", {"runs": [{"id": "a", "scene": "ui", "colour": 1}]})
    rejects("missing id", {"runs": [{"scene": "ui"}]})
    rejects("duplicate id", {"runs": [{"id": "a", "scene": "ui"}, {"id": "a", "scene": "ui"}]})
    rejects("bad frames", {"runs": [{"id": "a", "scene": "ui", "frames": 0}]})
    rejects("unknown relation", {"runs": [{"id": "a", "scene": "ui"}], "expect": [{"near": ["a", "a"]}]})
    rejects("dangling id", {"runs": [{"id": "a", "scene": "ui"}], "expect": [{"same": ["a", "z"]}]})
    rejects("triple", {"runs": [{"id": "a", "scene": "ui"}], "expect": [{"same": ["a", "a", "a"]}]})
    check("sim args carry the run", sim_arguments({"scene": "watch", "time": "03:00:00", "frames": 3})
          == ["--scene", "watch", "--frames", "3", "--time", "03:00:00"])

    with tempfile.TemporaryDirectory(prefix="sim-scenario-") as temporary:
        root = Path(temporary)
        first = root / "a.ppm"
        second = root / "b.ppm"
        snapshot.write_ppm(first, 2, 1, bytes([1, 2, 3, 4, 5, 6]))
        snapshot.write_ppm(second, 2, 1, bytes([1, 2, 3, 4, 5, 6]))
        lines = check_relations({"a": first, "b": second}, [{"same": ["a", "b"]}])
        check("same holds for identical files", lines[0].endswith("held"))
        lines = check_relations({"a": first, "b": second}, [{"different": ["a", "b"]}])
        check("different fails for identical files", lines[0].endswith("FAILED"))
        third = root / "c.ppm"
        snapshot.write_ppm(third, 2, 1, bytes([1, 2, 3, 8, 5, 6]))
        lines = check_relations({"a": first, "b": third}, [{"different": ["a", "b"]}])
        check("different holds for distinct files", lines[0].endswith("held"))

    if failures:
        for name in failures:
            print(f"[scenario] selftest FAILED: {name}", file=sys.stderr)
        return 1
    print("[scenario] selftest ok")
    return 0


# ---------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("scenario", nargs="?", help="scenario JSON file")
    parser.add_argument("--sim", default=str(DEFAULT_SIM))
    parser.add_argument("--keep", default=None, help="directory to keep the frames in")
    parser.add_argument("--skip-missing-sim", action="store_true",
                        help="exit 0 with a notice when the simulator is not built "
                             "(for gate runs on a fresh checkout)")
    parser.add_argument("--selftest", action="store_true")
    options = parser.parse_args(argv)

    if options.selftest:
        return selftest()
    if not options.scenario:
        parser.print_usage(sys.stderr)
        print("[scenario] a scenario file is required (or --selftest)", file=sys.stderr)
        return 2

    sim = Path(options.sim)
    if not sim.is_file():
        if options.skip_missing_sim:
            # Said out loud rather than passed silently: the claims were not
            # checked, only skipped, and a green gate must not imply otherwise.
            print(f"[scenario] no simulator at {sim.name}: SKIPPED, no claim checked")
            return 0
        print(f"[scenario] no simulator at {sim}", file=sys.stderr)
        return 2
    try:
        scenario = load_scenario(Path(options.scenario))
    except ScenarioError as error:
        print(f"[scenario] {error}", file=sys.stderr)
        return 2
    keep = Path(options.keep) if options.keep else None
    try:
        return run_scenario(sim, scenario, keep)
    except ScenarioError as error:
        print(f"[scenario] {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
