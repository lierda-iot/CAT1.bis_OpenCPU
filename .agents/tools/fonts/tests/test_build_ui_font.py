"""Tests for .agents/tools/fonts/build_ui_font.py - the shared Chinese font.

Three things can silently go wrong with a shared font, and none of them shows
up as a build error:

  * the character list stops tracking the sources (a page writes a new hanzi
    and the label draws as a blank box),
  * the tier arithmetic is wrong (a "common" set that does not fit the
    partition, discovered only after the image is flashed),
  * the collector silently returns nothing (an empty font still compiles).

So: the enumeration is pinned, the out-of-range report is pinned, and the
committed font is re-derived from the sources as a test case.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
TOOL = os.path.join(REPO, ".agents", "tools", "fonts", "build_ui_font.py")
APP_DIR = os.path.join(
    REPO, "examples", "L_CT4IT02_1698W", "app", "src", "app_quiz")
SOURCE_FONT = os.path.join(
    REPO, "examples", "L_CT4IT02_1698W", "ui", "fonts",
    "lv_font_cjk16_simhei.c")

sys.path.insert(0, os.path.join(REPO, ".agents", "tools", "fonts"))
import build_ui_font  # noqa: E402  (path set above on purpose)


def run_tool(*args):
    completed = subprocess.run(
        [sys.executable, TOOL] + list(args),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", timeout=300)
    return completed.returncode, completed.stdout


class Gb2312Test(unittest.TestCase):
    """The common tier is a whole GB2312 level, so the table itself is the fact."""

    def test_enumerates_the_whole_gb2312_ideograph_set(self):
        ideographs = build_ui_font.gb2312_ideographs()
        self.assertEqual(6763, len(ideographs))
        self.assertEqual(len(ideographs), len(set(ideographs)),
                         "the table must not repeat a character")

    def test_level_one_is_the_everyday_half(self):
        level1 = build_ui_font.gb2312_ideographs(level=1)
        self.assertEqual(3755, len(level1))
        self.assertEqual(len(level1), len(set(level1)))

    def test_every_entry_is_a_cjk_ideograph(self):
        for ch in build_ui_font.gb2312_ideographs():
            self.assertTrue(0x4E00 <= ord(ch) <= 0x9FFF, "not an ideograph: %r" % ch)

    def test_level_one_is_ordered_by_pinyin_not_frequency(self):
        # This is the trap that shaped the tiers: GB2312 level-1 walks pinyin
        # (a, ai, an, ...), so a prefix of it is "characters whose pinyin starts
        # with a", not "the most common characters". Frequency only splits
        # level-1 from level-2. Pinned here so nobody re-introduces --limit.
        head = "".join(build_ui_font.gb2312_ideographs(level=1)[:10])
        self.assertEqual("啊阿埃挨哎唉哀皑癌蔼", head)
        self.assertNotIn("的", head)


class UncoveredTest(unittest.TestCase):
    """Characters the source font cannot draw must be reported, not skipped."""

    def test_ideographs_are_covered(self):
        self.assertEqual([], build_ui_font.uncovered("题答分对"))

    def test_fullwidth_punctuation_is_reported(self):
        # The source font is U+3000-303F + U+4E00-9FFF: it has 、。 but not the
        # fullwidth forms, which are what a Chinese keyboard produces.
        self.assertEqual(["，"], build_ui_font.uncovered("题，答"))
        self.assertEqual([], build_ui_font.uncovered("题、答。"))

    def test_ascii_is_not_this_fonts_job(self):
        self.assertEqual([], build_ui_font.uncovered("Quiz 001"))


class CollectTest(unittest.TestCase):
    def test_ui_tier_finds_what_the_page_prints(self):
        chars, origin = build_ui_font.collect("ui")
        for ch in "题答分对":
            self.assertIn(ch, chars, "collector missed %s (%s)" % (ch, origin))
        self.assertGreaterEqual(len(chars), 198, "collector regressed to %d" % len(chars))

    def test_the_scope_is_the_page_and_the_kit_only(self):
        # 元 is drawn by demo_salary_calculator's host test, not by this page.
        # If it ever comes back, the scan has widened to other apps again.
        chars, _ = build_ui_font.collect("ui", "app_quiz")
        self.assertNotIn("元", chars)
        scope = build_ui_font.scope_dirs("app_quiz")
        self.assertEqual(("app_quiz", "ui"), scope)

    def test_common_tier_is_all_of_level_one(self):
        chars, _ = build_ui_font.collect("common")
        self.assertEqual("".join(build_ui_font.gb2312_ideographs(level=1)), chars)

    def test_gb2312_tier_is_the_whole_table(self):
        chars, _ = build_ui_font.collect("gb2312")
        self.assertEqual(6763, len(chars))


class CommittedFontTest(unittest.TestCase):
    """The gate itself: the committed font still matches the sources."""

    def test_check_passes_on_the_committed_font(self):
        code, output = run_tool("--check")
        self.assertEqual(0, code, output)
        self.assertIn("OK:", output)

    def test_the_font_lives_inside_the_page_that_draws_it(self):
        self.assertTrue(os.path.isfile(os.path.join(APP_DIR, "ui_font_zh16.c")))
        self.assertTrue(os.path.isfile(os.path.join(APP_DIR, "ui_font_zh16.h")))
        self.assertTrue(
            os.path.isfile(os.path.join(APP_DIR, "ui_font_zh16_chars.txt")))
        self.assertTrue(os.path.isfile(os.path.join(APP_DIR, "quiz_font.c")))
        self.assertTrue(os.path.isfile(os.path.join(APP_DIR, "quiz_font.h")))

    def test_the_page_font_is_not_shared_with_the_kit(self):
        # A kit-owned copy would mean two apps fighting over one glyph set.
        for name in ("ui_font.c", "ui_font.h", "ui_font_zh16.c"):
            self.assertFalse(
                os.path.isfile(os.path.join(
                    REPO, "examples", "L_CT4IT02_1698W", "ui", name)),
                "%s must live in the app directory" % name)

    def test_the_source_font_is_named_after_the_font_itself(self):
        self.assertTrue(os.path.isfile(SOURCE_FONT))
        self.assertEqual("lv_font_cjk16_simhei.c",
                         os.path.basename(SOURCE_FONT))


if __name__ == "__main__":
    unittest.main(verbosity=2)
