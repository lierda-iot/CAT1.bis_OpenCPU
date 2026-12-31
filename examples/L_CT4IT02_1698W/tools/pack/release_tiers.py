#!/usr/bin/env python3
"""Check the release tiers in the packaging matrix.

The external release branch carries the demos that teach a capability, not every page that
exists. Which is which is recorded on each matrix row as `release` (core / lab / folded) with
a one-line reason, and a folded row must name the core artefact that absorbed it - otherwise
"folded" silently means "deleted from the product".

    python tools/pack/release_tiers.py --check     # exit 1 on an invalid or missing tier
    python tools/pack/release_tiers.py --list      # the published set, one line each
    python tools/pack/release_tiers.py --json      # machine-readable

Exit codes: 0 every row is tiered and consistent; 1 a row is untiered or inconsistent; 2 the
matrix is missing.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parent
MATRIX = PACK / "matrix.json"
PUBLISH_POLICY = PACK / "publish-policy.json"

TIERS = ("core", "lab", "folded")


def load() -> list[dict]:
    return json.loads(MATRIX.read_text(encoding="utf-8")).get("artifacts", [])


def publish_policy_ids() -> set[str] | None:
    """The external publish allowlist when this SDK tree has one."""
    if not PUBLISH_POLICY.is_file():
        return None
    data = json.loads(PUBLISH_POLICY.read_text(encoding="utf-8"))
    entries = data.get("entries", {})
    if not isinstance(entries, dict):
        return None
    return {identifier for identifier, entry in entries.items()
            if isinstance(entry, dict) and entry.get("state") == "published"}


def check(rows: list[dict]) -> list[str]:
    problems = []
    by_id = {row["id"]: row for row in rows}
    for row in rows:
        identifier = row["id"]
        tier = row.get("release")
        if tier is None:
            problems.append("%s: no release tier (core / lab / folded)" % identifier)
            continue
        if tier not in TIERS:
            problems.append("%s: release %r is not one of %s"
                            % (identifier, tier, "/".join(TIERS)))
            continue
        if not row.get("releaseNote"):
            problems.append("%s: %s without a reason" % (identifier, tier))
        if tier == "folded":
            absorber = row.get("absorbedBy")
            if not absorber:
                problems.append("%s: folded without absorbedBy - that reads as deleted"
                                % identifier)
                continue
            target = by_id.get(absorber)
            if target is None:
                problems.append("%s: absorbedBy %r is not an artefact"
                                % (identifier, absorber))
            elif target.get("release") != "core":
                problems.append("%s: absorbedBy %r is %s, not core"
                                % (identifier, absorber, target.get("release")))
        elif row.get("absorbedBy"):
            problems.append("%s: %s must not name an absorber" % (identifier, tier))
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 when a tier is wrong")
    parser.add_argument("--list", action="store_true", help="print the published set")
    parser.add_argument("--json", action="store_true", help="print the same as JSON")
    parser.add_argument("--build-plan", action="store_true",
                        help="print the build command for every published artefact")
    args = parser.parse_args(argv[1:])

    if not MATRIX.is_file():
        print("[tiers] no matrix at %s" % MATRIX, file=sys.stderr)
        return 2
    rows = load()
    problems = check(rows)
    counts = {tier: sum(1 for row in rows if row.get("release") == tier) for tier in TIERS}
    policy_ids = publish_policy_ids()
    published = ([row for row in rows if row["id"] in policy_ids] if policy_ids is not None
                 else [row for row in rows if row.get("release") == "core"])

    if args.json:
        print(json.dumps({"counts": counts,
                          "published": [row["id"] for row in published],
                          "problems": problems}, ensure_ascii=False, indent=2))
    elif args.list or not args.check:
        for row in published:
            print("%-26s %-6s %s" % (row["id"], row["kind"], row.get("title", "")))
        print("[tiers] %d published, %d lab, %d folded"
              % (len(published), counts["lab"], counts["folded"]))


    if args.build_plan:
        # The matrix records the board by name and the firmware by version string; the modem
        # and package come from the project's own board profile, which is where the build
        # reads them from anyway.
        board = json.loads(MATRIX.read_text(encoding="utf-8")).get("board", "L_CT4IT02_1698W")
        modem = "NT26F9D0"
        package = "F9D_A"
        # The identity anchor used by the existing V01 packages is kept
        # explicitly; changing the project default to V02 must not silently
        # switch an old V01 package build to the V02 backlight configuration.
        for row in sorted(published, key=lambda r: (r["buildMode"], r["id"])):
            command = [".\\build.bat", "all", "PROJECT=L_CT4IT02_1698W",
                       "MODEM=%s" % modem, "MODEMPKG=%s" % package,
                       "LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0",
                       "BUILD_MODE=%s" % row["buildMode"]] + list(row.get("switches", []))
            print("%-26s %s" % (row["id"], " ".join(command)))
        print("[tiers] %d artefact(s) to build for the release" % len(published))
        return 0

    if args.check:
        for problem in problems:
            print("[tiers] %s" % problem, file=sys.stderr)
        if problems:
            return 1
        print("[tiers] %d artefact(s) tiered: %d core, %d lab, %d folded"
              % (len(rows), counts["core"], counts["lab"], counts["folded"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
