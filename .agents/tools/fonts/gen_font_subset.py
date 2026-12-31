#!/usr/bin/env python
"""Cut a small LVGL 8 bitmap font out of a large one, offline.

Why this exists
---------------
The board has to show a handful of Chinese labels, and a full CJK font is
571,638 B of glyph bitmaps -- 30% of the application partition for maybe thirty
characters. Two ways out:

* render the characters from a TTF with `lv_font_conv` on every build. That needs
  Node, npm and the TTF, and the TTF is not in this repo (the CJK font we ship
  was made from `C:\\Windows\\Fonts\\simhei.ttf` on somebody's laptop). Not
  reproducible on another machine, so not usable as the source of truth.
* take the glyphs straight out of the font that is already in git.

This script does the second one. Input and output are both LVGL 8 font C files,
so the only thing it needs is Python and a file that is already tracked -- no
network, no Node, no TTF, byte-identical output on any machine.

What it does
------------
1. Parses an LVGL 8 "fmt_txt" font: the `glyph_bitmap` byte array, the
   `glyph_dsc` table and the `cmaps` (codepoint -> glyph id).
2. Looks up the requested characters, reports the ones the source font does not
   have (that is the check that matters: a missing glyph renders as a blank box
   on the panel and nobody notices until a customer does).
3. Re-emits a font with only those glyphs. Every contiguous run of codepoints
   becomes one `LV_FONT_FMT_TXT_CMAP_FORMAT0_TINY` cmap, so the output needs no
   unicode_list and no glyph id offsets at all -- the simplest shape LVGL
   supports, and the one that is easiest to audit by eye.

Format notes that cost time to rediscover
-----------------------------------------
* `range_length` is compared as `if(rcp > range_length) continue;` in
  lv_font_fmt_txt.c, so it is an *inclusive offset*, i.e. count - 1. This file
  emits count - 1 and would rather be exact than match the off-by-one that
  lv_font_conv leaves behind.
* `unicode_list` entries are `codepoint - range_start`, not deltas: see
  get_glyph_dsc_id() and unicode_list_compare() in lv_font_fmt_txt.c.
* A glyph's bitmap is `glyph_bitmap[bitmap_index of this glyph ..
  bitmap_index of the next one)`. The last glyph runs to the end of the array.
  `glyph_dsc[0]` is the reserved "missing" glyph and has no bitmap of its own.

Usage
-----
    python .agents/tools/fonts/gen_font_subset.py \\
        --font examples/L_CT4IT02_1698W/ui/fonts/lv_font_cjk16_simhei.c \\
        --chars examples/L_CT4IT02_1698W/ui/fonts/ui_font_zh16_chars.txt \\
        --name ui_font_zh16 --fallback lv_font_montserrat_16 \\
        --out examples/L_CT4IT02_1698W/ui/fonts/ui_font_zh16.c

Pages do not call this script: they call `.agents/tools/fonts/build_ui_font.py`, which
collects the characters from the sources and then runs this generator. The call
above is what the asset manifest reproduces, i.e. the second, independent check
on the same bytes.

`--check-sources <file>...` additionally fails when a CJK character that appears
in those C files is not in the subset, which is the half of the job a generator
usually forgets: it is not enough to render the characters you thought of.

Exit codes: 0 = wrote the font (or the check passed), 1 = missing glyphs or a
malformed source font. Nothing is written when the check fails.
"""

import argparse
import hashlib
import io
import os
import re
import sys

# Fields of lv_font_fmt_txt_glyph_dsc_t, in the order this script emits them.
DSC_FIELDS = ("bitmap_index", "adv_w", "box_w", "box_h", "ofs_x", "ofs_y")

# lv_font_fmt_txt_cmap_type_t values we can consume. FORMAT0 = contiguous,
# SPARSE = unicode_list; TINY = 16-bit glyph ids, FULL = extra offset list.
CMAP_TYPES = (
    "FORMAT0_TINY",
    "FORMAT0_FULL",
    "SPARSE_TINY",
    "SPARSE_FULL",
)

CJK_RANGES = ((0x2E80, 0x9FFF), (0xF900, 0xFAFF), (0xFF00, 0xFFEF))


def is_cjk(ch):
    """True for the codepoints this repo calls "Chinese text" (labels, not emoji)."""
    return any(lo <= ord(ch) <= hi for lo, hi in CJK_RANGES)


