#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host unit tests for tools/flashtools/flash_cli/check_shot_golden.py.

stdlib only - no hardware, no PIL. The point of these tests is that the decoder
and the metric can be trusted without a screen: a golden check that silently
compares nothing, or that reports "ok" when the image moved, is worse than no
golden check at all.

Run:
    python tools/flashtools/flash_cli/tests/test_shot_golden.py
"""
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))          # tools/flashtools/flash_cli

import check_shot_golden as golden  # noqa: E402
from shot import write_png  # noqa: E402

# A tiny synthetic image: a red field with a blue 4x4 square at (2,2).
WIDTH = 16
HEIGHT = 12


def make_rows():
    rows = []
    for y in range(HEIGHT):
        row = bytearray()
        for x in range(WIDTH):
            if 2 <= x < 6 and 2 <= y < 6:
                row += bytes((0, 0, 255))
            else:
                row += bytes((255, 0, 0))
        rows.append(bytes(row))
    return rows


class Workspace:
    """A throwaway directory that the tests can write PNGs into."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(dir=golden.HERE.parents[2] / "out"))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.root, ignore_errors=True)

    def png(self, name, rows, width=WIDTH, height=HEIGHT):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        write_png(path, width, height, rows)
        return path


class TestDecoder(unittest.TestCase):
    """The reader has to agree with the writer the capture path already uses."""

    def test_round_trip(self):
        with Workspace() as work:
            path = work.png("page-00.png", make_rows())
            width, height, rows = golden.read_png(path)
            self.assertEqual((width, height), (WIDTH, HEIGHT))
            self.assertEqual(rows, make_rows())

    def test_up_filter_is_understood(self):
        """Baselines may come from other tools, which love the Up filter."""
        with Workspace() as work:
            path = work.root / "up.png"
            raw = bytearray()
            previous = bytes(WIDTH * 3)
            for row in make_rows():
                raw.append(2)                       # Up
                raw += bytes((row[i] - previous[i]) & 0xFF
                             for i in range(len(row)))
                previous = row
            path.write_bytes(build_png(raw))
            _, _, rows = golden.read_png(path)
            self.assertEqual(rows, make_rows())

    def test_not_a_png(self):
        with Workspace() as work:
            path = work.root / "bogus.png"
            path.write_bytes(b"nope")
            with self.assertRaises(golden.PngError):
                golden.read_png(path)

    def test_grayscale_is_refused(self):
        with Workspace() as work:
            path = work.root / "gray.png"
            path.write_bytes(build_png(b"\x00" * (WIDTH + 1) * HEIGHT,
                                       color_type=0))
            with self.assertRaises(golden.PngError):
                golden.read_png(path)


class TestCompare(unittest.TestCase):
    """The metric decides pass/fail, so its three knobs are pinned here."""

    def setUp(self):
        self.reference = (WIDTH, HEIGHT, make_rows())

    def test_identical_images_have_no_difference(self):
        result = golden.compare(self.reference, self.reference)
        self.assertEqual(result["diff"], 0)
        self.assertEqual(result["max_delta"], 0)
        self.assertIsNone(result["box"])

    def test_a_one_pixel_shift_is_caught(self):
        shifted = list(make_rows())
        shifted.pop(0)
        shifted.append(make_rows()[0])
        result = golden.compare(self.reference, (WIDTH, HEIGHT, shifted))
        self.assertGreater(result["diff"], 0)
        self.assertIsNotNone(result["box"])

    def test_delta_threshold_ignores_a_small_nudge(self):
        nudged = [bytearray(row) for row in make_rows()]
        nudged[3][1] = min(255, nudged[3][1] + 4)   # green is 0 on a red pixel
        nudged = [bytes(row) for row in nudged]
        strict = golden.compare(self.reference, (WIDTH, HEIGHT, nudged))
        loose = golden.compare(self.reference, (WIDTH, HEIGHT, nudged),
                               max_delta=4)
        self.assertGreater(strict["diff"], 0)
        self.assertEqual(loose["diff"], 0)

    def test_size_mismatch_is_not_a_small_difference(self):
        result = golden.compare(self.reference, (WIDTH, HEIGHT + 1, []))
        self.assertTrue(result["size_mismatch"])
        self.assertEqual(result["diff"], -1)


