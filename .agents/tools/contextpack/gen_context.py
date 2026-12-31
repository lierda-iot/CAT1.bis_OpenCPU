#!/usr/bin/env python3
"""gen_context.py - generate machine-readable hardware context packs.

The pack (docs/AI_CONTEXT.json per registered board) is the "structured
hardware context" an AI coding agent reads instead of re-deriving hardware
facts from prose on every task. It answers the structured-hardware-context
need of an agentic IDE (board model, specs, chip, pin map,
peripherals, SDK entry points) with a mechanism this repo can keep accurate:

  1. machine-generated, never hand-copied  - every SCAN block is parsed from
     an authoritative repo file (platform rules/Makefile.modem + config/
     default.ini; board AGENTS.md / config / Makefile / iodriver.ini / specs)
  2. forced provenance                      - every block carries "source";
     curated (CURATED) blocks additionally carry "verified" and are
     re-checked for source liveness on every run
  3. drift detection                       - --check regenerates in memory
     and diffs against the on-disk pack; any repo change that invalidates
     a pack fails the check (exit 1)

Two-level model (platform/board split, registry v2):

  platform (chip family, e.g. EC718)   shared facts: modem<->modem_pkg mapping
                                       (rules/Makefile.modem), port model
                                       (config/default.ini), SDK-level
                                       constraints (platforms/<name>.md)
  board (examples/<PROJECT>/)          board facts: module identity, build
                                       switches, pinmap, golden samples,
                                       commands, board constraints

The registry (platforms.json) answers WHERE facts live, never WHAT they
are. A board's (modem, modem_pkg) declaration from its AGENTS.md is
cross-checked against the platform's modem registry; a mismatch is
reported in the pack (board.compatibility) and as a stderr WARNING - the
generator reports facts, it does not police them.

Switch values carry an "origin" field (config vs makefile fallback),
following the Kconfig-style default-value annotation convention: defaults
and explicit settings must stay distinguishable. The group's
`origin_default` names the common case and rows omit it, so the block keeps
the fact without repeating one string 64 times.

Exit codes:
  0  ok (generate) / no drift (--check)
  1  drift detected (--check)
  2  environment/source error (registry problem, unknown board, file missing)

Usage:
  python .agents/tools/contextpack/gen_context.py                       # regenerate default board
  python .agents/tools/contextpack/gen_context.py --board L_CT4IT02_1698W
  python .agents/tools/contextpack/gen_context.py --all                 # every active board
  python .agents/tools/contextpack/gen_context.py --list                # show the two-level registry
  python .agents/tools/contextpack/gen_context.py --check               # default board
  python .agents/tools/contextpack/gen_context.py --check --board X     # one board
  python .agents/tools/contextpack/gen_context.py --check --all         # every active board
  python .agents/tools/contextpack/gen_context.py --stdout              # print, write nothing
"""
import argparse
import configparser
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]

REGISTRY = HERE / "platforms.json"
REGISTRY_SCHEMA = "lsdk-platform-registry/2"

OUT_DEFAULT = REPO / "docs" / "AI_CONTEXT.json"

# global sources (neither platform- nor board-specific)
SRC_IDENTITY_DEFAULT = "tools/flashtools/flash_cli/specs/identity.json"
SRC_REPO_MAP = ".agents/skills/lsdk-repo-map/SKILL.md"
SRC_CLI_DOC = "tools/flashtools/FLASH_USAGE.md"
SRC_SPECS_README = "tools/flashtools/flash_cli/specs/README.md"
SRC_CLI_REPORT = "tools/flashtools/FLASH_USAGE.md"

SCHEMA_VERSION = "lsdk-ai-context/3"
VERIFIED_ON = "2026-10-19"

# top-level keys excluded from --check comparison (volatile repo state)
SKIP_TOP = ("generated_at", "repo")


# ---------------------------------------------------------------- registry

def load_registry():
    if not REGISTRY.is_file():
        raise RuntimeError("registry missing: %s" % REGISTRY)
    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    if reg.get("schema") != REGISTRY_SCHEMA:
        raise RuntimeError("registry schema mismatch: %s (expected %s); "
                           "see .agents/tools/contextpack/templates for the v2 layout"
                           % (reg.get("schema"), REGISTRY_SCHEMA))
    platforms = reg.get("platforms")
    boards = reg.get("boards")
    if not isinstance(platforms, dict) or not platforms:
        raise RuntimeError("registry has no 'platforms' entries")
    if not isinstance(boards, dict) or not boards:
        raise RuntimeError("registry has no 'boards' entries")
    for name, entry in boards.items():
        fam = entry.get("platform")
        if fam not in platforms:
            raise RuntimeError("board '%s' references unknown platform '%s'"
                               % (name, fam))
        if not entry.get("example_dir"):
            raise RuntimeError("board '%s' has no example_dir" % name)
    return reg


def resolve_board(reg, name):
    """Return (board, entry). name=None -> default_board (or the single
    active board). Unknown names are a hard error (registry discipline)."""
    boards = reg["boards"]
    if name is None:
        name = reg.get("default_board")
        if not name:
            active = [b for b, e in boards.items()
                      if e.get("status", "active") == "active"]
            if len(active) == 1:
                name = active[0]
            else:
                raise RuntimeError(
                    "no default_board and %d active boards; pass --board "
                    "(available: %s)" % (len(active), ", ".join(sorted(boards))))
    if name not in boards:
        raise RuntimeError("board '%s' is not registered (available: %s); "
                           "add it to %s first"
                           % (name, ", ".join(sorted(boards)),
                              REGISTRY.relative_to(REPO).as_posix()))
    entry = boards[name]
    if not (REPO / entry["example_dir"]).is_dir():
        raise RuntimeError("board '%s': example_dir missing on disk: %r"
                           % (name, entry["example_dir"]))
    return name, entry


