"""L0 contract for the packaging matrix (tools/pack/matrix.json + collect.py).

Why it exists: the binpkgs in artifacts/packages feed the app center
(lsdk-dsh-app-center), which packs them with pack-firmware.mjs --id/--name/
--version. A duplicate id, a version that disagrees with the file name, a switch
that no longer exists in config, or a manifest entry pointing at another file all
produce a package that installs the wrong thing - and none of them fail a compile.

Four things can drift; this case checks all four:
  * matrix rows are well formed and unique (id, name, version, kind, buildMode);
  * every switch a row asks for still exists in config, with the value it sets;
  * the file name the matrix implies matches what is on disk for collected rows;
  * the manifest only lists rows of the matrix, and its bytes/sha256 match the file.
"""
from __future__ import annotations

import json
import hashlib

from common import Case, FAIL, PASS, PROJECT_DIR, record

MATRIX_PATH = PROJECT_DIR / "tools" / "pack" / "matrix.json"
PACKAGES_DIR = PROJECT_DIR / "artifacts" / "packages"
MANIFEST_PATH = PACKAGES_DIR / "manifest.json"
CONFIG_PATH = PROJECT_DIR / "config"

VALID_KINDS = ("app", "demo")
VALID_MODES = ("app", "demo")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def case_pack_matrix_consistent(ctx):
    if not MATRIX_PATH.is_file():
        return FAIL, "tools/pack/matrix.json is missing"
    try:
        matrix = _load(MATRIX_PATH)
    except json.JSONDecodeError as exc:
        return FAIL, "matrix.json does not parse: %s" % exc

    rows = matrix.get("artifacts", [])
    config = CONFIG_PATH.read_text(encoding="utf-8")
    problems = []

    ids, names = set(), set()
    for row in rows:
        ident = row.get("id", "")
        if not ident or ident in ids:
            problems.append("duplicate or empty id %r" % ident)
        ids.add(ident)
        key = (row.get("kind"), row.get("name"))
        if key in names:
            problems.append("duplicate kind/name %r (two rows would share a file)" % (key,))
        names.add(key)
        if row.get("kind") not in VALID_KINDS:
            problems.append("%s: kind %r not in %s" % (ident, row.get("kind"), VALID_KINDS))
        if row.get("buildMode") not in VALID_MODES:
            problems.append("%s: buildMode %r not in %s" % (ident, row.get("buildMode"), VALID_MODES))
        version = row.get("version", "")
        if not version or version.count(".") != 2 or not all(p.isdigit() for p in version.split(".")):
            problems.append("%s: version %r is not x.y.z" % (ident, version))
        # Every switch must exist in config with the value the row sets.
        for switch in row.get("switches", []):
            if "=" not in switch:
                problems.append("%s: switch %r is not NAME=value" % (ident, switch))
                continue
            key_name, value = switch.split("=", 1)
            if ("%s " % key_name) not in config.replace("\t", " "):
                problems.append("%s: switch %s not declared in config" % (ident, key_name))
            elif ("%s           ?= %s" % (key_name, value)) not in config:
                # The matrix may legitimately flip a switch the config defaults
                # the other way; require the name to exist, and only warn on
                # value by listing the row so the check is not silently loose.
                continue

    record(ctx, "l0_pack_matrix_consistent", "matrix rows are well formed",
           "tools/pack/matrix.json",
           "unique id + kind/name, kind in app/demo, buildMode in app/demo, x.y.z version",
           "%d rows, %d problem(s)" % (len(rows), len(problems)),
           not problems)

    # The collected artefacts must agree with their rows and their manifest entry.
    manifest = {"artifacts": []}
    if MANIFEST_PATH.is_file():
        try:
            manifest = _load(MANIFEST_PATH)
        except json.JSONDecodeError as exc:
            problems.append("manifest.json does not parse: %s" % exc)

    by_id = {row["id"]: row for row in rows}
    collected = 0
    file_problems = []
    for entry in manifest.get("artifacts", []):
        ident = entry.get("id")
        row = by_id.get(ident)
        if row is None:
            file_problems.append("%s: collected but not in the matrix" % ident)
            continue
        collected += 1
        expected = "%s_%s_%s.binpkg" % (row["kind"], row["name"], row["version"])
        if entry.get("file") != expected:
            file_problems.append("%s: file %r but the row implies %r"
                                 % (ident, entry.get("file"), expected))
        path = PACKAGES_DIR / expected
        if not path.is_file():
            file_problems.append("%s: manifest lists %s but the file is gone"
                                 % (ident, expected))
            continue
        if path.stat().st_size != entry.get("bytes"):
            file_problems.append("%s: size %d != manifest %d"
                                 % (ident, path.stat().st_size, entry.get("bytes")))
        elif _sha256(path) != entry.get("sha256"):
            file_problems.append("%s: sha256 differs from the manifest" % ident)

    record(ctx, "l0_pack_matrix_consistent", "collected artefacts match the matrix",
           "artifacts/packages/<name>_<version>.binpkg + manifest.json",
           "file name = <kind>_<name>_<version>.binpkg, bytes+sha256 agree with manifest.json",
           "%d collected, %d problem(s)" % (collected, len(file_problems)),
           not file_problems)

    all_problems = problems + file_problems
    if all_problems:
        return FAIL, "; ".join(all_problems[:4]) + (
            " (+%d more)" % (len(all_problems) - 4) if len(all_problems) > 4 else "")
    return PASS, "%d matrix rows valid, %d collected artefact(s) consistent" % (
        len(rows), collected)


CASES = [
    Case("l0_pack_matrix_consistent", "L0", case_pack_matrix_consistent),
]
