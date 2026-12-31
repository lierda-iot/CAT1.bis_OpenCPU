"""AT commands, the sound stack and the compile switches that pick it.

Red here means an AT handler, its registration or the demo/app switch
wiring changed shape - the module a field engineer drives by hand."""

import hashlib
import re
from .helpers import (APP_COMBO_PY, ATCMD_C, AT_CMD_C, Case, FAIL, FEATURE_WIRING, PASS, PROJECT_CONFIG, PROJECT_DIR, PROJECT_MAKEFILE, SOUND_DIR, TONE_C, TONE_CORE_H, _read, _run_gate, _strip_c_comments, _switch_arm, function_body, re, record)


def case_atcmd_tonevol_registered(ctx):
    """+TONEVOL lives in the one demo_atcmd table, not in the tone module."""
    hub = _read(ATCMD_C)
    tone = _read(AT_CMD_C)
    registered = 'LIOT_ATCMD("+TONEVOL", tone_volume_atcmd)' in hub
    init_registers = "liot_atcmd_register(" in hub
    tone_not_registered = "liot_atcmd_register(" not in tone
    record(ctx, "l0_atcmd_tonevol_registered", "check table entry",
           'LIOT_ATCMD("+TONEVOL", tone_volume_atcmd) in demo_atcmd.c',
           "present" if registered else "absent", "present" if registered else "absent",
           registered)
    record(ctx, "l0_atcmd_tonevol_registered", "check single registration",
           "demo_atcmd.c calls liot_atcmd_register",
           "present" if init_registers else "absent",
           "present" if init_registers else "absent", init_registers)
    record(ctx, "l0_atcmd_tonevol_registered", "check tone module has no table",
           "no liot_atcmd_register in demo_audio_es8375_at.c",
           "absent" if tone_not_registered else "present",
           "ok" if tone_not_registered else "wrong", tone_not_registered)
    ok = registered and init_registers and tone_not_registered
    return (PASS if ok else FAIL), (
        "TONEVOL in hub=%s; hub registers=%s; tone module registers=%s"
        % (registered, init_registers, not tone_not_registered))


def case_atcmd_name_consistent(ctx):
    """Advertised name must equal the handler symbol (a command lives
    in two places with the same name)."""
    src = _read(ATCMD_C)
    m = re.search(r'LIOT_ATCMD\("(\+TONEVOL)",\s*([A-Za-z_]\w*)\s*\)', src)
    if not m:
        record(ctx, "l0_atcmd_name_consistent", "parse +TONEVOL entry",
               'LIOT_ATCMD("+TONEVOL", ...) found', "not found", "not found", False)
        return FAIL, "+TONEVOL table entry not found in demo_atcmd.c"
    name, handler = m.group(1), m.group(2)
    ok = name == "+TONEVOL" and handler == "tone_volume_atcmd"
    record(ctx, "l0_atcmd_name_consistent", "compare name vs handler",
           'name="+TONEVOL" handler="tone_volume_atcmd"',
           'name=%r handler=%r' % (name, handler), "matched" if ok else "mismatch", ok)
    if not ok:
        return FAIL, "advertised name/handler mismatch: %r / %r" % (name, handler)
    return PASS, 'LIOT_ATCMD("+TONEVOL", tone_volume_atcmd) name==handler'


def case_atcmd_rejects_out_of_range(ctx):
    """AT+TONEVOL=101 must be rejected with ERROR, inside the SET branch
    (doc 6.3 / 优化计划 A1).

    Scoped to the `case LIOT_AT_CMD_SET:` block: the guard's own statement
    must return LIOT_AT_ERROR, never OK."""
    src = _read(AT_CMD_C)
    set_branch = function_body(src, "case LIOT_AT_CMD_SET:")
    guard = "demo_audio_tone_set_volume((int)volume) != 0"
    guard_at = set_branch.find(guard)
    if guard_at < 0:
        record(ctx, "l0_atcmd_rejects_out_of_range", "find set-volume guard",
               "guard present in SET branch", "not found", "not found", False)
        return FAIL, "set-volume guard %r not found in the SET branch" % guard
    semi = set_branch.find(";", guard_at)
    stmt = set_branch[guard_at:semi + 1]
    has_error = "LIOT_AT_ERROR" in stmt
    has_ok = "LIOT_AT_OK" in stmt
    record(ctx, "l0_atcmd_rejects_out_of_range", "inspect guard reply",
           "guard returns LIOT_AT_ERROR (no OK)", "guard: %s" % stmt.strip(),
           "ok" if has_error and not has_ok else "wrong", has_error and not has_ok)
    if not has_error:
        return FAIL, "guard statement does not return LIOT_AT_ERROR: %r" % stmt
    if has_ok:
        return FAIL, "guard statement returns OK on a rejected set: %r" % stmt
    return PASS, "out-of-range SET guard returns LIOT_AT_ERROR"


def case_atcmd_init_once(ctx):
    """demo_atcmd_init() runs once, from user_main(), before any demo task.

    It owns the only liot_atcmd_register() call in the firmware. Calling it
    again (or from a demo thread) would replace the table and can overrun the
    first allocation when the new table is larger.
    """
    cid = "l0_atcmd_init_once"
    main = _strip_c_comments(_read(PROJECT_DIR / "demo/src/0demo_main.c"))
    calls = re.findall(r"\bdemo_atcmd_init\s*\(\s*\)\s*;", main)
    guarded = ("#ifdef HWDEMO_ATCMD_EN" in main) and \
              ('#include "demo_atcmd.h"' in main)
    ordered = 0 <= main.find("L_CT4IT02_1698W demo start") < \
              main.find("demo_atcmd_init();")
    other_files = [PROJECT_DIR / "demo/src/0demo_main.c",
                   TONE_C, AT_CMD_C,
                   PROJECT_DIR / "demo/src/demo_battery/demo_battery.c",
                   PROJECT_DIR / "services/battery/battery_service.c",
                   PROJECT_DIR / "demo/src/demo_sleep/demo_sleep.c"]
    stray = []
    for path in other_files:
        text = _strip_c_comments(_read(path))
        if path.name != "0demo_main.c" and "demo_atcmd_init" in text:
            stray.append(path.name)
    record(ctx, cid, "exactly one call", "one demo_atcmd_init(); in user_main",
           "%d call(s)" % len(calls), "ok" if len(calls) == 1 else "wrong",
           len(calls) == 1)
    record(ctx, cid, "compile guard", "#ifdef HWDEMO_ATCMD_EN + include",
           "present" if guarded else "missing", "ok" if guarded else "wrong",
           guarded)
    record(ctx, cid, "boot order", "called after the demo start banner and "
           "before the first task", "ordered" if ordered else "misordered",
           "ok" if ordered else "wrong", ordered)
    record(ctx, cid, "no other callers", "no demo module calls demo_atcmd_init",
           "stray=%s" % stray, "ok" if not stray else "wrong", not stray)
    if not (len(calls) == 1 and guarded and ordered and not stray):
        return FAIL, ("init wiring: calls=%d guard=%s ordered=%s stray=%s"
                      % (len(calls), guarded, ordered, stray))
    return PASS, "demo_atcmd_init() called once from user_main under the total switch"


