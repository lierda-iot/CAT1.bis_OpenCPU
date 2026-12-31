#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Exercise flash.py through its CLI with simulated serial and vendor commands."""

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import flash  # noqa: E402

REAL_POPEN = flash.subprocess.Popen


class FlashResumeQdlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="flash_resume_qdl_")
        self.addCleanup(self.tmp.cleanup)
        self.pkg = Path(self.tmp.name) / "firmware.binpkg"
        self.pkg.write_bytes(b"test package")

    def test_main_accepts_argv_and_forwards_resume_flag(self):
        with patch.object(flash, "burn", return_value=flash.EXIT_OK) as burn:
            result = flash.main([
                str(self.pkg), "--port", "COM14", "--resume-qdl"])

        self.assertEqual(result, flash.EXIT_OK)
        args = burn.call_args.args[0]
        self.assertEqual(args.port, "COM14")
        self.assertTrue(args.resume_qdl)

    def test_resume_requires_an_explicit_qdl_port(self):
        for args in ([], ["--port", " "]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as ctx:
                flash.main([str(self.pkg), "--resume-qdl", *args])
            self.assertEqual(ctx.exception.code, flash.EXIT_PARAM)

    def test_resume_rejects_checks_that_need_the_at_port(self):
        for extra in (("--verify",), ("--post-check",),
                      ("--expect-version", "F9D_A"), ("--tonevol-gate",)):
            with self.subTest(extra=extra):
                with self.assertRaises(SystemExit) as ctx:
                    flash.main([
                        str(self.pkg), "--port", "COM14", "--resume-qdl",
                        *extra])
                self.assertEqual(ctx.exception.code, flash.EXIT_PARAM)

    def test_app_resume_requires_force_without_at_version_check(self):
        with self.assertRaises(SystemExit) as ctx:
            flash.main([
                str(self.pkg), "--type", "app", "--port", "COM14",
                "--resume-qdl"])

        self.assertEqual(ctx.exception.code, flash.EXIT_PARAM)

    def test_tool_discovery_works_in_repository_layout(self):
        root = Path(self.tmp.name) / "repo"
        cli = root / "tools" / "flashtools" / "flash_cli"
        engine = root / "tools" / "flashtools" / \
            "FlashToolCLI_V4.1.23_260807"
        cli.mkdir(parents=True)
        engine.mkdir()
        (engine / "FlashToolCLI.exe").write_bytes(b"mock")
        legacy = cli / engine.name
        legacy.mkdir()
        (legacy / "FlashToolCLI.exe").write_bytes(b"mock")
        with patch.object(flash, "__file__", str(cli / "flash.py")):
            self.assertEqual(flash.locate_tool(), engine)

    def test_tool_discovery_works_in_standalone_layout(self):
        root = Path(self.tmp.name) / "flashlog_standalone"
        tools = root / "tools" / "flashtools"
        engine = tools / "FlashToolCLI_V4.1.23_260807"
        tools.mkdir(parents=True)
        engine.mkdir()
        (engine / "FlashToolCLI.exe").write_bytes(b"mock")
        with patch.object(flash, "__file__", str(tools / "flash.py")):
            self.assertEqual(flash.locate_tool(), engine)


class FlashFlowTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.pkg = root / "firmware.binpkg"
        self.pkg.write_bytes(b"test package")
        self.tool = root / "engine"
        self.tool.mkdir()
        (self.tool / flash.FLASHTOOL_EXE).touch()
        self.ini = self.tool / flash.CONFIG_FILE
        self.ini.write_text("selected_product = ec718hm\n"
                            "arg_pkg_path_val = old.binpkg\n", encoding="utf-8")
        self.events = []
        self.commands = []
        self.ports = [SimpleNamespace(device="COM10",
                                     description=flash.AT_PORT_NAME,
                                     vid=0x3505, pid=0x0000, hwid="")]
        self.qdl = SimpleNamespace(device="COM14", description="Lierda QDLoader Port",
                                   vid=0x17D1, pid=0x0001, hwid="")
        self.reset_reply = flash.serial.SerialException("USB detached")
        self.probe_failures = 0
        stack.enter_context(patch.object(flash.list_ports, "comports",
                                         side_effect=lambda: self.ports))
        self.serial = stack.enter_context(patch.object(
            flash.serial, "Serial", side_effect=self.open_serial))
        stack.enter_context(patch.object(flash.subprocess, "Popen",
                                         side_effect=self.native))
        self.stdout = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def seed_extract(self):
        extract = self.tool / "pkg_extract_tmp"
        extract.mkdir(exist_ok=True)
        (extract / "app.bin").write_bytes(b"V1.7.0_appV01\0")
        (extract / "system.bin").write_bytes(b"system image")
        images = [{"type": name} for name in ("BL", "AP", "CP")]
        images[1].update(file="system.bin", addr=0x891000, flashsize=0x1000)
        images.append({"type": "PKGFLXAPP", "addr": 0xA71000,
                       "flashsize": 0x1000, "file": "app.bin"})
        (self.tool / flash.IMAGEDATA_FILE).write_text(json.dumps({
            "pkgarg": {"productname": "ec718hm"}, "imagepath": str(extract),
            "ExtractSyncRec": {
                "PackageHash": hashlib.sha256(self.pkg.read_bytes()).hexdigest(),
                "PackageSize": self.pkg.stat().st_size,
            },
            "imageinfo": images,
        }), encoding="utf-8")

    def open_serial(self, port, baud, timeout):
        self.assertEqual(port, "COM10")
        self.events.append("open-at")
        handle = Mock()

        def write(data):
            if data.startswith(b"AT+ECRST"):
                self.events.append("reset-at")
                if self.reset_reply == b"ERROR\r\n":
                    handle.readline.return_value = self.reset_reply
                else:
                    self.ports = [self.qdl]
                    if isinstance(self.reset_reply, BaseException):
                        handle.readline.side_effect = self.reset_reply
                    else:
                        handle.readline.return_value = self.reset_reply
            else:
                self.events.append("query-version")
                handle.readline.side_effect = [b"+CGMR: F9D_A_V0101-V1.6.02_appV01\r\n",
                                               b"OK\r\n"]
            return len(data)

        handle.write.side_effect = write
        return handle

    def native(self, cmd, **kwargs):
        sub = next(arg for arg in cmd if arg in flash.KNOWN_SUBCOMMANDS)
        self.commands.append(cmd)
        self.events.append(sub)
        if sub == "pkg2img":
            self.seed_extract()
        rc = 0
        if sub == "probe" and self.probe_failures:
            self.probe_failures -= 1
            rc = 9
        return Mock(stdout=[], wait=Mock(return_value=rc),
                    poll=Mock(return_value=rc))

    def run_flash(self, *argv, strict_ids=False):
        args = [str(self.pkg), "--tool-dir", str(self.tool),
                "--ini-mode", "shared", *argv]
        if not strict_ids:
            args.append("--no-vidpid")
        try:
            return flash.main(args)
        except SystemExit as exc:
            return exc.code

    def test_full_write_starts_probe_after_usb_detach_and_never_erases_by_default(self):
        self.assertEqual(self.run_flash("--verbose"), 0)
        self.assertEqual(self.events, [
            "pkg2img", "open-at", "open-at", "reset-at", "probe",
            "runtmcfg", "burnbatch", "sysreset",
        ])
        args = next(cmd for cmd in self.commands if "burnbatch" in cmd)
        self.assertEqual(args.count("--verbose"), 1)
        self.assertEqual(args[args.index("--imglist") + 1:],
                         ["bootloader", "system", "cp_system", "pkgflx0"])
        self.assertIn("Burnbatch OK:", self.stdout.getvalue())
        self.assertEqual(flash.read_ini_value(self.ini, "arg_pkg_path_val"), self.pkg.name)

    def test_reset_error_stops_before_probe(self):
        self.reset_reply = b"ERROR\r\n"
        self.assertEqual(self.run_flash(), flash.EXIT_PORT)
        self.assertIn("reset-at", self.events)
        self.assertNotIn("probe", self.events)

    def test_short_at_write_stops_before_probe(self):
        handle = Mock()
        handle.write.return_value = 0
        with patch.object(flash.serial, "Serial", return_value=handle):
            self.assertEqual(self.run_flash(), flash.EXIT_PORT)

        self.assertNotIn("probe", self.events)
        handle.close.assert_called()

    def test_reset_without_reply_continues_to_live_qdl_probe(self):
        self.reset_reply = b""
        self.assertEqual(self.run_flash(), 0)

        self.assertEqual(self.events[-4:],
                         ["probe", "runtmcfg", "burnbatch", "sysreset"])
        self.assertIn("checking for QDL", self.stdout.getvalue())

    def test_normal_at_discovery_keeps_default_vidpid_check(self):
        self.assertEqual(self.run_flash(strict_ids=True), flash.EXIT_PORT)
        self.assertEqual(self.events, ["pkg2img"])

    def test_explicit_at_port_can_use_a_uart_adapter(self):
        self.ports[0].description = "Silicon Labs CP210x USB to UART Bridge"
        self.assertEqual(self.run_flash("--at-port", "COM10", strict_ids=True), 0)
        self.assertIn("reset-at", self.events)

    def test_recovery_reuses_exact_selected_qdl_without_touching_at(self):
        self.ports = [self.qdl]
        self.probe_failures = 1
        self.assertEqual(self.run_flash("--resume-qdl", "--port", "com14",
                                        "--retry", "1"), 0)
        self.assertEqual(self.events, [
            "pkg2img", "probe", "probe", "runtmcfg", "burnbatch", "sysreset",
        ])
        self.serial.assert_not_called()
        for cmd in self.commands[1:]:
            self.assertEqual(cmd[cmd.index("--port") + 1], "COM14")

    def test_recovery_refuses_non_qdl_port_even_when_another_qdl_is_live(self):
        self.ports.append(self.qdl)
        self.assertEqual(self.run_flash("--resume-qdl", "--port", "COM10"), flash.EXIT_PORT)
        self.assertEqual(self.events, ["pkg2img"])
        self.serial.assert_not_called()

    def test_recovery_stops_if_selected_qdl_disappears_before_probe(self):
        with patch.object(flash.list_ports, "comports",
                          side_effect=[[self.qdl], []]):
            self.assertEqual(self.run_flash(
                "--resume-qdl", "--port", "COM14"), flash.EXIT_PORT)

        self.assertEqual(self.events, ["pkg2img"])
        self.serial.assert_not_called()

    def test_app_only_mismatch_stops_before_the_reset(self):
        self.assertEqual(self.run_flash("--type", "app"), flash.EXIT_PARAM)
        self.assertIn("query-version", self.events)
        self.assertNotIn("reset-at", self.events)

    def test_existing_force_override_writes_only_the_app_partition(self):
        self.assertEqual(self.run_flash("--type", "app", "--force"), 0)
        self.assertEqual(self.events[-4:], ["probe", "flasherase", "burnbatch", "sysreset"])
        burn = next(cmd for cmd in self.commands if "burnbatch" in cmd)
        self.assertEqual(burn[burn.index("--imglist") + 1:], ["pkgflx0"])
        self.assertNotIn("runtmcfg", self.events)

    def test_explicit_erase_still_uses_configured_regions(self):
        fmt = self.tool / "format.json"
        fmt.write_text(json.dumps({"erallum": [
            {"begin": "0x310000", "length": "0x1000", "stor_type": "ap_flash"},
        ]}), encoding="utf-8")
        with self.ini.open("a", encoding="utf-8") as out:
            out.write("format_path = format.json\n")
        self.assertEqual(self.run_flash("--erase"), 0)
        self.assertEqual(self.events[-5:],
                         ["probe", "flasherase", "runtmcfg", "burnbatch", "sysreset"])
        erase = next(cmd for cmd in self.commands if "flasherase" in cmd)
        self.assertEqual(erase[erase.index("flasherase") + 1:],
                         ["0x310000", "0x1000", "--stor_type", "ap_flash"])

    def test_skip_extract_preserves_cache_and_still_flashes(self):
        self.ports = [self.qdl]
        self.seed_extract()
        self.assertEqual(self.run_flash("--skip-extract", "--resume-qdl",
                                        "--port", "COM14"), 0)
        self.assertEqual(self.events, ["probe", "runtmcfg", "burnbatch", "sysreset"])

    def test_skip_extract_rejects_same_path_with_different_package_bytes(self):
        self.ports = [self.qdl]
        self.seed_extract()
        self.pkg.write_bytes(b"different package at the same path")

        self.assertEqual(self.run_flash(
            "--skip-extract", "--resume-qdl", "--port", "COM14"),
            flash.EXIT_VERIFY)
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])
        self.assertIn("cached extraction", self.stdout.getvalue())

    def test_mismatched_cache_stops_before_per_run_ini_is_created(self):
        self.ports = [self.qdl]
        self.seed_extract()
        self.pkg.write_bytes(b"different package at the same path")

        with patch.object(flash, "build_run_ini") as build_run_ini:
            with self.assertRaises(SystemExit) as raised:
                flash.main([
                    str(self.pkg), "--tool-dir", str(self.tool),
                    "--skip-extract", "--resume-qdl", "--port", "COM14",
                    "--no-vidpid",
                ])

        self.assertEqual(raised.exception.code, flash.EXIT_VERIFY)
        build_run_ini.assert_not_called()
        self.assertEqual(list(self.tool.glob("config_run_*.ini")), [])
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])

    def test_skip_extract_rejects_cache_without_package_hash(self):
        self.ports = [self.qdl]
        self.seed_extract()
        path = self.tool / flash.IMAGEDATA_FILE
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["ExtractSyncRec"]["PackageHash"]
        path.write_text(json.dumps(data), encoding="utf-8")

        self.assertEqual(self.run_flash(
            "--skip-extract", "--resume-qdl", "--port", "COM14"),
            flash.EXIT_VERIFY)
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])
        self.assertIn("PackageHash", self.stdout.getvalue())

    def test_skip_extract_rejects_cached_package_size_mismatch(self):
        self.ports = [self.qdl]
        self.seed_extract()
        path = self.tool / flash.IMAGEDATA_FILE
        data = json.loads(path.read_text(encoding="utf-8"))
        data["ExtractSyncRec"]["PackageSize"] += 1
        path.write_text(json.dumps(data), encoding="utf-8")

        self.assertEqual(self.run_flash(
            "--skip-extract", "--resume-qdl", "--port", "COM14"),
            flash.EXIT_VERIFY)
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])

    def test_skip_extract_rejects_corrupt_cache_metadata_before_serial(self):
        self.ports = [self.qdl]
        (self.tool / "pkg_extract_tmp").mkdir()
        (self.tool / flash.IMAGEDATA_FILE).write_text("{", encoding="utf-8")

        self.assertEqual(self.run_flash(
            "--skip-extract", "--resume-qdl", "--port", "COM14"),
            flash.EXIT_PARAM)
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])

    def test_skip_extract_rejects_non_object_cache_metadata_before_serial(self):
        self.ports = [self.qdl]
        (self.tool / "pkg_extract_tmp").mkdir()
        (self.tool / flash.IMAGEDATA_FILE).write_text("[]", encoding="utf-8")

        self.assertEqual(self.run_flash(
            "--skip-extract", "--resume-qdl", "--port", "COM14"),
            flash.EXIT_PARAM)
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])

    def test_skip_extract_without_cache_falls_back_to_pkg2img(self):
        self.assertEqual(self.run_flash("--skip-extract"), 0)

        self.assertEqual(self.events[0], "pkg2img")
        self.assertEqual(self.events[-4:],
                         ["probe", "runtmcfg", "burnbatch", "sysreset"])
        self.assertEqual(self.serial.call_count, 2)

    def test_verify_and_post_check_keep_their_stage_order(self):
        with patch.object(flash, "verify_readback",
                          side_effect=lambda *args: self.events.append("readback")), \
                patch.object(flash, "verify_flash_uuid",
                          side_effect=lambda *args: self.events.append("readback-uuid")), \
                patch.object(flash, "verify_after_boot",
                             side_effect=lambda *args: self.events.append("verify-boot")), \
                patch.object(flash, "post_check",
                             side_effect=lambda *args: (self.events.append("post-check") or
                                                        [("ATI", True, "Lierda")], None)):
            self.assertEqual(self.run_flash("--verify", "--post-check"), 0)
        self.assertLess(self.events.index("chkpkgimg"), self.events.index("reset-at"))
        self.assertEqual(self.events[-6:], [
            "burnbatch", "readback", "readback-uuid", "sysreset", "verify-boot", "post-check",
        ])

    def test_dry_run_keeps_shared_config_and_does_not_call_tools_or_serial(self):
        self.seed_extract()
        original = self.ini.read_bytes()
        self.assertEqual(self.run_flash("--dry-run", "--skip-extract",
                                        "--resume-qdl", "--port", "COM14"), 0)
        self.assertEqual(self.ini.read_bytes(), original)
        self.assertFalse((self.tool / self.pkg.name).exists())
        self.assertEqual(self.events, [])
        self.assertIn("skip AT wait/reset", self.stdout.getvalue())

    def test_app_only_dry_run_does_not_open_the_at_port(self):
        self.seed_extract()
        original = self.ini.read_bytes()
        self.assertEqual(self.run_flash("--dry-run", "--skip-extract",
                                        "--type", "app"), 0)
        self.assertEqual(self.ini.read_bytes(), original)
        self.assertFalse((self.tool / self.pkg.name).exists())
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])
        self.assertIn("app pre-check", self.stdout.getvalue())

    def test_dry_run_without_cache_describes_extraction_without_side_effects(self):
        original_ini = self.ini.read_bytes()
        for extra in ((), ("--skip-extract",)):
            with self.subTest(extra=extra):
                self.assertEqual(self.run_flash("--dry-run", *extra), 0)

        self.assertEqual(self.ini.read_bytes(), original_ini)
        self.assertFalse((self.tool / self.pkg.name).exists())
        self.assertFalse((self.tool / "pkg_extract_tmp").exists())
        self.assertEqual(self.events, [])
        self.serial.assert_not_called()
        self.assertIn("derived from imagedata.json after pkg2img",
                      self.stdout.getvalue())

    def test_run_mode_dry_run_does_not_create_per_run_ini_without_cache(self):
        with patch.object(flash, "build_run_ini",
                          return_value="config_run_dry.ini") as build_ini:
            result = flash.main([
                str(self.pkg), "--tool-dir", str(self.tool), "--dry-run",
                "--no-vidpid",
            ])

        self.assertEqual(result, flash.EXIT_OK)
        build_ini.assert_called_once()
        self.assertTrue(build_ini.call_args.kwargs["dry_run"])
        self.assertFalse((self.tool / "config_run_dry.ini").exists())
        self.assertFalse((self.tool / self.pkg.name).exists())
        self.serial.assert_not_called()
        self.assertEqual(self.events, [])

    def test_runner_start_failure_keeps_the_callers_stage_exit_code(self):
        runner = flash.ToolRunner(self.tool, flash.CONFIG_FILE)
        with patch.object(flash.subprocess, "Popen",
                          side_effect=OSError("executable unavailable")):
            with self.assertRaises(flash.BurnError) as raised:
                runner.run(["probe"], fail_code=flash.EXIT_PROBE)

        self.assertEqual(raised.exception.code, flash.EXIT_PROBE)
        self.assertIn("cannot start", str(raised.exception))

    def test_runner_replaces_invalid_utf8_and_keeps_the_child_result(self):
        runner = flash.ToolRunner(self.tool, flash.CONFIG_FILE, verbose=True)
        command = [sys.executable, "-c",
                   "import os; os.write(1, bytes([111, 107, 255, 10]))"]
        with patch.object(flash.subprocess, "Popen", REAL_POPEN), \
                patch.object(runner, "command_line", return_value=command):
            self.assertEqual(runner.run(["pkg2img"]), 0)

        self.assertIn("ok\ufffd", runner.last_output[0])

    def test_runner_kills_a_silent_child_with_the_timeout_exit_code(self):
        runner = flash.ToolRunner(self.tool, flash.CONFIG_FILE)
        command = [sys.executable, "-c", "import time; time.sleep(10)"]
        with patch.object(flash.subprocess, "Popen", REAL_POPEN), \
                patch.object(runner, "command_line", return_value=command), \
                patch.dict(flash.WATCHDOG_TIMEOUTS, {"probe": 0.05}):
            with self.assertRaises(flash.BurnError) as raised:
                runner.run(["probe"], fail_code=flash.EXIT_PROBE)

        self.assertEqual(raised.exception.code, flash.EXIT_TIMEOUT)
        self.assertIn("produced no output", str(raised.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
