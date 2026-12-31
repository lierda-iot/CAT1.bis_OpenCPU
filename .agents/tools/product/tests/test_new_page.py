#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for .agents/tools/product/new_page.py.

The generator edits eight existing files by anchors.  If an anchor stops being
unique, the generator must refuse (never guess), and a second run must refuse to
overwrite the first.  These tests build a tiny fixture that mirrors only the
files the generator reads, so they do not touch the real tree.

Run with: python .agents/tools/product/tests/test_new_page.py
"""
import ast
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import new_page  # noqa: E402

ANCHOR_FILES = [
    "examples/L_CT4IT02_1698W/Makefile",
    "examples/L_CT4IT02_1698W/config",
    "examples/L_CT4IT02_1698W/demo/src/0demo_main.c",
    "examples/L_CT4IT02_1698W/tests/Makefile",
    "examples/L_CT4IT02_1698W/tests/autotest/l0/pages.py",
    "docs/product/capabilities.md",
    ".agents/tools/build/check_app_combo.py",
    "examples/L_CT4IT02_1698W/app/inc/app_features.h",
    "examples/L_CT4IT02_1698W/app/src/common/app_menu.c",
]


def make_fixture(tmp):
    for rel in ANCHOR_FILES:
        dst = Path(tmp) / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    return Path(tmp)


class NameTests(unittest.TestCase):
    def test_valid_names(self):
        for name in ("mypage", "my_page", "a1"):
            new_page.validate_name(name)

    def test_invalid_names(self):
        for name in ("Bad", "Bad-Name", "a", "_x", "x" * 30):
            with self.assertRaises(new_page.PageError, msg=name):
                new_page.validate_name(name)

    def test_reserved_and_abbreviation_rejected(self):
        for name in ("kv", "lcd", "scrsht", "ui_scrshot"):
            with self.assertRaises(new_page.PageError, msg=name):
                new_page.validate_name(name)


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lsdk-newpage-")
        self.root = make_fixture(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dry_run_writes_nothing(self):
        edits = new_page.generate(self.root, "mypage", "My Page", write=False, verify=False)
        self.assertTrue(edits)
        self.assertFalse((self.root / "examples/L_CT4IT02_1698W/demo/src/demo_mypage").exists())
        self.assertIn("examples/L_CT4IT02_1698W/Makefile", edits)

    def test_generate_writes_all_anchors(self):
        new_page.generate(self.root, "mypage", "My Page", write=True, verify=False)
        demo = self.root / "examples/L_CT4IT02_1698W/demo/src/demo_mypage"
        for rel in ("demo_mypage.c", "demo_mypage_core.c", "demo_mypage_core.h",
                    "test/Makefile", "test/test_demo_mypage_core.c",
                    "test/README.md", "docs/demo_mypage.md"):
            self.assertTrue((demo / rel).is_file(), rel)
        mk = (self.root / "examples/L_CT4IT02_1698W/Makefile").read_text(encoding="utf-8")
        self.assertIn("HWDEMO_MYPAGE_EN), y)", mk)
        self.assertIn("demo_mypage_core.o", mk)
        cfg = (self.root / "examples/L_CT4IT02_1698W/config").read_text(encoding="utf-8")
        self.assertIn("HWDEMO_MYPAGE_EN", cfg)
        main = (self.root / "examples/L_CT4IT02_1698W/demo/src/0demo_main.c").read_text(encoding="utf-8")
        self.assertIn('#ifdef HWDEMO_MYPAGE_EN\n'
                      '    demo_start_task("mypage", "liot_mypage_demo", 16 * 1024, '
                      'liot_mypage_demo_thread);\n#endif', main)
        tests = (self.root / "examples/L_CT4IT02_1698W/tests/Makefile").read_text(encoding="utf-8")
        self.assertIn("MODULE_MAP += mypage:demo/src/demo_mypage/test", tests)
        pages = (self.root / "examples/L_CT4IT02_1698W/tests/autotest/l0/pages.py").read_text(encoding="utf-8")
        self.assertIn("case_demo_mypage_switch_and_mount", pages)
        caps = (self.root / "docs/product/capabilities.md").read_text(encoding="utf-8")
        self.assertIn("`HWDEMO_MYPAGE_EN`", caps)
        combo = (self.root / ".agents/tools/build/check_app_combo.py").read_text(encoding="utf-8")
        self.assertIn('"HWDEMO_MYPAGE_EN": ("n", "both")', combo)

    def test_app_kind_writes_menu_and_features(self):
        new_page.generate(self.root, "myapp", "My App", write=True, verify=False, kind="app")
        app = self.root / "examples/L_CT4IT02_1698W/app/src/app_myapp"
        for rel in ("app_myapp.c", "app_myapp.h", "myapp_core.c", "myapp_core.h",
                    "myapp_ui.c", "myapp_ui.h", "test/Makefile",
                    "test/test_myapp_core.c", "test/README.md", "docs/myapp.md"):
            self.assertTrue((app / rel).is_file(), rel)
        feats = (self.root / "examples/L_CT4IT02_1698W/app/inc/app_features.h").read_text(encoding="utf-8")
        self.assertIn("#ifndef APP_MYAPP_EN", feats)
        self.assertIn(" + APP_MYAPP_EN + ", feats)
        menu = (self.root / "examples/L_CT4IT02_1698W/app/src/common/app_menu.c").read_text(encoding="utf-8")
        self.assertIn('#include "app_myapp/app_myapp.h"', menu)
        self.assertIn("app_myapp_desc,", menu)
        mk = (self.root / "examples/L_CT4IT02_1698W/Makefile").read_text(encoding="utf-8")
        self.assertIn("ifeq ($(APP_MYAPP_EN), y)", mk)
        self.assertIn("CFLAGS_DEFS += -DAPP_MYAPP_EN=", mk)
        combo = (self.root / ".agents/tools/build/check_app_combo.py").read_text(encoding="utf-8")
        self.assertIn('"APP_MYAPP_EN": ("n", "app")', combo)
        pages = (self.root / "examples/L_CT4IT02_1698W/tests/autotest/l0/pages.py").read_text(encoding="utf-8")
        self.assertIn("case_app_myapp_switch_and_mount", pages)
        caps = (self.root / "docs/product/capabilities.md").read_text(encoding="utf-8")
        self.assertIn("`APP_MYAPP_EN`", caps)

    def test_app_kind_refuses_existing_app_dir(self):
        new_page.generate(self.root, "myapp", "My App", write=True, verify=False, kind="app")
        with self.assertRaises(new_page.PageError):
            new_page.generate(self.root, "myapp", "My App", write=True, verify=False, kind="app")

    def test_second_run_refuses_to_overwrite(self):
        new_page.generate(self.root, "mypage", "My Page", write=True, verify=False)
        with self.assertRaises(new_page.PageError):
            new_page.generate(self.root, "mypage", "My Page", write=True, verify=False)

    def test_additional_apps_and_demos_preserve_existing_wiring(self):
        for slug, kind in (("pageone", "demo"), ("appone", "app"),
                           ("pagetwo", "demo"), ("apptwo", "app")):
            new_page.generate(self.root, slug, write=True, verify=False, kind=kind)
        project = self.root / "examples/L_CT4IT02_1698W"
        mk = (project / "Makefile").read_text(encoding="utf-8")
        combo = (self.root / ".agents/tools/build/check_app_combo.py").read_text(encoding="utf-8")
        main = (project / "demo/src/0demo_main.c").read_text(encoding="utf-8")
        menu = (project / "app/src/common/app_menu.c").read_text(encoding="utf-8")
        registry = ast.literal_eval(combo.split("SWITCHES = ", 1)[1].split("\n}", 1)[0] + "\n}")
        for name in ("PAGEONE", "PAGETWO"):
            switch = "HWDEMO_%s_EN" % name
            self.assertEqual(("n", "both"), registry[switch])
            self.assertIn('demo_start_task("%s", "liot_%s_demo"' % (name.lower(), name.lower()),
                          main)
        for name in ("APPONE", "APPTWO"):
            switch = "APP_%s_EN" % name
            self.assertEqual(("n", "app"), registry[switch])
            self.assertIn(" || %s || " % switch, menu)
            self.assertIn("app_%s_desc," % name.lower(), menu)
        exclusive_line = next(line for line in mk.splitlines()
                              if line.startswith("ifneq ($(filter y,$(HWDEMO_AUDIO_ES8375_EN)"))
        for switch in ("HWDEMO_PAGEONE_EN", "HWDEMO_PAGETWO_EN", "APP_APPONE_EN", "APP_APPTWO_EN"):
            self.assertIn("$(%s)" % switch, exclusive_line.split(",", 2)[1])
        self.assertIn("$(HWDEMO_SLEEP_EN)", mk)
        self.assertIn('demo_start_task("kv",', main)

    def test_broken_anchor_refuses_before_writing(self):
        mk = self.root / "examples/L_CT4IT02_1698W/Makefile"
        mk.write_text(mk.read_text(encoding="utf-8").replace(
            "# Shared UI primitives (ui: ui_tokens.h + ui_widgets.c).", "# moved"), encoding="utf-8")
        with self.assertRaises(new_page.PageError):
            new_page.generate(self.root, "mypage", "My Page", write=True, verify=False)
        self.assertFalse((self.root / "examples/L_CT4IT02_1698W/demo/src/demo_mypage").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
