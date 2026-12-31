"""The L3 launcher can be checked without an attached module."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cases_l3_hil as hil


def result(code, output=b""):
    return subprocess.CompletedProcess([], code, stdout=output)


class HilFlashRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        pkg = root / "input.binpkg"
        pkg.touch()
        self.ctx = SimpleNamespace(
            with_burn=True, l3_env_error="", at_port="COM10",
            evidence_dir=root, pkg=str(pkg), evidence={})

    def test_one_recovery_only_after_probe_failure(self):
        with patch.object(hil, "_run_helper", side_effect=[
            result(hil.FLASH_EXIT_PROBE, b"probe failed"),
            result(0, b"Burnbatch OK: images burned\nrunning sysreset\n"),
        ]) as run, patch.object(hil, "_list_burn_ports", return_value=([], ["COM14"])), \
                patch.object(hil.common, "find_port", return_value="COM15"):
            self.assertEqual(hil.case_burn_full(self.ctx)[0], hil.PASS)
        self.assertEqual(run.call_count, 2)
        initial, recovery = [call.args[0] for call in run.call_args_list]
        for argv in (initial, recovery):
            self.assertEqual(Path(argv[1]).name, "flash.py")
            self.assertNotIn("--erase", argv)
            self.assertEqual(argv[argv.index("--retry") + 1], "0")
        self.assertNotIn("--resume-qdl", initial)
        self.assertIn("--resume-qdl", recovery)
        self.assertEqual(recovery[recovery.index("--port") + 1], "COM14")
        self.assertEqual(self.ctx.at_port, "COM15")

    def test_write_failure_never_retries(self):
        with patch.object(hil, "_run_helper", return_value=result(5)) as run, \
                patch.object(hil, "_list_burn_ports") as ports:
            self.assertEqual(hil.case_burn_full(self.ctx)[0], hil.ERROR)
        run.assert_called_once()
        ports.assert_not_called()

    def test_ambiguous_qdl_ports_do_not_trigger_recovery(self):
        with patch.object(hil, "_run_helper", return_value=result(hil.FLASH_EXIT_PROBE)) as run, \
                patch.object(hil, "_list_burn_ports", return_value=([], ["COM14", "COM15"])):
            self.assertEqual(hil.case_burn_full(self.ctx)[0], hil.ERROR)
        run.assert_called_once()

    def test_flash_remains_disabled_by_default(self):
        self.ctx.with_burn = False
        with patch.object(hil, "_run_helper") as run:
            self.assertEqual(hil.case_burn_full(self.ctx)[0], hil.SKIP)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
