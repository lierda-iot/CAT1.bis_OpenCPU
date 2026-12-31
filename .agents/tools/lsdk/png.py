#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PNG and PPM in, PNG and PPM out - no dependency beyond zlib.

Three callers, one parser each, and they must agree about pixels or the identity stops
meaning anything: the comparer hashes the PPM's pixel buffer, `show` writes those pixels
into a PNG, and `gallery` decides whether a frame is good enough to be a cover by
counting its colours. If those three disagreed about where a header ends, the
`frame:<12 hex>` in a log would name nothing.

So this module owns all four conversions:

  * `read_ppm` / `frame_id_of_ppm` - the frame the comparer hashes
  * `encode_png`                  - what `show` and `gallery` write
  * `decode_png`                  - so a written PNG can be read back, and so a *board*
                                    frame (a PNG nobody in this repo produced) can be
                                    measured instead of trusted
  * `stats` / `thumbnail`         - colour count and "still recognisable at 64x64"

Deliberately supported: 8-bit, non-interlaced, greyscale / RGB / RGB + alpha, filters
0-4. Deliberately refused: 16-bit, palette, interlaced. A decoder that quietly guesses
would turn "the cover is a real frame" into "the cover decoded to something".
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from pathlib import Path

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MODE_PIXELS = {"L": 1, "LA": 2, "RGB": 3, "RGBA": 4}
COLORTYPE_MODE = {0: "L", 2: "RGB", 4: "LA", 6: "RGBA"}


class BadPng(ValueError):
    """The bytes are not a PNG this module can read, and it says why."""


# ----------------------------------------------------------------------------- ppm


