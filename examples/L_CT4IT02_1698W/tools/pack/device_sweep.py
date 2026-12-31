#!/usr/bin/env python3
"""Closed loop for every packaged artefact: flash it, boot it, judge the boot.

The packaging report could only claim "built + byte identity" for most artefacts.
This driver is what turns that into device evidence: for each row it flashes the
binpkg the app center will ship, resets the module, captures the boot log, and
records what the firmware said.

Judgement per artefact (all recorded, nothing inferred):
  * post-check   - flash.py --verify --post-check re-reads the module identity;
  * panic        - panic/reboot markers, minus the two known non-events: the
                   historical PREV_BOOT_REASON record and the powerup legend
                   "(wdg=5 panic=7)";
  * first frame  - the panel-only builds print "first frame ms="; headless demos
                   (gnss, battery, kv, button, fota, extflash) legitimately do not;
  * mode         - BOOT_STAGE ... mode=app|demo, cross-checked against the row kind.

Ports are never named: flash.py and capture_log.py both take the description
"Lierda At Port", which is the repo rule.

Usage:
    python examples/L_CT4IT02_1698W/tools/pack/device_sweep.py --pending
    python examples/L_CT4IT02_1698W/tools/pack/device_sweep.py --ids app.baji,demo.audio_meter
    python examples/L_CT4IT02_1698W/tools/pack/device_sweep.py --report

Exit codes:
    0  every swept artefact booted, no panic, post-check passed
    1  at least one artefact failed one of the checks
    3  the board's AT port was not enumerated (nothing was burned past that point)
    2  bad arguments / missing tooling
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = PROJECT_DIR.parents[1]
FLASH_CLI = REPO_ROOT / "tools" / "flashtools" / "flash_cli"
PACKAGES = PROJECT_DIR / "artifacts" / "packages"
SWEEP_PATH = PACKAGES / "device-sweep.json"
BOOTLOG_DIR = PACKAGES / "bootlogs"
MATRIX_PATH = Path(__file__).resolve().parent / "matrix.json"
MANIFEST_PATH = PACKAGES / "manifest.json"

PANIC_PATTERNS = ("panic", "assert failed", "reboot reason", "fault handler",
                  "exception", "stack overflow", "watchdog")
PANIC_EXEMPT = ("prev_boot_reason", "wdg=", "panic=7)")
FIRST_FRAME_RE = re.compile(r"first frame ms=(\d+)")
MODE_RE = re.compile(r"BOOT_STAGE[^\n]*mode=(app|demo)")
#: Lines that come from the touch controller or the bootloader, i.e. not the app.
# Only bootloader/touch-controller chatter. [gnss-cc1161w] is NOT noise: the GNSS
# demo's own output carries that tag (the driver is what prints), and filtering it
# scored a working gnss build as "no firmware output".
DRIVER_NOISE = ("ctp_bl_", "bl_get_", "bl_update_", "bl_auto_", "BL6178", "[TP]")


def load_json(path: Path, default):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def run(cmd: list[str], timeout: int) -> tuple[int, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace")
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "timeout after %ds" % timeout


def at_port_present() -> bool:
    """Is the board's AT port enumerated right now?

    AT+SCRSHOT has wedged the USB CDC endpoints twice (2026-12-05 and 2026-12-06): the
    image burns, then the port never comes back until someone replugs. Without this
    check a batch run keeps flashing into a dead port and reports 35 confusing
    failures instead of one actionable one.
    """
    code, out = run([sys.executable, str(FLASH_CLI / "list_ports.py")], timeout=60)
    return code == 0 and "Lierda At Port" in out


def panic_hits(text: str) -> list[str]:
    hits = []
    for line in text.lower().splitlines():
        if any(exempt in line for exempt in PANIC_EXEMPT):
            continue
        for pattern in PANIC_PATTERNS:
            if pattern in line and pattern not in hits:
                hits.append(pattern)
    return hits


def firmware_lines(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(noise in stripped for noise in DRIVER_NOISE):
            continue
        out.append(stripped)
    return out


def sweep_one(row: dict, entry: dict, seconds: int) -> dict:
    pkg = PACKAGES / entry["file"]
    result = {"id": row["id"], "kind": row["kind"], "file": entry["file"],
              "sweptAt": time.strftime("%Y-%m-%d %H:%M:%S")}
    if not pkg.is_file():
        result.update(ok=False, postCheck=False, panic=["missing package"])
        return result

    code, out = run([sys.executable, str(FLASH_CLI / "flash.py"), str(pkg),
                     "--verify", "--post-check"], timeout=300)
    result["postCheck"] = code == 0 and "post-check passed" in out
    if not result["postCheck"]:
        result["ok"] = False
        result["flashTail"] = "\n".join(out.strip().splitlines()[-3:])
        return result

    BOOTLOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = BOOTLOG_DIR / (entry["file"].replace(".binpkg", ".log"))
    # A re-enumerating USB CDC endpoint sometimes yields an empty file; one retry
    # is enough in practice (measured on demo.location_headless).
    text = ""
    for attempt in range(2):
        run([sys.executable, str(FLASH_CLI / "capture_log.py"), "--reset",
             "--seconds", str(seconds), "--out", str(log_path)], timeout=seconds + 120)
        if log_path.is_file():
            text = log_path.read_text(encoding="utf-8", errors="replace")
        if text.strip():
            break
        result["captureRetries"] = attempt + 1

    if not text.strip():
        # post-check passed, i.e. the AT layer is alive, but the firmware printed
        # nothing at all: not a panic and not a boot, so it stays unjudged rather
        # than counted as a pass.
        result.update(ok=False, silent=True, panic=[], firmwareLines=0,
                      sample=[], bootLog=str(log_path.relative_to(PROJECT_DIR)))
        return result

    hits = panic_hits(text)
    first = FIRST_FRAME_RE.search(text)
    mode = MODE_RE.search(text)
    fw_lines = firmware_lines(text)
    result.update(
        panic=hits,
        firstFrameMs=int(first.group(1)) if first else None,
        mode=mode.group(1) if mode else None,
        firmwareLines=len(fw_lines),
        sample=fw_lines[:4],
        bootLog=str(log_path.relative_to(PROJECT_DIR)),
    )
    # A row's kind must match what the firmware reported when it says so at all.
    mode_mismatch = (result["mode"] is not None and result["mode"] != row["kind"])
    result["ok"] = not hits and not mode_mismatch and len(fw_lines) >= 1
    if mode_mismatch:
        result["panic"] = hits + ["mode %s but the row is %s" % (result["mode"], row["kind"])]
    return result


def cmd_report() -> int:
    sweep = load_json(SWEEP_PATH, {"schema": "lsdk-device-sweep/1", "results": []})
    results = {r["id"]: r for r in sweep.get("results", [])}
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    print("%-24s %-6s %-8s %-8s %s" % ("id", "kind", "post", "boot", "detail"))
    for row in sorted(matrix["artifacts"], key=lambda r: (r["kind"], r["id"])):
        res = results.get(row["id"])
        if not res:
            print("%-24s %-6s %-8s %-8s %s" % (row["id"], row["kind"], "-", "pending", ""))
            continue
        detail = "panic=%s" % ",".join(res.get("panic") or []) if res.get("panic") else (
            "first=%sms mode=%s lines=%s" % (res.get("firstFrameMs"), res.get("mode"),
                                             res.get("firmwareLines")))
        print("%-24s %-6s %-8s %-8s %s" % (
            row["id"], row["kind"], "pass" if res.get("postCheck") else "FAIL",
            "pass" if res.get("ok") else "FAIL", detail))
    swept = len(results)
    ok = sum(1 for r in results.values() if r.get("ok"))
    print("\n%d/%d swept, %d ok" % (swept, len(matrix["artifacts"]), ok))
    return 0 if ok == swept else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ids", help="comma-separated matrix ids")
    parser.add_argument("--all", action="store_true", help="every row")
    parser.add_argument("--pending", action="store_true", help="rows without a passing sweep")
    parser.add_argument("--report", action="store_true", help="print the sweep table")
    parser.add_argument("--seconds", type=int, default=20, help="boot capture window")
    parser.add_argument("--no-preflight", action="store_true",
                        help="skip the AT-port check (only when you know the port model differs)")
    args = parser.parse_args(argv[1:])

    if args.report:
        return cmd_report()

    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    manifest = load_json(MANIFEST_PATH, {"artifacts": []})
    entries = {e["id"]: e for e in manifest.get("artifacts", [])}
    sweep = load_json(SWEEP_PATH, {"schema": "lsdk-device-sweep/1", "results": []})
    done = {r["id"] for r in sweep["results"] if r.get("ok")}

    if args.ids:
        wanted = [i.strip() for i in args.ids.split(",") if i.strip()]
    elif args.all:
        wanted = [r["id"] for r in matrix["artifacts"]]
    elif args.pending:
        wanted = [r["id"] for r in matrix["artifacts"] if r["id"] not in done]
    else:
        parser.error("give --ids, --all, --pending or --report")
        return 2

    unknown = [i for i in wanted if i not in entries]
    if unknown:
        print("[sweep] not collected yet: %s" % ", ".join(unknown), file=sys.stderr)
        return 2

    if not args.no_preflight and not at_port_present():
        print("[sweep] the board's AT port (Lierda At Port) is not enumerated.",
              file=sys.stderr)
        print("[sweep] replug the USB cable, then re-run --pending; nothing was burned.",
              file=sys.stderr)
        return 3

    failures = 0
    port_lost = False
    for ident in wanted:
        if not args.no_preflight and not at_port_present():
            print("[sweep] AT port disappeared before %s - stopping the batch. "
                  "Replug, then --pending." % ident, file=sys.stderr)
            port_lost = True
            break
        row = next(r for r in matrix["artifacts"] if r["id"] == ident)
        result = sweep_one(row, entries[ident], args.seconds)
        sweep["results"] = [r for r in sweep["results"] if r["id"] != ident] + [result]
        sweep["sweptAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
        SWEEP_PATH.write_text(json.dumps(sweep, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
        failures += 0 if result.get("ok") else 1
        print("[sweep] %-24s %s  first=%-6s mode=%-4s lines=%s" % (
            ident, "ok  " if result.get("ok") else "FAIL",
            result.get("firstFrameMs"), result.get("mode"), result.get("firmwareLines")),
            flush=True)
        if not result.get("ok"):
            print("         %s" % (result.get("panic") or result.get("flashTail")), flush=True)
    print("[sweep] %d swept, %d failed" % (len(wanted), failures))
    if port_lost:
        return 3
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
