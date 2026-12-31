#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L2 build-artifact self-checks.

Turns the manual grep steps of the closed-loop report (section 3.5) into
assertions over gccout/L_CT4IT02_1698W: the golden-sample strings inside the
application .bin, the demo objects in the .map, and the .binpkg size budget.
Missing artifacts are an environment error (exit code 2): run the build
first, they are not a test failure.

Several demos can be selected with build switches (HWDEMO_AUDIO_ES8375_EN for
the 1 kHz tone, HWDEMO_BATTERY_ADC_EN for the battery ADC,
APP_BOOT_SPLASH_EN for the boot splash, APP_POMODORO_EN for the timer
page), so the cases read which demo objects are actually linked from the .map
first and then assert the golden strings of those demos only. A build that
links none is a failure: the artifact cannot prove anything about the feature
under test.

Build-log dependent cases (resource growth, Build end marker) skip quietly
when --build-log is not given, the way the reference implementation skips
when its optional inputs are missing.
"""

import hashlib
import re
from pathlib import Path

from common import (ERROR, FAIL, PASS, SKIP, WARN, PROJECT_DIR, REPO_ROOT,
                    GCCOUT_DIR, BIN_NAME, MAP_NAME, PKG_NAME, PKG_BASELINE_BYTES,
                    PKG_SIZE_TOLERANCE, ELF_DEC_BASELINE,
                    ELF_DEC_WARN_GROWTH, Case, record)

# Golden strings / objects per demo, loaded from golden.json so the samples
# live in one place with their provenance (优化计划 B3).
TONE_STRINGS = ("tone-1khz", "standalone demo start", "TONEVOL")
# TONEVOL now lives in demo_atcmd.o, so a build with HWDEMO_ATCMD_EN=n keeps the
# tone demo but has no AT banner. The string check drops it only in that case.
TONE_AT_STRINGS = ("TONEVOL",)
TONE_SYMBOLS = ("demo_audio_es8375.o", "demo_audio_es8375_at.o")
# Speaker shape: only HWDEMO_AUDIO_MODE=speaker links this PCM and its strings.
SPEAKER_SYMBOL = "g_speaker_1khz_start"
SPEAKER_PCM_BYTES = 960000
SPEAKER_PCM_SHA256 = "b82c80fcdeaa3255b74fdffb531b2a3db531d53acf5a44bedcfd1173a7efd776"
SPEAKER_STRINGS = (
    "mode=speaker asset=1khz_l_0db_30s len=%d duration_ms=%u",
    "speaker cycle=%lu elapsed_ms=%lu",
)
SPEAKER_ASSET = (PROJECT_DIR / "demo/src/demo_audio_es8375/assets/"
                 "speaker_1khz_16k_mono_s16le_30s.pcm")
BATTERY_STRINGS = ("[bat_adc]", "demo start board=L_CT4IT02_1698W source=%s",
                   "battery likely empty or disconnected")
BATTERY_SYMBOLS = ("demo_battery.o",)
# boot splash app (APP_BOOT_SPLASH_EN, default MODE=gif): one module, two
# shapes. The mode is read from the .map: gif links the decoder TU, static only
# the three base TUs. The static payload is a pre-composed 360x360 RGB565
# frame (259200 B); the GIF payload is the default Lierda GIF embedded verbatim.
# Measured 2026-11-23.
SPLASH_SYMBOLS = ("boot_splash.o", "boot_splash_panel.o",
                  "boot_splash_asset.o")
SPLASH_GIF_SYMBOL = "boot_splash_gif.o"
SPLASH_STRINGS_COMMON = ("[boot-splash]", "[boot-splash] demo start")
SPLASH_STRINGS_STATIC = (
    "[boot-splash] mode=static frame=%dx%d bytes=%u",
    "[boot-splash] painted=%d bytes=%u err=%u",
    "[boot-splash] mode=static tag=",
)
SPLASH_STRINGS_GIF = (
    "[boot-splash] gif=%dx%d canvas=%uB",
    "[boot-splash] loop=%u frames=%u elapsed=%ums write_err=%u",
    "[boot-splash] tag=",
)
# demo_button (HWDEMO_BUTTON_PWRKEY_EN): one glue object, the state machine is a
# header. Its "banner" is the first trace of the entry thread, which also
# carries the threshold actually compiled in (measured 2026-11-23).
BUTTON_STRINGS = ("[pwrkey]", "[pwrkey] demo start long=%dms",
                  "[pwrkey] short press n=%u")
BUTTON_SYMBOLS = ("demo_button.o",)
# demo_pomodoro (APP_POMODORO_EN): the page object plus the pure core it
# links. The banner is the shared log prefix; the format tails and the two UI
# strings below only exist when the page and its labels are compiled in
# (measured 2026-11-30 from the V01 image).
POMODORO_STRINGS = ("[pomodoro]", "phase=%s total=%u cycles=%u",
                    "TAP START   SWIPE SKIP", "ROUND %u/%u")
POMODORO_SYMBOLS = ("app_pomodoro/pomodoro_ui.o", "app_pomodoro/pomodoro_core.o")
TONE_BANNER = "AT ready: AT+TONEVOL"
BATTERY_BANNER = "[bat_adc]"
SPLASH_BANNER = "[boot-splash] demo start"
BUTTON_BANNER = "[pwrkey] demo start"
POMODORO_BANNER = "[pomodoro]"

try:
    from common import load_golden
    _ART = load_golden().get("artifact", {})
except Exception:                                     # pragma: no cover
    _ART = {}
TONE_STRINGS = tuple(_ART.get("bin_strings_tone", TONE_STRINGS))
TONE_SYMBOLS = tuple(_ART.get("map_symbols_tone", TONE_SYMBOLS))
BATTERY_STRINGS = tuple(_ART.get("bin_strings_battery", BATTERY_STRINGS))
BATTERY_SYMBOLS = tuple(_ART.get("map_symbols_battery", BATTERY_SYMBOLS))
SPLASH_STRINGS_COMMON = tuple(_ART.get("bin_strings_splash_common", SPLASH_STRINGS_COMMON))
SPLASH_STRINGS_STATIC = tuple(_ART.get("bin_strings_splash_static", SPLASH_STRINGS_STATIC))
SPLASH_STRINGS_GIF = tuple(_ART.get("bin_strings_splash_gif", SPLASH_STRINGS_GIF))
SPLASH_SYMBOLS = tuple(_ART.get("map_symbols_splash", SPLASH_SYMBOLS))
SPLASH_GIF_SYMBOL = tuple(_ART.get("map_symbols_splash_gif", (SPLASH_GIF_SYMBOL,)))[0]
BUTTON_STRINGS = tuple(_ART.get("bin_strings_button", BUTTON_STRINGS))
BUTTON_SYMBOLS = tuple(_ART.get("map_symbols_button", BUTTON_SYMBOLS))
POMODORO_STRINGS = tuple(_ART.get("bin_strings_pomodoro", POMODORO_STRINGS))
POMODORO_SYMBOLS = tuple(_ART.get("map_symbols_pomodoro", POMODORO_SYMBOLS))

# The entry differs per platform: Windows has no make on PATH in a plain shell
# (build.bat injects tools/msys64/usr/bin itself), so a bare `make all` hint
# would send a Windows agent into "'make' is not recognized".
BUILD_COMMAND_HINT = (".\\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 "
                      "MODEMPKG=F8D_A BUILD_MODE=demo <HWDEMO_*_EN=y>  "
                      "[Windows]; make all ... [Linux]  "
                      "(HWDEMO_BATTERY_ADC_EN=y and/or HWDEMO_AUDIO_ES8375_EN=y "
                      "and/or APP_BOOT_SPLASH_EN=y "
                      "[APP_BOOT_SPLASH_MODE=gif|static] "
                      "and/or HWDEMO_BUTTON_PWRKEY_EN=y and/or APP_POMODORO_EN=y)")

_SIZE_LINE = re.compile(
    r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+\S+\s+(\S+\.elf)\s*$", re.M)
_BUILD_END = "Build end : Time-used"


def _missing(name):
    return ERROR, "%s missing under %s; build first (%s)" % (
        name, GCCOUT_DIR, BUILD_COMMAND_HINT)


def _read_map():
    """Return the .map text, or None when it is not built."""
    path = GCCOUT_DIR / MAP_NAME
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def _splash_mode(map_text):
    """'gif' when the decoder TU is linked, otherwise the static shape."""
    return "gif" if SPLASH_GIF_SYMBOL in map_text else "static"


def _splash_symbols(map_text):
    symbols = list(SPLASH_SYMBOLS)
    if _splash_mode(map_text) == "gif":
        symbols.append(SPLASH_GIF_SYMBOL)
    return symbols


def _linked_demos(map_text):
    """Which demo groups the .map links: ('tone'|'battery'|'splash'|'button'|'pomodoro', symbols)."""
    groups = []
    if any(sym in map_text for sym in TONE_SYMBOLS):
        groups.append(("tone", [s for s in TONE_SYMBOLS if s in map_text]))
    if any(sym in map_text for sym in BATTERY_SYMBOLS):
        groups.append(("battery", [s for s in BATTERY_SYMBOLS if s in map_text]))
    if any(sym in map_text for sym in SPLASH_SYMBOLS):
        groups.append(("splash", [s for s in _splash_symbols(map_text)
                                  if s in map_text]))
    if any(sym in map_text for sym in BUTTON_SYMBOLS):
        groups.append(("button", [s for s in BUTTON_SYMBOLS if s in map_text]))
    if any(sym in map_text for sym in POMODORO_SYMBOLS):
        groups.append(("pomodoro", [s for s in POMODORO_SYMBOLS if s in map_text]))
    return groups


_GROUPS = {
    "tone": (TONE_SYMBOLS, TONE_STRINGS, TONE_BANNER),
    "battery": (BATTERY_SYMBOLS, BATTERY_STRINGS, BATTERY_BANNER),
    "button": (BUTTON_SYMBOLS, BUTTON_STRINGS, BUTTON_BANNER),
    "pomodoro": (POMODORO_SYMBOLS, POMODORO_STRINGS, POMODORO_BANNER),
}


def _symbols_for(demo, map_text=""):
    if demo == "splash":
        return _splash_symbols(map_text)
    return _GROUPS[demo][0]


def _strings_for(demo, map_text=""):
    if demo == "splash":
        mode = _splash_mode(map_text)
        return SPLASH_STRINGS_COMMON + (
            SPLASH_STRINGS_GIF if mode == "gif" else SPLASH_STRINGS_STATIC)
    return _GROUPS[demo][1]


def linked_demo_names():
    """Demos the built image links, as a set of 'tone' / 'battery' / 'splash'
    / 'button'.

    Returns None when the answer cannot be established (no .map, unreadable
    file): callers must treat None as "unknown" and never as "absent" -- a
    missing artifact is not evidence that a feature is missing (2026-10-21)."""
    map_text = _read_map()
    if map_text is None:
        return None
    return set(demo for demo, _ in _linked_demos(map_text))


#: The two build shapes link different boot owners (docs/internal/examples/L_CT4IT02_1698W/docs/ui-layer-contract.md):
#: demo mode links demo_ui_boot.o, app mode links app_ui_boot.o. Inside an
#: artefact that is the one reliable way to tell them apart, and the app build
#: legitimately contains no demo objects at all - which used to make the three
#: demo-shaped checks below report "no known demo object" as a failure.
DEMO_BOOT_OBJECT = "demo_ui_boot.o"
APP_OBJECTS = ("app_ui_boot.o", "app_menu.o")


def _is_app_build(map_text):
    return (DEMO_BOOT_OBJECT not in map_text) and ("app_ui_boot.o" in map_text)


def _is_speaker_build(map_text):
    """The compile-time speaker shape is present in the linked image."""
    return SPEAKER_SYMBOL in (map_text or "")


def case_bin_strings(ctx):
    """The golden-sample strings of every linked demo must be in the .bin."""
    path = GCCOUT_DIR / BIN_NAME
    if not path.is_file():
        record(ctx, "l2_bin_strings", "locate .bin", BIN_NAME,
               "file exists under gccout", "missing", False)
        return _missing(BIN_NAME)
    map_text = _read_map()
    if map_text is None:
        record(ctx, "l2_bin_strings", "locate .map", MAP_NAME,
               "the .map identifies the linked demos", "missing", False)
        return _missing(MAP_NAME)
    groups = _linked_demos(map_text)
    if not groups:
        record(ctx, "l2_bin_strings", "identify the linked demo", MAP_NAME,
               "tone and/or battery and/or boot splash and/or button and/or pomodoro demo objects linked",
               "none of %s / %s / %s / %s / %s linked" % (list(TONE_SYMBOLS),
                                                          list(BATTERY_SYMBOLS),
                                                          list(SPLASH_SYMBOLS),
                                                          list(BUTTON_SYMBOLS),
                                                          list(POMODORO_SYMBOLS)), False)
        if _is_app_build(map_text):
            missing = [obj for obj in APP_OBJECTS if obj not in map_text]
            record(ctx, "l2_bin_strings", "app build: shell objects linked",
                   "app_ui_boot.o and app_menu.o in the .map",
                   "both linked",
                   "linked" if not missing else "missing %s" % ", ".join(missing),
                   not missing)
            if missing:
                return FAIL, "app build is missing %s" % ", ".join(missing)
            return PASS, ("app product image: shell objects linked; the demo "
                          "golden strings do not apply to this build")
        return FAIL, ("the image links no known demo object (%s); "
                      "cannot attribute the artifact to a feature"
                      % BUILD_COMMAND_HINT)
    data = path.read_bytes()
    all_ok = True
    summary = []
    for demo, symbols in groups:
        wanted = _strings_for(demo, map_text)
        if demo == "tone" and "demo_audio_es8375_at.o" not in map_text:
            wanted = tuple(s for s in wanted if s not in TONE_AT_STRINGS)
        if demo == "tone" and _is_speaker_build(map_text):
            wanted = tuple(wanted) + SPEAKER_STRINGS
        counts = dict((s, data.count(s.encode("ascii"))) for s in wanted)
        absent = [s for s, c in counts.items() if c < 1]
        all_ok = all_ok and not absent
        summary.append("%s(%s): %s" % (demo, ",".join(symbols), counts))
        record(ctx, "l2_bin_strings", "count %s golden strings" % demo, BIN_NAME,
               "each of %s >= 1" % list(wanted),
               "counts: %s" % counts, not absent)
    if not all_ok:
        return FAIL, "strings absent from %s: %s" % (BIN_NAME, "; ".join(summary))
    return PASS, "size %d B; %s" % (len(data), "; ".join(summary))


def case_map_symbols(ctx):
    """Every linked demo's object files must appear in the .map."""
    map_text = _read_map()
    if map_text is None:
        record(ctx, "l2_map_symbols", "locate .map", MAP_NAME,
               "file exists under gccout", "missing", False)
        return _missing(MAP_NAME)
    groups = _linked_demos(map_text)
    if not groups:
        record(ctx, "l2_map_symbols", "identify the linked demo", MAP_NAME,
               "tone and/or battery and/or boot splash and/or button and/or pomodoro demo objects linked",
               "none of %s / %s / %s / %s / %s linked" % (list(TONE_SYMBOLS),
                                                          list(BATTERY_SYMBOLS),
                                                          list(SPLASH_SYMBOLS),
                                                          list(BUTTON_SYMBOLS),
                                                          list(POMODORO_SYMBOLS)), False)
        if _is_app_build(map_text):
            missing = [obj for obj in APP_OBJECTS if obj not in map_text]
            record(ctx, "l2_map_symbols", "app build: shell objects linked",
                   "app_ui_boot.o and app_menu.o in the .map",
                   "both linked",
                   "linked" if not missing else "missing %s" % ", ".join(missing),
                   not missing)
            if missing:
                return FAIL, "app build is missing %s" % ", ".join(missing)
            return PASS, ("app product image: shell objects linked; the demo "
                          "object check does not apply to this build")
        return FAIL, "no known demo object appears in %s" % MAP_NAME
    # A demo is only "linked" when all of its objects are there; a partial
    # match (e.g. the .c without the AT file) is exactly what this detects.
    incomplete = []
    for demo, found in groups:
        wanted = list(_symbols_for(demo, map_text))
        if demo == "tone" and "demo_audio_es8375_at.o" not in map_text:
            # HWDEMO_ATCMD_EN=n (or the TONE AT sub-switch off) drops the handler
            # object while the sound demo itself stays linked.
            wanted.remove("demo_audio_es8375_at.o")
        absent = [s for s in wanted if s not in map_text]
        if absent:
            incomplete.append("%s: missing %s" % (demo, ", ".join(absent)))
        record(ctx, "l2_map_symbols", "find %s objects" % demo, MAP_NAME,
               "each of %s present" % list(wanted),
               "absent: %s" % (", ".join(absent) if absent else "none"),
               not absent)
    if _is_speaker_build(map_text):
        absent = [s for s in (SPEAKER_SYMBOL, "g_speaker_1khz_end")
                  if s not in map_text]
        record(ctx, "l2_map_symbols", "find speaker asset symbols", MAP_NAME,
               "g_speaker_1khz_start/end present",
               "absent: %s" % ", ".join(absent) if absent else "both present",
               not absent)
        if absent:
            incomplete.append("speaker asset: missing %s" % ", ".join(absent))
    if incomplete:
        return FAIL, "symbols absent from %s: %s" % (MAP_NAME,
                                                     "; ".join(incomplete))
    return PASS, "; ".join("%s objects all linked (%s)"
                           % (demo, ", ".join(syms)) for demo, syms in groups)


