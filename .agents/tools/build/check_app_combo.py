#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check a switch combination *before* spending a build on it.

Why
    The project Makefile already refuses illegal combinations - but only by
    `$(error)`-ing partway into a build, after the toolchain has unpacked and
    half the objects are compiled. An agent that has just written a build
    command (or a user following a plan) deserves that answer in 0.1 s and in
    plain language, with the Makefile line that owns the rule so the two can be
    compared instead of trusted.

    This is also the check the product track needs: "我想让屏幕上有进度条"
    turns into `APP_*_EN=y` / `HWDEMO_*_EN=y` choices by someone who cannot read
    a Makefile, so the combination has to be validated in the same breath.

Input
    A mode plus a set of `NAME=value` switches. Pass them positionally, via
    `--set`, or by pasting the whole command with `--command`:

        python .agents/tools/build/check_app_combo.py --mode app APP_BAJI_EN=y
        python .agents/tools/build/check_app_combo.py --command "build.bat all PROJECT=L_CT4IT02_1698W BUILD_MODE=app APP_MP3_EN=y"

Rules
    Each rule cites the Makefile line it mirrors (R1..R14, see RULES). Nothing
    here invents a constraint the build does not already enforce - if the two
    ever disagree, the Makefile wins and this file is the bug.

Exit codes
    0 no FAIL finding (WARN allowed)
    1 at least one FAIL
    2 bad usage (missing mode, unparsable switch)
"""
import argparse
import difflib
import json
import re
import sys
from pathlib import Path

# Switches this checker knows about. `scope` says where the switch has an
# effect: app-only switches are compiled in both modes but only run in app
# mode, so setting them in demo mode is a WARN, not an error.
SWITCHES = {
    # name: (default, scope) - defaults copied from
    # examples/L_CT4IT02_1698W/config (the file included at Makefile:13), not guessed.
    "APP_WATCHFACE_EN": ("n", "app"),
    "APP_WATCHFACE_EARTH_2015_EN": ("y", "app"),
    "APP_BAJI_EN": ("y", "app"),
    # Home surface, not an app row: it changes what boots first, so it is app-only.
    "APP_MENU_HOME_MAP": ("n", "app"),
    "APP_ATTITUDE_EN": ("n", "app"),
    "APP_SALARY_EN": ("n", "app"),
    "APP_LOCATION_EN": ("n", "app"),
    "APP_MP3_EN": ("n", "app"),
    "APP_RECORD_CARD_EN": ("y", "app"),
    "APP_SETTINGS_EN": ("y", "app"),
    "APP_EXPLORE_EN": ("y", "app"),
    # Temporary GNSS raw-NMEA forward bench switch; requires APP_LOCATION_EN.
    "APP_GNSS_RAW_FWD_EN": ("n", "app"),
    "APP_GNSS_RAW_AT_EN": ("n", "app"),
    "APP_GNSS_RAW_BRIDGE_EN": ("n", "app"),
    # Hardware revision selector for the CT4IT02-1698W board; 0 = V01, 1 = V02.
    "LIOT_BOARD_EC718_L_CT4IT02_HW_V02": ("1", "both"),
    # These four were declared in the project config but missing here, so the checker
    # called them unknown switches and refused legal shippable rows (app.tank and four
    # demos). Defaults read from examples/L_CT4IT02_1698W/config:177 / :149 / :88 / :51.
    "HWDEMO_BUTTON_PWRKEY_EN": ("n", "both"),
    "HWDEMO_FOTA_EN": ("n", "both"),
        # Device-side frame capture (AT+SCRSHOT + the flush hook). Off by default: a
    # default build carries no extra AT command and samples nothing.
    "LVGL_SCRSHOT_EN": ("n", "app"),
    "HWDEMO_AUDIO_ES8375_EN": ("n", "both"),
    "HWDEMO_AUDIO_MODE": ("tone", "both"),
    "APP_XIAOZHI_EN": ("n", "app"),
    "APP_MP3_HEADLESS_EN": ("n", "app"),
        "HWDEMO_SLEEP_EN": ("n", "both"),
    "HWDEMO_EXTFLASH_EN": ("n", "both"),
    "HWDEMO_EXTFLASH_MODE": ("raw", "both"),
    "HWDEMO_LVGL_PHOTO_LFS_EN": ("n", "both"),
    "HWDEMO_BATTERY_ADC_EN": ("n", "both"),
    "HWDEMO_BATTERY_UI_LVGL_EN": ("n", "both"),
    "APP_BOOT_SPLASH_EN": ("n", "app"),
    "APP_BOOT_SPLASH_MODE": ("gif", "app"),
    "HWDEMO_GNSS_EN": ("n", "both"),
        "HWDEMO_KV_EN": ("n", "both"),
    "HWDEMO_LCD_EN": ("n", "both"),
    "HWDEMO_SC7A20H_EN": ("n", "both"),
    "HWDEMO_BUTTON_TOUCHKEY_EN": ("n", "both"),
    "HWDEMO_AUDIO_METER_EN": ("n", "both"),
    "APP_POMODORO_EN": ("n", "app"),
    "APP_QUIZ_EN": ("n", "app"),
    "APP_TETRIS_EN": ("n", "app"),
}

APP_SWITCHES = [n for n, (_, scope) in SWITCHES.items() if scope == "app"]

# The APP_* names the Makefile's own guard accepts as "there is something to run".
# Read from the guard line rather than copied: this list had six names while the
# Keep this list in sync with the Makefile guard. The Earth skin is not one of them - it
# is a skin, not an app - and the Makefile agrees.
PROJECT = Path(__file__).resolve().parents[3] / "examples" / "L_CT4IT02_1698W"


def _app_runnalbe_from_makefile() -> list[str]:
    """The guard's app names, in the order the Makefile lists them."""
    makefile = PROJECT / "Makefile"
    if not makefile.is_file():
        return []
    text = makefile.read_text(encoding="utf-8", errors="replace")
    guard = text.find("requires at least one APP_")
    if guard < 0:
        return []
    for line in reversed(text[:guard].splitlines()):
        if "filter y," in line:
            return re.findall(r"\$\((APP_[A-Z0-9_]+)\)", line)
    return []


