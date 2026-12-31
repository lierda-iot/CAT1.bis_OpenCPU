"""Regression coverage for per-claim evidence and strict delivery."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_claims
import delivery_contract as contract
import evidence

CARD = """# 产品需求卡：计数卡

## Q1 用户一开机看到什么
屏幕显示计数卡。
## Q2 用户怎么操作
点按卡片切换数字。
## Q3 关电再开要记住什么
什么都不记。
## Q4 出错时用户看到什么
显示暂不可用。
## Q5 用什么素材
不需要素材。
## Q6 我怎么判断这次做对了
- 看到计数卡显示数字一。
- 看到点按后数字变化为二。
## 明确不做
不做网络，不做音频。
"""


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.card = self.root / "intent.md"
        self.card.write_text(CARD, encoding="utf-8")
        self.intent = contract.normalize_intent(self.card, self.root)
        self.document = contract.make_contract(self.intent)
        self.log = self.root / "output.log"
        self.log.write_text("actually observed", encoding="utf-8")

    def record(self, kind="manual", check="manual", ids=("AC-001", "AC-002")):
        result = {"schema": evidence.SCHEMA, "id": "observation-1", "run_id": "round-1",
                  "executor": "wish.py", "kind": kind, "check": check,
                  "intent_sha256": self.intent["source"]["sha256"],
                  "started_at": "2026-11-26T08:00:00+00:00",
                  "finished_at": "2026-11-26T08:00:01+00:00",
                  "acceptance_ids": list(ids), "status": "PASS", "exit_code": 0,
                  "argv": ["python", "fixture.py"],
                  "artifacts": [evidence.artifact(self.log, self.root)],
                  "observation": {"action": "tap the card", "method": "human observation",
                                  "observed_at": "2026-11-26T08:00:01+00:00",
                                  "firmware_sha256": "a" * 64}}
        return result

    def evaluate(self, records):
        return contract.evaluate(self.document, records, "round-1", self.root)

    def test_complete_manual_observations(self):
        self.assertTrue(self.evaluate([self.record()])["complete"])

    def test_unknown_without_evidence_cannot_complete(self):
        record = self.record()
        record.update(status="UNKNOWN", artifacts=[], exit_code=None)
        result = self.evaluate([record])
        self.assertFalse(result["complete"])
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual({item["status"] for item in result["requirements"]}, {"UNKNOWN"})
        self.assertEqual(len(result["gaps"]), 2)

    def test_all_status_pairs_aggregate_without_default_pass(self):
        priority = ("BLOCKED", "FAIL", "UNKNOWN", "NOT RUN", "NOT APPLICABLE", "PASS")
        self.assertEqual(set(priority), evidence.STATUSES)
        for first_status in priority:
            for second_status in priority:
                with self.subTest(first=first_status, second=second_status):
                    first, second = self.record(), self.record()
                    first.update(id="first", status=first_status)
                    second.update(id="second", status=second_status)
                    expected = next(status for status in priority
                                    if status in {first_status, second_status})
                    for records in ([first, second], [second, first]):
                        result = self.evaluate(records)
                        self.assertEqual({item["status"] for item in result["requirements"]},
                                         {expected})
                        self.assertEqual(result["complete"], expected == "PASS")
                        self.assertEqual(result["exit_code"],
                                         2 if expected in {"BLOCKED", "NOT APPLICABLE"}
                                         else 0 if expected == "PASS" else 1)

    def test_new_status_needs_explicit_aggregation_policy(self):
        record = self.record()
        record["status"] = "NEW STATUS"
        with mock.patch.object(evidence, "STATUSES", evidence.STATUSES | {"NEW STATUS"}):
            with self.assertRaises(contract.ContractError):
                self.evaluate([record])

    def test_wrapped_acceptance_is_one_sentence(self):
        self.card.write_text(CARD.replace("- 看到计数卡显示数字一。", "- 看到计数卡显示数字一，\n  并与请求的颜色一致。"), encoding="utf-8")
        intent = contract.normalize_intent(self.card, self.root)
        self.assertEqual(len(intent["acceptance"]), 2)
        self.assertIn("并与请求", intent["acceptance"][0]["text"])

    def test_absent_evidence_is_incomplete(self):
        result = self.evaluate([])
        self.assertFalse(result["complete"])
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(len(result["gaps"]), 2)

    def test_each_sentence_must_have_coverage(self):
        self.document["requirements"].pop()
        with self.assertRaises(contract.ContractError):
            contract.validate_contract(self.document, self.root)

    def test_missing_or_empty_required_set_rejected(self):
        for value in (None, []):
            self.document["requirements"] = value
            with self.assertRaises(contract.ContractError):
                self.evaluate([])

    def test_core_cannot_be_optional(self):
        self.document["requirements"][0]["required"] = False
        with self.assertRaises(contract.ContractError):
            self.evaluate([])

    def test_unknown_acceptance_rejected(self):
        self.document["requirements"][0]["acceptance_id"] = "invented"
        with self.assertRaises(contract.ContractError):
            self.evaluate([])

    def test_source_edit_invalidates_contract(self):
        self.card.write_text(CARD + "\nchanged\n", encoding="utf-8")
        with self.assertRaises(contract.ContractError):
            self.evaluate([])

    def test_record_from_another_run_rejected(self):
        record = self.record()
        record["run_id"] = "old-round"
        with self.assertRaises(contract.ContractError):
            self.evaluate([record])

    def test_record_for_another_intent_rejected(self):
        record = self.record()
        record["intent_sha256"] = "b" * 64
        with self.assertRaises(contract.ContractError):
            self.evaluate([record])

    def test_evidence_mutation_rejected(self):
        record = self.record()
        self.log.write_text("tampered", encoding="utf-8")
        with self.assertRaises(contract.ContractError):
            self.evaluate([record])

    def test_machine_pass_needs_zero_exit(self):
        record = self.record("host", "host")
        record["exit_code"] = None
        with self.assertRaises(evidence.EvidenceError):
            evidence.validate_record(record, self.root)

    def test_manual_pass_needs_action_time_method_and_firmware(self):
        for field in ("action", "observed_at", "method", "firmware_sha256"):
            record = self.record()
            del record["observation"][field]
            with self.assertRaises(evidence.EvidenceError):
                evidence.validate_record(record, self.root)

    def test_wrong_kind_cannot_cover_acceptance(self):
        self.assertFalse(self.evaluate([self.record("build", "build")])["complete"])

    def test_requested_checks_are_added_and_not_waived(self):
        result = contract.evaluate(self.document, [self.record()], "round-1", self.root,
                                   requested=("at", "golden"))
        self.assertEqual(result["gaps"], ["requested-at", "requested-golden"])

    def test_not_applicable_core_is_blocked(self):
        record = self.record()
        record["status"] = "NOT APPLICABLE"
        self.assertEqual(self.evaluate([record])["exit_code"], 2)

    def test_device_needs_current_firmware_binding(self):
        for item in self.document["requirements"]:
            item.update(kind="device", check="at")
        record = self.record("device", "at")
        self.assertEqual(self.evaluate([record])["exit_code"], 2)
        record.update(device_binding="flash_verified_this_run", package_sha256="c" * 64)
        record["device_id"] = "usb-" + "a" * 64
        self.assertEqual(self.evaluate([record])["exit_code"], 0)

    def test_ledger_requires_separate_kinds(self):
        record = self.record("build", "build")
        evidence.atomic_json(self.root / "receipt.json", record)
        text = ("# 状态卡：测试\n## 证据在哪\n"
                "- Run: round-1\n- Intent: " + self.intent["source"]["sha256"] +
                "\n- 执行：receipt.json#observation-1\n## 四行体检\n"
                "- Build: PASS\n- Host tests: NOT RUN\n- Device tests: PASS\n")
        with mock.patch.object(check_claims.spec, "ROOT", self.root):
            results = check_claims.verify_status(text)
        self.assertTrue(any(status == "PASS" and "Build" in detail for _, status, detail in results))
        self.assertTrue(any(status == "FAIL" and "Device tests" in detail for _, status, detail in results))

    def test_ledger_refuses_another_round(self):
        record = self.record("host", "host")
        evidence.atomic_json(self.root / "receipt.json", record)
        with mock.patch.object(check_claims.spec, "ROOT", self.root):
            records, errors = check_claims.read_references([("执行", "receipt.json#observation-1")],
                                                          "other-round", self.intent["source"]["sha256"])
        self.assertEqual(records, [])
        self.assertTrue(errors)

    def test_ledger_does_not_execute_command_bullets(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("must not execute")):
            results = check_claims.verify_status("# 状态卡\n## 证据在哪\n"
                         "- 命令：python .agents/tools/gates/check_all.py -> ALL_GATES_PASS\n"
                         "## 四行体检\n- Device tests: PASS\n")
        self.assertTrue(any(status == "FAIL" for _, status, _ in results))

    def test_actual_child_exit_recorded(self):
        record = evidence.run_check([sys.executable, "-c", "print('fixture executed')"],
                     self.log, run_id="round-1", intent_sha256=self.intent["source"]["sha256"],
                     check="host", kind="host", root=self.root)
        self.assertEqual(record["exit_code"], 0)
        self.assertEqual(record["status"], "PASS")
        self.assertIn("fixture executed", self.log.read_text(encoding="utf-8"))

    def test_path_escape_rejected(self):
        record = self.record()
        record["artifacts"][0]["path"] = "../output.log"
        with self.assertRaises(contract.ContractError):
            self.evaluate([record])

    def test_current_vibe_path_allowed_and_old_path_refused(self):
        self.assertTrue(check_claims.script_allowed("python tools/flashtools/flash_cli/vibe.py")[0])
        self.assertFalse(check_claims.script_allowed("python tools/vibe.py")[0])

    def test_host_checks_cannot_replace_product_acceptance(self):
        for item in self.document["requirements"]:
            item.update(kind="host", check="host")
        with self.assertRaises(contract.ContractError):
            self.evaluate([self.record("host", "host")])

    def test_different_firmware_observations_cannot_be_merged(self):
        first, second = self.record(ids=("AC-001",)), self.record(ids=("AC-002",))
        second["id"] = "observation-2"
        second["observation"]["firmware_sha256"] = "b" * 64
        with self.assertRaises(contract.ContractError):
            self.evaluate([first, second])

    def test_malformed_observation_is_controlled_error(self):
        for value in (None, [], "untyped"):
            record = self.record()
            record["observation"] = value
            with self.assertRaises(evidence.EvidenceError):
                evidence.validate_record(record, self.root)

    def test_malformed_check_is_controlled_error(self):
        self.document["requirements"][0]["check"] = []
        with self.assertRaises(contract.ContractError):
            self.evaluate([])

    def test_acceptance_ledger_rejects_unbound_device(self):
        record = self.record("device", "at", ids=("A1",))
        evidence.atomic_json(self.root / "receipt.json", record)
        text = ("# 用户验收单\n- Run: round-1\n- Intent: " + self.intent["source"]["sha256"] +
                "\n## 1 看得见\n- [x] 看到计数卡\n- 证据：receipt.json#observation-1\n")
        with mock.patch.object(check_claims.spec, "ROOT", self.root):
            results = check_claims.verify_acceptance(text)
        self.assertTrue(any(status == "FAIL" for _, status, _ in results))

    def test_execution_times_need_timezones(self):
        record = self.record()
        record["started_at"] = "2026-11-26T08:00:00"
        record["finished_at"] = "2026-11-26T08:00:01"
        with self.assertRaises(evidence.EvidenceError):
            evidence.validate_record(record, self.root)

    def observation(self):
        return {"schema": "lsdk-manual-observation/1", "run_id": "round-1",
                "acceptance_ids": ["AC-001", "AC-002"], "status": "PASS",
                "action": "tap the card", "method": "human observation",
                "observed_at": "2026-11-26T08:00:02+00:00",
                "firmware_sha256": "c" * 64, "device_id": "usb-" + "a" * 64,
                "files": ["output.log"]}

    def device_receipt(self):
        flash = self.record("device", "flash", ids=())
        flash.update(device_binding="flash_verified_this_run", package_sha256="c" * 64,
                     device_id="usb-" + "a" * 64)
        return {"records": [flash]}

    def test_manual_receipt_is_explicitly_labeled_and_bound(self):
        record = contract.observe(self.document, self.observation(), self.device_receipt(), self.root)
        self.assertEqual(record["kind"], "manual")
        self.assertIsNone(record["exit_code"])
        self.assertTrue(self.evaluate([record])["complete"])

    def test_manual_receipt_preserves_a_valid_variant_id(self):
        observation = self.observation()
        observation["variant_id"] = "board-v02"
        record = contract.observe(self.document, observation, self.device_receipt(), self.root)
        self.assertEqual(record["variant_id"], "board-v02")
        observation["variant_id"] = "../escape"
        with self.assertRaisesRegex(contract.ContractError, "variant_id"):
            contract.observe(self.document, observation, self.device_receipt(), self.root)

    def test_observation_cannot_claim_another_package(self):
        observation = self.observation()
        observation["firmware_sha256"] = "d" * 64
        with self.assertRaises(contract.ContractError):
            contract.observe(self.document, observation, self.device_receipt(), self.root)

    def test_observation_requires_verified_device_installation(self):
        with self.assertRaises(contract.ContractError):
            contract.observe(self.document, self.observation(), {"records": []}, self.root)

    def test_observation_before_installation_rejected(self):
        observation = self.observation()
        observation["observed_at"] = "2026-11-26T07:59:00+00:00"
        with self.assertRaises(contract.ContractError):
            contract.observe(self.document, observation, self.device_receipt(), self.root)

    def test_acceptance_ledger_rejects_mixed_firmware(self):
        first = self.record("device", "at", ids=("A1",))
        second = self.record("device", "at", ids=("A2",))
        first.update(device_binding="flash_verified_this_run", device_id="usb-" + "a" * 64, package_sha256="c" * 64)
        second.update(id="second", device_binding="flash_verified_this_run", device_id="usb-" + "b" * 64, package_sha256="d" * 64)
        evidence.atomic_json(self.root / "receipt.json", {"records": [first, second]})
        text = ("# 用户验收单\n- Run: round-1\n- Intent: " + self.intent["source"]["sha256"] +
                "\n## 1 看得见\n- [x] 看到卡片\n- 证据：receipt.json#observation-1\n"
                "## 2 按得动\n- [x] 看到数字变化\n- 证据：receipt.json#second\n")
        with mock.patch.object(check_claims.spec, "ROOT", self.root):
            results = check_claims.verify_acceptance(text)
        self.assertTrue(any(status == "FAIL" and "不同固件" in detail for _, status, detail in results))


if __name__ == "__main__":
    unittest.main(verbosity=2)
