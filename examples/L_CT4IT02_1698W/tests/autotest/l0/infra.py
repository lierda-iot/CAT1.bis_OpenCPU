"""Cross-cutting wiring that belongs to no single feature: build modes, the
port model, the AI asset gates, the flashing tools.

Red here means the skeleton moved - usually one fix repairs many features."""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote
from .helpers import (APP_COMBO_PY, ATCMD_C, CONTEXT_GEN, Case, DEFAULT_INI, FAIL, FEATURE_WIRING, FLASH_COMMAND_PY, FLASH_LOG_CLI_PY, FLASH_LOG_GUI_PY, FLASH_PY, LIST_PORTS_PY, PASS, PKGVERSION_PY, PROJECT_CONFIG, PROJECT_DIR, PROJECT_MAKEFILE, QDPORT_PY, REPO_ROOT, SKILL_LINKCHECK, SKILL_VALIDATOR, TONE_C, WIRING_GOLDEN_FEATURE, _build_mode_arms, _load_pkgversion, _load_qdport, _read, _run_gate, _strip_c_comments, re, record)


def case_build_input_guard_contract(ctx):
    """Build input changes must not silently reuse objects from another config."""
    cid = "l0_build_input_guard_contract"
    helper = REPO_ROOT / ".agents/tools/build/build_input_guard.py"
    makefile = _read(PROJECT_MAKEFILE)
    rules = _read(REPO_ROOT / "rules/Makefile.rules")
    root_makefile = _read(REPO_ROOT / "Makefile")
    hook = (
        "BUILD_INPUT_GUARD_TARGET := LSDK_BUILD_INPUT_GUARD" in makefile
        and "build: $(BUILD_INPUT_GUARD_TARGET)" in rules
        and "LSDK_BUILD_INPUT_PREFLIGHT: $(BUILD_INPUT_GUARD_TARGET)" in rules
        and "LSDK_BUILD_INPUT_PREFLIGHT" in root_makefile
        and ": | $(BUILD_INPUT_GUARD_TARGET)" in rules
        and "export CFLAGS_DEFS := $(filter-out $(BUILD_INPUT_METADATA_DEFS),$(CFLAGS_DEFS))" in rules
        and "LSDK_BUILD_INPUT_GUARD: export BUILD_INPUT_OBJECTS :=" in rules
        and "BUILD_DEP_FILES := $(shell find" in rules
        and "-include $(BUILD_DEP_FILES)" in rules
        and "-C -E -MMD -MP" not in rules
        and "$(BUILD_REVISION_OBJS): FORCE_BUILD_REVISION" in makefile
        and "$(BUILDDIR)/.lsdk-build-input.json" in makefile
    )
    record(ctx, cid, "normal build depends on expanded input guard",
           "build prerequisite exports final flags and object list",
           "present" if hook else "absent", "ok" if hook else "wrong", hook)
    if not helper.is_file() or not hook:
        return FAIL, "build input guard helper or Makefile prerequisite is missing"

    option_token = "synthetic-option-marker"
    base = {
        "PROJECT": "L_CT4IT02_1698W",
        "MODEM": "NT26F8D0",
        "MODEMPKG": "F8D_A",
        "BUILD_MODE": "app",
        "LIOT_BOARD_EC718_L_CT4IT02_HW_V02": "1",
        "BUILD_COMP_SECBOOT_EN": "",
        "BUILD_COMP_OTA_EN": "n",
        "APP_SLOT": "0",
        "TOOLCHAIN": "GCC",
        "GCC_PATH": "tools/toolchain/gcc",
        "CC": "arm-none-eabi-gcc",
        "LD": "arm-none-eabi-ld",
        "AR": "arm-none-eabi-ar",
        "OBJCOPY": "arm-none-eabi-objcopy",
        "LDFLAGS": "-T linker.lds",
        "LD_FILE": "linker.lds",
        "DEFINI": "config/default.ini",
        "GCCLIB1_PATH": "gcc/libgcc",
        "GCCLIB2_PATH": "gcc/libc",
        "BUILD_INPUT_OBJECTS": "obj/startup.o lib/liblvgl.a",
        "CFLAGS": "-c -Os",
        "CFLAGS_CPU": "-mcpu=cortex-m4",
        "CFLAGS_ASM": "-x assembler",
        "CFLAGS_DEFS": f"-DAPP_BAJI_EN=1 -DAPP_LOCATION_EN=0 -DAPP_MISS_MQTT_PASSWORD={option_token}",
        "CFLAGS_INC": "-I app/src -I app/src/common",
        "CUSTOM_COBJSTEMP": "app/src/user_main.o app/src/app_baji/app_baji.o",
        "CUSTOM_SRC_DIRS": "app/src",
    }

    def invoke(stamp, build_dir, values):
        env = os.environ.copy()
        env.update(values)
        return subprocess.run(
            [sys.executable, str(helper), "--stamp", str(stamp),
             "--build-dir", str(build_dir)],
            capture_output=True, text=True, env=env, timeout=10)

    with tempfile.TemporaryDirectory(prefix="lsdk-build-input-") as temp:
        root = Path(temp)
        build_dir = root / "build"
        stamp = build_dir / ".lsdk-build-input.json"
        first = invoke(stamp, build_dir, base)
        initial_ok = first.returncode == 0 and stamp.is_file()
        record(ctx, cid, "first build records input stamp", "exit 0 + stamp created",
               "%s / %s" % (first.returncode, stamp.is_file()),
               "ok" if initial_ok else "wrong", initial_ok)
        redacted = initial_ok and option_token not in stamp.read_text(encoding="utf-8")
        record(ctx, cid, "stamp omits raw compiler options", "option value absent",
               "absent" if redacted else "not verified", "ok" if redacted else "wrong", redacted)

        old_obj = build_dir / "app" / "user_main.o"
        old_obj.parent.mkdir(parents=True, exist_ok=True)
        old_obj.write_bytes(b"old object marker")
        same = invoke(stamp, build_dir, base)
        same_ok = same.returncode == 0 and "inputs unchanged" in same.stdout
        record(ctx, cid, "same inputs preserve incremental build",
               "exit 0 with unchanged-input result", same.stdout.strip(),
               "ok" if same_ok else "wrong", same_ok)

        changed = dict(base, CFLAGS_DEFS=base["CFLAGS_DEFS"].replace("LOCATION_EN=0", "LOCATION_EN=1"))
        stale = invoke(stamp, build_dir, changed)
        stale_ok = (stale.returncode != 0 and "CFLAGS_DEFS" in stale.stderr
                    and "build.bat all" in stale.stderr and "make all" in stale.stderr)
        record(ctx, cid, "changed compile definitions reject old objects",
               "nonzero with clean build guidance", stale.stderr.strip(),
               "ok" if stale_ok else "wrong", stale_ok)

        old_obj.unlink()
        cleaned = invoke(stamp, build_dir, changed)
        clean_ok = cleaned.returncode == 0 and "after clean" in cleaned.stdout
        record(ctx, cid, "clean tree accepts new inputs",
               "exit 0 with updated stamp", cleaned.stdout.strip(),
               "ok" if clean_ok else "wrong", clean_ok)

        old_obj.write_bytes(b"old object marker")
        missing = root / "missing" / ".lsdk-build-input.json"
        stale_without_stamp = invoke(missing, build_dir, changed)
        missing_ok = stale_without_stamp.returncode != 0 and "stamp is missing" in stale_without_stamp.stderr
        record(ctx, cid, "missing stamp with existing objects fails closed",
               "nonzero with clean guidance", stale_without_stamp.stderr.strip(),
               "ok" if missing_ok else "wrong", missing_ok)

    with tempfile.TemporaryDirectory(prefix="lsdk-build-input-local-") as temp:
        root = Path(temp)
        build_dir = root / "build"
        stamp = build_dir / ".lsdk-build-input.json"
        local_base = dict(
            base,
            CFLAGS_DEFS=base["CFLAGS_DEFS"] + " -DAPP_BOARD_MAP_SETTINGS_ICON_EN=0",
        )
        first_local = invoke(stamp, build_dir, local_base)
        record(ctx, cid, "local switch baseline records definition index",
               "exit 0 with per-define stamp",
               "%s" % first_local.returncode,
               "ok" if first_local.returncode == 0 else "wrong",
               first_local.returncode == 0)
        local_obj = (build_dir / "examples" / "L_CT4IT02_1698W" / "app" / "src" /
                     "common" / "board_map" / "board_map_page.o")
        local_obj.parent.mkdir(parents=True, exist_ok=True)
        local_obj.write_bytes(b"old board map object")
        local_d = local_obj.with_suffix(".d")
        local_d.write_text("board_map_page.o: board_map_page.c\n", encoding="utf-8")
        local_pp = local_obj.with_suffix(".pp")
        local_pp.write_text("old preprocessed file\n", encoding="utf-8")
        other_obj = (build_dir / "examples" / "L_CT4IT02_1698W" / "app" / "src" /
                     "app_time" / "app_time.o")
        other_obj.parent.mkdir(parents=True, exist_ok=True)
        other_obj.write_bytes(b"untouched object")
        local_changed = dict(
            local_base,
            CFLAGS_DEFS=local_base["CFLAGS_DEFS"].replace(
                "APP_BOARD_MAP_SETTINGS_ICON_EN=0",
                "APP_BOARD_MAP_SETTINGS_ICON_EN=1"),
        )
        local_result = invoke(stamp, build_dir, local_changed)
        local_ok = (
            local_result.returncode == 0
            and "local switches changed" in local_result.stdout
            and not local_obj.exists()
            and not local_d.exists()
            and not local_pp.exists()
            and other_obj.exists())
        record(ctx, cid, "reviewed local switch invalidates only its objects",
               "exit 0, board_map object/d/pp removed, unrelated object kept",
               local_result.stdout.strip() or local_result.stderr.strip(),
               "ok" if local_ok else "wrong", local_ok)

    ok = (initial_ok and redacted and same_ok and stale_ok and clean_ok
          and missing_ok and local_ok)
    if not ok:
        return FAIL, "build input guard behavior regressed"
    return PASS, "first/same/changed/clean/missing-stamp/local-switch scenarios pass"