def active_boards(reg):
    return [(b, e) for b, e in sorted(reg["boards"].items())
            if e.get("status", "active") == "active"]


# ---------------------------------------------------------------- parsers

def parse_makefile_vars(path):
    """KEY (=|?=|:=) value -> {KEY: value}; comment tail stripped."""
    out = {}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = re.match(r"^\s*([A-Za-z0-9_]+)\s*(\?=|:=|=)\s*(.*?)\s*(?:#.*)?$", line)
        if m:
            out[m.group(1)] = (m.group(3).strip(), lineno)
    return out


def read_ini(path):
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.read(path, encoding="utf-8")
    return cp


def git_info():
    def run(args):
        try:
            r = subprocess.run(args, cwd=REPO, capture_output=True, text=True,
                               timeout=10)
            return r.stdout.strip() if r.returncode == 0 else None
        except Exception:
            return None
    return {
        "branch": run(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        "commit": run(["git", "rev-parse", "--short", "HEAD"]),
        "source": ["git rev-parse"],
    }


def parse_pin(value):
    """'56,2' -> {'pin': 56, 'pinmux': 2}"""
    parts = [p.strip() for p in value.split(",")]
    if len(parts) == 2 and all(p.isdigit() for p in parts):
        return {"pin": int(parts[0]), "pinmux": int(parts[1])}
    return {"raw": value}


# ------------------------------------------------------- platform-level scans

def scan_modem_registry(path):
    """rules/Makefile.modem -> supported pkg list + pkg->modems mapping.

    Parses '<PKG>_SUPPORT_MODEMS := m1 m2' lines and the (possibly
    backslash-continued) MODEMPKG_LIST assignment."""
    text = path.read_text(encoding="utf-8")
    pkg_modems = {}
    for m in re.finditer(r"^([A-Z0-9_]+)_SUPPORT_MODEMS\s*:=\s*(.+?)\s*$",
                         text, re.M):
        pkg_modems[m.group(1)] = m.group(2).split()
    m = re.search(r"MODEMPKG_LIST\s*:=\s*((?:.*\\\n)*.*)", text)
    if not m:
        raise RuntimeError("MODEMPKG_LIST not found in %s" % path)
    pkg_list = m.group(1).replace("\\\n", " ").split()
    if not pkg_modems:
        raise RuntimeError("no <PKG>_SUPPORT_MODEMS entries in %s" % path)
    return {
        "pkg_list": pkg_list,
        "pkg_modems": pkg_modems,
        "modem_count": sum(len(v) for v in pkg_modems.values()),
    }


def scan_port_model(path):
    """config/default.ini -> platform port facts (AT section + evidence)."""
    cp = read_ini(path)
    at = cp["AT"] if cp.has_section("AT") else {}
    palt = cp["PaltConfig"] if cp.has_section("PaltConfig") else {}
    return {
        "at": {
            "description": "Lierda At Port",
            "roles": ["AT commands", "application log (liot_trace)"],
            "baud": 115200,
            "evidence": {
                "appLogPort": at.get("appLogPort"),
                "logPortSel": palt.get("logPortSel"),
            },
        },
        "download": {
            "description": "Lierda QDLoade Port",
            "note": "vendor spelling 'QDLoade' is intentional",
        },
        "log": {
            "description": "Lierda Log Port",
            "note": "0 bytes on this family's projects",
        },
        "uart_fallback": {"description": "Silicon Labs CP210x"},
        "identification_rule": "match the Windows description string; never hardcode a COM number (use COMx in docs)",
    }


def platform_constraints():
    """CURATED: SDK-level constraints shared by every board of the family.
    Readable compilation in platforms/<name>.md; liveness checked each run."""
    return [
        {
            "rule": "Do not rely on 64-bit format output (%lld/%llu/PRI64...); use 32-bit for timestamps/sizes/counters",
            "source": ".agents/tools/contextpack/platforms/EC718.md",
        },
        {
            "rule": "liot_trace takes at most 4 dynamic arguments per line",
            "source": ".agents/tools/contextpack/platforms/EC718.md",
        },
        {
            "rule": "LIOT_PRINTF already appends CRLF; do not repeat newlines in the format string",
            "source": ".agents/tools/contextpack/platforms/EC718.md",
        },
        {
            "rule": "Serial ports are identified by description string, never by a fixed COM number",
            "source": ".agents/tools/contextpack/platforms/EC718.md",
        },
        {
            "rule": "First boot log lines are lost during USB re-enumeration after flashing; capture windows must tolerate this",
            "source": ".agents/tools/contextpack/platforms/EC718.md",
        },
        {
            "rule": "Tracked repo files are not modified in place; new work ships as new files (git status self-check before delivery)",
            "source": ".agents/tools/contextpack/platforms/EC718.md",
        },
        {
            "rule": "Screen UI work (new page / widget / font / colour / layout): draw it in the PC simulator first "
                    "(sim/tools/run.py; SDL2 is prepared on first use, no hardware); --only sim green before "
                    "flashing; a simulator pass is Host evidence only, not a device pass",
            "source": ".agents/tools/contextpack/platforms/EC718.md",
        },
    ]


def scan_platform(platform_name, plat_entry):
    """platform block: shared by every board of the chip family."""
    src_modem_reg = plat_entry["modem_registry"]
    src_port_model = plat_entry["port_model"]
    src_platform_doc = ".agents/tools/contextpack/platforms/%s.md" % platform_name
    reg_path = REPO / src_modem_reg
    if not reg_path.is_file():
        raise RuntimeError("platform '%s': modem_registry missing: %s"
                           % (platform_name, src_modem_reg))
    if not (REPO / src_port_model).is_file():
        raise RuntimeError("platform '%s': port_model missing: %s"
                           % (platform_name, src_port_model))
    if not (REPO / src_platform_doc).is_file():
        raise RuntimeError("platform '%s': platform doc missing: %s "
                           "(create it from the template, it is the "
                           "platform-level fact file)"
                           % (platform_name, src_platform_doc))
    return {
        "chip_family": platform_name,
        "modem_registry": scan_modem_registry(reg_path),
        "port_model": scan_port_model(REPO / src_port_model),
        "platform_constraints": platform_constraints(),
        "sources": [src_modem_reg, src_port_model, src_platform_doc],
        "verified": VERIFIED_ON,
    }


# ----------------------------------------------------------- board-level scans

def scan_board_identity(board, ex_dir, platform_block):
    """Module identity from the board's AGENTS.md anchor line, then
    cross-checked against the platform's modem registry."""
    src_agents = "%s/AGENTS.md" % ex_dir
    text = (REPO / src_agents).read_text(encoding="utf-8")
    m = re.search(r"当前模组\s*`([A-Za-z0-9]+)`\s*\+\s*`MODEMPKG=([A-Za-z0-9_]+)`", text)
    if not m:
        raise RuntimeError(
            "module tokens not found in %s (expected a line like: "
            "当前模组 `NT26F9D0` + `MODEMPKG=F9D_A`)" % src_agents)
    modem, modem_pkg = m.group(1), m.group(2)
    reg = platform_block["modem_registry"]
    expected = None
    for pkg, modems in sorted(reg["pkg_modems"].items()):
        if modem in modems:
            expected = pkg
            break
    compat = {
        "rule": "board (modem, modem_pkg) must match the platform modem registry",
        "registry": platform_block["sources"][0],
    }
    if modem_pkg not in reg["pkg_modems"]:
        compat.update({
            "supported": False,
            "reason": "modem_pkg '%s' is not in platform MODEMPKG_LIST" % modem_pkg,
            "expected_pkg_for_modem": expected,
        })
    elif modem not in reg["pkg_modems"][modem_pkg]:
        compat.update({
            "supported": False,
            "reason": "modem '%s' is not listed in %s_SUPPORT_MODEMS" % (modem, modem_pkg),
            "expected_pkg_for_modem": expected,
        })
    else:
        compat.update({
            "supported": True,
            "reason": "modem '%s' is listed in %s_SUPPORT_MODEMS" % (modem, modem_pkg),
            "expected_pkg_for_modem": expected,
        })
    return {
        "project": board,
        "modem": modem,
        "modem_pkg": modem_pkg,
        "compatibility": compat,
        "sources": [src_agents],
        "verified": VERIFIED_ON,
    }


def switch_map(cfg, mk, prefix, skip=(), default_origin="config"):
    """{SWITCH: {value[, origin]}} - origin distinguishes an explicit config
    default from a Makefile fallback (Kconfig-style annotation).

    A row whose origin equals the group default omits the field: 64 of the 70
    switches on this board come from config, and repeating that string per row
    was the largest remaining cost in the always-injected block. The group
    records `origin_default`, and the six fallbacks keep an explicit origin, so
    no fact is lost - only the second copy of the common value.
    """
    out = {}
    for key in sorted(k for k in cfg if k.startswith(prefix) and k not in skip):
        out[key] = {"value": cfg[key][0], "origin": "config"}
    for key in sorted(k for k in mk if k.startswith(prefix) and k not in skip):
        if key not in out:
            out[key] = {"value": mk[key][0], "origin": "makefile-fallback"}
    for entry in out.values():
        if entry.get("origin") == default_origin:
            entry.pop("origin")
    return out


def scan_build(ex_dir):
    src_config = "%s/config" % ex_dir
    src_makefile = "%s/Makefile" % ex_dir
    cfg = parse_makefile_vars(REPO / src_config)
    mk = parse_makefile_vars(REPO / src_makefile)

    def default_of(key, fallback=None):
        if key in cfg:
            return cfg[key][0]
        if key in mk:
            return mk[key][0]
        return fallback

    return {
        # Two real entries, not one ambiguous one: on Windows a bare shell has
        # no make on PATH (build.bat injects tools/msys64/usr/bin itself), so
        # advertising only `make all` produced a false "cannot build here".
        # A pasteable template: an agent must not read this as a command
        # without an entry, nor assume the entry is always `make`.
        "base_command": ("<entry> all PROJECT=<board> MODEM=<modem> "
                         "MODEMPKG=<modem_pkg> BUILD_MODE=<demo|app>"),
        "entry": {
            "windows": ".\\build.bat",
            "linux": "make",
            "note": ("Windows: make/gcc are NOT on PATH in a plain shell - that is "
                     "normal, build.bat supplies them; never conclude 'cannot build "
                     "here' from a missing make. Linux: system make; flashing is "
                     "Windows-only."),
        },
        "modes": {
            "demo": {
                "default": default_of("BUILD_MODE") == "demo",
                "entry": "%s/demo/src/0demo_main.c" % ex_dir,
                "switch_namespace": "HWDEMO_*_EN",
            },
            "app": {
                "default": default_of("BUILD_MODE") == "app",
                "entry": "%s/app/src/user_main.c" % ex_dir,
                "switch_namespace": "APP_*_EN",
                "requires": "at least one APP_*_EN=y (Makefile $(error) otherwise)",
            },
        },
        "app_version": default_of("APP_VERSION"),
        "sources": [src_config, src_makefile],
    }


def scan_switches(ex_dir):
    """The switch tables, on their own.

    They were part of `build`, which meant every task that needed a build mode
    also had to read 40-odd switch states (~3 KB). A switch is only interesting
    when you are adding or changing one, so the tables get their own block and
    are read with `ctx.py switches`.
    """
    src_config = "%s/config" % ex_dir
    src_makefile = "%s/Makefile" % ex_dir
    cfg = parse_makefile_vars(REPO / src_config)
    mk = parse_makefile_vars(REPO / src_makefile)
    return {
        "origin_default": "config",
        "hw_demo": switch_map(cfg, mk, "HWDEMO_"),
        "app": switch_map(cfg, mk, "APP_", skip=("APP_VERSION",)),
        "sources": [src_config, src_makefile],
    }


def scan_pinmap(ex_dir):
    src_iodriver = "%s/iodriver.ini" % ex_dir
    cp = read_ini(REPO / src_iodriver)
    out = {"sections": {}, "sources": [src_iodriver], "verified": VERIFIED_ON}
    for section in cp.sections():
        sec = {}
        for key, value in cp.items(section):
            if re.match(r"^[a-z0-9_]+_pin_(tx|rx|scl|sda)$", key):
                sec[key] = parse_pin(value)
            else:
                sec[key] = value
        out["sections"][section] = sec
    return out


def scan_golden_samples(identity_spec):
    spec = json.loads((REPO / identity_spec).read_text(encoding="utf-8"))
    samples = []
    for chk in spec.get("checks", []):
        samples.append({
            "name": chk["name"],
            "command": chk["command"],
            "expect_substring": chk["expect"],
            "source": identity_spec,
        })
    samples.append({
        "name": "AT+CGMR full version string (measured)",
        "command": "AT+CGMR",
        "expect_substring": ["F9D_A_V0101-1.7.5.0_appV01"],
        "source": SRC_CLI_DOC,
    })
    return {
        "spec": identity_spec,
        "port_name": spec.get("port_name"),
        "baud": spec.get("baud"),
        "samples": samples,
        "sources": [identity_spec, SRC_CLI_DOC],
        "verified": VERIFIED_ON,
    }


def scan_commands(board, modem, modem_pkg):
    base = "all PROJECT=%s MODEM=%s MODEMPKG=%s" % (board, modem, modem_pkg)
    tests = "examples/%s/tests" % board
    # The windows_* keys are what a Windows agent must actually type; the
    # linux_* keys are their exact counterparts. Keeping both removes the guess,
    # which is how `make all` on Windows turned into "this machine cannot build".
    return {
        "build": "make %s BUILD_MODE=demo [HWDEMO_*_EN=y]" % base,
        "build_app": "make %s BUILD_MODE=app APP_BAJI_EN=y [APP_*_EN=y]" % base,
        "windows_build": ".\\build.bat %s BUILD_MODE=demo [HWDEMO_*_EN=y]" % base,
        "linux_build": "make %s BUILD_MODE=demo [HWDEMO_*_EN=y]" % base,
        "hil_loop": "python tools/flashtools/flash_cli/vibe.py [pkg.binpkg] --spec tools/flashtools/flash_cli/specs/identity.json",
        "flash": "python tools/flashtools/flash_cli/flash.py <pkg.binpkg> --verify --post-check",
        "at_check": "python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/<spec>.json",
        "capture_log": "python tools/flashtools/flash_cli/capture_log.py --reset --seconds 25",
        "list_ports": "python tools/flashtools/flash_cli/list_ports.py --lierda-only",
        "logo_asset": "python tools/flashtools/flash_cli/logo_asset.py <image.png> --out examples/<board>/demo/src/demo_boot_splash/assets/lierda_logo_360x360.rgb565",
        "autotest": "python %s/autotest/run_autotest.py --level static" % tests,
        # host-test lives ONLY in the sub-directory Makefile; Windows must hand
        # it to build.bat with -C (there is no make on PATH to call directly).
        "host_test": "target in %s/Makefile: host-test CC=<gcc>" % tests,
        "windows_host_test": ".\\build.bat -C %s host-test CC=<gcc forward-slash path>" % tests,
        "linux_host_test": "make -C %s host-test CC=<gcc>" % tests,
        "make_targets_that_do_not_exist": (
            "atcheck, log, logcfg, verify, smoke, loop, burnseq, flashlog, gui - "
            "use tools/flashtools/flash_cli/*.py instead"),
        "context_regen": "python .agents/tools/contextpack/gen_context.py --board %s" % board,
        "context_check": "python .agents/tools/contextpack/gen_context.py --check --board %s" % board,
        "sources": [SRC_SPECS_README, "tools/flashtools/FLASH_USAGE.md",
                    "%s/autotest/README.md" % tests],
    }


def scan_board_constraints(board, ex_dir):
    """CURATED board-level constraints (change with the board)."""
    src_makefile = "%s/Makefile" % ex_dir
    src_hw = "examples/%s/docs/hardware/board-guide.md" % board
    out = [
        {
            "rule": "BUILD_MODE has exactly two values (demo default / app); app mode errors out unless at least one APP_*_EN=y",
            "source": src_makefile,
        },
    ]
    # Display geometry is a physical property of this board and it changes every
    # layout decision, so it belongs in the pack rather than in a doc an agent
    # may never open. Only carried when the board actually documents it.
    if (REPO / src_hw).is_file():
        out.append({
            "rule": "LCD is a ROUND 360x360 touch panel: the four corners are outside the visible area, so keep interactive widgets inside the centred 254x254 square and lay out with TOP_MID instead of corner alignment",
            "source": src_hw,
            "verified": VERIFIED_ON,
            "evidence": "board owner, 2026-11-24",
        })
        out.append({
            "rule": "Backlight PWM is inverted (larger duty = darker): raw PWM brightness is 100 - level, and liot_lcd_set_brightness() 0..100 has not been calibrated against real luminance yet",
            "source": src_hw,
            "verified": VERIFIED_ON,
            "evidence": "board owner, 2026-11-24 (polarity); luminance mapping still unmeasured",
        })
        # RAM is the budget an agent gets wrong first: the module says 8 MiB, the
        # linker region is 2 MiB, and the heap is a third number. Carried here so the
        # size is never guessed from the datasheet.
        out.append({
            "rule": "8 MiB PSRAM is not 8 MiB of app RAM: the linker RAM region is the fixed 2 MiB appsdkRam at 0x0C600000 (a base-package constant, not adjustable from the app); dynamic memory goes to the ~5.08 MiB PSRAM heap through liot_rtos_malloc(), and the two regions never share",
            "source": src_hw,
            "verified": "2026-12-02",
            "evidence": "base package F9D_A: partition_info.txt appsdkRam row + ELF symbols heap_endAddr_psram/cust_heap_size; docs/internal/reference/f9d-a-psram-layout-and-2mb-app-ram.md",
        })
    # NVRAM evidence is hardware-measured per board; only carried when the
    # board actually has the guide (a fresh board has not earned it yet).
    src_nvram = "examples/%s/demo/src/demo_kv/docs/demo_kv.md" % board
    if (REPO / src_nvram).is_file():
        out.append({
            "rule": "NVRAM single-partition write size must stay <= 512 B; writing the full 2048 B partition hard-resets the module",
            "source": src_nvram,
            "verified": VERIFIED_ON,
            "evidence": "2026-10-18 hardware test: Liot_nvmWrite(data, 2048, 0) crashed inside nvramSave2FacAp",
        })
    return out


def scan_demo_index(ex_dir):
    """Per-demo inventory, kept deliberately small.

    The pack is read by an agent at the start of a session, so every byte here
    is context it pays for on *every* task. Listing all 17 demos' `.c` files
    cost ~5 KB and had no consumer: the same list is one glob away. The pack
    therefore records where the demo lives and how many C files it has; names
    are expanded on demand by `python .agents/tools/contextpack/ctx.py demo <name>`.
    """
    src_makefile = "%s/Makefile" % ex_dir
    mk_text = (REPO / src_makefile).read_text(encoding="utf-8")
    demos = []
    src = REPO / ex_dir / "demo" / "src"
    if not src.is_dir():
        raise RuntimeError("demo src dir missing: %s (create %s/demo/src or "
                           "drop the demo mode)" % (src, ex_dir))
    for d in sorted(p for p in src.iterdir() if p.is_dir()):
        ref = "$(DEMO_DIR)/src/%s" % d.name
        wired = ref in mk_text
        demos.append({
            "name": d.name,
            "wired_in_makefile": wired,
            "c_files": sum(1 for _ in d.rglob("*.c")),
        })
    return {
        "demos": demos,
        "count": len(demos),
        "dir": "%s/demo/src" % ex_dir,
        "sources": [src_makefile],
    }


def scan_spec_index():
    specs = []
    sdir = REPO / "tools" / "flashtools" / "flash_cli" / "specs"
    for p in sorted(sdir.glob("*.json")):
        role = "schema" if p.name.endswith("_schema.json") else "spec"
        specs.append({"file": "tools/flashtools/flash_cli/specs/" + p.name, "role": role})
    return {"specs": specs, "sources": [SRC_SPECS_README]}


def scan_skill_index():
    skills = []
    sdir = REPO / ".agents" / "skills"
    for p in sorted(sdir.iterdir()):
        if p.is_dir() and p.name.startswith("lsdk-") and (p / "SKILL.md").is_file():
            skills.append(p.name)
    return {"skills": skills, "count": len(skills),
            "sources": [".agents/skills/README.md"]}


def _tracked_docs():
    """Repo-relative `docs/**.md` paths that git tracks, or None without git.

    The index must describe the docs a *clone* has. Walking the filesystem
    instead listed 36 untracked notes that exist only in the author's working
    tree, so `--check` passed locally and failed in CI (measured 2026-11-03 by
    running the gates in a clean `git worktree` of the same commit).
    """
    # core.quotePath=false is mandatory: without it git returns every
    # non-ASCII path as "docs/...\\346\\270\\205.md", the trailing quote defeats the
    # .md filter, and the index loses every Chinese-named doc (measured
    # 2026-11-03: 73 entries -> 4).
    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotePath=false", "ls-files", "docs"],
            cwd=str(REPO), capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    text = proc.stdout.decode("utf-8", errors="replace")
    return [n.strip() for n in text.splitlines()
            if n.strip().endswith(".md")]


def scan_docs():
    """Index only what ships: files directly under ``docs/``.

    Process/planning notes are deliberately absent from the distribution, so
    the pack must not advertise them either; everything else a reader needs
    is carried by the skills, the tools' own ``--help`` and source comments.
    """
    tracked = _tracked_docs()
    if tracked is not None:
        docs = sorted(n.split("/")[-1] for n in tracked
                      if n.count("/") == 1)
    else:                                   # no git: describe what is on disk
        docs = [p.name for p in sorted((REPO / "docs").glob("*.md"))]
    return {"docs": docs, "count": len(docs), "sources": ["docs/"]}


# ---------------------------------------------------------------- assembly


CAPABILITY_PAGE = "docs/product/capabilities.md"
CAPABILITY_CHECKER = ".agents/tools/build/check_capabilities.py"


def load_module(rel_path, name):
    """Import another tool by path: one parser, not two that drift."""
    import importlib.util

    path = REPO / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot import %s" % rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _slug(switches):
    """Switch name -> readable suffix, used to disambiguate two rows."""
    if not switches:
        return ""
    base = switches[0]
    for prefix in ("HWDEMO_", "APP_"):
        if base.startswith(prefix):
            base = base[len(prefix):]
            break
    if base.endswith("_EN"):
        base = base[:-3]
    return base.lower().replace("_", "-")


_TITLE_SPLIT = re.compile(r"[：:；;，,（(]")
_TITLE_LIMIT = 40


def _short_title(text):
    """The leading phrase of a capability title, for the machine-context block.

    The authored table's first column is a full product description (one row runs to
    113 characters, several clauses); a lookup block read by an agent does not need
    the whole thing. Keeping the first clause is a real title, not a byte-count hack:
    "番茄钟：专注 25:00 / …" becomes "番茄钟", "离线样例页：..." becomes "离线样例页".
    The page keeps the full sentence; this block is a derived index (plan V9, item H10).
    """
    text = (text or "").strip()
    head = _TITLE_SPLIT.split(text, 1)[0].strip()
    # A leading delimiter ("：xxx") leaves an empty head; keep the original then.
    if len(head) < 4:
        head = text
    return head if len(head) <= _TITLE_LIMIT else head[:_TITLE_LIMIT].rstrip() + "…"


def _capability_id(switches, demo):
    """A readable id for a capability row: demo name, else the switch name."""
    if demo:
        return demo
    if not switches:
        return "app-shell"
    base = switches[0]
    for prefix in ("HWDEMO_", "APP_"):
        if base.startswith(prefix):
            base = base[len(prefix):]
            break
    if base.endswith("_EN"):
        base = base[:-3]
    return base.lower().replace("_", "-")


def scan_capabilities():
    """Derive an agent-readable capability list from the authored table.

    docs/product/capabilities.md is the source of truth and is already checked
    both ways by .agents/tools/build/check_capabilities.py (every claim is real, every
    demo is claimed). This block is a derived view only: it exists so an agent
    can answer "can this board do X" without reading a 12 KB Chinese page, and so
    the answer names the switch, the doc and the L0 case to look at.

    The table parser is imported rather than copied: two parsers would drift, and
    the one in the checker is the one the gate trusts.
    """
    page = REPO / CAPABILITY_PAGE
    if not page.is_file():
        raise RuntimeError("capability page missing: %s" % CAPABILITY_PAGE)
    checker = load_module(CAPABILITY_CHECKER, "check_capabilities")

    entries = []
    grades = {}
    seen_ids = {}
    for cells in checker.table_rows(page.read_text(encoding="utf-8")):
        if len(cells) < 7:
            continue
        capability, switch_cell, default_cell, where_cell, conflict, evidence,             grade = [cell.strip() for cell in cells[:7]]
        switches = checker.SWITCH_RE.findall(switch_cell)
        demos = [tok for tok in checker.CODE_RE.findall(where_cell)
                 if tok.startswith("demo_")]
        docs = [tok for tok in checker.LINK_RE.findall(where_cell)
                if not tok.startswith(("http://", "https://"))]
        cases = [tok for tok in checker.CODE_RE.findall(evidence)
                 if tok.startswith("l0_")]
        entries.append({
            "id": None,
            "what": _short_title(capability),
            "switches": switches,
            "default": default_cell.replace("**", ""),
            "grade": grade,
            "doc": docs[0] if docs else None,
            "evidence": cases,
            "conflicts": None if conflict in ("", "-", "—") else conflict,
        })
        grades[grade] = grades.get(grade, 0) + 1

        # Ids have to be stable and unique: two rows can share a demo (the
        # battery has a driver row and a page row). Prefer the demo directory
        # because that is what `ctx.py demo <name>` takes, and fall back to the
        # switch when a row is not a demo.
        demo = demos[0].split("/")[0] if demos else None
        entries[-1]["demo"] = demo
        base = _capability_id(switches, demo)
        if base in seen_ids:
            seen_ids[base] += 1
            suffix = _slug(switches)
            base = "%s-%s" % (base, suffix) if suffix and suffix != base \
                else "%s-%d" % (base, seen_ids[base])
        else:
            seen_ids[base] = 1
        entries[-1]["id"] = base

    # Keep the derived view lossless but stop paying for redundancy. An empty
    # evidence list and a null conflict carry no fact; and `demo` is just `id`
    # again on most rows, because the id is derived from the demo directory.
    # Dropping that duplicate is what keeps this block under its cap as the
    # product grows - every field the agent can act on stays. `doc` is left
    # verbatim on purpose: some pointers are relative to docs/product and some
    # to the repo root, so rewriting the prefix would break half of them.
    for entry in entries:
        if not entry.get("evidence"):
            entry.pop("evidence", None)
        if entry.get("conflicts") is None:
            entry.pop("conflicts", None)
        if entry.get("demo") == entry.get("id"):
            entry.pop("demo", None)

    return {
        "count": len(entries),
        "grades": grades,
        "note": ("derived from %s; its truth is gated by %s - do not edit this "
                 "block, edit the table" % (CAPABILITY_PAGE, CAPABILITY_CHECKER)),
        "sources": [CAPABILITY_PAGE, CAPABILITY_CHECKER],
        "entries": entries,
    }


def scan_limits():
    """Derive the "cannot do / degrade" lookups from the same authored page.

    Kept as its own on-demand block: the capability block is at its cap
    (docs/product/capabilities.md section 9), so the answers to "can it do X?"
    that start with "no" get a block of their own instead of pushing the
    capability table over the line.
    """
    page = REPO / CAPABILITY_PAGE
    if not page.is_file():
        raise RuntimeError("capability page missing: %s" % CAPABILITY_PAGE)
    checker = load_module(CAPABILITY_CHECKER, "check_capabilities")
    limits = []
    for cells in checker.limit_rows(page.read_text(encoding="utf-8")) or []:
        if len(cells) != 3:
            continue
        what, current, source = cells
        links = checker.LINK_RE.findall(source)
        limits.append({
            "id": "limit-%02d" % (len(limits) + 1),
            "what": what,
            "current": current,
            "source": links[0] if links else None,
        })
    return {
        "count": len(limits),
        "note": ("derived from %s section 9; gated by %s - edit the table"
                 % (CAPABILITY_PAGE, CAPABILITY_CHECKER)),
        "sources": [CAPABILITY_PAGE, CAPABILITY_CHECKER],
        "limits": limits,
    }


def build_pack(board, entry):
    reg_platforms = load_registry()["platforms"]
    platform_name = entry["platform"]
    platform = scan_platform(platform_name, reg_platforms[platform_name])

    ex_dir = entry["example_dir"]
    identity_spec = entry.get("identity_spec", SRC_IDENTITY_DEFAULT)
    identity = scan_board_identity(board, ex_dir, platform)
    compat = identity["compatibility"]
    if not compat["supported"]:
        print("WARNING [%s]: %s (expected pkg: %s)"
              % (board, compat["reason"], compat["expected_pkg_for_modem"]),
              file=sys.stderr)
    commands = scan_commands(board, identity["modem"], identity["modem_pkg"])
    pack = {
        "schema_version": SCHEMA_VERSION,
        "purpose": (
            "Machine-readable hardware context for AI coding agents. Read this "
            "first; follow 'source' pointers for depth. Layer policy: "
            "'always_inject.platform' is shared by the whole chip family; "
            "'always_inject.board' is specific to this board; "
            "'on_demand_index' is a lookup table to be read selectively."
        ),
        "board": board,
        "platform": platform_name,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "generator": {
            "tool": ".agents/tools/contextpack/gen_context.py",
            "mode": "scan+curated (two-level: platform/board)",
            "registry": ".agents/tools/contextpack/platforms.json",
            "note": "regenerate after touching any source file listed in a 'sources' block",
        },
        "repo": git_info(),
        "always_inject": {
            "platform": platform,
            "board": {
                "identity": identity,
                "build": scan_build(ex_dir),
        "switches": scan_switches(ex_dir),
                "pinmap": scan_pinmap(ex_dir),
                "golden_samples": scan_golden_samples(identity_spec),
                "board_constraints": scan_board_constraints(board, ex_dir),
            },
        },
        "on_demand_index": {
            # `commands` is a verbatim copy of the workflow table in AGENTS.md
            # and of the one-liners each skill already carries. Keeping it in
            # always_inject charged every session ~2 KB for text it had just
            # read; it now loads only when a task actually needs a command
            # string (ctx.py commands).
            "commands": commands,
            "demos": scan_demo_index(ex_dir),
            "specs": scan_spec_index(),
            "skills": scan_skill_index(),
            "docs": scan_docs(),
            # Capabilities load on demand: an agent asks "can this board show a
            # photo?" a few times per task, not every turn.
            "capabilities": scan_capabilities(),
            # Limits load on demand before a requirement is promised: the
            # capability block is at its cap, so this is a sibling block.
            "limits": scan_limits(),
        },
    }
    return pack


def strip_volatile(obj):
    if isinstance(obj, dict):
        return {k: strip_volatile(v) for k, v in obj.items() if k not in SKIP_TOP}
    if isinstance(obj, list):
        return [strip_volatile(v) for v in obj]
    return obj


def diff_paths(a, b, prefix=""):
    """Yield dotted paths where two JSON structures differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a:
                yield "%s.%s (only on disk)" % (prefix, key)
            elif key not in b:
                yield "%s.%s (only regenerated)" % (prefix, key)
            else:
                yield from diff_paths(a[key], b[key], "%s.%s" % (prefix, key))
    elif isinstance(a, list) and isinstance(b, list):
        if a != b:
            yield "%s (list differs: %r vs %r)" % (prefix, a, b)
    elif a != b:
        yield "%s (%r -> %r)" % (prefix, a, b)


def check_source_liveness(pack):
    """All blocks must still be backed by their source files."""
    def blocks(value):
        if isinstance(value, dict):
            yield value
        elif isinstance(value, list):
            for item in value:
                yield from blocks(item)

    problems = []
    rels = set()
    for section in ("always_inject", "on_demand_index"):
        for blk in blocks(pack[section]):
            rels.update(blk.get("sources") or [])
    for rel in sorted(rels):
        if not (REPO / rel).exists():
            problems.append("missing source file: %s" % rel)
    return problems


def generate_one(board, entry, out_override=None):
    """Build + write one pack. Returns (exit_code, message)."""
    try:
        pack = build_pack(board, entry)
    except (RuntimeError, OSError, KeyError, ValueError) as exc:
        return 2, "ERROR [%s]: cannot build context pack: %s" % (board, exc)
    problems = check_source_liveness(pack)
    if problems:
        return 2, "ERROR [%s]: %s" % (board, "; ".join(problems))
    out = Path(out_override) if out_override else REPO / entry["context_pack"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(pack, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    n_demos = pack["on_demand_index"]["demos"]["count"]
    compat = pack["always_inject"]["board"]["identity"]["compatibility"]
    tag = "" if compat["supported"] else " [compatibility WARNING]"
    return 0, "wrote %s (board %s on platform %s; %d demos indexed)%s" % (
        out.relative_to(REPO).as_posix() if str(out).startswith(str(REPO)) else out,
        board, pack["platform"], n_demos, tag)


def _git(args):
    """Run a git command in the repo root; None when git is unavailable."""
    try:
        res = subprocess.run(["git"] + args, cwd=REPO, capture_output=True,
                             text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


def check_provenance(disk, pack):
    """The pack records which branch/commit it was generated from.

    Content blocks are diffed separately, so what can silently rot here is the
    identity record: a pack generated on one branch and then read on another
    keeps claiming the old branch, which is exactly how an agent trusts facts
    (demo list, switch table, board rules) that the current tree does not have.
    The record may lag behind HEAD - it says "as of this commit" - but it must
    name the branch we are on and a commit that branch actually contains.
    """
    problems = []
    disk_repo = disk.get("repo") or {}
    want = pack.get("repo") or {}

    disk_branch = disk_repo.get("branch")
    now_branch = want.get("branch")
    if disk_branch and now_branch and disk_branch != now_branch:
        problems.append("recorded branch %r, but this checkout is %r"
                        % (disk_branch, now_branch))

    disk_commit = disk_repo.get("commit")
    if disk_commit:
        # Reachable from HEAD? A commit from another branch means the pack
        # describes a tree that is not here.
        if _git(["merge-base", "--is-ancestor", disk_commit, "HEAD"]) is None:
            problems.append("recorded commit %s is not on this branch"
                            % disk_commit)
    return problems


def check_one(board, entry):
    """Drift-check one pack. Returns (exit_code, message)."""
    out = REPO / entry["context_pack"]
    if not out.is_file():
        return 2, "ERROR [%s]: %s missing; run gen_context.py --board %s first" % (
            board, out.relative_to(REPO).as_posix(), board)
    try:
        disk = json.loads(out.read_text(encoding="utf-8"))
        pack = build_pack(board, entry)
    except (RuntimeError, OSError, KeyError, ValueError) as exc:
        return 2, "ERROR [%s]: %s" % (board, exc)
    if disk.get("schema_version") != pack["schema_version"]:
        return 1, ("DRIFT [%s]: schema %s on disk vs %s generated; "
                   "re-run gen_context.py --board %s"
                   % (board, disk.get("schema_version"),
                      pack["schema_version"], board))
    problems = check_source_liveness(pack)
    if problems:
        return 2, "ERROR [%s]: %s" % (board, "; ".join(problems))
    provenance = check_provenance(disk, pack)
    if provenance:
        msg = ["DRIFT [%s]: context pack records another tree:" % board]
        msg += ["  - %s" % d for d in provenance]
        msg.append("Fix: python .agents/tools/contextpack/gen_context.py --board %s" % board)
        return 1, "\n".join(msg)
    diffs = list(diff_paths(strip_volatile(disk), strip_volatile(pack)))
    if diffs:
        msg = ["DRIFT [%s]: context pack is stale (%d difference(s)):" % (board, len(diffs))]
        msg += ["  - %s" % d for d in diffs[:20]]
        msg.append("Fix: python .agents/tools/contextpack/gen_context.py --board %s" % board)
        return 1, "\n".join(msg)
    return 0, "OK [%s]: context pack matches repo (no drift)" % board


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="drift check only: regenerate in memory and diff against the on-disk pack(s)")
    ap.add_argument("--stdout", action="store_true",
                    help="print one board's pack to stdout, write nothing")
    ap.add_argument("--board", "--project", dest="board", default=None,
                    help="registered board name (default: registry default_board; --project is a deprecated alias)")
    ap.add_argument("--all", action="store_true",
                    help="operate on every active board in the registry")
    ap.add_argument("--list", action="store_true",
                    help="list the two-level registry and exit")
    ap.add_argument("--out", default=None,
                    help="override output path (single-board mode only)")
    args = ap.parse_args(argv)

    try:
        reg = load_registry()
    except (RuntimeError, OSError, ValueError) as exc:
        print("ERROR: %s" % exc)
        return 2

    if args.list:
        print("registry: %s (%s)" % (REGISTRY.relative_to(REPO).as_posix(),
                                     REGISTRY_SCHEMA))
        print("platforms (chip families):")
        for name, entry in sorted(reg["platforms"].items()):
            print("  %-12s modem_registry=%-28s port_model=%s"
                  % (name, entry.get("modem_registry", "?"),
                     entry.get("port_model", "?")))
            note = entry.get("note")
            if note:
                print("               note: %s" % note)
        print("boards:")
        for name, entry in sorted(reg["boards"].items()):
            mark = "*" if name == reg.get("default_board") else " "
            print(" %s %-22s platform=%-8s status=%-8s pack=%-34s dir=%s"
                  % (mark, name, entry.get("platform", "?"),
                     entry.get("status", "active"),
                     entry.get("context_pack", "?"), entry.get("example_dir", "?")))
        return 0

    if args.all and args.stdout:
        print("ERROR: --stdout applies to a single board; drop --all or add --board")
        return 2

    if args.check:
        if args.all:
            targets = active_boards(reg)
        else:
            try:
                targets = [resolve_board(reg, args.board)]
            except RuntimeError as exc:
                print("ERROR: %s" % exc)
                return 2
        worst = 0
        for name, entry in targets:
            code, msg = check_one(name, entry)
            print(msg)
            worst = max(worst, code)
        return worst

    if args.all:
        worst = 0
        for name, entry in active_boards(reg):
            code, msg = generate_one(name, entry)
            print(msg)
            worst = max(worst, code)
        return worst

    try:
        name, entry = resolve_board(reg, args.board)
    except RuntimeError as exc:
        print("ERROR: %s" % exc)
        return 2

    if args.stdout:
        try:
            pack = build_pack(name, entry)
        except (RuntimeError, OSError, KeyError, ValueError) as exc:
            print("ERROR: cannot build context pack: %s" % exc)
            return 2
        print(json.dumps(pack, ensure_ascii=False, indent=2))
        return 0

    code, msg = generate_one(name, entry, out_override=args.out)
    print(msg)
    return code


if __name__ == "__main__":
    sys.exit(main())
