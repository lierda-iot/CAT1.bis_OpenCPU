#!/usr/bin/env python3
"""Collect one built firmware into the packages directory, named by the matrix.

Why this exists: the app center (lsdk-dsh-app-center) packs a firmware with
`scripts/pack-firmware.mjs --firmware <binpkg> --id <id> --name <name>
--version <v>`, so every artefact has to arrive as <kind>_<name>_<version>.binpkg and
carry the bytes and sha256 the catalogue records. Doing that by hand is how a
stale file ends up packaged.

Usage:
    python examples/L_CT4IT02_1698W/tools/pack/collect.py --list
    python examples/L_CT4IT02_1698W/tools/pack/collect.py --collect app.watchface
    python examples/L_CT4IT02_1698W/tools/pack/collect.py --verify

Exit codes:
    0  every requested row is satisfied
    1  an artefact is missing, or its sha256 no longer matches the manifest
    2  bad arguments / unreadable matrix
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

import hardware_policy as hardware

PROJECT_DIR = Path(__file__).resolve().parents[2]
MATRIX_PATH = Path(__file__).resolve().parent / "matrix.json"
PACKAGES_DIR = PROJECT_DIR / "artifacts" / "packages"
MANIFEST_PATH = PACKAGES_DIR / "manifest.json"


def load_matrix() -> dict:
    return json.loads(MATRIX_PATH.read_text(encoding="utf-8"))


def load_manifest() -> dict:
    if MANIFEST_PATH.is_file():
        return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return {"schema": "lsdk-pack-manifest/1", "board": load_matrix()["board"],
            "firmware": load_matrix()["firmware"], "artifacts": []}


def save_manifest(manifest: dict) -> None:
    PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def built_package(variant: hardware.HardwareVariant) -> Path:
    """The binpkg produced by the default build output layout for this variant."""
    return PROJECT_DIR.parents[1] / "gccout" / "L_CT4IT02_1698W" / \
        ("L_CT4IT02_1698W_%s_01.binpkg" % variant.modem)


def identity_problems(path: Path, kind: str,
                      variant: hardware.HardwareVariant) -> list[str]:
    """What the bytes say, not what the file name says."""
    data = path.read_bytes()
    problems = []
    if variant.identity_anchor not in data:
        problems.append("%s: no %s (built against another baseline?)"
                        % (path.name, variant.identity_anchor.decode("ascii")))
    return problems


def artifact_file(row: dict) -> Path:
    return PACKAGES_DIR / ("%s_%s_%s.binpkg" % (row["kind"], row["name"], row["version"]))


def build_command(row: dict, matrix: dict,
                  variant: hardware.HardwareVariant | None = None) -> str:
    variant = variant or hardware.variant_for_row(row)
    parts = [".\\build.bat", "all", "PROJECT=L_CT4IT02_1698W",
             *variant.build_args, "BUILD_MODE=%s" % row["buildMode"]]
    parts.extend(row.get("switches", []))
    return " ".join(parts)


def tier_of(row: dict) -> str:
    """The release tier, defaulting to core so an untiered row is not silently dropped."""
    return row.get("release", "core")


def cmd_list(matrix: dict) -> int:
    manifest = load_manifest()
    built = {entry["id"]: entry for entry in manifest["artifacts"]}
    print("%-24s %-7s %-9s %-8s %s" % ("id", "kind", "release", "state", "file"))
    for row in sorted(matrix["artifacts"], key=lambda r: (r["priority"], r["id"])):
        entry = built.get(row["id"])
        path = artifact_file(row)
        if entry and path.is_file() and path.stat().st_size == entry["bytes"]:
            state = "built"
        elif path.is_file():
            state = "stale"
        else:
            state = "pending"
        print("%-24s %-7s %-9s %-8s %s"
              % (row["id"], row["kind"], tier_of(row), state, path.name))
    total = len(matrix["artifacts"])
    tiers = {tier: sum(1 for r in matrix["artifacts"] if tier_of(r) == tier)
             for tier in ("core", "lab", "folded")}
    print("\n%d artefacts: %d built, %d pending" % (
        total, sum(1 for r in matrix["artifacts"] if r["id"] in built),
        sum(1 for r in matrix["artifacts"] if r["id"] not in built)))
    print("release set: %d core, %d lab, %d folded - only core ships"
          % (tiers["core"], tiers["lab"], tiers["folded"]))
    return 0


def cmd_collect(matrix: dict, ident: str, include_folded: bool = False) -> int:
    rows = [row for row in matrix["artifacts"] if row["id"] == ident]
    if not rows:
        print("[pack] unknown id %s (see --list)" % ident, file=sys.stderr)
        return 2
    row = rows[0]
    if tier_of(row) == "folded" and not include_folded:
        # Folding is a release decision, so the release tool has to honour it. The absorber is
        # named because "folded" without a replacement reads as deleted.
        print("[pack] %s is folded into %s: it is not part of the release set. "
              "Pass --include-folded to package it anyway."
              % (ident, row.get("absorbedBy", "(no absorber recorded)")), file=sys.stderr)
        return 2
    variant = hardware.variant_for_row(row)
    source_pkg = built_package(variant)
    if not source_pkg.is_file():
        print("[pack] no build output at %s; run: %s" % (
            source_pkg.relative_to(PROJECT_DIR.parents[1]),
            build_command(row, matrix, variant)),
            file=sys.stderr)
        return 1

    PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
    target = artifact_file(row)
    problems = identity_problems(source_pkg, row["kind"], variant)
    if problems:
        for problem in problems:
            print("[pack] FAIL %s" % problem, file=sys.stderr)
        return 1
    shutil.copyfile(source_pkg, target)
    entry = {
        "id": row["id"], "kind": row["kind"], "name": row["name"],
        "title": row["title"], "version": row["version"],
        "board": matrix["board"], "buildMode": row["buildMode"],
        "variant": variant.label, "modem": variant.modem,
        "modemPkg": variant.modem_pkg, "anchor": variant.identity_anchor.decode("ascii"),
        "switches": row.get("switches", []),
        "file": target.name, "bytes": target.stat().st_size,
        "sha256": sha256_of(target),
        "build": build_command(row, matrix, variant),
    }
    manifest = load_manifest()
    manifest["artifacts"] = [e for e in manifest["artifacts"] if e["id"] != row["id"]]
    manifest["artifacts"].append(entry)
    manifest["artifacts"].sort(key=lambda e: e["id"])
    save_manifest(manifest)
    print("[pack] %s -> %s (%d B, sha256 %s)" % (
        row["id"], target.name, entry["bytes"], entry["sha256"][:16]))
    return 0


def cmd_verify(matrix: dict) -> int:
    manifest = load_manifest()
    built = {entry["id"]: entry for entry in manifest["artifacts"]}
    problems = []
    for row in matrix["artifacts"]:
        entry = built.get(row["id"])
        path = artifact_file(row)
        try:
            variant = hardware.variant_for_row(row)
        except ValueError as exc:
            problems.append("%s: %s" % (row["id"], exc))
            continue
        if entry is None or not path.is_file():
            continue                      # pending artefacts are reported, not failed
        if path.stat().st_size != entry["bytes"]:
            problems.append("%s: size %d != manifest %d" % (
                row["id"], path.stat().st_size, entry["bytes"]))
        elif sha256_of(path) != entry["sha256"]:
            problems.append("%s: sha256 differs from the manifest" % row["id"])
        else:
            problems.extend(identity_problems(path, row["kind"], variant))
            if entry.get("variant") and entry["variant"] != variant.label:
                problems.append("%s: manifest variant %r != row variant %r" % (
                    row["id"], entry["variant"], variant.label))
            if entry.get("modem") and entry["modem"] != variant.modem:
                problems.append("%s: manifest modem %r != row modem %r" % (
                    row["id"], entry["modem"], variant.modem))
            if entry.get("modemPkg") and entry["modemPkg"] != variant.modem_pkg:
                problems.append("%s: manifest modemPkg %r != row modemPkg %r" % (
                    row["id"], entry["modemPkg"], variant.modem_pkg))
    for entry in manifest["artifacts"]:
        if entry["id"] not in {row["id"] for row in matrix["artifacts"]}:
            problems.append("%s: in the manifest but not in the matrix" % entry["id"])
    if problems:
        for problem in problems:
            print("[pack] FAIL %s" % problem)
        return 1
    print("[pack] manifest agrees with %d collected artefact(s)" % len(built))
    return 0


def cmd_report(matrix: dict, out: Path) -> int:
    """The artefact table, generated so the document cannot drift from disk."""
    manifest = load_manifest()
    built = {entry["id"]: entry for entry in manifest["artifacts"]}
    lines = [
        "| id | kind | 包文件 | FLASH | RAM | 包大小 | sha256 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in sorted(matrix["artifacts"], key=lambda r: (r["kind"], r["id"])):
        entry = built.get(row["id"])
        if entry is None:
            lines.append("| `%s` | %s | **未产出** | - | - | - | - |" % (row["id"], row["kind"]))
            continue
        lines.append("| `%s` | %s | `%s` | %s | %s | %s B | `%s` |" % (
            row["id"], row["kind"], entry["file"],
            "{:,}".format(entry["flash"]) if "flash" in entry else "-",
            "{:,}".format(entry["ram"]) if "ram" in entry else "-",
            "{:,}".format(entry["bytes"]), entry["sha256"][:16]))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("[pack] report table written to %s (%d rows)" % (out, len(matrix["artifacts"])))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="show the matrix and what is collected")
    parser.add_argument("--collect", metavar="ID", help="collect the current build as ID")
    parser.add_argument("--verify", action="store_true", help="check files against the manifest")
    parser.add_argument("--report", metavar="PATH", help="write the markdown table for the report")
    parser.add_argument("--include-folded", action="store_true",
                        help="package a folded artefact anyway (it is not part of the release)")
    args = parser.parse_args(argv[1:])
    try:
        matrix = load_matrix()
    except (OSError, json.JSONDecodeError) as exc:
        print("[pack] cannot read matrix: %s" % exc, file=sys.stderr)
        return 2
    if args.collect:
        return cmd_collect(matrix, args.collect, args.include_folded)
    if args.verify:
        return cmd_verify(matrix)
    if args.report:
        return cmd_report(matrix, Path(args.report))
    return cmd_list(matrix)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
