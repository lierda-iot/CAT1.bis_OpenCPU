"""Boot splash and other baked-in assets.

Red here means the flash payload and the switch that selects it drifted
apart, which shows up as a black screen on boot.

Since the app-layer migration the splash is an app (app/src/app_boot_splash) with
two roles: the asset plays on the raw panel before LVGL takes it (user_main calls
boot_splash_play_asset()), and the same app is a menu cell that shows the frame
and what the boot recorded. These cases keep both roles wired.
"""

import re
from .helpers import (BOOT_SPLASH_ASSET_ROOT, BOOT_SPLASH_DIR, BOOT_SPLASH_STATIC_BYTES, Case, FAIL, PASS, PROJECT_CONFIG, PROJECT_DIR, PROJECT_MAKEFILE, REPO_ROOT, WARN, _boot_splash_config_default, _build_mode_arms, _read, _strip_c_comments, re, record)

APP_SRC = "app/src/app_boot_splash"
LOW_LEVEL_FILES = ("boot_splash.c", "boot_splash_panel.c", "boot_splash_gif.c")


def case_boot_splash_switch_default(ctx):
    """The splash switch exists and is off by default.

    APP_BOOT_SPLASH_EN turns the app on, APP_BOOT_SPLASH_MODE selects gif or
    static at build time, BOOT_SPLASH_ASSET overrides the default payload and
    BOOT_ASSET_TAG labels the evidence lines. Boot splash is a boot asset, not
    a menu app; the old separate boot-only switch is intentionally gone. A
    missing config default silently keeps the feature off for every other
    build, so the defaults are part of the wiring."""
    cid = "l0_boot_splash_switch_default"
    checks = (
        ("enable switch", "APP_BOOT_SPLASH_EN", "n"),
        ("mode switch", "APP_BOOT_SPLASH_MODE", "gif"),
        ("asset override", "BOOT_SPLASH_ASSET", ""),
        ("asset tag", "BOOT_ASSET_TAG", "default"),
    )
    all_ok = True
    for label, name, want in checks:
        value = _boot_splash_config_default(name)
        ok = value == want
        record(ctx, cid, "config default %s" % label,
               "%s ?= %s" % (name, want if want else "(empty)"),
               "%s ?= %s" % (name, value if value is not None else "<missing>"),
               "ok" if ok else "wrong", ok)
        all_ok = all_ok and ok
    old_switch = _boot_splash_config_default("APP_BOOT_SPLASH_BOOT_ONLY_EN")
    old_gone = old_switch is None
    record(ctx, cid, "legacy boot-only switch removed",
           "APP_BOOT_SPLASH_BOOT_ONLY_EN absent from config",
           "absent" if old_gone else "still %s" % old_switch,
           "ok" if old_gone else "wrong", old_gone)
    all_ok = all_ok and old_gone
    if not all_ok:
        return FAIL, ("config defaults are incomplete for APP_BOOT_SPLASH_* "
                      "(need EN=n, MODE=gif, empty asset, tag=default)")
    return PASS, ("APP_BOOT_SPLASH_EN ?= n, MODE ?= gif, asset override empty, "
                  "BOOT_ASSET_TAG ?= default; legacy boot-only switch gone")


