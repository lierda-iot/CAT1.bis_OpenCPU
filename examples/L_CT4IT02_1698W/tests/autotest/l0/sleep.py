"""Sleep, wake and the power rails.

Red here means the module can no longer reach low current, or a rail is
restored in the wrong order - both cost a board that will not wake."""

import re
from .helpers import (ATCMD_C, Case, FAIL, PASS, PROJECT_CONFIG, PROJECT_DIR, SLEEP_DIR, _build_mode_arms, _read, _strip_c_comments, _strip_c_directives, re, record)


def case_sleep_switch_default(ctx):
    """HWDEMO_SLEEP_EN must be declared and default to off.

    The sleep demo changes power behaviour, so it must stay off for anyone who
    did not ask for it: a build that silently enters low power after boot looks
    like a dead board, and the only AT path back is the one this feature adds.
    """
    cid = "l0_sleep_switch_default"
    cfg = _read(PROJECT_CONFIG)
    m = re.search(r"^HWDEMO_SLEEP_EN\s*\?=\s*(\S+)", cfg, re.M)
    value = m.group(1) if m else "<missing>"
    record(ctx, cid, "config default", "config declares HWDEMO_SLEEP_EN ?= n",
           value, "ok" if value == "n" else "wrong", value == "n")
    if not m:
        return FAIL, "config does not declare HWDEMO_SLEEP_EN"
    if value != "n":
        return FAIL, "HWDEMO_SLEEP_EN defaults to %r, expected 'n'" % value
    return PASS, "config declares HWDEMO_SLEEP_EN ?= n (off unless asked)"


def case_sleep_entry_settle(ctx):
    """The log channel must drain after the quiesce and before the sleep call.

    The quiesce lines are the only evidence a reader gets, and the AT log port
    dies with the sleep. Two failures this case exists to catch: the pause
    drifting in front of the quiesce (then it drains the wrong lines) or behind
    the sleep call (then it never runs at all), and the switch losing its
    override so a user cannot turn it off.
    """
    cid = "l0_sleep_entry_settle"
    src = SLEEP_DIR / "demo_sleep.c"
    text = _strip_c_comments(_read(src))
    record(ctx, cid, "file", "demo_sleep.c is readable", "read", "ok", True)

    guarded = ("#ifndef DEMO_SLEEP_ENTRY_SETTLE_MS" in text and
               "#ifndef DEMO_SLEEP_ENTRY_FLUSH_MS" in text)
    default = re.search(r"#define\s+DEMO_SLEEP_ENTRY_SETTLE_MS\s+([0-9]+)u?", text)
    flush = re.search(r"#define\s+DEMO_SLEEP_ENTRY_FLUSH_MS\s+([0-9]+)u?", text)
    record(ctx, cid, "flush default", "post-apply flush is a positive millisecond count",
           flush.group(1) if flush else "missing",
           "ok" if flush and int(flush.group(1)) > 0 else "wrong",
           bool(flush) and int(flush.group(1)) > 0)
    record(ctx, cid, "override guard", "switch keeps an #ifndef override",
           "guarded" if guarded else "hard-coded",
           "ok" if guarded else "wrong", guarded)
    record(ctx, cid, "default", "default settle is a positive millisecond count",
           default.group(1) if default else "missing",
           "ok" if default and int(default.group(1)) > 0 else "wrong",
           bool(default) and int(default.group(1)) > 0)

    settle_at = text.find("log settle")
    suspend_at = text.find("demo_sleep_periph_suspend()")
    apply_at = text.find("demo_sleep_apply(mode)")
    flush_at = text.find("entering sleep in")
    ordered = -1 < suspend_at < settle_at < apply_at < flush_at
    record(ctx, cid, "ordering",
           "quiesce < log settle < demo_sleep_apply(mode) < entering sleep in",
           "suspend=%d settle=%d apply=%d flush=%d"
           % (suspend_at, settle_at, apply_at, flush_at),
           "ok" if ordered else "wrong", ordered)
    if not (guarded and default and flush and ordered):
        return FAIL, "log settle is missing, unguarded or in the wrong place"
    return PASS, "log settle %s ms before apply and %s ms after it" % (
        default.group(1), flush.group(1))


def case_sleep_makefile_wiring(ctx):
    """The switch block must sit in the demo arm and cover every .c file.

    demo mode compiles an explicit object list (no wildcard), so a missing .o is
    invisible at compile time and the feature simply does not exist at run time.
    The block must also stay out of the app arm: HWDEMO_* is demo-only.
    """
    cid = "l0_sleep_makefile_wiring"
    demo_arm, app_arm, found = _build_mode_arms()
    record(ctx, cid, "locate BUILD_MODE arms",
           "ifeq ($(BUILD_MODE), demo) ... else ifeq ($(BUILD_MODE), app)",
           "found" if found else "missing", "ok" if found else "wrong", found)
    if not found:
        return FAIL, "project Makefile does not carry both BUILD_MODE arms"

    required = (
        ("switch block", "ifeq ($(HWDEMO_SLEEP_EN), y)"),
        ("shim object", "$(DEMO_DIR)/src/demo_sleep/demo_sleep.o"),
        ("at channel object", "$(DEMO_DIR)/src/demo_sleep/demo_sleep_at.o"),
        ("core seam object", "$(DEMO_DIR)/src/demo_sleep/demo_sleep_core.o"),
        ("periph quiesce object", "$(DEMO_DIR)/src/demo_sleep/demo_sleep_periph.o"),
        ("include path", "CFLAGS_INC += -I $(DEMO_DIR)/src/demo_sleep"),
        ("compile define", "CFLAGS_DEFS += -DHWDEMO_SLEEP_EN"),
    )
    ok = True
    for name, needle in required:
        in_demo = needle in demo_arm
        in_app = needle in app_arm
        good = in_demo and not in_app
        record(ctx, cid, name, "present in demo arm only: %s" % needle,
               "demo=%s app=%s" % (in_demo, in_app),
               "ok" if good else "wrong", good)
        ok = ok and good
    if not ok:
        return FAIL, "sleep switch block is missing or not confined to the demo arm"
    return PASS, "switch block, 4 objects, -I and -D all inside the demo arm"


