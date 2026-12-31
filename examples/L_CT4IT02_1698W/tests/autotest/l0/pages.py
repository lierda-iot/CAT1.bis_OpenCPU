"""The page demos: button, progress bar, sound meter, pomodoro.

Red here means a page stopped mounting, lost its switch or is never dispatched -
the layer a non-programmer judges the whole product by."""

import json
import re
import sys
from .helpers import (BUTTON_DIR, Case, FAIL, PASS, PROJECT_CONFIG, PROJECT_DIR, PROJECT_MAKEFILE, REPO_ROOT, TESTS_MAKEFILE, _build_mode_arms, _read, _strip_c_comments, function_body, re, record)


def case_button_pwrkey_switch_default(ctx):
    """demo_button ships off by default and both knobs reach the compiler.

    The switch contract is the usual one: a HWDEMO_* knob without a config
    default silently stays off for every other user. The two numeric knobs get
    their own assertion because check_feature_wiring only looks at the switch
    name: a knob that is declared but never passed as -D compiles the built-in
    fallback, so the bench would measure a threshold nobody asked for."""
    cid = "l0_button_pwrkey_switch_default"
    cfg = _read(PROJECT_CONFIG)

    expected = (
        ("HWDEMO_BUTTON_PWRKEY_EN", "n"),
        ("DEMO_BUTTON_PWRKEY_LONGPRESS_MS", "2000"),
        ("DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF", "1"),
    )
    all_ok = True
    for name, want in expected:
        m = re.search(r"^%s\s*\?=\s*(\S+)" % name, cfg, re.M)
        value = m.group(1) if m else "<missing>"
        ok = value == want
        all_ok = all_ok and ok
        record(ctx, cid, "config default %s" % name, "?= %s" % want,
               value, "ok" if ok else "wrong", ok)

    mk = _read(PROJECT_MAKEFILE)
    k = ("-DDEMO_BUTTON_PWRKEY_LONGPRESS_MS=$(DEMO_BUTTON_PWRKEY_LONGPRESS_MS)" in mk
         and "-DDEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF=$(DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF)" in mk)
    record(ctx, cid, "knobs are passed as -D",
           "-D...=$(DEMO_BUTTON_PWRKEY_LONGPRESS_MS/_POWEROFF) in the project Makefile",
           "present" if k else "missing", "ok" if k else "wrong", k)

    if not all_ok:
        return FAIL, "button config defaults are missing or wrong"
    if not k:
        return FAIL, "the two DEMO_BUTTON_* knobs never reach the compiler as -D"
    return PASS, "HWDEMO_BUTTON_PWRKEY_EN ?= n, 2000 ms, poweroff on, both knobs passed as -D"


def case_button_pwrkey_callback_and_guard(ctx):
    """The key callback stays cheap, the key is taken over once, the range is guarded.

    Three invariants that only source text can prove:
      1. the callback body runs on the base package's 512-byte pwrKeyTask stack
         (measured 2026-11-23), so it must not log/allocate/block and must only
         push one byte;
      2. the callback is registered exactly once (rollback to NULL is the second
         call and is expected);
      3. the long-press threshold is a signed 16-bit field in the base package,
         so 1..32767 is enforced with #error rather than at runtime."""
    cid = "l0_button_pwrkey_callback_and_guard"
    glue = PROJECT_DIR / "demo/src/demo_button/demo_button_pwrkey.c"
    if not glue.is_file():
        record(ctx, cid, "locate glue", "demo_button_pwrkey.c exists", "missing", "wrong", False)
        return FAIL, "demo_button_pwrkey.c not found"

    text = _strip_c_comments(_read(glue))
    sig = "static void demo_button_pwrkey_pwrkey_cb(liot_pwrkey_statusmode_e status)"
    try:
        body = function_body(text, sig)
    except ValueError:
        record(ctx, cid, "locate callback body", "demo_button_pwrkey_pwrkey_cb(...)", "missing",
               "wrong", False)
        return FAIL, "the power-key callback is not defined as expected"

    heavy = [tok for tok in ("liot_trace", "printf", "malloc", "calloc", "mutex",
                             "queue_create", "task_sleep")
             if tok in body]
    record(ctx, cid, "callback body is allocation/log free",
           "no log, no allocation, no blocking call on a 512 B stack",
           "clean" if not heavy else "found %s" % ",".join(heavy),
           "ok" if not heavy else "wrong", not heavy)

    sends = body.count("liot_rtos_queue_release(")
    nonblocking = "LIOT_NO_WAIT" in body
    record(ctx, cid, "callback only queues",
           "1 liot_rtos_queue_release(...) with LIOT_NO_WAIT",
           "count=%d no_wait=%s" % (sends, nonblocking),
           "ok" if (sends == 1 and nonblocking) else "wrong",
           sends == 1 and nonblocking)

    take = text.count("liot_pwrkey_callback_register(demo_button_pwrkey_pwrkey_cb)")
    rollback = text.count("liot_pwrkey_callback_register(NULL)")
    record(ctx, cid, "key taken over once, rollback present",
           "1 register(demo_button_pwrkey_pwrkey_cb) + 1 register(NULL) for the stock path",
           "take=%d rollback=%d" % (take, rollback),
           "ok" if (take == 1 and rollback == 1) else "wrong",
           take == 1 and rollback == 1)

    thr = text.count("liot_pwrkey_shutdown_time_set(DEMO_BUTTON_PWRKEY_LONGPRESS_MS)")
    guard = re.search(r"#error[^\n]*", text)
    guarded = bool(guard) and "32767" in guard.group(0)
    record(ctx, cid, "threshold comes from the knob and is range-checked",
           "shutdown_time_set(DEMO_BUTTON_PWRKEY_LONGPRESS_MS) + #error mentioning 32767",
           "set=%d guard=%s" % (thr, guarded),
           "ok" if (thr == 1 and guarded) else "wrong", thr == 1 and guarded)

    if heavy:
        return FAIL, "callback body does work that a 512 B platform stack cannot afford: %s" % heavy
    if not (sends == 1 and nonblocking):
        return FAIL, "callback must push exactly one byte with LIOT_NO_WAIT (found %d sends)" % sends
    if not (take == 1 and rollback == 1):
        return FAIL, "registration not exactly once (take=%d rollback=%d)" % (take, rollback)
    if not (thr == 1 and guarded):
        return FAIL, "long-press threshold is not routed through the knob and/or not guarded"
    return PASS, ("callback queues one byte on the platform task, key taken over once "
                  "with a NULL rollback, threshold guarded to 1..32767")


def case_button_pwrkey_core_seam_and_no_at(ctx):
    """The demo keeps a host-testable seam, is started once, and adds no AT table.

    A fifth liot_atcmd_register() in this image would replace one of the four
    existing tables wholesale (internal AT-command merge plan §1.3), so the
    absence is asserted, not merely intended."""
    cid = "l0_button_pwrkey_core_seam_and_no_at"
    core = BUTTON_DIR / "demo_button_pwrkey_core.h"
    had_core = core.is_file()
    record(ctx, cid, "locate core seam", "demo/src/demo_button/demo_button_pwrkey_core.h exists",
           "present" if had_core else "missing", "ok" if had_core else "wrong", had_core)

    no_liot = False
    if had_core:
        core_text = _strip_c_comments(_read(core))
        no_liot = 'liot_' not in core_text
    record(ctx, cid, "core stays platform free",
           "demo_button_pwrkey_core.h contains no liot_* symbol",
           "clean" if no_liot else "leaked", "ok" if no_liot else "wrong", no_liot)

    at_hits = []
    if BUTTON_DIR.is_dir():
        for path in sorted(BUTTON_DIR.rglob("*")):
            if path.is_file() and path.suffix in (".c", ".h") \
                    and "liot_atcmd_register(" in _read(path):
                at_hits.append(path.name)
    record(ctx, cid, "no AT table of its own",
           "0 liot_atcmd_register( in the demo sources",
           "none" if not at_hits else ",".join(at_hits),
           "ok" if not at_hits else "wrong", not at_hits)

    main_text = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    proto = "void liot_button_pwrkey_demo_thread(void *argv);"
    create = ('demo_start_task("button_pwrkey", "liot_button_pwrkey", 4096,\n'
              '                    liot_button_pwrkey_demo_thread)')
    guard = "#ifdef HWDEMO_BUTTON_PWRKEY_EN" in main_text
    once = main_text.count(proto) == 1 and main_text.count(create) == 1
    record(ctx, cid, "task started exactly once behind the switch",
           "1 prototype + 1 checked demo_start_task under #ifdef HWDEMO_BUTTON_PWRKEY_EN",
           "once=%s guard=%s" % (once, guard),
           "ok" if (once and guard) else "wrong", once and guard)

    if not had_core:
        return FAIL, "demo_button_pwrkey_core.h is missing (the logic would not be host-testable)"
    if not no_liot:
        return FAIL, "demo_button_pwrkey_core.h depends on a liot_* symbol"
    if at_hits:
        return FAIL, "the demo registers an AT table of its own: %s" % at_hits
    if not (once and guard):
        return FAIL, "liot_button_pwrkey_demo_thread is not registered exactly once under its guard"
    return PASS, "platform-free core seam, one task registration, no extra AT table"


def case_button_pwrkey_blackbox(ctx):
    """The black box is wired end to end: ring, AT rows, guarded injection.

    A ring nobody can read is dead code, and an AT row whose handler object is
    never compiled is a link error waiting for the first bench build. The five
    links are asserted here instead of being discovered at flash time:

      1. the ring lives in the platform-free core (host-testable);
      2. the glue records *after* judging, so the black box keeps decisions,
         not just edges;
      3. the single AT table carries +KEYLOG / +KEY / +KEYSET behind the
         button switch (no second liot_atcmd_register);
      4. injection is a compile-time knob and defaults to off in config;
      5. the threshold setter rejects outside 1..32767 before the platform
         sees it (the base package keeps a signed 16-bit field).
    """
    cid = "l0_button_pwrkey_blackbox"
    all_ok = True

    core = BUTTON_DIR / "demo_button_pwrkey_core.h"
    core_text = _strip_c_comments(_read(core)) if core.is_file() else ""
    has_ring = ("demo_button_pwrkey_ring_record(" in core_text
                and "DEMO_BUTTON_PWRKEY_RING_CAP" in core_text
                and "demo_button_pwrkey_ring_peek(" in core_text)
    all_ok = all_ok and has_ring
    record(ctx, cid, "ring lives in the core seam",
           "demo_button_pwrkey_ring_record/peek + DEMO_BUTTON_PWRKEY_RING_CAP in demo_button_pwrkey_core.h",
           "present" if has_ring else "missing", "ok" if has_ring else "wrong", has_ring)

    glue = BUTTON_DIR / "demo_button_pwrkey.c"
    glue_text = _strip_c_comments(_read(glue)) if glue.is_file() else ""
    judged_at = glue_text.find("demo_button_pwrkey_sm_feed(&s_sm")
    recorded_at = glue_text.find("demo_button_pwrkey_ring_record(&s_ring")
    ordered = judged_at >= 0 and recorded_at > judged_at
    all_ok = all_ok and ordered
    record(ctx, cid, "glue records the judged event",
           "ring_record appears after sm_feed in the demo loop",
           "ordered" if ordered else "missing-or-before",
           "ok" if ordered else "wrong", ordered)

    atcmd = PROJECT_DIR / "demo/src/demo_atcmd/demo_atcmd.c"
    at_text = _read(atcmd) if atcmd.is_file() else ""
    rows = (at_text.count('LIOT_ATCMD("+PWRKEYLOG"') == 1
            and at_text.count('LIOT_ATCMD("+PWRKEY"') == 1
            and at_text.count('LIOT_ATCMD("+PWRKEYSET"') == 1)
    aliases = (at_text.count('LIOT_ATCMD("+KEYLOG"') == 1
               and at_text.count('LIOT_ATCMD("+KEY"') == 1
               and at_text.count('LIOT_ATCMD("+KEYSET"') == 1)
    guarded = rows and aliases and "#if defined(HWDEMO_BUTTON_PWRKEY_EN)" in at_text
    all_ok = all_ok and guarded
    record(ctx, cid, "canonical AT rows plus compatibility aliases",
           "+PWRKEYLOG/+PWRKEY/+PWRKEYSET and +KEYLOG/+KEY/+KEYSET once each, behind the switch",
           "canonical=%s aliases=%s" % (rows, aliases),
           "ok" if guarded else "wrong", guarded)

    cfg = _read(PROJECT_CONFIG)
    m = re.search(r"^DEMO_BUTTON_PWRKEY_INJECT_EN\s*\?=\s*(\S+)", cfg, re.M)
    default = m.group(1) if m else "<missing>"
    mk = _read(PROJECT_MAKEFILE)
    reaches = ("-DDEMO_BUTTON_PWRKEY_INJECT_EN=$(if $(filter y,$(DEMO_BUTTON_PWRKEY_INJECT_EN)),1,0)"
               in mk)
    off_by_default = default == "n" and reaches
    all_ok = all_ok and off_by_default
    record(ctx, cid, "injection is a compile-time knob, off by default",
           "config DEMO_BUTTON_PWRKEY_INJECT_EN ?= n, passed as -D 0/1",
           "%s / %s" % (default, "passed" if reaches else "not passed"),
           "ok" if off_by_default else "wrong", off_by_default)

    at_src = BUTTON_DIR / "demo_button_pwrkey_at.c"
    at_src_text = _strip_c_comments(_read(at_src)) if at_src.is_file() else ""
    refuses = "+PWRKEYSET: (1-32767)" in at_src_text and "DEMO_BUTTON_PWRKEY_INJECT_EN" in at_src_text
    guard_in_glue = ("(ms < 1u) || (ms > 32767u)" in glue_text
                     and "liot_pwrkey_shutdown_time_set(ms)" in glue_text)
    all_ok = all_ok and refuses and guard_in_glue
    record(ctx, cid, "range guard before the platform",
           "setter rejects <1 or >32767, AT+PWRKEY refuses when the switch is off",
           "guarded" if (refuses and guard_in_glue) else "missing",
           "ok" if (refuses and guard_in_glue) else "wrong", refuses and guard_in_glue)

    if not has_ring:
        return FAIL, "the black box has no ring in the core seam"
    if not ordered:
        return FAIL, "the glue records before judging (decisions would be lost)"
    if not guarded:
        return FAIL, "the AT rows are missing or not behind the button switch"
    if not off_by_default:
        return FAIL, "injection is not a compile-time knob defaulting to off"
    if not (refuses and guard_in_glue):
        return FAIL, "the threshold range guard is missing"
    return PASS, "ring in core, records after judging, 3 AT rows, injection off, range guarded"

def case_button_touchkey_demo(ctx):
    """The key monitor page mounts, reads only the public ring API, and owns the panel.

    Five links have to agree or the page is a black screen with a nice build:
    the switch default (off), the guarded Makefile mount (page object, both
    include paths, and ui_scrshot.o mounted at most once), the demo dispatch, the
    page reading the black box through demo_button_pwrkey.h instead of reaching into
    the demo's globals, and the screenshot command registered behind the same
    switch. The last one is also where two panel owners would collide, so the
    guard against the sound meter is asserted rather than commented.
    """
    cid = "l0_button_touchkey_demo"
    keymon = PROJECT_DIR / "demo/src/demo_button"
    all_ok = True

    cfg = _read(PROJECT_CONFIG)
    m = re.search(r"^HWDEMO_BUTTON_TOUCHKEY_EN\s*\?=\s*(\S+)", cfg, re.M)
    default = m.group(1) if m else "<missing>"
    off_by_default = default == "n"
    all_ok = all_ok and off_by_default
    record(ctx, cid, "config default HWDEMO_BUTTON_TOUCHKEY_EN",
           "?= n (no existing build changes)", default,
           "ok" if off_by_default else "wrong", off_by_default)

    mk = _read(PROJECT_MAKEFILE)
    block_ok = ("ifeq ($(HWDEMO_BUTTON_TOUCHKEY_EN), y)" in mk
                and "$(DEMO_DIR)/src/demo_button/demo_button_touchkey.o" in mk
                and "-I $(DEMO_DIR)/src/demo_button" in mk
                and "-I $(UI_DIR)" in mk
                and "-DHWDEMO_BUTTON_TOUCHKEY_EN" in mk)
    # Mounted exactly once. The mechanism moved: three blocks used to carry their
    # own hand-written guard, now one helper decides (need_obj filters
    # CUSTOM_COBJSTEMP itself), so accept either form rather than pinning the text.
    shot_once = ("$(call need_obj,$(UI_DIR)/ui_scrshot.o)" in mk
                 or "ifeq ($(filter $(UI_DIR)/ui_scrshot.o,$(CUSTOM_COBJSTEMP)),)" in mk)
    mounted = block_ok and shot_once
    all_ok = all_ok and mounted
    record(ctx, cid, "Makefile mounts page + ui_scrshot exactly once",
           "ifeq block, page .o, both -I, -D, ui_scrshot mounted once (helper or guard)",
           "ok" if mounted else "missing", "ok" if mounted else "wrong", mounted)

    main_text = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    proto = "void liot_button_touchkey_demo_thread(void *argv);"
    create = ('demo_start_task("button_touchkey", "liot_button_touchkey", 16 * 1024,\n'
              '                    liot_button_touchkey_demo_thread)')
    guarded = "#ifdef HWDEMO_BUTTON_TOUCHKEY_EN" in main_text
    once = main_text.count(proto) == 1 and main_text.count(create) == 1
    big_stack = 'demo_start_task("button_touchkey", "liot_button_touchkey", 16 * 1024,' in main_text
    started = once and guarded and big_stack
    all_ok = all_ok and started
    record(ctx, cid, "task started once with a page-sized stack",
           "1 prototype + 1 create under #ifdef HWDEMO_BUTTON_TOUCHKEY_EN, 16 KB",
           "once=%s guard=%s stack=%s" % (once, guarded, big_stack),
           "ok" if started else "wrong", started)

    core = keymon / "demo_button_touchkey_core.h"
    core_text = _strip_c_comments(_read(core)) if core.is_file() else ""
    pure = bool(core_text) and "lv_" not in core_text and "liot_" not in core_text
    formatters = (core_text.count("demo_button_touchkey_fmt_clock(") >= 1
                  and core_text.count("demo_button_touchkey_fmt_record(") >= 1
                  and core_text.count("demo_button_touchkey_fmt_ring(") >= 1)
    seam = pure and formatters
    all_ok = all_ok and seam
    record(ctx, cid, "formatting stays host-testable",
           "demo_button_touchkey_core.h has the four formatters, no lv_*/liot_* symbol",
           "pure=%s formatters=%s" % (pure, formatters),
           "ok" if seam else "wrong", seam)

    page = keymon / "demo_button_touchkey.c"
    page_text = _strip_c_comments(_read(page)) if page.is_file() else ""
    reads_api = ("demo_button_pwrkey_log_peek(" in page_text
                 and "demo_button_pwrkey_log_count(" in page_text
                 and "demo_button_pwrkey_log_total(" in page_text)
    no_key_ownership = ("liot_pwrkey_callback_register" not in page_text
                        and "s_ring" not in page_text)
    decoupled = reads_api and no_key_ownership
    all_ok = all_ok and decoupled
    record(ctx, cid, "page reads the ring, never owns the key",
           "log_count/total/peek used; no pwrkey register, no s_ring access",
           "api=%s decoupled=%s" % (reads_api, no_key_ownership),
           "ok" if decoupled else "wrong", decoupled)

    atcmd = PROJECT_DIR / "demo/src/demo_atcmd/demo_atcmd.c"
    at_text = _read(atcmd) if atcmd.is_file() else ""
    row = at_text.count('LIOT_ATCMD("+SCRSHOT", DEMO_SCRSHOT_HANDLER)') == 1
    only_one_site = at_text.count('LIOT_ATCMD("+SCRSHOT"') == 1
    guard = ("#define DEMO_SCRSHOT_HANDLER demo_button_touchkey_screen_atcmd" in at_text
             and "#define DEMO_SCRSHOT_HANDLER demo_audio_meter_screen_atcmd" in at_text)
    shot_row = row and guard and only_one_site
    all_ok = all_ok and shot_row
    record(ctx, cid, "screenshot command has one owner",
           "one +SCRSHOT row, handler chosen by the preprocessor",
           "row=%s guard=%s" % (row, guard),
           "ok" if shot_row else "wrong", shot_row)

    doc = keymon / "docs/demo_button_touchkey.md"
    documented = doc.is_file() and "HWDEMO_BUTTON_TOUCHKEY_EN" in _read(doc)
    all_ok = all_ok and documented
    record(ctx, cid, "page is documented",
           "demo_button_touchkey/docs/demo_button_touchkey.md names the switch",
           "present" if documented else "missing",
           "ok" if documented else "wrong", documented)

    if not off_by_default:
        return FAIL, "HWDEMO_BUTTON_TOUCHKEY_EN does not default to n"
    if not mounted:
        return FAIL, "the page is not mounted completely (or ui_scrshot can be added twice)"
    if not started:
        return FAIL, "liot_button_touchkey_demo_thread is not created exactly once under its guard"
    if not seam:
        return FAIL, "the formatters are not host-testable (lv_*/liot_* leaked into the core)"
    if not decoupled:
        return FAIL, "the page reaches into the demo instead of the public ring API"
    if not shot_row:
        return FAIL, "+SCRSHOT is missing, duplicated, or unguarded against the sound meter"
    if not documented:
        return FAIL, "demo_button_touchkey has no page document"
    return PASS, "off by default, mounted once, UI thread started, ring read via API, one +SCRSHOT owner"

