#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host-only tests for the explicit read-only expert dispatch adapter."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

PRODUCT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT))
import expert_dispatch
import expert_flow
import board_profiles


def _windows_path(drive, *parts):
    return drive + chr(58) + chr(92) + chr(92).join(parts)


class ExpertDispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        for relative in board_profiles.referenced_sources(expert_flow.ROOT):
            source = expert_flow.ROOT / relative
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        expert_flow.start(self.root, "adapter-demo")
        expert_flow.select_board(self.root, "adapter-demo", "L_CT4IT02_1698W_V01")
        spec = self.root / "spec.md"
        spec.write_text("# Reviewer adapter fixture\n", encoding="utf-8")
        expert_flow.confirm_spec(self.root, "adapter-demo", spec)
        expert_flow.record_phase(self.root, "adapter-demo", "build", "PASS", "firmware",
                                 build_id="adapter-build", build_kind="unknown")
        self.packet = expert_flow.dispatch_bundle(self.root, "adapter-demo", "reviewer")
        self.packet_path = self.root / "out/expert/adapter-demo/reviewer.json"
        self.packet_path.parent.mkdir(parents=True, exist_ok=True)
        self.packet_path.write_text(json.dumps(self.packet), encoding="utf-8")

    def test_command_is_fixed_to_codex_read_only_ephemeral_without_subagents(self):
        argv = expert_dispatch.command("codex")
        self.assertEqual(argv[0:2], ["codex", "exec"])
        self.assertEqual(argv[2:4], ["--config", 'approval_policy="never"'])
        self.assertIn("read-only", argv)
        self.assertIn("--sandbox", argv)
        self.assertIn("--ephemeral", argv)
        self.assertIn("--no-subagents", argv)
        self.assertEqual(argv[-1], "-")
        self.assertNotIn("--cloud", argv)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", argv)

    def test_windows_codex_powershell_shim_is_resolved_and_invoked_without_shell(self):
        codex = _windows_path("C", "tools", "codex.ps1")
        powershell = _windows_path("C", "Windows", "powershell.exe")
        with mock.patch.object(expert_dispatch, "shutil") as shutil_mock, \
                mock.patch.object(expert_dispatch.os, "name", "nt"):
            shutil_mock.which.side_effect = [None, None, None, None, codex]
            self.assertEqual(expert_dispatch.find_codex(), codex)
        with mock.patch.object(expert_dispatch.os, "name", "nt"), \
                mock.patch.object(expert_dispatch.shutil, "which", return_value=powershell), \
                mock.patch.object(expert_dispatch.subprocess, "Popen") as process:
            child = process.return_value
            child.communicate.return_value = ("done", None)
            child.returncode = 0
            argv = expert_dispatch.command(codex)
            result = expert_dispatch._invoke(argv, "prompt", 5, Path("."))
            actual = process.call_args.args[0]
            self.assertEqual(actual[:4], [powershell, "-NoProfile", "-File", codex])
            self.assertFalse(process.call_args.kwargs["shell"])
            self.assertEqual(result.stdout, "done")

    def test_windows_powershell_timeout_kills_the_complete_child_tree(self):
        class TimedProcess:
            pid = 4242
            returncode = 1

            def __init__(self):
                self.communicate_calls = 0
                self.killed = False

            def communicate(self, input=None, timeout=None):
                self.communicate_calls += 1
                if self.communicate_calls == 1:
                    raise expert_dispatch.subprocess.TimeoutExpired("codex", timeout,
                                                                    output="partial")
                return "reaped child tree", None

            def kill(self):
                self.killed = True

        child = TimedProcess()
        with mock.patch.object(expert_dispatch.os, "name", "nt"), \
                mock.patch.object(expert_dispatch.shutil, "which", return_value="powershell.exe"), \
                mock.patch.object(expert_dispatch.subprocess, "Popen", return_value=child), \
                mock.patch.object(expert_dispatch.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=0, stdout="SUCCESS")) as taskkill:
            with self.assertRaises(expert_dispatch.subprocess.TimeoutExpired) as raised:
                expert_dispatch._invoke([_windows_path("C", "tools", "codex.ps1"), "exec"],
                                        "prompt", 1, Path("."))
        self.assertEqual(taskkill.call_args.args[0], ["taskkill.exe", "/PID", "4242", "/T", "/F"])
        self.assertIn("reaped child tree", raised.exception.output)
        self.assertFalse(child.killed)

    def test_windows_cmd_timeout_kills_the_complete_child_tree(self):
        class TimedProcess:
            pid = 4343
            returncode = 1

            def __init__(self):
                self.calls = 0

            def communicate(self, input=None, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    raise expert_dispatch.subprocess.TimeoutExpired("codex", timeout,
                                                                    output=b"partial")
                return "child process tree stopped", None

            def kill(self):
                raise AssertionError("taskkill should already reap the full tree")

        child = TimedProcess()
        with mock.patch.object(expert_dispatch.os, "name", "nt"), \
                mock.patch.object(expert_dispatch.subprocess, "Popen", return_value=child) as popen, \
                mock.patch.object(expert_dispatch.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=0, stdout="SUCCESS")) as taskkill:
            with self.assertRaises(expert_dispatch.subprocess.TimeoutExpired) as raised:
                expert_dispatch._invoke([_windows_path("C", "tools", "codex.cmd"), "exec"],
                                        "prompt", 1, Path("."))
        self.assertTrue(popen.call_args.kwargs["shell"])
        self.assertEqual(taskkill.call_args.args[0], ["taskkill.exe", "/PID", "4343", "/T", "/F"])
        self.assertIn("child process tree stopped", raised.exception.output)

    def test_windows_timeout_decodes_partial_bytes_if_tree_cleanup_fails(self):
        class TimedProcess:
            pid = 4444
            returncode = 1

            def __init__(self):
                self.calls = 0

            def communicate(self, input=None, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    raise expert_dispatch.subprocess.TimeoutExpired("codex", timeout,
                                                                    output=b"partial bytes")
                return "", None

            def kill(self):
                pass

        child = TimedProcess()
        with mock.patch.object(expert_dispatch.os, "name", "nt"), \
                mock.patch.object(expert_dispatch.shutil, "which", return_value="powershell.exe"), \
                mock.patch.object(expert_dispatch.subprocess, "Popen", return_value=child), \
                mock.patch.object(expert_dispatch.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=1,
                                                               stdout="taskkill unavailable")):
            with self.assertRaises(expert_dispatch.subprocess.TimeoutExpired) as raised:
                expert_dispatch._invoke([_windows_path("C", "tools", "codex.cmd"), "exec"],
                                        "prompt", 1, Path("."))
        self.assertIn("partial bytes", raised.exception.output)
        self.assertIn("taskkill unavailable", raised.exception.output)

    def test_dry_run_writes_packet_bound_receipt_without_launching_cli(self):
        with mock.patch.object(expert_dispatch.shutil, "which", side_effect=AssertionError("no lookup")):
            result = expert_dispatch.run(self.root, self.packet_path)
        self.assertEqual(result["status"], "NOT RUN")
        self.assertEqual(result["dispatch_id"], self.packet["dispatch_id"])
        self.assertEqual(result["attempts"], [])
        receipt = self.root / result["receipt"]["path"]
        stored = json.loads(receipt.read_text(encoding="utf-8"))
        self.assertFalse(stored["automatic_phase_verdict"])
        executed = expert_dispatch.run(
            self.root, self.packet_path, execute=True,
            _runner=lambda _argv, _prompt, _timeout: SimpleNamespace(returncode=0, stdout="done"))
        self.assertEqual(executed["status"], "COMPLETED")
        self.assertNotEqual(result["receipt"]["path"], executed["receipt"]["path"])

    def test_success_is_adapter_completion_not_review_pass(self):
        calls = []

        def runner(argv, prompt, timeout):
            calls.append((argv, prompt, timeout))
            return SimpleNamespace(returncode=0, stdout='{"type":"item.completed"}\n')

        result = expert_dispatch.run(self.root, self.packet_path, execute=True, _runner=runner)
        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(len(result["attempts"]), 1)
        self.assertFalse(result["automatic_phase_verdict"])
        self.assertEqual(calls[0][2], expert_dispatch.DEFAULT_TIMEOUT)
        self.assertIn(self.packet["input_sha256"], calls[0][1])
        self.assertEqual(expert_flow.load_state(self.root, "adapter-demo")["phases"].get("review"), None)

    def test_retry_count_is_bounded_and_every_attempt_has_a_log(self):
        responses = [SimpleNamespace(returncode=1, stdout="failure one"),
                     SimpleNamespace(returncode=1, stdout="failure two"),
                     SimpleNamespace(returncode=0, stdout="review ready")]

        def runner(_argv, _prompt, _timeout):
            return responses.pop(0)

        result = expert_dispatch.run(self.root, self.packet_path, execute=True,
                                     retries=2, _runner=runner)
        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["max_attempts"], 3)
        self.assertEqual([item["exit_code"] for item in result["attempts"]], [1, 1, 0])
        self.assertTrue(all(item["argv"][0].lower().replace("\\", "/").rsplit("/", 1)[-1].split(".")[0] == "codex"
                            and item["argv"][1] == "exec" for item in result["attempts"]))
        self.assertTrue(all((self.root / item["log"]["path"]).is_file()
                            for item in result["attempts"]))
        with self.assertRaisesRegex(expert_dispatch.DispatchError, "0 to 2"):
            expert_dispatch.run(self.root, self.packet_path, retries=3)

    def test_timeout_is_recorded_as_infra_error_and_stops_after_bound(self):
        def timeout(_argv, _prompt, _timeout):
            raise expert_dispatch.subprocess.TimeoutExpired("codex exec", 1, output=b"partial")

        result = expert_dispatch.run(self.root, self.packet_path, execute=True,
                                     retries=1, timeout=1, _runner=timeout)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(len(result["attempts"]), 1)
        self.assertTrue(all(item["category"] == "infra_error" for item in result["attempts"]))

    def test_stale_and_wrong_role_packets_are_rejected(self):
        stale = dict(self.packet, stage="stale-stage")
        self.packet_path.write_text(json.dumps(stale), encoding="utf-8")
        with self.assertRaisesRegex(expert_flow.FlowError, "digest"):
            expert_dispatch.run(self.root, self.packet_path)

        other = expert_flow.dispatch_bundle(self.root, "adapter-demo", "firmware")
        self.packet_path.write_text(json.dumps(other), encoding="utf-8")
        with self.assertRaisesRegex(expert_dispatch.DispatchError, "reviewer"):
            expert_dispatch.run(self.root, self.packet_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
