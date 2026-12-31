#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the derived block catalog and its pre-build validator.

No compilation or hardware. The validator reuses check_app_combo, so the same
selection must get the same blocker whether it is asked here or there.

Run with: python .agents/tools/catalog/tests/test_catalog.py
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog  # noqa: E402
import check_blocks  # noqa: E402
import validate  # noqa: E402


class CatalogTests(unittest.TestCase):
    def test_catalog_is_derived_and_unique(self):
        doc = catalog.scan(ROOT)
        self.assertEqual(doc["schema"], "lsdk-block-catalog/1")
        ids = [item["id"] for item in doc["blocks"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 30)
        self.assertEqual(doc["count"], len(ids))

    def test_every_concrete_page_directory_is_discoverable(self):
        doc = catalog.scan(ROOT)
        listed = {name for item in doc["blocks"] for name in item.get("dirs", [])}
        for name in catalog.actual_dirs(ROOT):
            self.assertIn(name, listed)

    def test_generated_file_matches_scan(self):
        target = ROOT / "docs" / "generated" / "BLOCKS.json"
        self.assertTrue(target.is_file(), "run .agents/tools/catalog/catalog.py --write")
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), catalog.scan(ROOT))

    def test_write_is_deterministic_to_another_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, path = catalog.write(ROOT, out=Path(tmp) / "blocks.json")
            second, path2 = catalog.write(ROOT, out=Path(tmp) / "blocks2.json")
            self.assertEqual(first, second)
            self.assertEqual(path.read_bytes(), path2.read_bytes())

    def test_block_gate_agrees_with_the_tree(self):
        self.assertEqual(check_blocks.check(ROOT), [])

    def test_brief_lists_each_block(self):
        doc = catalog.scan(ROOT)
        lines = catalog.brief_lines(doc, limit=5)
        self.assertEqual(len(lines), 6)
        self.assertIn("id", lines[0])


class ValidateTests(unittest.TestCase):
    def test_legal_selection_passes(self):
        result = validate.validate_selection(ROOT, ["quiz"], "app")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "app")
        self.assertEqual(result["questions"], [])

    def test_mode_is_inferred_from_switch(self):
        result = validate.validate_selection(ROOT, ["demo_sleep"], None)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["mode"], "demo")

    def test_sleep_panel_conflict_is_blocked(self):
        result = validate.validate_selection(ROOT, ["demo_sleep", "demo_lcd"], "demo")
        self.assertFalse(result["ok"])
        self.assertTrue(any("R6" in item.get("code", "") for item in result["blockers"]), result)

    def test_audio_conflict_is_blocked(self):
        result = validate.validate_selection(ROOT, ["mp3", "app_salary"], "app")
        self.assertFalse(result["ok"])
        self.assertTrue(any("R4" in item.get("code", "") for item in result["blockers"]), result)

    def test_unknown_block_gets_a_question(self):
        result = validate.validate_selection(ROOT, ["no_such_block"], "app")
        self.assertFalse(result["ok"])
        self.assertEqual(result["blockers"][0]["code"], "unknown-block")
        self.assertTrue(result["blockers"][0]["question"])

    def test_unknown_board_is_a_blocker_not_a_default(self):
        result = validate.validate_selection(ROOT, ["quiz"], "app", board="NOT_A_BOARD")
        self.assertFalse(result["ok"])
        self.assertEqual(result["blockers"][0]["code"], "unknown-board")
        self.assertTrue(result["blockers"][0]["question"])

    def test_override_reaches_existing_combo_rules(self):
        result = validate.validate_selection(
            ROOT, ["quiz"], "app", overrides=("HWDEMO_SLEEP_EN=y", "APP_QUIZ_EN=y"))
        self.assertFalse(result["ok"])
        self.assertTrue(any("R6" in item.get("code", "") for item in result["blockers"]), result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
