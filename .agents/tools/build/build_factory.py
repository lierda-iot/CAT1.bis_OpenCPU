#!/usr/bin/env python3
"""Build the app.factory V02 preset reproducibly.

The default invocation validates the preset and prints a plan. Use --build
to create an isolated candidate and its evidence; --apply --confirm registers
a successful clean build through releasectl, without publishing it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from artifact_bundle import check_package_content

ROOT = Path(__file__).resolve().parents[3]
PROJECT = "L_CT4IT02_1698W"
PROJECT_DIR = ROOT / "examples" / PROJECT
PACK_DIR = PROJECT_DIR / "tools" / "pack"
sys.path.insert(0, str(PACK_DIR))
from factory_profile import APP_ID as FACTORY_ID, ICON_IDS, PRESET_ID, validate_preset_contract

DEFAULT_PRESET = PACK_DIR / "factory-v02.json"
MANUAL_ASSETS = PACK_DIR / "manual-assets.json"
ASSET_MANIFEST = ROOT / ".agents" / "tools" / "assets" / "manifest.json"

STORE_NAME = "出厂演示固件"
STORE_SUMMARY = "整机默认固件：电子吧唧、录音、姿态、定位、小智、Explore 与设置。"
STORE_FEATURES = ("Photos", "Recorder", "Attitude", "Location", "Ai-Robot", "Explore", "Settings")
INTERNAL_BOARD_TOKENS = ("V01", "V02", "F8D_A", "NT26F8D0", "NT26F9D0", "F9D_A")
FACTORY_SYMBOLS = {
    "app_baji_desc", "app_record_card_desc", "app_attitude_desc",
    "app_location_desc", "app_xiaozhi_desc", "app_explore_desc",
    "settings_page_enter_async", "board_map_show", "gnss_service_thread",
    "boot_splash_play_asset", "splash_gif_run", "lvgl_init_checked",
    "menu_icon_album", "menu_icon_recorder", "menu_icon_gsensor", "menu_icon_gnss",
    "menu_icon_settings", "menu_icon_ai_robot", "menu_icon_explore",
}
NON_FACTORY_SYMBOLS = {
    "app_boot_splash_desc", "app_ai_agent_monitor_desc", "app_atcmd_init",
    "liot_app_atcmd_SCRSHOT", "liot_app_atcmd_TOUCH", "liot_app_atcmd_SWIPE",
    "gnss_raw_at_cmd_ascii", "gnss_raw_at_cmd_hex",
}
# Keep system/tool discovery, but never inherit Make flags, compiler flags,
# SDK switches or personalization from another app build.
BUILD_ENV_KEYS = {
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
    "TEMP", "TMP", "TMPDIR", "HOME", "HOMEDRIVE", "HOMEPATH", "USERPROFILE",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "PROGRAMW6432", "OS", "MSYSTEM", "LANG", "LC_ALL", "LC_CTYPE",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}-",
                                     delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(data)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def version_tuple(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(value))
    if not match:
        raise ValueError(f"version must be x.y.z: {value!r}")
    return tuple(int(part) for part in match.groups())


def git_info() -> dict:
    def run(*args: str) -> str | None:
        result = subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace")
        return result.stdout.strip() if result.returncode == 0 else None

    status = run("status", "--porcelain")
    commit = run("rev-parse", "--verify", "HEAD")
    return {
        "branch": run("rev-parse", "--abbrev-ref", "HEAD"),
        "commit": commit,
        "dirty": status is None or bool(status),
        "statusEntries": len(status.splitlines()) if status else 0,
        "statusSha256": hashlib.sha256(status.encode("utf-8")).hexdigest() if status else None,
    }


def toolchain_info(*, probe: bool = True) -> dict:
    candidates = [
        ROOT / "tools" / "toolchain" / "gcc" / "bin" / "arm-none-eabi-gcc.exe",
        ROOT / "tools" / "toolchain" / "gcc" / "bin" / "arm-none-eabi-gcc",
    ]
    compiler = next((path for path in candidates if path.is_file()), None)
    found = shutil.which("arm-none-eabi-gcc")
    if compiler is None and found:
        compiler = Path(found)
    if compiler is None:
        return {"path": None, "version": None}
    if not probe:
        return {"path": rel(compiler), "version": None}
    result = subprocess.run(
        [str(compiler), "--version"], cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    return {
        "path": rel(compiler),
        "version": (result.stdout or "").splitlines()[0].strip() if result.stdout else None,
    }


def validate_icons(icon_ids: list[str]) -> list[dict]:
    if tuple(icon_ids) != ICON_IDS:
        raise ValueError(
            "icons must be exactly the seven factory sources in preset order: "
            + ", ".join(ICON_IDS))
    manifest = load_json(ASSET_MANIFEST)
    assets = manifest.get("assets")
    if not isinstance(assets, list):
        raise ValueError(f"{rel(ASSET_MANIFEST)} has no assets array")
    by_id = {item.get("id"): item for item in assets if isinstance(item, dict)}
    records = []
    for source_id in icon_ids:
        source = by_id.get(source_id)
        if not isinstance(source, dict) or source.get("kind") != "source":
            raise ValueError(f"asset manifest has no source {source_id}")
        source_path = ROOT / str(source.get("path", ""))
        if not source_path.is_file():
            raise ValueError(f"icon source is missing: {rel(source_path)}")
        if sha256_file(source_path) != str(source.get("sha256", "")):
            raise ValueError(f"icon source hash drifted: {rel(source_path)}")
        generated = [
            item for item in assets
            if isinstance(item, dict)
            and item.get("kind") == "generated"
            and item.get("source") == source.get("path")
        ]
        if len(generated) != 1:
            raise ValueError(
                f"expected one generated menu icon for {source_id}, found {len(generated)}")
        generated_entry = generated[0]
        generated_path = ROOT / str(generated_entry.get("path", ""))
        if not generated_path.is_file():
            raise ValueError(f"generated icon is missing: {rel(generated_path)}")
        if sha256_file(generated_path) != str(generated_entry.get("sha256", "")):
            raise ValueError(f"generated icon hash drifted: {rel(generated_path)}")
        records.append({
            "id": source_id,
            "source": rel(source_path),
            "sourceSha256": source.get("sha256"),
            "generated": rel(generated_path),
            "generatedSha256": generated_entry.get("sha256"),
        })
    return records


def registered_factory() -> dict:
    document = load_json(MANUAL_ASSETS)
    matches = [entry for entry in document.get("apps", [])
               if isinstance(entry, dict) and entry.get("id") == FACTORY_ID]
    if len(matches) != 1:
        raise ValueError(f"expected one {FACTORY_ID} registration in {rel(MANUAL_ASSETS)}")
    return matches[0]


def validate_store_doc() -> Path:
    # Follow the manual registry so the builder and publisher use the same
    # document, including when the store documents move.
    relative = Path(registered_factory()["docs"])
    path = (PROJECT_DIR / relative).resolve()
    path.relative_to(PROJECT_DIR.resolve())
    if relative.is_absolute() or not path.is_file():
        raise ValueError(f"store doc is missing or outside the project: {relative}")
    text = path.read_text(encoding="utf-8")
    header = re.match(r"\A---\n(.*?)\n---(?:\n|$)", text, flags=re.S)
    if not header or not re.search(rf"^id:[ \t]*{re.escape(FACTORY_ID)}[ \t]*$",
                                   header[1], flags=re.M):
        raise ValueError(f"store doc id must be {FACTORY_ID}: {rel(path)}")
    for key, value in (("name", STORE_NAME), ("summary", STORE_SUMMARY)):
        if not re.search(rf"^{key}:[ \t]*{re.escape(value)}[ \t]*$", header[1], flags=re.M):
            raise ValueError(f"store doc {key} has changed: {rel(path)}")
    if any(token in text for token in INTERNAL_BOARD_TOKENS):
        raise ValueError(f"store doc must not expose internal board variants: {rel(path)}")
    if not all(label in text for label in STORE_FEATURES):
        raise ValueError(f"store doc must describe all seven entries: {rel(path)}")
    return path


def validate_preset(preset: dict) -> dict:
    validate_preset_contract(preset)
    boot = preset["bootSplash"]
    asset = ROOT / boot["asset"]
    if not asset.is_file() or asset.stat().st_size != boot["assetBytes"] or sha256_file(asset) != boot["assetSha256"]:
        raise ValueError("approved boot splash GIF is missing or its bytes changed")
    return {
        "version": preset["version"],
        "switches": preset["switches"],
        "iconRecords": validate_icons(preset["icons"]),
        "storeDoc": rel(validate_store_doc()),
    }


def build_command(preset: dict, output: str) -> list[str]:
    return [
        "PROJECT=" + PROJECT,
        "MODEM=" + preset["modem"],
        "MODEMPKG=" + preset["modemPkg"],
        "LIOT_BOARD_EC718_L_CT4IT02_HW_V02=" + str(preset["hwV02"]),
        "BUILD_MODE=" + preset["buildMode"],
        "BUILDDIR=" + output,
    ]


def build_overrides(preset: dict) -> dict[str, str]:
    boot = preset["bootSplash"]
    return {
        **preset["switches"],
        "APP_RECORD_CARD_MAX_SECONDS": str(preset["recordCardMaxSeconds"]),
        "APP_BOOT_SPLASH_MODE": boot["mode"],
        "BOOT_SPLASH_ASSET": boot["asset"],
        "BOOT_ASSET_TAG": boot["assetSha256"],
    }


def build_environment(preset: dict, environ=None) -> dict[str, str]:
    if environ is None:
        environ = os.environ
    env = {key: value for key, value in environ.items() if key.upper() in BUILD_ENV_KEYS}
    env.update(build_overrides(preset))
    return env


def output_dir(root: Path, relative: str) -> Path:
    directory = root / relative
    if directory.resolve() != directory:
        raise ValueError(f"build output is redirected: {relative}")
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def reserve_build_paths(preset: dict, root: Path) -> tuple[str, Path]:
    """Each invocation owns its build tree and evidence; never clean a prior run."""
    parent = Path(preset["buildOutput"]).parent.as_posix()
    build_parent = output_dir(root, "rules/" + parent)
    output_dir(root, parent)  # The root Makefile also uses the relative path.
    evidence_parent = output_dir(root, "out/" + PRESET_ID)
    # The SDK resolves the command-line BUILDDIR under rules/. Keep it short for
    # MSYS and reserve it before invoking all, leaving older builds untouched.
    directory = Path(tempfile.mkdtemp(prefix="fv", dir=build_parent))
    output = f"{parent}/{directory.name}"
    if (root / output).exists() or (root / output).is_symlink():
        raise ValueError("factory build directory also exists under the SDK root")
    evidence = evidence_parent / directory.name
    evidence.mkdir()
    return output, evidence


def run_build(preset: dict, args: list[str], log_path: Path) -> tuple[int, float, str, str]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started_monotonic = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat()
    if sys.platform.startswith("win"):
        cmdline = subprocess.list2cmdline(["build.bat", "all", *args])
        command = ["cmd.exe", "/d", "/c", cmdline]
    else:
        command = ["make", "all", *args]
    print("build command:", " ".join(command), file=sys.stderr, flush=True)
    with log_path.open("xb") as log_handle:
        result = subprocess.run(command, cwd=ROOT, env=build_environment(preset),
                                stdout=log_handle, stderr=subprocess.STDOUT)
    elapsed = time.monotonic() - started_monotonic
    return result.returncode, elapsed, started_at, datetime.now(timezone.utc).isoformat()


def parse_build_log(text: str) -> dict:
    flash = re.search(r"^\s*FLASH:\s*(\d+)\s*B\b", text, re.M)
    ram = re.search(r"^\s*RAM:\s*(\d+)\s*B\b", text, re.M)
    seconds = re.search(r"^[= \t]*Build end[ \t]*:[ \t]*Time-used[ \t]+"
                        r"([0-9]+(?:\.[0-9]+)?)s[= \t\r]*$", text, re.M)
    sizes = re.findall(
        r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+([0-9a-fA-F]+)\s+.*\.elf\s*$",
        text, re.M)
    size = None
    if sizes:
        text_bytes, data_bytes, bss_bytes, dec_bytes, hex_bytes = sizes[-1]
        size = {
            "text": int(text_bytes), "data": int(data_bytes),
            "bss": int(bss_bytes), "dec": int(dec_bytes), "hex": hex_bytes,
        }
    return {
        "buildEnd": seconds is not None,
        "flashBytes": int(flash.group(1)) if flash else None,
        "ramBytes": int(ram.group(1)) if ram else None,
        "buildSeconds": float(seconds.group(1)) if seconds else None,
        "elfSize": size,
    }


def application_region(partition: Path) -> tuple[int, int]:
    rows = {}
    for line in partition.read_text(encoding="utf-8").splitlines():
        parts = [part.strip() for part in line.split("│")[1:-1]]
        if len(parts) == 6 and parts[0] in {"appsdk", "fs"}:
            if parts[0] in rows:
                raise ValueError("duplicate V02 appsdk or fs partition")
            rows[parts[0]] = parts
    if rows.keys() != {"appsdk", "fs"}:
        raise ValueError("V02 appsdk or fs partition missing")
    app, fs = rows["appsdk"], rows["fs"]
    physical, virtual = int(app[3], 16), int(app[5], 16)
    start = int(app[4], 16)
    if (physical <= 0 or virtual <= 0 or int(app[2], 16) + physical > int(fs[2], 16)
            or start + virtual > int(fs[4], 16)):
        raise ValueError("V02 appsdk overlaps fs or has invalid size")
    return start, min(physical, virtual)


def verify_build_outputs(preset: dict, artifact: Path, flash_bytes: int) -> dict:
    binname = f"{PROJECT}_{preset['modem']}"
    image = artifact.with_name(binname + ".bin")
    elf = artifact.with_name(binname + ".elf")
    partition = ROOT / "components" / "basePkg" / preset["modemPkg"] / "partition_info.txt"
    start, capacity = application_region(partition)
    size = image.stat().st_size
    if not (0 < size <= capacity and 0 < flash_bytes <= capacity):
        raise ValueError(f"V02 app image exceeds appsdk or is empty ({size} B, flash={flash_bytes} B,"
                         f" appsdk={capacity} B)")
    nm = ROOT / "tools" / "toolchain" / "gcc" / "bin" / "arm-none-eabi-nm"
    if sys.platform.startswith("win"):
        nm = nm.with_suffix(".exe")
    result = subprocess.run([str(nm), "--defined-only", "--extern-only", str(elf)],
                            capture_output=True, encoding="utf-8", errors="replace", timeout=30)
    if result.returncode:
        raise ValueError(f"could not read factory ELF symbols (nm exit={result.returncode})")
    symbols = {parts[-1] for line in result.stdout.splitlines() if (parts := line.split())}
    missing = FACTORY_SYMBOLS - symbols
    if missing:
        raise ValueError("factory ELF is missing: " + ", ".join(sorted(missing)))
    forbidden = NON_FACTORY_SYMBOLS & symbols
    if forbidden:
        raise ValueError("factory ELF includes disabled entries: " + ", ".join(sorted(forbidden)))
    contents = image.read_bytes()
    if b"record_card.rcd\0" not in contents:
        raise ValueError("factory app image is missing the Recorder Opus storage path")
    asset = (ROOT / preset["bootSplash"]["asset"]).read_bytes()
    if hashlib.sha256(asset).hexdigest() != preset["bootSplash"]["assetSha256"] or asset not in contents:
        raise ValueError("factory app image is missing the approved boot GIF")
    content = check_package_content(artifact, elf, image, root=ROOT,
                                    app_bounds=(start, start + capacity))
    proof = content["proof"]
    if not content["content_ok"]:
        raise ValueError("factory package content check failed: " + "; ".join(proof["problems"]))
    app_sha = hashlib.sha256(contents).hexdigest()
    if proof["binary"]["sha256"] != app_sha:
        raise ValueError("factory application changed during package verification")
    return {
        "contentVerified": True, "binpkgSha256": proof["package"]["sha256"],
        "appsdkBytes": capacity, "appBinBytes": size, "appBinSha256": app_sha,
        "appAddress": proof["app_address"], "appEndExclusive": proof["app_end_exclusive"],
        "linkedSymbols": sorted(FACTORY_SYMBOLS),
    }


def update_manual_asset(preset: dict, artifact: Path, version: str, digest: str) -> dict:
    current = registered_factory()
    old_version = str(current["version"])
    releasectl = PROJECT_DIR / "tools" / "pack" / "releasectl.py"
    command = [
        sys.executable, "-B", str(releasectl), "manual-add", "--id", FACTORY_ID,
        "--version", version, "--binpkg", str(artifact), "--expected-sha256", digest,
        "--docs", str(validate_store_doc()), "--source-kind", "factory",
        "--variant", preset["variant"], "--board", preset["board"],
        "--modem", preset["modem"], "--modem-pkg", preset["modemPkg"],
        "--publisher", current.get("publisher", ""), "--license", current.get("license", ""),
        "--apply",
    ]
    if version != old_version:
        command.append("--upgrade-factory")
    result = subprocess.run(command, cwd=ROOT, stdout=sys.stderr, check=False)
    if result.returncode:
        raise ValueError(f"manual registration refused (releasectl exit={result.returncode})")
    target = registered_factory()
    return {"id": FACTORY_ID, "fromVersion": old_version, "toVersion": version,
            "file": rel(PROJECT_DIR / target["file"]), "sha256": digest,
            "bytes": artifact.stat().st_size}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default=str(DEFAULT_PRESET))
    parser.add_argument("--version", help="override preset version")
    parser.add_argument("--build", action="store_true", help="run the full build")
    parser.add_argument("--apply", action="store_true", help="copy binpkg and update manual-assets")
    parser.add_argument("--confirm", action="store_true", help="confirm --apply writes")
    parser.add_argument("--allow-dirty", action="store_true", help="allow build from a dirty tree")
    parser.add_argument("--json", action="store_true", help="print machine-readable result")
    args = parser.parse_args(argv)

    try:
        if args.apply and not args.confirm:
            raise ValueError("--apply requires --confirm")
        if args.apply and not args.build:
            raise ValueError("--apply requires --build")
        preset_path = Path(args.preset).resolve()
        preset = load_json(preset_path)
        validation = validate_preset(preset)
        version = args.version or preset["version"]
        version_tuple(version)
        current = registered_factory()
        if version_tuple(version) < version_tuple(str(current["version"])):
            raise ValueError("new factory version must not be lower than the registered version")
        switches = {key: str(value) for key, value in preset["switches"].items()}
        # Save the resolved version alongside the candidate rather than
        # referring back to a mutable preset file during release verification.
        preset = {**preset, "version": version}
        snapshot_bytes = (json.dumps(preset, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        output = f"{Path(preset['buildOutput']).parent.as_posix()}/fvRUN"
        command_args = build_command(preset, output)
        plan = {
            "ok": True,
            "dryRun": not args.build,
            "preset": rel(preset_path),
            "presetSha256": hashlib.sha256(snapshot_bytes).hexdigest(),
            "project": PROJECT,
            "version": version,
            "board": preset["board"],
            "variant": preset["variant"],
            "modem": preset["modem"],
            "modemPkg": preset["modemPkg"],
            "hwV02": preset["hwV02"],
            "buildMode": preset["buildMode"],
            "layout": preset["layout"],
            "defaultHome": preset["defaultHome"],
            "menuOrder": preset["menuOrder"],
            "switches": switches,
            "buildOverrides": build_overrides(preset),
            "recordCardMaxSeconds": preset["recordCardMaxSeconds"],
            "bootMarker": preset["bootMarker"],
            "bootSplash": preset["bootSplash"],
            "bootSplashMarker": preset["bootSplashMarker"],
            "icons": validation["iconRecords"],
            "buildCommand": command_display(command_args),
            "storeDoc": validation["storeDoc"],
            "manualAssets": rel(MANUAL_ASSETS),
            "git": git_info(),
        }
        if not args.build:
            plan["toolchain"] = toolchain_info(probe=False)
            if args.json:
                print(json.dumps(plan, ensure_ascii=False, indent=2))
            else:
                print(f"DRY-RUN: {preset['id']} v{version}")
                print(f"  preset: {rel(preset_path)}")
                print(f"  features: {' -> '.join(preset['menuOrder'])}")
                print(f"  icons: {len(preset['icons'])}")
                print(f"  build: {plan['buildCommand']}")
            return 0
        if plan["git"]["dirty"] and not args.allow_dirty:
            raise ValueError(
                f"source tree is dirty ({plan['git']['statusEntries']} entries); "
                "commit or pass --allow-dirty")
        if args.apply and (plan["git"]["dirty"] or not plan["git"]["commit"]):
            raise ValueError("a factory package can only be registered from a clean Git revision")
        output, record_dir = reserve_build_paths(preset, ROOT)
        command_args = build_command(preset, output)
        plan["buildCommand"] = command_display(command_args)
        snapshot = record_dir / DEFAULT_PRESET.name
        snapshot.write_bytes(snapshot_bytes)
        log_path = record_dir / "build-v02.log"
        print(f"starting {preset['id']} v{version} full build; log: {rel(log_path)}",
              file=sys.stderr, flush=True)
        returncode, elapsed, started_at, finished_at = run_build(preset, command_args, log_path)
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        parsed = parse_build_log(log_text)
        artifact = ROOT / "rules" / output / f"{PROJECT}_{preset['modem']}_01.binpkg"
        source_unchanged = git_info() == plan["git"]
        artifact_size = artifact.stat().st_size if artifact.is_file() else 0
        build_info = {
            **plan,
            "dryRun": False,
            "presetSnapshot": rel(snapshot),
            "sourceUnchanged": source_unchanged,
            "toolchain": toolchain_info(),
            "build": {
                "exitCode": returncode,
                "elapsedSeconds": round(elapsed, 3),
                "log": rel(log_path),
                "logBytes": log_path.stat().st_size if log_path.is_file() else 0,
                "logSha256": sha256_file(log_path) if log_path.is_file() else None,
                "startedAt": started_at,
                "finishedAt": finished_at,
                **parsed,
            },
            "artifact": {
                "path": rel(artifact),
                "exists": artifact.is_file(),
                "bytes": artifact_size,
                "sha256": sha256_file(artifact) if artifact_size else None,
            },
            "manualAssetUpdate": None,
        }
        if (returncode != 0 or not parsed["buildEnd"] or not artifact_size
                or parsed["flashBytes"] is None or parsed["ramBytes"] is None or not source_unchanged):
            build_info["ok"] = False
            build_info["error"] = (
                f"factory build failed (exit {returncode}, Build end={parsed['buildEnd']}, "
                f"artifact bytes={artifact_size}, link report="
                f"{parsed['flashBytes'] is not None and parsed['ramBytes'] is not None}, "
                f"source unchanged={source_unchanged})")
            write_json(record_dir / "build-info.json", build_info)
            print(build_info["error"], file=sys.stderr)
            print(json.dumps(build_info, ensure_ascii=False, indent=2) if args.json else "")
            return 1
        try:
            checks = verify_build_outputs(preset, artifact, parsed["flashBytes"])
            if checks["binpkgSha256"] != build_info["artifact"]["sha256"]:
                raise ValueError("factory package changed during verification")
            if git_info() != plan["git"]:
                build_info["sourceUnchanged"] = False
                raise ValueError("factory source changed during package verification")
            build_info["artifactChecks"] = checks
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            build_info["ok"] = False
            build_info["error"] = str(exc)
            write_json(record_dir / "build-info.json", build_info)
            print(f"FAIL: {exc}", file=sys.stderr)
            if args.json:
                print(json.dumps(build_info, ensure_ascii=False, indent=2))
            return 1
        write_json(record_dir / "build-info.json", build_info)
        if args.apply:
            build_info["manualAssetUpdate"] = update_manual_asset(
                preset, artifact, version, build_info["artifact"]["sha256"])
            write_json(record_dir / "build-info.json", build_info)
        if args.json:
            print(json.dumps(build_info, ensure_ascii=False, indent=2))
        else:
            print(f"OK: built {preset['id']} v{version} in {elapsed:.1f}s")
            print(f"  artifact: {build_info['artifact']['path']} ({build_info['artifact']['bytes']} B)")
            print(f"  sha256: {build_info['artifact']['sha256']}")
            print(f"  build-info: {rel(record_dir / 'build-info.json')}")
            if args.apply:
                update = build_info["manualAssetUpdate"]
                print(f"  manual-assets: {update['id']} {update['fromVersion']} -> {update['toVersion']}")
        return 0
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2


def command_display(args: list[str]) -> str:
    entry = "build.bat" if sys.platform.startswith("win") else "make"
    return " ".join((entry, "all", *args))


if __name__ == "__main__":
    raise SystemExit(main())
