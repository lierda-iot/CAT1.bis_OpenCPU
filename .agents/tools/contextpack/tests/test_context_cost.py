#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behavior tests for the context tools: sliced reader (ctx.py) and budget gate.

Two promises are tested:
  1. `ctx.py` can answer a section question without the caller reading the pack,
     and `demo <name>` still recovers the per-demo file list the pack no longer
     stores (no information was lost, only its default cost).
  2. `context_cost.py` stays green on the real repo and reports a consistent
     shape: an always-set plus one entry per declared task class.

Run with: python .agents/tools/contextpack/tests/test_context_cost.py
"""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import context_cost
import ctx


def run(main, argv):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(argv)
    return code, buffer.getvalue()


class CtxTests(unittest.TestCase):
    def test_map_lists_sections_with_sizes(self):
        code, out = run(ctx.main, [])
        self.assertEqual(code, 0)
        self.assertIn("docs/AI_CONTEXT.json", out)
        self.assertIn("board", out)
        self.assertIn("lsdk-ai-context/", out)

    def test_section_is_valid_json(self):
        for section in ("board", "platform", "build", "demos", "skills"):
            code, out = run(ctx.main, [section])
            self.assertEqual(code, 0, section)
            data = json.loads(out)
            self.assertTrue(data, section)

    def test_unknown_section_fails(self):
        code, _ = run(ctx.main, ["nope"])
        self.assertEqual(code, 1)

    def test_demo_expands_the_trimmed_file_list(self):
        code, out = run(ctx.main, ["demo", "demo_atcmd"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertTrue(data["c_files"])
        self.assertTrue(all(f.endswith(".c") for f in data["c_files"]))

    def test_switch_tables_have_their_own_block(self):
        """40-odd switch states must not ride along with the build modes."""
        pack = json.loads(ctx.PACK.read_text(encoding="utf-8"))
        board = pack["always_inject"]["board"]
        self.assertNotIn("hw_demo_switches", board["build"])
        self.assertNotIn("app_switches", board["build"])
        self.assertTrue(board["switches"]["hw_demo"])
        code, out = run(ctx.main, ["switches"])
        self.assertEqual(code, 0)
        self.assertIn("hw_demo", json.loads(out))

    def test_unknown_demo_fails(self):
        code, _ = run(ctx.main, ["demo", "demo_not_real"])
        self.assertEqual(code, 1)

    def test_catalog_is_on_demand_and_reads_generated_file(self):
        code, out = run(ctx.main, ["catalog", "--brief"])
        self.assertEqual(code, 0)
        self.assertIn("quiz", out)
        code, out = run(ctx.main, ["catalog", "--id", "quiz"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["id"], "quiz")
        code, _ = run(ctx.main, ["catalog", "--id", "no-such-block"])
        self.assertEqual(code, 1)

    def test_synthetic_pack_is_used_through_the_patch_point(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "AI_CONTEXT.json"
            pack.write_text(json.dumps({"schema_version": "lsdk-ai-context/9",
                                        "always_inject": {"board": {"identity": {"board": "X"}}}}),
                            encoding="utf-8")
            original = ctx.PACK
            ctx.PACK = pack
            try:
                code, out = run(ctx.main, [])
                self.assertEqual(code, 0)
                self.assertIn("lsdk-ai-context/9", out)
                code, out = run(ctx.main, ["identity"])
                self.assertEqual(json.loads(out), {"board": "X"})
            finally:
                ctx.PACK = original


class CostTests(unittest.TestCase):
    def test_gate_passes_on_this_repo(self):
        code, out = run(context_cost.main, [])
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_always_set_fits_its_budget(self):
        code, out = run(context_cost.main, ["--json"])
        data = json.loads(out)
        always = data["always"]
        self.assertLessEqual(always["bytes"], context_cost.ALWAYS_FAIL_KB * 1024)
        self.assertNotEqual(always["status"], "FAIL")

    def test_every_capped_block_is_reported(self):
        """A block that has a cap must show up in --json, or the cap is decorative."""
        _, out = run(context_cost.main, ["--json"])
        data = json.loads(out)
        reported = {b["path"] for b in data["blocks"]}
        self.assertEqual(set(context_cost.BLOCK_CAPS), reported)
        for blk in data["blocks"]:
            self.assertNotIn(blk["status"], ("FAIL", "MISSING"), blk["path"])

    def test_block_caps_are_ordered(self):
        for dotted, (warn, fail) in context_cost.BLOCK_CAPS.items():
            self.assertLess(warn, fail, dotted)
            self.assertGreater(warn, 0, dotted)

    def test_growing_the_demos_block_trips_its_own_cap(self):
        """The point of per-block caps: name the block that grew, not the sum."""
        demos = {"count": 400,
                 "demos": [{"name": "demo_%03d" % i, "switch": "HWDEMO_X%d_EN" % i,
                            "c_files": ["demo/src/demo_%03d/demo_%03d.c" % (i, i)]}
                           for i in range(400)]}
        pack = {"schema_version": "lsdk-ai-context/3",
                "always_inject": {"platform": {}, "board": {"identity": {}, "build": {},
                                                            "switches": {}, "board_constraints": []}},
                "on_demand_index": {"commands": {}, "demos": demos}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "AI_CONTEXT.json"
            path.write_text(json.dumps(pack), encoding="utf-8")
            original = context_cost.PACK
            context_cost.PACK = path
            try:
                code, out = run(context_cost.main, [])
                self.assertEqual(code, 1)
                self.assertIn("on_demand_index.demos", out)
                self.assertIn("块超限", out)
            finally:
                context_cost.PACK = original

    def test_every_declared_class_is_reported(self):
        code, out = run(context_cost.main, ["--json"])
        data = json.loads(out)
        self.assertEqual(set(data["classes"]), set(context_cost.CLASSES))
        for name, node in data["classes"].items():
            self.assertGreater(node["bytes"], 0, name)
            self.assertIn(node["status"], ("OK", "WARN", "FAIL"), name)

    def test_switch_tables_are_not_charged_to_every_task(self):
        """Reading a build mode must not drag in the switch tables.

        This is the whole point of the split: `build` is in the always set,
        `switches` is on demand, and no class pays for it by default.
        """
        code, out = run(context_cost.main, ["--json"])
        data = json.loads(out)
        labels = [label for node in [data["always"]] + list(data["classes"].values())
                  for label, _size in node["items"]]
        self.assertTrue(any("board.build" in label for label in labels))
        self.assertFalse(any("board.switches" in label for label in labels))

    def test_no_task_class_is_over_the_fail_budget(self):
        code, out = run(context_cost.main, ["--json"])
        data = json.loads(out)
        for name, node in data["classes"].items():
            self.assertLessEqual(node["bytes"], context_cost.FAIL_KB * 1024, name)

    def test_explain_ranks_the_contributors(self):
        code, out = run(context_cost.main, ["--explain", "product"])
        self.assertEqual(code, 0, out)
        self.assertIn("AGENTS.md", out)
        self.assertIn("lsdk-idea", out)

    def test_unknown_class_in_explain_fails(self):
        code, _ = run(context_cost.main, ["--explain", "nope"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
