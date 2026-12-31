#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L1 host unit-test integration.

Drives the existing Unity host-test line (examples/L_CT4IT02_1698W/tests,
15 modules) through make and parses its output. No firmware toolchain and no
hardware, but a host gcc is required: the module Makefiles compile with CC=gcc.

A missing make/gcc is an environment error (exit code 2), not a test
failure: install a host compiler or pass --cc <path-to-gcc>.

Some managed Windows hosts (endpoint DLP agents) block a freshly built
MinGW linker from creating .exe files inside the tracked source tree, while
a plain Python/allow-listed write into the same directory succeeds. The same
agent can block gcc's own temporary files when TMP points at the user profile.
Both are environment restrictions, not a firmware regression, so the case
retries once with every build artifact -- the linked .exe *and* gcc's
intermediate temporaries -- redirected into one scratch directory under the
git-ignored gccout/ tree. The module test Makefiles already take OUT_DIR as
an override, so no tracked file has to change.

Measured on the managed host 2026-10-21: out/tmp inside the repository root
works for both, while anything under examples/ is denied for the linker and
C:/Users/<user>/AppData/Local/Temp is denied for gcc -print-prog temp files.
"""

import os
import re
import sys
import tempfile
from pathlib import Path
from shutil import which

from common import (ERROR, FAIL, INFRA_ERROR, PASS, REPO_ROOT, TESTS_DIR, Case,
                    msys_path, record, run_cmd)

MSYS_MAKE = REPO_ROOT / "tools" / "msys64" / "usr" / "bin" / "make.exe"

# Markers of the "linker may not write here" restriction described above.
_LD_DENIED = "cannot open output file"
_LD_DENIED_DETAIL = "Permission denied"
_GCC_TMP_DENIED = "Cannot create temporary file"

# Scratch root for the retry. gccout/ is git-ignored and build output, so
# nothing tracked is touched and `git status` stays clean after a run.
SCRATCH_ROOT = REPO_ROOT / "gccout" / "host-test-out"

# The SDL2 simulator: same host compiler, no board, and a headless backend when the
# SDL2 SDK is absent. It is a separate case from the Unity modules because it answers a
# different question - "does the product's UI still run on the PC" - and because it must
# stay optional: a host without gcc reports an environment error, not a firmware defect.
SIM_DIR = TESTS_DIR.parent / "sim"


def _is_write_denied(output):
    """True for both faces of the managed-host restriction (see docstring)."""
    if _is_ld_denied(output):
        return True
    return _GCC_TMP_DENIED in output and _LD_DENIED_DETAIL in output


def _find_make():
    """Return (make_path, uses_bundled_toolchain).

    The bundled tools/msys64 make needs its own usr/bin on PATH: every module
    Makefile here sets `SHELL := /bin/bash`, and that bash resolves `mkdir`,
    `rm` and friends from usr/bin. Launching it without usr/bin on PATH makes
    every module fail with `mkdir: command not found` (exit 127), which would
    otherwise be misread as a harness defect instead of a PATH gap."""
    # Prefer the bundled msys64 make: every module Makefile pins
    # `SHELL := /bin/bash`, and a Windows-native make on PATH cannot resolve
    # that shell, so it falls back to cmd.exe and every recipe dies with
    # "'modules' is not recognized as an internal or external command"
    # (exit 2, zero PASS lines - measured 2026-11-24 with msys2 mingw64 make
    # on this host). The bundled make is also what build.bat uses, so L1 and
    # the firmware build share one shell. On Linux the bundled path does not
    # exist and the PATH make is used, which is the intended behaviour there.
    if MSYS_MAKE.is_file():
        return str(MSYS_MAKE), True
    found = which("make")
    if found:
        return found, False
    return None, False


def _host_summaries(output):
    return re.findall(
        r"^(?:(?:audio (?:runtime|disabled)|persist|pt_world|frame (?:startup|lifecycle) owner=[01](?: audio=[01])?(?: swap=[01])?): )?"
        r"(\d+) checks, (\d+) fail(?:ed|ures)(?:, \d+ simulated power cuts)?[ \t]*\r?$",
        output, re.M)


def _control_summaries(output):
    return re.findall(r"^PASS pt_control [^\r\n]*\bchecks=(\d+)[ \t]*\r?$", output, re.M)


def _parse_unity(output):
    passes = fails = ignored = 0
    for block in re.split(r"^== .*$", output, flags=re.M):
        results = re.findall(r"^.*:\d+:[^:\r\n]+:(PASS|FAIL|IGNORE)(?::[^\r\n]*)?[ \t]*\r?$",
                             block, re.M)
        passes += results.count("PASS")
        fails += results.count("FAIL")
        ignored += results.count("IGNORE")
        summaries = _host_summaries(block)
        for checks, failed in summaries:
            passes += max(0, int(checks) - int(failed))
            fails += int(failed)
        passes += sum(int(checks) for checks in _control_summaries(block))
        if not summaries and "FAIL" not in results:
            fails += len(re.findall(r"^FAIL[ :][^\r\n]*", block, re.M))
    return passes, fails, ignored


def _invalid_host_counts(output):
    return (any(int(checks) == 0 or int(failed) > int(checks)
                for checks, failed in _host_summaries(output))
            or any(int(checks) == 0 for checks in _control_summaries(output))
            or bool(re.search(r"^0 Tests\s+\d+ Failures\s+\d+ Ignored\s*$", output, re.M)))


def _is_ld_denied(output):
    return _LD_DENIED in output and _LD_DENIED_DETAIL in output


def case_host_unity(ctx):
    make, bundled = _find_make()
    if not make:
        record(ctx, "l1_host_unity", "find make", "make",
               "make on PATH or tools/msys64", "not found", False)
        return ERROR, ("make not found on PATH and tools/msys64/usr/bin/make.exe "
                       "is missing; run from an environment with make")
    cc = ctx.cc or which("gcc") or which("cc")
    if not cc:
        record(ctx, "l1_host_unity", "find host compiler", "gcc/cc",
               "a host C compiler on PATH or --cc", "not found", False)
        return ERROR, ("host gcc not found: the Unity module Makefiles compile with "
                       "CC=gcc; install MinGW-w64/MSYS2 gcc on PATH or pass --cc <path>")

    target = "host-test-smoke" if ctx.l1_mode == "smoke" else "host-test"
    env = dict(os.environ)
    # The CC value is expanded by /bin/bash inside the module Makefiles, so a
    # Windows backslash path loses its separators there; keep forward slashes.
    cc = msys_path(cc)
    env["CC"] = cc
    path_added = ""
    if bundled:
        msys_bin = MSYS_MAKE.parent
        env["PATH"] = str(msys_bin) + os.pathsep + env.get("PATH", "")
        path_added = " + PATH=%s" % msys_path(msys_bin)
    if getattr(ctx, "sanitize", False):
        # Optional ASan/UBSan host build (优化计划 B2). Default off: not all
        # host compilers support it; a build failure surfaces as infra_error.
        env.setdefault("CFLAGS", "")
        env["CFLAGS"] += " -fsanitize=address,undefined -fno-omit-frame-pointer"
    record(ctx, "l1_host_unity", "run Unity host tests",
           "%s -C %s %s (CC=%s%s%s)" % (make, msys_path(TESTS_DIR), target, cc,
                                        " +sanitize" if getattr(ctx, "sanitize", False) else "",
                                        path_added),
           "make exits 0 with all PASS", "(running...)", True)
    try:
        proc = run_cmd([make, "-C", msys_path(TESTS_DIR), target],
                       timeout=ctx.l1_timeout, env=env)
    except Exception as exc:
        return INFRA_ERROR, "failed to run make: %r" % (exc,)
    output = proc.stdout or ""
    passes, fails, ignored = _parse_unity(output)

    # Environment fallback: the linker could not create its output, or gcc
    # could not create its own temporaries. Retry once with every artifact
    # redirected into a writable scratch directory so the L1 gate still
    # measures the tests instead of reporting an environment error.
    out_dir_used = ""
    if proc.returncode != 0 and fails == 0 and _is_write_denied(output):
        SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
        scratch = Path(tempfile.mkdtemp(prefix="l1-host-out-", dir=str(SCRATCH_ROOT)))
        retry_env = dict(env)
        retry_env["MAKEFLAGS"] = "OUT_DIR=" + msys_path(scratch)
        # gcc derives its temporary directory from TMP/TEMP/TMPDIR; on the
        # managed host the user-profile Temp is denied even when the final
        # output path is allowed, so point all three at the scratch dir.
        for var in ("TMP", "TEMP", "TMPDIR"):
            retry_env[var] = str(scratch)
        record(ctx, "l1_host_unity", "retry with a writable scratch dir",
               "MAKEFLAGS=OUT_DIR=%s and TMP/TEMP/TMPDIR=%s"
               % (msys_path(scratch), msys_path(scratch)),
               "the linker may not create .exe inside the source tree, and "
               "gcc's own temporary files may not be creatable in the user "
               "Temp on this host; the module Makefiles accept OUT_DIR",
               "(running...)", True)
        try:
            proc = run_cmd([make, "-C", msys_path(TESTS_DIR), target],
                           timeout=ctx.l1_timeout, env=retry_env)
        except Exception as exc:
            return INFRA_ERROR, "failed to run make retry: %r" % (exc,)
        output = proc.stdout or ""
        passes, fails, ignored = _parse_unity(output)
        out_dir_used = msys_path(scratch)
        step = ctx.evidence["l1_host_unity"][-1]
        step.actual = ("exit=%d pass=%d fail=%d ignored=%d (outputs in %s)"
                       % (proc.returncode, passes, fails, ignored, out_dir_used))
        step.ok = (proc.returncode == 0 and passes > 0 and fails == 0
                   and not _invalid_host_counts(output))

    # Persist the full Unity output as raw evidence (第四批 Q2).
    if ctx.evidence_dir:
        ev_path = Path(ctx.evidence_dir) / "l1_host_unity.log"
        ev_path.parent.mkdir(parents=True, exist_ok=True)
        ev_path.write_text(output, encoding="utf-8", errors="replace")

    # Distinguish a build failure (compiler/path/header) from a real test
    # failure: only :FAIL lines mean a failing assertion (test_fail); a
    # non-zero make with no :FAIL lines is an infra defect, not a firmware
    # regression (优化计划 B2).
    tail = "\n".join(output.strip().splitlines()[-15:])
    record(ctx, "l1_host_unity", "parse Unity summary", target,
           "at least one passing assertion, 0 fail and make exit 0",
           "exit=%d pass=%d fail=%d ignored=%d%s" % (
               proc.returncode, passes, fails, ignored,
               " (OUT_DIR=%s)" % out_dir_used if out_dir_used else ""),
           proc.returncode == 0 and passes > 0 and fails == 0
           and not _invalid_host_counts(output))
    if _invalid_host_counts(output):
        return INFRA_ERROR, "make %s emitted an invalid or zero-check summary\n%s" % (target, tail)
    if proc.returncode != 0 and fails == 0:
        return INFRA_ERROR, ("make %s exited %d with no :FAIL lines (build/harness "
                             "failure, %d pass / %d ignored)\n%s"
                             % (target, proc.returncode, passes, ignored, tail))
    if fails:
        return FAIL, ("make %s: %d pass / %d fail / %d ignored\n%s"
                      % (target, passes, fails, ignored, tail))
    if passes == 0:
        return INFRA_ERROR, ("make %s executed zero passing assertions (%d ignored)\n%s"
                             % (target, ignored, tail))
    return PASS, ("make %s: %d tests passed, %d ignored%s" % (
        target, passes, ignored,
        " (built into a scratch dir: the linker could not write .exe inside "
        "the source tree and gcc's Temp was denied on this host)" if out_dir_used
        else ""))



def case_host_sim(ctx):
    """Build the PC simulator and check what it puts on screen.

    Two checks, both already shipped as gates of their own: screens.py proves each
    product page is the page that was asked for (active screen name, widget count, label
    text, boxes inside the panel), and baselines.py proves the eight stored frames still
    match. Together they are the PC-first loop the plan calls P2/P3, so a UI change that
    breaks a page fails here instead of on a board.

    No SDL2 is not a skip: build.py links the same sources into a headless simulator when
    the SDK is missing, and every check below runs headless anyway.
    """
    cc = ctx.cc or which("gcc") or which("cc")
    if not cc:
        record(ctx, "l1_host_sim", "find host compiler", "gcc/cc",
               "a host C compiler on PATH or --cc", "not found", False)
        return ERROR, ("host gcc not found: the simulator is built with gcc; install "
                       "MinGW-w64/MSYS2 gcc on PATH or pass --cc <path>")
    build_py = SIM_DIR / "tools" / "build.py"
    if not build_py.is_file():
        record(ctx, "l1_host_sim", "find the simulator build script", "build.py",
               str(build_py), "not found", False)
        return ERROR, "sim/tools/build.py is missing; is this a full checkout?"

    env = dict(os.environ)
    env["CC"] = msys_path(cc)
    record(ctx, "l1_host_sim", "build the simulator",
           "%s %s (CC=%s)" % (sys.executable, msys_path(build_py), cc),
           "exit 0 and build/sim.exe exists", "(running...)", True)
    try:
        proc = run_cmd([sys.executable, str(build_py)], timeout=ctx.l1_timeout, env=env)
    except Exception as exc:                      # noqa: BLE001 - reported, not raised
        return INFRA_ERROR, "failed to run build.py: %r" % (exc,)
    exe = SIM_DIR / "build" / ("sim.exe" if os.name == "nt" else "sim")
    built = proc.returncode == 0 and exe.is_file()
    tail = "\n".join((proc.stdout or "").strip().splitlines()[-8:])
    record(ctx, "l1_host_sim", "build the simulator", "build.py",
           "exit 0 and the executable exists",
           "exit=%d exe=%s" % (proc.returncode, built), built)
    if not built:
        # A compiler that cannot build the simulator is an environment problem; a
        # compile error in our own sources is a defect. The output says which.
        kind = ERROR if "error:" not in (proc.stdout or "") else INFRA_ERROR
        return kind, ("build.py exited %d and left no executable\n%s"
                      % (proc.returncode, tail))

    steps = (("screens.py", ["--check"], "every product page is the page it claims"),
             ("baselines.py", ["--check"], "the stored frames still match"))
    for tool, args, what in steps:
        script = SIM_DIR / "tools" / tool
        record(ctx, "l1_host_sim", "run " + tool, " ".join(args), what,
               "(running...)", True)
        try:
            done = run_cmd([sys.executable, str(script)] + args,
                           timeout=ctx.l1_timeout, env=env)
        except Exception as exc:                  # noqa: BLE001
            return INFRA_ERROR, "failed to run %s: %r" % (tool, exc)
        out = (done.stdout or "").strip()
        last = out.splitlines()[-1] if out else ""
        ok = done.returncode == 0
        record(ctx, "l1_host_sim", "run " + tool, " ".join(args), what,
               "exit=%d %s" % (done.returncode, last), ok)
        if done.returncode == 2:
            return ERROR, "%s could not run: %s" % (tool, last or "no output")
        if not ok:
            return FAIL, ("%s exited %d: %s\n%s"
                          % (tool, done.returncode, last,
                             "\n".join(out.splitlines()[-12:])))
    return PASS, "simulator built and checked: screens.py and baselines.py both pass"


CASES = [
    Case("l1_host_unity", "L1", case_host_unity),
    Case("l1_host_sim", "L1", case_host_sim),
]
