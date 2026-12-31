"""External flash, the LittleFS window and its single-entry rule.

Red here means a second mount, a moved window or a lost region guard:
the failure mode is a bricked filesystem, not a wrong pixel."""

import re
from .helpers import (Case, EXTFLASH_C, EXTFLASH_CONFIG_H, EXTFLASH_CORE_H, EXTFLASH_MGR_C, EXTFLASH_TEST_DIR, FAIL, LEGACY_EXTFLASH_DIRS, MAIN_C, PASS, PHOTO_LFS_CONFIG, PROJECT_CONFIG, PROJECT_DIR, PROJECT_MAKEFILE, TESTS_MAKEFILE, _hex_const, _read, _strip_c_comments, _trace_formats, re, record)


def case_extflash_switch_default(ctx):
    """One switch pair, safe defaults, and no legacy switch left in the guards.

    `HWDEMO_EXTFLASH_EN` defaults to n so a stock demo build links the manager
    but compiles no extflash task; `HWDEMO_EXTFLASH_MODE` defaults to raw because
    raw touches only 0x000000/0x001000 and cannot damage the photo partition.
    The sleep exclusivity guard must read the new names, otherwise turning the
    demo on would silently satisfy "sleep owns the SPI bus".
    """
    cid = "l0_extflash_switch_default"
    cfg = _read(PROJECT_CONFIG)
    mken = re.search(r"^HWDEMO_EXTFLASH_EN\s*\?=\s*(\S+)", cfg, re.M)
    mmod = re.search(r"^HWDEMO_EXTFLASH_MODE\s*\?=\s*(\S+)", cfg, re.M)
    mraw = re.search(r"^HWDEMO_EXTFLASH_P25Q64_EN\s*\?=\s*(\S+)", cfg, re.M)
    mlfs = re.search(r"^HWDEMO_EXTFLASH_P25Q64_LFS_EN\s*\?=\s*(\S+)", cfg, re.M)
    en = mken.group(1) if mken else None
    mode = mmod.group(1) if mmod else None
    legacy = (mraw.group(1) if mraw else None, mlfs.group(1) if mlfs else None)

    defaults_ok = (en == "n" and mode == "raw" and legacy == ("n", "n"))
    record(ctx, cid, "read switch defaults",
           "EN ?= n / MODE ?= raw / both legacy switches ?= n",
           "en=%s mode=%s legacy=%s" % (en, mode, legacy),
           "ok" if defaults_ok else "wrong", defaults_ok)

    mtext = _read(PROJECT_MAKEFILE)
    guard_line = ""
    for line in mtext.splitlines():
        if "ifneq ($(filter y," in line and "HWDEMO_EXTFLASH" in line:
            guard_line = line
            break
    guard_new = "HWDEMO_EXTFLASH_EN" in guard_line
    guard_old = ("HWDEMO_EXTFLASH_P25Q64_EN" in guard_line
                 or "HWDEMO_EXTFLASH_P25Q64_LFS_EN" in guard_line)
    record(ctx, cid, "check sleep exclusivity guard",
           "the guard lists $(HWDEMO_EXTFLASH_EN) and no legacy name",
           "new=%s old=%s" % (guard_new, guard_old),
           "ok" if (guard_new and not guard_old) else "wrong",
           guard_new and not guard_old)

    mode_error = "HWDEMO_EXTFLASH_MODE must be raw or fs" in mtext
    record(ctx, cid, "check invalid mode is rejected",
           "$(error) when HWDEMO_EXTFLASH_MODE is neither raw nor fs",
           "present" if mode_error else "absent",
           "ok" if mode_error else "wrong", mode_error)

    if not defaults_ok:
        return FAIL, ("switch defaults are wrong: en=%s mode=%s legacy=%s"
                      % (en, mode, legacy))
    if not (guard_new and not guard_old):
        return FAIL, ("the sleep exclusivity guard does not read HWDEMO_EXTFLASH_EN "
                      "or still lists a legacy switch")
    if not mode_error:
        return FAIL, "HWDEMO_EXTFLASH_MODE has no raw/fs validation"
    return PASS, "EN=n / MODE=raw defaults, new name in the sleep guard, mode validated"