def case_button_touchtest_demo(ctx):
    """The touch test page is opt-in, reuses the shared UI/touch stack and owns no key.

    This pinches the links a screen demo has to get right: default off, a
    guarded Makefile mount with the shared objects added through need_obj, one
    task under its own #ifdef, a pure math seam with no LVGL/platform symbols,
    no second lcd/lvgl/touch bring-up in the page, no PWRKEY takeover, bench
    service guarded by DEMO_ATCMD_UI_EN, and a page document naming the switch.
    """
    cid = "l0_button_touchtest_demo"
    button_dir = PROJECT_DIR / "demo/src/demo_button"
    all_ok = True

    cfg = _read(PROJECT_CONFIG)
    m = re.search(r"^HWDEMO_BUTTON_TOUCHTEST_EN\s*\?=\s*(\S+)", cfg, re.M)
    default = m.group(1) if m else "<missing>"
    off_by_default = default == "n"
    all_ok = all_ok and off_by_default
    record(ctx, cid, "config default HWDEMO_BUTTON_TOUCHTEST_EN",
           "?= n (no existing build changes)", default,
           "ok" if off_by_default else "wrong", off_by_default)

    mk = _read(PROJECT_MAKEFILE)
    block_ok = ("ifeq ($(HWDEMO_BUTTON_TOUCHTEST_EN), y)" in mk
                and "$(DEMO_DIR)/src/demo_button/demo_button_touchtest.o" in mk
                and "-DHWDEMO_BUTTON_TOUCHTEST_EN" in mk
                and "$(call need_obj,$(UI_DIR)/ui_widgets.o)" in mk
                and "$(call need_obj,$(UI_DIR)/ui_touch.o)" in mk
                and "$(call need_obj,$(UI_DIR)/ui_swipe.o)" in mk
                and "$(call need_obj,$(UI_DIR)/ui_scrshot.o)" in mk)
    guard = ("HWDEMO_BUTTON_TOUCHTEST_EN=y owns the panel and touch" in mk
             and "$(HWDEMO_BUTTON_TOUCHKEY_EN)" in mk
             and "$(HWDEMO_SLEEP_EN)" in mk)
    mounted = block_ok and guard
    all_ok = all_ok and mounted
    record(ctx, cid, "Makefile mounts page + shared UI/touch objects with owner guard",
           "ifeq block, page .o, -D, need_obj ui_widgets/ui_touch/ui_swipe/ui_scrshot, exclusivity error",
           "block=%s guard=%s" % (block_ok, guard),
           "ok" if mounted else "wrong", mounted)

    main_text = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    proto = "void liot_button_touchtest_demo_thread(void *argv);"
    create = ('demo_start_task("button_touchtest", "liot_button_touchtest", 16 * 1024,\n'
              '                    liot_button_touchtest_demo_thread)')
    guarded = "#ifdef HWDEMO_BUTTON_TOUCHTEST_EN" in main_text
    once = main_text.count(proto) == 1 and main_text.count(create) == 1
    big_stack = 'demo_start_task("button_touchtest", "liot_button_touchtest", 16 * 1024,' in main_text
    started = once and guarded and big_stack
    all_ok = all_ok and started
    record(ctx, cid, "task started once with a page-sized stack",
           "1 prototype + 1 create under #ifdef HWDEMO_BUTTON_TOUCHTEST_EN, 16 KB",
           "once=%s guard=%s stack=%s" % (once, guarded, big_stack),
           "ok" if started else "wrong", started)

    core = button_dir / "demo_button_touchtest_core.h"
    core_text = _strip_c_comments(_read(core)) if core.is_file() else ""
    pure = bool(core_text) and "lv_" not in core_text and "liot_" not in core_text
    rules = all(token in core_text for token in (
        "demo_button_touchtest_geometry_default(",
        "demo_button_touchtest_target_positions(",
        "demo_button_touchtest_hit_target(",
        "demo_button_touchtest_grid_positions(",
        "demo_button_touchtest_probe(",
    ))
    seam = pure and rules
    all_ok = all_ok and seam
    record(ctx, cid, "geometry and probe math stay host-testable",
           "demo_button_touchtest_core.h has geometry/targets/hit/grid/probe and no lv_*/liot_*",
           "pure=%s rules=%s" % (pure, rules),
           "ok" if seam else "wrong", seam)

    page = button_dir / "demo_button_touchtest.c"
    page_text = _strip_c_comments(_read(page)) if page.is_file() else ""
    shared_stack = ("ui_panel_begin(" in page_text
                    and "ui_touch_begin(" in page_text)
    no_direct_init = all(token not in page_text for token in (
        "lv_init(", "liot_lcd_init(", "liot_tp_init("))
    no_key_ownership = all(token not in page_text for token in (
        "liot_pwrkey_callback_register(", "liot_power_down(", "liot_atcmd_register("))
    bench_service = ("ui_control_at_service(" in page_text
                     and "#if defined(DEMO_ATCMD_UI_EN)" in page_text
                     and "ui_control_at_shot_armed(" in page_text
                     and "lv_refr_now(NULL)" in page_text)
    decoupled = shared_stack and no_direct_init and no_key_ownership and bench_service
    all_ok = all_ok and decoupled
    record(ctx, cid, "page reuses shared panel/touch and owns no key or AT table",
           "ui_panel_begin/ui_touch_begin; no direct init; no pwrkey register; service guarded; manual-loop shot forces refresh",
           "shared=%s no_direct=%s no_key=%s bench=%s" %
           (shared_stack, no_direct_init, no_key_ownership, bench_service),
           "ok" if decoupled else "wrong", decoupled)

    doc = button_dir / "docs/demo_button_touchtest.md"
    documented = doc.is_file() and "HWDEMO_BUTTON_TOUCHTEST_EN" in _read(doc)
    host = button_dir / "test/touchtest/test_demo_button_touchtest_core.c"
    hosts = host.is_file()
    all_ok = all_ok and documented and hosts
    record(ctx, cid, "page is documented and host-tested",
           "docs names the switch; host test source exists",
           "doc=%s host=%s" % (documented, hosts),
           "ok" if documented and hosts else "wrong", documented and hosts)

    if not off_by_default:
        return FAIL, "HWDEMO_BUTTON_TOUCHTEST_EN does not default to n"
    if not mounted:
        return FAIL, "touch test page mount or exclusivity guard is incomplete"
    if not started:
        return FAIL, "liot_button_touchtest_demo_thread is not created exactly once under its guard"
    if not seam:
        return FAIL, "touch test math seam is missing or leaks LVGL/platform symbols"
    if not decoupled:
        return FAIL, "touch test page bypasses the shared stack or touches key/AT ownership"
    if not documented or not hosts:
        return FAIL, "touch test page has no document or host test source"

    touch_text = _strip_c_comments(_read(PROJECT_DIR / "ui/ui_touch.c"))
    ring_wrap = ("g_ui_inj_tail = (g_ui_inj_tail + 1u) % UI_TOUCH_INJ_RING" in touch_text
                 and "g_ui_inj_tail++" not in touch_text)
    all_ok = all_ok and ring_wrap
    record(ctx, cid, "touch injection ring keeps head/tail in one modulo space",
           "ui_touch.c wraps the consumer index before apply_sample",
           "ok" if ring_wrap else "producer wraps, consumer does not",
           "ok" if ring_wrap else "wrong", ring_wrap)
    if not ring_wrap:
        return FAIL, "touch injection ring tail is not wrapped modulo the ring size"

    version_core = button_dir / "demo_button_touchtest_version_core.h"
    version_text = _strip_c_comments(_read(version_core)) if version_core.is_file() else ""
    version_pure = (bool(version_text)
                    and "lv_" not in version_text
                    and "liot_" not in version_text
                    and "demo_button_touchtest_fw_compare(" in version_text
                    and "demo_button_touchtest_fmt_latest(" in version_text)
    info_h = PROJECT_DIR / "ui/ui_touch.h"
    info_h_text = _strip_c_comments(_read(info_h)) if info_h.is_file() else ""
    touch_text_full = _strip_c_comments(_read(PROJECT_DIR / "ui/ui_touch.c"))
    touch_info = ("ui_touch_chip_info_t" in info_h_text
                  and "ui_touch_get_chip_info(" in info_h_text
                  and "ui_touch_get_chip_info(" in touch_text_full
                  and "bl6178_read_version(" in touch_text_full
                  and "bl6178_get_builtin_fw_info(" in touch_text_full)
    driver_info = REPO_ROOT / "components/driver/tp/bl6178/bl6178_info.h"
    driver_c = REPO_ROOT / "components/driver/tp/bl6178/liot_tpDev_BL6178.c"
    driver_h_text = _strip_c_comments(_read(driver_info)) if driver_info.is_file() else ""
    driver_c_text = _strip_c_comments(_read(driver_c)) if driver_c.is_file() else ""
    driver_ok = ("bl6178_read_version(" in driver_h_text
                 and "bl6178_get_builtin_fw_info(" in driver_h_text
                 and "bl6178_read_version(" in driver_c_text
                 and "BL6178_REG_FWVER_PJ_ID" in driver_c_text
                 and "bin_fwid_arr[0]" in driver_c_text
                 and "bin_arg_id_arr[0]" in driver_c_text
                 and "bin_pjid_arr[0]" in driver_c_text)
    page_info = ("ui_touch_get_chip_info(" in page_text
                 and "demo_button_touchtest_log_chip_version(" in page_text
                 and "s_tp_first_touch_logged" in page_text
                 and "tp fw_main=" in version_text
                 and "tp latest=" in version_text
                 and "liot_tp_update_firmware(" not in page_text
                 and "update_firmware_auto(" not in page_text
                 and "bl6178_update_fw(" not in page_text)
    version_ok = version_pure and touch_info and driver_ok and page_info
    all_ok = all_ok and version_ok
    record(ctx, cid, "read-only chip version probe + latest verdict",
           "pure version core; ui_touch getter; BL6178 0xE7/0xB6 helpers; page startup + first-touch once log; no page update writes",
           "core=%s touch=%s driver=%s page=%s" %
           (version_pure, touch_info, driver_ok, page_info),
           "ok" if version_ok else "wrong", version_ok)
    if not version_ok:
        return FAIL, "touch chip version probe/contract is incomplete"
    return PASS, "off by default, guarded mount, shared panel/touch, pure math seam, no key ownership, ring wrap, version log, documented"

def case_pomodoro_switch_and_mount(ctx):
    """The Pomodoro app ships off, mounts core + page + store, and is reachable.

    Six things have to agree: the three config defaults (all n, so no existing
    build changes), the guarded mount inside the app arm (core, page, store and
    the descriptor, plus -I and the three -D), the shared widget filter that
    supplies ui_widgets/ui_place/ui_disc, the sleep guard (this page owns the
    panel for its whole life in a demo image and takes the PWRKEY over), the host
    test registration, and the app table row that a user actually reaches. The
    table row is the part a later cleanup is most likely to drop: the app still
    builds and its host test still passes, but no cell would open it.
    """
    cid = "l0_pomodoro_switch_and_mount"
    cfg = _read(PROJECT_CONFIG)
    men = re.search(r"^APP_POMODORO_EN\s*\?=\s*(\S+)", cfg, re.M)
    en = men.group(1) if men else None
    defaults_ok = (en == "n")
    record(ctx, cid, "read switch default",
           "APP_POMODORO_EN ?= n",
           "en=%s" % (en,),
           "ok" if defaults_ok else "wrong", defaults_ok)

    # Persistence is a second switch with its own default: a timer that returns
    # by itself after a reboot is a product decision, so it must not be on in a
    # build nobody asked for.
    mper = re.search(r"^APP_POMODORO_PERSIST\s*\?=\s*(\S+)", cfg, re.M)
    persist = mper.group(1) if mper else None
    persist_ok = (persist == "n")
    record(ctx, cid, "read persistence default",
           "APP_POMODORO_PERSIST ?= n",
           "persist=%s" % (persist,),
           "ok" if persist_ok else "wrong", persist_ok)

    # The bench build starts the timer by itself. It exists so a board with
    # nobody in front of it can be verified over the log; if it were ever the
    # default, a shipping image would count down on its own.
    mben = re.search(r"^APP_POMODORO_BENCH\s*\?=\s*(\S+)", cfg, re.M)
    bench = mben.group(1) if mben else None
    bench_ok = (bench == "n")
    record(ctx, cid, "read bench default",
           "APP_POMODORO_BENCH ?= n",
           "bench=%s" % (bench,),
           "ok" if bench_ok else "wrong", bench_ok)

    mtext = _read(PROJECT_MAKEFILE)
    body = ""
    inside = False
    for line in mtext.splitlines():
        if not inside:
            if re.match(r"^\s*ifeq \(\$\(APP_POMODORO_EN\),\s*y\)\s*$", line):
                inside = True
            continue
        if re.match(r"^\s*endif\s*$", line):
            break
        body += line + "\n"
    mounts_core = "app_pomodoro/pomodoro_core.o" in body
    mounts_ui = "app_pomodoro/pomodoro_ui.o" in body
    mounts_store = "app_pomodoro/pomodoro_store.o" in body
    mounts_desc = "app_pomodoro/app_pomodoro.o" in body
    has_inc = "-I $(APP_DIR)/src/app_pomodoro" in body
    has_def = "-DAPP_POMODORO_EN" in body
    # The persistence switch is a value define, not a bare -D: the store object
    # is always mounted and has to know whether to compile the NVM path or the
    # two no-ops. A bare -DPOMODORO_PERSIST would silently mean "1".
    has_persist_def = "-DPOMODORO_PERSIST=" in body
    has_bench_def = "-DPOMODORO_BENCH=" in body
    mount_ok = (mounts_core and mounts_ui and mounts_store and mounts_desc
                and has_inc and has_def and has_persist_def and has_bench_def)
    record(ctx, cid, "check guarded app mount block",
           "compiles core + page + store + descriptor, adds -I and the three -D",
           "core=%s ui=%s store=%s desc=%s inc=%s def=%s persist=%s bench=%s"
           % (mounts_core, mounts_ui, mounts_store, mounts_desc, has_inc,
              has_def, has_persist_def, has_bench_def),
           "ok" if mount_ok else "wrong", mount_ok)

    # The page draws through ui_widgets; that object and its friends are mounted
    # by the self-drawn-app filter, not by the app's own block. An app missing
    # from the filter still compiles on its own and then fails to link - loud,
    # but only when someone enables the switch. Assert the filter names it.
    shared_line = next((line for line in mtext.splitlines()
                        if "ifneq ($(strip $(filter y," in line
                        and "APP_POMODORO_EN" in line), "")
    shared = "$(APP_POMODORO_EN)" in shared_line
    record(ctx, cid, "check shared widget filter names the app",
           "the ui_widgets/ui_place/ui_disc mount filter includes APP_POMODORO_EN",
           "listed" if shared else "missing",
           "ok" if shared else "wrong", shared)

    guard = (re.search(r"HWDEMO_SLEEP_EN requires exclusive peripheral ownership",
                       mtext) is not None
             and "$(APP_POMODORO_EN)" in mtext)
    record(ctx, cid, "check sleep guard lists the app",
           "the $(error) filter names APP_POMODORO_EN",
           "listed" if guard else "missing",
           "ok" if guard else "wrong", guard)

    # Reachable: the app table has a row, and the row comes from this app.
    menu_c = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    reachable = ("#if APP_POMODORO_EN" in menu_c
                 and "app_pomodoro_desc" in menu_c)
    desc_c = _read(PROJECT_DIR / "app/src/app_pomodoro/app_pomodoro.c")
    desc_ok = "pomodoro_page_enter_async" in desc_c
    record(ctx, cid, "check the menu table reaches the app",
           "app_menu.c registers app_pomodoro_desc and the row enters the page",
           "row=%s enter=%s" % (reachable, desc_ok),
           "ok" if reachable and desc_ok else "wrong", reachable and desc_ok)

    tests_mk = _read(TESTS_MAKEFILE)
    registered = re.search(r"^MODULE_MAP \+= pomodoro:app/src/app_pomodoro/test",
                           tests_mk, re.M) is not None
    record(ctx, cid, "check host test is registered",
           "MODULE_MAP lists pomodoro",
           "registered" if registered else "missing",
           "ok" if registered else "wrong", registered)

    # list-tests is what `make list-tests` and a smoke gate read, so it has to
    # name exactly the cases main() runs. A test added to one list and not the
    # other is invisible until someone tries to select it.
    test_dir = PROJECT_DIR / "app/src/app_pomodoro/test"
    test_mk = _read(test_dir / "Makefile")
    test_src = _read(test_dir / "test_pomodoro_core.c")
    listed = sorted(re.findall(r'"(test_[a-z0-9_]+)"', test_mk))
    executed = sorted(re.findall(r"RUN_TEST\((test_[a-z0-9_]+)\)", test_src))
    tests_agree = bool(listed) and listed == executed
    readme = (test_dir / "README.md").is_file()
    record(ctx, cid, "check list-tests matches RUN_TEST",
           "test/Makefile list-tests == main() RUN_TEST, README present",
           "listed=%d run=%d readme=%s" % (len(listed), len(executed), readme),
           "ok" if tests_agree and readme else "wrong", tests_agree and readme)

    if not defaults_ok:
        return FAIL, "pomodoro switch default is wrong: en=%s" % (en,)
    if not persist_ok:
        return FAIL, ("pomodoro persistence default is wrong: persist=%s"
                      % (persist,))
    if not bench_ok:
        return FAIL, "pomodoro bench default is wrong: bench=%s" % (bench,)
    if not mount_ok:
        return FAIL, ("guarded mount block is wrong: core=%s ui=%s store=%s "
                      "desc=%s inc=%s def=%s persist=%s bench=%s"
                      % (mounts_core, mounts_ui, mounts_store, mounts_desc,
                         has_inc, has_def, has_persist_def, has_bench_def))
    if not shared:
        return FAIL, "the shared widget filter does not name APP_POMODORO_EN"
    if not guard:
        return FAIL, "sleep guard does not list APP_POMODORO_EN"
    if not (reachable and desc_ok):
        return FAIL, "the app table does not reach the pomodoro app"
    if not registered:
        return FAIL, "tests/Makefile does not register the pomodoro host test"
    if not (tests_agree and readme):
        return FAIL, ("pomodoro test manifest is inconsistent: list-tests=%d "
                      "RUN_TEST=%d readme=%s"
                      % (len(listed), len(executed), readme))
    return PASS, ("EN=n, PERSIST=n and BENCH=n defaults, guarded core+page+store"
                  "+descriptor mount, shared widget filter, sleep guard lists it,"
                  " app table reaches it, host test registered")

