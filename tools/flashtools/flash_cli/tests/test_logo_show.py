"""Behavior tests: default selection, isolated overrides, stale builds, evidence.

The contract under test is the merged single-switch one:

    APP_BOOT_SPLASH_EN=1 + APP_BOOT_SPLASH_MODE=gif|static
    BOOT_SPLASH_ASSET=<gif or 259200 B frame>   BOOT_ASSET_TAG=<asset file sha256>

There are no aliases, so the tests also assert the old per-form names are gone.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import logo_asset
import logo_show
from logo_show_core import (ASSET_SWITCH, DEFAULT_FRAME, DEFAULT_GIF, ENABLE_SWITCH,
                            FRAME_BYTES, LOG_PREFIX, MODE_SWITCH, NORDIC_GIF,
                            TAG_SWITCH, check_binary, check_boot, gif_info,
                            make_parameters, prepare, scrub, select)

ROOT = logo_show.ROOT
# The splash module embeds the asset with .incbin inside a C string literal, so
# the source text carries escaped quotes; this is what the assembler receives.
QUOTED_DEFAULT_GIF = ('\\"examples/L_CT4IT02_1698W/app/src/app_boot_splash/'
                      'assets/lierda_boot_360x360_30f.gif\\"')
QUOTED_DEFAULT_FRAME = ('\\"examples/L_CT4IT02_1698W/app/src/app_boot_splash/'
                        'assets/lierda_logo_360x360.rgb565\\"')
ASSET_C = (ROOT / "examples/L_CT4IT02_1698W/app/src/app_boot_splash/"
           "boot_splash_asset.c")


def gif(width=2, height=2):
    return (b"GIF89a" + struct.pack("<HHBBB", width, height, 0x80, 0, 0) +
            b"\x00\x00\x00\xff\xff\xff\x21\xf9\x04\x00\x01\x00\x00\x00\x2c" +
            struct.pack("<HHHHB", 0, 0, width, height, 0) + b"\x02\x02\x44\x01\x00\x3b")


try:                                          # the PNG/BMP/PPM path uses Pillow
    import PIL  # noqa: F401
    HAVE_PILLOW = True
except ImportError:                           # pragma: no cover - env dependent
    HAVE_PILLOW = False


class LogoShowTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "out").mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / "out")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.static = select(ROOT, kind="static")
        self.animation = select(ROOT, kind="gif")

    # ── selection ────────────────────────────────────────────────────────────

    def test_no_media_defaults_to_the_lierda_gif_without_writes(self):
        with patch.object(logo_show, "prepare", side_effect=AssertionError("read-only")), \
                patch.object(logo_show, "run_step", side_effect=AssertionError("no subprocess")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(logo_show.main(["--json"]), 0)
            result = json.loads(out.getvalue())
        self.assertEqual(result["asset_source"], "demo_default")
        self.assertEqual(result["kind"], "gif")
        self.assertEqual(result["mode"], "gif")
        self.assertIn("app_boot_splash/assets/lierda_boot_360x360_30f.gif", result["resource"])
        self.assertFalse(result["hardware_verified"])
        self.assertEqual("pending", result["visual_confirmation"])
        # The default GIF is the firmware fallback: nothing is staged or copied.
        self.assertIsNone(prepare(self.animation, self.root))
        self.assertEqual([], list(self.root.iterdir()))

    def test_explicit_static_uses_the_project_frame(self):
        self.assertEqual("static", self.static.kind)
        self.assertEqual("static", self.static.mode)
        self.assertEqual("demo_default", self.static.source)
        self.assertEqual(DEFAULT_FRAME.as_posix(),
                         self.static.path.relative_to(ROOT).as_posix())
        self.assertEqual(FRAME_BYTES, len(self.static.payload))
        self.assertEqual({"width": 360, "height": 360},
                         {k: self.static.info[k] for k in ("width", "height")})

    def test_default_gif_matches_the_firmware_fallback(self):
        self.assertEqual("demo_default", self.animation.source)
        self.assertEqual(("lierda_boot_360x360_30f.gif", "app_boot_splash"),
                         (self.animation.path.name, self.animation.path.parent.parent.name))
        self.assertEqual((360, 360),
                         (self.animation.info["width"], self.animation.info["height"]))
        self.assertGreater(self.animation.info["frames"], 1)
        asset_c = ASSET_C.read_text(encoding="utf-8")
        self.assertIn(QUOTED_DEFAULT_GIF, asset_c)
        self.assertIn(QUOTED_DEFAULT_FRAME, asset_c)
        self.assertTrue((ROOT / NORDIC_GIF).is_file(), "the Nordic GIF must stay available")
        self.assertIsNone(prepare(self.animation, self.root))

    def test_missing_explicit_media_is_error(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            select(ROOT, self.root / "missing.gif")

    def test_tag_is_the_sha256_of_the_embedded_asset_file(self):
        for asset in (self.animation, self.static):
            self.assertEqual(hashlib.sha256(asset.payload).hexdigest(), asset.tag)
        self.assertEqual(logo_asset.DEFAULT_FRAME_SHA256, self.static.tag)

    # ── staging ──────────────────────────────────────────────────────────────

    def test_static_prepare_copies_the_frame_to_a_short_ascii_path(self):
        override = prepare(self.static, self.root)
        self.assertEqual("out/logo-assets/%s/asset.rgb565" % self.static.tag, override)
        self.assertTrue(override.isascii())
        self.assertLess(len(override), 100)
        staged = self.root / override
        self.assertEqual(FRAME_BYTES, staged.stat().st_size)
        self.assertEqual(self.static.payload, staged.read_bytes())

    @unittest.skipUnless(HAVE_PILLOW, "the PNG/BMP/PPM path needs Pillow")
    def test_custom_static_does_not_replace_the_default_frame(self):
        before = select(ROOT).tag
        original = (ROOT / DEFAULT_FRAME).read_bytes()
        path = self.root / "custom.ppm"
        path.write_bytes(b"P6\n1 1\n255\n\xff\x00\x00")
        asset = select(ROOT, path)
        override = prepare(asset, self.root)
        self.assertEqual("user_provided", asset.source)
        self.assertEqual("static", asset.kind)
        self.assertEqual(FRAME_BYTES, len(asset.payload))
        self.assertTrue((self.root / override).is_file())
        self.assertEqual(original, (ROOT / DEFAULT_FRAME).read_bytes())
        self.assertEqual(before, select(ROOT).tag)

    def test_custom_gif_sniffing_and_raw_copy(self):
        path = self.root / "动画 without extension"
        path.write_bytes(gif())
        asset = select(ROOT, path)
        override = prepare(asset, self.root)
        self.assertEqual("gif", asset.kind)
        self.assertEqual("out/logo-assets/%s/asset.gif" % asset.tag, override)
        self.assertEqual(path.read_bytes(), (self.root / override).read_bytes())
        self.assertTrue(override.isascii())

    def test_invalid_gif_blocks_dimensions_and_frame_rect(self):
        samples = [gif()[:-1], gif(361, 2), gif()[:14], b"not GIF"]
        bad_frame = bytearray(gif())
        marker = bad_frame.index(0x2C, 19)
        struct.pack_into("<H", bad_frame, marker + 5, 4)
        samples.append(bytes(bad_frame))
        for data in samples:
            with self.subTest(data=data[:15]), self.assertRaises(ValueError):
                gif_info(data)

    # ── firmware payload evidence ────────────────────────────────────────────

    def test_binary_needs_the_entire_payload_and_matching_tag(self):
        asset = self.animation
        with self.assertRaises(ValueError):
            check_binary(asset, asset.payload[:100] + asset.payload[-100:])
        with self.assertRaises(ValueError):
            check_binary(asset, asset.payload)
        verdict = check_binary(asset, asset.payload + ("tag=" + asset.tag).encode())
        self.assertTrue(verdict["payload_verified"])
        self.assertEqual(len(asset.payload), verdict["payload_bytes"])

    def test_static_binary_rejects_a_12000_byte_prefix(self):
        """The legacy logo was 12000 B; a frame prefix must never pass."""
        asset = self.static
        prefix = asset.payload[:12000]
        with self.assertRaises(ValueError) as ctx:
            check_binary(asset, prefix + ("tag=" + asset.tag).encode())
        self.assertIn(str(FRAME_BYTES), str(ctx.exception))
        with self.assertRaises(ValueError):
            check_binary(asset, asset.payload)

    # ── boot log evidence ────────────────────────────────────────────────────

    def static_log(self, tag=None, frame="360x360", bytes_=FRAME_BYTES):
        tag = self.static.tag if tag is None else tag
        return (LOG_PREFIX + " demo start mode=static\n"
                + LOG_PREFIX + " mode=static frame=%s bytes=%d\n" % (frame, bytes_)
                + LOG_PREFIX + " painted=1 bytes=%d err=0\n" % bytes_
                + LOG_PREFIX + " timing boot=200ms lcd=12ms paint=640ms fade=300ms\n"
                + LOG_PREFIX + " mode=static tag=%s\n" % tag
                + LOG_PREFIX + " painted=1 bytes=%d err=0\n" % bytes_
                + LOG_PREFIX + " summary boot=200ms lcd=12ms paint=640ms fade=300ms\n")

    def test_static_log_requires_frame_paint_and_tag(self):
        self.assertTrue(check_boot(self.static, self.static_log())["display_log_verified"])
        broken = {
            "no frame line": self.static_log().replace("mode=static frame=360x360 bytes=259200\n", ""),
            "wrong frame": self.static_log(frame="320x240", bytes_=153600),
            "no paint": "\n".join(line for line in self.static_log().splitlines()
                                  if "painted=" not in line) + "\n",
            "short paint": self.static_log().replace("painted=1 bytes=259200 err=0",
                                                     "painted=1 bytes=12000 err=0"),
            "paint error": self.static_log().replace("painted=1 bytes=259200 err=0",
                                                     "painted=0 bytes=0 err=2"),
            "stale tag": self.static_log(tag="stale"),
            "no tag": "\n".join(line for line in self.static_log().splitlines()
                                if "tag=" not in line) + "\n",
            "asset too small": self.static_log().replace(
                LOG_PREFIX + " mode=static frame=360x360 bytes=259200",
                LOG_PREFIX + " asset size=12000 expected=259200"),
        }
        for name, log in broken.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_boot(self.static, log)

    def test_static_verdict_reports_the_mode(self):
        verdict = check_boot(self.static, self.static_log())
        self.assertEqual("static", verdict["mode"])
        self.assertEqual("pending", verdict["visual_confirmation"])

    def gif_log(self, count=2, tag=None):
        tag = self.animation.tag if tag is None else tag
        return "".join(LOG_PREFIX + " tag=" + tag + "\n" +
                       LOG_PREFIX + " loop=%d frames=4 elapsed=250ms write_err=0\n" % n
                       for n in range(1, count + 1))

    def test_gif_requires_two_progressing_loops(self):
        verdict = check_boot(self.animation, self.gif_log())
        self.assertTrue(verdict["display_log_verified"])
        self.assertEqual("gif", verdict["mode"])
        self.assertEqual(2, verdict["completed_loops"])
        for log in (self.gif_log(1), self.gif_log().replace("loop=2", "loop=1"),
                    self.gif_log().replace("write_err=0", "write_err=1"),
                    self.gif_log(tag="stale"),
                    self.gif_log() + LOG_PREFIX + " restart failed\n",
                    self.gif_log() + LOG_PREFIX + " decode failed loop=2 frame=9\n"):
            with self.subTest(log=log[-70:]), self.assertRaises(ValueError):
                check_boot(self.animation, log)

    def test_legacy_log_prefixes_are_not_accepted(self):
        """The old modules printed [boot-gif] / [boot-logo]; that evidence is gone."""
        legacy = self.gif_log().replace(LOG_PREFIX, "[boot-gif]")
        with self.assertRaisesRegex(ValueError, "boot-splash"):
            check_boot(self.animation, legacy)
        for log in (self.static_log(), self.gif_log()):
            self.assertNotIn("[boot-gif]", log)
            self.assertNotIn("[boot-logo]", log)

    def test_crash_rejected_but_boot_reason_enum_allowed(self):
        check_boot(self.animation, "powerup reason=2 ret=0 (wdg=5 panic=7)\n" + self.gif_log())
        with self.assertRaises(ValueError):
            check_boot(self.animation, self.gif_log() + "HardFault\n")
        with self.assertRaises(ValueError):
            check_boot(self.animation, self.gif_log() + "PANIC: decoder crashed\n")

    # ── build parameters ─────────────────────────────────────────────────────

    def test_one_switch_one_mode_selects_the_splash_module(self):
        for asset in (self.static, self.animation):
            params = make_parameters(ROOT, asset, None, "NT26F9D0", "F9D_A")
            self.assertIn(ENABLE_SWITCH + "=1", params)
            self.assertIn(MODE_SWITCH + "=" + asset.kind, params)
            self.assertIn(TAG_SWITCH + "=" + asset.tag, params)
            self.assertIn(ASSET_SWITCH + "=", params)
            self.assertEqual([v for v in params if v.startswith("APP_") and v.endswith("=1")],
                             [ENABLE_SWITCH + "=1"])
            self.assertFalse([v for v in params if v.split("=")[0] in
                              ("HWDEMO_BOOT_GIF_EN", "HWDEMO_LCD_LOGO_EN")])
            self.assertFalse([v for v in params if v.startswith(
                ("LCD_LOGO_ASSET_HEADER=", "BOOT_GIF_ASSET="))])

    def test_default_gif_leaves_the_asset_override_empty(self):
        params = dict(value.split("=", 1) for value in
                      make_parameters(ROOT, self.animation, None, "NT26F9D0", "F9D_A"))
        self.assertEqual("", params[ASSET_SWITCH])
        self.assertEqual("gif", params[MODE_SWITCH])

    def test_static_override_points_at_the_staged_frame(self):
        override = prepare(self.static, self.root)
        params = dict(value.split("=", 1) for value in
                      make_parameters(ROOT, self.static, override, "NT26F9D0", "F9D_A"))
        self.assertEqual(override, params[ASSET_SWITCH])
        self.assertEqual("static", params[MODE_SWITCH])
        self.assertEqual(self.static.tag, params[TAG_SWITCH])

    def test_bad_modem_input_and_unsupported_pairs_are_rejected(self):
        with self.assertRaises(ValueError):
            make_parameters(ROOT, self.static, None, "bad;command", "F9D_A")
        with self.assertRaisesRegex(ValueError, "supported pair"):
            make_parameters(ROOT, self.static, None, "NT26F9D0", "F6D_A")

    def test_windows_build_uses_batch_and_keeps_the_asset_in_the_environment(self):
        for asset in (self.static, self.animation):
            override = prepare(asset, self.root) if asset.kind == "static" else None
            params = make_parameters(ROOT, asset, override, "NT26F9D0", "F9D_A")
            command = logo_show.windows_build_command("all", params)
            self.assertEqual(command[:5], ["cmd.exe", "/d", "/c", r".\build.bat", "all"])
            env = logo_show.windows_build_environment(params)
            for value in params:
                name = value.split("=", 1)[0]
                if name in logo_show.COMMAND_LINE_NAMES:
                    self.assertIn(value, command[5:])
                else:
                    self.assertEqual(env[name], value.split("=", 1)[1])
            self.assertEqual(command[5:], [
                "PROJECT=L_CT4IT02_1698W", "MODEM=NT26F9D0",
                "MODEMPKG=F9D_A", "BUILD_MODE=app"])
            self.assertEqual(env[ENABLE_SWITCH], "1")
            self.assertEqual(env[MODE_SWITCH], asset.kind)
            self.assertEqual(env[TAG_SWITCH], asset.tag)
            self.assertEqual(env["APP_MP3_HEADLESS_EN"], "n")
            self.assertFalse(any(v.startswith("SHELL=") for v in command))
            # The command line stays far below the length where the Windows
            # sub-make stops being able to fork its recipe shell.
            self.assertLessEqual(len(subprocess.list2cmdline(command)),
                                 logo_show.MAX_COMMAND_BYTES)
            self.assertLess(len(subprocess.list2cmdline(command)), 150)
        for bad in ("MODEM=x&echo", "MODEM=%PATH%", 'BOOT_SPLASH_ASSET="file"', "MODEM=x y"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                logo_show.windows_build_command("all", [bad])

    def test_command_budget_is_enforced(self):
        long_value = "PROJECT=" + "A" * (logo_show.MAX_COMMAND_BYTES + 20)
        with self.assertRaisesRegex(ValueError, "176"):
            logo_show.windows_build_command("all", [long_value])

    # ── install / capture ────────────────────────────────────────────────────

    def test_quick_install_asks_for_screen_confirmation_without_reset_or_capture(self):
        args = logo_show.parser().parse_args(["--stage", "flash"])
        for asset in (self.static, self.animation):
            result = dict(hardware_verified=False, visual_confirmation="pending")
            with patch.object(logo_show, "run_step", return_value="") as run:
                logo_show.install(asset, self.root / "firmware.binpkg", args, self.root, result)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[1], "flash")
            self.assertIn("--verify", run.call_args.args[0])
            self.assertIn("--post-check", run.call_args.args[0])
            self.assertTrue(result["installation_verified"])
            self.assertFalse(result["hardware_verified"])
            self.assertEqual(result["visual_confirmation"], "pending")
            self.assertIn("请看屏幕", result["next_action"])

    def test_display_capture_is_optional_and_requires_matching_evidence(self):
        args = logo_show.parser().parse_args(["--stage", "flash", "--verify-display"])
        result = dict(hardware_verified=False)
        with patch.object(logo_show, "run_step", side_effect=["", self.gif_log()]) as run:
            logo_show.install(self.animation, self.root / "firmware.binpkg", args, self.root, result)
        self.assertEqual([c.args[1] for c in run.call_args_list], ["flash", "boot"])
        self.assertTrue(result["hardware_verified"])
        with patch.object(logo_show, "run_step", side_effect=["", "old log"]):
            with self.assertRaises(ValueError):
                logo_show.install(self.animation, self.root / "firmware.binpkg", args, self.root, {})

    # ── cache / evidence hygiene ─────────────────────────────────────────────

    def test_cache_refuses_stale_output_or_different_profile(self):
        cache = self.root / "cache.json"
        binary, package = self.root / "a.bin", self.root / "a.binpkg"
        binary.write_bytes(b"bin")
        package.write_bytes(b"pkg")
        record = dict(profile="p", binary=logo_show.digest(b"bin"), package=logo_show.digest(b"pkg"),
                      objects=logo_show.object_state(self.root))
        cache.write_text(json.dumps(record))
        self.assertTrue(logo_show.cache_matches(cache, "p", binary, package))
        self.assertFalse(logo_show.cache_matches(cache, "q", binary, package))
        (self.root / "external.o").write_bytes(b"partial external build")
        self.assertFalse(logo_show.cache_matches(cache, "p", binary, package))
        binary.write_bytes(b"external build")
        self.assertFalse(logo_show.cache_matches(cache, "p", binary, package))

    def test_build_profile_tracks_the_mode_but_not_the_asset_path(self):
        base = make_parameters(ROOT, self.static, "out/a.rgb565", "NT26F9D0", "F9D_A")
        other_asset = make_parameters(ROOT, self.static, "out/b.rgb565", "NT26F9D0", "F9D_A")
        other_mode = make_parameters(ROOT, self.animation, None, "NT26F9D0", "F9D_A")
        self.assertEqual(logo_show.build_profile(base), logo_show.build_profile(other_asset))
        self.assertNotEqual(logo_show.build_profile(base),
                            logo_show.build_profile(other_mode))

    def test_sandbox_denial_is_reported_as_environment_not_code(self):
        log = ("      1 [main] make 45456 .\\tools\\msys64\\usr\\bin\\make.exe: "
               "*** fatal error - couldn't create signal pipe, Win32 error 5\n")
        hint = logo_show.build_failure_hint(log)
        self.assertIn("sandbox", hint)
        self.assertIn("trusted session", hint)
        self.assertIn("toolchain itself is fine", hint)
        self.assertEqual(logo_show.build_failure_hint("error: unknown type name"), "")
        self.assertEqual(logo_show.build_failure_hint(""), "")

    def test_evidence_scrubs_machine_paths_and_ports(self):
        text = scrub(str(ROOT / "out/evidence") + " COM123 C:/private/media.gif", ROOT)
        self.assertNotIn(str(ROOT), text)
        self.assertNotIn("COM123", text)
        self.assertNotIn("C:/private", text)

    @unittest.skipUnless(sys.platform == "win32", "uses the Windows SDK make")
    def test_make_numeric_switch_maps_to_y_and_the_mode_selects_the_unit(self):
        make = ROOT / "tools/msys64/usr/bin/make.exe"
        if not make.is_file():
            self.skipTest("tools/msys64 is not unpacked on this machine")
        probe = self.root / "switches.mk"
        probe.write_text(
            "TOP := $(abspath .)\nPROJECT := L_CT4IT02_1698W\nBUILD_MODE := app\n"
            "BUILDDIR := $(TOP)/" + self.root.relative_to(ROOT).as_posix() + "\n"
            "include $(TOP)/examples/$(PROJECT)/Makefile\n"
            "$(info SELECTION=$(APP_BOOT_SPLASH_EN):$(APP_BOOT_SPLASH_MODE))\n"
            "$(info DEFINES=$(CFLAGS_DEFS))\n"
            "$(info OBJECTS=$(CUSTOM_COBJS))\ninspect: ;\n", encoding="utf-8")
        cases = (("1", "gif", "y:gif", False, True),
                 ("y", "static", "y:static", True, False),
                 ("0", "gif", "n:gif", False, False))
        for enable, mode, selection, static, gif_object in cases:
            with self.subTest(enable=enable, mode=mode):
                proc = subprocess.run(
                    [str(make), "-s", "-f", str(probe), "inspect",
                     "APP_WATCHFACE_EN=y",
                     "APP_BOOT_SPLASH_EN=" + enable,
                     "APP_BOOT_SPLASH_MODE=" + mode],
                    cwd=ROOT, capture_output=True, timeout=60)
                stderr = logo_show.decode(proc.stderr)
                if proc.returncode and logo_show.build_failure_hint(stderr):
                    self.skipTest("msys64 cannot run in this sandbox: %s" % stderr.strip())
                self.assertEqual(proc.returncode, 0, stderr)
                output = logo_show.decode(proc.stdout)
                self.assertIn("SELECTION=" + selection, output)
                if enable == "0":
                    self.assertIn("-DAPP_BOOT_SPLASH_EN=0", output)
                    self.assertNotIn("boot_splash.c", output)
                    continue
                self.assertIn("-DAPP_BOOT_SPLASH_EN=1", output)
                self.assertEqual(static, "-DBOOT_SPLASH_MODE_STATIC" in output)
                self.assertEqual(gif_object, "boot_splash_gif.o" in output)


if __name__ == "__main__":
    unittest.main()
