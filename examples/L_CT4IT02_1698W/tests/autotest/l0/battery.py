"""The battery stack: ADC divider, the voltage window, charging, the gauge page.

Red here means a reading is computed from the wrong divider or window - the
failure a user sees as a gauge that never leaves 100%."""

import re
from .helpers import (ATCMD_C, BATTERY_DIR, BATTERY_SERVICE_C, BATTERY_UI_CASES, Case, FAIL, PASS, PROJECT_CONFIG, PROJECT_DIR, PROJECT_MAKEFILE, _build_mode_arms, _read, _strip_c_comments, re, record)


def case_battery_adc_switch_default(ctx):
    """HWDEMO_BATTERY_ADC_EN must exist and default to n in config (skill: new switch).

    A HWDEMO_* switch without a config default silently stays off for everyone
    else, so the default is part of the contract, not a convenience."""
    cfg = _read(PROJECT_CONFIG)
    m = re.search(r"^HWDEMO_BATTERY_ADC_EN\s*\?=\s*(\S+)", cfg, re.M)
    value = m.group(1) if m else "<missing>"
    record(ctx, "l0_battery_adc_switch_default", "find config default",
           "HWDEMO_BATTERY_ADC_EN ?= n in examples/L_CT4IT02_1698W/config",
           value, "ok" if value == "n" else "wrong", value == "n")
    if not m:
        return FAIL, "config does not declare HWDEMO_BATTERY_ADC_EN"
    if value != "n":
        return FAIL, "HWDEMO_BATTERY_ADC_EN defaults to %r, expected 'n'" % value
    return PASS, "config declares HWDEMO_BATTERY_ADC_EN ?= n (off by default)"


def case_battery_adc_makefile_wiring(ctx):
    """The battery ADC demo must be wired inside the demo arm, one .o per .c.

    demo mode has no wildcard compilation: a missing .o is not a compile error
    until link time. The demo arm owns the HWDEMO_* switch block; the app arm
    may reuse the same service only through the derived Settings surface."""
    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, "l0_battery_adc_makefile_wiring", "locate demo/app arms",
               "ifeq demo ... else ifeq app ...", "missing", "wrong", False)
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"

    switch = "ifeq ($(HWDEMO_BATTERY_ADC_EN), y)"
    service_obj = "$(BATTERY_SERVICE_DIR_REL)/battery_service.o"
    demo_entry_obj = "$(DEMO_DIR)/src/demo_battery/demo_battery.o"
    inc = "CFLAGS_INC += -I $(DEMO_DIR)/src/demo_battery"
    define = "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_EN"

    checks = (("switch block", switch), ("shared service object", service_obj),
              ("demo compatibility entry", demo_entry_obj),
              ("include path", inc), ("compile define", define))
    all_in_demo = True
    for name, needle in checks:
        in_demo = needle in demo_arm
        in_app = needle in app_arm
        record(ctx, "l0_battery_adc_makefile_wiring", "check %s" % name,
               "%s in the demo arm (app Settings may reuse it)" % needle,
               "demo=%s app=%s" % (in_demo, in_app),
               "ok" if in_demo else "wrong",
               in_demo)
        if not in_demo:
            all_in_demo = False

    app_reuse = ("_APP_SETTINGS_SURFACE_EN" in app_arm
                 and "APP_SETTINGS_BATTERY_EN=1" in app_arm
                 and service_obj in app_arm
                 and demo_entry_obj not in app_arm
                 and "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_EN" in app_arm)
    record(ctx, "l0_battery_adc_makefile_wiring", "app Settings reuses battery service",
           "derived Settings mounts the shared service, not the demo entry, in the app arm",
           "app_reuse=%s" % app_reuse, "ok" if app_reuse else "wrong", app_reuse)
    if not app_reuse:
        all_in_demo = False

    if not all_in_demo:
        return FAIL, ("battery ADC wiring incomplete; expected %s inside "
                      "BUILD_MODE=demo or the Settings app arm" % (service_obj,))
    return PASS, "shared battery service wired to both modes; demo entry stays demo-only"


