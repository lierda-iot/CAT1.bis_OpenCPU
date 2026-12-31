#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for .agents/tools/assets/asset.py and .agents/tools/build/check_assets.py.

Everything here is host-only and network-free: the font tests stop at the
command line lv_font_conv would receive (--dry-run), and the image tests build
their own fixture PNG with Pillow. What is covered is exactly the part that
silently produces a wrong image or a wrong byte count:

  * RGB565 packing (byte order and the 5/6/5 split - getting it backwards shows
    as blue grass on the panel, not as an error);
  * RGB565+alpha packing: each pixel is 2 B little-endian colour plus 1 B alpha,
    and the descriptor must declare LV_IMG_CF_TRUE_COLOR_ALPHA;
  * the generated C header contract (marker, .data_size = sizeof(...), w/h),
  * integer geometry (--size / --scale / --frame validation),
  * the map parser, on a synthetic GNU ld map: attribution, archive members,
    flash vs RAM classification,
  * the asset gate: a corrupted hash and an unregistered file must both fail,
    because a gate that cannot fail is documentation.
"""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
sys.path.insert(0, os.path.join(ROOT, ".agents", "tools", "assets"))
sys.path.insert(0, os.path.join(ROOT, ".agents", "tools", "build"))

import asset  # noqa: E402
import check_assets  # noqa: E402


def read_text(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


def write_text(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_json(path):
    import json as _json
    with io.open(path, encoding="utf-8") as fh:
        return _json.load(fh)


def write_temp_png(path, size=(4, 2)):
    from PIL import Image
    img = Image.new("RGB", size)
    data = []
    for y in range(size[1]):
        for x in range(size[0]):
            data.append(((x * 60) % 256, (y * 120) % 256, ((x + y) * 30) % 256))
    img.putdata(data)
    img.save(path)


class Rgb565Tests(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(asset.rgb565(0, 0, 0), (0x00, 0x00))
        self.assertEqual(asset.rgb565(255, 255, 255), (0xFF, 0xFF))
        # Pure red keeps only the high five bits, and LVGL wants low byte first.
        self.assertEqual(asset.rgb565(255, 0, 0), (0x00, 0xF8))
        self.assertEqual(asset.rgb565(0, 255, 0), (0xE0, 0x07))
        self.assertEqual(asset.rgb565(0, 0, 255), (0x1F, 0x00))

    def test_low_bits_are_not_rounded_up(self):
        # 0xF8 and 0xFF must land in the same 5-bit bucket: a converter that
        # rounds instead of truncating shifts every gradient one step.
        self.assertEqual(asset.rgb565(0xF8, 0, 0), asset.rgb565(0xFF, 0, 0))


class GeometryTests(unittest.TestCase):
    def test_parse_size(self):
        self.assertEqual(asset.parse_size("96x96"), (96, 96))
        self.assertEqual(asset.parse_size("360X240"), (360, 240))
        self.assertIsNone(asset.parse_size(None))

    def test_parse_size_rejects_junk(self):
        for bad in ("96", "96x", "x96", "96*96", "0x0x0"):
            with self.assertRaises(asset.ToolError):
                asset.parse_size(bad)

    def test_parse_bg(self):
        self.assertEqual(asset.parse_bg("05070C"), (5, 7, 12))
        with self.assertRaises(asset.ToolError):
            asset.parse_bg("#05070C")


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asset-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_generated_c_contract(self):
        png = os.path.join(self.tmp, "fixture.png")
        write_temp_png(png)
        out = os.path.join(self.tmp, "icon.c")
        rc = asset.main(["image", "--src", png, "--out", out, "--name", "probe_icon",
                         "--bg", "000000"])
        self.assertEqual(rc, 0)
        text = read_text(out)
        self.assertIn(asset.GENERATED_MARK, text)
        self.assertIn("const lv_img_dsc_t probe_icon = {", text)
        self.assertIn(".header.w = 4,", text)
        self.assertIn(".header.h = 2,", text)
        self.assertIn(".header.cf = LV_IMG_CF_TRUE_COLOR,", text)
        self.assertIn(".data_size = sizeof(probe_icon_map),", text)
        self.assertIn("4x2 = 16 B", text)

    def test_scale_and_size_are_deterministic(self):
        png = os.path.join(self.tmp, "fixture.png")
        write_temp_png(png, size=(3, 3))
        first = os.path.join(self.tmp, "a.c")
        second = os.path.join(self.tmp, "b.c")
        for out in (first, second):
            self.assertEqual(asset.main(["image", "--src", png, "--out", out,
                                         "--name", "x", "--scale", "2"]), 0)
        self.assertEqual(read_text(first),
                         read_text(second))
        self.assertIn(".header.w = 6,", read_text(first))

    def test_check_only_detects_drift(self):
        png = os.path.join(self.tmp, "fixture.png")
        write_temp_png(png)
        out = os.path.join(self.tmp, "icon.c")
        argv = ["image", "--src", png, "--out", out, "--name", "x"]
        self.assertEqual(asset.main(argv), 0)
        self.assertEqual(asset.main(argv + ["--check-only"]), 0)
        text = read_text(out).replace("0x00", "0x11", 1)
        write_text(out, text)
        self.assertEqual(asset.main(argv + ["--check-only"]), 1)

    def test_alpha_output_preserves_transparency(self):
        from PIL import Image
        png = os.path.join(self.tmp, "alpha.png")
        img = Image.new("RGBA", (2, 1))
        img.putdata([(255, 0, 0, 255), (0, 255, 0, 128)])
        img.save(png)
        out = os.path.join(self.tmp, "alpha.c")
        rc = asset.main(["image", "--src", png, "--out", out, "--name", "probe_icon",
                         "--alpha"])
        self.assertEqual(rc, 0)
        text = read_text(out)
        self.assertIn(".header.cf = LV_IMG_CF_TRUE_COLOR_ALPHA,", text)
        self.assertIn("RGB565+alpha, 3 B/px", text)
        self.assertIn("2x1 = 6 B", text)
        match = re.search(r"probe_icon_map\[\] = \{(.*?)\};", text, re.S)
        self.assertIsNotNone(match)
        raw = bytes(int(token, 16)
                    for token in re.findall(r"0x([0-9a-f]{2})", match.group(1)))
        self.assertEqual(raw, b"\x00\xf8\xff\xe0\x07\x80")

    def test_alpha_is_c_only(self):
        png = os.path.join(self.tmp, "fixture.png")
        write_temp_png(png)
        with self.assertRaises(asset.ToolError):
            asset.cmd_image(asset.argparse.Namespace(
                src=png, out=os.path.join(self.tmp, "x.raw"), name=None,
                frame=None, size=None, scale=None, filter="nearest", bg=(0, 0, 0),
                format="raw", alpha=True, check_only=False))

    def test_missing_source_is_an_error(self):
        with self.assertRaises(asset.ToolError):
            asset.load_image(os.path.join(self.tmp, "nope.png"), None, (8, 8),
                             None, (0, 0, 0))


class FontTests(unittest.TestCase):
    def test_dry_run_names_the_tool_and_the_subset(self):
        tmp = tempfile.mkdtemp(prefix="asset-font-")
        try:
            font_file = os.path.join(tmp, "fake.ttf")
            write_text(font_file, "not a font")
            out = os.path.join(tmp, "app_font_16.c")
            argv = ["font", "--text", "温度正常", "--out", out,
                    "--font-file", font_file, "--dry-run"]
            result = asset.cmd_font(asset.argparse.Namespace(
                text="温度正常", out=out, size=16, bpp=4, font_file=font_file,
                range=None, dry_run=True, check_only=False))
            self.assertIn("lv_font_conv@1.5.2", " ".join(result["command"]))
            self.assertIn("--no-compress", result["command"])
            self.assertIn("温度正常", result["command"])
            self.assertEqual(result["glyphs"], 4)
            self.assertEqual(asset.main(argv), 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_missing_source_font_fails(self):
        with self.assertRaises(asset.ToolError):
            asset.cmd_font(asset.argparse.Namespace(
                text="ab", out="x.c", size=16, bpp=4, font_file="/nonexistent.ttf",
                range=None, dry_run=True, check_only=False))


SYNTHETIC_MAP = """\
Archive member included to satisfy reference by file (symbol)

 .text.demo_page
                0x08001000       0x40 /build/obj/demo_page_ui.o
 .rodata.page_table
                0x08002000      0x100 /build/obj/demo_page_ui.o
 .text.lv_obj_create
                0x08003000      0x200 /build/lib/liblvgl.a(lv_obj.o)
 .bss.heap
                0x20000000    0x4000 /build/obj/liot_os.o