def case_sleep_core_seam_and_task(ctx):
    """The seam must stay SDK-free, pin the mode numbering and start once.

    Two failures this case exists to catch: a seam that grows an liot_*.h include
    (the host test then proves nothing) and a shim that is compiled but never
    started because 0demo_main.c lost its task_create behind the switch guard.
    """
    cid = "l0_sleep_core_seam_and_task"
    core_h = SLEEP_DIR / "demo_sleep_core.h"
    core_c = SLEEP_DIR / "demo_sleep_core.c"
    shim = SLEEP_DIR / "demo_sleep.c"
    main_c = PROJECT_DIR / "demo/src/0demo_main.c"

    seam_ok = core_h.is_file() and core_c.is_file()
    record(ctx, cid, "locate core seam",
           "demo_sleep_core.h + demo_sleep_core.c exist",
           "present" if seam_ok else "missing", "ok" if seam_ok else "wrong", seam_ok)
    if not seam_ok:
        return FAIL, "demo_sleep_core.h/.c is missing; the logic is no longer host-testable"

    sdk_free = True
    for path in (core_h, core_c):
        if re.search(r'#include\s+"liot_[^"]*"', _strip_c_comments(_read(path))):
            sdk_free = False
    record(ctx, cid, "keep the seam host-compilable",
           "core .h/.c include no liot_*.h header",
           "sdk_free=%s" % sdk_free, "ok" if sdk_free else "wrong", sdk_free)
    if not sdk_free:
        return FAIL, ("the core seam includes an liot_*.h header; the host build "
                      "would stop proving that the logic is portable")

    contract = "demo_sleep_mode_must_match_sdk" in _strip_c_comments(_read(shim))
    record(ctx, cid, "pin the SDK mode numbering",
           "shim carries the demo_sleep_mode_must_match_sdk assertion",
           "present" if contract else "missing", "ok" if contract else "wrong", contract)
    if not contract:
        return FAIL, ("no compile-time assertion ties demo_sleep_mode_t to "
                      "liot_sleep_mode_type_e; one position off hands LOW down as DEEP_LOW")

    text = _read(main_c)
    n_proto = len(re.findall(r"\bvoid\s+liot_sleep_demo_thread\s*\(", text))
    creations = re.findall(
        r'demo_start_task\(\s*"sleep",\s*"liot_sleep_demo_thread",\s*4096,\s*'
        r'liot_sleep_demo_thread\s*\)', text, re.S)
    guarded = "#ifdef HWDEMO_SLEEP_EN" in text
    once = (n_proto == 1) and (len(creations) == 1) and guarded
    record(ctx, cid, "task registration",
           "prototype + checked demo_start_task behind #ifdef HWDEMO_SLEEP_EN, exactly once",
           "proto=%d create=%d guarded=%s" % (n_proto, len(creations), guarded),
           "ok" if once else "wrong", once)
    if not once:
        return FAIL, ("0demo_main.c must declare and create liot_sleep_demo_thread "
                      "exactly once inside the HWDEMO_SLEEP_EN guard "
                      "(proto=%d create=%d guarded=%s)"
                      % (n_proto, len(creations), guarded))
    return PASS, "seam is SDK-free, mode numbering pinned, task created once behind the guard"


def case_sleep_host_test_registered(ctx):
    """The host test triple must exist and MODULE=sleep must reach it."""
    cid = "l0_sleep_host_test_registered"
    test_dir = SLEEP_DIR / "test"
    triple = {
        "Makefile": test_dir / "Makefile",
        "test_demo_sleep_core.c": test_dir / "test_demo_sleep_core.c",
        "README.md": test_dir / "README.md",
    }
    missing = [name for name, path in triple.items() if not path.is_file()]
    record(ctx, cid, "host test triple",
           "test/Makefile + test_demo_sleep_core.c + test/README.md",
           "missing=%s" % (",".join(missing) if missing else "none"),
           "ok" if not missing else "wrong", not missing)
    if missing:
        return FAIL, "demo/src/demo_sleep/test is missing %s" % ", ".join(missing)

    entry = "sleep:demo/src/demo_sleep/test"
    mapped = entry in _read(PROJECT_DIR / "tests/Makefile")
    record(ctx, cid, "MODULE_MAP entry", "tests/Makefile maps %s" % entry,
           "present" if mapped else "missing", "ok" if mapped else "wrong", mapped)
    if not mapped:
        return FAIL, "tests/Makefile has no MODULE_MAP entry %r" % entry

    test_src = _read(triple["test_demo_sleep_core.c"])
    test_mk = _read(triple["Makefile"])
    wired = ('#include "demo_sleep_core.h"' in test_src) and ("demo_sleep_core.c" in test_mk)
    record(ctx, cid, "test target compiles the seam",
           "test .c includes demo_sleep_core.h and the Makefile compiles demo_sleep_core.c",
           "ok" if wired else "not wired", "ok" if wired else "wrong", wired)
    if not wired:
        return FAIL, "the host test does not compile/link demo_sleep_core.c"
    return PASS, "host test triple present, mapped as MODULE=sleep, compiles the seam"