def case_extflash_makefile_wiring(ctx):
    """One demo object, one unconditional manager object, no legacy path left.

    The manager is compiled even when the demo is off: demo_lvgl_photo_lfs and
    demo_sleep link it. The demo object itself appears in exactly one switch
    block, and the fs-only define is emitted only inside the fs branch. Make
    $(error) arguments must not contain a comma (a comma would split the
    argument and rebuild the message as a different error).
    """
    cid = "l0_extflash_makefile_wiring"
    text = _read(PROJECT_MAKEFILE)

    mgr_obj = text.count("$(DEMO_DIR)/src/demo_extflash/demo_extflash_mgr.o")
    demo_obj = text.count("$(DEMO_DIR)/src/demo_extflash/demo_extflash.o")
    inc = text.count("CFLAGS_INC += -I $(DEMO_DIR)/src/demo_extflash")
    def_en = text.count("-DHWDEMO_EXTFLASH_EN")
    def_fs = text.count("-DDEMO_EXTFLASH_MODE_FS")
    legacy_paths = text.count("demo_extflash_p25q64")

    record(ctx, cid, "count object and include lines",
           "1 manager .o + 1 demo .o + 1 -I for the demo directory",
           "mgr=%d demo=%d inc=%d" % (mgr_obj, demo_obj, inc),
           "ok" if (mgr_obj == 1 and demo_obj == 1 and inc == 1) else "wrong",
           mgr_obj == 1 and demo_obj == 1 and inc == 1)
    record(ctx, cid, "count compile defines",
           "one -DHWDEMO_EXTFLASH_EN and one -DDEMO_EXTFLASH_MODE_FS",
           "en=%d fs=%d" % (def_en, def_fs),
           "ok" if (def_en == 1 and def_fs == 1) else "wrong",
           def_en == 1 and def_fs == 1)
    record(ctx, cid, "check legacy paths are gone",
           "no demo_extflash_p25q64 path in the project Makefile",
           "%d references" % legacy_paths,
           "ok" if legacy_paths == 0 else "wrong", legacy_paths == 0)

    # A $(error) message containing a comma is parsed as more than one argument.
    extflash_errors = [ln for ln in text.splitlines()
                       if ln.lstrip().startswith("$(error")
                       and "EXTFLASH" in ln.upper()]
    comma_free = all("," not in ln for ln in extflash_errors)
    record(ctx, cid, "check $(error) messages",
           "every extflash $(error) line is comma-free",
           "%d lines, comma_free=%s" % (len(extflash_errors), comma_free),
           "ok" if (comma_free and len(extflash_errors) >= 3) else "wrong",
           comma_free and len(extflash_errors) >= 3)

    # The alias mapping must run before the sleep guard consumes the new name.
    alias_at = text.find("_DEMO_EXTFLASH_OLD_EN")
    guard_at = text.find("HWDEMO_SLEEP_EN requires exclusive")
    ordered = 0 <= alias_at < guard_at
    record(ctx, cid, "check alias normalization order",
           "legacy alias block precedes the sleep exclusivity guard",
           "alias=%d guard=%d" % (alias_at, guard_at),
           "ok" if ordered else "wrong", ordered)

    if not (mgr_obj == 1 and demo_obj == 1 and inc == 1):
        return FAIL, ("extflash objects/includes are not exactly one each: "
                      "mgr=%d demo=%d inc=%d" % (mgr_obj, demo_obj, inc))
    if not (def_en == 1 and def_fs == 1):
        return FAIL, ("compile defines are wrong: HWDEMO_EXTFLASH_EN=%d "
                      "DEMO_EXTFLASH_MODE_FS=%d" % (def_en, def_fs))
    if legacy_paths:
        return FAIL, "the project Makefile still references a legacy demo path"
    if not (comma_free and len(extflash_errors) >= 3):
        return FAIL, "an extflash $(error) message contains a comma or is missing"
    if not ordered:
        return FAIL, "the legacy alias block runs after the sleep guard"
    return PASS, ("one demo object, unconditional manager, fs define in the fs "
                  "branch, comma-free errors, alias block ordered first")


