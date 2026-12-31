#!/usr/bin/env python3
"""Unit tests for check_release_docs.py (no compiler, board, or network)."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    "check_release_docs", HERE / "check_release_docs.py"
)
check_release_docs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_release_docs)


def make_project(root: Path, **overrides) -> Path:
    project = root / "L_CT4IT02_1698W"
    pack = project / "tools" / "pack"
    (project / "app").mkdir(parents=True)
    (project / "docs" / "store").mkdir(parents=True)
    pack.mkdir(parents=True)
    preset = {
        "version": "1.0.3",
        "switches": {"APP_BOARD_MAP_SETTINGS_ICON_EN": "n"},
        "bootSplash": {"frames": 30, "durationMs": 3000, "assetBytes": 394837},
    }
    changelog = "# Changelog\n\n## [1.0.3] - 2026-12-31\n"
    readme = (
        "表盘 → 吧唧 → 录音卡 → 体感 → 计算器 → 定位 → MP3 → 番茄钟 → 每日一问 → "
        "俄罗斯方块 → 小智 → Explore → Miss\n"
        "APP_BOARD_MAP_SETTINGS_ICON_EN\n"
    )
    store = "上电先播放 30 帧 / 3 秒 Lierda 动画；Settings 从 PWR KEY 区块进入。\n"
    acceptance = "30 帧 / 3 秒 Lierda GIF（394,837 B）。\n"
    manual = {
        "apps": [{
            "id": "app.factory",
            "version": "1.0.2",
            "file": "artifacts/packages/app_factory_1.0.2.binpkg",
            "sha256": "a" * 64,
        }]
    }
    lock = {
        "published": [{
            "id": "app.factory",
            "version": "1.0.2",
            "binpkgSha256": "a" * 64,
        }]
    }
    preset.update(overrides.get("preset", {}))
    if "changelog" in overrides:
        changelog = overrides["changelog"]
    if "readme" in overrides:
        readme = overrides["readme"]
    if "store" in overrides:
        store = overrides["store"]
    if "acceptance" in overrides:
        acceptance = overrides["acceptance"]
    if "manual" in overrides:
        manual = overrides["manual"]
    if "lock" in overrides:
        lock = overrides["lock"]
    (pack / "factory-v02.json").write_text(
        json.dumps(preset, ensure_ascii=False), encoding="utf-8")
    (pack / "manual-assets.json").write_text(
        json.dumps(manual, ensure_ascii=False), encoding="utf-8")
    (pack / "publish-lock.json").write_text(
        json.dumps(lock, ensure_ascii=False), encoding="utf-8")
    (project / "changelog.md").write_text(changelog, encoding="utf-8")
    (project / "app" / "README.md").write_text(readme, encoding="utf-8")
    (project / "docs" / "store" / "app.factory.md").write_text(store, encoding="utf-8")
    (project / "docs" / "factory-firmware-acceptance.md").write_text(
        acceptance, encoding="utf-8")
    return project


class CheckReleaseDocsTests(unittest.TestCase):
    def test_candidate_with_published_pin_passes(self):
        with tempfile.TemporaryDirectory() as temp:
            project = make_project(Path(temp))
            errors, notes = check_release_docs.check_project(project)
            self.assertEqual([], errors)
            self.assertIn("candidate", "\n".join(notes))

    def test_stale_animation_wording_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            project = make_project(
                Path(temp),
                store="开机使用 12 帧动画；Settings 从设置按钮进入。\n",
            )
            errors, _ = check_release_docs.check_project(project)
            self.assertTrue(any("frame count" in error or "stale wording" in error
                                for error in errors), errors)

    def test_missing_changelog_version_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            project = make_project(
                Path(temp), changelog="# Changelog\n\n## [1.0.2] - 2026-12-31\n")
            errors, _ = check_release_docs.check_project(project)
            self.assertTrue(any("missing release entry" in error for error in errors),
                            errors)

    def test_stale_readme_menu_order_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            project = make_project(
                Path(temp),
                readme="表盘 → 吧唧 → 体感 → 口袋示例 → Explore\n"
                       "APP_BOARD_MAP_SETTINGS_ICON_EN\n",
            )
            errors, _ = check_release_docs.check_project(project)
            self.assertTrue(any("menu order" in error for error in errors), errors)
            self.assertTrue(any("口袋示例" in error for error in errors), errors)

    def test_manual_and_lock_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            project = make_project(Path(temp))
            manual_path = project / "tools" / "pack" / "manual-assets.json"
            manual = json.loads(manual_path.read_text(encoding="utf-8"))
            manual["apps"][0]["sha256"] = "b" * 64
            manual_path.write_text(json.dumps(manual), encoding="utf-8")
            errors, _ = check_release_docs.check_project(project)
            self.assertTrue(any("disagree" in error for error in errors), errors)

    def test_registered_version_requires_package(self):
        with tempfile.TemporaryDirectory() as temp:
            project = make_project(Path(temp))
            preset_path = project / "tools" / "pack" / "factory-v02.json"
            preset = json.loads(preset_path.read_text(encoding="utf-8"))
            preset["version"] = "1.0.2"
            preset_path.write_text(json.dumps(preset), encoding="utf-8")
            (project / "changelog.md").write_text(
                "# Changelog\n\n## [1.0.2] - 2026-12-31\n", encoding="utf-8")
            errors, _ = check_release_docs.check_project(project)
            self.assertTrue(any("missing its package" in error for error in errors),
                            errors)


if __name__ == "__main__":
    unittest.main()
