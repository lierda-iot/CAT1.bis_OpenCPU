#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host unit tests for tools/flashtools/flash_cli/logo_asset.py.

The stored artifact is one 259200 B frame, so the central tests are byte-level:
the checked-in default frame must be exactly "100x60 logo -> 3x nearest -> 300x180
-> centered at (30,90) on white 360x360", and the same frame must come back out
of a PNG/BMP/PPM through Pillow. Both directions are pinned by hash, so a
refactor that moves a single pixel fails here instead of on the panel.

Run:
    python -m pytest tools/flashtools/flash_cli/tests -q
    python tools/flashtools/flash_cli/tests/test_logo_asset.py
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))           # tools/flashtools/flash_cli/

import logo_asset  # noqa: E402
from logo_asset import (DEFAULT_FRAME_SHA256, FRAME_BYTES,  # noqa: E402
                        LogoAssetError, SCALED_FRAME_SHA256, center_on_frame,
                        expand_logo_3x, frame_from_logo, nearest_index,
                        pack_rgb565le, parse_color, rgb888_to_rgb565)

try:                                          # the picture path uses Pillow
    import PIL  # noqa: F401
    HAVE_PILLOW = True
except ImportError:                           # pragma: no cover - env dependent
    HAVE_PILLOW = False
PILLOW = unittest.skipUnless(HAVE_PILLOW, "the PNG/BMP/PPM path needs Pillow")

REPO = HERE.parents[3]                         # .../cat1.bis_opencpu_internal
ASSET = (REPO / "examples" / "L_CT4IT02_1698W" / "demo" / "src" / "demo_boot_splash"
         / "assets" / "lierda_logo_360x360.rgb565")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def default_frame():
    return ASSET.read_bytes()


def logo_from_frame(frame):
    """Recover the 100x60 logo the frame was built from (inverse of the 3x step)."""
    out = bytearray()
    for y in range(logo_asset.LOGO_HEIGHT):
        for x in range(logo_asset.LOGO_WIDTH):
            off = ((logo_asset.OFFSET_Y + y * logo_asset.SCALE) * logo_asset.PANEL_WIDTH
                   + (logo_asset.OFFSET_X + x * logo_asset.SCALE)) * 2
            out += frame[off:off + 2]
    return bytes(out)


def ppm_from_logo(payload):
    """RGB565 LE logo -> a PPM the converter must round-trip exactly."""
    body = bytearray()
    for i in range(0, len(payload), 2):
        word = payload[i] | (payload[i + 1] << 8)
        body += bytes((((word >> 11) & 0x1F) << 3,
                       ((word >> 5) & 0x3F) << 2,
                       (word & 0x1F) << 3))
    return (b"P6\n%d %d\n255\n" % (logo_asset.LOGO_WIDTH, logo_asset.LOGO_HEIGHT)) + bytes(body)


