#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mask a panel frame to the inscribed circle -- the round glass of the panel.

The frame buffer stays a 360x360 square: that is what LVGL draws and what the
device's SHOT log carries.  The glass in front of it is round, so a picture
made for a person (a PNG copy, a contact sheet) reads better with the corners
black.  The simulator window draws exactly this disc with SDL_RenderGeometry;
the same test, on the pixels:

    a pixel belongs to the disc when its centre is at most min(w,h)/2 from the
    centre of the frame:   (2x+1-w)^2 + (2y+1-h)^2 <= min(w,h)^2

For L_CT4IT02_1698W this is the default for the pictures exported for people:
sim.exe --snapshot masks its PPM (--snapshot-full keeps the square frame),
page_artifacts.py and preview_sheet.py mask their PNGs (--no-round keeps the
square frame).  The PPM source artifacts, the baselines and every comparison
ask for the raw frame (--snapshot-full) and stay full square.

Usage:
    python tools/round_mask.py --in out/x.ppm --out out/x-round.ppm
    python tools/round_mask.py --in out/x.ppm --out out/x-round.png
    python tools/round_mask.py --selftest

Exit codes: 0 ok, 2 bad input (not P6, wrong size, no Pillow for .png).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PPM_HEADER = re.compile(rb"P6\s+(\d+)\s+(\d+)\s+(\d+)\s")


def in_disc(x: int, y: int, width: int, height: int) -> bool:
    """True when the centre of pixel (x, y) lies inside the inscribed circle."""
    dx = 2 * x + 1 - width
    dy = 2 * y + 1 - height
    r = width if width < height else height
    return dx * dx + dy * dy <= r * r


def mask_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """A copy of an RGB buffer with pixels outside the disc set to black."""
    if width <= 0 or height <= 0 or len(rgb) != width * height * 3:
        raise ValueError("rgb buffer is not %dx%d" % (width, height))
    out = bytearray(rgb)
    r = width if width < height else height
    for y in range(height):
        dy = 2 * y + 1 - height
        for x in range(width):
            dx = 2 * x + 1 - width
            if dx * dx + dy * dy > r * r:
                i = (y * width + x) * 3
                out[i] = out[i + 1] = out[i + 2] = 0
    return bytes(out)


def mask_ppm_bytes(data: bytes) -> bytes:
    """A P6 PPM with the same header and size, only the disc's pixels kept."""
    match = PPM_HEADER.match(data)
    if match is None:
        raise ValueError("not a P6 PPM")
    width, height = int(match.group(1)), int(match.group(2))
    body = data[match.end():]
    if len(body) != width * height * 3:
        raise ValueError("P6 body is %d bytes, expected %d"
                         % (len(body), width * height * 3))
    return data[:match.end()] + mask_rgb(width, height, body)


def selftest() -> int:
    """Pure arithmetic on tiny frames: no simulator, no Pillow."""
    assert in_disc(180, 180, 360, 360)
    assert not in_disc(0, 0, 360, 360) and not in_disc(359, 359, 360, 360)
    assert in_disc(0, 180, 360, 360) and in_disc(359, 180, 360, 360)   # touches the edge
    assert not in_disc(0, 0, 4, 4) and in_disc(1, 1, 4, 4)             # small frame: centre only
    tiny = bytes(range(4 * 4 * 3))
    masked = mask_rgb(4, 4, tiny)
    assert len(masked) == len(tiny)
    for y in range(4):
        for x in range(4):
            i = (y * 4 + x) * 3
            if in_disc(x, y, 4, 4):
                assert masked[i:i + 3] == tiny[i:i + 3], (x, y)
            else:
                assert masked[i:i + 3] == b"\0\0\0", (x, y)
    header = b"P6\n4 4\n255\n"
    assert mask_ppm_bytes(header + tiny) == header + masked
    try:
        mask_ppm_bytes(b"P3\n1 1\n255\n0 0 0")
    except ValueError:
        pass
    else:
        raise AssertionError("a non-P6 input was accepted")
    print("[round] selftest ok: disc test, mask_rgb, mask_ppm_bytes")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="mask a frame to the round panel's inscribed circle")
    ap.add_argument("--in", dest="src", help="P6 PPM (360x360 for this panel)")
    ap.add_argument("--out", dest="dst", help="output: .ppm or .png (png needs Pillow)")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.src or not args.dst:
        ap.error("--in and --out are both required (or --selftest)")
    try:
        masked = mask_ppm_bytes(Path(args.src).read_bytes())
    except (OSError, ValueError) as exc:
        print("[round] %s" % exc, file=sys.stderr)
        return 2
    dst = Path(args.dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.suffix.lower() == ".png":
        try:
            import io
            from PIL import Image
            Image.open(io.BytesIO(masked)).convert("RGB").save(dst)
        except ImportError:
            print("[round] Pillow is required for .png (write .ppm instead)", file=sys.stderr)
            return 2
    else:
        dst.write_bytes(masked)
    print("[round] %s -> %s" % (args.src, args.dst))
    return 0


if __name__ == "__main__":
    sys.exit(main())