def case_atcmd_switch_guard(ctx):
    """The demo objects must sit inside HWDEMO_AUDIO_ES8375_EN, and the AT
    object must keep the two-level HWDEMO_ATCMD_EN x HWDEMO_ATCMD_TONE_EN gate:
    demo_atcmd.c extern-references tone_volume_atcmd, so compiling the handler
    away while the table entry stays in would fail the link.

    The xiaozhi branch that used to win over the tone demo inside this block is
    gone: the assistant is an app now (APP_XIAOZHI_EN, app/src/app_xiaozhi), so
    the sound demo is the block's only shape again."""
    cid = "l0_atcmd_switch_guard"
    text = _read(PROJECT_MAKEFILE)
    block = text.find("ifeq ($(HWDEMO_AUDIO_ES8375_EN), y)")
    if block < 0:
        record(ctx, cid, "find ES8375 block",
               "ifeq HWDEMO_AUDIO_ES8375_EN present", "not found", "not found", False)
        return FAIL, "HWDEMO_AUDIO_ES8375_EN block not found in Makefile"
    t_c = text.find("demo_audio_es8375.o", block)
    at_c = text.find("demo_audio_es8375_at.o", block)
    if t_c < 0 or at_c < 0:
        record(ctx, cid, "find sound objects",
               "demo_audio_es8375.o + demo_audio_es8375_at.o under ES8375 block",
               "t_c=%d at_c=%d" % (t_c, at_c), "missing", False)
        return FAIL, "sound objects not listed under HWDEMO_AUDIO_ES8375_EN"
    no_demo_xiaozhi = "demo_xiaozhi" not in text
    record(ctx, cid, "check the demo arm no longer hosts xiaozhi",
           "no demo_xiaozhi path in the Makefile",
           "clean" if no_demo_xiaozhi else "still referenced",
           "ok" if no_demo_xiaozhi else "wrong", no_demo_xiaozhi)

    window = text[t_c:at_c] if at_c > t_c else ""
    gates_in_order = ("ifeq ($(HWDEMO_ATCMD_EN), y)" in window and
                      "ifeq ($(HWDEMO_ATCMD_TONE_EN), y)" in window and
                      window.find("HWDEMO_ATCMD_EN") <
                      window.find("HWDEMO_ATCMD_TONE_EN"))
    tone_define = text.find("-DDEMO_ATCMD_TONE_EN=1", at_c)
    define_adjacent = 0 <= tone_define < at_c + 200 or (
        0 <= text.rfind("-DDEMO_ATCMD_TONE_EN=1", block, at_c) < at_c)
    nested = gates_in_order and define_adjacent
    record(ctx, cid, "verify AT sub-switch nesting",
           "ifeq HWDEMO_ATCMD_EN > ifeq HWDEMO_ATCMD_TONE_EN > _at.o (+ -D)",
           "gates=%s define=%s" % (gates_in_order, define_adjacent),
           "nested" if nested else "flattened", nested)

    if not no_demo_xiaozhi:
        return FAIL, "the demo arm still references demo_xiaozhi"
    if not nested:
        return FAIL, ("demo_audio_es8375_at.o lost the two-level AT gate "
                      "(demo_atcmd.c would extern a symbol nobody compiles)")
    return PASS, ("sound objects in the ES8375 branch; _at.o keeps the "
                  "HWDEMO_ATCMD_EN x HWDEMO_ATCMD_TONE_EN gate")


def case_es8375_switch_default(ctx):
    """HWDEMO_AUDIO_ES8375_EN must default to n in config and Makefile (doc 3.1)."""
    for path, label in ((PROJECT_CONFIG, "config"), (PROJECT_MAKEFILE, "Makefile fallback")):
        text = _read(path)
        match = re.search(r"^HWDEMO_AUDIO_ES8375_EN\s*\?=\s*(\S+)", text, re.M)
        if not match:
            record(ctx, "l0_es8375_switch_default", "find default in %s" % label,
                   "HWDEMO_AUDIO_ES8375_EN ?= <value> present",
                   "not found", "not found", False)
            return FAIL, "%s: HWDEMO_AUDIO_ES8375_EN ?= <value> not found" % label
        val = match.group(1)
        record(ctx, "l0_es8375_switch_default", "check default in %s" % label,
               "value == 'n'", val, "ok" if val == "n" else "wrong", val == "n")
        if val != "n":
            return FAIL, "%s: default is %r, expected 'n'" % (label, val)
    return PASS, "default n in config and Makefile fallback"


def case_es8375_audio_priority(ctx):
    """The ES8375 sound demo is one branch again, and the codec has two owners.

    The xiaozhi-over-tone priority this case used to check is gone: the assistant
    is an app (APP_XIAOZHI_EN) and the only build-time exclusion left is inside
    the demo arm. What must stay true is that the demo branch still compiles its
    object and defines the switch, and that an app build cannot silently pick up
    the demo's sound code - the app arm has its own APP_* switches.
    """
    text = _read(PROJECT_MAKEFILE)
    block = text.find("ifeq ($(HWDEMO_AUDIO_ES8375_EN), y)")
    if block < 0:
        record(ctx, "l0_es8375_audio_priority", "find ES8375 block",
               "block present", "not found", "not found", False)
        return FAIL, "ES8375 selection block not found in Makefile"
    i_tone = text.find("demo_audio_es8375.o", block)
    ok = 0 <= block < i_tone
    record(ctx, "l0_es8375_audio_priority", "check the sound demo branch",
           "demo_audio_es8375.o inside the ES8375 block",
           "block=%d sound=%d" % (block, i_tone),
           "ordered" if ok else "broken", ok)
    has_def = "-DHWDEMO_AUDIO_ES8375_EN" in text
    record(ctx, "l0_es8375_audio_priority", "check compile define",
           "CFLAGS_DEFS += -DHWDEMO_AUDIO_ES8375_EN present",
           "present" if has_def else "absent", "present" if has_def else "absent", has_def)
    app_arm_at = text.find("else ifeq ($(BUILD_MODE), app)")
    xiaozhi_in_app = text.find("app_xiaozhi", app_arm_at) if app_arm_at >= 0 else -1
    record(ctx, "l0_es8375_audio_priority", "check the app owns the assistant",
           "app_xiaozhi mounted in the app arm",
           "at=%d" % xiaozhi_in_app,
           "ok" if xiaozhi_in_app > app_arm_at >= 0 else "wrong",
           xiaozhi_in_app > app_arm_at >= 0)
    if not ok:
        return FAIL, "demo_audio_es8375.o is not inside the ES8375 block"
    if not has_def:
        return FAIL, "CFLAGS_DEFS += -DHWDEMO_AUDIO_ES8375_EN missing"
    if not (xiaozhi_in_app > app_arm_at >= 0):
        return FAIL, "app_xiaozhi is not mounted in the app arm"
    return PASS, "one sound-demo branch, and the assistant is an app-arm app"


def case_atcmd_read_branch(ctx):
    """AT+TONEVOL? (READ) must reply the current volume with OK (doc 6.3).

    Scoped to the `case LIOT_AT_CMD_READ:` arm: the reply must carry the
    "+TONEVOL: %d" format fed by demo_audio_tone_get_volume() and a LIOT_AT_OK
    result. L3 counterpart: hil_tonevol_matrix step "read default volume"
    expects "+TONEVOL: 50" (DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT, measured
    2026-10-21)."""
    src = _read(AT_CMD_C)
    arm = _switch_arm(src, "case LIOT_AT_CMD_READ:")
    has_fmt = '"+TONEVOL: %d"' in arm
    has_get = "demo_audio_tone_get_volume()" in arm
    has_ok = "LIOT_AT_OK" in arm
    record(ctx, "l0_atcmd_read_branch", "check reply format",
           'snprintf(response, ..., "+TONEVOL: %d", demo_audio_tone_get_volume())',
           "present" if has_fmt and has_get else "absent",
           "ok" if has_fmt and has_get else "wrong", has_fmt and has_get)
    record(ctx, "l0_atcmd_read_branch", "check reply result",
           "liot_atcmd_reply(..., LIOT_AT_OK, response)",
           "present" if has_ok else "absent", "ok" if has_ok else "wrong", has_ok)
    if not (has_fmt and has_get):
        return FAIL, "READ branch does not reply the current volume"
    if not has_ok:
        return FAIL, "READ branch does not reply with LIOT_AT_OK"
    return PASS, "READ branch replies +TONEVOL: <volume> with OK"


def case_atcmd_test_branch(ctx):
    """AT+TONEVOL=? (TEST) must advertise the supported range (doc 6.3).

    Scoped to the `case LIOT_AT_CMD_TEST:` arm: the literal range string
    and a LIOT_AT_OK result. L3 counterpart: hil_tonevol_matrix step
    "read supported range" expects "+TONEVOL: (0-100)"."""
    src = _read(AT_CMD_C)
    arm = _switch_arm(src, "case LIOT_AT_CMD_TEST:")
    has_range = '"+TONEVOL: (0-100)"' in arm
    has_ok = "LIOT_AT_OK" in arm
    record(ctx, "l0_atcmd_test_branch", "check range literal",
           'liot_atcmd_reply(..., "+TONEVOL: (0-100)")',
           "present" if has_range else "absent",
           "ok" if has_range else "wrong", has_range)
    record(ctx, "l0_atcmd_test_branch", "check reply result",
           "LIOT_AT_OK result", "present" if has_ok else "absent",
           "ok" if has_ok else "wrong", has_ok)
    if not has_range:
        return FAIL, "TEST branch does not advertise the (0-100) range"
    if not has_ok:
        return FAIL, "TEST branch does not reply with LIOT_AT_OK"
    return PASS, "TEST branch advertises +TONEVOL: (0-100) with OK"