def run(argv, keep=False):
    """Call the CLI with stdout captured; returns the exit code."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = logo_asset.main(argv)
    except SystemExit as exc:                  # argparse usage errors
        code = int(exc.code or 0)
    if keep:
        run.last_output = buf.getvalue()
    return code


def last_json():
    return json.loads(run.last_output.strip())


class ColorTest(unittest.TestCase):
    def test_rgb565_known_words(self):
        self.assertEqual(0xFFFF, rgb888_to_rgb565(255, 255, 255))
        self.assertEqual(0x0000, rgb888_to_rgb565(0, 0, 0))
        self.assertEqual(0xF800, rgb888_to_rgb565(255, 0, 0))
        self.assertEqual(0x07E0, rgb888_to_rgb565(0, 255, 0))
        self.assertEqual(0x001F, rgb888_to_rgb565(0, 0, 255))

    def test_little_endian_on_the_wire(self):
        self.assertEqual(b"\x80\xDB", pack_rgb565le(0xDB80))
        self.assertEqual(b"\xFF\xFF", pack_rgb565le(0xFFFF))
        for word in (0x0000, 0x07E0, 0x8410, 0xDB80, 0xFFFE, 0xFFFF):
            self.assertEqual(2, len(pack_rgb565le(word)))

    def test_every_8bit_channel_survives_the_5_6_5_round_trip(self):
        for c in range(256):
            back = (rgb888_to_rgb565(c, c, c) & 0x1F) << 3
            self.assertLessEqual(abs(back - c), 7, "channel %d -> %d" % (c, back))

    def test_parse_color(self):
        self.assertEqual((255, 255, 255), parse_color("white"))
        self.assertEqual((0, 0, 0), parse_color("#000"))
        self.assertEqual((0x12, 0x34, 0x56), parse_color("123456"))
        self.assertEqual((0xAA, 0xBB, 0xCC), parse_color("0xAABBCC"))
        for bad in ("whiteish", "12345", "zzzzzz"):
            with self.subTest(bad=bad), self.assertRaises(LogoAssetError):
                parse_color(bad)


class GeometryTest(unittest.TestCase):
    def test_scale_factor_is_exactly_three(self):
        self.assertEqual(3, logo_asset.SCALE)
        self.assertEqual((300, 180), (logo_asset.SCALED_WIDTH, logo_asset.SCALED_HEIGHT))
        self.assertEqual((30, 90), (logo_asset.OFFSET_X, logo_asset.OFFSET_Y))
        self.assertEqual(259200, logo_asset.FRAME_BYTES)

    def test_nearest_index_is_integer_division(self):
        for d in range(300):
            self.assertEqual(d // 3, nearest_index(d))
        self.assertEqual(0, nearest_index(0))
        with self.assertRaises(LogoAssetError):
            nearest_index(1, factor=0)

    def test_expand_is_each_source_word_three_times(self):
        logo = bytes(range(0, 200)) * 60              # 12000 B of distinct-ish words
        scaled = expand_logo_3x(logo)
        self.assertEqual(108000, len(scaled))
        stride = logo_asset.SCALED_WIDTH * 2
        for x in range(logo_asset.LOGO_WIDTH):
            word = logo[x * 2:x * 2 + 2]
            self.assertEqual(word * 3, scaled[x * 6:x * 6 + 6])
        for y in range(logo_asset.SCALED_HEIGHT):
            self.assertEqual(scaled[:stride], scaled[y * stride:(y + 1) * stride])

    def test_expand_rejects_a_wrong_sized_logo(self):
        for size in (0, 11999, 12001):
            with self.subTest(size=size), self.assertRaises(LogoAssetError):
                expand_logo_3x(b"\x00" * size)

    def test_center_wraps_the_frame_in_white(self):
        scaled = b"\x12\x34" * (logo_asset.SCALED_WIDTH * logo_asset.SCALED_HEIGHT)
        frame = center_on_frame(scaled)
        self.assertEqual(FRAME_BYTES, len(frame))
        white_row = b"\xFF\xFF" * 360
        for y in list(range(0, 90)) + list(range(270, 360)):
            self.assertEqual(white_row, frame[y * 720:(y + 1) * 720])
        for y in range(90, 270):
            row = frame[y * 720:(y + 1) * 720]
            self.assertEqual(b"\xFF\xFF" * 30, row[:60])
            self.assertEqual(b"\xFF\xFF" * 30, row[-60:])
            self.assertEqual(b"\x12\x34" * 300, row[60:-60])
        with self.assertRaises(LogoAssetError):
            center_on_frame(scaled[:100])


class DefaultFrameTest(unittest.TestCase):
    """The checked-in frame is the golden artifact of the whole pipeline."""

    def setUp(self):
        self.assertTrue(ASSET.is_file(), "missing default frame: %s" % ASSET)
        self.frame = default_frame()

    def test_default_frame_is_exactly_259200_bytes(self):
        self.assertEqual(FRAME_BYTES, len(self.frame))

    def test_default_frame_sha_is_pinned(self):
        self.assertEqual(DEFAULT_FRAME_SHA256, sha(self.frame))

    def test_default_frame_is_the_centered_three_x_logo(self):
        logo = logo_from_frame(self.frame)
        self.assertEqual(12000, len(logo))
        self.assertEqual(self.frame, frame_from_logo(logo))

    def test_intermediate_300x180_hash_is_pinned(self):
        logo = logo_from_frame(self.frame)
        self.assertEqual(SCALED_FRAME_SHA256, sha(expand_logo_3x(logo)))

    def test_frame_stats_describe_the_white_margin(self):
        stats = logo_asset.frame_stats(self.frame)
        self.assertEqual(FRAME_BYTES, stats["bytes"])
        self.assertEqual(360 * 360, stats["pixels"])
        self.assertEqual(DEFAULT_FRAME_SHA256, stats["sha256"])
        self.assertEqual(stats["pixels"] - stats["non_white"], stats["white"])
        # Measured on the golden frame: the non-white logo sits inside the pasted
        # 300x180 area, which starts at (30,90).
        self.assertEqual((60, 147, 299, 215), stats["bbox"])
        self.assertEqual(8856, stats["non_white"])
        # The most common non-white colour is the logo's dark grey; the brand
        # orange only appears in a few hundred pixels.
        self.assertEqual(0x8E7E, stats["dominant"])
        self.assertEqual(1782, stats["dominant_count"])


@PILLOW
class PillowPipelineTest(unittest.TestCase):
    """Any supported picture must land on the same 259200 B frame."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.logo = logo_from_frame(default_frame())
        self.frame = default_frame()

    def write(self, name, data):
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_ppm_png_and_bmp_are_format_independent(self):
        from PIL import Image
        ppm = self.write("logo.ppm", ppm_from_logo(self.logo))
        self.assertEqual(self.frame, logo_asset.convert_frame(str(ppm)))
        image = Image.open(ppm).convert("RGB")
        for name in ("logo.png", "logo.bmp"):
            path = self.dir / name
            image.save(path)
            self.assertEqual(self.frame, logo_asset.convert_frame(str(path)),
                             "%s must convert identically" % name)

    def test_exact_100x60_input_is_not_resampled(self):
        from PIL import Image
        path = self.dir / "logo.png"
        Image.open(self.write("seed.ppm", ppm_from_logo(self.logo))).save(path)
        self.assertEqual(self.logo, logo_asset.logo_payload(str(path)))

    def test_alpha_is_flattened_over_white(self):
        from PIL import Image
        image = Image.new("RGBA", (100, 60), (0, 0, 0, 0))
        image.putpixel((0, 0), (255, 0, 0, 255))
        path = self.dir / "alpha.png"
        image.save(path)
        payload = logo_asset.logo_payload(str(path))
        self.assertEqual(pack_rgb565le(0xF800), payload[:2])
        self.assertEqual(pack_rgb565le(0xFFFF), payload[2:4])

    def test_palette_png_is_accepted(self):
        from PIL import Image
        image = Image.new("P", (100, 60), 0)
        image.putpalette([255, 255, 255, 0, 0, 0] + [0] * 762)
        image.putpixel((0, 0), 1)
        path = self.dir / "palette.png"
        image.save(path)
        payload = logo_asset.logo_payload(str(path))
        self.assertEqual(pack_rgb565le(0x0000), payload[:2])

    def test_tiny_picture_is_centered_at_the_logo_scale(self):
        from PIL import Image
        path = self.dir / "dot.png"
        Image.new("RGB", (1, 1), (255, 0, 0)).save(path)
        frame = logo_asset.convert_frame(str(path))
        self.assertEqual(FRAME_BYTES, len(frame))
        stats = logo_asset.frame_stats(frame)
        # 1x1 -> 60x60 inside the 100x60 logo -> 180x180 inside the frame
        self.assertEqual(180 * 180, stats["non_white"])
        self.assertEqual((90, 90, 269, 269), stats["bbox"])
        self.assertEqual(0xF800, stats["dominant"])

    def test_fit_modes_change_the_covered_area_but_not_the_size(self):
        from PIL import Image
        path = self.dir / "wide.png"
        Image.new("RGB", (200, 20), (0, 0, 255)).save(path)
        contain = logo_asset.convert_frame(str(path), fit="contain")
        cover = logo_asset.convert_frame(str(path), fit="cover")
        stretch = logo_asset.convert_frame(str(path), fit="stretch")
        for frame in (contain, cover, stretch):
            self.assertEqual(FRAME_BYTES, len(frame))
        areas = [logo_asset.frame_stats(f)["non_white"]
                 for f in (contain, cover, stretch)]
        # contain keeps the 10:1 aspect ratio and leaves the canvas white; both
        # cover and stretch fill the 100x60 logo, so their area is identical.
        self.assertGreater(areas[0], 0)
        self.assertLess(areas[0], areas[1])
        self.assertEqual(areas[1], areas[2])
        with self.assertRaises(LogoAssetError):
            logo_asset.convert_frame(str(path), fit="squash")

    def test_unsupported_format_is_refused_with_a_hint(self):
        from PIL import Image
        path = self.dir / "photo.jpg"
        Image.new("RGB", (100, 60), (1, 2, 3)).save(path)
        with self.assertRaises(LogoAssetError) as ctx:
            logo_asset.convert_frame(str(path))
        self.assertIn("PNG / BMP / PPM", str(ctx.exception))
        junk = self.write("junk.png", b"\x00\x01\x02\x03")
        with self.assertRaises(LogoAssetError) as ctx:
            logo_asset.convert_frame(str(junk))
        self.assertIn("cannot decode", str(ctx.exception))

    def test_missing_picture_is_an_actionable_error(self):
        with self.assertRaises(LogoAssetError) as ctx:
            logo_asset.convert_frame(str(self.dir / "nope.png"))
        self.assertIn("not found", str(ctx.exception))


