#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Make a message portable before it leaves this machine.

Two things show up in messages that must never leave a checkout: an absolute path with
somebody's user name in it, and a COM port number that only means something on the
machine where the board was plugged in. `AGENTS.md` states the rule for records; this
module applies it to the text this package prints.

Kept deliberately small and dependency-free: `evidence.scrub` does the same job for
execution records, and the two must not disagree about what a placeholder looks like,
so the spellings here (`<external-path>`, `COMx`, `.`) are the ones that file uses.
"""

from __future__ import annotations

import re

ABSOLUTE = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|]*")
COM_PORT = re.compile(r"\bCOM\d+\b", re.IGNORECASE)


def scrub(text: str) -> str:
    """Replace machine-local details with the repository's placeholders."""
    if not text:
        return ""
    text = ABSOLUTE.sub("<external-path>", str(text))
    return COM_PORT.sub("COMx", text)
