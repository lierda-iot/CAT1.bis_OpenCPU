#!/usr/bin/env python3
"""Host subprocess tests; certified-build and USB evidence are explicit fixtures."""
import contextlib
import base64
import copy
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from product import wish
from lsdk import png

sys.path.insert(0, str(ROOT / "tools/flashtools/flash_cli"))
import logo_show_core


class WishTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="wish-fixture-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run_id = "fixture-run"
        self.device = "usb-" + hashlib.sha256(b"fixture-usb-serial").hexdigest()
        self.package = "a" * 64
        self.card = ("# Fixture\n\n## Q1\nDisplay a counter.\n\n## Q2\nPress to increment.\n\n"
                     "## Q3\nNo persistence.\n\n## Q4\nDisplay error.\n\n## Q5\nNo assets.\n\n"
                     "## Q6\n- \u663e\u793a\u8ba1\u6570 0\n\n## \u660e\u786e\u4e0d\u505a\nNo network.\n")
        self.write("intent.md", self.card)
        self.write("examples/fixture/source.c", "int fixture_value = 0;\n")
        self.json("tools/flashtools/flash_cli/specs/identity.json",
                  {"ready": {"command": "AT"}, "checks": [{"command": "ATI", "expect": ["fixture"]}]})
        for path in (".agents/tools/product/intent_card.py", ".agents/tools/contextpack/ctx.py",
                     ".agents/tools/build/check_app_combo.py", ".agents/tools/build/check_assets.py",
                     ".agents/tools/build/artifact_bundle.py"):
            self.script(path)
        self.plan = self.derive()
        self.json("plan.json", self.plan)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(wish.task_plan, "make_plan", side_effect=lambda *args, **kwargs: self.derive()).start()
        mock.patch.object(wish.task_plan, "validate_plan", side_effect=self.validate_plan).start()
        self.verifier = mock.patch.object(wish.artifact_bundle, "verify_bundle", side_effect=self.verify_bundle).start()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return path

    def json(self, name, value):
        return self.write(name, json.dumps(value, ensure_ascii=False, sort_keys=True))

    def script(self, name, code=0, message="fixture host subprocess executed"):
        return self.write(name, "import sys\nprint(" + repr(message) + ")\nsys.exit(" + str(code) + ")\n")

    def inventory(self, serial_number="fixture-usb-serial"):
        port = SimpleNamespace(description="Lierda At Port", serial_number=serial_number,
                               device="fixture-port")
        tools = SimpleNamespace(list_ports=SimpleNamespace(comports=lambda: [port]))
        return mock.patch.dict(sys.modules, {"serial": SimpleNamespace(tools=tools),
                                             "serial.tools": tools})

    def derive(self):
        intent = wish.delivery_contract.normalize_intent("intent.md", self.root)
        requirements = [{"id": "R-" + name, "acceptance_id": "AC-001", "required": True,
                         "kind": kind, "check": name, "applicability": "explicit fixture requirement"}
                        for name, kind in (("build", "build"), ("host", "host"),
                                           ("boot", "device"), ("at", "device"), ("manual", "manual"))]
        source = intent["source"]
        commands = {"card": ["python", ".agents/tools/product/intent_card.py", "intent.md", "--json"],
                    "capabilities": ["python", ".agents/tools/contextpack/ctx.py", "capabilities", "--brief"],
                    "combo": ["python", ".agents/tools/build/check_app_combo.py", "--mode", "demo", "--json"],
                    "assets": ["python", ".agents/tools/build/check_assets.py"]}
        scripts = {name: wish.evidence.digest(self.root / command[1]) for name, command in commands.items()}
        return {"schema": "lsdk-task-plan/1", "dry_run": True, "execution_allowed": False,
                "status": "ready", "decision": "supported", "source": source, "intent": intent,
                "recipe": {"id": "existing-page", "version": 1},
                "request": {"schema": "lsdk-task-request/1", "recipe": "existing-page",
                            "parameters": {"page": "quiz", "change": "reuse"}},
                "board": {"project": "fixture", "modem": "fixture-modem", "modem_pkg": "fixture-pkg"},
                "effective_configuration": {}, "environment": {"device": "unknown"}, "resources": [],
                "sources": [], "input_sha256": wish.evidence.canonical_digest([source, scripts]),
                "delivery_contract": wish.delivery_contract.make_contract(intent, requirements),
                "steps": [{"id": name, "kind": "host", "argv": command} for name, command in commands.items()]}

    def validate_plan(self, plan, **kwargs):
        if plan != self.derive():
            raise wish.task_plan.PlanError("fixture plan is stale or tampered")
        return plan

    def call(self, command, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = wish.main([command, "--run-id", self.run_id, *arguments], root=self.root)
        document = json.loads(output.getvalue()) if output.getvalue().strip() else None
        return code, document, errors.getvalue()

    def handoff(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = wish.main(["status", "--handoff", *arguments], root=self.root)
        return code, output.getvalue().splitlines()

    def state(self):
        return json.loads((self.root / "out" / ("wish-" + self.run_id) / "state.json").read_text(encoding="utf-8"))

    def record(self, name, kind, script=".agents/tools/build/check_assets.py"):
        return wish.evidence.run_check([sys.executable, script], "external/" + name + ".log",
                    run_id=self.run_id, intent_sha256=wish.evidence.digest(self.root / "intent.md"),
                    check=name, kind=kind, acceptance_ids=["AC-001"], root=self.root)

    def prepare_bundle(self):
        record = self.record("build", "build")
        record.update(executor="artifact_bundle.py", id="fixture-native-build")
        self.json("out/fixture-bundle/inputs.json", {"requirement": self.plan["source"], "resources": []})
        self.json("out/fixture-bundle/effective.json", {
            "PROJECT": {"value": "fixture"}, "MODEM": {"value": "fixture-modem"},
            "MODEMPKG": {"value": "fixture-pkg"}, "BUILD_MODE": {"value": "demo"}})
        manifest = {"schema": "lsdk-artifact-bundle/1", "run_id": self.run_id, "files": {}}
        for role in ("inputs", "effective"):
            metadata = wish.evidence.artifact(self.root / "out/fixture-bundle" / (role + ".json"), self.root)
            metadata["path"] = role + ".json"
            metadata.pop("role")
            manifest["files"][role] = {"record": metadata, "scope": "bundle"}
        self.json("out/fixture-bundle/bundle.json", manifest)
        self.json("out/fixture-bundle/record.json", record)
        self.write("out/fixture-bundle/payload.binpkg", "fixture package; never flash\n")
        self.package = wish.evidence.digest(self.root / "out/fixture-bundle/payload.binpkg")

    def verify_bundle(self, path, root):
        directory = self.root / path
        if not (directory / "record.json").is_file():
            return {"ok": False, "certified": False}
        return {"ok": True, "certified": True, "run_id": self.run_id,
                "manifest_sha256": wish.evidence.digest(directory / "bundle.json"),
                "package": {"sha256": self.package},
                "record": json.loads((directory / "record.json").read_text(encoding="utf-8"))}

    def prepare_receipts(self, resources=True):
        records = [self.record("host", "host")]
        for name in ("boot", "at", "manual"):
            record = self.record(name, "device")
            record.update(executor="vibe.py", id="fixture-" + name, device_id=self.device,
                          device_binding="flash_verified_this_run", package_sha256=self.package,
                          fixture="device and observation simulation; no hardware was used")
            if name == "manual":
                record["kind"] = "manual"
                record["observation"] = {"action": "fixture screen shows counter 0", "observed_at": record["finished_at"],
                                         "method": "explicit host fixture", "firmware_sha256": self.package}
                if resources:
                    record["resource_not_applicable"] = {
                        "resource-request": "fixture has no media resources",
                        "runtime": "fixture has no allocation or runtime memory budget",
                        "page-live": "fixture page is covered by explicit observation above"}
            records.append(record)
        self.json("external/receipt.json", {"records": records})

    def test_plan_executes_nothing_and_run_is_host_only(self):
        with mock.patch.object(wish.evidence, "run_check", wraps=wish.evidence.run_check) as runner:
            code, output, _ = self.call("plan", "--plan", "plan.json")
            self.assertEqual(code, 0)
            self.assertEqual(runner.call_count, 0)
            self.assertFalse(output["complete"])
            code, output, _ = self.call("resume")
            self.assertEqual(code, 1)
            self.assertEqual(runner.call_count, 4)
            self.assertEqual(output["completed"], ["planned", "prechecked"])
            self.assertEqual(output["stages"]["built"]["status"], "not_run")
            self.assertTrue(all("fixture host subprocess" in (self.root / item["artifacts"][0]["path"]).read_text()
                                for item in output["records"]))

    def preview_plan(self, mode="gif"):
        self.plan["recipe"] = {"id": "logo", "version": 1}
        self.plan["status"] = "blocked"
        self.plan["board"] = None
        self.plan["request"] = {"schema": "lsdk-task-request/1", "recipe": "logo",
                                "parameters": {"mode": mode, "asset": None}}
        relative = logo_show_core.DEFAULT_GIF if mode == "gif" else logo_show_core.DEFAULT_FRAME
        source = self.root / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
                           if mode == "gif" else b"\x00\xf8" * (360 * 360))
        self.plan["request"]["parameters"]["asset"] = relative.as_posix()
        selected = logo_show_core.select(self.root, kind=mode)
        self.json(".agents/tools/assets/manifest.json", {"schema": "lsdk-assets/1", "assets": [
            {"path": relative.as_posix(), "sha256": selected.tag, "bytes": len(selected.payload)}]})
        self.plan["resources"] = [{"id": "selected-asset", **selected.record(self.root)}]
        self.derive = lambda: copy.deepcopy(self.plan)
        self.json("plan.json", self.plan)
        return source

    def test_preview_gif_without_board_never_executes_host_or_device(self):
        source = self.preview_plan()
        with mock.patch.object(wish.evidence, "run_check", side_effect=AssertionError("no subprocess")), \
                mock.patch.object(wish, "_probe", side_effect=AssertionError("no device")):
            code, output, errors = self.call("preview", "--plan", "plan.json")
        self.assertEqual(code, 0, errors)
        self.assertEqual(output["preview"]["status"], "ready")
        self.assertEqual(output["preview"]["scope"], "asset-only")
        self.assertEqual((self.root / output["preview"]["artifact"]["path"]).read_bytes(), source.read_bytes())
        self.assertEqual(output["preview"]["run_id"], self.run_id)
        self.assertEqual(output["preview"]["intent_sha256"], output["intent_sha256"])
        self.assertFalse(output["complete"])
        self.assertEqual(output["records"], [])
        self.assertEqual(output["stages"]["device_checked"]["status"], "not_run")
        card = (self.root / "out" / ("wish-" + self.run_id) / "status.md").read_text(encoding="utf-8")
        self.assertIn(output["preview"]["artifact"]["path"], card)
        self.assertIn("Device tests: NOT RUN", card)

    def test_preview_static_reuses_the_selected_rgb565_frame(self):
        self.preview_plan("static")
        code, output, errors = self.call("preview", "--plan", "plan.json")
        self.assertEqual(code, 0, errors)
        image = png.read_png(self.root / output["preview"]["artifact"]["path"])
        self.assertEqual((image["width"], image["height"]), (360, 360))
        self.assertEqual(png.rgb_pixels(image), bytes((255, 0, 0)) * (360 * 360))
        self.assertFalse(output["complete"])

    def test_preview_status_never_regenerates_a_tampered_image(self):
        self.preview_plan()
        _, output, _ = self.call("preview", "--plan", "plan.json")
        target = self.root / output["preview"]["artifact"]["path"]
        target.write_bytes(b"tampered")
        with mock.patch.object(wish, "_prepare_preview", side_effect=AssertionError("status must not render")):
            _, output, _ = self.call("status")
        self.assertEqual(output["preview"]["status"], "stale")
        self.assertNotIn("artifact", output["preview"])
        self.assertEqual(target.read_bytes(), b"tampered")
        self.assertFalse(output["complete"])

    def test_preview_source_change_revokes_the_old_preview(self):
        source = self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        source.write_bytes(source.read_bytes() + b"changed")
        _, output, _ = self.call("status")
        self.assertEqual(output["preview"]["status"], "stale")
        self.assertNotIn("artifact", output["preview"])

    def test_preview_cross_run_identity_is_not_reusable(self):
        self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        state = self.state()
        state["preview"]["run_id"] = "other-run"
        self.json("out/wish-" + self.run_id + "/state.json", state)
        _, output, _ = self.call("status")
        self.assertEqual(output["preview"]["status"], "stale")
        self.assertNotIn("artifact", output["preview"])

    def test_preview_missing_decoder_is_blocked_without_a_fake_image(self):
        self.preview_plan()
        with mock.patch.object(logo_show_core.logo_asset, "Image", None):
            code, output, errors = self.call("preview", "--plan", "plan.json")
        self.assertEqual(code, 2, errors)
        self.assertEqual(output["preview"]["status"], "blocked")
        self.assertNotIn("artifact", output["preview"])
        self.assertFalse(output["complete"])

    def test_preview_other_recipe_is_explicitly_blocked(self):
        code, output, errors = self.call("preview", "--plan", "plan.json")
        self.assertEqual(code, 2, errors)
        self.assertEqual(output["preview"]["status"], "blocked")
        self.assertEqual(output["records"], [])
        self.assertFalse(output["complete"])

    def test_preview_repeated_command_uses_the_same_run_and_payload(self):
        self.preview_plan()
        _, first, _ = self.call("preview", "--plan", "plan.json")
        with mock.patch.object(wish.evidence, "run_check", side_effect=AssertionError("no executor")):
            code, second, errors = self.call("preview")
        self.assertEqual(code, 0, errors)
        self.assertEqual(first["preview"]["artifact"], second["preview"]["artifact"])
        self.assertEqual(second["records"], [])

    def test_preview_incomplete_or_wrong_scope_metadata_is_stale(self):
        self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        initial = self.state()
        for field, value in (("artifact", None), ("source", None), ("scope", "sim"),
                             ("hardware_verified", True), ("simulator_verified", True),
                             ("intent_sha256", "a" * 64), ("input_sha256", "c" * 64)):
            with self.subTest(field=field):
                state = copy.deepcopy(initial)
                state["preview"][field] = value
                self.json("out/wish-" + self.run_id + "/state.json", state)
                _, output, _ = self.call("status")
                self.assertEqual(output["preview"]["status"], "stale")
                self.assertNotIn("artifact", output["preview"])

    def test_preview_manifest_or_renderer_drift_revokes_the_preview(self):
        self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        original = wish._preview_tools
        with mock.patch.object(wish, "_preview_tools", side_effect=lambda: (*original()[:2], {"changed": True})):
            _, output, _ = self.call("status")
        self.assertEqual(output["preview"]["status"], "stale")
        self.write(".agents/tools/assets/manifest.json", "{}")
        _, output, _ = self.call("status")
        self.assertEqual(output["preview"]["status"], "stale")

    def test_preview_default_manifest_mismatch_never_falls_back(self):
        self.preview_plan()
        self.json(".agents/tools/assets/manifest.json", {"schema": "lsdk-assets/1", "assets": []})
        code, output, errors = self.call("preview", "--plan", "plan.json")
        self.assertEqual(code, 2, errors)
        self.assertEqual(output["preview"]["status"], "blocked")
        self.assertIn("manifest", output["preview"]["reason"])
        self.assertNotIn("artifact", output["preview"])

    def test_preview_default_requires_the_pinned_manifest_on_status(self):
        self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        state = self.state()
        state["preview"].pop("manifest")
        self.json("out/wish-" + self.run_id + "/state.json", state)
        self.json(".agents/tools/assets/manifest.json", {"schema": "lsdk-assets/1", "assets": []})
        _, output, _ = self.call("status")
        self.assertEqual(output["preview"]["status"], "stale")
        self.assertNotIn("artifact", output["preview"])

    def test_status_without_a_pinned_plan_is_blocked_without_rederiving(self):
        self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        state = self.state()
        state["stages"]["planned"].pop("checkpoint")
        self.json("out/wish-" + self.run_id + "/state.json", state)
        with mock.patch.object(wish.task_plan, "make_plan", side_effect=AssertionError("status cannot derive")):
            code, output, errors = self.call("status")
        self.assertEqual(code, 2, errors)
        self.assertFalse(output["complete"])
        self.assertEqual(output["records"], [])
        self.assertEqual(output["preview"]["status"], "stale")

    def test_preview_custom_static_matches_the_existing_conversion(self):
        self.preview_plan("static")
        source = self.root / "custom.png"
        source.write_bytes(png.encode_png(2, 2, bytes((0, 255, 0)) * 4))
        selected = logo_show_core.select(self.root, source, "static")
        self.plan["request"]["parameters"]["asset"] = "custom.png"
        self.plan["resources"] = [{"id": "selected-asset", **selected.record(self.root)}]
        self.json("plan.json", self.plan)
        code, output, errors = self.call("preview", "--plan", "plan.json")
        self.assertEqual(code, 0, errors)
        self.assertEqual(output["preview"]["source"]["sha256"], wish.evidence.digest(source))
        self.assertEqual(output["preview"]["selected_asset_sha256"], selected.tag)
        pixels = png.rgb_pixels(png.read_png(self.root / output["preview"]["artifact"]["path"]))
        self.assertEqual(pixels[:3], bytes((255, 255, 255)))
        center = (180 * 360 + 180) * 3
        self.assertEqual(pixels[center:center + 3], bytes((0, 255, 0)))
        self.assertNotIn("manifest", output["preview"])

    def test_failed_status_keeps_interrupted_writes_blocked(self):
        self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        state = self.state()
        state["stages"]["planned"].pop("checkpoint")
        state["stages"]["device_checked"]["status"] = "running"
        state["device_operation"] = {"effect": "write"}
        self.json("out/wish-" + self.run_id + "/state.json", state)
        code, output, errors = self.call("status")
        self.assertEqual(code, 2, errors)
        self.assertTrue(output["write_interrupted"])
        self.assertTrue(self.state()["write_interrupted"])
        self.assertEqual(output["stages"]["device_checked"]["status"], "blocked")
        self.assertFalse(output["complete"])

    def test_preview_decoder_failure_and_budgets_never_publish_ready(self):
        self.preview_plan()
        for patcher in (mock.patch.object(logo_show_core.logo_asset.Image, "open", side_effect=OSError("bad LZW")),
                        mock.patch.object(wish, "PREVIEW_PIXEL_LIMIT", 0),
                        mock.patch.object(wish, "PREVIEW_FRAME_LIMIT", 0),
                        mock.patch.object(wish, "PREVIEW_SECONDS", -1)):
            with patcher:
                code, output, errors = self.call("preview", "--plan", "plan.json")
            self.assertEqual(code, 2, errors)
            self.assertEqual(output["preview"]["status"], "blocked")
            self.assertNotIn("artifact", output["preview"])

    def test_rejected_resume_keeps_interrupted_writes_frozen(self):
        self.preview_plan()
        self.call("preview", "--plan", "plan.json")
        state = self.state()
        state["plan"]["request"]["parameters"]["mode"] = "invalid"
        state["stages"]["device_checked"]["status"] = "running"
        state["device_operation"] = {"effect": "write"}
        self.json("out/wish-" + self.run_id + "/state.json", state)
        with mock.patch.object(wish.task_plan, "make_plan", side_effect=wish.task_plan.PlanError("invalid fixture mode")):
            code, output, errors = self.call("resume")
        self.assertEqual(code, 2, errors)
        self.assertTrue(self.state()["write_interrupted"])
        self.assertFalse(output["complete"])

    def test_preview_rejects_a_truncated_image_decoder_setting(self):
        from PIL import ImageFile
        self.preview_plan()
        with mock.patch.object(ImageFile, "LOAD_TRUNCATED_IMAGES", True):
            code, output, errors = self.call("preview", "--plan", "plan.json")
        self.assertEqual(code, 2, errors)
        self.assertIn("permissive", output["preview"]["reason"])

    def test_preview_cannot_resume_an_interrupted_device_write(self):
        self.preview_plan()
        self.call("plan", "--plan", "plan.json")
        state = self.state()
        state["stages"]["device_checked"]["status"] = "running"
        state["device_operation"] = {"effect": "write"}
        self.json("out/wish-" + self.run_id + "/state.json", state)
        with mock.patch.object(wish, "_probe", side_effect=AssertionError("no device")):
            code, output, errors = self.call("preview")
        self.assertEqual(code, 0, errors)
        self.assertTrue(output["write_interrupted"])
        self.assertEqual(output["stages"]["device_checked"]["status"], "blocked")
        self.assertFalse(output["complete"])

    def test_unchanged_resume_reuses_valid_host_checks(self):
        self.call("run", "--plan", "plan.json")
        with mock.patch.object(wish.evidence, "run_check", side_effect=AssertionError("must reuse host receipt")):
            code, output, _ = self.call("resume")
        self.assertEqual(code, 1)
        self.assertIn("prechecked", output["completed"])

    def test_full_fixture_delivery_and_ledger_references(self):
        self.call("plan", "--plan", "plan.json")
        self.prepare_bundle()
        self.prepare_receipts()
        code, output, errors = self.call("resume", "--artifact-bundle", "out/fixture-bundle",
                                          "--receipt", "external/receipt.json", "--device-id", self.device)
        self.assertEqual(code, 0, errors)
        self.assertTrue(output["complete"])
        self.assertEqual(output["completed"], list(wish.STAGES))
        self.assertEqual(output["ledger"]["run"], self.run_id)
        self.assertTrue(output["ledger"]["references"]["build"][0].endswith("#fixture-native-build"))
        for record in output["records"]:
            wish.evidence.validate_record(record, self.root, run_id=self.run_id,
                                           intent_sha256=self.plan["source"]["sha256"])
        code, status, _ = self.call("status")
        self.assertEqual(code, 0)
        self.assertTrue(status["complete"])

    def test_resources_remain_pending_without_observation_or_nonapplicability(self):
        self.prepare_bundle()
        self.prepare_receipts(resources=False)
        code, output, _ = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle",
                                     "--receipt", "external/receipt.json", "--device-id", self.device)
        self.assertEqual(code, 1)
        self.assertFalse(output["complete"])
        self.assertEqual(output["resources"]["status"], "NOT RUN")
        self.assertIn("runtime", output["resources"]["pending"])

    def test_plan_tampering_never_executes_a_document_command(self):
        tampered = copy.deepcopy(self.plan)
        tampered["steps"][0]["argv"] = ["cmd", "/c", "echo injected"]
        self.json("tampered.json", tampered)
        with mock.patch.object(wish.evidence, "run_check") as runner:
            code, _, errors = self.call("run", "--plan", "tampered.json")
        self.assertEqual(code, 2)
        self.assertIn("tampered", errors)
        runner.assert_not_called()

    def test_allowlist_rejects_extra_flag_even_with_a_validated_plan(self):
        plan = copy.deepcopy(self.plan)
        plan["steps"][0]["argv"].append("--new")
        with self.assertRaises(wish.WishError):
            wish._host_commands(plan, self.root)

    def test_logo_allowlist_omits_default_assets_and_preserves_custom_asset(self):
        script = "tools/flashtools/flash_cli/logo_show.py"
        self.script(script)
        assets = "examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/"
        for mode, asset, positional in (
                ("gif", assets + "lierda_boot_360x360_30f.gif", []),
                ("static", assets + "lierda_logo_360x360.rgb565", []),
                ("gif", "custom.gif", ["custom.gif"])):
            with self.subTest(mode=mode, asset=asset):
                self.write(asset, "explicit media fixture")
                plan = copy.deepcopy(self.plan)
                plan["recipe"]["id"] = "logo"
                plan["request"]["recipe"] = "logo"
                plan["request"]["parameters"] = {"mode": mode, "asset": asset}
                argv = ["python", script, *positional, "--kind", mode, "--stage", "inspect", "--json"]
                plan["steps"].append({"id": "inspect-logo", "kind": "host", "argv": argv})
                self.assertEqual(wish._host_commands(plan, self.root)["inspect-logo"], argv)
                plan["steps"][-1]["argv"] = [*argv, "--with-burn"]
                with self.assertRaises(wish.WishError):
                    wish._host_commands(plan, self.root)

    def test_paths_and_run_ids_are_confined(self):
        for name in ("../outside", "C:" + "/outside", "//server/share/file", "file:stream", "..\\outside"):
            with self.subTest(path=name), self.assertRaises((wish.WishError, wish.evidence.EvidenceError)):
                wish._path(name, self.root, False)
        for name in ("../bad", "a/b", "a;b", "", "a" * 97):
            with self.subTest(run_id=name), self.assertRaises(wish.WishError):
                wish._run_dir(self.root, name)

    def test_duplicate_json_keys_are_rejected(self):
        self.write("duplicate.json", '{"run":1,"run":2}')
        with self.assertRaises(wish.WishError):
            wish._json("duplicate.json", self.root)

    def test_run_and_device_leases_are_exclusive_and_recoverable(self):
        for kind in ("run", "device"):
            with self.subTest(kind=kind):
                with wish.exclusive(self.root, kind, "fixture"):
                    with self.assertRaises(wish.BusyError):
                        with wish.exclusive(self.root, kind, "fixture"):
                            self.fail("lock was stolen")
                    with wish.exclusive(self.root, kind, "another"):
                        pass
                with wish.exclusive(self.root, kind, "fixture"):
                    pass

    def test_runs_are_isolated(self):
        self.call("run", "--plan", "plan.json")
        old = self.state()
        self.run_id = "fixture-other-run"
        self.call("run", "--plan", "plan.json")
        newer = self.state()
        self.assertNotEqual(old["checks"]["precheck-card"]["record"]["path"],
                            newer["checks"]["precheck-card"]["record"]["path"])
        self.assertEqual(old["intent_sha256"], newer["intent_sha256"])

    def test_failure_has_original_exit_and_is_not_retried_without_cause(self):
        self.script(".agents/tools/build/check_assets.py", 7, "fixture deterministic failure")
        self.json("plan.json", self.derive())
        with mock.patch.object(wish.evidence, "run_check", wraps=wish.evidence.run_check) as runner:
            code, output, _ = self.call("run", "--plan", "plan.json", "--retries", "2")
            count = runner.call_count
            self.call("resume", "--retries", "2")
            self.assertEqual(runner.call_count, count)
        self.assertEqual(code, 1)
        self.assertEqual(output["stages"]["prechecked"]["exit_code"], 7)
        self.assertEqual(output["stages"]["prechecked"]["failure"]["category"], "infra")

    def test_test_and_environment_categories_preserve_child_status(self):
        for child_code, category in ((1, "test"), (2, "env")):
            self.run_id = "failure-" + str(child_code)
            self.script(".agents/tools/build/check_assets.py", child_code)
            self.json("plan.json", self.derive())
            _, output, _ = self.call("run", "--plan", "plan.json")
            failure = output["stages"]["prechecked"]["failure"]
            self.assertEqual(failure["category"], category)
            self.assertEqual(failure["child_exit_code"], child_code)

    def test_script_failure_category_is_honored(self):
        self.script(".agents/tools/build/check_assets.py", 3, '{"category":"test_fail"}')
        self.json("plan.json", self.derive())
        _, output, _ = self.call("run", "--plan", "plan.json")
        self.assertEqual(output["stages"]["prechecked"]["failure"]["category"], "test")
        self.assertEqual(output["stages"]["prechecked"]["exit_code"], 3)

    def test_timeout_blocks_and_does_not_turn_into_pass(self):
        self.write(".agents/tools/build/check_assets.py", "import time\ntime.sleep(5)\n")
        self.json("plan.json", self.derive())
        code, output, _ = self.call("run", "--plan", "plan.json", "--timeout", "1", "--retries", "2")
        self.assertEqual(code, 2)
        failure = output["stages"]["prechecked"]["failure"]
        self.assertTrue(failure["timeout"])
        self.assertEqual(failure["child_exit_code"], -1)
        self.assertEqual(len(self.state()["checks"]["precheck-assets"]["attempts"]), 1)

    def test_transient_retry_is_bounded_to_two_and_records_its_cause(self):
        self.script(".agents/tools/build/check_assets.py", 2, "[WinError 32] sharing violation")
        self.json("plan.json", self.derive())
        self.call("run", "--plan", "plan.json", "--retries", "2")
        self.call("resume", "--retries", "2")
        attempts = self.state()["checks"]["precheck-assets"]["attempts"]
        self.assertEqual(len(attempts), 3)
        self.assertTrue(all("transient" in attempt["reason"] for attempt in attempts[1:]))

    def test_changed_condition_can_rerun_a_failed_check(self):
        self.script(".agents/tools/build/check_assets.py", 1)
        self.json("plan.json", self.derive())
        self.call("run", "--plan", "plan.json")
        self.script(".agents/tools/build/check_assets.py")
        _, output, _ = self.call("resume")
        self.assertEqual(output["stages"]["prechecked"]["status"], "passed")
        self.assertTrue(self.state()["invalidations"])

    def test_stale_log_is_rerun_and_old_pass_is_not_reused(self):
        self.call("run", "--plan", "plan.json")
        old = self.state()["checks"]["precheck-card"]["record"]
        record = wish._json(old["path"], self.root)
        self.write(record["artifacts"][0]["path"], "tampered log\n")
        _, output, _ = self.call("resume")
        self.assertEqual(output["stages"]["prechecked"]["status"], "passed")
        self.assertNotEqual(self.state()["checks"]["precheck-card"]["record"], old)

    def test_interrupted_read_only_check_resumes_without_repeating_completed_checks(self):
        real = wish.evidence.run_check
        def interrupt(argv, *args, **kwargs):
            if argv[1] == ".agents/tools/build/check_assets.py":
                raise KeyboardInterrupt("fixture interruption")
            return real(argv, *args, **kwargs)
        with mock.patch.object(wish.evidence, "run_check", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.call("run", "--plan", "plan.json")
        before = self.state()["checks"]["precheck-card"]["record"]
        _, output, _ = self.call("resume")
        self.assertIn("prechecked", output["completed"])
        self.assertEqual(self.state()["checks"]["precheck-card"]["record"], before)

    def test_wrong_run_or_intent_receipt_is_blocked(self):
        self.prepare_bundle()
        self.prepare_receipts()
        document = wish._json("external/receipt.json", self.root)
        document["records"][0]["run_id"] = "another-run"
        self.json("external/receipt.json", document)
        code, output, errors = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle",
                                          "--receipt", "external/receipt.json", "--device-id", self.device)
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertIn("another run", errors)

    def test_corrected_receipt_recovers_an_ordinary_block(self):
        self.prepare_bundle()
        self.prepare_receipts()
        valid = wish._json("external/receipt.json", self.root)
        invalid = copy.deepcopy(valid)
        invalid["records"][0]["run_id"] = "another-run"
        self.json("external/receipt.json", invalid)
        code, output, _ = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle",
                                    "--receipt", "external/receipt.json", "--device-id", self.device)
        self.assertEqual(code, 2)
        self.assertEqual(output["stages"]["device_checked"]["status"], "blocked")
        self.assertFalse(output["complete"])
        self.json("external/receipt.json", valid)
        code, output, errors = self.call("resume", "--receipt", "external/receipt.json")
        self.assertEqual(code, 0, errors)
        self.assertTrue(output["complete"])
        self.assertEqual(output["stages"]["device_checked"]["status"], "passed")
        self.assertEqual(output["stages"]["accepted"]["status"], "passed")
        self.assertFalse(output["write_interrupted"])

    def test_unproven_device_target_or_noflash_receipt_cannot_complete(self):
        self.prepare_bundle()
        self.prepare_receipts()
        document = wish._json("external/receipt.json", self.root)
        document["records"][1]["device_binding"] = "unknown"
        self.json("external/receipt.json", document)
        code, output, _ = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle",
                                     "--receipt", "external/receipt.json", "--device-id", self.device)
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])

    def test_unknown_bundle_identity_is_blocked(self):
        self.prepare_bundle()
        self.verifier.side_effect = None
        self.verifier.return_value = {"ok": False, "certified": False, "identity_status": "identity_unknown"}
        code, output, _ = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle")
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertEqual(output["stages"]["built"]["status"], "blocked")

    def test_atomic_checkpoint_failure_never_publishes_completion(self):
        real = wish.evidence.atomic_json
        def crash(path, document):
            if "/checkpoints/prechecked-" in str(path).replace("\\", "/"):
                raise OSError("fixture checkpoint publication failure")
            return real(path, document)
        with mock.patch.object(wish.evidence, "atomic_json", side_effect=crash):
            code, output, _ = self.call("run", "--plan", "plan.json")
        self.assertEqual(code, 2)
        self.assertFalse((output or {}).get("complete", False))
        state = self.state()
        self.assertNotEqual(state["stages"]["accepted"]["status"], "passed")

    def test_source_change_invalidates_only_build_and_downstream(self):
        self.call("run", "--plan", "plan.json")
        before = self.state()
        self.write("examples/fixture/source.c", "int fixture_value = 1;\n")
        _, output, _ = self.call("resume")
        self.assertEqual(self.state()["checks"]["precheck-card"]["record"], before["checks"]["precheck-card"]["record"])
        self.assertEqual(self.state()["invalidations"][-1]["stage"], "built")
        self.assertFalse(output["complete"])

    def test_changed_resource_reference_invalidates_checkpoint(self):
        self.write("image.bin", "old")
        request = {"schema": "lsdk-resource-request/1", "assets": [{"manifest_id": "fixture",
                   "file": {"path": "image.bin", "sha256": wish.evidence.digest(self.root / "image.bin")}}]}
        self.json("resource.json", request)
        before = wish._inputs(self.plan, self.root, resource="resource.json")
        self.write("image.bin", "new")
        after = wish._inputs(self.plan, self.root, resource="resource.json")
        self.assertNotEqual(before["prechecked"], after["prechecked"])

    def test_resource_audit_is_read_only_and_does_not_hide_not_run(self):
        self.json("resource.json", {"schema": "lsdk-resource-request/1", "pages": []})
        _, output, _ = self.call("run", "--plan", "plan.json", "--resource-request", "resource.json")
        self.assertEqual(output["resources"]["status"], "NOT RUN")
        report = wish._json(output["resources"]["report"]["path"], self.root)
        self.assertEqual(report["schema"], "lsdk-resource-audit/1")
        self.assertGreater(report["counts"]["NOT RUN"], 0)

    def test_interrupting_device_work_never_replays_a_write(self):
        self.call("run", "--plan", "plan.json")
        state = self.state()
        state["stages"]["device_checked"]["status"] = "running"
        self.json("out/wish-" + self.run_id + "/state.json", state)
        with mock.patch.object(wish.evidence, "run_check", side_effect=AssertionError("no implicit operation")):
            code, output, _ = self.call("resume")
        self.assertEqual(code, 2)
        self.assertTrue(output["write_interrupted"])
        self.assertEqual(output["stages"]["device_checked"]["status"], "blocked")

    def test_device_probe_rejects_write_in_identity_spec(self):
        state = wish._new_state(self.plan, self.run_id, self.root, self.device)
        self.json("tools/flashtools/flash_cli/specs/identity.json", {"checks": [{"command": "AT+RESET"}]})
        with mock.patch.object(wish.evidence, "run_check") as runner, self.assertRaises(wish.WishError):
            wish._probe(state, wish._run_dir(self.root, self.run_id), self.root, 2)
        runner.assert_not_called()

    def test_device_probe_rejects_write_in_setup(self):
        state = wish._new_state(self.plan, self.run_id, self.root, self.device)
        self.json("tools/flashtools/flash_cli/specs/identity.json",
                  {"checks": [{"command": "ATI"}], "setup": ["AT+RESET"]})
        with mock.patch.object(wish.evidence, "run_check") as runner, self.assertRaises(wish.WishError):
            wish._probe(state, wish._run_dir(self.root, self.run_id), self.root, 2)
        runner.assert_not_called()

    def test_live_probe_freezes_spec_and_cannot_certify_package(self):
        state = wish._new_state(self.plan, self.run_id, self.root, self.device)
        directory = wish._run_dir(self.root, self.run_id)
        real = wish.evidence.run_check
        def simulated_probe(argv, *args, **kwargs):
            self.assertEqual(argv[1], "tools/flashtools/flash_cli/at_check.py")
            self.assertEqual(argv[-2:], ["--port", "fixture-port"])
            frozen = argv[argv.index("--spec") + 1]
            self.assertTrue(frozen.startswith("out/wish-" + self.run_id + "/identity/"))
            self.assertEqual(wish._json(frozen, self.root), wish._json(
                "tools/flashtools/flash_cli/specs/identity.json", self.root))
            record = real([sys.executable, ".agents/tools/build/check_assets.py"], *args, **kwargs)
            record["fixture"] = "simulated read-only AT; host subprocess actually executed"
            return record
        with self.inventory(), mock.patch.object(wish.evidence, "run_check", side_effect=simulated_probe):
            for unused in range(2):
                record = wish._probe(state, directory, self.root, 2)
                self.assertEqual(record["status"], "PASS")
                self.assertNotIn("device_binding", record)
        self.assertEqual(len(state["checks"]), 2)
        self.assertEqual(state["stages"]["device_checked"]["status"], "not_run")
        self.assertFalse(wish._summary(state, self.root)["complete"])

    def test_missing_usb_serial_cannot_be_probed(self):
        state = wish._new_state(self.plan, self.run_id, self.root, self.device)
        with self.inventory(None), mock.patch.object(wish.evidence, "run_check") as runner:
            with self.assertRaisesRegex(wish.WishError, "uniquely identified"):
                wish._probe(state, wish._run_dir(self.root, self.run_id), self.root, 2)
        runner.assert_not_called()

    def test_failed_probe_blocks_previous_device_pass(self):
        state = wish._new_state(self.plan, self.run_id, self.root, self.device)
        state["stages"]["device_checked"]["status"] = "passed"
        failed = self.record("identity-probe", "device")
        failed.update(status="FAIL", exit_code=7)
        with self.inventory(), mock.patch.object(wish.evidence, "run_check", return_value=failed):
            wish._probe(state, wish._run_dir(self.root, self.run_id), self.root, 2)
        self.assertEqual(state["stages"]["device_checked"]["status"], "blocked")
        self.assertEqual(state["stages"]["device_checked"]["failure"]["child_exit_code"], 7)

    def accept_fixture(self):
        self.prepare_bundle()
        self.prepare_receipts()
        code, output, errors = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle",
                                          "--receipt", "external/receipt.json", "--device-id", self.device)
        self.assertEqual(code, 0, errors)
        return output

    def test_status_clears_published_complete_on_source_change(self):
        self.accept_fixture()
        self.write("examples/fixture/source.c", "int fixture_value = 9;\n")
        code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])
        receipt = wish._json("out/wish-" + self.run_id + "/receipt.json", self.root)
        self.assertFalse(receipt["complete"])
        self.assertNotIn("accepted", output["completed"])
        self.assertFalse(any(item["kind"] == "device" for item in output["records"]))

    def test_invalidated_device_evidence_cannot_be_explicitly_reimported(self):
        self.accept_fixture()
        self.write("examples/fixture/source.c", "int fixture_value = 9;\n")
        code, output, errors = self.call("resume", "--receipt", "external/receipt.json")
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertIn("invalidated", errors)

    def test_status_rejects_modified_bundle(self):
        self.accept_fixture()
        self.write("out/fixture-bundle/bundle.json", '{}')
        code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])
        self.assertNotIn("built", output["completed"])

    def test_status_rejects_modified_external_receipt(self):
        self.accept_fixture()
        self.json("external/receipt.json", {"records": []})
        code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])
        self.assertNotIn("device_checked", output["completed"])

    def test_status_rejects_changed_artifact_bytes(self):
        self.accept_fixture()
        self.write("external/at.log", "a changed identity response\n")
        code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])

    def test_status_rejects_missing_checkpoint(self):
        self.accept_fixture()
        state = self.state()
        checkpoint = state["stages"]["bundled"]["checkpoint"]["path"]
        (self.root / checkpoint).unlink()
        code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])

    def test_changed_target_does_not_reuse_previous_device_receipts(self):
        self.accept_fixture()
        other = "usb-" + "b" * 64
        code, output, _ = self.call("resume", "--device-id", other)
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])
        self.assertNotIn("device_checked", output["completed"])

    def test_bad_intent_invalidates_published_acceptance_even_if_replanning_fails(self):
        self.accept_fixture()
        self.write("intent.md", "invalid card\n")
        code, output, _ = self.call("status")
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertFalse(wish._json("out/wish-" + self.run_id + "/receipt.json", self.root)["complete"])

    def test_observation_before_build_cannot_be_used(self):
        self.prepare_bundle()
        self.prepare_receipts()
        receipt = wish._json("external/receipt.json", self.root)
        receipt["records"][-1]["observation"]["observed_at"] = "2001-01-01T00:00:00+00:00"
        self.json("external/receipt.json", receipt)
        code, output, errors = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle",
                                          "--receipt", "external/receipt.json", "--device-id", self.device)
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertTrue("predates" in errors or "observation time" in errors)

    def test_bundle_verify_log_cannot_replace_actual_build_receipt(self):
        self.prepare_bundle()
        record = wish._json("out/fixture-bundle/record.json", self.root)
        record["check"] = "artifact-bundle-check"
        self.json("out/fixture-bundle/record.json", record)
        code, output, _ = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle")
        self.assertEqual(code, 2)
        self.assertFalse(output["ledger"]["references"]["build"])

    def test_bundle_configuration_mismatch_is_blocked(self):
        self.prepare_bundle()
        manifest = wish._json("out/fixture-bundle/bundle.json", self.root)
        effective = wish._json("out/fixture-bundle/effective.json", self.root)
        effective["MODEM"]["value"] = "wrong-modem"
        path = self.json("out/fixture-bundle/effective.json", effective)
        manifest["files"]["effective"]["record"].update(
            sha256=wish.evidence.digest(path), size=path.stat().st_size)
        self.json("out/fixture-bundle/bundle.json", manifest)
        code, output, errors = self.call("run", "--plan", "plan.json", "--artifact-bundle", "out/fixture-bundle")
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertIn("configuration", errors)

    def test_resource_producer_is_never_executed(self):
        self.json("resource.json", {"schema": "lsdk-resource-request/1", "assets": [],
                                   "producer": ["cmd", "/c", "echo unsafe"]})
        with mock.patch.object(wish.evidence, "run_check") as runner:
            code, output, _ = self.call("run", "--plan", "plan.json", "--resource-request", "resource.json")
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        runner.assert_not_called()

    def test_status_card_has_exact_ledger_metadata(self):
        self.accept_fixture()
        card = (self.root / "out" / ("wish-" + self.run_id) / "status.md").read_text(encoding="utf-8")
        self.assertIn("- Run: " + self.run_id, card)
        self.assertIn("- Intent: " + self.plan["source"]["sha256"], card)
        self.assertIn("receipt.json#fixture-native-build", card)
        self.assertIn("- Build: PASS", card)
        self.assertIn("- Host tests: PASS", card)
        self.assertIn("- Device tests: PASS", card)

    def test_prechecks_are_not_reported_as_module_host_tests(self):
        _, output, _ = self.call("run", "--plan", "plan.json")
        self.assertFalse(output["ledger"]["references"]["host"])
        card = (self.root / "out" / ("wish-" + self.run_id) / "status.md").read_text(encoding="utf-8")
        self.assertIn("- Host tests: NOT RUN", card)

    def test_handoff_digest_stays_within_twenty_lines(self):
        self.call("run", "--plan", "plan.json")
        code, lines = self.handoff()
        self.assertEqual(code, 1)
        self.assertLessEqual(len(lines), 20)
        self.assertEqual(lines[0], "run: fixture-run   status: partial")
        self.assertIn("done: planned, prechecked", lines)
        not_done = next(line for line in lines if line.startswith("not done: "))
        for name in ("built", "bundled", "device_checked", "accepted"):
            self.assertIn(name, not_done)
        evidence = next(line for line in lines if line.startswith("evidence: "))
        paths = evidence[len("evidence: "):].split(", ")
        self.assertTrue(1 <= len(paths) <= 3)
        self.assertTrue(all(path.startswith("out/") and ":" not in path for path in paths))
        self.assertEqual(lines[-1], "next: python .agents/tools/product/wish.py resume --run-id fixture-run")

    def test_handoff_without_a_run_prints_guidance_and_exits_zero(self):
        code, lines = self.handoff()
        self.assertEqual(code, 0)
        self.assertEqual(lines, [
            "run: none",
            "next: python .agents/tools/product/wish.py plan --plan out/task-plans/<name>.json --run-id <name>"])

    def test_default_status_output_keeps_only_its_existing_keys(self):
        self.call("run", "--plan", "plan.json")
        code, output, _ = self.call("status")
        self.assertEqual(code, 1)
        self.assertEqual(set(output), {
            "schema", "run_id", "intent_sha256", "input_sha256", "receipt_path", "complete",
            "stage", "status", "exit_code", "completed", "pending", "coverage", "records",
            "resources", "ledger", "device_id", "bundle", "write_interrupted", "stages",
            "next_action"})

    def test_child_exception_is_infra_and_never_accepted(self):
        with mock.patch.object(wish.evidence, "run_check", side_effect=RuntimeError("fixture runner failed")):
            code, output, _ = self.call("run", "--plan", "plan.json")
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertEqual(output["stages"]["prechecked"]["failure"]["category"], "infra")

    def test_generated_card_is_consumed_by_the_real_ledger(self):
        from product import check_claims
        self.accept_fixture()
        path = self.root / "out" / ("wish-" + self.run_id) / "status.md"
        with mock.patch.object(check_claims.spec, "ROOT", self.root):
            results = check_claims.verify(path)
        self.assertFalse([item for item in results if item[1] == "FAIL"], results)
        self.assertEqual(sum(item[1] == "PASS" for item in results), 3)

    def test_changed_identity_spec_revokes_accepted_receipts(self):
        self.accept_fixture()
        self.json("tools/flashtools/flash_cli/specs/identity.json",
                  {"ready": {"command": "AT"}, "checks": [{"command": "ATI", "expect": ["changed"]}]})
        code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])
        self.assertNotIn("device_checked", output["completed"])
        self.assertEqual(self.state()["invalidations"][-1]["stage"], "device_checked")

    def test_control_module_change_revokes_complete(self):
        self.accept_fixture()
        real = wish.evidence.digest
        changed = Path(wish.delivery_contract.__file__).resolve()
        def digest(path):
            return "f" * 64 if Path(path).resolve() == changed else real(path)
        with mock.patch.object(wish.evidence, "digest", side_effect=digest):
            code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])
        self.assertEqual(self.state()["invalidations"][-1]["stage"], "prechecked")

    def test_runtime_measurement_requires_this_run_and_package(self):
        self.accept_fixture()
        state = self.state()
        state["resource_request"] = "resources.json"
        report = {"request_sha256": "c" * 64, "exit_code": 0, "counts": {"FAIL": 0},
                  "checks": [{"id": "memory.runtime.identity", "status": "PASS"}]}
        for run_id, firmware in (("another-run", self.package), (self.run_id, "d" * 64)):
            with self.subTest(run_id=run_id, firmware=firmware):
                self.json("resources.json", {"schema": "lsdk-resource-request/1", "memory": {"runtime": {
                    "run_id": run_id, "firmware": {"path": "firmware.binpkg", "sha256": firmware}}}})
                with mock.patch.object(wish.resource_audit, "audit", return_value=report):
                    result = wish._summary(state, self.root)
                self.assertFalse(result["complete"])
                self.assertEqual(result["resources"]["status"], "FAIL")
                self.assertIn("runtime-current-package", result["resources"]["pending"])
                self.assertNotIn("accepted", result["completed"])

    def test_staged_delivery_consumes_real_manual_recorder_and_ledger(self):
        from product import check_claims
        code, output, _ = self.call("plan", "--plan", "plan.json")
        self.assertEqual(code, 0)
        request = {"schema": "lsdk-resource-request/1", "pages": []}
        self.json("resources.json", request)
        audit = wish.resource_audit.audit(request, self.root)
        code, output, _ = self.call("resume", "--resource-request", "resources.json")
        self.assertEqual(code, 1)
        self.assertEqual(output["completed"], ["planned", "prechecked"])
        self.prepare_bundle()
        self.prepare_receipts()
        code, output, _ = self.call("resume", "--artifact-bundle", "out/fixture-bundle", "--device-id", self.device)
        self.assertEqual(code, 1)
        self.assertIn("bundled", output["completed"])
        records = wish._json("external/receipt.json", self.root)["records"][:-1]
        flash = copy.deepcopy(records[1])
        flash.update(id="fixture-flash", check="flash")
        records.append(flash)
        self.json("external/vibe.json", {"records": records,
                                       "fixture": "strict device verdict simulation; no hardware was used"})
        code, output, _ = self.call("resume", "--receipt", "external/vibe.json")
        self.assertEqual(code, 1)
        self.assertFalse(output["complete"])
        self.write("external/fixture-screen.txt", "explicit simulation: counter 0 is visible\n")
        observation = {"schema": "lsdk-manual-observation/1", "run_id": self.run_id,
                       "acceptance_ids": ["AC-001"], "status": "PASS", "device_id": self.device,
                       "firmware_sha256": self.package, "observed_at": wish._now(),
                       "action": "fixture observation of counter 0", "method": "explicit simulation",
                       "files": ["external/fixture-screen.txt"], "resource_request_sha256": audit["request_sha256"],
                       "resource_not_applicable": {
                           "resource-request": "fixture has no media resources",
                           "runtime": "fixture has no allocation or memory budget",
                           "page-live": "explicit fixture observation covers this simulated page"}}
        observation["resource_not_applicable"].update({item["id"]: "explicit fixture non-applicability"
            for item in audit["checks"] if item["status"] != "PASS"})
        manual = wish.delivery_contract.observe(self.plan["delivery_contract"], observation,
                                                {"records": [flash]}, self.root)
        self.assertEqual(manual["executor"], "delivery_contract.py")
        self.assertEqual(manual["resource_request_sha256"], audit["request_sha256"])
        manual["fixture"] = "manual observation simulation; no human device observation is asserted"
        self.json("external/observed.json", manual)
        code, output, errors = self.call("resume", "--receipt", "external/observed.json")
        self.assertEqual(code, 0, errors)
        self.assertTrue(output["complete"])
        path = self.root / "out" / ("wish-" + self.run_id) / "status.md"
        with mock.patch.object(check_claims.spec, "ROOT", self.root):
            results = check_claims.verify(path)
        self.assertFalse([item for item in results if item[1] == "FAIL"], results)
        self.assertEqual(len(self.state()["receipt_sources"]), 2)
        self.json("external/vibe.json", {"records": []})
        code, output, _ = self.call("status")
        self.assertNotEqual(code, 0)
        self.assertFalse(output["complete"])

    def test_rejected_resume_plan_revokes_previous_complete(self):
        self.accept_fixture()
        changed = copy.deepcopy(self.plan)
        changed["steps"][0]["argv"].append("--tampered")
        self.json("stale-plan.json", changed)
        code, output, _ = self.call("resume", "--plan", "stale-plan.json")
        self.assertEqual(code, 2)
        self.assertFalse(output["complete"])
        self.assertFalse(wish._json("out/wish-" + self.run_id + "/receipt.json", self.root)["complete"])

    def test_complete_and_partial_cards_pass_product_shape_and_ledger(self):
        from product import check_claims, statuscard
        for complete in (False, True):
            with self.subTest(complete=complete):
                self.run_id = "card-complete" if complete else "card-partial"
                if complete:
                    self.accept_fixture()
                else:
                    self.call("run", "--plan", "plan.json")
                path = self.root / "out" / ("wish-" + self.run_id) / "status.md"
                with mock.patch.object(statuscard.spec, "ROOT", self.root):
                    report = statuscard.check(path)
                    ledger = check_claims.verify(path)
                self.assertTrue(report["ok"], report)
                self.assertFalse([item for item in ledger if item[1] == "FAIL"], ledger)
                actions = report["output"]["handoff"]["next"]
                self.assertTrue(1 <= len(actions) <= 2)
                self.assertTrue(all(item.startswith(statuscard.ACTION_STARTS) for item in actions))
                text = path.read_text(encoding="utf-8")
                for name in wish.STAGES:
                    self.assertNotIn(name, text)
                self.assertIn("本地预检已完成", text)
                if complete:
                    self.assertIn("逐项验收已完成", text)
                else:
                    self.assertIn("本次交付尚未完成", text)

    def test_bundle_metadata_requires_known_schema_and_pinned_files(self):
        self.prepare_bundle()
        manifest = wish._json("out/fixture-bundle/bundle.json", self.root)
        for change in ("schema", "missing-mapping", "payload-change"):
            with self.subTest(change=change):
                altered = copy.deepcopy(manifest)
                if change == "schema":
                    altered["schema"] = "lsdk-artifact-bundle/999"
                elif change == "missing-mapping":
                    altered["files"].pop("inputs")
                else:
                    self.json("out/fixture-bundle/inputs.json", {"requirement": None, "resources": []})
                self.json("out/fixture-bundle/bundle.json", altered)
                result = self.verify_bundle("out/fixture-bundle", self.root)
                with self.assertRaises(wish.WishError):
                    wish._bundle_metadata("out/fixture-bundle", result, self.root)

    def test_real_bundle_layout_is_consumed_and_unknown_identity_blocks(self):
        from build.tests import test_artifact_bundle as fixtures
        archive = fixtures.BundleTests()
        archive.setUp()
        self.addCleanup(archive.doCleanups)
        root = archive.root
        fixtures.put(root, "intent.md", self.card)
        fixtures.put(root, "tools/flashtools/flash_cli/specs/identity.json", '{"checks":[{"command":"ATI"}]}')
        fixtures.put(root, "fixture-host.py", 'print("explicit fixture verifier adapter")\n')
        path = "out/wish-real-bundle-fixture"
        result = fixtures.bundle.build_bundle(root, path, fixtures.ARGV, requirement="intent.md",
                    resources=["resources/manifest.json"], run_id=self.run_id, _executor=fixtures.fixture())
        self.assertTrue(result["integrity_ok"], result)
        self.assertFalse(result["certified"], result)
        manifest = wish._json(path + "/bundle.json", root)
        self.assertEqual(manifest["schema"], "lsdk-artifact-bundle/1")
        self.assertTrue({"inputs", "effective", "execution", "firmware"} <= set(manifest["files"]))
        plan = copy.deepcopy(self.plan)
        plan["source"] = wish.evidence.artifact(root / "intent.md", root)
        plan["source"] = {key: plan["source"][key] for key in ("path", "sha256")}
        plan["intent"] = wish.delivery_contract.normalize_intent("intent.md", root)
        plan["delivery_contract"] = wish.delivery_contract.make_contract(plan["intent"])
        plan["board"] = {"project": "test_board", "modem": "NT26F9D0", "modem_pkg": "F9D_A"}
        plan["resources"] = [wish.evidence.artifact("resources/manifest.json", root)]
        state = wish._new_state(plan, self.run_id, root)
        directory = wish._run_dir(root, self.run_id)
        self.verifier.side_effect = fixtures.bundle.verify_bundle
        with self.assertRaisesRegex(wish.WishError, "must certify"):
            wish._bundle(state, directory, root, path, 2, 0)
        certified = copy.deepcopy(result)
        certified.update(ok=True, certified=True)
        certified["record"].update(status="PASS", exit_code=0,
            fixture="certification simulation; native build and vendor proof were not executed")
        self.verifier.side_effect = None
        self.verifier.return_value = certified
        real = wish.evidence.run_check
        def verifier_adapter(argv, *args, **kwargs):
            self.assertEqual(argv[1:], [".agents/tools/build/artifact_bundle.py", "verify", path])
            return real([sys.executable, "fixture-host.py"], *args, **kwargs)
        with mock.patch.object(wish.evidence, "run_check", side_effect=verifier_adapter):
            wish._bundle(state, directory, root, path, 2, 0)
        self.assertEqual(state["stages"]["built"]["status"], "passed")
        self.assertEqual(state["stages"]["bundled"]["status"], "passed")
        self.assertEqual(state["stages"]["accepted"]["status"], "not_run")