def case_pkg_size_budget(ctx):
    """binpkg size stays within +-5% of the measured baseline (doc 8).

    The speaker shape deliberately links a known 960,000 B PCM payload, so its
    reference is the same baseline plus that payload. Any other growth still
    has to fit the normal tolerance; tone/record budgets are unchanged."""
    path = GCCOUT_DIR / PKG_NAME
    if not path.is_file():
        record(ctx, "l2_pkg_size_budget", "locate .binpkg", PKG_NAME,
               "file exists under gccout", "missing", False)
        return _missing(PKG_NAME)
    size = path.stat().st_size
    speaker = _is_speaker_build(_read_map() or "")
    baseline = PKG_BASELINE_BYTES + (SPEAKER_PCM_BYTES if speaker else 0)
    delta = (size - baseline) / float(baseline)
    within = abs(delta) <= PKG_SIZE_TOLERANCE
    record(ctx, "l2_pkg_size_budget", "measure .binpkg size", PKG_NAME,
           "+/-%d%% of baseline %d B%s" % (
               int(PKG_SIZE_TOLERANCE * 100), baseline,
               " (includes known speaker PCM)" if speaker else ""),
           "%d B (%+.2f%%)" % (size, delta * 100), within)
    if not within:
        return WARN, "%s is %d B (%+.1f%% vs baseline %d B); review the size delta" % (
            PKG_NAME, size, delta * 100, baseline)
    return PASS, "%d B (%+.2f%% vs baseline %d B%s)" % (
        size, delta * 100, baseline,
        "; speaker PCM accounted" if speaker else "")


