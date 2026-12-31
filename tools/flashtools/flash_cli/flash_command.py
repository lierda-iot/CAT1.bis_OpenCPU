#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the legacy flash-log tools' command for the canonical flash CLI."""


def flash_log_root(script_dir):
    """Locate gccout/ and logs/ in repository and standalone layouts."""
    tool_dir = script_dir.parent if script_dir.name == "flash_cli" else script_dir
    return tool_dir.parent.parent


def build_flash_command(python, flash_script, pkg_path, burn_type="full",
                        erase=False, at_port=None):
    """Return an argv list for flash.py with flash-log compatibility options."""
    burn_type = str(burn_type).lower()
    if burn_type not in ("full", "app"):
        raise ValueError("burn_type must be 'full' or 'app'")

    command = [str(python), str(flash_script), str(pkg_path),
               "--type", burn_type, "--ini-mode", "shared",
               "--retry", "0", "--no-vidpid", "--verbose"]
    if erase:
        command.append("--erase")
    if at_port:
        command.extend(("--at-port", str(at_port)))
    if burn_type == "app":
        # The legacy flash-log workflow skips the app SDK release check.
        command.append("--force")
    return command