def case_extflash_single_entry(ctx):
    """One entry thread, one module, two mutually exclusive shape branches.

    0demo_main.c must create liot_extflash_demo_thread exactly once behind
    HWDEMO_EXTFLASH_EN, and the module must keep both shapes inside one file:
    one #ifdef DEMO_EXTFLASH_MODE_FS, one #else, and one demo_extflash_run()
    per branch. Any second definition site means the merge was reverted into
    two translation units that can be compiled together by accident.
    """
    cid = "l0_extflash_single_entry"
    main = _read(MAIN_C)
    proto = "void liot_extflash_demo_thread(void *argv);"
    create = ('demo_start_task("extflash", "liot_extflash_demo_thread", 10240,\n'
              '                    liot_extflash_demo_thread)')
    guards = main.count("#ifdef HWDEMO_EXTFLASH_EN")
    n_proto = main.count(proto)
    n_create = main.count(create)
    stack = create in main
    legacy = main.count("demo_extflash_p25q64")

    record(ctx, cid, "count registration in 0demo_main.c",
           "2 guards + 1 prototype + 1 task create",
           "guards=%d prototypes=%d creates=%d" % (guards, n_proto, n_create),
           "ok" if (guards == 2 and n_proto == 1 and n_create == 1) else "wrong",
           guards == 2 and n_proto == 1 and n_create == 1)
    record(ctx, cid, "check 10 KB stack",
           "demo_start_task extflash entry with 10 KB stack",
           "present" if stack else "absent", "ok" if stack else "wrong", stack)
    record(ctx, cid, "check no legacy thread name",
           "0demo_main.c mentions no demo_extflash_p25q64 symbol",
           "%d references" % legacy, "ok" if legacy == 0 else "wrong", legacy == 0)

    text = _read(EXTFLASH_C) if EXTFLASH_C.is_file() else ""
    n_thread = text.count("void liot_extflash_demo_thread(void *argv)")
    # Two #ifdef blocks on purpose: one picks the mode tag near the top, one
    # wraps the shape body. Anything else means a third compilation path crept in.
    n_ifdef = text.count("#ifdef DEMO_EXTFLASH_MODE_FS")
    n_else = text.count("#else /* raw */")
    n_run = text.count("static int32_t demo_extflash_run(void)")
    record(ctx, cid, "count shape branches",
           "1 thread + 2 #ifdef (mode tag, shape) + 1 #else + 2 demo_extflash_run",
           "thread=%d ifdef=%d else=%d run=%d" % (n_thread, n_ifdef, n_else, n_run),
           "ok" if (n_thread == 1 and n_ifdef == 2 and n_else == 1
                    and n_run == 2) else "wrong",
           n_thread == 1 and n_ifdef == 2 and n_else == 1 and n_run == 2)

    leftovers = [d for d in LEGACY_EXTFLASH_DIRS
                 if (PROJECT_DIR / d).exists()]
    record(ctx, cid, "check legacy directories are gone",
           "demo_extflash_p25q64{,_lfs} directories do not exist",
           "present=%s" % leftovers, "ok" if not leftovers else "wrong",
           not leftovers)

    if not (guards == 2 and n_proto == 1 and n_create == 1):
        return FAIL, ("0demo_main.c registration is not exactly once: "
                      "guards=%d prototypes=%d creates=%d"
                      % (guards, n_proto, n_create))
    if not stack:
        return FAIL, "the extflash task is not created with the 10240 B stack"
    if legacy:
        return FAIL, "0demo_main.c still references the legacy extflash thread"
    if not (n_thread == 1 and n_ifdef == 2 and n_else == 1 and n_run == 2):
        return FAIL, ("the module does not hold both shapes: thread=%d ifdef=%d "
                      "else=%d run=%d" % (n_thread, n_ifdef, n_else, n_run))
    if leftovers:
        return FAIL, "legacy extflash directories still exist: %s" % leftovers
    return PASS, "one entry thread, one module, both shapes behind one switch define"


