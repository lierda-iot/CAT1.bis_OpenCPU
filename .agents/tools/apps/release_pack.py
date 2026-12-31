#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Keep every tested image as a named app package, and keep a ledger of them.

What it does
    Turns one built `.binpkg` into the archive layout the app centres expect:

        examples/L_CT4IT02_1698W/artifacts/apps/<appId>/<version>/
            <appId>-<version>-<board>-<buildMode>.binpkg
            app.json          lsdk-app/1 (the manifest the centres pack)
            receipt.json      lsdk-receipt/1 (the evidence that it works)
            media/cover.png, media/screen-N.png

    and records one line per version in the tracked ledger
    `examples/L_CT4IT02_1698W/apps/index.json`.

What it deliberately does NOT do
    No zip, no `.lsdkapp`, no catalog. Packing belongs to the app centres
    (`lsdk-dsh-app-center/lib/pack.js` + `scripts/pack-firmware.mjs`, and
    `lsdk-app-center/tools/pack_app.py`); this tool only produces the inputs
    and a receipt. A second packer here would be a second format to drift.

The receipt
    Six checks, each `pass` / `fail` / `not-run`, each with the evidence that
    decided it:

        build        a build log was given and ends with a successful build
        size         the build log's FLASH figure is sane (>= MIN_APP_FLASH)
        flash        the verified.json stamp points at a non-empty boot log
        identity     the boot log (or an AT log) names the module/firmware
        boot-marker  the boot log shows this application starting
        at-ui        an AT log was given and answered (optional per app)

    `verdict` is `pass` only when no check failed and both `flash` and
    `boot-marker` passed. `--archive` still writes a rejected package (with its
    receipt) instead of throwing the evidence away.

Usage
    python .agents/tools/apps/release_pack.py --archive gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F8D0_01.binpkg \\
        --app-id demo.pomodoro --version 2.0.0 --name 番茄钟 --board L_CT4IT02_1698W --build-mode demo \\
        --build-log out/build_demo.log --boot-log tools/flashtools/FlashToolCLI_*/boot_log_20261204_101500.log \\
        --media examples/L_CT4IT02_1698W/artifacts/sheets/pomodoro.png

    python .agents/tools/apps/release_pack.py --check      # ledger vs archive, sha by sha
    python .agents/tools/apps/release_pack.py --list
    python .agents/tools/apps/release_pack.py --selftest   # no compiler, no board

Exit codes: 0 archived and passed (or --check found nothing), 1 archived but rejected / ledger
inconsistent, 2 usage or I/O problem.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3] / "examples" / "L_CT4IT02_1698W"
ARCHIVE = PROJECT / "artifacts" / "apps"
LEDGER = PROJECT / "apps" / "index.json"

APP_ID_RE = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9][a-z0-9_-]*)+$")
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
FLASH_RE = re.compile(r"FLASH:\s*(\d+)\s*B")
IDENTITY_RE = re.compile(r"fw_checksum\s*=\s*(0x[0-9a-fA-F]+),\s*fw_bin_checksum\s*=\s*(0x[0-9a-fA-F]+)")
CGM_RE = re.compile(r"\+CGMR:\s*(\S+)")
ATI_RE = re.compile(r"CustRevision:\s*(\S+)")

MIN_APP_FLASH = 100 * 1024      # 23 KB degenerate images must fail, not ship
MAX_MEDIA_BYTES = 512 * 1024
MAX_MEDIA_COUNT = 4
LEDGER_SCHEMA = "lsdk-app-index/1"
RECEIPT_SCHEMA = "lsdk-receipt/1"
MANIFEST_SCHEMA = "lsdk-app/1"


# ---------------------------------------------------------------------------
# Pure helpers (the selftest exercises these without touching the disk)
# ---------------------------------------------------------------------------

def valid_app_id(value: str) -> bool:
    return bool(APP_ID_RE.match(value or ""))


def valid_version(value: str) -> bool:
    return bool(VERSION_RE.match(value or ""))


def version_key(value: str) -> tuple:
    match = VERSION_RE.match(value or "")
    if not match:
        return (0, 0, 0)
    return tuple(int(part) for part in match.groups())


def bump_patch(version: str) -> str:
    """1.2.3 -> 1.2.4 (the only bump a script may decide on its own)."""
    match = VERSION_RE.match(version or "")
    if not match:
        return version
    major, minor, patch = (int(part) for part in match.groups())
    return "%d.%d.%d" % (major, minor, patch + 1)


