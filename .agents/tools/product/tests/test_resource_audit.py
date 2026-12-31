"""Resource preflight regressions, using the real font emitter and MAP parser.

Run: python -B .agents/tools/product/tests/test_resource_audit.py
All generated fixture data lives in TemporaryDirectory, outside the checkout.
"""
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import resource_audit as audit_tool


REPO = Path(__file__).resolve().parents[4]
MANIFEST = ".agents/tools/assets/manifest.json"
LATIN = "components/thirdparty/lvgl/lvgl-8.3.10/src/font/lv_font_montserrat_16.c"
PAGE_KEY = "pages.card.title."


class ResourceAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gfs = audit_tool._module("resource_test_font_subset", ".agents/tools/fonts/gen_font_subset.py")
        manifest = json.loads((REPO / MANIFEST).read_text(encoding="utf-8"))
        cls.shared = next(entry for entry in manifest["assets"] if entry["id"] == "ui-font-zh")
        cls.source_data = (REPO / cls.shared["path"]).read_bytes()
        cls.latin_data = (REPO / LATIN).read_bytes()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="resource-audit-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.write("source.c", self.source_data)
        self.write("latin.c", self.latin_data)
        self.write("chars.txt", "\u9898\u7b54")
        self.producer = [".agents/tools/fonts/gen_font_subset.py", "--font", "source.c",
                         "--chars", "chars.txt", "--name", "test_zh",
                         "--fallback", "lv_font_montserrat_16", "--out", "{tmp}"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.gfs.main(["--font", str(self.root / "source.c"),
                           "--chars", str(self.root / "chars.txt"),
                           "--name", "test_zh", "--fallback", "lv_font_montserrat_16",
                           "--out", str(self.root / "font.c"),
                           "--report", str(self.root / "summary.json")])
        self.write("page.c", "void page(void) {\n"
                   "    lv_obj_set_style_text_font(title, &test_zh, 0);\n}\n")
        self.entry = {"id": "shared-zh", "kind": "generated", "path": "font.c",
                      "sha256": self.ref("font.c")["sha256"],
                      "bytes": len((self.root / "font.c").read_bytes()),
                      "producer": self.producer}
        self.request = {"schema": audit_tool.REQUEST_SCHEMA,
                        "fonts": [{"id": "zh", "manifest_id": "shared-zh",
                                   "file": self.ref("font.c"), "symbol": "test_zh",
                                   "inputs": [self.ref("source.c"), self.ref("chars.txt")],
                                   "producer": self.producer.copy(),
                                   "summary": self.ref("summary.json"),
                                   "fallbacks": [{"symbol": "lv_font_montserrat_16",
                                                  "file": self.ref("latin.c")}]}],
                        "layout": {"diameter": 360},
                        "pages": [{"id": "card", "widgets": [
                            {"id": "title", "font": "zh", "texts": ["\u9898\u7b54 01!"],
                             "dynamic": {"mode": "finite", "ranges": [["U+0030", "U+0039"]]},
                             "binding": {"kind": "direct", "widget": "title", "source": self.ref("page.c")},
                             "rect": {"x": 100, "y": 100, "width": 100, "height": 24}}]}]}
        self.save_manifest()

    def write(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            data = data.encode("utf-8")
        path.write_bytes(data)
        return path

    def ref(self, relative):
        return {"path": relative, "sha256": hashlib.sha256((self.root / relative).read_bytes()).hexdigest()}

    def json_write(self, relative, value):
        self.write(relative, json.dumps(value, ensure_ascii=False))
        return self.ref(relative)

    def save_manifest(self, entries=None):
        reference = self.json_write(".agents/tools/assets/manifest.json",
                                    {"schema": "lsdk-assets/1", "assets": entries if entries is not None else [self.entry]})
        self.request["manifest"] = reference

    def run_audit(self, request=None):
        result = audit_tool.audit(self.request if request is None else request, self.root)
        ids = [item["id"] for item in result["checks"]]
        self.assertEqual(len(ids), len(set(ids)), "check IDs must be stable and unique")
        self.assertTrue(all(item["status"] in audit_tool.STATUSES for item in result["checks"]))
        return result

    def item(self, result, key):
        return next(item for item in result["checks"] if item["id"] == key)

    def status(self, result, key, status):
        self.assertEqual(status, self.item(result, key)["status"], self.item(result, key))

    def bind_source(self, text):
        self.write("page.c", text)
        self.request["pages"][0]["widgets"][0]["binding"]["source"] = self.ref("page.c")

    @property
    def widget(self):
        return self.request["pages"][0]["widgets"][0]

    def test_real_generator_actual_glyphs_binding_and_round_bounds(self):
        result = self.run_audit()
        for key in ("fonts.zh.freshness", "fonts.zh.parsed", "fonts.zh.summary",
                    PAGE_KEY + "text", PAGE_KEY + "dynamic", PAGE_KEY + "binding", PAGE_KEY + "layout"):
            self.status(result, key, "PASS")
        self.status(result, "pages.card.visibility", "NOT RUN")
        self.assertEqual(("NOT RUN", 3), (result["status"], result["exit_code"]))

    def test_current_repository_font_uses_registry_paths_and_reproduces(self):
        def reference(name):
            return {"path": name, "sha256": hashlib.sha256((REPO / name).read_bytes()).hexdigest()}

        producer = self.shared["producer"]
        options = dict(zip(producer[1::2], producer[2::2]))
        request = {"schema": audit_tool.REQUEST_SCHEMA, "manifest": reference(MANIFEST),
                   "fonts": [{"id": "registered", "manifest_id": self.shared["id"],
                              "file": reference(self.shared["path"]), "symbol": options["--name"],
                              "inputs": [reference(options["--font"]), reference(options["--chars"])],
                              "producer": producer,
                              "fallbacks": [{"symbol": options["--fallback"], "file": reference(LATIN)}]}]}
        result = audit_tool.audit(request, REPO)
        self.status(result, "fonts.registered.manifest", "PASS")
        self.status(result, "fonts.registered.freshness", "PASS")
        self.status(result, "fonts.registered.parsed", "PASS")
        self.assertEqual(("PASS", 0), (result["status"], result["exit_code"]), result)

    def test_missing_fixed_glyph_fails_with_codepoint(self):
        self.widget["texts"].append("\u9f98")
        result = self.run_audit()
        self.status(result, PAGE_KEY + "text", "FAIL")
        self.assertIn("U+9F98", self.item(result, PAGE_KEY + "text")["evidence"]["missing"])
        self.assertEqual(1, result["exit_code"])

    def test_missing_dynamic_glyph_fails(self):
        self.widget["dynamic"] = {"mode": "finite", "codepoints": ["U+9F98"]}
        self.status(self.run_audit(), PAGE_KEY + "dynamic", "FAIL")

    def test_missing_punctuation_is_not_ignored(self):
        self.widget["texts"] = ["\uff0c"]
        self.status(self.run_audit(), PAGE_KEY + "text", "FAIL")

    def test_font_generation_success_does_not_hide_old_widget_font(self):
        self.bind_source("void page(void) { lv_obj_set_style_text_font(title, &old_font, 0); }")
        result = self.run_audit()
        self.status(result, "fonts.zh.freshness", "PASS")
        self.status(result, PAGE_KEY + "text", "PASS")
        self.status(result, PAGE_KEY + "binding", "FAIL")

    def test_unknown_dynamic_repertoire_is_not_run(self):
        self.widget["dynamic"] = {"mode": "unknown"}
        result = self.run_audit()
        self.status(result, PAGE_KEY + "dynamic", "NOT RUN")
        self.assertIsNone(self.item(result, PAGE_KEY + "dynamic")["evidence"]["missing"])

    def test_no_dynamic_text_is_explicit(self):
        self.widget["dynamic"] = {"mode": "none"}
        self.status(self.run_audit(), PAGE_KEY + "dynamic", "PASS")
        del self.widget["dynamic"]
        self.status(self.run_audit(), PAGE_KEY + "dynamic", "NOT RUN")

    def test_fallback_without_actual_file_is_unknown(self):
        del self.request["fonts"][0]["fallbacks"]
        self.status(self.run_audit(), PAGE_KEY + "text", "NOT RUN")

    def test_fallback_is_the_actual_pointer_not_a_declared_extra_font(self):
        self.request["fonts"][0]["fallbacks"][0]["symbol"] = "test_zh"
        self.status(self.run_audit(), "fonts.zh.fallback.0.link", "FAIL")

    def test_generated_output_digest_drift(self):
        self.write("font.c", (self.root / "font.c").read_bytes() + b"\n")
        self.status(self.run_audit(), "fonts.zh.file", "FAIL")

    def test_manifest_digest_drift(self):
        self.write(".agents/tools/assets/manifest.json", "{}")
        self.status(self.run_audit(), "manifest.file", "FAIL")

    def test_manifest_output_hash_mismatch(self):
        self.entry["sha256"] = "0" * 64
        self.save_manifest()
        self.status(self.run_audit(), "fonts.zh.manifest", "FAIL")

    def test_manifest_byte_count_mismatch(self):
        self.entry["bytes"] += 1
        self.save_manifest()
        self.status(self.run_audit(), "fonts.zh.manifest", "FAIL")

    def test_source_digest_drift(self):
        self.write("source.c", self.source_data + b"\n")
        self.status(self.run_audit(), "fonts.zh.input.0", "FAIL")

    def test_current_inputs_with_stale_generated_font_fail(self):
        self.write("chars.txt", "\u56fe")
        self.request["fonts"][0]["inputs"][1] = self.ref("chars.txt")
        self.status(self.run_audit(), "fonts.zh.freshness", "FAIL")

    def test_generator_summary_cannot_substitute_for_actual_output(self):
        report = json.loads((self.root / "summary.json").read_text(encoding="utf-8"))
        report["glyphs"] += 1
        self.request["fonts"][0]["summary"] = self.json_write("summary.json", report)
        self.status(self.run_audit(), "fonts.zh.summary", "FAIL")

    def test_conversion_parameters_are_pinned(self):
        self.request["fonts"][0]["producer"] = self.producer + ["--text", "x"]
        self.status(self.run_audit(), "fonts.zh.freshness", "FAIL")

    def test_missing_input_digests_cannot_claim_freshness(self):
        self.request["fonts"][0]["inputs"] = []
        self.status(self.run_audit(), "fonts.zh.freshness", "NOT RUN")

    def test_manifest_duplicate_is_rejected(self):
        self.save_manifest([self.entry, self.entry])
        self.status(self.run_audit(), "manifest", "FAIL")

    def test_unregistered_resource_fails(self):
        self.request["fonts"][0]["manifest_id"] = "unregistered"
        self.status(self.run_audit(), "fonts.zh.manifest", "FAIL")

    def test_bad_manifest_source_type_is_an_assertion_not_a_crash(self):
        self.entry["source"] = []
        self.save_manifest()
        self.status(self.run_audit(), "fonts.zh.freshness", "FAIL")

    def test_corners_clip_even_when_center_is_visible(self):
        self.widget["rect"] = {"x": 0, "y": 0, "width": 40, "height": 40}
        self.status(self.run_audit(), PAGE_KEY + "layout", "FAIL")

    def test_centred_safe_square_has_an_exact_geometric_definition(self):
        self.widget["rect"] = {"x": 53, "y": 53, "width": 254, "height": 254}
        self.status(self.run_audit(), PAGE_KEY + "layout", "PASS")

    def test_touching_the_closed_circle_boundary_passes(self):
        self.request["layout"] = {"diameter": 10}
        self.widget["rect"] = {"x": 2, "y": 1, "width": 6, "height": 8}
        self.status(self.run_audit(), PAGE_KEY + "layout", "PASS")
        self.request["layout"]["inset"] = 0.001
        self.status(self.run_audit(), PAGE_KEY + "layout", "FAIL")

    def test_unknown_or_dynamic_position_is_not_run(self):
        for rect in (None, {}, {"dynamic": True}, {"x": 180}):
            with self.subTest(rect=rect):
                self.widget["rect"] = rect
                self.status(self.run_audit(), PAGE_KEY + "layout", "NOT RUN")

    def test_dynamic_font_binding_is_unknown(self):
        self.bind_source("void page(void) { lv_obj_set_style_text_font(title, choose_font(), 0); }")
        self.status(self.run_audit(), PAGE_KEY + "binding", "NOT RUN")

    def test_conditional_bindings_and_style_states_are_unknown(self):
        for code in ("#if FEATURE\nlv_obj_set_style_text_font(title, &test_zh, 0);\n#endif",
                     "if (enabled) lv_obj_set_style_text_font(title, &test_zh, 0);",
                     "lv_obj_set_style_text_font(title, &test_zh, LV_STATE_PRESSED);",
                     "lv_obj_set_style_text_font(title, &test_zh, 0); lv_obj_add_style(title, theme, 0);"):
            with self.subTest(code=code):
                self.bind_source(code)
                self.status(self.run_audit(), PAGE_KEY + "binding", "NOT RUN")

    def test_comments_strings_and_other_widgets_cannot_prove_binding(self):
        for code in ("/* lv_obj_set_style_text_font(title, &test_zh, 0); */",
                     '// lv_obj_set_style_text_font(title, &test_zh, 0);',
                     'const char *example = "lv_obj_set_style_text_font(title, &test_zh, 0);";',
                     "lv_obj_set_style_text_font(other, &test_zh, 0);"):
            with self.subTest(code=code):
                self.bind_source(code)
                self.status(self.run_audit(), PAGE_KEY + "binding", "NOT RUN")

    def shared_binding(self, symbol="test_zh", guard="obj != NULL"):
        self.write("ui_font.c", "const lv_font_t *ui_font_zh(void) { return &%s; }\n"
                   "void ui_font_zh_apply(lv_obj_t *obj) { if (%s) {\n"
                   "    lv_obj_set_style_text_font(obj, ui_font_zh(), 0);\n} }\n" % (symbol, guard))
        self.bind_source("void page(void) { ui_font_zh_apply(title); }")
        self.widget["binding"]["kind"] = "shared"
        self.widget["binding"]["accessor"] = self.ref("ui_font.c")

    def test_shared_accessor_checks_actual_return_and_apply(self):
        self.shared_binding()
        self.status(self.run_audit(), PAGE_KEY + "binding", "PASS")
        self.shared_binding(symbol="old_font")
        self.status(self.run_audit(), PAGE_KEY + "binding", "FAIL")

    def test_shared_accessor_arbitrary_conditions_remain_unknown(self):
        self.shared_binding(guard="never_called")
        self.status(self.run_audit(), PAGE_KEY + "binding", "NOT RUN")

    def test_shared_accessor_function_return_binding(self):
        self.shared_binding()
        self.bind_source("void page(void) { lv_obj_set_style_text_font(title, ui_font_zh(), 0); }")
        self.status(self.run_audit(), PAGE_KEY + "binding", "PASS")

    def map_request(self, text=None, limits=None):
        self.write("build.map", text if text is not None else
                   "Linker script and memory map\n"
                   " .text.title 0x00001000 0x80 build/page.o\n"
                   " .bss.title\n 0x00002000 0x20 build/page.o\n")
        self.request["memory"] = {"static": {"map": self.ref("build.map"),
                                              "limits": limits or {"flash_bytes": 128, "ram_bytes": 32}}}

    def test_map_pass_never_becomes_runtime_pass(self):
        self.map_request()
        result = self.run_audit()
        self.status(result, "memory.static.flash_bytes", "PASS")
        self.status(result, "memory.static.ram_bytes", "PASS")
        for metric in audit_tool.RUNTIME_METRICS:
            key = "memory.runtime." + metric
            self.status(result, key, "NOT RUN")
            self.assertIsNone(self.item(result, key)["evidence"]["observed"])
        self.assertEqual(3, result["exit_code"])

    def test_map_budget_excess_is_rejected_before_flash(self):
        self.map_request(limits={"flash_bytes": 127, "ram_bytes": 32})
        self.status(self.run_audit(), "memory.static.flash_bytes", "FAIL")

    def test_empty_or_unmatched_map_is_unknown_not_zero(self):
        self.map_request(text="Linker script and memory map\n")
        result = self.run_audit()
        self.status(result, "memory.static", "NOT RUN")
        self.assertIsNone(self.item(result, "memory.static")["evidence"]["observed"])
        self.map_request()
        self.request["memory"]["static"]["match"] = ["not-linked"]
        self.status(self.run_audit(), "memory.static", "NOT RUN")

    def test_map_data_attribution_is_not_claimed_as_whole_ram(self):
        self.map_request(text="Linker script and memory map\n"
                         " .data.title 0x00001000 0x40 build/page.o\n")
        result = self.run_audit()
        self.assertEqual(64, self.item(result, "memory.static.flash_bytes")["evidence"]["observed"])
        self.assertEqual(64, self.item(result, "memory.static.ram_bytes")["evidence"]["observed"])
        self.status(result, "memory.static.ram_bytes", "FAIL")
        self.assertIn("full RAM", self.item(result, "memory.static.ram_bytes")["message"])

    def runtime_request(self, metrics=None, **changes):
        self.write("firmware.binpkg", b"test firmware")
        defaults = {"font_peak_bytes": 32, "decoder_peak_bytes": 64,
                    "task_stack_peak_bytes": 96, "heap_peak_bytes": 80,
                    "largest_free_block_bytes": 128}
        report = {"schema": audit_tool.RUNTIME_SCHEMA, "run_id": "test-run",
                  "firmware_sha256": self.ref("firmware.binpkg")["sha256"],
                  "measured_at": "2026-11-26T16:00:00+08:00", "scenario": "test fixture",
                  "metrics": defaults if metrics is None else metrics}
        report.update(changes)
        self.json_write("runtime.log", {"run_id": "test-run",
                                       "firmware_sha256": self.ref("firmware.binpkg")["sha256"],
                                       "metrics": defaults if metrics is None else metrics})
        report["source"] = self.ref("runtime.log")
        runtime = {"run_id": "test-run", "firmware": self.ref("firmware.binpkg"),
                   "evidence": self.json_write("runtime.json", report),
                   "limits": {metric: 64 if metric == "largest_free_block_bytes" else 100
                              for metric in audit_tool.RUNTIME_METRICS}}
        self.request.setdefault("memory", {})["runtime"] = runtime

    def test_recorded_runtime_budgets_and_contiguous_block_direction(self):
        self.runtime_request()
        result = self.run_audit()
        self.status(result, "memory.runtime.identity", "PASS")
        for metric in audit_tool.RUNTIME_METRICS:
            self.status(result, "memory.runtime." + metric, "PASS")
        self.runtime_request(metrics={"heap_peak_bytes": 101, "largest_free_block_bytes": 63})
        result = self.run_audit()
        self.status(result, "memory.runtime.heap_peak_bytes", "FAIL")
        self.status(result, "memory.runtime.largest_free_block_bytes", "FAIL")

    def test_incomplete_measurements_stay_unknown(self):
        self.runtime_request(metrics={"heap_peak_bytes": 0})
        result = self.run_audit()
        self.status(result, "memory.runtime.heap_peak_bytes", "PASS")
        self.status(result, "memory.runtime.font_peak_bytes", "NOT RUN")
        self.assertIsNone(self.item(result, "memory.runtime.font_peak_bytes")["evidence"]["observed"])

    def test_stale_measurement_identity_fails(self):
        for changes in ({"run_id": "old-run"}, {"firmware_sha256": "0" * 64},
                        {"schema": "unknown"}, {"measured_at": "2026-11-26"}):
            with self.subTest(changes=changes):
                self.runtime_request(**changes)
                result = self.run_audit()
                self.status(result, "memory.runtime.identity", "FAIL")
                self.status(result, "memory.runtime.heap_peak_bytes", "NOT RUN")

    def test_runtime_values_must_be_measured_integer_bytes(self):
        for value in (True, -1, "80", 80.5):
            with self.subTest(value=value):
                self.runtime_request(metrics={"heap_peak_bytes": value})
                self.status(self.run_audit(), "memory.runtime.heap_peak_bytes", "FAIL")

    def test_resource_paths_cannot_escape_or_use_machine_specific_forms(self):
        for path in ("../secret", "/private/file", "C:" + "/private/file", "C:secret", "//server/share/file",
                     "folder/../../secret", "folder\\file", "./font.c", "folder//file", "font.c/"):
            with self.subTest(path=path):
                request = copy.deepcopy(self.request)
                request["fonts"][0]["file"]["path"] = path
                result = self.run_audit(request)
                self.status(result, "fonts.zh.file", "FAIL")
                self.assertNotIn(path, json.dumps(result))

    def test_existing_file_outside_root_cannot_be_read(self):
        sibling = self.root.parent / (self.root.name + "-secret")
        sibling.write_bytes(b"private")
        self.addCleanup(sibling.unlink)
        self.request["fonts"][0]["file"] = {"path": "../" + sibling.name,
                                               "sha256": hashlib.sha256(b"private").hexdigest()}
        real_read = Path.read_bytes
        def checked_read(path):
            self.assertNotEqual(sibling, path)
            return real_read(path)
        with mock.patch.object(Path, "read_bytes", checked_read):
            self.status(self.run_audit(), "fonts.zh.file", "FAIL")

    def test_symlink_escape_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="resource-outside-") as outside:
            target = Path(outside) / "private.c"
            target.write_bytes(b"private")
            try:
                (self.root / "link").symlink_to(outside, target_is_directory=True)
            except OSError as exc:
                self.skipTest("symlink creation unavailable: " + type(exc).__name__)
            self.request["fonts"][0]["file"] = {"path": "link/private.c",
                                                   "sha256": hashlib.sha256(b"private").hexdigest()}
            self.status(self.run_audit(), "fonts.zh.file", "FAIL")

    def test_no_document_or_manifest_command_execution(self):
        self.entry["producer"] = ["python", "-c", "raise SystemExit('should not execute')"]
        self.request["fonts"][0]["producer"] = self.entry["producer"]
        self.save_manifest()
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no execution")):
            self.status(self.run_audit(), "fonts.zh.freshness", "NOT RUN")

    def test_audited_root_cannot_replace_tool_implementations(self):
        self.write(".agents/tools/fonts/gen_font_subset.py", "raise AssertionError('untrusted code')")
        self.write(".agents/tools/assets/asset.py", "raise AssertionError('untrusted code')")
        self.status(self.run_audit(), "fonts.zh.freshness", "PASS")

    def test_request_digest_is_canonical_and_changes_with_requirements(self):
        original = copy.deepcopy(self.request)
        result = self.run_audit()
        self.assertEqual(original, self.request)
        self.assertEqual(audit_tool.evidence.canonical_digest(original), result["request_sha256"])
        reordered = dict(reversed(list(original.items())))
        self.assertEqual(result["request_sha256"], audit_tool.request_digest(reordered))
        self.widget["texts"].append("extra")
        self.assertNotEqual(result["request_sha256"], self.run_audit()["request_sha256"])

    def test_output_is_portable_and_json_serializable(self):
        blob = json.dumps(self.run_audit(), allow_nan=False)
        self.assertNotIn(str(self.root), blob)
        self.assertNotIn(self.root.as_posix(), blob)
        for item in self.run_audit()["checks"]:
            if "path" in item["evidence"]:
                self.assertFalse(Path(item["evidence"]["path"]).is_absolute())

    def test_empty_request_is_incomplete_not_pass(self):
        result = self.run_audit({"schema": audit_tool.REQUEST_SCHEMA})
        self.assertEqual(("NOT RUN", 3), (result["status"], result["exit_code"]))

    def test_strict_normalized_input_and_invalid_schema_exit_two(self):
        for request in ({}, [], {"schema": "v0"},
                        {"schema": audit_tool.REQUEST_SCHEMA, "command": "run anything"},
                        {"schema": audit_tool.REQUEST_SCHEMA, "layout": {"diameter": True}},
                        {"schema": audit_tool.REQUEST_SCHEMA, "layout": {"diameter": float("nan")}}):
            with self.subTest(request=request):
                self.assertEqual(2, self.run_audit(request)["exit_code"])

    def test_invalid_repertoire_is_rejected(self):
        for dynamic in ({"mode": "finite"}, {"mode": "none", "texts": ["ignored"]},
                        {"mode": "finite", "codepoints": ["U+D800"]},
                        {"mode": "finite", "ranges": [["U+0039", "U+0030"]]},
                        {"mode": "finite", "ranges": [["U+0001", "U+10FFFF"]]}):
            with self.subTest(dynamic=dynamic):
                self.widget["dynamic"] = dynamic
                self.assertEqual(2, self.run_audit()["exit_code"])

    def test_valid_selected_font_only_audit_can_pass(self):
        request = {key: value for key, value in self.request.items() if key in ("schema", "manifest", "fonts")}
        result = self.run_audit(request)
        self.assertEqual(("PASS", 0), (result["status"], result["exit_code"]))

    def test_cli_reports_zero_one_two_and_three(self):
        good = {key: value for key, value in self.request.items() if key in ("schema", "manifest", "fonts")}
        bad = copy.deepcopy(good)
        bad["fonts"][0]["file"]["sha256"] = "0" * 64
        for expected, request in ((0, good), (1, bad), (2, {}), (3, self.request)):
            with self.subTest(expected=expected):
                self.json_write("request.json", request)
                process = subprocess.run([sys.executable, "-B", str(REPO / ".agents/tools/product/resource_audit.py"),
                                          "request.json", "--root", str(self.root), "--json"],
                                         capture_output=True, text=True, encoding="utf-8", timeout=20,
                                         env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
                self.assertEqual(expected, process.returncode, process.stdout + process.stderr)
                self.assertEqual(expected, json.loads(process.stdout)["exit_code"])

    def asset_request(self, data, image=None, **changes):
        self.write("image.dat", data)
        entry = {"id": "image", "kind": "payload", "path": "image.dat",
                 "sha256": self.ref("image.dat")["sha256"], "bytes": len(data)}
        entry.update(changes)
        self.save_manifest([self.entry, entry])
        resource = {"manifest_id": "image", "file": self.ref("image.dat")}
        if image is not None:
            resource["image"] = image
        self.request["assets"] = [resource]
        return resource

    def test_image_header_dimensions_and_format_match(self):
        self.asset_request(b"GIF89a\x60\x00\x30\x00", {"format": "GIF", "width": 96, "height": 48})
        self.status(self.run_audit(), "assets.image.image", "PASS")
        self.request["assets"][0]["image"]["width"] = 95
        self.status(self.run_audit(), "assets.image.image", "FAIL")
        self.request["assets"][0]["image"]["format"] = "PNG"
        self.status(self.run_audit(), "assets.image.image", "FAIL")

    def test_encoded_png_header_is_not_a_filename_claim(self):
        header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" + (96).to_bytes(4, "big") + (48).to_bytes(4, "big")
        self.asset_request(header, {"format": "PNG", "width": 96, "height": 48})
        result = self.run_audit()
        self.status(result, "assets.image.image", "PASS")
        self.assertIn("decoding and rendering remain unproved", self.item(result, "assets.image.image")["message"])

    def test_raw_payload_never_proves_dimensions_from_byte_count_alone(self):
        self.asset_request(b"\x00" * 128, {"format": "RGB565", "width": 8, "height": 8})
        self.status(self.run_audit(), "assets.image.image", "NOT RUN")

    def test_existing_image_emitter_descriptor_is_inspected(self):
        asset = audit_tool._module("resource_test_asset", ".agents/tools/assets/asset.py")
        text = asset.emit_lvgl_image(2, 1, [(255, 0, 0), (0, 255, 0)], "test_image")
        self.asset_request(text.encode("utf-8"), {"format": "LV_IMG_CF_TRUE_COLOR", "width": 2, "height": 1})
        self.status(self.run_audit(), "assets.image.image", "PASS")

    def test_source_images_cannot_silently_reuse_changed_input(self):
        self.write("input.gif", b"original image")
        resource = self.asset_request(b"converted", source="input.gif", kind="generated", producer=[".agents/tools/assets/asset.py", "image"])
        resource["inputs"] = [self.ref("input.gif")]
        resource["producer"] = [".agents/tools/assets/asset.py", "image"]
        self.write("input.gif", b"new image")
        self.status(self.run_audit(), "assets.image.input.0", "FAIL")

    def test_font_bitmap_or_cmap_cannot_claim_reserved_glyph_zero(self):
        source = (self.root / "font.c").read_text(encoding="utf-8")
        source = source.replace(".glyph_id_start = 1,", ".glyph_id_start = 0,", 1)
        self.write("font.c", source)
        self.request["fonts"][0]["file"] = self.ref("font.c")
        self.entry["sha256"] = self.ref("font.c")["sha256"]
        self.entry["bytes"] = len((self.root / "font.c").read_bytes())
        self.save_manifest()
        self.status(self.run_audit(), PAGE_KEY + "text", "FAIL")

    def test_sparse_cmap_uses_runtime_offsets_not_parser_shortcuts(self):
        font = self.gfs.Font(str(self.root / "latin.c"))
        self.assertTrue(audit_tool._glyph(font, 0x2022))
        self.assertFalse(audit_tool._glyph(font, 0x9F98))

    def test_audit_does_not_write_resources_or_emit_to_stdout(self):
        before = {path.relative_to(self.root).as_posix(): path.read_bytes()
                  for path in self.root.rglob("*") if path.is_file()}
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), mock.patch.object(Path, "write_bytes", side_effect=AssertionError("read only")):
            self.run_audit()
        after = {path.relative_to(self.root).as_posix(): path.read_bytes()
                 for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)
        self.assertEqual("", stream.getvalue())

    def test_reuses_shared_portable_path_helpers(self):
        with mock.patch.object(audit_tool.evidence, "inside", wraps=audit_tool.evidence.inside) as inside:
            self.run_audit()
            self.assertTrue(inside.called)

    def test_cli_rejects_unsafe_request_path_without_echoing_it(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = audit_tool.main(["../secret.json", "--root", str(self.root), "--json"])
        self.assertEqual(2, code)
        self.assertNotIn(str(self.root), stream.getvalue())
        self.assertNotIn("../secret.json", stream.getvalue())

    def test_empty_existing_manifest_does_not_hide_unregistered_resource(self):
        self.save_manifest([])
        self.status(self.run_audit(), "fonts.zh.manifest", "FAIL")

    def test_macro_font_alias_cannot_prove_actual_binding(self):
        self.bind_source("#define test_zh old_font\n"
                         "void page(void) { lv_obj_set_style_text_font(title, &test_zh, 0); }")
        self.status(self.run_audit(), PAGE_KEY + "binding", "NOT RUN")

    def test_whitespace_only_fixed_text_has_no_glyph_claim(self):
        self.widget["texts"] = ["\n\r"]
        self.status(self.run_audit(), PAGE_KEY + "text", "NOT RUN")

    def test_large_finite_coordinates_cannot_emit_infinity(self):
        self.widget["rect"] = {"x": 1e308, "y": 1e308, "width": 1e308, "height": 1e308}
        result = self.run_audit()
        self.status(result, PAGE_KEY + "layout", "FAIL")
        json.dumps(result, allow_nan=False)

    def test_empty_measurement_record_cannot_prove_runtime(self):
        self.runtime_request()
        self.write("runtime.log", "")
        report = json.loads((self.root / "runtime.json").read_text(encoding="utf-8"))
        report["source"] = self.ref("runtime.log")
        self.request["memory"]["runtime"]["evidence"] = self.json_write("runtime.json", report)
        result = self.run_audit()
        self.status(result, "memory.runtime.identity", "FAIL")
        self.status(result, "memory.runtime.heap_peak_bytes", "NOT RUN")

    def test_duplicate_json_keys_and_nonfinite_values_are_rejected(self):
        for text in ('{"schema":"wrong","schema":"lsdk-resource-request/1"}',
                     '{"schema":"lsdk-resource-request/1", "layout":{"diameter":NaN}}'):
            with self.subTest(text=text):
                self.write("request.json", text)
                with contextlib.redirect_stdout(io.StringIO()):
                    code = audit_tool.main(["request.json", "--root", str(self.root), "--json"])
                self.assertEqual(2, code)

    def test_runtime_numeric_summary_must_match_raw_measurements(self):
        self.runtime_request()
        record = json.loads((self.root / "runtime.log").read_text(encoding="utf-8"))
        record["metrics"]["heap_peak_bytes"] = 101
        self.json_write("runtime.log", record)
        report = json.loads((self.root / "runtime.json").read_text(encoding="utf-8"))
        report["source"] = self.ref("runtime.log")
        self.request["memory"]["runtime"]["evidence"] = self.json_write("runtime.json", report)
        self.status(self.run_audit(), "memory.runtime.heap_peak_bytes", "FAIL")

    def test_unparseable_raw_record_does_not_turn_asserted_numbers_into_measurements(self):
        self.runtime_request()
        self.write("runtime.log", "a log with no metrics")
        report = json.loads((self.root / "runtime.json").read_text(encoding="utf-8"))
        report["source"] = self.ref("runtime.log")
        self.request["memory"]["runtime"]["evidence"] = self.json_write("runtime.json", report)
        result = self.run_audit()
        self.status(result, "memory.runtime.source_identity", "NOT RUN")
        self.status(result, "memory.runtime.heap_peak_bytes", "NOT RUN")


if __name__ == "__main__":
    unittest.main(verbosity=2)
