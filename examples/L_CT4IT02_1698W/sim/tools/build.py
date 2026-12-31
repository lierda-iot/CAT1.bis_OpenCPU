#!/usr/bin/env python3
"""Host build for the L_CT4IT02_1698W simulator.

Compiles LVGL 8.3.10 with the device's own lv_conf.h, the simulator sources and
the presentation layer into one executable.  No make and no shell syntax are
involved, so this runs the same way from build.bat on Windows and from a POSIX
shell elsewhere; sim/Makefile only delegates here, which keeps one source of
truth for the flags.

SDL2 is optional: tools/fetch_sdl2.py unpacks it into third_party/sdl2, and as
soon as it is there this script links the window backend in.  Without it the
same sources build a headless simulator, so a machine without the SDK still
gets a working PPM path.

Exit codes: 0 ok, 2 environment problem (no compiler, wrong layout, link error).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
#: The repository root, which the .incbin paths in boot_splash_asset.c are
#: relative to (the firmware Makefile passes -Wa,-I for the same reason).
ROOT = SIM_DIR.parent.parent.parent
REPO_ROOT = SIM_DIR.parent.parent.parent
LVGL_DIR = REPO_ROOT / "components" / "thirdparty" / "lvgl" / "lvgl-8.3.10"
LVGL_CONF_DIR = SIM_DIR.parent / "driver" / "src" / "lvgl"
SDL_DIR = SIM_DIR / "third_party" / "sdl2"
BUILD_DIR = SIM_DIR / "build"

# Set from --opt before anything asks for flags or paths.  A module-level value
# rather than a parameter because it describes the invocation, not a call: every
# object path, every flag list and the executable name depend on it.
OPT_LEVEL = "2"
# Extra -D flags from --define, in order.  Part of the flag signature, so adding or
# removing one rebuilds instead of silently relinking objects compiled without it -
# the same trap the firmware build documents ("a -D change needs `all`").
EXTRA_DEFINES: list[str] = []
FLAG_STAMP = "flags.txt"
PROJECT_DIR = SIM_DIR.parent
SDK_API_DIR = REPO_ROOT / "components" / "kernel" / "lierda_api"
UI_DIR = PROJECT_DIR / "ui"

# Product UI modules compiled host-side. Deliberately a list, not a glob: a new
# file has to be added here, which keeps the host build explicit about what it
# claims to compile.
UI_CORE_SOURCES = [
    "ui_disc.c",
    "ui_nav.c",
    "ui_page.c",
    "ui_place.c",
    "ui_scrshot.c",
    "ui_swipe.c",
    "ui_touch.c",
    "ui_widgets.c",
]

SDK_INCLUDE_DIRS = [
    # First: shadows liot_type.h, which re-types int32_t/uint32_t in a way that
    # only works when those names are macros (see the file's header comment).
    SIM_DIR / "shim" / "compat",
    SDK_API_DIR / "inc",
] + sorted(
    p for p in SDK_API_DIR.iterdir() if p.is_dir()
) + [
    PROJECT_DIR / "driver" / "inc",
    PROJECT_DIR / "driver" / "src" / "display",   # board_display_core.h
    # Headers outside the API tree that the UI modules pull in.
    REPO_ROOT / "components" / "driver" / "tp" / "bl6178",   # Tp_ts.h
    REPO_ROOT / "components" / "thirdparty" / "freertos" / "CMSIS" / "ap" / "inc",  # cmsis_os2.h
    PROJECT_DIR / "app" / "inc",                    # app_features.h
    LVGL_CONF_DIR,                                  # lcd.h, lvgl_port.h
    LVGL_CONF_DIR / "generated",                    # gui_guider.h, custom.h
    PROJECT_DIR / "ui" / "watch_earth_2015",        # watch_earth_2015.h (moved to ui/)
    PROJECT_DIR / "app" / "src",          # app_<slug>/... public headers
    PROJECT_DIR / "app" / "src" / "app_baji",  # baji_photo_mqtt.h without the prefix
    PROJECT_DIR / "app" / "src" / "app_attitude",  # sc7a20h_page.h
    PROJECT_DIR / "driver" / "src" / "sc7a20h" / "PAL",  # sc7a20h.h
    PROJECT_DIR / "driver" / "src" / "sc7a20h",      # sc7a20h_board.h
    PROJECT_DIR / "app" / "src" / "app_salary",  # salary page headers
    PROJECT_DIR / "app" / "src" / "app_mp3",  # the player headers
    PROJECT_DIR / "app" / "src" / "app_location",  # the location headers
    PROJECT_DIR / "app" / "src" / "common",  # app_owner.h
]

# The product's own display/touch driver and the one app screen that is wired
# up so far (the Earth 2015 watch face). Compiled unchanged; the other app
# screens are stubbed for now (sim/shim/sim_shim_appstub.c).
WATCH_DIR = PROJECT_DIR / "ui" / "watch_earth_2015"
# The device builds images_opt when BUILD_LVGL_IMAGE_OPT_ENABLE=y (generated.mk);
# the same source is used here so the host sees the same asset size.
IMAGE_DIR = LVGL_CONF_DIR / "generated" / "images_opt"
#: The splash frame, embedded by the host build. boot_splash_asset.c does the same thing
#: with ARM-only assembly (%progbits / .previous), which the host assembler refuses; this
#: generates the x86 equivalent so both builds read the same bytes from the same .incbin.
SPLASH_ASSET_S = SIM_DIR / "build" / "gen" / "splash_asset_host.s"
SPLASH_ASSET_FILE = (PROJECT_DIR / "app" / "src" / "app_boot_splash" / "assets"
                     / "lierda_logo_360x360.rgb565")
BOARD_MAP_ASSET_S = SIM_DIR / "build" / "gen" / "board_map_asset_host.s"
BOARD_MAP_ASSET_FILE = (PROJECT_DIR / "app" / "src" / "common" / "board_map" / "assets"
                        / "board_map_360.rgb565")


def ensure_splash_asset() -> None:
    """Write the generated assembly once, and again when the asset is newer."""
    if SPLASH_ASSET_S.is_file() and SPLASH_ASSET_FILE.is_file():
        if SPLASH_ASSET_S.stat().st_mtime >= SPLASH_ASSET_FILE.stat().st_mtime:
            return
    SPLASH_ASSET_S.parent.mkdir(parents=True, exist_ok=True)
    SPLASH_ASSET_S.write_text(
        "/* generated by sim/tools/build.py: the host equivalent of boot_splash_asset.c */\n"
        ".section .rodata\n"
        ".balign 4\n"
        ".global boot_splash_asset_data\n"
        "boot_splash_asset_data:\n"
        '.incbin "' + SPLASH_ASSET_FILE.as_posix() + '"\n'
        ".global boot_splash_asset_end\n"
        "boot_splash_asset_end:\n"
        ".text\n",
        encoding="utf-8")


def ensure_board_map_asset() -> None:
    """Generate the host assembler form of the firmware's board-map blob."""
    if BOARD_MAP_ASSET_S.is_file() and BOARD_MAP_ASSET_FILE.is_file():
        if BOARD_MAP_ASSET_S.stat().st_mtime >= BOARD_MAP_ASSET_FILE.stat().st_mtime:
            return
    BOARD_MAP_ASSET_S.parent.mkdir(parents=True, exist_ok=True)
    BOARD_MAP_ASSET_S.write_text(
        "/* generated by sim/tools/build.py: the host equivalent of board_map_img_blob.c */\n"
        ".section .rodata\n"
        ".balign 4\n"
        ".global board_map_360_data\n"
        "board_map_360_data:\n"
        '.incbin "' + BOARD_MAP_ASSET_FILE.as_posix() + '"\n'
        ".global board_map_360_end\n"
        "board_map_360_end:\n"
        ".text\n",
        encoding="utf-8")