def next_free_version(versions: list, version: str) -> str:
    """The lowest free version above `version`, walking the taken ones.

    Bumping has to respect what is already archived: if 1.2.4 exists too, the
    next free one is 1.2.5, not a second 1.2.4.
    """
    taken = set(versions or [])
    candidate = bump_patch(version)
    while candidate in taken:
        candidate = bump_patch(candidate)
    return candidate


def naming(app_id: str, version: str, board: str, build_mode: str) -> str:
    """<appId>-<version>-<board>-<buildMode>.binpkg"""
    return "%s-%s-%s-%s.binpkg" % (app_id, version, board, build_mode)


def human_bytes(count: int) -> str:
    value = float(count)
    for unit in ("B", "KiB", "MiB"):
        if value < 1024.0 or unit == "MiB":
            return ("%d %s" % (value, unit)) if unit == "B" else ("%.2f %s" % (value, unit))
        value /= 1024.0
    return "%.2f MiB" % value


def check(name: str, status: str, detail: str, evidence: str = "") -> dict:
    return {"name": name, "status": status, "detail": detail, "evidence": evidence}


def build_check(build_log_text: str, build_log_path: str) -> dict:
    if not build_log_text:
        return check("build", "not-run", "no build log given")
    if "Build end" not in build_log_text:
        return check("build", "fail", "the build log has no 'Build end' line", build_log_path)
    if re.search(r"\berror\b", build_log_text, re.IGNORECASE):
        return check("build", "fail", "the build log contains an error", build_log_path)
    return check("build", "pass", "the build log ends with 'Build end'", build_log_path)


def size_check(build_log_text: str, build_log_path: str) -> dict:
    """The app image size, taken from the linker's FLASH line."""
    match = FLASH_RE.search(build_log_text or "")
    if not match:
        return check("size", "not-run", "no FLASH line to read (no build log?)")
    flash = int(match.group(1))
    if flash < MIN_APP_FLASH:
        return check("size", "fail", "FLASH %d B is below the %d B floor (a degenerate image)"
                     % (flash, MIN_APP_FLASH), build_log_path)
    return check("size", "pass", "FLASH %d B (%s)" % (flash, human_bytes(flash)), build_log_path)


def flash_check(stamp: dict | None, boot_log_text: str, boot_log_path: str) -> dict:
    if not stamp:
        return check("flash", "fail", "no verified.json: this image was never flashed")
    if not boot_log_text:
        return check("flash", "fail", "the stamp cites no readable boot log", boot_log_path)
    if stamp.get("sha256") and stamp.get("binpkg"):
        pass    # the sha is compared by the caller against the package
    return check("flash", "pass", "boot log %d B, cited at %s"
                 % (len(boot_log_text), stamp.get("evidenceAt", "?")), boot_log_path)


def identity_check(boot_log_text: str, at_log_text: str) -> dict:
    checksum = IDENTITY_RE.search(boot_log_text or "")
    if checksum:
        same = checksum.group(1).lower() == checksum.group(2).lower()
        if not same:
            return check("identity", "fail",
                         "boot log fw_checksum %s != fw_bin_checksum %s"
                         % (checksum.group(1), checksum.group(2)))
        return check("identity", "pass", "boot log fw_checksum %s (firmware and binary agree)"
                     % (checksum.group(1),))
    cgmr = CGM_RE.search(at_log_text or "")
    ati = ATI_RE.search(at_log_text or "")
    if cgmr or ati:
        return check("identity", "pass", "AT log: %s"
                     % (cgmr.group(1) if cgmr else ati.group(1),))
    return check("identity", "not-run", "no fw_checksum line and no AT log")


def boot_marker_check(boot_log_text: str, marker: str) -> dict:
    if not boot_log_text:
        return check("boot-marker", "fail", "no boot log")
    if marker and marker not in boot_log_text:
        return check("boot-marker", "fail", "boot log does not contain %r" % (marker,))
    return check("boot-marker", "pass", "boot log contains %r" % (marker, ))


def at_ui_check(at_log_text: str) -> dict:
    if not at_log_text:
        return check("at-ui", "not-run", "no AT log given")
    if "OK" not in at_log_text:
        return check("at-ui", "fail", "the AT log has no OK")
    return check("at-ui", "pass", "%d bytes of AT output" % (len(at_log_text),))


def verdict_of(checks: list) -> str:
    """pass only when nothing failed and both flash and boot-marker passed."""
    failed = [item for item in checks if item["status"] == "fail"]
    if failed:
        return "fail"
    by_name = {item["name"]: item["status"] for item in checks}
    if by_name.get("flash") != "pass" or by_name.get("boot-marker") != "pass":
        return "fail"
    return "pass"