def _strip_comments(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _numbers(block):
    """Every integer literal in a C initialiser block, hex or decimal."""
    out = []
    for token in re.findall(r"0[xX][0-9a-fA-F]+|\d+", block):
        out.append(int(token, 16) if token.lower().startswith("0x") else int(token))
    return out


def _array_body(text, symbol):
    """The initialiser of `symbol[] = { ... };` (comments removed)."""
    match = re.search(r"\b%s\s*\[\s*\]\s*=\s*\{" % re.escape(symbol), text)
    if match is None:
        raise SystemExit("font: %s[] not found" % symbol)
    start = match.end() - 1
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return _strip_comments(text[start : index + 1])
    raise SystemExit("font: %s[] is not closed" % symbol)


def _int_or_symbol(text, field, symbols):
    match = re.search(r"\.%s\s*=\s*([A-Za-z_][A-Za-z0-9_]*|0[xX][0-9a-fA-F]+|\d+)"
                      % field, text)
    if match is None:
        raise SystemExit("font: field .%s missing in %r" % (field, text[:80]))
    token = match.group(1)
    if token in symbols:
        return symbols[token]
    if token.lower().startswith("0x"):
        return int(token, 16)
    if token.isdigit():
        return int(token)
    raise SystemExit("font: .%s = %s is a symbol this script cannot resolve"
                     % (field, token))


def _blocks(text, symbol):
    """Split `symbol[] = { {..}, {..}, };` into one string per element."""
    body = _array_body(text, symbol)
    inner = body[body.index("{") + 1 : body.rindex("}")]
    out = []
    depth = 0
    start = None
    for index, ch in enumerate(inner):
        if ch == "{":
            if depth == 0:
                start = index
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                out.append(inner[start : index + 1])
    return out


class Font(object):
    """An LVGL 8 fmt_txt bitmap font, parsed into plain Python."""

    def __init__(self, path):
        with io.open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        self.path = path
        self.text = text

        header = re.search(r"Opts:(.*)", text)
        self.opts = header.group(1).strip() if header else ""
        bpp = re.search(r"Bpp:\s*(\d+)", text)
        size = re.search(r"Size:\s*(\d+)", text)
        self.source_bpp = int(bpp.group(1)) if bpp else None
        self.source_size = int(size.group(1)) if size else None

        self.bitmap = bytes(_numbers(_array_body(text, "glyph_bitmap")))

        self.glyph_dsc = []
        for block in _blocks(text, "glyph_dsc"):
            entry = {}
            for field in DSC_FIELDS:
                match = re.search(r"\.%s\s*=\s*(-?\d+)" % field, block)
                if match is None:
                    raise SystemExit("font: glyph_dsc entry without .%s: %r"
                                     % (field, block))
                entry[field] = int(match.group(1))
            self.glyph_dsc.append(entry)
        if not self.glyph_dsc:
            raise SystemExit("font: glyph_dsc[] is empty")

        # Arrays referenced by the cmaps, by symbol name.
        self.arrays = {}
        for name in re.findall(r"static const uint(?:8|16)_t (\w+)\s*\[\s*\]\s*=", text):
            self.arrays[name] = _numbers(_array_body(text, name))

        self.cmaps = []
        for block in _blocks(text, "cmaps"):
            kind = re.search(r"\.type\s*=\s*LV_FONT_FMT_TXT_CMAP_(\w+)", block)
            if kind is None or kind.group(1) not in CMAP_TYPES:
                raise SystemExit("font: unsupported cmap type in %r" % block[:80])
            symbols = {}
            for name in re.findall(r"\.\w+\s*=\s*(\w+)", block):
                if name in self.arrays:
                    symbols[name] = self.arrays[name]
            entry = {
                "type": kind.group(1),
                "range_start": _int_or_symbol(block, "range_start", {}),
                "range_length": _int_or_symbol(block, "range_length", {}),
                "glyph_id_start": _int_or_symbol(block, "glyph_id_start", {}),
                "list_length": _int_or_symbol(block, "list_length", {}),
                "unicode_list": None,
                "glyph_id_ofs_list": None,
            }
            unicode_name = re.search(r"\.unicode_list\s*=\s*(\w+)", block)
            if unicode_name and unicode_name.group(1) in self.arrays:
                entry["unicode_list"] = self.arrays[unicode_name.group(1)]
            ofs_name = re.search(r"\.glyph_id_ofs_list\s*=\s*(\w+)", block)
            if ofs_name and ofs_name.group(1) in self.arrays:
                entry["glyph_id_ofs_list"] = self.arrays[ofs_name.group(1)]
            self.cmaps.append(entry)
        if not self.cmaps:
            raise SystemExit("font: cmaps[] is empty")

        self.line_height = _int_or_symbol(text, "line_height", {})
        self.base_line = _int_or_symbol(text, "base_line", {})
        self.underline_position = self._public_field("underline_position")
        self.underline_thickness = self._public_field("underline_thickness")
        fallback = re.search(r"\.fallback\s*=\s*&(\w+)", text)
        self.fallback = fallback.group(1) if fallback else None

        self.index = self._build_index()

    def _public_field(self, field):
        match = re.search(r"\.%s\s*=\s*(-?\d+)" % field, self.text)
        return int(match.group(1)) if match else 0

    def _build_index(self):
        """codepoint -> glyph id, exactly the rule get_glyph_dsc_id() applies."""
        index = {}
        for cmap in self.cmaps:
            start = cmap["range_start"]
            length = cmap["range_length"]
            base = cmap["glyph_id_start"]
            if cmap["type"].startswith("FORMAT0"):
                for offset in range(0, length + 1):
                    index[start + offset] = base + offset
            else:
                table = cmap["unicode_list"] or []
                for slot, relative in enumerate(table):
                    extra = 0
                    if cmap["type"] == "SPARSE_FULL":
                        extra = (cmap["glyph_id_ofs_list"] or [])[slot]
                    index[start + relative] = base + extra
        return index

    def glyph_id(self, cp):
        return self.index.get(cp)

    def advance_width_limit(self):
        """Largest adv_w, used to sanity check the emitted font."""
        return max(entry["adv_w"] for entry in self.glyph_dsc)


class Subset(object):
    """A font built from a Font, holding only the requested codepoints."""

    def __init__(self, font, codepoints):
        self.font = font
        self.codepoints = sorted(set(codepoints))
        self.missing = [cp for cp in self.codepoints if font.glyph_id(cp) is None]
        if self.missing:
            raise SystemExit("missing glyphs in %s: %s" % (
                os.path.basename(font.path),
                " ".join("U+%04X (%s)" % (cp, chr(cp)) for cp in self.missing)))

        glyphs = [font.glyph_id(cp) for cp in self.codepoints]
        bitmap = bytearray()
        self.glyph_dsc = [None]  # glyph 0 is the reserved missing glyph
        for glyph in glyphs:
            entry = dict(font.glyph_dsc[glyph])
            start = font.glyph_dsc[glyph]["bitmap_index"]
            end = font.glyph_dsc[glyph + 1]["bitmap_index"] \
                if glyph + 1 < len(font.glyph_dsc) else len(font.bitmap)
            bitmap += font.bitmap[start:end]
            entry["bitmap_index"] = len(bitmap) - (end - start)
            entry["_length"] = end - start
            self.glyph_dsc.append(entry)
        self.bitmap = bytes(bitmap)
        # The reserved glyph keeps its descriptor from the source font.
        reserved = dict(font.glyph_dsc[0])
        reserved["bitmap_index"] = 0
        reserved["_length"] = 0
        self.glyph_dsc[0] = reserved

        # One contiguous cmap per run of consecutive codepoints: glyph ids were
        # assigned in codepoint order, so a run maps one to one.
        self.cmaps = []
        run_start = 0
        for slot in range(1, len(self.codepoints) + 1):
            if (slot == len(self.codepoints)
                    or self.codepoints[slot] != self.codepoints[slot - 1] + 1):
                first = self.codepoints[run_start]
                count = slot - run_start
                self.cmaps.append({
                    "range_start": first,
                    "range_length": count - 1,  # inclusive, see the docstring
                    "glyph_id_start": run_start + 1,
                })
                run_start = slot

    def report(self):
        return {
            "glyphs": len(self.codepoints),
            "cmaps": len(self.cmaps),
            "bitmap_bytes": len(self.bitmap),
            "source_bitmap_bytes": len(self.font.bitmap),
        }


def repo_relative(path):
    """A path as the repository sees it.

    The header of a generated file is documentation, and a machine-specific
    absolute path in it is both noise and a leak: the same font generated on two
    machines would differ for no reason. Anything outside the repository is
    reduced to its basename for the same reason.
    """
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "..", "..", ".."))
    full = os.path.abspath(path)
    try:
        relative = os.path.relpath(full, root)
    except ValueError:
        return os.path.basename(path)
    if relative.startswith(".."):
        return os.path.basename(path)
    return relative.replace("\\", "/")