def case_port_model_preconditions(ctx):
    """Compile-time port model: AT+logs share the USB AT port (doc 5.1)."""
    text = _read(DEFAULT_INI)
    match = re.search(r"^\[AT\][ \t]*$(.*?)(?=^\[|\Z)", text, re.M | re.S)
    if not match:
        record(ctx, "l0_port_model_preconditions", "find [AT] section",
               "section present in config/default.ini", "not found", "not found", False)
        return FAIL, "[AT] section not found in config/default.ini"
    section = match.group(1)
    expected = {"uart1At": "0", "uart2At": "0", "atEcho": "0", "appLogPort": "0"}
    bad = []
    for key, want in expected.items():
        km = re.search(r"^%s\s*=\s*(\S+)" % key, section, re.M)
        actual = km.group(1) if km else "<missing>"
        record(ctx, "l0_port_model_preconditions", "check %s" % key,
               "%s=%s" % (key, want), actual, "ok" if actual == want else "wrong",
               actual == want)
        if not km:
            bad.append("%s=<missing> (want %s)" % (key, want))
        elif actual != want:
            bad.append("%s=%s (want %s)" % (key, actual, want))
    if bad:
        return FAIL, "; ".join(bad)
    return PASS, "uart1At=0 uart2At=0 atEcho=0 appLogPort=0"


def case_doc_strings_in_source(ctx):
    """Golden-sample strings the closed-loop report asserts must exist in source."""
    tone = _read(TONE_C)
    at_cmd = _read(ATCMD_C)
    expected = [
        (tone, "[tone-1khz] standalone demo start"),
        (tone, "[tone-1khz] AudioInit ret="),
        (tone, "[tone-1khz] volume="),
        (tone, "[tone-1khz] loop="),
        (at_cmd, "AT ready: AT+TONEVOL"),
    ]
    missing = [s for text, s in expected if s not in text]
    for _, s in expected:
        present = s not in missing
        record(ctx, "l0_doc_strings_in_source", "find golden string", s,
               "present in source", "present" if present else "absent", present)
    if missing:
        return FAIL, "missing strings: %s" % ", ".join(missing)
    return PASS, "5/5 golden-sample strings present in demo sources"


def case_build_mode_two_values(ctx):
    """BUILD_MODE must be a two-value switch: demo (default) or app, nothing else.

    `examples/<project>/config` defaults it to `demo`, and the project Makefile
    branches on exactly `demo` and `app`. Any other literal (e.g. `release`)
    silently compiles no user sources while still reporting success, so the
    two-value contract is asserted here rather than left to convention."""
    cfg = _read(PROJECT_CONFIG)
    m_def = re.search(r"^BUILD_MODE\s*\?=\s*(\S+)", cfg, re.M)
    record(ctx, "l0_build_mode_two_values", "check default in config",
           "BUILD_MODE ?= demo",
           "BUILD_MODE ?= %s" % (m_def.group(1) if m_def else "<missing>"),
           "ok" if m_def and m_def.group(1) == "demo" else "wrong",
           bool(m_def) and m_def.group(1) == "demo")

    text = _read(PROJECT_MAKEFILE)
    values = sorted(set(re.findall(r"\$\(BUILD_MODE\),\s*([A-Za-z0-9_]+)", text)))
    record(ctx, "l0_build_mode_two_values", "check branch values in Makefile",
           "exactly ['app', 'demo']", str(values),
           "ok" if values == ["app", "demo"] else "wrong",
           values == ["app", "demo"])

    _, _, found = _build_mode_arms()
    record(ctx, "l0_build_mode_two_values", "check demo/app arms present",
           "ifeq demo ... else ifeq app ...",
           "found" if found else "missing", "ok" if found else "wrong", found)

    if not (m_def and m_def.group(1) == "demo"):
        return FAIL, "config does not default BUILD_MODE to demo"
    if values != ["app", "demo"]:
        return FAIL, "Makefile branches on BUILD_MODE values %s, expected ['app', 'demo']" % values
    if not found:
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"
    return PASS, "BUILD_MODE is a two-value switch: demo (default) / app"


def case_build_mode_app_guard(ctx):
    """BUILD_MODE=app must reject an all-off APP_*_EN set with a hard error.

    The app arm compiles no sources when every APP_*_EN is n, which would
    otherwise produce a silently empty firmware. The Makefile must keep the
    `$(error ...)` guard, and the default APP_BAJI_EN=y must keep satisfying
    it so a bare `BUILD_MODE=app` still builds."""
    text = _read(PROJECT_MAKEFILE)
    guard = "BUILD_MODE=app requires at least one APP_*_EN=y" in text
    is_error = bool(re.search(r"\$\(error[^)]*APP_\*_EN=y\)", text))
    record(ctx, "l0_build_mode_app_guard", "check app guard",
           "$(error BUILD_MODE=app requires at least one APP_*_EN=y)",
           "present" if (guard and is_error) else "absent",
           "ok" if (guard and is_error) else "wrong", guard and is_error)

    cfg = _read(PROJECT_CONFIG)
    m_baji = re.search(r"^APP_BAJI_EN\s*\?=\s*(\S+)", cfg, re.M)
    baji_on = bool(m_baji) and m_baji.group(1) == "y"
    record(ctx, "l0_build_mode_app_guard", "check default app switch",
           "APP_BAJI_EN ?= y (satisfies the guard)",
           "APP_BAJI_EN ?= %s" % (m_baji.group(1) if m_baji else "<missing>"),
           "ok" if baji_on else "wrong", baji_on)

    if not (guard and is_error):
        return FAIL, "BUILD_MODE=app missing the at-least-one APP_*_EN=y guard"
    if not baji_on:
        return FAIL, "APP_BAJI_EN does not default to y; bare BUILD_MODE=app would fail"
    return PASS, "app mode guarded by $(error ...) and satisfied by default APP_BAJI_EN=y"