def ledger_merge(ledger: dict, app_id: str, app_name: str, entry: dict) -> tuple:
    """Insert/refresh one version. Returns (ledger, action) with action in
    added / replaced / skipped. A different sha for an existing version is
    refused by the caller (it needs --force), never silently overwritten here."""
    apps = ledger.setdefault("apps", [])
    for app in apps:
        if app.get("id") != app_id:
            continue
        if app_name:
            app["name"] = app_name
        for version in app.setdefault("versions", []):
            if version["version"] != entry["version"]:
                continue
            if (version.get("sha256") == entry.get("sha256")
                    and version.get("verdict") == entry.get("verdict")):
                return ledger, "skipped"
            version.clear()
            version.update(entry)
            return ledger, "replaced"
        app["versions"].append(dict(entry))
        app["versions"].sort(key=lambda item: version_key(item["version"]))
        return ledger, "added"
    apps.append({"id": app_id, "name": app_name or app_id, "versions": [dict(entry)]})
    apps.sort(key=lambda item: item["id"])
    return ledger, "added"


# ---------------------------------------------------------------------------
# Disk helpers
# ---------------------------------------------------------------------------

def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_text(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8")


def rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT.parent.parent)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def stamp_for(package: Path) -> dict:
    """The verified.json next to a package, or the nearest one with the same name."""
    for candidate in (package.with_name(package.name + ".verified.json"),
                      package.with_suffix(package.suffix + ".verified.json")):
        if candidate.is_file():
            return load_json(candidate)
    return {}


def copy_media(sources: list, media_dir: Path) -> dict:
    """Copy at most MAX_MEDIA_COUNT images; the first becomes the cover."""
    if media_dir.is_dir():
        sources = sources or sorted(media_dir.glob("*.png"))
    chosen = []
    for source in sources:
        path = Path(source)
        if not path.is_file() or len(chosen) >= MAX_MEDIA_COUNT:
            continue
        if path.stat().st_size > MAX_MEDIA_BYTES:
            print("[apps] media too large, skipped: %s" % path, file=sys.stderr)
            continue
        chosen.append(path)
    if not chosen:
        return {}
    media_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for index, path in enumerate(chosen):
        target = media_dir / ("cover.png" if index == 0 else "screen-%d.png" % index)
        shutil.copy2(path, target)
        names.append(target.name)
    return {"cover": names[0], "screenshots": names[1:], "bytes": sum(
        (media_dir / name).stat().st_size for name in names)}


