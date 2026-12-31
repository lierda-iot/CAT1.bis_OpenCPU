#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LSDK environment self-check (read-only).

Verifies the local workstation for Lierda OpenCPU SDK development:
  1. Python >= 3.6
  2. pyserial importable (required by all flash/log scripts)
  3. py7zr importable (optional; scripts fall back to bundled 7z.exe)
  4. checkout path length (long paths break gcc dependency-file paths)
  5. ARM GCC toolchain extraction state
  6. vendor FlashToolCLI extraction state (Windows only; flashing needs it)
  7. Build entry for THIS platform (Windows: build.bat; Linux: make)
  8. Bundled make runtime (Windows): can tools/msys64 actually start?
  9. Lierda serial ports, plus the AT port's VID/PID

Item 7 exists because "make is not on PATH" is the normal state on Windows and
has been misread as "cannot build here". Windows has exactly one supported
entry - build.bat - and it injects tools/msys64/usr/bin into PATH itself, so the
absence of make from PATH says nothing about whether a build is possible.

Item 8 exists because the SDK's make lives inside tools/msys64, whose binaries
all need named pipes. A confined agent sandbox (read-only / workspace-write)
denies them, so make/sh/mkdir die in one second with

    make.exe: *** fatal error - couldn't create signal pipe, Win32 error 5

which reads exactly like a corrupted toolchain and sends people re-extracting
170 MB that was never broken. The probe runs `make --version` once (read-only,
no build) so the answer arrives before the first real compile, not after it.

