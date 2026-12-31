#!/usr/bin/env python3
"""Snapshot runner and pixel comparer for the host simulator.

Two jobs behind one entry point:

    check    run the simulator, compare the frame with a baseline, exit 1 when
             they differ and say where (first differing pixel and bounding box).
    update   replace the baseline, recording where the pixels came from.

A baseline carries provenance.  A *host* baseline proves two host runs agree, so
it catches rendering drift between commits; the pixel-parity baseline in the plan
has to come from the device, so `--source device` additionally demands
`--ack-device` and a free-text note.  Refusing to fake a device baseline from
host pixels is the point, not a formality.

`--selftest` exercises the comparer and the policy on synthetic frames, so the
gate suite can check this tool without building the simulator (0.1 s, no exe).

Exit codes: 0 equal / selftest ok, 1 different, 2 usage or environment problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SIM = SIM_DIR / "build" / ("sim.exe" if os.name == "nt" else "sim")
DEFAULT_BASELINE_DIR = SIM_DIR / "snapshots"

EXIT_EQUAL = 0
EXIT_DIFFERENT = 1
EXIT_USAGE = 2


# --------------------------------------------------------------------- PPM I/O


def read_ppm(path: Path) -> tuple[int, int, bytes]:
    """Parse a binary P6 PPM. Raises ValueError on anything else."""
    data = path.read_bytes()
    if not data.startswith(b"P6"):
        raise ValueError(f"{path}: not a binary PPM (P6)")
    fields: list[int] = []
    index = 2
    while len(fields) < 3:
        while index < len(data) and data[index : index + 1].isspace():
            index += 1
        if index < len(data) and data[index : index + 1] == b"#":
            while index < len(data) and data[index : index + 1] != b"\n":
                index += 1
            continue
        start = index
        while index < len(data) and not data[index : index + 1].isspace():
            index += 1
        if start == index:
            raise ValueError(f"{path}: truncated header")
        fields.append(int(data[start:index]))
    index += 1  # single whitespace between header and body
    width, height, maxval = fields
    if maxval != 255:
        raise ValueError(f"{path}: only 8-bit channels are supported (maxval={maxval})")
    body = data[index:]
    expected = width * height * 3
    if len(body) != expected:
        raise ValueError(
            f"{path}: {len(body)} bytes of pixels, expected {expected} for {width}x{height}"
        )
    return width, height, body


def write_ppm(path: Path, width: int, height: int, body: bytes) -> None:
    path.write_bytes(b"P6\n%d %d\n255\n" % (width, height) + body)


def diff_frames(
    reference: tuple[int, int, bytes], candidate: tuple[int, int, bytes]
) -> dict:
    """Compare two decoded frames. `equal` plus a bbox when they differ."""
    ref_w, ref_h, ref_body = reference
    can_w, can_h, can_body = candidate
    result = {
        "equal": False,
        "reference_size": [ref_w, ref_h],
        "candidate_size": [can_w, can_h],
        "different_pixels": 0,
        "max_channel_delta": 0,
        "bbox": None,
    }
    if (ref_w, ref_h) != (can_w, can_h):
        result["reason"] = "size"
        return result

    x1 = ref_w
    y1 = ref_h
    x2 = -1
    y2 = -1
    count = 0
    worst = 0
    for y in range(ref_h):
        row = y * ref_w * 3
        for x in range(ref_w):
            offset = row + x * 3
            r_delta = abs(ref_body[offset] - can_body[offset])
            g_delta = abs(ref_body[offset + 1] - can_body[offset + 1])
            b_delta = abs(ref_body[offset + 2] - can_body[offset + 2])
            delta = max(r_delta, g_delta, b_delta)
            if delta == 0:
                continue
            count += 1
            worst = delta if delta > worst else worst
            if x < x1:
                x1 = x
            if x > x2:
                x2 = x
            if y < y1:
                y1 = y
            if y > y2:
                y2 = y
    result["different_pixels"] = count
    result["max_channel_delta"] = worst
    result["equal"] = count == 0
    if count:
        result["bbox"] = [x1, y1, x2, y2]
    return result


# ------------------------------------------------------------------- policy


def baseline_allowed(source: str, ack_device: bool, note: str | None) -> str | None:
    """Return a refusal message, or None when this baseline may be written."""
    if source == "device":
        if not ack_device:
            return (
                "a device baseline needs --ack-device: host pixels cannot stand in "
                "for a frame confirmed on the panel"
            )
        if not note:
            return "a device baseline needs --note with the capture conditions"
    elif source != "host":
        return f"unknown source '{source}' (host|device)"
    return None


# ---------------------------------------------------------------------- run


def run_simulator(sim: Path, args: list[str], out: Path) -> int:
    if not sim.is_file():
        print(f"[snapshot] no simulator at {sim}", file=sys.stderr)
        print("[snapshot] build it first: python tools/build.py (from sim/)", file=sys.stderr)
        return EXIT_USAGE
    command = [str(sim), "--headless", "--snapshot", str(out), *args, "--snapshot-full"]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        print(f"[snapshot] simulator exited {completed.returncode}", file=sys.stderr)
        for stream in (completed.stdout, completed.stderr):
            if stream.strip():
                print(stream.rstrip(), file=sys.stderr)
        return EXIT_USAGE
    if not out.is_file():
        print(f"[snapshot] the simulator wrote no snapshot at {out}", file=sys.stderr)
        return EXIT_USAGE
    return EXIT_EQUAL


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=SIM_DIR,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def write_metadata(baseline: Path, source: str, args: list[str], note: str | None) -> Path:
    sidecar = baseline.with_suffix(".json")
    digest = hashlib.sha256(baseline.read_bytes()).hexdigest()
    sidecar.write_text(
        json.dumps(
            {
                "baseline": baseline.name,
                "source": source,
                "note": note,
                "commit": git_commit(),
                "sim_args": args,
                "sha256": digest,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return sidecar


def compare_with_baseline(sim: Path, baseline: Path, args: list[str]) -> int:
    if not baseline.is_file():
        print(f"[snapshot] no baseline at {baseline}", file=sys.stderr)
        print("[snapshot] create one with --update --source host", file=sys.stderr)
        return EXIT_USAGE
    with tempfile.TemporaryDirectory(prefix="sim-snap-") as temporary:
        candidate_path = Path(temporary) / "candidate.ppm"
        code = run_simulator(sim, args, candidate_path)
        if code != EXIT_EQUAL:
            return code
        try:
            reference = read_ppm(baseline)
            candidate = read_ppm(candidate_path)
        except ValueError as error:
            print(f"[snapshot] {error}", file=sys.stderr)
            return EXIT_USAGE
        result = diff_frames(reference, candidate)
    if result["equal"]:
        print(f"[snapshot] matches {baseline.name} ({reference[0]}x{reference[1]})")
        return EXIT_EQUAL
    print(f"[snapshot] differs from {baseline.name}: {result.get('reason', 'pixels')}")
    print(f"  reference {result['reference_size']} candidate {result['candidate_size']}")
    if result["bbox"]:
        x1, y1, x2, y2 = result["bbox"]
        print(
            f"  {result['different_pixels']} pixel(s), max channel delta "
            f"{result['max_channel_delta']}, bbox ({x1},{y1})-({x2},{y2})"
        )
        print(f"  first difference at ({x1},{y1})")
    return EXIT_DIFFERENT


def update_baseline(
    sim: Path, baseline: Path, args: list[str], source: str, note: str | None
) -> int:
    baseline.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sim-snap-") as temporary:
        produced = Path(temporary) / "candidate.ppm"
        code = run_simulator(sim, args, produced)
        if code != EXIT_EQUAL:
            return code
        try:
            width, height, _ = read_ppm(produced)
        except ValueError as error:
            print(f"[snapshot] {error}", file=sys.stderr)
            return EXIT_USAGE
        shutil.copyfile(produced, baseline)
    sidecar = write_metadata(baseline, source, args, note)
    print(f"[snapshot] wrote {baseline.name} ({width}x{height}, source={source})")
    print(f"[snapshot] metadata {sidecar.name}")
    return EXIT_EQUAL


# ------------------------------------------------------------------ selftest


def selftest() -> int:
    failures: list[str] = []

    def check(name: str, condition: bool) -> None:
        if not condition:
            failures.append(name)

    with tempfile.TemporaryDirectory(prefix="sim-selftest-") as temporary:
        root = Path(temporary)
        base = root / "base.ppm"
        write_ppm(base, 4, 2, bytes([0, 0, 0] * 8))
        reference = read_ppm(base)
        check("roundtrip size", reference[0] == 4 and reference[1] == 2)
        check("roundtrip body", reference[2] == bytes([0, 0, 0] * 8))

        identical = diff_frames(reference, read_ppm(base))
        check("identical frames compare equal", identical["equal"] is True)
        check("identical frames count zero", identical["different_pixels"] == 0)
        check("identical frames have no bbox", identical["bbox"] is None)

        shifted = bytearray(reference[2])
        pixel = (1 * 4 + 2) * 3
        shifted[pixel : pixel + 3] = bytes([0, 0, 255])
        one = root / "one.ppm"
        write_ppm(one, 4, 2, bytes(shifted))
        result = diff_frames(reference, read_ppm(one))
        check("one pixel differs", result["equal"] is False)
        check("one pixel counted", result["different_pixels"] == 1)
        check("bbox is that pixel", result["bbox"] == [2, 1, 2, 1])
        check("channel delta carried", result["max_channel_delta"] == 255)

        small = root / "small.ppm"
        write_ppm(small, 2, 2, bytes([0, 0, 0] * 4))
        size_result = diff_frames(reference, read_ppm(small))
        check("size mismatch reported", size_result.get("reason") == "size")
        check("size mismatch not equal", size_result["equal"] is False)

        check("host baseline allowed", baseline_allowed("host", False, None) is None)
        check(
            "device baseline refused without ack",
            baseline_allowed("device", False, "captured at desk") is not None,
        )
        check(
            "device baseline refused without note",
            baseline_allowed("device", True, None) is not None,
        )
        check(
            "device baseline allowed with ack and note",
            baseline_allowed("device", True, "COMx, 2026-11-28, panel confirmed")
            is None,
        )
        check("unknown source refused", baseline_allowed("camera", False, None) is not None)

        metadata = write_metadata(base, "host", ["--scene", "ui"], "selftest")
        recorded = json.loads(metadata.read_text(encoding="utf-8"))
        check("metadata records source", recorded["source"] == "host")
        check("metadata records args", recorded["sim_args"] == ["--scene", "ui"])
        check(
            "metadata hash matches file",
            recorded["sha256"] == hashlib.sha256(base.read_bytes()).hexdigest(),
        )

    if failures:
        for name in failures:
            print(f"[snapshot] selftest FAILED: {name}", file=sys.stderr)
        return EXIT_DIFFERENT
    print("[snapshot] selftest ok")
    return EXIT_EQUAL


# ---------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scene", default="ui", choices=["sim", "ui", "app", "watch"])
    parser.add_argument("--screen", default=None, help="app scene screen (time|attuition)")
    parser.add_argument("--frames", default="6")
    parser.add_argument("--size", default=None)
    parser.add_argument("--tap", default=None)
    parser.add_argument("--slide", action="append", default=[],
                        help="X1,Y1,X2,Y2 swipe; repeatable, as the simulator accepts")
    parser.add_argument("--time", dest="clock", default=None)
    parser.add_argument("--sim", default=str(DEFAULT_SIM))
    parser.add_argument("--baseline", default=None,
                        help="baseline path (default snapshots/<scene>.ppm)")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--source", default="host", choices=["host", "device"])
    parser.add_argument("--ack-device", action="store_true")
    parser.add_argument("--note", default=None)
    parser.add_argument("--selftest", action="store_true")
    return parser


def sim_args(options: argparse.Namespace) -> list[str]:
    args = ["--scene", options.scene, "--frames", str(options.frames)]
    if options.screen:
        args += ["--screen", options.screen]
    if options.size:
        args += ["--size", options.size]
    if options.tap:
        args += ["--tap", options.tap]
    for slide in options.slide:
        args += ["--slide", slide]
    if options.clock:
        args += ["--time", options.clock]
    return args


def main(argv: list[str] | None = None) -> int:
    options = build_parser().parse_args(argv)
    if options.selftest:
        return selftest()

    refusal = baseline_allowed(options.source, options.ack_device, options.note)
    if options.update and refusal:
        print(f"[snapshot] {refusal}", file=sys.stderr)
        return EXIT_USAGE

    baseline = Path(options.baseline) if options.baseline else (
        DEFAULT_BASELINE_DIR / f"{options.scene}.ppm"
    )
    sim = Path(options.sim)
    args = sim_args(options)
    if options.update:
        return update_baseline(sim, baseline, args, options.source, options.note)
    return compare_with_baseline(sim, baseline, args)


if __name__ == "__main__":
    raise SystemExit(main())