def case_sleep_atcmd_registered(ctx):
    """AT+SLP / AT+SLPTMR must be in the unified table, and the AT side must delegate.

    The AT task may only update state and post an event; every Liot_SleepSetMode
    call belongs to the demo thread. An AT module that drives the state machine
    itself would race the thread that owns it. Registration moved to demo_atcmd.c;
    the shim only prints the banners once the state is queryable.
    """
    cid = "l0_sleep_atcmd_registered"
    at_c = SLEEP_DIR / "demo_sleep_at.c"
    shim = SLEEP_DIR / "demo_sleep.c"
    hub = _read(ATCMD_C)
    if not at_c.is_file():
        record(ctx, cid, "locate AT module", "demo_sleep_at.c exists",
               "missing", "wrong", False)
        return FAIL, "demo_sleep_at.c is missing"

    text = _strip_c_comments(_read(at_c))
    commands = ("+SLP", "+SLPTMR", "+SLPPWR", "+SLPVOTE", "+SLPQ",
                "+SLPUART", "+SLPCUTUSB", "+SLPLCD", "+SLPTEST", "+SLPAON",
                "+SLPKEEPAON")
    table = all(('LIOT_ATCMD("%s"' % name) in hub for name in commands)
    table = table and ("#if defined(DEMO_ATCMD_SLEEP_EN)" in hub)
    record(ctx, cid, "hub table",
           "demo_atcmd.c lists the eleven sleep commands under DEMO_ATCMD_SLEEP_EN",
           "missing" if not table else "ok",
           "ok" if table else "wrong", table)

    no_register = "liot_atcmd_register(" not in text
    record(ctx, cid, "no private table", "demo_sleep_at.c has no register call",
           "absent" if no_register else "present",
           "ok" if no_register else "wrong", no_register)

    delegates = "Liot_SleepSetMode" not in text
    record(ctx, cid, "AT layer delegates",
           "no direct Liot_SleepSetMode call in demo_sleep_at.c",
           "ok" if delegates else "found direct SDK call",
           "ok" if delegates else "wrong", delegates)

    shim_text = _strip_c_comments(_read(shim))
    banners = shim_text.count('[demo-sleep] AT ready:')
    no_init = "demo_sleep_atcmd_init" not in shim_text
    record(ctx, cid, "banners from the shim",
           "9 AT-ready lines and no demo_sleep_atcmd_init call",
           "banners=%d init_absent=%s" % (banners, no_init),
           "ok" if (banners == 9 and no_init) else "wrong",
           banners == 9 and no_init)

    if not (table and no_register and delegates and banners == 9 and no_init):
        return FAIL, ("AT wiring incomplete: table=%s no_register=%s delegates=%s "
                      "banners=%d no_init=%s"
                      % (table, no_register, delegates, banners, no_init))
    return PASS, ("all eleven sleep commands in the unified table, banner in the shim, "
                  "AT layer only delegates")


def case_sleep_log_budget(ctx):
    """Trace calls keep the repo log discipline.

    liot_trace takes at most four dynamic arguments per line and every format
    string must end with a newline, otherwise the next log line is glued onto
    this one and the boot log becomes unreadable.
    """
    cid = "l0_sleep_log_budget"
    files = (SLEEP_DIR / "demo_sleep.c",
             SLEEP_DIR / "demo_sleep_at.c",
             SLEEP_DIR / "demo_sleep_periph.c")
    needles = []
    total = 0
    bad = []
    for path in files:
        raw = _read(path)
        if path.name == "demo_sleep.c":
            log_header = SLEEP_DIR / "demo_sleep_log.h"
            prefix_ok = (log_header.is_file()
                         and '#define DEMO_SLEEP_LOG_PREFIX "[demo-sleep]"'
                         in _read(log_header)
                         and '#include "demo_sleep_log.h"' in raw)
            record(ctx, cid, "log prefix",
                   'demo_sleep_log.h defines the prefix and the shim includes it',
                   "present" if prefix_ok else "missing",
                   "ok" if prefix_ok else "wrong", prefix_ok)
            needles.append(prefix_ok)
        # Drop preprocessor lines (with continuations) so the multi-line
        # DEMO_SLEEP_TRACE definition is not mistaken for a call site.
        text = _strip_c_directives(raw)
        for m in re.finditer(r"(?:liot_trace|DEMO_SLEEP_TRACE)\((.*?)\);", text, re.S):
            body = m.group(1)
            literals = re.findall(r'"((?:[^"\\]|\\.)*)"', body)
            if not literals:
                continue
            fmt = "".join(literals)
            total += 1
            kinds = [c for c in re.findall(
                r"%[-#0-9.]*(?:hh|h|ll|l|z|t|j)?([diouxXcsfpg%])", fmt) if c != "%"]
            if len(kinds) > 4 or not fmt.endswith("\\n"):
                bad.append("%s: args=%d newline=%s" % (path.name, len(kinds),
                                                       fmt.endswith("\\n")))
    record(ctx, cid, "arg budget",
           "every trace line has <=4 dynamic args and a trailing newline",
           "%d calls, offenders=%s" % (total, "; ".join(bad) if bad else "none"),
           "ok" if not bad and total >= 10 else "wrong", not bad and total >= 10)
    if bad:
        return FAIL, "log discipline broken: %s" % "; ".join(bad)
    if total < 10:
        return FAIL, "only %d trace calls found; the scan probably missed the file" % total
    return PASS, "%d trace calls, all within 4 dynamic args and newline-terminated" % total


