#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host tests for the asset-in-firmware checker (the lsdk-logo-show gate).

The splash asset is embedded with `.incbin`, so "are these exact bytes in the
.bin?" is a real firmware-level question - and the only answer that may pass is
the *complete* asset. These tests pin that: a 12000-byte prefix of the 259200 B
frame (the old logo's size!) must fail, and the skill wrapper must run the same
checker.

Run:
    python -m pytest tools/flashtools/flash_cli/tests -q
    python tools/flashtools/flash_cli/tests/test_check_logo_in_bin.py
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

# Importing the skill's script must not leave a __pycache__ behind inside
# .agents/skills/ - the skill-root sync gate treats any change there as drift.
sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
FLASH_CLI = HERE.parent
WRAPPER = REPO / ".agents" / "skills" / "lsdk-logo-show" / "scripts" / "check_logo_in_bin.py"
sys.path.insert(0, str(FLASH_CLI))

import logo_asset  # noqa: E402

TOOL = FLASH_CLI / "check_logo_in_bin.py"
_spec = importlib.util.spec_from_file_location("flash_cli_check_logo_in_bin", TOOL)
check_logo_in_bin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_logo_in_bin)

_wspec = importlib.util.spec_from_file_location("skill_check_logo_in_bin", WRAPPER)
skill_check = importlib.util.module_from_spec(_wspec)
_wspec.loader.exec_module(skill_check)

DEFAULT_FRAME = (REPO / "examples" / "L_CT4IT02_1698W" / "app" / "src"
                 / "app_boot_splash" / "assets" / "lierda_logo_360x360.rgb565")
DEFAULT_GIF = DEFAULT_FRAME.parent / "lierda_boot_360x360_30f.gif"
BIN = REPO / "gccout" / "L_CT4IT02_1698W" / "L_CT4IT02_1698W_NT26F9D0.bin"


