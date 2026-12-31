#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Download-mode port identity: one matcher shared by every flashing tool.

Why the vendor spelling matters
-------------------------------
Windows reports the description the driver INF declares. The installed UNISOC
driver on the reference machine (sprdvcom.inf, DriverVer 09/30/2021
4.21.39.134) declares, for USB\\VID_17D1&PID_0001:

    LCAT1.QDLOADE = "Lierda QDLoade Port"

"QDLoade", without the trailing "r". Every tool in this directory matches on
that description (never on a COM number), so the vendor spelling is what makes
download-mode detection work at all: a hand-"corrected" "QDLoader" matches
nothing and the burn stalls waiting for a port that cannot appear.

Why a second spelling is accepted
---------------------------------
"QDLoader" is the real name of the download protocol, so a future driver
revision may well fix the INF typo. A tool that only knew the vendor string
would then fail closed *in the middle of a burn*. Matching both spellings
(2026-11-18) keeps today's behaviour byte for byte and survives that fix
without touching any call site.

The vendor string stays canonical: it is what messages, evidence and the
golden port model quote, because it is what a user sees in Device Manager.
"""

VENDOR_DESC = "Lierda QDLoade Port"     # measured: sprdvcom.inf 4.21.39.134
VARIANT_DESC = "Lierda QDLoader Port"   # corrected spelling, accepted as well
ACCEPTED_DESCS = (VENDOR_DESC, VARIANT_DESC)

_FOLDED = tuple(name.casefold() for name in ACCEPTED_DESCS)


def matches(description):
    """True when a Windows port description names the Lierda download port.

    Substring rather than equality because pyserial exposes the friendly name
    as the driver wrote it, and INF variants do append suffixes. Case folding
    costs nothing and removes a whole failure class: no device in this port
    model is distinguished from another by letter case.
    """
    text = (description or "").casefold()
    return any(name in text for name in _FOLDED)


def find(comports):
    """Devices whose description matches, in enumeration order.

    `comports` is what `serial.tools.list_ports.comports()` returns: objects
    carrying `.device` and `.description`. Passing it in keeps this module free
    of pyserial, so the host tests run without the package or a device.
    """
    return [port.device for port in comports
            if matches(getattr(port, "description", ""))]