def case_sleep_quiesce_wiring(ctx):
    """The quiesce switches must reach the compiler and the sensor must link.

    Three separate ways this silently degrades:
      * a DEMO_SLEEP_OFF_* switch that never becomes a -D leaves the C default in
        charge, so the build argument the tester typed does nothing;
      * a missing demo_sleep_periph.o means nothing is switched off at all (demo
        mode compiles an explicit object list, there is no wildcard);
      * the accelerometer is powered down through its own driver, and those
        sources are otherwise only built by a sensor-using demo, so they must be
        pulled in here unless HWDEMO_SC7A20H_EN already did.
    """
    cid = "l0_sleep_quiesce_wiring"
    demo_arm, app_arm, found = _build_mode_arms()
    if not found:
        record(ctx, cid, "locate BUILD_MODE arms", "demo and app arms",
               "missing", "wrong", False)
        return FAIL, "project Makefile does not carry both BUILD_MODE arms"

    periph_obj = "$(DEMO_DIR)/src/demo_sleep/demo_sleep_periph.o"
    obj_ok = (periph_obj in demo_arm) and (periph_obj not in app_arm)
    record(ctx, cid, "periph object",
           "demo_sleep_periph.o in the demo arm only", "ok" if obj_ok else "wrong",
           "ok" if obj_ok else "wrong", obj_ok)

    defaults = (
        ("DEMO_SLEEP_OFF_AUDIO", "1"),
        ("DEMO_SLEEP_OFF_GSENSOR", "1"),
        ("DEMO_SLEEP_OFF_EXTFLASH", "1"),
        ("DEMO_SLEEP_OFF_LCD", "1"),
        ("DEMO_SLEEP_OFF_BAT_ADC", "1"),
        ("DEMO_SLEEP_OFF_RAIL3V3", "1"),
        ("DEMO_SLEEP_OFF_LDO33", "1"),
        ("DEMO_SLEEP_LCD_PRESENT", "1"),
    )
    bad_defaults = [name for name, value in defaults
                    if not re.search(r"^%s\s*\?=\s*%s\s*$" % (name, value),
                                     demo_arm, re.M)]
    record(ctx, cid, "quiesce defaults",
           "eight ?= defaults, 3.3 V rail cut, LDO33 opt-in, LCD present",
           "wrong=%s" % (",".join(bad_defaults) if bad_defaults else "none"),
           "ok" if not bad_defaults else "wrong", not bad_defaults)

    bad_defs = [name for name, _ in defaults
                if ("-D%s=$(%s)" % (name, name)) not in demo_arm]
    record(ctx, cid, "quiesce defines",
           "every switch is passed to the compiler as -D<name>=$(<name>)",
           "missing=%s" % (",".join(bad_defs) if bad_defs else "none"),
           "ok" if not bad_defs else "wrong", not bad_defs)

    drv_pal = "$(USER_DRIVER_DIR)/src/sc7a20h/PAL/sc7a20h.o"
    drv_hal = "$(USER_DRIVER_DIR)/src/sc7a20h/HAL/sc7a20h_hal_cfg.o"
    guard = re.search(r"ifneq\s*\(\s*\$\(HWDEMO_SC7A20H_EN\)\s*,\s*y\s*\)", demo_arm)
    driver_ok = (drv_pal in demo_arm) and (drv_hal in demo_arm) and bool(guard)
    record(ctx, cid, "gsensor driver link",
           "sc7a20h PAL+HAL objects pulled in unless the sensor demo already does",
           "pal=%s hal=%s guarded=%s" % (drv_pal in demo_arm, drv_hal in demo_arm,
                                         bool(guard)),
           "ok" if driver_ok else "wrong", driver_ok)

    if not (obj_ok and not bad_defaults and not bad_defs and driver_ok):
        return FAIL, ("quiesce wiring incomplete: object=%s defaults=%s defines=%s driver=%s"
                      % (obj_ok, bad_defaults, bad_defs, driver_ok))
    return PASS, "periph object, 6 switch defaults, 6 -D and the sensor driver are wired"


