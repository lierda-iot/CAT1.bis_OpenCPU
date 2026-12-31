#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L3 hardware-in-the-loop cases for the L_CT4IT02_1698W autotest line.

The module is talked to over the USB AT port ("Lierda At Port", always
found by description, never by a hard-coded COM number). Every case records
a step-by-step evidence trail on ``ctx.evidence[case_id]`` (list of
common.Step) plus raw files under the report's evidence/ directory; the
orchestrator renders them into process-log.md.

Golden samples are module measurements (2026-10-15, identity re-measured
2026-11-23 after the base package moved to upstream V0107 Patch05):

    ATI        -> Lierda / NT26F9D0 / Revision: V1.7.5.0 / CustRevision: appV01
    AT+CGMR    -> +CGMR: F9D_A_V0101-1.7.5.0_appV01  (2026-11-23)
    boot log   -> [tone-1khz] AudioInit ret=0 len=32000
                  [tone-1khz] volume=50 sw ret=0 codec ret=0
                  [tone-1khz] loop=N play ret=0   (>= 3, N increasing)
    AT+TONEVOL -> ?/=/?? matrix; out-of-range rejected with ERROR

Battery-ADC samples come from a fresh flash of the demo build with
HWDEMO_BATTERY_ADC_EN=y and no battery attached (measured 2026-10-21):

    boot log   -> [bat_adc] demo start board=L_CT4IT02_1698W en_pin=PIN25
                  [bat_adc] en_pad=51 en_gpio=26
                  [bat_adc] divider=2/1
                  [bat_adc] adc_pin=PIN96 channel=1 curve=15
                  [bat_adc] switch ready module pin 25 (pad 51, gpio 26), idle low
                  [bat_adc] vbat=0mV filtered=0mV pct=0%
                  [bat_adc] level=EMPTY vadc=0mV
                  [bat_adc] spread=[0,0]mV baseline=0mV
                  [bat_adc] aio=0mV ret=0 aio_ret=0
                  [bat_adc] warning: vbat=0mV below 3000mV, battery likely
                            empty or disconnected

Which demo is on the module depends on the build switches. The boot-log and
TONEVOL cases therefore assert what the running firmware actually contains:
the battery lines are mandatory for the battery-enabled build, and the tone
assertions only run when "[tone-1khz]" is present in the capture (otherwise
they are recorded as a not-in-this-build step, never as a pass).

Failure classes (plan section 6.4):
    env_error   environment/operation problem (port missing or busy,
                capture/burn helper failure, USB re-enumeration timeout)
    test_fail   firmware behaviour contradicts an assertion
    infra_error harness bug (run_case turns exceptions into error anyway)

