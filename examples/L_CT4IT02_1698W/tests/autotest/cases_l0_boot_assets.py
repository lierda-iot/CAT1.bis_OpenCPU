"""Build-local boot assets: keep defaults and force dependent units to rebuild."""
import hashlib

from common import Case, FAIL, PASS, PROJECT_DIR, record

SPLASH_DIR = PROJECT_DIR / "app/src/app_boot_splash"
ASSETS = SPLASH_DIR / "assets"
STATIC_FRAME = ASSETS / "lierda_logo_360x360.rgb565"
STATIC_BYTES = 259200
STATIC_SHA256 = ("dc5295dc72e39510a3497f6c81dd407f7fd7c444754002727218d662"
                 "11be18af")


def case_boot_asset_overrides(ctx):
    makefile = (PROJECT_DIR / "Makefile").read_text(encoding="utf-8")
    splash = (SPLASH_DIR / "boot_splash.c").read_text(encoding="utf-8")
    asset = (SPLASH_DIR / "boot_splash_asset.c").read_text(encoding="utf-8")
    gif = (SPLASH_DIR / "boot_splash_gif.c").read_text(encoding="utf-8")
    default_gif = ("examples/L_CT4IT02_1698W/app/src/app_boot_splash/"
                   "assets/lierda_boot_360x360_30f.gif")
    default_static = ("examples/L_CT4IT02_1698W/app/src/app_boot_splash/"
                      "assets/lierda_logo_360x360.rgb565")
    static_bytes = STATIC_FRAME.read_bytes() if STATIC_FRAME.is_file() else b""
    checks = {
        "static frame is the 259200 B default":
            STATIC_FRAME.is_file() and len(static_bytes) == STATIC_BYTES,
        "static frame sha256":
            bool(static_bytes) and
            hashlib.sha256(static_bytes).hexdigest() == STATIC_SHA256,
        "GIF override consumed": '#ifdef BOOT_SPLASH_ASSET' in asset,
        "static mode branch": 'BOOT_SPLASH_MODE_STATIC' in asset,
        # The directive sits inside a C string literal: the source reads
        # \" ... \", not a bare quoted path.
        "default Lierda GIF is embedded":
            f'.incbin \\"{default_gif}\\"' in asset,
        "default static frame is embedded":
            f'.incbin \\"{default_static}\\"' in asset,
        "default GIF, static frame and Nordic GIF exist": all(
            (ASSETS / name).is_file()
            for name in ("lierda_boot_360x360_30f.gif",
                         "lierda_logo_360x360.rgb565",
                         "nordic_logo_360.gif")),
        "static path paints the whole frame": all(
            needle in splash
            for needle in ("boot_splash_asset_size", "splash_panel_write_ro")),
        "GIF path decodes the embedded asset": all(
            needle in gif
            for needle in ("boot_splash_asset_data", "GifD_DecodeInfo")),
        "build parameters": all(name in makefile for name in
                                ('$(BOOT_SPLASH_ASSET)', '$(BOOT_ASSET_TAG)',
                                 '$(APP_BOOT_SPLASH_MODE)')),
        "numeric display switch aliases": all(
            'ifeq ($(' + name + '),1)' in makefile and
            'override ' + name + ' := y' in makefile and
            'override ' + name + ' := n' in makefile
            for name in ('APP_BOOT_SPLASH_EN',)),
        "forced dependent units": '.PHONY: FORCE_BOOT_ASSET' in makefile and
                                 '$(CUSTOM_COBJS)): FORCE_BOOT_ASSET' in makefile,
    }
    for name, ok in checks.items():
        record(ctx, "l0_boot_asset_overrides", name, "build-local resource contract",
               "present", "present" if ok else "missing", ok)
    failed = [name for name, ok in checks.items() if not ok]
    return (FAIL, ", ".join(failed)) if failed else (PASS, "default/override/rebuild contracts present")