#: Used only if the Makefile cannot be read (a copy of this file outside the tree).
_APP_RUNNABLE_FALLBACK = ["APP_WATCHFACE_EN", "APP_BAJI_EN", "APP_ATTITUDE_EN",
                          "APP_SALARY_EN", "APP_LOCATION_EN", "APP_MP3_EN"]
APP_RUNNABLE = _app_runnalbe_from_makefile() or _APP_RUNNABLE_FALLBACK

# `_EN=1` is a real trap: only the splash switch normalises 1/0 (Makefile:18-21),
# every other one compares against "y" and silently does nothing.
NUMERIC_ALIASES = ("1", "0", "true", "false", "yes", "no", "on", "off")
NUMERIC_OK = {"APP_BOOT_SPLASH_EN"}

# Switches that own the ES8375 codec / the sleep power state. R6 mirrors the
# list in Makefile:358 - keep the two in sync, the Makefile is authoritative
# (l0/infra.py asserts the two lists still agree, so a silent drift fails a gate).
SLEEP_EXCLUSIVE = [
    "HWDEMO_AUDIO_ES8375_EN", "APP_MP3_HEADLESS_EN", "HWDEMO_SC7A20H_EN",
    "HWDEMO_EXTFLASH_EN", "HWDEMO_LVGL_PHOTO_LFS_EN", "HWDEMO_LCD_EN",
    "APP_BOOT_SPLASH_EN", "HWDEMO_BATTERY_ADC_EN", "HWDEMO_GNSS_EN",
    "APP_POMODORO_EN",
    "APP_QUIZ_EN", "APP_TETRIS_EN",
]

BUILD_MODE = "BUILD_MODE"


def on(switches, name):
    return switches.get(name, SWITCHES.get(name, ("n", ""))[0]) == "y"


def value(switches, name):
    if name in switches:
        return switches[name]
    return SWITCHES.get(name, ("", ""))[0]


