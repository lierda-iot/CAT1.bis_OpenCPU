#!/usr/bin/env python3
"""check_shot_golden.py - compare captured screen shots against baseline PNGs.

A capture on its own is evidence: somebody has to look at it. This tool turns it
into an assertion - "the LIST page still looks like this, to the pixel" - so a
layout regression fails a gate instead of surviving a review.

How the comparison works:

  * both images are decoded with the standard library only (zlib + the five PNG
    row filters), because the flashing tools must run on a bare Python install;
  * a pixel counts as different when any of its channels differs by more than
    --max-delta (default 0 = exact);
  * the run fails when more than --max-pixels pixels differ (default 0 = exact);
  * the report names the bounding box of the differences, which is what tells a
    human (or an agent) where to look.

A capture also carries one thing the pixels cannot show: how many flushed blocks
started on an odd column. Panels driven over 4-lane QSPI turn such a block into a
hard-edged bar of swapped colours with the text slid sideways, and the capture
path (which repaints the whole screen) never reproduces it. Firmware that watches
its flush reports the count as `odd=` on its shot line; a non-zero count fails
this gate even when every pixel matches, because the panel would not look like
the file. Measured 2026-11-26: a page drew two red vertical bars over
its SEEN line this way, with `GOLDEN PASS diff=0` at the same time.

Which pages are compared is decided by what is in the baseline directory: pages
without a baseline are reported as skipped. That is deliberate - some pages are
animated on purpose and a golden of them would only test the clock.

Config lives on disk, not in this file:

  goldens/                      one subdirectory per board, used when unambiguous
    <board>/page-NN.png         the baseline for shot N

Usage:
  python tools/flashtools/flash_cli/check_shot_golden.py --shots out/vibe-x/shots
  python tools/flashtools/flash_cli/check_shot_golden.py --shots DIR --baseline DIR
  python tools/flashtools/flash_cli/check_shot_golden.py --shots DIR --write-baseline

Exit codes: 0 pass, 1 mismatch, 2 environment problem (missing files).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_BASELINE = HERE / "goldens"
DEFAULT_SET = "default"

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
# "page-07.png" -> 7; anything else in the directory is ignored.
SHOT_NAME_RE = re.compile(r"^page-(\d+)\.png$")


class PngError(Exception):
    """The file is not a PNG this tool can read."""


def read_png(path: Path):
    """Return (width, height, rows) with rows as RGB888 bytes objects."""
    data = path.read_bytes()
    if not data.startswith(PNG_MAGIC):
        raise PngError("%s: not a PNG" % path)

    width = height = depth = color = 0
    interlace = 0
    idat = bytearray()
    pos = len(PNG_MAGIC)
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(
                ">IIBBBBB", body)
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
        pos += 12 + length

    if depth != 8 or color != 2:
        raise PngError("%s: need 8-bit RGB, got depth=%d color=%d"
                       % (path, depth, color))
    if interlace:
        raise PngError("%s: interlaced PNGs are not supported" % path)

    raw = zlib.decompress(bytes(idat))
    stride = width * 3
    rows = []
    previous = bytearray(stride)
    offset = 0
    for _ in range(height):
        if offset + 1 + stride > len(raw):
            raise PngError("%s: image data ends early" % path)
        filter_type = raw[offset]
        line = bytearray(raw[offset + 1:offset + 1 + stride])
        offset += 1 + stride
        if filter_type == 1:                       # Sub
            for i in range(3, stride):
                line[i] = (line[i] + line[i - 3]) & 0xFF
        elif filter_type == 2:                     # Up
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 0xFF
        elif filter_type == 3:                     # Average
            for i in range(stride):
                left = line[i - 3] if i >= 3 else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif filter_type == 4:                     # Paeth
            for i in range(stride):
                left = line[i - 3] if i >= 3 else 0
                up = previous[i]
                upleft = previous[i - 3] if i >= 3 else 0
                estimate = left + up - upleft
                pa, pb, pc = (abs(estimate - left), abs(estimate - up),
                              abs(estimate - upleft))
                if pa <= pb and pa <= pc:
                    nearest = left
                elif pb <= pc:
                    nearest = up
                else:
                    nearest = upleft
                line[i] = (line[i] + nearest) & 0xFF
        elif filter_type != 0:
            raise PngError("%s: unknown row filter %d" % (path, filter_type))
        rows.append(bytes(line))
        previous = line
    return width, height, rows


def compare(one, other, max_delta=0):
    """Compare two decoded images. Returns a dict of measurements."""
    width, height, rows = one
    other_width, other_height, other_rows = other
    if (width, height) != (other_width, other_height):
        return {"size_mismatch": True, "size": (width, height),
                "other_size": (other_width, other_height),
                "diff": -1, "max_delta": -1, "box": None}

    diff = 0
    worst = 0
    box = [width, height, -1, -1]
    for y in range(height):
        row = rows[y]
        other_row = other_rows[y]
        for x in range(width):
            offset = x * 3
            delta = max(abs(row[offset] - other_row[offset]),
                        abs(row[offset + 1] - other_row[offset + 1]),
                        abs(row[offset + 2] - other_row[offset + 2]))
            if delta > max_delta:
                diff += 1
                worst = max(worst, delta)
                if x < box[0]:
                    box[0] = x
                if y < box[1]:
                    box[1] = y
                if x > box[2]:
                    box[2] = x
                if y > box[3]:
                    box[3] = y
    return {"size_mismatch": False, "size": (width, height), "diff": diff,
            "max_delta": worst, "box": None if box[2] < 0 else tuple(box),
            "pixels": width * height}


def rel(path):
    """Repo-relative when possible: this text lands in evidence logs."""
    try:
        return Path(path).resolve().relative_to(HERE.parents[2]).as_posix()
    except ValueError:
        return str(path)


def _board_dir(explicit):
    """goldens/ -> goldens/<board>, when there is exactly one board."""
    base = Path(explicit) if explicit else DEFAULT_BASELINE
    if not base.is_dir():
        return None
    boards = sorted(p for p in base.iterdir() if p.is_dir())
    return boards[0] if len(boards) == 1 else base


def available_sets(explicit=None):
    """Firmware sets inside a board directory, e.g. ['default', 'sample']."""
    board = _board_dir(explicit)
    if board is None:
        return []
    return sorted(p.name for p in board.iterdir() if p.is_dir())


def resolve_baseline(explicit, set_name=DEFAULT_SET):
    """Pick the baseline directory: goldens/<board>/<set>/.

    A board runs more than one firmware, and two firmware images both call their
    first capture page-00.png: the kit tour emits four template pages, the
    a page emits one. Keying baselines by page number alone would compare a
    dex page against a template page, so the layout is board -> set -> pages.

    A board directory that holds loose page-NN.png files is the older flat
    layout and keeps working; the set name is ignored there.
    """
    board = _board_dir(explicit)
    if board is None:
        return None
    if any(board.glob("page-*.png")):
        return board
    candidate = board / set_name
    return candidate if candidate.is_dir() else None


def write_target(explicit, set_name=DEFAULT_SET):
    """Where --write-baseline puts the files.

    An explicit --baseline is a directory the caller chose, so write there and do
    not invent a level. The default tree writes into <board>/<set>/ so a new
    firmware gets its own set instead of overwriting somebody else's pages.
    """
    if explicit:
        return Path(explicit)
    board = _board_dir(None)
    if board is not None and not any(board.glob("page-*.png")):
        return board / set_name
    return (board or DEFAULT_BASELINE) if board else DEFAULT_BASELINE / set_name


ODD_BLOCKS_RE = re.compile(r"(?:^|\s)odd=(\d+)")
ODD_LEGACY_RE = re.compile(r"flush odd\b")


def odd_blocks_in(boot_log: Path):
    """(worst count, line) from a boot log, or None when it says nothing.

    Firmware with the ui_scrshot() alignment watch prints `odd=N` on its shot line.
    Older firmware printed one `flush odd x1=..` line per offending block; those
    are read too so a log from before the watch existed still fails here. An
    absent marker returns None: a page without the watch is not a failure, it is
    simply not covered by this assertion.
    """
    if not boot_log.is_file():
        return None
    worst, where, seen = 0, "", False
    try:
        text = boot_log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        hit = ODD_BLOCKS_RE.search(line)
        if hit:
            seen = True
            if int(hit.group(1)) > worst:
                worst, where = int(hit.group(1)), line.strip()
        elif ODD_LEGACY_RE.search(line):
            seen = True
            worst, where = max(worst, 1), line.strip()
    return (worst, where) if seen else None


def shot_files(directory: Path):
    """{index: path} for every page-NN.png in a capture directory."""
    found = {}
    if not directory.is_dir():
        return found
    for path in sorted(directory.iterdir()):
        hit = SHOT_NAME_RE.match(path.name)
        if hit:
            found[int(hit.group(1))] = path
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare captured screen shots against baseline PNGs.")
    parser.add_argument("--shots", required=True,
                        help="directory holding the captured page-NN.png files")
    parser.add_argument("--baseline", default=None,
                        help="baseline directory (default: goldens/, drilling "
                             "into the only board subdirectory)")
    parser.add_argument("--set", default=DEFAULT_SET,
                        help="firmware set under the board directory, one set per "
                             "firmware that emits its own pages (default: %s)"
                             % DEFAULT_SET)
    parser.add_argument("--max-pixels", type=int, default=0,
                        help="pixels allowed to differ (default 0 = exact)")
    parser.add_argument("--max-delta", type=int, default=0,
                        help="per-channel difference counted as a mismatch "
                             "(default 0 = exact)")
    parser.add_argument("--write-baseline", action="store_true",
                        help="copy the captures into the baseline directory")
    parser.add_argument("--boot-log", default=None,
                        help="boot log to read the flush alignment count from "
                             "(default: boot.log next to the shots directory)")
    parser.add_argument("--json", action="store_true",
                        help="print the report as JSON")
    args = parser.parse_args(argv)

    shots = shot_files(Path(args.shots))
    if not shots:
        print("ERROR: no page-NN.png under %s" % rel(args.shots))
        return 2

    if args.write_baseline:
        # Writing a baseline is how the directory comes into being.
        baseline = write_target(args.baseline, args.set)
        baseline.mkdir(parents=True, exist_ok=True)
        for index, path in sorted(shots.items()):
            target = baseline / path.name
            shutil.copyfile(path, target)
            print("wrote %s (%d B)" % (target.name, target.stat().st_size))
        print("baseline updated: %d file(s) in %s"
              % (len(shots), rel(baseline)))
        return 0

    baseline = resolve_baseline(args.baseline, args.set)
    if baseline is None:
        sets = available_sets(args.baseline)
        print("ERROR: baseline directory not found: %s"
              % rel(args.baseline or DEFAULT_BASELINE))
        if sets:
            print("sets available: %s (choose with --set)" % ", ".join(sets))
        return 2

    report = {"tool": "check_shot_golden.py", "baseline": str(baseline),
              "max_pixels": args.max_pixels, "max_delta": args.max_delta,
              "pages": [], "skipped": []}
    failed = False

    # The panel half of the evidence. A frame can match its baseline byte for
    # byte and still be shown as colour bars, because the block geometry is what
    # goes wrong, not the pixels.
    boot_log = Path(args.boot_log) if args.boot_log else (
        Path(args.shots).parent / "boot.log")
    odd = odd_blocks_in(boot_log)
    if odd is not None:
        worst, where = odd
        report["odd_blocks"] = worst
        if worst > 0:
            failed = True
            print("flush alignment: FAIL %d block(s) started on an odd column"
                  % worst)
            print("  %s" % where)
            print("  the panel draws those as bars of swapped colours; start "
                  "every repaint at column 0 (see "
                  "docs/product/capabilities/lcd-flush-alignment.md)")
        else:
            print("flush alignment: ok  no odd-start block (odd=0)")

    for index, path in sorted(shots.items()):
        expected = baseline / path.name
        if not expected.is_file():
            report["skipped"].append(index)
            print("page %02d: skipped (no baseline)" % index)
            continue
        try:
            current = read_png(path)
            reference = read_png(expected)
        except (OSError, PngError, zlib.error) as exc:
            print("ERROR: page %02d: %s" % (index, exc))
            return 2
        result = compare(reference, current, args.max_delta)
        ok = (not result["size_mismatch"]
              and result["diff"] <= args.max_pixels)
        failed = failed or not ok
        entry = {"index": index, "file": path.name, "ok": ok}
        entry.update({k: v for k, v in result.items() if k != "pixels"})
        report["pages"].append(entry)
        if result["size_mismatch"]:
            print("page %02d: FAIL size %s != baseline %s"
                  % (index, result["size"], result["other_size"]))
        else:
            box = result["box"]
            where = "" if box is None else " box=x%d..%d y%d..%d" % (
                box[0], box[2], box[1], box[3])
            print("page %02d: %s diff=%d/%d max_delta=%d%s"
                  % (index, "ok  " if ok else "FAIL", result["diff"],
                     result["pixels"], result["max_delta"], where))

    report["verdict"] = "FAIL" if failed else "PASS"
    if args.json:
        print(json.dumps(report, indent=2))
    print("GOLDEN %s (%d compared, %d skipped)"
          % (report["verdict"], len(report["pages"]), len(report["skipped"])))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