def _read_build_log(ctx):
    if not ctx.build_log:
        return None
    path = Path(ctx.build_log)
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def case_resource_budget(ctx):
    """FLASH/RAM growth warns beyond +10% dec over the measured baseline.

    In speaker mode the known PCM is an expected part of the ELF dec; subtract
    it via the same baseline+payload reference, leaving ordinary growth on the
    original +10% rule."""
    text = _read_build_log(ctx)
    if text is None:
        record(ctx, "l2_resource_budget", "read build log", "--build-log",
               "a build log is supplied", "not supplied", False)
        return SKIP, "no --build-log given; pass the build log to check size growth"
    match = _SIZE_LINE.search(text)
    if not match:
        record(ctx, "l2_resource_budget", "parse size line", "text data bss dec ...",
               "size line present", "not found", False)
        return SKIP, "no 'text data bss dec hex filename' size line in the build log"
    dec = int(match.group(4))
    speaker = _is_speaker_build(_read_map() or "")
    baseline = ELF_DEC_BASELINE + (SPEAKER_PCM_BYTES if speaker else 0)
    growth = (dec - baseline) / float(baseline)
    within = growth <= ELF_DEC_WARN_GROWTH
    record(ctx, "l2_resource_budget", "compare elf dec", "dec=%d" % dec,
           "growth <= +%d%% of baseline %d%s" % (
               int(ELF_DEC_WARN_GROWTH * 100), baseline,
               " (includes known speaker PCM)" if speaker else ""),
           "%+.2f%%" % (growth * 100), within)
    if not within:
        return WARN, "elf dec=%d is %+.1f%% over baseline %d; review FLASH/RAM growth" % (
            dec, growth * 100, baseline)
    return PASS, "elf dec=%d (%+.2f%% vs baseline %d%s)" % (
        dec, growth * 100, baseline,
        "; speaker PCM accounted" if speaker else "")


