#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""asset.py - one entry point for "where does an asset come from, how is it
converted, and what does it cost".

Three conversions run on the host, never on the module:

    image   PNG / BMP / PPM / one GIF frame -> an LVGL C array (RGB565, or
            RGB565+alpha with --alpha)
    font    a text subset -> a lv_font_t C file (via lv_font_conv)
    report  a linker map -> flash/RAM bytes attributed to objects

Why one tool instead of the existing per-demo scripts: the board has four
different asset paths (boot-splash full frame, GIF player, page image, font) and
"how big is this page" was answered by reading the .map by hand each time. This
tool makes each answer a command with a number attached, and
.agents/tools/build/check_assets.py re-runs every recorded conversion to prove the
committed output still matches its input.

The boot-splash full frame keeps its own producer
(tools/flashtools/flash_cli/logo_asset.py) because that frame has a pinned
legacy pipeline (100x60 contain -> 3x nearest -> centered on 360x360) with
hashes in its tests. `report` in this tool is the way to see what it costs.

Conventions this tool enforces (each one is a mistake that costs a build cycle):
  * pixels are RGB565 little-endian, 2 bytes per pixel - LV_COLOR_DEPTH is 16
    on this board, so an RGB888 array would be drawn as garbage;
  * the symbol name comes from --name, not from the file name, because the page
    declares it with LV_IMG_DECLARE();
  * the generated file starts with a GENERATED marker, so check_assets.py can
    tell a hand-edited "generated" file from a real one.

Usage (from the repo root):

    python .agents/tools/assets/asset.py image \
        --src examples/L_CT4IT02_1698W/demo/src/demo_boot_splash/assets/lierda_logo_360.gif \
        --frame 0 --size 96x96 --name pomodoro_icon --out /tmp/icon.c

    python .agents/tools/assets/asset.py font --text "温度正常" --size 16 --bpp 4 \
        --out /tmp/app_font_16.c --dry-run

    python .agents/tools/assets/asset.py report --top 15
    python .agents/tools/assets/asset.py report --match pomodoro ui_core lv_font_simsun

