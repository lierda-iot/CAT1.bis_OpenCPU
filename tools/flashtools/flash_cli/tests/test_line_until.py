#!/usr/bin/env python3
"""Unit tests for line_until.LineUntil (the early-stop matcher).

No serial port and no pyserial: the class only looks at bytes, and the interesting
failures are all about where a chunk boundary falls.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from line_until import LineUntil  # noqa: E402


class WholeChunkTests(unittest.TestCase):
    def test_marker_at_start_of_stream(self):
        scanner = LineUntil("SHOT END")
        self.assertTrue(scanner.feed(b"SHOT END 180\r\n"))
        self.assertTrue(scanner.seen)

    def test_marker_after_a_complete_line(self):
        scanner = LineUntil("SHOT END")
        self.assertTrue(scanner.feed(b"SHOT v1 2 180 180\r\nSHOT 0 1 0000 000000\r\n"
                                     b"SHOT END 180\r\n"))

    def test_marker_inside_a_line_does_not_count(self):
        scanner = LineUntil("SHOT END")
        self.assertFalse(scanner.feed(b"warning: no SHOT END line\r\n"))

    def test_marker_absent(self):
        scanner = LineUntil("SHOT END")
        self.assertFalse(scanner.feed(b"SHOT v1 2 180 180\r\n" * 4))

    def test_empty_feed_changes_nothing(self):
        scanner = LineUntil("SHOT END")
        self.assertFalse(scanner.feed(b""))
        self.assertFalse(scanner.seen)


class ChunkBoundaryTests(unittest.TestCase):
    def test_marker_split_across_two_reads(self):
        scanner = LineUntil("SHOT END")
        self.assertFalse(scanner.feed(b"SHOT v1 2 180 180\r\nSHOT E"))
        self.assertTrue(scanner.feed(b"ND 180\r\n"))

    def test_marker_split_one_byte_at_a_time(self):
        scanner = LineUntil("SHOT END")
        stream = b"\r\nSHOT END 180\r\n"
        hits = [scanner.feed(stream[index:index + 1]) for index in range(len(stream))]
        # The verdict lands on the byte that completes the marker, not on the newline:
        # waiting for the rest of the line would be a different contract.
        completes_at = stream.index(b"SHOT END") + len("SHOT END") - 1
        self.assertEqual(hits.index(True), completes_at)
        self.assertTrue(all(hits[completes_at:]))

    def test_line_start_split_from_marker(self):
        scanner = LineUntil("SHOT END")
        self.assertFalse(scanner.feed(b"SHOT 179 1 0000 000000\r\nSH"))
        self.assertTrue(scanner.feed(b"OT END 180\r\n"))

    def test_marker_at_the_very_start_of_a_later_chunk(self):
        scanner = LineUntil("SHOT END")
        self.assertFalse(scanner.feed(b"SHOT v1 2 180 180\r\n"))
        self.assertTrue(scanner.feed(b"SHOT END 180\r\n"))


class TailTests(unittest.TestCase):
    def test_tail_stays_bounded(self):
        scanner = LineUntil("SHOT END", tail_bytes=64)
        for _ in range(200):
            scanner.feed(b"noise line without the marker at all\r\n")
        self.assertLessEqual(len(scanner._tail), 64)

    def test_late_marker_is_still_found_after_heavy_traffic(self):
        scanner = LineUntil("SHOT END", tail_bytes=64)
        for _ in range(50):
            scanner.feed(b"SHOT 12 3 00aa 000000111111222222\r\n")
        self.assertTrue(scanner.feed(b"SHOT END 180\r\n"))

    def test_reset_clears_the_verdict(self):
        scanner = LineUntil("SHOT END")
        self.assertTrue(scanner.feed(b"SHOT END 180\r\n"))
        scanner.reset()
        self.assertFalse(scanner.seen)
        self.assertFalse(scanner.feed(b"nothing here\r\n"))

    def test_empty_marker_is_refused(self):
        with self.assertRaises(ValueError):
            LineUntil("")


if __name__ == "__main__":
    unittest.main(verbosity=1)
