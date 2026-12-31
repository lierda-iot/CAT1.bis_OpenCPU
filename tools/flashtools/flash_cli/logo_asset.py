#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""logo_asset.py - build the boot-splash static frame (360x360 RGB565 LE).

What it is for
    `demo_boot_splash` shows either a GIF or exactly one pre-baked frame: a
    360x360 RGB565 little-endian bitmap of 360*360*2 = 259200 bytes, embedded
    with `.incbin` and written to the panel as one whole frame. Nothing about
    the picture is decoded on the device, so the geometry has to be baked in
    here, off-device, by exactly the pipeline the old in-firmware expansion
    used:

        source image (PNG / BMP / PPM)
          -> 100x60 contain, flattened over white   (the legacy logo bitmap)
          -> 3x nearest neighbour -> 300x180        (same as the old expand_row)
          -> centered at (30,90) on a white 360x360 frame
          -> 259200 B, little-endian RGB565

    The two intermediate hashes are pinned by the tests, so a refactor that
    changes a single pixel is caught mechanically instead of on the panel:

        100x60  12000 B  ec2702ffd62d422bc8ef16affff50e3253f6448a11623802deffd91456004340
        300x180 108000 B 0f5706d022b6e9c5a1475458e355ed612ce275ce98ba59a0e58a7ea958ade1a5
        360x360 259200 B dc5295dc72e39510a3497f6c81dd407f7fd7c444754002727218d66211be18af

Why Pillow
    The device only accepts the finished frame, so the host tool is free to use
    a real image library. Pillow decodes PNG/BMP/PPM (including palette and
    alpha) in one place; the previous hand-written decoders are gone together
    with the C header format they fed. The 3x upscale is still plain integer
    nearest neighbour, because that is what the firmware used to do.

Usage
    # regenerate the checked-in default frame from a picture
    python tools/flashtools/flash_cli/logo_asset.py my_logo.png

    # write a frame somewhere else (e.g. to stage a one-off BOOT_SPLASH_ASSET)
    python tools/flashtools/flash_cli/logo_asset.py my_logo.png --out out/frame.rgb565

    # machine gate: is the frame on disk the 259200 B frame of this picture?
    python tools/flashtools/flash_cli/logo_asset.py my_logo.png --check --json
    # ... or just: is the checked-in default frame intact (size + pinned sha)?
    python tools/flashtools/flash_cli/logo_asset.py --check --json

    # what is in the frame (white margin, non-white bbox, dominant colour)
    python tools/flashtools/flash_cli/logo_asset.py --stats

Exit codes
    0  frame written (convert / stats) or frame matches (check)
    1  the frame on disk does not match (check only)
    2  usage or environment error (missing input, unsupported format, bad size)

Output keys (--json): `ok` / `output` / `error` / `hint` - `hint` is always a
command that can be pasted to move forward.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

try:                                              # Pillow is a host tool dependency
    from PIL import Image, ImageOps
except ImportError:                               # pragma: no cover - env problem
    Image = ImageOps = None

EXIT_OK, EXIT_MISMATCH, EXIT_ENV = 0, 1, 2

# ── the one frame the firmware can show ─────────────────────────────────────
PANEL_WIDTH = 360
PANEL_HEIGHT = 360
BYTES_PER_PIXEL = 2
FRAME_BYTES = PANEL_WIDTH * PANEL_HEIGHT * BYTES_PER_PIXEL   # 259200

# ── geometry of the legacy logo bitmap and its 3x expansion ─────────────────
LOGO_WIDTH = 100
LOGO_HEIGHT = 60
LOGO_BYTES = LOGO_WIDTH * LOGO_HEIGHT * BYTES_PER_PIXEL       # 12000
SCALE = 3
SCALED_WIDTH = LOGO_WIDTH * SCALE                             # 300
SCALED_HEIGHT = LOGO_HEIGHT * SCALE                           # 180
SCALED_BYTES = SCALED_WIDTH * SCALED_HEIGHT * BYTES_PER_PIXEL  # 108000
OFFSET_X = (PANEL_WIDTH - SCALED_WIDTH) // 2                  # 30
OFFSET_Y = (PANEL_HEIGHT - SCALED_HEIGHT) // 2                # 90

WHITE = (255, 255, 255)
FITS = ("contain", "cover", "stretch")
DEFAULT_FIT = "contain"

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ASSET_REL = ("examples/L_CT4IT02_1698W/app/src/app_boot_splash/"
                     "assets/lierda_logo_360x360.rgb565")
