#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host unit tests for tools/flashtools/flash_cli/pkgversion.py (the app-only
SDK-release guard). stdlib only - no pyserial, no hardware, no network.

The guard exists because of a measured, reproducible failure: four app-only
burns of a 1.7.0 app onto a module whose base package was 1.6.02 all burned and
verified cleanly, then the module stopped enumerating USB (2026-10-15). The
tests below pin
the three decisions that guard makes - allow, refuse, and "say so but do not
invent a failure" - plus the string parsing they rest on.

Run:
    python tools/flashtools/flash_cli/tests/test_pkgversion.py
    python -m unittest discover -s tools/flashtools/flash_cli/tests -v
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))          # tools/flashtools/flash_cli/

import pkgversion  # noqa: E402


def _imagedata(files):
    """Minimal imagedata.json-shaped dict: {type: file} -> imageinfo list."""
    return {"imageinfo": [{"type": t, "file": f, "addr": "0x400000"}
                          for t, f in files]}


class TestExtractImageVersions(unittest.TestCase):
    """The app image carries `V<x.y.z>_appV<n>\\0` (main.c -> __Liot_SetAppSdkversion)."""

    def test_finds_version_in_app_image(self):
        data = b"\x00appUserTask\x00V1.7.0_appV01\x00L_CT4IT02_1698W demo start"
        self.assertEqual(pkgversion.extract_image_versions(data), ["1.7.0"])

    def test_finds_two_part_patch(self):
        # measured 2026-11-02 in a 1.6.02-era package: patch "02" not "2"
        data = b"appUserTask\x00V1.6.02_appV01\x00"
        self.assertEqual(pkgversion.extract_image_versions(data), ["1.6.02"])

    def test_ignores_bare_version_without_appv(self):
        # a base (AP) image contains an incidental V9.0.0 and must not look
        # like an app image - measured in components/basePkg/F9D_A/*.bin
        self.assertEqual(pkgversion.extract_image_versions(b"\x00V9.0.0\x00"), [])

    def test_ignores_version_without_trailing_nul(self):
        # "V1.7.0_appV01x" is not a version literal
        self.assertEqual(
            pkgversion.extract_image_versions(b"V1.7.0_appV01xyz"), [])

    def test_empty_image_is_no_version_not_a_mismatch(self):
        self.assertEqual(pkgversion.extract_image_versions(b""), [])

    def test_reports_every_distinct_release(self):
        data = b"V1.7.0_appV01\x00 ... V1.6.02_appV01\x00"
        self.assertEqual(pkgversion.extract_image_versions(data),
                         ["1.6.02", "1.7.0"])


class TestExtractCgmrVersion(unittest.TestCase):
    """AT+CGMR prints `+CGMR: F9D_A_V0101-<SDK>_appV<n>`."""

    def test_reads_release_from_real_answer(self):
        self.assertEqual(
            pkgversion.extract_cgmr_version("+CGMR: F9D_A_V0101-V1.7.0_appV01"),
            "1.7.0")

    def test_reads_old_release(self):
        self.assertEqual(
            pkgversion.extract_cgmr_version("+CGMR: F9D_A_V0101-V1.6.02_appV01"),
            "1.6.02")

    def test_ati_identity_line_is_not_a_version(self):
        # ATI -> "Lierda, F9D_A F9D_A_V0101": no dots, must not parse
        self.assertIsNone(pkgversion.extract_cgmr_version(
            "Lierda, F9D_A F9D_A_V0101"))

    def test_missing_answer(self):
        for value in (None, "", "OK", "ERROR"):
            self.assertIsNone(pkgversion.extract_cgmr_version(value))


class TestVersionKey(unittest.TestCase):
    """`1.6.02` and `1.6.2` are the same release; string compare would not be."""

    def test_padded_patch_equals_unpadded(self):
        self.assertTrue(pkgversion.same_version("1.6.02", "1.6.2"))

    def test_different_release(self):
        self.assertFalse(pkgversion.same_version("1.6.02", "1.7.0"))

    def test_key_normalises(self):
        self.assertEqual(pkgversion.version_key("V1.6.02_appV01"), (1, 6, 2))

    def test_key_none_for_junk(self):
        self.assertIsNone(pkgversion.version_key("no version here"))
        self.assertIsNone(pkgversion.version_key(None))