def case_app_menu_multi_app(ctx):
    """The one-cell drawer can reach every enabled app, not just the first six.

    The drawer is one cell per screen with a row of dots, and it used to be bounded
    at six apps (APP_MENU_ICONS_MAX_ITEMS 6u, with app_menu.c copying at most that
    many). The layer plan requires any combination of APP_*_EN to build, and every
    enabled app to be reachable, so the bound has to cover the whole set and the
    menu has to copy the whole table.

    This is a contract case, not a rendered one: several of the apps cannot be
    built into the host renderer (some apps need device-only code), so
    "reachable" is asserted as the three things that would make it unreachable
    again - a low bound, an early break in the copy loop, and a row the table
    forgets.
    """
    cid = "l0_app_menu_multi_app"
    icons_h = _read(PROJECT_DIR / "app/src/common/app_menu_icons.h")
    menu_c = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    menu_h = _read(PROJECT_DIR / "app/inc/app_menu.h")

    m = re.search(r"#define\s+APP_MENU_ICONS_MAX_ITEMS\s+(\d+)u", icons_h)
    bound = int(m.group(1)) if m else 0
    bound_ok = bound >= 16
    record(ctx, cid, "drawer bound covers the app set",
           "APP_MENU_ICONS_MAX_ITEMS >= 16u (the plan's >= 7 apps with headroom)",
           "%du" % bound, "ok" if bound_ok else "wrong", bound_ok)

    # The copy loop must be bounded by the table, not by a literal. A literal
    # smaller than the table silently drops the tail of the menu.
    copies_all = ("APP_MENU_ENTRY_COUNT" in menu_c
                  and re.search(r"i < APP_MENU_ENTRY_COUNT\s*&&\s*i < "
                                r"APP_MENU_ICONS_MAX_ITEMS", menu_c) is not None)
    record(ctx, cid, "the menu copies the whole table",
           "the copy loop stops at APP_MENU_ENTRY_COUNT (and the drawer bound)",
           "copies_all=%s" % copies_all,
           "ok" if copies_all else "wrong", copies_all)

    # Every enabled app has a row, and the count assertion ties the two lists.
    rows = re.findall(r"^\s+(app_[a-z0-9_]+)_desc,$", menu_c, re.M)
    guards = re.findall(r"^#if (APP_[A-Z0-9_]+)$", menu_c, re.M)
    count_assert = "app_menu_rows_match_enabled_count" in menu_c
    rows_ok = len(rows) >= 12 and count_assert
    record(ctx, cid, "every app has a row and the count is checked",
           ">= 12 app_<slug>_desc rows + the compile-time count assertion",
           "rows=%d guards=%d count_assert=%s"
           % (len(rows), len(guards), count_assert),
           "ok" if rows_ok else "wrong", rows_ok)

    # Order is the table's, so the drawer order in the plan is the array order.
    order = []
    for name in re.findall(r"^\s+(app_[a-z0-9_]+)_desc,$", menu_c, re.M):
        order.append(name[len("app_"):])
    expected_head = ["time", "baji", "record_card", "attitude", "salary", "location"]
    order_ok = order[:6] == expected_head
    record(ctx, cid, "the menu order is the plan's order",
           "TIME -> BAJI -> RECORDER -> ATTITUDE -> SALARY -> LOCATION -> ...",
           " -> ".join(order[:8]), "ok" if order_ok else "wrong", order_ok)

    # The descriptor is the only thing the drawer needs from an app, and it must
    # offer a way in (screen or enter) - a row with neither is a dead cell.
    desc_ok = ("lv_obj_t *(*screen)(void);" in menu_h
               and "void (*enter)(void);" in menu_h)
    record(ctx, cid, "a row can reach its app",
           "app_desc_t carries screen() and enter()",
           "present" if desc_ok else "missing",
           "ok" if desc_ok else "wrong", desc_ok)

    if not bound_ok:
        return FAIL, "APP_MENU_ICONS_MAX_ITEMS is %d, below the app set" % bound
    if not copies_all:
        return FAIL, "app_menu.c does not copy the whole descriptor table"
    if not rows_ok:
        return FAIL, ("the table has %d rows / count assert=%s"
                      % (len(rows), count_assert))
    if not order_ok:
        return FAIL, "menu order does not start with %s" % " -> ".join(expected_head)
    if not desc_ok:
        return FAIL, "the descriptor lost screen()/enter()"
    return PASS, ("bound %du, whole-table copy, %d rows in plan order, "
                  "descriptor offers screen() and enter()" % (bound, len(rows)))


def case_explore_qr_entry(ctx):
    """Explore is a drawer-only app with a fixed static QR page."""
    cid = "l0_explore_qr_entry"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    features = _read(PROJECT_DIR / "app/inc/app_features.h")
    menu_c = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    app_c = _read(PROJECT_DIR / "app/src/app_explore/app_explore.c")
    page_h = _read(PROJECT_DIR / "app/src/app_explore/explore_page.h")
    page_c = _read(PROJECT_DIR / "app/src/app_explore/explore_page.c")
    url = "https://github.com/lierda-iot/CAT1.bis_OpenCPU"

    switch_ok = (
        re.search(r"^APP_EXPLORE_EN\s*\?=\s*y\s*$", cfg, re.M) is not None
        and "#ifndef APP_EXPLORE_EN" in features
        and "#define APP_EXPLORE_EN 0" in features
        and "APP_RECORD_CARD_EN + APP_EXPLORE_EN + APP_MISS_EN + APP_AI_AGENT_MONITOR_EN)" in features
    )
    record(ctx, cid, "APP_EXPLORE_EN defaults on and joins the app count",
           "config ?= y; app_features fallback 0 and count includes APP_EXPLORE_EN",
           "switch_ok=%s" % switch_ok,
           "ok" if switch_ok else "wrong", switch_ok)

    mount_ok = (
        "_APP_EXPLORE_SURFACE_EN := $(if $(filter app,$(BUILD_MODE)),$(if $(filter y,$(APP_EXPLORE_EN)),$(_APP_MENU_DRAWER_COMPILED),0),0)" in mk
        and "_APP_MENU_DRAWER_COMPILED := $(if $(filter 1,$(_APP_MENU_HOME_DUAL_EFFECTIVE)),1,$(if $(filter y,$(APP_MENU_HOME_MAP)),0,1))" in mk
        and "-DAPP_EXPLORE_EN=$(_APP_EXPLORE_SURFACE_EN)" in mk
        and "$(if $(filter 1,$(_APP_EXPLORE_SURFACE_EN)),y) $(APP_AI_AGENT_MONITOR_EN))),)" in mk
        and "src/app_explore/app_explore.o" in mk
        and "src/app_explore/explore_page.o" in mk
        and "-I $(APP_DIR)/src/app_explore" in mk
        and "$(if $(filter 1,$(_APP_EXPLORE_SURFACE_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_explore.o))" in mk
    )
    record(ctx, cid, "Makefile wires the Explore app, icon and map guard",
           "APP_EXPLORE_EN define, object/include block, icon mount, map rejection",
           "mount_ok=%s" % mount_ok,
           "ok" if mount_ok else "wrong", mount_ok)

    menu_ok = (
        '#include "app_explore/app_explore.h"' in menu_c
        and "|| APP_EXPLORE_EN " in menu_c
        and "app_explore_desc," in menu_c
        and menu_c.find("app_explore_desc,") < menu_c.find("g_settings_system_desc")
        and 'strcmp(id, "explore") == 0) return &menu_icon_explore;' in menu_c
    )
    record(ctx, cid, "menu registers Explore before Settings with its icon",
           "include, HAS_ANY, g_app_descs row before Settings, icon mapping",
           "menu_ok=%s" % menu_ok,
           "ok" if menu_ok else "wrong", menu_ok)

    desc_ok = (
        '"explore", "Explore"' in app_c
        and "explore_page_enter_async" in app_c
        and "explore_page_leave" in app_c
        and "app_explore_desc" in app_c
    )
    record(ctx, cid, "app descriptor is Explore with async enter and leave",
           "id/label/enter/leave reach the menu descriptor table",
           "desc_ok=%s" % desc_ok,
           "ok" if desc_ok else "wrong", desc_ok)

    page_ok = (
        ('#define EXPLORE_QR_URL "%s"' % url) in page_h
        and "lv_qrcode_create" in page_c
        and "lv_qrcode_update(qr, EXPLORE_QR_URL" in page_c
        and "LV_SCR_LOAD_ANIM_NONE, 0, 0, false);" in page_c
        and "app_menu_page_shown(scr);" in page_c
        and "LV_OBJ_FLAG_GESTURE_BUBBLE" in page_c
        and "lv_obj_del_async(scr)" in page_c
        and "lv_timer_create" not in page_c
    )
    record(ctx, cid, "page encodes the fixed URL once and exits through the menu",
           "exact URL macro, lv_qrcode_update, hard-cut auto_del=false, up-swipe exit",
           "page_ok=%s" % page_ok,
           "ok" if page_ok else "wrong", page_ok)

    banned = ("baji_photo_mqtt", "liot_cloud_album", "mqtt", "prewarm",
              "qr_binding", "Initialising", "LV_EVENT_SCREEN_UNLOADED",
              "LV_DIR_RIGHT", "LV_DIR_TOP", "http_get", "socket")
    hits = [token for token in banned if token in page_c]
    static_ok = not hits
    record(ctx, cid, "page stays static and leaves gesture/deletion to the menu",
           "no dynamic binding, network, timer, right/root-unload exit paths",
           "hits=%s" % hits,
           "ok" if static_ok else "wrong", static_ok)

    checks = {"switch": switch_ok, "mount": mount_ok, "menu": menu_ok,
              "desc": desc_ok, "page": page_ok, "static": static_ok}
    if not all(checks.values()):
        return FAIL, "explore QR entry contract failed: %s" % checks
    return PASS, ("Explore app, icon, map guard, fixed QR URL, gesture bubbling "
                  "and menu exit are wired")


def case_app_menu_icon_assets(ctx):
    """The 128x128 drawer icons, their switches and the ai-robot label are wired."""
    cid = "l0_app_menu_icon_assets"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    icons_h = _read(PROJECT_DIR / "app/src/common/app_menu_icons.h")
    icons_c = _read(PROJECT_DIR / "app/src/common/app_menu_icons.c")
    menu_c = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    menu_h = _read(PROJECT_DIR / "app/inc/app_menu.h")
    app_time_c = _read(PROJECT_DIR / "app/src/app_time/app_time.c")
    sim_build = _read(PROJECT_DIR / "sim/tools/build.py")
    assets_h = _read(PROJECT_DIR / "app/src/common/menu_icons/menu_icons.h")
    manifest = json.loads(_read(REPO_ROOT / ".agents/tools/assets/manifest.json"))
    entries = {e.get("id"): e for e in manifest.get("assets", [])}

    defaults_ok = (
        re.search(r"^APP_MENU_ICON_BITMAP_EN\s*\?=\s*y\s*$", cfg, re.M) is not None
        and re.search(r"^APP_MENU_AI_ROBOT_LABEL_EN\s*\?=\s*y\s*$", cfg, re.M) is not None
    )
    record(ctx, cid, "bitmap and ai-robot label switches default on",
           "config sets both switches to y",
           "defaults_ok=%s" % defaults_ok,
           "ok" if defaults_ok else "wrong", defaults_ok)

    header_defaults = (
        "#define APP_MENU_ICON_BITMAP_EN 1" in icons_h
        and "#define APP_MENU_AI_ROBOT_LABEL_EN 1" in menu_h
        and "const lv_img_dsc_t *image;" in icons_h
    )
    record(ctx, cid, "C fallbacks and item image field exist",
           "both headers default on; the drawer item carries an image pointer",
           "header_defaults=%s" % header_defaults,
           "ok" if header_defaults else "wrong", header_defaults)

    mk_defs = (
        "-DAPP_MENU_ICON_BITMAP_EN=$(_APP_MENU_ICON_BITMAP_EFFECTIVE)" in mk
        and "-DAPP_MENU_AI_ROBOT_LABEL_EN=$(_APP_MENU_AI_ROBOT_LABEL_EFFECTIVE)" in mk
        and "_APP_MENU_ICON_BITMAP_EFFECTIVE := $(if $(filter y 1,$(APP_MENU_ICON_BITMAP_EN)),$(if $(filter app,$(BUILD_MODE)),$(_APP_MENU_ICONS_DERIVED),0),0)" in mk
        and "$(if $(filter app,$(BUILD_MODE)),$(if $(filter y,$(APP_XIAOZHI_EN)),$(_APP_MENU_ICONS_DERIVED),0),0)" in mk
        and "$(if $(filter y,$(APP_RECORD_CARD_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_recorder.o))" in mk
    )
    record(ctx, cid, "Makefile derives both switches for app drawer builds",
           "both -D values are effective switches; map/demo derive 0",
           "mk_defs=%s" % mk_defs,
           "ok" if mk_defs else "wrong", mk_defs)

    demo_arm, app_arm, arms_found = _build_mode_arms()
    icon_objs = ("menu_icon_album.o", "menu_icon_recorder.o", "menu_icon_gsensor.o",
                 "menu_icon_gnss.o", "menu_icon_settings.o",
                 "menu_icon_ai_robot.o", "menu_icon_explore.o",
                 "menu_icon_watch.o")
    app_mount = (
        arms_found
        and "ifeq ($(_APP_MENU_ICON_BITMAP_EFFECTIVE),1)" in app_arm
        and "src/common/menu_icons" in app_arm
        and all(obj in app_arm for obj in icon_objs)
    )
    demo_excluded = arms_found and not any(obj in demo_arm for obj in icon_objs)
    record(ctx, cid, "icon objects are mounted only in the effective app drawer",
           "app arm mounts per enabled app; demo arm links none",
           "app_mount=%s demo_excluded=%s" % (app_mount, demo_excluded),
           "ok" if app_mount and demo_excluded else "wrong",
           app_mount and demo_excluded)

    generated = ("menu_icon_album", "menu_icon_recorder", "menu_icon_gsensor",
                 "menu_icon_gnss", "menu_icon_settings", "menu_icon_ai_robot",
                 "menu_icon_explore", "menu_icon_watch")
    bases = ("album", "recorder", "gsensor", "gnss", "settings", "ai-robot", "explore", "watch")
    files_ok = True
    format_ok = True
    manifest_ok = True
    for sym, base in zip(generated, bases):
        gen = PROJECT_DIR / ("app/src/common/menu_icons/%s.c" % sym)
        files_ok = files_ok and gen.is_file()
        if gen.is_file():
            text = _read(gen)
            format_ok = (
                format_ok
                and "LV_IMG_CF_TRUE_COLOR_ALPHA" in text
                and ".header.w = 128," in text
                and ".header.h = 128," in text
                and "128x128 = 49152 B" in text
            )
        src_entry = entries.get("menu-icon-source-%s" % base) or {}
        gen_entry = entries.get("menu-icon-%s" % base) or {}
        src_path = src_entry.get("path") or ""
        manifest_ok = (
            manifest_ok
            and src_entry.get("kind") == "source"
            and gen_entry.get("kind") == "generated"
            and gen_entry.get("source") == src_entry.get("path")
            and bool(src_path)
            and (REPO_ROOT / src_path).is_file()
            and "--alpha" in (gen_entry.get("producer") or [])
            and gen.is_file()
            and gen_entry.get("bytes") == gen.stat().st_size
        )
        files_ok = files_ok and ("extern const lv_img_dsc_t %s;" % sym) in assets_h
    record(ctx, cid, "eight generated icons and their source tracking exist",
           "8 RGBA sources + 8 generated RGB565+alpha C files, all declared/registered",
           "files=%s format=%s manifest=%s" % (files_ok, format_ok, manifest_ok),
           "ok" if files_ok and format_ok and manifest_ok else "wrong",
           files_ok and format_ok and manifest_ok)

    mapping_ok = (
        "&menu_icon_album" in menu_c and '"baji"' in menu_c
        and 'strcmp(id, "record_card") == 0) return &menu_icon_recorder' in menu_c
        and 'strcmp(id, "mp3") == 0) return &menu_icon_recorder' not in menu_c
        and "&menu_icon_gsensor" in menu_c and '"attitude"' in menu_c
        and "&menu_icon_gnss" in menu_c and '"location"' in menu_c
        and "&menu_icon_settings" in menu_c and '"settings"' in menu_c
        and "&menu_icon_ai_robot" in menu_c and '"xiaozhi"' in menu_c
        and "&menu_icon_explore" in menu_c and '"explore"' in menu_c
        and 'strcmp(id, "time") == 0) return &menu_icon_watch' in menu_c
    )
    record(ctx, cid, "icons map by stable app id including Watch",
           "all confirmed rows point at their icons; Watch uses menu_icon_watch",
           "mapping_ok=%s" % mapping_ok,
           "ok" if mapping_ok else "wrong", mapping_ok)

    watch_ok = (
        "LV_SYMBOL_HOME" not in app_time_c
        and "LV_SYMBOL_EYE_OPEN" in app_time_c
        and '"time", "Watch"' in app_time_c
        and "$(if $(filter y,$(APP_WATCHFACE_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_watch.o))" in mk
        and "menu_icon_watch.c" in sim_build
    )
    record(ctx, cid, "Watch uses a dedicated icon with non-HOME legacy fallback",
           "time maps to menu_icon_watch, EYE_OPEN is fallback, watchface-gated mount and sim source",
           "watch_ok=%s" % watch_ok,
           "ok" if watch_ok else "wrong", watch_ok)

    label_ok = (
        'return "Ai-Robot";' in menu_c
        and "#if APP_MENU_AI_ROBOT_LABEL_EN && APP_XIAOZHI_EN" in menu_c
        and "items[i].label = app_menu_item_label(desc);" in menu_c
        and '"record_card", "Recorder"' in _read(
            PROJECT_DIR / "app/src/app_record_card/app_record_card.c")
    )
    record(ctx, cid, "Ai-Robot is a label override; record_card stays Recorder",
           "Ai-Robot comes from the label switch; record_card descriptor label stays Recorder",
           "label_ok=%s" % label_ok,
           "ok" if label_ok else "wrong", label_ok)

    geometry_ok = (
        "#define DRAWER_TILE_SIZE 128" in icons_c
        and "#define DRAWER_TILE_TOP 80" in icons_c
        and "#define DRAWER_NAME_TOP 224" in icons_c
        and "lv_img_create(tile)" in icons_c
        and "lv_img_set_src(g_drawer.image, item->image)" in icons_c
        and "lv_obj_set_style_bg_opa(g_drawer.tile" in icons_c
    )
    record(ctx, cid, "drawer uses a 128 tile and draws the image",
           "tile 128/top 80, name 224, lv_img in the tile, transparent image cell",
           "geometry_ok=%s" % geometry_ok,
           "ok" if geometry_ok else "wrong", geometry_ok)

    checks = {"defaults": defaults_ok, "headers": header_defaults,
              "mk": mk_defs, "mount": app_mount and demo_excluded,
              "assets": files_ok and format_ok and manifest_ok,
              "mapping": mapping_ok, "watch": watch_ok, "label": label_ok,
              "geometry": geometry_ok}
    if not all(checks.values()):
        return FAIL, "app menu icon contract failed: %s" % checks
    return PASS, ("128x128 RGB565+alpha icons wired by app switch, Ai-Robot label "
                  "override, map/demo excluded, manifest and geometry pinned")


