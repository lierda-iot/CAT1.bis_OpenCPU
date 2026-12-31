#!/usr/bin/env python3
"""Unit tests for the canonical hardware variant table and collect.py."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import collect
import hardware_policy as hardware


class HardwarePolicyTests(unittest.TestCase):
    def test_default_is_v02_f8d_a_and_only_v02_is_external(self):
        self.assertEqual("V02", hardware.DEFAULT.label)
        self.assertEqual("NT26F8D0", hardware.DEFAULT.modem)
        self.assertEqual("F8D_A", hardware.DEFAULT.modem_pkg)
        self.assertEqual(b"F8D_A_V0101", hardware.DEFAULT.identity_anchor)
        self.assertTrue(hardware.DEFAULT.external_release)
        self.assertEqual("V01", hardware.variant_for_switch(0).label)
        self.assertEqual("NT26F9D0", hardware.variant_for_switch(0).modem)
        self.assertEqual("F9D_A", hardware.variant_for_switch(0).modem_pkg)
        self.assertFalse(hardware.variant_for_switch(0).external_release)

    def test_empty_switch_is_default_and_bad_switch_is_rejected(self):
        self.assertIs(hardware.DEFAULT, hardware.variant_for_switch(None))
        self.assertIs(hardware.DEFAULT, hardware.variant_for_switch(""))
        with self.assertRaises(ValueError):
            hardware.variant_for_switch(2)
        with self.assertRaises(ValueError):
            hardware.variant_for_label("V03")

    def test_row_variant_defaults_to_v02_and_can_request_v01(self):
        self.assertIs(hardware.DEFAULT, hardware.variant_for_row({}))
        self.assertEqual("V01", hardware.variant_for_row({"hwVariant": "V01"}).label)
        self.assertEqual("V01", hardware.variant_for_row({"hwV02": 0}).label)

    def test_mismatch_reports_wrong_baseline(self):
        self.assertIsNone(hardware.mismatch("NT26F8D0", "F8D_A", 1))
        self.assertIsNone(hardware.mismatch("NT26F9D0", "F9D_A", 0))
        self.assertIn("MODEM=NT26F8D0", hardware.mismatch("NT26F9D0", "F9D_A", 1) or "")
        self.assertIn("MODEMPKG=F9D_A", hardware.mismatch("NT26F9D0", "F8D_A", 0) or "")


class CollectPolicyTests(unittest.TestCase):
    ROW = {"id": "app.alpha", "kind": "app", "name": "alpha", "version": "1.0.0",
           "buildMode": "app", "switches": ["APP_BAJI_EN=y"]}

    def test_build_command_uses_v02_default(self):
        command = collect.build_command(self.ROW, {})
        self.assertIn("MODEM=NT26F8D0", command)
        self.assertIn("MODEMPKG=F8D_A", command)
        self.assertIn("LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1", command)
        self.assertNotIn("NT26F9D0", command)
        self.assertNotIn("F9D_A", command)

    def test_build_command_v01_requires_explicit_row_variant(self):
        row = dict(self.ROW, hwVariant="V01")
        command = collect.build_command(row, {})
        self.assertIn("MODEM=NT26F9D0", command)
        self.assertIn("MODEMPKG=F9D_A", command)
        self.assertIn("LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0", command)

    def test_built_package_and_identity_follow_variant(self):
        v02_path = collect.built_package(hardware.DEFAULT)
        v01_path = collect.built_package(hardware.variant_for_switch(0))
        self.assertEqual("L_CT4IT02_1698W_NT26F8D0_01.binpkg", v02_path.name)
        self.assertEqual("L_CT4IT02_1698W_NT26F9D0_01.binpkg", v01_path.name)
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "image.binpkg"
            fake.write_bytes(b"junk F8D_A_V0101 junk")
            self.assertEqual([], collect.identity_problems(fake, "app", hardware.DEFAULT))
            self.assertTrue(collect.identity_problems(
                fake, "app", hardware.variant_for_switch(0)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
