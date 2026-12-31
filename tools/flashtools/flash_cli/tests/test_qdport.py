#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host unit tests for tools/flashtools/flash_cli/qdport.py.

The download port is found by description, never by a COM number, so the
description strings are a contract with the driver INF. Two facts are pinned:

1. the vendor spelling "Lierda QDLoade Port" (no trailing "r") is the one
   sprdvcom.inf 4.21.39.134 declares (read 2026-11-18) and therefore the only
   one an installed module can present today - it must keep matching, or
   flashing stops working;
2. the corrected "Lierda QDLoader Port" is accepted as well (compat added
   2026-11-18) so a driver that fixes the typo does not brick the burn.

Equally important: the other Lierda ports must not match, or `--port` detection
would hand the flash tool an AT or log port.

Run:
    python tools/flashtools/flash_cli/tests/test_qdport.py
    python -m unittest discover -s tools/flashtools/flash_cli/tests -v
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))          # tools/flashtools/flash_cli/

import qdport  # noqa: E402


class FakePort:
    """Minimal stand-in for serial.tools.list_ports_common.ListPortInfo."""

    def __init__(self, device, description):
        self.device = device
        self.description = description


class TestSpellings(unittest.TestCase):
    def test_vendor_spelling_matches(self):
        # the exact string sprdvcom.inf declares for USB\VID_17D1&PID_0001
        self.assertTrue(qdport.matches("Lierda QDLoade Port"))

    def test_corrected_spelling_matches(self):
        self.assertTrue(qdport.matches("Lierda QDLoader Port"))

    def test_vendor_spelling_is_canonical(self):
        # messages, evidence and the golden port model quote ACCEPTED_DESCS[0]
        self.assertEqual(qdport.ACCEPTED_DESCS[0], "Lierda QDLoade Port")
        self.assertEqual(qdport.VENDOR_DESC, "Lierda QDLoade Port")
        self.assertEqual(qdport.VARIANT_DESC, "Lierda QDLoader Port")

    def test_suffix_is_tolerated(self):
        # some INF variants append the COM name to the friendly name
        self.assertTrue(qdport.matches("Lierda QDLoade Port (COM32)"))

    def test_case_is_folded(self):
        self.assertTrue(qdport.matches("lierda qdloade port"))
        self.assertTrue(qdport.matches("LIERDA QDLOADER PORT"))


class TestOtherPortsDoNotMatch(unittest.TestCase):
    def test_sibling_lierda_ports(self):
        for desc in ("Lierda At Port", "Lierda Log Port", "Lierda Uart Port"):
            with self.subTest(desc=desc):
                self.assertFalse(qdport.matches(desc))

    def test_unrelated_ports(self):
        for desc in ("", None, "Silicon Labs CP210x USB to UART Bridge",
                     "QDLoader Port", "USB Serial Port (COM3)"):
            with self.subTest(desc=desc):
                self.assertFalse(qdport.matches(desc))


class TestFind(unittest.TestCase):
    def test_find_returns_all_matches_in_order(self):
        ports = [FakePort("COM1", "Lierda At Port"),
                 FakePort("COM2", "Lierda QDLoade Port"),
                 FakePort("COM3", "Lierda QDLoader Port (COM3)"),
                 FakePort("COM4", "Silicon Labs CP210x")]
        self.assertEqual(qdport.find(ports), ["COM2", "COM3"])

    def test_find_is_empty_without_a_download_port(self):
        ports = [FakePort("COM1", "Lierda At Port")]
        self.assertEqual(qdport.find(ports), [])

    def test_find_ignores_objects_without_a_description(self):
        class Bare:
            device = "COM9"
        self.assertEqual(qdport.find([Bare()]), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