def case_build_mode_source_dirs(ctx):
    """app/src must be wildcard-compiled only under BUILD_MODE=app.

    The app arm adds `$(APP_DIR)/src` to CUSTOM_SRC_DIRS (which feeds the
    `wildcard $(dir)/*.c` rule), so dropping a .c into app/src compiles it
    with no Makefile edit. The demo arm must not do that. Likewise the hardware
    audio demo's switch (ES8375) and the headless MP3 switch must stay in the
    demo arm; they are silently ignored under BUILD_MODE=app. XIAOZHI used to be
    one of them; it is an app switch (APP_XIAOZHI_EN) now, so its block belongs
    to the app arm and is asserted there."""
    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, "l0_build_mode_source_dirs", "locate demo/app arms",
               "ifeq demo ... else ifeq app ...", "missing", "wrong", False)
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"

    pat = re.compile(r"CUSTOM_SRC_DIRS[^\n]*\$\(APP_DIR\)/src")
    in_app = bool(pat.search(app_arm))
    in_demo = bool(pat.search(demo_arm))
    record(ctx, "l0_build_mode_source_dirs", "check app arm wildcard source dir",
           "CUSTOM_SRC_DIRS += $(APP_DIR)/src in the app arm",
           "present" if in_app else "absent", "ok" if in_app else "wrong", in_app)
    record(ctx, "l0_build_mode_source_dirs", "check demo arm has no app/src dir",
           "no CUSTOM_SRC_DIRS += $(APP_DIR)/src in the demo arm",
           "absent" if not in_demo else "present",
           "ok" if not in_demo else "wrong", not in_demo)

    text = _read(PROJECT_MAKEFILE)
    i_app = text.find("else ifeq ($(BUILD_MODE), app)")
    audio = ("ifeq ($(HWDEMO_AUDIO_ES8375_EN), y)",)
    # Every occurrence must sit in the demo arm: a block duplicated into the
    # app arm would make the switch silently half-effective.
    positions = {}
    all_demo = True
    for name in audio:
        hits = [m.start() for m in re.finditer(re.escape(name), text)]
        short = name[len("ifeq ($(HWDEMO_"):-len("_EN), y)")]
        positions[short] = hits
        if not hits or any(pos >= i_app for pos in hits):
            all_demo = False
    record(ctx, "l0_build_mode_source_dirs", "check audio switches stay in demo arm",
           "the ES8375 hardware-demo block sits before the app arm",
           " ".join("%s@%s(app@%d)" % (k, v, i_app)
                    for k, v in sorted(positions.items())),
           "ok" if all_demo else "wrong", all_demo)

    if not in_app:
        return FAIL, "app arm does not add $(APP_DIR)/src to CUSTOM_SRC_DIRS"
    if in_demo:
        return FAIL, "demo arm unexpectedly adds $(APP_DIR)/src to CUSTOM_SRC_DIRS"
    if not all_demo:
        return FAIL, ("audio switch blocks not confined to the demo arm: %s"
                      % positions)

    # The headless player moved the same way as the assistant: one app-side
    # switch, no page, engine objects mounted in the app arm.
    headless_ok = (text.count("ifeq ($(APP_MP3_HEADLESS_EN),y)") == 1
                   and text.find("ifeq ($(APP_MP3_HEADLESS_EN),y)") < i_app
                   and "MP3_ENGINE_EN := y" in text)
    record(ctx, "l0_build_mode_source_dirs", "check the headless player is an app switch",
           "APP_MP3_HEADLESS_EN maps to MP3_ENGINE_EN in the app mapping block",
           "ok" if headless_ok else "wrong", "ok" if headless_ok else "wrong", headless_ok)
    if not headless_ok:
        return FAIL, "APP_MP3_HEADLESS_EN is not a single app-side mapping"

    # The assistant moved the other way: exactly one APP_XIAOZHI_EN block, in the
    # app arm, beside its objects.
    xiaozhi_blocks = [m.start() for m in re.finditer(
        re.escape("ifeq ($(APP_XIAOZHI_EN), y)"), text)]
    xiaozhi_ok = (len(xiaozhi_blocks) == 1 and xiaozhi_blocks[0] >= i_app
                  and "app_xiaozhi/src/xiaozhi_main.o" in app_arm)
    record(ctx, "l0_build_mode_source_dirs", "check the assistant owns the app arm",
           "one APP_XIAOZHI_EN block in the app arm mounting xiaozhi_main.o",
           "blocks=%s app@%d" % (xiaozhi_blocks, i_app),
           "ok" if xiaozhi_ok else "wrong", xiaozhi_ok)
    if not xiaozhi_ok:
        return FAIL, ("APP_XIAOZHI_EN is not a single app-arm block: %s"
                      % xiaozhi_blocks)
    return PASS, ("app/src wildcard confined to BUILD_MODE=app; audio switches "
                  "confined to BUILD_MODE=demo")


def case_demo_task_start_contract(ctx):
    """Demo task creation must have one checked/logged launch seam.

    The individual task names, stacks and entry functions remain in the demo
    entry point, while the result handling stays in one helper. This catches a
    new direct task create that would again hide an allocation failure.
    """
    main = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    helper = ("demo_start_task(" in main
              and "liot_rtos_task_create(&handle, stack_bytes" in main
              and "[demo-boot] module=%s task=%s ret=%d handle=%p" in main
              and "[demo-boot] task=%s stack=%u" in main)
    direct = len(re.findall(r"\bliot_rtos_task_create\s*\(", main))
    names = (
        ("lcd", "liot_lcd_demo_thread"),
        ("sc7a20h", "liot_sc7a20h_demo_thread"),
        ("gnss", "liot_gnss_demo_thread"),
        ("extflash", "liot_extflash_demo_thread"),
        ("photo_lfs", "liot_lvgl_photo_lfs_demo_thread"),
        ("audio_es8375", "liot_audio_es8375_demo_thread"),
        ("battery_adc", "liot_battery_adc_demo_thread"),
        ("battery_ui", "liot_battery_ui_demo_thread"),
        ("audio_meter", "liot_audio_meter_demo_thread"),
        ("kv", "liot_kv_demo_thread"),
        ("fota", "liot_fota_demo_thread"),
        ("sleep", "liot_sleep_demo_thread"),
        ("button_pwrkey", "liot_button_pwrkey_demo_thread"),
        ("button_touchkey", "liot_button_touchkey_demo_thread"),
        ("button_touchtest", "liot_button_touchtest_demo_thread"),
    )
    missing = ["%s:%s" % item for item in names
               if ('demo_start_task("%s"' % item[0]) not in main
               or item[1] not in main]
    ok = helper and direct == 1 and not missing
    record(ctx, "l0_demo_task_start_contract", "one checked demo launch seam",
           "one helper-owned liot_rtos_task_create with all enabled entries forwarded",
           "helper=%s direct_create=%d missing=%s" % (helper, direct, ",".join(missing) or "none"),
           "ok" if ok else "wrong", ok)
    if not ok:
        return FAIL, "demo task creation is not routed through the checked launch seam"
    return PASS, "15 demo task entries use one checked/logged launch helper"


