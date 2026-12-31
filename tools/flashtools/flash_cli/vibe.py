#!/usr/bin/env python3
"""vibe.py - one-command hardware-in-the-loop loop for vibe coding.

Runs the full ReAct loop with one command and returns a machine verdict, so an
AI coding agent (or a developer) can drive build/flash/verify iterations by
calling this script and reading the RESULT line - no tool internals needed.

Pipeline (each step is an existing tools/flashtools helper, nothing reentrant):

  1. precheck   package present, AT port found by description, stale leftovers
                from a previous flash.py run removed (sandbox-safe)
  2. flash      flash.py <pkg> --verify --post-check   (skip: --no-flash)
  3. boot       capture_log.py --reset --seconds N    (panic / reboot scan)
                and, when the firmware emitted SHOT blocks, they are decoded
                into evidence/shots/*.png and listed in verdict.json
  4. at         at_check.py --spec <spec>             (feature matrix)
                skipped as spec_not_applicable when the boot log shows none
                of the spec's feature log tags (feature not in this firmware)
  5. golden     check_shot_golden.py --shots <evidence>/shots  (opt-in: --golden)
                compares the captures against goldens/<board>/ page by page
  6. verdict    PASS / FAIL + failure category + evidence paths

Exit codes (deliberately different from flash.py's 2-7 so callers can tell
"the loop said no" from "a helper said no"):

  0  PASS    flash ok (or skipped) + clean boot + spec green, or the spec was
             correctly detected as not applicable to this firmware (warning
             in verdict.json; --strict-spec turns that into a FAIL)
  1  FAIL    firmware/feature problem; category in verdict.json / RESULT line
  2  ENV     precondition problem (no package, no AT port, helper crashed)

Usage:
  python tools/flashtools/flash_cli/vibe.py [pkg.binpkg] [options]

  pkg.binpkg   optional; newest *.binpkg under gccout/ is used when omitted
  --spec PATH  AT spec for step 4 (default: specs/tone_full.json when present)
  --no-spec    skip step 4 (identity-only loop)
  --strict-spec  make "spec does not apply to this firmware" a FAIL
  --no-flash   skip step 2 (re-verify whatever is already on the module)
  --seconds N  boot capture window (default 25)
  --at-port X  override the auto-detected "Lierda At Port"
  --out DIR    evidence directory (default: <repo>/out/vibe-<timestamp>)
  --json       also print the verdict JSON to stdout
  --no-shots   do not decode screen captures out of the boot log
  --golden     also compare the captures against the baseline PNGs (fails on a
               pixel difference; pages without a baseline are skipped)
  --golden-set NAME
               which firmware set to compare against (default: default); one set
               per firmware, because two images both emit a page-00
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

try:
    from shot import parse_block, rows_to_rgb, split_blocks, write_png
except ImportError:  # imported as a package rather than run as a script
    from .shot import parse_block, rows_to_rgb, split_blocks, write_png

HERE = Path(__file__).resolve().parent
# HERE is tools/flashtools/flash_cli, so the repo root is three levels up.
# It used to stop one level short, which put evidence under tools/out and
# made every "repo relative" path in verdict.json point at nothing.
REPO_ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / ".agents" / "tools" / "product"))
import delivery_contract
import evidence as receipts
AT_PORT_DESC = "Lierda At Port"
DEFAULT_SPEC = HERE / "specs" / "tone_full.json"

# boot-log negative assertions: a crash / reboot loop must FAIL the loop
# Phrase-only: the bare word "panic" also appears in the healthy boot-cause
# line `[boot-late] powerup reason=2 ret=0 (wdg=5 panic=7)` (an enum value)
# that every LVGL-linked firmware prints on every boot.
PANIC_PATTERNS = (
    "assert failed", "reboot reason", "fault handler", "exception handler",
    "stack overflow", "watchdog reset", "hardfault", "core dumped",
)
# that diagnostic line, stripped before the crash scan
REASON_LINE = re.compile(r"powerup reason=\d+ ret=\d+ \(wdg=\d+ panic=\d+\)")

FLASH_TIMEOUT_S = 420      # full flash + verify + post-check, with headroom
BOOT_EXTRA_S = 90          # capture_log overhead on top of --seconds
AT_TIMEOUT_S = 240         # spec-driven AT battery
GOLDEN_TIMEOUT_S = 120     # decode + compare a handful of PNGs

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_ENV = 2

# flash.py exit codes (tools/flashtools/flash_cli/flash.py) -> vibe failure categories
FLASH_EXIT_MAP = {
    2: ("flash_param", "package/tool/argument problem (flash.py pre-flight)"),
    3: ("flash_port", "AT port missing/busy or QD port never appeared"),
    4: ("flash_probe", "download-mode probe failed after retries"),
    5: ("flash_burn", "pkg2img / erase / burnbatch / runtmcfg failed"),
    6: ("flash_verify", "integrity / readback / post-boot check failed"),
    7: ("flash_timeout", "watchdog killed a flash sub-process"),
}

# category -> next action (kept beside the map so both stay testable)
NEXT_ACTIONS = {
    "ok": "ship it; attach evidence dir to the change record",
    "flash_param": "check the package path / flash.py pre-flight output",
    "flash_port": "reconnect USB, check no other terminal holds the port",
    "flash_probe": "re-run flash.py alone with --verbose; check cable",
    "flash_burn": "inspect evidence/flash.log around the failed stage",
    "flash_verify": "compare SHA256 / readback log; consider --erase once",
    "flash_timeout": "USB re-enumeration slow; re-run, then check hardware",
    "flash_unknown": "unexpected flash.py exit code; inspect evidence/flash.log "
                     "and the flash.py exit-code table",
    "boot_capture": "port/USB issue; re-run vibe.py --no-flash",
    "boot_panic": "read evidence/boot.log: crash/reboot loop in firmware",
    "feature_at": "read evidence/spec.log; fix the feature, not the tools",
    "golden": "open out/.../shots and the baseline side by side; the diff box "
              "in evidence/golden.log says where it moved",
    "spec_not_applicable": "flash the firmware that contains the feature, "
                           "or pass --spec for the matching feature",
}


def flash_category(rc):
    """Map a flash.py exit code to a vibe (category, detail) pair."""
    return FLASH_EXIT_MAP.get(rc, ("flash_unknown", "flash.py exited %d" % rc))


def spec_applicability(spec_doc, boot_text):
    """Decide whether a feature spec applies to the firmware that produced
    boot_text.

    Returns (status, message):
      "applicable"      spec has feature tags and the boot log shows them
      "not_applicable"  spec has feature tags but none appear in the boot log
      "no_tags"         spec declares no feature tags (identity-style spec):
                        never gated - its failures are real failures
    """
    tags = [t for t in (spec_doc or {}).get("ignore_prefixes", []) if t]
    if not tags:
        return "no_tags", "spec declares no feature tags; not gated"
    hits = sum(boot_text.count(t) for t in tags)
    if hits:
        return "applicable", "feature tags seen in boot log: %s" % ", ".join(tags)
    return ("not_applicable",
            "no %s lines in the boot log - the feature is not in this firmware"
            % "/".join(tags))


def verdict_from_steps(steps):
    """Aggregate step records into (verdict, category, reason)."""
    failed = [s for s in steps if not s["ok"]]
    if not failed:
        return "PASS", "ok", "loop green end to end"
    return "FAIL", failed[0]["category"], failed[0]["detail"]


def result_line(verdict, category, reason, warnings=None):
    """The one-line machine verdict (RESULT line)."""
    line = "RESULT: %s (%s) - %s" % (verdict, category, reason)
    if warnings and verdict == "PASS":
        line += "  [warning: %s]" % warnings[0]
    return line


def _stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def _say(msg=""):
    print(msg, flush=True)


def _err(msg=""):
    """Real, environment-specific values (abs path, COM number) only;
    stdout stays clean so the artifact never leaks this machine's specifics."""
    print(msg, file=sys.stderr, flush=True)