def case_battery_adc_core_seam_and_task(ctx):
    """The demo must keep a host-testable core seam and register its task once.

    Numeric decisions live in battery_core.h (host-testable, no liot_*),
    and 0demo_main.c must create liot_battery_adc_demo_thread exactly once under
    the switch guard — a demo that compiles but is never started is the failure
    mode this case exists to catch."""
    core = PROJECT_DIR / "app/inc/battery_core.h"
    glue = BATTERY_SERVICE_C
    demo_entry = PROJECT_DIR / "demo/src/demo_battery/demo_battery.c"
    main_c = PROJECT_DIR / "demo/src/0demo_main.c"

    seam_ok = core.is_file()
    record(ctx, "l0_battery_adc_core_seam_and_task", "locate core seam",
           "app/inc/battery_core.h exists",
           "present" if seam_ok else "missing", "ok" if seam_ok else "wrong", seam_ok)

    uses_seam = False
    if glue.is_file():
        uses_seam = '#include "battery_core.h"' in _read(glue)
    record(ctx, "l0_battery_adc_core_seam_and_task", "glue includes the seam",
           'battery_service.c includes "battery_core.h"',
           "present" if uses_seam else "absent", "ok" if uses_seam else "wrong", uses_seam)

    text = _read(main_c)
    proto = "void liot_battery_adc_demo_thread(void *argv);"
    create = 'demo_start_task("battery_adc", "liot_battery_adc_demo", 4096,\n                    liot_battery_adc_demo_thread)'
    guard = re.search(r"#ifdef HWDEMO_BATTERY_ADC_EN", text)
    n_proto = text.count(proto)
    n_create = text.count(create)
    record(ctx, "l0_battery_adc_core_seam_and_task", "count task registration",
           "1 prototype and 1 demo_start_task registration",
           "prototypes=%d creates=%d" % (n_proto, n_create),
           "ok" if (n_proto == 1 and n_create == 1) else "wrong",
           n_proto == 1 and n_create == 1)
    record(ctx, "l0_battery_adc_core_seam_and_task", "check switch guard",
           "#ifdef HWDEMO_BATTERY_ADC_EN present in 0demo_main.c",
           "present" if guard else "absent",
           "ok" if guard else "wrong", bool(guard))

    if not seam_ok:
        return FAIL, "core seam battery_core.h missing"
    if not uses_seam:
        return FAIL, "battery_service.c does not include battery_core.h"
    adapter_ok = (demo_entry.is_file()
                  and "board_battery_service_thread(argv)" in _read(demo_entry))
    record(ctx, "l0_battery_adc_core_seam_and_task", "demo entry delegates to shared service",
           "demo_battery.c forwards its legacy entry to board_battery_service_thread",
           "present" if adapter_ok else "missing",
           "ok" if adapter_ok else "wrong", adapter_ok)
    if n_proto != 1 or n_create != 1:
        return FAIL, ("task registration is not exactly once: prototypes=%d creates=%d"
                      % (n_proto, n_create))
    if not guard:
        return FAIL, "0demo_main.c has no #ifdef HWDEMO_BATTERY_ADC_EN guard"
    if not adapter_ok:
        return FAIL, "demo compatibility entry does not delegate to the shared service"
    return PASS, "shared core seam present; demo task delegates once behind the switch guard"


def case_battery_adc_host_test_registered(ctx):
    """The core seam must be registered in the L1 host-test line.

    A seam nobody runs is dead weight: tests/Makefile MODULE_MAP is what makes
    `make host-test` cover it, and the module needs its own test/ triple."""
    tests_mk = PROJECT_DIR / "tests/Makefile"
    entry = "battery_adc:demo/src/demo_battery/test"
    test_dir = PROJECT_DIR / "demo/src/demo_battery/test"
    text = _read(tests_mk)
    registered = entry in text
    record(ctx, "l0_battery_adc_host_test_registered", "check MODULE_MAP entry",
           "MODULE_MAP += %s in tests/Makefile" % entry,
           "present" if registered else "absent",
           "ok" if registered else "wrong", registered)

    triple = [name for name in ("Makefile", "README.md") if (test_dir / name).is_file()]
    has_test_c = any(test_dir.glob("test_*.c")) if test_dir.is_dir() else False
    triple_ok = len(triple) == 2 and has_test_c
    record(ctx, "l0_battery_adc_host_test_registered", "check test/ triple",
           "test/Makefile + test_*.c + test/README.md",
           "found: %s%s" % (", ".join(triple), " + test_*.c" if has_test_c else ""),
           "ok" if triple_ok else "wrong", triple_ok)

    if not registered:
        return FAIL, "tests/Makefile MODULE_MAP does not register battery_adc"
    if not triple_ok:
        return FAIL, "demo/src/demo_battery/test/ is missing its Makefile/README/test_*.c"
    return PASS, "host test module registered and test/ triple present"


def case_battery_adc_log_arg_budget(ctx):
    """Golden-sample log discipline: at most 4 dynamic args per liot_trace.

    EC718 caps liot_trace at 4 dynamic arguments (examples AGENTS.md §3), and the
    prefix is a literal, so the format string must carry at most 4 conversions
    after the prefix. Fields beyond that must be split into more calls."""
    glue = BATTERY_SERVICE_C
    at_c = PROJECT_DIR / "demo/src/demo_battery/demo_battery_at.c"
    sources = [glue] + ([at_c] if at_c.is_file() else [])
    worst = 0
    worst_fmt = ""
    n_prefix = 0
    for path in sources:
        text = _read(path)
        for fmt, _args in re.findall(r'liot_trace\(\s*"((?:[^"\\]|\\.)*)"((?:[^;]|\n)*?)\);', text):
            n = len(re.findall(r"%[-#0-9.l]*[a-zA-Z]", fmt))
            if n > worst:
                worst, worst_fmt = n, fmt
        n_prefix += text.count('DEMO_LOG_PREFIX')
    ok = worst <= 4
    record(ctx, "l0_battery_adc_log_arg_budget", "count format conversions",
           "every liot_trace format string (glue + AT) has <= 4 conversions",
           "worst=%d (%r)" % (worst, worst_fmt), "ok" if ok else "wrong", ok)

    record(ctx, "l0_battery_adc_log_arg_budget", "check log prefix",
           'DEMO_LOG_PREFIX "[bat_adc]" used for every line (glue + AT)',
           "%d uses" % n_prefix, "ok" if n_prefix >= 5 else "wrong", n_prefix >= 5)

    if not ok:
        return FAIL, "liot_trace with %d conversions exceeds the 4-argument budget: %r" % (
            worst, worst_fmt)
    return PASS, "all liot_trace calls within the 4-argument budget (worst=%d)" % worst