def case_boot_splash_makefile_wiring(ctx):
    """The app is wired once, inside the app arm, with both modes.

    Three base objects (glue/panel/asset) plus the menu cell, and the GIF backend
    only for MODE=gif. `-Wa,-I$(TOP)` is mandatory because .incbin is resolved by
    the assembler, not the compiler cwd (measured 2026-10-30: without it the
    build fails with "Error: file not found: examples/..." under rules/Makefile).
    """
    cid = "l0_boot_splash_makefile_wiring"
    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, cid, "locate demo/app arms",
               "ifeq demo ... else ifeq app ...", "missing", "wrong", False)
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"

    whole = _read(PROJECT_MAKEFILE)
    dir_var = "APP_BOOT_SPLASH_DIR := $(APP_DIR)/src/app_boot_splash"
    has_dir = dir_var in whole
    record(ctx, cid, "check directory variable", dir_var,
           "present" if has_dir else "absent", "ok" if has_dir else "wrong",
           has_dir)

    checks = (
        ("switch block", "ifeq ($(APP_BOOT_SPLASH_EN), y)"),
        ("glue object", "$(APP_BOOT_SPLASH_DIR)/boot_splash.o"),
        ("panel object", "$(APP_BOOT_SPLASH_DIR)/boot_splash_panel.o"),
        ("asset object", "$(APP_BOOT_SPLASH_DIR)/boot_splash_asset.o"),
        ("include path", "CFLAGS_INC += -I $(APP_BOOT_SPLASH_DIR)"),
        ("enable define", "CFLAGS_DEFS += -DAPP_BOOT_SPLASH_EN"),
        ("tag define",
         "CFLAGS_DEFS += -DBOOT_ASSET_TAG='\"$(BOOT_ASSET_TAG)\"'"),
        ("assembler include path", "CFLAGS += -Wa,-I$(TOP)"),
        ("static mode branch", "ifeq ($(APP_BOOT_SPLASH_MODE), static)"),
        ("static mode define", "CFLAGS_DEFS += -DBOOT_SPLASH_MODE_STATIC"),
        ("gif mode branch", "else ifeq ($(APP_BOOT_SPLASH_MODE), gif)"),
        ("gif backend object",
         "$(APP_BOOT_SPLASH_DIR)/boot_splash_gif.o"),
        ("invalid mode error",
         "$(error APP_BOOT_SPLASH_MODE must be gif or static)"),
        ("asset override define",
         "CFLAGS_DEFS += -DBOOT_SPLASH_ASSET='\"$(BOOT_SPLASH_ASSET)\"'"),
    )
    # `-Wa,-I$(TOP)` is a build-wide flag the audio demo shares, so it only has to
    # be present in the app arm; everything else must not leak into demo.
    shared_needles = ("CFLAGS += -Wa,-I$(TOP)",)
    all_in_app = True
    for name, needle in checks:
        in_app = needle in app_arm
        in_demo = needle in demo_arm
        ok = in_app and (needle in shared_needles or not in_demo)
        record(ctx, cid, "check %s" % name,
               "%s in the app arm" % needle,
               "app=%s demo=%s" % (in_app, in_demo),
               "ok" if ok else "wrong", ok)
        all_in_app = all_in_app and ok

    n_blocks = whole.count("ifeq ($(APP_BOOT_SPLASH_EN), y)")
    record(ctx, cid, "check one enable block",
           "exactly 1 'ifeq ($(APP_BOOT_SPLASH_EN), y)' in the Makefile",
           "count=%d" % n_blocks, "ok" if n_blocks == 1 else "wrong",
           n_blocks == 1)

    global_checks = ()
    all_global = True
    for name, needle in global_checks:
        ok = needle in whole
        record(ctx, cid, "check %s" % name, needle, "present" if ok else "missing",
               "ok" if ok else "wrong", ok)
        all_global = all_global and ok

    removed = ("app_boot_splash.o", "APP_BOOT_SPLASH_MENU_EN",
               "APP_BOOT_SPLASH_BOOT_ONLY_EN",
               "_APP_BOOT_SPLASH_MENU_EFFECTIVE", "_APP_MAP_BOOT_SPLASH")
    for needle in removed:
        ok = needle not in whole
        record(ctx, cid, "removed %s" % needle,
               "not present in the Makefile", "present" if ok else "still present",
               "ok" if ok else "wrong", ok)
        all_global = all_global and ok

    static_at = app_arm.find("ifeq ($(APP_BOOT_SPLASH_MODE), static)")
    gif_at = app_arm.find("else ifeq ($(APP_BOOT_SPLASH_MODE), gif)")
    error_at = app_arm.find(
        "$(error APP_BOOT_SPLASH_MODE must be gif or static)")
    ordered = 0 <= static_at < gif_at < error_at
    record(ctx, cid, "check mode branch order",
           "static branch, then gif branch, then the invalid-mode $(error)",
           "static@%d gif@%d error@%d" % (static_at, gif_at, error_at),
           "ok" if ordered else "wrong", ordered)

    if not has_dir:
        return FAIL, "APP_BOOT_SPLASH_DIR is not defined at the top of the Makefile"
    if not all_in_app:
        return FAIL, ("boot-splash wiring is incomplete or leaks into the demo "
                      "arm; expected every entry inside BUILD_MODE=app")
    if not all_global:
        return FAIL, "boot-only/menu switch decoupling is incomplete in the Makefile"
    if n_blocks != 1:
        return FAIL, ("expected exactly one APP_BOOT_SPLASH_EN block, found %d"
                      % n_blocks)
    if not ordered:
        return FAIL, "MODE static/gif branches or the invalid-mode $(error) are out of order"
    return PASS, ("one app-arm block, three boot objects, both modes, "
                  "-Wa,-I$(TOP), asset override hook; no menu coupling")


