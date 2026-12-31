#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Query the module's effective AT-port configuration over AT+ECPCFG.

Useful for the log channel diagnosis: which of logPortSel / usbCtrl / logLevel /
logBaudrate / uartDumpPort / faultAction are actually in effect. `logPortSel`
is the only one of these that is writable at runtime; `appLogPort`/`uart2At` are
compile-time and return `+CME ERROR: 50` when set.

Usage
-----
    python tools/flashtools/flash_cli/logcfg.py [--port COM34]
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


def find_port():
    for port in list_ports.comports():
        if AT_PORT_NAME in (port.description or ""):
            return port.device
    return None


def read_until_done(ser, timeout=2.0):
    ser.reset_input_buffer()
    ser.write(b"AT+ECPCFG?\r\n")
    deadline = time.time() + timeout
    buf = b""
    while time.time() < deadline:
        try:
            chunk = ser.read(ser.in_waiting or 1)
        except serial.SerialException:
            break
        if chunk:
            buf += chunk
        else:
            time.sleep(0.03)
    text = buf.decode("utf-8", "replace")
    return [l.strip() for l in text.splitlines() if l.strip()]


def main():
    parser = argparse.ArgumentParser(description="Query AT-port / log config")
    parser.add_argument("--port", help='AT port (default: auto-detect "Lierda At Port")')
    args = parser.parse_args()

    port = args.port or find_port()
    if not port:
        sys.exit(f'ERROR: no "{AT_PORT_NAME}" found; pass --port')

    with serial.Serial(port, BAUD, timeout=0.5) as ser:
        print(f"[logcfg] AT port: {port} @ {BAUD}", flush=True)
        for _ in range(40):
            ser.reset_input_buffer()
            ser.write(b"AT\r\n")
            time.sleep(0.3)
            lines = read_until_done(ser, timeout=0.6)
            if "OK" in lines:
                break
            time.sleep(0.5)
        for line in read_until_done(ser):
            if line.startswith("+ECPCFG") or line == "OK":
                print(line, flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\n[logcfg] stopped by user")
