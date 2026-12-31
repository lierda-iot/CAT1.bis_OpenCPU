#!/usr/bin/env python3
"""Integration test for capture_log --until: a fake port, the real read loop.

The interesting behaviour is not the matcher (test_line_until.py covers it) but what
the loop does around it: stop on the marker, keep everything before it, and never read
what comes after - a full frame costs ~37 s of wire time, so "stops promptly" is the
whole point of the option. Patching serial.Serial is how that runs without hardware.
"""

from __future__ import annotations

import io
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

FLASH_CLI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(FLASH_CLI))

import capture_log  # noqa: E402  (imports serial; a flashing tool needs pyserial)

BLOCK = b"SHOT v1 2 3 4\r\nSHOT 0 2 0000 0000000000\r\nSHOT 1 2 0000 0000000000\r\n"
TRAILER = b"SHOT END 3\r\n"
AFTER = b"noise that must not be read\r\n"


class FakeSerial:
    """A port that hands out canned chunks, one per read()."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.written = []
        self.closed = False

    @property
    def in_waiting(self):
        return 1 if self.chunks else 0

    def read(self, _size=1):
        return self.chunks.pop(0) if self.chunks else b""

    def write(self, data):
        self.written.append(data)
        return len(data)

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
        return False


class UntilStopsTheLoopTests(unittest.TestCase):
    def run_capture(self, chunks, argv):
        fake = FakeSerial(chunks)
        out = io.StringIO()
        started = time.time()
        with mock.patch.object(capture_log.serial, "Serial", return_value=fake), \
                mock.patch.object(sys, "argv", ["capture_log.py", "--port", "COM3", *argv]), \
                mock.patch("sys.stdout", out):
            capture_log.main()
        return fake, out.getvalue(), time.time() - started

    def test_stops_at_the_trailer_and_keeps_what_came_before(self):
        fake, printed, elapsed = self.run_capture(
            [BLOCK, TRAILER, AFTER], ["--until", "SHOT END", "--seconds", "5", "--out",
                                      str(self.log_path)])
        self.assertLess(elapsed, 2.0, f"should stop at the marker, took {elapsed:.1f}s")
        self.assertEqual(fake.chunks, [AFTER], "nothing after the marker may be read")
        data = self.log_path.read_bytes()
        self.assertIn(TRAILER, data)
        self.assertNotIn(b"noise", data)
        self.assertIn("SHOT END", printed)

    def test_without_until_the_window_is_the_deadline(self):
        fake, _printed, elapsed = self.run_capture(
            [BLOCK, TRAILER, AFTER], ["--seconds", "0.3", "--out", str(self.log_path)])
        self.assertGreaterEqual(elapsed, 0.25)
        self.assertEqual(fake.chunks, [], "everything should be consumed")
        self.assertIn(b"noise", self.log_path.read_bytes())

    def test_the_at_command_is_sent_once(self):
        fake, _printed, _elapsed = self.run_capture(
            [BLOCK, TRAILER], ["--until", "SHOT END", "--seconds", "5",
                               "--at", "AT+SCRSHOT=1"])
        sent = [chunk for chunk in fake.written if b"AT+SCRSHOT" in chunk]
        self.assertEqual(len(sent), 1, fake.written)
        self.assertEqual(sent[0], b"AT+SCRSHOT=1\r\n")

    @property
    def log_path(self) -> Path:
        import tempfile
        if not hasattr(self, "_log"):
            handle = tempfile.NamedTemporaryFile(delete=False, suffix=".log")
            handle.close()
            self._log = Path(handle.name)
            self.addCleanup(self._log.unlink)
        return self._log


if __name__ == "__main__":
    unittest.main(verbosity=1)