def case_boot_splash_core_seam_and_task(ctx):
    """The splash has a pure core seam and one pre-first-frame caller.

    The seam is what the host test compiles. The caller is the whole point of the
    app form: user_main plays the asset before LVGL owns the panel, so the
    product's first frame is the logo. 0demo_main must no longer dispatch a splash
    task - there is no demo thread in an app build."""
    cid = "l0_boot_splash_core_seam_and_task"
    core = BOOT_SPLASH_DIR / "boot_splash_core.h"
    core_ok = core.is_file()
    record(ctx, cid, "core seam present", str(core.relative_to(PROJECT_DIR)),
           "present" if core_ok else "missing",
           "ok" if core_ok else "wrong", core_ok)

    user_main = _read(PROJECT_DIR / "app/src/user_main.c")
    guarded = "#if APP_BOOT_SPLASH_EN" in user_main
    plays = "boot_splash_play_asset()" in user_main
    lvgl_start = re.search(r"\blvgl_init(?:_checked)?\(\)", user_main)
    before_lvgl = bool(plays and lvgl_start
                       and user_main.find("boot_splash_play_asset()") < lvgl_start.start())
    record(ctx, cid, "user_main plays the asset before LVGL",
           "boot_splash_play_asset() inside #if APP_BOOT_SPLASH_EN, before LVGL startup",
           "guarded=%s call=%s before_lvgl=%s" % (guarded, plays, before_lvgl),
           "ok" if (guarded and plays and before_lvgl) else "wrong",
           guarded and plays and before_lvgl)

    demo_main = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    no_dispatch = "boot_splash" not in demo_main
    record(ctx, cid, "demo dispatch no longer starts a splash task",
           "0demo_main.c names no boot_splash", "named" if not no_dispatch else "clean",
           "ok" if no_dispatch else "wrong", no_dispatch)

    splash_c = _read(BOOT_SPLASH_DIR / "boot_splash.c")
    task_ok = ("boot_splash_service_thread" in _read(BOOT_SPLASH_DIR / "app_boot_splash.h")
               and "boot_splash_play_asset" in splash_c)
    record(ctx, cid, "demo entry point still exists behind the same core",
           "boot_splash_service_thread() plays the same asset",
           "present" if task_ok else "missing",
           "ok" if task_ok else "wrong", task_ok)

    if not core_ok:
        return FAIL, "core seam boot_splash_core.h missing"
    if not (guarded and plays and before_lvgl):
        return FAIL, "user_main does not play the boot asset before LVGL"
    if not no_dispatch:
        return FAIL, "0demo_main.c still dispatches a splash task"
    if not task_ok:
        return FAIL, "the demo entry point or the shared play function is missing"
    return PASS, ("core seam present, user_main plays the asset before LVGL startup, "
                  "no demo dispatch, demo entry shares the same core")


def case_boot_splash_asset_incbin(ctx):
    """Both payloads are embedded verbatim with repo-relative .incbin paths.

    The default GIF and the pre-composed 360x360 RGB565 frame must resolve from
    the project (the assembler resolves them through -Wa,-I$(TOP)). A static build
    whose frame changed size paints half a panel, so the byte count is asserted
    here with the payload."""
    cid = "l0_boot_splash_asset_incbin"
    asset_c = BOOT_SPLASH_DIR / "boot_splash_asset.c"
    if not asset_c.is_file():
        return FAIL, "boot_splash_asset.c missing"
    text = _read(asset_c)
    gif = "examples/L_CT4IT02_1698W/%s/assets/lierda_boot_360x360_30f.gif" % APP_SRC
    static = ("examples/L_CT4IT02_1698W/%s/assets/"
              "lierda_logo_360x360.rgb565" % APP_SRC)
    embeds_gif = '.incbin \\"%s\\"' % gif in text
    embeds_static = '.incbin \\"%s\\"' % static in text
    override = "#ifdef BOOT_SPLASH_ASSET" in text
    record(ctx, cid, "embed both defaults",
           "GIF + RGB565 .incbin paths point at the app's assets/",
           "gif=%s static=%s override=%s" % (embeds_gif, embeds_static, override),
           "ok" if (embeds_gif and embeds_static and override) else "wrong",
           embeds_gif and embeds_static and override)

    assets = BOOT_SPLASH_DIR / "assets"
    frame = assets / "lierda_logo_360x360.rgb565"
    size = frame.stat().st_size if frame.is_file() else 0
    size_ok = size == BOOT_SPLASH_STATIC_BYTES
    record(ctx, cid, "static frame size",
           "%d B (360x360 RGB565)" % BOOT_SPLASH_STATIC_BYTES,
           "%d B" % size, "ok" if size_ok else "wrong", size_ok)

    nordic = (assets / "nordic_logo_360.gif").is_file()
    record(ctx, cid, "alternate asset present", "nordic GIF in assets/",
           "present" if nordic else "missing", "ok" if nordic else "wrong", nordic)
    default_file = (assets / "lierda_boot_360x360_30f.gif").is_file()
    record(ctx, cid, "default GIF present", "compressed default GIF in assets/",
           "present" if default_file else "missing", "ok" if default_file else "wrong",
           default_file)

    if not (embeds_gif and embeds_static and override):
        return FAIL, "the embedded asset paths do not point at the app's assets/"
    if not size_ok:
        return FAIL, "static frame is %d B, expected %d" % (
            size, BOOT_SPLASH_STATIC_BYTES)
    if not nordic:
        return FAIL, "nordic_logo_360.gif is missing from the app's assets/"
    if not default_file:
        return FAIL, "lierda_boot_360x360_30f.gif is missing from the app's assets/"
    return PASS, "compressed default GIF + 259200 B static frame embedded verbatim, override hook present"