# Evidence may be read by other machines: no drive letters, no COM numbers.
_FIXED_COM = re.compile(r"\bCOM\d+\b", re.IGNORECASE)
_ABS_PATH = re.compile(r"[A-Za-z]:[\\/](?:[^\\/\s]*[\\/])*[^\\/\s]*")


def _rel(p):
    """Repo-relative path for artifacts; outside the repo -> placeholder."""
    try:
        rel = os.path.relpath(str(p), str(REPO_ROOT))
    except ValueError:                      # different drives on Windows
        return "<outside-repo>"
    if rel.startswith(".."):
        return "<outside-repo>"
    return rel.replace("\\", "/")


def _scrub(text):
    """Strip absolute paths and real COM numbers out of evidence text."""
    text = str(text).replace(sys.executable, "python")
    text = _ABS_PATH.sub(lambda m: _rel(m.group(0)), text)
    return _FIXED_COM.sub("COMx", text)
def _find_at_port():
    """Return (port, description) for the Lierda AT port, or (None, None)."""
    try:
        import serial.tools.list_ports as list_ports
    except ImportError:
        _say("ERROR: pyserial not found; run: python -m pip install pyserial")
        sys.exit(EXIT_ENV)
    ports = [port for port in list_ports.comports()
             if AT_PORT_DESC in (port.description or "")]
    if len(ports) > 1:
        raise ValueError("multiple AT ports found; select one explicitly")
    if ports:
        return ports[0].device, ports[0].description
    return None, None