class TestCli(unittest.TestCase):
    """End to end: write a baseline, then compare against it."""

    def test_write_then_compare_passes(self):
        with Workspace() as work:
            work.png("shots/page-00.png", make_rows())
            base = work.root / "goldens" / "board"
            code = golden.main(["--shots", str(work.root / "shots"),
                                "--baseline", str(base), "--write-baseline"])
            self.assertEqual(code, 0)
            self.assertTrue((base / "page-00.png").is_file())
            code = golden.main(["--shots", str(work.root / "shots"),
                                "--baseline", str(base)])
            self.assertEqual(code, 0)

    def test_mismatch_exits_one(self):
        with Workspace() as work:
            work.png("shots/page-00.png", make_rows())
            base = work.root / "goldens"
            base.mkdir(parents=True)
            other = [b"\x00" * 3 + row[:-3] for row in make_rows()]
            work.png("goldens/page-00.png", other)
            code = golden.main(["--shots", str(work.root / "shots"),
                                "--baseline", str(base)])
            self.assertEqual(code, 1)

    def test_page_without_baseline_is_skipped_not_failed(self):
        with Workspace() as work:
            work.png("shots/page-00.png", make_rows())
            work.png("shots/page-07.png", make_rows())
            base = work.root / "goldens"
            base.mkdir(parents=True)
            work.png("goldens/page-00.png", make_rows())
            code = golden.main(["--shots", str(work.root / "shots"),
                                "--baseline", str(base)])
            self.assertEqual(code, 0)

    def test_missing_shots_is_an_environment_error(self):
        with Workspace() as work:
            code = golden.main(["--shots", str(work.root / "nothing-here")])
            self.assertEqual(code, 2)

    def test_missing_baseline_is_an_environment_error(self):
        with Workspace() as work:
            work.png("shots/page-00.png", make_rows())
            code = golden.main(["--shots", str(work.root / "shots"),
                                "--baseline", str(work.root / "nope")])
            self.assertEqual(code, 2)


class TestSets(unittest.TestCase):
    """One board, several firmware images: a set per image, not a set per board."""

    def build_tree(self, work, board="BOARD_X"):
        """goldens/<board>/{default,other}/page-00.png, with different pixels."""
        work.png("shots/page-00.png", make_rows())
        work.png("goldens/%s/default/page-00.png" % board, make_rows())
        other = [b"\x00\x00\xff" * WIDTH for _ in range(HEIGHT)]
        work.png("goldens/%s/other/page-00.png" % board, other)
        return work.root / "goldens"

    def test_the_named_set_is_the_one_compared(self):
        with Workspace() as work:
            base = self.build_tree(work)
            self.assertEqual(golden.main(["--shots", str(work.root / "shots"),
                                          "--baseline", str(base),
                                          "--set", "default"]), 0)
            self.assertEqual(golden.main(["--shots", str(work.root / "shots"),
                                          "--baseline", str(base),
                                          "--set", "other"]), 1)

    def test_an_unknown_set_lists_the_ones_that_exist(self):
        with Workspace() as work:
            base = self.build_tree(work)
            code = golden.main(["--shots", str(work.root / "shots"),
                                "--baseline", str(base), "--set", "nope"])
            self.assertEqual(code, 2)
            self.assertEqual(golden.available_sets(base), ["default", "other"])

    def test_flat_board_directory_still_works(self):
        """The older layout: pages directly under the board, no set level."""
        with Workspace() as work:
            work.png("shots/page-00.png", make_rows())
            work.png("goldens/BOARD_X/page-00.png", make_rows())
            base = work.root / "goldens"
            self.assertEqual(golden.main(["--shots", str(work.root / "shots"),
                                          "--baseline", str(base)]), 0)
            # and the set name is ignored rather than silently comparing nothing
            self.assertEqual(golden.main(["--shots", str(work.root / "shots"),
                                          "--baseline", str(base),
                                          "--set", "other"]), 0)

    def test_write_goes_into_the_set_when_an_explicit_dir_is_given(self):
        with Workspace() as work:
            work.png("shots/page-00.png", make_rows())
            target = work.root / "goldens"
            self.assertEqual(golden.main(["--shots", str(work.root / "shots"),
                                          "--baseline", str(target),
                                          "--write-baseline"]), 0)
            self.assertTrue((target / "page-00.png").is_file())

    def test_a_second_firmware_does_not_overwrite_the_first(self):
        """Writing with an explicit dir + set is how a new firmware gets its own."""
        with Workspace() as work:
            work.png("shots/page-00.png", make_rows())
            target = work.root / "goldens"
            golden.main(["--shots", str(work.root / "shots"),
                         "--baseline", str(target), "--write-baseline"])
            other = work.root / "shots2"
            work.png("shots2/page-00.png",
                     [b"\x00\x00\xff" * WIDTH for _ in range(HEIGHT)])
            golden.main(["--shots", str(other),
                         "--baseline", str(target / "dex"), "--write-baseline"])
            self.assertTrue((target / "page-00.png").is_file())
            self.assertTrue((target / "dex" / "page-00.png").is_file())
            self.assertNotEqual((target / "page-00.png").read_bytes(),
                                (target / "dex" / "page-00.png").read_bytes())