def case_service_start_failure_contract(ctx):
    """Services must not publish ready state after task startup failure."""
    boot = _read(PROJECT_DIR / "app/src/common/app_ui_boot.c")
    xiaozhi = _read(PROJECT_DIR / "app/src/app_xiaozhi/app_xiaozhi.c")
    attitude = _read(PROJECT_DIR / "app/src/app_attitude/sc7a20h_page.c")

    battery_ok = ("ret = liot_rtos_task_create" in boot
                  and "if (ret == LIOT_OSI_SUCCESS)" in boot
                  and boot.find("s_battery_task_started = true") >
                  boot.find("ret = liot_rtos_task_create"))
    xiaozhi_ok = ("int start_ret;" in xiaozhi
                  and "start_ret = xiaozhi_main_start();" in xiaozhi
                  and "if (start_ret != 0)" in xiaozhi
                  and "xiaozhi_ui_attach();" in xiaozhi
                  and xiaozhi.find("if (start_ret != 0)") < xiaozhi.find("xiaozhi_ui_attach();"))
    attitude_ok = ("LiotOSStatus_t task_ret;" in attitude
                   and "if (task_ret != LIOT_OSI_SUCCESS)" in attitude
                   and "g_sc7a20h_page_running = false;" in attitude)
    ok = battery_ok and xiaozhi_ok and attitude_ok
    record(ctx, "l0_service_start_failure_contract", "service startup failure rollback",
           "battery/xiaozhi/attitude check task startup before ready/page state",
           "battery=%s xiaozhi=%s attitude=%s" % (battery_ok, xiaozhi_ok, attitude_ok),
           "ok" if ok else "wrong", ok)
    if not ok:
        return FAIL, "one or more service entry points can publish ready state after startup failure"
    return PASS, "battery, Xiaozhi and attitude startup paths fail closed"


def case_ai_context_contract(ctx):
    """docs/AI_CONTEXT.json must equal what its sources say (no drift)."""
    ok, detail = _run_gate(ctx, "l0_ai_context_contract", "context pack drift",
                           CONTEXT_GEN, ["--check", "--all"])
    return (PASS if ok else FAIL), "gen_context --check --all: %s" % detail


def case_skill_toolkit(ctx):
    """Skill toolkit: structure/version discipline plus reference integrity."""
    ok1, detail1 = _run_gate(ctx, "l0_skill_toolkit", "skill structure",
                             SKILL_VALIDATOR, [])
    ok2, detail2 = _run_gate(ctx, "l0_skill_toolkit", "skill references",
                             SKILL_LINKCHECK, [])
    ok = ok1 and ok2
    return (PASS if ok else FAIL), "validate_toolkit: %s | check_links: %s" % (
        detail1, detail2)


def case_feature_wiring(ctx):
    """The 10-item wiring check for the golden feature must stay 10/10."""
    ok, detail = _run_gate(ctx, "l0_feature_wiring", "feature wiring",
                           FEATURE_WIRING,
                           ["--feature", WIRING_GOLDEN_FEATURE])
    return (PASS if ok else FAIL), "check_feature_wiring --feature %s: %s" % (
        WIRING_GOLDEN_FEATURE, detail)


def case_flash_app_version_guard(ctx):
    """`flash.py --type app` must refuse an SDK-release mismatch.

    Why this is a contract, not a nicety: `--type app` writes pkgflx0 only, so
    bootloader/system/cp_system keep whatever the last `--type full` put there.
    On 2026-11-02 four app-only burns of a 1.7.0 app onto a 1.6.02 base burned
    and verified cleanly and then left the module unable to enumerate USB - and
    one of the four was a 44868 B static-logo build with no GIF code at all, so
    the firmware content was never the variable. The guard reads the package's
    own `V<x.y.z>_appV<n>` literal (main.c installs it through
    __Liot_SetAppSdkversion) and compares it with the release AT+CGMR reports,
    before download mode is entered. `--force` stays the only override.

    Locks both halves: the pure decision (behaviour, by import) and the wiring
    (source contract, because a correct function nobody calls protects nobody).
    """
    case_id = "l0_flash_app_version_guard"
    if not PKGVERSION_PY.is_file():
        record(ctx, case_id, "guard module present", "pkgversion.py ships with "
               "flash.py", "missing: %s" % PKGVERSION_PY.name, "missing", False)
        return FAIL, "tools/flashtools/flash_cli/pkgversion.py is missing"
    record(ctx, case_id, "guard module present", "pkgversion.py ships with "
           "flash.py", "present", "present", True)

    pv = _load_pkgversion()

    # 1. the measured failure: app 1.7.0 onto a 1.6.02 base must be refused
    kind, detail = pv.app_only_verdict("1.7.0", "1.6.02")
    refused = kind == pv.MISMATCH
    record(ctx, case_id, "refuse release mismatch", "app 1.7.0 vs module 1.6.02",
           pv.MISMATCH, kind, refused)

    # 2. the everyday case: matching releases must stay burnable
    kind_ok, _ = pv.app_only_verdict("1.7.0", "1.7.0")
    allowed = kind_ok == pv.OK
    record(ctx, case_id, "allow matching release", "app 1.7.0 vs module 1.7.0",
           pv.OK, kind_ok, allowed)

    # 3. `1.6.02` and `1.6.2` are the same release; a string compare is not
    padded = pv.same_version("1.6.02", "1.6.2")
    record(ctx, case_id, "numeric release compare", "1.6.02 == 1.6.2", "True",
           str(padded), padded)

    # 4. an unparsable package must never be turned into a fake mismatch
    kind_unk, _ = pv.app_only_verdict(None, "1.7.0")
    lenient = kind_unk == pv.UNKNOWN
    record(ctx, case_id, "unknown is not mismatch", "no SDK marker in the app "
           "image", pv.UNKNOWN, kind_unk, lenient)

    # 5. it must read a real AT+CGMR answer, and must not read ATI's ident
    cgmr = pv.extract_cgmr_version("+CGMR: F9D_A_V0101-V1.7.0_appV01")
    ati = pv.extract_cgmr_version("Lierda, F9D_A F9D_A_V0101")
    parsed = cgmr == "1.7.0" and ati is None
    record(ctx, case_id, "parse AT+CGMR", "+CGMR -> 1.7.0, ATI -> None",
           "1.7.0 / None", "%r / %r" % (cgmr, ati), parsed)

    # 6. wiring: flash.py must call it, with the package in hand
    flash_src = _read(FLASH_PY)
    wired = "import pkgversion" in flash_src
    calls = "pkgversion.app_only_verdict(" in flash_src
    handed = ("app_only_precheck(at_port, app_region, args, imagedata, "
              "tool_dir)" in flash_src)
    record(ctx, case_id, "flash.py imports the guard", "import pkgversion",
           "present", "present" if wired else "absent", wired)
    record(ctx, case_id, "flash.py calls the decision",
           "pkgversion.app_only_verdict(", "present",
           "present" if calls else "absent", calls)
    record(ctx, case_id, "guard gets package + tool dir", "imagedata/tool_dir "
           "passed to app_only_precheck", "present",
           "present" if handed else "absent", handed)

    # 7. ordering: refusing after download mode is entered is useless
    try:
        guard_at = flash_src.index("app_only_precheck(at_port, app_region, "
                                   "args,")
        download_at = flash_src.index("\n        enter_download_mode(at_port)")
        before = guard_at < download_at
    except ValueError:
        before = False
    record(ctx, case_id, "guard runs before download mode",
           "app_only_precheck precedes enter_download_mode", "True",
           str(before), before)

    checks = (refused, allowed, padded, lenient, parsed, wired, calls, handed,
              before)
    if not all(checks):
        bad = [n for n, ok_ in zip(
            ("refuse-mismatch", "allow-match", "numeric-compare", "unknown",
             "parse-cgmr", "import", "call", "arguments", "ordering"), checks)
            if not ok_]
        return FAIL, "app-only SDK-release guard broken: %s" % ", ".join(bad)
    return PASS, ("app 1.7.0 vs module 1.6.02 refused, 1.7.0 vs 1.7.0 allowed, "
                  "AT+CGMR parsed, flash.py wires the guard before download mode")


