#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the pre-flight switch combination checker.

Each rule is asserted in the direction that matters: the illegal combination is
caught (so the tool earns its keep) *and* the legal one is not flagged (so it
does not cry wolf and get ignored). Defaults come from the project `config`
file; the two cases that pin them down (app defaults pass, demo defaults pass)
would fail loudly if the Makefile defaults ever move.

Run with: python .agents/tools/build/tests/test_app_combo.py
"""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_app_combo as combo


def run(argv):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = combo.main(argv)
    return code, buffer.getvalue()


def findings(argv):
    code, out = run(argv + ["--json"])
    return code, json.loads(out)["findings"]


def rules(argv):
    return [f["rule"] for f in findings(argv)[1]]


class DefaultsTests(unittest.TestCase):
    def test_app_defaults_are_legal(self):
        self.assertEqual(run(["--mode", "app"])[0], 0)

    def test_demo_defaults_are_legal_and_quiet(self):
        code, out = run(["--mode", "demo"])
        self.assertEqual(code, 0)
        self.assertNotIn("[WARN]", out)


class AppRuleTests(unittest.TestCase):
    def test_app_mode_with_nothing_to_run_fails(self):
        self.assertIn("R1", rules(["--mode", "app", "APP_BAJI_EN=n",
                                   "APP_RECORD_CARD_EN=n"]))

    def test_one_app_is_enough(self):
        self.assertEqual(run(["--mode", "app", "APP_BAJI_EN=n", "APP_LOCATION_EN=y"])[0], 0)

    def test_skin_without_watchface_fails(self):
        self.assertIn("R2", rules(["--mode", "app", "APP_WATCHFACE_EN=n",
                                   "APP_WATCHFACE_EARTH_2015_EN=y"]))

    def test_default_build_is_not_flagged_by_the_skin_rule(self):
        # EARTH defaults to y and WATCHFACE to n: untouched defaults must stay
        # silent, exactly like the Makefile's origin check.
        self.assertNotIn("R2", rules(["--mode", "app"]))

    def test_app_switch_in_demo_mode_warns_but_passes(self):
        code, out = run(["--mode", "demo", "APP_BAJI_EN=y"])
        self.assertEqual(code, 0)
        self.assertIn("R11", out)


class PeripheralRuleTests(unittest.TestCase):
    def test_headless_mp3_vs_sound_demo(self):
        self.assertIn("R3", rules(["--mode", "app", "APP_MP3_HEADLESS_EN=y",
                                   "HWDEMO_AUDIO_ES8375_EN=y"]))

    def test_headless_mp3_vs_salary(self):
        self.assertIn("R4", rules(["--mode", "app", "APP_MP3_HEADLESS_EN=y",
                                   "APP_SALARY_EN=y"]))

    def test_headless_mp3_vs_sleep(self):
        self.assertIn("R5", rules(["--mode", "app", "APP_MP3_HEADLESS_EN=y",
                                   "HWDEMO_SLEEP_EN=y"]))

    def test_sleep_needs_exclusive_peripherals(self):
        self.assertIn("R6", rules(["--mode", "demo", "HWDEMO_SLEEP_EN=y",
                                   "HWDEMO_LCD_EN=y"]))

    def test_sleep_alone_is_legal(self):
        self.assertEqual(run(["--mode", "demo", "HWDEMO_SLEEP_EN=y"])[0], 0)

    def test_extflash_fs_vs_photo_lfs(self):
        self.assertIn("R8", rules(["--mode", "demo", "HWDEMO_EXTFLASH_MODE=fs",
                                   "HWDEMO_LVGL_PHOTO_LFS_EN=y"]))

    def test_bad_extflash_mode(self):
        self.assertIn("R7", rules(["--mode", "demo", "HWDEMO_EXTFLASH_MODE=weird"]))

    def test_battery_ui_needs_adc(self):
        self.assertIn("R9", rules(["--mode", "demo", "HWDEMO_BATTERY_UI_LVGL_EN=y"]))

    def test_bad_splash_mode(self):
        self.assertIn("R10", rules(["--mode", "app", "APP_BOOT_SPLASH_MODE=png"]))


class ParsingRuleTests(unittest.TestCase):
    def test_unknown_switch_with_suggestion(self):
        code, fs = findings(["--mode", "demo", "HWDEMO_SLAEP_EN=y"])
        self.assertEqual(code, 1)
        hit = [f for f in fs if f["rule"] == "R12"][0]
        self.assertIn("HWDEMO_SLEEP_EN", hit["message"])

    def test_numeric_switch_is_rejected_except_for_splash(self):
        self.assertIn("R13", rules(["--mode", "demo", "HWDEMO_BAJI_EN=1"]))
        self.assertEqual(run(["--mode", "app", "APP_BOOT_SPLASH_EN=1"])[0], 0)

    def test_sound_mode_alone_warns(self):
        self.assertIn("R14", rules(["--mode", "demo", "HWDEMO_AUDIO_MODE=es8375"]))

    def test_command_paste_parses_mode_and_switches(self):
        code, fs = findings(["--command",
                             "make all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 "
                             "MODEMPKG=F9D_A BUILD_MODE=app APP_MP3_EN=y"])
        self.assertEqual(code, 0, fs)

    def test_missing_mode_is_usage_error(self):
        self.assertEqual(run(["APP_BAJI_EN=y"])[0], 2)

    def test_unparsable_switch_is_usage_error(self):
        self.assertEqual(run(["--mode", "demo", "APP_BAJI_EN"])[0], 2)

    def test_json_shape(self):
        code, out = run(["--mode", "demo", "HWDEMO_SLEEP_EN=y", "--json"])
        data = json.loads(out)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["mode"], "demo")
        self.assertIsInstance(data["findings"], list)


if __name__ == "__main__":
    unittest.main(verbosity=2)