The first two boot-log lines ("standalone demo start" / "AT ready") are
deliberately NOT asserted: the PC holds no serial port during USB
re-enumeration, so they are always lost (closed-loop report section 6.2).
"""

import re
import subprocess
import sys
import time
from pathlib import Path

import common
from common import (AT_PORT_DESC, ERROR, FAIL, PASS, SKIP, Case, Step,
                    FLASH_CLI_DIR, GCCOUT_DIR, PKG_NAME)

# Golden strings (measured on the golden sample, see module docstring).
# Loaded from golden.json so the golden samples live in one place with their
# provenance (优化计划 B3); falls back to the inline constants if the file
# is unavailable.
try:
    _GOLDEN = common.load_golden()
except Exception:
    _GOLDEN = None


def _golden(path, default):
    """Golden value at `path`, or `default` when golden.json lacks it.

    Missing keys fall back instead of raising: golden.json is data, and a
    stale copy must not take the whole L3 layer down (优化计划 B3)."""
    node = _GOLDEN
    if not node:
        return default
    try:
        for key in path:
            node = node[key]
    except (KeyError, TypeError, IndexError):
        return default
    return node


ATI_GOLDEN = _golden(("at", "ati"), "Revision: V1.7.5.0")
CGMR_GOLDEN = _golden(("at", "cgmr"),
                     "+CGMR: F9D_A_V0101-1.7.5.0_appV01")
BOOT_AUDIOINIT = _golden(("boot", "audio_init"), "[tone-1khz] AudioInit ret=0 len=32000")
BOOT_VOLUME = _golden(("boot", "volume"), "[tone-1khz] volume=50 sw ret=0 codec ret=0")
TONEVOL_SET_LOG = _golden(("boot", "set_log"), "[tone-1khz] AT volume set=30")

# Battery-ADC demo golden lines (measured 2026-10-21, no battery attached).
# Only the identity/configuration lines are asserted unconditionally; the
# voltage-bearing lines depend on the battery actually wired to the board and
# are recorded as advisory steps instead.
TONE_PREFIX = "[tone-1khz]"
BATTERY_PREFIX = "[bat_adc]"
BATTERY_START = _golden(("boot", "battery_start"),
                        "[bat_adc] demo start board=L_CT4IT02_1698W source=vbat")
BATTERY_SWITCH = _golden(("boot", "battery_switch"),
                         "[bat_adc] vbat channel ready (internal 6/32, no switch)")
# Configuration lines that follow the start banner (no hardware dependency).
# They depend on the compile-time source (HWDEMO_BATTERY_ADC_SRC), so they come
# from the golden file: vbat prints channel=VBAT/divider=6/32, aio prints
# en_pad/en_gpio/divider=2/1/adc_pin.
BATTERY_CONFIG_LINES = tuple(_golden(("boot", "battery_config"), (
    "[bat_adc] channel=VBAT divider=6/32 window=2800-4300mV",
    "[bat_adc] curve=15 period=3000ms",
)))
# A failure the demo reports about itself; never acceptable in a boot log.
BATTERY_FAIL_LINES = (
    "[bat_adc] sample failed",
    "[bat_adc] hardware init failed",
)

# Boot splash demo (HWDEMO_BOOT_SPLASH_EN): one module, two build modes.
# Static prints the frame/paint/tag evidence and a 2 s reprint; GIF prints its
# canvas geometry once and then one loop line per animation loop. The start
# banners (`demo start mode=...`) are printed at t=0 and are lost with the USB
# re-enumeration, so only the later evidence lines are hard assertions.
SPLASH_PREFIX = "[boot-splash]"
SPLASH_STATIC_MODE = "[boot-splash] mode=static"
SPLASH_GIF_MARK = "[boot-splash] demo start mode=gif"
SPLASH_STATIC_START = _golden(("boot", "splash_static_start"),
                              "[boot-splash] demo start mode=static")
SPLASH_GIF_START = _golden(("boot", "splash_gif_start"),
                           "[boot-splash] demo start mode=gif")
SPLASH_STATIC_FRAME = _golden(
    ("boot", "splash_static_frame"),
    "[boot-splash] mode=static frame=360x360 bytes=259200")
SPLASH_STATIC_PAINTED = _golden(
    ("boot", "splash_static_painted"),
    "[boot-splash] painted=1 bytes=259200 err=0")
SPLASH_STATIC_TAG_PREFIX = _golden(
    ("boot", "splash_static_tag_prefix"),
    "[boot-splash] mode=static tag=")
SPLASH_GIF_TAG_PREFIX = _golden(
    ("boot", "splash_gif_tag_prefix"), "[boot-splash] tag=")
# A failure the demo reports about itself; never acceptable in a boot log.
SPLASH_FAIL_LINES = (
    "[boot-splash] lcd init failed",
    "[boot-splash] asset size=",
    "[boot-splash] paint failed",
    "[boot-splash] GifD_Create failed",
    "[boot-splash] GifD_DecodeInfo failed",
    "[boot-splash] gif size rejected",
    "[boot-splash] layout rejected",
    "[boot-splash] canvas alloc failed",
    "[boot-splash] set canvas failed",
    "[boot-splash] first decode failed",
    "[boot-splash] decode failed",
    "[boot-splash] restart failed",
    "[boot-splash] white fill failed",
    "[boot-splash] playback stopped",
)

# AT+TONEVOL matrix (name, command, expected reply fragment).
TONEVOL_STEPS = tuple(tuple(x) for x in _golden(("tonevol_steps",), (
    ("read default volume", "AT+TONEVOL?", "+TONEVOL: 50"),
    ("read supported range", "AT+TONEVOL=?", "+TONEVOL: (0-100)"),
    ("set volume 30", "AT+TONEVOL=30", "OK"),
    ("read back 30", "AT+TONEVOL?", "+TONEVOL: 30"),
    ("reject out-of-range 101", "AT+TONEVOL=101", "ERROR"),
    ("value kept after reject", "AT+TONEVOL?", "+TONEVOL: 30"),
)))

# The value the matrix restores at the end, so a rerun starts from the
# documented default (DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT in demo_audio_tone_core.h).
TONEVOL_RESTORE_CMD = "AT+TONEVOL=%s" % TONEVOL_STEPS[0][2].replace(
    "+TONEVOL: ", "")

# Negative boot markers: a firmware crash must fail, not pass on the first
# few golden lines (delivery self-check: no panic / reboot loop;
# 优化计划 A2).
PANIC_PATTERNS = (
    "panic", "assert failed", "reboot reason", "fault handler",
    "exception", "stack overflow", "watchdog",
)

# The app-mode firmware (baji) prints a historical boot-reason record on every
# boot; its `name=panic class=panic` fields describe the boot BEFORE this one,
# so they are not evidence of a crash in the run being asserted. Measured
# example (2026-10-21, app firmware):
#   [baji_mark] PREV_BOOT_REASON boot_count=185 reason=7 name=panic class=panic ...
# The powerup line prints the reason vocabulary, e.g. "ret=0 (wdg=5 panic=7)";
# those are the codes the reason *could* be, not an event, so the legend is
# exempt alongside the historical PREV_BOOT_REASON record.
PANIC_EXEMPT_MARKERS = ("prev_boot_reason", "wdg=", "panic=7)")

BOOT_CAPTURE_SECONDS = 25
REENUM_TIMEOUT_S = 40
FLASH_EXIT_PROBE = 4  # flash.py: probe failed before any flash writes.


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _record(ctx, case_id, name, action, expect, actual, ok):
    """Append one evidence step for the process-log report."""
    ctx.evidence.setdefault(case_id, []).append(
        Step(name, action, expect, actual, bool(ok)))


def _evidence_path(ctx, name):
    base = Path(ctx.evidence_dir) if ctx.evidence_dir else Path(".")
    base.mkdir(parents=True, exist_ok=True)
    return base / name


def _gate(ctx):
    """Return an env-error string when L3 cannot run, else None.

    Also lazily resolves ctx.at_port by description so the cases stay
    runnable stand-alone (without the orchestrator's pre-check)."""
    if ctx.l3_env_error:
        return ctx.l3_env_error
    if not ctx.at_port:
        ctx.at_port = common.find_port(AT_PORT_DESC)
        if not ctx.at_port:
            ctx.l3_env_error = (
                'no "%s" found; connect the module '
                "(tools/flashtools/flash_cli/list_ports.py --lierda-only)" % AT_PORT_DESC)
            return ctx.l3_env_error
    return None


def _read_reply(ser, timeout=5.0, grace=0.3):
    """Read until a standalone OK/ERROR terminator, then keep reading for a
    short grace period. Thin wrapper over common.read_reply (B1)."""
    return common.read_reply(ser, timeout=timeout, grace=grace)


def _drain(ser, seconds):
    """Collect whatever the module prints for `seconds` (log evidence)."""
    chunks = []
    deadline = time.time() + seconds
    while time.time() < deadline:
        data = ser.read(4096)
        if data:
            chunks.append(data.decode("utf-8", errors="replace"))
    return "".join(chunks)


def _run_helper(cmd, timeout):
    """Run a tools/flashtools helper with the same interpreter and capture
    merged stdout/stderr as bytes (decoded with errors=replace by callers)."""
    return common.run_cmd_raw(cmd, timeout=timeout)


def _expect_matches(expect, reply):
    if expect == "OK":
        return "OK" in reply and "ERROR" not in reply
    if expect == "ERROR":
        return "ERROR" in reply
    return expect in reply


def _list_burn_ports():
    """Find all AT and QDL ports so an ambiguous recovery can be refused."""
    import serial.tools.list_ports as list_ports
    at_ports, qdl_ports = [], []
    for p in list_ports.comports():
        desc = p.description or ""
        if AT_PORT_DESC in desc:
            at_ports.append(p.device)
        elif common.is_qdl_description(desc):
            qdl_ports.append(p.device)
    return at_ports, qdl_ports


# ---------------------------------------------------------------------------
# environment pre-check (plan section 6.4)
# ---------------------------------------------------------------------------

def precheck(ctx):
    """L3 environment pre-check: pyserial available, "Lierda At Port" found
    by description, port openable. An explicit ctx.at_port (--port) is
    trusted but still verified openable. Returns (ok, at_port, reason)."""
    try:
        import serial  # noqa: F401  (pyserial availability)
        import serial.tools.list_ports as list_ports
    except ImportError as exc:
        return False, "", ("pyserial not available: %s "
                           "(python -m pip install pyserial)" % exc)
    if ctx.at_port:
        # explicit override (--port): trust the caller, verify it opens
        try:
            with serial.Serial(ctx.at_port, 115200, timeout=0.5):
                pass
        except serial.SerialException as exc:
            return False, ctx.at_port, (
                "port %s cannot be opened: %s (held by another app?)"
                % (ctx.at_port, exc))
        return True, ctx.at_port, ""
    port = None
    for p in list_ports.comports():
        if AT_PORT_DESC in (p.description or ""):
            port = p.device
            break
    if not port:
        return False, "", ('no "%s" found; connect the module '
                           "(list_ports.py --lierda-only)" % AT_PORT_DESC)
    try:
        with serial.Serial(port, 115200, timeout=0.5):
            pass
    except serial.SerialException as exc:
        return False, port, "port %s cannot be opened: %s (held by another app?)" % (
            port, exc)
    return True, port, ""


# ---------------------------------------------------------------------------
# cases
# ---------------------------------------------------------------------------

def case_port_model(ctx):
    """Ports are identified by description, never by a hard-coded COM
    number (closed-loop report section 10)."""
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    import serial.tools.list_ports as list_ports
    ports = [(p.device, p.description or "") for p in list_ports.comports()]
    lierda = ["%s | %s" % (d, desc) for d, desc in ports
              if "Lierda" in desc or "Silicon Labs" in desc]
    matched = [d for d, desc in ports if AT_PORT_DESC in desc]
    _record(ctx, "hil_port_model", "enumerate serial ports",
            "serial.tools.list_ports.comports()",
            'ports whose description contains "Lierda"/"Silicon Labs"',
            "\n".join(lierda) if lierda else "(none)", bool(lierda))
    _record(ctx, "hil_port_model", "match AT port by description",
            'description contains "%s"' % AT_PORT_DESC,
            "the AT port resolves to exactly one device",
            "matched: %s (COM number recorded, never hard-coded)" % (
                ", ".join(matched) if matched else "none"),
            bool(matched))
    if not matched:
        return FAIL, 'no port whose description contains "%s"' % AT_PORT_DESC
    ctx.at_port = matched[0]
    return PASS, ('at port %s matched by description "%s"; '
                  "COM number recorded only" % (matched[0], AT_PORT_DESC))


def case_at_identity(ctx):
    """ATI / AT+CGMR golden strings identify the firmware on the module."""
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    import serial
    try:
        with serial.Serial(ctx.at_port, 115200, timeout=0.2) as ser:
            ser.reset_input_buffer()
            ser.write(b"ATI\r\n")
            ati = _read_reply(ser)
            ser.reset_input_buffer()
            ser.write(b"AT+CGMR\r\n")
            cgmr = _read_reply(ser)
    except serial.SerialException as exc:
        return ERROR, "serial error on %s: %s" % (ctx.at_port, exc)
    ok_ati = ATI_GOLDEN in ati
    _record(ctx, "hil_at_identity", "send ATI", "ATI", ATI_GOLDEN,
            ati.strip() or "(no reply)", ok_ati)
    ok_cgmr = CGMR_GOLDEN in cgmr
    _record(ctx, "hil_at_identity", "send AT+CGMR", "AT+CGMR", CGMR_GOLDEN,
            cgmr.strip() or "(no reply)", ok_cgmr)
    if not (ok_ati and ok_cgmr):
        return FAIL, ("identity mismatch (ATI ok=%s, CGMR ok=%s); "
                      "wrong firmware on the module?" % (ok_ati, ok_cgmr))
    ctx.fw = _extract_fw(cgmr)
    return PASS, "firmware %s; ATI/CGMR golden strings matched" % (
        ctx.fw or "unknown")


def _extract_fw(cgmr_text):
    match = re.search(r"\+CGMR:\s*(\S+)", cgmr_text)
    return match.group(1) if match else ""


def _panic_hits(text):
    """Panic/reboot markers in a boot log, minus the historical record.

    The app firmware prints `[baji_mark] PREV_BOOT_REASON ... name=panic
    class=panic` describing the boot *before* this one; that line is not
    evidence of a crash now (measured 2026-10-21). Every other line is
    scanned as before, so a real panic still fails."""
    hits = []
    for line in text.lower().splitlines():
        if any(exempt in line for exempt in PANIC_EXEMPT_MARKERS):
            continue
        for pattern in PANIC_PATTERNS:
            if pattern in line and pattern not in hits:
                hits.append(pattern)
    return hits


def _capture_boot_log(ctx, case_id, ev_name, attempts=4):
    """Reset the module and capture its boot log into evidence/.

    The module re-enumerates USB on reset, so the device name can change while
    the capture runs: capture_log.py resolves the AT port once and then reopens
    that same name, so a renamed port yields an empty capture. The port is
    therefore re-resolved by description before every attempt (never a
    hard-coded COM number), and an empty or failed attempt is retried: an
    empty capture is a re-enumeration race that has nothing to do with the
    firmware, and it measured at roughly 55% success per attempt
    (2026-10-29), so the case retries instead of failing a healthy build.

    Returns (out, ev_path, error_reason); error_reason is set when the helper
    could not run (env error), in which case out is ""."""
    ev_path = _evidence_path(ctx, ev_name)
    if ev_path.exists():
        ev_path.unlink()
    _record(ctx, case_id, "reset + capture boot log",
            "capture_log.py --reset --seconds %d --out evidence/%s" % (
                BOOT_CAPTURE_SECONDS, ev_path.name),
            "helper exits 0 and streams the boot banner", "(running...)", True)

    proc = None
    payload = b""
    ports_tried = []
    attempt_sizes = []
    for attempt in range(1, attempts + 1):
        # Re-resolve the AT port by description: the reset re-enumerates USB and
        # the device name may come back different from the one we started with.
        port = common.find_port(AT_PORT_DESC) or ctx.at_port
        if port:
            ctx.at_port = port
        ports_tried.append(port or "-")
        # capture_log.py appends ("ab"), so clear the file per attempt: the
        # evidence then holds exactly one attempt, and the sizes below stay
        # per-attempt instead of cumulative.
        if ev_path.exists():
            ev_path.unlink()
        cmd = [sys.executable, str(FLASH_CLI_DIR / "capture_log.py"),
               "--port", port, "--reset",
               "--seconds", str(BOOT_CAPTURE_SECONDS), "--out", str(ev_path)]
        try:
            proc = _run_helper(cmd, timeout=BOOT_CAPTURE_SECONDS + 90)
        except subprocess.TimeoutExpired:
            return "", ev_path, "capture_log.py timed out (env)"
        except OSError as exc:
            return "", ev_path, "cannot run capture_log.py: %s" % exc
        # Judge by the bytes capture_log.py actually wrote to --out, never by
        # its stdout: the helper prints its own "[capture] ..." preamble, so
        # stdout is non-empty even when the capture itself was empty (measured
        # 2026-10-29: 269 stdout bytes, 0 evidence bytes).
        payload = ev_path.read_bytes() if ev_path.exists() else b""
        attempt_sizes.append(len(payload))
        if proc.returncode == 0 and payload.strip():
            break
        if attempt < attempts:
            _record(ctx, case_id,
                    "retry the capture (attempt %d captured %d bytes)"
                    % (attempt, len(payload)),
                    "re-resolve the AT port by description, then capture again",
                    "a non-empty boot log in evidence/%s" % ev_path.name,
                    "exit=%d, %d bytes on port %s"
                    % (proc.returncode, len(payload), port or "-"), True)
            time.sleep(3.0)

    out = payload.decode("utf-8", errors="replace")
    step = ctx.evidence[case_id][0]
    step.actual = "exit=%d, %d bytes captured on %s over %d attempt(s) %s "\
                  "(raw: evidence/%s)" % (
                      proc.returncode, len(payload), "/".join(ports_tried),
                      len(attempt_sizes), attempt_sizes, ev_path.name)
    step.ok = proc.returncode == 0 and bool(payload.strip())
    if proc.returncode != 0:
        return out, ev_path, ("capture_log.py exited %d (env: port/USB issue); "
                              "see evidence/%s" % (proc.returncode, ev_path.name))
    return out, ev_path, ""


def case_boot_log(ctx):
    """Reset the module and assert the boot banner of the flashed demo.

    The first two banner lines are lost with the USB re-enumeration and are
    deliberately not asserted (closed-loop report 6.2).

    Which demo is present depends on the build switches, so the case asserts
    the demos it finds in the capture: a build with the battery ADC demo
    must print its banner and configuration lines; the tone lines are only
    asserted when the tone demo is in this build."""
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    out, ev_path, env_error = _capture_boot_log(ctx, "hil_boot_log", "hil_boot_log.log")
    if env_error:
        return ERROR, env_error

    has_tone = TONE_PREFIX in out
    has_battery = BATTERY_PREFIX in out
    has_splash = SPLASH_PREFIX in out
    checks = []
    if has_splash:
        # The boot splash is a later-evidence demo (2 s static reprint / GIF
        # loop lines); its detailed mode-specific assertions live in
        # hil_boot_splash. Recognize it here so a splash-only build is not
        # mistaken for unrecognized firmware.
        if SPLASH_STATIC_MODE in out:
            checks.append(("boot splash static paint", SPLASH_STATIC_PAINTED,
                           SPLASH_STATIC_PAINTED in out))
        else:
            checks.append(("boot splash gif loop line", "[boot-splash] loop=",
                           "[boot-splash] loop=" in out))
    if has_battery:
        checks.append(("battery start banner", BATTERY_START, BATTERY_START in out))
        for i, line in enumerate(BATTERY_CONFIG_LINES, 1):
            checks.append(("battery config line %d" % i, line, line in out))
        checks.append(("battery switch ready", BATTERY_SWITCH, BATTERY_SWITCH in out))
    if has_tone:
        checks.append(("audio init line", BOOT_AUDIOINIT, BOOT_AUDIOINIT in out))
        checks.append(("volume line", BOOT_VOLUME, BOOT_VOLUME in out))
    for name, expect, ok in checks:
        _record(ctx, "hil_boot_log", name, "(boot log line)", expect,
                "present" if ok else "absent", ok)

    loops = [int(m) for m in re.findall(r"\[tone-1khz\] loop=(\d+) play ret=0", out)]
    loops_ok = True
    if has_tone:
        loops_ok = len(loops) >= 3 and loops[-1] > loops[0]
        _record(ctx, "hil_boot_log", "tone loop progress", "(boot log lines)",
                ">= 3 'loop=N play ret=0' lines with N increasing",
                "loop entries: %s" % (loops if loops else "none"), loops_ok)
    else:
        _record(ctx, "hil_boot_log", "tone loop progress", "(not in this build)",
                "tone demo absent from the capture, so no loop lines expected",
                "no '%s' line found (battery-only build)" % TONE_PREFIX, True)

    battery_fail_lines = [marker for marker in BATTERY_FAIL_LINES if marker in out]
    if has_battery:
        _record(ctx, "hil_boot_log", "no battery demo failure", "(boot log lines)",
                "no 'sample failed' / 'hardware init failed'",
                ("found: %s" % ", ".join(battery_fail_lines)) if battery_fail_lines
                else "none", not battery_fail_lines)

    # An app product image carries none of the demo markers by design. Its own
    # boot marker says which shape it is, so recognize that instead of reporting
    # "unrecognized firmware" for a perfectly good app build.
    app_mode = re.search(r"BOOT_STAGE[^\n]*mode=app", out) is not None
    app_marker = ("[baji_page]" in out) or ("[demo_mp3]" in out) or ("[location]" in out)
    demos_ok = (has_battery or has_tone or has_splash
                or (app_mode and app_marker))
    _record(ctx, "hil_boot_log", "recognized firmware in the capture",
            "(boot log lines)",
            "a demo marker ('%s' / '%s' / '%s'), or BOOT_STAGE mode=app plus an "
            "app page marker" % (TONE_PREFIX, BATTERY_PREFIX, SPLASH_PREFIX),
            "tone=%s battery=%s splash=%s app_mode=%s app_page=%s"
            % (has_tone, has_battery, has_splash, app_mode, app_marker),
            demos_ok)

    # Negative assertion: a firmware crash must fail, not pass on the first
    # few golden lines (优化项 A2 / delivery self-check).
    panic_hits = _panic_hits(out)
    _record(ctx, "hil_boot_log", "no panic / reboot loop", "(boot log lines)",
            "no panic/assert/reboot-reason/watchdog markers "
            "(PREV_BOOT_REASON history exempt)",
            "panic markers: %s" % (", ".join(panic_hits) if panic_hits else "none"),
            not panic_hits)
    _record(ctx, "hil_boot_log", "first two boot lines not asserted",
            "(documented gap)",
            "'standalone demo start' / 'AT ready' are NOT asserted: the PC "
            "holds no port during USB re-enumeration, so they are always lost "
            "(closed-loop report 6.2)",
            "skipped by design", True)
    if panic_hits:
        return FAIL, "boot log contains panic/reboot markers: %s" % ", ".join(panic_hits)
    # An app product image has none of the demo marker lines, and the checks
    # below are written for demo captures (golden lines, tone loop progress).
    # Recognize the app shape and stop here instead of letting that code index
    # into lists it never filled.
    if app_mode and app_marker and not (has_tone or has_battery or has_splash):
        return PASS, ("app product image: BOOT_STAGE mode=app plus a page marker, "
                      "no panic; the demo golden lines do not apply to this build")
    if not demos_ok:
        return FAIL, ("boot log carries no '%s' / '%s' / '%s' line and no "
                      "BOOT_STAGE mode=app with a page marker; unrecognized "
                      "firmware on the module? (evidence: %s)"
                      % (TONE_PREFIX, BATTERY_PREFIX, SPLASH_PREFIX, ev_path.name))
    if not all(ok for _, _, ok in checks) or not loops_ok:
        missing = [name for name, _, ok in checks if not ok]
        return FAIL, ("boot log missing golden lines: %s "
                      "(tone=%s battery=%s; evidence: %s)"
                      % (", ".join(missing), has_tone, has_battery, ev_path.name))
    if has_splash and not has_battery and not has_tone:
        return PASS, ("boot log ok: boot-splash evidence lines present; "
                      "tone/battery demos not in this build")
    if has_battery and not has_tone:
        return PASS, ("boot log ok: battery ADC banner + %d config lines + switch "
                      "ready; tone demo not in this build"
                      % len(BATTERY_CONFIG_LINES))
    if has_tone and not has_battery:
        return PASS, ("boot log ok: AudioInit/volume golden lines present; "
                      "%d loop entries %d..%d; battery demo not in this build"
                      % (len(loops), loops[0], loops[-1]))
    return PASS, ("boot log ok: battery banner + tone golden lines present; "
                  "%d loop entries %d..%d" % (len(loops), loops[0], loops[-1]))


def case_tonevol_matrix(ctx):
    """AT+TONEVOL read/set/reject matrix with app-log confirmation.

    Ends by restoring the boot default so reruns start clean. The command is
    only registered by the tone demo, so a build without it (for example a
    battery-ADC-only demo) answers ERROR; the case then skips, because the
    absence is a build-switch fact, not a firmware defect."""
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    import serial
    log_tail = []
    try:
        with serial.Serial(ctx.at_port, 115200, timeout=0.2) as ser:
            ser.reset_input_buffer()
            _drain(ser, 0.3)          # drop stale log noise
            ser.reset_input_buffer()
            ser.write(b"AT+TONEVOL?\r\n")
            probe = _read_reply(ser, timeout=5.0)
            # The module may echo the command, so the raw text is not a
            # reliable signal; look for the reply itself: the handler answers
            # "+TONEVOL: <volume>" when it is registered, and the SDK answers
            # a bare "ERROR" for an unregistered command.
            probe_lines = [ln.strip() for ln in probe.splitlines() if ln.strip()]
            has_value = any(ln.startswith("+TONEVOL:") for ln in probe_lines)
            has_error = any(ln == "ERROR" for ln in probe_lines)
            if has_error and not has_value:
                _record(ctx, "hil_tonevol_matrix", "probe AT+TONEVOL support",
                        "AT+TONEVOL?", "+TONEVOL: <volume> when the tone demo "
                        "is in the build",
                        (probe.strip().replace("\r", " / ") or "(no reply)") +
                        " -> tone demo not in this build", True)
                ev_path = _evidence_path(ctx, "hil_tonevol_matrix.log")
                ev_path.write_text("--- probe AT+TONEVOL? ---\n%s" % probe,
                                   encoding="utf-8")
                return SKIP, ("AT+TONEVOL is not registered on this firmware "
                              "(tone demo not enabled); evidence: %s" % ev_path.name)
            # the probe already answered the first step
            first = TONEVOL_STEPS[0]
            _record(ctx, "hil_tonevol_matrix", first[0], first[1], first[2],
                    probe.strip() or "(no reply)", _expect_matches(first[2], probe))
            for name, cmd, expect in TONEVOL_STEPS[1:]:
                ser.write((cmd + "\r\n").encode("ascii"))
                reply = _read_reply(ser, timeout=5.0)
                ok = _expect_matches(expect, reply)
                _record(ctx, "hil_tonevol_matrix", name, cmd, expect,
                        reply.strip() or "(no reply)", ok)
                if cmd == "AT+TONEVOL=30":
                    tail = _drain(ser, 1.0)
                    log_tail.append("--- %s (reply + 1s drain) ---\n%s%s"
                                    % (cmd, reply, tail))
                    # the confirmation line may sit inside the AT reply
                    # (before OK) or in the trailing drain; check both
                    app_ok = TONEVOL_SET_LOG in (reply + tail)
                    _record(ctx, "hil_tonevol_matrix", "app log confirms set",
                            "(reply + 1s drain)", TONEVOL_SET_LOG,
                            ((reply + tail).strip() or "(silent)"), app_ok)
            ser.write((TONEVOL_RESTORE_CMD + "\r\n").encode("ascii"))
            restore = _read_reply(ser, timeout=5.0)
            log_tail.append("--- restore %s ---\n%s" % (TONEVOL_RESTORE_CMD, restore))
    except serial.SerialException as exc:
        return ERROR, "serial error on %s: %s" % (ctx.at_port, exc)
    ev_path = _evidence_path(ctx, "hil_tonevol_matrix.log")
    ev_path.write_text("\n".join(log_tail), encoding="utf-8")
    steps = ctx.evidence.get("hil_tonevol_matrix", [])
    failed = [s.name for s in steps if not s.ok]
    if failed:
        return FAIL, "tonevol matrix failed at: %s (evidence: %s)" % (
            ", ".join(failed), ev_path.name)
    default_volume = TONEVOL_RESTORE_CMD.replace("AT+TONEVOL=", "")
    return PASS, ("%d/%d steps matched (default %s, range (0-100), set/read 30, "
                  "101 rejected, value kept); volume restored to %s"
                  % (len(steps), len(TONEVOL_STEPS), default_volume, default_volume))


def case_demo_atcmd_combo(ctx):
    """The unified table lists itself and agrees with the real commands.

    Reads +DEMOAT?, walks every index from +DEMOAT=?, and cross-checks that a
    command answering its own probe is also present in the inventory. Skips on
    a firmware built with HWDEMO_ATCMD_EN=n, where +DEMOAT answers ERROR.
    """
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    import serial
    log_tail = []
    try:
        with serial.Serial(ctx.at_port, 115200, timeout=0.2) as ser:
            ser.reset_input_buffer()
            _drain(ser, 0.3)
            ser.reset_input_buffer()

            ser.write(b"AT+DEMOAT?\r\n")
            probe = _read_reply(ser, timeout=5.0)
            log_tail.append("--- AT+DEMOAT? ---\n%s" % probe)
            lines = [ln.strip() for ln in probe.splitlines() if ln.strip()]
            if not any(ln.startswith("+DEMOAT:") for ln in lines) and \
                    any(ln == "ERROR" for ln in lines):
                ev_path = _evidence_path(ctx, "hil_demo_atcmd_combo.log")
                ev_path.write_text("\n".join(log_tail), encoding="utf-8")
                return SKIP, ("+DEMOAT is not registered on this firmware "
                              "(HWDEMO_ATCMD_EN=n); evidence: %s" % ev_path.name)

            m = re.search(r"\+DEMOAT:\s*(\d+)", probe)
            if not m:
                return ERROR, "AT+DEMOAT? answered without a count: %r" % probe
            count = int(m.group(1))
            _record(ctx, "hil_demo_atcmd_combo", "inventory count",
                    "AT+DEMOAT?", "+DEMOAT: <N>, N >= 1",
                    probe.strip() or "(no reply)", count >= 1)

            ser.write(b"AT+DEMOAT=?\r\n")
            rng = _read_reply(ser, timeout=5.0)
            log_tail.append("--- AT+DEMOAT=? ---\n%s" % rng)
            expect_range = "+DEMOAT: (0-%d)" % (count - 1)
            _record(ctx, "hil_demo_atcmd_combo", "index range", "AT+DEMOAT=?",
                    expect_range, rng.strip() or "(no reply)",
                    _expect_matches(expect_range, rng))

            names = []
            for index in range(count):
                ser.write(("AT+DEMOAT=%d\r\n" % index).encode("ascii"))
                reply = _read_reply(ser, timeout=5.0)
                log_tail.append("--- AT+DEMOAT=%d ---\n%s" % (index, reply))
                name_m = re.search(r"\+DEMOAT:\s*(\+[A-Za-z0-9]+)", reply)
                name = name_m.group(1) if name_m else ""
                names.append(name)
                _record(ctx, "hil_demo_atcmd_combo", "index %d" % index,
                        "AT+DEMOAT=%d" % index, "+DEMOAT: +<NAME>",
                        reply.strip() or "(no reply)", bool(name))

            unique_ok = len(names) == len(set(names)) and all(names)
            _record(ctx, "hil_demo_atcmd_combo", "names unique and non-empty",
                    "one distinct +NAME per index", ", ".join(names),
                    ", ".join(names) or "(no names)", unique_ok)
            _record(ctx, "hil_demo_atcmd_combo", "self entry",
                    "+DEMOAT lists itself", "+DEMOAT in the index list",
                    ", ".join(names) or "(no names)", "+DEMOAT" in names)

            for cmd, name in (("AT+TONEVOL?", "+TONEVOL"),
                              ("AT+BAT?", "+BAT"),
                              ("AT+SLP?", "+SLP")):
                ser.write((cmd + "\r\n").encode("ascii"))
                reply = _read_reply(ser, timeout=5.0)
                log_tail.append("--- %s ---\n%s" % (cmd, reply))
                if "ERROR" in reply:
                    continue
                _record(ctx, "hil_demo_atcmd_combo", "%s advertised" % name,
                        "command answers its probe", "%s in %s" % (name, names),
                        "%s in %s" % (name, names), name in names)

            ser.write(("AT+DEMOAT=%d\r\n" % count).encode("ascii"))
            bad_index = _read_reply(ser, timeout=5.0)
            log_tail.append("--- out-of-range ---\n%s" % bad_index)
            _record(ctx, "hil_demo_atcmd_combo", "out-of-range index",
                    "AT+DEMOAT=<N>", "ERROR", bad_index.strip() or "(no reply)",
                    "ERROR" in bad_index)

            ser.write(b"AT+DEMOAT=abc\r\n")
            bad_text = _read_reply(ser, timeout=5.0)
            log_tail.append("--- non-numeric ---\n%s" % bad_text)
            _record(ctx, "hil_demo_atcmd_combo", "non-numeric index",
                    "AT+DEMOAT=abc", "ERROR", bad_text.strip() or "(no reply)",
                    "ERROR" in bad_text)
    except serial.SerialException as exc:
        return ERROR, "serial error on %s: %s" % (ctx.at_port, exc)

    ev_path = _evidence_path(ctx, "hil_demo_atcmd_combo.log")
    ev_path.write_text("\n".join(log_tail), encoding="utf-8")
    steps = ctx.evidence.get("hil_demo_atcmd_combo", [])
    failed = [s.name for s in steps if not s.ok]
    if failed:
        return FAIL, "demo AT inventory failed at: %s (evidence: %s)" % (
            ", ".join(failed), ev_path.name)
    return PASS, ("+DEMOAT reports %d commands, every index resolves, "
                  "advertised commands agree with the inventory" % count)


def case_battery_adc(ctx):
    """Battery-ADC demo on the module: banner, measurement cycles, no failure.

    Measured 2026-11-13 with HWDEMO_BATTERY_ADC_EN=y and the default source
    HWDEMO_BATTERY_ADC_SRC=vbat (battery attached, 4320 mV): the demo prints its
    configuration banner ~3 s after boot and then one four-line measurement block
    every DEMO_MEASURE_PERIOD_MS (3000 ms), reading 4209-4260 mV / level=FULL.
    The banner and the config lines come from golden.json because they differ per
    compile-time source (vbat: channel=VBAT/divider=6/32; aio: en_pin=PIN25 +
    divider=2/1).

    The case skips when the capture carries no "[bat_adc]" line: the demo is
    behind a build switch, and its absence is a build-configuration fact, not
    a firmware defect (the way the burn case skips without --with-burn)."""
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    out, ev_path, env_error = _capture_boot_log(
        ctx, "hil_battery_adc", "hil_battery_adc.log")
    if env_error:
        return ERROR, env_error
    if BATTERY_PREFIX not in out:
        _record(ctx, "hil_battery_adc", "probe for the battery demo banner",
                "(boot log capture)", "at least one '%s' line" % BATTERY_PREFIX,
                "no '%s' line in %d captured bytes -> demo not in this build"
                % (BATTERY_PREFIX, len(out)), True)
        return SKIP, ("no '%s' line in the boot log: HWDEMO_BATTERY_ADC_EN is "
                      "off in the flashed build; evidence: %s"
                      % (BATTERY_PREFIX, ev_path.name))

    checks = [("start banner", BATTERY_START, BATTERY_START in out)]
    for i, line in enumerate(BATTERY_CONFIG_LINES, 1):
        checks.append(("config line %d" % i, line, line in out))
    for name, expect, ok in checks:
        _record(ctx, "hil_battery_adc", name, "(boot log line)", expect,
                "present" if ok else "absent", ok)

    switch_ok = BATTERY_SWITCH in out
    _record(ctx, "hil_battery_adc", "sampling switch initialized",
            "(boot log line)", BATTERY_SWITCH,
            "present" if switch_ok else "absent", switch_ok)

    cycles = re.findall(
        r"\[bat_adc\] vbat=(-?\d+)mV filtered=(-?\d+)mV pct=(-?\d+)%", out)
    cycles_ok = len(cycles) >= 2
    _record(ctx, "hil_battery_adc", "periodic measurement cycles",
            "(boot log lines)",
            ">= 2 'vbat=<mv>mV filtered=<mv>mV pct=<n>%%' blocks in %ds"
            % BOOT_CAPTURE_SECONDS,
            "%d cycle(s): %s" % (len(cycles), cycles if cycles else "none"),
            cycles_ok)

    levels = re.findall(r"\[bat_adc\] level=(\w+) vadc=(-?\d+)mV", out)
    levels_ok = len(levels) >= 2 and all(
        name in ("FULL", "HIGH", "MID", "LOW", "EMPTY") for name, _ in levels)
    _record(ctx, "hil_battery_adc", "level reported per cycle",
            "(boot log lines)",
            ">= 2 'level=<FULL|HIGH|MID|LOW|EMPTY> vadc=<mv>mV' lines",
            "%d level line(s): %s" % (len(levels), levels if levels else "none"),
            levels_ok)

    # Every reported percentage must stay inside the documented 0..100 range,
    # regardless of what is wired to the divider.
    percents = [int(p) for _, _, p in cycles]
    pct_ok = all(0 <= p <= 100 for p in percents)
    _record(ctx, "hil_battery_adc", "percentage within 0..100",
            "(boot log lines)", "every pct field in 0..100",
            "pct values: %s" % (percents if percents else "none"), pct_ok)

    fail_lines = [marker for marker in BATTERY_FAIL_LINES if marker in out]
    _record(ctx, "hil_battery_adc", "no demo-reported failure",
            "(boot log lines)",
            "no 'sample failed' / 'hardware init failed'",
            ("found: %s" % ", ".join(fail_lines)) if fail_lines else "none",
            not fail_lines)

    panic_hits = _panic_hits(out)
    _record(ctx, "hil_battery_adc", "no panic / reboot loop", "(boot log lines)",
            "no panic/assert/reboot-reason/watchdog markers "
            "(PREV_BOOT_REASON history exempt)",
            "panic markers: %s" % (", ".join(panic_hits) if panic_hits else "none"),
            not panic_hits)

    missing = [name for name, _, ok in checks if not ok]
    if missing:
        return FAIL, ("battery ADC banner incomplete, missing: %s "
                      "(evidence: %s)" % (", ".join(missing), ev_path.name))
    if not switch_ok:
        return FAIL, ("the sampling-switch initialization line is absent "
                      "(evidence: %s)" % ev_path.name)
    if fail_lines:
        return FAIL, ("the demo reported its own failure: %s (evidence: %s)"
                      % (", ".join(fail_lines), ev_path.name))
    if panic_hits:
        return FAIL, ("boot log contains panic/reboot markers: %s (evidence: %s)"
                      % (", ".join(panic_hits), ev_path.name))
    if not (cycles_ok and levels_ok and pct_ok):
        return FAIL, ("battery ADC measurement evidence incomplete: cycles=%d "
                      "levels=%d pct_ok=%s (evidence: %s)"
                      % (len(cycles), len(levels), pct_ok, ev_path.name))
    return PASS, ("battery ADC demo verified on the module: banner + %d config "
                  "lines + switch ready; %d measurement cycles, levels %s, all "
                  "pct in 0..100" % (len(BATTERY_CONFIG_LINES), len(cycles),
                                     sorted(set(name for name, _ in levels))))


# AT+BATSRC matrix: read/test/set/reject, then restore the boot default so a
# rerun starts clean. Every step is a literal the handler must answer.
BATSRC_STEPS = (
    ("read boot default", "AT+BATSRC?", "+BATSRC: vbat"),
    ("read supported sources", "AT+BATSRC=?", "+BATSRC: (vbat,aio,bypass)"),
    ("switch to aio", "AT+BATSRC=aio", "+BATSRC: aio"),
    ("read back aio", "AT+BATSRC?", "+BATSRC: aio"),
    ("switch to bypass", "AT+BATSRC=bypass", "+BATSRC: bypass"),
    ("read back bypass", "AT+BATSRC?", "+BATSRC: bypass"),
    ("reject out-of-range index", "AT+BATSRC=3", "ERROR"),
    ("value kept after reject", "AT+BATSRC?", "+BATSRC: bypass"),
    ("restore boot default", "AT+BATSRC=vbat", "+BATSRC: vbat"),
    ("read back vbat", "AT+BATSRC?", "+BATSRC: vbat"),
)


def case_battery_atcmd(ctx):
    """AT+BATSRC on the module: read/test/set/reject plus the runtime switch log.

    Proves the runtime source switch works on hardware, not only in the host test:
    each reply must change, and the measurement task must print
    "source switched: vbat -> aio" and "aio -> vbat" while continuing to report
    cycles. The case ends by restoring the boot default.

    Skips when the command is not registered: either the battery demo is not in
    this build, or demo_atcmd did not compile the battery sub-switch."""
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    import serial
    log_tail = []
    switch_window = ""
    try:
        with serial.Serial(ctx.at_port, 115200, timeout=0.2) as ser:
            ser.reset_input_buffer()
            _drain(ser, 0.3)          # drop stale log noise
            ser.reset_input_buffer()
            ser.write(b"AT+BATSRC?\r\n")
            probe = _read_reply(ser, timeout=5.0)
            probe_lines = [ln.strip() for ln in probe.splitlines() if ln.strip()]
            has_value = any(ln.startswith("+BATSRC:") for ln in probe_lines)
            if not has_value:
                ev_path = _evidence_path(ctx, "hil_battery_atcmd.log")
                ev_path.write_text("--- probe AT+BATSRC? ---\n%s" % probe, encoding="utf-8")
                _record(ctx, "hil_battery_atcmd", "probe AT+BATSRC support",
                        "AT+BATSRC?", "+BATSRC: <vbat|aio> when the battery demo "
                        "is in the build and demo_atcmd compiled the battery switch",
                        (probe.strip() or "(no reply)") + " -> AT+BATSRC not registered",
                        True)
                return SKIP, ("AT+BATSRC is not registered on this firmware "
                              "(battery demo off, or DEMO_ATCMD_BAT_EN=0); "
                              "evidence: %s" % ev_path.name)
            first = BATSRC_STEPS[0]
            _record(ctx, "hil_battery_atcmd", first[0], first[1], first[2],
                    probe.strip() or "(no reply)", _expect_matches(first[2], probe))
            log_tail.append("--- %s ---\n%s" % (first[1], probe))

            for name, cmd, expect in BATSRC_STEPS[1:]:
                ser.write((cmd + "\r\n").encode("ascii"))
                reply = _read_reply(ser, timeout=5.0)
                _record(ctx, "hil_battery_atcmd", name, cmd, expect,
                        reply.strip() or "(no reply)", _expect_matches(expect, reply))
                log_tail.append("--- %s ---\n%s" % (cmd, reply))

                # A successful set only shows up on the next 3 s measurement cycle;
                # rejections print nothing extra.
                window = 4.5 if (expect != "ERROR" and cmd.startswith("AT+BATSRC=")) else 0.6
                tail = _drain(ser, window)
                if tail.strip():
                    log_tail.append("--- %s (%.1fs drain) ---\n%s" % (cmd, window, tail))
                if window > 1.0:
                    # Count the reply window too. On a fast cycle the switch line
                    # lands before the +BATSRC reply is read, i.e. inside `reply`
                    # and not inside `tail`; looking only at the drain scored a
                    # working switch as missing (2026-12-05, "bypass -> vbat").
                    switch_window += reply + "\n" + tail
    except serial.SerialException as exc:
        return ERROR, "serial error on %s: %s" % (ctx.at_port, exc)

    ev_path = _evidence_path(ctx, "hil_battery_atcmd.log")
    ev_path.write_text("\n".join(log_tail), encoding="utf-8")

    transitions = (("vbat", "aio"), ("aio", "bypass"), ("bypass", "vbat"))
    missing = ["%s -> %s" % (a, b) for a, b in transitions
               if ("source switched: %s -> %s" % (a, b)) not in switch_window]
    _record(ctx, "hil_battery_atcmd", "measurement task follows the switch",
            "(drain after each AT+BATSRC=<val>)",
            " + ".join("%s -> %s" % (a, b) for a, b in transitions),
            "missing: %s" % (", ".join(missing) if missing else "none"), not missing)

    steps = ctx.evidence.get("hil_battery_atcmd", [])
    failed = [s.name for s in steps if not s.ok]
    if failed:
        return FAIL, "AT+BATSRC matrix failed at: %s (evidence: %s)" % (
            ", ".join(failed), ev_path.name)
    if missing:
        return FAIL, ("the sampling task did not follow every AT+BATSRC switch; "
                      "missing: %s (evidence: %s)" % (", ".join(missing), ev_path.name))
    return PASS, ("%d/%d AT+BATSRC steps matched; the sampling task logged "
                  "vbat -> aio -> bypass -> vbat" % (len(steps), len(BATSRC_STEPS) + 1))


def case_boot_splash(ctx):
    """Boot splash on the module: branch on the compiled mode and assert its evidence.

    Static mode is recognised by its 2 s reprint (`mode=static`), then asserted
    with `frame=360x360 bytes=259200`, `painted=1 bytes=259200 err=0` and a
    non-empty tag. GIF mode is recognised by its loop lines (its only
    `mode=gif` line is the start banner, printed at t=0 and lost with the USB
    re-enumeration); it must show at least two loops, strictly increasing
    counters, `write_err=0` on every loop and a non-empty tag. The case skips
    when the capture carries no `[boot-splash]` line at all: the switch is off
    in the flashed build, which is a build-configuration fact."""
    cid = "hil_boot_splash"
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    out, ev_path, env_error = _capture_boot_log(
        ctx, cid, "hil_boot_splash.log")
    if env_error:
        return ERROR, env_error
    if SPLASH_PREFIX not in out:
        _record(ctx, cid, "probe for the boot splash banner",
                "(boot log capture)", "at least one '%s' line" % SPLASH_PREFIX,
                "no '%s' line in %d captured bytes -> feature not in this build"
                % (SPLASH_PREFIX, len(out)), True)
        return SKIP, ("no '%s' line in the boot log: HWDEMO_BOOT_SPLASH_EN is "
                      "off in the flashed build; evidence: %s"
                      % (SPLASH_PREFIX, ev_path.name))

    static = SPLASH_STATIC_MODE in out
    loop_re = re.compile(
        r"\[boot-splash\] loop=(\d+) frames=(\d+) elapsed=(\d+)ms write_err=(\d+)")
    gif_loops = loop_re.findall(out)
    gif = (not static) and (bool(gif_loops) or SPLASH_GIF_MARK in out)
    if not static and not gif:
        _record(ctx, cid, "identify the boot splash mode", "(boot log lines)",
                "'%s' or a GIF loop line" % SPLASH_STATIC_MODE,
                "neither a static reprint nor a GIF loop line found", False)
        return FAIL, ("found '%s' lines but no static/GIF mode evidence; "
                      "evidence: %s" % (SPLASH_PREFIX, ev_path.name))

    checks = []
    tag_text = "absent"
    if static:
        checks.append(("static frame line", SPLASH_STATIC_FRAME,
                       "present" if SPLASH_STATIC_FRAME in out else "absent",
                       SPLASH_STATIC_FRAME in out))
        checks.append(("static paint result", SPLASH_STATIC_PAINTED,
                       "present" if SPLASH_STATIC_PAINTED in out else "absent",
                       SPLASH_STATIC_PAINTED in out))
        tag = re.search(re.escape(SPLASH_STATIC_TAG_PREFIX) + r"(\S+)", out)
        if tag:
            tag_text = tag.group(1)
        checks.append(("static tag reprint",
                       SPLASH_STATIC_TAG_PREFIX + "<tag>",
                       ("tag=%s" % tag_text) if tag else "absent",
                       tag is not None))
    else:
        loops = [int(m[0]) for m in gif_loops]
        increasing = (len(loops) >= 2 and
                      all(b > a for a, b in zip(loops, loops[1:])))
        checks.append(("gif loop count", ">= 2 loop lines",
                       "%d loop line(s)" % len(loops), len(loops) >= 2))
        checks.append(("gif loop counter increases",
                       "strictly increasing loop=N",
                       "loops=%s" % (loops if loops else "none"), increasing))
        write_errs = [int(m[3]) for m in gif_loops]
        write_ok = bool(write_errs) and all(err == 0 for err in write_errs)
        checks.append(("gif write errors", "write_err=0 on every loop line",
                       "write_err=%s" % (write_errs if write_errs else "none"),
                       write_ok))
        tag = re.search(re.escape(SPLASH_GIF_TAG_PREFIX) + r"(\S+)", out)
        if tag:
            tag_text = tag.group(1)
        checks.append(("gif tag line", SPLASH_GIF_TAG_PREFIX + "<tag>",
                       ("tag=%s" % tag_text) if tag else "absent",
                       tag is not None))
    for name, expect, actual, ok in checks:
        _record(ctx, cid, name, "(boot log line)", expect, actual, ok)

    # Documented gaps, not assertions: both start banners are printed at t=0,
    # before USB re-enumeration finishes, so the PC never captures them.
    for label, golden, present in (
            ("static start banner", SPLASH_STATIC_START,
             SPLASH_STATIC_START in out),
            ("gif start banner", SPLASH_GIF_START, SPLASH_GIF_START in out)):
        _record(ctx, cid, "%s not asserted" % label, "(documented gap)",
                "'%s' is NOT asserted: it is printed at t=0 and is lost with "
                "the USB re-enumeration (closed-loop report 6.2)" % golden,
                "present" if present else "lost (expected)", True)

    fail_lines = [marker for marker in SPLASH_FAIL_LINES if marker in out]
    _record(ctx, cid, "no demo-reported failure", "(boot log lines)",
            "no lcd/asset/paint/GifD/decode/restart failure markers",
            ("found: %s" % ", ".join(fail_lines)) if fail_lines else "none",
            not fail_lines)

    panic_hits = _panic_hits(out)
    _record(ctx, cid, "no panic / reboot loop", "(boot log lines)",
            "no panic/assert/reboot-reason/watchdog markers "
            "(PREV_BOOT_REASON history exempt)",
            "panic markers: %s" % (", ".join(panic_hits) if panic_hits else "none"),
            not panic_hits)

    missing = [name for name, _, _, ok in checks if not ok]
    if missing:
        return FAIL, ("boot splash evidence incomplete, missing: %s "
                      "(evidence: %s)" % (", ".join(missing), ev_path.name))
    if fail_lines:
        return FAIL, ("the demo reported its own failure: %s (evidence: %s)"
                      % (", ".join(fail_lines), ev_path.name))
    if panic_hits:
        return FAIL, ("boot log contains panic/reboot markers: %s (evidence: %s)"
                      % (", ".join(panic_hits), ev_path.name))
    if static:
        return PASS, ("boot splash static verified: frame/paint/tag lines present; "
                      "tag=%s" % tag_text)
    return PASS, ("boot splash GIF verified: %d loops %s, write_err=0, tag=%s"
                  % (len(gif_loops), [int(m[0]) for m in gif_loops], tag_text))


def case_burn_full(ctx):
    """Full flash via flash.py (never with --erase).

    Disabled by default: flashing writes to the module's flash, so it only
    runs with --with-burn. Probe-window/cable failures are env errors
    (plan 6.4); the post-burn re-enumeration check is the self-heal."""
    if not ctx.with_burn:
        return SKIP, ("burn case disabled (writes flash); pass --with-burn "
                      "to enable, never with --erase")
    gate = _gate(ctx)
    if gate:
        return ERROR, gate
    pkg = ctx.pkg or str(GCCOUT_DIR / PKG_NAME)
    if not Path(pkg).is_file():
        return ERROR, "package not found: %s; build first or pass --pkg" % pkg
    ev_path = _evidence_path(ctx, "hil_burn_full.log")
    flash_cmd = [sys.executable, str(FLASH_CLI_DIR / "flash.py"), pkg,
                 "--retry", "0", "--ini-mode", "shared", "--no-vidpid"]
    cmd = flash_cmd + ["--at-port", ctx.at_port]
    _record(ctx, "hil_burn_full", "full burn without --erase",
            "flash.py %s --at-port %s --retry 0 --ini-mode shared --no-vidpid"
            % (Path(pkg).name, ctx.at_port),
            "exit 0, 'Burnbatch OK', sysreset, module re-enumerates",
            "(running...)", True)
    try:
        proc = _run_helper(cmd, timeout=600)
    except subprocess.TimeoutExpired:
        return ERROR, "flash.py timed out after 600s (env)"
    except OSError as exc:
        return ERROR, "cannot run flash.py: %s" % exc
    out = (proc.stdout or b"").decode("utf-8", errors="replace")
    ev_path.write_text(out, encoding="utf-8")
    step = ctx.evidence["hil_burn_full"][0]
    step.actual = "exit=%d, %d bytes of tool output (raw: evidence/%s)" % (
        proc.returncode, len(out), ev_path.name)
    step.ok = proc.returncode == 0 and "Burnbatch OK:" in out
    if not step.ok:
        # Probe is the only failure known to have reached QDL without writing.
        if proc.returncode != FLASH_EXIT_PROBE:
            return ERROR, ("flash failed (exit %d / no burn summary); "
                           "not retrying; see evidence/%s"
                           % (proc.returncode, ev_path.name))
        at_ports, qdl_ports = _list_burn_ports()
        state = "at=%s qdl=%s" % (",".join(at_ports) or "-",
                                  ",".join(qdl_ports) or "-")
        _record(ctx, "hil_burn_full", "query module state before retry",
                "list_ports (Lierda)",
                "one QDL port and no AT port",
                state, True)
        if at_ports or len(qdl_ports) != 1:
            return ERROR, ("probe failed; no unambiguous QDL-only recovery (%s); "
                           "see evidence/%s" % (state, ev_path.name))
        qdl_p = qdl_ports[0]
        retry_cmd = flash_cmd + ["--port", qdl_p, "--resume-qdl"]
        try:
            proc2 = _run_helper(retry_cmd, timeout=600)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return ERROR, "burn retry failed: %r (env)" % (exc,)
        out2 = (proc2.stdout or b"").decode("utf-8", errors="replace")
        ev_path.write_text(out + "\n--- retry ---\n" + out2, encoding="utf-8")
        retry_ok = proc2.returncode == 0 and "Burnbatch OK:" in out2
        _record(ctx, "hil_burn_full", "retry once (module in download mode)",
                "flash.py --port %s --resume-qdl --retry 0" % qdl_p,
                "exit 0 with burn summary", "exit %d" % proc2.returncode, retry_ok)
        if not retry_ok:
            return ERROR, ("QDL recovery failed; module state before retry %s; "
                           "see evidence/%s" % (state, ev_path.name))
        out = out2
    if "sysreset" not in out.lower():
        return ERROR, ("burn output has no sysreset step; "
                       "see evidence/%s" % ev_path.name)
    deadline = time.time() + REENUM_TIMEOUT_S
    reenum = None
    while time.time() < deadline:
        reenum = common.find_port(AT_PORT_DESC)
        if reenum:
            break
        time.sleep(0.5)
    _record(ctx, "hil_burn_full", "module re-enumerates",
            "(wait up to %ds after sysreset)" % REENUM_TIMEOUT_S,
            "an '%s' reappears" % AT_PORT_DESC,
            reenum or "(not found)", bool(reenum))
    if not reenum:
        return ERROR, ("module did not re-enumerate within %ds after burn "
                       "(env: USB re-enumeration timeout)" % REENUM_TIMEOUT_S)
    ctx.at_port = reenum
    return PASS, ("full burn ok without --erase; module re-enumerated at %s; "
                  "raw tool output in evidence/%s" % (reenum, ev_path.name))


CASES = [
    Case("hil_port_model", "L3", case_port_model),
    Case("hil_at_identity", "L3", case_at_identity),
    Case("hil_boot_log", "L3", case_boot_log),
    Case("hil_battery_adc", "L3", case_battery_adc),
    Case("hil_battery_atcmd", "L3", case_battery_atcmd),
    Case("hil_boot_splash", "L3", case_boot_splash),
    Case("hil_tonevol_matrix", "L3", case_tonevol_matrix),
    Case("hil_demo_atcmd_combo", "L3", case_demo_atcmd_combo),
    Case("hil_burn_full", "L3", case_burn_full),
]