def case_boot_splash_no_lvgl_dependency(ctx):
    """The raw play path never touches LVGL.

    That is what lets it run before lv_init() and before the display driver
    exists. The decode/write pair is GifD_* (VPU) + liot_lcd_*; any lvgl.h include
    in those three files would make the boot path depend on a display that is not
    up yet."""
    cid = "l0_boot_splash_no_lvgl_dependency"
    needed = ("GifD_Create", "GifD_DecodeInfo", "GifD_SetCanvas",
              "GifD_DecodeImage", "GifD_Destroy", "board_display_lcd_init",
              "liot_lcd_write", "liot_lcd_set_brightness")
    combined = ""
    lvgl_includes = []
    for name in LOW_LEVEL_FILES:
        path = BOOT_SPLASH_DIR / name
        if not path.is_file():
            record(ctx, cid, "file %s" % name, "present", "missing", "wrong", False)
            continue
        text = _strip_c_comments(_read(path))
        combined += text
        if re.search(r'#include\s+"lvgl\.h"', text):
            lvgl_includes.append(name)
    missing = [n for n in needed if n not in combined]
    ok = not missing and not lvgl_includes
    record(ctx, cid, "check the low-level path",
           "GifD_* + liot_lcd_* only, no lvgl.h in %s"
           % ", ".join(LOW_LEVEL_FILES),
           "missing=%s lvgl=%s" % (missing, lvgl_includes),
           "ok" if ok else "wrong", ok)
    if missing:
        return FAIL, ("the low-level decode/write path is incomplete: missing %s"
                      % ", ".join(missing))
    if lvgl_includes:
        return FAIL, ("the boot path includes lvgl.h in %s - it must run before "
                      "lv_init()" % ", ".join(lvgl_includes))
    return PASS, "no LVGL dependency; GifD + liot_lcd_* drive the panel directly"


def case_boot_splash_log_arg_budget(ctx):
    """One log prefix, every format newline-terminated, at most four values.

    liot_trace drops arguments past the fourth, so a five-field format would
    silently lose the tail of a boot-evidence line. The prefix is pinned so the
    L2 golden strings and every documented capture keep matching."""
    cid = "l0_boot_splash_log_arg_budget"
    prefix = "[boot-splash]"
    worst = 0
    bad_newline = []
    liot_calls = 0
    for name in LOW_LEVEL_FILES:
        path = BOOT_SPLASH_DIR / name
        if not path.is_file():
            return FAIL, "%s missing" % name
        text = _read(path)
        if (name == "boot_splash.c" and
                'BOOT_SPLASH_LOG_PREFIX "%s"' % prefix not in text):
            return FAIL, "the log prefix %s is not pinned in boot_splash.c" % prefix
        for match in re.finditer(r'liot_trace\(\s*((?:"[^"]*"\s*)+)', text):
            fmt = "".join(re.findall(r'"([^"]*)"', match.group(1)))
            liot_calls += 1
            if not fmt.endswith("\\n"):
                bad_newline.append("%s:%r" % (name, fmt[-20:]))
            worst = max(worst, fmt.count("%") - fmt.count("%%"))
    ok = not bad_newline and 0 < worst <= 4 and liot_calls > 0
    record(ctx, cid, "check log formats",
           "%s pinned in all backends, every format ends with \\n, worst "
           "conversion count <= 4" % prefix,
           "calls=%d worst=%d bad_newline=%d"
           % (liot_calls, worst, len(bad_newline)),
           "ok" if ok else "wrong", ok)
    if not liot_calls:
        return FAIL, "no liot_trace() calls found in the boot splash backends"
    if bad_newline:
        return FAIL, "formats without a trailing newline: %s" % "; ".join(bad_newline[:3])
    if worst > 4:
        return FAIL, ("a format uses %d dynamic values; liot_trace keeps 4"
                      % worst)
    return PASS, ("%s pinned in all backends, every format ends with \\n, "
                  "worst conversion count = %d" % (prefix, worst))


