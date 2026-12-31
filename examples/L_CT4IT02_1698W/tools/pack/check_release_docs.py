#!/usr/bin/env python3
"""Check release-facing docs against the factory V02 preset and publish metadata.

This is a read-only release preflight. It never rewrites documents or package
metadata. A newer factory preset version may be a candidate while the previous
published package stays pinned; that state is reported as INFO, not as an error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path


PACK_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACK_DIR.parents[1]

PUBLIC_MENU_ORDER = (
    "表盘 → 吧唧 → 录音卡 → 体感 → 计算器 → 定位 → MP3 → 番茄钟 → 每日一问 → "
    "俄罗斯方块 → 小智 → Explore → Miss"
)
STALE_STORE_TEXTS = ("12 帧", "12帧", "设置按钮")


def _read(path: Path, errors: list[str], label: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        errors.append(f"{label}: cannot read {path}: {exc}")
        return ""


def _load_json(path: Path, errors: list[str], label: str) -> dict:
    text = _read(path, errors, label)
    if not text:
        return {}
    try:
        value = json.loads(text)
    except ValueError as exc:
        errors.append(f"{label}: invalid JSON: {exc}")
        return {}
    if not isinstance(value, dict):
        errors.append(f"{label}: top-level value must be an object")
        return {}
    return value


def _version_tuple(value: str) -> tuple[int, int, int]:
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise ValueError(value)
    return tuple(int(part) for part in value.split("."))


def _rows_by_id(rows: object) -> dict[str, dict]:
    if not isinstance(rows, list):
        return {}
    return {
        str(row["id"]): row
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }


def check_project(project_dir: Path) -> tuple[list[str], list[str]]:
    """Return (errors, info) for one project tree."""
    errors: list[str] = []
    notes: list[str] = []
    project_dir = Path(project_dir)
    pack_dir = project_dir / "tools" / "pack"

    preset = _load_json(pack_dir / "factory-v02.json", errors, "factory-v02.json")
    version = str(preset.get("version", ""))
    try:
        _version_tuple(version)
    except ValueError:
        errors.append(f"factory-v02.json: invalid version {version!r}")
        version = ""

    switches = preset.get("switches")
    if not isinstance(switches, dict):
        errors.append("factory-v02.json: switches must be an object")
        switches = {}
    if switches.get("APP_BOARD_MAP_SETTINGS_ICON_EN") != "n":
        errors.append(
            "factory-v02.json: APP_BOARD_MAP_SETTINGS_ICON_EN must default to n"
        )

    boot = preset.get("bootSplash")
    if not isinstance(boot, dict):
        errors.append("factory-v02.json: bootSplash must be an object")
        boot = {}
    try:
        frames = int(boot["frames"])
        duration_ms = int(boot["durationMs"])
        asset_bytes = int(boot["assetBytes"])
    except (KeyError, TypeError, ValueError):
        frames = duration_ms = asset_bytes = None
        errors.append("factory-v02.json: bootSplash must provide frames/durationMs/assetBytes")

    changelog = _read(project_dir / "changelog.md", errors, "changelog.md")
    entries = {
        match.group(1): match.group(2)
        for match in re.finditer(
            r"^## \[([^\]]+)\] - (\d{4}-\d{2}-\d{2})\s*$", changelog, re.M
        )
    }
    if version and version not in entries:
        errors.append(f"changelog.md: missing release entry [{version}] - YYYY-MM-DD")
    if version in entries:
        try:
            datetime.strptime(entries[version], "%Y-%m-%d")
        except ValueError:
            errors.append(f"changelog.md: invalid date for {version}: {entries[version]}")

    readme = _read(project_dir / "app" / "README.md", errors, "app/README.md")
    compact_readme = re.sub(r"\s+", "", readme)
    compact_order = re.sub(r"\s+", "", PUBLIC_MENU_ORDER)
    if compact_order not in compact_readme:
        errors.append("app/README.md: public menu order does not match app_menu.c")
    if "口袋示例" in readme:
        errors.append("app/README.md: still lists the removed 口袋示例 entry")
    if "APP_BOARD_MAP_SETTINGS_ICON_EN" not in readme:
        errors.append("app/README.md: missing APP_BOARD_MAP_SETTINGS_ICON_EN documentation")

    store = _read(project_dir / "docs" / "store" / "app.factory.md", errors,
                  "docs/store/app.factory.md")
    acceptance = _read(project_dir / "docs" / "factory-firmware-acceptance.md", errors,
                       "docs/factory-firmware-acceptance.md")
    for label, text in (
        ("docs/store/app.factory.md", store),
        ("docs/factory-firmware-acceptance.md", acceptance),
    ):
        if frames is not None and f"{frames} 帧" not in text:
            errors.append(f"{label}: boot animation frame count is not {frames} 帧")
        for stale in STALE_STORE_TEXTS:
            if stale in text:
                errors.append(f"{label}: contains stale wording {stale!r}")
    if duration_ms is not None and f"{duration_ms // 1000} 秒" not in store:
        errors.append("docs/store/app.factory.md: boot animation duration is stale")
    if asset_bytes is not None and f"{asset_bytes:,} B" not in acceptance:
        errors.append("docs/factory-firmware-acceptance.md: boot asset size is stale")
    if "PWR KEY" not in store:
        errors.append("docs/store/app.factory.md: Settings entry must be documented as PWR KEY")

    manual = _load_json(pack_dir / "manual-assets.json", errors, "manual-assets.json")
    lock = _load_json(pack_dir / "publish-lock.json", errors, "publish-lock.json")
    manual_factory = _rows_by_id(manual.get("apps")).get("app.factory")
    lock_factory = _rows_by_id(lock.get("published")).get("app.factory")
    if manual_factory is None:
        errors.append("manual-assets.json: missing app.factory entry")
    if lock_factory is None:
        errors.append("publish-lock.json: missing app.factory entry")
    if manual_factory is not None and lock_factory is not None:
        manual_version = str(manual_factory.get("version", ""))
        manual_sha = str(manual_factory.get("sha256", ""))
        lock_version = str(lock_factory.get("version", ""))
        lock_sha = str(lock_factory.get("binpkgSha256", ""))
        if (manual_version, manual_sha) != (lock_version, lock_sha):
            errors.append(
                "manual-assets.json and publish-lock.json disagree on app.factory "
                "version or binpkg SHA-256"
            )
        try:
            preset_key = _version_tuple(version)
            published_key = _version_tuple(manual_version)
        except ValueError:
            pass
        else:
            if preset_key < published_key:
                errors.append(
                    f"factory-v02.json version {version} is older than the published "
                    f"app.factory {manual_version}"
                )
            elif preset_key == published_key:
                artifact_rel = str(manual_factory.get("file", ""))
                artifact = project_dir / artifact_rel if artifact_rel else None
                if artifact is None or not artifact.is_file():
                    errors.append(
                        f"published app.factory {manual_version} is missing its package: "
                        f"{artifact_rel or '<empty file field>'}"
                    )
                else:
                    actual = hashlib.sha256(artifact.read_bytes()).hexdigest()
                    if actual != manual_sha:
                        errors.append(
                            f"published app.factory {manual_version} package SHA-256 "
                            "does not match manual-assets.json"
                        )
                notes.append(f"app.factory {manual_version} is registered as published")
            else:
                notes.append(
                    f"factory-v02.json {version} is a candidate; published app.factory "
                    f"{manual_version} remains pinned for rollback"
                )

    return errors, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=PROJECT_DIR,
                        help="L_CT4IT02_1698W project directory")
    parser.add_argument("--json", action="store_true",
                        help="print a machine-readable result")
    args = parser.parse_args(argv)
    errors, notes = check_project(args.project)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, "info": notes},
                         ensure_ascii=False, indent=2))
    else:
        for note in notes:
            print(f"INFO: {note}")
        for error in errors:
            print(f"ERROR: {error}")
        if errors:
            print(f"FAILED: {len(errors)} release-doc consistency error(s)")
        else:
            print("OK: release docs match factory-v02 preset and publish metadata")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
