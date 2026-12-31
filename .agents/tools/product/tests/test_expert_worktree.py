#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host-only tests for allowlisted writable expert worktree proposals."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

PRODUCT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT))
import expert_flow
import expert_worktree
import board_profiles


def _windows_path(drive, *parts):
    return drive + chr(58) + chr(92) + chr(92).join(parts)


class ExpertWorktreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        for relative in board_profiles.referenced_sources(expert_flow.ROOT):
            source = expert_flow.ROOT / relative
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        self._git(["init", "--quiet"])
        self._git(["config", "user.name", "fixture"])
        self._git(["config", "user.email", "fixture@example.invalid"])
        (self.root / ".gitignore").write_text("/out/\n", encoding="utf-8")
        source = self.root / "examples" / "demo" / "main.c"
        source.parent.mkdir(parents=True)
        source.write_text("int demo(void) { return 0; }\n", encoding="utf-8")
        self._git(["add", ".gitignore", "examples/demo/main.c"])
        self._git(["commit", "--quiet", "-m", "fixture"])

        expert_flow.start(self.root, "worktree-demo")
        expert_flow.select_board(self.root, "worktree-demo", "L_CT4IT02_1698W_V01")
        spec = self.root / "out" / "fixture" / "spec.md"
        spec.parent.mkdir(parents=True)
        spec.write_text("# Confirmed demo\n", encoding="utf-8")
        expert_flow.confirm_spec(self.root, "worktree-demo", spec)
        expert_flow.set_inputs(self.root, "worktree-demo", "code",
                               ["examples/demo/main.c"])
        expert_flow.record_phase(self.root, "worktree-demo", "build", "PASS", "firmware",
                                 build_id="fixture-build", build_kind="unknown")

    def _git(self, args):
        return subprocess.run(["git"] + list(args), cwd=self.root, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def _packet(self, role="firmware"):
        packet = expert_flow.dispatch_bundle(self.root, "worktree-demo", role)
        path = self.root / "out/expert/worktree-demo" / (role + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(packet), encoding="utf-8")
        return packet, path

    def test_command_is_fixed_to_local_ephemeral_workspace_write(self):
        argv = expert_worktree.command("codex", Path("isolated"))
        self.assertEqual(argv[:2], ["codex", "exec"])
        self.assertEqual(argv[2:4], ["--config", 'approval_policy="never"'])
        self.assertIn("workspace-write", argv)
        self.assertIn("--sandbox", argv)
        self.assertIn("--ephemeral", argv)
        self.assertIn("--no-subagents", argv)
        self.assertIn("--cd", argv)
        self.assertNotIn("--cloud", argv)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", argv)

    def test_worktree_checkout_enables_git_for_windows_long_paths(self):
        workspace = Path(_windows_path("D", "ew-fixture"))
        with mock.patch.object(expert_worktree, "_git",
                               return_value=SimpleNamespace(returncode=0)) as git:
            result = expert_worktree._add_worktree(self.root, workspace, "head")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(git.call_args.args[1], [
            "-c", "core.longpaths=true", "worktree", "add", "--detach",
            str(workspace), "head"])

    def test_dry_run_is_packet_bound_and_does_not_create_worktree(self):
        packet, path = self._packet()
        result = expert_worktree.run(self.root, path)
        self.assertEqual(result["status"], "NOT RUN")
        self.assertEqual(result["dispatch_id"], packet["dispatch_id"])
        self.assertFalse(result["automatic_apply"])
        self.assertFalse(result["automatic_phase_verdict"])
        self.assertFalse((self.root / result["receipt"]["path"]).parent.joinpath("workspace").exists())

    def test_firmware_proposal_is_exported_but_never_applied(self):
        _packet, path = self._packet()

        def runner(argv, prompt, _timeout, workspace):
            self.assertIn("workspace-write", argv)
            self.assertIn("temporary Git worktree", prompt)
            source = workspace / "examples/demo/main.c"
            source.write_text("int demo(void) { return 1; }\n", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="host checks passed")

        result = expert_worktree.run(self.root, path, execute=True, _runner=runner)
        self.assertEqual(result["status"], "PROPOSED", result)
        self.assertEqual(result["changed_paths"], ["examples/demo/main.c"])
        self.assertFalse(result["automatic_apply"])
        self.assertEqual((self.root / "examples/demo/main.c").read_text(encoding="utf-8"),
                         "int demo(void) { return 0; }\n")
        bundle = next(item for item in result["artifacts"] if item["role"] == "worktree-files")
        bundle_path = self.root / bundle["path"]
        with subprocess.Popen([sys.executable, "-B", "-c",
                               "import sys,zipfile; print(zipfile.ZipFile(sys.argv[1]).read('examples/demo/main.c').decode())",
                               str(bundle_path)], stdout=subprocess.PIPE, text=True) as child:
            content = child.communicate()[0]
        self.assertIn("return 1", content)
        self.assertEqual(expert_flow.load_state(self.root, "worktree-demo")["phases"]["build"]["build_id"],
                         "fixture-build")

    def test_testing_role_exports_allowlisted_ignored_checklist_outputs(self):
        _packet, path = self._packet("testing")

        def runner(_argv, _prompt, _timeout, workspace):
            state = expert_flow.status(workspace, "worktree-demo")
            self.assertTrue(state["spec"]["confirmed_at"])
            self.assertEqual(state["slug"], "worktree-demo")
            report = workspace / "out/expert/worktree-demo/checklists/ui.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text('{"checks": []}\n', encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="checklist prepared")

        result = expert_worktree.run(self.root, path, execute=True, _runner=runner)
        self.assertEqual(result["status"], "PROPOSED", result)
        self.assertTrue(result["run_context"]["sha256"])
        self.assertEqual(result["changed_paths"], ["out/expert/worktree-demo/checklists/ui.json"])
        bundle = next(item for item in result["artifacts"] if item["role"] == "worktree-files")
        self.assertEqual(bundle["size"], (self.root / bundle["path"]).stat().st_size)

    def test_testing_prompt_uses_output_only_export_without_state_transitions(self):
        packet, _path = self._packet("testing")
        prompt = expert_worktree._prompt(self.root, packet, Path("isolated"))
        self.assertIn("checklist-export", prompt)
        self.assertIn("override any earlier role-prompt instruction", prompt)
        self.assertIn("caller owns expert state", prompt)
        self.assertIn("--slug worktree-demo --out out/expert/worktree-demo/checklists/candidate.json", prompt)
        self.assertIn("Do not use native file-change approval tools", prompt)
        self.assertIn("Do not repeat status checks or attempt phase transitions", prompt)

    def test_firmware_prompt_keeps_state_transitions_with_the_caller(self):
        packet, _path = self._packet("firmware")
        prompt = expert_worktree._prompt(self.root, packet, Path("isolated"))
        self.assertIn("Output-only firmware proposal", prompt)
        self.assertIn("caller owns expert state", prompt)
        self.assertIn("Do not call set-inputs, record, confirm-spec, or dispatch", prompt)
        self.assertIn("out/expert/worktree-demo/reports/firmware-proposal.md", prompt)
        self.assertIn("Do not use native file-change or patch tools", prompt)
        self.assertIn("Do not flash, access serial ports, or perform device actions", prompt)

    def test_out_of_scope_changes_block_the_entire_proposal(self):
        _packet, path = self._packet()

        def runner(_argv, _prompt, _timeout, workspace):
            (workspace / "README.md").write_text("out of scope\n", encoding="utf-8")
            (workspace / "examples/demo/main.c").write_text("int demo(void) { return 1; }\n",
                                                              encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="finished")

        result = expert_worktree.run(self.root, path, execute=True, _runner=runner)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["rejected_paths"], ["README.md"])
        self.assertEqual(result["artifacts"], [])
        self.assertEqual((self.root / "examples/demo/main.c").read_text(encoding="utf-8"),
                         "int demo(void) { return 0; }\n")

    def test_dirty_snapshot_is_imported_and_preserved_but_agent_delta_is_allowlisted(self):
        _packet, path = self._packet()
        source = self.root / "examples/demo/main.c"
        source.write_text("int demo(void) { return 2; }\n", encoding="utf-8")
        (self.root / "local-uncommitted.txt").write_text("keep me\n", encoding="utf-8")

        def runner(_argv, _prompt, _timeout, workspace):
            self.assertEqual((workspace / "examples/demo/main.c").read_text(encoding="utf-8"),
                             "int demo(void) { return 2; }\n")
            self.assertEqual((workspace / "local-uncommitted.txt").read_text(encoding="utf-8"),
                             "keep me\n")
            (workspace / "examples/demo/main.c").write_text(
                "int demo(void) { return 3; }\n", encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="delta created")

        result = expert_worktree.run(
            self.root, path, execute=True, _runner=runner)
        self.assertEqual(result["status"], "PROPOSED", result)
        self.assertEqual(result["changed_paths"], ["examples/demo/main.c"])
        self.assertIn("source_snapshot", result)
        self.assertTrue(result["isolated_baseline_commit"])
        self.assertEqual(source.read_text(encoding="utf-8"), "int demo(void) { return 2; }\n")
        self.assertTrue((self.root / "local-uncommitted.txt").exists())
        patch = next(item for item in result["artifacts"] if item["role"] == "worktree-patch")
        patch_text = (self.root / patch["path"]).read_text(encoding="utf-8")
        self.assertIn("+int demo(void) { return 3; }", patch_text)
        self.assertIn("-int demo(void) { return 2; }", patch_text)
        self.assertNotIn("+int demo(void) { return 2; }", patch_text)

    def test_concurrent_shared_change_blocks_proposal_recovery(self):
        _packet, path = self._packet()

        def runner(_argv, _prompt, _timeout, workspace):
            (workspace / "examples/demo/main.c").write_text("isolated proposal\n", encoding="utf-8")
            (self.root / "examples/demo/main.c").write_text("concurrent shared change\n",
                                                             encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="done")

        result = expert_worktree.run(self.root, path, execute=True, _runner=runner)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("shared checkout changed", result["block_reason"])
        self.assertEqual(result["artifacts"], [])

    def test_timeout_retains_worktree_for_safe_recovery(self):
        _packet, path = self._packet()

        def timeout(_argv, _prompt, _timeout, _workspace):
            raise subprocess.TimeoutExpired("codex", 1, output=b"partial")

        result = expert_worktree.run(self.root, path, execute=True, _runner=timeout)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertTrue(result["workspace_retained"])
        listed = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=self.root,
                                stdout=subprocess.PIPE, check=True, text=True).stdout
        locations = [line.removeprefix("worktree ") for line in listed.splitlines()
                     if line.startswith("worktree ")]
        workspace = next(Path(value) for value in locations
                         if Path(value).name == result["workspace_id"])
        self.assertTrue(workspace.is_dir())
        removed = subprocess.run(["git", "worktree", "remove", "--force", str(workspace)],
                                 cwd=self.root, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, check=False)
        self.assertEqual(removed.returncode, 0)

    def test_reviewer_packet_is_not_accepted_by_writable_adapter(self):
        _packet, path = self._packet("reviewer")
        with self.assertRaisesRegex(expert_worktree.WorktreeError, "firmware/testing"):
            expert_worktree.run(self.root, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