class TestReadAppVersion(unittest.TestCase):
    """The package side of the comparison: bytes + imagedata.json only."""

    def _pkg(self, files, blobs):
        """Write blobs into a temp dir and return (dir, imagedata dict)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for name, data in blobs.items():
            (root / name).write_bytes(data)
        return root, _imagedata(files)

    def test_reads_version_from_pkgflxapp(self):
        root, doc = self._pkg(
            [("BL", "bl.bin"), ("PKGFLXAPP", "app.bin")],
            {"bl.bin": b"\x00no version\x00",
             "app.bin": b"appUserTask\x00V1.7.0_appV01\x00"})
        version, note = pkgversion.read_app_version(root, doc)
        self.assertEqual(version, "1.7.0")
        self.assertIn("app.bin", note)

    def test_missing_pkgflxapp_entry_is_unknown(self):
        root, doc = self._pkg([("AP", "ap.bin")], {"ap.bin": b"V1.7.0_appV01"})
        version, note = pkgversion.read_app_version(root, doc)
        self.assertIsNone(version)
        self.assertIn("no PKGFLXAPP", note)

    def test_missing_file_is_unknown_not_crash(self):
        root, doc = self._pkg([("PKGFLXAPP", "gone.bin")], {})
        version, note = pkgversion.read_app_version(root, doc)
        self.assertIsNone(version)
        self.assertIn("cannot read", note)

    def test_unparsable_image_is_unknown(self):
        # third-party / pre-stripped images have no SDK marker: the guard must
        # not turn that into a hard stop, or people learn to pass --force
        root, doc = self._pkg([("PKGFLXAPP", "app.bin")],
                              {"app.bin": b"\x00no marker at all\x00"})
        version, note = pkgversion.read_app_version(root, doc)
        self.assertIsNone(version)
        self.assertIn("no SDK marker", note)

    def test_ambiguous_markers_are_unknown(self):
        root, doc = self._pkg([("PKGFLXAPP", "app.bin")],
                              {"app.bin": b"V1.7.0_appV01\x00V1.6.02_appV01\x00"})
        version, note = pkgversion.read_app_version(root, doc)
        self.assertIsNone(version)
        self.assertIn("ambiguous", note)

    def test_tolerates_missing_imageinfo(self):
        version, note = pkgversion.read_app_version(Path("."), {})
        self.assertIsNone(version)
        self.assertIn("no PKGFLXAPP", note)


class TestAppOnlyVerdict(unittest.TestCase):
    """The three-way decision, minus the I/O."""

    def test_match_is_ok(self):
        kind, detail = pkgversion.app_only_verdict("1.7.0", "1.7.0")
        self.assertEqual(kind, pkgversion.OK)
        self.assertIn("1.7.0", detail)

    def test_padded_patch_still_matches(self):
        kind, _ = pkgversion.app_only_verdict("1.7.0", "1.7.00")
        self.assertEqual(kind, pkgversion.OK)

    def test_mismatch_is_refused(self):
        # the exact 2026-11-02 shape: app 1.7.0, module base 1.6.02
        kind, detail = pkgversion.app_only_verdict("1.7.0", "1.6.02")
        self.assertEqual(kind, pkgversion.MISMATCH)
        self.assertIn("1.7.0", detail)
        self.assertIn("1.6.02", detail)

    def test_unknown_package_side(self):
        kind, detail = pkgversion.app_only_verdict(None, "1.7.0")
        self.assertEqual(kind, pkgversion.UNKNOWN)
        self.assertIn("package", detail)

    def test_unknown_module_side(self):
        kind, detail = pkgversion.app_only_verdict("1.7.0", None)
        self.assertEqual(kind, pkgversion.UNKNOWN)
        self.assertIn("module", detail)

    def test_unknown_is_never_mismatch(self):
        # a guard that can only say ok/unknown/mismatch must not report a
        # mismatch it cannot prove
        for left, right in ((None, None), ("", "1.7.0"), ("1.7.0", "")):
            kind, _ = pkgversion.app_only_verdict(left, right)
            self.assertNotEqual(kind, pkgversion.MISMATCH)


class TestGuardIsWiredIntoFlashPy(unittest.TestCase):
    """Source contract: flash.py must actually call the guard, and the guard
    must be reachable before download mode is entered."""

    @classmethod
    def setUpClass(cls):
        cls.src = (HERE.parent / "flash.py").read_text(encoding="utf-8")

    def test_flash_py_imports_pkgversion(self):
        self.assertIn("import pkgversion", self.src)

    def test_precheck_calls_verdict(self):
        self.assertIn("pkgversion.app_only_verdict(", self.src)

    def test_precheck_receives_package_and_tool_dir(self):
        self.assertIn("app_only_precheck(at_port, app_region, args, imagedata, "
                      "tool_dir)", self.src)

    def test_guard_runs_before_download_mode(self):
        # ordering matters: refusing after entering download mode is useless.
        # Match the *call* (indented, inside burn()), not the `def` above it.
        guard = self.src.index("app_only_precheck(at_port, app_region, args,")
        download = self.src.index("\n        enter_download_mode(at_port)")
        self.assertLess(guard, download)

    def test_force_is_the_only_override(self):
        self.assertIn("--force", self.src)
        self.assertIn("args.force", self.src)


class TestGuardDocExists(unittest.TestCase):
    """The failure this guard prevents is documented where a human will look."""

    def test_user_doc_mentions_sdk_release_guard(self):
        repo = HERE.parent.parent.parent.parent
        doc = repo / "tools" / "flashtools" / "FLASH_USAGE.md"
        self.assertTrue(doc.is_file(), "closed-loop doc missing: %s" % doc)
        text = doc.read_text(encoding="utf-8", errors="replace")
        self.assertIn("SDK", text)
        self.assertIn("--type app", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