def case_battery_adc_div_switch(ctx):
    """HWDEMO_BATTERY_ADC_DIV_NUM/DEN must reach the compiler and the core default config.

    The external divider ratio is a *board* property (aio and bypass share the same
    resistors), so the firmware has to be told about it: a 3:1 rework left on the
    2:1 default reports every reading 50 % low, and a define that never reaches the
    compiler is indistinguishable from a board that was never reworked. This case
    pins the whole chain: config default -> Makefile -D (demo arm only) -> core
    default config -> geometry guard in the boot log.
    """
    cfg = _read(PROJECT_CONFIG)
    num_s = den_s = None
    m = re.search(r"^HWDEMO_BATTERY_ADC_DIV_NUM\s*\?=\s*(\S+)", cfg, re.M)
    if m:
        num_s = m.group(1)
    m = re.search(r"^HWDEMO_BATTERY_ADC_DIV_DEN\s*\?=\s*(\S+)", cfg, re.M)
    if m:
        den_s = m.group(1)

    numbers_ok = bool(num_s and den_s and num_s.isdigit() and den_s.isdigit()
                      and int(den_s) > 0 and int(num_s) > 0)
    record(ctx, "l0_battery_adc_div_switch", "find config defaults",
           "HWDEMO_BATTERY_ADC_DIV_NUM ?= <int> and _DEN ?= <int> in config",
           "num=%s den=%s" % (num_s, den_s),
           "ok" if numbers_ok else "wrong", numbers_ok)

    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, "l0_battery_adc_div_switch", "locate demo/app arms",
               "ifeq demo ... else ifeq app ...", "missing", "wrong", False)
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"

    checks = (
        ("num define", "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_DIV_NUM=$(HWDEMO_BATTERY_ADC_DIV_NUM)"),
        ("den define", "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_DIV_DEN=$(HWDEMO_BATTERY_ADC_DIV_DEN)"),
    )
    all_in_demo = True
    for name, needle in checks:
        in_demo = needle in demo_arm
        in_app = needle in app_arm
        record(ctx, "l0_battery_adc_div_switch", "check %s" % name,
               "%s in the demo arm (app Settings may reuse it)" % needle,
               "demo=%s app=%s" % (in_demo, in_app),
               "ok" if in_demo else "wrong",
               in_demo)
        if not in_demo:
            all_in_demo = False

    core = PROJECT_DIR / "app/inc/battery_core.h"
    header = _read(core)
    header_checks = (
        ("fallback default", "#ifndef HWDEMO_BATTERY_ADC_DIV_NUM"),
        ("default num", "#define DEMO_BAT_DIVIDER_NUM_DEFAULT       (HWDEMO_BATTERY_ADC_DIV_NUM)"),
        ("default den", "#define DEMO_BAT_DIVIDER_DEN_DEFAULT       (HWDEMO_BATTERY_ADC_DIV_DEN)"),
        ("pin helper", "demo_bat_pin_from_vbat("),
        ("geometry guard", "demo_bat_bypass_pin_ok("),
    )
    header_ok = True
    for name, needle in header_checks:
        present = needle in header
        record(ctx, "l0_battery_adc_div_switch", "check core %s" % name,
               "%r in battery_core.h" % needle,
               "present" if present else "missing",
               "ok" if present else "wrong", present)
        if not present:
            header_ok = False

    glue = _read(BATTERY_SERVICE_C)
    glue_checks = (
        ("boot geometry line", "pin@%dmV=%dmV bypass_limit=%dmV"),
        ("too-small warning", "warning: divider too small for bypass, need >= %d:1"),
        ("uses pin helper", "demo_bat_pin_from_vbat(&g_demo_bat_cfg"),
        ("uses geometry guard", "demo_bat_bypass_pin_ok(&g_demo_bat_cfg"),
        ("bypass crosscheck", "crosscheck vbat_ch=%dmV bypass_div=%d delta=%dmV"),
    )
    glue_ok = True
    for name, needle in glue_checks:
        present = needle in glue
        record(ctx, "l0_battery_adc_div_switch", "check glue %s" % name,
               "%r in battery_service.c" % needle,
               "present" if present else "missing",
               "ok" if present else "wrong", present)
        if not present:
            glue_ok = False

    # The configured ratio must keep a full battery inside BYPASS's 1.6 V window.
    geometry_ok = False
    if numbers_ok:
        pin_mv = 4200 * int(den_s) // int(num_s)
        geometry_ok = pin_mv <= 1600
        record(ctx, "l0_battery_adc_div_switch", "check bypass geometry",
               "4200 mV battery -> pin <= 1600 mV (needs >= 3:1)",
               "divider=%s:%s pin@4200mV=%dmV" % (num_s, den_s, pin_mv),
               "ok" if geometry_ok else "wrong", geometry_ok)

    ok = numbers_ok and all_in_demo and header_ok and glue_ok and geometry_ok
    if not ok:
        return FAIL, "divider switch incomplete: numbers=%s demo_arm=%s core=%s glue=%s geometry=%s" % (
            numbers_ok, all_in_demo, header_ok, glue_ok, geometry_ok)
    return PASS, "divider %s:%s wired through config -> -D -> core, bypass-capable" % (
        num_s, den_s)


