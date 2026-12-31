#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the delivery-archive tool.

The archive pages are what someone reads a year later, so the parts that could
rot silently are pinned here: the template actually has the six sections a page
needs, `--new` fills every placeholder (a leftover `{title}` in a delivered page
is the kind of thing nobody notices), and the template directory never shows up
as an app in the index.

Run with: python .agents/tools/product/tests/test_archive.py
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import archive  # noqa: E402


class TemplateTests(unittest.TestCase):
    def test_template_has_every_section(self):
        text = archive.template_text()
        for name in archive.SECTIONS:
            self.assertIn("## " + name, text, "template lost the %s section" % name)

    def test_template_has_a_meta_block(self):
        text = archive.template_text()
        self.assertIn(archive.META_BEGIN, text)
        meta = archive.parse_meta(text)
        for key in ("slug", "title", "date", "branch", "acceptance", "shot"):
            self.assertIn(key, meta)

    def test_template_only_uses_placeholders_that_are_filled(self):
        text = archive.template_text()
        self.assertEqual({"{title}", "{slug}", "{date}", "{branch}"},
                         set(__import__("re").findall(r"\{[a-z]+\}", text)))

    def test_template_is_not_an_app(self):
        slugs = [slug for slug, _page, _meta, _text in archive.app_pages()]
        self.assertNotIn("_TEMPLATE", slugs)


class NewPageTests(unittest.TestCase):
    """`--new` against a throwaway apps directory, never the real one."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="archive-test-")
        apps = Path(self.tmp) / "apps"
        (apps / "_TEMPLATE").mkdir(parents=True)
        shutil.copyfile(archive.TEMPLATE_PATH, apps / "_TEMPLATE" / "README.md")
        index = apps / "README.md"
        index.write_text("# 作品档案\n\n" + archive.INDEX_BEGIN + "\n" + archive.INDEX_END + "\n",
                         encoding="utf-8")
        self.saved = (archive.APPS, archive.INDEX, archive.TEMPLATE_PATH)
        archive.APPS, archive.INDEX = apps, index
        archive.TEMPLATE_PATH = apps / "_TEMPLATE" / "README.md"
        self.apps = apps

    def tearDown(self):
        archive.APPS, archive.INDEX, archive.TEMPLATE_PATH = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_new_fills_every_placeholder(self):
        self.assertEqual(0, archive.new("demo-app", "演示应用", date="2026-11-25"))
        body = (self.apps / "demo-app" / "README.md").read_text(encoding="utf-8")
        self.assertIn("# 演示应用", body)
        self.assertIn("slug: demo-app", body)
        self.assertIn("title: 演示应用", body)
        self.assertIn("date: 2026-11-25", body)
        self.assertNotIn("{", body, "a placeholder survived into the delivered page")

    def test_new_refuses_an_existing_slug(self):
        archive.new("demo-app", "演示应用", date="2026-11-25")
        self.assertEqual(3, archive.new("demo-app", "别的名字", date="2026-11-25"))

    def test_new_refuses_a_bad_slug(self):
        with self.assertRaises(archive.ArchiveError):
            archive.new("Demo App", "演示应用")

    def test_new_updates_the_index(self):
        archive.new("demo-app", "演示应用", date="2026-11-25")
        index = archive.INDEX.read_text(encoding="utf-8")
        self.assertIn("[演示应用](demo-app/README.md)", index)


if __name__ == "__main__":
    unittest.main(verbosity=2)
