"""Shared constants and assertions for the L0 cases.

Everything a case needs to look at the tree: paths, the small text helpers
and the imported PASS/FAIL/record vocabulary. Cases live one file per
subsystem (atcmd, sleep, storage, display, assets, infra) so that adding one
touches one small file instead of a four-thousand-line module.
"""

import re


import sys


from common import (FAIL, PASS, WARN, PROJECT_DIR, REPO_ROOT, Case, function_body,
                    record, run_cmd)


AT_CMD_C = PROJECT_DIR / "demo/src/demo_audio_es8375/demo_audio_es8375_at.c"


ATCMD_DIR = PROJECT_DIR / "demo/src/demo_atcmd"


ATCMD_C = ATCMD_DIR / "demo_atcmd.c"


TONE_C = PROJECT_DIR / "demo/src/demo_audio_es8375/demo_audio_es8375.c"


TONE_CORE_H = PROJECT_DIR / "demo/src/demo_audio_es8375/demo_audio_tone_core.h"


SOUND_DIR = PROJECT_DIR / "demo/src/demo_audio_es8375"


PROJECT_MAKEFILE = PROJECT_DIR / "Makefile"


PROJECT_CONFIG = PROJECT_DIR / "config"


DEFAULT_INI = REPO_ROOT / "config/default.ini"


SLEEP_DIR = PROJECT_DIR / "demo/src/demo_sleep"


BUTTON_DIR = PROJECT_DIR / "demo/src/demo_button"


# AI asset gates (see .agents/README.md): the three validators that must be
# run by a machine, not by memory. They live under `.agents/` and are run
# from the repository root, exactly as the docs tell a human to run them.
CONTEXT_GEN = REPO_ROOT / ".agents/tools/contextpack/gen_context.py"


SKILL_VALIDATOR = REPO_ROOT / ".agents/tools/validate_toolkit.py"


SKILL_LINKCHECK = REPO_ROOT / ".agents/tools/check_links.py"


FEATURE_WIRING = (REPO_ROOT / ".agents/skills/lsdk-new-feature/scripts/"
                  "check_feature_wiring.py")
APP_COMBO_PY = REPO_ROOT / ".agents/tools/build/check_app_combo.py"


# a feature that is fully wired, measured 2026-11-23 after the merged
# demo_boot_splash module replaced demo_lcd_logo + demo_boot_gif.
WIRING_GOLDEN_FEATURE = "boot_splash"


# The merged boot-splash module keeps both payloads next to the code; every
# .incbin path must be repo-relative and resolve under this root.
BOOT_SPLASH_DIR = PROJECT_DIR / "app/src/app_boot_splash"


BOOT_SPLASH_ASSET_ROOT = "app_boot_splash/assets/"


# 360 * 360 * 2, the build-time pre-composed RGB565 frame (no 12000 B header).
BOOT_SPLASH_STATIC_BYTES = 259200


def _read(path):
    if not path.is_file():
        raise FileNotFoundError(str(path))
    return path.read_text(encoding="utf-8", errors="replace")


