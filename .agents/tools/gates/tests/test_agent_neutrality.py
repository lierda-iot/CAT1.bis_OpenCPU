#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behavior tests for .agents/tools/gates/check_agent_neutrality.py.

The gate protects the shared path from acquiring DSH-only tools. Cases:
  * a clean synthetic tree passes;
  * a DSH tool name in a shared skill fails;
  * the DSH adapter itself may use those names;
  * a client list / discovery table row naming DeepSeek Harness is allowed;
  * history trees (docs/analysis, docs/internal/product-concepts) are out of scope.

Run with: python .agents/tools/gates/tests/test_agent_neutrality.py
"""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import check_agent_neutrality as gate  # noqa: E402


def make_repo(extra=None):
    files = {
        "AGENTS.md": "# rules\n",
        ".agents/README.md": "# skills\n",
        ".agents/AGENT_CONTRACT.md": "# contract\n",
        ".agents/AGENT_CONTRACT_AUTHORING.md": "# authoring\n",
        ".agents/skills/lsdk-foo/SKILL.md": "---\nname: lsdk-foo\n---\nbody\n",
        "docs/development/ai-guide.md": "# guide\n",
        "docs/product/README.md": "# product\n",
        "docs/product/capabilities.md": "# capabilities\n",
    }
    files.update(extra or {})
    return files


def write_repo(root, files):
    for rel, text in files.items():
        path = Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class NeutralityTests(unittest.TestCase):
    def scan(self, extra=None, rel=None):
        with tempfile.TemporaryDirectory() as tmp:
            files = make_repo()
            if rel:
                files[rel] = files.get(rel, "# start\n") + extra
            else:
                files.update(extra or {})
            write_repo(tmp, files)
            scanned, problems = gate.check(tmp)
            return scanned, problems

    def test_clean_tree_passes(self):
        scanned, problems = self.scan()
        self.assertEqual(problems, [])
        self.assertGreaterEqual(len(scanned), 4)

    def test_shared_skill_with_dsh_tool_fails(self):
        _scanned, problems = self.scan("lsdk_install --dryRun\n", rel=".agents/skills/lsdk-foo/SKILL.md")
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0][2], "dsh-tool")

    def test_dsh_dependency_word_fails(self):
        _scanned, problems = self.scan("Use DeepSeek Harness for this step.\n", rel="AGENTS.md")
        self.assertEqual(len(problems), 1)
        self.assertEqual(problems[0][2], "dsh-dependency")

    def test_adapter_is_excluded(self):
        _scanned, problems = self.scan(
            "---\nname: lsdk-dsh-vibe\n---\nlsdk_install x\n",
            rel=".agents/skills/lsdk-dsh-vibe/SKILL.md")
        self.assertEqual(problems, [])

    def test_client_list_is_allowed(self):
        line = ("Codex / Claude Code / Cursor / Copilot / Gemini CLI / Trae / "
                "Windsurf / Cline / Roo / DeepSeek Harness\n")
        _scanned, problems = self.scan(line, rel=".agents/AGENT_CONTRACT.md")
        self.assertEqual(problems, [])

    def test_client_table_row_is_allowed(self):
        line = "| DeepSeek Harness | `.dsh/skills/` | `AGENTS.md` |\n"
        _scanned, problems = self.scan(line, rel=".agents/AGENT_CONTRACT_AUTHORING.md")
        self.assertEqual(problems, [])

    def test_adapter_index_row_is_allowed(self):
        line = "| DSH 插件真机闭环 | [`lsdk-dsh-vibe`](skills/lsdk-dsh-vibe/SKILL.md) | v0.1 |\n"
        _scanned, problems = self.scan(line, rel=".agents/README.md")
        self.assertEqual(problems, [])

    def test_history_is_excluded(self):
        _scanned, problems = self.scan("lsdk_install x\n", rel="docs/internal/analysis/old.md")
        self.assertEqual(problems, [])

    def test_cli_json_reports_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = make_repo({"AGENTS.md": "lsdk_status action=ready\n"})
            write_repo(tmp, files)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = gate.main(["--root", tmp, "--json"])
            data = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(len(data["output"]["violations"]), 1)
        self.assertTrue(data["hint"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