def case_atcmd_set_rejects_nonnumeric(ctx):
    """A non-numeric or trailing-garbage SET argument must be rejected.

    The SET branch validates strtol's end pointer; without the check
    "AT+TONEVOL=12abc" would silently set 12. Scoped to the SET body
    (doc 6.3 semantics: only a clean decimal is accepted)."""
    src = _read(AT_CMD_C)
    body = function_body(src, "case LIOT_AT_CMD_SET:")
    has_start = "end == input->arg" in body
    has_tail = "*end != '\\0'" in body
    record(ctx, "l0_atcmd_set_rejects_nonnumeric", "check no-digit guard",
           "end == input->arg (strtol consumed nothing)",
           "present" if has_start else "absent",
           "ok" if has_start else "wrong", has_start)
    record(ctx, "l0_atcmd_set_rejects_nonnumeric", "check trailing guard",
           "*end != '\\0' (trailing garbage)",
           "present" if has_tail else "absent",
           "ok" if has_tail else "wrong", has_tail)
    if not (has_start and has_tail):
        return FAIL, ("SET branch lacks strtol end-pointer validation "
                      "(start=%s tail=%s)" % (has_start, has_tail))
    return PASS, "SET branch rejects non-numeric/trailing-garbage arguments"


def case_atcmd_default_branch_errors(ctx):
    """Unsupported operations (e.g. execute without '=') must ERROR.

    The default arm of tone_volume_atcmd must reply LIOT_AT_ERROR, never
    OK, so an unhandled op can never be mistaken for success (doc 6.3)."""
    src = _read(AT_CMD_C)
    body = function_body(src, "liot_at_result_enum_type tone_volume_atcmd")
    idx = body.find("default:")
    if idx < 0:
        record(ctx, "l0_atcmd_default_branch_errors", "find default arm",
               "default: present in tone_volume_atcmd",
               "not found", "not found", False)
        return FAIL, "default arm not found in tone_volume_atcmd"
    stmt = body[idx:idx + 160]
    has_error = "LIOT_AT_ERROR" in stmt
    has_ok = "LIOT_AT_OK" in stmt
    record(ctx, "l0_atcmd_default_branch_errors", "inspect default reply",
           "default replies LIOT_AT_ERROR (no OK)", stmt.strip(),
           "ok" if has_error and not has_ok else "wrong",
           has_error and not has_ok)
    if not has_error:
        return FAIL, "default arm does not reply LIOT_AT_ERROR: %r" % stmt.strip()
    if has_ok:
        return FAIL, "default arm replies OK on an unhandled op: %r" % stmt.strip()
    return PASS, "default arm replies LIOT_AT_ERROR"


def case_atcmd_single_registration(ctx):
    """Only demo_atcmd.c may call liot_atcmd_register().

    The SDK replaces the whole table on every call and reallocates only on the
    first one, so a second caller can silently drop commands or overrun the
    heap. This scans every demo source instead of trusting a comment.
    """
    cid = "l0_atcmd_single_registration"
    root = PROJECT_DIR / "demo/src"
    registers = []
    opens = []
    for path in sorted(root.rglob("*.c")):
        if "test" in path.parts:
            continue
        text = _strip_c_comments(_read(path))
        rel = path.relative_to(PROJECT_DIR).as_posix()
        n = text.count("liot_atcmd_register(")
        if n:
            registers.append((rel, n))
        m = text.count("liot_open_atcmd_init(")
        if m:
            opens.append((rel, m))
    total = sum(n for _, n in registers)
    only_hub = (len(registers) == 1 and
                registers[0][0].endswith("demo_atcmd/demo_atcmd.c") and
                total == 1)
    open_ok = (len(opens) == 1 and
               opens[0][0].endswith("demo_atcmd/demo_atcmd.c"))
    record(ctx, cid, "count registration calls", "exactly one call, in demo_atcmd.c",
           "total=%d sites=%s" % (total, registers),
           "ok" if only_hub else "wrong", only_hub)
    record(ctx, cid, "count open calls", "liot_open_atcmd_init only in demo_atcmd.c",
           "sites=%s" % opens, "ok" if open_ok else "wrong", open_ok)
    if not (only_hub and open_ok):
        return FAIL, ("registration must live only in demo_atcmd.c: "
                      "register=%s open=%s" % (registers, opens))
    return PASS, "one liot_atcmd_register + one liot_open_atcmd_init in demo_atcmd.c"


def case_atcmd_names_unique(ctx):
    """The unified table has unique, short command names and unique handlers."""
    cid = "l0_atcmd_names_unique"
    src = _read(ATCMD_C)
    entries = re.findall(r'LIOT_ATCMD\("([^"]+)",\s*([A-Za-z_]\w*)\)', src)
    names = [n for n, _ in entries]
    handlers = [h for _, h in entries]
    dups = sorted(set(n for n in names if names.count(n) > 1))
    dup_handlers = sorted(set(h for h in handlers if handlers.count(h) > 1))
    too_long = [n for n in names if len(n) > 32]
    has_self = "+DEMOAT" in names
    record(ctx, cid, "entries parsed", "at least one LIOT_ATCMD(name, handler)",
           "%d entries" % len(entries), "ok" if entries else "wrong", bool(entries))
    record(ctx, cid, "names unique", "no duplicate command name",
           "dups=%s" % dups, "ok" if not dups else "wrong", not dups)
    record(ctx, cid, "handlers unique", "no shared handler symbol",
           "dups=%s" % dup_handlers, "ok" if not dup_handlers else "wrong",
           not dup_handlers)
    record(ctx, cid, "name length", "every name <= 32 chars (SDK limit)",
           "too_long=%s" % too_long, "ok" if not too_long else "wrong",
           not too_long)
    record(ctx, cid, "self inventory present", "+DEMOAT listed",
           "present" if has_self else "absent", "ok" if has_self else "wrong",
           has_self)
    ok = bool(entries) and not dups and not dup_handlers and not too_long and has_self
    if not ok:
        return FAIL, ("table names: entries=%d dups=%s handlers=%s long=%s demoat=%s"
                      % (len(entries), dups, dup_handlers, too_long, has_self))
    return PASS, "%d unique command names, all within 32 chars" % len(names)


def case_atcmd_compile_switches(ctx):
    """The five AT switches default to y and reach the compiler as defines."""
    cid = "l0_atcmd_compile_switches"
    cfg = _read(PROJECT_CONFIG)
    mk = _read(PROJECT_MAKEFILE)
    switches = ("HWDEMO_ATCMD_EN", "HWDEMO_ATCMD_TONE_EN",
                "HWDEMO_ATCMD_MP3_EN", "HWDEMO_ATCMD_BAT_EN",
                "HWDEMO_ATCMD_SLEEP_EN")
    defaults_ok = True
    for sw in switches:
        m = re.search(r"^%s\s*\?=\s*(\S+)" % sw, cfg, re.M)
        val = m.group(1) if m else "<missing>"
        ok = val == "y"
        defaults_ok = defaults_ok and ok
        record(ctx, cid, "default %s" % sw, "?= y in config", val,
               "ok" if ok else "wrong", ok)

    gate = ('ifeq ($(HWDEMO_ATCMD_EN), y)' in mk and
            "demo_atcmd/demo_atcmd.o" in mk)
    defines_ok = "-DHWDEMO_ATCMD_EN" in mk
    sub_defines = ("-DDEMO_ATCMD_TONE_EN=1" in mk and
                   "-DDEMO_ATCMD_MP3_EN=1" in mk and
                   "-DDEMO_ATCMD_BAT_EN=1" in mk and
                   "-DDEMO_ATCMD_SLEEP_EN=1" in mk)
    record(ctx, cid, "total gate", "ifeq + demo_atcmd.o in the demo arm",
           "present" if gate else "missing", "ok" if gate else "wrong", gate)
    record(ctx, cid, "switch define", "-DHWDEMO_ATCMD_EN emitted",
           "present" if defines_ok else "missing", "ok" if defines_ok else "wrong",
           defines_ok)
    record(ctx, cid, "sub-switch defines", "four -DDEMO_ATCMD_*=1 emitted",
           "present" if sub_defines else "missing",
           "ok" if sub_defines else "wrong", sub_defines)
    ok = defaults_ok and gate and defines_ok and sub_defines
    if not ok:
        return FAIL, ("AT switches: defaults=%s gate=%s defines=%s sub=%s"
                      % (defaults_ok, gate, defines_ok, sub_defines))
    return PASS, "five switches default y and reach the compiler"


