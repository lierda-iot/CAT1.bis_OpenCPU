#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lierda OpenCPU UART log capture.

Reads the module's log stream (default: the USB AT port, which carries both AT
responses and `liot_trace` output) and writes it to the terminal and optionally
to a file.

The module re-enumerates USB on reset, so the port disappears mid-capture. This
script reopens the port automatically, which makes `--reset` usable as a
boot-log capture: the reset command is sent, the port is re-opened, and the
whole boot banner is recorded.

Two things this board taught on 2026-12-04: a soft reset does NOT always bring
the USB device back (AT+ECRST left it off the bus twice, with a replug as the
only recovery), and a port can stay enumerated while it stops draining writes.
So a write timeout is treated as "the port is dead": the remaining --at commands
are not sent, the reason is printed, and the exit code is 2 instead of a quiet
"done" that looks like a successful capture.

Usage
-----
    # passive capture from the AT port (default 20s)
    python tools/flashtools/flash_cli/capture_log.py --port COM34

    # boot log: reset first, then capture
    python tools/flashtools/flash_cli/capture_log.py --port COM34 --reset --seconds 25

    # capture the dedicated log port instead, and save to a file
    python tools/flashtools/flash_cli/capture_log.py --port COM30 --seconds 60 --out uart.log

    # send AT commands while capturing
    python tools/flashtools/flash_cli/capture_log.py --port COM34 --at "AT+TONEVOL?" --at "AT+CGMR"

