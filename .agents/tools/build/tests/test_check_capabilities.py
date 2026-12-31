#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the capability table checker.

The table is the first thing a writer reads and the easiest thing in the repo to
let rot, so the checker's own failures are pinned here: a wrong default, a fake
case id, a demo the table forgot, and a link to nothing. Each one is a way the
page could be confidently wrong while a human proofread it.

Run with: python .agents/tools/build/tests/test_check_capabilities.py
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_capabilities as cap  # noqa: E402


class RealTreeTests(unittest.TestCase):
    def test_the_page_passes_against_this_tree(self):
        self.assertEqual(0, cap.main([]), "the capability page does not match the tree")

    def test_every_demo_directory_is_named(self):
        text = cap.read(cap.PAGE)
        for name in cap.demo_dirs():
            self.assertIn(name, text, "demo %s is missing from the capability page" % name)

    def test_switches_and_defaults_come_from_config(self):
        defaults = cap.config_defaults()
        self.assertIn("APP_BAJI_EN", defaults)
        self.assertEqual("y", defaults["HWDEMO_ATCMD_EN"],
                         "the AT command table ships on; if that changed, the page must change too")

    def test_app_mode_switches_are_read_too(self):
        # APP_*_EN switches live in the same config and were invisible to the
        # checker while its regex only knew about HWDEMO_*.
        self.assertEqual("y", cap.config_defaults().get("APP_BAJI_EN"))

    def test_rows_with_escaped_pipes_stay_one_row(self):
        # `HWDEMO_BOOT_SPLASH_MODE=gif\|static` used to split the row into eight
        # cells, so every column after it was read from the wrong place.
        rows = [r for r in cap.table_rows(cap.read(cap.PAGE)) if "APP_BOOT_SPLASH_EN" in r[1]]
        self.assertEqual(1, len(rows))
        self.assertEqual(7, len(rows[0]), rows[0])
        self.assertIn("gif\\|static", rows[0][1])

    def test_every_grade_is_one_of_three_words(self):
        for row in cap.table_rows(cap.read(cap.PAGE)):
            self.assertIn(row[6], cap.GRADES, row[0])


class LimitTests(unittest.TestCase):
    """The cannot-do table must be gated too: a limit without evidence is a rumour."""

    def _page(self, body):
        return (cap.LIMITS_BEGIN + "\n| 想要 | 现状 / 替代 | 依据 |\n"
                "| --- | --- | --- |\n" + body + "\n" + cap.LIMITS_END)

    def test_missing_markers_are_reported(self):
        issues, count = cap.check_limits("# no table here")
        self.assertEqual(count, 0)
        self.assertTrue(any("markers missing" in issue for issue in issues), issues)

    def test_a_good_row_passes(self):
        text = self._page("| 硬件计步 | 没有计步器 | [契约](../product/board-contract.md) |")
        issues, count = cap.check_limits(text)
        self.assertEqual(issues, [])
        self.assertEqual(count, 1)

    def test_a_row_without_link_fails(self):
        text = self._page("| 硬件计步 | 没有计步器 | 文档没写 |")
        issues, _count = cap.check_limits(text)
        self.assertTrue(any("no evidence link" in issue for issue in issues), issues)

    def test_a_row_with_broken_link_fails(self):
        text = self._page("| 硬件计步 | 没有计步器 | [契约](../product/nope.md) |")
        issues, _count = cap.check_limits(text)
        self.assertTrue(any("missing file" in issue for issue in issues), issues)

    def test_wrong_column_count_fails(self):
        text = self._page("| 硬件计步 | 没有计步器 |")
        issues, _count = cap.check_limits(text)
        self.assertTrue(any("expected 3 columns" in issue for issue in issues), issues)

    def test_real_page_has_gated_limits(self):
        issues, count = cap.check_limits(cap.read(cap.PAGE))
        self.assertEqual(issues, [])
        self.assertGreater(count, 0)


class CoverageTests(unittest.TestCase):
    def test_internal_link_is_reported(self):
        issues = cap.public_link_issues("[ref](../internal/reference/x.md)")
        self.assertTrue(any("internal path" in issue for issue in issues), issues)

    def test_public_links_are_calm(self):
        self.assertEqual(cap.public_link_issues("[board](board-contract.md)"), [])

    def test_every_card_is_linked_from_the_page(self):
        issues, count = cap.card_coverage_issues(cap.read(cap.PAGE))
        self.assertEqual(issues, [])
        self.assertGreater(count, 0)

    def test_an_orphan_card_is_reported(self):
        text = cap.read(cap.PAGE).replace(
            "capabilities/screenshot-protocol.md", "capabilities/other.md")
        issues, _count = cap.card_coverage_issues(text)
        self.assertTrue(any("screenshot-protocol.md" in issue for issue in issues), issues)