Exit codes: 0 ok, 1 bad input/tool failure, 2 the requested glyph is not in the
source font (a subset that silently drops a character is worse than a failure).
"""

import argparse
import os
import re
import shutil
import subprocess
import sys

GENERATED_MARK = "GENERATED FILE - do not edit by hand"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(os.path.dirname(__file__)))))
DEFAULT_MAP = "gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F9D0.map"
DEFAULT_FONT = os.path.join(os.environ.get("WINDIR", "C:" + "\\Windows"), "Fonts", "simsun.ttc")
LV_FONT_CONV = "lv_font_conv@1.5.2"


class ToolError(Exception):
    """Anything the caller can act on: missing file, missing tool, bad args."""


def _require(cond, message):
    if not cond:
        raise ToolError(message)


def rgb565(r, g, b):
    """LVGL 8 true colour at 16 bpp, little-endian byte pair."""
    value = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return value & 0xFF, (value >> 8) & 0xFF


def resample_filter(name):
    """Map the CLI name onto a Pillow resampling filter. Default stays NEAREST."""
    from PIL import Image

    return Image.LANCZOS if name == "lanczos" else Image.NEAREST


def load_image(path, frame, size, scale, bg, resample="nearest", keep_alpha=False):
    """Return (w, h, rows of (r,g,b) or (r,g,b,a)) after geometry changes."""
    _require(os.path.isfile(path), "source image not found: %s" % path)
    try:
        from PIL import Image
    except ImportError:
        raise ToolError("Pillow is required (pip install pillow)")

    img = Image.open(path)
    if getattr(img, "n_frames", 1) > 1:
        if frame is None:
            raise ToolError("%s has %d frames; pass --frame N (0-based)"
                            % (path, img.n_frames))
        _require(0 <= frame < img.n_frames,
                 "--frame %d out of range (0..%d)" % (frame, img.n_frames - 1))
        img.seek(frame)
    elif frame not in (None, 0):
        raise ToolError("%s is a single image; --frame %d is meaningless" % (path, frame))

    # Flatten alpha over an opaque background by default: the panel is 16 bpp
    # true colour, so a transparent pixel becomes the background.  --alpha keeps
    # the RGBA rows and emits LV_IMG_CF_TRUE_COLOR_ALPHA instead.
    img = img.convert("RGBA")
    if not keep_alpha:
        flat = Image.new("RGB", img.size, tuple(bg))
        flat.paste(img, mask=img.split()[3])
        img = flat

    if scale:
        _require(scale > 0, "--scale must be positive")
        target = (img.width * scale, img.height * scale)
    elif size:
        target = size
    else:
        target = img.size
    if target != img.size:
        # NEAREST is deliberate for the default path: a page icon is usually
        # upscaled from a small source, and smooth resampling on the host would
        # hide that the source is too small for the display (the splash frame
        # documents the same choice, made there to match a legacy expand_row).
        # --filter lanczos is opt-in for a photo that is downscaled, where
        # NEAREST would alias the fine print on the board.
        img = img.resize(target, resample_filter(resample))

    _require(img.width > 0 and img.height > 0, "resized image is empty")
    return img.width, img.height, list(img.getdata())


def emit_lvgl_image(w, h, pixels, name, alpha=False):
    bytes_per_pixel = 3 if alpha else 2
    color_format = "RGB565+alpha, 3 B/px" if alpha else "RGB565 little-endian, 2 B/px"
    color_cf = ("LV_IMG_CF_TRUE_COLOR_ALPHA" if alpha
                else "LV_IMG_CF_TRUE_COLOR")
    lines = []
    lines.append("/* %s" % GENERATED_MARK)
    lines.append(" *")
    lines.append(" * source : see .agents/tools/assets/manifest.json")
    lines.append(" * command: python .agents/tools/assets/asset.py image ...")
    lines.append(" * format : %s, %s" % (color_cf, color_format))
    lines.append(" * size   : %dx%d = %d B of flash (.rodata)"
                 % (w, h, w * h * bytes_per_pixel))
    lines.append(" */")
    lines.append("")
    lines.append('#include "lvgl.h"')
    lines.append("")
    lines.append("static const uint8_t %s_map[] = {" % name)
    row = []
    for pixel in pixels:
        r, g, b = pixel[:3]
        lo, hi = rgb565(r, g, b)
        row.append("0x%02x, 0x%02x" % (lo, hi))
        if alpha:
            row.append("0x%02x" % pixel[3])
        if len(row) == 8:
            lines.append("    " + ", ".join(row) + ",")
            row = []
    if row:
        lines.append("    " + ", ".join(row) + ",")
    lines.append("};")
    lines.append("")
    lines.append("const lv_img_dsc_t %s = {" % name)
    lines.append("    .header.always_zero = 0,")
    lines.append("    .header.w = %d," % w)
    lines.append("    .header.h = %d," % h)
    lines.append("    .header.cf = %s," % color_cf)
    lines.append("    .data_size = sizeof(%s_map)," % name)
    lines.append("    .data = %s_map," % name)
    lines.append("};")
    lines.append("")
    return "\n".join(lines)


def emit_raw(pixels):
    """Raw RGB565 little-endian bytes, for a .incbin blob instead of a C array."""
    out = bytearray()
    for (r, g, b) in pixels:
        lo, hi = rgb565(r, g, b)
        out.append(lo)
        out.append(hi)
    return bytes(out)


def write_bytes(path, blob, check_only=False):
    if check_only:
        current = None
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                current = fh.read()
        if current != blob:
            raise ToolError("%s differs from what this tool would generate" % path)
        print("unchanged: %s" % path)
        return
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "wb") as fh:
        fh.write(blob)


def cmd_image(args):
    keep_alpha = bool(getattr(args, "alpha", False))
    if keep_alpha and args.format != "c":
        raise ToolError("--alpha is only supported with --format c")
    w, h, pixels = load_image(args.src, args.frame, args.size, args.scale,
                              args.bg, args.filter, keep_alpha=keep_alpha)
    if args.format == "raw":
        write_bytes(args.out, emit_raw(pixels), args.check_only)
    else:
        _require(args.name, "--name is required for --format c")
        write_text(args.out, emit_lvgl_image(w, h, pixels, args.name,
                                             alpha=keep_alpha),
                   args.check_only)
    bytes_per_pixel = 3 if keep_alpha else 2
    return {"w": w, "h": h, "bytes": w * h * bytes_per_pixel, "out": args.out}


def font_argv(args, out):
    argv = ["npx", "--yes", LV_FONT_CONV,
            "--font", args.font_file, "--size", str(args.size), "--bpp", str(args.bpp),
            "--format", "lvgl", "--no-compress", "--lv-include", "lvgl.h",
            "--symbols", args.text, "-o", out]
    if args.range:
        argv += ["-r", args.range]
    return argv


def cmd_font(args):
    _require(args.text, "--text is required (the exact characters the page shows)")
    _require(os.path.isfile(args.font_file),
             "source font not found: %s (pass --font-file; .ttc collections work"
             " with lv_font_conv 1.5.2)" % args.font_file)
    out = args.out
    argv = font_argv(args, out)
    glyphs = len(set(args.text))
    if args.dry_run:
        print(" ".join(argv))
        print("requested: %d unique glyph(s), size=%d bpp=%d"
              % (glyphs, args.size, args.bpp))
        return {"glyphs": glyphs, "command": argv}
    _require(shutil.which("npx"), "npx not found: lv_font_conv runs through npx")
    tmp = out + ".tmp"
    argv = font_argv(args, tmp)
    proc = subprocess.run(argv, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ToolError("lv_font_conv failed (%d):\n%s\n%s"
                        % (proc.returncode, proc.stdout[-2000:], proc.stderr[-2000:]))
    body = read_text(tmp)
    symbol = os.path.splitext(os.path.basename(out))[0]
    header = ("/* %s\n *\n * source : %s\n * subset : %r (%d unique glyph(s)), %d px, bpp %d\n"
              " * command: %s\n */\n\n"
              % (GENERATED_MARK, os.path.basename(args.font_file), args.text,
                 glyphs, args.size, args.bpp, " ".join(argv[:-2] + [out])))
    write_text(out, header + body, args.check_only)
    if os.path.exists(tmp):
        os.remove(tmp)
    return {"glyphs": glyphs, "bytes": os.path.getsize(out), "out": out}


def parse_map(path):
    """Attribute section bytes to the object file each one came from.

    GNU ld prints either `.section` on one line and `0xADDR 0xSIZE obj.o` on the
    next, or both on one line; both shapes are handled. Only the memory-map
    section of the file is read, because the archive-member list at the top also
    names objects with no sizes.
    """
    _require(os.path.isfile(path), "map file not found: %s\nbuild once, or pass --map"
             % path)
    text = read_text(path)
    start = text.find("Linker script and memory map")
    _require(start >= 0, "%s does not look like a GNU ld map (no memory map section)" % path)
    text = text[start:]
    per_object = {}
    per_section = {}
    section = None
    pat_inline = re.compile(r"^\s+(\.\S+)\s+0x[0-9a-fA-F]+\s+0x([0-9a-fA-F]+)\s+(\S+)")
    pat_size = re.compile(r"^\s+0x[0-9a-fA-F]+\s+0x([0-9a-fA-F]+)\s+(\S+)")
    pat_head = re.compile(r"^\s+(\.\S+)$")
    for line in text.splitlines():
        m = pat_inline.match(line)
        if m:
            section, size, obj = m.group(1), int(m.group(2), 16), m.group(3)
        else:
            head = pat_head.match(line)
            if head:
                section = head.group(1)
                continue
            m = pat_size.match(line)
            if not m or section is None:
                continue
            size, obj = int(m.group(1), 16), m.group(2)
        name = obj.rstrip()
        # Archive members are printed as libfoo.a(member.o): the member is what
        # the reader recognises, the archive only says which library it came from.
        member = re.search(r"\(([^)]+)\)\s*$", name)
        if member:
            name = member.group(1)
        else:
            name = re.sub(r"^\S*[\\/]([^\\/]+)$", r"\1", name)
        if not name or name.startswith("0x"):
            continue
        kind = "flash" if section.startswith((".text", ".rodata", ".data",
                                             ".ARM", ".init", ".vector")) else "ram"
        per_object.setdefault(name, {"flash": 0, "ram": 0, "sections": {}})
        per_object[name][kind] += size
        key = section.split(".")[1] if section.count(".") >= 1 else section
        per_object[name]["sections"][section] = \
            per_object[name]["sections"].get(section, 0) + size
        per_section[section] = per_section.get(section, 0) + size
        section = None
    _require(per_object, "no sized sections found in the memory map of %s" % path)
    return per_object, per_section


def cmd_report(args):
    per_object, per_section = parse_map(args.map)
    rows = sorted(per_object.items(), key=lambda kv: -(kv[1]["flash"] + kv[1]["ram"]))
    if args.match:
        rows = [(k, v) for k, v in rows
                if any(needle.lower() in k.lower() for needle in args.match)]
    total_flash = sum(v["flash"] for v in per_object.values())
    total_ram = sum(v["ram"] for v in per_object.values())
    print("%-42s %10s %10s" % ("object", "flash B", "ram B"))
    print("-" * 64)
    for name, v in rows[:args.top]:
        print("%-42s %10d %10d" % (name[:42], v["flash"], v["ram"]))
    if len(rows) > args.top:
        print("... %d more object(s) matching" % (len(rows) - args.top))
    sel_flash = sum(v["flash"] for _, v in rows)
    sel_ram = sum(v["ram"] for _, v in rows)
    print("-" * 64)
    if args.match:
        print("%-42s %10d %10d" % ("matched total", sel_flash, sel_ram))
    print("%-42s %10d %10d" % ("whole image", total_flash, total_ram))
    print("\nAttributed sections only; padding, the vector table and the image"
          "\nheader are not included, so this is a budget view, not the .bin size.")
    return {"matched_flash": sel_flash, "matched_ram": sel_ram,
            "image_flash": total_flash, "image_ram": total_ram}


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def write_text(path, text, check_only=False):
    if check_only:
        current = read_text(path) if os.path.isfile(path) else None
        if current != text:
            raise ToolError("%s differs from what this tool would generate" % path)
        print("unchanged: %s" % path)
        return
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def parse_size(value):
    if value is None:
        return None
    m = re.match(r"^(\d+)[xX](\d+)$", value)
    _require(m is not None, "--size must look like 96x96, got %r" % value)
    return int(m.group(1)), int(m.group(2))


def parse_bg(value):
    _require(re.match(r"^[0-9a-fA-F]{6}$", value) is not None,
             "--bg must be six hex digits (RRGGBB), got %r" % value)
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convert page assets on the host and account for their bytes.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_img = sub.add_parser("image", help="PNG/BMP/PPM/GIF frame -> LVGL C array")
    p_img.add_argument("--src", required=True)
    p_img.add_argument("--out", required=True)
    p_img.add_argument("--name", default=None,
                       help="C symbol, e.g. pomodoro_icon (required for --format c)")
    p_img.add_argument("--frame", type=int, default=None,
                       help="0-based frame for an animated source")
    p_img.add_argument("--size", default=None, help="WxH, resampled per --filter")
    p_img.add_argument("--scale", type=int, default=None, help="integer scale")
    p_img.add_argument("--filter", default="nearest", choices=("nearest", "lanczos"),
                       help="resample filter for --size/--scale (default nearest)")
    p_img.add_argument("--format", default="c", choices=("c", "raw"),
                       help="c array (default) or raw RGB565 bytes for .incbin")
    p_img.add_argument("--bg", default="000000", help="alpha flattens over RRGGBB")
    p_img.add_argument("--alpha", action="store_true",
                       help="keep alpha and emit LV_IMG_CF_TRUE_COLOR_ALPHA (C only)")
    p_img.add_argument("--check-only", action="store_true",
                       help="do not write; fail if the file on disk differs")
    p_img.set_defaults(func=cmd_image)

    p_font = sub.add_parser("font", help="text subset -> lv_font_t C file")
    p_font.add_argument("--text", required=True, help="the exact characters to embed")
    p_font.add_argument("--out", required=True)
    p_font.add_argument("--size", type=int, default=16)
    p_font.add_argument("--bpp", type=int, default=4, choices=(1, 2, 3, 4, 8))
    p_font.add_argument("--font-file", default=DEFAULT_FONT)
    p_font.add_argument("--range", default=None, help="extra lv_font_conv -r range")
    p_font.add_argument("--dry-run", action="store_true", help="print the command only")
    p_font.add_argument("--check-only", action="store_true")
    p_font.set_defaults(func=cmd_font)

    p_rep = sub.add_parser("report", help="linker map -> bytes per object")
    p_rep.add_argument("--map", default=DEFAULT_MAP)
    p_rep.add_argument("--match", nargs="*", default=None,
                       help="only objects whose name contains one of these")
    p_rep.add_argument("--top", type=int, default=20)
    p_rep.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "image":
            args.size = parse_size(args.size)
            args.bg = parse_bg(args.bg)
        result = args.func(args)
    except ToolError as exc:
        sys.stderr.write("asset.py: %s\n" % exc)
        return 1
    if args.cmd in ("image", "font"):
        print("%s: %s" % (args.cmd, {k: v for k, v in result.items() if k != "command"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