def case_boot_splash_host_test_registered(ctx):
    """The pure core has a runnable host test, and its two lists agree.

    `make list-tests` is what a smoke gate reads, so it must name exactly the
    cases main() runs; a test added to one list and not the other is invisible
    until someone tries to select it."""
    cid = "l0_boot_splash_host_test_registered"
    tests_mk = _read(PROJECT_DIR / "tests/Makefile")
    rel = "%s/test" % APP_SRC
    hits = len(re.findall(r"^MODULE_MAP \+= \w+:%s$" % re.escape(rel),
                          tests_mk, re.M))
    registered = hits == 1
    record(ctx, cid, "module registered once", "MODULE_MAP += splash:%s" % rel,
           "count=%d" % hits, "ok" if registered else "wrong", registered)

    test_dir = BOOT_SPLASH_DIR / "test"
    test_mk = _read(test_dir / "Makefile") if (test_dir / "Makefile").is_file() else ""
    test_src = (_read(test_dir / "test_boot_splash_core.c")
                if (test_dir / "test_boot_splash_core.c").is_file() else "")
    listed = sorted(re.findall(r'"(test_[a-z0-9_]+)"', test_mk))
    executed = sorted(re.findall(r"RUN_TEST\((test_[a-z0-9_]+)\)", test_src))
    agree = bool(listed) and listed == executed
    readme = (test_dir / "README.md").is_file()
    record(ctx, cid, "list-tests matches RUN_TEST",
           "test/Makefile list-tests == main() RUN_TEST, README present",
           "listed=%d run=%d readme=%s" % (len(listed), len(executed), readme),
           "ok" if agree and readme else "wrong", agree and readme)

    if not registered:
        return FAIL, "tests/Makefile does not register the splash host test exactly once"
    if not (agree and readme):
        return FAIL, ("splash test manifest is inconsistent: list-tests=%d "
                      "RUN_TEST=%d readme=%s" % (len(listed), len(executed), readme))
    return PASS, "host test module registered, runnable triple and README present"


def case_boot_splash_no_legacy_switches(ctx):
    """The old demo switch names are gone, not aliased.

    The plan's rule is a hard cut: an image that still understood
    HWDEMO_BOOT_SPLASH_* would let a stale command line quietly build the old
    shape. The app switch is the only one left."""
    cid = "l0_boot_splash_no_legacy_switches"
    legacy = ("HWDEMO_BOOT_SPLASH_EN", "HWDEMO_BOOT_SPLASH_MODE",
              "HWDEMO_BOOT_SPLASH_SHOT_EN")
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    demo_main = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    found = []
    for name in legacy:
        for where, text in (("config", cfg), ("Makefile", mk),
                            ("0demo_main.c", demo_main)):
            if name in text:
                found.append("%s in %s" % (name, where))
    thread = "liot_boot_splash_demo_thread" in demo_main or \
        "liot_boot_splash_demo_thread" in mk
    if thread:
        found.append("liot_boot_splash_demo_thread still referenced")
    ok = not found
    record(ctx, cid, "check legacy names", "no HWDEMO_BOOT_SPLASH_* / demo thread",
           "; ".join(found) if found else "none", "ok" if ok else "wrong", ok)
    if not ok:
        return FAIL, "legacy boot-splash names still present: %s" % "; ".join(found[:3])
    return PASS, "config/Makefile/0demo_main.c contain neither legacy switch"