DEFAULT_ASSET = REPO_ROOT / DEFAULT_ASSET_REL
DEFAULT_FRAME_SHA256 = ("dc5295dc72e39510a3497f6c81dd407f7fd7c444754002727218"
                        "d66211be18af")
SCALED_FRAME_SHA256 = ("0f5706d022b6e9c5a1475458e355ed612ce275ce98ba59a0e5"
                       "8a7ea958ade1a5")

NAMED_COLORS = {
    "white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0),
    "green": (0, 255, 0), "blue": (0, 0, 255), "gray": (128, 128, 128),
    "grey": (128, 128, 128),
}
SUPPORTED_FORMATS = ("PNG", "BMP", "PPM")
GIF_MAGIC = (b"GIF87a", b"GIF89a")
PILLOW_HINT = ("python -m pip install Pillow   "
               "# the frame generator decodes PNG/BMP/PPM with Pillow")


class LogoAssetError(ValueError):
    """Raised for anything the caller can act on (bad input, bad format).

    A ValueError subclass on purpose: every flash_cli entry point already turns
    ValueError into exit code 2 with a scrubbed, actionable message, so a bad
    picture (or a missing Pillow) can never escape as a traceback.
    """


# ---------------------------------------------------------------------------
# pure helpers: colour, geometry, bytes  (unit-tested, no I/O)
# ---------------------------------------------------------------------------


def rgb888_to_rgb565(r, g, b):
    """8-bit per channel -> RGB565 word (5/6/5, high bits kept)."""
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def pack_rgb565le(word):
    """RGB565 word -> the two bytes the panel wants (little-endian)."""
    return bytes((word & 0xFF, (word >> 8) & 0xFF))


def nearest_index(dst, factor=SCALE):
    """Destination pixel index -> source pixel index for a `factor` upscale."""
    if factor < 1:
        raise LogoAssetError("scale factor must be >= 1")
    if dst < 0:
        raise LogoAssetError("pixel index must be >= 0")
    return dst // factor


def expand_logo_3x(payload):
    """12000 B logo -> 108000 B 3x nearest-neighbour frame.

    Byte-identical to the old firmware expansion: destination pixel (x, y)
    reads source pixel (x // 3, y // 3), and both are little-endian RGB565.
    """
    if len(payload) != LOGO_BYTES:
        raise LogoAssetError("logo payload must be %d bytes, got %d"
                             % (LOGO_BYTES, len(payload)))
    stride = LOGO_WIDTH * BYTES_PER_PIXEL
    rows = []
    for sy in range(LOGO_HEIGHT):
        row = payload[sy * stride:(sy + 1) * stride]
        wide = bytearray()
        for x in range(LOGO_WIDTH):
            wide += row[x * BYTES_PER_PIXEL:x * BYTES_PER_PIXEL + BYTES_PER_PIXEL] * SCALE
        rows.append(bytes(wide) * SCALE)           # one source row -> three rows
    return b"".join(rows)


def center_on_frame(payload):
    """108000 B 300x180 frame -> 259200 B 360x360 frame, centered on white."""
    if len(payload) != SCALED_BYTES:
        raise LogoAssetError("scaled frame must be %d bytes, got %d"
                             % (SCALED_BYTES, len(payload)))
    white_row = pack_rgb565le(0xFFFF) * PANEL_WIDTH
    row_bytes = SCALED_WIDTH * BYTES_PER_PIXEL
    margin = pack_rgb565le(0xFFFF) * OFFSET_X
    rows = []
    for y in range(PANEL_HEIGHT):
        if OFFSET_Y <= y < OFFSET_Y + SCALED_HEIGHT:
            start = (y - OFFSET_Y) * row_bytes
            rows.append(margin + payload[start:start + row_bytes] + margin)
        else:
            rows.append(white_row)
    return b"".join(rows)


def frame_from_logo(payload):
    """12000 B logo -> the 259200 B static frame the panel can show."""
    return center_on_frame(expand_logo_3x(payload))


def parse_color(text):
    """'white' / 'FFF' / 'FFFFFF' / '0xFFFFFF' / '#FFF' -> (r, g, b)."""
    if text is None:
        return WHITE
    t = str(text).strip().lower()
    if t in NAMED_COLORS:
        return NAMED_COLORS[t]
    t = t.lstrip("#")
    if t.startswith("0x"):
        t = t[2:]
    if not re.match(r"^[0-9a-f]+$", t):
        raise LogoAssetError("bad --bg %r, expected white|black|RRGGBB" % (text,))
    if len(t) == 3:
        t = "".join(c * 2 for c in t)
    if len(t) != 6:
        raise LogoAssetError("bad --bg %r, expected 3 or 6 hex digits" % (text,))
    return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))