def case_tone_core_seam_shared(ctx):
    """The host-test seam must be the production seam (SUMMARY.md section 1).

    demo_audio_es8375.c must include demo_audio_tone_core.h and call its
    setter/getter, so the Unity host tests in
    demo/src/demo_audio_es8375/test verify the shipped logic, not a copy."""
    tone = _read(TONE_C)
    includes = '#include "demo_audio_tone_core.h"' in tone
    uses_set = "demo_audio_tone_core_volume_set(" in tone
    uses_get = "demo_audio_tone_core_volume_get(" in tone
    record(ctx, "l0_tone_core_seam_shared", "check include",
           '#include "demo_audio_tone_core.h" in demo_audio_es8375.c',
           "present" if includes else "absent",
           "ok" if includes else "wrong", includes)
    record(ctx, "l0_tone_core_seam_shared", "check setter call",
           "demo_audio_tone_core_volume_set( used in production",
           "present" if uses_set else "absent",
           "ok" if uses_set else "wrong", uses_set)
    record(ctx, "l0_tone_core_seam_shared", "check getter call",
           "demo_audio_tone_core_volume_get( used in production",
           "present" if uses_get else "absent",
           "ok" if uses_get else "wrong", uses_get)
    if not (includes and uses_set and uses_get):
        return FAIL, ("production does not share the host-test seam "
                      "(include=%s set=%s get=%s)" % (includes, uses_set, uses_get))
    return PASS, "production includes and calls demo_audio_tone_core.h (shared seam)"


def case_sound_mode_switch(ctx):
    """HWDEMO_AUDIO_MODE selects tone|record|speaker from a single knob.

    tone is the default and needs no macro; record and speaker each emit only
    their own macro in a separate branch. An unknown value must stop the build
    with $(error): silently falling back to tone would look like the requested
    shape had shipped (plan 2.2)."""
    cid = "l0_sound_mode_switch"
    mk = _read(PROJECT_MAKEFILE)
    cfg = _read(PROJECT_CONFIG)
    default_mk = re.search(r"^HWDEMO_AUDIO_MODE\s*\?=\s*(\S+)", mk, re.M)
    default_cfg = re.search(r"^HWDEMO_AUDIO_MODE\s*\?=\s*(\S+)", cfg, re.M)
    values_ok = bool(default_mk and default_mk.group(1) == "tone" and
                     default_cfg and default_cfg.group(1) == "tone")
    record(ctx, cid, "check default", "HWDEMO_AUDIO_MODE ?= tone in config+Makefile",
           "mk=%s cfg=%s" % (default_mk.group(1) if default_mk else "<missing>",
                             default_cfg.group(1) if default_cfg else "<missing>"),
           "tone" if values_ok else "wrong", values_ok)
    guard = ("ifeq ($(filter $(HWDEMO_AUDIO_MODE),tone record speaker),)" in mk and
             "$(error HWDEMO_AUDIO_MODE must be tone, record or speaker" in mk)
    record(ctx, cid, "check value guard", "illegal value stops the build with $(error)",
           "present" if guard else "absent",
           "ok" if guard else "wrong", guard)
    record_block = re.search(
        r"ifeq \(\$\(HWDEMO_AUDIO_MODE\),\s*record\)\s*\n(.*?)\nendif",
        mk, re.S)
    speaker_block = re.search(
        r"ifeq \(\$\(HWDEMO_AUDIO_MODE\),\s*speaker\)\s*\n(.*?)\nendif",
        mk, re.S)
    record_macro = bool(record_block and
                        "-DHWDEMO_AUDIO_MODE_RECORD" in record_block.group(1))
    speaker_macro = bool(speaker_block and
                         "-DHWDEMO_AUDIO_MODE_SPEAKER" in speaker_block.group(1))
    macros_separate = bool(
        record_block and speaker_block and
        "-DHWDEMO_AUDIO_MODE_SPEAKER" not in record_block.group(1) and
        "-DHWDEMO_AUDIO_MODE_RECORD" not in speaker_block.group(1))
    no_tone_macro = "-DHWDEMO_AUDIO_MODE_TONE" not in mk
    record(ctx, cid, "check record macro",
           "record branch emits -DHWDEMO_AUDIO_MODE_RECORD only",
           "record=%s separate=%s" % (record_macro, macros_separate),
           "one macro" if (record_macro and macros_separate) else "wrong",
           record_macro and macros_separate)
    record(ctx, cid, "check speaker macro",
           "speaker branch emits -DHWDEMO_AUDIO_MODE_SPEAKER only",
           "speaker=%s tone-macro=%s" % (speaker_macro, not no_tone_macro),
           "one macro" if (speaker_macro and no_tone_macro) else "wrong",
           speaker_macro and no_tone_macro)
    ok = (values_ok and guard and record_macro and speaker_macro and
          macros_separate and no_tone_macro)
    if not ok:
        return FAIL, ("MODE switch: default=%s guard=%s record_macro=%s "
                      "speaker_macro=%s separate=%s no_tone_macro=%s"
                      % (values_ok, guard, record_macro, speaker_macro,
                         macros_separate, no_tone_macro))
    return PASS, ("HWDEMO_AUDIO_MODE defaults to tone, guards illegal values, "
                  "and emits one exclusive macro per non-default shape")


def case_sound_dedup_single_impl(ctx):
    """Each ES8375 primitive keeps exactly one implementation (plan 2.7).

    The merge exists because two copies of the power sequence, the init
    sequence, the play call and the volume pair drifted apart. One of each is
    the whole point, so it is machine-checked rather than remembered."""
    cid = "l0_sound_dedup_single_impl"
    src = _read(TONE_C)
    at_src = _read(AT_CMD_C)
    expected = (
        ("Liot_AudioPlay(", 1),
        ("Liot_AudioInit(", 1),
        ("Liot_AudHwConfig_t", 1),
        ("Liot_AudioSetVolume(", 1),
        ("Liot_AudioSetCodecVolume(", 1),
        ("Liot_AudioRecord(", 1),
        ("Liot_AudioSetMicVolume(", 1),
        ("static void audio_callback(", 1),
    )
    bad = []
    for needle, want in expected:
        got = src.count(needle)
        record(ctx, cid, "count %s" % needle, "exactly %d" % want,
               "%d" % got, "ok" if got == want else "wrong", got == want)
        if got != want:
            bad.append("%s=%d(want %d)" % (needle, got, want))
    no_register = "liot_atcmd_register" not in src and \
                  "liot_atcmd_register" not in at_src
    record(ctx, cid, "check no AT table", "no liot_atcmd_register in the module",
           "present" if not no_register else "absent",
           "ok" if no_register else "wrong", no_register)
    hex_rows = len(re.findall(r"0x[0-9A-Fa-f]{2}\s*,", src))
    no_array = hex_rows < 32
    record(ctx, cid, "check no inline audio array",
           "no multi-byte 0xNN, array literal", "%d hex bytes" % hex_rows,
           "ok" if no_array else "wrong", no_array)
    if bad or not no_register or not no_array:
        return FAIL, ("duplication/regression: %s register=%s array=%s"
                      % ("; ".join(bad) or "none", not no_register, hex_rows))
    return PASS, "one implementation each; AT table and inline array stay out"


def case_sound_asset_incbin(ctx):
    """The 1 kHz asset is linked with .incbin from a repo-relative path.

    The old path was ../examples/... which depends on the assembler cwd; the
    Makefile now passes -Wa,-I$(TOP) so the path is relative to the repo root
    (same pattern as the boot splash asset)."""
    cid = "l0_sound_asset_incbin"
    src = _read(TONE_C)
    mk = _read(PROJECT_MAKEFILE)
    asset = SOUND_DIR / "assets/sine_1khz_16k_mono_s16le.pcm"
    has_incbin = '.incbin \\"' in src
    repo_rel = ("examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/assets/"
                "sine_1khz_16k_mono_s16le.pcm") in src
    no_parent_path = "../examples/" not in src
    tone_part = src.split("#ifdef HWDEMO_AUDIO_MODE_SPEAKER", 1)[0]
    aligned = tone_part.count(".balign 16") == 2
    has_wa = "-Wa,-I$(TOP)" in mk
    size_ok = asset.is_file() and asset.stat().st_size == 32000
    record(ctx, cid, "check .incbin", ".incbin used", "yes" if has_incbin else "no",
           "ok" if has_incbin else "wrong", has_incbin)
    record(ctx, cid, "check path", "repo-relative asset path",
           "present" if repo_rel else "absent", "ok" if repo_rel else "wrong", repo_rel)
    record(ctx, cid, "check no cwd-relative path", "no ../examples/ prefix",
           "absent" if no_parent_path else "present",
           "ok" if no_parent_path else "wrong", no_parent_path)
    record(ctx, cid, "check alignment", "two .balign 16 around the tone payload",
           "%d found" % tone_part.count(".balign 16"),
           "ok" if aligned else "wrong", aligned)
    record(ctx, cid, "check assembler include path",
           "-Wa,-I$(TOP) emitted by the project Makefile",
           "present" if has_wa else "absent", "ok" if has_wa else "wrong", has_wa)
    record(ctx, cid, "check asset size", "assets/sine_1khz_16k_mono_s16le.pcm = 32000 B",
           "%d B" % (asset.stat().st_size if asset.is_file() else -1),
           "ok" if size_ok else "wrong", size_ok)
    ok = (has_incbin and repo_rel and no_parent_path and aligned and has_wa
          and size_ok)
    if not ok:
        return FAIL, ("asset linkage: incbin=%s rel=%s no_parent=%s align=%s "
                      "-Wa=%s size=%s" % (has_incbin, repo_rel, no_parent_path,
                                          aligned, has_wa, size_ok))
    return PASS, "asset linked once via .incbin, repo-relative, 16 B aligned"