def _device_id(port_name):
    try:
        import serial.tools.list_ports as list_ports
    except ImportError:
        return None
    for port in list_ports.comports():
        if port.device == port_name and port.serial_number:
            return "usb-" + hashlib.sha256(str(port.serial_number).encode("utf-8")).hexdigest()
    return None


@contextlib.contextmanager
def _hardware_lease(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    locked = False
    try:
        if path.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        locked = True
        yield
    finally:
        if locked:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def _cleanup_flash_leftovers():
    """Remove flash.py extraction leftovers so it cannot crash on cleanup.

    flash.py deletes pkg_extract_tmp/ and imagedata.json through Python file
    APIs, which some sandboxes intercept (fail-closed). Removing them through
    the shell first keeps repeated vibe runs working everywhere.
    """
    for name in ("pkg_extract_tmp", "imagedata.json"):
        target = HERE / name
        try:
            target.resolve().relative_to(HERE.resolve())
            if target.is_dir():
                shutil.rmtree(target)
            elif target.is_file():
                target.unlink()
        except (OSError, ValueError):
            pass


def _newest_binpkg():
    """Newest *.binpkg under gccout/ (any project subdirectory)."""
    candidates = sorted(
        (p for p in (REPO_ROOT / "gccout").glob("**/*.binpkg")
         if p.is_file()),
        key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else None


def _run(cmd, timeout, log_path=None):
    """Run a helper, tee output to log_path, never raise on non-zero exit."""
    started = time.time()
    try:
        proc = subprocess.run(cmd, timeout=timeout,
                              stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True,
                              errors="replace")
        out, rc = proc.stdout or "", proc.returncode
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        out += "\n[vibe] TIMEOUT after %ds\n" % timeout
        rc = -1
    except OSError as exc:
        out, rc = "[vibe] cannot run %s: %s\n" % (cmd[0], exc), -2
    if log_path:
        log_path.write_text(_scrub(out), encoding="utf-8")
    return rc, out, time.time() - started


def decode_shots(boot_text, evidence):
    """Turn every SHOT block in the boot log into a PNG beside the verdict.

    A capture is only worth taking if it ends up where the reader already looks,
    so this runs on every boot that contains one and the paths go into
    verdict.json. A broken block is a warning, not a failure: the image is
    evidence, never the verdict.
    """
    if "SHOT v1" not in boot_text:
        return [], []
    shots = []
    warnings = []
    for index, block in enumerate(split_blocks(boot_text)):
        try:
            scale, rows, cols, pixels = parse_block(block)
        except SystemExit as exc:  # shot.py reports a bad block that way
            warnings.append("shot %d: %s" % (index, exc))
            continue
        try:
            rgb = rows_to_rgb(rows, cols, pixels)
        except SystemExit as exc:
            warnings.append("shot %d: %s" % (index, exc))
            continue
        path = evidence / "shots" / ("page-%02d.png" % index)
        write_png(path, cols, rows, rgb)
        shots.append({"index": index, "scale": scale, "rows": rows,
                      "cols": cols, "file": _rel(path),
                      "chars": len(block)})
        _say("shot %d: %dx%d scale=%d -> %s"
             % (index, cols, rows, scale, _rel(path)))
    return shots, warnings


def _scan_boot(text):
    """Classify a boot capture: (clean, findings).

    Boot-cause diagnostics are stripped first, so a healthy
    `powerup reason=2 ret=0 (wdg=5 panic=7)` line never reads as a crash.
    """
    low = REASON_LINE.sub("", text).lower()
    hits = [p for p in PANIC_PATTERNS if p in low]
    return (not hits), hits


def main(argv=None):
    try:
        with _hardware_lease(REPO_ROOT / "out" / "locks" / "vibe-hardware.lock"):
            return _main(argv)
    except (OSError, ValueError) as exc:
        _say("BLOCKED: " + _scrub(str(exc)))
        return EXIT_ENV


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", nargs="?", type=Path)
    parser.add_argument("--spec", type=Path)
    parser.add_argument("--delivery-contract", type=Path)
    parser.add_argument("--artifact-bundle", type=Path)
    parser.add_argument("--run-id")
    parser.add_argument("--device-id")
    parser.add_argument("--seconds", type=float, default=25.0)
    parser.add_argument("--at-port")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--golden-set")
    for flag in ("no-flash", "no-spec", "strict-spec", "json", "no-shots", "golden"):
        parser.add_argument("--" + flag, action="store_true")
    args = parser.parse_args(argv)
    pkg = args.package
    spec = DEFAULT_SPEC if DEFAULT_SPEC.is_file() else None
    opts = vars(args)
    opts["_executions"] = []
    opts["_contract"] = None
    opts["_requested"] = (["at"] if args.spec else []) + (["golden"] if args.golden else [])
    opts["_device_bound"] = False
    opts["run_id"] = args.run_id or "vibe-" + _stamp() + "-" + uuid.uuid4().hex[:8]
    if not receipts.TOKEN.fullmatch(opts["run_id"]):
        _say("ERROR: invalid run id")
        return EXIT_ENV
    if not 0 < args.seconds <= 600:
        _say("ERROR: --seconds must be in (0, 600]")
        return EXIT_ENV
    if args.spec:
        spec = args.spec
    warnings = []
    started_at = datetime.datetime.now()
    evidence = opts["out"] or (REPO_ROOT / "out" / opts["run_id"])
    if args.delivery_contract:
        try:
            evidence = receipts.inside(evidence, REPO_ROOT, False)
            if evidence.exists() and any(evidence.iterdir()):
                raise ValueError("strict evidence directory must be new or empty")
            opts["_contract"] = delivery_contract.load_contract(args.delivery_contract, REPO_ROOT)
        except (ValueError, OSError) as exc:
            _say("BLOCKED: " + _scrub(str(exc)))
            return EXIT_ENV
    evidence.mkdir(parents=True, exist_ok=True)
    steps = []

    def step(name, ok, rc, category, detail):
        steps.append({"name": name, "ok": bool(ok), "exit": rc,
                      "category": category, "detail": detail})
        return ok

    def finish():
        return _finalize(steps, evidence, opts, started_at, pkg, at_port,
                         warnings, shots)

    def invoke(name, command, timeout, log):
        began = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")
        rc, output, elapsed = _run(command, timeout, log)
        opts["_executions"].append({"name": name, "argv": [_scrub(arg) for arg in command],
                                     "started_at": began,
                                     "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds"),
                                     "exit_code": rc, "log": log})
        if opts.get("_device_id") and _device_id(at_port) != opts["_device_id"]:
            opts["_device_bound"] = False
            opts["_identity_failed"] = True
            step("device_identity", False, 2, "environment", "USB identity changed during " + name)
        return rc, output, elapsed

    at_port, shots = None, []
    if args.spec or (opts["_contract"] and not args.no_spec and spec):
        try:
            if args.no_spec:
                raise ValueError("--spec cannot be combined with --no-spec")
            spec_doc = validate_spec(spec)
            opts["_spec_source"] = Path(spec)
            opts["_spec_sha256"] = receipts.digest(spec)
            snapshot = evidence / "spec-input.json"
            snapshot.write_bytes(Path(spec).read_bytes())
            opts["_spec_snapshot"] = snapshot
            spec = snapshot
        except (ValueError, OSError) as exc:
            step("at", False, 2, "input", "invalid requested spec: " + _scrub(str(exc)))
            return finish()
    if args.golden and args.no_shots:
        step("golden", False, 2, "input", "--golden requires capture decoding")
        return finish()
    if args.artifact_bundle:
        try:
            pkg = package_from_bundle(args.artifact_bundle, pkg)
        except (ValueError, OSError) as exc:
            step("precheck", False, 2, "input", "invalid artifact bundle: " + _scrub(str(exc)))
            return finish()
    if opts["_contract"] and pkg is None:
        step("precheck", False, 2, "input", "strict delivery requires a pinned package or bundle")
        return finish()

    _say("=== vibe: hardware-in-the-loop loop (%s) ===" % started_at)
    _say("evidence dir: %s" % evidence)

    # ---- 1. precheck ----------------------------------------------------
    _say("\n--- 1/6 precheck ---")
    if pkg is None:
        pkg = _newest_binpkg()
        if pkg is None:
            _say("ERROR: no .binpkg given and none found under gccout/")
            step("precheck", False, 2, "input", "no package found")
            return finish()
        _say("auto-selected newest artifact: %s" % pkg)
    if not pkg.is_file() or pkg.stat().st_size == 0:
        _say("ERROR: package missing or empty: %s" % pkg)
        step("precheck", False, 2, "input", "package missing or empty")
        return finish()
    opts["_package_sha256"] = receipts.digest(pkg)
    age_h = (time.time() - pkg.stat().st_mtime) / 3600.0
    _say("package: %s (%d B, built %.1f h ago)"
         % (_rel(pkg), pkg.stat().st_size, age_h))
    _err("package (abs): %s" % pkg)
    try:
        at_port, at_desc = ((opts["at_port"], AT_PORT_DESC) if opts["at_port"]
                            else _find_at_port())
    except (SystemExit, ValueError) as exc:
        warnings.append(_scrub(str(exc)))
        at_port, at_desc = None, None
    if not at_port:
        _say('ERROR: no "%s" found; connect the module or pass --at-port'
             % AT_PORT_DESC)
        step("precheck", False, 2, "environment", "AT port missing or pyserial unavailable")
        return finish()
    opts["_device_id"] = _device_id(at_port)
    if opts["_contract"] and not opts["_device_id"]:
        step("precheck", False, 2, "environment", "strict delivery requires a provable USB device identity")
        return finish()
    if args.device_id and args.device_id != opts["_device_id"]:
        step("precheck", False, 2, "environment", "selected device identity does not match")
        return finish()
    _say("AT port: %s (%s)" % ("COMx", at_desc))
    _err("AT port (real): %s (%s)" % (at_port, at_desc))
    _cleanup_flash_leftovers()
    step("precheck", True, 0, "ok", "pkg=%s port=%s" % (_rel(pkg), "COMx"))

    py = sys.executable or "python"

    # ---- 2. flash -------------------------------------------------------
    if opts["no_flash"]:
        _say("\n--- 2/6 flash --- SKIPPED (--no-flash)")
        step("flash", True, 0, "skipped", "--no-flash")
    else:
        _say("\n--- 2/6 flash ---")
        if receipts.digest(pkg) != opts["_package_sha256"]:
            step("flash", False, 2, "input", "package changed before flashing")
            return finish()
        cmd = [py, str(HERE / "flash.py"), str(pkg),
               "--verify", "--post-check"]
        cmd += ["--at-port", at_port]
        rc, out, secs = invoke("flash", cmd, FLASH_TIMEOUT_S, evidence / "flash.log")
        if opts.get("_identity_failed"):
            return finish()
        ok = rc == 0
        if ok:
            category, detail = "ok", "flash+verify+post-check green (%.0fs)" % secs
        else:
            category, detail = flash_category(rc)
            detail += " (%.0fs); raw: evidence/flash.log" % secs
        step("flash", ok, rc, category, detail)
        opts["_device_bound"] = ok and receipts.digest(pkg) == opts["_package_sha256"]
        if opts["_device_id"] and _device_id(at_port) != opts["_device_id"]:
            opts["_device_bound"] = False
            step("device_identity", False, 2, "environment", "USB identity changed during flash")
            return finish()
        _say("flash exit=%d %.0fs -> %s" % (rc, secs, category))
        if not ok:
            return finish()

    # ---- 3. boot capture -------------------------------------------------
    _say("\n--- 3/6 boot capture (%ds) ---" % opts["seconds"])
    cmd = [py, str(HERE / "capture_log.py"), "--reset",
           "--seconds", str(opts["seconds"])]
    cmd += ["--port", at_port]
    boot_log = evidence / "boot.log"
    rc, out, secs = invoke("boot", cmd, opts["seconds"] + BOOT_EXTRA_S, boot_log)
    if opts.get("_identity_failed"):
        return finish()
    boot_log.write_text(_scrub(out), encoding="utf-8")
    if rc != 0:
        step("boot", False, rc, "environment" if opts["_contract"] else "boot_capture",
             "capture_log.py exited %d (env: port/USB); raw: evidence/boot.log"
             % rc)
        _say("capture_log exit=%d -> boot_capture" % rc)
        return finish()
    if not out.strip():
        step("boot", False, 2, "environment", "boot capture was empty")
        return finish()
    clean, hits = _scan_boot(out)
    detail = ("%d bytes captured, no panic markers" % len(out) if clean
              else "panic/reboot markers: %s" % ", ".join(hits))
    shots = []
    if opts["no_shots"]:
        _say("shots: skipped (--no-shots)")
    else:
        shots, shot_warnings = decode_shots(out, evidence)
        warnings.extend(shot_warnings)
        if shots:
            detail += "; %d capture(s) in %s" % (len(shots), _rel(evidence / "shots"))
    step("boot", clean, 0, "ok" if clean else "boot_panic", detail)
    _say("boot: %s (%s)" % ("clean" if clean else "PANIC", detail))
    if not clean:
        return finish()

    # ---- 4. AT feature battery ------------------------------------------
    if opts["no_spec"] or spec is None:
        _say("\n--- 4/6 AT battery --- SKIPPED (--no-spec)")
        step("at", True, 0, "skipped", "--no-spec")
    elif not Path(spec).is_file():
        _say("\n--- 4/6 AT battery --- SKIPPED (spec not found: %s)" % spec)
        step("at", True, 0, "skipped", "spec not found: %s" % spec)
    else:
        # Applicability gate: a feature spec (e.g. the tone battery) only
        # makes sense when this firmware actually contains the feature. The
        # spec's own log tags (ignore_prefixes) are the cheapest reliable
        # signal - if the boot log shows none of them, running the battery
        # would produce a misleading FAIL ("command returns ERROR") for what
        # is really a spec/firmware mismatch.
        try:
            spec_doc = validate_spec(spec)
            if opts.get("_spec_source") and (receipts.digest(opts["_spec_source"]) != opts["_spec_sha256"]
                                             or receipts.digest(spec) != opts["_spec_sha256"]):
                raise ValueError("requested spec changed during execution")
        except (OSError, ValueError) as exc:
            if opts["_contract"]:
                step("at", False, 2, "input", "spec invalidated: " + _scrub(str(exc)))
                return finish()
            spec_doc = {}
            warnings.append("cannot read spec %s: %s" % (spec, exc))
        status, msg = spec_applicability(spec_doc, out)
        if status == "not_applicable":
            full = ("spec %s not applicable: %s; pass --spec for the "
                    "matching feature or --no-spec" % (spec, msg))
            warnings.append(full)
            _say("\n--- 4/6 AT battery --- SKIPPED (spec_not_applicable)")
            _say(full)
            step("at", not opts["strict_spec"], 0, "spec_not_applicable",
                 full + (" [--strict-spec]" if opts["strict_spec"] else ""))
            if opts["strict_spec"] or opts["_contract"]:
                if opts["_contract"]:
                    steps[-1].update(ok=False, category="applicability", exit=2)
                return finish()
        else:
            _say("\n--- 4/6 AT battery (%s) ---" % spec)
            cmd = [py, str(HERE / "at_check.py"), "--spec", str(spec)]
            cmd += ["--port", at_port]
            rc, out, secs = invoke("at", cmd, AT_TIMEOUT_S, evidence / "spec.log")
            if opts.get("_identity_failed"):
                return finish()
            fails = [ln.strip() for ln in out.splitlines()
                     if "FAIL" in ln or "ERROR" in ln]
            ok = rc == 0
            detail = ("all checks green (%.0fs)" % secs if ok
                      else "at_check exit=%d: %s; raw: evidence/spec.log"
                           % (rc, "; ".join(fails[:3]) or "see log"))
            step("at", ok, rc, "ok" if ok else "environment" if rc == 2 and opts["_contract"] else "feature_at", detail)
            _say("at exit=%d %.0fs -> %s" % (rc, secs,
                                             "ok" if ok else "feature_at"))
            if not ok:
                return finish()

    # ---- 5. golden images ------------------------------------------------
    if not opts["golden"]:
        pass
    elif not shots:
        step("golden", not bool(opts["_contract"]), 0,
             "coverage" if opts["_contract"] else "skipped", "no captures in the boot log")
        _say("\n--- 5/6 golden --- SKIPPED (no captures)")
    else:
        _say("\n--- 5/6 golden ---")
        cmd = [py, str(HERE / "check_shot_golden.py"),
               "--shots", str(evidence / "shots")]
        if opts["golden_set"]:
            cmd += ["--set", opts["golden_set"]]
        rc, out, secs = invoke("golden", cmd, GOLDEN_TIMEOUT_S, evidence / "golden.log")
        if opts.get("_identity_failed"):
            return finish()
        ok = rc == 0
        if opts["_contract"]:
            coverage = re.search(r"GOLDEN PASS \((\d+) compared, (\d+) skipped\)", out)
            ok = ok and coverage is not None and int(coverage[1]) > 0 and int(coverage[2]) == 0
        summary = [ln.strip() for ln in out.splitlines()
                   if ln.startswith("GOLDEN ")]
        detail = (summary[-1] if summary
                  else "check_shot_golden exit=%d" % rc)
        step("golden", ok, rc, "ok" if ok else "environment" if rc == 2 and opts["_contract"] else "golden",
             detail + "; raw: evidence/golden.log")
        _say("golden exit=%d -> %s" % (rc, detail))
        if not ok:
            return finish()

    # ---- 6. verdict ------------------------------------------------------
    return finish()


def validate_spec(path):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("checks"), list) or not document["checks"]:
        raise ValueError("spec needs a nonempty checks list")
    for check in document["checks"]:
        if not isinstance(check, dict) or not isinstance(check.get("command"), str) or not check["command"]:
            raise ValueError("spec check needs a command")
        positive, negative = check.get("expect", []), check.get("expect_none", [])
        if not isinstance(positive, list) or not isinstance(negative, list):
            raise ValueError("spec assertions must be lists")
        assertions = positive + negative
        if not assertions or any(not isinstance(value, str) or not value for value in assertions):
            raise ValueError("spec check needs nonempty assertions")
    tags = document.get("ignore_prefixes", [])
    if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        raise ValueError("invalid spec feature tags")
    return document


