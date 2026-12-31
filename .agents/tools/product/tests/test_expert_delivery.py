#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host-only tests for internal expert delivery handoff manifests."""
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from unittest import mock

PRODUCT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT))
import evidence
import expert_delivery
import expert_flow
import board_profiles


class ExpertDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        for relative in board_profiles.referenced_sources(expert_flow.ROOT):
            source = expert_flow.ROOT / relative
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        (self.root / "LICENSE").write_text("Internal SDK license fixture\n", encoding="utf-8")
        self.source = self.root / "src" / "main.c"
        self.source.parent.mkdir(parents=True)
        self.source.write_text("int main(void) { return 0; }\n", encoding="utf-8")
        self.spec = self.root / "spec.md"
        self.spec.write_text("# Display one progress value\n", encoding="utf-8")
        expert_flow.start(self.root, "delivery-demo", "Delivery Demo")
        expert_flow.select_board(self.root, "delivery-demo", "L_CT4IT02_1698W_V01")
        expert_flow.set_inputs(self.root, "delivery-demo", "code", [self.source])
        expert_flow.confirm_spec(self.root, "delivery-demo", self.spec)
        self.bundle_dir = self.root / "out/bundles/delivery-build"
        self.bundle_dir.mkdir(parents=True)
        self.package = self.bundle_dir / "firmware.binpkg"
        self.package.write_bytes(b"signed-off package fixture")
        self.bundle_manifest = self.bundle_dir / "bundle.json"
        self.bundle_manifest.write_text("fixture manifest\n", encoding="utf-8")
        (self.bundle_dir / "inputs.json").write_text('{"run_id":"delivery-build"}\n', encoding="utf-8")
        self.bundle_result = {
            "certified": True, "identity_known": True, "identity_status": "known",
            "device_identity": "identity_unknown", "run_id": "delivery-build",
            "manifest_path": "out/bundles/delivery-build/bundle.json",
            "manifest_sha256": evidence.digest(self.bundle_manifest),
            "package": {"path": "out/bundles/delivery-build/firmware.binpkg",
                        "sha256": evidence.digest(self.package), "size": self.package.stat().st_size},
        }
        self.verifier = mock.patch.object(expert_flow.artifact_bundle, "verify_bundle",
                                          return_value=self.bundle_result)
        self.verifier.start()
        self.addCleanup(self.verifier.stop)

        expert_flow.record_phase(self.root, "delivery-demo", "build", "PASS", "firmware",
                                 build_id="delivery-build", build_kind="product",
                                 artifact_bundle_path="out/bundles/delivery-build")
        report = self.root / "review.txt"
        report.write_text("Reviewed the fixture source.\n", encoding="utf-8")
        expert_flow.record_phase(self.root, "delivery-demo", "review", "PASS", "reviewer",
                                 report=report, executor="review-agent")

        self.sim_record_path = self.root / "out/sim/receipt.json"
        self.sim_record_path.parent.mkdir(parents=True)
        frame = self.root / "out/sim/frame.ppm"
        frame.write_bytes(b"P6\n1 1\n255\n\x01\x02\x03")
        now = datetime.now(timezone.utc)
        sim_record = {"schema": evidence.SCHEMA, "id": "delivery-sim-record",
                      "executor": "run.py", "run_id": "delivery-sim-run", "kind": "sim",
                      "check": "demo-frame", "status": "PASS", "intent_sha256": "a" * 64,
                      "acceptance_ids": ["AC-001"], "exit_code": 0,
                      "argv": ["python", "sim/tools/run.py", "--check"],
                      "started_at": now.isoformat(), "finished_at": (now + timedelta(seconds=1)).isoformat(),
                      "frame": {"w": 1, "h": 1, "sha256": "b" * 64, "id": "frame:bbbbbbbbbbbb", "frames": 1},
                      "artifacts": [evidence.artifact(frame, self.root, "capture")]}
        evidence.write_record(sim_record, self.sim_record_path, self.root)
        expert_flow.record_phase(self.root, "delivery-demo", "sim", "PASS", "testing",
                                 sim_receipt=self.sim_record_path.relative_to(self.root).as_posix())

        vibe_log = self.root / "out/device/at.log"
        vibe_log.parent.mkdir(parents=True)
        vibe_log.write_text("ATI: expected device\n", encoding="utf-8")
        package_sha = self.bundle_result["package"]["sha256"]
        started = datetime.now(timezone.utc)
        device_record = {"schema": evidence.SCHEMA, "id": "delivery-at-record",
                         "executor": "vibe.py", "run_id": "delivery-vibe-run", "kind": "device",
                         "check": "at", "status": "PASS", "intent_sha256": "c" * 64,
                         "acceptance_ids": ["AC-001"], "exit_code": 0,
                         "argv": ["python", "tools/flashtools/flash_cli/vibe.py", "package.binpkg"],
                         "started_at": started.isoformat(), "finished_at": (started + timedelta(seconds=1)).isoformat(),
                         "package_sha256": package_sha, "device_binding": "flash_verified_this_run",
                         "device_id": "usb-" + "d" * 64,
                         "artifacts": [evidence.artifact(vibe_log, self.root)]}
        vibe_receipt = {"tool": "vibe.py", "verdict": "PASS", "exit_code": 0,
                        "delivery_complete": True, "coverage": {"complete": True},
                        "run_id": device_record["run_id"], "intent_sha256": device_record["intent_sha256"],
                        "package_sha256": package_sha, "records": [device_record]}
        self.vibe_path = self.root / "out/device/verdict.json"
        self.vibe_path.write_text(json.dumps(vibe_receipt), encoding="utf-8")
        expert_flow.record_phase(self.root, "delivery-demo", "device", "PASS", "testing",
                                 vibe_receipt=self.vibe_path.relative_to(self.root).as_posix())

    def test_manifest_and_page_pin_internal_evidence_and_block_public_release(self):
        manual = self.root / "docs" / "manual.md"
        manual.parent.mkdir()
        manual.write_text("Operation guide fixture\n", encoding="utf-8")
        result = expert_delivery.write(self.root, "delivery-demo", manuals=[manual])
        self.assertFalse(result["release_eligible"])
        manifest_path = self.root / result["manifest"]["path"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "lsdk-expert-delivery/1")
        self.assertEqual(manifest["sign_off"]["status"], "signed_off")
        self.assertEqual(manifest["build"]["package_sha256"], self.bundle_result["package"]["sha256"])
        self.assertEqual(manifest["licensing"]["third_party_review"], "not_assessed")
        self.assertFalse(manifest["licensing"]["release_eligible"])
        self.assertTrue(any(item["path"] == "LICENSE" for item in manifest["artifacts"]))
        self.assertTrue(any(item["path"] == "src/main.c" for item in manifest["source_files"]))
        self.assertEqual(manifest["manuals"][0]["path"], "docs/manual.md")
        page = (self.root / result["page"]["path"]).read_text(encoding="utf-8")
        self.assertIn("NOT ASSESSED / NOT ELIGIBLE", page)
        self.assertIn("expert_delivery.py --check", page)
        self.assertIn("local_handoff_only", manifest["publication"])
        checked = expert_delivery.validate_manifest(self.root, manifest_path)
        self.assertTrue(checked["ok"])
        manual.write_text("Updated operation guide\n", encoding="utf-8")
        with self.assertRaisesRegex(expert_delivery.DeliveryError, "evidence changed"):
            expert_delivery.validate_manifest(self.root, manifest_path)

    def test_unverified_or_stale_runs_cannot_generate_delivery_manifest(self):
        expert_flow.record_phase(self.root, "delivery-demo", "device", "FAIL", "testing")
        with self.assertRaisesRegex(expert_delivery.DeliveryError, "signed_off"):
            expert_delivery.build_manifest(self.root, "delivery-demo")


if __name__ == "__main__":
    unittest.main(verbosity=2)