def case_boot_splash_display_handoff(ctx):
    """The splash hands its live LCD handle to LVGL without a white flash."""
    cid = "l0_boot_splash_display_handoff"
    display = (PROJECT_DIR / "driver/src/display/board_display.c").read_text(encoding="utf-8")
    splash = (SPLASH_DIR / "boot_splash.c").read_text(encoding="utf-8")
    panel = (SPLASH_DIR / "boot_splash_panel.c").read_text(encoding="utf-8")
    lvgl = (PROJECT_DIR / "driver/src/lvgl/lvgl.c").read_text(encoding="utf-8")
    guard = lvgl.find("if (!g_lcd_adopted_from_splash)")
    clear = lvgl.find("liot_lcd_clear_screen(lv_lcd, WHITE)")
    checks = {
        "gives the live LCD handle a handoff API": (
            "board_display_handoff_lcd(" in display
            and "board_display_take_handoff_lcd(" in display),
        "boot splash initializes the panel dark": (
            "board_display_lcd_init_dark(&cfg, DEMO_LOG_PREFIX)" in panel
            and "return board_display_lcd_init_impl(cfg, log_tag, true)" in display
            and "dark_start ? L_IO_LOW : L_IO_HIGH" not in display
            and "L_IO_OUTPUT," in display
            and "L_IO_HIGH," in display
            and "liot_pwm_set_duty_cycle(LIOT_PWM_0, 1000u)" in display
            and "LIOT_LCD_NO_BACKLIGHT" in display
            and "Liot_GpioInitDirect(cfg->interface.blk.pin, L_IO_OUTPUT, L_IO_LOW" in display
            and "board_display_pwm_off_init(&saved_blk)" in display
            and "#if !LIOT_BOARD_EC718_L_CT4IT02_HW_V02" in display
            and "if (!board_display_backlight_off())" in display
            and "liot_lcd_set_brightness(lcd, 100u)" not in display
            and "liot_lcd_set_brightness(g_splash_lcd, 100u)" not in panel
            and "board_display_backlight_off();" in panel
            and "DEMO_PANEL_SETTLE_MS 33u" in panel
            and "liot_rtos_task_sleep_ms(DEMO_PANEL_SETTLE_MS)" in panel
            and "board_display_backlight_enable" in display
            and "board_display_backlight_enable();" in panel),
        "splash hands the opened panel to LVGL": (
            "void splash_panel_handoff(void)" in panel
            and splash.count("splash_panel_handoff();") >= 2
            and "board_display_handoff_lcd(g_splash_lcd)" in panel),
        "LVGL takes the handoff handle": (
            "board_display_take_handoff_lcd()" in lvgl
            and "[lvgl] lcd adopted from boot splash" in lvgl),
        "adopted splashes skip the white clear":
            guard >= 0 and clear > guard
            and lvgl.count("liot_lcd_clear_screen(lv_lcd, WHITE)") == 1,
        "first map frame is forced to full coverage":
            "disp_drv.full_refresh = 1u;" not in lvgl
            and "disp_drv.full_refresh = 0u;" not in lvgl
            and "lv_obj_invalidate(lv_scr_act())" in lvgl
            and "lv_task_handler();" in lvgl,
        "brightness is unified and not changed during handoff":
            "#define BOOT_SPLASH_BRIGHTNESS 80u" in (
                SPLASH_DIR / "boot_splash_core.h").read_text(encoding="utf-8")
            and "#define LVGL_PORT_BACKLIGHT_DEFAULT 80u" in lvgl
            and "board_display_backlight_hw_level(s_backlight_percent)" in lvgl
            and "board_display_backlight_hw_level(percent)" in lvgl
            and "board_display_backlight_hw_level(level)" in panel
            and "g_adopted_backlight_pending" not in lvgl
            and "board_display_backlight_enable();" not in lvgl,
    }
    failed = []
    for name, ok in checks.items():
        record(ctx, cid, name, "display handoff/transition contract",
               "present" if ok else "missing", "present" if ok else "missing", ok)
        if not ok:
            failed.append(name)
    if failed:
        return FAIL, ", ".join(failed)
    return PASS, "LCD handle handed off once; white clear skipped for splash; full first frame; backlight deferred"


CASES = [
    Case("l0_boot_asset_overrides", "L0", case_boot_asset_overrides),
    Case("l0_boot_splash_display_handoff", "L0", case_boot_splash_display_handoff),
]
