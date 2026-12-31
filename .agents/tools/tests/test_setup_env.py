#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host tests for the workstation bootstrap's decision logic.

`setup_env.py` installs packages on the user's machine, so the part that must
never be wrong is the judgement: which requirement is satisfied, which one this
script may repair, and what exit code follows. A script that prints FAIL and
exits 0 - or that claims success because an installer exited 0 - is the exact
false signal this repo bans.

Only pure helpers are covered (no pip, no npm, no network, no installs), so the
test is safe inside `.agents/tools/gates/check_all.py` on any machine.

Run:
    python .agents/tools/tests/test_setup_env.py
"""
import importlib.util
import sys
import unittest
from pathlib import Path

# Importing the skill's script must not leave a __pycache__ behind: the
# skill-root sync gate treats any change under .agents/skills/ as drift.
sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]                        # .agents/tools/tests -> repo root
SCRIPT = (REPO / ".agents" / "skills" / "lsdk-codegraph" / "scripts"
          / "setup_env.py")

_spec = importlib.util.spec_from_file_location("setup_env", SCRIPT)
se = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(se)


def _state(**overrides):
    """A satisfied snapshot; tests break exactly one thing at a time."""
    base = {
        "python": (3, 11, 0),
        "pyserial": True,
        "pyserial_version": "pyserial 3.5",
        "py7zr": True,
        "node": (24, 15, 0),
        "node_path": "node",
        "npm": "npm",
        "codegraph": (1, 6, 2),
        "codegraph_path": "codegraph",
        "codegraph_on_path": True,
    }
    base.update(overrides)
    return base


def _levels(rows):
    return {item["label"]: item["level"] for item in rows}


class ParseVersionTest(unittest.TestCase):
    def test_reads_the_first_version_like_token(self):
        self.assertEqual(se.parse_version("1.6.2"), (1, 6, 2))
        self.assertEqual(se.parse_version("CodeGraph v1.6.2 (build 7)"), (1, 6, 2))
        self.assertEqual(se.parse_version("npm 11.12.1\n"), (11, 12, 1))

    def test_unparsable_and_empty(self):
        for text in (None, "", "codegraph", "no digits"):
            self.assertIsNone(se.parse_version(text), text)

    def test_round_trip(self):
        self.assertEqual(se.join_version((1, 6, 2)), "1.6.2")
        self.assertEqual(se.join_version(None), "")


class VersionStateTest(unittest.TestCase):
    def test_missing_old_and_current(self):
        self.assertEqual(se.version_state(None, (1, 6, 2)), "missing")
        self.assertEqual(se.version_state((1, 6, 1), (1, 6, 2)), "old")
        self.assertEqual(se.version_state((1, 6, 2), (1, 6, 2)), "ok")
        self.assertEqual(se.version_state((2, 0, 0), (1, 6, 2)), "ok")

    def test_no_minimum_accepts_anything_installed(self):
        self.assertEqual(se.version_state((0, 0, 1), None), "ok")


class PlanTest(unittest.TestCase):
    def test_ready_machine_has_no_failures_and_no_fixes(self):
        rows = se.plan(_state())
        self.assertEqual(se.count_failures(rows), 0)
        self.assertEqual(se.pending_fixes(rows), [])

    def test_missing_pyserial_is_a_repairable_failure(self):
        rows = se.plan(_state(pyserial=False))
        self.assertEqual(_levels(rows)["pyserial importable"], se.FAIL)
        self.assertEqual(se.pending_fixes(rows), [
            next(item for item in rows if item["label"] == "pyserial importable")])

    def test_missing_optional_package_never_blocks(self):
        rows = se.plan(_state(py7zr=False))
        self.assertEqual(_levels(rows)["py7zr importable (optional)"], se.WARN)
        self.assertEqual(se.count_failures(rows), 0)
        self.assertEqual(se.pending_fixes(rows), [],
                         "optional deps must not be installed behind the user's back")

    def test_optional_package_becomes_repairable_on_request(self):
        rows = se.plan(_state(py7zr=False), with_optional=True)
        self.assertEqual(len(se.pending_fixes(rows)), 1)
        self.assertEqual(se.pending_fixes(rows)[0]["fix"], ("pip", "py7zr"))

    def test_old_python_is_a_failure_this_script_cannot_fix(self):
        rows = se.plan(_state(python=(3, 8, 10)))
        self.assertEqual(_levels(rows)["Python >= 3.10"], se.FAIL)
        self.assertEqual(se.pending_fixes(rows), [])

    def test_missing_node_is_a_failure_this_script_cannot_fix(self):
        rows = se.plan(_state(node=None, npm=None))
        self.assertEqual(_levels(rows)["Node.js + npm"], se.FAIL)
        self.assertEqual(se.pending_fixes(rows), [],
                         "Node.js is never installed silently")

    def test_missing_cli_is_repairable(self):
        rows = se.plan(_state(codegraph=None, codegraph_path="", codegraph_on_path=False))
        self.assertEqual(_levels(rows)["codegraph CLI"], se.FAIL)
        self.assertEqual([item["fix"] for item in se.pending_fixes(rows)],
                         [("npm", se.NPM_PACKAGE)])

    def test_missing_cli_without_npm_is_not_repairable(self):
        rows = se.plan(_state(codegraph=None, node=None, npm=None))
        self.assertEqual(_levels(rows)["codegraph CLI"], se.FAIL)
        self.assertEqual(se.pending_fixes(rows), [])

    def test_outdated_cli_is_repairable(self):
        rows = se.plan(_state(codegraph=(1, 0, 0)))
        self.assertEqual(_levels(rows)["codegraph CLI"], se.FAIL)
        self.assertEqual(se.pending_fixes(rows)[0]["fix"], ("npm", se.NPM_PACKAGE))

    def test_cli_found_off_path_still_counts_as_present(self):
        """A global install lands in the npm prefix while this process keeps
        the PATH it started with. Reporting FAIL there would send the user to
        reinstall something that is already installed."""
        rows = se.plan(_state(codegraph_on_path=False,
                             codegraph_path="prefix/codegraph.CMD"))
        self.assertEqual(se.count_failures(rows), 0)
        self.assertEqual(se.pending_fixes(rows), [])
        self.assertIn("codegraph CLI location", _levels(rows))

    def test_dependency_order(self):
        rows = se.plan(_state(pyserial=False, codegraph=None, codegraph_path="",
                              codegraph_on_path=False))
        order = [item["label"] for item in se.pending_fixes(rows)]
        self.assertEqual(order, ["pyserial importable", "codegraph CLI"])

    def test_every_row_has_the_same_shape(self):
        for item in se.plan(_state(pyserial=False, py7zr=False)):
            self.assertEqual(set(item), {"level", "label", "detail", "fix", "hint"})
            self.assertIn(item["level"], (se.PASS, se.FAIL, se.WARN))


class DecideTest(unittest.TestCase):
    def test_no_failure_means_exit_zero(self):
        self.assertEqual(se.decide(se.plan(_state()))[0], 0)

    def test_any_failure_means_exit_one_and_a_pasteable_hint(self):
        code, error, hint = se.decide(se.plan(_state(pyserial=False)))
        self.assertEqual(code, 1)
        self.assertIn("pyserial", error)
        self.assertTrue(hint, "a failing script must tell the user what to run")
        self.assertIn("pip install", hint)

    def test_warnings_alone_do_not_fail_the_run(self):
        rows = se.plan(_state(py7zr=False))
        self.assertEqual(se.decide(rows)[0], 0)

    def test_fail_always_wins_over_pass(self):
        rows = se.plan(_state(pyserial=False))
        self.assertGreater(se.count_failures(rows), 0)
        self.assertEqual(se.decide(rows)[0], 1)

    def test_summarize_counts_each_level(self):
        passes, fails, warns = se.summarize(se.plan(_state(pyserial=False, py7zr=False)))
        self.assertEqual((passes, fails, warns), (4, 1, 1))


class CliCandidatesTest(unittest.TestCase):
    def test_windows_prefers_cmd_shims(self):
        names = [Path(p).name for p in se.cli_candidates(r"x\prefix")]
        if se.os.name == "nt":
            self.assertEqual(names, ["codegraph.CMD", "codegraph.EXE",
                                     "codegraph.BAT"])
        else:
            self.assertEqual(names, ["codegraph"])

    def test_no_prefix_means_no_candidates(self):
        self.assertEqual(se.cli_candidates(""), [])


class TailTest(unittest.TestCase):
    def test_collapses_whitespace_and_keeps_the_end(self):
        blob = "line one\n\n  line\ttwo  \n" + "x" * 500
        out = se.tail(blob, 40)
        self.assertEqual(len(out), 40)
        self.assertTrue(out.endswith("x" * 40))

    def test_empty_input(self):
        self.assertEqual(se.tail(""), "")
        self.assertEqual(se.tail(None), "")

    def test_short_input_is_returned_whole(self):
        self.assertEqual(se.tail("  one   two "), "one two")


if __name__ == "__main__":
    unittest.main(verbosity=2)