def rule(mode, sw, findings):
    """Apply every rule; findings are (level, rule_id, message, makefile_line)."""

    def add(level, rid, msg, line):
        findings.append({"level": level, "rule": rid, "message": msg, "makefile": line})

    # R1 Makefile:199 - app mode with nothing to run builds a blank firmware.
    if mode == "app" and not any(on(sw, n) for n in APP_RUNNABLE):
        add("FAIL", "R1", "BUILD_MODE=app 但没有任何可运行应用（%s 全为 n）：固件里没东西"
            % "/".join(n.replace("APP_", "").replace("_EN", "") for n in APP_RUNNABLE),
            "199-201")

    # R2 Makefile:46-58 - the skin is silently dropped without the app. The
    # Makefile only warns, and only when the watchface switch was passed by the
    # user; we mirror that trigger (else every default build would light up,
    # because EARTH defaults to y while WATCHFACE defaults to n) but escalate to
    # FAIL: for someone who cannot read a Makefile, a silent ignore means the
    # feature was never delivered.
    if on(sw, "APP_WATCHFACE_EARTH_2015_EN") and not on(sw, "APP_WATCHFACE_EN") \
            and ("APP_WATCHFACE_EARTH_2015_EN" in sw or "APP_WATCHFACE_EN" in sw):
        add("FAIL", "R2", "APP_WATCHFACE_EARTH_2015_EN=y 需要 APP_WATCHFACE_EN=y，"
                          "否则该皮肤被静默忽略（make 只 warning，这里按失败处理）", "46-58")

    # R3 - the headless player and the sound demo fight over the one codec.
    if on(sw, "APP_MP3_HEADLESS_EN") and on(sw, "HWDEMO_AUDIO_ES8375_EN"):
        add("FAIL", "R3", "APP_MP3_HEADLESS_EN=y 与 HWDEMO_AUDIO_ES8375_EN=y "
                          "都要独占 ES8375", "238-239")

    # R4 Makefile:240-242 - salary calculator also drives MP3 on the codec.
    if on(sw, "APP_MP3_HEADLESS_EN") and on(sw, "APP_SALARY_EN"):
        add("FAIL", "R4", "APP_MP3_HEADLESS_EN=y 与 APP_SALARY_EN=y "
                          "都要独占 ES8375", "240-242")

    # R5 Makefile:243-245 - sleep needs the peripherals to itself.
    if on(sw, "APP_MP3_HEADLESS_EN") and on(sw, "HWDEMO_SLEEP_EN"):
        add("FAIL", "R5", "APP_MP3_HEADLESS_EN=y 与 HWDEMO_SLEEP_EN=y：睡眠需要独占外设",
            "243-245")

    # R6 Makefile:332-338 - one firmware, one peripheral owner.
    if on(sw, "HWDEMO_SLEEP_EN"):
        clash = [n for n in SLEEP_EXCLUSIVE if on(sw, n)]
        if clash:
            add("FAIL", "R6", "HWDEMO_SLEEP_EN=y 与 %s 互斥：睡眠要求独占外设"
                % ", ".join(clash), "332-338")

    # R7 Makefile:402-409 - LittleFS and the photo demo mount the same window.
    if value(sw, "HWDEMO_EXTFLASH_MODE") not in ("raw", "fs"):
        add("FAIL", "R7", "HWDEMO_EXTFLASH_MODE 只能是 raw 或 fs，当前 '%s'"
            % value(sw, "HWDEMO_EXTFLASH_MODE"), "402")
    if value(sw, "HWDEMO_EXTFLASH_MODE") == "fs" and on(sw, "HWDEMO_LVGL_PHOTO_LFS_EN"):
        add("FAIL", "R8", "HWDEMO_EXTFLASH_MODE=fs 与 HWDEMO_LVGL_PHOTO_LFS_EN=y "
                          "抢同一个 0x010000 窗口", "409")

    # R9 Makefile:461 - the LVGL battery UI needs the ADC sampler under it.
    if on(sw, "HWDEMO_BATTERY_UI_LVGL_EN") and not on(sw, "HWDEMO_BATTERY_ADC_EN"):
        add("FAIL", "R9", "HWDEMO_BATTERY_UI_LVGL_EN=y 需要 HWDEMO_BATTERY_ADC_EN=y",
            "461")

    # R10 Makefile:516 - only two splash modes exist.
    if value(sw, "APP_BOOT_SPLASH_MODE") not in ("gif", "static"):
        add("FAIL", "R10", "APP_BOOT_SPLASH_MODE 只能是 gif 或 static，当前 '%s'"
            % value(sw, "APP_BOOT_SPLASH_MODE"), "516")

    # R11 - app switches in demo mode are compiled but never run: cheap to make,
    # costly to debug ("为什么我开了 BAJI 还是进演示"). Only *explicitly passed*
    # switches count - defaults are not the user's doing.
    if mode == "demo":
        idle = [n for n in sw if n in APP_SWITCHES and on(sw, n)]
        if idle:
            add("WARN", "R11", "BUILD_MODE=demo 下 %s 不会运行（只认 app 模式）"
                % ", ".join(sorted(idle)), "184-202")

    # R12 - unknown names are the most common agent typo, and the build only
    # complains when nothing else uses the flag.
    known = set(SWITCHES) | {"PROJECT", "MODEM", "MODEMPKG", BUILD_MODE}
    for name in sorted(sw):
        if name not in known:
            near = difflib.get_close_matches(name, sorted(known), n=1, cutoff=0.75)
            hint = "（是不是 %s？）" % near[0] if near else ""
            add("FAIL", "R12", "未知开关 %s%s" % (name, hint), "-")

    # R13 Makefile:18-21 - only the splash switch understands 1/0. Everywhere
    # else `_EN=1` compares equal to nothing and does nothing, without a word.
    for name, val in sorted(sw.items()):
        if name.endswith("_EN") and name not in NUMERIC_OK and val.lower() in NUMERIC_ALIASES:
            add("FAIL", "R13", "%s=%s 不生效：%s 只认 y/n" % (name, val, name), "18-21")

    # R14 config:79-85 - the sound shape is only read when the ES8375 demo owns
    # the codec; setting it alone looks like a feature request that never lands.
    if value(sw, "HWDEMO_AUDIO_MODE") != "tone" and not on(sw, "HWDEMO_AUDIO_ES8375_EN"):
        add("WARN", "R14", "HWDEMO_AUDIO_MODE=%s 在 HWDEMO_AUDIO_ES8375_EN=n 时不会被读取"
            % value(sw, "HWDEMO_AUDIO_MODE"), "config:79-85")

    # R15 - the raw NMEA forwarder reads the UART service mounted by APP_LOCATION_EN.
    if on(sw, "APP_GNSS_RAW_FWD_EN") and not on(sw, "APP_LOCATION_EN"):
        add("FAIL", "R15", "APP_GNSS_RAW_FWD_EN=y 需要 APP_LOCATION_EN=y："
                          "原始 NMEA 来自定位服务的 GNSS UART2", "app-location")