def case_battery_adc_window_switch(ctx):
    """HWDEMO_BATTERY_ADC_WINDOW_MAX_MV/MIN_MV must reach the core default config.

    The judgement window is a board property: a board with no battery fitted
    reads 4.20-4.23 V on the VBAT channel and warns every cycle against the
    single-cell 4200 mV ceiling (2026-11-23 measured 4196-4233 mV), while a real
    battery pack wants the Li-ion window. This case pins the chain config ->
    Makefile -D (demo arm only) -> core, and keeps the board from *narrowing*
    the window: it may only widen the single-cell default (min <= 3000,
    max >= 4200), never exclude a genuinely full or empty cell.
    """
    cfg = _read(PROJECT_CONFIG)
    max_s = min_s = None
    m = re.search(r"^HWDEMO_BATTERY_ADC_WINDOW_MAX_MV\s*\?=\s*(\S+)", cfg, re.M)
    if m:
        max_s = m.group(1)
    m = re.search(r"^HWDEMO_BATTERY_ADC_WINDOW_MIN_MV\s*\?=\s*(\S+)", cfg, re.M)
    if m:
        min_s = m.group(1)

    numbers_ok = bool(max_s and min_s and max_s.isdigit() and min_s.isdigit()
                      and int(max_s) > int(min_s))
    record(ctx, "l0_battery_adc_window_switch", "find config defaults",
           "HWDEMO_BATTERY_ADC_WINDOW_MAX_MV ?= <int> and _MIN_MV ?= <int>",
           "max=%s min=%s" % (max_s, min_s),
           "ok" if numbers_ok else "wrong", numbers_ok)

    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, "l0_battery_adc_window_switch", "locate demo/app arms",
               "ifeq demo ... else ifeq app ...", "missing", "wrong", False)
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"

    checks = (
        ("max define",
         "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_WINDOW_MAX_MV=$(HWDEMO_BATTERY_ADC_WINDOW_MAX_MV)"),
        ("min define",
         "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_WINDOW_MIN_MV=$(HWDEMO_BATTERY_ADC_WINDOW_MIN_MV)"),
    )
    all_in_demo = True
    for name, needle in checks:
        in_demo = needle in demo_arm
        in_app = needle in app_arm
        record(ctx, "l0_battery_adc_window_switch", "check %s" % name,
               "%s in the demo arm (app Settings may reuse it)" % needle,
               "demo=%s app=%s" % (in_demo, in_app),
               "ok" if in_demo else "wrong",
               in_demo)
        if not in_demo:
            all_in_demo = False

    header = _read(PROJECT_DIR / "app/inc/battery_core.h")
    header_checks = (
        ("max fallback", "#ifndef HWDEMO_BATTERY_ADC_WINDOW_MAX_MV"),
        ("min fallback", "#ifndef HWDEMO_BATTERY_ADC_WINDOW_MIN_MV"),
        ("effective max", "#define DEMO_BAT_VBAT_WINDOW_MAX_MV        (HWDEMO_BATTERY_ADC_WINDOW_MAX_MV)"),
        ("effective min", "#define DEMO_BAT_VBAT_WINDOW_MIN_MV        (HWDEMO_BATTERY_ADC_WINDOW_MIN_MV)"),
        ("used by default config", "cfg.vbat_max_mv = DEMO_BAT_VBAT_WINDOW_MAX_MV;"),
        ("window validated", "cfg->vbat_min_mv >= cfg->vbat_max_mv"),
    )
    header_ok = True
    for name, needle in header_checks:
        present = needle in header
        record(ctx, "l0_battery_adc_window_switch", "check core %s" % name,
               "%r in battery_core.h" % needle,
               "present" if present else "missing",
               "ok" if present else "wrong", present)
        if not present:
            header_ok = False

    widening_ok = False
    if numbers_ok:
        widening_ok = int(min_s) <= 3000 and int(max_s) >= 4200
        record(ctx, "l0_battery_adc_window_switch", "check the window only widens",
               "min <= 3000 and max >= 4200 (single-cell default must stay inside)",
               "min=%s max=%s" % (min_s, max_s),
               "ok" if widening_ok else "wrong", widening_ok)

    ok = numbers_ok and all_in_demo and header_ok and widening_ok
    if not ok:
        return FAIL, ("window switch incomplete: numbers=%s demo_arm=%s core=%s "
                      "widening=%s" % (numbers_ok, all_in_demo, header_ok,
                                       widening_ok))
    return PASS, ("window %s-%s mV wired through config -> -D -> core, covers the "
                  "single-cell default" % (min_s, max_s))