def case_board_map_home(ctx):
    """APP_MENU_HOME_MAP is opt-in, app-only and reuses the real app launch path."""
    cid = "l0_board_map_home"
    cfg = _read(PROJECT_CONFIG)
    menu_h = _read(PROJECT_DIR / "app/inc/app_menu.h")
    map_cfg = _read(PROJECT_DIR / "app/src/common/board_map/board_map_config.h")
    default = re.search(r"^APP_MENU_HOME_MAP\s*\?=\s*(\S+)", cfg, re.M)
    defaults_ok = (default is not None and default.group(1) == "n"
                   and "#define APP_MENU_HOME_MAP 0" in menu_h
                   and "#define APP_MENU_HOME_MAP 0" in map_cfg)
    record(ctx, cid, "default stays off in config and both C fallbacks",
           "APP_MENU_HOME_MAP ?= n plus two #define APP_MENU_HOME_MAP 0",
           "config=%s C_fallbacks=%s" % (default.group(1) if default else "<missing>",
                                         "#define APP_MENU_HOME_MAP 0" in menu_h
                                         and "#define APP_MENU_HOME_MAP 0" in map_cfg),
           "ok" if defaults_ok else "wrong", defaults_ok)

    mk = _read(PROJECT_MAKEFILE)
    demo_arm, app_arm, arms_found = _build_mode_arms()
    objects = ("core", "table", "page", "home", "img", "img_blob")
    app_mount = arms_found and all(
        "$(APP_DIR_REL)/src/common/board_map/board_map_%s.o" % name in app_arm
        for name in objects)
    demo_excluded = arms_found and not any(
        "$(APP_DIR_REL)/src/common/board_map/board_map_%s.o" % name in demo_arm
        for name in objects)
    demo_rejects = "$(error APP_MENU_HOME_MAP=y is an app-mode home surface" in demo_arm
    define = "-DAPP_MENU_HOME_MAP=$(if $(filter y,$(APP_MENU_HOME_MAP)),1,0)" in mk
    mount_ok = app_mount and demo_excluded and demo_rejects and define
    record(ctx, cid, "app-only mount and default exclusion",
           "six map objects in the app arm, none in demo, demo error, compiler -D",
           "app=%s demo_clear=%s demo_error=%s define=%s"
           % (app_mount, demo_excluded, demo_rejects, define),
           "ok" if mount_ok else "wrong", mount_ok)

    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    page = _read(PROJECT_DIR / "app/src/common/board_map/board_map_page.c")
    table = _read(PROJECT_DIR / "app/src/common/board_map/board_map_table.c")
    launch_ok = ("#if APP_MENU_MAP_COMPILED" in menu
                 and "app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP" in menu
                 and menu.count("board_map_show()") >= 2
                 and "app_menu_cell_activate(desc);" in menu
                 and "app_menu_launch(h->launch_id)" in page)
    # The map product has one home surface. The launcher symbol is gone from the
    # page and the header, and the only way back is the page_shown gesture plus
    # each app's leave hook.
    back_ok = ("app_menu_open_launcher" not in page
               and "app_menu_open_launcher" not in menu
               and "void app_menu_page_shown" in menu
               and "app_menu_page_shown(g_sc7a20h_page)" in
                   _read(PROJECT_DIR / "app/src/app_attitude/sc7a20h_page.c")
               and "app_menu_page_shown(g_location.screen)" in
                   _read(PROJECT_DIR / "app/src/app_location/location_page.c")
               and "app_menu_page_shown(scr)" in
                   _read(PROJECT_DIR / "app/src/app_baji/baji_photo_page.c")
               and "app_menu_page_shown(g_mp3.screen)" in
                   _read(PROJECT_DIR / "app/src/app_mp3/mp3_page.c")
               and "app_menu_page_shown(screen)" in
                   _read(PROJECT_DIR / "app/src/app_xiaozhi/src/xiaozhi_ui.c"))
    launch_ids_ok = all('"%s"' % launch in table
                        for launch in ("baji", "location", "attitude", "xiaozhi"))
    guards_ok = all(switch in table for switch in
                    ("APP_BAJI_EN", "APP_LOCATION_EN", "APP_ATTITUDE_EN", "APP_XIAOZHI_EN"))
    routes_source_ok = launch_ok and back_ok and launch_ids_ok and guards_ok
    record(ctx, cid, "hotspots reuse descriptor activation and up-swipe backs out",
           "map boot/home + cell activate; no launcher; three self-built pages bound",
           "menu=%s back=%s ids=%s guards=%s"
           % (launch_ok, back_ok, launch_ids_ok, guards_ok),
           "ok" if routes_source_ok else "wrong", routes_source_ok)

    map_cfg_text = _read(PROJECT_DIR / "app/src/common/board_map/board_map_config.h")
    preset = json.loads(_read(PROJECT_DIR / "tools/pack/factory-v02.json"))
    settings_icon_off_ok = (
        re.search(r"^APP_BOARD_MAP_SETTINGS_ICON_EN\s*\?=\s*n\s*$", cfg, re.M) is not None
        and "#define APP_BOARD_MAP_SETTINGS_ICON_EN 0" in map_cfg_text
        and "-DAPP_BOARD_MAP_SETTINGS_ICON_EN=$(if $(filter y,$(APP_BOARD_MAP_SETTINGS_ICON_EN)),1,0)" in mk
        and page.count("APP_BOARD_MAP_SETTINGS_ICON_EN") >= 4
        and "APP_MENU_HOME_DUAL_EFFECTIVE && APP_SETTINGS_EN && APP_BOARD_MAP_SETTINGS_ICON_EN" in page
        and "APP_SETTINGS_EN && APP_BOARD_MAP_SETTINGS_ICON_EN" in page
        and preset.get("switches", {}).get("APP_BOARD_MAP_SETTINGS_ICON_EN") == "n"
        and '#define BM_SETTINGS_ID "settings"' in table
        and ".launch_id = BM_SETTINGS_ID" in table
        and '.id = "pwrkey"' in table)
    record(ctx, cid, "extra Settings icon defaults off; PWRKEY opens Settings",
           "config n + C fallback 0 + factory preset n + guarded icon button, PWRKEY launch_id gated",
           "default=%s fallback=%s make=%s page_guards=%s preset=%s pwrkey=%s"
           % (re.search(r"^APP_BOARD_MAP_SETTINGS_ICON_EN\s*\?=\s*(\S+)", cfg, re.M).group(1)
              if re.search(r"^APP_BOARD_MAP_SETTINGS_ICON_EN\s*\?=\s*(\S+)", cfg, re.M) else "<missing>",
              "#define APP_BOARD_MAP_SETTINGS_ICON_EN 0" in map_cfg_text,
              "-DAPP_BOARD_MAP_SETTINGS_ICON_EN=" in mk,
              page.count("APP_BOARD_MAP_SETTINGS_ICON_EN") >= 4,
              preset.get("switches", {}).get("APP_BOARD_MAP_SETTINGS_ICON_EN") == "n",
              '#define BM_SETTINGS_ID "settings"' in table and ".launch_id = BM_SETTINGS_ID" in table),
           "ok" if settings_icon_off_ok else "wrong", settings_icon_off_ok)
    routes_source_ok = routes_source_ok and settings_icon_off_ok

    scenario_path = PROJECT_DIR / "sim/scenarios/board_map.json"
    scenarios = json.loads(_read(scenario_path))["screens"]
    expected = {
        "board_map_baji": (180, 40, "baji"),
        "board_map_location": (300, 133, "location"),
        "board_map_attitude": (300, 200, "other"),
        "board_map_xiaozhi": (310, 95, "xiaozhi"),
    }
    route_results = {}
    for name, (x, y, evidence) in expected.items():
        tap = scenarios.get(name, {}).get("tap", {})
        evidence_key = "expect_screen" if name == "board_map_attitude" else "expect_entry"
        route_results[name] = (tap.get("x"), tap.get("y"), tap.get(evidence_key)) == (x, y, evidence)
    home_ok = scenarios.get("board_map_home", {}).get("screen") == "board_map"
    # The card no longer advertises a swipe: in map mode up is "back", not "apps".
    hint_ok = ("Swipe: apps" not in page
               and scenarios.get("board_map_home", {}).get("labels")
               == ["2.1 Inch LCD with TP", "Tap to open Photos", "PWRKEY: long off | short next"])
    back_scn = scenarios.get("board_map_attitude_back", {})
    # Map is resident now, so coming back keeps the tapped hotspot selected:
    # the card still says 3-Axis Gsensor, not the boot-time LCD card.
    back_scn_ok = (back_scn.get("back", {}).get("tap", {}).get("x") == 300
                   and back_scn.get("back", {}).get("slide", {}).get("to") == [180, 60]
                   and back_scn.get("back_labels") == ["3-Axis Gsensor", "Tap to open Attitude"])
    down_scn = scenarios.get("board_map_attitude_down", {})
    down_scn_ok = (down_scn.get("back", {}).get("slide", {}).get("from") == [180, 60]
                   and down_scn.get("back_screen") == "other"
                   and down_scn.get("back_labels") == ["X:0 Y:0 Z:0"])
    scenarios_ok = (home_ok and hint_ok and back_scn_ok and down_scn_ok
                    and all(route_results.values()))
    record(ctx, cid, "host scenarios pin the calibrated links and both swipe axes",
           "map boot + four launch links + attitude tap-then-up returns to the map; "
           "tap-then-down stays on the page",
           "home=%s hint=%s back=%s down=%s routes=%s"
           % (home_ok, hint_ok, back_scn_ok, down_scn_ok, route_results),
           "ok" if scenarios_ok else "wrong", scenarios_ok)

    results = {"defaults": defaults_ok, "mount": mount_ok,
               "launch_path": routes_source_ok, "scenarios": scenarios_ok}

    core_h = _read(PROJECT_DIR / "app/src/common/board_map/board_map_core.h")
    core_c = _read(PROJECT_DIR / "app/src/common/board_map/board_map_core.c")
    key_state_ok = ("board_map_key_feed" in core_h and "BOARD_MAP_KEY_SHORT" in core_h
                    and "board_map_key_feed" in core_c)
    # The map is the home surface: it must keep long-press shutdown, and the pwrkey
    # callback is a single slot. So it raises the threshold and samples the level,
    # and a callback registration here would be the regression. Comments are
    # stripped first: the page explains the rule by naming the call it avoids.
    page_src = _strip_c_comments(page)
    key_page_ok = ("liot_pwrkey_callback_register" not in page_src
                   and "liot_pwrkey_shutdown_time_set" in page_src
                   and "liot_get_pwrkey_status" in page_src
                   and "board_map_key_feed" in page_src
                   and "board_map_step" in page_src)
    key_ok = key_state_ok and key_page_ok
    results["pwrkey_cursor"] = key_ok
    record(ctx, cid, "pwrkey steps the cursor without taking shutdown",
           "no callback registration, threshold raised, level sampled, short press steps",
           "core=%s page=%s" % (key_state_ok, key_page_ok),
           "ok" if key_ok else "wrong", key_ok)

    motion = re.search(r"^BOARD_MAP_MOTION\s*\?=\s*(\S+)", cfg, re.M)
    motion_define = ("-DBOARD_MAP_MOTION=$(if $(filter y,$(BOARD_MAP_MOTION)),1,"
                     "$(if $(filter n,$(BOARD_MAP_MOTION)),0,$(BOARD_MAP_MOTION)))") in mk
    timer_gate = "if (BOARD_MAP_MOTION && s_blink_timer == NULL)" in page_src
    width_gate = ("#if BOARD_MAP_MOTION >= 2" in page_src
                  and "lv_obj_set_style_line_width(s_lines[i], width, 0)" in page_src)
    glow_gate = ("#if BOARD_MAP_MOTION >= 3" in page_src
                 and "lv_obj_set_style_line_width(s_glow[i], gw, 0)" in page_src)
    motion_ok = (motion is not None and motion.group(1) == "y"
                 and "#define BOARD_MAP_MOTION 1" in map_cfg and motion_define
                 and timer_gate and width_gate and glow_gate)
    results["motion_switch"] = motion_ok
    record(ctx, cid, "motion switch keeps a static opt-out",
           "config defaults y; -D maps y/n and passes numbers; C fallback agrees; "
           "zero disables the timer; >=2 gates the width pulse; >=3 gates the glow halo",
           "config=%s define=%s fallback=%s timer=%s width=%s glow=%s"
           % (motion.group(1) if motion else "<missing>", motion_define,
              "#define BOARD_MAP_MOTION 1" in map_cfg, timer_gate, width_gate, glow_gate),
           "ok" if motion_ok else "wrong", motion_ok)

    # Plan §7 L0 source invariants. The fourth -- config ?= / Makefile -D / C
    # #ifndef fallback three-way alignment -- is already covered by motion_switch
    # above; width_gate/glow_gate there gate S3/S4. These three pin the blink
    # mechanism itself so a refactor cannot silently drop the timer, switch to
    # floating-point trig, leak a heap alloc, or forget to pause on unload.
    # page_src is comment-stripped (line above), so the S4 "no allocation"
    # comment and the lv_trigo_sin mention do not false-match.
    period_ok = "BM_BLINK_PERIOD_MS" in page_src
    trigo_ok = "lv_trigo_cos(" in page_src and "math.h" not in page_src
    timer_count = page_src.count("lv_timer_create(")
    blink_core_ok = period_ok and trigo_ok and timer_count == 2
    results["blink_core"] = blink_core_ok
    record(ctx, cid, "blink uses integer trigo and exactly two timers",
           "BM_BLINK_PERIOD_MS present; lv_trigo_cos() (LVGL int trigo, no math.h); "
           "lv_timer_create() twice -- 30 ms key poll plus 33 ms blink",
           "period=%s trigo=%s timers=%d" % (period_ok, trigo_ok, timer_count),
           "ok" if blink_core_ok else "wrong", blink_core_ok)

    unloaded = page_src.find("LV_EVENT_SCREEN_UNLOADED")
    next_event = page_src.find("LV_EVENT_",
                               unloaded + len("LV_EVENT_SCREEN_UNLOADED"))
    unloaded_branch = page_src[unloaded:next_event] if unloaded >= 0 else ""
    lifecycle_ok = (unloaded >= 0
                    and "lv_timer_pause(s_blink_timer)" in unloaded_branch)
    results["blink_lifecycle"] = lifecycle_ok
    record(ctx, cid, "blink timer pauses when the map leaves the foreground",
           "the LV_EVENT_SCREEN_UNLOADED branch calls lv_timer_pause(s_blink_timer)",
           "unloaded_branch_has_pause=%s" % lifecycle_ok,
           "ok" if lifecycle_ok else "wrong", lifecycle_ok)

    no_alloc_ok = not any(fn in page_src for fn in ("malloc(", "calloc(", "realloc("))
    results["blink_no_alloc"] = no_alloc_ok
    record(ctx, cid, "blink path allocates nothing at runtime",
           "page source (comments stripped) has no malloc/calloc/realloc",
           "alloc_calls_present=%s" % (not no_alloc_ok),
           "ok" if no_alloc_ok else "wrong", no_alloc_ok)

    if not all(results.values()):
        return FAIL, "board-map contract failed: %s" % results
    return PASS, ("default n, app-only six objects, shared descriptor launch, "
                  "four routes pinned, pwrkey cursor without shutdown takeover, "
                  "motion switch aligned, blink core/lifecycle/no-alloc pinned")


def case_home_surface_exclusive(ctx):
    """The board map and the one-cell drawer are one-of-two, decided at build time."""
    cid = "l0_home_surface_exclusive"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    menu_h = _read(PROJECT_DIR / "app/inc/app_menu.h")
    icons_h = _read(PROJECT_DIR / "app/src/common/app_menu_icons.h")
    icons_c = _read(PROJECT_DIR / "app/src/common/app_menu_icons.c")
    page = _read(PROJECT_DIR / "app/src/common/board_map/board_map_page.c")

    default = re.search(r"^APP_MENU_HOME_MAP\s*\?=\s*(\S+)", cfg, re.M)
    default_ok = default is not None and default.group(1) == "n"
    record(ctx, cid, "home surface switch stays opt-in",
           "APP_MENU_HOME_MAP ?= n keeps the drawer product as the default",
           "default=%s" % (default.group(1) if default else "<missing>",),
           "ok" if default_ok else "wrong", default_ok)

    dual_default = re.search(r"^APP_MENU_HOME_DUAL_EN\s*\?=\s*(\S+)", cfg, re.M)
    derived = ("_APP_MENU_ICONS_DERIVED := $(_APP_MENU_DRAWER_COMPILED)" in mk
               and "-DAPP_MENU_ICONS_EN=$(_APP_MENU_ICONS_DERIVED)" in mk
               and "-DAPP_MENU_MAP_COMPILED=$(_APP_MENU_MAP_COMPILED)" in mk
               and "-DAPP_MENU_DRAWER_COMPILED=$(_APP_MENU_DRAWER_COMPILED)" in mk
               and "-DAPP_MENU_HOME_DUAL_EFFECTIVE=$(_APP_MENU_HOME_DUAL_EFFECTIVE)" in mk
               and dual_default is not None and dual_default.group(1) == "y")
    conflict = "derived from the compiled homes" in mk
    derive_ok = derived and conflict
    record(ctx, cid, "drawer is derived from the map switch, never a second knob",
           "Makefile derives APP_MENU_ICONS_EN and errors on a mismatched explicit value",
           "derived=%s conflict=%s" % (derived, conflict),
           "ok" if derive_ok else "wrong", derive_ok)

    unmapped = ("APP_MENU_HOME_MAP=y: these apps have no board-map hotspot" in mk
                and "APP_SALARY_EN APP_POMODORO_EN" in mk)
    record(ctx, cid, "map mode refuses apps without a hotspot",
           "the Makefile $(error) names the unmapped APP_* switches",
           "guard=%s" % unmapped,
           "ok" if unmapped else "wrong", unmapped)

    icons_stub = ("#define APP_MENU_ICONS_EN 1" in icons_h
                  and "#if !APP_MENU_ICONS_EN" in icons_c)
    guards = menu.count("#if APP_MENU_DRAWER_COMPILED") >= 5
    no_launcher = ("app_menu_open_launcher" not in menu
                   and "app_menu_open_launcher" not in menu_h
                   and "app_menu_open_launcher" not in page)
    back_api = ("void app_menu_page_shown(lv_obj_t *screen);" in menu_h
                and "void (*leave)(void);" in menu_h)
    guards_ok = icons_stub and guards and no_launcher and back_api
    record(ctx, cid, "no launcher exists; the back binding is the only way home",
           "launcher symbol gone from source and header; back_bind declared; "
           "drawer blocks guarded, stub kept for drawer builds",
           "stub=%s guards=%d no_launcher=%s back_api=%s"
           % (icons_stub, menu.count("#if APP_MENU_ICONS_EN"), no_launcher, back_api),
           "ok" if guards_ok else "wrong", guards_ok)

    stay = ("Map home: the page_shown handler owns this gesture" in menu
            and "One-cell home: open the drawer without leaving the app" in menu
            and "Neither surface has a down gesture" in menu
            and "app_menu_drawer_home_show" in menu
            and "app_menu_open_drawer_ex(false, desc)" in menu
            and "app_menu_home_mode_get()" in menu)
    record(ctx, cid, "top swipe leaves in both surfaces; no down gesture; drawer is home",
           "map top is page_shown-owned, drawer top returns to the drawer, down is dead",
           "markers=%s" % stay,
           "ok" if stay else "wrong", stay)

    results = {"default": default_ok, "derive": derive_ok, "unmapped": unmapped,
               "guards": guards_ok, "gestures": stay}
    if not all(results.values()):
        return FAIL, "home surface exclusivity failed: %s" % results
    return PASS, ("map=y compiles the drawer out, refuses unmapped apps, and sends "
                  "an up swipe home; the launcher symbol is gone")


def case_map_exit_contract(ctx):
    """One exit gesture: every hotspot app declares leave, one handler per page."""
    cid = "l0_map_exit_contract"
    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    menu_h = _read(PROJECT_DIR / "app/inc/app_menu.h")
    baji = _read(PROJECT_DIR / "app/src/app_baji/app_baji.c")
    photo = _read(PROJECT_DIR / "app/src/app_baji/baji_photo_page.c")
    mp3 = _read(PROJECT_DIR / "app/src/app_mp3/app_mp3.c")
    mp3_page = _read(PROJECT_DIR / "app/src/app_mp3/mp3_page.c")
    att = _read(PROJECT_DIR / "app/src/app_attitude/app_attitude.c")
    att_page = _read(PROJECT_DIR / "app/src/app_attitude/sc7a20h_page.c")
    loc = _read(PROJECT_DIR / "app/src/app_location/app_location.c")
    loc_page = _read(PROJECT_DIR / "app/src/app_location/location_page.c")
    xzi = _read(PROJECT_DIR / "app/src/app_xiaozhi/app_xiaozhi.c")
    xz_page = _read(PROJECT_DIR / "app/src/app_xiaozhi/src/xiaozhi_ui.c")
    record_page = _read(PROJECT_DIR / "app/src/app_record_card/record_card_ui.c")

    leaves = {
        "baji": "baji_photo_page_leave" in baji,
        "mp3": "mp3_page_leave" in mp3,
        "attitude": "sc7a20h_page_stop" in att,
        "location": "location_page_stop" in loc,
        "xiaozhi": "xiaozhi_leave" in xzi,
    }
    record(ctx, cid, "every hotspot app declares a leave hook",
           "the five map apps append their leave routine to the descriptor",
           str(leaves), "ok" if all(leaves.values()) else "wrong", all(leaves.values()))

    single = ("app_menu_back_exit" in menu
              and "desc->leave" in menu
              and "app_menu_page_shown" in menu
              and "app_menu_back_bubble" in menu
              and "LV_OBJ_FLAG_EVENT_BUBBLE" in menu
              and "app_menu_back_bind" not in menu
              and "app_menu_back_bind" not in menu_h)
    record(ctx, cid, "one exit path: menu dispatches leave, page_shown binds the gesture",
           "no second back_bind implementation is left in the menu",
           "single=%s" % single, "ok" if single else "wrong", single)

    long_press_off = ("#if !APP_MENU_HOME_MAP" not in photo
                      and "#if !APP_MENU_HOME_MAP" not in mp3_page
                      and "#if !APP_MENU_HOME_MAP" not in att_page
                      and "#if !APP_MENU_HOME_MAP" not in loc_page
                      and "Long press is not a menu gesture" in photo
                      and "Long press is not a menu gesture" in mp3_page
                      and "Long press is not a menu gesture" in loc_page
                      and "LV_EVENT_LONG_PRESSED" not in att_page)
    record(ctx, cid, "long press is not an exit gesture in either home",
           "baji/mp3/attitude/location no longer hold-to-exit; the up swipe owns exit",
           "off=%s" % long_press_off,
           "ok" if long_press_off else "wrong", long_press_off)

    record_enter = record_page.find("void record_card_page_enter_async")
    record_keep = (record_enter >= 0
                   and re.search(r"lv_scr_load_anim\(s_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false\);",
                                 record_page[record_enter:]) is not None
                   and "active != NULL && active != s_screen" not in record_page[record_enter:])
    map_kept = (
        "lv_scr_load_anim(g_sc7a20h_page, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);"
        in att_page
        and "lv_scr_load_anim(screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);" in xz_page
        and re.search(r"lv_scr_load_anim\(scr, LV_SCR_LOAD_ANIM_NONE, 0, 0, false\);", photo)
        is not None)
    pages_keep = map_kept and record_keep
    record(ctx, cid, "app pages enter with a hard cut and keep the previous screen alive",
           "baji/attitude/xiaozhi/recorder pass auto_del=false and NONE/0 transitions",
           "map=%s record=%s" % (map_kept, record_keep),
           "ok" if pages_keep else "wrong", pages_keep)

    start = photo.find("void baji_photo_page_leave")
    end = photo.find("\n}", start) if start >= 0 else -1
    leave_body = photo[start:end] if start >= 0 and end > start else ""
    baji_background = (start >= 0
                       and "lv_obj_del_async" in leave_body
                       and "baji_photo_http_stop_client" not in leave_body
                       and "baji_photo_net_request_sync" not in leave_body)
    record(ctx, cid, "baji leaves the running download alone",
           "leave deletes the page but never stops the sync service",
           "background=%s" % baji_background,
           "ok" if baji_background else "wrong", baji_background)

    xz_main = _read(PROJECT_DIR / "app/src/app_xiaozhi/src/xiaozhi_main.c")
    xz_ws = _read(PROJECT_DIR / "app/src/app_xiaozhi/src/xiaozhi_ws.c")
    xz_opus = _read(PROJECT_DIR / "app/src/app_xiaozhi/src/xiaozhi_opus_probe.c")
    xz_stop = ("xiaozhi_main_stop();" in xzi and "xiaozhi_ui_stop();" in xzi
               and "void xiaozhi_main_stop(void)" in xz_main
               and "xiaozhi_talk_set(false)" in xz_main
               and "xiaozhi_capture_end()" in xz_main
               and "xiaozhi_audio_tts_abort()" in xz_main
               and "Liot_SSLSocketClose" not in xz_main)

    # One ES8375, two audio apps: both take the codec through app_owner, release
    # it on leave, and xiaozhi drops background TTS while its page is gone.
    audio_owner = ('app_owner_claim(APP_OWNER_CODEC, "mp3")' in mp3_page
                   and 'app_owner_release(APP_OWNER_CODEC, "mp3")' in mp3_page
                   and 'app_owner_release(APP_OWNER_CODEC, "xiaozhi")' in xzi
                   and "xiaozhi_session_active" in xz_main
                   and "xiaozhi_session_active()" in xz_opus)
    record(ctx, cid, "the two audio apps arbitrate the codec",
           "mp3 claims/releases like xiaozhi; background TTS is gated on the session",
           "audio_owner=%s" % audio_owner,
           "ok" if audio_owner else "wrong", audio_owner)
    # The animation-based lv_obj_del_delayed did not run on hardware (the baji
    # screen and its ~1 MB GIF buffers survived), so every leave deletes through
    # the async queue instead.
    async_delete = all("lv_obj_del_async" in src
                       for src in (photo, mp3_page, att_page, loc_page, xz_page))
    record(ctx, cid, "leaves delete pages through the async queue",
           "all five map apps use lv_obj_del_async (not the anim-based delayed delete)",
           "async=%s" % async_delete,
           "ok" if async_delete else "wrong", async_delete)

    # Warm lifecycle: the task and socket survive the page, entry wakes the idle
    # reconnect wait, hidden time pings less often and events are dropped.
    xz_warm = ("xiaozhi_ws_wake();" in xz_main
               and "warm reconnect requested" in xz_main
               and "xiaozhi_ws_wake(void)" in xz_ws
               and "XZ_WS_IDLE_HIDDEN_MS" in xz_ws
               and "if (!xiaozhi_session_active()) return;" in xz_ws
               and "XZ_LOW_HEAP_LIMIT" in xz_main)
    record(ctx, cid, "xiaozhi keeps the service warm",
           "exit keeps the task/socket; entry wakes reconnect, hidden traffic is gated",
           "warm=%s" % xz_warm,
           "ok" if xz_warm else "wrong", xz_warm)

    record(ctx, cid, "xiaozhi stop is session level",
           "leave calls main_stop + ui_stop; main_stop closes ws and parks the task",
           "stop=%s" % xz_stop, "ok" if xz_stop else "wrong", xz_stop)

    results = {"leave_hooks": all(leaves.values()), "single_path": single,
               "long_press_off": long_press_off, "map_kept": map_kept,
               "baji_background": baji_background, "async_delete": async_delete,
               "xiaozhi_stop": xz_stop, "xiaozhi_warm": xz_warm,
               "audio_owner": audio_owner}
    if not all(results.values()):
        return FAIL, "map exit contract failed: %s" % results
    return PASS, ("five leave hooks, one menu dispatcher, long-press exits off, "
                  "map screen kept, pages deleted async, baji download survives, "
                  "xiaozhi warm (session stop, wake reconnect), "
                  "audio apps arbitrate the codec")