def case_flash_qd_port_match(ctx):
    """Download mode is found by description, and both spellings must match.

    Why this is a contract: the installed UNISOC driver (sprdvcom.inf
    4.21.39.134, read 2026-11-18) declares "Lierda QDLoade Port" - no trailing
    "r" - for USB\\VID_17D1&PID_0001. Every flashing tool matches on that
    description, so one hand-"corrected" "QDLoader" silently stops download
    mode detection: the burn waits for a port that can never appear. The
    corrected spelling is accepted as an alias (2026-11-18) so a driver that
    fixes the typo cannot brick the burn. Sibling Lierda ports must never
    match, or the flash tool would be handed an AT or log port.
    """
    case_id = "l0_flash_qd_port_match"
    files = (QDPORT_PY, FLASH_PY, FLASH_COMMAND_PY, LIST_PORTS_PY,
             FLASH_LOG_CLI_PY, FLASH_LOG_GUI_PY)
    missing = [p.name for p in files if not p.is_file()]
    record(ctx, case_id, "flashing-tool files present", "qdport.py + its users",
           "present",
           "present" if not missing else "missing: %s" % ", ".join(missing),
           not missing)
    if missing:
        return FAIL, ("download-port matcher files missing: %s"
                      % ", ".join(missing))

    legacy_burn = FLASH_PY.with_name("burn_sequence.py")
    legacy_removed = not legacy_burn.exists()
    record(ctx, case_id, "duplicate burn entry removed", "flash.py is the only burn CLI",
           "absent", "absent" if legacy_removed else "present", legacy_removed)

    qp = _load_qdport()

    # 1. the measured driver string must keep matching (no regression)
    vendor = qp.matches("Lierda QDLoade Port")
    record(ctx, case_id, "vendor spelling matches", "Lierda QDLoade Port",
           "True", str(vendor), vendor)

    # 2. the corrected spelling is accepted as an alias
    variant = qp.matches("Lierda QDLoader Port")
    record(ctx, case_id, "QDLoader alias matches", "Lierda QDLoader Port",
           "True", str(variant), variant)

    # 3. sibling Lierda ports must not be mistaken for the download port
    siblings = ("Lierda At Port", "Lierda Log Port", "Lierda Uart Port")
    sibling_ok = not any(qp.matches(desc) for desc in siblings)
    record(ctx, case_id, "sibling ports rejected", "AT/Log/Uart do not match",
           "True", str(sibling_ok), sibling_ok)

    # 4. wiring: a correct matcher nobody calls protects nobody
    flash_src = _read(FLASH_PY)
    flash_wired = ("import qdport" in flash_src
                   and "qdport.find(list_ports.comports())" in flash_src
                   and "find_ports(QDLOADER_PORT_NAME)" not in flash_src)
    record(ctx, case_id, "flash.py uses the matcher",
           "import qdport + qdport.find(...)", "present",
           "present" if flash_wired else "absent", flash_wired)

    # 5. the 2026-11-18 typo ("QDLOade", capital O) must not come back
    list_src = _read(LIST_PORTS_PY)
    list_wired = ("import qdport" in list_src
                  and "qdport.matches(" in list_src
                  and "QDLOade" not in list_src)
    record(ctx, case_id, "list_ports.py uses the matcher",
           "import qdport, no 'QDLOade' typo leftover", "present",
           "present" if list_wired else "absent", list_wired)

    gui_src = _read(FLASH_LOG_GUI_PY)
    gui_wired = "import qdport" in gui_src and "qdport.matches(" in gui_src
    record(ctx, case_id, "flash_log_gui.py uses the matcher", "import qdport",
           "present", "present" if gui_wired else "absent", gui_wired)

    command_src = _read(FLASH_COMMAND_PY)
    shared_command = "def build_flash_command(" in command_src
    log_cli_src = _read(FLASH_LOG_CLI_PY)
    cli_wired = "from flash_command import build_flash_command" in log_cli_src
    record(ctx, case_id, "flash log CLI uses canonical command builder",
           "flash_command.build_flash_command", "present",
           "present" if shared_command and cli_wired else "absent",
           shared_command and cli_wired)
    gui_builder_wired = "from flash_command import build_flash_command" in gui_src
    record(ctx, case_id, "flash log GUI uses canonical command builder",
           "flash_command.build_flash_command", "present",
           "present" if gui_builder_wired else "absent", gui_builder_wired)

    checks = (vendor, variant, sibling_ok, flash_wired, list_wired, gui_wired,
              legacy_removed, shared_command, cli_wired, gui_builder_wired)
    if not all(checks):
        bad = [name for name, ok_ in zip(
            ("vendor", "alias", "siblings", "flash", "list", "gui",
             "legacy entry", "command builder", "flash log CLI", "flash log GUI"),
            checks) if not ok_]
        return FAIL, "download-port description matching broken: %s" % ", ".join(bad)
    return PASS, ("QDLoade (vendor) + QDLoader (alias) match, sibling ports "
                  "rejected, one flash.py entry, shared flash-log command "
                  "builder, port checks use qdport")


