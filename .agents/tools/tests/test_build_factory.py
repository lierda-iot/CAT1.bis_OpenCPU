#!/usr/bin/env python3
"""Host tests for the app.factory V02 preset and build record parser."""
import copy
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / ".agents" / "tools" / "build"))
import build_factory


class FactoryPresetTest(unittest.TestCase):
    def test_store_covers_use_expected_artwork(self):
        project = build_factory.PROJECT_DIR
        for relative, digest in (
            ("app/src/app_boot_splash/docs/store/app.boot_splash.png",
             "7dcb93c652b5926dcefdbb2e91c7d352f8c0232420e0ce8054b6c9544d936f69"),
            ("docs/store/app.factory.png",
             "0fe0134f90d5b056e8d89f8ffae58b47bb9a5b5b7e47cf09596e3e737bf67d22"),
        ):
            with self.subTest(cover=relative):
                path = project / relative
                self.assertEqual(path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(build_factory.sha256_file(path), digest)

    def test_real_preset_validates(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        result = build_factory.validate_preset(preset)
        self.assertEqual(result["version"], preset["version"])
        self.assertEqual(len(result["iconRecords"]), 7)
        self.assertEqual(preset["menuOrder"][-1], "settings")
        self.assertEqual(preset["switches"]["HWDEMO_GNSS_EN"], "y")
        self.assertEqual(preset["switches"]["APP_XIAOZHI_EN"], "y")
        self.assertEqual(preset["layout"], "board-map")
        self.assertEqual(preset["defaultHome"], "board-map")
        self.assertEqual(preset["switches"]["APP_MENU_HOME_MAP"], "y")
        self.assertIn("[map] screen built", preset["bootMarker"])
        self.assertEqual(preset["switches"]["APP_RECORD_CARD_OPUS_EN"], "y")
        self.assertEqual(preset["switches"]["APP_BOOT_SPLASH_EN"], "y")
        self.assertEqual(preset["bootSplash"]["mode"], "gif")
        self.assertIs(preset["bootSplash"]["bootOnly"], True)
        self.assertEqual(preset["bootSplash"]["assetBytes"], 394837)
        self.assertEqual(
            preset["bootSplash"]["assetSha256"],
            "24e77d2683dcccd046d5e297258cacc688a7cdc892ca89c88ca8792808f2d7c7")
        self.assertIn("[boot-splash] loop=1 frames=30", preset["bootSplashMarker"])

    def test_missing_feature_is_rejected(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        preset = copy.deepcopy(preset)
        preset["features"].remove("xiaozhi")
        with self.assertRaises(ValueError):
            build_factory.validate_preset(preset)

    def test_wrong_menu_order_is_rejected(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        preset = copy.deepcopy(preset)
        preset["menuOrder"] = list(reversed(preset["menuOrder"]))
        with self.assertRaises(ValueError):
            build_factory.validate_preset(preset)

    def test_watch_icon_is_not_part_of_factory_default(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        preset = copy.deepcopy(preset)
        preset["icons"] = [
            "menu-icon-source-watch" if item == "menu-icon-source-explore" else item
            for item in preset["icons"]
        ]
        with self.assertRaises(ValueError):
            build_factory.validate_preset(preset)

    def test_new_factory_cannot_use_the_old_home_or_recorder_config(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        for field, wrong in (("layout", "one-cell"), ("recordCardMaxSeconds", 10),
                             ("bootMarker", "[menu] icon drawer open count=7"),
                             ("bootSplashMarker", "[boot-splash] loop=1 frames=12")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                build_factory.validate_preset({**preset, field: wrong})
        for switch in ("APP_RECORD_CARD_OPUS_EN", "APP_BOOT_SPLASH_BOOT_ONLY_EN"):
            with self.subTest(switch=switch), self.assertRaisesRegex(ValueError, switch):
                build_factory.validate_preset({
                    **preset, "switches": {**preset["switches"], switch: "n"},
                })

    def test_boot_splash_contract_rejects_wrong_asset_and_mode(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        for field, value in (("assetSha256", "0" * 64), ("mode", "static"), ("bootOnly", 1)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                build_factory.validate_preset({
                    **preset, "bootSplash": {**preset["bootSplash"], field: value},
                })

    def test_boot_splash_must_be_boot_only_gif(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        preset = copy.deepcopy(preset)
        preset["bootSplash"]["mode"] = "static"
        with self.assertRaises(ValueError):
            build_factory.validate_preset(preset)
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        preset = copy.deepcopy(preset)
        preset["bootSplash"]["bootOnly"] = False
        with self.assertRaises(ValueError):
            build_factory.validate_preset(preset)

    def test_boot_splash_asset_drift_is_rejected(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        preset = copy.deepcopy(preset)
        preset["bootSplash"]["assetSha256"] = "0" * 64
        with self.assertRaises(ValueError):
            build_factory.validate_preset(preset)

    def test_build_command_has_all_only_once(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        args = build_factory.build_command(preset, "out/bd/fvTEST")
        self.assertEqual(build_factory.command_display(args).split().count("all"), 1)
        self.assertIn("PROJECT=L_CT4IT02_1698W", args)
        self.assertIn("BUILD_MODE=app", args)
        self.assertIn("BUILDDIR=out/bd/fvTEST", args)
        self.assertFalse(any(arg.startswith(("APP_", "HWDEMO_")) for arg in args))

    def test_build_environment_filters_inherited_app_configuration(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        env = build_factory.build_environment(preset, {
            "PATH": "toolchain", "TMP": "scratch", "CFLAGS_DEFS": "bad",
            "MAKEFLAGS": "-e APP_LOCATION_EN=n", "APP_MENU_HOME_MAP": "n",
            "HWDEMO_SLEEP_EN": "y", "APP_GNSS_RAW_BRIDGE_EN": "y",
            "APP_RECORD_CARD_MAX_SECONDS": "5", "APP_BUILD_GIT_SHORT": "bad",
            "BOOT_ASSET_TAG": "inherited",
        })
        self.assertEqual(env, {
            "PATH": "toolchain", "TMP": "scratch", **preset["switches"],
            "APP_RECORD_CARD_MAX_SECONDS": "300", "APP_BOOT_SPLASH_MODE": "gif",
            "BOOT_SPLASH_ASSET": preset["bootSplash"]["asset"],
            "BOOT_ASSET_TAG": preset["bootSplash"]["assetSha256"],
        })

    def test_store_doc_comes_from_registration(self):
        entry = build_factory.registered_factory()
        self.assertEqual(
            build_factory.validate_store_doc(),
            (build_factory.PROJECT_DIR / entry["docs"]).resolve())

    def test_unknown_switch_and_unsafe_output_are_rejected(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        with self.assertRaisesRegex(ValueError, "unsupported factory switch"):
            build_factory.validate_preset({
                **preset, "switches": {**preset["switches"], "APP_GNSS_RAW_BRIDGE_EN": "y"},
            })
        for path in ("", ".", "../other", "out", "out/bd", "out/bd/../other", "out/bd/x & y"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "buildOutput"):
                build_factory.validate_preset({**preset, "buildOutput": path})

    def test_runs_have_independent_outputs_and_keep_previous_files(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            old = root / "rules" / preset["buildOutput"] / "previous.binpkg"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"previous")
            a, a_record = build_factory.reserve_build_paths(preset, root)
            b, b_record = build_factory.reserve_build_paths(preset, root)
            self.assertNotEqual(a, b)
            self.assertNotEqual(a_record, b_record)
            self.assertTrue((root / "rules" / a).is_dir())
            self.assertTrue((root / "rules" / b).is_dir())
            self.assertEqual(old.read_bytes(), b"previous")

    def test_source_change_or_incomplete_build_cannot_register(self):
        for source_changed, marker in ((True, True), (False, False)):
            with self.subTest(source_changed=source_changed, marker=marker), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                asset = build_factory.load_json(build_factory.DEFAULT_PRESET)["bootSplash"]["asset"]
                (root / asset).parent.mkdir(parents=True)
                (root / asset).write_bytes((REPO / asset).read_bytes())
                git = {"commit": "candidate", "branch": "test", "dirty": False}
                final = {**git, "dirty": source_changed}

                def fake_make(preset, args, log):
                    relative = next(arg.partition("=")[2] for arg in args if arg.startswith("BUILDDIR"))
                    elf = root / "rules" / relative
                    (elf / "L_CT4IT02_1698W_NT26F8D0_01.binpkg").write_bytes(b"candidate")
                    log.write_text("FLASH: 40 B\nRAM: 20 B\n"
                                   + ("Build end : Time-used 1.0s\n" if marker else "no Build end\n"))
                    return 0, 1.0, "start", "finish"

                with (patch.object(build_factory, "ROOT", root),
                      patch.object(build_factory, "validate_icons", return_value=[]),
                      patch.object(build_factory, "git_info", side_effect=[git, final]),
                      patch.object(build_factory, "run_build", side_effect=fake_make),
                      patch.object(build_factory, "update_manual_asset") as promote,
                      contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
                    result = build_factory.main(["--build", "--apply", "--confirm"])
                    self.assertEqual(result, 1)
                    promote.assert_not_called()
                record, = (root / "out" / "factory-v02").glob("*/build-info.json")
                info = build_factory.load_json(record)
                self.assertFalse(info["ok"])
                self.assertEqual(info["presetSha256"], build_factory.sha256_file(record.with_name("factory-v02.json")))

    def test_parse_build_log(self):
        parsed = build_factory.parse_build_log(
            "FLASH: 123456 B 4768 KB 2.5%\n"
            "RAM: 789 B 1 MB 0.1%\n"
            "text data bss dec hex filename\n"
            "100 20 30 150 96 out/bd/factory-v02/x.elf\n"
            "=========== Build end : Time-used 12.345s ===========\n")
        self.assertTrue(parsed["buildEnd"])
        self.assertEqual(parsed["flashBytes"], 123456)
        self.assertEqual(parsed["ramBytes"], 789)
        self.assertEqual(parsed["buildSeconds"], 12.345)
        self.assertEqual(parsed["elfSize"]["bss"], 30)
        self.assertFalse(build_factory.parse_build_log("error: missing Build end")["buildEnd"])

    def test_factory_image_needs_the_features_and_matching_package(self):
        preset = build_factory.load_json(build_factory.DEFAULT_PRESET)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stem = f"{preset['board']}_{preset['modem']}"
            package = root / f"{stem}_01.binpkg"
            image = root / f"{stem}.bin"
            asset = (REPO / preset["bootSplash"]["asset"]).read_bytes()
            image.write_bytes(b"record_card.rcd\0" + asset)
            size = image.stat().st_size
            symbols = "\n".join(f"00000000 T {symbol}" for symbol in build_factory.FACTORY_SYMBOLS)
            nm_result = SimpleNamespace(returncode=0, stdout=symbols)
            proof = {"content_ok": True, "proof": {
                "binary": {"sha256": build_factory.sha256_file(image)},
                "package": {"sha256": "1" * 64},
                "app_address": 0xA71000, "app_end_exclusive": 0xA71000 + size,
            }}
            with (patch.object(build_factory.subprocess, "run", return_value=nm_result) as nm,
                  patch.object(build_factory, "check_package_content", return_value=proof) as compare):
                checks = build_factory.verify_build_outputs(preset, package, size)
                self.assertEqual(checks["appsdkBytes"], 0x2B4000)
                self.assertEqual(checks["appBinBytes"], size)
                self.assertEqual(checks["appBinSha256"], build_factory.sha256_file(image))
                self.assertTrue(checks["contentVerified"])
                compare.assert_called_once_with(package, root / f"{stem}.elf", image, root=REPO,
                                                app_bounds=(0xA71000, 0xD25000))
                for symbol in ("settings_page_enter_async", "boot_splash_play_asset"):
                    nm_result.stdout = symbols.replace(" T " + symbol, " T other")
                    with self.subTest(symbol=symbol), self.assertRaisesRegex(ValueError, symbol):
                        build_factory.verify_build_outputs(preset, package, size)
                nm_result.stdout = symbols + "\n00000000 T app_atcmd_init"
                with self.assertRaisesRegex(ValueError, "disabled entries: app_atcmd_init"):
                    build_factory.verify_build_outputs(preset, package, size)
                nm_result.stdout = symbols
                image.write_bytes(b"record_card.rcd\0wrong-gif")
                with self.assertRaisesRegex(ValueError, "approved boot GIF"):
                    build_factory.verify_build_outputs(preset, package, size)
                image.write_bytes(b"record_card.rcd\0" + asset)
                compare.return_value = {"content_ok": False, "proof": {"problems": ["mismatched BIN"]}}
                with self.assertRaisesRegex(ValueError, "mismatched BIN"):
                    build_factory.verify_build_outputs(preset, package, size)
                nm.reset_mock()
                with self.assertRaisesRegex(ValueError, "exceeds appsdk"):
                    build_factory.verify_build_outputs(preset, package, checks["appsdkBytes"] + 1)
                nm.assert_not_called()


if __name__ == "__main__":
    unittest.main()
