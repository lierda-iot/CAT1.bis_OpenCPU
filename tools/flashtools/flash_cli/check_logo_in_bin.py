#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_logo_in_bin.py - prove the boot-splash asset is inside a firmware .bin.

Why this exists
    Builds lie in one specific way: "build ok" says nothing about whether the
    new picture is in the image. The splash asset is embedded with `.incbin`, so
    it sits in the application image byte-for-byte; a plain byte search is
    therefore a valid firmware-level check. What must be found is the *complete*
    asset - a GIF (any size) or the 259200 B 360x360 RGB565 frame - never a
    prefix of it, because a truncated asset is exactly the failure that looks
    like success on the panel.

Usage
    # the selected frame, straight from the asset the build embedded
    python tools/flashtools/flash_cli/check_logo_in_bin.py \\
        gccout/<board>/<board>_<modem>.bin \\
        --asset examples/<board>/demo/src/demo_boot_splash/assets/lierda_logo_360x360.rgb565

    # a GIF asset is checked the same way
    python tools/flashtools/flash_cli/check_logo_in_bin.py <bin> \\
--asset examples/<board>/app/src/app_boot_splash/assets/lierda_boot_360x360_30f.gif

    # machine readable
    python tools/flashtools/flash_cli/check_logo_in_bin.py <bin> --asset <asset> --json

Exit codes
    0  the complete asset is present
    1  the asset is absent (or only a prefix/suffix is present)
    2  usage or environment error (file missing, no asset given)

Output keys (--json): `ok` / `output` / `error` / `hint`.
"""
import argparse
import hashlib
import json
import os
import sys


def longest_common_run(payload, blob):
    """Longest prefix and suffix of `payload` that appear in `blob`.

    A firmware image may pad or reorder around the asset, so reporting how much
    of it is genuinely present turns a bare "not found" into something the
    caller can act on - while never turning a partial asset into a pass.
    """
    lo, hi = 0, len(payload) + 1
    while lo < hi:                              # binary search the longest prefix
        mid = (lo + hi + 1) // 2
        if blob.find(payload[:mid]) >= 0:
            lo = mid
        else:
            hi = mid - 1
    best_prefix = lo
    lo, hi = 0, len(payload) + 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if blob.find(payload[len(payload) - mid:]) >= 0:
            lo = mid
        else:
            hi = mid - 1
    return best_prefix, lo


def check(bin_path, payload):
    """Return the verdict dict for `payload` inside `bin_path`."""
    with open(bin_path, "rb") as fh:
        blob = fh.read()
    offset = blob.find(payload)
    present = offset >= 0
    pref, suff = (len(payload), len(payload)) if present else longest_common_run(payload, blob)
    out = {
        "ok": present,
        "output": {
            "bin": bin_path.replace("\\", "/"),
            "bin_bytes": len(blob),
            "payload_bytes": len(payload),
            "payload_sha256": hashlib.sha256(payload).hexdigest(),
            "found": present,
            "offset": offset,
            "occurrences": blob.count(payload) if present else 0,
            "longest_prefix": pref,
            "longest_suffix": suff,
            "longest_run": max(pref, suff),
        },
        "error": "" if present else
                 "asset absent: only %d of %d bytes match (%s)"
                 % (max(pref, suff), len(payload), bin_path),
        "hint": "" if present else
                ("rebuild so the asset is re-embedded (build.bat all ...), then flash "
                 "the new image; a partial match means the .bin predates this asset"),
    }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Check whether the complete boot-splash asset is present in "
                    "a firmware .bin.")
    ap.add_argument("bin_path", help="firmware image, e.g. gccout/<board>/<board>_<modem>.bin")
    ap.add_argument("--asset", required=True,
                    help="raw asset to look for: a GIF, or the 259200 B 360x360 "
                         "RGB565 frame (any size)")
    ap.add_argument("--json", action="store_true", help="machine readable result")
    args = ap.parse_args(argv)

    def fail(message, code=2):
        res = {"ok": False, "output": {}, "error": message,
               "hint": "python tools/flashtools/flash_cli/check_logo_in_bin.py --help"}
        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print("ERROR: %s" % message, file=sys.stderr)
            print("  hint: %s" % res["hint"], file=sys.stderr)
        return code

    if not os.path.isfile(args.bin_path):
        return fail("firmware image not found: %s" % args.bin_path)
    if not os.path.isfile(args.asset):
        return fail("asset not found: %s" % args.asset)
    with open(args.asset, "rb") as fh:
        payload = fh.read()
    if not payload:
        return fail("asset is empty; nothing to look for")

    res = check(args.bin_path, payload)
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        o = res["output"]
        print("== check_logo_in_bin: %s ==" % ("FOUND" if o["found"] else "ABSENT"))
        print("   bin    : %s (%d bytes)" % (o["bin"], o["bin_bytes"]))
        print("   asset  : %d bytes, sha256 %s" % (o["payload_bytes"],
                                                   o["payload_sha256"][:16]))
        if o["found"]:
            print("   match  : offset %d, %d occurrence(s)" % (o["offset"], o["occurrences"]))
        else:
            print("   partial: prefix %d B, suffix %d B -> NOT the whole asset"
                  % (o["longest_prefix"], o["longest_suffix"]))
            print("   hint   : %s" % res["hint"])
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
