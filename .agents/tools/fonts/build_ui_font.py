#!/usr/bin/env python3
"""build_ui_font.py - cut a page's Chinese font out of the one full CJK font.

Why this exists
---------------
The full CJK font is 566,612 B of bitmaps and the application partition has
146,008 B free, so a page cannot carry "all Chinese" and must not try. What a
page actually needs is: every character that appears in *its own* strings, plus
enough headroom that the next sentence types itself. That set is mechanical --
it comes from the sources -- so it should never be maintained by hand, and it
belongs to the page that draws it, not to a shared grab bag: the file lives in
demo/src/<app>/ and its characters come from that app (plus ui_core, which the
page draws with). Another app's text never ends up here, so the file name stays
true and a page only pays for the glyphs it shows.

Three tiers, one generator:

  ui        (default) every CJK character in that app's sources. Regenerating is
            a no-op until somebody writes new Chinese, so the cost tracks the
            product instead of a guess. Measured 2026-11-26: the original example used 39
            characters, 988 B.
  common    the 3,755 GB2312 level-1 ideographs. Level-1 is the everyday half
            of the table (level-2 is the rare half), so this is the tier that
            lets a page print its own wording without touching fonts at all.
            Note it is ordered by *pinyin*, not frequency, so no prefix of it
            is a smaller everyday set - there is no --limit for that reason.
  gb2312    all 6,763 GB2312 ideographs. Fits nothing on this board today; it
            exists so the size question can be answered with a number.

The scan reads both spellings of Chinese in C: literal UTF-8 and the escaped
form (`"\\xe5\\xb7\\xb2"`) that this repo uses so a GBK toolchain still compiles.

Usage
-----
    # regenerate the quiz page's font from the text it draws
    python .agents/tools/fonts/build_ui_font.py

    # a wider tier, e.g. for a page that prints user-chosen words
    python .agents/tools/fonts/build_ui_font.py --tier common

    # gate: does the committed font still match the sources?
    python .agents/tools/fonts/build_ui_font.py --check

Exit codes: 0 ok, 1 drift/failure, 2 environment problem (missing font).
"""
from __future__ import annotations

import argparse
import glob
import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
PROJECT = "examples/L_CT4IT02_1698W"
SOURCE_FONT = PROJECT + "/ui/fonts/lv_font_cjk16_simhei.c"
SRC_ROOT = PROJECT + "/app/src"
# The font belongs to the page that draws it, so it is generated into that page's
# directory from that page's own text. The scope is the page plus the shared UI
# kit the page draws with: characters another app prints must never end up in
# here, or the file name would be a lie and every page would pay for every other
# page's glyphs. --app is how a second page gets its own font without editing
# this tool.
#
# A scope is still a NAME, but names no longer share one root: the page sits
# under app/src and the shared kit moved to ui/ at the project root when it
# stopped being a demo (2026-12-04). scope_root() is the only place that knows
# the difference, so the join shape - and therefore the scanned file list - is
# what it always was.
APP = "app_quiz"
SRC_ROOT = PROJECT + "/app/src"
PROJECT_ROOT = PROJECT
SHARED_SCOPE = ("ui",)
FONT_NAME = "ui_font_zh16"
FALLBACK = "lv_font_montserrat_16"


def font_dir(app):
    """Where a page's generated font lives: inside the page."""
    return SRC_ROOT + "/" + app


def scope_root(name):
    """The root a scope name lives under (project-relative)."""
    return PROJECT_ROOT if name in SHARED_SCOPE else SRC_ROOT


def scope_dirs(app):
    """The directories a page's font is collected from, as scope names."""
    return (app,) + SHARED_SCOPE


def _tool():
    """gen_font_subset as a module: the emitter and the scanner live there."""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import gen_font_subset

    return gen_font_subset


def source_files(app=APP):
    """The sources the font has to serve: the page plus the modules it draws with.

    Tests are excluded on purpose - a host test may print characters the page
    never shows, and a font that carries them would be lying about its cost.
    """
    paths = []
    for name in scope_dirs(app):
        for pattern in ("**/*.c", "**/*.h"):
            paths.extend(glob.glob(os.path.join(REPO, scope_root(name), name, pattern),
                                   recursive=True))
    return sorted(p for p in paths
                  if "lv_font_cjk16_simhei" not in p
                  and "ui_font_zh16" not in p
                  and "ui_font." not in os.path.basename(p)
                  and os.sep + "thirdparty" + os.sep not in p
                  and os.sep + "test" + os.sep not in p
                  and os.sep + "fonts" + os.sep not in p)


def gb2312_ideographs(level=None):
    """GB2312 ideographs in table order.

    level=1 keeps the 3,755 level-1 characters (0xB0-0xD7 lead bytes), which is
    the "everyday Chinese" half of the table; level=None keeps all 6,763.

    Order inside level-1 is *pinyin*, not frequency - the frequency split is
    between level-1 and level-2. So a prefix of this list is "characters whose
    pinyin starts with a...", never "the most common characters": no tier here
    is a prefix, and --limit does not exist for that reason.
    """
    out = []
    leads = range(0xB0, 0xD8) if level == 1 else range(0xB0, 0xF8)
    for lead in leads:
        for trail in range(0xA1, 0xFF):
            try:
                ch = bytes((lead, trail)).decode("gb2312")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1 and 0x4E00 <= ord(ch) <= 0x9FFF:
                out.append(ch)
    return out


