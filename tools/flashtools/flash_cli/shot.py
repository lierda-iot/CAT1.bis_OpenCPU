"""Decode a captured SHOT block into a PNG.

The device cannot hand over a file, only log lines, so ui_scrshot.c emits the frame
as one text row per line and this tool turns it back into an image. Nothing here
needs a third-party library: zlib writes the PNG and the decoder is a few hundred
lines of plain parsing, which is what lets the tool run on any machine that can
already flash the board.

Usage:
    python tools/flashtools/flash_cli/shot.py --log out/boot.log --out out/shot.png
    python tools/flashtools/flash_cli/shot.py --log out/boot.log --out out/shot.png --zoom 2

Exit codes: 0 image written, 2 no SHOT block, 3 a row failed its checksum.
"""

from __future__ import annotations

import argparse
import re
import struct
import sys
import zlib
from pathlib import Path

# "SHOT v1 <scale> <rows> <cols>" then "SHOT <y> <runs> <sum> <hex...>" per row.
HEADER_RE = re.compile(r"SHOT v1 (\d+) (\d+) (\d+)")
ROW_RE = re.compile(r"SHOT (\d+) (\d+) ([0-9a-fA-F]{4}) ([0-9a-fA-F]+)")
TRAILER_RE = re.compile(r"SHOT END (\d+)")


def split_blocks(text: str):
    """Return each header..END run as its own text.

    One boot can capture every page, so the log holds several blocks back to
    back. Splitting first keeps the per-block parser as dumb as it was.
    """
    blocks = []
    current = []
    for line in text.splitlines():
        if HEADER_RE.search(line):
            if current:
                blocks.append("\n".join(current))
            current = [line]
        elif current:
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    return blocks


def parse_block(text: str):
    """Return (scale, rows, cols, {row_index: [(count, rgb565), ...]})."""
    scale = rows = cols = 0
    pixels: dict[int, list[tuple[int, int]]] = {}
    seen_end = False

    for line in text.splitlines():
        if not scale:
            hit = HEADER_RE.search(line)
            if hit:
                scale, rows, cols = (int(part) for part in hit.groups())
                continue
        hit = ROW_RE.search(line)
        if hit:
            index = int(hit.group(1))
            runs = int(hit.group(2))
            checksum = int(hit.group(3), 16)
            payload = hit.group(4)
            decoded: list[tuple[int, int]] = []
            total = 0
            for offset in range(0, runs * 6, 6):
                chunk = payload[offset : offset + 6]
                if len(chunk) < 6:
                    raise SystemExit(f"row {index}: truncated run at {offset}")
                decoded.append((int(chunk[0:2], 16), int(chunk[2:6], 16)))
                total += int(chunk[2:6], 16)
            if (total & 0xFFFF) != checksum:
                raise SystemExit(
                    f"row {index}: checksum {checksum:04x} != {total & 0xFFFF:04x}"
                )
            # A row longer than the encoder's per-line run cap arrives as
            # several lines with the same index; each carries its own checksum
            # for its own slice, so they are concatenated rather than replaced.
            pixels.setdefault(index, []).extend(decoded)
            continue
        if TRAILER_RE.search(line):
            seen_end = True

    if not scale:
        raise SystemExit("no SHOT v1 header in the log; was the capture taken?")
    if not seen_end:
        print("warning: no SHOT END line; the capture may be cut short")
    return scale, rows, cols, pixels


def rows_to_rgb(rows: int, cols: int, pixels) -> list[bytes]:
    """Expand the runs into one RGB888 bytes object per row."""
    out = []
    missing = 0
    for index in range(rows):
        runs = pixels.get(index)
        if runs is None:
            missing += 1
            out.append(bytes(cols * 3))
            continue
        rgb = bytearray()
        for count, color in runs:
            red = ((color >> 11) & 0x1F) * 255 // 31
            green = ((color >> 5) & 0x3F) * 255 // 63
            blue = (color & 0x1F) * 255 // 31
            rgb += bytes((red, green, blue)) * count
        if len(rgb) != cols * 3:
            raise SystemExit(
                f"row {index}: {len(rgb) // 3} pixels decoded, header says {cols}"
            )
        out.append(bytes(rgb))
    if missing:
        print(f"warning: {missing} row(s) missing from the capture (drawn black)")
    return out


def zoom_rows(rows: list[bytes], factor: int) -> list[bytes]:
    """Nearest-neighbour upscale, so a 180x180 capture reads at screen size."""
    if factor <= 1:
        return rows
    out = []
    for row in rows:
        wide = bytearray()
        for offset in range(0, len(row), 3):
            wide += row[offset : offset + 3] * factor
        for _ in range(factor):
            out.append(bytes(wide))
    return out


def write_png(path: Path, width: int, height: int, rows: list[bytes]) -> None:
    """Minimal 8-bit RGB PNG writer: one filter byte per row, zlib for the data."""
    raw = b"".join(b"\x00" + row for row in rows)
    compressed = zlib.compress(raw, 9)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + tag
            + payload
            + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", header))
        handle.write(chunk(b"IDAT", compressed))
        handle.write(chunk(b"IEND", b""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Turn a captured SHOT block into a PNG.",
    )
    parser.add_argument("--log", required=True, help="captured log file with the SHOT lines")
    parser.add_argument("--out", required=True, help="PNG to write")
    parser.add_argument(
        "--index",
        type=int,
        default=-1,
        help="which block to decode when the log holds several (-1: the last one)",
    )
    parser.add_argument(
        "--zoom",
        type=int,
        default=1,
        help="nearest-neighbour upscale factor (2 makes a half-scale capture screen sized)",
    )
    args = parser.parse_args(argv)

    log_path = Path(args.log)
    if not log_path.is_file():
        print(f"no such log: {log_path}", file=sys.stderr)
        return 2

    blocks = split_blocks(log_path.read_text(encoding="utf-8", errors="replace"))
    if not blocks:
        print(f"no SHOT v1 block in {log_path}; was the capture taken?", file=sys.stderr)
        return 2
    index = args.index if args.index >= 0 else len(blocks) + args.index
    if not 0 <= index < len(blocks):
        print(f"--index {args.index} is outside 1..{len(blocks)}", file=sys.stderr)
        return 2
    scale, rows, cols, pixels = parse_block(blocks[index])
    rgb = zoom_rows(rows_to_rgb(rows, cols, pixels), args.zoom)
    write_png(Path(args.out), cols * args.zoom, rows * args.zoom, rgb)

    print(
        f"block={index + 1}/{len(blocks)} scale={scale} capture={cols}x{rows} "
        f"zoom={args.zoom} out={args.out} rows={len(pixels)}/{rows}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
