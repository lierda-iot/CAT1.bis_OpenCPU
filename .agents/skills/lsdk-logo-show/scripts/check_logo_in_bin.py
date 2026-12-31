#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Skill entry for the boot-splash asset-in-firmware check.

The checker itself lives with the other flashing tools so it can be tested and
used outside a skill session:

    tools/flashtools/flash_cli/check_logo_in_bin.py <bin> --asset <asset> [--json]

This wrapper only resolves that path and delegates, so a skill user and a
tool user always run the same code (and the same exit codes: 0 found, 1 absent,
2 usage/environment error). The old `--header` argument is gone: the splash
embeds a raw asset (a GIF, or the 259200 B 360x360 RGB565 frame), so the check
takes that file directly and proves the complete bytes are in the .bin.
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, os.pardir, os.pardir, os.pardir, os.pardir))
TOOL = os.path.join(REPO_ROOT, "tools", "flashtools", "flash_cli", "check_logo_in_bin.py")
FLASH_CLI = os.path.dirname(TOOL)


def _load():
    if not os.path.isfile(TOOL):
        sys.stderr.write("ERROR: checker not found: %s\n" % TOOL)
        sys.stderr.write("  hint: run this from inside the repo checkout\n")
        sys.exit(2)
    if FLASH_CLI not in sys.path:
        sys.path.insert(0, FLASH_CLI)
    spec = importlib.util.spec_from_file_location("flash_cli_check_logo_in_bin", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None):
    return _load().main(argv)


if __name__ == "__main__":
    sys.exit(main())