def case_battery_adc_src_switch(ctx):
    """HWDEMO_BATTERY_ADC_SRC picks the sampling source; default must be the VBAT channel.

    The demo can read either the chip-internal VBAT channel (default: 6/32 internal
    divider, 2.2-4.8 V, no external parts) or the external on-demand 47K/47K divider
    on PIN96. A selector without a config default, or one that never reaches the
    compiler as a define, silently builds the other source - and then reports a
    plausible but wrong voltage, which is exactly the failure this case prevents.
    """
    cfg = _read(PROJECT_CONFIG)
    m = re.search(r"^HWDEMO_BATTERY_ADC_SRC\s*\?=\s*(\S+)", cfg, re.M)
    value = m.group(1) if m else "<missing>"
    record(ctx, "l0_battery_adc_src_switch", "find config default",
           "HWDEMO_BATTERY_ADC_SRC ?= vbat in examples/L_CT4IT02_1698W/config",
           value, "ok" if value == "vbat" else "wrong", value == "vbat")

    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, "l0_battery_adc_src_switch", "locate demo/app arms",
               "ifeq demo ... else ifeq app ...", "missing", "wrong", False)
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"

    checks = (
        ("selector block", "ifeq ($(HWDEMO_BATTERY_ADC_SRC), aio)"),
        ("aio define", "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_SRC_AIO"),
        ("vbat define", "CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_SRC_VBAT"),
    )
    all_in_demo = True
    for name, needle in checks:
        in_demo = needle in demo_arm
        in_app = needle in app_arm
        record(ctx, "l0_battery_adc_src_switch", "check %s" % name,
               "%s in the demo arm (app Settings may reuse it)" % needle,
               "demo=%s app=%s" % (in_demo, in_app),
               "ok" if in_demo else "wrong",
               in_demo)
        if not in_demo:
            all_in_demo = False

    glue = BATTERY_SERVICE_C
    text = _read(glue)
    branches = text.count("HWDEMO_BATTERY_ADC_SRC_AIO")
    record(ctx, "l0_battery_adc_src_switch", "check glue consumes the selector",
           "battery_service.c branches on HWDEMO_BATTERY_ADC_SRC_AIO",
           "%d references" % branches, "ok" if branches >= 1 else "wrong",
           branches >= 1)

    if value != "vbat":
        return FAIL, "HWDEMO_BATTERY_ADC_SRC defaults to %r, expected 'vbat'" % value
    if not all_in_demo:
        return FAIL, ("source selector wiring incomplete or leaking into the app arm; "
                      "expected both -D defines inside BUILD_MODE=demo")
    if branches < 1:
        return FAIL, "battery_service.c does not branch on HWDEMO_BATTERY_ADC_SRC_AIO"
    return PASS, "selector defaults to vbat and both defines are wired in the demo arm"


