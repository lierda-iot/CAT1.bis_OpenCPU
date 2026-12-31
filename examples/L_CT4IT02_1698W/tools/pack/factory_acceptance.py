"""Bind the factory release to its V02 package and whole-device evidence.

Beside the verified catalog's receipt.json, keep build-info.json,
factory-v02.json, the original boot.log and verified.json, and factory-acceptance.json:

* schema: lsdk-factory-acceptance/1
* appId, version, board, variant, modem, modemPkg, hwV02, buildMode, defaultHome
* firmwareSha256, presetSha256, receiptSha256, buildInfoSha256, bootLogSha256,
  flashStampSha256
* checks: by name, with status ("pass"), evidence (relative filename) and
  evidenceSha256. See REQUIRED_CHECKS for the required names.

Evidence can be one retained test report or multiple files. This checks the
recorded observations and their binding to a package; it does not run HIL.
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path, PurePosixPath

from factory_profile import (APP_ID, BOOT_SPLASH_MARKER, HOME_BOOT_MARKER, PAGE_ORDER,
                             RECORD_SECONDS, V02, validate_preset_contract)

REQUIRED_CHECKS = (*PAGE_ORDER, "dual-home", "audio-handoff", "persistence")
BOOT_CHECKS = ("build", "size", "flash", "identity", "boot-marker", "at-ui")
# V02 F8D_A appsdk virtual address and size (basePkg/F8D_A/partition_info.txt).
APP_ADDRESS = 0xA71000
APP_CAPACITY = 0x2B4000
# Previously published V02 releases (2026-12-30); pin both the .lsdkapp and
# its firmware so they can be restored even after they leave publish-lock.
LEGACY_PACKAGES = {
    "1.0.0": (
        "cf9719368b170063d8890403794fa5abadedf195e284d4b7edc4c4ec3f8befdf",
        "e99ff2824aef8bdd9f73be1ae81c54e53dd5b582894f7e805f8f48999866abe4",
    ),
    "1.0.1": (
        "bb3552681e1ee1f3a0a2f7e999b42f023a88a5bca9f1b92156de50aa29e6e43b",
        "e1d967fce832f69dc031a1f27a0eaec5db9bcc7ea0d59d63bb7854abd39673ab",
    ),
}


def _sha256(stream) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1 << 20), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _object(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _fields(value, expected: dict, label: str) -> None:
    obj = _object(value, label)
    for key, want in expected.items():
        actual = obj.get(key)
        if type(actual) is not type(want) or actual != want:
            raise ValueError(f"{label}.{key} does not match the factory build")


def _relative_parts(value, label: str) -> list[str]:
    if (not isinstance(value, str) or "\\" in value or ":" in value
            or any(part in {"", ".", ".."} for part in value.split("/"))):
        raise ValueError(f"{label} must be a relative path")
    return value.split("/")


def _file(root: Path, relative, label: str) -> Path:
    path = root.joinpath(*_relative_parts(relative, label)).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"{label} is missing or outside its evidence directory")
    return path


def _read_record(path: Path) -> tuple[dict, str]:
    data = path.read_bytes()
    return _object(json.loads(data.decode("utf-8-sig")), path.name), hashlib.sha256(data).hexdigest()


def _package(path: Path, version: str, catalog_version: dict) -> tuple[str, str, int]:
    with path.open("rb") as stream:
        package_sha = _sha256(stream)
        _fields(catalog_version, {"sha256": package_sha}, "verified catalog")
        with zipfile.ZipFile(stream) as archive:
            names = archive.namelist()
            if names.count("app.json") != 1:
                raise ValueError("package must contain exactly one app.json")
            manifest = _object(json.loads(archive.read("app.json")), "app.json")
            _fields(manifest, {
                "schema": "lsdk-app/1",
                "id": APP_ID,
                "version": version,
                **{key: [V02[key]] for key in ("board", "modem", "modemPkg")},
            }, "app.json")
            firmware = _object(manifest.get("firmware"), "app.json.firmware")
            member = firmware.get("file")
            parts = _relative_parts(member, "app.json.firmware.file")
            images = [name for name in names if name.startswith("firmware/") and name.endswith(".binpkg")]
            if parts[0] != "firmware" or images != [member]:
                raise ValueError("package must contain its single declared firmware file")
            length = archive.getinfo(member).file_size
            if length == 0:
                raise ValueError("factory firmware is empty")
            _fields(firmware, {"bytes": length}, "app.json.firmware")
            with archive.open(member) as image:
                firmware_sha = _sha256(image)
            _fields(firmware, {"sha256": firmware_sha}, "app.json.firmware")
    return package_sha, firmware_sha, length


def _verify_receipt(receipt: dict, version: str, sha: str, length: int,
                    flash_detail: str, flash_evidence: str) -> None:
    _fields(receipt, {
        "schema": "lsdk-receipt/1", "appId": APP_ID, "version": version,
        "board": V02["board"], "buildMode": V02["buildMode"], "verdict": "pass",
    }, "receipt.json")
    _fields(receipt.get("binpkg"), {"sha256": sha, "bytes": length}, "receipt.json.binpkg")
    checks = receipt.get("checks")
    if not isinstance(checks, list):
        raise ValueError("receipt.json.checks must be a list")
    for name in BOOT_CHECKS:
        matches = [row for row in checks if isinstance(row, dict) and row.get("name") == name]
        if len(matches) != 1 or matches[0].get("status") != "pass":
            raise ValueError(f"receipt.json check {name} must pass")
        if name == "boot-marker" and matches[0].get("detail") != f"boot log contains {HOME_BOOT_MARKER!r}":
            raise ValueError("receipt.json boot-marker must match the factory preset")
        if name == "flash":
            evidence = matches[0].get("evidence")
            if (matches[0].get("detail") != flash_detail or not isinstance(evidence, str)
                    or PurePosixPath(evidence.replace("\\", "/")).as_posix() != flash_evidence):
                raise ValueError("receipt.json flash check does not match the retained boot log and stamp")


def _verify_boot(log: bytes, stamp: dict, sha: str, length: int, asset_sha: str) -> str:
    _fields(stamp, {"schema": "lsdk-verify/1", "sha256": sha, "bytes": length,
                    "evidence_bytes": len(log)}, "verified.json")
    _relative_parts(stamp.get("evidence"), "verified.json.evidence")
    evidence_at = stamp.get("evidenceAt")
    if not isinstance(evidence_at, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}", evidence_at):
        raise ValueError("verified.json.evidenceAt must be a flash evidence timestamp")

    # Match release_pack.py's UTF-8 replacement and universal newline reading.
    boot = log.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    loops = list(re.finditer(r"\[boot-splash\] loop=", boot))
    completed = re.search(re.escape(BOOT_SPLASH_MARKER) + r" elapsed=[0-9]+ms write_err=0[ \t]*$",
                          boot, re.MULTILINE)
    if len(loops) != 1 or completed is None:
        raise ValueError("boot.log must show one completed factory GIF with write_err=0")
    tag = re.search(r"\[boot-splash\] tag=" + re.escape(asset_sha) + r"[ \t]*$", boot, re.MULTILINE)
    if tag is None or tag.start() >= completed.start():
        raise ValueError("boot.log is missing the approved GIF tag before playback completion")
    if re.search(r"\[boot-splash\][^\n]*(?:\bfailed\b|\brejected\b|\bskip(?:ped)?\b|"
                 r"stop reason=(?!complete(?:\s|$)))|\blvgl_init_failed\b", boot):
        raise ValueError("boot.log contains a factory GIF or LVGL startup failure")
    home = re.search(re.escape(HOME_BOOT_MARKER) + r"(?=\s|$)", boot)
    if home is None or home.start() <= completed.start():
        raise ValueError("boot.log must show the board map after the factory GIF")
    return f"boot log {len(boot)} B, cited at {evidence_at}"


def _verify_artifact_checks(value, firmware_sha: str) -> None:
    label = "build-info.json.artifactChecks"
    checks = _object(value, label)
    _fields(checks, {"contentVerified": True, "binpkgSha256": firmware_sha,
                     "appsdkBytes": APP_CAPACITY, "appAddress": APP_ADDRESS}, label)
    size = checks.get("appBinBytes")
    if type(size) is not int or not 0 < size <= APP_CAPACITY:
        raise ValueError(f"{label}.appBinBytes must fit the V02 appsdk partition")
    _fields(checks, {"appEndExclusive": APP_ADDRESS + size}, label)
    bin_sha = checks.get("appBinSha256")
    if not isinstance(bin_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", bin_sha):
        raise ValueError(f"{label}.appBinSha256 must be a SHA-256 digest")


def _verify_observations(directory: Path, acceptance: dict, records: set[Path]) -> None:
    checks = _object(acceptance.get("checks"), "factory-acceptance.json.checks")
    digests = {}
    for name in REQUIRED_CHECKS:
        row = _object(checks.get(name), f"factory check {name}")
        if row.get("status") != "pass":
            raise ValueError(f"factory check {name} must pass")
        path = _file(directory, row.get("evidence"), f"factory check {name} evidence")
        if path in records or path.stat().st_size == 0:
            raise ValueError(f"factory check {name} needs a nonempty observation file")
        if path not in digests:
            with path.open("rb") as stream:
                digests[path] = _sha256(stream)
        if row.get("evidenceSha256") != digests[path]:
            raise ValueError(f"factory check {name} evidence SHA-256 changed")


def validate_package(
    package: Path, version: str, catalog_version: dict, repo_root: Path,
) -> str:
    """Return the validated .lsdkapp digest or fail before publication."""
    package_sha, firmware_sha, length = _package(package, version, catalog_version)
    legacy = LEGACY_PACKAGES.get(version)
    if legacy is not None:
        if legacy != (package_sha, firmware_sha):
            raise ValueError("previously published factory version must retain its exact bytes")
        return package_sha

    verification = _object(catalog_version.get("verification"), "verified catalog.verification")
    _fields(verification, {
        "verdict": "pass", "firmwareSha256": firmware_sha, "firmwareBytes": length,
    }, "verified catalog.verification")
    receipt_path = _file(repo_root, verification.get("receipt"), "verified catalog receipt")
    receipt, receipt_sha = _read_record(receipt_path)
    _fields(verification, {"receiptSha256": receipt_sha}, "verified catalog.verification")

    directory = receipt_path.parent
    preset_path = _file(directory, "factory-v02.json", "factory preset snapshot")
    build_path = _file(directory, "build-info.json", "factory build record")
    acceptance_path = _file(directory, "factory-acceptance.json", "factory acceptance record")
    boot_path = _file(directory, "boot.log", "factory boot log")
    stamp_path = _file(directory, "verified.json", "factory flash stamp")
    preset, preset_sha = _read_record(preset_path)
    build, build_sha = _read_record(build_path)
    acceptance, _ = _read_record(acceptance_path)
    boot_log = boot_path.read_bytes()
    stamp, stamp_sha = _read_record(stamp_path)
    validate_preset_contract(preset)
    home = preset.get("defaultHome")
    identity = {**V02, "version": version, "defaultHome": home}
    _fields(preset, {"version": version}, "factory-v02.json")
    _fields(build, {
        **identity, "project": V02["board"], "layout": home,
        "ok": True, "dryRun": False, "presetSha256": preset_sha, "sourceUnchanged": True,
        "switches": preset["switches"], "recordCardMaxSeconds": RECORD_SECONDS,
        "bootMarker": HOME_BOOT_MARKER, "bootSplashMarker": BOOT_SPLASH_MARKER,
        "bootSplash": preset["bootSplash"],
    }, "build-info.json")
    git = _object(build.get("git"), "build-info.json.git")
    _fields(git, {"dirty": False}, "build-info.json.git")
    if not isinstance(git.get("commit"), str) or not re.fullmatch(r"[0-9a-f]{40}", git["commit"]):
        raise ValueError("build-info.json.git.commit must be a full Git commit ID")
    _fields(build.get("build"), {"exitCode": 0, "buildEnd": True}, "build-info.json.build")
    _fields(build.get("artifact"), {
        "exists": True, "sha256": firmware_sha, "bytes": length,
    }, "build-info.json.artifact")
    _verify_artifact_checks(build.get("artifactChecks"), firmware_sha)
    _fields(acceptance, {
        **identity, "schema": "lsdk-factory-acceptance/1", "appId": APP_ID,
        "firmwareSha256": firmware_sha, "receiptSha256": receipt_sha,
        "presetSha256": preset_sha, "buildInfoSha256": build_sha,
        "bootLogSha256": hashlib.sha256(boot_log).hexdigest(), "flashStampSha256": stamp_sha,
    }, "factory-acceptance.json")
    flash_detail = _verify_boot(boot_log, stamp, firmware_sha, length, preset["bootSplash"]["assetSha256"])
    _verify_receipt(receipt, version, firmware_sha, length, flash_detail, stamp["evidence"])
    _verify_observations(directory, acceptance, {
        receipt_path, preset_path, build_path, acceptance_path, boot_path, stamp_path,
    })
    return package_sha


def validate_bundle(bundle: Path, member: str, package_sha: str) -> None:
    """Ensure the offline bundle contains the same container as its catalog."""
    with zipfile.ZipFile(bundle) as archive:
        if archive.namelist().count(member) != 1:
            raise ValueError("offline bundle must contain its single factory package")
        with archive.open(member) as package:
            if _sha256(package) != package_sha:
                raise ValueError("offline bundle factory package SHA-256 does not match the catalog")