def case_build_end_marker(ctx):
    """The build log must reach the Build end marker (doc 3.3)."""
    text = _read_build_log(ctx)
    if text is None:
        record(ctx, "l2_build_end_marker", "read build log", "--build-log",
               "a build log is supplied", "not supplied", False)
        return SKIP, "no --build-log given; pass the build log to check the build marker"
    present = _BUILD_END in text
    record(ctx, "l2_build_end_marker", "find build end marker", _BUILD_END,
           "marker present", "present" if present else "absent", present)
    if not present:
        return FAIL, "build log has no '%s' marker; the build did not finish" % _BUILD_END
    return PASS, "Build end marker present"


def case_bin_at_ready_banner(ctx):
    """Every linked demo's AT-ready banner must be inside the application .bin.

    L0 (l0_doc_strings_in_source) asserts the banner strings in the demo
    source; this case asserts they reached the linked image, i.e. the
    registration trace string was not optimized or stripped out."""
    path = GCCOUT_DIR / BIN_NAME
    if not path.is_file():
        record(ctx, "l2_bin_at_ready_banner", "locate .bin", BIN_NAME,
               "file exists under gccout", "missing", False)
        return _missing(BIN_NAME)
    map_text = _read_map()
    if map_text is None:
        record(ctx, "l2_bin_at_ready_banner", "locate .map", MAP_NAME,
               "the .map identifies the linked demos", "missing", False)
        return _missing(MAP_NAME)
    groups = _linked_demos(map_text)
    if not groups:
        record(ctx, "l2_bin_at_ready_banner", "identify the linked demo", MAP_NAME,
               "tone and/or battery and/or boot splash and/or button and/or pomodoro demo objects linked",
               "no known demo object linked", False)
        if _is_app_build(map_text):
            missing = [obj for obj in APP_OBJECTS if obj not in map_text]
            record(ctx, "l2_bin_at_ready_banner", "app build: shell objects linked",
                   "app_ui_boot.o and app_menu.o in the .map",
                   "both linked",
                   "linked" if not missing else "missing %s" % ", ".join(missing),
                   not missing)
            if missing:
                return FAIL, "app build is missing %s" % ", ".join(missing)
            return PASS, ("app product image: shell objects linked; the demo AT "
                          "banners do not apply to this build")
        return FAIL, "no known demo object appears in %s" % MAP_NAME
    # The tone banner only exists when the AT volume command is compiled in;
    # a battery-only image legitimately has no TONEVOL handler.
    sentences = []
    for demo, symbols in groups:
        if demo == "tone":
            if "demo_audio_es8375_at.o" not in symbols:
                continue
            sentences.append((demo, TONE_BANNER, "the AT volume handler is linked"))
        elif demo == "battery":
            # The battery AT banner moved to demo_atcmd.o; without the AT
            # object the demo is still linked but advertises nothing.
            if "demo_battery_at.o" not in map_text:
                continue
            sentences.append((demo, BATTERY_BANNER, "the battery demo is linked"))
        elif demo == "splash":
            sentences.append((demo, SPLASH_BANNER,
                              "the boot splash entry thread is linked"))
        elif demo == "button":
            sentences.append((demo, BUTTON_BANNER,
                              "the button demo entry thread is linked"))
        elif demo == "pomodoro":
            sentences.append((demo, POMODORO_BANNER,
                              "the pomodoro entry thread is linked"))
    if not sentences:
        return SKIP, ("no demo with an AT-ready banner is linked "
                      "(objects: %s)" % ", ".join(s for _, syms in groups for s in syms))
    data = path.read_bytes()
    bad = []
    for demo, banner, why in sentences:
        count = data.count(banner.encode("ascii"))
        record(ctx, "l2_bin_at_ready_banner", "count %s banner" % demo, BIN_NAME,
               "%r present (>= 1) because %s" % (banner, why),
               "count=%d (size %d B)" % (count, len(data)), count >= 1)
        if count < 1:
            bad.append(banner)
    if bad:
        return FAIL, "%s absent from %s (count=0)" % (", ".join(bad), BIN_NAME)
    return PASS, "banners present in %s: %s" % (
        BIN_NAME, ", ".join(b for _, b, _ in sentences))