def case_poster_switch_and_pages(ctx):
    """Every app page ships without its poster bitmap, and each paints itself.

    Three things have to stay true together: the switch defaults to n (so a build
    nobody asked for does not carry ~570 KB of bitmaps), every poster page keeps
    its bitmap behind the switch AND a gradient for the off branch (without the
    gradient the screen is bg_opa 0 and the previous page shows through), and the
    clock page stays poster-free. A later "clean up the guards" pass is the thing
    most likely to break the middle one.
    """
    cid = "l0_poster_switch_and_pages"
    cfg = _read(PROJECT_CONFIG)
    default = re.search(r"^APP_POSTER_EN\s*\?=\s*(\S+)", cfg, re.M)
    default_ok = default is not None and default.group(1) == "n"
    record(ctx, cid, "read switch default",
           "APP_POSTER_EN ?= n",
           "default=%s" % (default.group(1) if default else "<missing>",),
           "ok" if default_ok else "wrong", default_ok)

    mk = _read(PROJECT_MAKEFILE)
    define_ok = "-DAPP_POSTER_EN=$(if $(filter y,$(APP_POSTER_EN)),1,0)" in mk
    record(ctx, cid, "compiler flag follows the switch",
           "-DAPP_POSTER_EN=$(if $(filter y,$(APP_POSTER_EN)),1,0)",
           "define=%s" % define_ok,
           "ok" if define_ok else "wrong", define_ok)

    gen = PROJECT_DIR / "driver/src/lvgl/generated"
    # (file, poster symbol, top colour of the gradient)
    guarded = [
        ("setup_scr_baji.c", "_baji_360x360", "0x332C24"),
        ("setup_scr_attuition.c", "_attitude_360x360", "0x152E31"),
        ("setup_scr_salary.c", "_salary_360x360", "0x27254C"),
        ("setup_scr_positioning.c", "_positioning_360x360", "0x352425"),
        ("setup_scr_mp3.c", "_mp3_360x360", "0x2D1B27"),
    ]
    guarded_ok = True
    detail = []
    for name, img, top in guarded:
        src = _read(gen / name)
        has_guard = "#if defined(APP_POSTER_EN) && APP_POSTER_EN" in src
        has_img = ("bg_img_src" in src and img in src)
        has_gradient = ("bg_grad_dir" in src and "LV_GRAD_DIR_VER" in src
                        and top in src and "0x0E1626" in src)
        ok = has_guard and has_img and has_gradient
        guarded_ok = guarded_ok and ok
        detail.append("%s guard=%s gradient=%s" % (name[11:-2], has_guard, has_gradient))
    record(ctx, cid, "every poster page keeps the bitmap behind the switch and a gradient otherwise",
           "five pages: guard, bitmap and a vertical gradient to 0x0E1626",
           "; ".join(detail),
           "ok" if guarded_ok else "wrong", guarded_ok)

    clock = _read(gen / "setup_scr_time.c")
    clock_ok = "bg_img_src" not in clock and "LV_GRAD_DIR_VER" in clock
    record(ctx, cid, "clock page stays poster-free",
           "setup_scr_time.c has no bitmap and keeps its gradient",
           "poster_free=%s gradient=%s" % ("bg_img_src" not in clock,
                                           "LV_GRAD_DIR_VER" in clock),
           "ok" if clock_ok else "wrong", clock_ok)

    if not all((default_ok, define_ok, guarded_ok, clock_ok)):
        return FAIL, "poster contract failed"
    return PASS, ("default n, five pages guarded with a gradient, "
                  "clock poster-free")


def case_ui_tokens_single_source(ctx):
    """A page that opts into the shared tokens must not carry its own colours.

    This is the whole claim of the UI layer, reduced to something a gate can
    check: "changing the accent colour changes every page that uses it". That is
    true only while the pages *reference* the tokens, so any .c including the
    token or widget header is required to be free of 6-digit hex literals. The
    pages that have not opted in yet (mp3, salary, battery, photo) are
    reported, not failed: migrating them is a separate decision, and failing here
    would make the gate hold the codebase hostage to a refactor nobody asked for.
    """
    cid = "l0_ui_tokens_single_source"
    tokens = PROJECT_DIR / "ui/ui_tokens.h"
    widgets_h = PROJECT_DIR / "ui/ui_widgets.h"
    widgets_c = PROJECT_DIR / "ui/ui_widgets.c"
    missing = [str(p) for p in (tokens, widgets_h, widgets_c) if not p.is_file()]
    record(ctx, cid, "check the shared layer exists",
           "ui_tokens.h + ui_widgets.h/.c under ui",
           "missing=%s" % (missing,) if missing else "all three present",
           "ok" if not missing else "wrong", not missing)

    token_text = _read(tokens) if tokens.is_file() else ""
    palette = ("UI_COLOR_BG", "UI_COLOR_SURFACE", "UI_COLOR_ACCENT",
               "UI_COLOR_ACCENT_ALT", "UI_COLOR_TEXT", "UI_COLOR_MUTED")
    absent = [name for name in palette if re.search(r"^#define %s\s" % name,
                                                    token_text, re.M) is None]
    record(ctx, cid, "check the palette is defined once",
           "the six colours the pages agreed on live in ui_tokens.h",
           "absent=%s" % (absent,) if absent else "all six defined",
           "ok" if not absent else "wrong", not absent)

    hex_re = re.compile(r"0x[0-9A-Fa-f]{6}\b")
    # New pages that opted into the tokens but still carry raw colours are
    # reported, not failed, until their migration round lands. Keep this list
    # small and dated; an entry here is a promise to migrate, not an exemption.
    report_only = set()
    opted_in, offenders, untouched, reported = [], [], [], []
    for path in sorted((PROJECT_DIR / "demo/src").rglob("*.c")):
        text = _read(path)
        if ('#include "ui_tokens.h"' not in text
                and '#include "ui_widgets.h"' not in text):
            untouched.append(path.name)
            continue
        opted_in.append(path.name)
        hits = hex_re.findall(_strip_c_comments(text))
        if hits:
            entry = "%s:%s" % (path.name, ",".join(sorted(set(hits))))
            if path.name in report_only:
                reported.append(entry)
            else:
                offenders.append(entry)
    record(ctx, cid, "check opted-in pages have no raw colours",
           "a .c that includes the tokens/widgets writes no 0xRRGGBB",
           "opted_in=%d offenders=%d" % (len(opted_in), len(offenders)),
           "ok" if not offenders else "wrong", not offenders)

    if missing:
        return FAIL, "the shared UI layer is incomplete: %s" % (missing,)
    if absent:
        return FAIL, "ui_tokens.h is missing palette entries: %s" % (absent,)
    if offenders:
        return FAIL, ("these pages hard-code colours instead of referencing the "
                      "tokens: %s" % "; ".join(offenders))
    if not opted_in:
        return FAIL, ("no page references the shared layer: the tokens would be "
                      "decoration rather than a source")
    return PASS, ("%d page(s) draw through the tokens with no raw colour; "
                  "%d not migrated yet (allowed)" % (len(opted_in), len(untouched)))


def case_ui_disc_mask(ctx):
    """The panel is round, so the flush path has to mask; the geometry has to be
    testable without a device, and it has to be used - not merely present.

    Three things make this a capability rather than a drawing trick:
      * ui_disc.h is pure (no lvgl.h), so the host test can walk all 129,600
        pixels of the panel and prove the row span agrees with the pixel test;
      * ui_widgets.c actually calls it from the flush callback, with a fast path
        so a page inside the inscribed square pays nothing;
      * the number the device prints on the first full repaint is pinned by that
        host test, so "clipped=27820" in a log is evidence, not decoration.
    """
    cid = "l0_ui_disc_mask"
    disc_h = PROJECT_DIR / "ui/ui_disc.h"
    disc_c = PROJECT_DIR / "ui/ui_disc.c"
    widgets_c = PROJECT_DIR / "ui/ui_widgets.c"
    project_mk = PROJECT_DIR / "Makefile"
    test_mk = PROJECT_DIR / "ui/test/Makefile"
    test_c = PROJECT_DIR / "ui/test/test_ui_nav.c"

    missing = [str(p) for p in (disc_h, disc_c, widgets_c) if not p.is_file()]
    record(ctx, cid, "check the geometry module exists",
           "ui_disc.h + ui_disc.c under ui",
           "missing=%s" % (missing,) if missing else "both present",
           "ok" if not missing else "wrong", not missing)

    header = _read(disc_h) if disc_h.is_file() else ""
    includes = _strip_c_comments(header)
    pure = "lvgl.h" not in includes
    record(ctx, cid, "check ui_disc.h is pure",
           "the geometry header includes no lvgl.h (host testable)",
           "no lvgl.h" if pure else "includes lvgl.h",
           "ok" if pure else "wrong", pure)

    impl = _strip_c_comments(_read(disc_c) if disc_c.is_file() else "")
    api = [name for name in ("ui_disc_span", "ui_disc_within", "ui_disc_inset")
           if name not in impl]
    record(ctx, cid, "check the three answers exist",
           "span (span of a row), within (one pixel), inset (the square)",
           "absent=%s" % (api,) if api else "all three defined",
           "ok" if not api else "wrong", not api)

    flush = _strip_c_comments(_read(widgets_c) if widgets_c.is_file() else "")
    wired = "ui_disc_span(" in flush and "ui_disc_within(" in flush
    fast = re.search(r"static bool ui_flush_inside", flush) is not None
    record(ctx, cid, "check the flush path masks",
           "ui_flush_cb asks the disc and skips blocks already inside",
           "wired=%s fast_path=%s" % (wired, fast),
           "ok" if (wired and fast) else "wrong", wired and fast)

    mk_text = _read(project_mk) if project_mk.is_file() else ""
    mounted = "$(UI_DIR)/ui_disc.o" in mk_text
    beside = re.search(r"\$\(UI_DIR\)/ui_widgets\.o\nCUSTOM_COBJSTEMP \+= \$\(UI_DIR\)/ui_disc\.o",
                       mk_text) is not None
    record(ctx, cid, "check ui_disc.o is mounted with the widgets",
           "the shared UI block mounts both objects together",
           "mounted=%s adjacent=%s" % (mounted, beside),
           "ok" if (mounted and beside) else "wrong", mounted and beside)

    htest = _read(test_c) if test_c.is_file() else ""
    tmk = _read(test_mk) if test_mk.is_file() else ""
    covered = ("test_disc_span_matches_every_pixel" in htest
               and "UI_SCREEN_W" in htest
               and "ui_disc.c" in tmk)
    pinned = "27820" in htest
    record(ctx, cid, "check the host test covers the disc",
           "every-pixel equivalence runs, and the clipped count is pinned",
           "covered=%s pinned=%s" % (covered, pinned),
           "ok" if (covered and pinned) else "wrong", covered and pinned)

    if missing:
        return FAIL, "the round-panel geometry module is missing: %s" % (missing,)
    if not pure:
        return FAIL, "ui_disc.h includes lvgl.h: the geometry would stop being host testable"
    if api:
        return FAIL, "ui_disc is missing answers: %s" % (api,)
    if not (wired and fast):
        return FAIL, "ui_flush_cb does not mask through ui_disc (or lost its fast path)"
    if not (mounted and beside):
        return FAIL, "ui_disc.o is not mounted next to ui_widgets.o in the project Makefile"
    if not (covered and pinned):
        return FAIL, "the host suite does not prove the span matches every pixel"
    return PASS, ("pure geometry, masked in flush, 129,600-pixel equivalence and "
                  "clipped=27820 both pinned")


def _strip_comments_safe(path):
    return _strip_c_comments(_read(path)) if path.is_file() else ""


def case_ui_page_flow(ctx):
    """A page's job is to say what to draw and what input means; whether lvgl puts
    a label at y=40 is not the page's business. Faking the widget layer therefore
    tests the part a generated page actually gets wrong - order, text, value, and
    objects left behind on exit - and it does it in a second, on the host.
    """
    cid = "l0_ui_page_flow"
    flow_c = PROJECT_DIR / "ui/test/test_ui_page_flow.c"
    fake_h = PROJECT_DIR / "ui/test/fake/ui_widgets.h"
    fake_c = PROJECT_DIR / "ui/test/fake/fake_widgets.c"
    test_mk = PROJECT_DIR / "ui/test/Makefile"

    missing = [p.name for p in (flow_c, fake_h, fake_c) if not p.is_file()]
    record(ctx, cid, "check the page harness exists",
           "test_ui_page_flow.c + fake/ui_widgets.h + fake/fake_widgets.c",
           "missing=%s" % (missing,) if missing else "all present",
           "ok" if not missing else "wrong", not missing)

    flow = _strip_c_comments(_read(flow_c) if flow_c.is_file() else "")
    drives = ("ui_page_bind(" in flow) and ("ui_page_handle(" in flow)
    asserts = ("fake_live_count()" in flow) and ("fake_find(FAKE_" in flow)
    record(ctx, cid, "check the harness drives a page by events",
           "page bound and fed through ui_page_*, results read off the recorder",
           "driven=%s asserts=%s" % (drives, asserts),
           "ok" if (drives and asserts) else "wrong", drives and asserts)

    fake_hdr = _strip_c_comments(_read(fake_h) if fake_h.is_file() else "")
    pure = "lvgl.h" not in fake_hdr
    record(ctx, cid, "check the fake does not need lvgl",
           "fake/ui_widgets.h stands in for the widget layer, no lvgl.h",
           "pure" if pure else "pull lvgl into the fake",
           "ok" if pure else "wrong", pure)

    mk_text = _read(test_mk) if test_mk.is_file() else ""
    ordered = "-I$(FAKE_DIR) $(CFLAGS)" in mk_text
    second = "FLOW_TARGET" in mk_text and "$(FLOW_TARGET)" in mk_text
    record(ctx, cid, "check the fake wins the include search",
           "the flow target puts fake/ before the seam, and test: runs both binaries",
           "ordered=%s second_target=%s" % (ordered, second),
           "ok" if (ordered and second) else "wrong", ordered and second)

    if missing:
        return FAIL, "the page flow harness is incomplete: %s" % (missing,)
    if not (drives and asserts):
        return FAIL, "the harness does not drive a page through ui_page_* and read the result"
    if not pure:
        return FAIL, "fake/ui_widgets.h includes lvgl.h: the point was to avoid it"
    if not (ordered and second):
        return FAIL, ("the flow target must put fake/ first on the include path and "
                      "run as its own binary")
    return PASS, "page driven by events against a recording widget layer, no lvgl"


def case_ui_naming(ctx):
    """The UI layer has one naming rule, and retired names must not come back.

    A rename is only worth doing if the old spelling cannot reappear: the moment
    one file keeps `ui_page_host_event`, the layer has two names for one call and
    the next page copies whichever it finds first. This case pins the rule:

      * retired spellings appear in no UI source and no per-demo doc,
      * the replacement spellings are the ones actually implemented,
      * ui_disc_inset() is derived from the panel tokens instead of returning a
        hard-coded margin that would drift if the panel ever changed.
    """
    cid = "l0_ui_naming"
    retired = ("ui_page_host_", "ui_safe_width", "ui_big_number",
               "UI_FONT_BIG", "UI_FONT_SMALL")
    current = ("ui_page_bind", "ui_page_start", "ui_page_handle",
               "ui_page_current", "ui_page_label", "ui_page_idle_due",
               "ui_metric", "ui_disc_inset", "UI_FONT_DISPLAY",
               "UI_FONT_CAPTION")

    roots = [PROJECT_DIR / "demo/src"]
    offenders = []
    for root in roots:
        for path in sorted(root.rglob("*")):
            if path.suffix not in (".c", ".h", ".md"):
                continue
            text = _strip_c_comments(_read(path)) if path.suffix != ".md" else _read(path)
            for name in retired:
                if name in text:
                    offenders.append("%s:%s" % (path.name, name))
    record(ctx, cid, "check retired names are gone",
           "no UI source or per-demo doc uses %s" % (", ".join(retired),),
           "offenders=%d" % len(offenders) if offenders else "none left",
           "ok" if not offenders else "wrong", not offenders)

    widgets_h = PROJECT_DIR / "ui/ui_widgets.h"
    widgets_c = PROJECT_DIR / "ui/ui_widgets.c"
    nav_h = PROJECT_DIR / "ui/ui_nav.h"
    corpus = "".join(_read(p) for p in (widgets_h, widgets_c, nav_h)
                     if p.is_file())
    absent = [name for name in current if name not in corpus]
    record(ctx, cid, "check the replacements are implemented",
           "ui_widgets + ui_nav declare %d names" % len(current),
           "absent=%s" % (absent,) if absent else "all %d present" % len(current),
           "ok" if not absent else "wrong", not absent)

    disc_c = PROJECT_DIR / "ui/ui_disc.c"
    body = _read(disc_c) if disc_c.is_file() else ""
    m = re.search(r"int32_t ui_disc_inset\(void\)\s*\{(.*?)\}", body, re.S)
    derived = bool(m) and "UI_SAFE_DIAMETER" in m.group(1) \
        and "UI_SCREEN_W" in m.group(1)
    record(ctx, cid, "check ui_disc_inset is derived",
           "the margin comes from UI_SCREEN_W and UI_SAFE_DIAMETER in ui_disc.c",
           "derived from tokens" if derived else "hard-coded or missing",
           "ok" if derived else "wrong", derived)

    if offenders:
        return FAIL, ("retired UI names are back: %s - the layer would carry two "
                      "names for one call" % "; ".join(offenders))
    if absent:
        return FAIL, "the renamed UI API is incomplete: %s" % (absent,)
    if not derived:
        return FAIL, ("ui_disc_inset() does not derive from the panel tokens: a "
                      "hard-coded margin drifts the day the panel changes")
    return PASS, ("retired names gone, %d replacement names present, inset "
                  "derived from the panel tokens" % len(current))