PRODUCT_SOURCES = [
    # The one board display bring-up helper. The simulator builds it without
    # the rotation define, so its compile-time default stays 0 and host frames
    # keep their logical coordinates.
    PROJECT_DIR / "driver" / "src" / "display" / "board_display.c",
    LVGL_CONF_DIR / "lvgl.c",
    # The port asks the build for its first screen (lvgl_port.h) instead of
    # naming pages itself, so the host compiles the app-mode answer - the same
    # file the firmware's app mode links. With APP_SINGLE_MODE false (six apps
    # are enabled above) it falls through to setup_ui(), which is the screen the
    # simulator has always driven.
    PROJECT_DIR / "app" / "src" / "common" / "app_ui_boot.c",
    # gui_guider's navigation helper: ui_load_scr_animation() is the call the
    # menu's click handlers make, so a scenario switch runs product code.
    LVGL_CONF_DIR / "generated" / "gui_guider.c",
    LVGL_CONF_DIR / "generated" / "setup_scr_time.c",
    # events_init.c is where the gesture bindings live: each setup_scr_*() ends by
    # calling its events_init_*(), which is what makes a swipe reach app_menu.
    LVGL_CONF_DIR / "generated" / "events_init.c",
    # The menu owns setup_ui()'s body, the app table, the screen order and the
    # gesture bindings. The build always lands on the menu, so this is the
    # product's own startup path whatever the number of enabled apps.
    PROJECT_DIR / "app" / "src" / "common" / "app_menu.c",
    # The one-cell icon drawer the menu opens on a swipe up: an overlay built on
    # the active screen, so a scenario sees the same widget tree as the device.
    PROJECT_DIR / "app" / "src" / "common" / "app_menu_icons.c",
    # The codec arbitration the mp3 page uses (claim on enter, release on exit);
    # it is product-wide now, so every feature set that links mp3_page needs it.
    PROJECT_DIR / "app" / "src" / "common" / "app_owner.c",
    # Shared system volume used by the MP3, Xiaozhi and Salary audio paths.
    PROJECT_DIR / "app" / "src" / "common" / "audio_volume.c",
    # RAM-only runtime home mode shared by the map/one-cell menu shell.
    PROJECT_DIR / "app" / "src" / "common" / "app_menu_mode.c",
    # The six app rows the table reads. Each is the app's whole outward contract,
    # so the host links the product's real descriptors, not a copy of them.
    PROJECT_DIR / "app" / "src" / "app_time" / "app_time.c",
    PROJECT_DIR / "app" / "src" / "app_baji" / "app_baji.c",
    PROJECT_DIR / "app" / "src" / "app_attitude" / "app_attitude.c",
    PROJECT_DIR / "app" / "src" / "app_location" / "app_location.c",
    PROJECT_DIR / "app" / "src" / "app_mp3" / "app_mp3.c",
    PROJECT_DIR / "app" / "src" / "app_salary" / "app_salary.c",
    # The attitude page: the second app the menu can reach, and the one whose
    # swipe handler switches screens. It is a product page (app/src/app_attitude), not a
    # driver file: it draws into guider_ui and returns to the generated screen.
    PROJECT_DIR / "app" / "src" / "app_attitude" / "sc7a20h_page.c",
    PROJECT_DIR / "driver" / "src" / "sc7a20h" / "PAL" / "sc7a20h.c",
    # The rail/pin/I2C bring-up the page now shares with the demo. Host-side it
    # runs against the shimmed Liot_* calls the page already exercised.
    PROJECT_DIR / "driver" / "src" / "sc7a20h" / "sc7a20h_board.c",
    # g_sc7a20h_hal_liot: the I2C/PAL binding the page passes to the driver.
    PROJECT_DIR / "driver" / "src" / "sc7a20h" / "HAL" / "sc7a20h_hal_cfg.c",
    LVGL_CONF_DIR / "generated" / "setup_scr_attuition.c",
    LVGL_CONF_DIR / "generated" / "setup_scr_salary.c",
    LVGL_CONF_DIR / "generated" / "setup_scr_positioning.c",
    LVGL_CONF_DIR / "generated" / "setup_scr_mp3.c",
    LVGL_CONF_DIR / "generated" / "setup_scr_baji.c",
    IMAGE_DIR / "_salary_360x360.c",
    IMAGE_DIR / "_positioning_360x360.c",
    IMAGE_DIR / "_baji_360x360.c",
    # 9 MB of pixel data, but only one colour-depth branch is ever compiled.
    IMAGE_DIR / "_mp3_360x360.c",
    # The player page and its pure state machine.
    # Static splash: the direct-write path with a real asset, no VPU needed.
    PROJECT_DIR / "app" / "src" / "app_boot_splash" / "boot_splash.c",
    PROJECT_DIR / "app" / "src" / "app_boot_splash" / "boot_splash_panel.c",
    SPLASH_ASSET_S,
        # The mp3 page, moved to app/ in stage S4.
    PROJECT_DIR / "app" / "src" / "app_mp3" / "mp3_page.c",
    # The mp3 engine, moved to app/ in stage S4.
    PROJECT_DIR / "app" / "src" / "app_mp3" / "mp3_service.c",
    PROJECT_DIR / "app" / "src" / "app_mp3" / "demo_mp3_core.c",
    # The player draws with these three guider fonts; they are not part of LVGL's
    # built-in set, so the library cannot provide them.
    LVGL_CONF_DIR / "generated" / "guider_fonts" / "lv_font_DAIMENG_28.c",
    LVGL_CONF_DIR / "generated" / "guider_fonts" / "lv_font_montserratMedium_18.c",
    LVGL_CONF_DIR / "generated" / "guider_fonts" / "lv_font_montserratMedium_23.c",
    # The salary page is the logic behind that screen; it reads the RTC and asks
    # the MP3 demo whether audio is ready.
        # The salary RTC/config/arithmetic half, moved to app/ in stage S4 step 1.
    PROJECT_DIR / "app" / "src" / "app_salary" / "salary_service.c",
    # The salary pages, moved to app/ in stage S4 step 2.
    PROJECT_DIR / "app" / "src" / "app_salary" / "salary_page.c",
    # Its unit-tested core (pure logic) and the coin sample it declares.
    PROJECT_DIR / "app" / "src" / "app_salary" / "salary_core_utils.c",
    PROJECT_DIR / "app" / "src" / "app_salary" / "salary_coin.c",
    PROJECT_DIR / "app" / "src" / "app_salary" / "coin_burst_wav.c",
    IMAGE_DIR / "_attitude_360x360.c",
    WATCH_DIR / "watch_earth_2015.c",
    WATCH_DIR / "face_earth_2015_dial_img_0_84.c",
    WATCH_DIR / "face_earth_2015_dial_img_hr_0.c",
    WATCH_DIR / "face_earth_2015_dial_img_min_0.c",
    WATCH_DIR / "face_earth_2015_dial_img_sec_0.c",
]

