#!/usr/bin/env python3
"""Trigger and read one AT+SCRSHOT frame, then write it as a PNG.

Why not raw bytes: this product does not open the opaque USB data channel to
application code, so the screenshot travels on the AT/log channel as the UI kit's
RLE text block. What survives from the reference protocol is what made it worth
building - one trigger, a frame the host can bound without guessing, and a sum
that turns a lost line into an error instead of a wrong picture.

    host -> device   AT+SCRSHOT[=<scale>]
    device -> host   +SCRSHOT: 1 / OK
    device -> host   SCRSHOT_V1 <w> <h> RLE6 <scale>
                     SHOT v1 <scale> <rows> <cols>
                     SHOT <row> <chunk> <sum4> <runs...>
                     SHOT END <rows>
                     SCRSHOT_V1 END <sum32>

The sum is additive over the payload lines (without their newlines) in the order
they were emitted, which is exactly what the device folds into the trailer.

Usage:
    python tools/flashtools/flash_cli/screen_shot.py --out out/meter.png
    python tools/flashtools/flash_cli/screen_shot.py --scale 1 --out out/full.png
    python tools/flashtools/flash_cli/screen_shot.py --port COMx --keep-text out/frame.txt

Exit codes: 0 frame captured and verified, 1 no/corrupt frame, 2 usage or
environment problem (no pyserial, port not found).
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover - environment problem, not a code path
    print("pyserial is missing: pip install pyserial", file=sys.stderr)
    sys.exit(2)

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shot  # noqa: E402  (sibling module: the RLE decoder already exists)

# Identify ports by description, never by a hard-coded COM number.
AT_DESC = "Lierda At Port"
ANNOUNCE_RE = re.compile(r"^SCRSHOT_V1 (\d+) (\d+) RLE6 (\d+)$")
SHOT_HEADER_RE = re.compile(r"^SHOT v1 (\d+) (\d+) (\d+)$")
SHOT_ROW_RE = re.compile(r"^SHOT (\d+) (\d+) ([0-9a-fA-F]{4}) ")
SHOT_END_RE = re.compile(r"^SHOT END (\d+)$")
TRAILER_RE = re.compile(r"^SCRSHOT_V1 END (\d+)$")


def find_port(description: str) -> str | None:
    """First port whose description contains `description` (case-insensitive)."""
    for port in list_ports.comports():
        if description.lower() in (port.description or "").lower():
            return port.device
    return None


def frame_sum(lines: list[str]) -> int:
    """Additive sum over the payload lines, matching the device side."""
    total = 0
    for line in lines:
        total = (total + sum(line.encode("latin-1"))) & 0xFFFFFFFF
    return total


def read_frame(ser: "serial.Serial", scale: int, timeout_s: float,
               keep: list[str]):
    """Collect one frame. Returns (info, payload_lines) or (None, reason)."""
    deadline = time.monotonic() + timeout_s
    payload: list[str] = []
    announce = None
    saw_end = False

    ser.reset_input_buffer()
    ser.write(("AT+SCRSHOT=%d\r\n" % scale).encode("ascii"))

    while time.monotonic() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        line = raw.decode("latin-1").rstrip("\r\n")
        if not line:
            continue
        keep.append(line)

        if announce is None:
            hit = ANNOUNCE_RE.match(line)
            if hit:
                announce = (int(hit.group(1)), int(hit.group(2)),
                            int(hit.group(3)))
            continue

        if TRAILER_RE.match(line):
            if not saw_end:
                return None, "trailer before SHOT END: the payload was cut short"
            expected = int(TRAILER_RE.match(line).group(1))
            got = frame_sum(payload)
            if got != expected:
                return None, ("checksum mismatch: device %u, host %u "
                              "(a payload line went missing)"
                              % (expected, got))
            return {"w": announce[0], "h": announce[1],
                    "scale": announce[2], "sum": got}, payload

        # Only the SHOT lines are the payload; a log line between them is normal
        # on a shared channel and does not take part in the sum.
        if (SHOT_HEADER_RE.match(line) or SHOT_ROW_RE.match(line)
                or SHOT_END_RE.match(line)):
            payload.append(line)
            if SHOT_END_RE.match(line):
                saw_end = True

    return None, "no complete frame within %.0fs" % timeout_s


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="AT+SCRSHOT -> PNG, on the AT/log channel.")
    parser.add_argument("--port", help="AT port device; default: find by description")
    parser.add_argument("--scale", type=int, default=2,
                        help="1 = full 360x360, 2 = half (default), 4 = quarter")
    parser.add_argument("--out", required=True, help="PNG to write")
    parser.add_argument("--zoom", type=int, default=0,
                        help="nearest-neighbour upscale; 0 = screen sized")
    parser.add_argument("--timeout", type=float, default=20.0,
                        help="seconds to wait for the trailer")
    parser.add_argument("--keep-text", help="also save the captured lines here")
    parser.add_argument("--baud", type=int, default=115200,
                        help="nominal baud; the CDC link ignores it")
    args = parser.parse_args(argv)

    if args.scale not in (1, 2, 3, 4):
        print("--scale must be 1..4", file=sys.stderr)
        return 2

    device = args.port or find_port(AT_DESC)
    if not device:
        print("no port matching %r; is the board plugged in?" % AT_DESC,
              file=sys.stderr)
        return 2

    try:
        ser = serial.Serial(device, args.baud, timeout=0.2)
    except serial.SerialException as error:
        print("cannot open %s: %s" % (device, error), file=sys.stderr)
        return 2

    keep: list[str] = []
    try:
        info, payload = read_frame(ser, args.scale, args.timeout, keep)
    finally:
        ser.close()

    if info is None:
        print(payload, file=sys.stderr)
        if args.keep_text:
            Path(args.keep_text).write_text("\n".join(keep), encoding="utf-8")
        return 1

    if args.keep_text:
        Path(args.keep_text).write_text("\n".join(payload), encoding="utf-8")

    blocks = shot.split_blocks("\n".join(payload))
    if len(blocks) != 1:
        print("expected 1 block, decoded %d" % len(blocks), file=sys.stderr)
        return 1
    scale, rows, cols, pixels = shot.parse_block(blocks[0])
    if len(pixels) != rows:
        print("only %d of %d rows arrived" % (len(pixels), rows), file=sys.stderr)
        return 1

    zoom = args.zoom or max(1, info["w"] // cols)
    rgb = shot.zoom_rows(shot.rows_to_rgb(rows, cols, pixels), zoom)
    shot.write_png(Path(args.out), cols * zoom, rows * zoom, rgb)

    print("frame %dx%d scale=%d capture=%dx%d zoom=%d rows=%d sum=%u out=%s"
          % (info["w"], info["h"], info["scale"], cols, rows, zoom, len(pixels),
             info["sum"], args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