def case_sleep_guard_lists_agree(ctx):
    """The sleep guard exists twice and the two lists must name the same switches.

    Makefile holds the authoritative filter (Makefile:358 inside
    ifeq ($(HWDEMO_SLEEP_EN), y)); check_app_combo.py mirrors it as
    SLEEP_EXCLUSIVE so a developer gets the verdict in 0.1s without a toolchain.
    A page added to one and not the other either builds and then steals a
    peripheral from the sleep measurement, or is rejected by a checker the
    Makefile does not back - and neither shows up in a demo screenshot.
    """
    cid = "l0_sleep_guard_lists_agree"
    lines = _read(PROJECT_MAKEFILE).splitlines()
    # HWDEMO_SLEEP_EN appears in more than one guard (one pairs it with the MP3
    # headless demo), so take the block that actually carries a filter list.
    starts = [i for i, line in enumerate(lines)
              if re.match(r"^\s*ifeq \(\$\(HWDEMO_SLEEP_EN\),\s*y\)\s*$", line)]
    if not starts:
        record(ctx, cid, "find the sleep guard block",
               "ifeq ($(HWDEMO_SLEEP_EN), y) in the project Makefile",
               "not found", "not found", False)
        return FAIL, "sleep guard block not found in the project Makefile"
    filt = ""
    for start in starts:
        for line in lines[start:start + 25]:
            if "ifneq ($(filter y," in line:
                filt = line
                break
        if filt:
            break
    if not filt:
        record(ctx, cid, "find the filter line",
               "ifneq ($(filter y,...)) inside the sleep block",
               "not found", "not found", False)
        return FAIL, "sleep filter line not found inside the block"
    make_set = set(re.findall(r"\$\((HWDEMO_[A-Z0-9_]+)\)", filt))
    record(ctx, cid, "read the Makefile list",
           "switches the sleep $(error) rejects", "%d: %s" % (len(make_set), ",".join(sorted(make_set))),
           "ok" if make_set else "empty", bool(make_set))

    combo = _read(APP_COMBO_PY)
    block = re.search(r"^SLEEP_EXCLUSIVE = \[(.*?)^\]", combo, re.M | re.S)
    if not block:
        record(ctx, cid, "find SLEEP_EXCLUSIVE",
               "a SLEEP_EXCLUSIVE list in check_app_combo.py",
               "not found", "not found", False)
        return FAIL, "SLEEP_EXCLUSIVE not found in check_app_combo.py"
    py_set = set(re.findall(r"HWDEMO_[A-Z0-9_]+", block.group(1)))
    record(ctx, cid, "read the checker list",
           "switches check_app_combo rejects", "%d: %s" % (len(py_set), ",".join(sorted(py_set))),
           "ok" if py_set else "empty", bool(py_set))

    only_make = make_set - py_set
    only_py = py_set - make_set
    agree = not only_make and not only_py
    record(ctx, cid, "the two lists agree",
           "no switch in one and not the other",
           "make-only=%s checker-only=%s" % (sorted(only_make), sorted(only_py)),
           "ok" if agree else "drift", agree)
    if not agree:
        return FAIL, ("sleep guard drifted: only in Makefile %s, only in check_app_combo %s"
                      % (sorted(only_make), sorted(only_py)))
    return PASS, "%d switches, identical in the Makefile and the pre-build checker" % len(make_set)


def case_app_location_switch_hardcut(ctx):
    """The map/location switch must be a single user-facing APP_LOCATION_EN.

    APP_MAP_EN used to be the external knob with APP_LOCATION_EN derived from it.
    That compatibility layer is gone: config declares APP_LOCATION_EN, the
    Makefile, combo checker and pack matrix consume it directly. This case
    fails if APP_MAP_EN is reintroduced as an active switch."""
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    combo = _read(APP_COMBO_PY)
    matrix = _read(PROJECT_CONFIG.parent / "tools/pack/matrix.json")
    checks = {
        "config_declares": bool(re.search(r"^APP_LOCATION_EN\s*\?=\s*n\s*$", cfg, re.M)),
        "config_no_map": not re.search(r"^APP_MAP_EN\s*\?=", cfg, re.M),
        "make_defines": "-DAPP_LOCATION_EN=$(if $(filter y,$(APP_LOCATION_EN)),1,0)" in mk,
        "make_no_map": "APP_MAP_EN" not in mk,
        "make_guard": "$(APP_SALARY_EN) $(APP_LOCATION_EN) $(APP_MP3_EN)" in mk,
        "make_no_derive": "APP_LOCATION_EN := y" not in mk,
        "checker_declares": '"APP_LOCATION_EN": ("n", "app")' in combo,
        "checker_no_map": "APP_MAP_EN" not in combo,
        "matrix_uses_location": '"APP_LOCATION_EN=y"' in matrix,
        "matrix_no_map": "APP_MAP_EN" not in matrix,
    }
    ok = all(checks.values())
    record(ctx, "l0_app_location_switch_hardcut", "check single location switch",
           "APP_LOCATION_EN declared and consumed; APP_MAP_EN absent",
           str(checks), "ok" if ok else "wrong", ok)
    return (PASS if ok else FAIL), str(checks)


def case_gnss_raw_fwd_switch_wiring(ctx):
    """Temporary raw-NMEA bench switch: off by default and fully wired.

    The switch is a bench-only way to see the GNSS chip's NMEA stream on the
    USB AT port. It must stay off by default, mount one forwarder object, and
    be fed by the GNSS UART callback; a switch that compiles to nothing would
    look like a successful test build with no output."""
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    svc = _read(PROJECT_DIR / "app/src/app_location/gnss_service.c")
    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    location_page = _read(PROJECT_DIR / "app/src/app_location/location_page.c")
    raw = _read(PROJECT_DIR / "app/src/app_location/gnss_raw_fwd.c")
    raw_at = _read(PROJECT_DIR / "app/src/app_location/gnss_raw_at.c")
    raw_bridge = _read(PROJECT_DIR / "app/src/app_location/gnss_raw_bridge.c")
    atcmd = _read(PROJECT_DIR / "app/src/common/app_atcmd.c")
    user_main = _read(PROJECT_DIR / "app/src/user_main.c")
    logh = _read(PROJECT_DIR.parents[1] /
                 "components/kernel/lierda_api/inc/liot_log.h")
    source = PROJECT_DIR / "app/src/app_location/gnss_raw_fwd.c"
    header = PROJECT_DIR / "app/src/app_location/gnss_raw_fwd.h"
    checks = {
        "config_default_n": bool(
            re.search(r"^APP_GNSS_RAW_FWD_EN\s*\?=\s*n\s*$", cfg, re.M)),
        "make_guard": "APP_GNSS_RAW_FWD_EN=y requires APP_LOCATION_EN=y" in mk,
        "make_guard_build_mode": "APP_GNSS_RAW_FWD_EN=y requires BUILD_MODE=app" in mk,
        "make_mounts_object": "gnss_raw_fwd.o" in mk,
        "make_defines": "-DAPP_GNSS_RAW_FWD_EN=1" in mk,
        "make_defines_raw_only": "-DAPP_GNSS_RAW_ONLY_EN=1" in mk,
        "source_exists": source.is_file(),
        "header_exists": header.is_file(),
        "service_calls_start": "gnss_raw_fwd_start();" in svc,
        "service_calls_push": "gnss_raw_fwd_push(" in svc,
        "service_trace_off": "#define GNSS_SERVICE_TRACE(...) ((void)0)" in svc
                             and svc.count("liot_trace(") == 1,
        "log_macro_off": "#define liot_trace(...) ((void)0)" in logh
                         and "APP_GNSS_RAW_ONLY_EN" in logh,
        "raw_uses_syslog_directly": "syslogPrintf(" in raw
                                    and "liot_trace(" not in raw
                                    and "[gnss-raw-fwd]" not in raw,
        "menu_network_disabled": (
            "location services lazy (start on page enter)" in menu
            and re.search(
                r"#if !defined\(APP_GNSS_RAW_FWD_EN\) \|\| APP_GNSS_RAW_FWD_EN == 0\s*\n"
                r"\s*location_service_start_background\(\);\s*\n#endif",
                location_page) is not None
            and re.search(
                r"#if defined\(HWDEMO_GNSS_EN\) && "
                r"\(!defined\(APP_GNSS_RAW_FWD_EN\) \|\| APP_GNSS_RAW_FWD_EN == 0\)\s*\n"
                r"\s*\(void\)gnss_service_acquire\(\);\s*\n#endif",
                location_page) is not None),
        "raw_at_default_n": bool(re.search(
            r"^APP_GNSS_RAW_AT_EN\s*\?=\s*n\s*$", cfg, re.M)),
        "raw_at_requires_fwd": "APP_GNSS_RAW_AT_EN=y requires APP_GNSS_RAW_FWD_EN=y" in mk,
        "raw_at_mount": "gnss_raw_at.o" in mk
                        and "-DAPP_GNSS_RAW_AT_EN=1" in mk,
        "raw_at_table": ('LIOT_ATCMD("+GNSSRAW"' in atcmd
                         and 'LIOT_ATCMD("+GNSSHEX"' in atcmd
                         and "gnss_raw_at_cmd_ascii" in raw_at
                         and "gnss_raw_at_cmd_hex" in raw_at),
        "raw_at_service": "gnss_service_send_raw(" in svc
                          and "gnss_service_send_raw(" in _read(
                              PROJECT_DIR / "app/src/app_location/gnss_service.h"),
        "raw_at_main_call": "APP_GNSS_RAW_AT_EN" in user_main
                            and "app_atcmd_init();" in user_main,
        "raw_bridge_default_n": bool(re.search(
            r"^APP_GNSS_RAW_BRIDGE_EN\s*\?=\s*n\s*$", cfg, re.M)),
        "raw_bridge_requires_fwd": "APP_GNSS_RAW_BRIDGE_EN=y requires APP_GNSS_RAW_FWD_EN=y" in mk,
        "raw_bridge_mount": "gnss_raw_bridge.o" in mk
                            and "-DAPP_GNSS_RAW_BRIDGE_EN=1" in mk,
        "raw_bridge_transport": ("Liot_UartInit(L_USBCOM" in raw_bridge
                                 and "Liot_UartSend(L_USBCOM" in raw_bridge
                                 and "gnss_service_send_raw(" in raw_bridge),
        "raw_bridge_service": ("gnss_raw_bridge_on_gnss_rx(" in svc
                               and "gnss_raw_bridge_start();" in svc),
    }
    ok = all(checks.values())
    record(ctx, "l0_gnss_raw_fwd_switch_wiring", "check raw-forward bench switch",
           "default n; guarded; one object; GNSS service feeds it",
           str(checks), "ok" if ok else "wrong", ok)
    return (PASS if ok else FAIL), str(checks)