def build_manifest(args, package_name: str, media: dict, previous: dict | None = None) -> dict:
    """Build app.json while preserving display/media metadata from an earlier archive."""
    prev = previous if isinstance(previous, dict) else {}
    current_media = prev.get("media") if not args.media and isinstance(prev.get("media"), dict) \
        else {"cover": media.get("cover"), "screenshots": media.get("screenshots", [])}
    manifest = dict(prev)
    manifest.update({
        "schema": MANIFEST_SCHEMA,
        "id": args.app_id,
        "name": args.name or prev.get("name") or args.app_id,
        "version": args.version,
        "kind": "firmware",
        "publisher": prev.get("publisher") or args.publisher,
        "license": prev.get("license"),
        "description": args.description if args.description is not None
        else prev.get("description", ""),
        "board": [args.board],
        "modem": [args.modem] if args.modem else prev.get("modem", []),
        # app-center's pack-firmware expects a list; a bare string is dropped
        # when the .lsdkapp manifest is built, losing the baseline metadata.
        "modemPkg": [args.modem_pkg] if args.modem_pkg else prev.get("modemPkg"),
        "buildMode": args.build_mode,
        "minHost": prev.get("minHost") or "0.1.0",
        "permissions": prev.get("permissions", []),
        "changelog": args.changelog or prev.get("changelog", []),
        "firmware": {"name": package_name},
        "media": current_media,
    })
    return manifest


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_archive(args) -> int:
    package = Path(args.archive)
    if not package.is_file():
        print("[apps] no such package: %s" % package, file=sys.stderr)
        return 2
    if not valid_app_id(args.app_id):
        print("[apps] app id must be lowercase dotted segments: %r" % (args.app_id,), file=sys.stderr)
        return 2
    if not valid_version(args.version):
        print("[apps] version must be x.y.z: %r" % (args.version,), file=sys.stderr)
        return 2
    if args.build_mode not in ("demo", "app"):
        print("[apps] build mode must be demo or app", file=sys.stderr)
        return 2

    target = ARCHIVE / args.app_id / args.version
    package_name = naming(args.app_id, args.version, args.board, args.build_mode)
    digest = sha256_of(package)
    if target.is_dir() and any(target.iterdir()) and not args.force:
        existing = target / package_name
        same_image = existing.is_file() and sha256_of(existing) == digest
        if not same_image:
            if not args.bump:
                print("[apps] %s/%s already holds a different image; bump the version, "
                      "or pass --bump to let this tool pick the next patch, or --force "
                      "to overwrite" % (args.app_id, args.version), file=sys.stderr)
                return 1
            taken = [item.name for item in (ARCHIVE / args.app_id).iterdir() if item.is_dir()]
            args.version = next_free_version(taken, args.version)
            target = ARCHIVE / args.app_id / args.version
            package_name = naming(args.app_id, args.version, args.board, args.build_mode)
            print("[apps] %s is taken by another image, using %s"
                  % (args.version.rsplit(".", 1)[0] + ".*", args.version))
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(package, target / package_name)

    media = copy_media(args.media, target / "media")
    previous = None
    if (target / "app.json").is_file():
        try:
            loaded = load_json(target / "app.json")
            previous = loaded if isinstance(loaded, dict) else None
        except (OSError, ValueError):
            previous = None
    manifest = build_manifest(args, package_name, media, previous)
    write_json(target / "app.json", manifest)

    build_log_text = read_text(Path(args.build_log) if args.build_log else None)
    boot_log_path = Path(args.boot_log) if args.boot_log else None
    boot_log_text = read_text(boot_log_path)
    at_log_text = read_text(Path(args.at_log) if args.at_log else None)
    stamp = load_json(Path(args.verified_json)) if args.verified_json else stamp_for(package)

    checks = [
        build_check(build_log_text, args.build_log or ""),
        size_check(build_log_text, args.build_log or ""),
        flash_check(stamp, boot_log_text, args.boot_log or ""),
        identity_check(boot_log_text, at_log_text),
        boot_marker_check(boot_log_text, args.boot_marker),
        at_ui_check(at_log_text),
    ]
    if stamp.get("sha256") and stamp["sha256"] != digest:
        checks[2] = check("flash", "fail",
                          "verified.json is for sha %s, not %s"
                          % (stamp["sha256"][:12], digest[:12]))
    verdict = verdict_of(checks)
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "appId": args.app_id,
        "version": args.version,
        "board": args.board,
        "buildMode": args.build_mode,
        "binpkg": {"name": package_name, "bytes": (target / package_name).stat().st_size,
                   "sha256": digest},
        "checks": checks,
        "verdict": verdict,
        "verifiedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "verifiedBy": "release_pack.py (build log + boot log + stamp" +
                      (" + AT log)" if at_log_text else ")"),
    }
    write_json(target / "receipt.json", receipt)

    ledger = load_json(LEDGER) if LEDGER.is_file() else {"schema": LEDGER_SCHEMA, "apps": []}
    entry = {
        "version": args.version,
        "board": args.board,
        "buildMode": args.build_mode,
        "bytes": receipt["binpkg"]["bytes"],
        "sha256": digest,
        "verdict": verdict,
        "verifiedAt": receipt["verifiedAt"],
        "receipt": rel(target / "receipt.json"),
        "media": {"cover": media.get("cover"), "screenshots": len(media.get("screenshots", []))},
    }
    # A re-archive without --name must not erase the name already in the ledger:
    # manifest["name"] falls back to the app id, which is not a name anybody chose.
    ledger, action = ledger_merge(ledger, args.app_id, args.name or "", entry)
    ledger["updatedAt"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    write_json(LEDGER, ledger)

    print("[apps] %-16s %-8s %-6s %s  sha=%s  ledger=%s"
          % (args.app_id, args.version, verdict, human_bytes(entry["bytes"]),
             digest[:12], action))
    for item in checks:
        print("       %-12s %-8s %s" % (item["name"], item["status"], item["detail"]))
    for item in checks:
        if item["name"] in ("build", "size") and item["status"] == "not-run":
            print("[apps] WARNING: %s has no evidence - pass rests on flash + boot-marker only"
                  % item["name"])
            break
    if verdict != "pass":
        print("[apps] archived, but REJECTED: see %s" % rel(target / "receipt.json"))
        return 1
    return 0


def cmd_check(args) -> int:
    if not LEDGER.is_file():
        print("[apps] no ledger at %s" % rel(LEDGER), file=sys.stderr)
        return 2
    ledger = load_json(LEDGER)
    problems = []
    checked = 0
    for app in ledger.get("apps", []):
        for version in app.get("versions", []):
            checked += 1
            receipt_path = version.get("receipt")
            if not receipt_path:
                problems.append((app["id"], version["version"], "orphan", "no receipt path"))
                continue
            receipt_file = PROJECT.parent.parent / receipt_path
            if not receipt_file.is_file():
                problems.append((app["id"], version["version"], "stale", "receipt is gone"))
                continue
            package_file = receipt_file.parent / naming(app["id"], version["version"],
                                                       version.get("board", ""),
                                                       version.get("buildMode", ""))
            if not package_file.is_file():
                problems.append((app["id"], version["version"], "stale",
                                 "package file is gone: %s" % package_file.name))
                continue
            if sha256_of(package_file) != version.get("sha256"):
                problems.append((app["id"], version["version"], "stale",
                                 "sha256 differs from the ledger"))

    payload = {"checked": checked, "problems": [
        {"app": item[0], "version": item[1], "kind": item[2], "detail": item[3]}
        for item in problems]}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print("[apps] ledger: %d version(s), %d problem(s)" % (checked, len(problems)))
        for app, version, kind, detail in problems:
            print("       %-16s %-8s %-8s %s" % (app, version, kind, detail))
    return 1 if problems else 0


def cmd_list(args) -> int:
    if not LEDGER.is_file():
        print("[apps] no ledger at %s" % rel(LEDGER), file=sys.stderr)
        return 2
    ledger = load_json(LEDGER)
    rows = [(app["id"], version) for app in ledger.get("apps", [])
            for version in app.get("versions", [])]
    if args.json:
        print(json.dumps(ledger, ensure_ascii=False))
        return 0
    print("[apps] %d app(s), %d version(s)" % (len(ledger.get("apps", [])), len(rows)))
    for app_id, version in rows:
        print("       %-16s %-8s %-5s %-10s %s"
              % (app_id, version["version"], version["verdict"],
                 human_bytes(version["bytes"]), version["sha256"][:12]))
    return 0


# ---------------------------------------------------------------------------
# Packing: call the centres' own tools, never zip anything here
# ---------------------------------------------------------------------------

CATALOG_SCHEMA = "lsdk-catalog/1"


def run_command(command: list, dry_run: bool) -> tuple:
    """Run one centre tool. Returns (exit code, stdout, stderr)."""
    printable = " ".join(str(part) for part in command)
    if dry_run:
        print("[apps] would run: %s" % printable)
        return 0, "", ""
    completed = subprocess.run(command, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
    if completed.returncode != 0:
        print("[apps] FAILED (%d): %s" % (completed.returncode, printable), file=sys.stderr)
        for stream in (completed.stdout, completed.stderr):
            if stream.strip():
                print("       " + stream.strip().splitlines()[-1], file=sys.stderr)
    return completed.returncode, completed.stdout, completed.stderr


def latest_of(versions: list) -> str:
    return max((item["version"] for item in versions), key=version_key, default="")


def build_catalog(ledger: dict, packed: dict) -> dict:
    """catalog/index.json (lsdk-catalog/1) from the ledger plus what got packed.

    Pure: the selftest feeds it a fake ledger. Only passing receipts appear,
    and each version points at the bytes that were actually produced.
    """
    apps = []
    for app in ledger.get("apps", []):
        versions = []
        for version in app.get("versions", []):
            if version.get("verdict") != "pass":
                continue
            key = "%s@%s" % (app["id"], version["version"])
            payload = packed.get(key)
            if not payload:
                continue
            versions.append({
                "version": version["version"],
                "url": "apps/%s/%s.lsdkapp" % (app["id"], version["version"]),
                "bytes": payload["bytes"],
                "sha256": payload["sha256"],
                "minHost": "0.1.0",
                "board": [version.get("board", "")],
                "changelog": payload.get("changelog", []),
            })
        if not versions:
            continue
        apps.append({
            "id": app["id"],
            "name": app.get("name") or app["id"],
            "summary": (versions[0].get("changelog") or [""])[0],
            "latest": latest_of(versions),
            "publisher": "Lierda",
            "trust": "local",
            "versions": versions,
        })
    return {"schema": CATALOG_SCHEMA,
            "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
            "apps": apps}


def write_catalog(catalog: Path, ledger: dict, packed: dict) -> dict:
    index = build_catalog(ledger, packed)
    write_json(catalog / "index.json", index)
    return index


def cmd_pack(args) -> int:
    if not LEDGER.is_file():
        print("[apps] no ledger at %s" % rel(LEDGER), file=sys.stderr)
        return 2
    if not args.app_center:
        print("[apps] --pack needs --app-center <path to lsdk-app-center> "
              "(no absolute default on purpose)", file=sys.stderr)
        return 2
    center = Path(args.app_center)
    packer = center / "tools" / "pack_app.py"
    if not packer.is_file():
        print("[apps] %s has no tools/pack_app.py" % center, file=sys.stderr)
        return 2

    ledger = load_json(LEDGER)
    out = Path(args.out) if args.out else Path("dist") / ("offline-" + datetime.now().strftime("%Y%m%d"))
    catalog = out / "catalog"
    if not args.dry_run:
        (catalog / "apps").mkdir(parents=True, exist_ok=True)
        (catalog / "manifests").mkdir(parents=True, exist_ok=True)

    packed = {}
    failures = 0
    wanted = set(args.pack_id or [])
    for app in ledger.get("apps", []):
        if wanted and app["id"] not in wanted:
            continue
        for version in app.get("versions", []):
            if args.pack_version and version["version"] not in args.pack_version:
                continue
            if version.get("verdict") != "pass":
                print("[apps] skip %s@%s: receipt verdict is %s"
                      % (app["id"], version["version"], version.get("verdict")))
                continue
            receipt_file = PROJECT.parent.parent / version.get("receipt", "")
            directory = receipt_file.parent
            manifest = directory / "app.json"
            firmware = directory / naming(app["id"], version["version"],
                                          version.get("board", ""), version.get("buildMode", ""))
            if not manifest.is_file() or not firmware.is_file():
                print("[apps] FAILED %s@%s: manifest or image missing in %s"
                      % (app["id"], version["version"], rel(directory)), file=sys.stderr)
                failures += 1
                continue
            target = catalog / "apps" / app["id"] / ("%s.lsdkapp" % version["version"])
            code, stdout, _ = run_command(
                [sys.executable, str(packer), "--manifest", str(manifest),
                 "--firmware", str(firmware), "--out", str(target)], args.dry_run)
            if code != 0:
                failures += 1
                continue
            payload = {"bytes": target.stat().st_size if target.is_file() else 0,
                       "sha256": sha256_of(target) if target.is_file() else "",
                       "changelog": (load_json(manifest).get("changelog") or [])}
            if args.dry_run:
                payload = {"bytes": 0, "sha256": version["sha256"], "changelog": []}
            else:
                shutil.copy2(manifest, catalog / "manifests"
                             / ("%s-%s.json" % (app["id"], version["version"])))
            packed["%s@%s" % (app["id"], version["version"])] = payload
            if args.dry_run:
                print("[apps] would pack %-16s %-8s %s (package size is known only after packing)"
                      % (app["id"], version["version"], human_bytes(version["bytes"])))
            else:
                print("[apps] packed %-16s %-8s %10d B  sha=%s"
                      % (app["id"], version["version"], payload["bytes"],
                         payload["sha256"][:12]))

    if not packed:
        print("[apps] nothing to pack (no passing receipt matched)")
        return 1

    index = write_catalog(catalog, ledger, packed) if not args.dry_run else {"apps": []}
    if not args.dry_run:
        print("[apps] catalog %s: %d app(s), %d version(s)"
              % (rel(catalog / "index.json"), len(index["apps"]),
                 sum(len(app["versions"]) for app in index["apps"])))

    # tauri side verification: its own checker against the catalog we produced
    checker = center / "tools" / "check_catalog.py"
    if checker.is_file():
        code, stdout, stderr = run_command(
            [sys.executable, str(checker), "--catalog", str(catalog)], args.dry_run)
        if code != 0:
            failures += 1
            print("[apps] tauri check_catalog rejected the catalog", file=sys.stderr)
        elif stdout.strip():
            print("[apps] tauri check_catalog: %s" % stdout.strip().splitlines()[-1])

    # dsh side: its offline bundler verifies every sha against the index
    if args.target in ("dsh", "both"):
        bundle = Path(args.dsh_center or "") / "scripts" / "offline-bundle.mjs"
        if not args.dsh_center or not bundle.is_file():
            print("[apps] --target %s needs --dsh-center <path to lsdk-dsh-app-center>"
                  % args.target, file=sys.stderr)
            failures += 1
        else:
            archive = out / ("lsdk-offline-%s.zip" % datetime.now().strftime("%Y%m%d"))
            code, stdout, stderr = run_command(
                ["node", str(bundle), "--catalog", str(catalog), "--out", str(archive)],
                args.dry_run)
            if code != 0:
                failures += 1
                print("[apps] dsh offline-bundle rejected the catalog", file=sys.stderr)
            elif not args.dry_run:
                print("[apps] dsh offline bundle: %s (%d B)"
                      % (rel(archive), archive.stat().st_size))
                summarize_bundle(archive)

    return 1 if failures else 0


def summarize_bundle(archive: Path) -> None:
    """Read SHA256SUMS out of the bundle: the dsh side's own manifest of truth."""
    try:
        with zipfile.ZipFile(archive) as bundle:
            names = bundle.namelist()
            sums = bundle.read("SHA256SUMS").decode("utf-8", "replace").splitlines()
            print("[apps] bundle: %d entries, %d checksums, has README=%s"
                  % (len(names), len([line for line in sums if line.strip()]),
                     "README.txt" in names))
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        print("[apps] could not read the bundle: %s" % (exc,), file=sys.stderr)


# ---------------------------------------------------------------------------
# Selftest: the checks and the ledger, on synthetic evidence
# ---------------------------------------------------------------------------

def selftest() -> int:
    checks = 0
    good_build = "CC foo.c\nMemory region Used Size\nFLASH: 370120 B 4768 KB\n=========== Build end"
    bad_build = good_build.replace("370120", "23092")
    boot = "bl_update_fw_for_self_ctp:fw_checksum = 0xaf68,fw_bin_checksum = 0xaf68\n[tank] shelf boot"
    stamp = {"schema": "lsdk-verify/1", "binpkg": "x.binpkg",
             "sha256": "a" * 64, "evidence": "boot.log", "evidenceAt": "2026-12-03 20:47"}

    assert valid_app_id("demo.pomodoro") and not valid_app_id("Pomodoro")
    assert valid_app_id("local.build.smoke") and not valid_app_id("demo")
    assert valid_app_id("app.boot_splash") and not valid_app_id("app..boot")
    assert valid_version("2.0.0") and not valid_version("2.0")
    assert version_key("10.0.0") > version_key("9.9.9")
    assert naming("demo.pomodoro", "2.0.0", "L_CT4IT02_1698W", "demo") == \
        "demo.pomodoro-2.0.0-L_CT4IT02_1698W-demo.binpkg"
    checks += 5

    assert build_check(good_build, "b.log")["status"] == "pass"
    assert build_check("", "")["status"] == "not-run"
    assert build_check("error: boom\nBuild end", "b.log")["status"] == "fail"
    assert size_check(good_build, "b.log")["status"] == "pass"
    assert size_check(bad_build, "b.log")["status"] == "fail"
    assert size_check("", "")["status"] == "not-run"
    checks += 6

    assert flash_check(None, boot, "x")["status"] == "fail"
    assert flash_check(stamp, boot, "x")["status"] == "pass"
    assert flash_check(stamp, "", "x")["status"] == "fail"
    assert identity_check(boot, "")["status"] == "pass"
    assert identity_check("fw_checksum = 0x1,fw_bin_checksum = 0x2", "")["status"] == "fail"
    assert identity_check("", "+CGMR: F9D_A_V0101\nOK")["status"] == "pass"
    checks += 6

    assert boot_marker_check(boot, "[tank] shelf boot")["status"] == "pass"
    assert boot_marker_check(boot, "[pomodoro] ready")["status"] == "fail"
    assert at_ui_check("")["status"] == "not-run"
    assert at_ui_check("OK")["status"] == "pass"
    assert at_ui_check("ERROR")["status"] == "fail"
    checks += 5

    complete = [build_check(good_build, "b"), size_check(good_build, "b"),
                flash_check(stamp, boot, "x"), identity_check(boot, ""),
                boot_marker_check(boot, "[tank] shelf boot"), at_ui_check("")]
    assert verdict_of(complete) == "pass"
    degenerate = [build_check(good_build, "b"), size_check(bad_build, "b"),
                  flash_check(stamp, boot, "x"), identity_check(boot, ""),
                  boot_marker_check(boot, "[tank] shelf boot"), at_ui_check("")]
    assert verdict_of(degenerate) == "fail"
    no_flash = [item for item in complete if item["name"] != "flash"]
    assert verdict_of(no_flash) == "fail"
    checks += 3

    ledger = {"schema": LEDGER_SCHEMA, "apps": []}
    entry = {"id": "demo.x", "name": "x", "version": "1.0.0", "sha256": "b" * 64}
    ledger, action = ledger_merge(ledger, "demo.x", "x", dict(entry))
    assert action == "added" and len(ledger["apps"]) == 1
    ledger, action = ledger_merge(ledger, "demo.x", "x", dict(entry))
    assert action == "skipped"
    ledger, action = ledger_merge(ledger, "demo.x", "x", dict(entry, sha256="c" * 64))
    assert action == "replaced"
    entry2 = {"id": "demo.x", "name": "x", "version": "1.0.1", "sha256": "d" * 64}
    ledger, action = ledger_merge(ledger, "demo.x", "x", dict(entry2))
    assert action == "added" and [v["version"] for v in ledger["apps"][0]["versions"]] == \
        ["1.0.0", "1.0.1"]
    checks += 4

    # The catalog only carries passing receipts, and each version points at the
    # bytes that were actually packed.
    fake_ledger = {"apps": [{"id": "demo.x", "name": "X", "versions": [
        {"version": "1.0.0", "verdict": "pass", "board": "B"},
        {"version": "1.1.0", "verdict": "pass", "board": "B"},
        {"version": "1.2.0", "verdict": "fail", "board": "B"}]}]}
    fake_packed = {"demo.x@1.0.0": {"bytes": 10, "sha256": "a" * 64, "changelog": []},
                   "demo.x@1.1.0": {"bytes": 20, "sha256": "b" * 64, "changelog": ["note"]}}
    catalog = build_catalog(fake_ledger, fake_packed)
    assert catalog["schema"] == CATALOG_SCHEMA and len(catalog["apps"]) == 1
    versions = catalog["apps"][0]["versions"]
    assert [item["version"] for item in versions] == ["1.0.0", "1.1.0"]
    assert [item["url"] for item in versions] == ["apps/demo.x/1.0.0.lsdkapp",
                                                 "apps/demo.x/1.1.0.lsdkapp"]
    assert versions[1]["bytes"] == 20 and versions[1]["sha256"] == "b" * 64
    assert catalog["apps"][0]["latest"] == "1.1.0"
    assert catalog["apps"][0]["trust"] == "local"
    assert latest_of([{"version": "1.9.0"}, {"version": "1.10.0"}]) == "1.10.0"
    assert bump_patch("1.2.3") == "1.2.4" and bump_patch("1.2.9") == "1.2.10"
    assert next_free_version([], "1.0.0") == "1.0.1"
    assert next_free_version(["1.0.1", "1.0.2"], "1.0.0") == "1.0.3"
    assert next_free_version(["1.0.1"], "2.0.0") == "2.0.1"
    # Re-archiving without a name must keep the one already in the ledger.
    ledger, _action = ledger_merge(ledger, "demo.x", "", dict(entry, sha256="e" * 64))
    assert ledger["apps"][0]["name"] == "x", "an empty name must not erase the chosen one"
    checks += 12

    print("[apps] selftest: %d checks OK" % checks)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Archive tested images and keep the app ledger")
    parser.add_argument("--archive", metavar="BINPKG", help="the built image to archive")
    parser.add_argument("--app-id")
    parser.add_argument("--version")
    parser.add_argument("--name")
    parser.add_argument("--board", default="L_CT4IT02_1698W")
    parser.add_argument("--build-mode", default="demo")
    parser.add_argument("--modem")
    parser.add_argument("--modem-pkg")
    parser.add_argument("--publisher", default="Lierda")
    parser.add_argument("--description")
    parser.add_argument("--changelog", action="append")
    parser.add_argument("--build-log")
    parser.add_argument("--boot-log")
    parser.add_argument("--verified-json")
    parser.add_argument("--at-log")
    parser.add_argument("--boot-marker", default="",
                        help="text that proves this app started, e.g. '[pomodoro] ready'")
    parser.add_argument("--media", action="append", default=[])
    parser.add_argument("--force", action="store_true", help="replace an existing version")
    parser.add_argument("--bump", action="store_true",
                        help="when the version is taken by another image, use the next free patch")
    parser.add_argument("--check", action="store_true", help="ledger vs archive")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--pack", action="store_true",
                        help="pack every passing ledger entry through a centre's tool")
    parser.add_argument("--pack-id", action="append", default=[],
                        help="limit --pack to this app id (repeatable)")
    parser.add_argument("--pack-version", action="append", default=[],
                        help="limit --pack to this version (repeatable)")
    parser.add_argument("--target", choices=("tauri", "dsh", "both"), default="tauri")
    parser.add_argument("--app-center", help="path to lsdk-app-center (needs tools/pack_app.py)")
    parser.add_argument("--dsh-center",
                        help="path to lsdk-dsh-app-center (needs scripts/offline-bundle.mjs)")
    parser.add_argument("--out", help="output root (default dist/offline-<date>)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.check:
        return cmd_check(args)
    if args.list:
        return cmd_list(args)
    if args.pack:
        return cmd_pack(args)
    if args.archive:
        if not args.app_id or not args.version:
            parser.error("--archive needs --app-id and --version")
        return cmd_archive(args)
    parser.error("one of --archive/--check/--list/--selftest is required")
    return 2


if __name__ == "__main__":
    sys.exit(main())