Exit codes: 0 = all pass (py7zr missing is a warning only), 1 = failures found.
The script never opens, claims, or modifies a serial port, and never writes files
(it only executes one `make --version` probe).
"""

import glob
import os
import shutil
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))))  # .../cat1.bis_opencpu_internal

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"


def build_entry_state(platform_name, has_build_bat, has_make):
    """Return (entry, ok, detail): which command starts a build here.

    Windows deliberately ignores `has_make`: this SDK's make lives in
    tools/msys64 and is only reachable through build.bat, so a `make` that is
    missing from PATH is expected, not a failure. Linux has no build.bat and
    needs the system make.
    """
    if platform_name == "windows":
        if has_build_bat:
            return ("build.bat", True,
                    "present in repo root; make on PATH is NOT required")
        return ("build.bat", False,
                "missing from repo root; re-clone the repo")
    if has_make:
        return ("make", True, "make on PATH")
    return ("make", False, "install it: sudo apt install -y make")


# The bundled msys64 tools need named pipes. A confined agent sandbox denies
# them, so every binary under tools/msys64 dies before main() runs (measured
# 2026-11-03 on Windows: make / sh / mkdir all exited with "couldn't create
# signal pipe, Win32 error 5"). That is an environment restriction, not a
# broken toolchain, and the two need different fixes.
RUNTIME_BLOCKED = ("couldn't create signal pipe", "win32 error 5")
RUNTIME_BROKEN_HINT = ("re-extract tools/msys64, or re-clone the repo if it is "
                       "missing")

# A long checkout path breaks the build before any source compiles: gcc derives
# dependency-file paths from it and the result is malformed (measured
# 2026-11-19: an 85-character checkout never built; the same tree under a short
# root did). The exact cliff is unknown, so this stays a warning.
PATH_BUDGET = 70
LONG_PATH_MEASURED = 85

# Golden-sample AT port. Newer batches enumerate as 3505:0000 (measured
# 2026-11-19); flash.py's auto probe rejects those unless --no-vidpid is passed.
AT_VID_PID = (0x3505, 0x0003)


def path_budget_state(length):
    """Return (ok, detail) for one absolute checkout-path length."""
    if length <= PATH_BUDGET:
        return (True, "%d chars" % length)
    return (False,
            "%d chars; long checkouts are known to produce malformed gcc "
            "dependency-file paths (failure measured at %d chars) - move the "
            "checkout to a short top-level directory"
            % (length, LONG_PATH_MEASURED))


def classify_runtime_probe(returncode, output):
    """Return (state, detail) for one `make --version` probe.

    state is "ok" | "blocked" | "broken". Pure: the caller owns the process,
    so the judgement stays unit-testable on a machine that denies nothing.
    """
    text = (output or "").lower()
    if returncode == 0:
        return ("ok", "")
    if any(marker in text for marker in RUNTIME_BLOCKED):
        return ("blocked",
                "the session sandbox denies named pipes, so build.bat/make "
                "cannot run here; rebuild in a fully trusted session, not "
                "read-only or workspace-write")
    return ("broken", "%s (probe exit %s)" % (RUNTIME_BROKEN_HINT, returncode))


def probe_runtime(make_path, timeout=20):
    """Run the bundled make once and classify the outcome; never raises."""
    if not os.path.isfile(make_path):
        return ("broken", RUNTIME_BROKEN_HINT)
    try:
        proc = subprocess.run([make_path, "--version"],
                              cwd=os.path.dirname(make_path),
                              stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return classify_runtime_probe(-1, str(exc))
    return classify_runtime_probe(proc.returncode,
                                  proc.stdout.decode("utf-8", "replace"))


def check(label, ok, detail="", level=FAIL):
    tag = PASS if ok else level
    print("[%s] %s%s" % (tag, label, (" - " + detail) if detail else ""))
    return ok


def main():
    failures = 0
    print("== LSDK environment self-check ==")
    print("repo root: %s" % REPO_ROOT)

    # 1. Python version
    if not check("Python >= 3.6", sys.version_info >= (3, 6),
                 "running %d.%d.%d" % sys.version_info[:3]):
        failures += 1

    # 2. pyserial (required)
    try:
        import serial  # noqa: F401
        check("pyserial importable", True,
              "version %s" % getattr(serial, "VERSION", "unknown"))
    except ImportError:
        check("pyserial importable", False,
              "run: python -m pip install pyserial")
        failures += 1

    # 3. py7zr (optional)
    try:
        import py7zr  # noqa: F401
        check("py7zr importable (optional)", True)
    except ImportError:
        check("py7zr importable (optional)", False,
              "fallback to bundled 7z.exe; optional: python -m pip install py7zr",
              level=WARN)

    # 4. checkout path length (long paths break gcc dependency-file paths)
    ok, detail = path_budget_state(len(REPO_ROOT))
    check("checkout path length", ok, detail, level=WARN)

    platform_name = "windows" if os.name == "nt" else "linux"

    # 5. toolchain state
    tc_dir = os.path.join(REPO_ROOT, "tools", "toolchain", "gcc")
    tc_archive = os.path.join(REPO_ROOT, "tools", "toolchain",
                              "gcc-arm-none-eabi-windows.7z")
    if os.path.isdir(tc_dir) and os.listdir(tc_dir):
        check("ARM GCC toolchain extracted", True, tc_dir)
    else:
        hint = ("auto-extracts on the first `build.bat all`"
                if platform_name == "windows" else "auto-extracts on first build")
        if platform_name == "windows" and os.path.isfile(tc_archive):
            hint += ("; manual: tools\\7z\\7z.exe x -y "
                     "tools\\toolchain\\gcc-arm-none-eabi-windows.7z "
                     "-o tools\\toolchain")
        check("ARM GCC toolchain extracted", False,
              "%s empty or missing; %s" % (tc_dir, hint), level=WARN)

    # 6. vendor flash tool (Windows-only): download.py only unpacks the .zip, so
    # a .7z-only checkout looks like a broken repository until extracted by hand
    if platform_name == "windows":
        ft_dir = os.path.join(REPO_ROOT, "tools", "flashtools")
        ft_exes = glob.glob(os.path.join(ft_dir, "FlashToolCLI_V*",
                                         "FlashToolCLI.exe"))
        if ft_exes:
            check("vendor FlashToolCLI extracted", True,
                  os.path.dirname(ft_exes[0]))
        else:
            archives = sorted(glob.glob(os.path.join(ft_dir,
                                                     "FlashToolCLI_V*.7z")))
            if archives:
                hint = ("download.py unpacks only .zip; manual: "
                        "tools\\7z\\7z.exe x -y tools\\flashtools\\%s "
                        "-o tools\\flashtools" % os.path.basename(archives[0]))
            else:
                hint = ("only needed for flashing; run download.py once or "
                        "pass --tool-dir")
            check("vendor FlashToolCLI extracted", False, hint, level=WARN)

    # 7. build entry for THIS platform (see the module docstring)
    entry, ok, detail = build_entry_state(
        platform_name,
        os.path.isfile(os.path.join(REPO_ROOT, "build.bat")),
        shutil.which("make") is not None)
    check("build entry (%s)" % platform_name, ok,
          "%s - %s" % (entry, detail))
    if not ok:
        failures += 1

    # 8. bundled make runtime (Windows): the sandbox can look like a bad toolchain
    if platform_name == "windows":
        make_path = os.path.join(REPO_ROOT, "tools", "msys64", "usr", "bin",
                                 "make.exe")
        state, detail = probe_runtime(make_path)
        check("build runtime (bundled make)", state == "ok",
              "GNU make starts" if state == "ok" else detail)
        if state == "blocked":
            print("       the toolchain is fine; the same command builds outside"
                  " a confined sandbox")
        if state != "ok":
            failures += 1

    # 8b. simulator window backend (optional, WARN only): run.py unpacks it from
    # tools/sdl2 on the first windowed run; nothing to do before that.
    sdl_dll = os.path.join(REPO_ROOT, "examples", "L_CT4IT02_1698W", "sim",
                           "third_party", "sdl2", "bin", "SDL2.dll")
    if os.path.isfile(sdl_dll):
        check("simulator SDL2 unpacked (optional)", True,
              os.path.dirname(sdl_dll))
    else:
        sdl_zip = glob.glob(os.path.join(REPO_ROOT, "tools", "sdl2", "sdl2-*.zip"))
        hint = ("run `python tools\\run.py` in examples\\L_CT4IT02_1698W\\sim; "
                "it unpacks tools\\sdl2\\*.zip on the first windowed run")
        if not sdl_zip:
            hint = "no tools/sdl2/*.zip either; --headless still works"
        check("simulator SDL2 unpacked (optional)", False, hint, level=WARN)

    # 9. Lierda ports (enumeration only) + AT port VID/PID drift
    try:
        from serial.tools import list_ports
        lierda = [p for p in list_ports.comports()
                  if "lierda" in (p.description or "").lower()]
        if lierda:
            for p in lierda:
                print("       found: %s -> %s" % (p.description, p.device))
                if "at port" not in (p.description or "").lower():
                    continue
                if (p.vid, p.pid) != AT_VID_PID:
                    print("       [WARN] AT VID/PID %04X:%04X != 3505:0003; "
                          "flash.py auto probe rejects it - add --no-vidpid"
                          % (p.vid or 0, p.pid or 0))
            check("Lierda serial ports present", True,
                  "%d found; identify by description, never hardcode COM numbers"
                  % len(lierda))
        else:
            check("Lierda serial ports present", False,
                  "no port with 'Lierda' in description; check USB cable/driver",
                  level=WARN)
    except Exception as exc:  # pragma: no cover - defensive
        check("Lierda serial ports present", False, str(exc), level=WARN)

    print("== result: %s ==" % ("PASS" if failures == 0 else "FAIL (%d)" % failures))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
