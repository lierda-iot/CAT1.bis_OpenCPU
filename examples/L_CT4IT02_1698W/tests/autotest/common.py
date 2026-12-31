#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared helpers for the L_CT4IT02_1698W autotest line.

Layout: this file lives at
    <repo>/examples/L_CT4IT02_1698W/tests/autotest/common.py
so PROJECT_DIR is the example project and REPO_ROOT is the repository root.

The hardware-free layers (L0 contract, L1 host unit tests, L2 artifact
self-checks) use the standard library only. pyserial is imported lazily
inside the serial helpers so a missing pyserial only affects the
hardware-in-the-loop layer (L3, roadmap phase P3).

Runtime output is ASCII on purpose: the closed-loop tooling in
tools/flashtools prints English tags, and ASCII survives every Windows
console codepage. Reports are written as UTF-8 explicitly.
"""

import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from shutil import which

AUTOTEST_DIR = Path(__file__).resolve().parent
TESTS_DIR = AUTOTEST_DIR.parent                 # examples/L_CT4IT02_1698W/tests
PROJECT_DIR = TESTS_DIR.parent                  # examples/L_CT4IT02_1698W
REPO_ROOT = PROJECT_DIR.parents[1]              # repository root
FLASHTOOLS_DIR = REPO_ROOT / "tools" / "flashtools"
#: The self-written helpers (capture_log.py, flash.py, ...)
#: live one level below the vendor drop: tools/flashtools/flash_cli/. Keeping
#: this separate from FLASHTOOLS_DIR is what the L3 cases got wrong once the
#: helpers moved here - they resolved .../flashtools/capture_log.py, which does
#: not exist, so python exited 2 before the helper ran (0 bytes captured).
FLASH_CLI_DIR = FLASHTOOLS_DIR / "flash_cli"
GCCOUT_DIR = REPO_ROOT / "gccout" / "L_CT4IT02_1698W"

# Build artifacts. V02 is the project default; an old V01 bench can set
# LSDK_AUTOTEST_MODEM=NT26F9D0 while its identity goldens remain V01.
ARTIFACT_MODEM = os.environ.get("LSDK_AUTOTEST_MODEM", "NT26F8D0")
BIN_NAME = "L_CT4IT02_1698W_%s.bin" % ARTIFACT_MODEM
MAP_NAME = "L_CT4IT02_1698W_%s.map" % ARTIFACT_MODEM
PKG_NAME = "L_CT4IT02_1698W_%s_01.binpkg" % ARTIFACT_MODEM
PKG_BASELINE_BYTES = 2471080
PKG_SIZE_TOLERANCE = 0.05
ELF_DEC_BASELINE = 60996          # text+data+bss from the measured link report
ELF_DEC_WARN_GROWTH = 0.10

# Port model: always match the port description, never a hard-coded COM number
# (closed-loop report section 10). The vendor spelling "QDLoade" is intentional:
# sprdvcom.inf declares it for USB\VID_17D1&PID_0001 (read 2026-11-18), and a
# hand-"corrected" "QDLoader" matches nothing on that driver. Keep in sync with
# tools/flashtools/flash_cli/qdport.py, which accepts the corrected spelling as
# an alias so a driver that fixes the typo cannot stall a burn.
AT_PORT_DESC = "Lierda At Port"
LOG_PORT_DESC = "Lierda Log Port"
QDL_PORT_DESC = "Lierda QDLoade Port"
QDL_PORT_DESC_ALT = "Lierda QDLoader Port"
QDL_PORT_DESCS = (QDL_PORT_DESC, QDL_PORT_DESC_ALT)

# Result vocabulary. warn/skip never fail the run by themselves; fail exits 3,
# error (environment/operation) exits 2, infra_error (harness/script defect)
# also exits 3 but carries a distinct failure_class (see run_autotest.py).
PASS = "pass"
FAIL = "fail"
WARN = "warn"
SKIP = "skip"
ERROR = "error"                # environment/operation problem (exit 2)
INFRA_ERROR = "infra_error"    # harness/script defect (exit 3)

RESULTS = (PASS, FAIL, WARN, SKIP, ERROR, INFRA_ERROR)

# failure_class per result, carried in report.json cases (plan 6.4 /
# 优化计划 A2/A3). Distinct from `result`: result decides the exit code,
# failure_class decides the attribution.
FAILURE_CLASS = {
    PASS: "none",
    FAIL: "test_fail",
    WARN: "none",
    SKIP: "none",
    ERROR: "env_error",
    INFRA_ERROR: "infra_error",
}


def failure_class(result):
    """Map a case result to its failure class (unknown -> infra_error)."""
    return FAILURE_CLASS.get(result, "infra_error")


def function_body(source, signature):
    """Return the body (between braces) of the C function starting at
    `signature`. Brace-depth matching (the usual shape of a contract test).
    Raises ValueError when
    the signature or a matching closing brace is not found.

    Golden-sample contract assertions use this to inspect only the function
    body, not unrelated text elsewhere in the file."""
    start = source.index(signature)
    brace = source.index("{", start)
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[brace + 1:i]
    raise ValueError("unclosed function body for %r" % signature)


def load_golden():
    """Load golden.json (Golden samples + provenance, 优化计划 B3).

    Returns a dict. Missing/corrupt file raises; callers treat that as an
    infra_error via run_case."""
    path = AUTOTEST_DIR / "golden.json"
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass
class Case:
    """One test case: stable id, layer tag, and fn(ctx) -> (result, detail)."""
    id: str
    layer: str
    fn: object


@dataclass
class CaseResult:
    id: str
    layer: str
    result: str
    duration_ms: int
    detail: str = ""
    steps: list = None


@dataclass
class Step:
    """One recorded action inside a case (evidence trail).

    The orchestrator renders these into process-log.md as an
    expect-vs-actual step table, so keep `actual` verbatim (may be
    multi-line raw serial text).
    """
    name: str
    action: str
    expect: str
    actual: str
    ok: bool


def record(ctx, case_id, name, action, expect, actual, ok):
    """Record one step for a case into ctx.evidence (any layer, 第四批 Q1).

    Layers without their own Step list use this to build a structured
    expect-vs-actual trail just like the L3 cases already do."""
    steps = ctx.evidence.setdefault(case_id, [])
    steps.append(Step(name, action, expect, actual, bool(ok)))
    return steps


def run_case(case, ctx):
    """Run one case, timing it and turning harness crashes into infra errors.

    A case may return either (result, detail) or (result, detail, steps);
    with the two-value form the steps are read from ctx.evidence[case.id].
    A broken harness/script is a defect (failure_class=infra_error, exit 3),
    not an environment problem (exit 2) — plan 7.3 / 优化计划 A3."""
    started = time.time()
    steps = None
    try:
        ret = case.fn(ctx)
        if isinstance(ret, tuple) and len(ret) == 3:
            result, detail, steps = ret
        else:
            result, detail = ret
    except Exception as exc:  # a broken harness is not a firmware regression
        result, detail = INFRA_ERROR, "harness exception: %r" % (exc,)
    duration_ms = int((time.time() - started) * 1000)
    if result not in RESULTS:
        result, detail = INFRA_ERROR, "case returned unknown result %r" % (result,)
    if not isinstance(detail, str):
        detail = repr(detail)
    if steps is None:
        steps = ctx.evidence.get(case.id, []) if ctx else []
    return CaseResult(case.id, case.layer, result, duration_ms, detail, steps)


def _decode_output(raw):
    """Decode a child's merged output without ever raising.

    The children of this harness do not share one encoding: the AI-asset
    validators print UTF-8 Chinese, while the bundled cygwin/make toolchain
    emits GBK. `universal_newlines=True` decodes with the *locale* codec, so a
    host with PYTHONIOENCODING=utf-8 (or any child that switches its own
    stdout) killed the reader thread with
    `UnicodeDecodeError: 'gbk' codec can't decode byte 0x80` and lost the
    output entirely (measured 2026-11-02; the case still passed, but its
    evidence text was gone). Try the two encodings this repo emits, then fall
    back to a lossy decode - a mangled character beats a missing line.
    """
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def run_cmd(cmd, cwd=None, timeout=600, env=None):
    """Run a subprocess, capture merged output as text (decode-safe)."""
    proc = subprocess.run(
        [str(c) for c in cmd],
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    if proc.stdout is not None:
        proc.stdout = _decode_output(proc.stdout)
    return proc


def run_cmd_raw(cmd, timeout=600):
    """Run a subprocess, capture merged stdout/stderr as raw bytes.

    Bytes on purpose: the L3 helpers emit non-UTF-8-safe tool output, and the
    callers decode with errors=replace. Single shared implementation (B1)."""
    return subprocess.run([str(c) for c in cmd],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout)


def msys_path(path):
    """Normalize a path for the bundled cygwin/msys make.

    The bundled tools/msys64 make accepts Windows-style paths with forward
    slashes (`<盘符>:/...` maps to `/cygdrive/<盘符>/...` internally); the
    `/<盘符>/...` short form does NOT work on this bundle, so keep the drive
    letter.
    """
    return str(path).replace("\\", "/")


# ---------------------------------------------------------------------------
# Serial helpers (reserved for L3 hardware-in-the-loop, roadmap P3).
# pyserial is imported lazily so L0/L1/L2 never depend on it.
# ---------------------------------------------------------------------------

def find_port(description):
    """Return the device name of the first port whose description contains
    `description`, or None when no port matches. Raises RuntimeError when
    pyserial is not installed."""
    import serial.tools.list_ports as list_ports  # lazy: L3 only
    for port in list_ports.comports():
        if description in (port.description or ""):
            return port.device
    return None


def is_qdl_description(description):
    """True when a description names the download port (either spelling)."""
    text = description or ""
    return any(name in text for name in QDL_PORT_DESCS)


def at_command(port, command, baud=115200, timeout=5.0):
    """Send one AT command on `port` and return the reply as text.

    Reading stops at the first standalone OK/ERROR terminator line or the
    timeout, whichever comes first. Mirrors capture_log.py --at behaviour.
    """
    import serial  # lazy: L3 only

    terminators = ("OK", "ERROR")
    with serial.Serial(port, baud, timeout=0.2) as ser:
        ser.reset_input_buffer()
        ser.write((command + "\r\n").encode("ascii"))
        deadline = time.time() + timeout
        chunks = []
        while time.time() < deadline:
            data = ser.read(4096)
            if data:
                chunks.append(data.decode("utf-8", errors="replace"))
                lines = [ln.strip() for ln in "".join(chunks).splitlines() if ln.strip()]
                if lines and lines[-1] in terminators:
                    break
        return "".join(chunks)


def read_reply(ser, timeout=5.0, grace=0.3):
    """Read an open serial port until a standalone OK/ERROR terminator, then
    keep reading for a short grace period.

    The grace period matters: the app's confirmation log line (e.g.
    "[tone-1khz] AT volume set=30") arrives interleaved with the AT reply,
    sometimes before the OK terminator, so stopping exactly at the terminator
    would lose it. Returns raw text (assertions use substring checks).

    Single shared implementation used by the L3 cases (B1)."""
    chunks = []
    deadline = time.time() + timeout
    stop_at = None
    while time.time() < deadline:
        data = ser.read(4096)
        if data:
            chunks.append(data.decode("utf-8", errors="replace"))
            lines = [ln.strip() for ln in "".join(chunks).splitlines() if ln.strip()]
            if stop_at is None and any(ln in ("OK", "ERROR") for ln in lines):
                stop_at = time.time() + grace
        if stop_at is not None and time.time() >= stop_at:
            break
    return "".join(chunks)