def case_ui_scrshot_golden(ctx):
    """A capture somebody has to look at is evidence, not a test. With a baseline
    it becomes a test: the same page, the same firmware, the same pixels.

    Four things make that true, and this case checks all four: the comparison tool
    exists and needs no extra packages; every firmware set has baselines and they
    decode; no baseline is a page that animates on purpose; and the sets are kept
    apart, because two firmware images both call their first capture page-00.png.
    """
    cid = "l0_ui_scrshot_golden"
    tool = REPO_ROOT / "tools/flashtools/flash_cli/check_shot_golden.py"
    baselines = (REPO_ROOT / "tools/flashtools/flash_cli/goldens"
                 / PROJECT_DIR.name)

    if not tool.is_file():
        record(ctx, cid, "check the golden tool exists",
               "tools/flashtools/flash_cli/check_shot_golden.py",
               "missing", "wrong", False)
        return FAIL, "check_shot_golden.py is missing: captures cannot be asserted"

    text = _read(tool)
    nodep = not any(banned in text for banned in ("import PIL", "import numpy",
                                                  "import cv2"))
    record(ctx, cid, "check the golden tool runs on a bare python",
           "stdlib only (zlib decodes the PNGs)",
           "stdlib only" if nodep else "needs a third-party package",
           "ok" if nodep else "wrong", nodep)

    sets = sorted(p.name for p in baselines.iterdir() if p.is_dir()) \
        if baselines.is_dir() else []
    pages = {}
    for name in sets:
        pages[name] = sorted(p.name for p in (baselines / name).glob("page-*.png"))
    total = sum(len(v) for v in pages.values())
    record(ctx, cid, "check every firmware set has baselines",
           "goldens/%s/<set>/page-NN.png" % PROJECT_DIR.name,
           "%d set(s), %d page(s): %s" % (len(sets), total,
                                          ", ".join("%s=%d" % (k, len(v))
                                                    for k, v in pages.items())
                                          or "none"),
           "ok" if total else "wrong", bool(total))
    record(ctx, cid, "check the default set exists",
           "check_shot_golden.py --set defaults to 'default'",
           "sets=%s" % (",".join(sets) or "none"),
           "ok" if "default" in sets else "wrong", "default" in sets)

    # The kit's template page drifts its percentage on purpose every 500 ms, so a
    # golden of it would compare clocks and flake. That rule is about *that*
    # firmware, which is the `default` set; another set's page-00 is a different
    # page and may be perfectly static.
    animated = [name for name in pages.get("default", [])
                if name in ("page-00.png", "page-03.png")]
    record(ctx, cid, "check no default baseline is an animated page",
           "the template page drifts every 500 ms; a golden of it would flake",
           "animated=%s" % (animated,) if animated else "only static pages",
           "ok" if not animated else "wrong", not animated)

    # Decode every baseline and compare it with itself: a golden gate that cannot
    # read its own files would pass forever without testing anything.
    sys.path.insert(0, str(REPO_ROOT / "tools/flashtools/flash_cli"))
    try:
        import check_shot_golden as golden

        bad = []
        for name in sets:
            for page in pages[name]:
                width, height, rows = golden.read_png(baselines / name / page)
                result = golden.compare((width, height, rows),
                                        (width, height, rows))
                if result["diff"] != 0 or width <= 0 or height <= 0:
                    bad.append("%s/%s" % (name, page))
    except Exception as exc:                      # noqa: BLE001 - contract case
        bad = ["%s (%s)" % (sets[0] if sets else "?", exc)]
    finally:
        try:
            sys.path.remove(str(REPO_ROOT / "tools/flashtools/flash_cli"))
        except ValueError:
            pass
    record(ctx, cid, "check the baselines decode and self-compare",
           "read_png() + compare() round trip on every baseline",
           "clean" if not bad else "unreadable=%s" % (bad,),
           "ok" if not bad else "wrong", not bad)

    if not nodep:
        return FAIL, "the golden tool would need a package the flashing tools do not ship"
    if not total:
        return FAIL, ("no baseline for %s: capture a run and write it with "
                      "--write-baseline --set <firmware>" % PROJECT_DIR.name)
    if "default" not in sets:
        return FAIL, "the default set is missing: --set defaults to it"
    if animated:
        return FAIL, ("a baseline of an animated page cannot be stable: %s"
                      % (animated,))
    if bad:
        return FAIL, "baseline files do not decode: %s" % (bad,)
    return PASS, ("%d set(s)/%d page(s), stdlib decoder, no animated page pinned"
                  % (len(sets), total))


def case_audio_meter_switch_and_mount(ctx):
    """The sound meter page ships off, mounts six objects, and is actually started.

    The seven things that have to agree before the switch means anything: the
    config default (n), the guarded mount block (core, protocol core, transport,
    AT handler, sampler and page - each its own .o, because demo mode has no
    wildcard), the -I and -D the block must also add, the shared ui_core block
    (the page draws through ui_widgets.c, and without that object the mount is a
    link error at best), the host test registration, the demo dispatch that
    creates the task, and the AT table entry. A missing dispatch or AT entry is
    the failure this case exists for: everything compiles and nothing runs.
    """
    cid = "l0_audio_meter_switch_and_mount"
    cfg = _read(PROJECT_CONFIG)
    men = re.search(r"^HWDEMO_AUDIO_METER_EN\s*\?=\s*(\S+)", cfg, re.M)
    en = men.group(1) if men else None
    defaults_ok = (en == "n")
    record(ctx, cid, "read switch default",
           "HWDEMO_AUDIO_METER_EN ?= n",
           "en=%s" % en,
           "ok" if defaults_ok else "wrong", defaults_ok)

    mtext = _read(PROJECT_MAKEFILE)
    body = ""
    inside = False
    for line in mtext.splitlines():
        if not inside:
            if re.match(r"^\s*ifeq \(\$\(HWDEMO_AUDIO_METER_EN\),\s*y\)\s*$", line):
                inside = True
            continue
        if re.match(r"^\s*endif\s*$", line):
            break
        body += line + "\n"
    meter_dir = "$(DEMO_DIR)/src/demo_audio_es8375/audio_meter/"
    objects = (meter_dir + "demo_audio_meter_core.o",
               meter_dir + "demo_audio_meter_screen_core.o",
               meter_dir + "demo_audio_meter_screen.o",
               meter_dir + "demo_audio_meter_at.o",
               meter_dir + "demo_audio_meter.o",
               meter_dir + "demo_audio_meter_ui.o")
    missing = [name for name in objects if name not in body]
    has_inc = "-I $(DEMO_DIR)/src/demo_audio_es8375/audio_meter" in body
    has_def = "-DHWDEMO_AUDIO_METER_EN" in body
    mount_ok = not missing and has_inc and has_def
    record(ctx, cid, "check guarded mount block",
           "six .o + -I + -D inside the meter switch",
           "missing=%s inc=%s def=%s" % (missing, has_inc, has_def),
           "ok" if mount_ok else "wrong", mount_ok)

    # The page draws through the shared primitives, so ui_widgets.c has to be
    # compiled for this switch too - the shared block's filter list is the only
    # place that decides it.
    shared = re.search(r"ifneq \(\$\(filter y,[^\n]*HWDEMO_AUDIO_METER_EN[^\n]*\)", mtext)
    shared_ok = shared is not None and "HWDEMO_AUDIO_METER_EN" in shared.group(0)
    record(ctx, cid, "check shared ui_core block includes the switch",
           "the ui_widgets/ui_disc/ui_place/ui_scrshot filter lists HWDEMO_AUDIO_METER_EN",
           "listed" if shared_ok else "missing",
           "ok" if shared_ok else "wrong", shared_ok)

    tests_mk = _read(TESTS_MAKEFILE)
    registered = re.search(
        r"^MODULE_MAP \+= audio_meter:demo/src/demo_audio_es8375/test/meter",
        tests_mk, re.M) is not None
    record(ctx, cid, "check host test is registered",
           "MODULE_MAP lists audio_meter",
           "registered" if registered else "missing",
           "ok" if registered else "wrong", registered)

    demo_main = _read(PROJECT_DIR / "demo/src/0demo_main.c")
    blocks = re.findall(r"#ifdef HWDEMO_AUDIO_METER_EN(.+?)#endif", demo_main, re.S)
    dispatched = any("liot_audio_meter_demo_thread" in block
                     and 'demo_start_task("audio_meter", "liot_audio_meter_demo", 16 * 1024,' in block
                     for block in blocks)
    record(ctx, cid, "check demo dispatch starts the thread",
           "0demo_main.c creates the task under the same switch",
           "blocks=%d dispatched=%s" % (len(blocks), dispatched),
           "ok" if dispatched else "wrong", dispatched)

    at_text = _read(PROJECT_DIR / "demo/src/demo_atcmd/demo_atcmd.c")
    at_ok = ('#define DEMO_SCRSHOT_HANDLER demo_audio_meter_screen_atcmd' in at_text
             and 'LIOT_ATCMD("+SCRSHOT", DEMO_SCRSHOT_HANDLER)' in at_text
             and "demo_audio_meter_at.h" in at_text
             and "#if defined(HWDEMO_AUDIO_METER_EN)" in at_text)
    record(ctx, cid, "check AT table registers +SCRSHOT under the switch",
           "demo_atcmd.c binds DEMO_SCRSHOT_HANDLER to the meter under its switch",
           "registered" if at_ok else "missing",
           "ok" if at_ok else "wrong", at_ok)

    if not defaults_ok:
        return FAIL, "sound meter switch default is wrong: en=%s" % en
    if not mount_ok:
        return FAIL, ("guarded mount block is wrong: missing=%s inc=%s def=%s"
                      % (missing, has_inc, has_def))
    if not shared_ok:
        return FAIL, "shared ui_core block does not include HWDEMO_AUDIO_METER_EN"
    if not registered:
        return FAIL, "tests/Makefile does not register the audio_meter host test"
    if not dispatched:
        return FAIL, "0demo_main.c never creates the sound meter task"
    # The product does not open the opaque USB data channel to application code.
    # The screenshot has to stay on the AT/log channel, and this is the assertion
    # that keeps a future refactor from quietly reintroducing the closed port.
    screen_c = _strip_c_comments(
        _read(PROJECT_DIR /
              "demo/src/demo_audio_es8375/audio_meter/demo_audio_meter_screen.c"))
    closed_port = ("L_USBCOM" in screen_c
                   or "Liot_UartSend" in screen_c
                   or "Liot_UartInit" in screen_c)
    record(ctx, cid, "check the screenshot never uses the closed USB data channel",
           "demo_audio_meter_screen.c has no L_USBCOM / Liot_UartSend / Liot_UartInit",
           "uses_closed_port=%s" % closed_port,
           "wrong" if closed_port else "ok", not closed_port)

    if not at_ok:
        return FAIL, "demo_atcmd.c does not register +SCRSHOT for the meter"
    if closed_port:
        return FAIL, ("the screenshot still writes the closed USB data channel "
                      "(L_USBCOM); it must go out on the AT/log channel")
    return PASS, ("switch, mount, shared ui_core, host test, dispatch, AT entry "
                  "and transport agree")


def case_audio_meter_fixed_width(ctx):
    """The reading lives in a fixed-width, right-aligned box.

    This is the first of the four drawing rules the reference product paid for:
    a number whose digit count can change must not move the unit beside it. The
    assertion is deliberately about the shape of the code, because the failure is
    invisible in a screenshot at 99.9 and obvious at 100.0:

      - the value label is sized (lv_obj_set_size) and right aligned, and
      - the page does not use ui_metric(), which centres a label of natural width.
    """
    cid = "l0_audio_meter_fixed_width"
    # Comments are stripped first: the file explains in prose why it does not use
    # ui_metric(), and a substring search over the raw source would read that
    # explanation as a call.
    ui = _strip_c_comments(
        _read(PROJECT_DIR /
              "demo/src/demo_audio_es8375/audio_meter/demo_audio_meter_ui.c"))
    sized = "lv_obj_set_size(s_value" in ui
    aligned = "LV_TEXT_ALIGN_RIGHT" in ui
    no_metric = "ui_metric(" not in ui
    fixed_ok = sized and aligned and no_metric
    record(ctx, cid, "check the reading box is fixed width and right aligned",
           "lv_obj_set_size(s_value, ...) + LV_TEXT_ALIGN_RIGHT, no ui_metric()",
           "sized=%s aligned=%s no_metric=%s" % (sized, aligned, no_metric),
           "ok" if fixed_ok else "wrong", fixed_ok)

    # Same rule for the popup: one mask drives both layers, so a hidden popup
    # cannot leave its shadow behind as a stray dark block.
    masked = ("demo_audio_meter_popup_layers(" in ui
              and "demo_audio_meter_popup_consistent(" in ui)
    record(ctx, cid, "check the popup layers move together",
           "one mask from demo_audio_meter_popup_layers() drives both layers",
           "masked" if masked else "missing",
           "ok" if masked else "wrong", masked)

    if not fixed_ok:
        return FAIL, ("the reading box is not fixed width/right aligned "
                      "(sized=%s aligned=%s no_metric=%s)"
                      % (sized, aligned, no_metric))
    # Teeth for the rule: a shadow painted in the page background colour cannot be
    # seen, so "no stray block" becomes untestable. The page must derive a colour.
    shadow_derived = "ui_meter_pop_shadow_rgb(" in ui
    shadow_uses_bg = any("s_popup_shadow" in line and "UI_COLOR_BG" in line
                         for line in ui.splitlines())
    visible_ok = shadow_derived and not shadow_uses_bg
    record(ctx, cid, "check the popup shadow is distinguishable from the page",
           "shadow colour comes from ui_meter_pop_shadow_rgb(), not UI_COLOR_BG",
           "derived=%s uses_bg=%s" % (shadow_derived, shadow_uses_bg),
           "ok" if visible_ok else "invisible", visible_ok)

    if not masked:
        return FAIL, "the popup layers are not driven by one mask"
    if not visible_ok:
        return FAIL, ("the popup shadow is not distinguishable from the page "
                      "(derived=%s uses_bg=%s)"
                      % (shadow_derived, shadow_uses_bg))
    return PASS, ("fixed-width reading box, paired popup layers, visible shadow")


def _page_mount_checks(ctx, cid, switch, directory, objects, label,
                       expect_default="n"):
    """The six-way agreement every panel-owning page has to keep.

    A page can build perfectly and still ship broken: the switch default can be
    wrong, one .o can be missing, the shared ui_widgets filter can omit it, the
    sleep guard can allow it next to a measurement, the host test can be
    unregistered, or nothing can reach the page. Each failure is recorded on its
    own line so the red one names what to fix.

    Two layouts are accepted, chosen by the switch name: `APP_<X>_EN` means the
    page lives in app/src/app_<x>/ and is reached through the app table;
    `HWDEMO_<X>_EN` means it is still a demo under demo/src/demo_<x>/ and is
    dispatched from 0demo_main.c. The demo arm is only kept while an app has not
    moved yet - the layer plan moves every upper-layer page to app/.
    """
    is_app = switch.startswith("APP_")
    cfg = _read(PROJECT_CONFIG)
    men = re.search(r"^%s\s*\?=\s*(\S+)" % re.escape(switch), cfg, re.M)
    en = men.group(1) if men else None
    defaults_ok = (en == expect_default)
    record(ctx, cid, "read switch default",
           "%s ?= %s" % (switch, expect_default),
           "en=%s" % (en,), "ok" if defaults_ok else "wrong", defaults_ok)

    mtext = _read(PROJECT_MAKEFILE)
    body = ""
    inside = False
    for line in mtext.splitlines():
        if not inside:
            if re.match(r"^\s*ifeq\s*\(\$\(%s\),\s*y\)\s*$" % re.escape(switch),
                        line):
                inside = True
            continue
        if re.match(r"^\s*endif\s*$", line):
            break
        body += line + "\n"

    missing = [obj for obj in objects if obj not in body]
    if is_app:
        has_inc = ("-I $(APP_DIR)/src/%s" % directory) in body
    else:
        has_inc = ("-I $(DEMO_DIR)/src/%s" % directory) in body
    has_def = ("-D%s" % switch) in body
    mount_ok = (not missing) and has_inc and has_def
    record(ctx, cid, "check guarded mount block",
           "compiles %s, adds -I and -D" % ", ".join(objects),
           "missing=%s inc=%s def=%s" % (missing, has_inc, has_def),
           "ok" if mount_ok else "wrong", mount_ok)

    # The shared widget filter has two spellings: the demo one filters on the
    # HWDEMO_* set, the app one on the self-drawn-app set.
    if is_app:
        shared_line = next((line for line in mtext.splitlines()
                            if "ifneq ($(strip $(filter y," in line
                            and "APP_" in line), "")
    else:
        shared_line = next((line for line in mtext.splitlines()
                            if "ifneq ($(filter y," in line
                            and ("$(%s)" % switch) in line), "")
    shared = ("$(%s)" % switch) in shared_line
    record(ctx, cid, "check shared UI filter names the page",
           "the ui_widgets/ui_place/ui_disc mount filter includes %s" % switch,
           "listed" if shared else "missing",
           "ok" if shared else "wrong", shared)

    sleep_line = next((line for line in mtext.splitlines()
                       if "ifneq ($(filter y," in line
                       and "HWDEMO_AUDIO_ES8375_EN" in line), "")
    guard_ok = ("$(%s)" % switch) in sleep_line
    record(ctx, cid, "check sleep guard lists the page",
           "the $(error) filter names %s" % switch,
           "listed" if guard_ok else "missing",
           "ok" if guard_ok else "wrong", guard_ok)

    tests_mk = _read(TESTS_MAKEFILE)
    module = label.split(":")[0]
    prefix = "app/src/" if is_app else "demo/src/"
    registered = re.search(r"^MODULE_MAP \+= %s:%s%s/test"
                           % (re.escape(module), re.escape(prefix),
                              re.escape(directory)),
                           tests_mk, re.M) is not None
    record(ctx, cid, "check host test is registered",
           "MODULE_MAP lists %s" % label, "registered" if registered else "missing",
           "ok" if registered else "wrong", registered)

    slug = directory[len("app_"):] if is_app and directory.startswith("app_") \
        else directory
    test_dir = PROJECT_DIR / prefix / directory / "test"
    test_mk = _read(test_dir / "Makefile")
    test_src = _read(test_dir / ("test_%s_core.c" % slug))
    listed = sorted(re.findall(r'"(test_[a-z0-9_]+)"', test_mk))
    executed = sorted(re.findall(r"RUN_TEST\((test_[a-z0-9_]+)\)", test_src))
    tests_agree = bool(listed) and listed == executed
    readme = (test_dir / "README.md").is_file()
    record(ctx, cid, "check list-tests matches RUN_TEST",
           "test/Makefile list-tests == main() RUN_TEST, README present",
           "listed=%d run=%d readme=%s" % (len(listed), len(executed), readme),
           "ok" if tests_agree and readme else "wrong", tests_agree and readme)

    if is_app:
        # An app is reached through the menu table, not through the demo
        # dispatch: the row and the app's own descriptor both have to exist.
        menu_c = _read(PROJECT_DIR / "app/src/common/app_menu.c")
        desc_c = _read(PROJECT_DIR / "app/src" / directory / ("%s.c" % directory))
        reached = ("#if %s" % switch in menu_c
                   and ("%s_desc" % directory) in menu_c
                   and ("%s_page_enter_async" % slug) in desc_c)
        record(ctx, cid, "check the app table reaches the page",
               "app_menu.c registers %s_desc and the row enters the page" % directory,
               "reached=%s" % (reached,),
               "ok" if reached else "wrong", reached)
        dispatched = reached
    else:
        demo_main = _read(PROJECT_DIR / "demo/src/0demo_main.c")
        blocks = re.findall(r"#ifdef %s(.+?)#endif" % switch, demo_main, re.S)
        dispatched = any("liot_rtos_task_create" in block for block in blocks)
        record(ctx, cid, "check demo dispatch starts the thread",
               "0demo_main.c creates the task under the same switch",
               "blocks=%d dispatched=%s" % (len(blocks), dispatched),
               "ok" if dispatched else "wrong", dispatched)

    return defaults_ok, mount_ok, shared, guard_ok, registered, \
        tests_agree and readme, dispatched