def _emit_c(subset, args):
    font = subset.font
    out = []
    add = out.append

    source_sha = hashlib.sha256(
        io.open(font.path, "rb").read()).hexdigest()[:16]
    add("/*")
    add(" * Size: %d px" % (font.source_size or 0))
    add(" * Bpp: %d" % (font.source_bpp or 0))
    add(" * Generated by .agents/tools/fonts/gen_font_subset.py -- do not edit by hand.")
    add(" *")
    add(" * Source: %s" % repo_relative(font.path))
    add(" * Source sha256: %s..." % source_sha)
    add(" * Characters: %d, codepoints: %s" % (
        len(subset.codepoints),
        " ".join("U+%04X" % cp for cp in subset.codepoints)))
    add(" * Bitmaps: %d B (source font: %d B), %d cmap(s)" % (
        len(subset.bitmap), len(font.bitmap), len(subset.cmaps)))
    add(" *")
    add(" * Regenerate with the command in the header of that script; the subset is")
    add(" * byte-identical for the same character list, so a diff here means the")
    add(" * list or the source font changed.")
    add(" */")
    add("")
    add("#ifdef LV_LVGL_H_INCLUDE_SIMPLE")
    add("    #include \"lvgl.h\"")
    add("#else")
    add("    #include \"lvgl.h\"")
    add("#endif")
    add("")
    add("#ifndef %s" % args.guard)
    add("#define %s 1" % args.guard)
    add("#endif")
    add("")
    add("#if %s" % args.guard)
    add("")
    add("/*-----------------")
    add(" *    BITMAPS")
    add(" *----------------*/")
    add("")
    add("static LV_ATTRIBUTE_LARGE_CONST const uint8_t glyph_bitmap[] = {")
    for index, cp in enumerate(subset.codepoints):
        entry = subset.glyph_dsc[index + 1]
        start = entry["bitmap_index"]
        chunk = subset.bitmap[start : start + entry["_length"]]
        label = chr(cp) if 32 <= cp else ""
        add("    /* U+%04X \"%s\" */" % (cp, label))
        if chunk:
            for offset in range(0, len(chunk), 12):
                add("    " + ", ".join("0x%x" % byte for byte in chunk[offset:offset + 12]) + ",")
        else:
            add("    0x0,")
    add("};")
    add("")
    add("/*---------------------")
    add(" *  GLYPH DESCRIPTION")
    add(" *--------------------*/")
    add("")
    add("static const lv_font_fmt_txt_glyph_dsc_t glyph_dsc[] = {")
    add("    {.bitmap_index = 0, .adv_w = 0, .box_w = 0, .box_h = 0, .ofs_x = 0, .ofs_y = 0} /* id = 0 reserved */,")
    for entry in subset.glyph_dsc[1:]:
        add("    {.bitmap_index = %d, .adv_w = %d, .box_w = %d, .box_h = %d, .ofs_x = %d, .ofs_y = %d},"
            % (entry["bitmap_index"], entry["adv_w"], entry["box_w"],
               entry["box_h"], entry["ofs_x"], entry["ofs_y"]))
    add("};")
    add("")
    add("/*---------------------")
    add(" *  CHARACTER MAPPING")
    add(" *--------------------*/")
    add("")
    add("/* Contiguous runs only: FORMAT0_TINY needs no unicode_list, so there is")
    add(" * nothing here that can silently disagree with the glyph table. */")
    add("static const lv_font_fmt_txt_cmap_t cmaps[] = {")
    for cmap in subset.cmaps:
        add("    {.range_start = %d, .range_length = %d, .glyph_id_start = %d,"
            % (cmap["range_start"], cmap["range_length"], cmap["glyph_id_start"]))
        add("     .unicode_list = NULL, .glyph_id_ofs_list = NULL, .list_length = 0,")
        add("     .type = LV_FONT_FMT_TXT_CMAP_FORMAT0_TINY},")
    add("};")
    add("")
    # The cache is a LVGL 8 field of lv_font_fmt_txt_dsc_t, not a compression
    # option: guard the declaration exactly like the .cache initialiser below,
    # or the two disagree the moment LV_USE_FONT_COMPRESSED is 0 (which it is in
    # this SDK's lv_conf) and the file stops compiling.
    add("#if LVGL_VERSION_MAJOR == 8")
    add("static lv_font_fmt_txt_glyph_cache_t cache;")
    add("#endif")
    add("")
    add("#if LVGL_VERSION_MAJOR >= 8")
    add("static const lv_font_fmt_txt_dsc_t font_dsc = {")
    add("#else")
    add("static lv_font_fmt_txt_dsc_t font_dsc = {")
    add("#endif")
    add("    .glyph_bitmap = glyph_bitmap,")
    add("    .glyph_dsc = glyph_dsc,")
    add("    .cmaps = cmaps,")
    add("    .kern_dsc = NULL,")
    add("    .kern_scale = 0,")
    add("    .cmap_num = %d," % len(subset.cmaps))
    add("    .bpp = %d," % (font.source_bpp or 1))
    add("    .kern_classes = 0,")
    add("    .bitmap_format = 0,")
    add("#if LVGL_VERSION_MAJOR == 8")
    add("    .cache = &cache")
    add("#endif")
    add("};")
    add("")
    add("extern const lv_font_t %s;" % args.fallback)
    add("")
    add("/*-----------------")
    add(" *  PUBLIC FONT")
    add(" *----------------*/")
    add("")
    add("#if LVGL_VERSION_MAJOR >= 8")
    add("const lv_font_t %s = {" % args.name)
    add("#else")
    add("lv_font_t %s = {" % args.name)
    add("#endif")
    add("    .get_glyph_dsc = lv_font_get_glyph_dsc_fmt_txt,")
    add("    .get_glyph_bitmap = lv_font_get_bitmap_fmt_txt,")
    add("    .line_height = %d," % font.line_height)
    add("    .base_line = %d," % font.base_line)
    add("    .subpx = LV_FONT_SUBPX_NONE,")
    add("    .underline_position = %d," % font.underline_position)
    add("    .underline_thickness = %d," % font.underline_thickness)
    add("    .dsc = &font_dsc,")
    add("    .fallback = &%s," % args.fallback)
    add("    .user_data = NULL,")
    add("};")
    add("")
    add("#endif /*#if %s*/" % args.guard)
    return "\n".join(out) + "\n"


