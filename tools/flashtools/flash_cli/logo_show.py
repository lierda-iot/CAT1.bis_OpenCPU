#!/usr/bin/env python3
"""One entry for the default/custom static or GIF boot splash; inspect is read-only.

Contract: APP_BOOT_SPLASH_EN=1 plus APP_BOOT_SPLASH_MODE=gif|static (the
project default is gif), with BOOT_SPLASH_ASSET pointing at the selected GIF or
360x360 RGB565 frame and BOOT_ASSET_TAG carrying that asset file's sha256.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from logo_show_core import (ASSET_SWITCH, PROJECT, TAG_SWITCH, check_binary, check_boot,
                            digest, make_parameters, prepare, relative, scrub, select)

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent

# Measured 2026-11-03 on Windows: the sub-make re-exports command-line
# assignments through MAKEFLAGS, and past roughly 180-190 characters it can no
# longer fork its recipe shell. Every documented or generated command line stays
# under this budget; the display switch, mode, asset path and tag travel through
# the child environment instead (see COMMAND_LINE_NAMES).
MAX_COMMAND_BYTES = 176


def decode(raw):
    for encoding in ("utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


# Only these four identify the build; everything else travels in the child
# environment. Measured 2026-11-03 on Windows: every extra command-line
# assignment is re-exported through MAKEFLAGS into the sub-make, and once the
# total grows past roughly 180-190 characters the sub-make can no longer fork
# its recipe shell -- it prints `make[1]: /bin/sh: Command not found` once per
# $(shell ...) call, so components/basePkg's grep/sed queries return empty,
# CONFIG_APP_BURN_ADDR/BURN_SIZE/DEFAULT_FS_END_ADDR are never defined and
# mem_map.h fails to compile. Passing the same values as environment variables
# keeps MAKEFLAGS short and builds clean (same workaround as
# docs/OpenCPU接口文档.md). Keep this list in sync with windows_build_command.
COMMAND_LINE_NAMES = ("PROJECT", "MODEM", "MODEMPKG", "BUILD_MODE")


def windows_build_command(target, params):
    """Use the SDK batch entry; all arguments are generated safe assignments."""
    if target not in ("all", "build") or any(
            not re.fullmatch(r"[A-Z][A-Z0-9_]*=[A-Za-z0-9_./=-]*", value)
            for value in params):
        raise ValueError("invalid build target or parameter")
    # Keep only the identifying assignments on the command line; the display
    # switch, mode, asset tag and the optional media paths all travel through
    # the child environment so MAKEFLAGS stays small (see COMMAND_LINE_NAMES).
    visible = [value for value in params
               if value.split("=", 1)[0] in COMMAND_LINE_NAMES]
    command = ["cmd.exe", "/d", "/c", r".\build.bat", target] + visible
    length = len(subprocess.list2cmdline(command))
    if length > MAX_COMMAND_BYTES:
        raise ValueError("build command line is %d characters; the Windows sub-make "
                         "breaks past %d - move more assignments into the environment"
                         % (length, MAX_COMMAND_BYTES))
    return command


def windows_build_environment(params):
    """Disable competing demos without changing the caller or project config."""
    env = os.environ.copy()
    for name in ("MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "GNUMAKEFLAGS"):
        env.pop(name, None)
    for value in params:
        name, setting = value.split("=", 1)
        if name not in COMMAND_LINE_NAMES:
            env[name] = setting
    # Keep the boot-only build free of the optional headless MP3 loop.
    env["HWDEMO_MP3_HEADLESS_EN"] = "n"
    return env


# A confined agent sandbox (DSH read-only / workspace-write) denies the named
# pipes every tools/msys64 binary creates, so make dies in its first second
# (measured 2026-11-03: "couldn't create signal pipe, Win32 error 5", exit 256).
# "build failed" would read as a code defect; say what it actually is.
SANDBOX_DENIAL = ("couldn't create signal pipe", "win32 error 5")


def build_failure_hint(text):
    """Return the actionable cause for a failed step, or "" when unknown."""
    low = (text or "").lower()
    if any(marker in low for marker in SANDBOX_DENIAL):
        return ("the session sandbox denies named pipes, so tools/msys64 cannot "
                "start; rerun in a fully trusted session (not read-only / "
                "workspace-write). The toolchain itself is fine.")
    return ""


def run_step(command, name, evidence, timeout, env=None):
    """Stream progress to stderr, save only scrubbed output, enforce a timeout."""
    import threading
    print("[logo-show] " + name, file=sys.stderr, flush=True)
    proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    expired = threading.Event()

    def stop():
        if proc.poll() is not None:
            return
        expired.set()
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        else:
            proc.kill()

    timer = threading.Timer(timeout, stop)
    timer.start()
    lines = []
    try:
        for raw in iter(proc.stdout.readline, b""):
            line = scrub(decode(raw), ROOT)
            lines.append(line)
            print(line, end="", file=sys.stderr, flush=True)
        code = proc.wait()
    finally:
        timer.cancel()
        proc.stdout.close()
    text = "".join(lines)
    (evidence / (name + ".log")).write_text(text, encoding="utf-8")
    if expired.is_set() or code:
        hint = build_failure_hint(text)
        raise RuntimeError(name + " failed; inspect its evidence log"
                           + (": " + hint if hint else ""))
    return text


def build_profile(params):
    """Conservative local cache keyed by source paths, sizes and mtimes."""
    import hashlib
    h = hashlib.sha256()
    # Media selection is rebuilt by FORCE_BOOT_ASSET, other flags must match.
    for value in params:
        if not value.startswith((TAG_SWITCH + "=", ASSET_SWITCH + "=")):
            h.update(value.encode())
    sources = [ROOT / "Makefile", ROOT / "build.bat", ROOT / "tools/fcelf/fcelf.exe",
               ROOT / "tools/toolchain/gcc/bin/arm-none-eabi-gcc.exe"]
    for directory in ("rules", "config", "components", "examples/" + PROJECT):
        for parent, _, names in os.walk(ROOT / directory):
            for name in names:
                path = Path(parent) / name
                if (path.suffix.lower() in (".c", ".h", ".s", ".mk", ".ld", ".ini", ".a", ".lib", ".binpkg")
                        or name.startswith("Makefile") or name == "config"):
                    sources.append(path)
    for path in sorted(sources):
        h.update(path.relative_to(ROOT).as_posix().encode())
        stat = path.stat()
        h.update((str(stat.st_size) + ":" + str(stat.st_mtime_ns)).encode())
    return h.hexdigest()


def cache_matches(cache, profile, binary, package):
    try:
        old = json.loads(cache.read_text(encoding="utf-8"))
        return old == dict(profile=profile, binary=digest(binary.read_bytes()),
                           package=digest(package.read_bytes()), objects=object_state(binary.parent))
    except (OSError, ValueError):
        return False


def object_state(directory):
    """Also invalidate after an external partial build that never relinked."""
    import hashlib
    h = hashlib.sha256()
    paths = []
    for parent, _, names in os.walk(directory):
        paths += [Path(parent) / name for name in names
                  if Path(name).suffix in (".o", ".a", ".pp", ".h", ".c", ".lds")]
    for path in sorted(paths):
        stat = path.stat()
        h.update(path.relative_to(directory).as_posix().encode())
        h.update((str(stat.st_size) + ":" + str(stat.st_mtime_ns)).encode())
    return h.hexdigest()


def install(asset, package, args, evidence, result):
    """Install first; capture display logs only when requested."""
    command = [sys.executable, str(HERE / "flash.py"), str(package),
               "--verify", "--post-check"]
    if args.at_port:
        command += ["--at-port", args.at_port]
    run_step(command, "flash", evidence, 600)
    shown = "GIF 动画" if asset.mode == "gif" else "静态画面"
    if asset.source == "demo_default":
        action = ("下载完成，请看屏幕确认默认%s；需要换图可直接提供图片或 GIF。"
                  % ("画面或动画效果" if asset.mode == "gif" else "静态画面"))
    else:
        action = "下载完成，请看屏幕确认%s。" % shown
    result.update(installation_verified=True, next_action=action)
    print("[logo-show] " + result["next_action"], file=sys.stderr, flush=True)
    if args.verify_display or args.seconds is not None:
        seconds = args.seconds or max(25, min(600, asset.info.get("duration_ms", 0) / 1000 * 3 + 10))
        command = [sys.executable, str(HERE / "capture_log.py"), "--reset", "--seconds", str(seconds)]
        if args.at_port:
            command += ["--port", args.at_port]
        boot = run_step(command, "boot", evidence, seconds + 90)
        result.update(check_boot(asset, boot), hardware_verified=True)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("image", nargs="?", help="PNG/BMP/PPM or GIF; omitted = the mode default")
    p.add_argument("--kind", choices=("auto", "static", "gif"), default="auto",
                   help="auto sniffs a supplied file and otherwise picks gif; static uses the "
                        "project default 360x360 frame when no file is given")
    p.add_argument("--stage", choices=("inspect", "prepare", "build", "flash"), default="inspect")
    p.add_argument("--modem")
    p.add_argument("--modempkg")
    p.add_argument("--clean", action="store_true", help="force a clean project build")
    p.add_argument("--verify-display", action="store_true", help="also reset and verify display logs after installation")
    p.add_argument("--seconds", type=float, help="enable display-log verification with this capture duration")
    p.add_argument("--at-port", help="optional port override; otherwise detect by description")
    p.add_argument("--check-bin", type=Path, help="offline complete-payload and tag check")
    p.add_argument("--boot-log", type=Path, help="offline display-log check; no live identity claim")
    p.add_argument("--json", action="store_true")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    result = dict(ok=False, output=None, stage=args.stage, installation_verified=False, hardware_verified=False,
                  visual_confirmation="pending", error=None, hint=None)
    evidence = None
    try:
        if args.seconds is not None and not 0 < args.seconds <= 600:
            raise ValueError("--seconds must be between 0 and 600")
        asset = select(ROOT, args.image, args.kind)
        result.update(asset.record(ROOT))
        result["mode"] = asset.mode
        result["notice"] = ("Using the %s default; no user media was supplied." % asset.mode
                            if asset.source == "demo_default" else "Using supplied media.")
        if args.stage == "flash":
            print("[logo-show] " + ("未提供素材，先用仓库默认资源编译下载，请稍后看屏幕体验。"
                  if asset.source == "demo_default" else "使用提供的素材编译下载，请稍后看屏幕体验。"),
                  file=sys.stderr, flush=True)
        if args.check_bin:
            result.update(check_binary(asset, args.check_bin.read_bytes()))
        if args.boot_log:
            result.update(check_boot(asset, args.boot_log.read_text(encoding="utf-8", errors="replace")))
        if args.stage != "inspect":
            if args.stage in ("build", "flash"):
                if os.name != "nt":
                    raise ValueError("SDK build/flash requires Windows")
                # Validate hardware parameters before creating prepared assets.
                make_parameters(ROOT, asset, None, args.modem, args.modempkg)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            evidence = ROOT / "out" / ("logo-show-" + stamp)
            evidence.mkdir(parents=True)
            result["evidence_dir"] = relative(evidence, ROOT)
            override = prepare(asset, ROOT)
            result["override"] = override
            if args.stage in ("build", "flash"):
                params = make_parameters(ROOT, asset, override, args.modem, args.modempkg)
                directory = ROOT / "gccout" / PROJECT
                stem = PROJECT + "_" + args.modem
                binary = directory / (stem + ".bin")
                package = directory / (stem + "_01.binpkg")
                cache = ROOT / "out/logo-show-build.json"
                print("[logo-show] checking build cache", file=sys.stderr, flush=True)
                profile = build_profile(params)
                target = "build" if not args.clean and cache_matches(cache, profile, binary, package) else "all"
                result["build_target"] = target
                # Invalidate trust before invoking a build, including interrupted builds.
                cache.write_text("{}", encoding="utf-8")
                # Let build.bat supply the SDK environment, just as when run
                # from PowerShell. Keep the caller's PATH and temp directories.
                env = windows_build_environment(params)
                command = windows_build_command(target, params)
                result["build_environment"] = {name: value for name, value in env.items()
                                               if name.startswith("HWDEMO_")}
                result["build_command"] = subprocess.list2cmdline(command[3:])
                print("[logo-show] " + result["build_command"], file=sys.stderr, flush=True)
                started = time.time_ns()
                run_step(command, "build", evidence, 7200, env)
                for path in (binary, package):
                    if not path.is_file() or path.stat().st_mtime_ns < started:
                        raise RuntimeError("build did not produce fresh matching .bin and .binpkg")
                result.update(check_binary(asset, binary.read_bytes()))
                result.update(binary=relative(binary, ROOT), package=relative(package, ROOT),
                              package_sha256=digest(package.read_bytes()))
                cache.write_text(json.dumps(dict(profile=profile, binary=result["binary_sha256"],
                                                 package=result["package_sha256"],
                                                 objects=object_state(directory))), encoding="utf-8")
                if args.stage == "flash":
                    install(asset, package, args, evidence, result)
        result["ok"] = True
        result["output"] = result.get("evidence_dir", result["resource"])
        code = 0
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        result.update(error=scrub(str(exc), ROOT), hint="Fix the reported stage and rerun; do not flash unchecked artifacts.")
        code = 2 if isinstance(exc, (OSError, ValueError, KeyError)) else 1
    if evidence:
        (evidence / "verdict.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("RESULT: " + ("PASS" if result["ok"] else "FAIL") + " (" + args.stage + ")")
        print(result.get("notice", result.get("error")))
        if result.get("error"):
            print(result["error"])
        elif result.get("next_action"):
            print(result["next_action"])
        print("mode=%s; hardware_verified=%s; visual_confirmation=pending"
              % (result.get("mode"), result["hardware_verified"]))
        if evidence:
            print("evidence: " + relative(evidence, ROOT))
    return code


if __name__ == "__main__":
    sys.exit(main())
