#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host tests for the environment self-check's platform judgement.

The one thing that must never regress: on Windows, a `make` that is missing
from PATH must NOT be reported as a failure. This SDK's make lives in
tools/msys64 and is reachable only through build.bat, so an agent reading
`[FAIL] make not found` would conclude "this machine cannot build firmware" -
a false signal, and one that already cost real time.

Only the pure helper `build_entry_state` is exercised: no subprocess, no serial
port, no file writes. Safe inside `.agents/tools/gates/check_all.py` on any machine.

Run:
    python .agents/tools/tests/test_check_env.py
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
SCRIPT = (REPO / ".agents" / "skills" / "lsdk-env-setup" / "scripts"
          / "check_env.py")

_spec = importlib.util.spec_from_file_location("check_env", SCRIPT)
ce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ce)


class TestBuildEntryWindows(unittest.TestCase):
    """Windows: build.bat decides; make is irrelevant."""

    def test_build_bat_present_is_pass_even_without_make(self):
        entry, ok, detail = ce.build_entry_state("windows", True, False)
        self.assertTrue(ok, detail)
        self.assertEqual(entry, "build.bat")
        self.assertIn("NOT required", detail)

    def test_build_bat_present_is_pass_even_with_make(self):
        # Having msys on PATH must not change the verdict either way.
        self.assertTrue(ce.build_entry_state("windows", True, True)[1])

    def test_missing_build_bat_fails_with_actionable_detail(self):
        entry, ok, detail = ce.build_entry_state("windows", False, True)
        self.assertFalse(ok)
        self.assertEqual(entry, "build.bat")
        self.assertIn("re-clone", detail)

    def test_missing_make_is_never_the_reason_for_failure(self):
        # The regression guard: dropping make must not fail a Windows box.
        for has_make in (True, False):
            _e, ok, detail = ce.build_entry_state("windows", True, has_make)
            self.assertTrue(ok, "has_make=%s -> %s" % (has_make, detail))


class TestBuildEntryLinux(unittest.TestCase):
    """Linux: system make decides; build.bat is irrelevant."""

    def test_make_present_is_pass(self):
        entry, ok, detail = ce.build_entry_state("linux", False, True)
        self.assertTrue(ok, detail)
        self.assertEqual(entry, "make")

    def test_make_missing_fails_with_install_hint(self):
        _entry, ok, detail = ce.build_entry_state("linux", False, False)
        self.assertFalse(ok)
        self.assertIn("apt install", detail)

    def test_build_bat_does_not_rescue_linux(self):
        # A checked-in build.bat must not mask a missing make on Linux.
        _entry, ok, _detail = ce.build_entry_state("linux", True, False)
        self.assertFalse(ok)


class TestRuntimeProbe(unittest.TestCase):
    """A sandbox denial must never be reported as a broken toolchain.

    Measured 2026-11-03: under a confined Windows sandbox every tools/msys64
    binary exits 256 with "couldn't create signal pipe, Win32 error 5". Reading
    that as "toolchain broken" sends people to re-extract 170 MB that was fine,
    and it hides the real action (trust the session, then build).
    """

    def test_success_is_ok(self):
        state, detail = ce.classify_runtime_probe(0, "GNU Make 4.2.1")
        self.assertEqual(state, "ok")
        self.assertEqual(detail, "")

    def test_signal_pipe_denial_is_blocked_not_broken(self):
        noise = ("      1 [main] make 45456 .\\tools\\msys64\\usr\\bin"
                 "\\make.exe: *** fatal error - couldn't create signal pipe,"
                 " Win32 error 5")
        state, detail = ce.classify_runtime_probe(256, noise)
        self.assertEqual(state, "blocked")
        self.assertIn("sandbox", detail)
        self.assertIn("trusted session", detail)

    def test_case_and_line_endings_do_not_matter(self):
        state, _ = ce.classify_runtime_probe(1, "COULDN'T CREATE SIGNAL PIPE,"
                                                " WIN32 ERROR 5")
        self.assertEqual(state, "blocked")

    def test_other_failures_stay_broken_with_repair_hint(self):
        state, detail = ce.classify_runtime_probe(2, "make.exe: not found")
        self.assertEqual(state, "broken")
        self.assertIn("re-extract", detail)
        self.assertIn("exit 2", detail)

    def test_missing_binary_is_broken(self):
        state, detail = ce.probe_runtime(str(HERE / "no-such-make.exe"))
        self.assertEqual(state, "broken")
        self.assertIn("re-extract", detail)


class TestPathBudget(unittest.TestCase):
    """A long checkout must be reported before the first build, not after it.

    Measured 2026-11-19: an 85-character checkout failed in gcc with a malformed
    dependency-file path; the same tree under a short root built. The exact
    cliff is unknown, so a long path is a warning, never a hard failure.
    """

    def test_short_checkout_passes(self):
        ok, detail = ce.path_budget_state(60)
        self.assertTrue(ok, detail)

    def test_budget_boundary_is_inclusive(self):
        self.assertTrue(ce.path_budget_state(ce.PATH_BUDGET)[0])

    def test_measured_failure_length_warns(self):
        ok, detail = ce.path_budget_state(ce.LONG_PATH_MEASURED)
        self.assertFalse(ok)
        self.assertIn(str(ce.LONG_PATH_MEASURED), detail)
        self.assertIn("gcc", detail)


class TestRepoFacts(unittest.TestCase):
    """The files the judgement depends on must exist in this checkout."""

    def test_build_bat_exists_at_repo_root(self):
        self.assertTrue((REPO / "build.bat").is_file())

    def test_bundled_make_exists_for_windows(self):
        self.assertTrue((REPO / "tools" / "msys64" / "usr" / "bin"
                         / "make.exe").is_file())

    def test_both_toolchain_archives_ship(self):
        tc = REPO / "tools" / "toolchain"
        self.assertTrue((tc / "gcc-arm-none-eabi-windows.7z").is_file())
        self.assertTrue(list(tc.glob("gcc-arm-none-eabi-linux.tar.bz2.part*")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