def frame_stats(payload):
    """Measured facts about a frame - what --stats and --json report."""
    if len(payload) % BYTES_PER_PIXEL:
        raise LogoAssetError("frame length %d is not a whole number of pixels"
                             % len(payload))
    words = [payload[i] | (payload[i + 1] << 8) for i in range(0, len(payload), 2)]
    counts = {}
    xs, ys = [], []
    width = PANEL_WIDTH if len(words) == PANEL_WIDTH * PANEL_HEIGHT else 0
    for i, w in enumerate(words):
        counts[w] = counts.get(w, 0) + 1
        if w != 0xFFFF and width:
            xs.append(i % width)
            ys.append(i // width)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    non_white = sum(n for w, n in counts.items() if w != 0xFFFF)
    bbox = (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, -1, -1)
    dominant = ranked[0][0] if ranked else 0
    dominant_count = ranked[0][1] if ranked else 0
    for word, count in ranked:                     # prefer a real logo colour
        if word != 0xFFFF:
            dominant, dominant_count = word, count
            break
    return {
        "pixels": len(words),
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "white": counts.get(0xFFFF, 0),
        "non_white": non_white,
        "bbox": bbox,
        "dominant": dominant,
        "dominant_count": dominant_count,
    }


# ---------------------------------------------------------------------------
# Image (Pillow) layer: any supported picture -> the 100x60 logo bitmap
# ---------------------------------------------------------------------------


def _require_pillow():
    if Image is None:                              # pragma: no cover - env problem
        raise LogoAssetError("Pillow is not importable; " + PILLOW_HINT)


def _resampling():
    """Pillow 9+ moved the filters under Image.Resampling."""
    return getattr(Image, "Resampling", Image)


def flatten_alpha(image, bg=WHITE):
    """Composite any alpha/transparency over `bg` and return an RGB image."""
    transparent = "transparency" in image.info
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and transparent):
        rgba = image.convert("RGBA")
        base = Image.new("RGBA", rgba.size, tuple(bg) + (255,))
        base.alpha_composite(rgba)
        return base.convert("RGB")
    return image.convert("RGB")


