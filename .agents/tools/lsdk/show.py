#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Look at a subject: the frame as an image. Read-only.

`show` converts the reference PPM the comparer hashes into a PNG under `out/frames/`,
named with the frame id. That name is the whole point: an image pasted into a ticket or
a review can be matched back to the `frame:<12 hex>` the comparer prints, so "it looks
the same" becomes a claim with an identity attached.

There is no window mode yet, deliberately. The window is the simulator's own
(`sim.exe`); a second renderer that only looks similar to the real one would make
"what the user sees" depend on which viewer ran. When the live frame is wired, it goes
through the same binary that produces the baselines.

The argument parsing lives in cli.py - one command, one parser.
"""

from __future__ import annotations

from pathlib import Path

from . import ask as ask_mod
from . import png as png_mod

FRAMES_DIR = "out/frames"

# Kept as module names because two of them are older than png.py and are used from
# tests and from `gallery`; the implementation lives in png.py either way.
png_chunk = png_mod.png_chunk
encode_png = png_mod.encode_png
read_ppm = png_mod.read_ppm
frame_id_of_ppm = png_mod.frame_id_of_ppm


def show_png(root: Path, subject: str, outdir: str = FRAMES_DIR) -> dict:
    """Write the reference frame of a page as a PNG, and describe what was written."""
    resolution = ask_mod.resolve(root, subject)
    if resolution.candidates:
        raise ask_mod.NotFound("%s is ambiguous" % resolution.kind,
                               candidates=resolution.candidates)
    if resolution.kind != "demo":
        raise ask_mod.NotFound("%r is not a page: png mode needs a demo:<page>" % subject)
    page = resolution.value
    frame = ask_mod.reference_frame(root, page)
    if frame is None:
        raise ask_mod.NotFound("page %r has no reference frame under %s"
                               % (page, ask_mod.REFERENCE_DIR),
                               candidates=ask_mod.demo_names(root))
    parsed = ask_mod.read_ppm(frame)
    frame_id = ask_mod.frame_id_of_ppm(frame)
    if parsed is None or frame_id is None:
        raise ask_mod.NotFound("%s is not a readable P6 PPM" % frame.name)
    width, height, pixels = parsed
    target = root / outdir / ("%s-ref-%s.png" % (page, frame_id.split(":")[1]))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encode_png(width, height, pixels))
    return {
        "schema": "lsdk-show/1",
        "subject": "demo:" + page,
        "mode": "png",
        "path": str(target.relative_to(root)).replace("\\", "/"),
        "width": width,
        "height": height,
        "frame": frame_id,
        "note": "参考帧，不是本轮画面；同一份像素，比较器哈希的就是它",
    }


def render(result: dict) -> str:
    return "\n".join([
        "%s  ·  png  ·  %s" % (result["subject"], result["frame"]),
        "  %dx%d  %s" % (result["width"], result["height"], result["path"]),
        "  %s" % result["note"],
    ])
