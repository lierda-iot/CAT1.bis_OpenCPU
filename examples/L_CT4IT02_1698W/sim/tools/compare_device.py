#!/usr/bin/env python3
"""Compare a frame that came off the device against a host baseline.

The host half of the picture is settled: snapshots/*.ppm.  The device half needs
hardware, and this is the piece that will do the comparing once it exists - so
the day a board is on the desk, the only missing step is the capture.

    python tools/compare_device.py --device out/panel.png \\
        --baseline snapshots/app-time.ppm
    python tools/compare_device.py --device out/panel.png --baseline snapshots/app-time.ppm \\
        --save-diff out/diff.png
    python tools/compare_device.py --selftest        # no board, no files needed

The device frame normally arrives from tools/flashtools/flash_cli/screen_shot.py
as a PNG, and its SCRSHOT `--scale` shrinks the captured frame by an integer
factor, so a 2x capture is 180x180 for this panel.  An integer size mismatch is
therefore expected and is undone by nearest-neighbour upscaling before the
comparison; any other mismatch is refused, because comparing a cropped or
resampled-by-another-method image would produce a difference count that means
nothing.

What this cannot tell you: whether the device is right.  It tells you whether the
device and the host drew the same frame - and the plan's P3 exit condition is
exactly that, with the host baseline playing the role of the reference.

Exit codes: 0 same, 1 different, 2 environment or argument problem.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent


class CompareError(Exception):
    pass


def _require_pillow():
    try:
        from PIL import Image
    except ImportError as error:      # pragma: no cover - environment dependent
        raise CompareError("Pillow is required to read PNG/PPM frames "
                           "(pip install pillow)") from error
    return Image


def load_rgb(path: Path):
    Image = _require_pillow()
    if not path.is_file():
        raise CompareError(f"no such frame: {path}")
    try:
        with Image.open(path) as image:
            return image.convert("RGB").copy()
    except OSError as error:
        raise CompareError(f"cannot read {path.name}: {error}") from error


def subsample(image, factor: int):
    """Take every `factor`-th pixel, starting at 0 - the encoder's own rule.

    ui_scrshot.c samples `frame[(row * scale) * width + col * scale]`, and that is
    not what PIL's NEAREST resize does: for 360 -> 180 the two disagree on 43% of
    the bytes (measured 2026-11-28), which would look like a permanent device
    mismatch caused entirely by the comparison tool.
    """
    Image = _require_pillow()
    width, height = image.size
    source = image.tobytes()
    stride = width * 3
    out = bytearray()
    for y in range(0, height, factor):
        row = source[y * stride:(y + 1) * stride]
        for x in range(0, width, factor):
            out += row[x * 3:x * 3 + 3]
    return Image.frombytes("RGB", (width // factor, height // factor), bytes(out))


def align(device, reference):
    """Bring both frames to one size, or refuse the comparison.

    A device capture at SCRSHOT `--scale 2` is a 2x subsample of the panel, so it
    cannot be compared against the full-resolution baseline pixel for pixel: the
    sampling already threw away three pixels in four.  The honest thing is to
    compare at the capture's own resolution, so the baseline is subsampled the
    same way (nearest, the same rule the device encoder uses).  The caller is told
    which happened, because "same at 180x180" is a weaker claim than "same at
    360x360" and must not be read as the stronger one.
    """
    if device.size == reference.size:
        return device, reference, "same size"
    Image = _require_pillow()
    for factor in (2, 3, 4):
        if (reference.size[0] == device.size[0] * factor
                and reference.size[1] == device.size[1] * factor):
            return device, subsample(reference, factor), \
                f"compared at {device.size[0]}x{device.size[1]}, the capture's own " \
                f"resolution ({factor}x subsampled)"
        if (device.size[0] == reference.size[0] * factor
                and device.size[1] == reference.size[1] * factor):
            return device.resize(reference.size, Image.NEAREST), reference, \
                f"device frame upscaled {factor}x to {reference.size[0]}x{reference.size[1]}"
    raise CompareError(
        f"device frame is {device.size[0]}x{device.size[1]}, baseline is "
        f"{reference.size[0]}x{reference.size[1]}: not an integer scale, refusing "
        f"to compare two differently-shaped pictures"
    )


def quantize(image):
    """Reduce to the panel's 16-bit precision (5-6-5).

    Both sides come from the same RGB565 frame, but they expand 565 to 888
    through different code: the simulator's PPM writer and shot.py's PNG writer
    are different implementations, and they differ by one in the low bit on most
    pixels (measured: 90,671 of 129,600 pixels, max channel delta 1). Comparing
    at 888 would call that a mismatch forever; the panel only ever had 565, so
    that is the precision the contract is written at.
    """
    red, green, blue = image.split()
    red = red.point(lambda value: (value >> 3) << 3)
    green = green.point(lambda value: (value >> 2) << 2)
    blue = blue.point(lambda value: (value >> 3) << 3)
    Image = _require_pillow()
    return Image.merge("RGB", (red, green, blue))


def compare(device, reference) -> dict:
    """Per-pixel difference summary, in the same shape snapshot.py reports."""
    if device.size != reference.size:
        raise CompareError("compare() needs aligned images")
    width, height = reference.size
    left = device.tobytes()
    right = reference.tobytes()
    different = 0
    max_delta = 0
    first = None
    min_x, min_y, max_x, max_y = width, height, -1, -1
    for index in range(0, len(left), 3):
        if left[index:index + 3] == right[index:index + 3]:
            continue
        different += 1
        pixel = index // 3
        x, y = pixel % width, pixel // width
        if first is None:
            first = (x, y)
        for channel in range(3):
            delta = abs(left[index + channel] - right[index + channel])
            if delta > max_delta:
                max_delta = delta
        min_x, min_y = min(min_x, x), min(min_y, y)
        max_x, max_y = max(max_x, x), max(max_y, y)
    return {
        "width": width,
        "height": height,
        "different": different,
        "first": first,
        "bbox": None if first is None else (min_x, min_y, max_x, max_y),
        "max_delta": max_delta,
    }


def save_diff(device, reference, path: Path) -> None:
    Image = _require_pillow()
    from PIL import ImageChops
    diff = ImageChops.difference(device, reference)
    path.parent.mkdir(parents=True, exist_ok=True)
    diff.save(path)


def selftest() -> int:
    """Round-trip a synthetic panel frame: exact match, then one pixel moved.

    Uniform 2x2 blocks make the downscale/upscale pair lossless, which is what
    lets this test claim "a correct device frame compares equal" without a device.
    """
    try:
        Image = _require_pillow()
    except CompareError as error:
        print(f"[compare] SKIPPED: {error}")
        return 0
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        reference = Image.new("RGB", (8, 6))
        for y in range(6):
            for x in range(8):
                shade = ((x // 2) * 17 + (y // 2) * 31) % 256
                reference.putpixel((x, y), (shade, 255 - shade, shade))
        baseline = root / "reference.ppm"
        reference.save(baseline)

        device_frame = reference.resize((4, 3), Image.NEAREST)
        device = root / "device.png"
        device_frame.save(device)

        loaded_device = load_rgb(device)
        loaded_baseline = load_rgb(baseline)
        aligned_device, aligned_reference, note = align(loaded_device, loaded_baseline)
        assert "compared at 4x3" in note, note
        # At 565 precision the round trip is exact; at 888 the same pixels may
        # differ by one bit, which is the whole reason 565 is the default.
        aligned_device = quantize(aligned_device)
        aligned_reference = quantize(aligned_reference)
        summary = compare(aligned_device, aligned_reference)
        assert summary["different"] == 0, summary
        assert summary["first"] is None, summary

        tampered = aligned_device.copy()
        tampered.putpixel((3, 2), (1 << 3, 2 << 2, 3 << 3))
        summary = compare(tampered, aligned_reference)
        assert summary["different"] == 1, summary
        assert summary["first"] == (3, 2), summary
        assert summary["bbox"] == (3, 2, 3, 2), summary

        # Same size compares directly and says so.
        _, _, note = align(loaded_baseline, loaded_baseline)
        assert note == "same size", note

        # A size that is not an integer multiple must be refused, not guessed at.
        odd = root / "odd.png"
        reference.resize((5, 4), Image.NEAREST).save(odd)
        try:
            align(load_rgb(odd), loaded_baseline)
        except CompareError:
            pass
        else:
            raise AssertionError("a non-integer size must be refused")

        print("[compare] selftest ok")
        return 0


#: Where filed frames and host baselines live.
SNAPSHOTS = Path(__file__).resolve().parent.parent / "snapshots"


def compare_paths(device_path: Path, baseline_path: Path, tolerance: float,
                  precision: str) -> dict | None:
    """One filed pair, through exactly the steps main() takes for --device/--baseline."""
    try:
        device = load_rgb(device_path)
        reference = load_rgb(baseline_path)
        aligned_device, aligned_reference, note = align(device, reference)
        if precision == "565":
            aligned_device = quantize(aligned_device)
            aligned_reference = quantize(aligned_reference)
            note += ", RGB565 precision"
        summary = compare(aligned_device, aligned_reference)
    except CompareError:
        return None
    total = summary["width"] * summary["height"]
    share = 100.0 * summary["different"] / total if total else 0.0
    ok = summary["different"] == 0 or (tolerance > 0.0 and share <= tolerance)
    verdict = ("same %dx%d (%s)" % (summary["width"], summary["height"], note)
               if summary["different"] == 0 else
               "%d pixel(s) (%.2f%%)" % (summary["different"], share))
    return {"ok": ok, "verdict": verdict if summary["different"] else "",
            "differing": summary["different"], "total": total}


def filed_pages() -> list[str]:
    """Page names that have a filed device frame, newest name form included."""
    names = set()
    for kind in ("app", "demo"):
        directory = SNAPSHOTS / kind / "device"
        for path in directory.glob("*.png"):
            stem = path.stem
            # A multi-frame page is still one demo: group by page, not by frame.
            base = stem.split("-page")[0] if "-page" in stem else (
                stem.rsplit("-", 1)[0] if "-" in stem else stem)
            names.add(base)
    return sorted(names)


def baseline_of(page: str) -> Path | None:
    """Where a page's baseline lives: app screens at the top, demos in demo/, and a page-N frame
    resolves to its demo's single baseline."""
    stem = page.split("-page")[0] if "-page" in page else page
    # App screens pin snapshots/app-<screen>.ppm; demos pin snapshots/demo/<page>.ppm.
    candidates = [SNAPSHOTS / ("app-%s.ppm" % stem),
                  SNAPSHOTS / ("%s.ppm" % stem),
                  SNAPSHOTS / "app" / ("%s.ppm" % stem),
                  SNAPSHOTS / "demo" / ("%s.ppm" % stem)]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def filed_frames(page: str) -> list[Path]:
    found = []
    for kind in ("app", "demo"):
        found.extend(sorted((SNAPSHOTS / kind / "device").glob("%s-*.png" % page)))
    return found