def case_battery_adc_atcmd_switch(ctx):
    """AT+BATSRC must exist: read/test/set branches, core parser, one table.

    Runtime source switching is what makes both paths testable without a rebuild,
    so the command is part of the contract rather than a debug convenience:
      - the handler must cover READ/TEST/SET and reject anything else;
      - it must parse through battery_core.h (the host-tested seam)
        instead of duplicating the vbat/aio strings;
      - the table entry lives in demo_atcmd.c, while demo_battery_at.c must not
        register a table of its own (the SDK replaces it wholesale)."""
    cid = "l0_battery_adc_atcmd_switch"
    at_c = PROJECT_DIR / "demo/src/demo_battery/demo_battery_at.c"
    glue = BATTERY_SERVICE_C
    demo_entry = PROJECT_DIR / "demo/src/demo_battery/demo_battery.c"
    header = PROJECT_DIR / "app/inc/battery_service.h"
    mk = _read(PROJECT_MAKEFILE)

    if not at_c.is_file():
        record(ctx, cid, "locate AT module", "demo_battery_at.c exists",
               "missing", "wrong", False)
        return FAIL, "demo_battery_at.c missing"

    text = _read(at_c)
    checks = (
        ("set branch", "LIOT_AT_CMD_SET"),
        ("read branch", "LIOT_AT_CMD_READ"),
        ("test branch", "LIOT_AT_CMD_TEST"),
        ("core parser", "demo_bat_source_parse("),
        ("reply golden", '"+BATSRC: (vbat,aio,bypass)"'),
    )
    all_ok = True
    for name, needle in checks:
        ok = needle in text
        record(ctx, cid, "check %s" % name,
               "%s present in demo_battery_at.c" % needle,
               "present" if ok else "absent", "ok" if ok else "wrong", ok)
        if not ok:
            all_ok = False

    no_register = "liot_atcmd_register(" not in _strip_c_comments(text)
    record(ctx, cid, "no private table", "demo_battery_at.c has no register call",
           "absent" if no_register else "present",
           "ok" if no_register else "wrong", no_register)

    hub = _read(ATCMD_C)
    hub_ok = ('LIOT_ATCMD("+BATSRC", bat_src_atcmd)' in hub and
              'LIOT_ATCMD("+BAT", bat_status_atcmd)' in hub and
              'LIOT_ATCMD("+CHG", bat_chg_atcmd)' in hub and
              "#if defined(DEMO_ATCMD_BAT_EN)" in hub)
    record(ctx, cid, "hub table entries",
           "BATSRC/BAT/CHG under DEMO_ATCMD_BAT_EN in demo_atcmd.c",
           "present" if hub_ok else "missing", "ok" if hub_ok else "wrong", hub_ok)

    proto_ok = ("demo_bat_source_get(void)" in _read(header) and
                "demo_bat_source_set(demo_bat_source_e" in _read(header))
    record(ctx, cid, "public prototypes", "source get/set declared in battery_service.h",
           "present" if proto_ok else "missing", "ok" if proto_ok else "wrong",
           proto_ok)

    glue_text = _read(glue)
    no_init = ("demo_bat_atcmd_init" not in glue_text
               and "demo_bat_atcmd_init" not in _read(demo_entry))
    record(ctx, cid, "no AT init from glue",
           "shared service and demo entry do not register a private AT table",
           "absent" if no_init else "present", "ok" if no_init else "wrong", no_init)

    obj = "$(DEMO_DIR)/src/demo_battery/demo_battery_at.o"
    gate_at = mk.find("ifeq ($(HWDEMO_ATCMD_BAT_EN), y)")
    obj_at = mk.find(obj, gate_at if gate_at >= 0 else 0)
    obj_ok = gate_at >= 0 and obj_at > gate_at
    record(ctx, cid, "object rule",
           "%s emitted inside the HWDEMO_ATCMD_BAT_EN block" % obj,
           "present" if obj_ok else "missing", "ok" if obj_ok else "wrong", obj_ok)

    ok = all_ok and no_register and hub_ok and proto_ok and no_init and obj_ok
    if not ok:
        return FAIL, ("AT+BATSRC wiring incomplete: handler=%s no_reg=%s hub=%s "
                      "proto=%s no_init=%s obj=%s"
                      % (all_ok, no_register, hub_ok, proto_ok, no_init, obj_ok))
    return PASS, ("AT+BATSRC handler in the demo file, entries in demo_atcmd.c, "
                  "one registration, no glue init")


def case_battery_ui_switch_and_wiring(ctx):
    """HWDEMO_BATTERY_UI_LVGL_EN must default to n and be wired in demo mode.

    The UI is a second task on top of the battery service, so it must never be
    compiled without HWDEMO_BATTERY_ADC_EN. demo mode has no wildcard
    compilation: a missing .o only shows up at link time or as a dead screen,
    so the switch, its .o, its -D and the config default are one contract.
    The old standalone demo_lvgl_charge switch must be gone."""
    cfg = _read(PROJECT_CONFIG)
    m = re.search(r"^HWDEMO_BATTERY_UI_LVGL_EN\s*\?=\s*(\S+)", cfg, re.M)
    value = m.group(1) if m else "<missing>"
    default_ok = (value == "n")
    record(ctx, BATTERY_UI_CASES, "find config default",
           "HWDEMO_BATTERY_UI_LVGL_EN ?= n in examples/L_CT4IT02_1698W/config",
           value, "ok" if default_ok else "wrong", default_ok)

    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, BATTERY_UI_CASES, "locate demo/app arms",
               "ifeq demo ... else ifeq app ...", "missing", "wrong", False)
        return FAIL, "Makefile demo/app BUILD_MODE arms not both present"

    makefile = _read(PROJECT_DIR / "Makefile")
    needles = (
        ("switch block", "ifeq ($(HWDEMO_BATTERY_UI_LVGL_EN), y)"),
        ("service requirement",
         "$(error HWDEMO_BATTERY_UI_LVGL_EN=y requires HWDEMO_BATTERY_ADC_EN=y)"),
        ("ui object", "$(DEMO_DIR)/src/demo_battery/demo_battery_ui.o"),
        ("compile define", "CFLAGS_DEFS += -DHWDEMO_BATTERY_UI_LVGL_EN"),
    )
    wired_ok = True
    for name, needle in needles:
        ok = (needle in demo_arm) and (needle not in app_arm)
        record(ctx, BATTERY_UI_CASES, "check %s" % name,
               "%s in the demo arm (app Settings may reuse it)" % needle,
               "present" if ok else "missing or leaking into the app arm",
               "ok" if ok else "wrong", ok)
        wired_ok = wired_ok and ok

    old_switch = "HWDEMO_LVGL_CHARGE_EN"
    switch_gone = (old_switch not in makefile) and (old_switch not in cfg)
    record(ctx, BATTERY_UI_CASES, "old charge switch removed",
           "HWDEMO_LVGL_CHARGE_EN absent from Makefile and config",
           "present" if switch_gone else "still referenced",
           "ok" if switch_gone else "wrong", switch_gone)

    old_dir = PROJECT_DIR / "demo/src/demo_lvgl_charge"
    dir_gone = not old_dir.exists()
    record(ctx, BATTERY_UI_CASES, "old module removed",
           "demo/src/demo_lvgl_charge does not exist",
           "absent" if dir_gone else "still present",
           "ok" if dir_gone else "wrong", dir_gone)

    tests_text = _read(PROJECT_DIR / "tests/Makefile")
    host_ok = "MODULE_MAP += battery_adc:demo/src/demo_battery/test" in tests_text
    no_charge_test = "lvgl_charge:" not in tests_text
    record(ctx, BATTERY_UI_CASES, "host test registered once",
           "tests/Makefile maps battery_adc and no lvgl_charge module",
           "battery=%s old=%s" % (host_ok, no_charge_test),
           "ok" if (host_ok and no_charge_test) else "wrong",
           host_ok and no_charge_test)

    checks = (default_ok, wired_ok, switch_gone, dir_gone, host_ok, no_charge_test)
    if not all(checks):
        return FAIL, "battery UI wiring incomplete (see failed rows)"
    return PASS, ("HWDEMO_BATTERY_UI_LVGL_EN ?= n; .o + -D + ADC dependency guard "
                  "in the demo arm; old charge module/switch removed")