def case_sound_speaker_asset(ctx):
    """Speaker mode uses its own converted 30 s asset, not the default loop.

    The supplied WAV is 44.1 kHz / 24-bit / stereo, while the verified ES8375
    path is 16 kHz / 16-bit / mono. The checked-in converter must produce the
    exact board-native PCM linked only under HWDEMO_AUDIO_MODE_SPEAKER; this
    case locks the source format, output size/hash and compile-time wiring."""
    cid = "l0_sound_speaker_asset"
    src = _read(TONE_C)
    header = _read(SOUND_DIR / "demo_audio_speaker_core.h")
    pcm = SOUND_DIR / "assets/speaker_1khz_16k_mono_s16le_30s.pcm"
    wav = SOUND_DIR / "assets/21. 1KHzL-0dB-30s.wav"
    script = SOUND_DIR / "tools/convert_speaker_wav.py"
    speaker_marker = "#ifdef HWDEMO_AUDIO_MODE_SPEAKER"
    speaker_part = src.split(speaker_marker, 1)[1] if speaker_marker in src else ""
    include_shared = '#include "demo_audio_speaker_core.h"' in src
    incbin_ok = (
        'assets/speaker_1khz_16k_mono_s16le_30s.pcm' in speaker_part and
        '.incbin \\"' in speaker_part and
        speaker_part.count(".balign 16") == 2)
    uses_checks = (
        "demo_audio_speaker_pcm_len_valid(asset_len)" in speaker_part and
        "demo_audio_speaker_elapsed_ms(" in speaker_part)
    header_ok = (
        "DEMO_AUDIO_SPEAKER_SOURCE_RATE_HZ 44100u" in header and
        "DEMO_AUDIO_SPEAKER_SOURCE_BITS_PER_SAMPLE 24u" in header and
        "DEMO_AUDIO_SPEAKER_SOURCE_CHANNELS 2u" in header and
        "DEMO_AUDIO_SPEAKER_SAMPLE_RATE_HZ 16000u" in header and
        "DEMO_AUDIO_SPEAKER_BITS_PER_SAMPLE 16u" in header and
        "DEMO_AUDIO_SPEAKER_CHANNELS 1u" in header and
        "DEMO_AUDIO_SPEAKER_DURATION_MS 30000u" in header)
    pcm_bytes = pcm.read_bytes() if pcm.is_file() else b""
    pcm_ok = (
        len(pcm_bytes) == 960000 and
        hashlib.sha256(pcm_bytes).hexdigest() ==
        "b82c80fcdeaa3255b74fdffb531b2a3db531d53acf5a44bedcfd1173a7efd776")
    wav_head = b""
    wav_size = 0
    if wav.is_file():
        wav_size = wav.stat().st_size
        with wav.open("rb") as wav_file:
            wav_head = wav_file.read(44)
    wav_ok = (
        len(wav_head) == 44 and wav_head[:4] == b"RIFF" and
        wav_head[8:12] == b"WAVE" and
        int.from_bytes(wav_head[22:24], "little") == 2 and
        int.from_bytes(wav_head[24:28], "little") == 44100 and
        int.from_bytes(wav_head[34:36], "little") == 24 and
        wav_size == 7938044)
    script_ok = script.is_file()

    checks = (
        ("check shared header", include_shared, "demo_audio_es8375.c includes speaker core"),
        ("check speaker incbin", incbin_ok, "speaker asset linked only in speaker branch"),
        ("check runtime checks", uses_checks, "speaker branch validates length and measures elapsed"),
        ("check format constants", header_ok, "44.1k/24-bit/stereo -> 16k/16-bit/mono/30s"),
        ("check generated PCM", pcm_ok, "960000 B with frozen sha256"),
        ("check source WAV", wav_ok, "7938044 B, 44.1 kHz stereo 24-bit"),
        ("check converter", script_ok, "tools/convert_speaker_wav.py exists"),
    )
    for name, ok, expectation in checks:
        record(ctx, cid, name, expectation,
               "ok" if ok else "missing/mismatch", "ok" if ok else "wrong", ok)
    if not all(ok for _, ok, _ in checks):
        return FAIL, "speaker asset contract: " + ", ".join(
            name for name, ok, _ in checks if not ok)
    return PASS, ("speaker mode links the exact 30 s native PCM; source WAV format "
                  "and output hash are locked")


def case_atcmd_range_bound_matches_core(ctx):
    """The advertised range upper bound must equal the core's constant.

    The TEST branch advertises "(0-100)" while demo_audio_tone_core.h validates
    against DEMO_AUDIO_TONE_USER_VOLUME_MAX; the two must not drift apart
    (doc 6.3)."""
    at_src = _read(AT_CMD_C)
    core = _read(TONE_CORE_H)
    m_at = re.search(r'"\+TONEVOL: \(0-(\d+)\)"', at_src)
    m_core = re.search(r"#define\s+DEMO_AUDIO_TONE_USER_VOLUME_MAX\s+(\d+)", core)
    record(ctx, "l0_atcmd_range_bound_matches_core", "parse advertised bound",
           r'"+TONEVOL: (0-<N>)" literal',
           "N=%s" % (m_at.group(1) if m_at else "<missing>"),
           "ok" if m_at else "wrong", bool(m_at))
    record(ctx, "l0_atcmd_range_bound_matches_core", "parse core constant",
           "#define DEMO_AUDIO_TONE_USER_VOLUME_MAX <M>",
           "M=%s" % (m_core.group(1) if m_core else "<missing>"),
           "ok" if m_core else "wrong", bool(m_core))
    if not (m_at and m_core):
        return FAIL, "bound literal or core constant not found"
    if m_at.group(1) != m_core.group(1):
        return FAIL, ("advertised bound %s != DEMO_AUDIO_TONE_USER_VOLUME_MAX %s"
                      % (m_at.group(1), m_core.group(1)))
    return PASS, ("advertised range and core constant agree on %s"
                  % m_core.group(1))


def case_sound_feature_wiring(ctx):
    """demo_audio_es8375 must be a wired feature, not the only orphan.

    Before the merge its directory existed but nothing compiled it, which the
    wiring checker reported as the single unwired feature of the project. The
    merge makes the directory the one the switch points at, so this must stay
    10/10 and the module list must have no `README exists / not wired` row."""
    ok, detail = _run_gate(ctx, "l0_sound_feature_wiring", "sound feature wiring",
                           FEATURE_WIRING, ["--feature", "demo_audio_es8375"])
    return (PASS if ok else FAIL), "check_feature_wiring --feature demo_audio_es8375: %s" % detail