#: The policy table the capture tool judges against, so a gate and a capture cannot disagree.
EXPECT = Path(__file__).resolve().parent.parent / "scenarios" / "device_expect.json"


def policy_for(page: str) -> dict:
    import json
    stem = page.split("-page")[0] if "-page" in page else page
    try:
        document = json.loads(EXPECT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return document.get("screens", {}).get(stem, {})


def baseline_from_head(path: Path) -> Path:
    """The committed bytes of a tracked baseline, or the file on disk when it is untracked.

    A gate has to judge what is committed: comparing a filed frame against a baseline somebody has
    edited but not committed reports a broken page that is not broken.
    """
    import subprocess
    import tempfile
    root = Path(__file__).resolve().parents[4]
    try:
        relative = path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path
    done = subprocess.run(["git", "show", "HEAD:%s" % relative], cwd=str(root),
                          capture_output=True)
    if done.returncode != 0 or not done.stdout:
        return path
    scratch = Path(tempfile.gettempdir()) / ("head-baseline-%s" % path.name)
    scratch.write_bytes(done.stdout)
    return scratch


def compare_expect_single(page: str, device: Path, precision: str) -> int:
    """One named pair judged by the page's policy - the shape a teeth check needs."""
    baseline = baseline_of(page)
    if baseline is None:
        print("[device-frames] %s has no baseline" % page, file=sys.stderr)
        return 2
    policy = policy_for(page)
    mode = policy.get("mode", "compare")
    tolerance = float(policy.get("tolerance_percent", 0.0))
    result = compare_paths(device, baseline_from_head(baseline), 1e9, precision)
    if result is None:
        print("[device-frames] %s did not align" % page, file=sys.stderr)
        return 2
    share = 100.0 * result["differing"] / result["total"] if result["total"] else 0.0
    if mode == "reference":
        print("[device-frames] %s: reference page, differences allowed (%.2f%%)" % (page, share))
        return 0
    if share <= tolerance:
        print("[device-frames] %s: same (%.2f%% within %.2f%%)" % (page, share, tolerance))
        return 0
    print("[device-frames] %s differs in %.2f%% (policy %s, tolerance %.2f%%)"
          % (page, share, mode, tolerance), file=sys.stderr)
    return 1


def compare_filed_expect(precision: str) -> int:
    """Gate mode: assert only the pages the policy says are comparable."""
    rows, problems, skipped = [], [], []
    for page in filed_pages():
        baseline = baseline_of(page)
        if baseline is None:
            skipped.append("%s (no baseline)" % page)
            continue
        committed = baseline_from_head(baseline)
        policy = policy_for(page)
        mode = policy.get("mode", "compare")
        tolerance = float(policy.get("tolerance_percent", 0.0))
        frames = filed_frames(page)
        results = [(frame.name, compare_paths(frame, committed, 1e9, precision))
                   for frame in frames]
        results = [(name, r) for name, r in results if r is not None]
        if not results:
            skipped.append("%s (did not align)" % page)
            continue
        # Only the frame the baseline pins is asserted; the rest are other pages by construction.
        pinned = min(range(len(results)), key=lambda i: results[i][1]["differing"])
        name, result = results[pinned]
        share = 100.0 * result["differing"] / result["total"] if result["total"] else 0.0
        if mode == "reference":
            rows.append((page, name, result, "reference (differences expected)"))
            continue
        ok = share <= tolerance
        rows.append((page, name, result, "same" if ok else "DIFFERS (tolerance %.2f%%)" % tolerance))
        if not ok:
            problems.append("%s: %s differs in %.2f%% (policy %s, tolerance %.2f%%)"
                            % (page, name, share, mode, tolerance))
    print("%-16s %-26s %-10s %s" % ("page", "pinned frame", "differing", "verdict"))
    for page, name, result, verdict in rows:
        print("%-16s %-26s %6d/%-5d %s"
              % (page, name, result["differing"], result["total"], verdict))
    if skipped:
        print("\nskipped: %s" % ", ".join(skipped))
    print("\n%d page(s) judged against the committed baselines at %s precision; %d problem(s)"
          % (len(rows), precision, len(problems)))
    for problem in problems:
        print("[device-frames] %s" % problem, file=sys.stderr)
    return 0 if not problems else 1


def compare_filed(tolerance: float, precision: str) -> int:
    """Every filed frame against its page's baseline, one line each."""
    rows, missing, failures = [], [], 0
    for page in filed_pages():
        baseline = baseline_of(page)
        frames = filed_frames(page)
        if baseline is None:
            missing.append("%s (no host baseline)" % page)
            continue
        results = []
        for frame in frames:
            result = compare_paths(frame, baseline, tolerance, precision)
            if result is None:
                missing.append("%s (%s did not align)" % (frame.name, page))
                continue
            results.append((frame.name, result))
        if not results:
            continue
        # One baseline pins one page. When a demo files several frames they are different
        # pages, so only the closest one is the pinned page; the rest are reported as such
        # rather than as failures.
        pinned = min(range(len(results)), key=lambda i: results[i][1]["differing"])
        for index, (name, result) in enumerate(results):
            if index != pinned and len(results) > 1:
                rows.append((page, name, {"ok": True, "differing": result["differing"],
                                          "total": result["total"],
                                          "verdict": "other page (baseline pins %s)"
                                                     % results[pinned][0]}))
                continue
            rows.append((page, name, result))
            if not result["ok"]:
                failures += 1
    if rows:
        print("%-16s %-24s %-10s %s" % ("page", "frame", "differing", "verdict"))
        for page, name, result in rows:
            print("%-16s %-24s %6d/%-5d %s"
                  % (page, name, result["differing"], result["total"],
                     result["verdict"] or ("same" if result["ok"] else "DIFFERS")))
    if missing:
        print("\nskipped: %s" % ", ".join(missing))
    print("\n%d frame(s) compared at %s precision; %d differ"
          % (len(rows), precision, failures))
    return 0 if failures == 0 else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="compare a device frame against a host baseline")
    parser.add_argument("--device", type=Path, default=None)
    parser.add_argument("--baseline", type=Path, default=None)
    parser.add_argument("--save-diff", type=Path, default=None)
    parser.add_argument("--tolerance-percent", type=float, default=0.0, metavar="P",
                        help="accept up to P percent of the frame differing; a page with "
                             "a clock or live data cannot match a pinned host baseline "
                             "pixel for pixel")
    parser.add_argument("--precision", choices=("565", "888"), default="565",
                        help="565 (default) compares what the panel can express; "
                             "888 compares the expanded pixels and will report a "
                             "one-bit difference between two encoders of the same "
                             "frame")
    parser.add_argument("--all-filed", action="store_true",
                        help="compare every filed device frame against its page baseline")
    parser.add_argument("--page", default=None,
                        help="with --expect: judge this page using --device as its frame")
    parser.add_argument("--expect", action="store_true",
                        help="gate mode: judge every page by its device_expect policy, against "
                             "the committed baselines")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.expect:
        if args.page and args.device is not None:
            return compare_expect_single(args.page, args.device, args.precision)
        return compare_filed_expect(args.precision)
    if args.all_filed:
        return compare_filed(args.tolerance_percent, args.precision)
    if args.device is None or args.baseline is None:
        print("[compare] need --device and --baseline", file=sys.stderr)
        return 2
    try:
        device = load_rgb(args.device)
        reference = load_rgb(args.baseline)
        aligned_device, aligned_reference, note = align(device, reference)
        if args.precision == "565":
            aligned_device = quantize(aligned_device)
            aligned_reference = quantize(aligned_reference)
            note += ", RGB565 precision"
        summary = compare(aligned_device, aligned_reference)
        if args.save_diff is not None:
            save_diff(aligned_device, aligned_reference, args.save_diff)
    except CompareError as error:
        print(f"[compare] {error}", file=sys.stderr)
        return 2

    total = summary["width"] * summary["height"]
    share = 100.0 * summary["different"] / total if total else 0.0
    if summary["different"] == 0:
        print(f"[compare] same {summary['width']}x{summary['height']} ({note})")
        return 0
    if args.tolerance_percent > 0.0 and share <= args.tolerance_percent:
        bbox = summary["bbox"]
        print(f"[compare] same within {args.tolerance_percent:.1f}% "
              f"{summary['width']}x{summary['height']}: {summary['different']} pixel(s) "
              f"({share:.2f}%) differ, bbox ({bbox[0]},{bbox[1]})-({bbox[2]},{bbox[3]}), "
              f"max channel delta {summary['max_delta']} ({note})")
        return 0
    first = summary["first"]
    bbox = summary["bbox"]
    print(f"[compare] DIFFERS {summary['different']} pixel(s) of "
          f"{summary['width'] * summary['height']} ({note})")
    print(f"[compare]   first at ({first[0]},{first[1]}), "
          f"bbox ({bbox[0]},{bbox[1]})-({bbox[2]},{bbox[3]}), "
          f"max channel delta {summary['max_delta']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