class WishPreviewInspectionTests(unittest.TestCase):
    def test_cli_rejection_never_pins_an_invalid_plan(self):
        with tempfile.TemporaryDirectory(prefix="wish-invalid-plan-", dir=ROOT / "out") as raw:
            directory = Path(raw)
            request = directory / "request.json"
            request.write_text(json.dumps({"schema": "lsdk-task-request/1", "recipe": "logo",
                                         "parameters": {"mode": "gif"}}), encoding="utf-8")
            def call(*arguments):
                output, errors = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                    code = wish.main(list(arguments), root=ROOT)
                return code, json.loads(output.getvalue())
            with mock.patch.object(wish, "_run_dir", return_value=directory):
                call("plan", "--card", "docs/product/examples/boot-logo-card.md", "--request",
                     request.relative_to(ROOT).as_posix(), "--run-id", "invalid-plan-fixture")
                state = wish._json(directory / "state.json", ROOT)
                state["plan"]["request"]["parameters"]["mode"] = "invalid"
                wish.evidence.atomic_json(directory / "state.json", state)
                code, result = call("resume", "--run-id", "invalid-plan-fixture")
                self.assertEqual(code, 2)
                self.assertFalse(result["complete"])
                state = wish._json(directory / "state.json", ROOT)
                checkpoint = wish._json(state["stages"]["planned"]["checkpoint"]["path"], ROOT)
                self.assertNotIn("plan_sha256", checkpoint)
                with mock.patch.object(wish.task_plan, "make_plan", side_effect=AssertionError("status cannot derive")):
                    code, result = call("status", "--run-id", "invalid-plan-fixture")
                self.assertEqual(code, 2)
                self.assertFalse(result["complete"])
                self.assertEqual(result["records"], [])

    def test_real_custom_static_status_checks_hashes_without_conversion(self):
        with tempfile.TemporaryDirectory(prefix="wish-preview-inspection-", dir=ROOT / "out") as raw:
            directory = Path(raw)
            source = directory / "custom.png"
            source.write_bytes(png.encode_png(2, 2, bytes((0, 255, 0)) * 4))
            plan = wish.task_plan.make_plan("docs/product/examples/boot-logo-card.md",
                {"schema": "lsdk-task-request/1", "recipe": "logo",
                 "parameters": {"mode": "static", "asset": source.relative_to(ROOT).as_posix()}}, root=ROOT)
            state = wish._new_state(plan, "inspection-fixture", ROOT)
            wish._stage(state, "planned", "blocked", directory, ROOT, pin_plan=True)
            original = wish.evidence.canonical_digest(state)
            with mock.patch.object(logo_show_core.logo_asset, "convert_frame", side_effect=AssertionError("status cannot convert")), \
                    mock.patch.object(wish.task_plan, "make_plan", side_effect=AssertionError("status cannot derive")):
                wish._refresh(state, ROOT, read_only=True)
            self.assertEqual(original, wish.evidence.canonical_digest(state))
            with mock.patch.object(wish.task_plan, "make_plan", side_effect=AssertionError("status cannot derive")):
                modified = copy.deepcopy(plan)
                modified["request"]["parameters"]["mode"] = "gif"
                pin = hashlib.sha256(wish.task_plan.canonical_json(plan).encode("utf-8")).hexdigest()
                with self.assertRaises(wish.task_plan.PlanError):
                    wish.task_plan.validate_plan(modified, root=ROOT, expected_sha256=pin)
                source.write_bytes(png.encode_png(2, 2, bytes((255, 0, 0)) * 4))
                with self.assertRaises(wish.task_plan.PlanError):
                    wish._refresh(state, ROOT, read_only=True)


if __name__ == "__main__":
    unittest.main()