def case_sleep_quiesce_plan(ctx):
    """The plan must keep devices before the rail, and sleep must go through it.

    The order is the whole safety property: cutting the rail before a device has
    accepted its power-down command leaves that device half powered, and a
    power-down issued after the rail is gone silently fails. The second failure
    mode is a call site that still applies a sleep mode directly, skipping the
    quiesce without any visible error. The board step lowers GPIO25 (AON_3V3)
    first and only optionally GPIO27 (main 3V3) behind its lever; every path
    that abandons sleep must restore what it lowered.
    """
    cid = "l0_sleep_quiesce_plan"
    header = _strip_c_comments(_read(SLEEP_DIR / "demo_sleep_core.h"))
    match = re.search(r"typedef enum \{(.*?)\}\s*demo_sleep_pwr_step_t;", header, re.S)
    order = re.findall(r"DEMO_SLEEP_PWR_(\w+)", match.group(1)) if match else []
    expect = ["AUDIO", "GSENSOR", "EXTFLASH", "LCD", "BAT_ADC", "RAIL3V3", "MAX"]
    order_ok = order == expect
    record(ctx, cid, "step order",
           "enum order audio..rail3v3, codec first, rail last",
           ",".join(order) if order else "not found",
           "ok" if order_ok else "wrong", order_ok)

    default_ok = "~DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_RAIL3V3)" in header
    record(ctx, cid, "default mask",
           "DEMO_SLEEP_PWR_DEFAULT_MASK clears the rail bit",
           "ok" if default_ok else "missing", "ok" if default_ok else "wrong",
           default_ok)

    periph = _strip_c_comments(_read(SLEEP_DIR / "demo_sleep_periph.c"))
    dispatched = re.findall(r"case\s+(DEMO_SLEEP_PWR_\w+):", periph)
    steps = [name for name in dispatched if name != "DEMO_SLEEP_PWR_MAX"]
    dispatch_ok = len(set(steps)) == 6
    record(ctx, cid, "dispatcher coverage",
           "one case per step in demo_sleep_periph.c",
           "%d distinct steps" % len(set(steps)),
           "ok" if dispatch_ok else "wrong", dispatch_ok)

    shim = _strip_c_comments(_read(SLEEP_DIR / "demo_sleep.c"))
    helper = re.search(r"static void demo_sleep_enter\(demo_sleep_mode_t mode\)\s*"
                       r"\{(.*?)\n\}", shim, re.S)
    body = helper.group(1) if helper else ""
    quiesce_first = (body.find("demo_sleep_periph_suspend") >= 0
                     and body.find("demo_sleep_periph_suspend")
                     < body.find("demo_sleep_apply(mode)"))
    record(ctx, cid, "quiesce before sleep",
           "demo_sleep_enter() suspends the peripherals, then applies the mode",
           "ok" if quiesce_first else "wrong", "ok" if quiesce_first else "wrong",
           quiesce_first)

    only_wake_applies = ("demo_sleep_apply(plan.mode)" not in shim
                         and "demo_sleep_apply(g_sleep_state.mode)" not in shim)
    record(ctx, cid, "no bypass",
           "no call site applies a sleep mode without the quiesce",
           "ok" if only_wake_applies else "direct call found",
           "ok" if only_wake_applies else "wrong", only_wake_applies)

    off_match = re.search(
        r"static int demo_sleep_pwr_rail3v3_off\(void\)\s*\{(.*?)\n\}",
        periph, re.S)
    off_body = off_match.group(1) if off_match else ""
    # 2026-12-22 user correction: AON_3V3 is L_GPIO_25 and main 3V3 is L_GPIO_27.
    vcc_off_at = off_body.find(
        "Liot_GpioInit(DEMO_SLEEP_AON33_GPIO, L_IO_OUTPUT, L_IO_LOW")
    ldo_off_at = off_body.find(
        "Liot_GpioInit(DEMO_SLEEP_LDO3V3_GPIO, L_IO_OUTPUT, L_IO_LOW")
    decision_at = off_body.find(
        "demo_sleep_pwr_rail_decision(g_aon3v3_cut, g_aon33_keep, g_deep_target)")
    aon_guard_at = off_body.find("if (decision.lower_aon_3v3)")
    main_guard_at = off_body.find("if (decision.lower_main_3v3)")
    gpio_map_ok = (
        bool(re.search(r"#define\s+DEMO_SLEEP_AON33_GPIO\s+L_GPIO_25\b", periph))
        and bool(re.search(r"#define\s+DEMO_SLEEP_LDO3V3_GPIO\s+L_GPIO_27\b", periph)))
    # The pure decision owns the lever truth table. GPIO25 (AON_3V3) low sits
    # behind that decision first; GPIO27 (main 3V3) low sits behind its main lever.
    rail_off_ok = (gpio_map_ok
                   and vcc_off_at >= 0
                   and ldo_off_at > vcc_off_at
                   and decision_at >= 0
                   and 0 <= aon_guard_at < vcc_off_at
                   and 0 <= main_guard_at < ldo_off_at
                   and decision_at < aon_guard_at
                   and decision_at < main_guard_at)
    record(ctx, cid, "rail GPIO scope",
           "decision call -> GPIO25 (AON) branch first -> GPIO27 (main) branch behind the lever",
           "map=%s decision=%d aon=%d ldo=%d main_guard=%d"
           % (gpio_map_ok, decision_at, vcc_off_at, ldo_off_at, main_guard_at),
           "ok" if rail_off_ok else "wrong", rail_off_ok)

    restore_match = re.search(
        r"int demo_sleep_periph_restore\(void\)\s*\{(.*?)\n\}",
        periph, re.S)
    restore_body = restore_match.group(1) if restore_match else ""
    ldo_on_at = restore_body.find(
        "Liot_GpioInit(DEMO_SLEEP_LDO3V3_GPIO, L_IO_OUTPUT, L_IO_HIGH")
    vcc_on_at = restore_body.find(
        "Liot_GpioInit(DEMO_SLEEP_AON33_GPIO, L_IO_OUTPUT, L_IO_HIGH")
    periph_h = _strip_c_comments(_read(SLEEP_DIR / "demo_sleep_periph.h"))
    restore_declared = bool(re.search(
        r"\bint\s+demo_sleep_periph_restore\s*\(\s*void\s*\)\s*;",
        periph_h))
    # Restore reverses the cut: the LDO settles first, the loads come back last,
    # and each pin is only driven high when the matching cut was attempted.
    restore_ok = (restore_declared
                  and 0 <= ldo_on_at < vcc_on_at
                  and "g_ldo33_off_attempted" in restore_body
                  and "g_aon33_off_attempted" in restore_body)
    record(ctx, cid, "rail restore scope",
           "main 3V3 (LDO33_EN) restored before AON_3V3 (LDOAON33_EN), both guarded by their attempt flags",
           "declared=%s ldo=%d vcc=%d" % (restore_declared, ldo_on_at, vcc_on_at),
           "ok" if restore_ok else "wrong", restore_ok)

    enter_match = re.search(
        r"static void demo_sleep_enter\(demo_sleep_mode_t mode\)\s*\{(.*?)\n\}",
        shim, re.S)
    enter_body = enter_match.group(1) if enter_match else ""
    cancel_body = enter_body.split("cancel:", 1)[1] if "cancel:" in enter_body else ""
    normal_restore = (enter_body.find("demo_sleep_periph_restore()") >= 0
                      and enter_body.find("demo_sleep_periph_restore()")
                      < enter_body.find("demo_sleep_apply(DEMO_SLEEP_MODE_NORMAL)"))
    cancel_restore = "demo_sleep_periph_restore()" in cancel_body
    wake_match = re.search(
        r"static void demo_sleep_on_timer\(void\)\s*\{(.*?)\n\}",
        shim, re.S)
    wake_body = wake_match.group(1) if wake_match else ""
    wake_restore = (wake_body.find("demo_sleep_periph_restore()") >= 0
                    and wake_body.find("demo_sleep_periph_restore()")
                    < wake_body.find("demo_sleep_usb_restore()"))
    restore_paths_ok = normal_restore and cancel_restore and wake_restore
    record(ctx, cid, "rail restore paths",
           "normal mode, cancellation, and timer wake restore before continuing",
           "normal=%s cancel=%s wake=%s" % (
               normal_restore, cancel_restore, wake_restore),
           "ok" if restore_paths_ok else "wrong", restore_paths_ok)

    if not (order_ok and default_ok and dispatch_ok and quiesce_first
            and only_wake_applies and rail_off_ok and restore_ok
            and restore_paths_ok):
        return FAIL, ("quiesce plan broken: order=%s default=%s dispatch=%d first=%s bypass=%s"
                      % (order_ok, default_ok, len(set(steps)), quiesce_first,
                         only_wake_applies))
    return PASS, ("steps ordered devices->rail3v3, default mask clears the rail bit, "
                  "GPIO25 (AON) is lowered before the optional GPIO27 (main), and "
                  "cancellation/wake restore it")