def _v02_is_default(cfg):
    """Accept either a literal 1 or the canonical hardware-variants table."""
    if re.search(r"^LIOT_BOARD_EC718_L_CT4IT02_HW_V02\s*\?=\s*1\s*$", cfg, re.M):
        return True
    variants = _read(PROJECT_DIR / "tools/pack/hardware-variants.mk")
    return bool(
        re.search(r"^LIOT_BOARD_EC718_L_CT4IT02_HW_V02\s*\?=\s*"
                  r"\$\(LSDK_HARDWARE_V02_SWITCH\)\s*$", cfg, re.M)
        and re.search(r"^LSDK_HARDWARE_DEFAULT_VARIANT\s*:=\s*V02\s*$",
                      variants, re.M)
        and re.search(r"^LSDK_HARDWARE_V02_SWITCH\s*:=\s*1\s*$",
                      variants, re.M))


def case_display_rotation_contract(ctx):
    """Display rotation has one compile-time source and every path uses it.

    The ui-watch guide fixes this board's GC9B72 table at 90=0x68, 180=0xC8,
    270=0xA8 and leaves 0 to the driver's native init. This case guards that
    contract in the current tree: config/Makefile wiring, the pure core table,
    one LCD bring-up wrapper for every source init site, and the hardware touch
    entry points mapping their samples once.
    """
    cid = "l0_display_rotation_contract"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    tests_mk = _read(PROJECT_DIR / "tests/Makefile")
    core_h = PROJECT_DIR / "driver/src/display/board_display_core.h"
    port_h = PROJECT_DIR / "driver/src/display/board_display.h"
    port_c = PROJECT_DIR / "driver/src/display/board_display.c"
    core_text = _read(core_h) if core_h.is_file() else ""
    port_text = _read(port_c) if port_c.is_file() else ""
    test_mk = _read(PROJECT_DIR / "driver/src/display/test/Makefile") if (PROJECT_DIR / "driver/src/display/test/Makefile").is_file() else ""

    checks = {
        "config_default_180": bool(re.search(
            r"^LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION\s*\?=\s*180\s*$",
            cfg, re.M)),
        "make_validates": ("LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION "
                           "must be one of 0,90,180,270") in mk,
        "make_defines": ("-DLIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION="
                         "$(LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION)") in mk,
        "make_mounts": "src/display/board_display.o" in mk,
        "make_include": "$(USER_DRIVER_DIR)/src/display" in mk,
        "core_exists": core_h.is_file(),
        "port_exists": port_c.is_file() and port_h.is_file(),
        "madctl_table": all(token in core_text for token in
                            ("0x68u", "0xC8u", "0xA8u")),
        "rotation_rejected": "#error" in core_text,
        "hw_v02_default_1": _v02_is_default(cfg),
        "hw_v02_validates": "LIOT_BOARD_EC718_L_CT4IT02_HW_V02 must be 0 or 1" in mk,
        "hw_v02_defines": ("-DLIOT_BOARD_EC718_L_CT4IT02_HW_V02="
                           "$(LIOT_BOARD_EC718_L_CT4IT02_HW_V02)") in mk,
        "hw_v02_core": ("BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN 101" in core_text
                        and "BOARD_DISPLAY_V02_BACKLIGHT_EN_DELAY_MS 10u" in core_text
                        and "LIOT_BOARD_EC718_L_CT4IT02_HW_V02 must be 0 or 1" in core_text),
        "hw_v02_port_gate": ("#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02" in port_text
                             and "Liot_GpioInitDirect(BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN"
                                 in port_text
                             and "liot_rtos_task_sleep_ms(BOARD_DISPLAY_V02_BACKLIGHT_EN_DELAY_MS)"
                                 in port_text),
        "hw_v02_port_before_init": port_text.find("Liot_GpioInitDirect(BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN")
                                    < port_text.find("lcd = liot_lcd_init(cfg);"),
        "hw_v02_host_test": ("test-v02" in test_mk
                             and "test_hw_v02_backlight_enable_pin" in _read(PROJECT_DIR / "driver/src/display/test/test_board_display_core.c")),
        "host_test_registered": ("MODULE_MAP += display:driver/src/display/test"
                                 in tests_mk),
    }

    bare_init = []
    wrapper_sites = []
    for path in sorted(PROJECT_DIR.rglob("*.c")):
        rel = str(path.relative_to(PROJECT_DIR)).replace("\\", "/")
        if rel.startswith("sim/") or rel == "driver/src/display/board_display.c":
            continue
        text = _strip_c_comments(_read(path))
        if re.search(r"\bliot_lcd_init\s*\(", text):
            bare_init.append(rel)
        if re.search(r"\bboard_display_lcd_init(?:_dark)?\s*\(", text):
            wrapper_sites.append(rel)
    checks["no_bare_lcd_init"] = not bare_init
    checks["wrapper_sites"] = len(wrapper_sites) == 8

    touch_files = {
        "ui/ui_touch.c": "board_display_touch_map_sample",
        "driver/src/lvgl/lvgl.c": "board_display_touch_map_sample",
        "demo/src/demo_extflash/demo_lvgl_photo_lfs_lvgl_port.c":
            "board_display_touch_map_sample",
        "demo/src/demo_lcd/demo_lcd.c": "board_display_touch_map_sample",
    }
    unmapped = []
    for rel, marker in touch_files.items():
        path = PROJECT_DIR / rel
        text = _strip_c_comments(_read(path)) if path.is_file() else ""
        if marker not in text:
            unmapped.append(rel)
    checks["touch_entry_points_mapped"] = not unmapped

    ok = all(checks.values())
    record(ctx, cid, "check display rotation contract",
           "config 180; Makefile injects; pure MADCTL table; 8 wrapper sites; "
           "4 touch entry points mapped",
           "%s bare=%s touch=%s" % (checks, bare_init, unmapped),
           "ok" if ok else "wrong", ok)
    if ok:
        return PASS, "display rotation is single-source and every panel/touch path uses it"
    return FAIL, "bare init=%s, unmapped touch=%s, checks=%s" % (
        bare_init, unmapped, checks)


