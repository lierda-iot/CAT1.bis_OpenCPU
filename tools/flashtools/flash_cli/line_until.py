#!/usr/bin/env python3
"""Stop reading a serial log once a line announces that the capture is complete.

capture_log.py can only be told how long to listen. For a frame that is wrong in both
directions: a window shorter than the payload truncates it (that is what
device_capture.py now refuses), and a window longer than the payload makes every
capture wait out the remainder - a full frame takes ~37 s on the wire, so a 90 s
ceiling is 50 s of sleeping.

This is the missing signal: the encoder's last line. `--until "SHOT END"` turns the
window into a ceiling that is only reached when something went wrong.

    scanner = LineUntil("SHOT END")
    while reading:
        if scanner.feed(chunk):
            break

Chunks arrive at arbitrary byte boundaries, so the marker can be split between two
reads; the scanner keeps a bounded tail instead of the whole log.

Exit codes: none - this module is imported. Its own test is
tools/flashtools/flash_cli/tests/test_line_until.py.
"""

from __future__ import annotations

# A marker is a line prefix, so a tail longer than this can only be needed to finish a
# line that started before the last read.
TAIL_BYTES = 512


class LineUntil:
    """True as soon as one line in the stream starts with `marker`."""

    def __init__(self, marker: str, tail_bytes: int = TAIL_BYTES) -> None:
        if not marker:
            raise ValueError("empty marker would match immediately")
        self.marker = marker
        self._needle = marker.encode()
        self._tail = b""
        self._tail_bytes = max(tail_bytes, len(self._needle) + 2)
        self.seen = False

    def feed(self, data: bytes) -> bool:
        """Consume bytes; True once the marker has been seen at the start of a line."""
        if self.seen:
            return True
        if not data:
            return False
        self._tail = (self._tail + data)[-self._tail_bytes:]
        # The line must have started, or the stream must start with the marker: a
        # marker in the middle of a line is part of someone else's text.
        start = 0
        while True:
            hit = self._tail.find(self._needle, start)
            if hit < 0:
                return False
            at_line_start = hit == 0 or self._tail[hit - 1:hit] == b"\n"
            if at_line_start:
                self.seen = True
                return True
            start = hit + 1

    def reset(self) -> None:
        self._tail = b""
        self.seen = False
