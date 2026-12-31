"""Host regressions for page artifact resolution."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT / "sim" / "tools"))

import judge
import page_artifacts


class RepositoryPageTests(unittest.TestCase):
    def test_migrated_pages_resolve_to_existing_app_directories(self):
        for page in ("boot_splash",):
            with self.subTest(page=page):
                expected = PROJECT / "app" / "src" / ("app_" + page)
                self.assertEqual(expected, page_artifacts.demo_dir_of(page))
                self.assertEqual(expected / "artifacts" / "sim",
                                 page_artifacts.page_dir(page))


class ArtifactDirectoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "examples" / "project"
        self.demo_src = self.project / "demo" / "src"
        self.app_src = self.project / "app" / "src"
        self.demo_src.mkdir(parents=True)
        self.app_src.mkdir(parents=True)
        self.directories = {
            "boot_splash": self.app_src / "app_boot_splash",
            "pomodoro": self.app_src / "app_pomodoro",
            "battery_ui": self.demo_src / "demo_battery",
            "time": self.project / "ui" / "watch_earth_2015",
        }
        for directory in self.directories.values():
            directory.mkdir(parents=True)
        self.legacy = self.demo_src / "demo_legacy"
        self.legacy.mkdir()
        self.addCleanup(patch.stopall)
        patch.multiple(page_artifacts, PROJECT=self.project, DEMO_SRC=self.demo_src,
                       APP_SRC=self.app_src, PAGE_DIRS=self.directories).start()

    def frame(self, directory):
        sim_dir = directory / "artifacts" / "sim"
        sim_dir.mkdir(parents=True)
        judge._write_ppm(sim_dir / "idle.ppm", 360, 360,
                         lambda x, y: b"\xff\xff\xff"
                         if 170 <= x < 190 and 170 <= y < 190 else b"\x00\x00\x00")
        return sim_dir

    def run_judge(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            return judge.main(list(argv))

    def test_judge_page_uses_app_artifacts_and_report_rules(self):
        sim_dir = self.frame(self.directories["pomodoro"])
        (sim_dir / "report.json").write_text(
            json.dumps({"rules": {"track_contrast_min": 22}}), encoding="utf-8")
        self.assertEqual(1, self.run_judge("--page", "pomodoro"))
        verdict = json.loads((sim_dir / "judge.json").read_text(encoding="utf-8"))
        self.assertEqual("app_pomodoro", verdict["page"])
        self.assertEqual(["idle"], [state["state"] for state in verdict["states"]])
        failed = [item["rule"] for item in verdict["items"] if item["status"] == "fail"]
        self.assertEqual(["track_contrast"], failed)

    def test_all_covers_mapped_apps_aliases_ui_and_unregistered_demos_once(self):
        sim_dirs = [self.frame(directory) for directory in self.directories.values()]
        sim_dirs.append(self.frame(self.legacy))
        self.assertEqual(sorted([*self.directories, "legacy"]),
                         page_artifacts.pages_with_artifacts())
        self.assertEqual(0, self.run_judge("--all"))
        for sim_dir in sim_dirs:
            self.assertTrue((sim_dir / "judge.json").is_file(), sim_dir)

    def test_legacy_judge_page_argument_still_resolves(self):
        self.frame(self.legacy)
        verdict = judge.judge_page("demo_legacy", {}, "no")
        self.assertEqual("demo_legacy", verdict["page"])
        self.assertTrue(verdict["ok"])

    def test_empty_and_missing_pages_keep_no_artifacts_exit_code(self):
        self.assertEqual([], page_artifacts.pages_with_artifacts())
        self.assertEqual(2, self.run_judge("--all"))
        self.assertEqual(2, self.run_judge("--page", "missing"))

    def test_not_applicable_skips_migrated_pages_including_boot_splash(self):
        with patch.object(page_artifacts, "stage_device") as stage:
            count = page_artifacts.write_not_applicable(self.directories)
        self.assertEqual(1, count)
        self.assertTrue((self.legacy / "artifacts" / "NOT-APPLICABLE.txt").is_file())
        for directory in self.directories.values():
            self.assertFalse((directory / "artifacts" / "NOT-APPLICABLE.txt").exists())
        self.assertEqual(1, stage.call_count)

if __name__ == "__main__":
    unittest.main()