SPLASH_DIR = (REPO_ROOT / "examples/L_CT4IT02_1698W/app/src/app_boot_splash")
SPLASH_ASSET_TU = SPLASH_DIR / "boot_splash_asset.c"
_SPLASH_META = _ART.get("boot_splash_assets", {})
SPLASH_DEFAULT_GIF = REPO_ROOT / _SPLASH_META.get(
    "default_gif",
    "examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/lierda_boot_360x360_30f.gif")
SPLASH_DEFAULT_STATIC = REPO_ROOT / _SPLASH_META.get(
    "default_static",
    "examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/"
    "lierda_logo_360x360.rgb565")
SPLASH_STATIC_BYTES = int(_SPLASH_META.get("static_bytes", 259200))
SPLASH_STATIC_SHA256 = _SPLASH_META.get(
    "static_sha256",
    "dc5295dc72e39510a3497f6c81dd407f7fd7c444754002727218d66211be18af")


def _rel(path):
    """Repository-relative POSIX path; evidence must never carry absolute paths."""
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return path.name


def case_boot_splash_payload(ctx):
    """The boot splash payload must be inside the .bin, byte-identical.

    Static mode ships the build-time 360x360 RGB565 frame (259200 B, sha256
    locked in golden.json); gif mode ships the default Lierda GIF. The asset
    translation unit declares no trace string of its own, so this payload
    probe is the only machine proof that `.incbin` actually shipped. The
    BOOT_SPLASH_ASSET / BOOT_ASSET_TAG override hooks are asserted as wiring;
    a build that really overrides the payload is a separate explicit build."""
    cid = "l2_boot_splash_payload"
    path = GCCOUT_DIR / BIN_NAME
    if not path.is_file():
        record(ctx, cid, "locate .bin", BIN_NAME,
               "file exists under gccout", "missing", False)
        return _missing(BIN_NAME)
    map_text = _read_map()
    if map_text is None:
        record(ctx, cid, "locate .map", MAP_NAME,
               "the .map identifies the linked demo", "missing", False)
        return _missing(MAP_NAME)
    if not any(s in map_text for s in SPLASH_SYMBOLS):
        record(ctx, cid, "check the demo is linked", MAP_NAME,
               "demo_boot_splash support compiled in",
               "not linked (APP_BOOT_SPLASH_EN off)", False)
        return SKIP, "the boot splash demo is not linked; nothing to verify"

    mode = _splash_mode(map_text)
    asset = SPLASH_DEFAULT_GIF if mode == "gif" else SPLASH_DEFAULT_STATIC
    if not asset.is_file():
        record(ctx, cid, "locate the default %s asset" % mode, _rel(asset),
               "file exists", "missing", False)
        return ERROR, "default asset not found at %s" % _rel(asset)

    payload = asset.read_bytes()
    data = path.read_bytes()

    if mode == "static":
        size_ok = len(payload) == SPLASH_STATIC_BYTES
        digest = hashlib.sha256(payload).hexdigest()
        sha_ok = digest == SPLASH_STATIC_SHA256
        record(ctx, cid, "check the 360x360 frame size", _rel(asset),
               "%d B" % SPLASH_STATIC_BYTES, "%d B" % len(payload), size_ok)
        record(ctx, cid, "check the frame sha256", _rel(asset),
               SPLASH_STATIC_SHA256, digest, sha_ok)
        if not size_ok:
            return FAIL, ("the static asset is %d B, expected %d B"
                          % (len(payload), SPLASH_STATIC_BYTES))
        if not sha_ok:
            return FAIL, "the static frame sha256 does not match the locked default"
    else:
        magic_ok = payload[:6] in (b"GIF87a", b"GIF89a")
        record(ctx, cid, "check the GIF magic", _rel(asset),
               "GIF87a / GIF89a", payload[:6].decode("ascii", "replace"),
               magic_ok)
        if not magic_ok:
            return FAIL, "the default gif asset does not start with a GIF magic"

    offset = data.find(payload)
    present = offset >= 0
    record(ctx, cid, "locate the %s payload in the .bin" % mode,
           "the %d B default %s appears in the .bin" % (len(payload), mode),
           "an exact contiguous run of that length",
           ("offset 0x%x" % offset) if present else "not found", present)
    exact = present and data[offset:offset + len(payload)] == payload
    record(ctx, cid, "compare the embedded run",
           "embedded bytes == source file bytes",
           "byte-identical", "identical" if exact else "differs", exact)

    asset_tu = SPLASH_ASSET_TU.read_text(encoding="utf-8") \
        if SPLASH_ASSET_TU.is_file() else ""
    literal = _rel(asset)
    override_ok = ("#ifdef BOOT_SPLASH_ASSET" in asset_tu and
                   "BOOT_SPLASH_ASSET" in asset_tu and
                   f'.incbin \\"{literal}\\"' in asset_tu)
    record(ctx, cid, "check default .incbin + override branch",
           "project asset TU",
           "asset TU embeds %s and keeps the BOOT_SPLASH_ASSET branch" % literal,
           "ok" if override_ok else "missing", override_ok)

    makefile = (PROJECT_DIR / "Makefile").read_text(encoding="utf-8")
    flags_ok = ("-DBOOT_SPLASH_ASSET=" in makefile and
                "-DDEMO_BOOT_ASSET_TAG=" in makefile)
    record(ctx, cid, "check override compile flags", "project Makefile",
           "-DBOOT_SPLASH_ASSET and -DDEMO_BOOT_ASSET_TAG passed",
           "present" if flags_ok else "missing", flags_ok)

    tag_needle = ("[boot-splash] mode=static tag=" if mode == "static"
                  else "[boot-splash] tag=")
    tag_ok = data.count(tag_needle.encode("ascii")) >= 1
    record(ctx, cid, "check the tag line reached the .bin", BIN_NAME,
           "%r present (>= 1)" % tag_needle,
           "count=%d" % data.count(tag_needle.encode("ascii")), tag_ok)

    if not present:
        return FAIL, ("the %d B %s payload is absent from %s; .incbin, "
                      "-Wa,-I$(TOP) or BOOT_SPLASH_ASSET is broken"
                      % (len(payload), mode, BIN_NAME))
    if not exact:
        return FAIL, "the embedded boot splash run does not match the source asset"
    if not override_ok:
        return FAIL, "the asset TU lost its default .incbin or override branch"
    if not flags_ok:
        return FAIL, "the Makefile lost the asset/tag override compile flags"
    if not tag_ok:
        return FAIL, "%r is absent from %s" % (tag_needle, BIN_NAME)
    return PASS, ("%s: %d B payload embedded verbatim at 0x%x of a %d B %s; "
                  "override hooks and tag line present"
                  % (mode, len(payload), offset, len(data), BIN_NAME))