def _emit_h(subset, args):
    text = [
        "/*",
        " * Subset of %s (%d glyphs), generated by" % (
            os.path.basename(subset.font.path), len(subset.codepoints)),
        " * .agents/tools/fonts/gen_font_subset.py -- do not edit by hand.",
        " *",
        " * Covers: %s" % " ".join(chr(cp) for cp in subset.codepoints),
        " */",
        "#ifndef %s_H" % args.guard,
        "#define %s_H" % args.guard,
        "",
        "#include \"lvgl.h\"",
        "",
        "/* %d glyphs, %d B of bitmaps. Falls back to %s for everything else" % (
            len(subset.codepoints), len(subset.bitmap), args.fallback),
        " * (digits, Latin), so a label can mix Chinese labels and numbers. */",
        "extern const lv_font_t %s;" % args.name,
        "",
        "#endif /* %s_H */" % args.guard,
    ]
    return "\n".join(text) + "\n"


def read_chars(path):
    """Characters from a UTF-8 text file: whitespace is layout, and # is a comment.

    One line per group keeps the file readable as a list of what the page shows;
    the generator only cares about the characters, so the grouping is free.
    """
    with io.open(path, encoding="utf-8-sig") as handle:
        lines = [line for line in handle.read().splitlines()
                 if not line.lstrip().startswith("#")]
    return [ch for ch in "".join(lines) if not ch.isspace()]