# 128x128 drawer icons for the app rows this host compiles.  The default build
# enables baji, attitude, location and mp3; recorder is owned by app_record_card
# (not enabled here), so the board-map feature and default build omit it.
MENU_ICON_SOURCES = [
    PROJECT_DIR / "app" / "src" / "common" / "menu_icons" / "menu_icon_album.c",
    PROJECT_DIR / "app" / "src" / "common" / "menu_icons" / "menu_icon_gsensor.c",
    PROJECT_DIR / "app" / "src" / "common" / "menu_icons" / "menu_icon_gnss.c",
    PROJECT_DIR / "app" / "src" / "common" / "menu_icons" / "menu_icon_watch.c",
]

# Optional feature builds, from --feature.  A feature adds sources, -D flags and
# include roots, and nothing else: the default build's list stays exactly as it is.
# Kept as data rather than an if-tree so --help, the selftest and the error message
# all read the same table.
FEATURES: list[str] = []
DEMO_BUILD_DIR = SIM_DIR / "build-demo"
FEATURE_SOURCES = {
    # The demo scene: one firmware demo task on one host thread, the two SDK
    # stand-ins it needs (queues, power key), and the page itself.  Paths rather
    # than strings: the page lives under the project, the stand-ins under sim/.
    "demo": [
        SIM_DIR / "src" / "sim_demo.c",
        SIM_DIR / "shim" / "sim_shim_queue.c",
        SIM_DIR / "shim" / "sim_shim_pwrkey.c",
        PROJECT_DIR / "app" / "src" / "app_pomodoro" / "pomodoro_core.c",
        PROJECT_DIR / "app" / "src" / "app_pomodoro" / "pomodoro_ui_model.c",
        PROJECT_DIR / "app" / "src" / "app_pomodoro" / "pomodoro_settings.c",
        PROJECT_DIR / "app" / "src" / "app_pomodoro" / "pomodoro_ui.c",
        PROJECT_DIR / "app" / "src" / "common" / "app_ui_input.c",
        PROJECT_DIR / "app" / "src" / "app_quiz" / "quiz_core.c",
        PROJECT_DIR / "app" / "src" / "app_quiz" / "quiz_ui.c",
        PROJECT_DIR / "app" / "src" / "app_quiz" / "quiz_font.c",
        PROJECT_DIR / "app" / "src" / "app_quiz" / "ui_font_zh16.c",
        PROJECT_DIR / "app" / "src" / "app_tetris" / "tetris_core.c",
        PROJECT_DIR / "app" / "src" / "app_tetris" / "tetris_ui.c",
        # The sound meter: a level bar fed by a microphone sampler. The sampler is
        # included so its task/queue path is the firmware one; the audio call itself
        # is stubbed (no microphone on the host), which is why the meter reads zero.
        PROJECT_DIR / "demo" / "src" / "demo_audio_es8375" / "audio_meter" / "demo_audio_meter_core.c",
        PROJECT_DIR / "demo" / "src" / "demo_audio_es8375" / "audio_meter" / "demo_audio_meter_screen_core.c",
        PROJECT_DIR / "demo" / "src" / "demo_audio_es8375" / "audio_meter" / "demo_audio_meter_screen.c",
        PROJECT_DIR / "demo" / "src" / "demo_audio_es8375" / "audio_meter" / "demo_audio_meter.c",
        PROJECT_DIR / "demo" / "src" / "demo_audio_es8375" / "audio_meter" / "demo_audio_meter_ui.c",
        # The battery page. Its sampler owns the ADC and the USB/STAT pins, so only
        # the UI file is compiled and demo_battery_get_status is answered by a fixed
        # snapshot stub (see sim/shim/sim_demo_battery_stub.c).
        PROJECT_DIR / "demo" / "src" / "demo_battery" / "demo_battery_ui.c",
        # The key monitor draws the button demo's event ring, so it needs that demo's
        # source too. Both only speak liot_gpio/pwrkey/os, which the shims answer.
        PROJECT_DIR / "demo" / "src" / "demo_button" / "demo_button_pwrkey.c",
        PROJECT_DIR / "demo" / "src" / "demo_button" / "demo_button_touchkey.c",
        # Record card page: the real UI and core, with a deterministic host
        # service in place of ES8375/Opus/filesystem.
        PROJECT_DIR / "app" / "src" / "app_record_card" / "record_card_core.c",
        PROJECT_DIR / "app" / "src" / "app_record_card" / "record_card_ui_model.c",
        PROJECT_DIR / "app" / "src" / "app_record_card" / "record_card_ui.c",
        SIM_DIR / "feature" / "record_card_sim.c",
        # AI Monitor page: real core and LVGL UI, with a deterministic snapshot
        # stub in place of L_USBCOM/ack timing.
        PROJECT_DIR / "app" / "src" / "app_ai_agent_monitor" / "ai_agent_monitor_core.c",
        PROJECT_DIR / "app" / "src" / "app_ai_agent_monitor" / "ai_agent_monitor_ui.c",
        SIM_DIR / "feature" / "ai_agent_monitor_sim.c",
    ],
    # Board-map home: the product hit test, launch table and page, plus the real
    # Xiaozhi descriptor/entry. Hardware-only app services stay behind host shims.
    "board_map": [
        PROJECT_DIR / "app" / "src" / "common" / "board_map" / "board_map_core.c",
        PROJECT_DIR / "app" / "src" / "common" / "board_map" / "board_map_table.c",
        PROJECT_DIR / "app" / "src" / "common" / "board_map" / "board_map_page.c",
        PROJECT_DIR / "app" / "src" / "common" / "board_map" / "board_map_home.c",
        PROJECT_DIR / "app" / "src" / "common" / "board_map" / "board_map_img.c",
        BOARD_MAP_ASSET_S,
        PROJECT_DIR / "app" / "src" / "app_xiaozhi" / "app_xiaozhi.c",
        SIM_DIR / "feature" / "board_map_xiaozhi.c",
        # The map samples the power key instead of taking it over, so the host
        # needs the same level/set-threshold stand-ins the demo uses.
        SIM_DIR / "shim" / "sim_shim_pwrkey.c",
    ],
}
FEATURE_DEFINES = {
    "demo": ["-DSIM_FEATURE_DEMO=1"],
    # The drawer is not part of the map product: app_menu_icons.c compiles to its
    # stubs, the same as a map build on the device.
    "board_map": ["-DSIM_FEATURE_BOARD_MAP=1", "-DAPP_MENU_HOME_MAP=1",
                  "-DAPP_MENU_ICONS_EN=0", "-DAPP_XIAOZHI_EN=1"],
}
FEATURE_INCLUDES = {
    "demo": [PROJECT_DIR / "demo" / "src" / "demo_button",
             PROJECT_DIR / "demo" / "src" / "demo_battery",
             PROJECT_DIR / "demo" / "src" / "demo_audio_es8375" / "audio_meter",
             PROJECT_DIR / "demo" / "src" / "demo_lcd",
             PROJECT_DIR / "app" / "src" / "common",
             PROJECT_DIR / "app" / "src" / "app_pomodoro",
             PROJECT_DIR / "app" / "src" / "app_ai_agent_monitor",
             PROJECT_DIR / "app" / "src" / "app_quiz",
             PROJECT_DIR / "app" / "src" / "app_tetris",
             PROJECT_DIR / "app" / "src" / "app_record_card"],
    "board_map": [PROJECT_DIR / "app" / "src" / "common" / "board_map",
                  PROJECT_DIR / "app" / "src" / "app_xiaozhi" / "inc"],
}
# Sources that exist in the tree but belong to a feature build: the default build
# must not compile them, or "no demo code in sim.exe" stops being true by accident.
DEMO_OWNED = {"sim_demo.c", "sim_shim_queue.c", "sim_shim_pwrkey.c"}