def case_sleep_quiesce_atcmd(ctx):
    """AT+SLPPWR must exist, and it must only record state.

    The AT task owns no hardware here: if it drove GPIO/I2C/PWM directly it would
    race the demo thread that also touches those pins. Recording the mask and
    letting the next suspend apply it is also what makes an A/B current
    measurement reproducible.
    """
    cid = "l0_sleep_quiesce_atcmd"
    at_c = SLEEP_DIR / "demo_sleep_at.c"
    if not at_c.is_file():
        record(ctx, cid, "locate AT module", "demo_sleep_at.c exists",
               "missing", "wrong", False)
        return FAIL, "demo_sleep_at.c is missing"

    text = _strip_c_comments(_read(at_c))
    table = 'LIOT_ATCMD("+SLPPWR", demo_sleep_at_slppwr)' in _read(ATCMD_C)
    record(ctx, cid, "command table", 'demo_atcmd.c carries a +SLPPWR entry',
           "present" if table else "missing", "ok" if table else "wrong", table)

    setter = "demo_sleep_periph_set_mask(" in text
    getter = "demo_sleep_periph_mask(" in text
    record(ctx, cid, "mask accessors",
           "set/get the mask through demo_sleep_periph_*",
           "set=%s get=%s" % (setter, getter),
           "ok" if (setter and getter) else "wrong", setter and getter)

    hardware = re.findall(r"\b(?:Liot_(?:Gpio|Sleep|SetPin|AonPower|SleepTimer)"
                          r"|liot_(?:I2c|pwm|flash|gpio)\w*)\s*\(", text)
    pure = not hardware
    record(ctx, cid, "AT stays pure",
           "no GPIO/I2C/PWM/flash call in the AT module",
           "found=%s" % (",".join(sorted(set(hardware))) if hardware else "none"),
           "ok" if pure else "wrong", pure)

    if not (table and setter and getter and pure):
        return FAIL, ("AT+SLPPWR wiring broken: table=%s set=%s get=%s pure=%s"
                      % (table, setter, getter, pure))
    return PASS, "AT+SLPPWR registered, mask only recorded, no hardware touched from AT"


def case_sleep_keep_aon33_atcmd(ctx):
    """AT+SLPKEEPAON must exist, stay pure, and only change the rail decision.

    Default off keeps every legacy path intact. The retained AON rail is a
    separate GPIO25 action, not the historical main-rail SLPAON lever, and
    DEEP_LOW must keep following the pure decision that ignores the new flag.
    """
    cid = "l0_sleep_keep_aon33_atcmd"
    at_c = SLEEP_DIR / "demo_sleep_at.c"
    periph = _strip_c_comments(_read(SLEEP_DIR / "demo_sleep_periph.c"))
    periph_h = _strip_c_comments(_read(SLEEP_DIR / "demo_sleep_periph.h"))
    shim = _strip_c_comments(_read(SLEEP_DIR / "demo_sleep.c"))
    hub = _read(ATCMD_C)
    at_text = _strip_c_comments(_read(at_c))

    table = 'LIOT_ATCMD("+SLPKEEPAON", demo_sleep_at_slpkepaon)' in hub
    handler = ("demo_sleep_at_slpkepaon(" in at_text
               and "demo_sleep_periph_aon33_keep_set(" in at_text
               and "demo_sleep_periph_aon33_keep(" in at_text
               and '"+SLPKEEPAON: keep=%d"' in at_text
               and '"+SLPKEEPAON: (0,1)"' in at_text)
    record(ctx, cid, "AT surface",
           "+SLPKEEPAON registered with a pure getter/setter handler",
           "table=%s handler=%s" % (table, handler),
           "ok" if (table and handler) else "wrong", table and handler)

    accessors = ("bool demo_sleep_periph_aon33_keep(void)" in periph
                 and "void demo_sleep_periph_aon33_keep_set(bool keep)" in periph
                 and "demo_sleep_periph_aon33_keep(" in periph_h
                 and "demo_sleep_periph_aon33_keep_set(" in periph_h)
    default_off = bool(re.search(r"static\s+bool\s+g_aon33_keep\s*=\s*false\s*;",
                                 periph))
    record(ctx, cid, "RAM lever default",
           "g_aon33_keep is false by default and has get/set accessors",
           "accessors=%s default_off=%s" % (accessors, default_off),
           "ok" if (accessors and default_off) else "wrong", accessors and default_off)

    decision = ("demo_sleep_pwr_rail_decision(g_aon3v3_cut, g_aon33_keep, g_deep_target)"
                in periph
                and "if (decision.lower_aon_3v3)" in periph
                and "if (decision.aon_power_off)" in periph)
    banner = ("AT+SLPKEEPAON=<0|1>" in shim
              and "main 3V3 LDO33_EN GPIO27" in shim
              and "keep AON_3V3 GPIO25" in shim)
    record(ctx, cid, "rail decision wiring",
           "rail3v3_off feeds the new lever into the pure decision; banner advertises it with the corrected GPIOs",
           "decision=%s banner=%s" % (decision, banner),
           "ok" if (decision and banner) else "wrong", decision and banner)

    if not (table and handler and accessors and default_off and decision and banner):
        return FAIL, ("SLPKEEPAON wiring broken: table=%s handler=%s accessors=%s "
                      "default_off=%s decision=%s banner=%s"
                      % (table, handler, accessors, default_off, decision, banner))
    return PASS, ("AT+SLPKEEPAON is registered/pure, defaults off, and reaches the "
                  "pure rail decision used by rail3v3_off")