def case_speaker_asset(ctx):
    """The speaker shape must carry the exact converted 30 s PCM in the .bin.

    The 960,000 B payload is the only deliberate size growth of this shape.
    Matching it byte-for-byte proves .incbin actually shipped the converted
    asset rather than the 32,000 B default tone or a stale object, and the
    budget cases exempt only this known payload."""
    cid = "l2_speaker_asset"
    map_text = _read_map()
    if map_text is None:
        record(ctx, cid, "locate .map", MAP_NAME, "file exists", "missing", False)
        return _missing(MAP_NAME)
    if not _is_speaker_build(map_text):
        record(ctx, cid, "check linked shape", MAP_NAME,
               "speaker symbol present", "not linked (tone/record or other demo)",
               True)
        return SKIP, "speaker shape is not linked in this image"

    path = GCCOUT_DIR / BIN_NAME
    if not path.is_file():
        record(ctx, cid, "locate .bin", BIN_NAME, "file exists", "missing", False)
        return _missing(BIN_NAME)
    payload = SPEAKER_ASSET.read_bytes() if SPEAKER_ASSET.is_file() else b""
    digest = hashlib.sha256(payload).hexdigest()
    asset_ok = (len(payload) == SPEAKER_PCM_BYTES and
                digest == SPEAKER_PCM_SHA256)
    record(ctx, cid, "check converted PCM asset",
           "assets/speaker_1khz_16k_mono_s16le_30s.pcm",
           "%d B sha256=%s" % (SPEAKER_PCM_BYTES, SPEAKER_PCM_SHA256),
           "%d B sha256=%s" % (len(payload), digest), asset_ok)
    data = path.read_bytes()
    offset = data.find(payload) if payload else -1
    present = offset >= 0
    exact = present and data[offset:offset + len(payload)] == payload
    record(ctx, cid, "locate speaker PCM in .bin", BIN_NAME,
           "the 960000 B PCM appears as one contiguous run",
           ("offset 0x%x" % offset) if present else "not found", present)
    record(ctx, cid, "compare embedded speaker PCM", BIN_NAME,
           "embedded bytes == converted asset bytes",
           "identical" if exact else "differs", exact)
    if not asset_ok:
        return FAIL, "speaker PCM asset is missing or does not match the frozen hash"
    if not present:
        return FAIL, "speaker PCM payload is absent from the .bin"
    if not exact:
        return FAIL, "embedded speaker PCM differs from the source asset"
    return PASS, ("speaker PCM 960000 B embedded verbatim at 0x%x of %d B %s"
                  % (offset, len(data), BIN_NAME))


CASES = [
    Case("l2_bin_strings", "L2", case_bin_strings),
    Case("l2_map_symbols", "L2", case_map_symbols),
    Case("l2_pkg_size_budget", "L2", case_pkg_size_budget),
    Case("l2_resource_budget", "L2", case_resource_budget),
    Case("l2_build_end_marker", "L2", case_build_end_marker),
    Case("l2_bin_at_ready_banner", "L2", case_bin_at_ready_banner),
    Case("l2_boot_splash_payload", "L2", case_boot_splash_payload),
    Case("l2_speaker_asset", "L2", case_speaker_asset),
]