# Feature switches for the host: no app screen is compiled yet, and
# APP_BUILD_MODE has to exist because app_ui_boot.c compares it (it moved there
# from lvgl.c in the UI layer split: the port no longer knows a product exists).
PRODUCT_DEFINES = [
    "-DAPP_BUILD_MODE=\"app\"",
    "-DAPP_WATCHFACE_EN=1",
    "-DAPP_BAJI_EN=1",
    "-DAPP_ATTITUDE_EN=1",
    "-DAPP_SALARY_EN=1",
    "-DAPP_LOCATION_EN=1",
    "-DAPP_MP3_EN=1",
    # the salary page asks the player whether audio is ready
    # but only includes its header when this is defined.  Every other use of the
    # macro is guarded by APP_MP3_EN as well, so nothing else wakes up.
    "-DMP3_ENGINE_EN=1",
    "-DAPP_WATCHFACE_EARTH_2015_EN=1",
    # Generated image sources pick their include style from this macro; without
    # it they ask for <lvgl/lvgl.h>, which is not on the host include path.
    "-DLV_LVGL_H_INCLUDE_SIMPLE=1",
    # The chip variant selects the ADC/GPIO enums the drivers compile against;
    # without it liot_adc.h declares no divider type at all.
    "-DCHIP_EC718=1",
    # Driver code calls CMSIS osDelay() with no CMSIS header in scope; the
    # firmware build gets that declaration from its global include list.
    "-include", "host_prelude.h",
    # boot_splash's default path is GIF playback through the VPU. The host has no VPU, so
    # its static mode - one 360x360 RGB565 frame - is the renderable one. This define only
    # affects that demo's own sources.
    "-DBOOT_SPLASH_MODE_STATIC=1",
]
# liot_spi.h, liot_type.h and friends live in sibling modules; the firmware
# build adds every module directory, so the host does the same.


