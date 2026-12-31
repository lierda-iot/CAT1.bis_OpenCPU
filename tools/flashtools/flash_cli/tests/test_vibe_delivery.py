"""Strict-mode integration tests use simulated helpers and never touch a port."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / ".agents" / "tools" / "product" / "tests"))
import vibe
sys.path.insert(0, str(vibe.REPO_ROOT / ".agents" / "tools" / "product" / "tests"))
from test_delivery_contract import CARD
import delivery_contract
import evidence


class StrictLoopTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "intent.md").write_text(CARD, encoding="utf-8")
        intent = delivery_contract.normalize_intent("intent.md", self.root)
        self.contract = delivery_contract.make_contract(intent)
        for requirement in self.contract["requirements"]:
            requirement.update(kind="device", check="at")
        evidence.atomic_json(self.root / "contract.json", self.contract)
        self.package = self.root / "firmware.binpkg"
        self.package.write_bytes(b"simulated firmware")
        self.spec = self.root / "identity.json"
        evidence.atomic_json(self.spec, {"checks": [{"command": "ATI", "expect": ["Lierda"]}]})
        self.boot = "[boot] fixture ready\n"
        self.at_exit = 0
        self.golden_output = "GOLDEN PASS (1 compared, 0 skipped)"
        self.boot_hook = None
        self.at_hook = None
        self.device = "usb-" + "a" * 64

    def helper(self, argv, timeout, log_path=None):
        if "capture_log.py" in argv[1]:
            if self.boot_hook:
                self.boot_hook()
            code, output = 0, self.boot
        elif "at_check.py" in argv[1]:
            if self.at_hook:
                self.at_hook()
            code, output = self.at_exit, "[at_check] fixture assertion executed\n"
        elif "check_shot_golden.py" in argv[1]:
            code, output = 0, self.golden_output
        else:
            code, output = 0, "fixture flash + live post-check\n"
        if log_path:
            log_path.write_text(output, encoding="utf-8")
        return code, output, 0.001

    def run_loop(self, extra=(), strict=True, package=True):
        argv = ([str(self.package)] if package else []) + ["--spec", str(self.spec),
                "--out", str(self.root / "evidence"), "--run-id", "fixture-run"]
        if strict:
            argv += ["--delivery-contract", str(self.root / "contract.json")]
        with mock.patch.object(vibe, "REPO_ROOT", self.root), \
                mock.patch.object(vibe, "_find_at_port", return_value=("COMx", vibe.AT_PORT_DESC)), \
                mock.patch.object(vibe, "_device_id", side_effect=lambda port: self.device), \
                mock.patch.object(vibe, "_cleanup_flash_leftovers"), \
                mock.patch.object(vibe, "_run", side_effect=self.helper), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = vibe.main(argv + list(extra))
        path = self.root / "evidence" / "verdict.json"
        return code, json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def test_strict_real_required_steps_complete(self):
        code, document = self.run_loop()
        self.assertEqual(code, 0)
        self.assertTrue(document["delivery_complete"])
        self.assertEqual([record["exit_code"] for record in document["records"]], [0, 0, 0])

    def test_missing_explicit_spec_blocked_before_flash(self):
        self.spec.unlink()
        code, document = self.run_loop()
        self.assertEqual(code, 2)
        self.assertFalse(document["delivery_complete"])
        self.assertEqual(document["records"], [])

    def test_corrupt_spec_blocked(self):
        self.spec.write_text("not json", encoding="utf-8")
        self.assertEqual(self.run_loop()[0], 2)

    def test_empty_spec_blocked(self):
        evidence.atomic_json(self.spec, {"checks": []})
        self.assertEqual(self.run_loop()[0], 2)

    def test_requested_golden_without_shots_incomplete(self):
        code, document = self.run_loop(["--golden"])
        self.assertEqual(code, 1)
        self.assertIn("requested-golden", document["coverage_gaps"])
        self.assertFalse(document["delivery_complete"])

    def test_requested_operation_not_observed_incomplete(self):
        self.contract["requirements"][1].update(kind="manual", check="manual")
        evidence.atomic_json(self.root / "contract.json", self.contract)
        code, document = self.run_loop()
        self.assertEqual(code, 1)
        self.assertIn(self.contract["requirements"][1]["id"], document["coverage_gaps"])

    def test_no_flash_cannot_certify_current_firmware(self):
        code, document = self.run_loop(["--no-flash"])
        self.assertEqual(code, 2)
        self.assertFalse(document["delivery_complete"])

    def test_applicability_cannot_waive_required_spec(self):
        evidence.atomic_json(self.spec, {"ignore_prefixes": ["[missing-feature]"],
                      "checks": [{"command": "AT+FIXTURE", "expect": ["OK"]}]})
        self.assertEqual(self.run_loop()[0], 2)

    def test_legacy_diagnostic_still_allows_skip_with_gap(self):
        code, document = self.run_loop(["--golden"], strict=False)
        self.assertEqual(code, 0)
        self.assertFalse(document["delivery_complete"])
        self.assertIn("golden", document["coverage_gaps"])

    def test_child_assertion_failure_is_one_and_exit_retained(self):
        self.at_exit = 1
        code, document = self.run_loop()
        self.assertEqual(code, 1)
        self.assertEqual(document["records"][-1]["exit_code"], 1)

    def test_child_infra_failure_is_nonzero_and_classified(self):
        self.at_exit = -2
        code, document = self.run_loop()
        self.assertEqual(code, 2)
        self.assertEqual(document["failure_class"], "infra_error")

    def test_strict_does_not_choose_latest_package(self):
        code, document = self.run_loop(package=False)
        self.assertEqual(code, 2)

    def test_empty_boot_capture_not_healthy(self):
        self.boot = ""
        self.assertEqual(self.run_loop()[0], 2)

    def test_core_cannot_be_optional(self):
        self.contract["requirements"][0]["required"] = False
        evidence.atomic_json(self.root / "contract.json", self.contract)
        self.assertEqual(self.run_loop()[0], 2)

    def test_spec_change_after_boot_cannot_create_zero_assertion_pass(self):
        self.boot_hook = lambda: evidence.atomic_json(self.spec, {"checks": []})
        code, document = self.run_loop()
        self.assertEqual(code, 2)
        self.assertFalse(document["delivery_complete"])

    def test_device_swap_after_boot_cannot_bind_to_original_device(self):
        self.boot_hook = lambda: setattr(self, "device", "usb-" + "b" * 64)
        code, document = self.run_loop()
        self.assertEqual(code, 2)
        self.assertFalse(document["delivery_complete"])
        self.assertTrue(all(record["device_binding"] == "unknown" for record in document["records"]))

    def test_wrong_selected_device_is_blocked(self):
        code, document = self.run_loop(["--device-id", "usb-" + "b" * 64])
        self.assertEqual(code, 2)
        self.assertEqual(document["records"], [])

    def test_zero_golden_comparisons_cannot_pass(self):
        self.golden_output = "GOLDEN PASS (0 compared, 1 skipped)"
        with mock.patch.object(vibe, "decode_shots", return_value=([{"file": "fixture.png"}], [])):
            code, document = self.run_loop(["--golden"])
        self.assertEqual(code, 1)
        self.assertFalse(document["delivery_complete"])

    def test_malformed_spec_assertions_are_input_error(self):
        evidence.atomic_json(self.spec, {"checks": [{"command": "ATI", "expect": None}]})
        self.assertEqual(self.run_loop()[0], 2)

    def test_cli_help_runs_without_hardware(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as result:
            vibe.main(["--help"])
        self.assertEqual(result.exception.code, 0)

    def test_spec_change_at_execution_invalidates_consumable_records(self):
        self.at_hook = lambda: evidence.atomic_json(self.spec, {"checks": []})
        code, document = self.run_loop()
        self.assertEqual(code, 2)
        self.assertTrue(all(record["status"] == "BLOCKED" for record in document["records"]))
        result = delivery_contract.evaluate(self.contract, document["records"], "fixture-run", self.root)
        self.assertFalse(result["complete"])

    def test_spec_snapshot_change_at_execution_cannot_pass(self):
        self.at_hook = lambda: evidence.atomic_json(self.root / "evidence" / "spec-input.json", {"checks": []})
        code, document = self.run_loop()
        self.assertEqual(code, 2)
        self.assertTrue(all(record["status"] == "BLOCKED" for record in document["records"]))

    def test_missing_device_identity_is_blocked(self):
        self.device = None
        code, document = self.run_loop()
        self.assertEqual(code, 2)
        self.assertFalse(document["delivery_complete"])
        self.assertEqual(document["records"], [])

    def test_successful_at_receipt_pins_executed_spec(self):
        code, document = self.run_loop()
        self.assertEqual(code, 0)
        record = next(record for record in document["records"] if record["check"] == "at")
        self.assertEqual(record["spec_sha256"], evidence.digest(self.spec))
        self.assertEqual(len([item for item in record["artifacts"] if item["role"] == "spec-input"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
