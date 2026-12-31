#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Simulator evidence in the claim ledger.

A simulator PASS is a pixel claim from the host.  It may back `Host tests` and a
golden/visual delivery requirement; it can never back `Device tests` or a device
requirement.  The judge receipt must itself satisfy the execution-record schema.

Run with: python .agents/tools/product/tests/test_sim_receipts.py
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_claims
import delivery_contract as contract
import evidence
import expert_flow
sys.path.insert(0, str(ROOT / "examples" / "L_CT4IT02_1698W" / "sim" / "tools"))


def load_judge():
    spec = importlib.util.spec_from_file_location(
        "sim_judge_test", ROOT / "examples" / "L_CT4IT02_1698W" / "sim" / "tools" / "judge.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class JudgeReceiptTests(unittest.TestCase):
    def test_build_receipt_is_a_valid_sim_record(self):
        judge_mod = load_judge()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sim = root / "examples/L_CT4IT02_1698W/demo/src/demo_x/artifacts/sim"
            sim.mkdir(parents=True)
            (sim / "idle.ppm").write_bytes(b"P6\n1 1\n255\n\x01\x02\x03")
            (sim / "idle.tree.txt").write_text('TREE 1 label 0 0 1 1 - "X"\n', encoding="utf-8")
            original = (judge_mod.ROOT, judge_mod.DEMO_SRC)
            judge_mod.ROOT = root
            judge_mod.DEMO_SRC = root / "examples/L_CT4IT02_1698W/demo/src"
            try:
                record = judge_mod.build_judge_receipt(
                    "demo_x", {"ok": True, "failed": 0, "states": [{"state": "idle"}]},
                    ["judge.py", "--page", "x"])
            finally:
                judge_mod.ROOT, judge_mod.DEMO_SRC = original
            self.assertIsNotNone(record)
            evidence.validate_record(record, root=root)
            self.assertEqual(record["executor"], "judge.py")
            self.assertEqual(record["kind"], "sim")

    def test_expert_flow_consumes_native_judge_receipt(self):
        judge_mod = load_judge()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sim = root / "examples/L_CT4IT02_1698W/demo/src/demo_x/artifacts/sim"
            sim.mkdir(parents=True)
            (sim / "idle.ppm").write_bytes(b"P6\n1 1\n255\n\x01\x02\x03")
            original = (judge_mod.ROOT, judge_mod.DEMO_SRC)
            judge_mod.ROOT = root
            judge_mod.DEMO_SRC = root / "examples/L_CT4IT02_1698W/demo/src"
            try:
                record = judge_mod.build_judge_receipt(
                    "demo_x", {"ok": True, "failed": 0, "states": [{"state": "idle"}]},
                    ["judge.py", "--page", "demo_x"])
            finally:
                judge_mod.ROOT, judge_mod.DEMO_SRC = original
            receipt = root / "out/records/sim/demo_x/judge-receipt.json"
            evidence.write_record(record, receipt, root=root)
            built = {"recorded_at": "2000-01-01T00:00:00+00:00"}
            proof = expert_flow._verified_sim_receipt(root, receipt, built)
            self.assertEqual(proof["executor"], "judge.py")
            self.assertEqual(proof["record_id"], record["id"])
            self.assertEqual(proof["frame_sha256"], record["frame"]["sha256"])

    def test_failed_verdict_is_a_fail_record(self):
        judge_mod = load_judge()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sim = root / "examples/L_CT4IT02_1698W/demo/src/demo_x/artifacts/sim"
            sim.mkdir(parents=True)
            (sim / "idle.ppm").write_bytes(b"P6\n1 1\n255\n\x01\x02\x03")
            original = (judge_mod.ROOT, judge_mod.DEMO_SRC)
            judge_mod.ROOT = root
            judge_mod.DEMO_SRC = root / "examples/L_CT4IT02_1698W/demo/src"
            try:
                record = judge_mod.build_judge_receipt(
                    "demo_x", {"ok": False, "failed": 2, "states": [{"state": "idle"}]},
                    ["judge.py", "--page", "x"])
            finally:
                judge_mod.ROOT, judge_mod.DEMO_SRC = original
        self.assertEqual(record["status"], "FAIL")
        self.assertEqual(record["exit_code"], 1)


CARD = """# 产品需求卡：测试

## Q1 用户一开机看到什么
屏幕显示计数。
## Q2 用户怎么操作
点按。
## Q3 关电再开要记住什么
不记。
## Q4 出错时用户看到什么
显示无。
## Q5 用什么素材
不需要。
## Q6 我怎么判断这次做对了
- 看到计数一。
- 看到计数二。
## 明确不做
不做网络。
"""


class ContractSimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        card = self.root / "intent.md"
        card.write_text(CARD, encoding="utf-8")
        self.intent = contract.normalize_intent(card, self.root)
        log = self.root / "log.txt"
        log.write_text("sim pass\n", encoding="utf-8")
        self.artifact = evidence.artifact(log, self.root)

    def make_contract(self, kind, check):
        requirements = [
            {"id": "r%d" % (i + 1), "acceptance_id": "AC-%03d" % (i + 1),
             "required": True, "kind": kind, "check": check,
             "applicability": "test requirement"}
            for i in range(2)
        ]
        return contract.make_contract(self.intent, requirements)

    def sim_record(self, check, ids):
        return {
            "schema": evidence.SCHEMA, "id": "sim-1", "run_id": "round-1",
            "executor": "judge.py", "kind": "sim", "check": check,
            "intent_sha256": self.intent["source"]["sha256"],
            "started_at": "2026-12-16T08:00:00+00:00",
            "finished_at": "2026-12-16T08:00:01+00:00", "elapsed_s": 1.0,
            "status": "PASS", "exit_code": 0, "argv": ["judge.py"],
            "acceptance_ids": list(ids),
            "frame": {"w": 1, "h": 1, "sha256": "a" * 64,
                      "id": "frame:aaaaaaaaaaaa", "frames": 1},
            "artifacts": [self.artifact],
        }

    def test_sim_backs_a_golden_visual_requirement(self):
        document = self.make_contract("visual", "golden")
        result = contract.evaluate(document, [self.sim_record("golden", ("AC-001", "AC-002"))],
                                   "round-1", self.root)
        self.assertTrue(result["complete"], result)

    def test_sim_cannot_back_a_device_requirement(self):
        document = self.make_contract("device", "boot")
        result = contract.evaluate(document, [self.sim_record("boot", ("AC-001", "AC-002"))],
                                   "round-1", self.root)
        self.assertFalse(result["complete"], result)


class ClaimsSimTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=str(ROOT / "out"), prefix="sim-claims-"))
        self.addCleanup(self._cleanup)
        frame = self.folder / "frame.ppm"
        frame.write_bytes(b"P6\n1 1\n255\n\x01\x02\x03")
        self.intent = "b" * 64
        self.run_id = "round-1"
        self.record = {
            "schema": evidence.SCHEMA, "id": "judge-demo_x-1", "executor": "judge.py",
            "run_id": self.run_id, "kind": "sim", "check": "judge-frame",
            "acceptance_ids": [], "intent_sha256": self.intent,
            "started_at": "2026-12-16T08:00:00+00:00",
            "finished_at": "2026-12-16T08:00:01+00:00", "elapsed_s": 1.0,
            "status": "PASS", "exit_code": 0, "argv": ["judge.py"],
            "frame": {"w": 1, "h": 1, "sha256": "c" * 64,
                      "id": "frame:cccccccccccc", "frames": 1},
            "artifacts": [evidence.artifact(frame, ROOT)],
        }
        self.receipt = self.folder / "judge-receipt.json"
        evidence.write_record(self.record, self.receipt, root=ROOT)

    def _cleanup(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def _card(self, host, device):
        rel = evidence.relative(self.receipt, ROOT)
        return ("# 状态卡：sim 自检\n\n## 这次做完了什么\n\n做完了。\n\n"
                "## 证据在哪\n\n- 执行：%s#%s\n- Run: %s\n- Intent: %s\n\n"
                "## 下一步要你做什么\n\n1. 按一下按键。\n\n"
                "## 风险与未验证\n\n- 无。\n\n"
                "## 四行体检\n\n- Build: NOT RUN\n- Host tests: %s\n"
                "- Device tests: %s\n- Unverified: 无\n"
                % (rel, self.record["id"], self.run_id, self.intent, host, device))

    def test_sim_pass_backs_host_tests(self):
        items = check_claims.verify_status(self._card("PASS", "NOT RUN"))
        self.assertTrue(any(item[1] == "PASS" and "Host tests" in item[2] for item in items), items)

    def test_sim_pass_cannot_back_device_tests(self):
        items = check_claims.verify_status(self._card("NOT RUN", "PASS"))
        self.assertTrue(any(item[1] == "FAIL" and "Device tests" in item[2] for item in items), items)


if __name__ == "__main__":
    unittest.main(verbosity=2)