def sdl_available() -> bool:
    return (SDL_DIR / "include" / "SDL2" / "SDL.h").is_file() and (
        SDL_DIR / "lib"
    ).is_dir()


def output_dir() -> Path:
    """Where this invocation writes its objects and its executable.

    A feature build gets its own directory, so the promise "the default build is
    unaffected" is structural: nothing but a feature build ever writes here.
    """
    return DEMO_BUILD_DIR if FEATURES else BUILD_DIR


def exe_name() -> str:
    """The default build keeps the name every tool expects; other shapes do not.

    -O2 is what the simulator ships, so `build/sim.exe` must keep meaning that.
    An alternative level exists to answer a question (tools/optcheck.py), and a
    feature build answers a different one, so both get their own name.
    """
    base = "sim" if not FEATURES else "sim-" + "-".join(FEATURES)
    suffix = "" if OPT_LEVEL == "2" else f"-o{OPT_LEVEL}"
    return base + suffix + (".exe" if os.name == "nt" else "")


def find_compiler() -> str:
    cc = os.environ.get("CC") or shutil.which("gcc")
    if not cc:
        print("[sim] error: no gcc on PATH and CC is not set", file=sys.stderr)
        raise SystemExit(2)
    return cc


def collect_sources() -> list[Path]:
    lvgl_src = LVGL_DIR / "src"
    if not lvgl_src.is_dir():
        print(f"[sim] error: LVGL tree not found at {lvgl_src}", file=sys.stderr)
        raise SystemExit(2)
    lvgl = sorted(p for p in lvgl_src.rglob("*.c") if p.is_file())
    sim = [p for p in sorted((SIM_DIR / "src").glob("*.c")) if p.name not in DEMO_OWNED]
    platform = sorted((SIM_DIR / "platform").glob("*.c"))
    shim = [p for p in sorted((SIM_DIR / "shim").glob("*.c")) if p.name not in DEMO_OWNED]
    feature = [source for name in FEATURES for source in FEATURE_SOURCES[name]]
    ui_core = [UI_DIR / name for name in UI_CORE_SOURCES]
    product = list(PRODUCT_SOURCES)
    if "board_map" not in FEATURES:
        product = product + MENU_ICON_SOURCES
    return lvgl + sim + platform + shim + feature + ui_core + product


def variant_dir(has_sdl: bool) -> Path:
    # Separate object trees per backend so toggling SDL on/off never reuses an
    # object compiled with the other configuration.  The optimisation level is
    # part of the path for the same reason: -O0 and -O2 objects are not
    # interchangeable, and silently relinking stale ones would answer the very
    # question tools/optcheck.py asks.  The feature set joins them: an object
    # compiled with -DSIM_FEATURE_DEMO is not the same object either.
    tag = "".join(f"-f{name}" for name in FEATURES)
    return output_dir() / "obj" / ("with-sdl" if has_sdl else "no-sdl") / f"o{OPT_LEVEL}{tag}"


def object_for(src: Path, has_sdl: bool) -> Path:
    root = variant_dir(has_sdl)
    if str(src).startswith(str(LVGL_DIR)):
        rel = src.relative_to(LVGL_DIR / "src")
        return root / "lvgl" / ("_".join(rel.parts) + ".o")
    if src.parent == UI_DIR:
        return root / "ui" / (src.stem + ".o")
    if src in PRODUCT_SOURCES:
        return root / "product" / (src.stem + ".o")
    sub = src.parent.name
    return root / sub / (src.stem + ".o")


