#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host tests for flash log tools mapping to the canonical flash CLI."""

import contextlib
import importlib.util
import io
import queue
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import flash_command  # noqa: E402
import flash_log_cli  # noqa: E402


class FlashCommandTests(unittest.TestCase):
    def test_full_burn_preserves_ini_and_single_probe_policy(self):
        command = flash_command.build_flash_command(
            "python", Path("flash.py"), Path("firmware.binpkg"), "full")

        self.assertEqual(command[:3], [
            "python", "flash.py", "firmware.binpkg"])
        self.assertIn("--ini-mode", command)
        self.assertEqual(command[command.index("--ini-mode") + 1], "shared")
        self.assertEqual(command[command.index("--retry") + 1], "0")
        self.assertIn("--verbose", command)
        self.assertIn("--no-vidpid", command)
        self.assertNotIn("--erase", command)
        self.assertNotIn("--force", command)

    def test_app_burn_keeps_the_legacy_version_gate_override_visible(self):
        command = flash_command.build_flash_command(
            "python", "flash.py", "firmware.binpkg", "app")

        self.assertIn("--type", command)
        self.assertEqual(command[command.index("--type") + 1], "app")
        self.assertIn("--force", command)

    def test_explicit_at_port_and_erase_are_forwarded(self):
        command = flash_command.build_flash_command(
            "python", "flash.py", "firmware.binpkg", "full",
            erase=True, at_port="COM10")

        self.assertIn("--erase", command)
        self.assertEqual(command[command.index("--at-port") + 1], "COM10")
        self.assertNotIn("--resume-qdl", command)

    def test_packaged_and_repository_layouts_share_the_same_root_convention(self):
        for location in ("tools/flashtools", "tools/flashtools/flash_cli"):
            root = Path("archive")
            self.assertEqual(flash_command.flash_log_root(root / location), root)

    def test_standalone_contains_the_current_usable_python_files(self):
        scripts = {
            "flash.py", "flash_log_cli.py", "flash_log_gui.py", "flash_command.py",
            "pkgpath.py", "qdport.py", "pkgversion.py", "capture_log.py", "line_until.py",
        }
        prefix = "flashlog_standalone/tools/flashtools/"
        archive = HERE.parent / "flashlog_standalone_20261016.zip"
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual({n for n in bundle.namelist() if n.endswith(".py")},
                             {prefix + name for name in scripts})
            for name in scripts:
                with self.subTest(name=name):
                    packaged = bundle.read(prefix + name).decode("utf-8").replace("\r\n", "\n")
                    self.assertEqual(packaged, (HERE.parent / name).read_text(encoding="utf-8"))
            self.assertEqual(bundle.read("flashlog_standalone/使用说明.md").decode("utf-8"),
                             (HERE.parent / "FLASHLOG_STANDALONE.md").read_text(encoding="utf-8"))

    def test_invalid_burn_type_is_rejected(self):
        with self.assertRaises(ValueError):
            flash_command.build_flash_command(
                "python", "flash.py", "firmware.binpkg", "unknown")

    def test_cli_streams_burn_output_then_opens_capture(self):
        console = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(console):
            pkg = Path(tmp) / "firmware with spaces.binpkg"
            pkg.touch()
            child = Mock(stdout=["\x1b[32mvendor progress\x1b[0m\n"])

            def wait():
                self.assertIn("vendor progress", console.getvalue())
                return 0

            def open_serial(*_args):
                child.wait.assert_called_once()
                return Mock()

            child.wait.side_effect = wait
            with patch.object(flash_log_cli.subprocess, "Popen", return_value=child) as spawn, \
                    patch.object(flash_log_cli, "open_serial", side_effect=open_serial), \
                    patch.object(flash_log_cli, "capture_until_stop", return_value=4):
                self.assertEqual(flash_log_cli.main([
                    "--pkg", str(pkg), "--out-dir", tmp, "--port", "COM14",
                    "--at-port", "COM10", "--type", "full"]), 0)
            self.assertEqual(len(list(Path(tmp).glob("*.log"))), 1)
        argv = spawn.call_args.args[0]
        self.assertEqual(Path(argv[1]).name, "flash.py")
        self.assertEqual(Path(argv[2]), pkg.resolve())
        self.assertNotIn("--port", argv)  # Historical flash-log option never selected QDL.
        self.assertNotIn("--resume-qdl", argv)
        self.assertNotIn("\x1b", console.getvalue())

    def test_cli_reports_flash_process_start_failure_without_opening_at(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / "firmware.binpkg"
            pkg.touch()
            with patch.object(flash_log_cli.subprocess, "Popen",
                              side_effect=OSError("python unavailable")), \
                    patch.object(flash_log_cli, "open_serial") as open_at:
                with self.assertRaises(SystemExit) as raised:
                    flash_log_cli.main([
                        "--pkg", str(pkg), "--out-dir", tmp, "--type", "full"])

        self.assertEqual(raised.exception.code, 2)
        open_at.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("tkinter"), "Tk not installed")
    def test_gui_streams_child_output_and_returns_the_child_verdict(self):
        import flash_log_gui

        messages = queue.Queue()
        session = flash_log_gui.SessionThread(
            messages, "firmware.binpkg", "app", False, False,
            flash_log_gui.AUTO, 115200, 0)

        def wait():
            streamed = [msg for kind, msg in list(messages.queue) if kind == "log"]
            self.assertIn("vendor progress\n", streamed)
            return 5

        child = Mock(stdout=["vendor progress\n"], wait=Mock(side_effect=wait))
        with patch.object(flash_log_gui.subprocess, "Popen", return_value=child) as spawn:
            self.assertFalse(session._run_burn())
        argv = spawn.call_args.args[0]
        self.assertEqual(Path(argv[1]).name, "flash.py")
        self.assertIn("--force", argv)
        self.assertNotIn("--at-port", argv)

    @unittest.skipUnless(importlib.util.find_spec("tkinter"), "Tk not installed")
    def test_gui_reports_start_failure_without_entering_capture(self):
        import flash_log_gui

        messages = queue.Queue()
        session = flash_log_gui.SessionThread(
            messages, "firmware.binpkg", "full", False, False,
            flash_log_gui.AUTO, 115200, 0)
        with patch.object(flash_log_gui.subprocess, "Popen",
                          side_effect=OSError("python unavailable")):
            self.assertFalse(session._run_burn())

        output = "".join(msg for kind, msg in list(messages.queue) if kind == "log")
        self.assertIn("cannot start flash.py", output)

    @unittest.skipUnless(importlib.util.find_spec("tkinter"), "Tk not installed")
    def test_gui_cancel_terminates_and_waits_for_the_burn_child(self):
        import flash_log_gui

        messages = queue.Queue()
        session = flash_log_gui.SessionThread(
            messages, "firmware.binpkg", "full", False, False,
            flash_log_gui.AUTO, 115200, 0)

        def output():
            session._stop.set()
            yield "in progress\n"

        child = Mock(stdout=output(), wait=Mock(return_value=1))
        with patch.object(flash_log_gui.subprocess, "Popen", return_value=child):
            self.assertFalse(session._run_burn())

        child.terminate.assert_called_once()
        child.wait.assert_called_once()
        output = "".join(msg for kind, msg in list(messages.queue) if kind == "log")
        self.assertIn("用户中断", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
