#!/usr/bin/env python3
"""Compose the baseline contact sheet: every UI baseline on one reviewable image.

Why: the baselines are binary PPM, which most review tools will not open, so
"what does the UI look like right now" was only answerable by running the
simulator. One PNG with all of them makes the visual record reviewable in a pull
request or a report, without pretending it replaces the per-page comparison the
gates do.

It reads only what already exists, so it cannot drift into being a second source
of truth: the page list comes from the files on disk.

Usage:
    python examples/L_CT4IT02_1698W/sim/tools/preview_sheet.py
    python examples/L_CT4IT02_1698W/sim/tools/preview_sheet.py --out /tmp/sheet.png

Exit codes: 0 the sheet was written; 2 Pillow is missing or there are no baselines.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
SNAPSHOTS = SIM_DIR / "snapshots"
DEFAULT_OUT = SNAPSHOTS / "preview-sheet.png"
CELL = 360
PAD = 12
LABEL_H = 22
COLS = 3


def collect() -> list[tuple[str, Path]]:
    # The special scenes first (sim / ui / watch / menu - the ones that are not a
    # product screen but are still pinned), then the app screens, then the demo pages.
    special = [p for p in sorted(SNAPSHOTS.glob("*.ppm")) if not p.stem.startswith("app-")]
    items = [(p.stem, p) for p in special]
    items += [("app/" + p.stem.replace("app-", ""), p)
              for p in sorted(SNAPSHOTS.glob("app-*.ppm"))]
    items += [("demo/" + p.stem, p) for p in sorted((SNAPSHOTS / "demo").glob("*.ppm"))]
    return items


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--round", dest="round", action="store_true", default=True,
                        help="(default) mask each tile to the panel's inscribed circle (round glass)")
    parser.add_argument("--no-round", dest="round", action="store_false",
                        help="keep the tiles as the full square frame")
    args = parser.parse_args(argv[1:])

    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("[sheet] Pillow is required (pip install pillow)", file=sys.stderr)
        return 2

    items = collect()
    if not items:
        print("[sheet] no baselines under %s" % SNAPSHOTS, file=sys.stderr)
        return 2

    rows = (len(items) + COLS - 1) // COLS
    sheet = Image.new("RGB",
                      (COLS * CELL + (COLS + 1) * PAD, rows * (CELL + LABEL_H) + (rows + 1) * PAD),
                      (24, 24, 28))
    draw = ImageDraw.Draw(sheet)
    for index, (name, path) in enumerate(items):
        if args.round:
            import io
            from round_mask import mask_ppm_bytes
            image = Image.open(io.BytesIO(mask_ppm_bytes(path.read_bytes())))
        else:
            image = Image.open(path)
        image = image.convert("RGB").resize((CELL, CELL))
        x = PAD + (index % COLS) * (CELL + PAD)
        y = PAD + (index // COLS) * (CELL + LABEL_H + PAD)
        sheet.paste(image, (x, y + LABEL_H))
        draw.text((x + 2, y + 4), name, fill=(210, 210, 215))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.out)
    print("[sheet] %d baselines -> %s (%d B, %dx%d)"
          % (len(items), args.out, args.out.stat().st_size, sheet.size[0], sheet.size[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