def flags_for(has_sdl: bool) -> tuple[list[str], list[str]]:
    common = [f"-O{OPT_LEVEL}", "-g", "-std=gnu11", "-MMD", "-MP"]
    sim = common + [
        "-Wall",
        "-Wextra",
        "-Wno-unused-parameter",
        "-I", str(SIM_DIR / "include"),
        "-I", str(SIM_DIR / "src"),
        "-I", str(SIM_DIR / "platform"),
        "-I", str(SIM_DIR / "shim"),
        # The device directory must precede the LVGL tree: that tree ships its
        # own lv_conf.h (a monochrome template, LV_COLOR_DEPTH 1) at its root
        # and would otherwise win silently.
        "-I", str(LVGL_CONF_DIR),
        "-I", str(LVGL_DIR),
        "-I", str(UI_DIR),
        "-DLV_CONF_INCLUDE_SIMPLE",
    ]
    for path in SDK_INCLUDE_DIRS:
        sim += ["-I", str(path)]
    # The splash asset is embedded with .incbin and its path is relative to the
    # repository root; the firmware Makefile passes the same -Wa,-I.
    sim += ["-Wa,-I" + str(ROOT)]
    ensure_splash_asset()
    if "board_map" in FEATURES:
        ensure_board_map_asset()
    sim += PRODUCT_DEFINES
    if "board_map" not in FEATURES:
        sim += [
            "-DAPP_MENU_ICON_BITMAP_EN=1",
            "-DAPP_MENU_AI_ROBOT_LABEL_EN=1",
            "-I", str(PROJECT_DIR / "app" / "src" / "common" / "menu_icons"),
        ]
    else:
        sim += ["-DAPP_MENU_ICON_BITMAP_EN=0",
                "-DAPP_MENU_AI_ROBOT_LABEL_EN=0"]
    for name in FEATURES:
        sim += FEATURE_DEFINES.get(name, [])
        for root in FEATURE_INCLUDES.get(name, []):
            sim += ["-I", str(root)]
    # LVGL is third-party code with its own warning level; isolate it (plan 2.5).
    lvgl = common + [
        "-w",
        "-I", str(LVGL_CONF_DIR),
        "-I", str(LVGL_DIR),
        "-DLV_CONF_INCLUDE_SIMPLE",
    ]
    if has_sdl:
        # Two include roots: <SDL.h> for the code, <SDL2/...> for anything
        # that spells the directory out.
        include = [
            "-I", str(SDL_DIR / "include" / "SDL2"),
            "-I", str(SDL_DIR / "include"),
            "-DSIM_HAVE_SDL=1",
        ]
        sim = sim + include
    sim = sim + [f"-D{define}" for define in EXTRA_DEFINES]
    lvgl = lvgl + [f"-D{define}" for define in EXTRA_DEFINES]
    return sim, lvgl


def flag_signature(has_sdl: bool) -> str:
    """A digest of every flag the objects are about to be compiled with."""
    sim, lvgl = flags_for(has_sdl)
    return hashlib.sha256(
        (" ".join(sim) + "\n" + " ".join(lvgl)).encode("utf-8")).hexdigest()


def include_roots(has_sdl: bool) -> list[Path]:
    sim, _ = flags_for(has_sdl)
    return [Path(sim[index + 1]) for index, flag in enumerate(sim)
            if flag == "-I" and index + 1 < len(sim)]


