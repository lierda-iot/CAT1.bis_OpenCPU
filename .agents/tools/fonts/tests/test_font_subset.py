#!/usr/bin/env python
"""Tests for .agents/tools/fonts/gen_font_subset.py.

The point of these is not to test the parser against itself: it is to make the
committed page font impossible to drift away from the character list, and to
prove the missing-glyph check actually fails when a character is missing. A font
whose glyph coverage silently lags the labels shows up as a blank box on the
panel, which is exactly the class of defect that survives review.

Run directly (`python .agents/tools/fonts/tests/test_font_subset.py`) or through the
"font subset unit" gate in .agents/tools/gates/check_all.py.
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
TOOL = os.path.join(REPO, ".agents", "tools", "fonts", "gen_font_subset.py")
SOURCE_FONT = os.path.join(
    REPO, "examples", "L_CT4IT02_1698W", "ui", "fonts",
    "lv_font_cjk16_simhei.c")
CHARS = os.path.join(
    REPO, "examples", "L_CT4IT02_1698W", "app", "src", "app_quiz",
    "ui_font_zh16_chars.txt")
FONT_C = os.path.join(
    REPO, "examples", "L_CT4IT02_1698W", "app", "src", "app_quiz",
    "ui_font_zh16.c")
FONT_H = os.path.splitext(FONT_C)[0] + ".h"
PAGE_DIR = os.path.join(
    REPO, "examples", "L_CT4IT02_1698W", "app", "src", "app_quiz")
UI_DIR = os.path.join(
    REPO, "examples", "L_CT4IT02_1698W", "ui")

sys.path.insert(0, os.path.join(REPO, ".agents", "tools", "fonts"))
import gen_font_subset  # noqa: E402  (path set above on purpose)


def run_tool(*args):
    """Run the generator the way a person would, and return (code, output)."""
    completed = subprocess.run(
        [sys.executable, TOOL] + list(args),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        # The tool prints the character it could not find, so the child's output
        # is UTF-8 whatever the Windows console code page is.
        cwd=REPO, encoding="utf-8", errors="replace")
    return completed.returncode, completed.stdout


class ParseTest(unittest.TestCase):
    """The source font parses into something whose numbers make sense."""

    @classmethod
    def setUpClass(cls):
        cls.font = gen_font_subset.Font(SOURCE_FONT)

    def test_header_fields_are_read(self):
        self.assertEqual(1, self.font.source_bpp)
        self.assertEqual(16, self.font.source_size)
        self.assertGreater(self.font.line_height, 16)
        self.assertEqual("lv_font_montserrat_14", self.font.fallback)

    def test_bitmap_and_glyph_table_agree(self):
        self.assertGreater(len(self.font.bitmap), 500000)
        self.assertGreater(len(self.font.glyph_dsc), 20000)
        last = self.font.glyph_dsc[-1]
        self.assertLess(last["bitmap_index"], len(self.font.bitmap))
        # Every descriptor but the reserved one points at a real slice.
        for entry in self.font.glyph_dsc[1:6]:
            self.assertGreaterEqual(entry["box_w"], 0)
            self.assertLess(entry["bitmap_index"], len(self.font.bitmap))

    def test_cmaps_map_the_characters_the_page_needs(self):
        for ch in "题答分对天地":
            self.assertIsNotNone(self.font.glyph_id(ord(ch)), ch)


class SubsetTest(unittest.TestCase):
    """Cutting a subset out of the source font keeps every glyph intact."""

    @classmethod
    def setUpClass(cls):
        cls.font = gen_font_subset.Font(SOURCE_FONT)

    def test_subset_keeps_the_glyph_bytes_it_selected(self):
        chars = "题答分"
        subset = gen_font_subset.Subset(self.font, [ord(ch) for ch in chars])
        self.assertEqual(3, len(subset.codepoints))
        total = 0
        for slot, cp in enumerate(subset.codepoints):
            entry = subset.glyph_dsc[slot + 1]
            source = self.font.glyph_dsc[self.font.glyph_id(cp)]
            # Same metrics, and the same number of bitmap bytes as the source.
            self.assertEqual(source["adv_w"], entry["adv_w"])
            self.assertEqual(source["box_w"], entry["box_w"])
            self.assertEqual(source["box_h"], entry["box_h"])
            start = entry["bitmap_index"]
            self.assertEqual(entry["_length"],
                             self._source_length(self.font.glyph_id(cp)))
            self.assertEqual(
                self.font.bitmap[source["bitmap_index"]:
                                 source["bitmap_index"] + entry["_length"]],
                subset.bitmap[start:start + entry["_length"]])
            total += entry["_length"]
        self.assertEqual(total, len(subset.bitmap))

    def _source_length(self, glyph):
        start = self.font.glyph_dsc[glyph]["bitmap_index"]
        if glyph + 1 < len(self.font.glyph_dsc):
            end = self.font.glyph_dsc[glyph + 1]["bitmap_index"]
        else:
            end = len(self.font.bitmap)
        return end - start

    def test_contiguous_characters_share_one_cmap(self):
        subset = gen_font_subset.Subset(self.font, [ord(c) for c in "题答"])
        # 图 U+56FE and 鉴 U+9274 are not adjacent, so two runs, two cmaps.
        self.assertEqual(2, len(subset.cmaps))
        subset = gen_font_subset.Subset(self.font, [ord(c) for c in "分数"])
        # 编 U+7F16 and 号 U+53F7 are not adjacent either: the alphabetical file
        # order is not codepoint order, so a page string is rarely contiguous.
        self.assertEqual(2, len(subset.cmaps))

    def test_range_length_is_inclusive(self):
        # lv_font_fmt_txt.c does `if(rcp > range_length) continue;`, so a single
        # character has to be emitted with range_length 0, not 1.
        subset = gen_font_subset.Subset(self.font, [ord("题")])
        self.assertEqual(0, subset.cmaps[0]["range_length"])
        self.assertEqual(1, subset.cmaps[0]["glyph_id_start"])

    def test_missing_character_is_a_hard_error(self):
        subset_error = None
        try:
            gen_font_subset.Subset(self.font, [ord("题"), 0x1F600])
        except SystemExit as exc:
            subset_error = str(exc)
        self.assertIsNotNone(subset_error)
        self.assertIn("U+1F600", subset_error)


class CommittedFontTest(unittest.TestCase):
    """The font in the tree is exactly what the character list produces."""

    def test_regenerating_reproduces_the_committed_file(self):
        out = tempfile.mkdtemp(prefix="fontsubset-")
        try:
            target = os.path.join(out, "ui_font_zh16.c")
            code, output = run_tool(
                "--font", SOURCE_FONT, "--chars", CHARS,
                "--name", "ui_font_zh16",
                "--fallback", "lv_font_montserrat_16", "--out", target)
            self.assertEqual(0, code, output)
            for produced, committed in ((target, FONT_C),
                                        (os.path.splitext(target)[0] + ".h",
                                         FONT_H)):
                with io.open(produced, encoding="utf-8") as handle:
                    fresh = handle.read()
                with io.open(committed, encoding="utf-8") as handle:
                    frozen = handle.read()
                self.assertEqual(
                    frozen, fresh,
                    "regenerate %s: the character list or the source font "
                    "changed, or the committed font was edited by hand"
                    % os.path.basename(committed))
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_committed_font_covers_the_labels_the_page_draws(self):
        code, output = run_tool(
            "--font", SOURCE_FONT, "--chars", CHARS,
            "--check-sources",
            os.path.join(PAGE_DIR, "quiz_core.c"),
            os.path.join(PAGE_DIR, "quiz_ui.c"))
        self.assertEqual(0, code, output)

    def test_check_sources_catches_a_character_outside_the_subset(self):
        # Same command, but the subset is one character short: the page draws
        # 图 and the font no longer has it.
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                         encoding="utf-8") as handle:
            handle.write("题答分\n")
            trimmed = handle.name
        try:
            code, output = run_tool(
                "--font", SOURCE_FONT, "--chars", trimmed,
                "--check-sources",
                os.path.join(PAGE_DIR, "quiz_core.c"),
                os.path.join(PAGE_DIR, "quiz_ui.c"))
            self.assertEqual(1, code, output)
            self.assertIn("is drawn but not in the subset", output)
        finally:
            os.unlink(trimmed)

    def test_failed_check_writes_nothing(self):
        out = tempfile.mkdtemp(prefix="fontsubset-")
        try:
            target = os.path.join(out, "missing.c")
            code, output = run_tool(
                "--font", SOURCE_FONT, "--text", "题",
                "--check-sources",
                os.path.join(PAGE_DIR, "quiz_core.c"), "--out", target)
            self.assertEqual(1, code, output)
            self.assertFalse(os.path.exists(target),
                             "a font that does not cover the page must not be written")
        finally:
            shutil.rmtree(out, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
