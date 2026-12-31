#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fast smoke check for the L_CT4IT02_1698W tone demo (short app-only loop).

`verify.py` restores the volume to its boot default and checks the full AT
surface; this is the *cheap* sibling used right after `make burn ... type=app`:
it only asserts the three signals that prove the new firmware actually booted
and plays, and it never mutates state.

    AT+CGMR     -> contains "F9D_A_V0101"
    AT+TONEVOL? -> "+TONEVOL: 50" (DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT)
    AT          -> "OK" (AT channel alive)

Measured 2026-10-21: the demo default is 50 (`DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT`
in `demo_audio_tone_core.h`); the accepted range stays (0-100).

The boot banner (`AudioInit ret=0`) races USB re-enumeration, so it is *not*
asserted here; use `capture_log.py --reset` for the boot-log proof.

Usage
-----
    python tools/flashtools/flash_cli/smoke.py [--port COMx]
"""

import argparse
import sys
import time

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:
    sys.exit("ERROR: pyserial not found, please run: python -m pip install pyserial")

AT_PORT_NAME = "Lierda At Port"
BAUD = 115200

# Boot default of AT+TONEVOL, i.e. DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT in
# examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/demo_audio_tone_core.h.
# test_vibe_logic.py::test_tonevol_default_matches_firmware keeps this,
# verify.py and the tone specs in sync with the firmware constant.
DEFAULT_VOLUME = 50


def find_port():
    for port in list_ports.comports():
        if AT_PORT_NAME in (port.description or ""):
            return port.device
    return None


def clean_lines(data):
    text = data.decode("utf-8", "replace")
    return [l.strip() for l in text.splitlines()
            if l.strip() and not l.strip().startswith("[tone-1khz]")]


def transact(ser, cmd, timeout=2.0):
    ser.reset_input_buffer()
    ser.write((cmd + "\r\n").encode())
    deadline = time.time() + timeout
    buf = b""
    while time.time() < deadline:
        try:
            chunk = ser.read(ser.in_waiting or 1)
        except serial.SerialException:
            break
        if chunk:
            buf += chunk
            lines = clean_lines(buf)
            if any(l == "OK" or l == "ERROR" or l.startswith("+CME ERROR")
                   for l in lines):
                return lines
        else:
            time.sleep(0.03)
    return clean_lines(buf)


def wait_at_ready(ser, attempts=40):
    for _ in range(attempts):
        if "OK" in transact(ser, "AT", timeout=1.0):
            return True
        time.sleep(0.5)
    return False


def main():
    parser = argparse.ArgumentParser(description="Tone demo smoke check")
    parser.add_argument("--port", help='AT port (default: auto-detect "Lierda At Port")')
    args = parser.parse_args()

    port = args.port or find_port()
    if not port:
        sys.exit(f'ERROR: no "{AT_PORT_NAME}" found; pass --port')

    checks = []
    with serial.Serial(port, BAUD, timeout=0.5) as ser:
        print(f"[smoke] AT port: {port} @ {BAUD}", flush=True)
        if not wait_at_ready(ser):
            print("[smoke] FAIL module did not answer AT")
            sys.exit(1)

        cgmr = "\n".join(transact(ser, "AT+CGMR"))
        checks.append(("AT+CGMR -> F9D_A_V0101", "F9D_A_V0101" in cgmr, cgmr))

        vol = "\n".join(transact(ser, "AT+TONEVOL?"))
        checks.append(("AT+TONEVOL? -> default %d" % DEFAULT_VOLUME,
                       "+TONEVOL: %d" % DEFAULT_VOLUME in vol, vol))

        ok = "\n".join(transact(ser, "AT"))
        checks.append(("AT -> OK", "OK" in ok, ok))

    passed = 0
    for name, good, got in checks:
        mark = "PASS" if good else "FAIL"
        print(f"[smoke] {mark:4} {name}", flush=True)
        if not good:
            print(f"[smoke]       got: {got!r}", flush=True)
        passed += good

    print(f"[smoke] {passed}/{len(checks)} checks passed", flush=True)
    sys.exit(0 if passed == len(checks) else 1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\n[smoke] stopped by user")