def case_boot_splash_no_menu_cell(ctx):
    """The splash is a boot asset only; it must not consume a menu row/slot."""
    cid = "l0_boot_splash_no_menu_cell"
    page_c = BOOT_SPLASH_DIR / "app_boot_splash.c"
    page_gone = not page_c.is_file()
    record(ctx, cid, "menu page removed", "app_boot_splash.c is not compiled",
           "absent" if page_gone else "present", "ok" if page_gone else "wrong",
           page_gone)

    menu_c = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    header = _read(BOOT_SPLASH_DIR / "app_boot_splash.h")
    row_gone = ("APP_BOOT_SPLASH_MENU_EN" not in menu_c
                and "app_boot_splash_desc" not in menu_c
                and "app_boot_splash/app_boot_splash.h" not in menu_c)
    record(ctx, cid, "no menu row", "app_menu.c has no boot splash app row",
           "clean" if row_gone else "still registered", "ok" if row_gone else "wrong",
           row_gone)

    header_gone = "app_boot_splash_desc" not in header
    record(ctx, cid, "no menu descriptor API", "header exposes no app_desc_t row",
           "clean" if header_gone else "still declared",
           "ok" if header_gone else "wrong", header_gone)
    if not page_gone:
        return FAIL, "app_boot_splash.c still exists; boot splash must not be a menu cell"
    if not row_gone:
        return FAIL, "app_menu.c still registers the boot splash menu row"
    if not header_gone:
        return FAIL, "app_boot_splash.h still declares the menu descriptor"
    return PASS, "boot splash is a boot asset with no menu row, slot, or page"


def case_boot_splash_standalone_contract(ctx):
    """Boot splash is bounded with other apps and persists when it is alone."""
    cid = "l0_boot_splash_standalone_contract"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    features = _read(PROJECT_DIR / "app/inc/app_features.h")
    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    gif = _read(BOOT_SPLASH_DIR / "boot_splash_gif.c")
    splash = _read(BOOT_SPLASH_DIR / "boot_splash.c")
    core = _read(BOOT_SPLASH_DIR / "boot_splash_core.h")

    checks = [
        ("legacy switches removed",
         all("APP_BOOT_SPLASH_BOOT_ONLY_EN" not in text and
             "APP_BOOT_SPLASH_MENU_EN" not in text
             for text in (cfg, mk, features, menu))),
        ("standalone macro uses menu surfaces",
         "APP_BOOT_SPLASH_STANDALONE" in features
         and "APP_ENABLED_COUNT + APP_SETTINGS_EN" in features
         and "APP_BOOT_SPLASH_MENU_EN" not in features),
        ("bounded playback exists",
         "#define BOOT_SPLASH_BOOT_MAX_MS 3500u" in core
         and "splash_boot_should_stop" in core
         and "BOOT_SPLASH_BOOT_MAX_MS" in gif
         and "!APP_BOOT_SPLASH_STANDALONE" in gif
         and "app_features.h" in gif
         and "stop reason=complete" in gif
         and "stop reason=deadline" in gif),
        ("standalone keeps panel",
         "!APP_BOOT_SPLASH_STANDALONE" in splash
         and "handoff modes=gif" in splash
         and "handoff modes=static" in splash
         and "BOOT_SPLASH_IDLE_SLEEP_S" in splash),
    ]
    all_ok = True
    for name, ok in checks:
        record(ctx, cid, name, "boot-only contract holds", "ok" if ok else "missing",
               "ok" if ok else "wrong", ok)
        all_ok = all_ok and ok
    if not all_ok:
        return FAIL, "boot splash standalone/bounded mode contract is incomplete"
    return PASS, ("legacy menu/boot-only switches gone; bounded with other apps, "
                  "persistent standalone, menu slot never used")


CASES = [
    Case("l0_boot_splash_switch_default", "L0", case_boot_splash_switch_default),
    Case("l0_boot_splash_makefile_wiring", "L0", case_boot_splash_makefile_wiring),
    Case("l0_boot_splash_core_seam_and_task", "L0", case_boot_splash_core_seam_and_task),
    Case("l0_boot_splash_asset_incbin", "L0", case_boot_splash_asset_incbin),
    Case("l0_boot_splash_no_lvgl_dependency", "L0", case_boot_splash_no_lvgl_dependency),
    Case("l0_boot_splash_log_arg_budget", "L0", case_boot_splash_log_arg_budget),
    Case("l0_boot_splash_host_test_registered", "L0", case_boot_splash_host_test_registered),
    Case("l0_boot_splash_no_legacy_switches", "L0", case_boot_splash_no_legacy_switches),
    Case("l0_boot_splash_no_menu_cell", "L0", case_boot_splash_no_menu_cell),
    Case("l0_boot_splash_standalone_contract", "L0", case_boot_splash_standalone_contract),
]