def _strip_c_comments(text):
    """Drop /* */ and // comments so "does the code use X" checks ignore prose.

    The boot splash module documents *why* it avoids LVGL, which means the
    words "LVGL" and "lv_init" legitimately appear in its comments; scanning
    raw text would flag that documentation as a dependency (measured 2026-10-30)."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _switch_arm(src, label):
    """Return the statements of a (possibly brace-less) switch arm.

    Scopes the arm of `label` inside tone_volume_atcmd from the label up to
    the next case/default label. Needed because the READ/TEST arms have no
    braces of their own, so function_body would run past them into the next
    braced block (that bug is exactly what this helper avoids)."""
    body = function_body(src, "liot_at_result_enum_type tone_volume_atcmd")
    start = body.find(label)
    if start < 0:
        raise ValueError("switch arm %r not found" % label)
    arm = body[start + len(label):]
    m = re.search(r"\n\s*(case\s|default\s*:)", arm)
    if m:
        arm = arm[:m.start()]
    return arm


def _build_mode_arms():
    """Split the project Makefile into the (demo_arm, app_arm) BUILD_MODE blocks.

    Returns (demo_arm, app_arm, found) where `found` is False when either the
    `ifeq ($(BUILD_MODE), demo)` opener or the `else ifeq ($(BUILD_MODE), app)`
    branch is missing."""
    text = _read(PROJECT_MAKEFILE)
    i_demo = text.find("ifeq ($(BUILD_MODE), demo)\n")
    i_app = text.find("else ifeq ($(BUILD_MODE), app)")
    if i_demo < 0 or i_app < 0 or i_app < i_demo:
        return "", "", False
    return text[i_demo:i_app], text[i_app:], True


BATTERY_DIR = PROJECT_DIR / "demo/src/demo_battery"
BATTERY_SERVICE_C = PROJECT_DIR / "services/battery/battery_service.c"


BATTERY_UI_CASES = "l0_battery_ui_switch_and_wiring"


def _boot_splash_config_default(name):
    """Read one `NAME ?= value` default from the project config (empty allowed)."""
    m = re.search(r"^%s[ \t]*\?=[ \t]*(\S*)" % re.escape(name),
                  _read(PROJECT_CONFIG), re.M)
    return m.group(1) if m else None


def _run_gate(ctx, case_id, name, script, args):
    """Run one AI-asset validator and record the command/result as a step.

    Shared by the three gates: the point of L0 is that these run on every
    static run instead of being three commands somebody has to remember.
    """
    if not script.is_file():
        record(ctx, case_id, name, "gate script present", "file exists",
               "missing: %s" % script.name, False)
        return False, "gate script missing: %s" % script
    proc = run_cmd([sys.executable, str(script)] + list(args),
                   cwd=str(REPO_ROOT), timeout=600)
    ok = proc.returncode == 0
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    record(ctx, case_id, name, "exit code 0", "0",
           str(proc.returncode), ok)
    return ok, ("exit %d" % proc.returncode) + (
        "; " + tail[-1] if tail else "")


# --------------------------------------------------------------------------
# App-only SDK-release guard (tools/flashtools/flash_cli/pkgversion.py)
# --------------------------------------------------------------------------
FLASH_CLI_DIR = REPO_ROOT / "tools/flashtools/flash_cli"


PKGVERSION_PY = FLASH_CLI_DIR / "pkgversion.py"


FLASH_PY = FLASH_CLI_DIR / "flash.py"


def _load_pkgversion():
    """Import the guard by path - it is stdlib-only on purpose."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_lsdk_pkgversion",
                                                  str(PKGVERSION_PY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------
# Download-port description matching (tools/flashtools/flash_cli/qdport.py)
# --------------------------------------------------------------------------
QDPORT_PY = FLASH_CLI_DIR / "qdport.py"


FLASH_COMMAND_PY = FLASH_CLI_DIR / "flash_command.py"


LIST_PORTS_PY = FLASH_CLI_DIR / "list_ports.py"


FLASH_LOG_CLI_PY = FLASH_CLI_DIR / "flash_log_cli.py"


FLASH_LOG_GUI_PY = FLASH_CLI_DIR / "flash_log_gui.py"


def _load_qdport():
    """Import the matcher by path - it is stdlib-only on purpose."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_lsdk_qdport", str(QDPORT_PY))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _strip_c_directives(text):
    """Drop preprocessor lines, joining backslash continuations first.

    A plain `^#define` line filter leaves the continuation lines of a multi-line
    macro behind, and the macro body then parses as a call site."""
    out = []
    continued = False
    for line in text.splitlines():
        if continued or line.lstrip().startswith("#"):
            continued = line.rstrip().endswith("\\")
            continue
        out.append(line)
    return "\n".join(out)


# Build-local boot asset hooks are maintained separately from legacy contracts.
from cases_l0_boot_assets import CASES as BOOT_ASSET_CASES


# ---------------------------------------------------------------------------
# demo_extflash: the merged raw / fs module (2026-11-23)
#
# One directory, one entry thread, one log prefix, one switch pair. These cases
# pin the wiring a vibecoding session can silently break: the switch defaults,
# the Makefile block, the single entry point, the host-test seam, the log
# budget, and the LittleFS window that must never be mounted twice.
# ---------------------------------------------------------------------------
EXTFLASH_DIR = PROJECT_DIR / "demo/src/demo_extflash"


EXTFLASH_C = EXTFLASH_DIR / "demo_extflash.c"


EXTFLASH_CONFIG_H = EXTFLASH_DIR / "demo_extflash_config.h"


EXTFLASH_CORE_H = EXTFLASH_DIR / "demo_extflash_core.h"


EXTFLASH_MGR_C = EXTFLASH_DIR / "demo_extflash_mgr.c"


EXTFLASH_MGR_H = EXTFLASH_DIR / "demo_extflash_mgr.h"


EXTFLASH_TEST_DIR = EXTFLASH_DIR / "test"


MAIN_C = PROJECT_DIR / "demo/src/0demo_main.c"


TESTS_MAKEFILE = PROJECT_DIR / "tests/Makefile"


# The product photo library owns the same LittleFS window, measured from its own
# configuration header rather than hard-coded here.
PHOTO_LFS_CONFIG = (PROJECT_DIR / "app/src/app_baji/"
                    "baji_photo_config.h")


LEGACY_EXTFLASH_DIRS = (
    "demo/src/demo_extflash_p25q64",
    "demo/src/demo_extflash_p25q64_lfs",
)


def _hex_const(text, name):
    """Return the integer value of `#define <name> (<hex-or-decimal>U?)`."""
    m = re.search(r"#define\s+%s\s+\(?(0[xX][0-9A-Fa-f]+|[0-9]+)U?\)?"
                  % re.escape(name), text)
    if not m:
        raise ValueError("missing constant %s" % name)
    return int(m.group(1), 0)


def _trace_formats(text):
    """Yield (conversion_count, format_string) for every literal liot_trace()."""
    for fmt in re.findall(r'liot_trace\(\s*"((?:[^"\\]|\\.)*)"', text):
        yield len(re.findall(r"%[-#0-9.l]*[a-zA-Z]", fmt)), fmt
