#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify the L3 failure classification (plan section 6.4, phase P3
acceptance: "制造三类失败（拔线、占用端口、错固件）分别归到 env_error /
test_fail").

Three scenarios, all safe to run with the module connected:

    A. port-held      another process holds the AT port
                      -> env_error, exit code 2
    B. unplugged      no "Lierda At Port" enumerable at all
                      -> env_error, exit code 2
    C. wrong firmware fault injection: the golden AT+CGMR string is
                      replaced by a wrong value while the module answers
                      with the real one
                      -> test_fail, exit code 3

Usage (module connected):
    python examples/L_CT4IT02_1698W/tests/autotest/verify_failure_class.py

Scenario C resets the module once (hil_boot_log). The script never flashes
and never passes --with-burn.
"""

import io
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

RUNNER = Path(__file__).resolve().parent / "run_autotest.py"
OUT_BASE = common.AUTOTEST_DIR / "out" / "failure-class"


def _run_autotest_subprocess(report_dir):
    """Run the orchestrator as a child process; return (exit_code, output)."""
    proc = subprocess.run(
        [sys.executable, str(RUNNER), "--level", "full",
         "--report", str(report_dir)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    return proc.returncode, (proc.stdout or b"").decode("utf-8", errors="replace")


def scenario_port_held():
    """A: hold the AT port open, then run the orchestrator as a child."""
    import serial
    at_port = common.find_port(common.AT_PORT_DESC)
    if not at_port:
        return False, 'no "%s" to hold; connect the module' % common.AT_PORT_DESC
    report_dir = OUT_BASE / "port-held"
    ser = serial.Serial(at_port, 115200, timeout=0.5)   # hold it
    try:
        code, out = _run_autotest_subprocess(report_dir)
    finally:
        ser.close()
    env_blocked = "[pre] L3 env error" in out
    l3_lines = [ln for ln in out.splitlines() if ln.startswith("[L3]")]
    l3_error_count = sum(1 for ln in l3_lines if " error " in ln)
    # Derive the expectation from the case registry instead of hard-coding a
    # count: every L3 case except the burn case (skipped without --with-burn)
    # must report an env error while the port is held, so adding a case never
    # needs an edit here. Expected total = len(cases_l3_hil.CASES).
    import cases_l3_hil
    expected_lines = len(cases_l3_hil.CASES)
    expected_errors = max(0, expected_lines - 1)
    ok = (code == 2 and env_blocked and len(l3_lines) == expected_lines
          and l3_error_count >= expected_errors)
    detail = "exit=%d, precheck blocked=%s, L3 lines=%d of which error=%d "\
             "(expected %d lines, >=%d errors)" % (
                 code, env_blocked, len(l3_lines), l3_error_count,
                 expected_lines, expected_errors)
    return ok, detail


def scenario_unplugged():
    """B: pretend no Lierda port enumerates (module unplugged)."""
    import serial.tools.list_ports as list_ports
    original = list_ports.comports
    list_ports.comports = lambda: []
    try:
        import run_autotest
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_autotest.main(
                ["--level", "full", "--report", str(OUT_BASE / "unplugged")])
        out = buffer.getvalue()
    finally:
        list_ports.comports = original
    env_blocked = "L3 env error" in out and "Lierda At Port" in out
    ok = code == 2 and env_blocked
    detail = "exit=%d, precheck reported missing port=%s" % (code, env_blocked)
    return ok, detail


def scenario_wrong_firmware():
    """C: fault-inject a wrong golden AT+CGMR string; the real module
    answers with the correct one, so the identity case must fail."""
    import cases_l3_hil
    original = cases_l3_hil.CGMR_GOLDEN
    cases_l3_hil.CGMR_GOLDEN = "+CGMR: F9D_A_V0101-V1.7.0_appV99"
    try:
        import run_autotest
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = run_autotest.main(
                ["--level", "full", "--report", str(OUT_BASE / "wrong-firmware")])
        out = buffer.getvalue()
    finally:
        cases_l3_hil.CGMR_GOLDEN = original
    identity_lines = [ln for ln in out.splitlines()
                      if ln.startswith("[L3] hil_at_identity")]
    identity_failed = any(" fail " in ln for ln in identity_lines)
    ok = code == 3 and identity_failed
    detail = "exit=%d, hil_at_identity failed=%s" % (code, identity_failed)
    return ok, detail


SCENARIOS = [
    ("A port held by another app", "env_error, exit 2", scenario_port_held),
    ("B module unplugged", "env_error, exit 2", scenario_unplugged),
    ("C wrong firmware (injected)", "test_fail, exit 3", scenario_wrong_firmware),
]


def main():
    print("== failure-classification verification (plan 6.4) ==")
    all_ok = True
    for name, expect, fn in SCENARIOS:
        print("[run] %s ..." % name)
        try:
            ok, detail = fn()
        except Exception as exc:  # a broken harness is not a classification
            ok, detail = False, "harness exception: %r" % (exc,)
        all_ok = all_ok and ok
        print("      %-6s %s (%s)" % ("PASS" if ok else "FAIL", detail, expect))
    print("== %s ==" % ("all scenarios behaved as designed" if all_ok
                        else "SOME SCENARIOS FAILED"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