def case_extflash_core_seam_and_host_test(ctx):
    """The seam stays host-includable and the module is registered for L1.

    demo_extflash_core.h is included by the host compiler, so it must not pull
    a vendor header; the test triple must exist and tests/Makefile must map
    MODULE=extflash at the new path exactly once.
    """
    cid = "l0_extflash_core_seam_and_host_test"
    seam_ok = EXTFLASH_CORE_H.is_file()
    vendor = False
    inline = False
    if seam_ok:
        ctext = _strip_c_comments(_read(EXTFLASH_CORE_H))
        vendor = bool(re.search(r'#include\s+"(liot_|lierda_)', ctext))
        inline = "static inline" in ctext
    record(ctx, cid, "check core seam",
           "demo_extflash_core.h exists, has no vendor include, is header-only",
           "exists=%s vendor_include=%s static_inline=%s"
           % (seam_ok, vendor, inline),
           "ok" if (seam_ok and not vendor and inline) else "wrong",
           seam_ok and not vendor and inline)

    triple = [EXTFLASH_TEST_DIR / n for n in ("Makefile", "README.md",
                                              "test_demo_extflash_core.c")]
    missing = [p.name for p in triple if not p.is_file()]
    record(ctx, cid, "check test triple",
           "test/Makefile + test/README.md + test_demo_extflash_core.c",
           "missing=%s" % missing, "ok" if not missing else "wrong", not missing)

    tmtext = _read(TESTS_MAKEFILE)
    entry = "MODULE_MAP += extflash:demo/src/demo_extflash/test"
    n_entry = tmtext.count(entry)
    n_legacy = tmtext.count("extflash_p25q64")
    record(ctx, cid, "check MODULE_MAP registration",
           "exactly one 'extflash:demo/src/demo_extflash/test' entry",
           "entries=%d legacy=%d" % (n_entry, n_legacy),
           "ok" if (n_entry == 1 and n_legacy == 0) else "wrong",
           n_entry == 1 and n_legacy == 0)

    test_c = EXTFLASH_TEST_DIR / "test_demo_extflash_core.c"
    includes_seam = (test_c.is_file()
                     and '#include "demo_extflash_core.h"' in _read(test_c))
    makes = _read(EXTFLASH_TEST_DIR / "Makefile") if (EXTFLASH_TEST_DIR / "Makefile").is_file() else ""
    n_run = _read(test_c).count("RUN_TEST(") if test_c.is_file() else 0
    listed = makes.count('"test_')
    record(ctx, cid, "check runnable cases",
           "the test includes the seam, runs 2 cases and lists them",
           "includes_seam=%s run=%d listed=%d"
           % (includes_seam, n_run, listed),
           "ok" if (includes_seam and n_run == 2 and listed >= 2) else "wrong",
           includes_seam and n_run == 2 and listed >= 2)

    if not (seam_ok and not vendor and inline):
        return FAIL, "demo_extflash_core.h is missing, pulls a vendor header, or is not inline-only"
    if missing:
        return FAIL, "the host test triple is incomplete: %s" % missing
    if not (n_entry == 1 and n_legacy == 0):
        return FAIL, ("tests/Makefile registration is wrong: entries=%d legacy=%d"
                      % (n_entry, n_legacy))
    if not (includes_seam and n_run == 2 and listed >= 2):
        return FAIL, ("the host test does not include the seam or does not run "
                      "2 cases (run=%d listed=%d)" % (n_run, listed))
    return PASS, "host-includable seam, complete test triple, MODULE=extflash registered"


def case_extflash_log_arg_budget(ctx):
    """Board rule §3/§4: <= 4 conversions per liot_trace and no %02X batches.

    EC718 caps liot_trace at four dynamic arguments; a fifth field silently
    loses information. The old demos had 12 such calls, so this case exists to
    keep the merged file honest as the shapes evolve.
    """
    cid = "l0_extflash_log_arg_budget"
    sources = [p for p in (EXTFLASH_C, EXTFLASH_MGR_C) if p.is_file()]
    worst = 0
    worst_fmt = ""
    for path in sources:
        for n, fmt in _trace_formats(_read(path)):
            if n > worst:
                worst, worst_fmt = n, fmt
    ok = worst <= 4
    record(ctx, cid, "count format conversions",
           "every liot_trace format string has <= 4 conversions",
           "worst=%d (%s)" % (worst, worst_fmt or "n/a"),
           "ok" if ok else "wrong", ok)

    # Comments legitimately name the banned pattern ("instead of %02X"), so scan
    # code only.
    batch = (_strip_c_comments(_read(EXTFLASH_C)).count("%02X")
             if EXTFLASH_C.is_file() else 0)
    record(ctx, cid, "check hex preview style",
           'no batched "%02X" format in demo_extflash.c',
           "%d occurrences" % batch, "ok" if batch == 0 else "wrong", batch == 0)

    prefix = _read(EXTFLASH_C).count("DEMO_EXTFLASH_LOG_PREFIX") if EXTFLASH_C.is_file() else 0
    record(ctx, cid, "check unified log prefix",
           "DEMO_EXTFLASH_LOG_PREFIX used by every line of the module",
           "%d uses" % prefix, "ok" if prefix >= 10 else "wrong", prefix >= 10)

    if not ok:
        return FAIL, "liot_trace with %d conversions exceeds the budget: %r" % (
            worst, worst_fmt)
    if batch:
        return FAIL, "demo_extflash.c still batches %02X hex fields"
    if prefix < 10:
        return FAIL, "the module does not log through DEMO_EXTFLASH_LOG_PREFIX"
    return PASS, "all liot_trace calls within 4 conversions, one prefix, no %%02X batches"