def case_battery_ui_core_and_task(ctx):
    """The screen is a pure view of the service snapshot, behind one task.

    demo_battery_ui.c must not read the ADC or keep its own charging model:
    demo_battery_get_status() is the only input. The only display-only mapping is
    100% + CHARGING -> FULL (CV top-off); AT+CHG? still exposes the raw pins.
    0demo_main.c creates exactly one UI task behind the switch, and AT+CHG lives
    in the battery AT table (one table per firmware)."""
    ui_core = BATTERY_DIR / "demo_battery_ui_core.h"
    ui = BATTERY_DIR / "demo_battery_ui.c"
    ui_text = _read(ui) if ui.is_file() else ""
    seam_ok = ui_core.is_file() and ('#include "demo_battery_ui_core.h"' in ui_text)
    record(ctx, BATTERY_UI_CASES, "UI core seam present",
           "demo_battery_ui_core.h exists and is included by demo_battery_ui.c",
           "present" if seam_ok else "missing", "ok" if seam_ok else "wrong",
           seam_ok)

    snapshot_ok = ("demo_battery_get_status" in ui_text) and \
                  ("liot_adc_get_volt" not in ui_text) and \
                  ("demo_bat_ema_apply" not in ui_text)
    record(ctx, BATTERY_UI_CASES, "UI reads the service snapshot",
           "demo_battery_get_status() used; no direct ADC/EMA in the UI",
           "present" if snapshot_ok else "absent",
           "ok" if snapshot_ok else "wrong", snapshot_ok)

    main_text = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    proto = "void liot_battery_ui_demo_thread(void *argv);"
    create = ('demo_start_task("battery_ui", "liot_battery_ui_demo", 16 * 1024,\n'
              '                    liot_battery_ui_demo_thread)')
    n_proto = main_text.count(proto)
    n_create = main_text.count(create)
    guard = "#ifdef HWDEMO_BATTERY_UI_LVGL_EN" in main_text
    task_ok = (n_proto == 1) and (n_create == 1) and guard
    record(ctx, BATTERY_UI_CASES, "UI task registered once",
           "prototype x1, task create x1, #ifdef HWDEMO_BATTERY_UI_LVGL_EN",
           "proto=%d create=%d guard=%s" % (n_proto, n_create, guard),
           "ok" if task_ok else "wrong", task_ok)

    at_text = _strip_c_comments(_read(BATTERY_DIR / "demo_battery_at.c"))
    hub_text = _read(ATCMD_C)
    at_ok = ('LIOT_ATCMD("+CHG", bat_chg_atcmd)' in hub_text) and \
            ("demo_bat_chg_parse_set" in at_text) and \
            ("liot_atcmd_register(" not in at_text)
    record(ctx, BATTERY_UI_CASES, "AT+CHG in the unified table",
           "demo_atcmd.c lists BATSRC/BAT/CHG; the battery file only parses",
           "present" if at_ok else "absent", "ok" if at_ok else "wrong", at_ok)

    checks = (seam_ok, snapshot_ok, task_ok, at_ok)
    if not all(checks):
        return FAIL, "battery UI seam/task/AT contract broken (see failed rows)"
    return PASS, ("UI is a snapshot-only view behind one task; AT+CHG shares "
                  "the single battery AT table")