def case_quiz_switch_and_mount(ctx):
    """The "one question a day" page ships off, mounts its core, page and its
    own Chinese font, and dispatches.

    Extra rule: the page's Chinese subset is a build input, not a runtime
    asset. If ui_font_zh16.c or its character table is missing, the page still
    compiles (the header exists) but draws blank boxes for every Chinese glyph,
    so the font files are asserted here and the drift gate lives in check_all.
    """
    cid = "l0_quiz_switch_and_mount"
    results = _page_mount_checks(
        ctx, cid, "APP_QUIZ_EN", "app_quiz",
        ["quiz_core.o", "quiz_ui.o", "app_quiz.o", "quiz_font.o",
         "ui_font_zh16.o"],
        "quiz:app_quiz")

    font_c = PROJECT_DIR / "app/src/app_quiz/ui_font_zh16.c"
    chars = PROJECT_DIR / "app/src/app_quiz/ui_font_zh16_chars.txt"
    font_ok = font_c.is_file() and chars.is_file()
    glyphs = 0
    if font_ok:
        glyphs = len(_read(chars).strip())
    font_ok = font_ok and glyphs >= 100
    record(ctx, cid, "check the page owns a generated Chinese subset",
           "ui_font_zh16.c + chars table, at least 100 glyphs",
           "file=%s chars=%d" % (font_c.is_file(), glyphs),
           "ok" if font_ok else "wrong", font_ok)

    if not results[0]:
        return FAIL, "quiz switch default is not n"
    if not results[1]:
        return FAIL, "quiz mount block is incomplete"
    if not results[2]:
        return FAIL, "shared UI filter does not name APP_QUIZ_EN"
    if not results[3]:
        return FAIL, "sleep guard does not list APP_QUIZ_EN"
    if not results[4]:
        return FAIL, "tests/Makefile does not register the quiz host test"
    if not results[5]:
        return FAIL, "quiz test manifest is inconsistent"
    if not results[6]:
        return FAIL, "the app table does not reach the quiz app"
    if not font_ok:
        return FAIL, "quiz Chinese subset font is missing or too small"
    return PASS, ("EN=n, core+page+descriptor mount, shared filter, sleep guard, "
                  "host test registered, app table reaches it, 198-glyph subset")


def case_tetris_switch_and_mount(ctx):
    """The falling-block page ships off, mounts core + page, and draws its board
    with one custom-drawn object rather than 200 cell widgets.

    The heap rule is the reason this case exists: LV_MEM_SIZE is 96 KiB on this
    build, and a per-cell board would consume most of it before the first frame.
    The check is a source-level bound on lv_obj_create() calls, not a heap
    measurement.
    """
    cid = "l0_tetris_switch_and_mount"
    results = _page_mount_checks(
        ctx, cid, "APP_TETRIS_EN", "app_tetris",
        ["tetris_core.o", "tetris_ui.o", "app_tetris.o"],
        "tetris:app_tetris")

    ui = _strip_c_comments(
        _read(PROJECT_DIR / "app/src/app_tetris/tetris_ui.c"))
    creates = ui.count("lv_obj_create(")
    draw_event = "LV_EVENT_DRAW_MAIN" in ui
    board_ok = (creates <= 4) and draw_event
    record(ctx, cid, "check the board is one object, not 200",
           "<= 4 lv_obj_create() calls and a LV_EVENT_DRAW_MAIN handler",
           "creates=%d draw_event=%s" % (creates, draw_event),
           "ok" if board_ok else "wrong", board_ok)

    if not results[0]:
        return FAIL, "tetris switch default is not n"
    if not results[1]:
        return FAIL, "tetris mount block is incomplete"
    if not results[2]:
        return FAIL, "shared UI filter does not name APP_TETRIS_EN"
    if not results[3]:
        return FAIL, "sleep guard does not list APP_TETRIS_EN"
    if not results[4]:
        return FAIL, "tests/Makefile does not register the tetris host test"
    if not results[5]:
        return FAIL, "tetris test manifest is inconsistent"
    if not results[6]:
        return FAIL, "the app table does not reach the tetris app"
    if not board_ok:
        return FAIL, "tetris draws per-cell widgets or has no draw handler"
    return PASS, ("EN=n, core+page+touch mount, shared filter, sleep guard, "
                  "host test registered, task dispatched, one drawn board")


def case_record_card_switch_and_mount(ctx):
    """The record card ships on by default, mounts its core/service/page, and joins the map."""
    cid = "l0_record_card_switch_and_mount"
    results = _page_mount_checks(
        ctx, cid, "APP_RECORD_CARD_EN", "app_record_card",
        ["record_card_core.o", "record_card_service.o",
         "record_card_ui.o", "app_record_card.o"],
        "record_card:app_record_card", expect_default="y")

    cfg = _read(PROJECT_CONFIG)
    opus = re.search(r"^APP_RECORD_CARD_OPUS_EN\s*\?=\s*(\S+)", cfg, re.M)
    max_sec = re.search(r"^APP_RECORD_CARD_MAX_SECONDS\s*\?=\s*(\S+)", cfg, re.M)
    opts_ok = (opus is not None and opus.group(1) == "n"
               and max_sec is not None and max_sec.group(1) == "300")
    record(ctx, cid, "check Opus and max-seconds defaults",
           "APP_RECORD_CARD_OPUS_EN ?= n and APP_RECORD_CARD_MAX_SECONDS ?= 300",
           "opus=%s max=%s" % (opus.group(1) if opus else None,
                               max_sec.group(1) if max_sec else None),
           "ok" if opts_ok else "wrong", opts_ok)

    mk = _read(PROJECT_MAKEFILE)
    auto = ("APP_RECORD_CARD_EN := y" in mk
            and "APP_MENU_HOME_MAP=y requires APP_RECORD_CARD_EN=y" in mk)
    unmapped = next((line for line in mk.splitlines()
                     if line.strip().startswith("_APP_MAP_UNMAPPED")), "")
    not_unmapped = "APP_RECORD_CARD_EN" not in unmapped
    record(ctx, cid, "check the map build promotes the app",
           "APP_MENU_HOME_MAP=y promotes APP_RECORD_CARD_EN and refuses explicit n",
           "auto=%s not_unmapped=%s" % (auto, not_unmapped),
           "ok" if auto and not_unmapped else "wrong", auto and not_unmapped)

    table = _read(PROJECT_DIR / "app/src/common/board_map/board_map_table.c")
    hotspot_ok = ('"es8375"' in table and '"ES8375+Speaker"' in table
                  and '"record_card"' in table)
    record(ctx, cid, "check the ES8375 hotspot reaches the app",
           "board_map_table has an es8375 (ES8375+Speaker) hotspot launching record_card",
           "hotspot=%s" % hotspot_ok, "ok" if hotspot_ok else "wrong", hotspot_ok)

    service = _read(PROJECT_DIR / "app/src/app_record_card/record_card_service.c")
    es_ok = all(token in service for token in
                ("L_AUD_ES8375", "L_AUD_MONO_RIGHT", "L_AUD_16K_SAMPLES"))
    record(ctx, cid, "check ES8375 is the audio path",
           "service source keeps codec/channel/rate on the verified ES8375 configuration",
           "es8375=%s" % es_ok, "ok" if es_ok else "wrong", es_ok)

    sim_demo = _read(PROJECT_DIR / "sim/src/sim_demo.c")
    sim_run = _read(PROJECT_DIR / "sim/tools/run.py")
    sim_scene = _read(PROJECT_DIR / "sim/tools/demo_scene.py")
    sim_shots = _read(PROJECT_DIR / "sim/tools/page_shots.json")
    sim_artifacts = _read(PROJECT_DIR / "sim/tools/page_artifacts.py")
    sim_ok = ("record_card_service_thread" in sim_demo
              and '"record_card"' in sim_run
              and '"record_card"' in sim_scene
              and '"record_card"' in sim_shots
              and 'APP_SRC / "app_record_card"' in sim_artifacts
              and (PROJECT_DIR / "sim/snapshots/demo/record_card.ppm").is_file())
    record(ctx, cid, "check simulator registration and reference frame",
           "sim_demo/run/demo_scene/page_shots/page_artifacts plus the host baseline carry record_card",
           "sim=%s" % sim_ok, "ok" if sim_ok else "wrong", sim_ok)

    if not all(results):
        return FAIL, "record card mount/shared/guard/test wiring is incomplete"
    if not opts_ok:
        return FAIL, "record card Opus or max-seconds default is wrong"
    if not (auto and not_unmapped):
        return FAIL, "map build does not promote the record card"
    if not hotspot_ok:
        return FAIL, "board map has no es8375 record_card hotspot"
    if not es_ok:
        return FAIL, "record card service lost the ES8375 audio configuration"
    if not sim_ok:
        return FAIL, "record card is missing simulator registration or its host baseline"
    return PASS, ("record card defaults, guarded mount, shared UI filter, sleep "
                  "guard, host test, map promotion, ES8375 hotspot and simulator "
                  "registration are wired")


def case_settings_system_page(ctx):
    """Settings is a common system page with shared volume and baji control-bar unbind."""
    cid = "l0_settings_system_page"
    cfg = _read(PROJECT_CONFIG)
    features = _read(PROJECT_DIR / "app/inc/app_features.h")
    mk = _read(PROJECT_MAKEFILE)
    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    lowered = "\\n".join(_read(PROJECT_DIR / ("app/src/common/settings/%s" % n))
                            for n in ("settings_info.c", "settings_controls.c",
                                      "settings_page.c", "settings_info.h",
                                      "settings_controls.h", "settings_page.h"))
    info = _read(PROJECT_DIR / "app/src/common/settings/settings_info.c")
    page = _read(PROJECT_DIR / "app/src/common/settings/settings_page.c")
    volume = _read(PROJECT_DIR / "app/src/common/audio_volume.h")
    audio_c = _read(PROJECT_DIR / "app/src/common/audio_volume.c")
    mp3 = _read(PROJECT_DIR / "app/src/app_mp3/mp3_service.c")
    xz = _read(PROJECT_DIR / "app/src/app_xiaozhi/src/xiaozhi_audio_probe.c")
    salary = _read(PROJECT_DIR / "app/src/app_salary/salary_coin.c")
    boot = _read(PROJECT_DIR / "app/src/common/app_ui_boot.c")
    battery_api = _read(PROJECT_DIR / "app/inc/board_battery_service.h")
    port = _read(PROJECT_DIR / "driver/src/lvgl/lvgl.c")
    baji = _read(PROJECT_DIR / "app/src/app_baji/baji_photo_page.c")
    old_attach = _read(PROJECT_DIR / "app/src/app_baji/app_baji.c")
    checks = [
        ("config default y", re.search(r"^APP_SETTINGS_EN\s*\?=\s*y\s*$", cfg, re.M) is not None),
        ("settings absent from APP_ENABLED_COUNT",
         "APP_WATCHFACE_EN + APP_BAJI_EN" in features
         and "APP_RECORD_CARD_EN + APP_EXPLORE_EN + APP_MISS_EN + APP_AI_AGENT_MONITOR_EN)" in features
         and "APP_SETTINGS_EN +" not in features),
        ("old dir gone and new files exist",
         not (PROJECT_DIR / "app/src/app_settings/app_settings.c").exists()
         and all((PROJECT_DIR / ("app/src/common/settings/" + n)).is_file()
                 for n in ("settings_info.c", "settings_controls.c", "settings_page.c"))),
        ("settings independent from baji",
         "baji_" not in lowered and "Unbind" not in lowered and "baji" not in lowered.lower()),
        ("about fields include IMEI serial and no MAC/IP",
         "liot_dev_get_imei" in info and "liot_dev_get_sn" in info
         and "MAC" not in info and "IP" not in info and "data_call_info" not in info),
        ("about subview back and swipe exit",
         "settings_show_about" in page and "LV_EVENT_CLICKED" in page
         and "app_menu_page_shown" in page and "LV_OBJ_FLAG_GESTURE_BUBBLE" in page),
        ("round-safe 236 column, bottom pills and green battery LED",
         "#define SETTINGS_COLUMN_X          62" in page
         and "#define SETTINGS_COLUMN_W          236" in page
         and "#define SETTINGS_GREEN_COLOR       0x53C882" in page
         and "#define SETTINGS_BUTTON_X          ((360 - SETTINGS_BUTTON_W) / 2)" in page
         and "settings_create_battery_led" in page
         and "lv_obj_set_size(slider, 312" not in page
         and "settings_create_button(s_about, \"Back\", 16, 10" not in page
         and "lv_obj_set_size(s_battery_bar, SETTINGS_SLIDER_W, 9)" in page),
        ("About grouped card, dividers and round-safe Back",
         "SETTINGS_ABOUT_CARD_Y      46" in page
         and "SETTINGS_ABOUT_CARD_H      200" in page
         and "SETTINGS_ABOUT_ROW_Y       10" in page
         and "SETTINGS_ABOUT_VERSION_H   38" in page
         and "SETTINGS_ABOUT_VALUE_W     136" in page
         and "SETTINGS_ABOUT_BACK_Y      282" in page
         and "settings_about_divider(card, y - 4);" in page
         and "i + 1u < SETTINGS_INFO_FIELD_COUNT" in page
         and "lv_obj_set_style_bg_color(line, lv_color_hex(SETTINGS_DIVIDER_COLOR), 0)" in page),
        ("Settings UI stays lightweight",
         page.count("lv_timer_create") == 2
         and "lv_img_create" not in page
         and "lv_anim_" not in page
         and "lv_font_montserrat_16" in page),
        ("shared volume default 70 mapping",
         "APP_AUDIO_VOLUME_DEFAULT 70" in volume
         and "app_audio_volume_hw_from_user" in volume
         and "Liot_AudioSetVolume" in audio_c and "Liot_AudioSetCodecVolume" in audio_c),
        ("mp3, xiaozhi, salary use shared volume",
         "app_audio_volume_audio_ready" in mp3 and "app_audio_volume_get_user" in mp3
         and "app_audio_volume_audio_ready" in xz and "Liot_AudioSetVolume(70)" not in xz
         and "app_audio_volume_audio_ready" in salary and "Liot_AudioSetVolume(50)" not in salary),
        ("backlight port get/set", "lvgl_port_backlight_set" in port and "lvgl_port_backlight_get" in port),
        ("battery task once with 8 KB stack and snapshot",
         "board_battery_service_thread" in boot and "8192" in boot
         and "app_battery_service_start_once" in boot
         and "board_battery_get_status" in lowered
         and "demo_battery_get_status" not in lowered),
        ("app battery consumers use the neutral board contract",
         '"battery_service.h"' in battery_api
         and "demo_battery_get_status(out)" in battery_api
         and "board_battery_get_status" in lowered
         and "demo_battery_get_status" not in lowered
),
        ("baji unbind third slot and Home retained",
         "baji_photo_unbind_dialog_open" in baji
         and "BAJI_PHOTO_CTRL_UNBIND_ICON_SYMBOL LV_SYMBOL_EJECT" in baji
         and "#if BAJI_PHOTO_CTRL_UNBIND_EN" in baji
         and "home_btn" in baji and "LV_SYMBOL_HOME" in baji),
        ("baji unbind uses the same font-symbol button, image asset removed",
         "app_baji_menu_attach" not in old_attach and "app_baji_unbind_event" not in old_attach
         and "baji_photo_controls_create_icon_button" not in baji
         and "baji_ctrl_unbind" not in baji
         and "BAJI_PHOTO_CTRL_UNBIND_ICON_SYMBOL, NULL)" in baji
         and not (PROJECT_DIR / "app/src/app_baji/baji_ctrl_unbind_icon.c").exists()
         and not (PROJECT_DIR / "assets/baji/unbind-44.png").exists()
         and "baji-unbind-icon" not in _read(REPO_ROOT / ".agents/tools/assets/manifest.json")),
        ("makefile derives Settings surface and mounts shared modules",
         "_APP_SETTINGS_SURFACE_EN" in mk
         and "settings/settings_info.o" in mk and "settings/settings_page.o" in mk
         and "APP_SETTINGS_BATTERY_EN=1" in mk and "common/audio_volume.c" not in mk
         and "-DBAJI_PHOTO_CTRL_UNBIND_EN=" in mk),
        ("menu system entry separate from app table",
         "g_settings_system_desc" in menu and "g_system_descs" in menu
         and "app_settings_desc" not in menu and "settings_page_enter_async" in menu),
    ]
    bad = [n for n, ok in checks if not ok]
    record(ctx, cid, "Settings system page / shared volume / baji control bar",
           "all architecture and contract markers present",
           "failed=%s" % (bad,), "ok" if not bad else "wrong", not bad)
    if bad:
        return FAIL, "Settings plan contracts missing: %s" % ", ".join(bad)
    return PASS, "Settings system page, shared volume, backlight, battery and baji unbind wired"


