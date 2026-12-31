#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contract tests for the capabilities block in docs/AI_CONTEXT.json.

The block exists so an agent can answer "can this board do X" without reading a
12 KB Chinese page. That only works if the block is (a) present, (b) derived from
the authored table rather than hand-written, and (c) specific enough to act on -
an entry without a switch, a document or an L0 case is a rumour.

Run:
    python .agents/tools/contextpack/tests/test_context_capabilities.py
"""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parent))          # .agents/tools/contextpack
sys.path.insert(0, str(ROOT / ".agents" / "tools" / "build"))

import gen_context  # noqa: E402
import ctx as ctx_tool  # noqa: E402


def run_ctx(argv):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = ctx_tool.main(argv)
    return code, buffer.getvalue()


class TestCapabilitiesBlock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = json.loads(
            (ROOT / "docs" / "AI_CONTEXT.json").read_text(encoding="utf-8"))
        cls.block = cls.pack["on_demand_index"].get("capabilities")

    def test_block_is_present(self):
        self.assertIsNotNone(self.block, "the pack has no capabilities block")
        self.assertGreater(self.block["count"], 0)

    def test_count_matches_the_entries(self):
        self.assertEqual(self.block["count"], len(self.block["entries"]))

    def test_it_is_derived_not_written_by_hand(self):
        note = self.block.get("note", "")
        self.assertIn("derived", note)
        self.assertIn("docs/product/capabilities.md", self.block["sources"])

    def test_every_entry_can_be_acted_on(self):
        for entry in self.block["entries"]:
            self.assertTrue(entry["id"], entry)
            self.assertTrue(entry["what"], entry)
            self.assertIn(entry["grade"], ("积木", "单页", "完整产品"), entry)
            # A capability with neither a switch nor a document tells an agent
            # nothing about how to use it.
            self.assertTrue(entry["switches"] or entry["doc"] or
                            entry["id"] == "app-shell", entry)

    def test_demo_pointer_is_usable_by_ctx_demo(self):
        """Ids prefer the demo directory, which is what ctx.py demo takes.

        `demo` is omitted when it equals `id` (the id is derived from the
        directory), so resolve the directory from whichever field is present.
        """
        demos = [entry for entry in self.block["entries"]
                 if entry.get("demo") or entry["id"].startswith("demo_")]
        self.assertGreater(len(demos), 10)
        for entry in demos:
            demo = entry.get("demo") or entry["id"]
            self.assertTrue((ROOT / "examples" / "L_CT4IT02_1698W" / "demo"
                             / "src" / demo).is_dir(), entry)

    def test_ids_are_unique(self):
        ids = [entry["id"] for entry in self.block["entries"]]
        self.assertEqual(len(ids), len(set(ids)), "duplicate capability ids")

    def test_every_doc_pointer_resolves(self):
        # Pointers keep their authored base: most are relative to docs/product
        # (../../examples/...) and a few to docs/product itself (apps/...), so
        # resolve them from that page's directory, unchanged by compaction.
        page = ROOT / "docs" / "product"
        for entry in self.block["entries"]:
            target = entry.get("doc")
            if not target:
                continue
            self.assertTrue((page / target.split("#")[0]).resolve().exists(),
                            "%s: %s does not exist" % (entry["id"], target))

    def test_limits_block_is_present_and_derived(self):
        limits = self.pack["on_demand_index"].get("limits")
        self.assertIsNotNone(limits, "the pack has no limits block")
        self.assertGreater(limits["count"], 0)
        self.assertEqual(limits["count"], len(limits["limits"]))
        self.assertIn("docs/product/capabilities.md", limits["sources"])

    def test_every_limit_names_a_source_that_exists(self):
        limits = self.pack["on_demand_index"]["limits"]["limits"]
        for limit in limits:
            self.assertTrue(limit["what"], limit)
            self.assertTrue(limit["current"], limit)
            source = limit.get("source")
            self.assertTrue(source, "limit without evidence: %r" % limit)
            target = (ROOT / "docs" / "product" / source.split("#")[0]).resolve()
            self.assertTrue(target.is_file(), "%s -> %s" % (limit["id"], source))

    def test_ctx_unsupported_prints_only_the_limits(self):
        code, out = run_ctx(["capabilities", "--brief", "--unsupported"])
        self.assertEqual(code, 0)
        self.assertIn("limit-01", out)
        self.assertNotIn("pomodoro", out)
        self.assertIn("做不到", out)

    def test_the_shot_capability_is_findable(self):
        """The one capability this work is about: an agent has to see it."""
        found = [entry for entry in self.block["entries"]
                 if "screen_capture.md" in (entry.get("doc") or "")]
        self.assertEqual(len(found), 1, "screen capture is not in the table")
        entry = found[0]
        self.assertIn("LVGL_SCRSHOT_EN", entry["switches"])
        self.assertIn("l0_ui_scrshot_golden", entry["evidence"])
        self.assertEqual(entry["id"], "lvgl-scrshot")
        self.assertEqual(entry["grade"], "积木")

    def test_block_matches_a_fresh_scan(self):
        """Regenerating the block from the table has to give the same answer."""
        self.assertEqual(gen_context.scan_capabilities()["entries"],
                         self.block["entries"])


class TestCtxExposesIt(unittest.TestCase):
    def test_section_is_known(self):
        self.assertIn("capabilities", ctx_tool.SECTIONS)

    def test_section_reads_the_right_path(self):
        self.assertEqual(ctx_tool.SECTIONS["capabilities"],
                         ("on_demand_index", "capabilities"))

    def test_it_is_on_demand(self):
        """Capabilities are asked for, not carried: resident budget is precious."""
        self.assertNotIn("capabilities",
                         self.pack_keys_of("always_inject"))

    def pack_keys_of(self, section):
        pack = json.loads((ROOT / "docs" / "AI_CONTEXT.json").read_text(
            encoding="utf-8"))
        return pack[section]


if __name__ == "__main__":
    unittest.main(verbosity=2)