def case_sleep_deep_low_wiring(ctx):
    """SLEEP2 needs three things to line up before it can happen at all.

    The AT layer has to accept mode 2, the shim has to tag the target depth
    before it quiesces the peripherals, and the wake alarm has to sit on the
    flash-backed deep-sleep timer (ID2..ID5). ID0/ID1 are AON timers: arming one
    of those for a deep request leaves the module awake (measured 2026-11-18,
    ~7 mA) because the AP domain cannot power down while its own alarm is what
    has to fire.
    """
    cid = "l0_sleep_deep_low_wiring"
    at_c = SLEEP_DIR / "demo_sleep_at.c"
    shim_path = SLEEP_DIR / "demo_sleep.c"
    periph_path = SLEEP_DIR / "demo_sleep_periph.c"
    if not (at_c.is_file() and shim_path.is_file() and periph_path.is_file()):
        record(ctx, cid, "locate modules", "the three sleep modules exist",
               "missing", "wrong", False)
        return FAIL, "sleep modules are missing"

    at_text = _strip_c_comments(_read(at_c))
    accepts_two = (re.search(r"\(\s*m\s*!=\s*1\s*\)\s*&&\s*\(\s*m\s*!=\s*2\s*\)",
                             at_text) is not None
                   and "demo_sleep_api_start_test(" in at_text)
    record(ctx, cid, "AT accepts mode 2",
           "AT+SLPTEST takes 1 or 2 and hands it to demo_sleep_api_start_test()",
           "ok" if accepts_two else "missing", "ok" if accepts_two else "wrong",
           accepts_two)

    shim = _strip_c_comments(_read(shim_path))
    deep_id = re.search(r"#define\s+DEMO_SLEEP_TIMER_ID_DEEP\s+"
                        r"LIOT_DEEPSLP_TIMER_ID(\d+)", shim)
    low_id = re.search(r"#define\s+DEMO_SLEEP_TIMER_ID_LOW\s+"
                       r"LIOT_DEEPSLP_TIMER_ID(\d+)", shim)
    deep_num = int(deep_id.group(1)) if deep_id else -1
    low_num = int(low_id.group(1)) if low_id else -1
    families_ok = (2 <= deep_num <= 5) and (0 <= low_num <= 1)
    record(ctx, cid, "timer families",
           "deep -> a flash-backed id (2..5), low -> an AON id (0..1)",
           "deep=%s low=%s" % (deep_num if deep_id else "?", low_num if low_id else "?"),
           "ok" if families_ok else "wrong", families_ok)

    helper = re.search(r"static Liot_SleepTimerID_e demo_sleep_timer_id_for"
                       r"\(demo_sleep_mode_t mode\)\s*\{(.*?)\n\}", shim, re.S)
    helper_body = helper.group(1) if helper else ""
    selects = ("DEMO_SLEEP_MODE_DEEP_LOW" in helper_body
               and "DEMO_SLEEP_TIMER_ID_DEEP" in helper_body
               and "DEMO_SLEEP_TIMER_ID_LOW" in helper_body)
    armed_via_selection = re.search(r"Liot_SleepTimerStart\(\s*g_timer_id\s*,", shim) is not None
    timer_ok = selects and armed_via_selection
    record(ctx, cid, "alarm uses the selected id",
           "demo_sleep_timer_id_for() picks per depth and the arm call uses it",
           "selects=%s arm=%s" % (selects, armed_via_selection),
           "ok" if timer_ok else "wrong", timer_ok)

    enter = re.search(r"static void demo_sleep_enter\(demo_sleep_mode_t mode\)\s*"
                      r"\{(.*?)\n\}", shim, re.S)
    enter_body = enter.group(1) if enter else ""
    depth_at = enter_body.find("demo_sleep_periph_set_depth(mode == DEMO_SLEEP_MODE_DEEP_LOW)")
    suspend_at = enter_body.find("demo_sleep_periph_suspend()")
    depth_first = depth_at >= 0 and suspend_at >= 0 and depth_at < suspend_at
    record(ctx, cid, "depth tagged before quiesce",
           "demo_sleep_enter() sets the target depth, then suspends the peripherals",
           "depth=%d suspend=%d" % (depth_at, suspend_at),
           "ok" if depth_first else "wrong", depth_first)

    periph = _strip_c_comments(_read(periph_path))
    off_match = re.search(r"static int demo_sleep_pwr_rail3v3_off\(void\)\s*\{(.*?)\n\}",
                          periph, re.S)
    off_body = off_match.group(1) if off_match else ""
    aon_calls = off_body.count("Liot_AonPowerCtl(false)")
    # The call must be a standalone statement: folding it into a condition
    # (`g_deep_target ? OK : Liot_AonPowerCtl(false)`) would leave the AON domain
    # powered on a deep request, which lands in a SLEEP1 fallback (~230 uA on
    # 2026-11-18) instead of DEEP_LOW.
    aon_stmt = re.search(r"\n[ \t]*liot_gpioerr_e\s+aon_rc\s*=\s*Liot_AonPowerCtl\(false\);",
                         off_body)
    aon_guard = re.search(
        r"if\s*\(\s*decision\.aon_power_off\s*\)\s*\{\s*"
        r"liot_gpioerr_e\s+aon_rc\s*=\s*Liot_AonPowerCtl\(false\);",
        off_body, re.S)
    aon_always = (aon_calls == 1 and aon_stmt is not None and aon_guard is not None)
    record(ctx, cid, "AON power control is unconditional",
           "rail3v3_off() guards its single Liot_AonPowerCtl(false) with the deep-aware decision",
           "calls=%d standalone=%s guard=%s"
           % (aon_calls, aon_stmt is not None, aon_guard is not None),
           "ok" if aon_always else "wrong", aon_always)

    if not (accepts_two and families_ok and timer_ok and depth_first and aon_always):
        return FAIL, ("deep_low wiring broken: at=%s families=%s timer=%s depth=%s aon=%s"
                      % (accepts_two, families_ok, timer_ok, depth_first, aon_always))
    return PASS, ("AT+SLPTEST=2 tags the depth before the quiesce and arms the "
                  "flash-backed timer family; AON control stays unconditional")