def case_mp3_unified(ctx):
    """One MP3 implementation, one AT table, one resource blob.

    Locks the 2026-11-23 merge (demo_mp3_stream.c became one implementation, the
    standalone demo and its AT table entry are gone, HWDEMO_MP3_STANDALONE_EN is
    rejected, and the only AT table stays in demo_atcmd.c), and the 2026-12-04
    move of that implementation to app/src/app_mp3: the handler is
    mp3_service_volume_atcmd now and the volume seam header is app/src/app_mp3/mp3_core.h."""
    cid = "l0_mp3_unified"
    mp3 = _strip_c_comments(_read(PROJECT_DIR / "app/src/app_mp3/mp3_service.c"))
    at = _strip_c_comments(_read(ATCMD_C))
    mk = _read(PROJECT_MAKEFILE)
    cfg = _read(PROJECT_CONFIG)
    tests_mk = _read(PROJECT_DIR / "tests/Makefile")
    menu = _strip_c_comments(_read(PROJECT_DIR / "app/src/common/app_menu.c"))
    res = _read(PROJECT_DIR / "app/src/app_mp3/demo_mp3_resources.c")
    header = _read(PROJECT_DIR / "app/src/app_mp3/mp3_service.h")
    core = _read(PROJECT_DIR / "app/src/app_mp3/mp3_core.h")
    app_arm = mk.find("else ifeq ($(BUILD_MODE), app)")

    old_files_gone = (not (PROJECT_DIR / "demo/src/demo_mp3_stream.c").exists()
                      and not (PROJECT_DIR / "demo/src/demo_mp3_standalone").exists())
    no_old_mapping = "mp3_standalone" not in tests_mk
    handler_in_mp3 = ("#if defined(DEMO_ATCMD_MP3_EN)" in mp3
                      and "mp3_service_volume_atcmd" in mp3)
    no_mp3_table = "liot_atcmd_register(" not in mp3
    hub_entry = 'LIOT_ATCMD("+MP3VOL", mp3_service_volume_atcmd)' in at
    no_old_handler = "standalone_mp3_volume_atcmd" not in at
    at_define_count = mk.count("-DDEMO_ATCMD_MP3_EN=1")
    # The player is an app now, so the AT define lives in the app arm.
    at_define_in_app = at_define_count == 1 and mk.find(
        "-DDEMO_ATCMD_MP3_EN=1") > app_arm >= 0
    volume_seam = ("app_audio_volume" in mp3
                   and "mp3_hw_volume_from_user" in core
                   and "audio_volume.h" in core
                   and "MP3_USER_VOLUME_MAX" in core)
    # Each project embeds only what is under its own assets/: the mp3 blob carries
    # the track and its cover, the salary blob carries the coin sample it plays.
    salary_res = _read(PROJECT_DIR / "app/src/app_salary/salary_resources.c")
    one_resource = (".incbin" in res
                    and "because of you_-12dB.mp3" in res
                    and ".incbin" not in mp3
                    and "g_salary_coin_mp3_start" not in res
                    and "g_salary_coin_mp3_start" in salary_res
                    and "app_salary/assets/coin_burst_44k.mp3" in salary_res)
    # Headless playback is an app bench build: APP_MP3_HEADLESS_EN mounts the
    # engine without the page and app_menu_init() starts the player task.
    headless = ("APP_MP3_HEADLESS_EN" in cfg
                and "-DAPP_MP3_HEADLESS_EN" in mk
                and "APP_MP3_HEADLESS_EN" in menu)
    bool_header = "#include <stdbool.h>" in header
    # Headless means "engine mounted, no page": the page object is mounted only
    # inside the APP_MP3_EN arm of the engine block, and the menu says so.
    page_only_with_player = (mk.find("mp3_page.o") > mk.find("ifeq ($(APP_MP3_EN), y)")
                             >= 0)
    headless_mounts_engine = ("MP3_ENGINE_EN := y" in mk
                              and "-DAPP_MP3_HEADLESS_EN" in mk)
    main_once = (page_only_with_player and headless_mounts_engine
                 and "mp3 headless engine mounted" in menu)
    no_blocking = "Liot_AudioPlayMp3(" not in mp3
    loop_mode = "MP3_ERROR_RETRY_MS" in mp3 and "g_mp3.loop" in mp3

    checks = (
        ("legacy standalone sources gone", old_files_gone),
        ("host map has no mp3_standalone", no_old_mapping),
        ("AT handler lives in the mp3 service", handler_in_mp3),
        ("the mp3 service has no AT table", no_mp3_table),
        ("demo_atcmd.c owns +MP3VOL entry", hub_entry),
        ("old AT handler symbol gone", no_old_handler),
        ("one app-side DEMO_ATCMD_MP3_EN define", at_define_in_app),
        ("0-100 -> 0-70 volume seam shared", volume_seam),
        ("MP3 .incbin only in resources", one_resource),
        ("headless switch + entry wired", bool(headless)),
        ("the mp3 service header includes stdbool", bool_header),
        ("headless = engine without the page", main_once),
        ("no blocking Liot_AudioPlayMp3", no_blocking),
        ("headless loop/retry present", loop_mode),
    )
    for name, ok in checks:
        record(ctx, cid, name, "expected", "present" if ok else "missing",
               "ok" if ok else "wrong", ok)
    if not all(ok for _, ok in checks):
        return FAIL, "unified MP3 contract broken: %s" % (
            ", ".join(name for name, ok in checks if not ok))
    return PASS, "single demo_mp3 implementation, table, volume seam and resource"


def case_atcmd_app_scrshot(ctx):
    """AT+SCRSHOT: the device-side frame capture, and the guard that keeps it out.

    Three things can silently break this command and none of them would show up
    in a compile: the handler stops being registered, the switch starts defaulting
    on (a default build would then carry an AT command and sample every flush), or
    the file loses its own guard - app/src is compiled as a directory, so an
    unguarded file drags ui_scrshot.h back into every build."""
    shot = _read(PROJECT_DIR / "app/src/common/app_scrshot_at.c")
    # The table moved out of the handler file: app mode registers from
    # app/src/common/app_atcmd.c, the counterpart of demo_atcmd.c.
    atcmd = _read(PROJECT_DIR / "app/src/common/app_atcmd.c")
    makefile = _read(PROJECT_MAKEFILE)
    lvgl = _read(PROJECT_DIR / "driver/src/lvgl/lvgl.c")
    combo = _read(APP_COMBO_PY)

    registered = 'LIOT_ATCMD("+SCRSHOT"' in atcmd
    registers = ("liot_atcmd_register(" in atcmd
                 and "LIOT_GetCustomer_ATtable_Size" in atcmd)
    # The handler stays with the feature; only the table moved.
    handler_present = "liot_app_atcmd_SCRSHOT" in shot
    guarded = shot.find("#if LVGL_SCRSHOT_EN") < shot.find('#include "ui_scrshot.h"')
    # Off unless the build asks: the app combo default and the Makefile's
    # else-branch are the two places that decide it.
    default_off = re.search(r'"LVGL_SCRSHOT_EN":\s*\("n"', combo) is not None
    makefile_off = "-DLVGL_SCRSHOT_EN=0" in makefile
    mounts_encoder = "$(UI_DIR)/ui_scrshot.o" in makefile
    flush_samples = ("#if LVGL_SCRSHOT_EN" in lvgl and "ui_scrshot_feed(" in lvgl
                     and "liot_lcd_write(" in lvgl)

    record(ctx, "l0_atcmd_app_scrshot", "check registration",
           'LIOT_ATCMD("+SCRSHOT", ...) in app_atcmd.c, handler in app_scrshot_at.c',
           "present",
           "present" if (registered and registers and handler_present) else "absent",
           registered and registers and handler_present)
    demo_atcmd = _read(PROJECT_DIR / "demo/src/demo_atcmd/demo_atcmd.c")
    legacy = ('LIOT_ATCMD("+SHOT"' in atcmd
              or 'LIOT_ATCMD("+SHOT"' in demo_atcmd)
    record(ctx, "l0_atcmd_app_scrshot", "check legacy name removed",
           'no LIOT_ATCMD("+SHOT", ...) row in app or demo tables',
           "absent", "present" if legacy else "absent", not legacy)
    record(ctx, "l0_atcmd_app_scrshot", "check include guarded",
           "#if LVGL_SCRSHOT_EN appears before #include ui_scrshot.h",
           "guarded", "guarded" if guarded else "unguarded", guarded)
    record(ctx, "l0_atcmd_app_scrshot", "check default off",
           "app combo default n and Makefile defines -DLVGL_SCRSHOT_EN=0",
           "off", "off" if (default_off and makefile_off) else "on",
           default_off and makefile_off)
    record(ctx, "l0_atcmd_app_scrshot", "check encoder mounted",
           "ui/ui_scrshot.o appears in the project Makefile",
           "mounted", "mounted" if mounts_encoder else "missing", mounts_encoder)
    record(ctx, "l0_atcmd_app_scrshot", "check flush samples",
           "lvgl.c samples ui_scrshot under the switch, next to liot_lcd_write",
           "sampled", "sampled" if flush_samples else "not sampled", flush_samples)
    single_emitter = ("ui_scrshot_emit_async(scale)" in shot
                      and "chars = ui_scrshot_emit(" not in shot)
    record(ctx, "l0_atcmd_app_scrshot", "check one emitter",
           "capture does not emit synchronously; ui_scrshot_emit_async is the only emitter",
           "one", "one" if single_emitter else "double", single_emitter)
    success_clears = ('s_scrshot_busy = 0;\n    liot_trace("+SCRSHOT: started'
                      in shot)
    record(ctx, "l0_atcmd_app_scrshot", "check busy clears on success",
           "the handler hands the busy state to the emitter after a successful start",
           "cleared", "stuck" if not success_clears else "cleared", success_clears)
    envelope = ("SCRSHOT_V1 %d %d RLE6 %d" in shot
                and "SCRSHOT_V1 END" in shot)
    record(ctx, "l0_atcmd_app_scrshot", "check unified envelope",
           "app emits the same SCRSHOT_V1 announce/trailer as the demo handlers",
           "same", "same" if envelope else "app-only", envelope)

    ok = (registered and registers and handler_present and guarded and default_off
          and makefile_off
          and mounts_encoder and flush_samples and not legacy
          and single_emitter and success_clears and envelope)
    return (PASS if ok else FAIL), (
        "registered=%s guarded=%s default_off=%s mounted=%s flush=%s legacy=%s "
        "emitter=%s busy=%s envelope=%s"
        % (registered and registers, guarded, default_off and makefile_off,
           mounts_encoder, flush_samples, legacy, single_emitter, success_clears,
           envelope))


