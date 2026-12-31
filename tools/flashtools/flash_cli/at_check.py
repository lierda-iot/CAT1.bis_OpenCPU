#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Spec-driven on-target AT verification engine.

Generalisation of the earlier hard-coded `verify.py` / `smoke.py`: instead of
baking a fixed AT battery into the tool, the *what to check* lives in a small
JSON spec next to the module, and this tool only implements the *how*.

A spec declares the serial port (by Windows device description), the AT-ready
preamble, an optional setup, and a list of checks. Each check sends one AT
command and asserts on the response. Lines that carry application logs on the
same port (for example `[tone-1khz] ...`) can be ignored per spec, so the AT
port can be reused for both logs and commands.

Exit code is 0 iff every check passes.

Usage
-----
    python tools/flashtools/flash_cli/at_check.py --spec <spec.json> [--port COMx]
    python tools/flashtools/flash_cli/at_check.py --spec <spec.json> --list   # introspect

Spec schema (JSON, UTF-8)::

    {
      "name": "human name",
      "description": "optional",
      "port_name": "Lierda At Port",      # auto-detect by description
      "baud": 115200,
      "ignore_prefixes": ["[tone-1khz]"], # drop log lines before matching
      "ready": {                           # poll until AT answers
        "command": "AT",
        "expect": ["OK"],
        "timeout_s": 1.0,
        "attempts": 40
      },
      "setup": ["AT+ECPCFG=...", "..."],   # optional, sent after ready
      "checks": [
        {
          "name": "AT+CGMR -> firmware",
          "command": "AT+CGMR",
          "expect": ["F9D_A_V0101"],       # all substrings must be present
          "expect_any": false,             # true -> at least one must match
          "expect_none": ["ERROR"],        # these must NOT be present
          "timeout_s": 2.0,
          "delay_before_s": 0.0,
          "terminators": ["OK", "ERROR", "+CME ERROR"]
        }
      ]
    }
"""

import argparse
import json
import sys
import time

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:
    sys.exit("ERROR: pyserial not found, please run: python -m pip install pyserial")

DEFAULT_TERMINATORS = ["OK", "ERROR", "+CME ERROR"]


def find_port(name):
    for port in list_ports.comports():
        if name in (port.description or ""):
            return port.device
    return None


def clean_lines(data, ignore_prefixes):
    text = data.decode("utf-8", "replace")
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if any(line.startswith(p) for p in ignore_prefixes):
            continue
        out.append(line)
    return out


def transact(ser, command, timeout, ignore_prefixes, terminators):
    """Send one command and read until a terminator or timeout."""
    ser.reset_input_buffer()
    if command:
        ser.write((command + "\r\n").encode())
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
            lines = clean_lines(buf, ignore_prefixes)
            if any(l == t or l.startswith(t) for t in terminators for l in lines):
                break
        else:
            time.sleep(0.03)
    return lines


def load_spec(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def assert_check(lines, check):
    expect = check.get("expect", [])
    expect_any = bool(check.get("expect_any", False))
    expect_none = check.get("expect_none", [])
    joined = "\n".join(lines)

    if expect_any:
        ok = any(e in joined for e in expect) if expect else True
    else:
        ok = all(e in joined for e in expect)
    if ok:
        ok = not any(e in joined for e in expect_none)
    return ok


def run_spec(spec, port_override=None, quiet_list=False):
    name = spec.get("name", "(unnamed)")
    baud = int(spec.get("baud", 115200))
    port_name = spec.get("port_name", "")
    ignore_prefixes = spec.get("ignore_prefixes", [])

    if quiet_list:
        print(f"spec: {name}")
        desc = spec.get("description")
        if desc:
            print(f"  {desc}")
        print(f"  port_name: {port_name!r}  baud: {baud}")
        print(f"  ignore_prefixes: {ignore_prefixes!r}")
        for check in spec.get("checks", []):
            print(f"  - {check.get('name', '(no name)')}: "
                  f"{check.get('command', '(no command)')} expect={check.get('expect', [])}")
        return 0

    port = port_override or (find_port(port_name) if port_name else None)
    if not port:
        sys.exit(f'ERROR: no "{port_name}" found; pass --port')

    ready = spec.get("ready", {})
    results = []
    with serial.Serial(port, baud, timeout=0.5) as ser:
        print(f"[at_check] spec: {name}  port: {port} @ {baud}", flush=True)

        # AT-ready preamble.
        ready_cmd = ready.get("command", "AT")
        ready_expect = ready.get("expect", ["OK"])
        attempts = int(ready.get("attempts", 40))
        timeout = float(ready.get("timeout_s", 1.0))
        at_ready = False
        for _ in range(attempts):
            lines = transact(ser, ready_cmd, timeout, ignore_prefixes,
                             DEFAULT_TERMINATORS)
            if all(e in "\n".join(lines) for e in ready_expect):
                at_ready = True
                break
            time.sleep(0.5)
        if not at_ready:
            print("[at_check] FAIL module did not answer AT within the readiness window")
            return 1

        # Optional setup.
        for cmd in spec.get("setup", []):
            transact(ser, cmd, 1.0, ignore_prefixes, DEFAULT_TERMINATORS)
            time.sleep(0.2)

        for check in spec.get("checks", []):
            delay = float(check.get("delay_before_s", 0.0))
            if delay:
                time.sleep(delay)
            terminators = check.get("terminators", DEFAULT_TERMINATORS)
            lines = transact(ser, check.get("command", ""),
                             float(check.get("timeout_s", 2.0)),
                             ignore_prefixes, terminators)
            ok = assert_check(lines, check)
            mark = "PASS" if ok else "FAIL"
            print(f"[at_check] {mark:4} {check.get('name', '(no name)')}", flush=True)
            if not ok:
                print(f"[at_check]       got: {lines!r}", flush=True)
            results.append(ok)

    passed = sum(results)
    total = len(results)
    print(f"[at_check] {passed}/{total} checks passed", flush=True)
    return 0 if passed == total else 1


def main():
    parser = argparse.ArgumentParser(description="Spec-driven on-target AT verification")
    parser.add_argument("--spec", required=True, help="Path to the JSON spec")
    parser.add_argument("--port", help="Override the auto-detected serial port")
    parser.add_argument("--list", action="store_true",
                        help="Print the spec contents without touching the module")
    args = parser.parse_args()

    try:
        spec = load_spec(args.spec)
    except (OSError, ValueError) as exc:
        sys.exit(f"ERROR: cannot load spec {args.spec}: {exc}")

    return run_spec(spec, port_override=args.port, quiet_list=args.list)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("\n[at_check] stopped by user")
