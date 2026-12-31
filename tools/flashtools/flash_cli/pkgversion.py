#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""App/base SDK-version matching for app-only burns - pure logic, stdlib only.

Why this exists
---------------
`flash.py --type app` writes exactly one region (`pkgflx0` / PKGFLXAPP). The
bootloader, system (AP) and cp_system regions on the module keep whatever the
last `--type full` (or the factory image) put there. Those three are built by
the *same* SDK release as the app image, so an app-only burn is only safe when
the app image's SDK release equals the release the base was built from.

Measured failure (2026-11-02, L_CT4IT02_1698W / NT26F9D0 / F9D_A)
-----------------------------------------------------------------
- 2026-10-30..10-31, 5 app-only burns, module answered
  `+CGMR: F9D_A_V0101-V1.7.0_appV01`, package app also 1.7.0 -> 5/5 booted.
- 2026-11-01 18:00 a `--type full` of a 1.6.02 worktree package dropped the
  base to 1.6.02 (module then answered `...-V1.6.02_appV01`).
- 2026-11-02 10:16 / 10:32 / 10:58 / 12:06, 4 app-only burns of 1.7.0 app
  images onto that 1.6.02 base -> 4/4 burned and verified fine, then the
  module stopped enumerating USB (`AT port did not reappear`). One of those
  four was a 44868 B static-logo build with no GIF code at all, which rules
  out the demo as the cause; only the version split differed.
- Recovery: one `--type full` of the same 1.7.0 package -> `+CGMR` moved to
  1.7.0, post-check PASS, demo ran (`loop=1 frames=50 write_err=0`).

So the invariant is: **app-only requires app SDK == module SDK**. The module's
`AT+CGMR` answer carries the running app's SDK release, and after any full
burn the base carries that same release, so `AT+CGMR` is a valid proxy for the
base.

Where the version strings live (measured 2026-11-02)
----------------------------------------------------
`components/kernel/core/main.c` does
`__Liot_SetAppSdkversion(SDK_VERSION "_" APP_VERSION)`; `rules/Makefile.defs`
defines those as `-DSDK_VERSION="V1.7.0"` / `-DAPP_VERSION="appV01"`. The
literal therefore appears in the linked app image as `V1.7.0_appV01\\0` and
nowhere else: scanning the four extracted regions of a 1.7.0 package found the
pattern only in `pkgflx0`, never in `ap_bootloader.bin` / `ap_lierda_app.bin` /
`cp-demo-flash.bin`. `AT+CGMR` then prints it as
`+CGMR: F9D_A_V0101-<SDK>_appV..` (`ATI`'s `F9D_A_V0101` has no dots and is
not a version).

This module only parses bytes and compares tuples; `flash.py` keeps the I/O and
the exit codes. Run the unit tests with
`python tools/flashtools/flash_cli/tests/test_pkgversion.py`.
"""
import re

#: `V<major>.<minor>.<patch>_appV<n>` followed by something that is not an
#: identifier character. The trailing guard is what makes this pattern ignore
#: incidental `V9.0.0`-style literals that carry no `_appV` suffix.
IMAGE_VERSION_RE = re.compile(
    rb"V(\d{1,3})\.(\d{1,3})\.(\d{1,3})_appV(\d{1,3})(?![0-9A-Za-z_])")

#: The same release inside an `AT+CGMR` line. The underscore must stay OUT of
#: the trailing guard: in `V1.6.02_appV01` the next character *is* `_`, so a
#: guard that excluded it parsed no real answer at all (caught by
#: tests/test_pkgversion.py, 2026-11-02). Dots and letters do stay in, so a
#: longer dotted form is never truncated into a shorter release, and
#: `F9D_A_V0101` (no dots) never matches.
CGMR_VERSION_RE = re.compile(r"V(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![0-9A-Za-z.])")

#: Verdict kinds returned by :func:`app_only_verdict`.
OK = "ok"
MISMATCH = "mismatch"
UNKNOWN = "unknown"


def _key(parts):
    """Normalise a version triple so `1.6.02` and `1.6.2` compare equal."""
    return tuple(int(p) for p in parts)


def version_key(text):
    """`"1.6.02"` -> `(1, 6, 2)`; anything unparsable -> `None`."""
    if not text:
        return None
    m = re.search(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})", str(text))
    return _key(m.groups()) if m else None


def same_version(left, right):
    """True when both strings name the same SDK release (numeric compare)."""
    a, b = version_key(left), version_key(right)
    return a is not None and a is not None and a == b


def extract_image_versions(data):
    """Every distinct `V<SDK>_appV<n>` release found in an app image, sorted.

    Returns a list of `"1.7.0"` strings. Empty means "no SDK marker", which
    happens for third-party or pre-stripped images - callers must treat that
    as unknown rather than as a mismatch.
    """
    found = {}
    for m in IMAGE_VERSION_RE.finditer(data):
        found.setdefault(".".join(p.decode() for p in m.group(1, 2, 3)), None)
    return sorted(found)


def extract_cgmr_version(text):
    """`"+CGMR: F9D_A_V0101-V1.6.02_appV01"` -> `"1.6.02"`; else `None`."""
    if not text:
        return None
    m = CGMR_VERSION_RE.search(str(text))
    return ".".join(m.groups()) if m else None


def read_app_version(image_dir, imagedata):
    """(version, note) of the PKGFLXAPP image inside an extracted package.

    `image_dir` is where pkg2img unpacked the images (imagedata's `imagepath`,
    which `flash.py` already resolves elsewhere); `imagedata` is the parsed
    `imagedata.json`. Every failure path returns `(None, reason)` - the guard
    must never turn an unreadable package into a hard stop, because packages
    it does not understand must still be burnable with `--force`.
    """
    from pathlib import Path

    for img in imagedata.get("imageinfo", []):
        if (img.get("type") or "").strip().upper() != "PKGFLXAPP":
            continue
        name = img.get("file")
        if not name:
            return None, "PKGFLXAPP entry has no file name"
        path = Path(image_dir) / name
        try:
            data = path.read_bytes()
        except OSError as exc:
            return None, "cannot read %s (%s)" % (name, exc.__class__.__name__)
        versions = extract_image_versions(data)
        if not versions:
            return None, "no SDK marker in %s" % name
        if len(versions) > 1:
            return None, "ambiguous SDK markers in %s: %s" % (
                name, ", ".join(versions))
        return versions[0], "from %s" % name
    return None, "package has no PKGFLXAPP image"


def app_only_verdict(package_version, module_version):
    """Decide whether an app-only burn is safe.

    Returns `(kind, detail)` with kind in :data:`OK` / :data:`MISMATCH` /
    :data:`UNKNOWN`. UNKNOWN is the "do not block, but say why" path: a guard
    that invents failures on packages it cannot parse would be worse than no
    guard, because it pushes people to `--force` by default.
    """
    if not package_version:
        return UNKNOWN, "cannot determine the SDK release of the package app image"
    if not module_version:
        return UNKNOWN, "cannot determine the SDK release the module runs"
    if same_version(package_version, module_version):
        return OK, "app image and module are both SDK %s" % package_version
    return MISMATCH, (
        "the package app image is built with SDK %s but the module runs SDK %s"
        % (package_version, module_version))