def case_atcmd_app_touch(ctx):
    """AT+TOUCH: drive a product page from the host, on the same bench switch.

    The gap this closes: AT+UI feeds ui/ui_touch.c's ring, which only the ui_core
    page stack reads, so a product page's LVGL buttons could not be pressed from
    the host at all - testing the mp3 player needed a finger. AT+TOUCH pushes a
    sample onto the indev queue instead, the same queue the touch ISR fills.

    Four things can break it silently: the command leaves the customer table, the
    injector is built when the bench switch is off, the injector stops using the
    release-deferral the ISR uses (a fast tap then gets swallowed), or lvgl.c
    grows the function without the switch around it."""
    shot = _read(PROJECT_DIR / "app/src/common/app_scrshot_at.c")
    port_h = _read(PROJECT_DIR / "driver/src/lvgl/lvgl_port.h")
    lvgl = _read(PROJECT_DIR / "driver/src/lvgl/lvgl.c")

    atcmd = _read(PROJECT_DIR / "app/src/common/app_atcmd.c")
    registered = ("LIOT_ATCMD(\"+TOUCH\"" in atcmd.replace("'", '"')
                  and "liot_app_atcmd_TOUCH" in shot)
    swipe = ("LIOT_ATCMD(\"+SWIPE\"" in atcmd.replace("'", '"')
             and "liot_app_atcmd_SWIPE" in shot
             and "lvgl_port_inject_touch_move" in shot
             and "lvgl_port_inject_touch_move" in port_h)
    guarded_in_port = re.search(
        r"#if defined\(LVGL_SCRSHOT_EN\) && LVGL_SCRSHOT_EN\s*\n[^#]*lvgl_port_inject_touch",
        port_h) is not None
    deferred_release = ("g_touch_release_pending = true" in lvgl
                        and "lvgl_port_inject_touch" in lvgl
                        and "LIOT_TP_EVT_DOWN" in lvgl)
    guarded_in_port_c = re.search(
        r"#if defined\(LVGL_SCRSHOT_EN\) && LVGL_SCRSHOT_EN\s*\n(?:.|\n)*?bool lvgl_port_inject_touch",
        lvgl) is not None

    checks = (
        ("registered in the customer table", registered),
        ("AT+SWIPE registered and using the move injector", swipe),
        ("declared only under the bench switch", guarded_in_port),
        ("defined only under the bench switch", guarded_in_port_c),
        ("release goes through the ISR's deferral", deferred_release),
    )
    for name, ok in checks:
        record(ctx, "l0_atcmd_app_touch", name, "expected", "present" if ok else "missing",
               "ok" if ok else "wrong", ok)
    if not all(ok for _, ok in checks):
        return FAIL, "AT+TOUCH contract broken: %s" % (
            ", ".join(name for name, ok in checks if not ok))
    return PASS, "AT+TOUCH drives the indev queue, bench switch only, ISR release path"


def case_uiat_switch_and_table(ctx):
    """AT+UI is a bench capability, and five things have to agree.

    The switch defaults to n - an image where anyone with an AT prompt can press
    the screen is a bench tool, never a product. The table row sits behind
    DEMO_ATCMD_UI_EN, the object is mounted under the two-level AT gate with both
    defines, the screenshot chain keeps one owner and puts the bench handler
    last (so an existing meter/keymon image is unchanged), and the dead
    geometry query is removed. The injector itself must still be off by default
    inside ui_touch.c, so a build that forgets the switch gets a no-op rather
    than a hole.
    """
    cid = "l0_uiat_switch_and_table"

    cfg = _read(PROJECT_CONFIG)
    matched = re.search(r"^HWDEMO_ATCMD_UI_EN\s*\?=\s*(\S+)", cfg, re.M)
    default = matched.group(1) if matched else None
    default_off = default == "n"
    record(ctx, cid, "read switch default", "HWDEMO_ATCMD_UI_EN ?= n",
           "default=%s" % (default,), "ok" if default_off else "wrong", default_off)

    hub = _read(ATCMD_C)
    row = 'LIOT_ATCMD("+UI", ui_control_at_ui)'
    row_at = hub.find(row)
    prefix = hub[:row_at] if row_at >= 0 else ""
    guarded = (row_at >= 0
               and prefix.rfind("#if defined(DEMO_ATCMD_UI_EN)")
               > prefix.rfind("#endif"))
    record(ctx, cid, "check table row", "%s behind its #if" % row,
           "row=%d guarded=%s" % (row_at, guarded),
           "ok" if guarded else "wrong", guarded)

    chain_meter = hub.find("#define DEMO_SCRSHOT_HANDLER demo_audio_meter_screen_atcmd")
    chain_keymon = hub.find("#define DEMO_SCRSHOT_HANDLER demo_button_touchkey_screen_atcmd")
    chain_ui = hub.find("#define DEMO_SCRSHOT_HANDLER ui_control_at_scrshot")
    chain_ok = chain_ui >= 0 and all(
        item < chain_ui for item in (chain_meter, chain_keymon) if item >= 0)
    record(ctx, cid, "check screenshot owner",
           "the bench handler is the last DEMO_SCRSHOT_HANDLER branch",
           "meter=%d keymon=%d ui=%d" % (chain_meter, chain_keymon, chain_ui),
           "ok" if chain_ok else "wrong", chain_ok)

    makefile = _read(PROJECT_MAKEFILE)
    mounts = "$(UI_DIR)/ui_control_at.o" in makefile
    at_define = "-DDEMO_ATCMD_UI_EN=1" in makefile
    inject_define = "-DDEMO_UI_INJECT_EN=1" in makefile
    gate_ok = mounts and at_define and inject_define
    record(ctx, cid, "check mount and defines",
           "ui_control_at.o + -DDEMO_ATCMD_UI_EN=1 + -DDEMO_UI_INJECT_EN=1",
           "mount=%s at=%s inject=%s" % (mounts, at_define, inject_define),
           "ok" if gate_ok else "wrong", gate_ok)

    control_h = _read(PROJECT_DIR / "ui/ui_control_at.h")
    control_c = _read(PROJECT_DIR / "ui/ui_control_at.c")
    geometry_removed = all(token not in control_c + control_h for token in (
        "ui_control_at_box", "ui_control_at_page", "AT+UI=box", "DEMO_UI_PAGE_",
    ))
    record(ctx, cid, "check dead geometry query removed",
           "AT+UI has no box/page geometry path",
           "removed" if geometry_removed else "still present",
           "ok" if geometry_removed else "wrong", geometry_removed)

    touch = _read(PROJECT_DIR / "ui/ui_touch.c")
    inject_default_off = re.search(
        r"#ifndef DEMO_UI_INJECT_EN\s*\n#define DEMO_UI_INJECT_EN\s+\(0\)", touch)
    app_pages = [
        _read(PROJECT_DIR / "app/src" / name / source)
        for name, source in (
            ("app_pomodoro", "pomodoro_ui.c"),
            ("app_quiz", "quiz_ui.c"),
            ("app_tetris", "tetris_ui.c"),
        )
    ]
    no_app_hook = not any("ui_control_at_service" in text or
                          "ui_control_at.h" in text for text in app_pages)
    guarded_ok = inject_default_off is not None and no_app_hook
    record(ctx, cid, "check injector stays off by default",
           "ui_touch.c defaults DEMO_UI_INJECT_EN to 0; app pages carry no demo bench hook",
           "inject_default=%s app_hook=%s" % (inject_default_off is not None,
                                                not no_app_hook),
           "ok" if guarded_ok else "wrong", guarded_ok)

    shot_src = _read(PROJECT_DIR / "ui/ui_control_at.c")
    envelope = ("SCRSHOT_V1 %d %d RLE6" in shot_src
                and "SCRSHOT_V1 END" in shot_src)
    record(ctx, cid, "check screenshot envelope",
           "ui_control emits the shared SCRSHOT_V1 announce/trailer",
           "same" if envelope else "missing", "ok" if envelope else "wrong",
           envelope)

    if not default_off:
        return FAIL, "HWDEMO_ATCMD_UI_EN does not default to n: %s" % (default,)
    if not guarded:
        return FAIL, "the +UI table row is not behind DEMO_ATCMD_UI_EN"
    if not chain_ok:
        return FAIL, "the bench screenshot handler is not the last branch"
    if not gate_ok:
        return FAIL, ("ui_control_at.o is not mounted with both defines "
                      "(mount=%s at=%s inject=%s)"
                      % (mounts, at_define, inject_define))
    if not geometry_removed:
        return FAIL, "the dead AT+UI geometry query is still present"
    if not guarded_ok:
        return FAIL, ("the injector is not off by default or an app page still "
                      "carries the demo bench hook (inject_default=%s app_hook=%s)"
                      % (inject_default_off is not None, not no_app_hook))
    if not envelope:
        return FAIL, "ui_control_at.c does not emit the shared screenshot envelope"
    return PASS, ("AT+UI defaults off, table row guarded, one screenshot owner "
                  "(bench last), object + both defines mounted, injector off by "
                  "default, app pages free of the demo bench hook, envelope shared")


