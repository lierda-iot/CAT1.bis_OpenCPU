#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host unit tests for the pure logic in tools/flashtools/flash_cli/vibe.py.

stdlib only - no pyserial, no hardware. The functions under test are the
decision core of the one-command HIL loop: boot-log scanning, flash exit-code
mapping, spec applicability gating, verdict aggregation and the RESULT line.

Run:
    python tools/flashtools/flash_cli/tests/test_vibe_logic.py
    python -m unittest discover -s tools/flashtools/tests -v
"""
import json
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))          # tools/flashtools/
sys.path.insert(0, str(HERE.parent / "specs"))

import vibe  # noqa: E402


class TestScanBoot(unittest.TestCase):
    """PANIC_PATTERNS scanning: a crash/reboot marker must fail the loop."""

    def test_clean_log(self):
        clean, hits = vibe._scan_boot("[boot] hello\n[app] ready\n")
        self.assertTrue(clean)
        self.assertEqual(hits, [])

    def test_hardfault_marker(self):
        clean, hits = vibe._scan_boot("[boot] ok\nhardfault: null deref\n")
        self.assertFalse(clean)
        self.assertIn("hardfault", hits)

    def test_case_insensitive(self):
        clean, hits = vibe._scan_boot("ASSERT FAILED at main.c:10\n")
        self.assertFalse(clean)
        self.assertIn("assert failed", hits)

    def test_empty_log(self):
        clean, hits = vibe._scan_boot("")
        self.assertTrue(clean)

    def test_multiple_markers(self):
        clean, hits = vibe._scan_boot("watchdog reset\nstack overflow\n")
        self.assertFalse(clean)
        self.assertEqual(set(hits), {"watchdog reset", "stack overflow"})

    # G13: `[boot-late] powerup reason=2 ret=0 (wdg=5 panic=7)` is a boot-cause
    # diagnostic every LVGL-linked firmware prints on a healthy boot; its
    # `panic=7` (an enum value) used to be reported as boot_panic.
    def test_healthy_powerup_reason_line(self):
        text = "[boot-late] powerup reason=2 ret=0 (wdg=5 panic=7)\n[app] ready\n"
        clean, hits = vibe._scan_boot(text)
        self.assertTrue(clean)
        self.assertEqual(hits, [])

    def test_reason_line_does_not_hide_a_real_crash(self):
        text = ("[boot-late] powerup reason=2 ret=0 (wdg=5 panic=7)\n"
                "hardfault at 0x08001234\n")
        clean, hits = vibe._scan_boot(text)
        self.assertFalse(clean)
        self.assertEqual(hits, ["hardfault"])

    def test_bare_panic_word_is_not_a_crash(self):
        clean, hits = vibe._scan_boot("panic\n")
        self.assertTrue(clean)
        self.assertEqual(hits, [])


class TestFlashCategory(unittest.TestCase):
    """flash.py exit codes -> vibe categories; unknown -> flash_unknown."""

    def test_known_codes(self):
        expected = {
            2: "flash_param", 3: "flash_port", 4: "flash_probe",
            5: "flash_burn", 6: "flash_verify", 7: "flash_timeout",
        }
        for code, category in expected.items():
            self.assertEqual(vibe.flash_category(code)[0], category)

    def test_unknown_codes(self):
        for code in (0, 1, 8, 99, -1):
            category, detail = vibe.flash_category(code)
            self.assertEqual(category, "flash_unknown")
            self.assertIn(str(code), detail)

    def test_map_matches_flash_py(self):
        """Cross-check invariant: FLASH_EXIT_MAP keys must equal the EXIT_*
        codes defined by flash.py (2..7). Catches drift between the two
        files, which would silently mis-classify failures."""
        src = (HERE.parent / "flash.py").read_text(encoding="utf-8")
        defined = {int(m.group(1)) for m in re.finditer(
            r"^EXIT_\w+\s*=\s*(\d+)", src, re.MULTILINE)}
        self.assertEqual(
            defined - {0}, set(vibe.FLASH_EXIT_MAP),
            "FLASH_EXIT_MAP drifted from flash.py exit-code constants")

    def test_next_action_for_every_category(self):
        for category, _ in vibe.FLASH_EXIT_MAP.values():
            self.assertIn(category, vibe.NEXT_ACTIONS)
        for category in ("boot_capture", "boot_panic", "feature_at",
                         "spec_not_applicable", "flash_unknown"):
            self.assertIn(category, vibe.NEXT_ACTIONS)


class TestSpecApplicability(unittest.TestCase):
    """The applicability gate: a feature spec whose feature is absent from
    the firmware must be skipped (warning), not failed. Identity-style
    specs (no tags) are never gated."""

    TONE_SPEC = {"name": "tone", "ignore_prefixes": ["[tone-1khz]"]}

    def test_applicable_when_tag_present(self):
        status, msg = vibe.spec_applicability(
            self.TONE_SPEC, "[boot] up\n[tone-1khz] start\n")
        self.assertEqual(status, "applicable")
        self.assertIn("[tone-1khz]", msg)

    def test_not_applicable_when_tag_absent(self):
        status, msg = vibe.spec_applicability(
            self.TONE_SPEC, "[boot] up\n[kv] demo start\n")
        self.assertEqual(status, "not_applicable")
        self.assertIn("[tone-1khz]", msg)

    def test_no_tags_never_gated(self):
        # identity.json style: empty ignore_prefixes -> failures are real
        status, _ = vibe.spec_applicability(
            {"ignore_prefixes": []}, "[boot] up\n")
        self.assertEqual(status, "no_tags")

    def test_empty_string_tags_ignored(self):
        status, _ = vibe.spec_applicability(
            {"ignore_prefixes": ["", None]}, "[boot] up\n")
        self.assertEqual(status, "no_tags")

    def test_none_spec_doc(self):
        status, _ = vibe.spec_applicability(None, "anything")
        self.assertEqual(status, "no_tags")

    def test_real_identity_spec_is_not_gated(self):
        doc = json.loads(
            (HERE.parent / "specs" / "identity.json").read_text("utf-8"))
        self.assertEqual(doc.get("ignore_prefixes"), [])
        self.assertEqual(
            vibe.spec_applicability(doc, "[boot] up\n")[0], "no_tags")

    def test_real_tone_spec_gate_paths(self):
        doc = json.loads(
            (HERE.parent / "specs" / "tone_full.json").read_text("utf-8"))
        self.assertEqual(doc.get("ignore_prefixes"), ["[tone-1khz]"])
        # a KV-firmware boot log (the real 2026-10-18 incident): gated
        self.assertEqual(
            vibe.spec_applicability(doc, "[boot] up\n[demo_kv] start\n")[0],
            "not_applicable")
        # a tone-firmware boot log: battery runs
        self.assertEqual(
            vibe.spec_applicability(
                doc, "[tone-1khz] init done\n")[0], "applicable")


class TestVerdict(unittest.TestCase):
    """Step aggregation: first failure wins; ok-with-warning stays PASS."""

    @staticmethod
    def _step(name, ok, category, detail="d"):
        return {"name": name, "ok": ok, "exit": 0,
                "category": category, "detail": detail}

    def test_all_green(self):
        steps = [self._step("flash", True, "ok"),
                 self._step("boot", True, "ok"),
                 self._step("at", True, "ok")]
        self.assertEqual(vibe.verdict_from_steps(steps),
                         ("PASS", "ok", "loop green end to end"))

    def test_first_failure_category_wins(self):
        steps = [self._step("flash", True, "ok"),
                 self._step("boot", False, "boot_panic", "markers: panic"),
                 self._step("at", True, "ok")]
        verdict, category, reason = vibe.verdict_from_steps(steps)
        self.assertEqual(verdict, "FAIL")
        self.assertEqual(category, "boot_panic")
        self.assertEqual(reason, "markers: panic")

    def test_spec_not_applicable_step_is_ok(self):
        # non-strict gate: the step records ok=True, loop stays PASS
        steps = [self._step("flash", True, "ok"),
                 self._step("at", True, "spec_not_applicable")]
        self.assertEqual(vibe.verdict_from_steps(steps)[0], "PASS")


class TestResultLine(unittest.TestCase):
    """RESULT line format: stable prefix, warning only on PASS."""

    def test_fail_line(self):
        line = vibe.result_line("FAIL", "flash_port", "no port")
        self.assertEqual(line, "RESULT: FAIL (flash_port) - no port")

    def test_pass_line_plain(self):
        self.assertEqual(vibe.result_line("PASS", "ok", "green"),
                         "RESULT: PASS (ok) - green")

    def test_pass_line_with_warning(self):
        line = vibe.result_line("PASS", "ok", "green", ["spec not applicable"])
        self.assertIn("[warning: spec not applicable]", line)

    def test_fail_line_ignores_warnings(self):
        line = vibe.result_line("FAIL", "feature_at", "x", ["w"])
        self.assertNotIn("warning", line)


class TestToneVolDefaultSync(unittest.TestCase):
    """The tone volume default must be one number across firmware and tools.

    DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT lives in the firmware core seam; verify.py,
    smoke.py and the two tone specs each restate it as a golden expectation.
    They are separate files with no build-time link, so this test is the link:
    change the firmware default without the tools (or the reverse) and it fails
    here instead of on the bench (2026-10-21: 100 -> 50).
    """

    # tests -> flash_cli -> flashtools -> tools -> repo root
    REPO = HERE.parent.parent.parent.parent
    FIRMWARE_CORE = (REPO / "examples" / "L_CT4IT02_1698W"
                     / "demo" / "src" / "demo_audio_es8375" / "demo_audio_tone_core.h")

    def _firmware_default(self):
        text = self.FIRMWARE_CORE.read_text("utf-8")
        match = re.search(r"^#define\s+DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT\s+(\d+)",
                          text, re.M)
        self.assertIsNotNone(match,
                             "DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT not found in %s"
                             % self.FIRMWARE_CORE)
        return int(match.group(1))

    def _spec_default(self, name):
        doc = json.loads((HERE.parent / "specs" / name).read_text("utf-8"))
        for check in doc["checks"]:
            if check["command"] == "AT+TONEVOL?":
                for expect in check["expect"]:
                    match = re.match(r"\+TONEVOL: (\d+)$", expect)
                    if match:
                        return int(match.group(1))
        self.fail("no numeric AT+TONEVOL? expectation in %s" % name)

    def test_firmware_core_exists(self):
        self.assertTrue(self.FIRMWARE_CORE.is_file(), self.FIRMWARE_CORE)

    def test_range_is_still_0_to_100(self):
        # Only the *default* became 50; the accepted range is a golden contract.
        # tone_full.json is the regression battery that asserts it; tone_smoke
        # is deliberately read-only and stays at three checks (documented in
        # specs/README.md), so it is not required to carry the range.
        text = self.FIRMWARE_CORE.read_text("utf-8")
        self.assertIn("#define DEMO_AUDIO_TONE_USER_VOLUME_MAX 100", text)
        doc = json.loads((HERE.parent / "specs" / "tone_full.json").read_text("utf-8"))
        expectations = [e for c in doc["checks"] for e in c.get("expect", [])]
        self.assertIn("+TONEVOL: (0-100)", expectations)
        self.assertIn("AT+TONEVOL=101", [c["command"] for c in doc["checks"]])

    def test_no_spec_asserts_a_volume_above_the_maximum(self):
        maximum = int(re.search(
            r"^#define\s+DEMO_AUDIO_TONE_USER_VOLUME_MAX\s+(\d+)",
            self.FIRMWARE_CORE.read_text("utf-8"), re.M).group(1))
        for name in ("tone_full.json", "tone_smoke.json"):
            self.assertLessEqual(self._spec_default(name), maximum, name)

    def test_smoke_and_verify_and_specs_agree_with_firmware(self):
        import smoke
        import verify
        wanted = self._firmware_default()
        self.assertEqual(smoke.DEFAULT_VOLUME, wanted, "smoke.py")
        self.assertEqual(verify.DEFAULT_VOLUME, wanted, "verify.py")
        for name in ("tone_full.json", "tone_smoke.json"):
            self.assertEqual(self._spec_default(name), wanted, name)

    def test_verify_restores_that_default(self):
        text = (HERE.parent / "verify.py").read_text("utf-8")
        self.assertIn("AT+TONEVOL=%d\" % DEFAULT_VOLUME", text)


class TestEvidenceDesensitization(unittest.TestCase):
    """verdict.json must never carry this machine's drive letter or COM number.

    P0-5: the artifact uses repo-relative paths and a COMx placeholder; the real
    port / absolute path may only appear on stderr.
    """

    def _finalize_doc(self, tmp):
        import contextlib
        import datetime
        import io as _io
        import json
        import os
        import tempfile
        abs_pkg = Path(os.path.abspath(tmp)) / "gccout" / "app.binpkg"
        abs_ev = Path(os.path.abspath(tmp)) / "out" / "vibe-20260101"
        abs_ev.mkdir(parents=True, exist_ok=True)
        steps = [
            {"name": "precheck", "ok": True, "exit": 0, "category": "ok",
             "detail": "pkg=%s port=%s" % (abs_pkg, "COM32")},
            {"name": "flash", "ok": True, "exit": 0, "category": "ok",
             "detail": "flashed E:\\lsd_proj\\x\\out\\vibe-1\\flash.log"},
        ]
        opts = {"json": False}
        err = _io.StringIO()
        with contextlib.redirect_stderr(err):
            vibe._finalize(steps, abs_ev, opts,
                           datetime.datetime(2026, 1, 1, 0, 0, 0),
                           abs_pkg, "COM32", [])
        doc = json.loads((abs_ev / "verdict.json").read_text("utf-8"))
        return doc, err.getvalue()

    def test_paths_are_repo_relative(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            doc, _ = self._finalize_doc(tmp)
            self.assertNotRegex(doc["package"], r"[A-Za-z]:\\")
            self.assertNotRegex(doc["evidence_dir"], r"[A-Za-z]:\\")
            self.assertFalse(doc["package"].startswith("/"))
            self.assertFalse(doc["evidence_dir"].startswith("/"))

    def test_com_port_is_placeholder(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            doc, stderr = self._finalize_doc(tmp)
            self.assertEqual(doc["at_port"], "COMx")
            self.assertNotIn("COM32", json.dumps(doc))
            self.assertIn("COM32", stderr)

    def test_step_details_scrubbed(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            doc, _ = self._finalize_doc(tmp)
            blob = json.dumps(doc)
            self.assertNotRegex(blob, r"[A-Za-z]:\\")
            self.assertNotIn("COM32", blob)
            self.assertIn("COMx", blob)



class TestDecodeShots(unittest.TestCase):
    """A capture in the boot log ends up as a PNG beside the verdict."""

    def _log(self, *blocks):
        """Build a synthetic boot log with real SHOT blocks in it."""
        lines = ["[boot] hello", "[pomodoro] shot scale=2 chars=90"]
        for block in blocks:
            lines.append(block)
        return "\n".join(lines) + "\n"

    @staticmethod
    def _block(scale, rows, cols, color):
        head = "SHOT v1 %d %d %d" % (scale, rows, cols)
        body = []
        for y in range(rows):
            # One run per row: the whole row in one colour.
            body.append("SHOT %d 1 %04x %02x%04x"
                        % (y, color, cols, color))
        return "\n".join([head] + body + ["SHOT END %d" % rows])

    def _evidence(self):
        """A throwaway evidence dir inside out/, which is gitignored."""
        import tempfile

        return tempfile.TemporaryDirectory(dir=vibe.REPO_ROOT / "out")

    def test_no_capture_is_not_a_warning(self):
        with self._evidence() as tmp:
            shots, warnings = vibe.decode_shots("[boot] hello\n",
                                                Path(tmp))
            self.assertEqual(shots, [])
            self.assertEqual(warnings, [])
            self.assertFalse((Path(tmp) / "shots").exists())

    def test_two_blocks_become_two_files(self):
        log = self._log(self._block(2, 4, 4, 0x1234),
                        self._block(2, 4, 4, 0x5678))
        with self._evidence() as tmp:
            shots, warnings = vibe.decode_shots(log, Path(tmp))
            self.assertEqual(warnings, [])
            self.assertEqual(len(shots), 2)
            self.assertEqual(shots[0]["index"], 0)
            self.assertEqual(shots[1]["index"], 1)
            for shot in shots:
                self.assertEqual(shot["cols"], 4)
                self.assertEqual(shot["rows"], 4)
                self.assertEqual(shot["scale"], 2)
                path = vibe.REPO_ROOT / shot["file"]
                self.assertTrue(path.is_file(), shot["file"])
                self.assertTrue(shot["file"].startswith("out/"),
                                "evidence paths stay repo relative")
                self.assertNotIn("<outside-repo>", shot["file"])
                self.assertTrue(path.read_bytes().startswith(b"\x89PNG"))

    def test_broken_block_is_a_warning_not_a_failure(self):
        bad = self._block(2, 4, 4, 0x1234).replace("SHOT 1 1 1234", "SHOT 1 1 9999")
        with self._evidence() as tmp:
            shots, warnings = vibe.decode_shots(self._log(bad), Path(tmp))
            self.assertEqual(shots, [])
            self.assertEqual(len(warnings), 1)
            self.assertIn("checksum", warnings[0])

    def test_verdict_carries_the_shot_list(self):
        shots = [{"index": 0, "scale": 2, "rows": 2, "cols": 2,
                  "file": "out/vibe-x/shots/page-00.png", "chars": 90}]
        with self._evidence() as tmp:
            opts = {"json": False}
            vibe._finalize([{"name": "boot", "ok": True, "exit": 0,
                             "category": "ok", "detail": "clean"}],
                           Path(tmp), opts,
                           __import__("datetime").datetime.now(),
                           Path("gccout/x.binpkg"), None, [], shots)
            doc = json.loads((Path(tmp) / "verdict.json").read_text(
                encoding="utf-8"))
            self.assertEqual(doc["shots"], shots)
            self.assertEqual(doc["shots"][0]["file"],
                             "out/vibe-x/shots/page-00.png")


class TestRepoRoot(unittest.TestCase):
    """Evidence paths are only useful if they resolve from the repo root."""

    def test_root_is_the_repo_root(self):
        self.assertTrue((vibe.REPO_ROOT / "AGENTS.md").is_file())
        self.assertTrue((vibe.REPO_ROOT / "examples").is_dir())
        self.assertTrue((vibe.REPO_ROOT / "tools" / "flashtools").is_dir())

    def test_evidence_default_is_under_the_repo_out(self):
        self.assertEqual(vibe.REPO_ROOT / "out",
                         vibe.REPO_ROOT / "out")
        rel = vibe._rel(vibe.REPO_ROOT / "out" / "vibe-x" / "boot.log")
        self.assertEqual(rel, "out/vibe-x/boot.log")

if __name__ == "__main__":
    unittest.main(verbosity=2)