class GifCopyTest(unittest.TestCase):
    def test_raw_gif_copy_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "in.gif"
            data = b"GIF89a" + b"\x00" * 40
            source.write_bytes(data)
            destination = Path(tmp) / "nested" / "asset.gif"
            self.assertEqual(len(data), logo_asset.copy_gif_asset(str(source), str(destination)))
            self.assertEqual(data, destination.read_bytes())

    def test_non_gif_and_missing_sources_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "not.gif"
            source.write_bytes(b"\x89PNG\r\n\x1a\n")
            for path in (str(source), str(Path(tmp) / "missing.gif")):
                with self.assertRaises(LogoAssetError):
                    logo_asset.copy_gif_asset(path, str(Path(tmp) / "out.gif"))
            empty = Path(tmp) / "empty.gif"
            empty.write_bytes(b"")
            with self.assertRaises(LogoAssetError):
                logo_asset.copy_gif_asset(str(empty), str(Path(tmp) / "out.gif"))


class HeaderApiTest(unittest.TestCase):
    def test_the_header_format_is_gone(self):
        """Static assets are raw .rgb565 now; nothing may re-introduce the header."""
        for name in ("render_header", "parse_header_payload", "format_payload",
                     "header_stats", "PREFIX", "GUARD", "DEFAULTS", "parse_size"):
            self.assertFalse(hasattr(logo_asset, name), name)


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=REPO / "out")
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_default_output_is_the_project_frame(self):
        self.assertEqual(logo_asset.DEFAULT_ASSET_REL,
                         "examples/L_CT4IT02_1698W/app/src/app_boot_splash/"
                         "assets/lierda_logo_360x360.rgb565")
        self.assertEqual(FRAME_BYTES, len(default_frame()))

    @PILLOW
    def test_convert_writes_exactly_one_frame(self):
        source = self.dir / "logo.ppm"
        source.write_bytes(ppm_from_logo(logo_from_frame(default_frame())))
        out = self.dir / "frame.rgb565"
        self.assertEqual(0, run([str(source), "--out", str(out), "--json"], keep=True))
        result = last_json()
        self.assertTrue(result["ok"])
        self.assertEqual(FRAME_BYTES, len(out.read_bytes()))
        self.assertEqual(DEFAULT_FRAME_SHA256, result["output"]["sha256"])
        self.assertEqual(FRAME_BYTES, result["output"]["bytes"])
        self.assertNotIn(str(REPO).replace("\\", "/"), json.dumps(result))

    def test_check_passes_on_the_default_frame(self):
        self.assertEqual(0, run(["--check", "--json"], keep=True))
        result = last_json()
        self.assertTrue(result["ok"])
        self.assertEqual(FRAME_BYTES, result["output"]["expected_bytes"])
        self.assertEqual(DEFAULT_FRAME_SHA256, result["output"]["asset_sha256"])

    @PILLOW
    def test_check_recomputes_from_a_picture(self):
        source = self.dir / "logo.ppm"
        source.write_bytes(ppm_from_logo(logo_from_frame(default_frame())))
        self.assertEqual(0, run([str(source), "--check", "--json"]))

    def test_check_rejects_a_frame_of_the_wrong_size(self):
        out = self.dir / "short.rgb565"
        out.write_bytes(b"\x00" * 12000)
        self.assertEqual(1, run(["--check", "--out", str(out), "--json"], keep=True))
        result = last_json()
        self.assertFalse(result["ok"])
        self.assertIn("259200", result["error"])
        self.assertEqual(12000, result["output"]["asset_bytes"])

    @PILLOW
    def test_check_rejects_a_frame_that_differs_from_the_picture(self):
        source = self.dir / "logo.ppm"
        source.write_bytes(ppm_from_logo(logo_from_frame(default_frame())))
        other = self.dir / "white.rgb565"
        other.write_bytes(b"\xFF\xFF" * (360 * 360))
        self.assertEqual(1, run([str(source), "--out", str(other), "--check", "--json"],
                                keep=True))
        self.assertIn("differ", last_json()["error"])

    def test_check_needs_the_picture_for_a_non_default_frame(self):
        out = self.dir / "custom.rgb565"
        out.write_bytes(default_frame())
        self.assertEqual(2, run(["--check", "--out", str(out), "--json"], keep=True))
        self.assertFalse(last_json()["ok"])

    def test_stats_does_not_write(self):
        before = list(self.dir.iterdir())
        self.assertEqual(0, run(["--stats", "--json"], keep=True))
        result = last_json()
        self.assertEqual(DEFAULT_FRAME_SHA256, result["output"]["sha256"])
        self.assertEqual("0x8E7E", result["output"]["dominant"])
        self.assertEqual(before, list(self.dir.iterdir()))

    def test_exit_codes_for_missing_input_and_bad_arguments(self):
        self.assertEqual(2, run([os.path.join("no", "such", "file.png"), "--json"]))
        self.assertEqual(2, run(["--json"]))                 # no picture, no --check
        self.assertEqual(2, run(["--stats", "--json",
                                 "--out", str(self.dir / "nope.rgb565")]))
        self.assertEqual(2, run([str(self.dir / "x.ppm"), "--fit", "squash", "--json"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