"""


class MapReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asset-map-")
        self.path = os.path.join(self.tmp, "test.map")
        write_text(self.path,
                   "Linker script and memory map\n" + SYNTHETIC_MAP)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_attribution_and_member_names(self):
        per_object, _ = asset.parse_map(self.path)
        self.assertEqual(per_object["demo_page_ui.o"]["flash"], 0x140)
        self.assertEqual(per_object["demo_page_ui.o"]["ram"], 0)
        self.assertEqual(per_object["lv_obj.o"]["flash"], 0x200)
        self.assertEqual(per_object["liot_os.o"]["ram"], 0x4000)

    def test_report_returns_totals(self):
        result = asset.cmd_report(asset.argparse.Namespace(
            map=self.path, match=["demo_page"], top=5))
        self.assertEqual(result["matched_flash"], 0x140)
        self.assertEqual(result["image_flash"], 0x140 + 0x200)

    def test_missing_map_fails_loudly(self):
        with self.assertRaises(asset.ToolError):
            asset.parse_map(os.path.join(self.tmp, "absent.map"))


class AssetGateTests(unittest.TestCase):
    """The gate's own judgement, on a tiny hermetic manifest.

    Regenerating the real 259 KB splash frame belongs in one test
    (test_repository_manifest_passes); the mutation tests use a four-byte
    payload and a stub producer so the suite stays fast, and so a broken
    mutation is not masked by an unrelated 10 s conversion.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="asset-gate-")
        self.payload = os.path.join(self.tmp, "payload.bin")
        with open(self.payload, "wb") as fh:
            fh.write(b"\x01\x02\x03\x04")
        self.source = os.path.join(self.tmp, "source.bin")
        with open(self.source, "wb") as fh:
            fh.write(b"\xaa" * 8)
        self.producer = os.path.join(self.tmp, "producer.py")
        write_text(self.producer,
                   "import shutil, sys\n"
                   "src, out = sys.argv[1], sys.argv[3]\n"
                   "shutil.copyfile(src, out)\n")
        self.encoded = os.path.join(self.tmp, "encoded.bin")
        shutil.copyfile(self.source, self.encoded)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def manifest(self, mutate=None):
        manifest = {"schema": "lsdk-assets/1", "assets": [
            {"id": "payload", "kind": "payload", "path": self.payload,
             "bytes": 4, "sha256": check_assets.sha256(b"\x01\x02\x03\x04"),
             "why": "fixture"},
            {"id": "encoded", "kind": "generated", "path": self.encoded,
             "bytes": 8, "sha256": check_assets.sha256(b"\xaa" * 8),
             "source": self.source,
             "producer": [self.producer, "{source}", "--out", "{tmp}"],
             "why": "fixture"},
            {"id": "pinned", "kind": "pinned", "path": self.payload,
             "bytes": 4, "sha256": check_assets.sha256(b"\x01\x02\x03\x04"),
             "gap": "the converter for this fixture is deliberately absent",
             "why": "fixture"},
        ]}
        if mutate:
            mutate(manifest)
        return manifest

    def run_manifest(self, manifest):
        path = os.path.join(self.tmp, "manifest.json")
        write_text(path, json.dumps(manifest))
        return check_assets.main([path])

    def test_repository_manifest_passes(self):
        # The committed manifest is the source of truth, and this is the only
        # place where the real 259 KB frame is converted again.
        self.assertEqual(check_assets.main([check_assets.MANIFEST]), 0)

    def test_clean_fixture_passes(self):
        self.assertEqual(self.run_manifest(self.manifest()), 0)

    def test_corrupted_hash_fails(self):
        def mutate(m):
            m["assets"][0]["sha256"] = "0" * 64
        self.assertEqual(self.run_manifest(self.manifest(mutate)), 1)

    def test_wrong_size_fails(self):
        def mutate(m):
            m["assets"][0]["bytes"] = 1
        self.assertEqual(self.run_manifest(self.manifest(mutate)), 1)

    def test_regeneration_mismatch_fails(self):
        # The claim "this file is what the tool produces" is the whole point of
        # kind=generated; break the source and the gate must notice.
        def mutate(m):
            m["assets"][1]["sha256"] = "0" * 64
        self.assertEqual(self.run_manifest(self.manifest(mutate)), 1)

    def test_pinned_needs_a_gap(self):
        def mutate(m):
            del m["assets"][2]["gap"]
        self.assertEqual(self.run_manifest(self.manifest(mutate)), 1)

    def test_unknown_kind_fails(self):
        def mutate(m):
            m["assets"][0]["kind"] = "vibes"
        self.assertEqual(self.run_manifest(self.manifest(mutate)), 1)

    def test_registry_rule_catches_an_unlisted_file(self):
        # The registry is what stops a 300 KB blob landing unexplained, so it is
        # tested directly: a tracked asset that no entry names must be a problem.
        problems = []
        check_assets.unregistered_assets(
            {"examples/L_CT4IT02_1698W/demo/src/demo_x/assets/orphan.gif"},
            set(), problems)
        self.assertEqual(len(problems), 1)
        self.assertIn("orphan.gif", problems[0])

    def test_untracked_source_is_flagged(self):
        # A manifest that points at an uncommitted file proves nothing on a
        # fresh clone. Checked at the entry level, because the repository-scope
        # rule only applies to the real manifest.
        problems, warnings = [], []
        entry = {"id": "x", "kind": "source", "path": self.payload,
                 "bytes": 4, "sha256": check_assets.sha256(b"\x01\x02\x03\x04")}
        check_assets.check_manifest(entry, set(), problems, warnings, in_repo=True)
        self.assertTrue(any("not tracked by git" in p for p in problems), problems)

    def test_outside_repo_paths_skip_the_tracking_rule(self):
        problems, warnings = [], []
        entry = {"id": "x", "kind": "source", "path": self.payload,
                 "bytes": 4, "sha256": check_assets.sha256(b"\x01\x02\x03\x04")}
        check_assets.check_manifest(entry, set(), problems, warnings, in_repo=False)
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