class ClaimTests(unittest.TestCase):
    """Feed the checker broken text and make sure it says so."""

    def setUp(self):
        self._orig = cap.read(cap.PAGE)
        self._page = cap.PAGE

    def tearDown(self):
        # cap.read() normalises newlines. Write the text back byte-for-byte as
        # LF so a fixture swap on Windows does not leave CRLF in the working
        # tree and look like an input change to the gate runner.
        self._page.write_bytes(self._orig.encode("utf-8"))

    def _run_with(self, broken):
        self._page.write_bytes(broken.encode("utf-8"))
        issues, _stats = cap.check()
        return issues

    def test_wrong_default_is_reported(self):
        broken = self._orig.replace("| `APP_QUIZ_EN` | n |", "| `APP_QUIZ_EN` | y |", 1)
        self.assertNotEqual(self._orig, broken)
        issues = self._run_with(broken)
        self.assertTrue(any("defaults to y" in issue for issue in issues), issues)

    def test_fake_case_id_is_reported(self):
        broken = self._orig.replace("`l0_quiz_switch_and_mount`", "`l0_quiz_switch_and_mount_v9`", 1)
        issues = self._run_with(broken)
        self.assertTrue(any("no L0 module registers" in issue for issue in issues), issues)

    def test_unknown_switch_is_reported(self):
        broken = self._orig.replace("`APP_QUIZ_EN`", "`APP_QUIZ_EN_V2`", 1)
        issues = self._run_with(broken)
        self.assertTrue(any("not in the project config" in issue for issue in issues), issues)

    def test_unknown_grade_is_reported(self):
        broken = self._orig.replace("| 单页 |", "| 差不多做完了 |", 1)
        self.assertNotEqual(self._orig, broken)
        issues = self._run_with(broken)
        self.assertTrue(any("is not one of" in issue for issue in issues), issues)

    def _regrade_archive_row(self, grade):
        """Swap the grade cell of the archived row without matching the whole row.

        The row's evidence cell changes every time the page is proven again (it now
        names a screenshot), so pinning the grade test to the full row text made the
        test fail on a documentation edit rather than on a checker regression.
        """
        pattern = re.compile(
            r"(\|[^\n]*apps/baji-photo/README\.md[^\n]*\| )(单页|积木|完整产品)( \|)")
        return pattern.sub(lambda m: m.group(1) + grade + m.group(3), self._orig, count=1)

    def test_complete_product_needs_a_screenshot(self):
        # baji-photo has an archive page but no shot: claiming 完整产品 must fail.
        pattern = re.compile(
            r"(\|[^\n]*apps/baji-photo/README\.md[^\n]*\| )(单页|积木|完整产品)( \|)")
        broken = pattern.sub(lambda m: m.group(1) + "完整产品" + m.group(3),
                             self._orig, count=1)
        self.assertNotEqual(self._orig, broken)
        issues = self._run_with(broken)
        self.assertTrue(any(("no screenshot" in issue or "no acceptance" in issue)
                            for issue in issues), issues)

    def test_complete_product_needs_an_archive_link(self):
        # the first 积木 row is the LCD one: it has no delivery page at all
        broken = self._orig.replace("| 积木 |", "| 完整产品 |", 1)
        issues = self._run_with(broken)
        self.assertTrue(any("links no archive page" in issue for issue in issues), issues)

    def test_brick_must_not_link_an_archive(self):
        broken = self._regrade_archive_row("积木")
        self.assertNotEqual(self._orig, broken)
        issues = self._run_with(broken)
        self.assertTrue(any("graded 积木 but links a delivery archive" in issue for issue in issues), issues)

    def test_archive_page_must_be_linked(self):
        broken = self._orig.replace("apps/baji-photo/README.md", "apps/baji-photo/GONE.md", 1)
        issues = self._run_with(broken)
        self.assertTrue(any("no capability row links it" in issue for issue in issues), issues)

    def test_broken_link_is_reported(self):
        broken = self._orig.replace("app_quiz/docs/quiz.md",
                                    "app_quiz/docs/quiz_gone.md", 1)
        issues = self._run_with(broken)
        self.assertTrue(any("link target does not exist" in issue for issue in issues), issues)


if __name__ == "__main__":
    unittest.main(verbosity=2)
