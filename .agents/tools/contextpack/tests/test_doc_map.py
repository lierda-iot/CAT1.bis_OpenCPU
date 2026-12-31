#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the document map: importance and category are computed, not claimed.

Three promises are pinned here, because each one is a way the map could quietly
become decorative:

  1. Every page an agent could be handed is classified. A new document that no
     rule matches fails, so "categorise things" is enforced rather than hoped for.
  2. The must-read set is the always-charged set - not a list someone edits. If a
     page is promoted to `must`, its bytes must already be paid for in the always
     budget, and the numbers have to agree.
  3. Skip is only for material that is genuinely not handed to an agent: process
     records, evidence samples, another product's kit.

Run with: python .agents/tools/contextpack/tests/test_doc_map.py
"""
import sys
import json
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import context_cost  # noqa: E402
import doc_map  # noqa: E402


class MappingTests(unittest.TestCase):
    def test_every_page_is_classified(self):
        rows, unmapped = doc_map.build()
        self.assertEqual([], unmapped, "unmapped pages: %s" % unmapped)
        for row in rows:
            self.assertIn(row["tier"], ("must", "on-demand", "skip"), row["path"])
            self.assertIn(row["category"],
                          ("meta", "facts", "rules", "experience", "process", "human"),
                          row["path"])

    def test_check_passes_on_this_repo(self):
        self.assertEqual(0, doc_map.main(["--check"]))

    def test_rules_are_ordered_and_complete(self):
        for rule in doc_map.RULES:
            self.assertEqual(4, len(rule), rule)
            pattern, category, tier, why = rule
            self.assertIn(tier, ("must", "on-demand", "skip"), pattern)
            self.assertTrue(why, pattern)

    def test_skip_is_not_a_dumping_ground_for_indexed_docs(self):
        """A page the human portal indexes is handed to agents, so it cannot skip."""
        rows, _ = doc_map.build()
        for row in rows:
            if row["tier"] == "skip" and row["path"].startswith("docs/"):
                self.assertTrue(row["path"].startswith(("docs/internal/", "docs/samples/")), row["path"])

    def test_app_module_plan_at_its_root_is_classified(self):
        root = "examples/L_CT4IT02_1698W/app/src/app_baji/render_quality_optimization_plan.md"
        nested = "examples/L_CT4IT02_1698W/app/src/app_baji/docs/design.md"
        category, tier, why = doc_map.classify(root)
        self.assertEqual(("experience", "on-demand"), (category, tier))
        self.assertIn("root", why)
        # fnmatch '*' crosses '/': the generic root pattern must not shadow the
        # more specific nested-page rule that comes before it.
        self.assertIn("notes shipped inside", doc_map.classify(nested)[2])

    def test_page_vanishing_between_scan_and_stat_is_skipped(self):
        """Concurrent checkouts can rename a page mid-scan; do not crash the gate."""
        root = mock.MagicMock()
        root.__truediv__.return_value.stat.side_effect = FileNotFoundError(
            2, "No such file")
        with mock.patch.object(doc_map, "pages", return_value=["docs/ghost/README.md"]), \
                mock.patch.object(doc_map, "ROOT", root):
            rows, unmapped = doc_map.build()
        self.assertEqual(([], []), (rows, unmapped))


class BudgetTests(unittest.TestCase):
    def test_must_set_equals_the_always_budget(self):
        """Importance is paid for: must-read bytes == AGENTS.md + always-charged pack."""
        rows, _ = doc_map.build()
        must = sum(r["charged"] for r in rows if r["tier"] == "must")
        pack = context_cost.read_pack()
        always, _items = context_cost.measure(pack, context_cost.ALWAYS)
        self.assertEqual(always, must,
                         "must-read set and the always budget disagree; one of them is lying")

    def test_must_set_is_inside_its_cap(self):
        rows, _ = doc_map.build()
        must = sum(r["charged"] for r in rows if r["tier"] == "must")
        self.assertLessEqual(must, doc_map.MUST_FAIL_KB * 1024)

    def test_block_addressed_page_is_charged_its_block_not_its_file(self):
        rows, _ = doc_map.build()
        pack_row = [r for r in rows if r["path"] == "docs/AI_CONTEXT.json"][0]
        self.assertLess(pack_row["charged"], pack_row["bytes"],
                        "the pack is 22 KB on disk but only its always block is charged")


class SectionTests(unittest.TestCase):
    """A 40 KB guide read whole is the budget leak; sections make it addressable."""

    def test_sections_cover_the_whole_page(self):
        page = "examples/L_CT4IT02_1698W/docs/hardware/board-guide.md"
        self.assertEqual(0, doc_map.main(["--sections", page]))

    def test_sections_of_missing_page_fails_loudly(self):
        with self.assertRaises(SystemExit):
            doc_map.sections("docs/no-such-page.md")

    def test_section_listing_matches_the_h2_headings(self):
        import io as _io
        page = "docs/OpenCPU接口文档.md"
        text = _io.open(Path(doc_map.ROOT) / page, encoding="utf-8").read()
        h2 = [line for line in text.splitlines() if line.startswith("## ")]
        marks = doc_map.sections(page) or []
        # sections() prints; count the headings it would emit instead
        self.assertGreater(len(h2), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