def case_battery_charge_core_contract(ctx):
    """The charging rules live in the host-tested core, not in the glue.

    The board carries an ETA40543 whose STAT/STDBY open-drain pins are wired to
    module PIN54/PIN80; the core decodes them (both active = FAULT) and the
    service enables the internal pull-ups. USB+percentage inference is only the
    fallback when those pins cannot be initialized, so both rule sets must stay
    in battery_core.h and be host-tested."""
    core_text = _read(PROJECT_DIR / "app/inc/battery_core.h")
    required = (
        "DEMO_BAT_CHG_CHRG_PIN",
        "DEMO_BAT_CHG_STDBY_PIN",
        "DEMO_BAT_CHG_PIN_PULL_UP",
        "demo_bat_chg_from_pins",
        "demo_bat_chg_pin_filter_step",
        "demo_bat_chg_set_pin_state",
        "DEMO_BAT_CHG_FULL_HOLD_MS",
        "DEMO_BAT_CHG_FULL_EXIT_PCT",
        "DEMO_BAT_CHG_MAX_DT_MS",
        "demo_bat_chg_update",
        "demo_bat_chg_parse_set",
        "demo_bat_chg_text",
    )
    missing = [name for name in required if name not in core_text]
    core_ok = not missing
    record(ctx, BATTERY_UI_CASES, "core owns the charging rules",
           "pin decode/filter + fallback hold/exit/dt constants in battery_core.h",
           "missing=%s" % ",".join(missing) if missing else "all present",
           "ok" if core_ok else "wrong", core_ok)

    glue_text = _read(BATTERY_SERVICE_C)
    pins_ok = ("DEMO_BAT_CHG_CHRG_PIN" in glue_text) and \
              ("DEMO_BAT_CHG_STDBY_PIN" in glue_text) and \
              ("PAD_setPinPullConfig" in glue_text) and \
              ("liot_getpaddr" in glue_text) and \
              ("demo_bat_chg_pins_init" in glue_text)
    record(ctx, BATTERY_UI_CASES, "service enables the real charger pins",
           "glue muxes PIN54/PIN80, uses basePkg pad pull-up helpers and falls back",
           "present" if pins_ok else "absent", "ok" if pins_ok else "wrong", pins_ok)

    glue_ok = ("demo_bat_chg_update(&g_demo_bat_chg" in glue_text) and \
              ("demo_battery_get_status" in glue_text) and \
              ("demo_battery_override_chg" in glue_text)
    record(ctx, BATTERY_UI_CASES, "service drives the state machine",
           "battery_service.c calls demo_bat_chg_update and publishes a snapshot",
           "present" if glue_ok else "absent", "ok" if glue_ok else "wrong",
           glue_ok)

    ui_core_text = _read(BATTERY_DIR / "demo_battery_ui_core.h")
    ui_core_ok = ("DEMO_BAT_UI_MAX_DT_MS" in ui_core_text) and \
                 ("demo_bat_ui_model_update" in ui_core_text) and \
                 ("bolt_visible" in ui_core_text)
    record(ctx, BATTERY_UI_CASES, "UI model is bounded",
           "ui core clamps dt and derives bolt visibility from the service state",
           "present" if ui_core_ok else "absent",
           "ok" if ui_core_ok else "wrong", ui_core_ok)

    checks = (core_ok, pins_ok, glue_ok, ui_core_ok)
    if not all(checks):
        return FAIL, "charging state core contract broken (see failed rows)"
    return PASS, ("ETA40543 pin decode + 2-sample filter are host-tested; USB/percent "
                  "inference remains the fallback; service and UI share one snapshot")


CASES = [
    Case("l0_battery_adc_switch_default", "L0", case_battery_adc_switch_default),
    Case("l0_battery_adc_makefile_wiring", "L0", case_battery_adc_makefile_wiring),
    Case("l0_battery_adc_core_seam_and_task", "L0", case_battery_adc_core_seam_and_task),
    Case("l0_battery_adc_host_test_registered", "L0", case_battery_adc_host_test_registered),
    Case("l0_battery_adc_log_arg_budget", "L0", case_battery_adc_log_arg_budget),
    Case("l0_battery_adc_div_switch", "L0", case_battery_adc_div_switch),
    Case("l0_battery_adc_window_switch", "L0", case_battery_adc_window_switch),
    Case("l0_battery_adc_src_switch", "L0", case_battery_adc_src_switch),
    Case("l0_battery_adc_atcmd_switch", "L0", case_battery_adc_atcmd_switch),
    Case("l0_battery_ui_switch_and_wiring", "L0", case_battery_ui_switch_and_wiring),
    Case("l0_battery_ui_core_and_task", "L0", case_battery_ui_core_and_task),
    Case("l0_battery_charge_core_contract", "L0", case_battery_charge_core_contract),
]