class TestDiscipline(unittest.TestCase):
    """The flashing tools ship without third-party packages; this one too."""

    def test_no_third_party_imports(self):
        source = (HERE.parent / "check_shot_golden.py").read_text(
            encoding="utf-8")
        for banned in ("PIL", "numpy", "cv2"):
            self.assertNotIn("import %s" % banned, source)

    def test_single_board_directory_is_resolved(self):
        with Workspace() as work:
            base = work.root / "goldens"
            (base / "SOME_BOARD" / "default").mkdir(parents=True)
            self.assertEqual(golden.resolve_baseline(base),
                             base / "SOME_BOARD" / "default")

    def test_flat_directory_is_used_as_is(self):
        with Workspace() as work:
            base = work.root / "goldens"
            work.png("goldens/page-00.png", make_rows())
            self.assertEqual(golden.resolve_baseline(base), base)

    def test_empty_directory_resolves_to_nothing(self):
        """Nothing to compare is an environment error, not a silent pass."""
        with Workspace() as work:
            base = work.root / "goldens"
            (base / "SOME_BOARD").mkdir(parents=True)
            self.assertIsNone(golden.resolve_baseline(base))


class TestOddBlocks(unittest.TestCase):
    """The half of the evidence a capture cannot carry (2026-11-26).

    A frame can match its baseline byte for byte and still reach the panel as
    hard-edged colour bars, because it is the block geometry that goes wrong.
    Firmware with the alignment watch reports the count; a non-zero count has to
    fail the gate, and a log from before the watch existed has to fail it too.
    """

    def log(self, work, text):
        path = work.root / "boot.log"
        path.write_text(text, encoding="utf-8")
        return path

    def test_shots_line_with_zero_is_a_pass(self):
        with Workspace() as work:
            path = self.log(work, "[sample] shot scale=1 chars=54025 odd=0\n")
            self.assertEqual(golden.odd_blocks_in(path), (0, ""))

    def test_shots_line_with_odd_blocks_is_a_failure(self):
        with Workspace() as work:
            path = self.log(work, "[sample] shot scale=1 chars=54025 odd=2\n")
            worst, where = golden.odd_blocks_in(path)
            self.assertEqual(worst, 2)
            self.assertIn("odd=2", where)

    def test_legacy_per_flush_lines_still_count(self):
        with Workspace() as work:
            path = self.log(work, "[sample] flush odd x1=13 x2=40 y1=12\n")
            self.assertEqual(golden.odd_blocks_in(path)[0], 1)

    def test_highest_count_wins(self):
        with Workspace() as work:
            path = self.log(work, "[a] shot odd=1\n[b] shot odd=4\n")
            self.assertEqual(golden.odd_blocks_in(path)[0], 4)

    def test_a_log_without_the_marker_is_not_coverage(self):
        """No marker returns None: not a failure, but also not a pass - an
        unwatched page is simply not covered, and the caller must say so."""
        with Workspace() as work:
            path = self.log(work, "[sample] shot scale=1 chars=54025\n")
            self.assertIsNone(golden.odd_blocks_in(path))

    def test_missing_log_is_not_coverage(self):
        with Workspace() as work:
            self.assertIsNone(golden.odd_blocks_in(work.root / "nope.log"))


def build_png(raw, color_type=2):
    """Wrap already-filtered raw scanlines into a minimal PNG."""

    def chunk(tag, payload):
        return (struct.pack(">I", len(payload)) + tag + payload
                + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8,
                                         color_type, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
