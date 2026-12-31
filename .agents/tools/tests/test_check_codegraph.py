#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host tests for the CodeGraph environment gate's pure logic.

`check_codegraph.py` decides "is CodeGraph usable here?" and its verdict drives
an agent's next command, so the parsing/classification helpers get locked down:
a wrong verdict here is exactly the "log says X, exit code says Y" false signal
this repo bans.

Only the pure helpers are covered - no codegraph binary, no npm, no network, so
the test is safe inside `.agents/tools/gates/check_all.py` on any machine (including CI, where
CodeGraph is not installed).

Run:
    python .agents/tools/tests/test_check_codegraph.py
"""
import argparse
import importlib.util
import sys
import unittest
from pathlib import Path

# Importing the skill's script must not leave a __pycache__ inside
# .agents/skills/: the skill-root sync gate treats any change there as drift.
sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]                        # .agents/tools/tests -> repo root
SCRIPT = (REPO / ".agents" / "skills" / "lsdk-codegraph" / "scripts"
          / "check_codegraph.py")

_spec = importlib.util.spec_from_file_location("check_codegraph", SCRIPT)
cg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cg)


def _args(**kw):
    """A minimal argparse.Namespace stand-in for decide()."""
    base = {"install": False, "min_version": "1.6.2"}
    base.update(kw)
    return argparse.Namespace(**base)


class ParseVersionTest(unittest.TestCase):
    def test_plain_and_noisy_versions(self):
        self.assertEqual(cg.parse_version("1.6.2"), (1, 6, 2))
        self.assertEqual(cg.parse_version("CodeGraph v1.6.2 (build 7)"), (1, 6, 2))
        self.assertEqual(cg.parse_version("v10.0.12\n"), (10, 0, 12))

    def test_missing_or_unparsable(self):
        for text in (None, "", "no version here", "codegraph"):
            self.assertIsNone(cg.parse_version(text), text)


class VersionStateTest(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(cg.version_state((1, 6, 2), (1, 6, 2)), "ok")
        self.assertEqual(cg.version_state((1, 7, 0), (1, 6, 2)), "ok")
        self.assertEqual(cg.version_state((1, 6, 1), (1, 6, 2)), "outdated")
        self.assertEqual(cg.version_state((0, 9, 0), (1, 0, 0)), "outdated")

    def test_missing_installed_version_is_not_ok(self):
        self.assertEqual(cg.version_state(None, (1, 6, 2)), "outdated")

    def test_absent_minimum_accepts_anything(self):
        self.assertEqual(cg.version_state((0, 0, 1), None), "ok")


class ParseTargetsTest(unittest.TestCase):
    # Verbatim shape of the CLI's answer to an unknown target id (exit 1).
    ERROR = ('[ERR] Unknown target "dsh". Known: claude, cursor, codex, '
             'opencode, hermes, gemini, antigravity, kiro, copilot-vscode, '
             'copilot-cli, copilot-jetbrains.')

    def test_reads_the_known_list(self):
        ids = cg.parse_targets(self.ERROR)
        self.assertEqual(len(ids), 11)
        self.assertIn("cursor", ids)
        self.assertIn("copilot-jetbrains", ids)
        # The trailing period must not survive into an id.
        self.assertEqual(ids[-1], "copilot-jetbrains")

    def test_no_dsh_target_is_the_measured_reality(self):
        # Measured 2026-11-02 on 1.6.2: there is no `dsh`/Trae target. If a
        # future build adds one, this assertion is the reminder to update the
        # skill body and the WARN branch instead of silently drifting.
        self.assertNotIn("dsh", cg.parse_targets(self.ERROR))

    def test_unrelated_or_empty_text(self):
        self.assertEqual(cg.parse_targets(""), [])
        self.assertEqual(cg.parse_targets(None), [])
        self.assertEqual(cg.parse_targets("[ERR] something else"), [])

    def test_quoted_garbage_is_filtered(self):
        ids = cg.parse_targets('Known: cursor, "Not An Id", codex.')
        self.assertEqual(ids, ["cursor", "codex"])


class FormatSizeTest(unittest.TestCase):
    def test_units(self):
        self.assertEqual(cg.format_size(512), "512 B")
        self.assertEqual(cg.format_size(2048), "2.00 KiB")
        # The measured size of this repo's index.
        self.assertEqual(cg.format_size(1092595712), "1.02 GiB")

    def test_unknown(self):
        self.assertEqual(cg.format_size(None), "unknown")
        self.assertEqual(cg.format_size("nonsense"), "unknown")


class SummarizeStatusTest(unittest.TestCase):
    def test_fresh_index(self):
        summary = cg.summarize_status({
            "initialized": True, "version": "1.6.2", "fileCount": 3419,
            "nodeCount": 51022, "edgeCount": 123127,
            "dbSizeBytes": 1092595712, "lastIndexed": "2026-11-02T07:00:00Z",
            "pendingChanges": {"added": 2, "modified": 1, "removed": 0},
            "index": {"state": "complete", "reindexRecommended": False},
        })
        self.assertTrue(summary["initialized"])
        self.assertEqual(summary["file_count"], 3419)
        self.assertEqual(summary["pending"], 3)
        self.assertEqual(summary["index_state"], "complete")
        self.assertFalse(summary["reindex_recommended"])

    def test_not_indexed(self):
        summary = cg.summarize_status({"initialized": False})
        self.assertFalse(summary["initialized"])

    def test_unknown_shape_does_not_raise(self):
        # A schema shift must degrade to None, never crash the gate.
        for payload in (None, [], "text", 42, {"initialized": True}):
            summary = cg.summarize_status(payload)
            self.assertIn("initialized", summary)

    def test_bad_pending_values_are_ignored(self):
        summary = cg.summarize_status(
            {"initialized": True, "pendingChanges": {"added": "x", "modified": 2}})
        self.assertEqual(summary["pending"], 2)


class StatusWarningsTest(unittest.TestCase):
    def test_healthy_index_says_nothing(self):
        self.assertEqual(cg.status_warnings({
            "initialized": True, "index_state": "complete",
            "reindex_recommended": False, "pending": 0}), [])

    def test_pending_changes_warn_with_the_fix(self):
        rows = cg.status_warnings({
            "initialized": True, "index_state": "complete",
            "reindex_recommended": False, "pending": 4})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], cg.WARN)
        self.assertIn("--sync", rows[0][1])

    def test_incomplete_state_fails(self):
        rows = cg.status_warnings({
            "initialized": True, "index_state": "building",
            "reindex_recommended": False, "pending": 0})
        self.assertEqual(rows[0][0], cg.FAIL)

    def test_rebuild_recommendation_warns(self):
        rows = cg.status_warnings({
            "initialized": True, "index_state": "complete",
            "reindex_recommended": True, "pending": 0})
        self.assertEqual(rows[0][0], cg.WARN)
        self.assertIn("--index", rows[0][1])

    def test_no_index_is_the_callers_message(self):
        # The caller prints the FAIL row (it drives the exit code); repeating it
        # here would show the same sentence twice.
        self.assertEqual(cg.status_warnings({"initialized": False}), [])

    def test_unknown_state_is_skip(self):
        rows = cg.status_warnings(None)
        self.assertEqual(rows[0][0], cg.SKIP)


class DecideTest(unittest.TestCase):
    def test_ready(self):
        self.assertEqual(cg.decide(_args(), True, "ok"), (0, "", ""))

    def test_missing_cli_hints_the_install(self):
        code, error, hint = cg.decide(_args(), False, "missing")
        self.assertEqual(code, 1)
        self.assertIn("npm install -g", hint)
        self.assertIn("@colbymchenry/codegraph", hint)

    def test_outdated_cli_hints_upgrade(self):
        code, error, hint = cg.decide(_args(), True, "outdated")
        self.assertEqual(code, 1)
        self.assertIn("codegraph upgrade", hint)
        self.assertIn("1.6.2", error)


class ReportTest(unittest.TestCase):
    def test_counts_fail_rows_only(self):
        rows = [(cg.PASS, "a", ""), (cg.WARN, "b", "warn"),
                (cg.FAIL, "c", "bad"), (cg.SKIP, "d", "")]
        self.assertEqual(cg.report(rows, echo=False), 1)

    def test_echo_can_be_suppressed(self):
        # --json must stay one parseable object, so rows are not printed.
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cg.report([(cg.PASS, "a", "x")], echo=False)
        self.assertEqual(buf.getvalue(), "")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    unittest.main(verbosity=2)
