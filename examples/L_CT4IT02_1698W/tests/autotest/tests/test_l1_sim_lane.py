#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The L1 simulator lane must classify its own failures correctly.

l1_host_sim runs the PC-first loop: build the simulator, then check that every product
page is the page it claims and that the stored frames still match. It runs on machines
that may not have a host compiler, and its four outcomes have to stay distinguishable:

  * no gcc                 -> error (exit 2): install one, the firmware is fine
  * a compiler failure     -> error (exit 2): our sources are not to blame if gcc itself
                              could not produce the executable, and infra_error when the
                              output actually says "error:" - that is our code
  * screens.py failing     -> fail (exit 3): the page is wrong, which is a regression
  * everything passing     -> pass

The lane is exercised with an injected toolchain, so this test needs no gcc, no SDL2 and
no simulator binary: it is a unit test of the classification, not of the product.

Run with: python examples/L_CT4IT02_1698W/tests/autotest/tests/test_l1_sim_lane.py
"""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

AUTOTEST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AUTOTEST))

import cases_l1_host  # noqa: E402
from common import ERROR, FAIL, INFRA_ERROR, PASS  # noqa: E402


def make_ctx(cc="gcc"):
    """The attributes the case touches: compiler, timeout, evidence trail."""
    return SimpleNamespace(cc=cc, l1_timeout=60, evidence={}, evidence_dir=None)


class FakeRun:
    """Stand-in for run_cmd: scripted by the program's name and arguments."""

    def __init__(self, plan):
        self.plan = plan        # {(script_name, first_arg): (returncode, stdout)}
        self.calls = []

    def __call__(self, argv, cwd=None, timeout=600, env=None):
        # The case always runs tools through the interpreter, so the interesting name is
        # the script: ("screens.py", "--check"), not ("python.exe", <abs path>).
        exe = Path(argv[0]).name
        if "python" in exe and len(argv) > 1:
            name, rest = Path(argv[1]).name, argv[2:]
        else:
            name, rest = exe, argv[1:]
        key = (name, rest[0] if rest else "")
        self.calls.append(key)
        code, out = self.plan.get(key, (0, ""))
        return SimpleNamespace(returncode=code, stdout=out, stderr="")


class SimLaneTests(unittest.TestCase):
    def setUp(self):
        # A throwaway "sim" tree: tools/build.py exists, build/ does not yet.
        self.tmp = tempfile.TemporaryDirectory()
        self.sim = Path(self.tmp.name)
        (self.sim / "tools").mkdir(parents=True)
        (self.sim / "tools" / "build.py").write_text("", encoding="utf-8")
        (self.sim / "tools" / "screens.py").write_text("", encoding="utf-8")
        (self.sim / "tools" / "baselines.py").write_text("", encoding="utf-8")
        self.original = (cases_l1_host.SIM_DIR, cases_l1_host.run_cmd,
                         cases_l1_host.which)
        cases_l1_host.SIM_DIR = self.sim

    def tearDown(self):
        (cases_l1_host.SIM_DIR, cases_l1_host.run_cmd,
         cases_l1_host.which) = self.original
        self.tmp.cleanup()

    def build_ok(self):
        """A build.py that produces the executable the case looks for."""
        exe = self.sim / "build" / "sim.exe"
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_bytes(b"")
        return (0, "sim: built")

    def test_missing_compiler_is_an_environment_error(self):
        cases_l1_host.which = lambda name: None
        cases_l1_host.run_cmd = FakeRun({})
        ctx = make_ctx(cc=None)
        result, detail = cases_l1_host.case_host_sim(ctx)
        self.assertEqual(ERROR, result, detail)
        self.assertIn("host gcc not found", detail)
        # Nothing was attempted: no build, no checks.
        self.assertEqual({"l1_host_sim"},
                         set(ctx.evidence), "expected only the compiler step")

    def test_build_failure_without_a_compile_error_is_an_environment_error(self):
        cases_l1_host.which = lambda name: "gcc"
        cases_l1_host.run_cmd = FakeRun({("build.py", ""): (1, "gcc: not found")})
        result, detail = cases_l1_host.case_host_sim(make_ctx())
        self.assertEqual(ERROR, result, detail)

    def test_a_compile_error_in_our_sources_is_a_defect(self):
        cases_l1_host.which = lambda name: "gcc"
        cases_l1_host.run_cmd = FakeRun(
            {("build.py", ""): (1, "sim/src/sim_main.c:1:1: error: nope")})
        result, detail = cases_l1_host.case_host_sim(make_ctx())
        self.assertEqual(INFRA_ERROR, result, detail)

    def test_a_failing_page_check_is_a_test_failure(self):
        cases_l1_host.which = lambda name: "gcc"
        self.build_ok()
        cases_l1_host.run_cmd = FakeRun({
            ("build.py", ""): (0, "built"),
            ("screens.py", "--check"): (1, "[screens] baji: no widget says 'Unbind'"),
        })
        result, detail = cases_l1_host.case_host_sim(make_ctx())
        self.assertEqual(FAIL, result, detail)
        self.assertIn("Unbind", detail)

    def test_a_check_that_cannot_run_is_an_environment_error(self):
        cases_l1_host.which = lambda name: "gcc"
        self.build_ok()
        cases_l1_host.run_cmd = FakeRun({
            ("build.py", ""): (0, "built"),
            ("screens.py", "--check"): (2, "[screens] no expectations at screens.json"),
        })
        result, detail = cases_l1_host.case_host_sim(make_ctx())
        self.assertEqual(ERROR, result, detail)

    def test_both_checks_run_and_pass(self):
        cases_l1_host.which = lambda name: "gcc"
        self.build_ok()
        runner = FakeRun({
            ("build.py", ""): (0, "built"),
            ("screens.py", "--check"): (0, "[screens] 6 screen(s) match"),
            ("baselines.py", "--check"): (0, "[baselines] all baselines match"),
        })
        cases_l1_host.run_cmd = runner
        result, detail = cases_l1_host.case_host_sim(make_ctx())
        self.assertEqual(PASS, result, detail)
        self.assertIn(("baselines.py", "--check"), runner.calls,
                      "the baseline check was skipped")

    def test_the_lane_is_registered(self):
        ids = {case.id: case for case in cases_l1_host.CASES}
        self.assertIn("l1_host_sim", ids)
        self.assertEqual("L1", ids["l1_host_sim"].layer)
        self.assertIs(cases_l1_host.case_host_sim, ids["l1_host_sim"].fn)


if __name__ == "__main__":
    unittest.main(verbosity=2)
