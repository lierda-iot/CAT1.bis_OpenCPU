#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Automated on-target verification for the L_CT4IT02_1698W 1 kHz tone demo.

Runs an AT-command battery against the module's "Lierda At Port" and asserts the
expected responses, so `make verify` (and the `loop` closed loop) can exit
non-zero on a real regression instead of relying on eyeballing the log.

The AT port also carries `[tone-1khz]` trace lines (audio events / loop
counters), so every read is filtered: only AT response lines are considered.

Checks (all measured on hardware: EC718HM / NT26F9D0 / F9D_A, demo tone):

    ATI              -> contains "Lierda" and "F9D_A"
    AT+CGMR          -> contains "F9D_A_V0101"
    AT+TONEVOL?      -> "+TONEVOL: 50"    (demo default, measured 2026-10-21)
    AT+TONEVOL=?     -> "+TONEVOL: (0-100)"
    AT+TONEVOL=30    -> "+TONEVOL: 30" and "OK"
    AT+TONEVOL?      -> "+TONEVOL: 30"    (the new value took effect)
    AT+TONEVOL=101   -> "ERROR"           (out-of-range is rejected)
    AT+TONEVOL?      -> "+TONEVOL: 30"    (rejected write did not change state)
    AT+TONEVOL=50    -> "+TONEVOL: 50"    (restore the demo default)

Exit code 0 iff every check passes; a PASS/FAIL summary is printed either way.

Usage
-----
    python tools/flashtools/flash_cli/verify.py [--port COMx]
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
# examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/demo_audio_tone_core.h. The
# accepted range is unchanged at 0-100.
# test_vibe_logic.py::test_tonevol_default_matches_firmware keeps this,
# smoke.py and the tone specs in sync with the firmware constant.
DEFAULT_VOLUME = 50


def find_port():
    for port in list_ports.comports():
        if AT_PORT_NAME in (port.description or ""):
            return port.device
    return None


def clean_lines(data):
    """Decode and keep only AT response lines (drop tone trace / blanks)."""
    text = data.decode("utf-8", "replace")
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("[tone-1khz]"):
            continue
        out.append(line)
    return out


def transact(ser, cmd, timeout=2.0):
    """Send one AT command, read until OK/ERROR/CME ERROR or timeout."""
    ser.reset_input_buffer()
    ser.write((cmd + "\r\n").encode())
    deadline = time.time() + timeout
    buf = b""
    lines = []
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
                break
        else:
            time.sleep(0.03)
    return lines


def wait_at_ready(ser, attempts=40):
    """Poll AT until the module answers OK (boot + USB re-enumeration)."""
    for _ in range(attempts):
        lines = transact(ser, "AT", timeout=1.0)
        if "OK" in lines:
            return True
        time.sleep(0.5)
    return False


def check(name, lines, *needles, any_of=False):
    joined = "\n".join(lines)
    if any_of:
        ok = any(n in joined for n in needles)
    else:
        ok = all(n in joined for n in needles)
    mark = "PASS" if ok else "FAIL"
    print(f"[verify] {mark:4} {name}")
    if not ok:
        print(f"[verify]       got: {lines!r}")
    return ok


def main():
    parser = argparse.ArgumentParser(description="On-target tone demo verification")
    parser.add_argument("--port", help='AT port, e.g. COM34 (default: auto-detect "Lierda At Port")')
    args = parser.parse_args()

    port = args.port or find_port()
    if not port:
        sys.exit(f'ERROR: no "{AT_PORT_NAME}" found; pass --port')

    results = []
    with serial.Serial(port, BAUD, timeout=0.5) as ser:
        print(f"[verify] AT port: {port} @ {BAUD}", flush=True)
        if not wait_at_ready(ser):
            print("[verify] FAIL module did not answer AT within the readiness window")
            sys.exit(1)

        results.append(check("ATI -> manufacturer/product",
                             transact(ser, "ATI"), "Lierda", "F9D_A"))
        results.append(check("AT+CGMR -> firmware version",
                             transact(ser, "AT+CGMR"), "F9D_A_V0101"))
        results.append(check("AT+TONEVOL? -> default %d" % DEFAULT_VOLUME,
                             transact(ser, "AT+TONEVOL?"),
                             "+TONEVOL: %d" % DEFAULT_VOLUME))
        results.append(check("AT+TONEVOL=? -> range (0-100)",
                             transact(ser, "AT+TONEVOL=?"), "+TONEVOL: (0-100)"))

        results.append(check("AT+TONEVOL=30 -> set 30 + OK",
                             transact(ser, "AT+TONEVOL=30"), "+TONEVOL: 30", "OK"))
        results.append(check("AT+TONEVOL? -> 30 took effect",
                             transact(ser, "AT+TONEVOL?"), "+TONEVOL: 30"))
        results.append(check("AT+TONEVOL=101 -> ERROR (out of range)",
                             transact(ser, "AT+TONEVOL=101"), "ERROR"))
        results.append(check("AT+TONEVOL? -> still 30 after reject",
                             transact(ser, "AT+TONEVOL?"), "+TONEVOL: 30"))

        results.append(check("AT+TONEVOL=%d -> restore default" % DEFAULT_VOLUME,
                             transact(ser, "AT+TONEVOL=%d" % DEFAULT_VOLUME),
                             "+TONEVOL: %d" % DEFAULT_VOLUME, "OK"))
        results.append(check("AT+TONEVOL? -> restored %d" % DEFAULT_VOLUME,
                             transact(ser, "AT+TONEVOL?"),
                             "+TONEVOL: %d" % DEFAULT_VOLUME))

    passed = sum(results)
    total = len(results)
    print(f"[verify] {passed}/{total} checks passed", flush=True)
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\n[verify] stopped by user")
