#!/usr/bin/env python3
"""Convert the supplied 30 s speaker-test WAV to board-native PCM.

Source : ../assets/21. 1KHzL-0dB-30s.wav (44.1 kHz, 24-bit, stereo)
Output : ../assets/speaker_1khz_16k_mono_s16le_30s.pcm
Format : 16 kHz, 16-bit signed little-endian, mono, 30 s (960000 bytes)

Only the left channel is used, matching the source name ("1KHzL"). Samples are
resampled with exact rational linear interpolation (16000 / 44100) and rounded
to 16-bit with clipping. The conversion uses only the Python standard library
and is deterministic.

Usage:
    python convert_speaker_wav.py
    python convert_speaker_wav.py --check
"""

import hashlib
import struct
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
ASSET_DIR = HERE.parent / "assets"
SOURCE = ASSET_DIR / "21. 1KHzL-0dB-30s.wav"
OUTPUT = ASSET_DIR / "speaker_1khz_16k_mono_s16le_30s.pcm"

SOURCE_RATE = 44100
SOURCE_CHANNELS = 2
SOURCE_BITS = 24
SOURCE_FRAMES = 1323000
OUTPUT_RATE = 16000
OUTPUT_FRAMES = 480000
OUTPUT_BYTES = 960000
EXPECTED_SHA256 = "b82c80fcdeaa3255b74fdffb531b2a3db531d53acf5a44bedcfd1173a7efd776"


def _fail(message):
    raise ValueError(message)


def _read_source():
    raw = SOURCE.read_bytes()
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        _fail("source is not a RIFF/WAVE file")

    fmt = None
    data = None
    pos = 12
    while pos + 8 <= len(raw):
        chunk_id = raw[pos:pos + 4]
        size = struct.unpack_from("<I", raw, pos + 4)[0]
        body = raw[pos + 8:pos + 8 + size]
        if chunk_id == b"fmt ":
            fmt = body
        elif chunk_id == b"data":
            data = body
            break
        pos += 8 + size + (size & 1)
    if fmt is None or data is None or len(fmt) < 16:
        _fail("source has no canonical fmt/data chunks")

    audio_format, channels, rate, byte_rate, block_align, bits = \
        struct.unpack_from("<HHIIHH", fmt)
    if (audio_format, channels, rate, bits) != \
            (1, SOURCE_CHANNELS, SOURCE_RATE, SOURCE_BITS):
        _fail("unexpected source format: fmt=%d ch=%d rate=%d bits=%d" %
              (audio_format, channels, rate, bits))
    if block_align != channels * (bits // 8):
        _fail("unexpected source block alignment %d" % block_align)
    if byte_rate != rate * block_align:
        _fail("unexpected source byte rate %d" % byte_rate)
    if len(data) != SOURCE_FRAMES * block_align:
        _fail("source has %d bytes, expected %d" %
              (len(data), SOURCE_FRAMES * block_align))
    return data


def _convert(data):
    left = [
        int.from_bytes(data[offset:offset + 3], "little", signed=True)
        for offset in range(0, len(data), SOURCE_CHANNELS * 3)
    ]
    if len(left) * OUTPUT_RATE % SOURCE_RATE != 0:
        _fail("source/output frame ratio is not exact")
    if len(left) * OUTPUT_RATE // SOURCE_RATE != OUTPUT_FRAMES:
        _fail("unexpected output frame count")

    out = bytearray(OUTPUT_BYTES)
    write = 0
    for n in range(OUTPUT_FRAMES):
        index, remainder = divmod(n * SOURCE_RATE, OUTPUT_RATE)
        a = left[index]
        b = left[index + 1] if index + 1 < len(left) else a
        mixed = (a * (OUTPUT_RATE - remainder) + b * remainder +
                 OUTPUT_RATE // 2) // OUTPUT_RATE
        sample = (mixed + 128) // 256
        if sample > 32767:
            sample = 32767
        elif sample < -32768:
            sample = -32768
        struct.pack_into("<h", out, write, sample)
        write += 2
    return bytes(out)


def main(argv):
    check = len(argv) == 2 and argv[1] == "--check"
    if len(argv) != 1 and not check:
        print("usage: python convert_speaker_wav.py [--check]", file=sys.stderr)
        return 2

    try:
        pcm = _convert(_read_source())
    except (OSError, ValueError) as exc:
        print("converter error: %s" % exc, file=sys.stderr)
        return 1

    digest = hashlib.sha256(pcm).hexdigest()
    if len(pcm) != OUTPUT_BYTES or digest != EXPECTED_SHA256:
        print("converted PCM does not match the frozen output", file=sys.stderr)
        return 1
    if check:
        if not OUTPUT.is_file() or OUTPUT.read_bytes() != pcm:
            print("output file is missing or stale: %s" % OUTPUT, file=sys.stderr)
            return 1
        print("OK bytes=%d sha256=%s" % (len(pcm), digest))
        return 0

    OUTPUT.write_bytes(pcm)
    print("wrote %s (%d bytes, sha256=%s)" % (OUTPUT, len(pcm), digest))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