def collect(tier, app=APP):
    """(characters, where they came from) for a tier."""
    gfs = _tool()
    if tier == "ui":
        files = source_files(app)
        found = gfs.scan_sources(files)
        return "".join(sorted(found)), "%d source file(s) of %s" % (len(files), app)
    if tier == "common":
        ideographs = gb2312_ideographs(level=1)
        return ("".join(ideographs),
                "GB2312 level-1 ideographs %d" % len(ideographs))
    ideographs = gb2312_ideographs()
    return "".join(ideographs), "GB2312 ideographs %d" % len(ideographs)


def uncovered(chars):
    """Chinese characters the source font cannot provide - punctuation beyond its range.

    ASCII is deliberately not reported: it is drawn by the fallback
    (lv_font_montserrat_16), not by this font, so it is never a gap here.
    """
    gfs = _tool()
    font = gfs.Font(os.path.join(REPO, SOURCE_FONT))
    return sorted(ch for ch in chars
                  if gfs.is_cjk(ch) and font.glyph_id(ord(ch)) is None)


def emit(chars, out_dir, report=None):
    """Write <FONT_NAME>.c/.h and the readable character list into out_dir."""
    gfs = _tool()
    os.makedirs(out_dir, exist_ok=True)
    chars_path = os.path.join(out_dir, FONT_NAME + "_chars.txt")
    lines = ["# %s characters, collected by .agents/tools/fonts/build_ui_font.py" %
             len(chars),
             "# One block per line so the list stays readable; # starts a comment."]
    block = []
    for ch in chars:
        block.append(ch)
        if len(block) == 40:
            lines.append("".join(block))
            block = []
    if block:
        lines.append("".join(block))
    with io.open(chars_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")

    argv = ["--font", os.path.join(REPO, SOURCE_FONT),
            "--chars", chars_path,
            "--name", FONT_NAME,
            "--fallback", FALLBACK,
            "--out", os.path.join(out_dir, FONT_NAME + ".c")]
    if report:
        argv += ["--report", report]
    if gfs.main(argv) not in (None, 0):
        raise SystemExit("gen_font_subset failed")
    return os.path.join(out_dir, FONT_NAME + ".c")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Cut the page's Chinese font out of the full CJK font.")
    parser.add_argument("--tier", default="ui", choices=("ui", "common", "gb2312"),
                        help="ui = characters found in the sources (default), "
                             "common = GB2312 level-1 (3,755), gb2312 = all 6,763")
    parser.add_argument("--app", default=APP,
                        help="the page that owns the font; its directory receives "
                             "the files and its sources are scanned "
                             "(default: %s)" % APP)
    parser.add_argument("--out-dir", default=None,
                        help="where to write (default: the app directory)")
    parser.add_argument("--check", action="store_true",
                        help="verify the committed font matches the sources")
    args = parser.parse_args(argv)

    out_dir = os.path.join(REPO, args.out_dir or font_dir(args.app))
    chars, origin = collect(args.tier, args.app)
    if not chars:
        print("ERROR: no CJK characters found - the scan is broken")
        return 2
    missing = uncovered(chars)
    if missing:
        print("ERROR: %d character(s) are outside the source font's ranges "
              "(U+3000-303F, U+4E00-9FFF): %s" % (len(missing), "".join(missing)))
        print("  rewrite them with ASCII punctuation, or pick another source font")
        return 2

    print("tier %s: %d characters from %s" % (args.tier, len(chars), origin))

    if args.check:
        temp = tempfile.mkdtemp(prefix="uifont")
        try:
            emit(chars, temp)
            expected = os.path.join(out_dir, FONT_NAME + ".c")
            if not os.path.isfile(expected):
                print("FAIL: %s is missing - run this script without --check"
                      % expected)
                return 1
            with io.open(expected, "rb") as handle:
                committed = handle.read()
            with io.open(os.path.join(temp, FONT_NAME + ".c"), "rb") as handle:
                fresh = handle.read()
            if committed != fresh:
                print("FAIL: %s no longer matches the sources" % expected)
                print("  run: python .agents/tools/fonts/build_ui_font.py"
                      " --tier %s" % args.tier)
                return 1
            print("OK: %s matches %d characters" % (os.path.basename(expected),
                                                    len(chars)))
            return 0
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    path = emit(chars, out_dir)
    size = os.path.getsize(path)
    print("wrote %s (%d B)" % (os.path.relpath(path, REPO), size))
    print("  %d glyphs; the page reports its own cost in the asset manifest"
          % len(chars))
    return 0


if __name__ == "__main__":
    sys.exit(main())