def logo_canvas(image, fit=DEFAULT_FIT, bg=WHITE):
    """Any picture -> the 100x60 RGB565-source canvas (contain, white by default)."""
    if fit not in FITS:
        raise LogoAssetError("bad --fit %r, expected one of %s"
                             % (fit, "|".join(FITS)))
    rgb = flatten_alpha(image, bg)
    if rgb.width < 1 or rgb.height < 1:
        raise LogoAssetError("source image has zero size")
    if rgb.size == (LOGO_WIDTH, LOGO_HEIGHT) and fit == "contain":
        return rgb                                 # exact size: no resampling at all
    if fit == "stretch":
        return rgb.resize((LOGO_WIDTH, LOGO_HEIGHT), _resampling().LANCZOS)
    if fit == "cover":
        return ImageOps.fit(rgb, (LOGO_WIDTH, LOGO_HEIGHT),
                            method=_resampling().LANCZOS, centering=(0.5, 0.5))
    contained = ImageOps.contain(rgb, (LOGO_WIDTH, LOGO_HEIGHT),
                                 method=_resampling().LANCZOS)
    canvas = Image.new("RGB", (LOGO_WIDTH, LOGO_HEIGHT), bg)
    canvas.paste(contained, ((LOGO_WIDTH - contained.width) // 2,
                             (LOGO_HEIGHT - contained.height) // 2))
    return canvas


def image_to_rgb565le(image):
    """RGB image -> little-endian RGB565 bytes (row major)."""
    rgb = image.convert("RGB")
    data = rgb.tobytes()
    out = bytearray(len(data) // 3 * BYTES_PER_PIXEL)
    pos = 0
    for i in range(0, len(data), 3):
        word = rgb888_to_rgb565(data[i], data[i + 1], data[i + 2])
        out[pos] = word & 0xFF
        out[pos + 1] = (word >> 8) & 0xFF
        pos += BYTES_PER_PIXEL
    return bytes(out)


def load_image(path):
    """Open a PNG/BMP/PPM with Pillow; anything else is rejected with a hint."""
    _require_pillow()
    if not os.path.isfile(path):
        raise LogoAssetError("input image not found: %s" % path)
    try:
        image = Image.open(path)
        image.load()
    except (OSError, ValueError) as exc:
        raise LogoAssetError("cannot decode %s as an image (%s); re-save it as PNG"
                             % (path, exc))
    fmt = (image.format or "").upper()
    if fmt not in SUPPORTED_FORMATS:
        raise LogoAssetError("unsupported image format %s; PNG / BMP / PPM are "
                             "supported - re-save the picture as PNG" % (fmt or "?"))
    return image


def logo_payload(source, fit=DEFAULT_FIT, bg=WHITE):
    """PNG/BMP/PPM file -> the 12000 B 100x60 RGB565 LE logo bitmap."""
    image = load_image(source)
    return image_to_rgb565le(logo_canvas(image, fit, bg))


def convert_frame(source, fit=DEFAULT_FIT, bg=WHITE):
    """PNG/BMP/PPM file -> the 259200 B 360x360 RGB565 LE static frame."""
    return frame_from_logo(logo_payload(source, fit, bg))


# ---------------------------------------------------------------------------
# GIF assets: the static path needs a frame, the GIF path is a raw copy
# ---------------------------------------------------------------------------


def copy_gif_asset(source, destination):
    """Copy a GIF asset byte-for-byte (never transcode) to `destination`."""
    if not os.path.isfile(source):
        raise LogoAssetError("GIF asset not found: %s" % source)
    with open(source, "rb") as fh:
        data = fh.read()
    if not data:
        raise LogoAssetError("GIF asset is empty: %s" % source)
    if data[:6] not in GIF_MAGIC:
        raise LogoAssetError("%s is not a GIF (bad signature); the GIF mode needs "
                             "a real GIF file" % source)
    parent = os.path.dirname(os.path.abspath(destination))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(destination, "wb") as fh:
        fh.write(data)
    return len(data)


# ---------------------------------------------------------------------------
# path display: never leak an absolute machine path into evidence
# ---------------------------------------------------------------------------


def display_path(path):
    """Repo-relative when inside the checkout, otherwise just the file name."""
    try:
        return Path(path).resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return Path(path).name


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def output_path(text):
    if not text:
        return DEFAULT_ASSET
    return Path(text).expanduser()


def do_convert(args):
    payload = convert_frame(args.input, args.fit, args.bg)
    stats = frame_stats(payload)
    out = output_path(args.out)
    parent = out.parent
    if parent and not parent.is_dir():
        try:
            parent.mkdir(parents=True)
        except OSError as exc:
            raise LogoAssetError("cannot create %s: %s" % (display_path(parent), exc))
    with open(out, "wb") as fh:
        fh.write(payload)
    res = {"ok": True,
           "output": {"asset": display_path(out), "bytes": len(payload),
                      "sha256": stats["sha256"], "width": PANEL_WIDTH,
                      "height": PANEL_HEIGHT,
                      "source": display_path(args.input), "fit": args.fit,
                      "bg": "#%02X%02X%02X" % tuple(args.bg)},
           "error": "", "hint": ""}
    if not args.json:
        print("== logo_asset: wrote %s ==" % display_path(out))
        print("   source : %s -> %dx%d frame (%dx%d logo, %dx nearest, +(%d,%d))"
              % (display_path(args.input), PANEL_WIDTH, PANEL_HEIGHT,
                 LOGO_WIDTH, LOGO_HEIGHT, SCALE, OFFSET_X, OFFSET_Y))
        print("   payload: %d bytes, sha256 %s" % (len(payload), stats["sha256"]))
        print("   content: white %d, non-white %d, bbox %s, dominant 0x%04X"
              % (stats["white"], stats["non_white"], stats["bbox"], stats["dominant"]))
        if display_path(out) == DEFAULT_ASSET_REL and \
                stats["sha256"] != DEFAULT_FRAME_SHA256:
            print("   note   : this is now the project default frame; the pinned "
                  "sha256 for the Lierda logo changed")
    return res


def read_asset(path):
    if not os.path.isfile(path):
        raise LogoAssetError("frame to check not found: %s" % display_path(path))
    with open(path, "rb") as fh:
        return fh.read()


def do_check(args):
    out = output_path(args.out)
    on_disk = read_asset(out)
    problems = []
    if len(on_disk) != FRAME_BYTES:
        problems.append("size is %d B, the panel frame must be exactly %d B"
                        % (len(on_disk), FRAME_BYTES))
    if not args.input and display_path(out) != DEFAULT_ASSET_REL:
        if not problems:
            raise LogoAssetError(
                "--check of a non-default frame needs the source picture, so the "
                "frame can be recomputed and compared")
    expected_sha = hashlib.sha256(on_disk).hexdigest()
    if args.input:
        payload = convert_frame(args.input, args.fit, args.bg)
        if len(on_disk) == len(payload) and on_disk != payload:
            problems.append("frame bytes differ from the converted image")
        expected_sha = hashlib.sha256(payload).hexdigest()
    elif display_path(out) == DEFAULT_ASSET_REL:
        # No picture given: validate the shipped default against its pinned sha.
        if expected_sha != DEFAULT_FRAME_SHA256:
            problems.append("default frame sha256 differs from the pinned value")
    same = not problems
    rebuilt = " ".join(filter(None, [args.input or "<source image>",
                                     ("--out " + str(args.out)) if args.out else ""]))
    res = {"ok": same,
           "output": {"asset": display_path(out), "asset_bytes": len(on_disk),
                      "expected_bytes": FRAME_BYTES,
                      "asset_sha256": hashlib.sha256(on_disk).hexdigest(),
                      "expected_sha256": expected_sha if args.input
                      else DEFAULT_FRAME_SHA256},
           "error": "; ".join(problems),
           "hint": "" if same else
           ("python tools/flashtools/flash_cli/logo_asset.py " + rebuilt)}
    if not args.json:
        print("== logo_asset --check: %s ==" % ("MATCH" if same else "MISMATCH"))
        print("   frame    : %s (%d bytes)" % (display_path(out), len(on_disk)))
        print("   expected : %d bytes, sha256 %s"
              % (FRAME_BYTES, res["output"]["expected_sha256"] or "-"))
        if not same:
            print("   problem  : %s" % res["error"])
            print("   hint     : %s" % res["hint"])
    return res


def do_stats(args):
    if args.input:
        payload = convert_frame(args.input, args.fit, args.bg)
        origin = display_path(args.input)
    else:
        payload = read_asset(output_path(args.out))
        origin = display_path(output_path(args.out))
    if len(payload) != FRAME_BYTES:
        raise LogoAssetError("frame is %d B, expected %d B" % (len(payload), FRAME_BYTES))
    stats = frame_stats(payload)
    res = {"ok": True,
           "output": {"asset": origin, "bytes": stats["bytes"],
                      "sha256": stats["sha256"], "width": PANEL_WIDTH,
                      "height": PANEL_HEIGHT, "white": stats["white"],
                      "non_white": stats["non_white"],
                      "bbox": list(stats["bbox"]),
                      "dominant": "0x%04X" % stats["dominant"],
                      "dominant_count": stats["dominant_count"]},
           "error": "", "hint": ""}
    if not args.json:
        print("== logo_asset --stats: %s ==" % origin)
        print("   frame  : %d bytes (%dx%d RGB565 LE)"
              % (stats["bytes"], PANEL_WIDTH, PANEL_HEIGHT))
        print("   sha256 : %s" % stats["sha256"])
        print("   content: white %d, non-white %d, bbox %s, dominant 0x%04X x%d"
              % (stats["white"], stats["non_white"], stats["bbox"],
                 stats["dominant"], stats["dominant_count"]))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Build the boot-splash 360x360 RGB565 static frame from a picture.")
    ap.add_argument("input", nargs="?",
                    help="source picture (PNG / BMP / PPM); omit for --check of the default frame")
    ap.add_argument("--out", help="frame file to write, or the existing frame for --check "
                                  "(default %s)" % DEFAULT_ASSET_REL)
    ap.add_argument("--fit", default=DEFAULT_FIT, choices=FITS,
                    help="how the picture maps onto the 100x60 logo, default %s"
                         % DEFAULT_FIT)
    ap.add_argument("--bg", default="white",
                    help="background / alpha flatten colour, default white")
    ap.add_argument("--check", action="store_true",
                    help="verify the frame on disk (exact %d B and matching content)"
                         % FRAME_BYTES)
    ap.add_argument("--stats", action="store_true",
                    help="report frame content statistics without writing")
    ap.add_argument("--json", action="store_true", help="machine readable result")
    args = ap.parse_args(argv)
    try:
        args.bg = parse_color(args.bg)
        if args.check:
            res = do_check(args)
        elif args.stats:
            res = do_stats(args)
        else:
            if not args.input:
                raise LogoAssetError("a source picture is required to build a frame; "
                                     "use --check to inspect the frame on disk")
            res = do_convert(args)
    except LogoAssetError as exc:
        res = {"ok": False, "output": {}, "error": str(exc),
               "hint": "python tools/flashtools/flash_cli/logo_asset.py --help"}
        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print("ERROR: %s" % exc, file=sys.stderr)
            print("  hint: %s" % res["hint"], file=sys.stderr)
        return EXIT_ENV
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    return EXIT_OK if res["ok"] else EXIT_MISMATCH


if __name__ == "__main__":
    sys.exit(main())