def case_extflash_flash_region_exclusive(ctx):
    """The fs window must never be mounted twice, and raw must stay outside it.

    The fs shape mounts LittleFS at 0x010000 for 0x200000 bytes and formats once
    when the mount check fails - the same window the product photo library owns.
    raw touches 0x000000..0x002000 only. The Makefile has to refuse the
    combination at build time; the module has to announce the window before it
    formats anything.
    """
    cid = "l0_extflash_flash_region_exclusive"
    cfg = _read(EXTFLASH_CONFIG_H)
    fs_base = _hex_const(cfg, "DEMO_EXTFLASH_FS_BASE_ADDR")
    fs_total = _hex_const(cfg, "DEMO_EXTFLASH_FS_TOTAL_SIZE")
    raw_off = _hex_const(cfg, "DEMO_EXTFLASH_RAW_OFFSET")
    raw_rmw = _hex_const(cfg, "DEMO_EXTFLASH_RAW_RMW_OFFSET")
    sector = _hex_const(cfg, "DEMO_EXTFLASH_SECTOR_SIZE")

    photo = 0
    if PHOTO_LFS_CONFIG.is_file():
        m = re.search(r"BAJI_FLASH_LFS_BASE\s+\(?(0x[0-9A-Fa-f]+)",
                      _read(PHOTO_LFS_CONFIG))
        if m:
            photo = int(m.group(1), 16)
    same_window = (fs_base == photo)
    record(ctx, cid, "compare fs window with the photo library",
           "DEMO_EXTFLASH_FS_BASE_ADDR equals BAJI_FLASH_LFS_BASE",
           "extflash=0x%06X photo=0x%06X" % (fs_base, photo),
           "ok" if same_window else "wrong", same_window)

    raw_safe = (raw_off + sector <= fs_base and raw_rmw + sector <= fs_base)
    record(ctx, cid, "check raw windows stay below the fs window",
           "raw offset and RMW sector both end at or below the fs base",
           "raw_end=0x%06X rmw_end=0x%06X fs_base=0x%06X"
           % (raw_off + sector, raw_rmw + sector, fs_base),
           "ok" if raw_safe else "wrong", raw_safe)

    mtext = _read(PROJECT_MAKEFILE)
    guard = bool(re.search(
        r"HWDEMO_EXTFLASH_MODE=fs and HWDEMO_LVGL_PHOTO_LFS_EN=y", mtext))
    record(ctx, cid, "check build-time mutual exclusion",
           "$(error) when MODE=fs meets HWDEMO_LVGL_PHOTO_LFS_EN=y",
           "present" if guard else "absent", "ok" if guard else "wrong", guard)

    ctext = _strip_c_comments(_read(EXTFLASH_C))
    warn = "WARN format" in ctext and "LittleFS data there is lost" in ctext
    record(ctx, cid, "check the warn-before-format line",
           "the fs shape logs the window and what is lost before formatting",
           "present" if warn else "absent", "ok" if warn else "wrong", warn)

    if not same_window:
        return FAIL, ("the fs window moved off the photo library window: "
                      "extflash=0x%06X photo=0x%06X" % (fs_base, photo))
    if not raw_safe:
        return FAIL, ("a raw test window overlaps the LittleFS window: "
                      "raw_end=0x%06X rmw_end=0x%06X fs_base=0x%06X"
                      % (raw_off + sector, raw_rmw + sector, fs_base))
    if not guard:
        return FAIL, "MODE=fs + HWDEMO_LVGL_PHOTO_LFS_EN=y is not refused at build time"
    if not warn:
        return FAIL, "the fs shape does not log the window it is about to format"
    return PASS, ("fs window == photo window and refused at build time; raw windows "
                  "stay below 0x%06X" % fs_base)


CASES = [
    Case("l0_extflash_switch_default", "L0", case_extflash_switch_default),
    Case("l0_extflash_makefile_wiring", "L0", case_extflash_makefile_wiring),
    Case("l0_extflash_single_entry", "L0", case_extflash_single_entry),
    Case("l0_extflash_core_seam_and_host_test", "L0", case_extflash_core_seam_and_host_test),
    Case("l0_extflash_log_arg_budget", "L0", case_extflash_log_arg_budget),
    Case("l0_extflash_flash_region_exclusive", "L0", case_extflash_flash_region_exclusive),
]