def header_set(has_sdl: bool) -> str:
    """Fingerprint the headers sitting directly in each include root.

    A .d file names the headers a source already used, so editing one is caught.
    What it cannot see is a header that did not exist when the object was built:
    a new file earlier in the include path silently wins, and the stale object
    keeps answering. Names plus mtimes plus sizes are enough to notice.
    """
    parts = []
    for root in include_roots(has_sdl):
        if not root.is_dir():
            continue
        for header in sorted(root.glob("*.h")):
            try:
                info = header.stat()
            except OSError:
                continue
            parts.append(f"{header.name}:{info.st_mtime_ns}:{info.st_size}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def sync_flag_stamp(has_sdl: bool) -> tuple[bool, str]:
    """Keep objects in step with flags and with the set of available headers.

    make tracks timestamps, not options, so a changed flag would otherwise link
    stale objects and exit 0 with the old behaviour baked in - the failure mode the
    firmware build warns about. When either digest disagrees the object tree is
    dropped: a full rebuild (about 67 s) cannot silently answer the wrong question.
    """
    root = variant_dir(has_sdl)
    stamp = root / FLAG_STAMP
    wanted = [flag_signature(has_sdl), header_set(has_sdl)]
    if stamp.is_file():
        have = stamp.read_text(encoding="utf-8").split()
        if have == wanted:
            return True, ""
        if len(have) != len(wanted):
            reason = "stamp format changed"     # an older build.py wrote one line
        elif have[:1] != wanted[:1]:
            reason = "compile flags changed"
        else:
            reason = "include headers changed"
    else:
        reason = "no stamp yet"
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    stamp.write_text("\n".join(wanted) + "\n", encoding="utf-8")
    return False, reason


def dep_file(obj: Path) -> Path:
    """Where GCC's -MMD puts the dependency list.

    With `-o foo.o` the file is `foo.d`, not `foo.o.d` - the earlier version
    looked for the latter, never found it, and so rebuilt all 238 objects on
    every run (67 s to change one line of shim).
    """
    return obj.with_suffix(".d")


def parse_deps(obj: Path) -> list[Path]:
    """Prerequisites from a GCC dep file, including headers.

    Tracking only the .c file is not enough: editing a header would leave every
    object that includes it out of date while the build reports success, which
    is worse than being slow.
    """
    path = dep_file(obj)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    text = text.replace("\\\n", " ")
    if ": " in text:
        _, _, rest = text.partition(": ")
    else:
        _, _, rest = text.partition(":")
    deps = []
    for token in rest.split():
        if token.endswith((".c", ".h", ".hpp", ".inc")):
            deps.append(Path(token))
    return deps


def is_stale(src: Path, obj: Path, conf: Path) -> bool:
    dep = dep_file(obj)
    if not obj.exists() or not dep.exists():
        return True
    obj_time = obj.stat().st_mtime
    if obj_time < src.stat().st_mtime:
        return True
    if conf.exists() and obj_time < conf.stat().st_mtime:
        return True
    for include in parse_deps(obj):
        try:
            if include.stat().st_mtime > obj_time:
                return True
        except OSError:
            # A header the object was built against has gone. The compile might
            # still succeed by resolving the same name elsewhere - which is exactly
            # the case where keeping the object would answer with the old header.
            return True
    return False


def _objects_newer_than_exe(objects: list[Path], exe: Path) -> bool:
    """Relink only when an object is newer than the binary that holds it."""
    try:
        exe_time = exe.stat().st_mtime
    except OSError:
        return True
    for obj in objects:
        try:
            if obj.stat().st_mtime > exe_time:
                return True
        except OSError:
            return True        # a missing object means the link is not current
    return False


def compile_one(cc: str, src: Path, has_sdl: bool) -> tuple[Path, bool, str]:
    obj = object_for(src, has_sdl)
    obj.parent.mkdir(parents=True, exist_ok=True)
    sim_flags, lvgl_flags = flags_for(has_sdl)
    flags = lvgl_flags if str(src).startswith(str(LVGL_DIR)) else sim_flags
    proc = subprocess.run([cc] + flags + ["-c", str(src), "-o", str(obj)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        return obj, False, proc.stderr or proc.stdout
    return obj, True, ""


def link(cc: str, objects: list[Path], has_sdl: bool) -> int:
    out = output_dir() / exe_name()
    if has_sdl:
        # SDL_MAIN_HANDLED is defined in sim_tft_port.c, so SDL2main is not
        # needed; -lmingw32 must come first for the MinGW runtime symbols.
        # libSDL2.dll.a is preferred by the linker over the static libSDL2.a,
        # which keeps the link free of SDL's system-library dependencies.
        link_libs = ["-L", str(SDL_DIR / "lib"), "-lmingw32", "-lSDL2"]
    else:
        link_libs = []
    cmd = [cc, "-o", str(out), *[str(o) for o in objects], *link_libs, "-lm"]
    # 230+ object paths no longer fit a Windows command line (32,767 characters
    # and WinError 206 before that), so the object list goes through a response
    # file.  GCC's response-file reader treats backslash as an escape, so the
    # paths are written with forward slashes; it accepts those on Windows.
    rsp = output_dir() / "link.rsp"
    rsp.write_text(
        "\n".join(f'"{o.as_posix()}"' if " " in o.as_posix() else o.as_posix() for o in objects)
        + "\n",
        encoding="utf-8",
    )
    cmd = [cc, "-o", str(out), "@" + str(rsp), *link_libs, "-lm", "-Wl,--no-undefined"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        text = proc.stderr or proc.stdout
        print("[sim] link failed", file=sys.stderr)
        print(text, file=sys.stderr)
        # "cannot open output file ... Permission denied" reads like a filesystem
        # problem; in practice it means a simulator (or a soak) still has the
        # executable open, and Windows will not let the linker replace it.
        if "Permission denied" in text and out.is_file():
            print(f"[sim] {out.name} is locked: is a simulator still running? "
                  f"close it and build again (the objects are up to date)",
                  file=sys.stderr)
        return 2
    ensure_sdl_dll(has_sdl)
    return 0


def ensure_sdl_dll(has_sdl: bool) -> None:
    """Put SDL2.dll next to the executable this invocation owns.

    Part of "the build is usable", not of "we relinked": an up-to-date build with a
    missing DLL fails at startup with 0xC0000135 and no message at all, which reads
    like a broken simulator rather than a missing file.
    """
    if not has_sdl:
        return
    dll = SDL_DIR / "bin" / "SDL2.dll"
    if dll.is_file():
        shutil.copy2(dll, output_dir() / "SDL2.dll")


def selftest() -> int:
    """Check the flag stamp, which is the one guard standing between a -D change
    and a silently stale binary."""
    import tempfile

    global BUILD_DIR, EXTRA_DEFINES
    EXTRA_DEFINES = []
    plain = flag_signature(False)
    EXTRA_DEFINES = ["SIM_SELFTEST=1"]
    defined = flag_signature(False)
    assert plain != defined, "a new -D must change the signature"
    EXTRA_DEFINES = ["SIM_SELFTEST=1"]
    assert flag_signature(False) == defined, "the same flags must be stable"
    EXTRA_DEFINES = []

    original_build = BUILD_DIR
    try:
        with tempfile.TemporaryDirectory(prefix="sim-build-selftest-") as raw:
            BUILD_DIR = Path(raw)
            root = variant_dir(False)
            root.mkdir(parents=True, exist_ok=True)

            assert sync_flag_stamp(False) == (False, "no stamp yet"), "a fresh tree is not reusable"
            assert sync_flag_stamp(False)[0] is True, "the same flags stay reusable"

            # Objects built under the current stamp survive a matching build.
            stale_object = root / "leftover.o"
            stale_object.write_bytes(b"old")
            assert sync_flag_stamp(False)[0] is True
            assert stale_object.is_file(), "nothing is dropped when the flags match"

            EXTRA_DEFINES = ["SIM_SELFTEST=1"]
            assert sync_flag_stamp(False)[0] is False, "changed flags must invalidate"
            assert not stale_object.exists(), "changed flags must drop the old objects"
            assert (variant_dir(False) / FLAG_STAMP).is_file(), "the stamp is rewritten"
            EXTRA_DEFINES = []
            sync_flag_stamp(False)          # settle the stamp back on the real flags

            # A header added to an include root must invalidate too: a .d file cannot
            # name a header that did not exist when the object was built.
            include = SIM_DIR / "include"
            if include.is_dir():
                before = header_set(False)
                probe = include / "selftest_probe.h"
                probe.write_text("#define SIM_SELFTEST_PROBE 1\n", encoding="utf-8")
                try:
                    assert header_set(False) != before, "a new header must change the set"
                    stale_object.write_bytes(b"old")
                    reusable, why = sync_flag_stamp(False)
                    assert reusable is False and why == "include headers changed", why
                    assert not stale_object.exists(), "a new header must drop the objects"
                finally:
                    probe.unlink()
                    sync_flag_stamp(False)
    finally:
        BUILD_DIR = original_build

    print("[build] selftest ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="build the host simulator")
    ap.add_argument("--selftest", action="store_true",
                    help="check the flag stamp without compiling")
    ap.add_argument("--clean", action="store_true", help="remove build/ and exit")
    ap.add_argument("--verbose", action="store_true", help="print every compile line")
    ap.add_argument("--opt", default="2", choices=("0", "1", "2", "3", "s"),
                    help="optimisation level (default 2; other levels get their own "
                         "object tree and executable name)")
    ap.add_argument("--define", action="append", default=[], metavar="NAME[=VALUE]",
                    help="add a -D flag (repeatable); changing it rebuilds everything")
    ap.add_argument("--feature", action="append", default=[],
                    choices=sorted(FEATURE_SOURCES), metavar="NAME",
                    help="build an optional scene (repeatable): "
                         + ", ".join(sorted(FEATURE_SOURCES))
                         + "; writes build-demo/ instead of build/")
    ap.add_argument("--fetch-sdl", action="store_true",
                    help="prepare SDL2 first (tools/sdl2 zip, then the network); "
                         "without it this script never touches the network or unpacks")
    args = ap.parse_args()

    global OPT_LEVEL, EXTRA_DEFINES, FEATURES
    OPT_LEVEL = args.opt
    EXTRA_DEFINES = list(args.define)
    FEATURES = sorted(set(args.feature))

    if args.clean:
        targets = [output_dir()] if FEATURES else [BUILD_DIR, DEMO_BUILD_DIR]
        for target in targets:
            shutil.rmtree(target, ignore_errors=True)
        print("[sim] removed " + ", ".join(f"{t.name}/" for t in targets))
        return 0
    if args.selftest:
        return selftest()

    if args.fetch_sdl and not sdl_available():
        import fetch_sdl2
        fetch_sdl2.ensure_sdl2()
    cc = find_compiler()
    has_sdl = sdl_available()
    if FEATURES and not has_sdl:
        print("[sim] error: a feature build needs SDL2: tools/run.py prepares it, or run "
              "tools/fetch_sdl2.py / build.py --fetch-sdl; the demo scene runs its task "
              "on an SDL thread", file=sys.stderr)
        return 2
    sources = collect_sources()
    if not sources:
        print("[sim] error: no sources found", file=sys.stderr)
        return 2

    output_dir().mkdir(parents=True, exist_ok=True)
    conf = LVGL_CONF_DIR / "lv_conf.h"
    # Objects compiled with a different flag set are not reusable, whatever their
    # timestamps say; nor are they reusable when the set of headers on the include
    # path has changed under them.
    had_objects = any(variant_dir(has_sdl).rglob("*.o")) if variant_dir(has_sdl).exists() else False
    flags_match, reason = sync_flag_stamp(has_sdl)
    if not flags_match and had_objects:
        print(f"[sim] {reason}: dropping every object (make cannot see this)")

    t0 = time.time()
    # The staleness check stats thousands of headers, so it runs on the same pool
    # as the compiles: 238 dep files parsed serially cost about 4 s, which is the
    # difference between a one-second and a five-second no-op build.
    workers = min(32, (os.cpu_count() or 4) + 4)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        dirty = list(pool.map(
            lambda s: not flags_match or is_stale(s, object_for(s, has_sdl), conf),
            sources))
        pending = [s for s, stale in zip(sources, dirty) if stale]
        skipped = len(sources) - len(pending)
        failures: list[str] = []
        if pending:
            for obj, ok, err in pool.map(lambda s: compile_one(cc, s, has_sdl), pending):
                if args.verbose:
                    print(f"[sim] {'ok ' if ok else 'FAIL'} {obj.name}")
                if not ok:
                    failures.append(f"{obj.name}:\n{err}")
    if failures:
        print(f"[sim] {len(failures)} file(s) failed to compile", file=sys.stderr)
        for text in failures[:5]:
            print(text, file=sys.stderr)
        return 2

    rc = 0
    if pending or not (output_dir() / exe_name()).exists() or _objects_newer_than_exe(
            [object_for(s, has_sdl) for s in sources], output_dir() / exe_name()):
        rc = link(cc, [object_for(s, has_sdl) for s in sources], has_sdl)
    if rc != 0:
        return rc
    ensure_sdl_dll(has_sdl)

    elapsed = time.time() - t0
    backend = "sdl" if has_sdl else "headless-only"
    if not has_sdl:
        print("[sim] SDL2 not found: tools/run.py prepares it (tools/sdl2/*.zip, then the "
              "network); or run tools/fetch_sdl2.py / build.py --fetch-sdl")
    features = (" features=" + ",".join(FEATURES)) if FEATURES else ""
    print(
        f"[sim] backend={backend} sources={len(sources)} compiled={len(pending)} "
        f"up-to-date={skipped}{features} time={elapsed:.1f}s "
        f"-> {output_dir().name}/{exe_name()}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
