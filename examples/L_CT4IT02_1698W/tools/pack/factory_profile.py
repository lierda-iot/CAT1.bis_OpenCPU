"""The V02 factory candidate contract shared by the builder and publisher."""
from __future__ import annotations

import re


APP_ID = "app.factory"
PRESET_ID = "factory-v02"
V02 = {
    "board": "L_CT4IT02_1698W", "variant": "V02", "modem": "NT26F8D0",
    "modemPkg": "F8D_A", "hwV02": 1, "buildMode": "app",
}
PAGE_ORDER = ("baji", "record_card", "attitude", "location", "xiaozhi", "explore", "settings")
ICON_IDS = (
    "menu-icon-source-album", "menu-icon-source-recorder", "menu-icon-source-gsensor",
    "menu-icon-source-gnss", "menu-icon-source-settings", "menu-icon-source-ai-robot",
    "menu-icon-source-explore",
)
RECORD_SECONDS = 300
HOME_BOOT_MARKER = "[map] screen built hotspots=9"
BOOT_SPLASH_MARKER = "[boot-splash] loop=1 frames=30"
BOOT_SPLASH = {
    "mode": "gif", "bootOnly": True,
    "asset": "examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/lierda_boot_360x360_30f.gif",
    "assetBytes": 394837,
    "assetSha256": "24e77d2683dcccd046d5e297258cacc688a7cdc892ca89c88ca8792808f2d7c7",
    "frames": 30, "durationMs": 3000,
}
ON = (
    "APP_BAJI_EN", "APP_RECORD_CARD_EN", "APP_RECORD_CARD_OPUS_EN", "APP_ATTITUDE_EN",
    "APP_LOCATION_EN", "APP_XIAOZHI_EN", "APP_SETTINGS_EN", "APP_EXPLORE_EN",
    "APP_MENU_HOME_DUAL_EN", "APP_MENU_HOME_MAP", "APP_MENU_ICON_BITMAP_EN",
    "APP_MENU_AI_ROBOT_LABEL_EN", "APP_MENU_DRAWER_CLOCK_EN", "HWDEMO_GNSS_EN",
    "APP_BOOT_SPLASH_EN",
)
OFF = (
    "APP_WATCHFACE_EN", "APP_SALARY_EN", "APP_MP3_EN", "APP_POMODORO_EN", "APP_QUIZ_EN",
    "APP_TETRIS_EN", "APP_MISS_EN", "APP_AI_AGENT_MONITOR_EN", "APP_POSTER_EN",
    "APP_MENU_HOME_PERSIST_EN", "LVGL_SCRSHOT_EN", "APP_BOARD_MAP_SETTINGS_ICON_EN",
)


def validate_preset_contract(preset: dict) -> None:
    """Validate archived metadata without consulting mutable source files."""
    if not isinstance(preset, dict):
        raise ValueError("factory-v02.json must be an object")
    expected = {
        **V02,
        "schema": "lsdk-factory-preset/1", "id": PRESET_ID, "manualAsset": APP_ID,
        "layout": "board-map", "defaultHome": "board-map",
        "features": list(PAGE_ORDER), "menuOrder": list(PAGE_ORDER), "icons": list(ICON_IDS),
        "expectedAppRows": list(PAGE_ORDER[:-1]), "expectedSystemRows": ["settings"],
        "expectedDrawerEntries": len(PAGE_ORDER), "recordCardMaxSeconds": RECORD_SECONDS,
        "bootMarker": HOME_BOOT_MARKER, "bootSplashMarker": BOOT_SPLASH_MARKER,
    }
    for name, value in expected.items():
        actual = preset.get(name)
        if type(actual) is not type(value) or actual != value:
            raise ValueError(f"factory-v02.json.{name} does not match the factory profile")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(preset.get("version", ""))):
        raise ValueError("factory-v02.json.version must be x.y.z")
    if not re.fullmatch(r"out/bd/[a-z0-9][a-z0-9-]{0,31}", str(preset.get("buildOutput", ""))):
        raise ValueError("preset.buildOutput must be a named directory under out/bd/")

    switches = preset.get("switches")
    if not isinstance(switches, dict):
        raise ValueError("preset.switches must be an object")
    expected_switches = dict.fromkeys(ON, "y") | dict.fromkeys(OFF, "n")
    extra = switches.keys() - expected_switches.keys()
    if extra:
        raise ValueError("unsupported factory switch: " + ", ".join(sorted(extra)))
    for name, value in expected_switches.items():
        if switches.get(name) != value:
            raise ValueError(f"preset requires {name}={value}")

    boot = preset.get("bootSplash")
    if not isinstance(boot, dict) or boot.keys() != BOOT_SPLASH.keys():
        raise ValueError("factory-v02.json.bootSplash must describe the approved GIF")
    for name, value in BOOT_SPLASH.items():
        if type(boot[name]) is not type(value) or boot[name] != value:
            raise ValueError(f"factory-v02.json.bootSplash.{name} does not match the approved GIF")
