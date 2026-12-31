#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Negative tests for the V6 gates.

Every case is a sample that *looks* fine and must still be caught, because the
failure mode these gates guard against is the false green:
  * an action that reads like a version but is not a commit;
  * a testlog index that lists a log somebody deleted;
  * a skill whose description exists but cannot be selected;
  * a root entry that slipped in because nothing owned the root.

Run with: python .agents/tools/build/tests/test_v6_gates.py
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / ".agents" / "tools" / "infra"))
import check_golden_results
import check_root_layout
import check_skill_descriptions
import check_supply_chain
import check_testlog_index


class SupplyChainTests(unittest.TestCase):
    def test_sha_is_the_only_pin(self):
        self.assertTrue(check_supply_chain.is_pinned("actions/checkout@" + "a" * 40))
        self.assertFalse(check_supply_chain.is_pinned("actions/checkout@v4"))
        self.assertFalse(check_supply_chain.is_pinned("actions/checkout"))
        self.assertFalse(check_supply_chain.is_pinned("actions/checkout@" + "a" * 39))

    def test_secret_scan_finds_a_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "leak.md"
            path.write_text("token: " + "ghp_" + "A" * 24 + "\n", encoding="utf-8")
            hits = check_supply_chain.scan_secrets([str(path)])
        self.assertEqual(len(hits), 1)
        self.assertIn("GitHub token", hits[0][3])

    def test_clean_file_has_no_hit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ok.md"
            path.write_text("普通文本，没有令牌。\n", encoding="utf-8")
            self.assertEqual(check_supply_chain.scan_secrets([str(path)]), [])


class TestlogIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log_dir = self.root / "testlog"
        self.log_dir.mkdir()
        self._old = (check_testlog_index.TESTLOG, check_testlog_index.README)
        check_testlog_index.TESTLOG = self.log_dir
        check_testlog_index.README = self.log_dir / "README.md"

    def tearDown(self):
        check_testlog_index.TESTLOG, check_testlog_index.README = self._old

    def test_unregistered_log_fails(self):
        (self.log_dir / "a.txt").write_text("x", encoding="utf-8")
        (self.log_dir / "README.md").write_text("# 索引\n", encoding="utf-8")
        missing, stale = check_testlog_index.check()
        self.assertEqual(missing, ["a.txt"])
        self.assertEqual(stale, [])

    def test_stale_entry_fails(self):
        (self.log_dir / "README.md").write_text(
            "| b.txt | 2026-01-01 | 主题 |\n", encoding="utf-8")
        missing, stale = check_testlog_index.check()
        self.assertEqual(missing, [])
        self.assertEqual(stale, ["b.txt"])

    def test_complete_index_passes(self):
        (self.log_dir / "a.txt").write_text("x", encoding="utf-8")
        (self.log_dir / "README.md").write_text(
            "| a.txt | 2026-01-01 | 主题 |\n", encoding="utf-8")
        self.assertEqual(check_testlog_index.check(), ([], []))


class SkillDescriptionTests(unittest.TestCase):
    def test_frontmatter_is_parsed(self):
        text = "---\nname: demo\ndescription: 当用户要跑测试时使用。\n---\n\n# x\n"
        fields = check_skill_descriptions.frontmatter(text)
        self.assertEqual(fields["name"], "demo")
        self.assertIn("当用户", fields["description"])

    def test_missing_frontmatter_is_empty(self):
        self.assertEqual(check_skill_descriptions.frontmatter("# 没有头\n"), {})


class RootLayoutTests(unittest.TestCase):
    def test_unknown_entry_is_flagged(self):
        unknown, legacy = check_root_layout.check(
            ["docs", "examples", "gccout_splash2"])
        self.assertEqual(unknown, ["gccout_splash2"])
        self.assertEqual(legacy, [])

    def test_legacy_is_reported_but_not_failed(self):
        unknown, legacy = check_root_layout.check(["docs", "mp3.png"])
        self.assertEqual(unknown, [])
        self.assertEqual(legacy, ["mp3.png"])


class GoldenResultsTests(unittest.TestCase):
    TASKS = ("| G1 | a | b | c | d | e |\n"
             "| G2 | a | b | c | d | e |\n")

    def _levels(self, results):
        items = check_golden_results.check(self.TASKS, results)
        return [level for _, level, _ in items]

    def test_complete_ledger_has_no_failure(self):
        results = ("| 2026-11-26 | G1 | NOT RUN | 未执行 | — |\n"
                   "| 2026-11-26 | G2 | NOT RUN | 未执行 | — |\n")
        self.assertNotIn("FAIL", self._levels(results))

    def test_missing_task_fails(self):
        results = "| 2026-11-26 | G1 | NOT RUN | 未执行 | — |\n"
        self.assertIn("FAIL", self._levels(results))

    def test_unknown_id_fails(self):
        results = ("| 2026-11-26 | G1 | NOT RUN | 未执行 | — |\n"
                   "| 2026-11-26 | G2 | NOT RUN | 未执行 | — |\n"
                   "| 2026-11-26 | G9 | NOT RUN | 未执行 | — |\n")
        self.assertIn("FAIL", self._levels(results))

    def test_bad_conclusion_fails(self):
        results = ("| 2026-11-26 | G1 | OK | 无 | — |\n"
                   "| 2026-11-26 | G2 | NOT RUN | 未执行 | — |\n")
        self.assertIn("FAIL", self._levels(results))

    def test_pass_with_missing_path_fails(self):
        results = ("| 2026-11-26 | G1 | PASS | 无 | out/not-there.md |\n"
                   "| 2026-11-26 | G2 | NOT RUN | 未执行 | — |\n")
        self.assertIn("FAIL", self._levels(results))

    def test_pass_with_existing_path_is_clean(self):
        results = ("| 2026-11-26 | G1 | PASS | 无 | docs/README.md |\n"
                   "| 2026-11-26 | G2 | NOT RUN | 未执行 | — |\n")
        self.assertNotIn("FAIL", self._levels(results))


if __name__ == "__main__":
    unittest.main(verbosity=2)