def case_app_atcmd_single_table(ctx):
    """App mode has one AT registration point, and it is not the capture file.

    demo mode always had demo_atcmd.c: one table, one registration, the place a
    new command goes. App mode used to keep its customer table inside
    app_scrshot_at.c, so any app-side AT command meant editing the frame-capture
    file (docs/app-framework-plan.md P3). The table now lives in app_atcmd.c.
    """
    atcmd_src = _read(PROJECT_DIR / "app/src/common/app_atcmd.c")
    shot = _read(PROJECT_DIR / "app/src/common/app_scrshot_at.c")
    main = _read(PROJECT_DIR / "app/src/user_main.c")

    table_here = ("LIOT_GetCustomer_ATtable_Size" in atcmd_src
                  and "liot_atcmd_register(" in atcmd_src)
    shot_has_no_table = ("liot_atcmd_register(" not in shot
                         and "LIOT_ATCMD(" not in shot)
    main_calls_it = "app_atcmd_init()" in main
    # The whole file stays under the bench switch: an empty table is never
    # registered, so a product build is byte-for-byte what it was. rfind, because
    # the file's own comment names liot_atcmd_register() above the switch.
    guarded = (0 <= atcmd_src.find("#if LVGL_SCRSHOT_EN")
               < atcmd_src.rfind("liot_atcmd_register("))
    # One definition in the whole app tree.
    definitions = [p for p in (PROJECT_DIR / "app").rglob("*.c")
                   if "int LIOT_GetCustomer_ATtable_Size" in p.read_text(encoding="utf-8", errors="ignore")]

    checks = (
        ("table and registration live in app_atcmd.c", table_here),
        ("the capture file has no table", shot_has_no_table),
        ("user_main calls the table's init", main_calls_it),
        ("the table stays under the bench switch", guarded),
        ("exactly one definition in app/", len(definitions) == 1),
    )
    for name, ok in checks:
        record(ctx, "l0_app_atcmd_single_table", name, "expected",
               "present" if ok else "missing", "ok" if ok else "wrong", ok)
    if not all(ok for _, ok in checks):
        return FAIL, "app AT table contract broken: %s" % (
            ", ".join(name for name, ok in checks if not ok))
    return PASS, "one app AT table, under the bench switch, handlers stay with their feature"


def case_app_ui_input_separation(ctx):
    """App pages use the shell's LVGL input through an app-owned bridge only.

    Demo touch input (ui_touch/ui_swipe) and the old shared ui_input bridge must
    not remain in the product tree. The source check is paired with the app and
    simulator builds; this case catches accidental re-imports cheaply.
    """
    cid = "l0_app_ui_input_separation"
    core = PROJECT_DIR / "ui"
    app = PROJECT_DIR / "app/src"
    bridge_h = app / "common/app_ui_input.h"
    bridge_c = app / "common/app_ui_input.c"
    pages = [app / "app_pomodoro/pomodoro_ui.c", app / "app_quiz/quiz_ui.c",
             app / "app_tetris/tetris_ui.c",
             app / "app_pomodoro/pomodoro_settings.c"]
    texts = [_read(p) for p in pages]
    old_absent = not (core / "ui_input.h").exists() and not (core / "ui_input.c").exists()
    pages_clean = all(re.search(r"\bui_input\b", text) is None and
                      "app_ui_input_attach_bridge(" in text for text in texts)
    bridge_present = bridge_h.is_file() and bridge_c.is_file()
    make = _read(PROJECT_MAKEFILE)
    sim = _read(PROJECT_DIR / "sim/tools/build.py")
    wiring = ("ui_input.o" not in make and
              "app_ui_input_attach_bridge" in _read(bridge_h) and
              "app_ui_input.c" in sim and
              '"ui_input.c"' not in sim)
    checks = (
        ("old shared ui_input removed", old_absent),
        ("app pages use the app bridge", pages_clean),
        ("app bridge is present", bridge_present),
        ("app and simulator wiring is updated", wiring),
    )
    for name, ok in checks:
        record(ctx, cid, name, "expected", "present" if ok else "missing",
               "ok" if ok else "wrong", ok)
    if not all(ok for _, ok in checks):
        return FAIL, "app UI input separation broken: %s" % (
            ", ".join(name for name, ok in checks if not ok))
    return PASS, "app pages use the app-owned LVGL input bridge; shared ui_input is gone"


CASES = [
    Case("l0_atcmd_tonevol_registered", "L0", case_atcmd_tonevol_registered),
    Case("l0_atcmd_name_consistent", "L0", case_atcmd_name_consistent),
    Case("l0_atcmd_rejects_out_of_range", "L0", case_atcmd_rejects_out_of_range),
    Case("l0_atcmd_init_once", "L0", case_atcmd_init_once),
    Case("l0_atcmd_switch_guard", "L0", case_atcmd_switch_guard),
    Case("l0_es8375_switch_default", "L0", case_es8375_switch_default),
    Case("l0_es8375_audio_priority", "L0", case_es8375_audio_priority),
    Case("l0_atcmd_read_branch", "L0", case_atcmd_read_branch),
    Case("l0_atcmd_test_branch", "L0", case_atcmd_test_branch),
    Case("l0_atcmd_set_rejects_nonnumeric", "L0", case_atcmd_set_rejects_nonnumeric),
    Case("l0_atcmd_default_branch_errors", "L0", case_atcmd_default_branch_errors),
    Case("l0_atcmd_single_registration", "L0", case_atcmd_single_registration),
    Case("l0_atcmd_names_unique", "L0", case_atcmd_names_unique),
    Case("l0_atcmd_compile_switches", "L0", case_atcmd_compile_switches),
    Case("l0_tone_core_seam_shared", "L0", case_tone_core_seam_shared),
    Case("l0_sound_mode_switch", "L0", case_sound_mode_switch),
    Case("l0_sound_dedup_single_impl", "L0", case_sound_dedup_single_impl),
    Case("l0_sound_asset_incbin", "L0", case_sound_asset_incbin),
    Case("l0_sound_speaker_asset", "L0", case_sound_speaker_asset),
    Case("l0_atcmd_range_bound_matches_core", "L0", case_atcmd_range_bound_matches_core),
    Case("l0_sound_feature_wiring", "L0", case_sound_feature_wiring),
    Case("l0_mp3_unified", "L0", case_mp3_unified),
    Case("l0_atcmd_app_scrshot", "L0", case_atcmd_app_scrshot),
    Case("l0_atcmd_app_touch", "L0", case_atcmd_app_touch),
    Case("l0_app_atcmd_single_table", "L0", case_app_atcmd_single_table),
    Case("l0_app_ui_input_separation", "L0", case_app_ui_input_separation),
    Case("l0_uiat_switch_and_table", "L0", case_uiat_switch_and_table),
]