def _decode_c_escapes(literal):
    """The bytes a C string literal really produces, as a string.

    Pages written for a GBK-or-UTF-8 toolchain tend to spell Chinese as escaped
    bytes (`"\\xe5\\x86\\xb0"`), so a check that only looks at literal characters
    would silently pass while the panel shows blank boxes. Both spellings are
    decoded here before the CJK test.
    """
    out = bytearray()
    index = 0
    while index < len(literal):
        ch = literal[index]
        if ch != "\\":
            out += ch.encode("utf-8")
            index += 1
            continue
        nxt = literal[index + 1] if index + 1 < len(literal) else ""
        if nxt == "x":
            match = re.match(r"[0-9a-fA-F]{1,2}", literal[index + 2:])
            if match:
                out.append(int(match.group(0), 16))
                index += 2 + len(match.group(0))
                continue
        if nxt.isdigit():
            match = re.match(r"[0-7]{1,3}", literal[index + 1:])
            out.append(int(match.group(0), 8) & 0xFF)
            index += 1 + len(match.group(0))
            continue
        escapes = {"n": b"\n", "t": b"\t", "r": b"\r", "0": b"\0",
                   "\\": b"\\", '"': b'"', "'": b"'"}
        out += escapes.get(nxt, nxt.encode("latin-1", "replace")[:1] or b"?")
        index += 2
    return out.decode("utf-8", "replace")