def package_from_bundle(path, package=None):
    sys.path.insert(0, str(REPO_ROOT / ".agents" / "tools" / "build"))
    import artifact_bundle
    bundle = artifact_bundle.verify_bundle(path, root=REPO_ROOT)
    if not (bundle.get("verified") and bundle.get("identity_known") and bundle.get("integrity_ok")):
        raise ValueError("bundle provenance is incomplete or invalid")
    selected = REPO_ROOT / bundle["firmware"]["path"]
    if package is not None and receipts.digest(package) != receipts.digest(selected):
        raise ValueError("explicit package does not match the artifact bundle")
    return selected


def _finalize(steps, evidence, opts, started_at, pkg, at_port, warnings,
              shots=None):
    """Write verdict.json and print the one-line machine verdict."""
    verdict, category, reason = verdict_from_steps(steps)
    contract = opts.get("_contract")
    records = []
    coverage = None
    exit_code = EXIT_PASS if verdict == "PASS" else EXIT_FAIL
    failures = [step for step in steps if not step["ok"]]
    if failures and (failures[0]["category"] in {"input", "environment", "applicability"}
                     or failures[0].get("exit", 0) < 0):
        exit_code = EXIT_ENV
    if contract:
        invalidated = []
        if opts.get("_device_id") and _device_id(at_port) != opts["_device_id"]:
            invalidated.append("device identity changed before evidence publication")
        for key in ("_spec_source", "_spec_snapshot"):
            if opts.get(key) and (not opts[key].is_file() or receipts.digest(opts[key]) != opts["_spec_sha256"]):
                invalidated.append("spec changed before evidence publication")
        if opts.get("_package_sha256") and (not pkg.is_file() or receipts.digest(pkg) != opts["_package_sha256"]):
            invalidated.append("package changed during execution")
        by_name = {step["name"]: step for step in steps}
        for execution in opts.get("_executions", []):
            name = execution["name"]
            step = by_name.get(name, {"ok": False, "category": "environment"})
            status = "PASS" if step["ok"] else "FAIL"
            if step["category"] in {"input", "environment", "applicability"} or execution["exit_code"] < 0:
                status = "BLOCKED"
            record = {"schema": receipts.SCHEMA, "id": name,
                      "executor": "vibe.py", "run_id": opts["run_id"],
                      "kind": "visual" if name == "golden" else "device",
                      "check": name, "status": status,
                      "intent_sha256": contract["intent"]["sha256"],
                      "acceptance_ids": [item["acceptance_id"] for item in
                                         delivery_contract.requirements_for(contract, name, opts["_requested"])],
                      "exit_code": execution["exit_code"], "argv": execution["argv"],
                      "started_at": execution["started_at"], "finished_at": execution["finished_at"],
                      "package_sha256": opts.get("_package_sha256"),
                      "device_binding": "flash_verified_this_run" if opts.get("_device_bound") else "unknown",
                      "device_id": opts.get("_device_id"),
                      "artifacts": [receipts.artifact(execution["log"], REPO_ROOT)]}
            if name == "at" and opts.get("_spec_snapshot") and not invalidated:
                record["spec_sha256"] = opts["_spec_sha256"]
                record["artifacts"].extend([receipts.artifact(opts[key], REPO_ROOT, "spec-input")
                                            for key in ("_spec_source", "_spec_snapshot")])
            if invalidated:
                record.update(status="BLOCKED", device_binding="unknown", invalidated_reason="; ".join(invalidated))
            records.append(record)
        try:
            coverage = delivery_contract.evaluate(contract, records, opts["run_id"],
                                                   REPO_ROOT, opts["_requested"])
            if not coverage["complete"]:
                exit_code = max(exit_code, coverage["exit_code"])
                verdict, category, reason = "FAIL", "coverage", ", ".join(coverage["gaps"])
        except (ValueError, OSError) as exc:
            exit_code = EXIT_ENV
            verdict, category, reason = "FAIL", "input", _scrub(str(exc))
        if invalidated:
            exit_code = EXIT_ENV
            verdict, category, reason = "FAIL", "input", "; ".join(invalidated)
        if coverage and exit_code != 0:
            coverage["complete"] = False
            coverage["exit_code"] = max(exit_code, coverage["exit_code"])
    next_action = NEXT_ACTIONS.get(category, "inspect the evidence dir")
    doc = {
        "tool": "vibe.py",
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "package": _rel(pkg) if pkg else None,
        "at_port": "COMx" if at_port else None,
        "verdict": verdict,
        "category": category,
        "reason": _scrub(reason),
        "warnings": [_scrub(warning) for warning in warnings],
        "next_action": next_action,
        "evidence_dir": _rel(evidence),
        "steps": [dict(s, detail=_scrub(s.get("detail", ""))) for s in steps],
        # Repo-relative so the artifact stays portable; empty when the firmware
        # has no capture support, which is the normal case for other demos.
        "shots": shots or [],
        "run_id": opts.get("run_id"),
        "intent_sha256": contract["intent"]["sha256"] if contract else None,
        "package_sha256": opts.get("_package_sha256"),
        "records": records,
        "coverage": coverage,
        "delivery_complete": bool(coverage and coverage["complete"] and exit_code == 0),
        "coverage_gaps": coverage["gaps"] if coverage else [step["name"] for step in steps
                          if step["category"] in {"skipped", "spec_not_applicable"}],
        "failure_class": ("infra_error" if any(step.get("exit", 0) < 0 for step in steps)
                          else "env_error" if exit_code == 2 else "test_fail" if exit_code else None),
        "exit_code": exit_code,
    }
    (evidence / "verdict.json").write_text(
        json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    line = result_line(verdict, category, reason, warnings)
    _say("\n" + line)
    _say("next: %s" % next_action)
    _say("evidence: %s" % _rel(evidence))
    _err("evidence (abs): %s" % evidence)
    if at_port:
        _err("AT port (real): %s" % at_port)
    if opts["json"]:
        _say("\n" + json.dumps(doc, indent=2, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