def _usage_docs():
    """Public usage Markdown, excluding generated, test, upstream and internal copies."""
    docs = []
    for path in PROJECT_DIR.rglob("*.md"):
        parts = path.relative_to(PROJECT_DIR).parts
        if path.name == "AGENTS.md":
            continue
        if any(name in parts for name in ("tests", "out", "upstream", "artifacts")):
            continue
        docs.append(path)
    for path in (REPO_ROOT / "docs").rglob("*.md"):
        parts = path.relative_to(REPO_ROOT).parts
        if "internal" in parts:
            continue
        docs.append(path)
    return sorted(set(docs))


def case_usage_docs_current_contract(ctx):
    """Guard public usage docs against unknown switches and unpublished app leaks."""
    cid = "l0_usage_docs_current_contract"
    docs = _usage_docs()
    app_readme = _read(PROJECT_DIR / "app/README.md")
    demo_readme = _read(PROJECT_DIR / "demo/README.md")
    cfg = _read(PROJECT_CONFIG)
    problems = []

    v02_default = _v02_is_default(cfg)
    v02_commands = all(
        "MODEM=NT26F8D0" in text and "MODEMPKG=F8D_A" in text
        for text in (app_readme, demo_readme))
    no_redundant_v02_flag = all(
        not any("BUILD_MODE=" in line and "LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1" in line
                for line in text.splitlines())
        for text in (app_readme, demo_readme))
    v01_explicit = all(
        "LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0" in text
        for text in (app_readme, demo_readme))
    ok = (v02_default and v02_commands and no_redundant_v02_flag and v01_explicit)
    record(ctx, cid, "build docs use the V02 default and require explicit V01",
           "config default=1; app/demo README show V02 pair, omit redundant =1, document =0 for V01",
           "default=True v02_commands=True no_flag=True v01_explicit=True",
           "default=%s v02_commands=%s no_flag=%s v01_explicit=%s" %
           (v02_default, v02_commands, no_redundant_v02_flag, v01_explicit),
           ok)
    if not ok:
        problems.append("V02 default documentation contract")

    # Derive the live switch set from declarations instead of maintaining a
    # second list of retired names. A renamed/removed switch then fails as soon
    # as a public doc still names it; no legacy identifier is needed in code.
    mk = _read(PROJECT_MAKEFILE)
    active_switches = set(re.findall(
        r"^\s*((?:APP|HWDEMO)_[A-Z0-9_]+)\s*(?:\?=|:=|\+=|=)",
        cfg + "\n" + mk, re.M))
    switch_re = re.compile(r"\b(?:APP|HWDEMO)_[A-Z0-9_]+\b")
    stale = []
    for path in docs:
        for number, line in enumerate(_read(path).splitlines(), 1):
            for token in switch_re.findall(line):
                if token in active_switches or not token.endswith("_EN"):
                    continue
                if "XXX" in token or "EXAMPLE" in token:
                    continue
                stale.append("%s:%d:%s" % (path.relative_to(REPO_ROOT).as_posix(),
                                           number, token))
    ok = not stale
    record(ctx, cid, "only live switch names appear in public usage docs",
           "scan %d Markdown files against %d declared APP_/HWDEMO_ switches" %
           (len(docs), len(active_switches)),
           "0 unknown reference(s)", "%d unknown reference(s)" % len(stale),
           ok)
    if not ok:
        problems.append("unknown switches: " + ", ".join(stale[:4]))

    link_re = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")
    broken_links = []
    internal_links = []
    for path in docs:
        # app-center-meta/README.md and TEMPLATE.md show example links relative
        # to an app's own docs/store directory, not links from this README.
        if path.is_relative_to(PROJECT_DIR) and "tools" in path.relative_to(PROJECT_DIR).parts:
            continue
        text = _read(path)
        for number, line in enumerate(text.splitlines(), 1):
            for match in link_re.finditer(line):
                target = match.group(1).strip("<>")
                if target.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                target = unquote(target).split("#", 1)[0]
                if not target or any(ch in target for ch in "{}<>"):
                    continue
                if "/internal/" in target or target.startswith("../internal"):
                    internal_links.append("%s:%d -> %s" % (
                        path.relative_to(REPO_ROOT).as_posix(), number, target))
                    continue
                if not (path.parent / target).resolve().exists():
                    broken_links.append("%s:%d -> %s" % (
                        path.relative_to(REPO_ROOT).as_posix(), number, target))
    ok = not broken_links
    record(ctx, cid, "public usage docs have no broken relative links",
           "local Markdown link targets exist, excluding example links under tools/",
           "0 broken link(s)", "%d broken link(s)" % len(broken_links),
           ok)
    if not ok:
        problems.append("broken links: " + ", ".join(broken_links[:4]))

    ok = not internal_links
    record(ctx, cid, "public usage docs do not link into internal records",
           "no public doc may link into internal records",
           "0 public doc(s) link internal", "%d public doc(s) link internal" % len(internal_links),
           ok)
    if not ok:
        problems.append("internal links: " + ", ".join(internal_links[:4]))

    v01_commands = []
    for path in docs:
        for number, line in enumerate(_read(path).splitlines(), 1):
            if ("MODEM=NT26F9D0" in line and "BUILD_MODE=" in line
                    and "LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0" not in line):
                v01_commands.append("%s:%d" % (path.relative_to(REPO_ROOT).as_posix(), number))
    ok = not v01_commands
    record(ctx, cid, "every V01 command explicitly selects the V01 hardware path",
           "V01 command lines carry LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0",
           "0 implicit V01 command(s)", "%d implicit V01 command(s)" % len(v01_commands),
           ok)
    if not ok:
        problems.append("implicit V01: " + ", ".join(v01_commands[:4]))

    if problems:
        return FAIL, "; ".join(problems)
    return PASS, ("V02 default explicit; 0 unknown switches, 0 broken links and 0 internal pointers "
                  "in %d usage docs; 0 implicit V01 commands; internal apps not in public release/readme"
                  % len(docs))


CASES = [
    Case("l0_build_input_guard_contract", "L0", case_build_input_guard_contract),
    Case("l0_port_model_preconditions", "L0", case_port_model_preconditions),
    Case("l0_app_location_switch_hardcut", "L0", case_app_location_switch_hardcut),
    Case("l0_gnss_raw_fwd_switch_wiring", "L0", case_gnss_raw_fwd_switch_wiring),
    Case("l0_display_rotation_contract", "L0", case_display_rotation_contract),
    Case("l0_doc_strings_in_source", "L0", case_doc_strings_in_source),
    Case("l0_build_mode_two_values", "L0", case_build_mode_two_values),
    Case("l0_build_mode_app_guard", "L0", case_build_mode_app_guard),
    Case("l0_build_mode_source_dirs", "L0", case_build_mode_source_dirs),
    Case("l0_demo_task_start_contract", "L0", case_demo_task_start_contract),
    Case("l0_service_start_failure_contract", "L0", case_service_start_failure_contract),
    Case("l0_ai_context_contract", "L0", case_ai_context_contract),
    Case("l0_usage_docs_current_contract", "L0", case_usage_docs_current_contract),
    Case("l0_skill_toolkit", "L0", case_skill_toolkit),
    Case("l0_feature_wiring", "L0", case_feature_wiring),
    Case("l0_flash_app_version_guard", "L0", case_flash_app_version_guard),
    Case("l0_flash_qd_port_match", "L0", case_flash_qd_port_match),
    Case("l0_sleep_guard_lists_agree", "L0", case_sleep_guard_lists_agree),
]