def scan_sources(paths):
    """Every CJK character that a string literal in these files can show."""
    found = {}
    for path in paths:
        with io.open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        text = _strip_comments(text)
        for literal in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
            for ch in _decode_c_escapes(literal):
                if is_cjk(ch):
                    found.setdefault(ch, path)
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--font", required=True, help="source LVGL 8 font .c")
    parser.add_argument("--chars", help="UTF-8 file listing the characters to keep")
    parser.add_argument("--text", action="append", default=[],
                        help="characters to keep, given on the command line (repeatable)")
    parser.add_argument("--out", help="output .c (a matching .h is written next to it)")
    parser.add_argument("--name", default="lv_font_subset",
                        help="lv_font_t symbol to define")
    parser.add_argument("--fallback", default="lv_font_montserrat_14",
                        help="symbol used for characters outside the subset")
    parser.add_argument("--check-sources", nargs="*", default=None,
                        help="fail if a CJK character in these C files is missing")
    parser.add_argument("--report", help="write a small JSON report here")
    args = parser.parse_args(argv)

    if not args.chars and not args.text:
        parser.error("give --chars or --text")

    requested = []
    if args.chars:
        requested.extend(read_chars(args.chars))
    for chunk in args.text:
        requested.extend(chunk)
    requested = [ch for ch in requested if ch.strip()]

    font = Font(args.font)
    subset = Subset(font, [ord(ch) for ch in requested])

    # The half of the job the generator usually forgets: a character that the
    # page prints but the font does not have renders as a blank box, and nobody
    # notices until it is on a customer's desk.
    problems = []
    if args.check_sources is not None:
        for ch, path in sorted(scan_sources(args.check_sources).items()):
            if font.glyph_id(ord(ch)) is None:
                problems.append("%s: U+%04X not in the source font" % (path, ord(ch)))
            elif ord(ch) not in set(subset.codepoints):
                problems.append("%s: %r is drawn but not in the subset" % (path, ch))
    if problems:
        for line in problems:
            print("MISSING " + line)
        return 1

    stats = subset.report()
    print("glyphs=%d cmaps=%d bitmap=%dB (source %dB)" % (
        stats["glyphs"], stats["cmaps"], stats["bitmap_bytes"],
        stats["source_bitmap_bytes"]))

    if args.out:
        guard = re.sub(r"\W", "_", args.name).upper()
        args.guard = guard
        c_text = _emit_c(subset, args)
        with io.open(args.out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(c_text)
        h_path = os.path.splitext(args.out)[0] + ".h"
        with io.open(h_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_emit_h(subset, args))
        print("wrote %s (%d B) and %s" % (args.out, len(c_text), h_path))

    if args.report:
        import json
        stats["file_bytes"] = len(c_text) if args.out else 0
        stats["source"] = args.font
        stats["codepoints"] = ["U+%04X" % cp for cp in subset.codepoints]
        with io.open(args.report, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(stats, indent=2, sort_keys=True) + "\n")
        print("wrote %s" % args.report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