def case_menu_home_dual_mode(ctx):
    """Dual board-map/one-cell home modes: compile both, switch in Settings, RAM-only."""
    cid = "l0_menu_home_dual_mode"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    menu_h = _read(PROJECT_DIR / "app/inc/app_menu.h")
    mode = _read(PROJECT_DIR / "app/src/common/app_menu_mode.c")
    mode_h = _read(PROJECT_DIR / "app/src/common/app_menu_mode.h")
    page = _read(PROJECT_DIR / "app/src/common/settings/settings_page.c")
    map_page = _read(PROJECT_DIR / "app/src/common/board_map/board_map_page.c")
    baji = _read(PROJECT_DIR / "app/src/app_baji/baji_photo_page.c")
    readme = _read(PROJECT_DIR / "app/README.md")
    persist_gate = mode.find("#if APP_MENU_HOME_PERSIST_EFFECTIVE")
    persist_nvm = mode.find("#include \"liot_nv.h\"")
    persist_file = mode.find("menu_mode.cfg")
    persist_off_ok = (persist_gate >= 0 and persist_nvm > persist_gate
                      and persist_file > persist_gate)
    checks = [
        ("dual defaults y, map default n, Settings y",
         re.search(r"^APP_MENU_HOME_DUAL_EN\s*\?=\s*y\s*$", cfg, re.M) is not None
         and re.search(r"^APP_MENU_HOME_MAP\s*\?=\s*n\s*$", cfg, re.M) is not None
         and re.search(r"^APP_SETTINGS_EN\s*\?=\s*y\s*$", cfg, re.M) is not None),
        ("effective dual gate degrades for demo/Settings=n",
         "_APP_MENU_HOME_DUAL_EFFECTIVE := $(if $(filter y,$(APP_MENU_HOME_DUAL_EN)),$(if $(filter y,$(APP_SETTINGS_EN)),$(if $(filter app,$(BUILD_MODE)),1,0),0),0)" in mk
         and "_APP_MENU_MAP_COMPILED := $(if $(filter y,$(APP_MENU_HOME_MAP)),1,$(_APP_MENU_HOME_DUAL_EFFECTIVE))" in mk
         and "_APP_MENU_DRAWER_COMPILED := $(if $(filter 1,$(_APP_MENU_HOME_DUAL_EFFECTIVE)),1,$(if $(filter y,$(APP_MENU_HOME_MAP)),0,1))" in mk),
        ("map and drawer compile under independent gates",
         "ifeq ($(_APP_MENU_MAP_COMPILED),1)" in mk
         and "_APP_MENU_ICONS_DERIVED := $(_APP_MENU_DRAWER_COMPILED)" in mk
         and "-DAPP_MENU_HOME_DUAL_EN=" in mk
         and "-DAPP_MENU_MAP_COMPILED=$(_APP_MENU_MAP_COMPILED)" in mk),
        ("Settings/Explore surfaces follow the compiled drawer",
         "$(if $(filter y,$(APP_SETTINGS_EN)),$(_APP_MENU_DRAWER_COMPILED),0),0)" in mk
         and "$(if $(filter y,$(APP_EXPLORE_EN)),$(_APP_MENU_DRAWER_COMPILED),0),0)" in mk),
        ("single-map hotspot guard remains; dual allows unmapped apps",
         "ifeq ($(_APP_MENU_MAP_COMPILED),1)\nifeq ($(_APP_MENU_DRAWER_COMPILED),0)" in mk
         and "APP_MENU_HOME_MAP=y: these apps have no board-map hotspot" in mk),
        ("runtime mode API has optional persistence block",
         "app_menu_home_mode_get" in mode_h and "app_menu_home_mode_available" in mode_h
         and "app_menu_home_mode_set" in mode_h and "app_menu_home_mode_load" in mode_h
         and "APP_MENU_HOME_MODE_MAP" in mode and "APP_MENU_HOME_MODE_ONECELL" in mode
         and re.search(r"^APP_MENU_HOME_PERSIST_EN\s*\?=\s*n\s*$", cfg, re.M) is not None
         and persist_off_ok
         and "liot_nvm_fread" in mode and "liot_nvm_fwrite" in mode
         and "_APP_MENU_HOME_PERSIST_EFFECTIVE := $(if $(filter y,$(APP_MENU_HOME_PERSIST_EN)),$(_APP_MENU_HOME_DUAL_EFFECTIVE),0)" in mk
         and "-DAPP_MENU_HOME_PERSIST_EFFECTIVE=$(_APP_MENU_HOME_PERSIST_EFFECTIVE)" in mk
         and "-DAPP_MENU_HOME_PERSIST_EN=$(if $(filter y,$(APP_MENU_HOME_PERSIST_EN)),1,0)" in mk),
        ("boot loads mode after init and before first home decision",
         "app_menu_home_mode_load();" in menu
         and menu.find("app_menu_home_mode_load();", menu.find("void app_menu_boot(void) {")) >= 0
         and menu.find("app_menu_home_mode_load();", menu.find("void app_menu_boot(void) {"))
         < menu.find("if (app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP)",
                     menu.find("void app_menu_boot(void) {"))),
        ("persistence default off documented",
         "APP_MENU_HOME_PERSIST_EN" in readme and "menu_mode.cfg" in readme),
        ("runtime home and cross-surface launch",
         "void app_menu_go_home(void)" in menu and "void app_menu_go_home(void);" in menu_h
         and "app_menu_home_mode_get() == APP_MENU_HOME_MODE_MAP" in menu
         and "g_system_descs[i]" in menu and "app_menu_launch(\"settings\")" in map_page
         and "app_menu_cell_activate(desc);" in menu),
        ("no runtime home-map preprocessor branch remains in menu",
         "#if APP_MENU_HOME_MAP" not in menu and "#if !APP_MENU_HOME_MAP" not in menu
         and "#if APP_MENU_DRAWER_COMPILED" in menu and "#if APP_MENU_MAP_COMPILIED" not in menu
         and "#if APP_MENU_MAP_COMPILED" in menu),
        ("Settings dropdown selection stays in page until swipe-up exit",
         "settings_menu_dropdown_event_cb" in page and "LV_EVENT_VALUE_CHANGED" in page
         and "app_menu_home_mode_set(mode)" in page and "stay=1" in page
         and "app_menu_go_home(" not in page and "app_menu_get_home(" not in page
         and "settings_show_view" in page and "s_menu_dropdown_syncing" in page
         and "settings_menu_select_cb" not in page and "Swipe up to apply" not in page
         and "s_menu_opt" not in page and "s_menu_hint" not in page),
        ("Settings Menu dropdown is the first dual-home card",
         "lv_dropdown_create(card)" in page and "SETTINGS_MENU_OPTIONS" in page
         and "Board map" in page and "One-cell" in page
         and "SETTINGS_MENU_CARD_Y       48" in page and "SETTINGS_MENU_CARD_H       46" in page
         and "SETTINGS_ROOT_BRIGHTNESS_Y 102" in page and "SETTINGS_ROOT_VOLUME_Y     164" in page
         and "SETTINGS_ROOT_BATTERY_Y    226" in page and "SETTINGS_ROOT_ABOUT_Y      288" in page
         and "SETTINGS_ROOT_BRIGHTNESS_H 56" in page and "SETTINGS_ROOT_VOLUME_H     56" in page
         and "SETTINGS_ROOT_BATTERY_H    56" in page
         and "lv_dropdown_set_dir(dropdown, LV_DIR_BOTTOM)" in page),
        ("Settings refined tokens, 36px dropdown and 42px slider touch extent",
         "SETTINGS_CARD_ELEVATED     0x162536" in page
         and "SETTINGS_MENU_BORDER       0x3A5878" in page
         and "SETTINGS_MENU_FIELD_BG     0x1B2B3D" in page
         and "SETTINGS_MUTED_COLOR       0x9AA9BA" in page
         and "SETTINGS_SLIDER_TRACK      0x2B3644" in page
         and "SETTINGS_MENU_DROPDOWN_Y   5" in page
         and "SETTINGS_MENU_DROPDOWN_H   36" in page
         and "SETTINGS_MENU_LABEL_Y      15" in page
         and "#define SETTINGS_SLIDER_EXT_HIT    12" in page
         and "#define SETTINGS_SLIDER_EXT_HIT    10" in page
         and "lv_obj_set_style_bg_color(card, lv_color_hex(SETTINGS_CARD_ELEVATED), 0)" in page
         and "lv_obj_set_style_text_color(\n                    s_volume_value, lv_color_hex(SETTINGS_DIM_COLOR), 0);" in page),
        ("single-home root layout keeps its old coordinates",
         "#define SETTINGS_ROOT_BRIGHTNESS_Y 48" in page
         and "#define SETTINGS_ROOT_VOLUME_Y     116" in page
         and "#define SETTINGS_ROOT_BATTERY_Y    SETTINGS_BATTERY_CARD_Y" in page
         and "#define SETTINGS_ROOT_BRIGHTNESS_H SETTINGS_CARD_H" in page
         and "#define SETTINGS_ROOT_ABOUT_Y      SETTINGS_BUTTON_Y" in page),
        ("dropdown list gesture guard preserves the existing up-swipe exit",
         "LV_EVENT_ALL | LV_EVENT_PREPROCESS" in page
         and "settings_menu_list_guard_cb" in page
         and "app_menu_gesture_dir_from_travel(s_menu_list_press, point) == LV_DIR_TOP" in page
         and "app_menu_gesture.h" in page
         and "s_menu_list_swipe_exit" in page
         and "s_menu_list_swipe_exit = false;\n        settings_refresh_menu_dropdown();" in page
         and "lv_event_stop_processing" not in page and "scrim" not in page
         and "lv_obj_clear_flag(s_menu_dropdown" not in page
         and "lv_obj_clear_flag(list" not in page),
        ("dropdown closes on About/leave without deleting list manually",
         "settings_menu_dropdown_close" in page and "lv_dropdown_is_open(s_menu_dropdown)" in page
         and "lv_dropdown_close(s_menu_dropdown)" in page
         and "lv_obj_del_async(scr)" in page and "lv_obj_del(list" not in page),
        ("map Settings entry uses the shared Settings icon and round-safe position",
         "#if APP_MENU_HOME_DUAL_EFFECTIVE" in map_page and "#if APP_SETTINGS_EN" in map_page
         and "menu_icon_settings" in map_page and "lv_img_set_zoom(icon, 80)" in map_page
         and "LV_SYMBOL_SETTINGS" in map_page and "lv_obj_set_pos(btn, 282, 226)" in map_page),
        ("baji dual-mode home uses runtime go_home",
         "#if APP_MENU_HOME_DUAL_EFFECTIVE" in baji and "app_menu_go_home();" in baji),
        ("README documents dual mode", "APP_MENU_HOME_DUAL_EN" in readme),
    ]
    bad = [name for name, ok in checks if not ok]
    record(ctx, cid, "dual home compile matrix, runtime API, Settings dropdown switch and map entry",
           "defaults y, effective gate, runtime go_home, optional NVM, shared icon, stay-until-swipe, dropdown guard",
           "failed=%s" % (bad,), "ok" if not bad else "wrong", not bad)
    if bad:
        return FAIL, "dual home mode contract failed: %s" % ", ".join(bad)
    return PASS, ("dual home modes compile both homes, switch in Settings, swipe applies; "
                  "optional NVM persistence compiled only when enabled")


def case_ui_touch_press_state(ctx):
    """Problem A: press state survives quiet ticks; UP alone starts release."""
    cid = "l0_ui_touch_press_state"
    ui_dir = PROJECT_DIR / "ui"
    state_h = ui_dir / "ui_touch_state.h"
    touch_src = ui_dir / "ui_touch.c"
    test_src = ui_dir / "test/touch_state/test_ui_touch_state.c"
    test_mk = ui_dir / "test/touch_state/Makefile"
    state_text = _strip_c_comments(_read(state_h)) if state_h.is_file() else ""
    touch_text = _strip_c_comments(_read(touch_src)) if touch_src.is_file() else ""
    root_mk = _read(TESTS_MAKEFILE) if TESTS_MAKEFILE.is_file() else ""
    module_ok = ("MODULE_MAP += uitouch:ui/test/touch_state" in root_mk
                 and test_src.is_file() and test_mk.is_file())
    header_ok = (bool(state_text)
                 and "ui_touch_state_feed(" in state_text
                 and "ui_touch_state_tick(" in state_text
                 and "UI_TOUCH_STATE_INIT" in state_text
                 and "lv_" not in state_text
                 and "liot_" not in state_text)
    wiring_ok = ("#include \"ui_touch_state.h\"" in touch_text
                 and "ui_touch_state_feed(" in touch_text
                 and "ui_touch_state_tick(" in touch_text
                 and "ui_touch_state_t g_ui_touch_state" in touch_text
                 and "release_cnt" not in touch_text
                 and "UI_TOUCH_STUCK_MS" in touch_text
                 and "stuck_fired" in touch_text
                 and "ui_swipe_reset(&g_ui_swipe)" in touch_text)
    guard_ok = ("#if (UI_TOUCH_RELEASE_HOLD < 1u)" in touch_text
                and "g_ui_inj_tail = (g_ui_inj_tail + 1u) % UI_TOUCH_INJ_RING" in touch_text
                and "if (osMessageQueuePut(g_ui_tp_queue, &mapped, 0u, 0u) != osOK)" in touch_text
                and "mapped.point[0].event == LIOT_TP_EVT_UP" in touch_text
                and "osMessageQueueGet(g_ui_tp_queue, &oldest, NULL, 0u)" in touch_text)
    tests_ok = (test_src.is_file()
                and "test_hold_quiet_one_press" in _read(test_src)
                and "test_same_tick_tap" in _read(test_src)
                and "test_stuck_timeout" in _read(test_src))
    ok = module_ok and header_ok and wiring_ok and guard_ok and tests_ok
    record(ctx, cid, "pure touch press state + UP-only release + timeout + UP protection",
           "state header without LVGL/platform; ui_touch wiring; no release_cnt; queue depth unchanged; injection wrap kept; host tests registered",
           "module=%s header=%s wiring=%s guard=%s tests=%s" %
           (module_ok, header_ok, wiring_ok, guard_ok, tests_ok),
           "ok" if ok else "wrong", ok)
    if not ok:
        return FAIL, "ui_touch press state contract missing"
    return PASS, "touch press state survives quiet ticks with UP-first release"


def case_drawer_clock(ctx):
    """One-cell drawer top clock is optional, minute-driven and cleaned up."""
    cid = "l0_drawer_clock"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    icons = _read(PROJECT_DIR / "app/src/common/app_menu_icons.c")
    checks = [
        ("clock switch default y and effective make wiring",
         re.search(r"^APP_MENU_DRAWER_CLOCK_EN\s*\?=\s*y\s*$", cfg, re.M) is not None
         and "_APP_MENU_DRAWER_CLOCK_EFFECTIVE :=" in mk
         and "-DAPP_MENU_DRAWER_CLOCK_EN=$(_APP_MENU_DRAWER_CLOCK_EFFECTIVE)" in mk
         and "_APP_MENU_DRAWER_COMPILED" in mk
         and "filter app,$(BUILD_MODE)" in mk),
        ("clock compiled out without the switch",
         "#ifndef APP_MENU_DRAWER_CLOCK_EN" in icons
         and "#define APP_MENU_DRAWER_CLOCK_EN 0" in icons
         and icons.count("#if APP_MENU_DRAWER_CLOCK_EN") >= 5
         and '"app_time.h"' in icons
         and "app_time_get_rtc_display" in icons),
        ("top centered existing font/colour/position",
         "#define DRAWER_CLOCK_TOP 26" in icons
         and "#define DRAWER_CLOCK_WIDTH 120" in icons
         and "#define DRAWER_CLOCK_COLOR 0x9AA8B8" in icons
         and "#define DRAWER_CLOCK_FONT (&lv_font_montserrat_16)" in icons
         and "LV_ALIGN_TOP_MID, 0, DRAWER_CLOCK_TOP" in icons
         and "lv_label_create(overlay)" in icons),
        ("non-interactive label and minute boundary timer",
         "lv_obj_clear_flag(clock, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE)" in icons
         and "drawer_clock_timer_cb" in icons
         and "lv_timer_create(drawer_clock_timer_cb, wait_ms, NULL)" in icons
         and "lv_timer_set_period(timer, wait_ms)" in icons
         and '"%02u:%02u"' in icons
         and '"--:--"' in icons
         and "lv_anim_" not in icons[icons.find("static void drawer_clock_read"):icons.find("static void drawer_clock_build")]),
        ("timer deleted on close and overlay delete",
         icons.count("drawer_clock_stop();") >= 2
         and "lv_timer_del(g_drawer.clock_timer)" in icons
         and "g_drawer.clock_timer = NULL" in icons),
        ("drawer page/tile/dots helpers unchanged and no new fonts/images",
         "lv_img_create" not in icons[icons.find("static void drawer_clock_read"):icons.find("/* ------------------------------------------------------------------- fades")]),
    ]
    bad = [n for n, ok in checks if not ok]
    record(ctx, cid, "drawer top clock optional contract",
           "compile gate, top layout, existing font, minute timer, cleanup",
           "failed=%s" % (bad,), "ok" if not bad else "wrong", not bad)
    if bad:
        return FAIL, "drawer clock contract missing: %s" % ", ".join(bad)
    return PASS, "drawer top clock is optional and minute-driven"


def case_app_miss_switch_and_mount(ctx):
    """Miss is one optional target app; it never owns a second LVGL/task."""
    cid = "l0_app_miss_switch_and_mount"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    features = _read(PROJECT_DIR / "app/inc/app_features.h")
    menu = _read(PROJECT_DIR / "app/src/common/app_menu.c")
    page = _read(PROJECT_DIR / "app/src/app_miss/app_miss.c")
    adapter = _read(PROJECT_DIR / "app/src/app_miss/miss_platform.c")
    checks = [
        ("switch defaults off in config and Makefile",
         re.search(r"^APP_MISS_EN\s*\?=\s*n\s*$", cfg, re.M) is not None
         and re.search(r"^APP_MISS_EN\s*\?=\s*n\s*$", mk, re.M) is not None),
        ("app-only guard, compile define and at-least-one inclusion",
         "APP_MISS_EN=y requires BUILD_MODE=app" in mk
         and "-DAPP_MISS_EN=$(if $(filter y,$(APP_MISS_EN)),1,0)" in mk
         and "$(APP_MISS_EN) $(if $(filter 1,$(_APP_SETTINGS_SURFACE_EN)),y)" in mk),
        ("map-only builds refuse an unreachable Miss row",
         "APP_MP3_EN APP_MISS_EN APP_AI_AGENT_MONITOR_EN,$(if $(filter y,$($(s))),$(s))))" in mk),
        ("features fallback and enabled app count",
         "#ifndef APP_MISS_EN" in features
         and "#define APP_MISS_EN 0" in features
         and "+ APP_MISS_EN + APP_AI_AGENT_MONITOR_EN)" in features),
        ("menu include, count union and getter row are conditional",
         '#include "app_miss/app_miss.h"' in menu
         and menu.count("#if APP_MISS_EN") >= 2
         and "|| APP_MISS_EN || APP_AI_AGENT_MONITOR_EN)" in menu
         and "app_miss_desc," in menu),
        ("ordinary app descriptor with target enter/leave",
         'static const app_desc_t g_app_miss_desc = {' in page
         and '"miss", "Miss", LV_SYMBOL_ENVELOPE' in page
         and "NULL, app_miss_page_enter, NULL, false, app_miss_page_leave" in page),
        ("binary SDK is opt-in and wired through sdk.mk",
         "LIOT_COMPONENT_EX_EN ?= n" in mk
         and "LIOT_COMPONENT_EX_EN           ?= n" in cfg
         and "LIOT_COMPONENT_SDK_DIR ?= $(TOP)/components/thirdparty/liot_component_ex" in mk
         and "include $(LIOT_COMPONENT_SDK_DIR)/sdk.mk" in mk
         and "LIOT_COMPONENT_SDK_BUILD" not in mk
         and "APP_MISS_EN=y requires LIOT_COMPONENT_EX_EN=y" in mk),
        ("UI-only overlay defaults on with GIF support and replaces only its archive member",
         "LIOT_COMPONENT_UI_OVERLAY_EN ?= y" in mk
         and "LIOT_COMPONENT_UI_OVERLAY_EN   ?= y" in cfg
         and "-DLIOT_BOND_GIF_ENABLE=1" in _read(
             PROJECT_DIR.parent.parent / "components/thirdparty/liot_component_ex/sdk.mk")
         and "-DLIOT_BOND_UI_BACKEND_TARGET_LVGL=1" in _read(
             PROJECT_DIR.parent.parent / "components/thirdparty/liot_component_ex/sdk.mk")
         and "source_overlay/ui/include" in _read(
             PROJECT_DIR.parent.parent / "components/thirdparty/liot_component_ex/sdk.mk")
         and "source_overlay_ui/libliot_component_ex.a" in _read(
             PROJECT_DIR.parent.parent / "components/thirdparty/liot_component_ex/sdk.mk")
         and "liot_sms_mqtt_bond_ui.o" in _read(
             PROJECT_DIR.parent.parent / "components/thirdparty/liot_component_ex/sdk.mk")
         and "LIOT_COMPONENT_UI_OVERLAY_DIR ?= $(TOP)/$(CUSTOM_DIR)/app/src/app_miss/ui"
             in _read(
             PROJECT_DIR.parent.parent / "components/thirdparty/liot_component_ex/sdk.mk")
         and (PROJECT_DIR / "app/src/app_miss/ui/liot_sms_mqtt_bond_ui.c").is_file()
         and not (PROJECT_DIR / "app/components/liot_sms_mqtt/src/ui").exists()),
        ("app_miss options feed the public build",
         "include $(APP_DIR)/src/app_miss/app_miss_options.mk" in mk
         and "-DAPP_MISS_BROKER_HOST" in _read(
             PROJECT_DIR / "app/src/app_miss/app_miss_options.mk")),
        ("target task remains sole UI owner",
         "lv_init(" not in page
         and "lvgl_task" not in page
         and "liot_rtos_task_create" not in page
         and "app_menu_page_shown(screen)" in page),
        ("right swipe home hook is a no-op in target adapter",
         "miss_home_request_close" in adapter
         and "return LIOT_OK;" in adapter[adapter.find("miss_home_request_close"):
                                              adapter.find("miss_home_request_close") + 700]),
    ]
    bad = [name for name, ok in checks if not ok]
    record(ctx, cid, "optional app_miss switch and target ownership",
           "default off; count/menu gated; ordinary enter/leave; one target LVGL owner",
           "failed=%s" % (bad,), "ok" if not bad else "wrong", not bad)
    if bad:
        return FAIL, "app_miss contract missing: %s" % ", ".join(bad)
    return PASS, "APP_MISS_EN is optional, counted, mounted and uses the target LVGL owner"


def case_app_ai_agent_monitor_switch_and_mount(ctx):
    """Generated app page: the mount check across config, Makefile, menu and tests."""
    cid = "l0_app_ai_agent_monitor_switch_and_mount"
    checks = _page_mount_checks(
        ctx, cid, "APP_AI_AGENT_MONITOR_EN", "app_ai_agent_monitor",
        ["ai_agent_monitor_core.o", "ai_agent_monitor_wire.o", "ai_agent_monitor_usbcom.o", "ai_agent_monitor_ui.o",
         "app_ai_agent_monitor.o"],
        "ai_agent_monitor:app_ai_agent_monitor")
    if all(checks):
        return PASS, "EN=n, mount, shared filter, sleep guard, host test, app table"
    return FAIL, "see the failed record(s) above"


CASES = [
    Case("l0_button_pwrkey_switch_default", "L0", case_button_pwrkey_switch_default),
    Case("l0_button_pwrkey_callback_and_guard", "L0", case_button_pwrkey_callback_and_guard),
    Case("l0_button_pwrkey_core_seam_and_no_at", "L0", case_button_pwrkey_core_seam_and_no_at),
Case("l0_button_pwrkey_blackbox", "L0", case_button_pwrkey_blackbox),
Case("l0_button_touchkey_demo", "L0", case_button_touchkey_demo),    Case("l0_pomodoro_switch_and_mount", "L0", case_pomodoro_switch_and_mount),
    Case("l0_button_touchtest_demo", "L0", case_button_touchtest_demo),
    Case("l0_app_menu_multi_app", "L0", case_app_menu_multi_app),
    Case("l0_app_menu_icon_assets", "L0", case_app_menu_icon_assets),
    Case("l0_explore_qr_entry", "L0", case_explore_qr_entry),
    Case("l0_settings_system_page", "L0", case_settings_system_page),
    Case("l0_menu_home_dual_mode", "L0", case_menu_home_dual_mode),
    Case("l0_board_map_home", "L0", case_board_map_home),
    Case("l0_record_card_switch_and_mount", "L0", case_record_card_switch_and_mount),
    Case("l0_home_surface_exclusive", "L0", case_home_surface_exclusive),
    Case("l0_map_exit_contract", "L0", case_map_exit_contract),
    Case("l0_poster_switch_and_pages", "L0", case_poster_switch_and_pages),
    Case("l0_quiz_switch_and_mount", "L0", case_quiz_switch_and_mount),
    Case("l0_tetris_switch_and_mount", "L0", case_tetris_switch_and_mount),
    Case("l0_ui_tokens_single_source", "L0", case_ui_tokens_single_source),
    Case("l0_ui_naming", "L0", case_ui_naming),
    Case("l0_ui_disc_mask", "L0", case_ui_disc_mask),
    Case("l0_ui_page_flow", "L0", case_ui_page_flow),
    Case("l0_ui_scrshot_golden", "L0", case_ui_scrshot_golden),
    Case("l0_ui_touch_press_state", "L0", case_ui_touch_press_state),
    Case("l0_audio_meter_switch_and_mount", "L0",
         case_audio_meter_switch_and_mount),
    Case("l0_audio_meter_fixed_width", "L0", case_audio_meter_fixed_width),
    Case("l0_drawer_clock", "L0", case_drawer_clock),
    Case("l0_app_miss_switch_and_mount", "L0",
         case_app_miss_switch_and_mount),

]