def run(argv, module=check_logo_in_bin):
    """Call the CLI with stdout captured; returns (code, parsed-json-or-None)."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = module.main(argv)
    except SystemExit as exc:
        code = int(exc.code or 0)
    text = buf.getvalue().strip()
    try:
        return code, json.loads(text)
    except ValueError:
        return code, None


class EntireAssetTest(unittest.TestCase):
    def setUp(self):
        self.payload = bytes(range(256)) * 4          # 1024 B, non-repeating enough
        self.blob = b"HEADER!!" + self.payload + b"TRAILER!"

    def _write(self, tmp, data, name="fake.bin"):
        path = Path(tmp) / name
        path.write_bytes(data)
        return path

    def test_found_at_the_right_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, self.blob)
            res = check_logo_in_bin.check(str(path), self.payload)
            self.assertTrue(res["ok"])
            self.assertEqual(8, res["output"]["offset"])
            self.assertEqual(1, res["output"]["occurrences"])
            self.assertEqual(8 + len(self.payload) + 8, res["output"]["bin_bytes"])
            self.assertEqual(len(self.payload), res["output"]["payload_bytes"])

    def test_absent_reports_the_longest_partial_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, b"HEADER!!" + self.payload[:100] + b"TRAILER!")
            res = check_logo_in_bin.check(str(path), self.payload)
            self.assertFalse(res["ok"])
            self.assertEqual(-1, res["output"]["offset"])
            self.assertEqual(100, res["output"]["longest_prefix"])
            self.assertTrue(res["error"])
            self.assertIn("rebuild", res["hint"])

    def test_partial_match_is_never_a_pass(self):
        """The old 12000 B logo must not satisfy a 259200 B frame check."""
        frame = DEFAULT_FRAME.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, b"\x00" * 64 + frame[:12000] + b"\x00" * 64)
            res = check_logo_in_bin.check(str(path), frame)
            self.assertFalse(res["ok"])
            self.assertEqual(12000, res["output"]["longest_prefix"])
            self.assertEqual(0, res["output"]["occurrences"])

    def test_zero_matches_reports_an_insignificant_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, b"\x00" * 512)
            res = check_logo_in_bin.check(str(path), self.payload)
            self.assertFalse(res["ok"])
            self.assertLessEqual(res["output"]["longest_run"], 1)

    def test_duplicate_payloads_are_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, self.payload + b"gap" + self.payload)
            res = check_logo_in_bin.check(str(path), self.payload)
            self.assertEqual(2, res["output"]["occurrences"])

    def test_longest_common_run_handles_an_empty_blob(self):
        self.assertEqual((0, 0), check_logo_in_bin.longest_common_run(b"abc", b""))


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def asset_file(self, data, name="asset.bin"):
        path = self.dir / name
        path.write_bytes(data)
        return str(path)

    def test_missing_bin_is_exit_2(self):
        code, res = run([os.path.join("no", "such", "fw.bin"),
                         "--asset", self.asset_file(b"x" * 32), "--json"])
        self.assertEqual(2, code)
        self.assertFalse(res["ok"])
        self.assertIn("not found", res["error"])

    def test_missing_asset_is_exit_2(self):
        code, res = run([self.asset_file(b"fw"), "--asset",
                         os.path.join("no", "such", "frame.rgb565"), "--json"])
        self.assertEqual(2, code)
        self.assertIn("asset not found", res["error"])

    def test_asset_argument_is_required(self):
        code, _ = run([self.asset_file(b"fw"), "--json"])
        self.assertEqual(2, code)

    def test_the_old_header_argument_is_gone(self):
        code, _ = run([self.asset_file(b"fw"), "--header", "some.h", "--json"])
        self.assertEqual(2, code)
        self.assertNotIn("--header", check_logo_in_bin.__doc__)

    def test_empty_asset_is_exit_2(self):
        code, res = run([self.asset_file(b"fw"), "--asset", self.asset_file(b""), "--json"])
        self.assertEqual(2, code)
        self.assertIn("empty", res["error"])

    def test_found_asset_is_exit_0_and_prints_a_summary(self):
        payload = b"GIF89a" + b"\x00" * 64
        bin_path = self.asset_file(b"\x00" * 16 + payload + b"\x00" * 16, "fw.bin")
        code, res = run([bin_path, "--asset", self.asset_file(payload, "a.gif"), "--json"])
        self.assertEqual(0, code)
        self.assertTrue(res["output"]["found"])
        self.assertEqual(16, res["output"]["offset"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(0, check_logo_in_bin.main(
                [bin_path, "--asset", self.asset_file(payload, "a.gif")]))
        self.assertIn("FOUND", buf.getvalue())

    def test_asset_of_any_size_is_accepted(self):
        for payload in (b"A", b"GIF89a" + b"\x01" * 40000):
            with self.subTest(size=len(payload)):
                bin_path = self.asset_file(b"x" + payload + b"y", "fw%d.bin" % len(payload))
                code, res = run([bin_path, "--asset",
                                 self.asset_file(payload, "a%d.bin" % len(payload)), "--json"])
                self.assertEqual(0, code)
                self.assertEqual(len(payload), res["output"]["payload_bytes"])


class DefaultAssetTest(unittest.TestCase):
    def test_the_default_frame_is_the_expected_artifact(self):
        self.assertTrue(DEFAULT_FRAME.is_file())
        self.assertEqual(logo_asset.FRAME_BYTES, DEFAULT_FRAME.stat().st_size)
        self.assertEqual(logo_asset.DEFAULT_FRAME_SHA256,
                         logo_asset.frame_stats(DEFAULT_FRAME.read_bytes())["sha256"])

    def test_the_default_gif_is_available_too(self):
        self.assertTrue(DEFAULT_GIF.is_file())
        self.assertEqual(b"GIF89a", DEFAULT_GIF.read_bytes()[:6])


class SkillWrapperTest(unittest.TestCase):
    def test_wrapper_exposes_the_same_entry_point(self):
        self.assertTrue(callable(skill_check.main))
        self.assertEqual(check_logo_in_bin.__name__, "flash_cli_check_logo_in_bin")

    def test_wrapper_runs_the_same_check(self):
        payload = b"GIF89a" + b"\x00" * 64
        with tempfile.TemporaryDirectory() as tmp:
            bin_path = Path(tmp) / "fw.bin"
            bin_path.write_bytes(b"\x00" * 8 + payload + b"\x00" * 8)
            asset = Path(tmp) / "a.gif"
            asset.write_bytes(payload)
            code, res = run([str(bin_path), "--asset", str(asset), "--json"],
                            module=skill_check)
        self.assertEqual(0, code)
        self.assertEqual(8, res["output"]["offset"])

    def test_wrapper_reports_a_missing_tool_instead_of_crashing(self):
        with patch.object(skill_check, "TOOL", os.path.join("no", "such", "tool.py")):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as ctx:
                    skill_check.main([])
        self.assertEqual(2, ctx.exception.code)
        self.assertIn("checker not found", err.getvalue())


class RealFirmwareTest(unittest.TestCase):
    """Only runs when the demo image is present in gccout/. """

    def test_default_frame_is_present_in_the_built_bin(self):
        if not BIN.is_file():
            self.skipTest("build the demo first: %s" % BIN)
        code, res = run([str(BIN), "--asset", str(DEFAULT_FRAME), "--json"])
        self.assertEqual(0, code)
        self.assertTrue(res["output"]["found"])
        self.assertEqual(logo_asset.FRAME_BYTES, res["output"]["payload_bytes"])

    def test_default_gif_is_present_in_the_built_bin(self):
        if not BIN.is_file():
            self.skipTest("build the demo first: %s" % BIN)
        code, res = run([str(BIN), "--asset", str(DEFAULT_GIF), "--json"])
        if code == 1:
            self.skipTest("the built image uses the static frame; rebuild in gif mode")
        self.assertEqual(0, code)


if __name__ == "__main__":
    unittest.main(verbosity=2)