def case_sleep_deep_low_pins(ctx):
    """Deep sleep is decided at the pin level, so the pin work is contract too.

    Measured 2026-11-18: releasing the I2C controller without muxing SDA/SCL back
    to plain GPIO downgrades a DEEP_LOW request to SLEEP1 (~230 uA), and the
    flash manager drives the same two rail enables the rail step uses, so the
    final levels have to be observable after the whole plan ran.
    """
    cid = "l0_sleep_deep_low_pins"
    periph_path = SLEEP_DIR / "demo_sleep_periph.c"
    if not periph_path.is_file():
        record(ctx, cid, "locate module", "demo_sleep_periph.c exists",
               "missing", "wrong", False)
        return FAIL, "demo_sleep_periph.c is missing"

    periph = _strip_c_comments(_read(periph_path))
    park = re.search(r"static void demo_sleep_i2c0_park\(void\)\s*\{(.*?)\n\}",
                     periph, re.S)
    park_body = park.group(1) if park else ""
    park_ok = (bool(park)
               and "DEMO_SLEEP_GSENSOR_SDA_PIN, L_PIN_FUNC_0" in park_body
               and "DEMO_SLEEP_GSENSOR_SCL_PIN, L_PIN_FUNC_0" in park_body)
    record(ctx, cid, "I2C pads are parked",
           "demo_sleep_i2c0_park() muxes SDA and SCL back to L_PIN_FUNC_0",
           "ok" if park_ok else "missing", "ok" if park_ok else "wrong", park_ok)

    gs = re.search(r"static int demo_sleep_pwr_gsensor_off\(void\)\s*\{(.*?)\n\}",
                   periph, re.S)
    gs_body = gs.group(1) if gs else ""
    release_at = gs_body.find("liot_I2cRelease(")
    park_at = gs_body.find("demo_sleep_i2c0_park();")
    park_called = release_at >= 0 and park_at > release_at
    record(ctx, cid, "park runs after the release",
           "gsensor_off() releases the bus first, then parks the pads",
           "release=%d park=%d" % (release_at, park_at),
           "ok" if park_called else "wrong", park_called)

    spi = re.search(r"static void demo_sleep_spi1_park\(void\)\s*\{(.*?)\n\}",
                    periph, re.S)
    spi_body = spi.group(1) if spi else ""
    spi_ok = (bool(spi)
              and spi_body.count("L_PIN_FUNC_0") >= 4
              and "demo_sleep_spi1_park();" in periph)
    record(ctx, cid, "SPI1 keeps its parking",
           "four flash pads are muxed back to GPIO and the helper is called",
           "func0=%d" % spi_body.count("L_PIN_FUNC_0"),
           "ok" if spi_ok else "wrong", spi_ok)

    target_at = periph.find("static unsigned demo_sleep_pwr_mask_for_target")
    exercise = re.search(r"int demo_sleep_periph_exercise\(void\)\s*\{(.*?)\n\}",
                         periph, re.S)
    suspend = re.search(r"int demo_sleep_periph_suspend\(void\)\s*\{(.*?)\n\}",
                        periph, re.S)
    uses_hook = (target_at >= 0
                 and bool(exercise) and "demo_sleep_pwr_mask_for_target(" in exercise.group(1)
                 and bool(suspend) and "demo_sleep_pwr_mask_for_target(" in suspend.group(1))
    record(ctx, cid, "one mask rule for both phases",
           "exercise() and suspend() both go through demo_sleep_pwr_mask_for_target()",
           "ok" if uses_hook else "missing", "ok" if uses_hook else "wrong", uses_hook)

    # 2026-12-22 user correction: AON_3V3 is L_GPIO_25, main 3V3 is L_GPIO_27.
    after_ok = ("rail en after: ldo33=%d aon33=%d" in periph
                and periph.count("Liot_GpioGetLevel(DEMO_SLEEP_LDO3V3_GPIO)") >= 2
                and periph.count("Liot_GpioGetLevel(DEMO_SLEEP_AON33_GPIO)") >= 2)
    record(ctx, cid, "rail state is observable",
           "the plan prints the enables before and after it runs",
           "ok" if after_ok else "missing", "ok" if after_ok else "wrong", after_ok)

    if not (park_ok and park_called and spi_ok and uses_hook and after_ok):
        return FAIL, ("deep_low pin contract broken: park=%s called=%s spi=%s hook=%s "
                      "rail_state=%s"
                      % (park_ok, park_called, spi_ok, uses_hook, after_ok))
    return PASS, ("I2C and SPI1 pads are parked on the way down, both phases share "
                  "one mask rule, and the rail levels are printed after the plan")


CASES = [
    Case("l0_sleep_switch_default", "L0", case_sleep_switch_default),
    Case("l0_sleep_entry_settle", "L0", case_sleep_entry_settle),
    Case("l0_sleep_makefile_wiring", "L0", case_sleep_makefile_wiring),
    Case("l0_sleep_core_seam_and_task", "L0", case_sleep_core_seam_and_task),
    Case("l0_sleep_host_test_registered", "L0", case_sleep_host_test_registered),
    Case("l0_sleep_atcmd_registered", "L0", case_sleep_atcmd_registered),
    Case("l0_sleep_log_budget", "L0", case_sleep_log_budget),
    Case("l0_sleep_quiesce_wiring", "L0", case_sleep_quiesce_wiring),
    Case("l0_sleep_quiesce_plan", "L0", case_sleep_quiesce_plan),
    Case("l0_sleep_quiesce_atcmd", "L0", case_sleep_quiesce_atcmd),
    Case("l0_sleep_keep_aon33_atcmd", "L0", case_sleep_keep_aon33_atcmd),
    Case("l0_sleep_deep_low_wiring", "L0", case_sleep_deep_low_wiring),
    Case("l0_sleep_deep_low_pins", "L0", case_sleep_deep_low_pins),
]