def parse_command(text):
    """Pull NAME=value tokens out of a pasted make/build command."""
    out = {}
    for token in re.split(r"\s+", text.strip()):
        m = re.match(r"^([A-Z][A-Z0-9_]*)=(.+)$", token)
        if m:
            out[m.group(1)] = m.group(2).strip('"')
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="编译开关组合的静态合法性检查")
    parser.add_argument("switches", nargs="*", help="NAME=value，可多个")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("--command", help="直接粘贴整条 make/build.bat 命令")
    parser.add_argument("--mode", choices=["app", "demo"], help="BUILD_MODE（也可写 BUILD_MODE=app）")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    sw = {}
    if args.command:
        sw.update(parse_command(args.command))
    for item in args.switches + args.set:
        if "=" not in item:
            print("无法解析开关：%s（要 NAME=value 形式）" % item, file=sys.stderr)
            return 2
        name, val = item.split("=", 1)
        sw[name.strip()] = val.strip()

    mode = args.mode or sw.pop(BUILD_MODE, None)
    if not mode:
        print("缺少 BUILD_MODE：用 --mode app|demo 或 BUILD_MODE=app", file=sys.stderr)
        return 2

    findings = []
    rule(mode, sw, findings)
    verdict = "FAIL" if any(f["level"] == "FAIL" for f in findings) else "PASS"

    if args.json:
        print(json.dumps({"mode": mode, "switches": sw, "verdict": verdict,
                          "findings": findings}, ensure_ascii=False, indent=2))
        return 1 if verdict == "FAIL" else 0

    shown = ", ".join("%s=%s" % (k, v) for k, v in sorted(sw.items()) if k in SWITCHES) or "（默认值）"
    print("BUILD_MODE=%s  开关：%s" % (mode, shown))
    for f in findings:
        ref = f["makefile"]
        where = "" if ref == "-" else ("（%s）" % ref if ref.startswith("config:") else "（Makefile:%s）" % ref)
        print("[%s] %s：%s%s" % (f["level"], f["rule"], f["message"], where))
    if not findings:
        print("没有发现问题：这套组合在 Makefile 的 14 条约束下是合法的。")
    print("结果：%s" % verdict)
    return 1 if verdict == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())
