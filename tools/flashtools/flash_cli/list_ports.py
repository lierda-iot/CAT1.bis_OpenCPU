#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""List serial ports with their Windows device descriptions.

The Lierda module exposes several ports whose identity matters when flashing or
capturing logs:

    Lierda At Port      -- AT commands + application logs (appLogPort=0)
    Lierda Log Port     -- dedicated log port (not used by default)
    Lierda QDLoade Port -- download mode; only present after AT+ECRST
                           (vendor spelling; the corrected "QDLoader" spelling
                           is accepted too - see qdport.py)

Port numbers change between machines and even between replugs, so always match
on the description instead of hard-coding COM numbers.

Usage
-----
    python tools/flashtools/flash_cli/list_ports.py
    python tools/flashtools/flash_cli/list_ports.py --lierda-only
"""

import argparse
import sys
from pathlib import Path

try:
    import serial.tools.list_ports as list_ports
except ImportError:
    sys.exit("ERROR: pyserial not found, please run: python -m pip install pyserial")

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import qdport
except ImportError:  # pragma: no cover - packaging accident
    sys.exit("ERROR: qdport.py is missing next to list_ports.py; it carries "
             "the download-port description matcher and must ship with it")

AT_DESC = "Lierda At Port"
LOG_DESC = "Lierda Log Port"


def describe_role(description):
    """Role hint for a port description ('' when the port has no known role)."""
    if description.startswith(AT_DESC):
        return "  <- AT commands + application logs"
    if description.startswith(LOG_DESC):
        return "  <- dedicated log port"
    if qdport.matches(description):
        return "  <- download mode"
    return ""


def main():
    parser = argparse.ArgumentParser(description="List serial ports")
    parser.add_argument("--lierda-only", action="store_true",
                        help="Only show ports whose description contains 'Lierda'")
    args = parser.parse_args()

    found = 0
    for port in sorted(list_ports.comports(), key=lambda p: p.device):
        description = port.description or ""
        if args.lierda_only and "Lierda" not in description:
            continue
        found += 1
        print(f"{port.device:<8} | {description:<45} | {port.hwid}"
              f"{describe_role(description)}")

    if not found:
        print("no matching port found; check the USB cable, driver and power",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