def read_ppm(path: Path) -> tuple[int, int, bytes] | None:
    """(width, height, pixels) of a binary PPM, or None if it is not one."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if not data.startswith(b"P6"):
        return None
    index = 2
    values = []
    while len(values) < 3:
        while index < len(data) and data[index:index + 1].isspace():
            index += 1
        if index >= len(data):
            return None
        if data[index:index + 1] == b"#":        # the format allows comments
            while index < len(data) and data[index:index + 1] not in (b"\n", b"\r"):
                index += 1
            continue
        start = index
        while index < len(data) and not data[index:index + 1].isspace():
            index += 1
        if start == index:
            return None
        try:
            values.append(int(data[start:index]))
        except ValueError:
            return None
    index += 1                       # exactly one whitespace byte after maxval
    pixels = data[index:]
    width, height = values[0], values[1]
    if not pixels or len(pixels) != width * height * 3:
        return None
    return width, height, pixels


def frame_id_of_ppm(path: Path) -> str | None:
    """`frame:<12 hex>` over the pixel buffer, not over the file.

    Hashing the file would fold the header into the identity, so a re-encode with the
    same pixels would look like a different frame. The header is skipped by parsing it,
    and an unparsable header returns None rather than a made-up id.
    """
    parsed = read_ppm(path)
    if parsed is None:
        return None
    return "frame:" + hashlib.sha256(parsed[2]).hexdigest()[:12]


# ----------------------------------------------------------------------------- png


def png_chunk(tag: bytes, payload: bytes) -> bytes:
    return (struct.pack(">I", len(payload)) + tag + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))


def encode_png(width: int, height: int, pixels: bytes, mode: str = "RGB") -> bytes:
    """8-bit PNG, not interlaced. Enough for a 360x360 screen, and no dependency.

    Python ships zlib but not PNG, and the alternative - a dependency for one image -
    is how a tool stops being runnable on a machine that has only Python.
    """
    stride = width * MODE_PIXELS.get(mode, 3)
    if len(pixels) != stride * height:
        raise ValueError("expected %d bytes for %dx%d %s, got %d"
                         % (stride * height, width, height, mode, len(pixels)))
    raw = b"".join(b"\x00" + pixels[row * stride:(row + 1) * stride]
                   for row in range(height))
    colour = {"L": 0, "RGB": 2, "LA": 4, "RGBA": 6}[mode]
    header = struct.pack(">IIBBBBB", width, height, 8, colour, 0, 0, 0)
    return (PNG_MAGIC + png_chunk(b"IHDR", header)
            + png_chunk(b"IDAT", zlib.compress(raw, 9)) + png_chunk(b"IEND", b""))


def _unfilter(raw: bytes, width: int, height: int, bpp: int) -> bytes:
    """Undo PNG filters 0-4. Returns the packed pixel rows (no filter bytes)."""
    stride = width * bpp
    rows = []
    previous = bytearray(stride)
    position = 0
    for _ in range(height):
        kind = raw[position]
        position += 1
        line = bytearray(raw[position:position + stride])
        position += stride
        if len(line) != stride:
            raise BadPng("truncated scanline")
        if kind == 0:
            pass
        elif kind == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif kind == 2:
            for i in range(stride):
                line[i] = (line[i] + previous[i]) & 0xFF
        elif kind == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + previous[i]) >> 1)) & 0xFF
        elif kind == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                up = previous[i]
                upper_left = previous[i - bpp] if i >= bpp else 0
                estimate = left + up - upper_left
                best = min((abs(estimate - left), left), (abs(estimate - up), up),
                           (abs(estimate - upper_left), upper_left))[1]
                line[i] = (line[i] + best) & 0xFF
        else:
            raise BadPng("filter %d is not supported" % kind)
        rows.append(bytes(line))
        previous = line
    return b"".join(rows)


def decode_png(data: bytes) -> dict:
    """{"width", "height", "mode", "pixels"} for an 8-bit, non-interlaced PNG."""
    if not data.startswith(PNG_MAGIC):
        raise BadPng("not a PNG (no signature)")
    position = len(PNG_MAGIC)
    header = None
    compressed = bytearray()
    while position + 8 <= len(data):
        (length,) = struct.unpack(">I", data[position:position + 4])
        tag = data[position + 4:position + 8]
        payload = data[position + 8:position + 8 + length]
        if len(payload) != length:
            raise BadPng("truncated %r chunk" % tag)
        position += 12 + length
        if tag == b"IHDR":
            header = struct.unpack(">IIBBBBB", payload)
        elif tag == b"IDAT":
            compressed += payload
        elif tag == b"IEND":
            break
    if header is None:
        raise BadPng("no IHDR chunk")
    width, height, depth, colour, _compression, _filter, interlace = header
    if depth != 8:
        raise BadPng("bit depth %d is not supported (only 8)" % depth)
    if interlace:
        raise BadPng("interlaced PNGs are not supported")
    mode = COLORTYPE_MODE.get(colour)
    if mode is None:
        raise BadPng("colour type %d is not supported (0, 2, 4, 6)" % colour)
    try:
        raw = zlib.decompress(bytes(compressed))
    except zlib.error as error:
        raise BadPng("IDAT does not decompress: %s" % error)
    bpp = MODE_PIXELS[mode]
    if len(raw) != (width * bpp + 1) * height:
        raise BadPng("decompressed size %d does not match %dx%d %s"
                     % (len(raw), width, height, mode))
    return {"width": width, "height": height, "mode": mode,
            "pixels": _unfilter(raw, width, height, bpp)}


def read_png(path: Path) -> dict:
    """`decode_png` for a file; raises BadPng for anything unreadable."""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise BadPng("cannot read %s: %s" % (path, error))
    return decode_png(data)


# ---------------------------------------------------------------------------- stats


def rgb_pixels(image: dict) -> bytes:
    """Pixels as RGB, dropping alpha. Alpha itself is checked separately."""
    mode, pixels = image["mode"], image["pixels"]
    if mode == "RGB":
        return pixels
    if mode == "RGBA":
        return b"".join(pixels[i:i + 3] for i in range(0, len(pixels), 4))
    if mode == "L":
        return b"".join(bytes((value, value, value)) for value in pixels)
    raise BadPng("mode %s cannot be expressed as RGB" % mode)


def stats(pixels: bytes, sample: int = 1) -> dict:
    """{"colours": distinct RGB values, "dominant_share": share of the commonest one}."""
    counts: dict[bytes, int] = {}
    total = 0
    for index in range(0, len(pixels) - 2, 3 * sample):
        triple = pixels[index:index + 3]
        counts[triple] = counts.get(triple, 0) + 1
        total += 1
    if not total:
        return {"colours": 0, "dominant_share": 1.0}
    return {"colours": len(counts), "dominant_share": max(counts.values()) / total}


def thumbnail(pixels: bytes, width: int, height: int, size: int) -> tuple[int, int, bytes]:
    """Nearest-neighbour shrink to at most `size` on the long side.

    Nearest neighbour, not a box filter, on purpose: averaging invents colours that were
    not on the screen, and the whole point of the 64x64 criterion is to ask whether the
    *real* colours are still there when the frame gets small.
    """
    factor = max(1, (max(width, height) + size - 1) // size)
    out_width = max(1, width // factor)
    out_height = max(1, height // factor)
    rows = []
    for y in range(out_height):
        row = bytearray()
        source = (y * factor) * width * 3
        for x in range(out_width):
            offset = source + (x * factor) * 3
            row += pixels[offset:offset + 3]
        rows.append(bytes(row))
    return out_width, out_height, b"".join(rows)
