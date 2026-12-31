#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behavior tests for the three-expert state machine (.agents/tools/product/expert_flow.py).

All cases run on a temporary repository root; no build, board or network.

Run with: python .agents/tools/product/tests/test_expert_flow.py
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import board_profiles  # noqa: E402
import expert_flow as flow  # noqa: E402
import delivery_contract  # noqa: E402


class ExpertFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for relative in board_profiles.referenced_sources(flow.ROOT):
            source = flow.ROOT / relative
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        self.spec = self.root / "spec.md"
        self.spec.write_text("# Spec v1\n- feature one\n", encoding="utf-8")
        self.bundle_verifier = mock.patch.object(flow.artifact_bundle, "verify_bundle",
                                                 side_effect=self.verify_fixture_bundle)
        self.bundle_verifier.start()
        self.addCleanup(self.bundle_verifier.stop)

    def start(self, profile="thorough", slug="demo"):
        state = flow.start(self.root, slug, "Demo product", profile)
        flow.select_board(self.root, slug, "L_CT4IT02_1698W_V01")
        return state

    def confirm(self, text="# Spec v1\n- feature one\n", slug="demo"):
        self.spec.write_text(text, encoding="utf-8")
        return flow.confirm_spec(self.root, slug, self.spec)

    def make_bundle(self, build_id):
        directory = self.root / "out" / "fixture-bundles" / build_id
        directory.mkdir(parents=True, exist_ok=True)
        package = directory / "firmware.binpkg"
        package.write_bytes(("package:" + build_id).encode("ascii"))
        package_path = package.relative_to(self.root).as_posix()
        manifest = directory / "bundle.json"
        manifest.write_text(json.dumps({"run_id": build_id, "package_path": package_path,
                                        "package_sha256": flow._sha_file(package),
                                        "package_size": package.stat().st_size}), encoding="utf-8")
        return directory.relative_to(self.root).as_posix()

    def verify_fixture_bundle(self, bundle_path, root):
        directory = Path(bundle_path)
        if not directory.is_absolute():
            directory = Path(root) / directory
        if directory.is_file():
            directory = directory.parent
        manifest_path = directory / "bundle.json"
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
        package_path = Path(root) / document["package_path"]
        valid = (package_path.is_file() and flow._sha_file(package_path) == document["package_sha256"] and
                 package_path.stat().st_size == document["package_size"])
        return {"certified": valid, "identity_known": valid,
                "identity_status": "known" if valid else "identity_unknown",
                "device_identity": "identity_unknown", "run_id": document["run_id"],
                "manifest_path": manifest_path.relative_to(Path(root)).as_posix(),
                "manifest_sha256": flow._sha_file(manifest_path),
                "package": {"path": document["package_path"], "sha256": document["package_sha256"],
                            "size": document["package_size"]}}

    def build(self, build_id="B1", status="PASS", slug="demo", build_kind="product", executor=None):
        bundle = self.make_bundle(build_id) if status == "PASS" and build_kind == "product" else None
        return flow.record_phase(self.root, slug, "build", status, "firmware",
                                 build_id=build_id, build_kind=build_kind, executor=executor,
                                 artifact_bundle_path=bundle)

    def review(self, status="PASS", slug="demo"):
        return flow.record_phase(self.root, slug, "review", status, "reviewer")

    def sim(self, status="PASS", slug="demo"):
        receipt = self.sim_receipt(slug=slug) if status == "PASS" else None
        return flow.record_phase(self.root, slug, "sim", status, "testing",
                                 sim_receipt=receipt)

    def evidence(self, name="device.log"):
        path = self.root / name
        path.write_text("ATI: Lierda NT26F9D0\n", encoding="utf-8")
        return path

    def strict_vibe_receipt(self, build_id="B1", *, check="at", acceptance_id="AC-001",
                            package_sha256=None, device_id=None, intent_sha256=None,
                            log_text="ATI: Lierda NT26F9D0\n", name="strict-vibe", slug="demo",
                            check_status="PASS"):
        state = flow.load_state(self.root, slug)
        build = state["phases"]["build"]
        package_sha256 = package_sha256 or build["bundle"]["package"]["sha256"]
        device_id = device_id or "usb-" + "a" * 64
        intent_sha256 = intent_sha256 or "f" * 64
        run_id = "strict-" + build_id
        base = datetime.now(timezone.utc)
        flash_log = self.root / (name + "-flash.log")
        check_log = self.root / (name + "-" + check + ".log")
        flash_log.write_text("flash verified\n", encoding="utf-8")
        check_log.write_text(log_text, encoding="utf-8")

        def record(record_id, record_check, started, finished, path, acceptance_ids=(),
                   status="PASS", exit_code=0):
            return {"schema": flow.evidence.SCHEMA, "id": record_id, "executor": "vibe.py",
                    "run_id": run_id, "kind": "device", "check": record_check, "status": status,
                    "intent_sha256": intent_sha256, "acceptance_ids": list(acceptance_ids),
                    "exit_code": exit_code, "argv": ["python", "tools/flashtools/flash_cli/vibe.py", "fixture.binpkg"],
                    "started_at": started.isoformat(), "finished_at": finished.isoformat(),
                    "package_sha256": package_sha256, "device_binding": "flash_verified_this_run",
                    "device_id": device_id,
                    "artifacts": [flow.evidence.artifact(path, self.root)]}

        flash = record(name + "-flash", "flash", base - timedelta(seconds=4),
                       base - timedelta(seconds=3), flash_log)
        checked = record(name + "-check", check, base - timedelta(seconds=2),
                         base - timedelta(seconds=1), check_log, [acceptance_id],
                         status=check_status, exit_code=0 if check_status == "PASS" else 1)
        verdict = "PASS" if check_status == "PASS" else "FAIL"
        path = self.root / "out" / name / "verdict.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"tool": "vibe.py", "verdict": verdict,
                                    "exit_code": 0 if check_status == "PASS" else 1,
                                    "delivery_complete": check_status == "PASS",
                                    "coverage": {"complete": check_status == "PASS"},
                                    "run_id": run_id, "intent_sha256": intent_sha256,
                                    "package_sha256": package_sha256, "records": [flash, checked]}),
                        encoding="utf-8")
        return path.relative_to(self.root).as_posix()

    def manual_observation_record(self, build_id="B1", acceptance_id="AC-001", name="manual",
                                  slug="demo", variant_id=None, observation_status="PASS"):
        card = self.root / (name + "-intent.md")
        card.write_text("""# 产品需求卡：fixture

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
""", encoding="utf-8")
        intent = delivery_contract.normalize_intent(card, self.root)
        contract = delivery_contract.make_contract(intent)
        receipt = self.strict_vibe_receipt(
            build_id, acceptance_id=acceptance_id, intent_sha256=intent["source"]["sha256"],
            name=name + "-vibe", slug=slug)
        verdict = json.loads((self.root / receipt).read_text(encoding="utf-8"))
        flash = next(record for record in verdict["records"] if record["check"] == "flash")
        observation_path = self.root / (name + "-screen.png")
        observation_path.write_bytes(b"manual observation fixture")
        observed_at = datetime.now(timezone.utc).isoformat()
        observation = {"schema": "lsdk-manual-observation/1", "run_id": verdict["run_id"],
                       "acceptance_ids": [acceptance_id], "status": observation_status,
                       "action": "open the requested screen", "method": "human visual observation",
                       "observed_at": observed_at, "firmware_sha256": verdict["package_sha256"],
                       "device_id": flash["device_id"],
                       "files": [observation_path.relative_to(self.root).as_posix()]}
        if variant_id is not None:
            observation["variant_id"] = variant_id
        manual = delivery_contract.observe(contract, observation, verdict, self.root)
        manual_path = self.root / "out" / (name + "-manual-record.json")
        manual_path.parent.mkdir(parents=True, exist_ok=True)
        flow.evidence.write_record(manual, manual_path, self.root)
        return manual_path.relative_to(self.root).as_posix(), receipt, observation_path

    def vibe_receipt(self, build_id="B1", *, slug="demo", package_sha256=None,
                     device_id=None, check="at", name="device", executor="vibe.py",
                     record_exit_code=0, record_kind="device"):
        state = flow.load_state(self.root, slug)
        build = state["phases"]["build"]
        package_sha256 = package_sha256 or build["bundle"]["package"]["sha256"]
        device_id = device_id or "usb-" + "a" * 64
        log = self.evidence(name + "-vibe.log")
        finished = datetime.now(timezone.utc)
        record = {"schema": flow.evidence.SCHEMA, "id": "vibe-" + check,
                  "executor": executor, "run_id": "vibe-fixture-" + build_id,
                  "kind": record_kind, "check": check, "status": "PASS",
                  "intent_sha256": "b" * 64, "acceptance_ids": ["AC-001"],
                  "exit_code": record_exit_code,
                  "argv": ["python", "tools/flashtools/flash_cli/vibe.py", "fixture.binpkg"],
                  "started_at": (finished - timedelta(seconds=1)).isoformat(),
                  "finished_at": finished.isoformat(), "package_sha256": package_sha256,
                  "device_binding": "flash_verified_this_run", "device_id": device_id,
                  "artifacts": [flow.evidence.artifact(log, self.root)]}
        receipt = {"tool": "vibe.py", "run_id": record["run_id"],
                   "intent_sha256": record["intent_sha256"], "package_sha256": package_sha256,
                   "verdict": "PASS", "exit_code": 0, "delivery_complete": True,
                   "coverage": {"complete": True}, "records": [record]}
        path = self.root / "out" / (name + "-vibe") / "verdict.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt), encoding="utf-8")
        return path.relative_to(self.root).as_posix()

    def sim_receipt(self, *, slug="demo", name="sim"):
        output = self.evidence(name + "-frame.ppm")
        output.write_bytes(b"P6\n1 1\n255\n\x01\x02\x03")
        frame_sha256 = "d" * 64
        record = {"schema": flow.evidence.SCHEMA, "id": name + "-record",
                  "executor": "run.py", "run_id": "sim-fixture-" + slug,
                  "kind": "sim", "check": "demo-frame", "status": "PASS",
                  "intent_sha256": "e" * 64, "acceptance_ids": ["AC-001"],
                  "exit_code": 0, "argv": ["python", "sim/tools/run.py", "--check"],
                  "started_at": datetime.now(timezone.utc).isoformat(),
                  "finished_at": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(),
                  "frame": {"w": 1, "h": 1, "sha256": frame_sha256,
                            "id": "frame:" + frame_sha256[:12], "frames": 1},
                  "artifacts": [flow.evidence.artifact(output, self.root, "capture")]}
        path = self.root / "out" / (name + "-receipt") / "receipt.json"
        flow.evidence.write_record(record, path, self.root)
        return path.relative_to(self.root).as_posix()

    def test_product_build_requires_a_certified_artifact_bundle(self):
        self.start()
        self.confirm()
        with self.assertRaisesRegex(flow.FlowError, "artifact-bundle"):
            flow.record_phase(self.root, "demo", "build", "PASS", "firmware",
                              build_id="no-bundle", build_kind="product")

    def test_dispatch_packet_binds_phase_inputs_executor_and_opaque_session(self):
        self.start()
        self.confirm()
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        self.assertEqual(packet["schema"], flow.HANDOFF_SCHEMA)
        self.assertRegex(packet["input_sha256"], r"^[0-9a-f]{64}$")
        path = self.root / "out/expert/demo/handoff.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(packet), encoding="utf-8")

        flow.record_phase(self.root, "demo", "build", "PASS", "firmware",
                          build_id="dispatched-build", build_kind="unknown",
                          executor={"id": "fw-agent", "kind": "subagent"},
                          dispatch_packet=path.relative_to(self.root).as_posix(),
                          session_id="opaque-session-01")
        phase = flow.status(self.root, "demo")["phases"]["build"]
        self.assertEqual(phase["dispatch_id"], packet["dispatch_id"])
        self.assertEqual(phase["input_sha256"], packet["input_sha256"])
        self.assertEqual(phase["session_id"], "opaque-session-01")
        with self.assertRaisesRegex(flow.FlowError, "already consumed"):
            flow.record_phase(self.root, "demo", "build", "FAIL", "firmware",
                              build_id="dispatched-build-2", build_kind="unknown",
                              executor={"id": "fw-agent", "kind": "subagent"},
                              dispatch_packet=path.relative_to(self.root).as_posix(),
                              session_id="opaque-session-01")

        path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        stale = flow.status(self.root, "demo")["phases"]["build"]
        self.assertEqual(stale["status"], "STALE")
        self.assertEqual(stale["reason"], "dispatch packet changed")

    def test_dispatch_packet_with_stale_inputs_or_wrong_role_is_rejected(self):
        self.start()
        self.confirm()
        source = self.root / "dispatch-source.c"
        source.write_text("int x;\n", encoding="utf-8")
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        path = self.root / "out/expert/demo/stale-handoff.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(packet), encoding="utf-8")
        flow.set_inputs(self.root, "demo", "code", [source])
        with self.assertRaisesRegex(flow.FlowError, "inputs changed"):
            flow.record_phase(self.root, "demo", "build", "PASS", "firmware",
                              build_id="stale-dispatch", executor="fw-agent",
                              dispatch_packet=path.relative_to(self.root).as_posix(),
                              session_id="opaque-session-02")

        other = flow.dispatch_bundle(self.root, "demo", "reviewer")
        path.write_text(json.dumps(other), encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "role"):
            flow.record_phase(self.root, "demo", "build", "PASS", "firmware",
                              build_id="wrong-role", executor="fw-agent",
                              dispatch_packet=path.relative_to(self.root).as_posix(),
                              session_id="opaque-session-03")

    def test_firmware_dispatch_accepts_declared_source_changes_and_records_result_revision(self):
        source = self.root / "dispatch-edit.c"
        source.write_text("int value = 0;\n", encoding="utf-8")
        self.start()
        flow.set_inputs(self.root, "demo", "code", [source])
        self.confirm()
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        path = self.root / "out/expert/demo/firmware-edit.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(packet), encoding="utf-8")
        source.write_text("int value = 1;\n", encoding="utf-8")

        flow.record_phase(self.root, "demo", "build", "PASS", "firmware",
                          build_id="edited-source-build", build_kind="unknown",
                          executor={"id": "fw-agent", "kind": "subagent"},
                          dispatch_packet=path.relative_to(self.root).as_posix(),
                          session_id="opaque-session-edit")
        state = flow.load_state(self.root, "demo")
        phase = state["phases"]["build"]
        self.assertNotEqual(phase["revisions"]["code"], packet["revisions"]["code"])
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["status"], "PASS")

    def test_consumed_dispatch_cannot_be_replayed_after_phase_replacement(self):
        self.start()
        self.confirm()
        self.build("review-dispatch-build")
        packet = flow.dispatch_bundle(self.root, "demo", "reviewer")
        path = self.root / "out/expert/demo/review-handoff.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(packet), encoding="utf-8")
        relative = path.relative_to(self.root).as_posix()

        flow.record_review(self.root, "demo", "PASS", executor="review-agent",
                           dispatch_packet=relative, session_id="review-session-01")
        flow.record_review(self.root, "demo", "PASS", executor="review-agent")
        self.assertIn(packet["dispatch_id"],
                      flow.load_state(self.root, "demo")["consumed_dispatches"])
        with self.assertRaisesRegex(flow.FlowError, "already consumed"):
            flow.record_review(self.root, "demo", "PASS", executor="review-agent",
                               dispatch_packet=relative, session_id="review-session-01")

    def test_product_device_pass_requires_matching_vibe_package_and_usb_receipt(self):
        self.start()
        self.confirm()
        self.build("receipt-build")
        self.review()
        self.sim()
        build_scope = flow.status(self.root, "demo")["phases"]["build"]["evidence_scope"]
        self.assertIn("host build", build_scope["proves"])
        self.assertIn("does_not_prove", build_scope)
        with self.assertRaisesRegex(flow.FlowError, "vibe-receipt"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing")
        wrong_package = self.vibe_receipt("receipt-build", package_sha256="c" * 64,
                                          name="wrong-package")
        with self.assertRaisesRegex(flow.FlowError, "does not match"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              vibe_receipt=wrong_package)
        unknown_device = self.vibe_receipt("receipt-build", device_id="unknown-device",
                                           name="unknown-device")
        with self.assertRaisesRegex(flow.FlowError, "stable USB identity"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              vibe_receipt=unknown_device)
        wrong_executor = self.vibe_receipt("receipt-build", executor="wish.py",
                                           name="wrong-executor")
        with self.assertRaisesRegex(flow.FlowError, "stable USB identity"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              vibe_receipt=wrong_executor)
        nonzero_record = self.vibe_receipt("receipt-build", record_exit_code=3,
                                           name="nonzero-record")
        with self.assertRaisesRegex(flow.FlowError, "zero exit code"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              vibe_receipt=nonzero_record)
        malformed_record = self.vibe_receipt("receipt-build", record_kind=[],
                                             name="malformed-record")
        with self.assertRaisesRegex(flow.FlowError, "vibe execution record is invalid"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              vibe_receipt=malformed_record)
        duplicate = self.root / "duplicate-vibe.json"
        duplicate.write_text('{"tool":"vibe.py","verdict":"FAIL","verdict":"PASS"}',
                             encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "duplicate JSON key"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              vibe_receipt=duplicate.relative_to(self.root).as_posix())
        receipt = self.vibe_receipt("receipt-build")
        flow.record_phase(self.root, "demo", "device", "PASS", "testing", vibe_receipt=receipt)
        device = flow.status(self.root, "demo")["phases"]["device"]
        self.assertEqual(device["device_id"], "usb-" + "a" * 64)
        self.assertEqual(device["vibe_run_id"], "vibe-fixture-receipt-build")
        self.assertEqual(device["vibe_record_ids"], ["vibe-at"])
        self.assertEqual(device["package_sha256"],
                         flow.load_state(self.root, "demo")["phases"]["build"]["bundle"]["package"]["sha256"])
        self.assertTrue(flow.status(self.root, "demo")["signed_off"])

    def test_sim_pass_requires_a_current_frame_receipt_and_revokes_device_when_receipt_drifts(self):
        self.start()
        self.confirm()
        self.build("sim-receipt-build")
        self.review()
        with self.assertRaisesRegex(flow.FlowError, "sim-receipt"):
            flow.record_phase(self.root, "demo", "sim", "PASS", "testing")

        old_receipt = self.sim_receipt(name="old-sim")
        old_path = self.root / old_receipt
        old_record = json.loads(old_path.read_text(encoding="utf-8"))
        old_record["started_at"] = "2000-01-01T00:00:00+00:00"
        old_record["finished_at"] = "2000-01-01T00:00:01+00:00"
        old_path.write_text(json.dumps(old_record), encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "predates the current build"):
            flow.record_phase(self.root, "demo", "sim", "PASS", "testing",
                              sim_receipt=old_receipt)

        sim_receipt = self.sim_receipt(name="sim-bound")
        flow.record_phase(self.root, "demo", "sim", "PASS", "testing",
                          sim_receipt=sim_receipt)
        sim_status = flow.status(self.root, "demo")["phases"]["sim"]
        self.assertEqual(sim_status["status"], "PASS")
        self.assertEqual(sim_status["sim_executor"], "run.py")
        self.assertEqual(sim_status["frame_sha256"], "d" * 64)
        self.assertIn("host simulator", sim_status["evidence_scope"]["proves"])
        self.assertIn("physical hardware", sim_status["evidence_scope"]["does_not_prove"])
        vibe_receipt = self.vibe_receipt("sim-receipt-build", name="sim-bound-vibe")
        flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                          vibe_receipt=vibe_receipt)
        device_scope = flow.status(self.root, "demo")["phases"]["device"]["evidence_scope"]
        self.assertIn("strict vibe boot/AT", device_scope["proves"])

        receipt_path = self.root / sim_receipt
        receipt_path.write_text(receipt_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        status = flow.status(self.root, "demo")
        self.assertEqual(status["phases"]["sim"]["status"], "STALE")
        self.assertEqual(status["phases"]["device"]["status"], "STALE")

    def test_changed_package_or_vibe_receipt_revokes_device_pass(self):
        self.start()
        self.confirm()
        self.build("stale-receipt")
        self.review()
        self.sim()
        receipt = self.vibe_receipt("stale-receipt", name="stale-receipt")
        flow.record_phase(self.root, "demo", "device", "PASS", "testing", vibe_receipt=receipt)
        document_path = self.root / receipt
        document = json.loads(document_path.read_text(encoding="utf-8"))
        document["package_sha256"] = "c" * 64
        document_path.write_text(json.dumps(document), encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["device"]["status"], "STALE")

    def test_changed_bundle_package_revokes_build_and_device_pass(self):
        self.start()
        self.confirm()
        self.build("mutated-package")
        self.review()
        self.sim()
        receipt = self.vibe_receipt("mutated-package", name="mutated-package")
        flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                          vibe_receipt=receipt)

        package_rel = flow.load_state(self.root, "demo")["phases"]["build"]["bundle"]["package"]["path"]
        package_path = self.root / package_rel
        package_path.write_bytes(package_path.read_bytes() + b"mutated after device check")

        status = flow.status(self.root, "demo")
        self.assertEqual(status["phases"]["build"]["status"], "STALE")
        self.assertEqual(status["phases"]["device"]["status"], "STALE")

    def test_start_refuses_slug_and_overwrite(self):
        with self.assertRaises(flow.FlowError):
            flow.start(self.root, "Bad_Slug")
        self.start()
        with self.assertRaises(flow.FlowError):
            self.start()

    def test_new_run_requires_an_explicit_supported_board_before_product_work(self):
        flow.start(self.root, "board-first", "Board-first product")

        step = flow.next_action(self.root, "board-first")

        self.assertEqual((step["role"], step["action"]), ("user", "select-board"))
        self.assertEqual([item["target_id"] for item in step["choices"]],
                         ["L_CT4IT02_1698W_V01", "L_CT4IT02_1698W_V02"])
        with self.assertRaisesRegex(flow.FlowError, "select a supported board target"):
            flow.confirm_spec(self.root, "board-first", self.spec)
        self.assertEqual(flow.select_board(self.root, "board-first", "L_CT4IT02_1698W_V02")["modem"],
                         "NT26F8D0")
        self.assertEqual(flow.next_action(self.root, "board-first")["role"], "product")

    def test_switching_target_stales_previous_build_and_selection_source_drift_blocks(self):
        self.start()
        self.confirm()
        self.build("B1")

        flow.select_board(self.root, "demo", "L_CT4IT02_1698W_V02")
        status = flow.status(self.root, "demo")
        self.assertEqual(status["board_selection"]["modem_pkg"], "F8D_A")
        self.assertEqual(status["phases"]["build"]["status"], "STALE")

        board_doc = self.root / "examples/L_CT4IT02_1698W/docs/hardware/board-guide.md"
        board_doc.write_text(board_doc.read_text(encoding="utf-8") + "\nprofile fact drift\n",
                             encoding="utf-8")
        self.assertFalse(flow.status(self.root, "demo")["board_selection_current"])
        self.assertEqual(flow.next_action(self.root, "demo")["action"], "select-board")

    def test_unconfirmed_spec_blocks_build(self):
        self.start()
        with self.assertRaises(flow.FlowError):
            self.build()
        self.confirm()
        self.build("B1", "PASS")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["status"], "PASS")

    def test_build_kind_is_explicit_and_unknown_does_not_imply_product(self):
        self.start()
        self.confirm()
        flow.record_phase(self.root, "demo", "build", "PASS", "firmware", build_id="unknown-build")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["build_kind"], "unknown")
        self.review()
        self.sim()
        with self.assertRaisesRegex(flow.FlowError, "unknown build kind"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              evidence=self.evidence("unknown-build-device.log"))

    def test_bench_build_can_be_simulated_but_cannot_pass_device(self):
        self.start()
        self.confirm()
        flow.record_phase(self.root, "demo", "build", "PASS", "firmware",
                          build_id="bench-build", build_kind="bench")
        self.review()
        sim = self.sim()
        self.assertEqual(sim["phases"]["sim"]["build_kind"], "bench")
        with self.assertRaisesRegex(flow.FlowError, "bench build"):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing",
                              evidence=self.evidence("bench-device.log"))

    def test_legacy_build_without_kind_is_read_as_unknown(self):
        self.start()
        self.confirm()
        self.build("legacy-build")
        path = flow.state_path(self.root, "demo")
        state = json.loads(path.read_text(encoding="utf-8"))
        state["phases"]["build"].pop("build_kind", None)
        path.write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["build_kind"], "unknown")

    def structured_spec(self):
        source = self.root / "docs/development/ai-guide.md"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("Fixture hardware facts source.\n", encoding="utf-8")
        document = {
            "schema": "lsdk-product-spec/1",
            "title": "显示进度",
            "summary": "在板载屏显示确定的进度值。",
            "target": {"status": "confirmed", "description": "LSDK fixture board",
                       "source": {"kind": "repository", "path": "docs/development/ai-guide.md"}},
            "hardware": [{"id": "display", "requirement": "使用板载 LCD",
                          "status": "confirmed",
                          "source": {"kind": "repository",
                                     "path": "docs/development/ai-guide.md"}}],
            "features": [{"id": "f-001", "title": "进度显示",
                          "behavior": "进入页面后显示任务进度。",
                          "acceptance": [{"id": "ac-001", "text": "看到：进度显示为 0%",
                                          "evidence_kind": "ui_bench"}]}],
            "constraints": {"in_scope": ["显示进度"], "out_of_scope": ["不联网"]},
            "safety": ["不执行任何设备写入"],
        }
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        return document

    def test_structured_spec_review_is_source_bound_and_read_only(self):
        self.start()
        self.structured_spec()
        before = flow.state_path(self.root, "demo").read_bytes()
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["schema"], "lsdk-product-spec-review/1")
        self.assertEqual(review["status"], "READY_FOR_USER_CONFIRMATION")
        self.assertEqual(review["source"]["sha256"], flow._sha_file(self.spec))
        self.assertEqual(review["proposed_checks"][0]["feature_id"], "f-001")
        self.assertEqual(review["proposed_checks"][0]["evidence_kind"], "ui_bench")
        self.assertTrue(review["user_confirmation_required"])
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_structured_log_acceptance_requires_and_derives_exact_evidence_match(self):
        self.start()
        document = self.structured_spec()
        acceptance = document["features"][0]["acceptance"][0]
        acceptance["evidence_kind"] = "log"
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "literal log evidence_match"):
            flow.review_spec(self.root, "demo", self.spec)
        acceptance["evidence_match"] = "PROGRESS=0%"
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["proposed_checks"][0]["evidence_kind"], "log")
        self.assertEqual(review["proposed_checks"][0]["evidence_match"], "PROGRESS=0%")
        flow.confirm_spec(self.root, "demo", self.spec,
                          reviewed_sha256=review["review_sha256"])
        checklist = flow.checklist_from_features(self.root, "demo")
        self.assertEqual(checklist["items"][0]["evidence_match"], "PROGRESS=0%")

    def test_legacy_log_feature_requires_a_literal_evidence_match(self):
        self.start()
        with self.assertRaisesRegex(flow.FlowError, "literal log evidence_match"):
            flow.set_features(self.root, "demo", [{
                "id": "f-log", "title": "Boot message", "evidence_kind": "log"}])
        with self.assertRaisesRegex(flow.FlowError, "only valid for evidence_kind=log"):
            flow.set_features(self.root, "demo", [{
                "id": "f-human", "title": "Visual check", "evidence_match": "READY"}])
        flow.set_features(self.root, "demo", [{
            "id": "f-log", "title": "Boot message", "evidence_kind": "log",
            "evidence_match": "APP_READY=1"}])
        self.confirm()
        checklist = flow.checklist_from_features(self.root, "demo")
        self.assertEqual(checklist["items"][0]["evidence_match"], "APP_READY=1")

    def connection_spec(self):
        document = self.structured_spec()
        document["schema"] = flow.PRODUCT_SPEC_SCHEMA_V2
        source = self.root / "docs/development/ai-guide.md"
        excerpt = "I2C1 SCL connects board modem pin 66 to the BL6178 SCL input."
        source.write_text(excerpt + "\n", encoding="utf-8")
        document["connections"] = [{
            "id": "touch-scl",
            "requirement": "Connect the touch controller clock line.",
            "status": "confirmed",
            "signal": "I2C1 SCL",
            "from": "board modem pin 66",
            "to": "BL6178 SCL input",
            "source": {"kind": "repository", "path": "docs/development/ai-guide.md"},
            "evidence": excerpt,
        }]
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        return document

    def test_product_spec_v2_reviews_cited_connection_and_confirms(self):
        self.start()
        self.connection_spec()
        spec_json = self.root / "spec-v2.json"
        spec_json.write_bytes(self.spec.read_bytes())
        review = flow.review_spec(self.root, "demo", spec_json)
        self.assertEqual(review["schema"], flow.PRODUCT_SPEC_REVIEW_SCHEMA_V2)
        self.assertEqual(review["status"], "READY_FOR_USER_CONFIRMATION")
        self.assertEqual(review["connections"][0]["id"], "touch-scl")
        connection_source = next(item for item in review["sources"] if item["target"] == "touch-scl")
        self.assertEqual(connection_source["signal"], "I2C1 SCL")
        self.assertEqual(connection_source["source_endpoint"], "board modem pin 66")
        self.assertEqual(connection_source["target_endpoint"], "BL6178 SCL input")
        spec = flow.confirm_spec(self.root, "demo", spec_json,
                                 reviewed_sha256=review["review_sha256"])
        self.assertEqual(spec["contract_schema"], flow.PRODUCT_SPEC_SCHEMA_V2)
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        self.assertEqual(packet["schema"], flow.HANDOFF_SCHEMA)
        self.assertEqual(packet["confirmed_spec"]["schema"], flow.PRODUCT_SPEC_SCHEMA_V2)
        self.assertEqual(packet["confirmed_spec"]["path"], "out/expert/demo/spec.json")
        view = packet["wiring_view"]
        self.assertEqual(view["schema"], flow.WIRING_VIEW_SCHEMA)
        self.assertEqual(view["status"], "source_checked")
        self.assertFalse(view["physical_verified"])
        self.assertEqual(view["variants"][0]["connections"][0]["id"], "touch-scl")
        connection = view["variants"][0]["connections"][0]
        self.assertEqual((connection["signal"], connection["from"], connection["to"]),
                         ("I2C1 SCL", "board modem pin 66", "BL6178 SCL input"))
        self.assertIn("board modem pin 66", connection["source_excerpt"])
        self.assertEqual(connection["source"]["path"], "docs/development/ai-guide.md")
        self.assertRegex(connection["source"]["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(view["view_sha256"], flow._canonical_sha(
            {key: value for key, value in view.items() if key != "view_sha256"}))
        prompt = flow.agent_prompt(self.root, "demo", "firmware")
        self.assertIn("来源核对，不是实机验收", prompt)
        self.assertIn("touch-scl", prompt)
        self.assertIn("physical_verified：`false`", prompt)

    def test_product_spec_v2_requires_connection_scope_and_unknown_blocks(self):
        self.start()
        document = self.connection_spec()
        document["connections"] = []
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "BLOCKED")
        self.assertIn("connections-not-assessed", [item["code"] for item in review["findings"]])

        document["connections"] = [{"id": "external", "requirement": "External sensor wiring",
                                    "status": "unknown", "question": "Which board pin is connected?"}]
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "BLOCKED")
        self.assertIn("connection-unconfirmed", [item["code"] for item in review["findings"]])

    def test_product_spec_v2_rejects_connection_evidence_that_does_not_match(self):
        self.start()
        document = self.connection_spec()
        document["connections"][0]["from"] = "board modem pin 67"
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "BLOCKED")
        self.assertIn("connection-evidence-mismatch", [item["code"] for item in review["findings"]])

    def test_product_spec_v2_user_answer_can_source_exact_connection_excerpt(self):
        self.start()
        document = self.connection_spec()
        excerpt = "I2C1 SCL connects board modem pin 66 to the BL6178 SCL input."
        flow.add_question(self.root, "demo", "Confirm the touch controller wiring.")
        flow.answer_question(self.root, "demo", "q-001", excerpt)
        document["connections"][0]["source"] = {"kind": "user_answer", "question_id": "q-001"}
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "READY_FOR_USER_CONFIRMATION")
        source = next(item for item in review["sources"] if item["target"] == "touch-scl")
        self.assertEqual(source["question_id"], "q-001")
        self.assertEqual(source["evidence"], excerpt)

    def multi_variant_spec(self):
        source = self.root / "variant-hardware.md"
        excerpt_v01 = "V01 I2C1 SCL connects modem pin 57 to BL6178 SCL."
        excerpt_v02 = "V02 I2C1 SCL connects modem pin 58 to BL6178 SCL."
        source.write_text(excerpt_v01 + "\n" + excerpt_v02 + "\n", encoding="utf-8")
        variants = []
        for variant_id, board, excerpt, pin in (
                ("v01", "LSDK V01 board with round LCD A", excerpt_v01, "57"),
                ("v02", "LSDK V02 board with round LCD B", excerpt_v02, "58")):
            variants.append({
                "id": variant_id,
                "title": board,
                "target": {"status": "confirmed", "description": board,
                           "source": {"kind": "repository", "path": "variant-hardware.md"}},
                "hardware": [{"id": "extra-hardware", "requirement": "External hardware",
                              "status": "not_required", "reason": "The selected board display is integrated."}],
                "connections": [{
                    "id": "touch-scl", "requirement": "Touch controller clock",
                    "status": "confirmed", "signal": "I2C1 SCL",
                    "from": "modem pin " + pin, "to": "BL6178 SCL",
                    "source": {"kind": "repository", "path": "variant-hardware.md"},
                    "evidence": excerpt,
                }],
            })
        document = {
            "schema": flow.PRODUCT_SPEC_SCHEMA_V3,
            "title": "Shared progress UI across two board variants",
            "summary": "The same user-visible progress experience has two explicitly sourced hardware variants.",
            "variants": variants,
            "features": [{
                "id": "f-progress", "title": "Progress display",
                "behavior": "Open the progress page and inspect the display.",
                "acceptance": [
                    {"id": "ac-progress-visible", "text": "看到：进度文字显示为 25%", "evidence_kind": "ui_bench"},
                    {"id": "ac-v02-touch", "text": "看到：V02 触摸后打开进度页", "evidence_kind": "ui_bench",
                     "variant_ids": ["v02"]},
                ],
            }],
            "constraints": {"in_scope": ["progress display"], "out_of_scope": ["network sync"]},
            "safety": ["No device write before the user confirms the specific variant and content."],
        }
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        return document

    def test_product_spec_v3_reviews_variants_independently_and_derives_scoped_checks(self):
        self.start()
        document = self.multi_variant_spec()
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["schema"], flow.PRODUCT_SPEC_REVIEW_SCHEMA_V3)
        self.assertEqual(review["status"], "READY_FOR_USER_CONFIRMATION")
        self.assertEqual([item["id"] for item in review["variants"]], ["v01", "v02"])
        self.assertEqual([item["variant_id"] for item in review["proposed_checks"]],
                         ["v01", "v02", "v02"])
        self.assertEqual([item["target"] for item in review["sources"]],
                         ["v01/target", "v01/touch-scl", "v02/target", "v02/touch-scl"])

        flow.confirm_spec(self.root, "demo", self.spec,
                          reviewed_sha256=review["review_sha256"])
        checklist = flow.checklist_from_features(self.root, "demo")

        self.assertEqual([item["variant_id"] for item in checklist["items"]],
                         ["v01", "v02", "v02"])
        self.assertEqual([item["acceptance_id"] for item in checklist["items"]],
                         ["ac-progress-visible", "ac-progress-visible", "ac-v02-touch"])
        self.assertEqual([item["expect"] for item in checklist["items"]],
                         ["看到：进度文字显示为 25%", "看到：进度文字显示为 25%",
                          "看到：V02 触摸后打开进度页"])
        self.assertTrue(all(item["status"] == "NOT RUN" for item in checklist["items"]))
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        self.assertEqual(packet["confirmed_spec"]["schema"], flow.PRODUCT_SPEC_SCHEMA_V3)
        view = packet["wiring_view"]
        self.assertEqual([item["id"] for item in view["variants"]], ["v01", "v02"])
        self.assertEqual([item["connections"][0]["from"] for item in view["variants"]],
                         ["modem pin 57", "modem pin 58"])
        self.assertEqual([item["connections"][0]["source_excerpt"] for item in view["variants"]],
                         ["V01 I2C1 SCL connects modem pin 57 to BL6178 SCL.",
                          "V02 I2C1 SCL connects modem pin 58 to BL6178 SCL."])
        self.assertEqual([item["connections"][0]["source"]["path"]
                          for item in view["variants"]],
                         ["variant-hardware.md", "variant-hardware.md"])
        self.assertEqual(view["variants"][0]["connections"][0]["source"]["sha256"],
                         view["variants"][1]["connections"][0]["source"]["sha256"])
        self.assertFalse(view["physical_verified"])
        prompt = flow.agent_prompt(self.root, "demo", "testing")
        self.assertIn("variant `v01`", prompt)
        self.assertIn("variant `v02`", prompt)
        (self.root / "variant-hardware.md").write_text(
            "V01 changed board source.\nV02 I2C1 SCL connects modem pin 58 to BL6178 SCL.\n",
            encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "sources changed"):
            flow.dispatch_bundle(self.root, "demo", "firmware")

    def test_v3_wiring_view_preserves_explicit_not_required_without_inventing_endpoints(self):
        self.start()
        document = self.multi_variant_spec()
        document["variants"][1]["connections"] = [{
            "id": "optional-debug", "requirement": "External debug connection",
            "status": "not_required", "reason": "No external debug header is fitted."}]
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        flow.confirm_spec(self.root, "demo", self.spec,
                          reviewed_sha256=review["review_sha256"])

        view = flow.dispatch_bundle(self.root, "demo", "firmware")["wiring_view"]

        row = view["variants"][1]["connections"][0]
        self.assertEqual(row["status"], "not_required")
        self.assertEqual(row["reason"], "No external debug header is fitted.")
        self.assertNotIn("signal", row)
        self.assertNotIn("from", row)
        self.assertNotIn("to", row)
        self.assertFalse(view["physical_verified"])

    def test_product_spec_v3_blocks_when_one_variant_target_is_unknown(self):
        self.start()
        document = self.multi_variant_spec()
        document["variants"][1]["target"] = {
            "status": "unknown", "question": "请确认第二个变体对应 V01 还是 V02 丝印。"}
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

        review = flow.review_spec(self.root, "demo", self.spec)

        self.assertEqual(review["status"], "BLOCKED")
        self.assertIn("v02/target", [item["target"] for item in review["findings"]])
        self.assertIn("v02/target", [item["id"] for item in review["questions"]])
        with self.assertRaisesRegex(flow.FlowError, "not ready"):
            flow.confirm_spec(self.root, "demo", self.spec, reviewed_sha256=review["review_sha256"])

    def test_product_spec_v3_rejects_acceptance_for_unknown_variant_id(self):
        self.start()
        document = self.multi_variant_spec()
        document["features"][0]["acceptance"][1]["variant_ids"] = ["v03"]
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")

        review = flow.review_spec(self.root, "demo", self.spec)

        self.assertEqual(review["status"], "BLOCKED")
        self.assertIn("acceptance-variant-scope-invalid", [item["code"] for item in review["findings"]])

    def test_product_spec_v3_refuses_checklist_after_variant_source_drift(self):
        self.start()
        self.multi_variant_spec()
        review = flow.review_spec(self.root, "demo", self.spec)
        flow.confirm_spec(self.root, "demo", self.spec,
                          reviewed_sha256=review["review_sha256"])
        self.build("multi-variant-build")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["status"], "PASS")
        (self.root / "variant-hardware.md").write_text(
            "V01 SCL source changed.\nV02 I2C1 SCL connects modem pin 58 to BL6178 SCL.\n",
            encoding="utf-8")

        with self.assertRaisesRegex(flow.FlowError, "hardware sources changed"):
            flow.checklist_from_features(self.root, "demo")
        report = flow.status(self.root, "demo")
        self.assertEqual(report["phases"]["build"]["status"], "STALE")
        self.assertEqual(report["phases"]["build"]["reason"],
                         "confirmed spec hardware sources changed")

    def test_testing_checklist_is_derived_from_every_confirmed_spec_acceptance(self):
        self.start()
        document = self.structured_spec()
        document["features"][0]["acceptance"].append({
            "id": "ac-progress-visible",
            "text": "看到：任务名称显示为复习",
            "evidence_kind": "ui_bench",
        })
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        flow.confirm_spec(self.root, "demo", self.spec,
                          reviewed_sha256=review["review_sha256"])
        flow.set_features(self.root, "demo", [{"id": "unrelated-cache", "title": "旧缓存功能"}])

        checklist = flow.checklist_from_features(self.root, "demo")

        self.assertEqual([item["acceptance_id"] for item in checklist["items"]],
                         ["ac-001", "ac-progress-visible"])
        self.assertEqual([item["feature_id"] for item in checklist["items"]],
                         ["f-001", "f-001"])
        self.assertEqual([item["expect"] for item in checklist["items"]],
                         ["看到：进度显示为 0%", "看到：任务名称显示为复习"])
        self.assertEqual([item["evidence_kind"] for item in checklist["items"]],
                         ["ui_bench", "ui_bench"])
        self.assertEqual([item["status"] for item in checklist["items"]],
                         ["NOT RUN", "NOT RUN"])

    def test_checklist_export_preserves_acceptance_without_mutating_state(self):
        self.start()
        self.confirm()
        expected = "Keep this exact host-only acceptance sentence and leave device evidence NOT RUN."
        flow.set_features(self.root, "demo", [{
            "id": "f-export", "title": "Candidate checklist export",
            "evidence_kind": "human", "expect": expected,
        }])
        before = flow.state_path(self.root, "demo").read_bytes()
        output = self.root / "out/expert/demo/checklists/candidate.json"

        result = flow.export_checklist(self.root, "demo", output)

        stored = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(stored, result["checklist"])
        self.assertEqual(stored["items"][0]["expect"], expected)
        self.assertEqual(stored["items"][0]["status"], "NOT RUN")
        self.assertEqual(stored["items"][0]["build_id"], None)
        self.assertEqual(result["artifact"], flow._artifact(
            self.root, output, "testing-checklist-candidate"))
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_checklist_export_refuses_paths_outside_its_run_checklists_directory(self):
        self.start()
        self.confirm()
        flow.set_features(self.root, "demo", [{
            "id": "f-export", "title": "Candidate checklist export", "expect": "visible",
        }])
        before = flow.state_path(self.root, "demo").read_bytes()

        with self.assertRaisesRegex(flow.FlowError, "under out/expert/demo/checklists"):
            flow.export_checklist(self.root, "demo", self.root / "docs" / "candidate.json")

        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_checklist_export_cli_writes_candidate_and_leaves_state_unchanged(self):
        import contextlib
        import io
        from unittest import mock

        self.start()
        self.confirm()
        flow.set_features(self.root, "demo", [{
            "id": "f-export", "title": "Candidate checklist export",
            "evidence_kind": "human", "expect": "visible and evidence not run",
        }])
        before = flow.state_path(self.root, "demo").read_bytes()
        output = "out/expert/demo/checklists/cli-candidate.json"
        with mock.patch.object(flow, "ROOT", self.root), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            result = flow.main(["checklist-export", "--slug", "demo", "--out", output, "--json"])

        self.assertEqual(result, 0)
        self.assertTrue((self.root / output).is_file())
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_v2_testing_checklist_tracks_acceptance_and_connection_spec(self):
        self.start()
        document = self.connection_spec()
        spec_json = self.root / "spec-v2.json"
        spec_json.write_bytes(self.spec.read_bytes())
        review = flow.review_spec(self.root, "demo", spec_json)
        flow.confirm_spec(self.root, "demo", spec_json,
                          reviewed_sha256=review["review_sha256"])

        checklist = flow.checklist_from_features(self.root, "demo")

        self.assertEqual(len(checklist["items"]), 1)
        self.assertEqual(checklist["items"][0]["acceptance_id"], "ac-001")
        self.assertEqual(checklist["items"][0]["expect"], document["features"][0]["acceptance"][0]["text"])

    def test_testing_checklist_refuses_a_changed_confirmed_structured_spec(self):
        self.start()
        document = self.structured_spec()
        review = flow.review_spec(self.root, "demo", self.spec)
        flow.confirm_spec(self.root, "demo", self.spec,
                          reviewed_sha256=review["review_sha256"])
        confirmed = flow.state_dir(self.root, "demo") / "spec.md"
        confirmed.write_text(json.dumps(document, ensure_ascii=False) + "\nchanged\n",
                             encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "confirmed spec file changed"):
            flow.checklist_from_features(self.root, "demo")

    def test_structured_spec_unknown_hardware_blocks_user_confirmation(self):
        self.start()
        document = self.structured_spec()
        document["hardware"][0] = {"id": "display", "requirement": "目标屏型号待确认",
                                   "status": "unknown", "question": "请确认屏幕型号"}
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "BLOCKED")
        self.assertEqual(review["questions"][0]["text"], "请确认屏幕型号")
        with self.assertRaisesRegex(flow.FlowError, "not ready"):
            flow.confirm_spec(self.root, "demo", self.spec, reviewed_sha256=review["review_sha256"])
        self.assertFalse(flow.status(self.root, "demo")["spec"]["sha256"])

    def test_structured_spec_requires_hardware_scope_or_explicit_non_applicability(self):
        self.start()
        document = self.structured_spec()
        document["hardware"] = []
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "BLOCKED")
        self.assertEqual(review["findings"][0]["code"], "hardware-not-assessed")
        document["hardware"] = [{"id": "extra-io", "requirement": "额外外设", "status": "not_required",
                                 "reason": "本功能只使用板载屏，不增加外接外设。"}]
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "READY_FOR_USER_CONFIRMATION")

    def test_structured_spec_requires_cited_confirmed_hardware_fact(self):
        self.start()
        document = self.structured_spec()
        document["hardware"][0]["source"] = {"kind": "repository", "path": "missing-board-facts.md"}
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "BLOCKED")
        self.assertIn("source file", review["findings"][0]["message"])

    def test_structured_spec_rejects_non_observable_acceptance(self):
        self.start()
        document = self.structured_spec()
        document["features"][0]["acceptance"][0]["text"] = "运行正常"
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        review = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(review["status"], "BLOCKED")
        self.assertEqual(review["findings"][0]["code"], "acceptance-not-observable")

    def test_structured_spec_confirmation_requires_matching_review(self):
        self.start()
        self.structured_spec()
        review = flow.review_spec(self.root, "demo", self.spec)
        with self.assertRaisesRegex(flow.FlowError, "review hash"):
            flow.confirm_spec(self.root, "demo", self.spec)
        with self.assertRaisesRegex(flow.FlowError, "review hash"):
            flow.confirm_spec(self.root, "demo", self.spec, reviewed_sha256="0" * 64)
        spec = flow.confirm_spec(self.root, "demo", self.spec,
                                 reviewed_sha256=review["review_sha256"])
        self.assertEqual(spec["reviewed_sha256"], review["review_sha256"])
        self.assertEqual(spec["contract_schema"], "lsdk-product-spec/1")

    def test_structured_spec_review_hash_cannot_confirm_changed_source(self):
        self.start()
        self.structured_spec()
        review = flow.review_spec(self.root, "demo", self.spec)
        document = json.loads(self.spec.read_text(encoding="utf-8"))
        document["summary"] = "用户改了规格"
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "review hash"):
            flow.confirm_spec(self.root, "demo", self.spec,
                              reviewed_sha256=review["review_sha256"])

    def test_structured_spec_user_hardware_source_must_be_answered_in_this_run(self):
        self.start()
        document = self.structured_spec()
        flow.add_question(self.root, "demo", "确认目标板版本？")
        document["hardware"][0] = {"id": "display", "requirement": "使用板载 LCD",
                                   "status": "confirmed",
                                   "source": {"kind": "user_answer", "question_id": "q-001"}}
        self.spec.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        unresolved = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(unresolved["status"], "BLOCKED")
        flow.answer_question(self.root, "demo", "q-001", "板载 LCD")
        resolved = flow.review_spec(self.root, "demo", self.spec)
        self.assertEqual(resolved["status"], "READY_FOR_USER_CONFIRMATION")
        self.assertEqual(resolved["sources"][-1]["question_id"], "q-001")
        self.assertTrue(resolved["sources"][-1]["answer_sha256"])

    def test_structured_spec_review_changes_when_a_cited_fact_changes(self):
        self.start()
        self.structured_spec()
        review = flow.review_spec(self.root, "demo", self.spec)
        fact = self.root / "docs/development/ai-guide.md"
        fact.write_text("Changed fixture hardware facts.\n", encoding="utf-8")
        updated = flow.review_spec(self.root, "demo", self.spec)
        self.assertNotEqual(review["sources"][0]["sha256"], updated["sources"][0]["sha256"])
        self.assertNotEqual(review["review_sha256"], updated["review_sha256"])
        with self.assertRaisesRegex(flow.FlowError, "review hash"):
            flow.confirm_spec(self.root, "demo", self.spec,
                              reviewed_sha256=review["review_sha256"])

    def test_structured_spec_rejects_duplicate_json_keys_and_unknown_schema(self):
        self.start()
        self.spec.write_text('{"schema":"lsdk-product-spec/1","title":"a","title":"b"}',
                             encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "duplicate JSON key"):
            flow.review_spec(self.root, "demo", self.spec)
        self.spec.write_text(json.dumps({"schema": "lsdk-product-spec/99"}), encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "unsupported structured"):
            flow.review_spec(self.root, "demo", self.spec)

    def test_legacy_markdown_spec_remains_confirmable(self):
        self.start()
        spec = self.confirm()
        self.assertNotIn("contract_schema", spec)
        self.assertTrue(spec["sha256"])

    def test_review_spec_cli_is_read_only_and_confirmation_uses_review_digest(self):
        import contextlib
        import io
        self.start()
        self.structured_spec()
        output = io.StringIO()
        review_path = "out/expert/demo/reports/spec-review.json"
        with mock.patch.object(flow, "ROOT", self.root), \
                contextlib.redirect_stdout(output):
            self.assertEqual(flow.main(["review-spec", "--slug", "demo", "--spec", "spec.md",
                                        "--out", review_path, "--json"]), 0)
        review = json.loads(output.getvalue())["review"]
        self.assertTrue(review["user_confirmation_required"])
        self.assertEqual(json.loads((self.root / review_path).read_text(encoding="utf-8")), review)
        output = io.StringIO()
        with mock.patch.object(flow, "ROOT", self.root), \
                contextlib.redirect_stdout(output):
            self.assertEqual(flow.main(["confirm-spec", "--slug", "demo", "--spec", "spec.md",
                                        "--review-sha256", review["review_sha256"], "--confirm", "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue())["spec"]["reviewed_sha256"],
                         review["review_sha256"])

    def test_role_boundaries(self):
        self.start()
        self.confirm()
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "build", "PASS", "reviewer", build_id="B1")
        self.build()
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "review", "PASS", "firmware")
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "device", "PASS", "firmware")
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "build", "PASS", "product", build_id="B2")

    def test_order_and_evidence(self):
        self.start()
        self.confirm()
        self.build()
        with self.assertRaises(flow.FlowError):
            self.sim()
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing")
        self.review()
        self.sim()
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing")
        ev = self.evidence()
        flow.record_phase(self.root, "demo", "device", "PASS", "testing", evidence=ev,
                          vibe_receipt=self.vibe_receipt("B1", name="order-device"))
        self.assertEqual(flow.status(self.root, "demo")["phases"]["device"]["status"], "PASS")
        self.assertTrue(flow.status(self.root, "demo")["signed_off"])

    def test_spec_change_makes_downstream_stale(self):
        self.start()
        self.confirm()
        self.build()
        self.review()
        self.sim()
        self.confirm("# Spec v2\n- feature two\n")
        st = flow.status(self.root, "demo")
        self.assertEqual(st["phases"]["build"]["status"], "STALE")
        self.assertEqual(st["phases"]["review"]["status"], "STALE")
        self.assertEqual(st["phases"]["sim"]["status"], "STALE")
        self.assertFalse(st["ready"])
        with self.assertRaises(flow.FlowError):
            self.review()

    def test_new_build_makes_review_and_sim_stale(self):
        self.start()
        self.confirm()
        self.build("B1")
        self.review()
        self.sim()
        self.build("B2")
        st = flow.status(self.root, "demo")
        self.assertEqual(st["phases"]["build"]["status"], "PASS")
        self.assertEqual(st["phases"]["review"]["status"], "STALE")
        self.assertEqual(st["phases"]["sim"]["status"], "STALE")
        self.assertFalse(st["ready"])

    def test_handoff_blocks_until_new_build(self):
        self.start("quick")
        self.confirm()
        self.build("B1")
        item = flow.add_handoff(self.root, "demo", "device", "touch works only once")
        self.assertEqual(item["id"], "h-001")
        self.assertFalse(flow.status(self.root, "demo")["ready"])
        with self.assertRaises(flow.FlowError):
            flow.resolve_handoff(self.root, "demo", "h-001")
        self.build("B2")
        resolved = flow.resolve_handoff(self.root, "demo", "h-001")
        self.assertEqual(resolved["resolved_by_build"], "B2")
        self.assertTrue(flow.status(self.root, "demo")["ready"])

    def test_profiles_change_required_phases_not_safety(self):
        self.start("quick", "quick-demo")
        self.confirm(slug="quick-demo")
        flow.record_phase(self.root, "quick-demo", "build", "PASS", "firmware", build_id="Q1")
        quick = flow.status(self.root, "quick-demo")
        self.assertTrue(quick["ready"])
        self.assertFalse(quick["signed_off"])
        self.assertEqual(quick["phases"]["device"]["status"], "NOT RUN")
        self.assertIn("does_not_prove", quick["phases"]["device"]["evidence_scope"])
        self.assertIn("host simulator", quick["phases"]["sim"]["evidence_scope"]["proves"])
        self.start("thorough", "thorough-demo")
        self.confirm(slug="thorough-demo")
        flow.record_phase(self.root, "thorough-demo", "build", "PASS", "firmware", build_id="T1")
        thorough = flow.status(self.root, "thorough-demo")
        self.assertFalse(thorough["ready"])
        self.assertEqual(thorough["required_phases"], ["build", "review", "sim"])

    def test_failed_build_blocks_downstream_and_is_not_ready(self):
        self.start()
        self.confirm()
        self.build("B1", "FAIL")
        self.assertNotIn("bundle", flow.load_state(self.root, "demo")["phases"]["build"])
        with self.assertRaises(flow.FlowError):
            self.review()
        st = flow.status(self.root, "demo")
        self.assertEqual(st["phases"]["build"]["status"], "FAIL")
        self.assertFalse(st["ready"])
        self.build("B2", "PASS")
        self.review()
        self.assertTrue(flow.status(self.root, "demo")["phases"]["review"]["status"] == "PASS")

    def test_final_read_shows_stale_and_unverified(self):
        self.start()
        self.confirm()
        self.build("B1")
        self.review()
        self.sim()
        text, _report = flow.final_read(self.root, "demo")
        self.assertIn("Device tests", text)
        self.assertIn("device | NOT RUN", text)
        self.confirm("# Spec v2\n")
        text2, report = flow.final_read(self.root, "demo")
        self.assertIn("STALE", text2)
        self.assertFalse(report["ready"])
        self.assertEqual(report["phases"]["build"]["status"], "STALE")

    def test_code_change_makes_build_and_downstream_stale(self):
        source = self.root / "product_source.c"
        source.write_text("int value = 1;\n", encoding="utf-8")
        self.start()
        flow.set_inputs(self.root, "demo", "code", [source])
        self.confirm()
        self.build("B1")
        self.review()
        self.sim()
        self.assertTrue(flow.status(self.root, "demo")["ready"])
        source.write_text("int value = 2;\n", encoding="utf-8")
        st = flow.status(self.root, "demo")
        self.assertEqual(st["phases"]["build"]["status"], "STALE")
        self.assertEqual(st["phases"]["build"]["reason"], "code changed")
        self.assertEqual(st["phases"]["review"]["status"], "STALE")
        self.assertEqual(st["phases"]["sim"]["status"], "STALE")
        with self.assertRaises(flow.FlowError):
            self.review()
        self.build("B2")
        self.review()
        self.sim()
        self.assertEqual(flow.status(self.root, "demo")["phases"]["sim"]["status"], "PASS")

    def test_wiring_change_and_out_logs(self):
        wires = self.root / "wires.json"
        wires.write_text('{"fan": 5}\n', encoding="utf-8")
        src = self.root / "src"
        src.mkdir()
        (src / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
        (src / "out").mkdir()
        (src / "out" / "run.log").write_text("first\n", encoding="utf-8")
        self.start()
        flow.set_inputs(self.root, "demo", "wiring", [wires])
        flow.set_inputs(self.root, "demo", "code", [src])
        self.confirm()
        self.build()
        # Output/cache under an explicit input directory is not part of the digest.
        (src / "out" / "run.log").write_text("second\n", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["status"], "PASS")
        wires.write_text('{"fan": 6}\n', encoding="utf-8")
        st = flow.status(self.root, "demo")
        self.assertEqual(st["phases"]["build"]["status"], "STALE")
        self.assertEqual(st["phases"]["build"]["reason"], "wiring changed")

    def test_publish_is_bound_to_build_and_becomes_stale(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.record_publish(self.root, "demo")
        self.assertEqual(flow.status(self.root, "demo")["publish"]["status"], "PASS")
        self.build("B2")
        st = flow.status(self.root, "demo")
        self.assertEqual(st["publish"]["status"], "STALE")
        with self.assertRaises(flow.FlowError):
            flow.record_publish(self.root, "demo", build_id="B1")
        flow.record_publish(self.root, "demo", build_id="B2")
        self.assertEqual(flow.status(self.root, "demo")["publish"]["status"], "PASS")

    def test_pipeline_review_needs_another_executor(self):
        self.start()
        flow.assign(self.root, "demo", "firmware", "fw-a", routing="pipeline")
        flow.assign(self.root, "demo", "reviewer", "review-b")
        self.confirm()
        self.build()
        self.review()
        st = flow.status(self.root, "demo")
        self.assertEqual(st["phases"]["review"]["status"], "PASS")
        self.assertTrue(st["phases"]["review"]["independent"])
        self.assertTrue(st["review_independent"])
        self.build("B2")
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "review", "PASS", "reviewer",
                              executor="fw-a")

    def test_solo_self_review_is_not_independent_or_signed_off(self):
        self.start("thorough", "solo-demo")
        self.confirm(slug="solo-demo")
        flow.record_phase(self.root, "solo-demo", "build", "PASS", "firmware",
                          build_id="S1", executor="solo-a")
        flow.record_phase(self.root, "solo-demo", "review", "PASS", "reviewer",
                          executor="solo-a")
        st = flow.status(self.root, "solo-demo")
        self.assertEqual(st["phases"]["review"]["status"], "PASS")
        self.assertFalse(st["phases"]["review"]["independent"])
        self.assertFalse(st["review_independent"])
        self.assertFalse(st["ready"])
        self.assertFalse(st["signed_off"])

    def test_legacy_v1_state_remains_readable(self):
        self.start()
        self.confirm()
        self.build()
        path = flow.state_path(self.root, "demo")
        raw = path.read_text(encoding="utf-8")
        raw = raw.replace('"lsdk-expert-state/2"', '"lsdk-expert-state/1"')
        data = __import__("json").loads(raw)
        data.pop("routing", None)
        data.pop("assignments", None)
        data.pop("inputs", None)
        path.write_text(__import__("json").dumps(data), encoding="utf-8")
        st = flow.status(self.root, "demo")
        self.assertEqual(st["routing"], "solo")
        self.assertEqual(st["phases"]["build"]["status"], "PASS")

    def test_blocking_questions_hold_confirmation_and_new_builds(self):
        self.start()
        q = flow.add_question(self.root, "demo", "Which board revision is on the desk?")
        self.assertEqual(q["id"], "q-001")
        with self.assertRaises(flow.FlowError):
            self.confirm()
        flow.answer_question(self.root, "demo", "q-001", "V01")
        self.confirm()
        self.build("B1")
        q2 = flow.add_question(self.root, "demo", "Should a long press erase settings?")
        with self.assertRaises(flow.FlowError):
            self.build("B2")
        flow.answer_question(self.root, "demo", "q-002", "No")
        self.build("B2")
        flow.add_question(self.root, "demo", "Nice-to-have colour?", blocking=False)
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["status"], "PASS")
        self.assertEqual(flow.status(self.root, "demo")["blocking_questions"], [])

    def test_dispatch_bundle_is_small_and_bound(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.add_question(self.root, "demo", "Does the button work?")
        bundle = flow.dispatch_bundle(self.root, "demo", "reviewer")
        self.assertEqual(bundle["schema"], flow.HANDOFF_SCHEMA)
        self.assertEqual(bundle["to_role"], "reviewer")
        self.assertEqual(bundle["stage"], "code_review")
        self.assertEqual(bundle["build_id"], "B1")
        self.assertEqual(bundle["spec_sha256"], flow.status(self.root, "demo")["spec"]["sha256"])
        self.assertEqual(bundle["confirmed_spec"]["path"], "out/expert/demo/spec.md")
        self.assertEqual(bundle["confirmed_spec"]["sha256"], bundle["spec_sha256"])
        self.assertEqual(bundle["wiring_view"]["status"], "not_assessed")
        self.assertFalse(bundle["wiring_view"]["physical_verified"])
        self.assertEqual(bundle["wiring_view"]["proves"], [])
        self.assertEqual(bundle["wiring_view"]["variants"], [])
        self.assertRegex(bundle["input_sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(bundle["dispatch_id"], r"^[0-9a-f]{32}$")
        self.assertEqual([q["id"] for q in bundle["open_questions"]], ["q-001"])
        self.assertIn("allowed_write_paths", bundle)
        self.assertNotIn("messages", bundle)
        self.assertNotIn("transcript", bundle)

    def test_dispatch_packet_digest_binds_the_source_checked_wiring_view(self):
        self.start()
        self.connection_spec()
        spec_json = self.root / "spec-v2.json"
        spec_json.write_bytes(self.spec.read_bytes())
        review = flow.review_spec(self.root, "demo", spec_json)
        flow.confirm_spec(self.root, "demo", spec_json,
                          reviewed_sha256=review["review_sha256"])
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        packet_path = self.root / "out/expert/demo/reports/wiring-packet.json"
        packet_path.parent.mkdir(parents=True, exist_ok=True)
        packet["wiring_view"]["variants"][0]["connections"][0]["signal"] = "I2C2 SCL"
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        state = flow.load_state(self.root, "demo")
        with self.assertRaisesRegex(flow.FlowError, "input digest does not match"):
            flow._verified_handoff_packet(self.root, packet_path, "demo", "firmware", state)

    def test_legacy_dispatch_packet_can_be_read_when_no_sourced_wiring_view_exists(self):
        self.start()
        self.confirm()
        packet = flow.dispatch_bundle(self.root, "demo", "reviewer")
        packet["schema"] = flow.HANDOFF_SCHEMA_V1
        packet.pop("wiring_view")
        packet["input_sha256"] = flow._canonical_sha(flow._handoff_content(packet))
        packet_path = self.root / "out/expert/demo/reports/legacy-packet.json"
        packet_path.parent.mkdir(parents=True, exist_ok=True)
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        state = flow.load_state(self.root, "demo")
        accepted = flow._verified_handoff_packet(
            self.root, packet_path, "demo", "reviewer", state)
        self.assertEqual(accepted["dispatch_id"], packet["dispatch_id"])

    def test_legacy_dispatch_packet_cannot_skip_a_current_sourced_wiring_view(self):
        self.start()
        self.connection_spec()
        spec_json = self.root / "spec-v2.json"
        spec_json.write_bytes(self.spec.read_bytes())
        review = flow.review_spec(self.root, "demo", spec_json)
        flow.confirm_spec(self.root, "demo", spec_json,
                          reviewed_sha256=review["review_sha256"])
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        packet["schema"] = flow.HANDOFF_SCHEMA_V1
        packet.pop("wiring_view")
        packet["input_sha256"] = flow._canonical_sha(flow._handoff_content(packet))
        packet_path = self.root / "out/expert/demo/reports/legacy-packet.json"
        packet_path.parent.mkdir(parents=True, exist_ok=True)
        packet_path.write_text(json.dumps(packet), encoding="utf-8")
        state = flow.load_state(self.root, "demo")
        with self.assertRaisesRegex(flow.FlowError, "no source-checked wiring view"):
            flow._verified_handoff_packet(self.root, packet_path, "demo", "firmware", state)

    def test_dispatch_refuses_a_changed_confirmed_spec_copy(self):
        self.start()
        self.confirm()
        spec_path = flow.state_dir(self.root, "demo") / "spec.md"
        spec_path.write_text("changed after confirmation\n", encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "confirmed spec file changed"):
            flow.dispatch_bundle(self.root, "demo", "firmware")

    def test_dispatch_refuses_changed_sources_for_confirmed_structured_spec(self):
        self.start()
        self.connection_spec()
        spec_json = self.root / "spec-v2.json"
        spec_json.write_bytes(self.spec.read_bytes())
        review = flow.review_spec(self.root, "demo", spec_json)
        flow.confirm_spec(self.root, "demo", spec_json,
                          reviewed_sha256=review["review_sha256"])
        (self.root / "docs/development/ai-guide.md").write_text(
            "The touch wiring source was updated.\n", encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "confirmed spec sources changed"):
            flow.dispatch_bundle(self.root, "demo", "firmware")

    def test_dispatch_keeps_legacy_hash_only_spec_compatible(self):
        self.start()
        self.confirm()
        state_path = flow.state_path(self.root, "demo")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state["spec"].pop("file")
        state_path.write_text(json.dumps(state), encoding="utf-8")
        packet = flow.dispatch_bundle(self.root, "demo", "firmware")
        self.assertEqual(packet["spec_sha256"], state["spec"]["sha256"])
        self.assertIsNone(packet["confirmed_spec"])

    def test_dispatch_contract_matches_role_prompt_and_write_scope(self):
        self.start()
        self.confirm()
        self.build("B1")
        for role in flow.ROLES:
            with self.subTest(role=role):
                bundle = flow.dispatch_bundle(self.root, "demo", role)
                contract = bundle["role_contract"]
                self.assertEqual(contract["schema"], flow.ROLE_CONTRACT_SCHEMA)
                self.assertEqual(contract["role"], role)
                self.assertEqual(contract["allowed_write_paths"], bundle["allowed_write_paths"])
                self.assertEqual(contract["done_when"], bundle["done_when"])
                for key in ("focus", "inputs", "deliverables", "guardrails"):
                    self.assertTrue(contract[key])
                prompt = flow.agent_prompt(self.root, "demo", role)
                self.assertIn(contract["focus"], prompt)
                self.assertIn(contract["done_when"], prompt)
                check = flow.verify_write_scope(self.root, "demo", role,
                                                [contract["allowed_write_paths"][0] + "fixture.json"])
                self.assertTrue(check["ok"], check)

    def test_review_classifies_issues_and_blocks_with_handoffs(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.record_review(self.root, "demo", "FAIL", issues=[
            {"severity": "blocking", "cause": "Long press never opens confirm",
             "next": "Wire the long-press branch to the confirm page"},
            {"severity": "advisory", "cause": "Naming could be clearer"}])
        st = flow.status(self.root, "demo")
        self.assertEqual(st["phases"]["review"]["status"], "FAIL")
        self.assertEqual(st["review_summary"], {"toFix": 1, "worthALook": 1,
                                                "nothing": False})
        self.assertEqual(len(st["blocking_handoffs"]), 1)
        self.assertEqual(flow.load_state(self.root, "demo")["handoffs"][0]["issue_id"], "r-001")
        with self.assertRaises(flow.FlowError):
            flow.record_review(self.root, "demo", "PASS", issues=[
                {"severity": "advisory", "cause": "fine"}])
        self.build("B2")
        flow.resolve_handoff(self.root, "demo", st["blocking_handoffs"][0])
        flow.record_review(self.root, "demo", "PASS", issues=[
            {"severity": "advisory", "cause": "Naming could be clearer"}])
        st2 = flow.status(self.root, "demo")
        self.assertEqual(st2["phases"]["review"]["status"], "PASS")
        self.assertEqual(st2["review_summary"], {"toFix": 0, "worthALook": 1,
                                                 "nothing": False})

    def test_review_rejects_inconsistent_issue_verdict(self):
        self.start()
        self.confirm()
        self.build("B1")
        with self.assertRaises(flow.FlowError):
            flow.record_review(self.root, "demo", "PASS", issues=[
                {"severity": "blocking", "cause": "must not pass"}])
        with self.assertRaises(flow.FlowError):
            flow.record_review(self.root, "demo", "FAIL", issues=[
                {"severity": "advisory", "cause": "only advisory"}])

    def test_device_checklist_blocks_until_current_build_items_pass(self):
        self.start()
        self.confirm()
        self.build("B1")
        self.review()
        self.sim()
        flow.set_checklist(self.root, "demo", [
            {"id": "c-001", "feature": "show quiz", "expect": "question visible",
             "evidence_kind": "human", "acceptance_id": "AC-001"},
            {"id": "c-002", "feature": "answer quiz", "expect": "explanation appears",
             "evidence_kind": "human", "acceptance_id": "AC-002"}])
        st = flow.status(self.root, "demo")
        self.assertEqual(st["checklist"]["status"], "NOT RUN")
        self.assertEqual(st["checklist_blockers"], ["c-001", "c-002"])
        self.assertFalse(st["ready"])
        ev = self.evidence("check.log")
        with self.assertRaises(flow.FlowError):
            flow.record_checklist_item(self.root, "demo", "c-001", "PASS",
                                       actor="firmware", evidence=ev)
        with self.assertRaises(flow.FlowError):
            flow.record_checklist_item(self.root, "demo", "c-001", "PASS")
        with self.assertRaises(flow.FlowError):
            flow.record_phase(self.root, "demo", "device", "PASS", "testing", evidence=ev)
        manual_1, vibe_1, _ = self.manual_observation_record(
            acceptance_id="AC-001", name="checklist-human-one")
        manual_2, vibe_2, _ = self.manual_observation_record(
            acceptance_id="AC-002", name="checklist-human-two")
        flow.record_check_from_vibe(self.root, "demo", "c-001", vibe_1, manual_1)
        flow.record_check_from_vibe(self.root, "demo", "c-002", vibe_2, manual_2)
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["status"], "PASS")
        flow.record_phase(self.root, "demo", "device", "PASS", "testing", evidence=ev,
                          vibe_receipt=self.vibe_receipt("B1", name="checklist-device"))
        self.assertTrue(flow.status(self.root, "demo")["signed_off"])
        self.build("B2")
        st2 = flow.status(self.root, "demo")
        self.assertEqual(st2["checklist"]["status"], "STALE")
        self.assertEqual(st2["checklist"]["summary"]["STALE"], 2)
        self.assertFalse(st2["signed_off"])

    def test_cli_roundtrip_covers_the_new_stage_commands(self):
        import contextlib
        import io
        import json
        from unittest import mock

        def run(*argv):
            with mock.patch.object(flow, "ROOT", self.root), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                return flow.main(list(argv))

        self.assertEqual(run("start", "--slug", "cli", "--title", "CLI Demo",
                             "--profile", "thorough", "--routing", "pipeline"), 0)
        self.assertEqual(run("select-board", "--slug", "cli", "--target-id",
                             "L_CT4IT02_1698W_V01", "--confirm"), 0)
        self.assertEqual(run("assign", "--slug", "cli", "--role", "firmware",
                             "--executor", "fw-a"), 0)
        self.assertEqual(run("assign", "--slug", "cli", "--role", "reviewer",
                             "--executor", "review-b"), 0)
        self.spec.write_text("# CLI spec\n", encoding="utf-8")
        self.assertEqual(run("confirm-spec", "--slug", "cli", "--spec", str(self.spec),
                             "--confirm"), 0)
        build_handoff = flow.dispatch_bundle(self.root, "cli", "firmware")
        handoff_path = self.root / "out" / "expert" / "cli" / "firmware-handoff.json"
        handoff_path.parent.mkdir(parents=True, exist_ok=True)
        handoff_path.write_text(json.dumps(build_handoff), encoding="utf-8")
        self.assertEqual(run("record", "--slug", "cli", "--phase", "build",
                             "--role", "firmware", "--status", "PASS",
                             "--build-id", "CLI1", "--build-kind", "product",
                             "--artifact-bundle", self.make_bundle("CLI1"),
                             "--executor", "fw-agent", "--dispatch-packet",
                             "out/expert/cli/firmware-handoff.json",
                             "--session-id", "cli-session-1"), 0)
        review_handoff = flow.dispatch_bundle(self.root, "cli", "reviewer")
        review_handoff_path = self.root / "out" / "expert" / "cli" / "reviewer-handoff.json"
        review_handoff_path.write_text(json.dumps(review_handoff), encoding="utf-8")
        self.assertEqual(run("record-review", "--slug", "cli", "--status", "PASS",
                             "--executor", "review-b", "--dispatch-packet",
                             "out/expert/cli/reviewer-handoff.json",
                             "--session-id", "cli-review-session"), 0)
        self.assertEqual(run("record", "--slug", "cli", "--phase", "sim",
                             "--role", "testing", "--status", "PASS",
                             "--sim-receipt", self.sim_receipt(slug="cli", name="cli-sim")), 0)
        checklist = self.root / "checklist.json"
        checklist.write_text(json.dumps({"items": [
            {"id": "c-001", "feature": "show", "expect": "visible",
             "evidence_kind": "human", "acceptance_id": "AC-001"}]}), encoding="utf-8")
        self.assertEqual(run("set-checklist", "--slug", "cli", "--file", str(checklist)), 0)
        manual_record, strict_receipt, _ = self.manual_observation_record(
            build_id="CLI1", acceptance_id="AC-001", name="cli-manual", slug="cli")
        self.assertEqual(run("record-check", "--slug", "cli", "--id", "c-001",
                             "--status", "PASS", "--vibe-receipt", strict_receipt,
                             "--manual-record", manual_record), 0)
        self.assertEqual(run("record", "--slug", "cli", "--phase", "device",
                             "--role", "testing", "--status", "PASS",
                             "--vibe-receipt", self.vibe_receipt("CLI1", slug="cli", name="cli-device")), 0)
        self.assertEqual(run("dispatch", "--slug", "cli", "--to-role", "testing",
                             "--out", "out/expert/cli/handoff.json"), 0)
        self.assertTrue((self.root / "out" / "expert" / "cli" / "handoff.json").is_file())
        self.assertEqual(run("dispatch", "--slug", "cli", "--to-role", "testing",
                             "--out", "docs/unrelated.json"), 1)
        with mock.patch.object(flow, "ROOT", self.root):
            st = flow.status(self.root, "cli")
            self.assertTrue(st["signed_off"])
            self.assertEqual(st["routing"], "pipeline")
        self.assertEqual(st["phases"]["device"]["build_kind"], "product")
        self.assertEqual(st["phases"]["build"]["dispatch_id"], build_handoff["dispatch_id"])
        self.assertEqual(st["phases"]["review"]["session_id"], "cli-review-session")

    def test_claim_gate_rejects_status_card_when_expert_flow_is_stale(self):
        import check_claims

        card = ("# 状态卡：联调\n\n## 四行体检\n\n"
                "- Build: PASS\n- Host tests: PASS\n- Device tests: PASS\n")
        self.start()
        self.confirm()
        self.build("B1")
        self.review()
        self.sim()
        # No device evidence yet: the card's three PASS lines cannot be true.
        items = check_claims.verify_expert(card, self.root, "demo")
        self.assertTrue(any(level == "FAIL" for _w, level, _d in items), items)
        ev = self.evidence("claim-device.log")
        flow.record_phase(self.root, "demo", "device", "PASS", "testing", evidence=ev,
                          vibe_receipt=self.vibe_receipt("B1", name="claim-device"))
        items = check_claims.verify_expert(card, self.root, "demo")
        self.assertFalse(any(level == "FAIL" for _w, level, _d in items), items)
        self.build("B2")
        items = check_claims.verify_expert(card, self.root, "demo")
        self.assertTrue(any(level == "FAIL" for _w, level, _d in items), items)

    def test_ui_bench_json_is_accepted_as_testing_evidence(self):
        self.start()
        self.confirm()
        self.build("B1")
        self.review()
        self.sim()
        flow.set_checklist(self.root, "demo", [
            {"id": "c-001", "feature": "tap quiz", "expect": "answer shows",
             "evidence_kind": "ui_bench"}])
        log = self.root / "ui-bench.log"
        log.write_text("[capture] sent AT+TOUCH 10,20\nACK\nanswer shown\n", encoding="utf-8")
        result = self.root / "ui-bench.json"
        receipt = {"schema": "lsdk-ui-bench/1", "ok": True, "action": "tap",
                   "stack": "lvgl", "command": "AT+TOUCH 10,20", "expected_ack": "ACK",
                   "expected_log": "answer shown", "log": str(log), "exit_code": 0}
        result.write_text(json.dumps(receipt), encoding="utf-8")
        receipt["expected_log"] = "different expected text"
        result.write_text(json.dumps(receipt), encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "needs bench_expect"):
            flow.record_check_from_ui_bench(self.root, "demo", "c-001", result)

        flow.set_checklist(self.root, "demo", [{"id": "c-001", "feature": "tap quiz",
                                                  "expect": "answer shows",
                                                  "evidence_kind": "ui_bench",
                                                  "bench_expect": "answer shown"}])
        with self.assertRaisesRegex(flow.FlowError, "does not match this checklist"):
            flow.record_check_from_ui_bench(self.root, "demo", "c-001", result)

        receipt["expected_log"] = "answer shown"
        result.write_text(json.dumps(receipt), encoding="utf-8")
        flow.record_check_from_ui_bench(self.root, "demo", "c-001", result)
        st = flow.status(self.root, "demo")
        self.assertEqual(st["checklist"]["items"][0]["status"], "PASS")
        self.assertEqual(st["checklist"]["items"][0]["evidence"]["path"], "ui-bench.json")
        result.write_text(json.dumps(receipt) + " ", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "STALE")
        result.write_text(json.dumps(receipt), encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "PASS")
        log.write_text("[capture] sent AT+TOUCH 10,20\nACK\nno matching state\n", encoding="utf-8")
        st = flow.status(self.root, "demo")
        self.assertEqual(st["checklist"]["items"][0]["status"], "STALE")
        self.assertEqual(st["checklist"]["items"][0]["reason"], "checklist evidence changed or is missing")
        receipt["ok"] = False
        result.write_text(json.dumps(receipt), encoding="utf-8")
        with self.assertRaises(flow.FlowError):
            flow.record_check_from_ui_bench(self.root, "demo", "c-001", result)

    def test_checklist_pass_is_revoked_when_its_evidence_changes(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{"id": "c-001", "feature": "show screen",
                                                  "expect": "screen shows result",
                                                  "evidence_kind": "human",
                                                  "acceptance_id": "AC-001"}])
        manual, vibe, observed = self.manual_observation_record(name="checklist-stale-human")
        flow.record_check_from_vibe(self.root, "demo", "c-001", vibe, manual)
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "PASS")
        observed.write_text("changed after the testing verdict\n", encoding="utf-8")
        item = flow.status(self.root, "demo")["checklist"]["items"][0]
        self.assertEqual(item["status"], "STALE")
        self.assertEqual(item["reason"], "checklist evidence changed or is missing")

    def test_at_check_requires_current_vibe_at_record_for_the_acceptance(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{
            "id": "c-at", "feature": "query firmware identity", "expect": "AT identity matches",
            "evidence_kind": "at", "acceptance_id": "AC-001"}])
        arbitrary = self.evidence("arbitrary-at.log")
        with self.assertRaisesRegex(flow.FlowError, "type-specific validated receipt"):
            flow.record_checklist_item(self.root, "demo", "c-at", "PASS", evidence=arbitrary)

        wrong = self.strict_vibe_receipt(acceptance_id="AC-002", name="wrong-at-acceptance")
        with self.assertRaisesRegex(flow.FlowError, "no PASS at record for acceptance"):
            flow.record_check_from_vibe(self.root, "demo", "c-at", wrong)

        receipt = self.strict_vibe_receipt(name="matching-at-acceptance")
        result = flow.record_check_from_vibe(self.root, "demo", "c-at", receipt)
        self.assertEqual(result["vibe_record_id"], "matching-at-acceptance-check")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "PASS")
        path = self.root / receipt
        path.write_text(path.read_text(encoding="utf-8") + " ", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "STALE")

    def test_failed_at_record_is_preserved_and_revalidated_as_fail(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{
            "id": "c-at-fail", "feature": "query firmware identity", "expect": "ATI identity matches",
            "evidence_kind": "at", "acceptance_id": "AC-001"}])
        failed = self.strict_vibe_receipt(check="at", check_status="FAIL",
                                          log_text="ATI: unexpected identity\n", name="failed-at")
        with self.assertRaisesRegex(flow.FlowError, "needs a strict vibe.py PASS receipt"):
            flow.record_check_from_vibe(self.root, "demo", "c-at-fail", failed, expected_status="PASS")
        inconsistent = json.loads((self.root / failed).read_text(encoding="utf-8"))
        inconsistent.update(verdict="PASS", exit_code=0, delivery_complete=True)
        inconsistent["coverage"]["complete"] = True
        inconsistent["records"][1].update(status="PASS", exit_code=0)
        inconsistent_path = self.root / "out/inconsistent-at/verdict.json"
        inconsistent_path.parent.mkdir(parents=True, exist_ok=True)
        inconsistent_path.write_text(json.dumps(inconsistent), encoding="utf-8")
        with self.assertRaisesRegex(flow.FlowError, "strict vibe verdict does not match"):
            flow.record_check_from_vibe(self.root, "demo", "c-at-fail",
                                        inconsistent_path.relative_to(self.root).as_posix(),
                                        expected_status="FAIL")
        result = flow.record_check_from_vibe(self.root, "demo", "c-at-fail", failed,
                                             expected_status="FAIL")
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "FAIL")
        receipt = self.root / failed
        receipt.write_text(receipt.read_text(encoding="utf-8") + " ", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "STALE")

    def test_cli_records_a_typed_failed_check_with_its_failed_receipt(self):
        import contextlib
        import io

        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{
            "id": "c-at-fail", "feature": "query firmware identity", "expect": "ATI identity matches",
            "evidence_kind": "at", "acceptance_id": "AC-001"}])
        failed = self.strict_vibe_receipt(check="at", check_status="FAIL", name="cli-failed-at")
        with mock.patch.object(flow, "ROOT", self.root), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            result = flow.main(["record-check", "--slug", "demo", "--id", "c-at-fail",
                                "--status", "FAIL", "--vibe-receipt", failed, "--json"])
        self.assertEqual(result, 0)
        item = flow.status(self.root, "demo")["checklist"]["items"][0]
        self.assertEqual(item["status"], "FAIL")

    def test_log_check_requires_literal_match_in_the_bound_boot_log(self):
        self.start()
        self.confirm()
        self.build("B1")
        with self.assertRaisesRegex(flow.FlowError, "needs evidence_match"):
            flow.set_checklist(self.root, "demo", [{
                "id": "c-log", "feature": "boot message", "expect": "ready shown",
                "evidence_kind": "log", "acceptance_id": "AC-001"}])
        flow.set_checklist(self.root, "demo", [{
            "id": "c-log", "feature": "boot message", "expect": "ready shown",
            "evidence_kind": "log", "evidence_match": "APP_READY=1", "acceptance_id": "AC-001"}])
        absent = self.strict_vibe_receipt(check="boot", acceptance_id="AC-001",
                                          log_text="other boot line\n", name="log-no-match")
        with self.assertRaisesRegex(flow.FlowError, "does not contain evidence_match"):
            flow.record_check_from_vibe(self.root, "demo", "c-log", absent)
        matched = self.strict_vibe_receipt(check="boot", acceptance_id="AC-001",
                                           log_text="boot\nAPP_READY=1\n", name="log-match")
        flow.record_check_from_vibe(self.root, "demo", "c-log", matched)
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "PASS")
        receipt = json.loads((self.root / matched).read_text(encoding="utf-8"))
        Path(self.root / receipt["records"][1]["artifacts"][0]["path"]).write_text(
            "APP_READY=0\n", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "STALE")

    def test_log_check_records_failure_when_exact_success_marker_is_absent(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{
            "id": "c-log-fail", "feature": "boot ready marker", "expect": "ready marker appears",
            "evidence_kind": "log", "evidence_match": "APP_READY=1", "acceptance_id": "AC-001"}])
        failed = self.strict_vibe_receipt(check="boot", check_status="FAIL",
                                          log_text="boot started\nAPP_READY=0\n", name="failed-log")
        result = flow.record_check_from_vibe(self.root, "demo", "c-log-fail", failed,
                                             expected_status="FAIL")
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "FAIL")
        log = self.root / json.loads((self.root / failed).read_text(encoding="utf-8"))["records"][1]["artifacts"][0]["path"]
        log.write_text("boot started\nAPP_READY=1\n", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "STALE")

    def test_human_check_requires_same_run_package_device_and_variant_observation(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{
            "id": "c-human", "feature": "open the requested page", "expect": "page is visible",
            "evidence_kind": "human", "acceptance_id": "AC-001", "variant_id": "v02"}])
        arbitrary = self.evidence("arbitrary-human.png")
        with self.assertRaisesRegex(flow.FlowError, "type-specific validated receipt"):
            flow.record_checklist_item(self.root, "demo", "c-human", "PASS", evidence=arbitrary)
        wrong_variant, wrong_vibe, _ = self.manual_observation_record(
            name="human-wrong-variant", variant_id="v01")
        with self.assertRaisesRegex(flow.FlowError, "does not match the checklist variant"):
            flow.record_check_from_vibe(self.root, "demo", "c-human", wrong_vibe, wrong_variant)
        manual, vibe, _ = self.manual_observation_record(name="human-right-variant", variant_id="v02")
        flow.record_check_from_vibe(self.root, "demo", "c-human", vibe, manual)
        item = flow.status(self.root, "demo")["checklist"]["items"][0]
        self.assertEqual(item["status"], "PASS")
        self.assertEqual(item["manual_record_id"], json.loads((self.root / manual).read_text())["id"])

    def test_human_failed_observation_is_preserved_with_bound_device_evidence(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{
            "id": "c-human-fail", "feature": "open requested page", "expect": "page is visible",
            "evidence_kind": "human", "acceptance_id": "AC-001"}])
        manual, vibe, _ = self.manual_observation_record(
            name="human-failed-observation", observation_status="FAIL")
        result = flow.record_check_from_vibe(self.root, "demo", "c-human-fail", vibe, manual,
                                             expected_status="FAIL")
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["items"][0]["status"], "FAIL")

    def test_other_evidence_kind_cannot_claim_pass(self):
        self.start()
        self.confirm()
        self.build("B1")
        flow.set_checklist(self.root, "demo", [{
            "id": "c-other", "feature": "unclassified evidence", "expect": "result observed",
            "evidence_kind": "other"}])
        with self.assertRaisesRegex(flow.FlowError, "has no PASS verifier"):
            flow.record_checklist_item(self.root, "demo", "c-other", "PASS", evidence=self.evidence())

    def test_feature_status_follows_spec_and_current_build(self):
        src = self.root / "feature_src.c"
        src.write_text("int x = 1;\n", encoding="utf-8")
        self.start()
        flow.set_features(self.root, "demo", [{"id": "f-001", "title": "答题反馈"}])
        self.assertEqual(flow.status(self.root, "demo")["features"][0]["status"], "draft")
        self.confirm()
        flow.set_inputs(self.root, "demo", "code", [src])
        self.build("B1")
        self.assertEqual(flow.status(self.root, "demo")["features"][0]["status"], "built")
        src.write_text("int x = 2;\n", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["features"][0]["status"], "stale")
        self.build("B2")
        self.assertEqual(flow.status(self.root, "demo")["features"][0]["status"], "built")

    def test_checklist_can_be_initialised_from_features(self):
        self.start()
        flow.set_features(self.root, "demo", [
            {"id": "f-001", "title": "显示问题", "expect": "屏上出现题目",
             "evidence_kind": "ui_bench"},
            {"id": "f-002", "title": "答题反馈", "evidence_kind": "at"}])
        self.confirm()
        checklist = flow.checklist_from_features(self.root, "demo")
        self.assertEqual([i["feature_id"] for i in checklist["items"]],
                         ["f-001", "f-002"])
        self.assertEqual([i["evidence_kind"] for i in checklist["items"]],
                         ["ui_bench", "at"])
        self.assertEqual(checklist["items"][0]["expect"], "屏上出现题目")
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["status"], "NOT RUN")

    def test_next_action_names_the_owner_for_each_gap(self):
        self.start("thorough", "next-demo")
        self.confirm(slug="next-demo")
        self.assertEqual(flow.next_action(self.root, "next-demo")["role"], "firmware")
        self.build("N1", slug="next-demo", executor="fw-a")
        flow.record_phase(self.root, "next-demo", "review", "PASS", "reviewer",
                          executor="review-b")
        self.sim(slug="next-demo")
        self.assertEqual(flow.next_action(self.root, "next-demo")["action"], "device-test")
        flow.record_phase(self.root, "next-demo", "device", "PASS", "testing",
                          vibe_receipt=self.vibe_receipt("N1", slug="next-demo", name="next-device"))
        self.assertEqual(flow.next_action(self.root, "next-demo")["action"], "done")

    def test_orchestrate_materializes_reviewer_packet_and_keeps_state_unchanged(self):
        self.start()
        self.confirm()
        self.build("B1")
        before = flow.state_path(self.root, "demo").read_bytes()

        result = flow.orchestrate(self.root, "demo", execute=False)

        self.assertEqual(result["schema"], "lsdk-expert-orchestration/1")
        self.assertEqual(result["next"]["role"], "reviewer")
        self.assertEqual(result["adapter"], "codex-reviewer")
        self.assertEqual(result["status"], "NOT RUN")
        self.assertFalse(result["automatic_phase_verdict"])
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)
        packet = self.root / result["packet"]["path"]
        self.assertTrue(packet.is_file())
        receipt = self.root / result["receipt"]["path"]
        self.assertTrue(receipt.is_file())

    def test_orchestrate_product_stage_emits_manual_not_run_receipt(self):
        self.start()
        before = flow.state_path(self.root, "demo").read_bytes()

        result = flow.orchestrate(self.root, "demo", execute=True)

        self.assertEqual(result["next"]["role"], "product")
        self.assertEqual(result["adapter"], "manual-product")
        self.assertEqual(result["status"], "NOT RUN")
        receipt = self.root / result["receipt"]["path"]
        document = json.loads(receipt.read_text(encoding="utf-8"))
        self.assertEqual(document["status"], "NOT RUN")
        self.assertFalse(document["automatic_phase_verdict"])
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_orchestrate_selects_worktree_for_firmware_and_forwards_execute_without_state_write(self):
        self.start()
        self.confirm()
        before = flow.state_path(self.root, "demo").read_bytes()
        calls = []

        def fake_worktree(root, packet, **kwargs):
            calls.append((root, packet, kwargs))
            return {"status": "PROPOSED", "receipt": {"path": "proposal-receipt.json"}}

        result = flow.orchestrate(self.root, "demo", execute=True, timeout=42,
                                  _worktree_run=fake_worktree)

        self.assertEqual(result["next"]["role"], "firmware")
        self.assertEqual(result["adapter"], "codex-worktree")
        self.assertEqual(result["status"], "PROPOSED")
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][2]["execute"])
        self.assertEqual(calls[0][2]["timeout"], 42)
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_orchestrate_resume_reuses_packet_and_revalidates_current_inputs(self):
        self.start()
        self.confirm()
        self.build("B1")
        before = flow.state_path(self.root, "demo").read_bytes()
        first = flow.orchestrate(self.root, "demo", execute=False)
        packet_path = self.root / first["packet"]["path"]
        packet = json.loads(packet_path.read_text(encoding="utf-8"))

        resumed = flow.orchestrate(self.root, "demo", execute=False,
                                   resume=packet["dispatch_id"])

        self.assertEqual(resumed["resume_dispatch_id"], packet["dispatch_id"])
        self.assertEqual(resumed["packet"]["path"], first["packet"]["path"])
        self.assertEqual(resumed["next"], first["next"])
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_orchestrate_resume_rejects_packet_after_input_drift(self):
        source = self.root / "source.c"
        source.write_text("int value = 1;\n", encoding="utf-8")
        self.start()
        self.confirm()
        flow.set_inputs(self.root, "demo", "code", [source])
        first = flow.orchestrate(self.root, "demo", execute=False)
        packet = json.loads((self.root / first["packet"]["path"]).read_text(encoding="utf-8"))
        self.assertEqual(first["next"]["role"], "firmware")
        source.write_text("int value = 2;\n", encoding="utf-8")

        with self.assertRaisesRegex(flow.FlowError, "resume packet source revisions changed"):
            flow.orchestrate(self.root, "demo", execute=False,
                             resume=packet["dispatch_id"])

    def test_orchestrate_user_or_done_step_only_returns_a_plan(self):
        self.start()
        flow.add_question(self.root, "demo", "Which board is selected?", blocking=True)
        before = flow.state_path(self.root, "demo").read_bytes()

        result = flow.orchestrate(self.root, "demo", execute=True)

        self.assertEqual(result["next"]["role"], "user")
        self.assertIsNone(result["packet"])
        self.assertIsNone(result["adapter"])
        self.assertEqual(result["status"], "PLANNED")
        self.assertEqual(flow.state_path(self.root, "demo").read_bytes(), before)

    def test_write_scope_catches_role_overreach(self):
        self.start()
        product_ok = flow.verify_write_scope(
            self.root, "demo", "product", ["docs/product/capabilities.md"])
        self.assertTrue(product_ok["ok"])
        product_bad = flow.verify_write_scope(
            self.root, "demo", "product", ["examples/x/app.c"])
        self.assertFalse(product_bad["ok"])
        self.assertEqual(product_bad["violations"][0]["path"], "examples/x/app.c")
        reviewer_ok = flow.verify_write_scope(
            self.root, "demo", "reviewer", ["out/expert/demo/reports/review/r1.json"])
        self.assertTrue(reviewer_ok["ok"])
        reviewer_bad = flow.verify_write_scope(
            self.root, "demo", "reviewer", [".agents/tools/product/expert_flow.py"])
        self.assertFalse(reviewer_bad["ok"])
        outside = flow.verify_write_scope(self.root, "demo", "testing", ["../escape.txt"])
        self.assertFalse(outside["ok"])

    def test_agent_prompt_is_self_contained_and_role_specific(self):
        self.start()
        self.confirm()
        self.build("B1")
        text = flow.agent_prompt(self.root, "demo", "reviewer")
        self.assertIn("# LSDK 三专家任务：reviewer（code_review）", text)
        self.assertIn("record-review", text)
        self.assertIn("out/expert/demo/reports/review/", text)
        self.assertIn("只读当前构建代码", text)
        self.assertNotIn("transcript", text)
        self.assertLess(len(text.encode("utf-8")), 5000)
        product_text = flow.agent_prompt(self.root, "demo", "product")
        self.assertIn("板级连接逐项记录", product_text)
        self.assertIn("连接来源摘录未覆盖", product_text)

    def test_golden_quick_solo_discloses_missing_independent_review(self):
        self.start("quick", "solo-golden")
        self.confirm(slug="solo-golden")
        flow.record_phase(self.root, "solo-golden", "build", "PASS", "firmware",
                          build_id="G1", executor="solo-a")
        flow.record_phase(self.root, "solo-golden", "review", "PASS", "reviewer",
                          executor="solo-a")
        st = flow.status(self.root, "solo-golden")
        self.assertTrue(st["ready"])
        self.assertFalse(st["signed_off"])
        self.assertFalse(st["review_independent"])
        self.assertFalse(st["phases"]["review"]["independent"])

    def test_golden_ambiguous_spec_requires_an_answer_before_confirmation(self):
        self.start()
        flow.add_question(self.root, "demo", "这张屏是板载还是外接？", blocking=True)
        with self.assertRaises(flow.FlowError):
            self.confirm()
        flow.answer_question(self.root, "demo", "q-001", "板载")
        self.confirm()
        self.assertEqual(flow.status(self.root, "demo")["blocking_questions"], [])
        self.build("A1")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["status"], "PASS")

    def test_golden_device_fail_handoff_requires_new_build_and_retest(self):
        src = self.root / "golden_src.c"
        src.write_text("int state = 0;\n", encoding="utf-8")
        self.start()
        flow.set_inputs(self.root, "demo", "code", [src])
        self.confirm()
        self.build("B1")
        self.review()
        self.sim()
        flow.set_checklist(self.root, "demo", [
            {"id": "c-001", "feature": "确认页", "expect": "点击后出现确认",
             "evidence_kind": "human", "acceptance_id": "AC-001"}])
        ev = self.evidence("golden-device.log")
        manual, vibe, _ = self.manual_observation_record(build_id="B1", name="golden-manual-first")
        flow.record_check_from_vibe(self.root, "demo", "c-001", vibe, manual)
        flow.record_phase(self.root, "demo", "device", "FAIL", "testing")
        h = flow.add_handoff(self.root, "demo", "device", "点击未出现确认页")
        self.assertFalse(flow.status(self.root, "demo")["ready"])
        src.write_text("int state = 1;\n", encoding="utf-8")
        self.assertEqual(flow.status(self.root, "demo")["phases"]["build"]["status"], "STALE")
        self.build("B2")
        flow.resolve_handoff(self.root, "demo", h["id"])
        self.review()
        self.sim()
        self.assertEqual(flow.status(self.root, "demo")["checklist"]["status"], "STALE")
        manual2, vibe2, _ = self.manual_observation_record(build_id="B2", name="golden-manual-retest")
        flow.record_check_from_vibe(self.root, "demo", "c-001", vibe2, manual2)
        flow.record_phase(self.root, "demo", "device", "PASS", "testing", evidence=ev,
                          vibe_receipt=self.vibe_receipt("B2", name="golden-device"))
        st = flow.status(self.root, "demo")
        self.assertTrue(st["signed_off"])
        self.assertEqual(st["phases"]["device"]["build_id"], "B2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