Exit codes: 0 the capture window ran, 2 the open wedged or the port stopped draining writes (replug the board), 130 stopped by user.
"""

import argparse
import sys
import threading
import time

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:
    sys.exit("ERROR: pyserial not found, please run: python -m pip install pyserial")

from line_until import LineUntil

AT_PORT_NAME = "Lierda At Port"
LOG_PORT_NAME = "Lierda Log Port"
REOPEN_DELAY = 0.3
OPEN_TIMEOUT_S = 3.0


def open_bounded(port, baud, timeout_s=OPEN_TIMEOUT_S):
    """Open a serial port with a deadline: (handle, "ok" | "busy" | "wedged").

    A wedged CDC open() blocks inside the driver and never returns, which turns
    a batch into a hang. A daemon thread makes that a verdict instead; the dead
    thread stays behind, but the process can still exit.
    """
    result = {}

    def worker():
        try:
            result["handle"] = serial.Serial(port, baud, timeout=0.2)
        except serial.SerialException as exc:
            result["error"] = exc

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        return None, "wedged"
    if "handle" in result:
        return result["handle"], "ok"
    return None, "busy"


def drain(handle, out, quiet_s=0.3, max_s=2.0):
    """Read whatever is still in flight before the handle goes away.

    `out=None` consumes the bytes without printing them: the device stops blocking
    either way, but a caller that already ended its payload (`--until`) keeps the
    promise that nothing after the marker is read.

    Returns the number of bytes drained. Exits early once the line has been
    quiet for `quiet_s`, so a healthy close costs a few hundred milliseconds.
    """
    total = 0
    deadline = time.time() + max_s
    last_data = time.time()
    while time.time() < deadline:
        chunk = handle.read(handle.in_waiting or 1)
        if chunk:
            if out is not None:
                emit(chunk, out)
            total += len(chunk)
            last_data = time.time()
        elif time.time() - last_data > quiet_s:
            break
    return total


def find_port(name):
    for port in list_ports.comports():
        if name in (port.description or ""):
            return port.device
    return None


def emit(chunk, out):
    text = chunk.decode("utf-8", errors="replace")
    sys.stdout.write(text)
    sys.stdout.flush()
    if out:
        out.write(chunk)


def main():
    parser = argparse.ArgumentParser(description="Lierda OpenCPU log capture")
    parser.add_argument("--port", help='Serial port, e.g. COM34 (default: "Lierda At Port")')
    parser.add_argument("--log-port", action="store_true",
                        help='Use the "Lierda Log Port" instead of the AT port')
    parser.add_argument("--baud", type=int, default=115200, help="Baudrate (default 115200)")
    parser.add_argument("--seconds", type=float, default=20.0,
                        help="Capture duration in seconds; 0 means until Ctrl+C (default 20)")
    parser.add_argument("--out", default="", help="Also append the raw log to this file")
    parser.add_argument("--reset", action="store_true",
                        help="Send AT+ECRST=delay,650 first and capture the reboot")
    parser.add_argument("--at", action="append", default=[],
                        help="AT command to send (repeatable); sent after the capture starts")
    parser.add_argument("--until", default=None,
                        help="stop as soon as a line starts with this marker, e.g. "
                             "'SHOT END'; --seconds then becomes a ceiling rather "
                             "than a wait")
    args = parser.parse_args()

    port = args.port
    if not port:
        port = find_port(LOG_PORT_NAME if args.log_port else AT_PORT_NAME)
    if not port:
        sys.exit(f'ERROR: no "{LOG_PORT_NAME if args.log_port else AT_PORT_NAME}" found; '
                 f"pass --port")

    out = open(args.out, "ab", buffering=0) if args.out else None
    print(f"[capture] {port} @ {args.baud} 8N1, "
          f"{'until Ctrl+C' if args.seconds <= 0 else f'{args.seconds:g}s'}"
          f"{f', until {args.until!r}' if args.until else ''}"
          f"{', reset first' if args.reset else ''}", flush=True)

    deadline = None if args.seconds <= 0 else time.time() + args.seconds
    scanner = LineUntil(args.until) if args.until else None
    started = time.time()

    # Step 1: optional reset. The port will vanish, so close it right after.
    if args.reset:
        ser, reason = open_bounded(port, args.baud)
        if reason == "wedged":
            print("[capture] open did not return within %.0fs: the port is wedged, "
                  "not busy. Replug the board." % OPEN_TIMEOUT_S, flush=True)
            return 2
        if ser is not None:
            try:
                ser.write(b"AT+ECRST=delay,650\r\n")
                time.sleep(0.4)
                ser.read(4096)
                print("[capture] reset sent", flush=True)
            except serial.SerialTimeoutException:
                print("[capture] reset write timed out; on this board a soft reset "
                      "can leave the USB device off the bus - replug to recover",
                      flush=True)
                dead_port[0] = True
            except serial.SerialException as exc:
                print(f"[capture] reset write failed: {exc}", flush=True)
            finally:
                try:
                    ser.close()
                except (serial.SerialException, OSError):
                    pass
        else:
            print("[capture] reset skipped: the port is busy", flush=True)

    # Step 2: capture, tolerating USB re-enumeration.
    ser, reason = open_bounded(port, args.baud)
    if reason == "wedged":
        print("[capture] open did not return within %.0fs: the port is wedged, not "
              "busy. Replug the board." % OPEN_TIMEOUT_S, flush=True)
        return 2

    def flush_at_commands(handle, wait):
        """Send the --at commands once the port is usable, after `wait` seconds."""
        if not pending_at[0]:
            return
        time.sleep(wait)
        for cmd in args.at:
            if dead_port[0]:
                return
            try:
                handle.write((cmd + "\r\n").encode())
                print(f"[capture] sent {cmd}", flush=True)
            except serial.SerialTimeoutException:
                # The write never drained: the device stopped reading its AT
                # channel. Sending more would only queue behind it, so stop and
                # say what to do.
                dead_port[0] = True
                print("\n[capture] write timed out: the port is not draining. "
                      "Stop here and replug the board.", flush=True)
                return
            except serial.SerialException as exc:
                print(f"[capture] send {cmd} failed: {exc}", flush=True)
                return
            time.sleep(0.5)
        pending_at[0] = False

    dead_port = [False]
    opened = [ser is not None]
    stopped_by_marker = [False]
    pending_at = [bool(args.at)]
    if ser is not None:
        flush_at_commands(ser, 1.0)

    while deadline is None or time.time() < deadline:
        if ser is None:
            ser, reason = open_bounded(port, args.baud)
            if reason == "wedged":
                # Re-enumeration did not finish: this is the shape a soft reset
                # leaves behind on this board, and only a replug clears it.
                print("\n[capture] the port is wedged after re-enumeration; "
                      "replug the board", flush=True)
                dead_port[0] = True
                break
            if ser is not None:
                opened[0] = True
                print("\n[capture] port reopened", flush=True)
                flush_at_commands(ser, 1.0)
            else:
                time.sleep(REOPEN_DELAY)
                continue
        try:
            chunk = ser.read(ser.in_waiting or 1)
            if chunk:
                emit(chunk, out)
                # The marker says the payload ended: stop now instead of sleeping
                # out the rest of the window. --seconds still bounds the whole run.
                if scanner is not None and scanner.feed(chunk):
                    print(f"\n[capture] '{args.until}' after {time.time() - started:.1f}s",
                          flush=True)
                    stopped_by_marker[0] = True
                    break
        except serial.SerialException as exc:
            print(f"\n[capture] port lost: {exc}", flush=True)
            try:
                ser.close()
            except Exception:  # noqa: BLE001
                pass
            ser = None

    if ser is not None:
        # Read the tail before closing. A device that still has bytes queued for
        # an IN endpoint blocks inside its own USB write when the host stops
        # reading, and the next open can then find a port that never drains -
        # the shape behind every wedge measured on 2026-12-04.
        try:
            # Consume the tail so the device is not left blocked in its own USB
            # write - except when --until already ended the payload: reading past
            # the marker is the one thing that option promises never to do.
            if not stopped_by_marker[0]:
                drained = drain(ser, out)
                if drained:
                    print(f"\n[capture] drained {drained} pending byte(s) before close",
                          flush=True)
        except (serial.SerialException, OSError, ValueError):
            pass
        # Drop the carrier before closing: the device sees the host go away
        # instead of a handle that vanishes with a transfer still pending.
        try:
            ser.dtr = False
            time.sleep(0.2)
        except (serial.SerialException, OSError):
            pass
        ser.close()
    if out:
        out.close()
        print(f"\n[capture] saved to {args.out}", flush=True)
    print("[capture] done", flush=True)
    if dead_port[0]:
        print("[capture] the port stopped draining writes; replug the board and retry",
              flush=True)
        return 2
    if not opened[0]:
        print("[capture] the port never opened (no such port, or busy); "
              "check the cable, then retry", flush=True)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n[capture] stopped by user", flush=True)
        sys.exit(130)
