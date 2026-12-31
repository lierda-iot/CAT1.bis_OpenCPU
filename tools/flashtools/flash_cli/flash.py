#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
flash.py - unified burn entry for Lierda OpenCPU modules (EC718 family).

The supported repository CLI combines the validated pkg2img-before-download
sequence (full 5/5 in 34 s, app 3/3 in 37 s on L_CT4IT02_1698W / NT26F9D0 /
F9D_A) with the surrounding robustness of download.py (filtered live output,
watchdog, config handling, app/full flows),

plus the phase-1 optimizations that do not need hardware re-validation of the
burn sequence itself:

  O3  imglist is derived from imagedata.json (imageinfo[].type) instead of
      "count files in pkg_extract_tmp" (download.py) or a hardcoded list.
      VIRTUALIMG entries (e.g. the old-tool poison
      marker) are skipped. App-only burns the PKGFLXAPP image by its derived
      pkgflx index; --app-method bindtype switches to
      `burnbatch --spec_pkgflx_method 1 --imglist pkgflxapp` (pending one
      hardware confirmation, see plan O3).
  O5  on any sub-command failure the full tool log is pointed at
      (FlashToolCLI_V*/logging_output.log, last 30 lines) and the unfiltered
      tail of the failed command is printed; --verbose shows everything live.
  O6  probe failures automatically re-enter download mode and retry
      (--retry N, default 2), with cause classification
      (download window 0x99 / ROM version mismatch / tool-internal).
  O7  per-sub-command no-output watchdog (pkg2img 180 s, probe/runtmcfg/
      sysreset 60 s, flasherase/burnbatch 180 s) plus a heartbeat every 15 s
      of silence, so a stuck tool is killed loudly instead of being killed
      silently (download.py 90 s flat).
  O8  the AT command that enters download mode is confirmed: the module must
      answer OK/ERROR; a busy/unopenable AT port is a hard error instead of a
      silent warning.
  O10 auto-detected ports must match the expected USB VID/PID as well as the
      description (AT 3505:0003, QD 17D1:0001, measured on this machine);
      explicitly passed ports are only warned about (the CP210x physical-UART
      fallback stays legal), and --no-vidpid disables the check for new
      hardware variants.
  O11 (lite)  --dry-run prints the planned command sequence; every step is
      timestamped; failures exit with staged codes
      (2=param 3=port 4=probe 5=burn 6=verify 7=watchdog).

Phase-2 additions (this file, no hardware needed to build or unit-test):

  O4  --verify closes the loop in three layers:
      layer 1 (local, BEFORE the module is touched): SHA256 of the .binpkg
          against imagedata.json's ExtractSyncRec.PackageHash and of every
          extracted image against imageinfo[].hash, plus the tool's own
          chkpkgimg. A corrupted package fails here with zero hardware side
          effects.
      layer 2 (agentboot session, after burnbatch): flashread of the head and
          tail of the burned region, byte-compared with the source image; plus
          flash_uuid_rd as a flash-alive sanity check.
      layer 3 (after sysreset): wait for the AT port to reappear, query
          AT+CGMR and compare with the pre-burn baseline.

NOT implemented here (later phases of the plan):

  O1  native `rst2dldboot --snd_ass_port` is deliberately NOT used: on
      FlashToolCLI v4.1.23_260807 it fails with
      "tRst2DldInfo not exist, ret=0x00000002" (reproduced 5/5 with the real
      exe and real ini). The "enter download mode" step is
      isolated in enter_download_mode() so it can be swapped for the native
      subcommand once the vendor fixes it.

O9 ini management (default): every run generates its own
config_run_<pkg>_<timestamp>.ini - the product baseini (template choices)
plus the runtime [package_info] keys inherited from the shared config, with
arg_pkg_path_val pointing at this run's package copy. The shared
config_pkg_product_usb.ini is only READ (product selection, ports, baud);
a run never mutates it. Verified 2026-10-16: pkg2img leaves an ini
byte-identical when nothing needs changing, and its internal rgcfgfile step
regenerates blpath/burnaddr/bindtype on its own. --ini-mode shared restores
the legacy in-place rewrite for comparison/rollback.

O12 --post-check: after the burn the tool waits for the module to reboot and
runs the operation manual's gates ATI (must answer 'Lierda') and AT+CGMR
(version, compared with the pre-burn baseline when known), captures the boot
log and prints a PASS/FAIL summary. AT+TONEVOL? is informational unless
--tonevol-gate is given: only an ES8375 tone demo registers that command, so
it is reported as SKIP for other firmware variants (e.g. the xiaozhi build or
third-party firmware on the module).
O13 app-only pre-check: before an app-only burn the module must be online and
answer AT+CGMR; --expect-version adds an explicit version contract, --force
overrides. R3 adds the guard that matters: an app-only burn writes pkgflx0
only, so the app image inside the package must be built with the same SDK
release the base (bootloader/system/cp_system) came from. The package side is
read from the app image itself (`V<x.y.z>_appV<n>`, the string main.c installs
via __Liot_SetAppSdkversion) and the module side from AT+CGMR, which prints
that same string. Measured 2026-11-02: a 1.6.02 base + 1.7.0 app burned and
verified clean, then the module stopped enumerating USB - four times, including
one build with no GIF code at all. A mismatch now aborts with exit 2 before
download mode is entered; --force still overrides.

Usage
-----
    python tools/flashtools/flash_cli/flash.py <pkg.binpkg> [--type full|app]
            [--at-port COMx] [--port COMx] [--erase] [--retry N]
            [--dry-run] [--verbose] [--tool-dir DIR] [--skip-extract]
            [--app-method index|bindtype] [--verify] [--no-vidpid]
            [--ini-mode run|shared] [--post-check] [--tonevol-gate]
            [--expect-version TEXT] [--force]

Ports are matched by their Windows description ("Lierda At Port" /
"Lierda QDLoade Port" - vendor spelling; qdport.py also accepts the corrected
"QDLoader" spelling), never by a fixed COM number. Ambiguous matches (e.g. two
modules) abort with a list instead of guessing.

This file is NEW (project convention: never modify tracked repo files);
download.py is the vendored tool and stays untouched.
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections import OrderedDict
from pathlib import Path

# Same-directory helper (pattern: flash_log_cli.py -> pkgpath.py). It carries
# the app-only SDK-version guard as pure logic so it can be host-tested
# without pyserial or hardware (tests/test_pkgversion.py).
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import pkgversion
except ImportError:  # pragma: no cover - packaging accident
    sys.exit("ERROR: pkgversion.py is missing next to flash.py; it carries the "
             "app-only SDK-version guard and must ship with this script")

# The download port is identified by description only; qdport.py holds the two
# accepted spellings in one place (vendor "QDLoade" + corrected "QDLoader").
try:
    import qdport
except ImportError:  # pragma: no cover - packaging accident
    sys.exit("ERROR: qdport.py is missing next to flash.py; it carries the "
             "download-port description matcher and must ship with this script")

try:
    import serial
    import serial.tools.list_ports as list_ports
except ImportError:
    sys.exit("ERROR: pyserial not found, please run: python -m pip install pyserial")

# ---------------------------------------------------------------- constants --
AT_PORT_NAME = "Lierda At Port"
# Canonical download-port description: the vendor spelling the driver INF
# declares, used in messages and evidence. Detection goes through qdport.py so
# the corrected "QDLoader" spelling keeps working if the INF is ever fixed.
QDLOADER_PORT_NAME = qdport.VENDOR_DESC
FLASHTOOL_EXE = "FlashToolCLI.exe"
FLASHTOOL_DIR_GLOB = "FlashToolCLI_V*"
CONFIG_FILE = "config_pkg_product_usb.ini"
IMAGEDATA_FILE = "imagedata.json"
LOG_FILE = "logging_output.log"

# O9: per-run ini generation. The shared CONFIG_FILE keeps only human choices
# (product selection, ports, baud rates); every run writes a fresh
# config_run_<pkg>_<timestamp>.ini from the product baseini plus the runtime
# [package_info] keys, so a run never mutates shared state (verified 2026-10-16:
# pkg2img leaves the ini byte-identical when nothing needs changing, and its
# internal rgcfgfile step regenerates blpath/burnaddr/bindtype itself).
CONFIG_RUN_PREFIX = "config_run_"
CONFIG_RUN_KEEP = 10            # audit copies kept in the tool dir
PKGINFO_SECTION = "package_info"
BASEINI_REC_KEY = "selected_base_inicfg_rec"

AT_COMMAND = "AT+ECRST=delay,599"
AT_BAUD = 115200
AT_RESPONSE_TIMEOUT = 5.0
AT_RESET_REPLY_WINDOW = 0.3  # Do not spend the short ROM probe window on AT.
QD_WAIT_TIMEOUT = 15.0
QD_POLL_INTERVAL = 0.1
AP_FLASH_BASE = 0x800000  # imagedata addr (virtual) -> physical flash offset

# O10: expected USB VID/PID per port kind, measured on this machine
# (2026-10-15/16: "Lierda At Port" = 3505:0003, "Lierda QDLoade Port" =
# 17D1:0001). Only enforced for AUTO-detected ports; an explicitly passed
# port is warned about (the CP210x physical-UART fallback stays legal), and
# --no-vidpid disables the check entirely for new hardware variants.
EXPECTED_VID_PID = {"at": (0x3505, 0x0003), "qd": (0x17D1, 0x0001)}

# O4 --verify tuning.
VERIFY_CHUNK = 4096           # bytes read back from each end of a region
AT_REAPPEAR_TIMEOUT = 30.0    # wait for the AT port after sysreset
AT_PORT_WAIT_TIMEOUT = 60.0   # wait for the AT port at startup: a module that
                              # just rebooted needs time to re-enumerate USB
                              # (2026-10-16 finding: back-to-back runs hit a
                              # window where the AT port had not come back)
READBACK_BASE = "flash_vfy"   # --memrbf/--uuidrbf base name (globbed afterwards)

# O3: imagedata.json imageinfo[].type -> burnbatch --imglist name.
TYPE_TO_IMG = {"BL": "bootloader", "AP": "system", "CP": "cp_system"}
BASE_IMG_ORDER = ["bootloader", "system", "cp_system"]

# O7: no-output watchdog per sub-command (seconds). burnbatch emits -percent
# heartbeats; flasherase on a big region can be silent for a long time.
WATCHDOG_TIMEOUTS = {
    "pkg2img": 180,
    "probe": 60,
    "runtmcfg": 60,
    "burnbatch": 180,
    "flasherase": 180,
    "sysreset": 60,
    "chkpkgimg": 120,
    "flashread": 180,
    "flash_uuid_rd": 60,
}
WATCHDOG_DEFAULT = 120
HEARTBEAT_IDLE = 15.0  # print "still running" after this much silence
KNOWN_SUBCOMMANDS = ("pkg2img", "probe", "runtmcfg", "burnbatch",
                     "flasherase", "sysreset", "chkpkgimg", "flashread",
                     "flash_uuid_rd")

# Output filtering (download.py behaviour) for a progress-friendly default.
LOG_KEYWORDS = ("-percent", "Flashing completed successfully!")
LOG_BLACKLIST = ("MergeRfTable.bin", "PRMgrCfg.json", "agentboot.bin")

# Staged exit codes (O11 lite) so CI can tell failure kinds apart.
EXIT_OK = 0
EXIT_PARAM = 2    # package / tool / argument problems (pre-flight)
EXIT_PORT = 3     # AT port missing or busy, QD port never appeared
EXIT_PROBE = 4    # probe failed after all retries
EXIT_BURN = 5     # pkg2img / erase / burnbatch / runtmcfg failed
EXIT_VERIFY = 6   # package/cache integrity, readback, or post-boot check failed
EXIT_TIMEOUT = 7  # watchdog killed a sub-process

_T0 = time.time()


# ------------------------------------------------------------------ output --
def _stamp():
    return "[%6.1fs]" % (time.time() - _T0)


def log(msg):
    print("%s [flash] %s" % (_stamp(), msg), flush=True)


def info(msg):
    print("%s [flash] INFO  %s" % (_stamp(), msg), flush=True)


def ok(msg):
    print("%s [flash] OK    %s" % (_stamp(), msg), flush=True)


def warn(msg):
    print("%s [flash] WARN  %s" % (_stamp(), msg), flush=True)


def err(msg):
    print("%s [flash] ERROR %s" % (_stamp(), msg), flush=True)


def die(code, message):
    err(message)
    sys.exit(code)


class BurnError(Exception):
    """A FlashToolCLI sub-command failed; carries the staged exit code and the
    full (unfiltered) output for classification and the O5 failure report."""

    def __init__(self, message, code=EXIT_BURN, output=None):
        super().__init__(message)
        self.code = code
        self.output = output or []


# -------------------------------------------------------------------- ports --
def normalize_port(port):
    port = (port or "").strip().upper()
    if port.isdigit():
        return "COM" + port
    return port


def find_ports(name):
    """All COM ports whose description contains `name` (may be empty)."""
    return [p.device for p in list_ports.comports()
            if name in (p.description or "")]


def port_vid_pid(device):
    """(vid, pid) of a COM port from the live enumeration, or None when the
    port is not present / carries no USB IDs (e.g. Bluetooth serial)."""
    want = normalize_port(device)
    for p in list_ports.comports():
        if normalize_port(p.device) != want:
            continue
        if p.vid is not None and p.pid is not None:
            return (p.vid, p.pid)
        hwid = p.hwid or ""
        # pyserial normally fills .vid/.pid; the regexes only cover exotic
        # hwid strings: "USB VID:PID=3505:0003 ..." and "USB\VID_3505&PID_0003\.."
        m = (re.search(r"VID[:_= ]+PID[:_= ]+([0-9A-Fa-f]{4})"
                       r"[^0-9A-Fa-f]+([0-9A-Fa-f]{4})", hwid, re.I)
             or re.search(r"VID[^0-9A-Fa-f]+([0-9A-Fa-f]{4})[^0-9A-Fa-f]+"
                          r"PID[^0-9A-Fa-f]+([0-9A-Fa-f]{4})", hwid, re.I))
        if m:
            return (int(m.group(1), 16), int(m.group(2), 16))
        return None
    return None


def fmt_vidpid(vidpid):
    return "unknown" if vidpid is None else "%04X:%04X" % vidpid


def choose_port(name, explicit=None, what="port", kind=None,
                vidpid_match=False):
    """Resolve a port by description; explicit wins. Ambiguity is an error:
    two modules plugged in must not be guessed between.

    O10: with kind + vidpid_match (auto-detection) the description match must
    ALSO carry the expected USB VID/PID; a lookalike device (e.g. a CP210x
    debug bridge after COM renumbering) is rejected with a diagnostic instead
    of being silently used. Ports whose VID/PID cannot be determined are
    accepted (cannot be ruled out)."""
    if explicit:
        return normalize_port(explicit)
    found = find_ports(name)
    if not found:
        return None
    if len(found) > 1:
        die(EXIT_PORT, "multiple '%s' %s found: %s - pass --at-port/--port to "
                       "choose one" % (name, what, ", ".join(found)))
    if kind and vidpid_match:
        expected = EXPECTED_VID_PID.get(kind)
        if expected:
            actual = port_vid_pid(found[0])
            if actual is not None and actual != expected:
                die(EXIT_PORT,
                    "'%s' answered as %s but its USB VID/PID is %s, expected "
                    "%s for a '%s' port - another device may have taken the "
                    "description; pass --at-port/--port explicitly if this is "
                    "correct, or --no-vidpid for new hardware"
                    % (found[0], name, fmt_vidpid(actual), fmt_vidpid(expected),
                       name))
    return found[0]


def check_port_vidpid(port, kind, what):
    """O10 for explicitly passed ports: report the VID/PID, warn on mismatch
    (the user chose this port on purpose - e.g. the CP210x physical-UART
    fallback - so this must not block)."""
    expected = EXPECTED_VID_PID.get(kind)
    if not expected:
        return
    actual = port_vid_pid(port)
    if actual is None:
        warn("%s %s: USB VID/PID not determinable right now" % (what, port))
    elif actual == expected:
        ok("%s %s: USB VID/PID %s as expected" % (what, port,
                                                  fmt_vidpid(actual)))
    else:
        warn("%s %s: USB VID/PID is %s, expected %s for '%s'; continuing "
             "because the port was passed explicitly"
             % (what, port, fmt_vidpid(actual), fmt_vidpid(expected), kind))


def at_exchange(port_name, command, timeout=AT_RESPONSE_TIMEOUT):
    """Open the AT port, send one command, collect response lines until
    OK/ERROR or the timeout. Only a download reset may disconnect the port
    after a successful write."""
    ser = serial.Serial(port_name, AT_BAUD, timeout=min(timeout, 1.0))
    response = []
    try:
        ser.reset_input_buffer()
        payload = (command + "\r\n").encode()
        if ser.write(payload) != len(payload):
            raise serial.SerialException("incomplete AT command write")
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                raw = ser.readline()
            except serial.SerialException:
                if command != AT_COMMAND:
                    raise
                break  # USB can disappear before the reset reply.
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            response.append(line)
            if "OK" in line.upper() or "ERROR" in line.upper():
                break
    finally:
        try:
            ser.close()
        except Exception:
            pass
    return response


def send_at_command(port_name, command=AT_COMMAND):
    """O8: send an AT command and confirm the answer.

    Returns True on OK. Busy/unopenable port -> hard error (EXIT_PORT).
    Explicit ERROR answer -> hard error. No answer within the timeout ->
    warning only (the module may still have acted on the command, which is
    what the validated full-burn workflow relies on).
    """
    info("sending %s to %s" % (command, port_name))
    timeout = AT_RESET_REPLY_WINDOW if command == AT_COMMAND else AT_RESPONSE_TIMEOUT
    try:
        response = at_exchange(port_name, command, timeout=timeout)
    except Exception as e:
        die(EXIT_PORT, "cannot send reset on AT port %s: %s "
                       "(check the port and connection)" % (port_name, e))
    if any("ERROR" in ln.upper() for ln in response):
        die(EXIT_PORT, "module answered ERROR to %s (%s)"
            % (command, " / ".join(response)))
    if any("OK" in ln.upper() for ln in response):
        ok("module answered OK on %s" % port_name)
        return True
    warn("no OK/ERROR answer on %s after reset (got: %s); checking for QDL"
         % (port_name, " / ".join(response) or "nothing"))
    return False


def extract_at_version(lines):
    """Firmware version out of an AT+CGMR response: the first line that is
    neither the command echo nor a bare OK/ERROR."""
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        u = s.upper()
        if u in ("OK", "ERROR") or u.startswith("AT+") or "ERROR" in u:
            continue
        return s
    return None


def probe_port_open(port):
    """Try to open the AT port once. True when it opens, False when the
    device is not ready yet: Windows keeps the COM name in the registry
    while the USB device re-enumerates, and opening it then fails with
    ERROR_GEN_FAILURE ("a device attached to the system is not
    functioning") - the port is listed but dead. 2026-10-16 hardware
    finding: enumeration alone is not a liveness proof."""
    try:
        ser = serial.Serial(port, AT_BAUD, timeout=1)
        ser.close()
        return True
    except Exception:
        return False


def wait_for_at_port(timeout=AT_REAPPEAR_TIMEOUT, explicit=None,
                     vidpid_match=False):
    """Poll for the AT port - at startup and after sysreset, where USB
    re-enumeration makes the port vanish for a few seconds. A listed port
    must also OPEN successfully before it is returned (probe_port_open:
    the registry keeps dead COM names during re-enumeration). Returns the
    port or None; ambiguity (two modules) is an error. An explicit port can
    use a different description (e.g. a UART adapter); otherwise the single
    "Lierda At Port" is used. With vidpid_match a lookalike carrying the
    description but the wrong USB VID/PID is an error."""
    started = time.time()
    deadline = started + timeout
    while True:
        found = list_ports.comports()
        if explicit:
            want = normalize_port(explicit)
            port = (want if any(normalize_port(p.device) == want for p in found)
                    else None)
        else:
            found = [p.device for p in found if AT_PORT_NAME in (p.description or "")]
            if len(found) > 1:
                die(EXIT_PORT, "multiple '%s' ports found: %s - pass "
                               "--at-port to choose one"
                    % (AT_PORT_NAME, ", ".join(found)))
            if found and vidpid_match:
                expected = EXPECTED_VID_PID.get("at")
                actual = port_vid_pid(found[0])
                if expected and actual is not None and actual != expected:
                    die(EXIT_PORT,
                        "'%s' answered as '%s' but its USB VID/PID is %s, "
                        "expected %s - another device may have taken the "
                        "description; pass --at-port explicitly if this is "
                        "correct, or --no-vidpid for new hardware"
                        % (found[0], AT_PORT_NAME, fmt_vidpid(actual),
                           fmt_vidpid(expected)))
            port = found[0] if found else None
        if port is not None:
            if probe_port_open(port):
                info("AT port %s present (waited %.1fs)"
                     % (port, time.time() - started))
                return port
            # listed but dead: the module is still (re-)enumerating - poll on
        if time.time() >= deadline:
            return None
        time.sleep(0.5)


def wait_for_qd_port(timeout=QD_WAIT_TIMEOUT, check_vidpid=True):
    """Poll for the QDLoader port; returns it or None. Ambiguity is an error.
    O10: a device answering as QDLoader with an unexpected VID/PID is an
    error (there is no legitimate alternate use of that port)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        found = qdport.find(list_ports.comports())
        if found:
            if len(found) > 1:
                die(EXIT_PORT, "multiple '%s' ports found: %s - two modules in "
                               "download mode?" % (QDLOADER_PORT_NAME,
                                                   ", ".join(found)))
            if check_vidpid:
                expected = EXPECTED_VID_PID.get("qd")
                actual = port_vid_pid(found[0])
                if expected and actual is not None and actual != expected:
                    die(EXIT_PORT,
                        "'%s' answered as '%s' but its USB VID/PID is %s, "
                        "expected %s - another device may have taken the "
                        "description (use --no-vidpid to override)"
                        % (found[0], QDLOADER_PORT_NAME, fmt_vidpid(actual),
                           fmt_vidpid(expected)))
            return found[0]
        time.sleep(QD_POLL_INTERVAL)
    return None


def enter_download_mode(at_port):
    """The single place that moves the module from normal mode into download
    mode. O1 would replace the body with the native rst2dldboot subcommand
    once the vendor fixes it; until then this is the validated AT sequence."""
    send_at_command(at_port, AT_COMMAND)


def re_enter_download_mode(at_port, check_vidpid=True):
    """O6 recovery after a failed probe: figure out where the module is and
    get it back into a probe-able download mode."""
    qd = qdport.find(list_ports.comports())
    if qd:
        if len(qd) > 1:
            die(EXIT_PORT, "multiple '%s' ports found: %s - two modules in "
                           "download mode?" % (QDLOADER_PORT_NAME,
                                               ", ".join(qd)))
        info("QD port %s is still present; retrying probe on it" % qd[0])
        return qd[0]
    if find_ports(AT_PORT_NAME):
        info("module left download mode; re-triggering via %s" % AT_COMMAND)
        send_at_command(at_port, AT_COMMAND)
        qd = wait_for_qd_port(check_vidpid=check_vidpid)
        if not qd:
            die(EXIT_PORT, "QD port did not re-appear within %.0fs after the "
                           "re-trigger" % QD_WAIT_TIMEOUT)
        return qd
    die(EXIT_PORT, "neither '%s' nor '%s' present - check the module, USB cable "
                   "and power" % (AT_PORT_NAME, QDLOADER_PORT_NAME))


# --------------------------------------------------------------- ini / data --
def _read_text_keep_newline(path):
    """Read a text file, returning (text, newline, has_bom).

    The text is normalised to LF line endings so downstream string handling
    never sees stray \\r; the original dominant line ending is returned
    separately and restored by _write_text_keep_newline. This matters because
    an earlier version wrote back with text.replace("\\n", newline) while the
    text still contained \\r\\n - which stacked one extra \\r per write and
    quietly corrupted the tool's ini (found 2026-10-16)."""
    raw = path.read_bytes()
    crlf = raw.count(b"\r\n")
    lf = raw.count(b"\n") - crlf
    newline = "\r\n" if crlf > lf else "\n"
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text, newline, has_bom


def _write_text_keep_newline(path, text, newline, has_bom=False):
    encoding = "utf-8-sig" if has_bom else "utf-8"
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    with open(path, "w", encoding=encoding, newline="") as f:
        f.write(text.replace("\n", newline))


def rewrite_ini_key(config_path, key, value):
    """Replace `key = value` in the ini, preserving every other line.

    Key-based (not substring-based) so lookalikes such as
    `select_product_support` or `arg_pkg_path_val_comment1` are never touched.
    A missing key is inserted right after the [config] header."""
    text, newline, _ = _read_text_keep_newline(config_path)
    lines = text.splitlines(keepends=True)
    out, done = [], False
    for ln in lines:
        stripped = ln.strip()
        if (stripped and not stripped.startswith(("#", ";")) and "=" in stripped
                and stripped.split("=", 1)[0].strip() == key):
            if not done:
                out.append("%s = %s\n" % (key, value))
                done = True
            continue  # drop duplicates / the old value
        out.append(ln)
    if not done:
        for i, ln in enumerate(out):
            if ln.strip().lower() == "[config]":
                out.insert(i + 1, "%s = %s\n" % (key, value))
                done = True
                break
        if not done:
            out.insert(0, "%s = %s\n" % (key, value))
    _, newline, has_bom = _read_text_keep_newline(config_path)
    _write_text_keep_newline(config_path, "".join(out), newline, has_bom)


def read_ini_value(config_path, key):
    text, _, _ = _read_text_keep_newline(config_path)
    for ln in text.splitlines():
        stripped = ln.strip()
        if (stripped and not stripped.startswith(("#", ";")) and "=" in stripped
                and stripped.split("=", 1)[0].strip() == key):
            return stripped.split("=", 1)[1].strip()
    return None


def read_ini_section_value(config_path, section, key):
    """Section-aware ini read. Needed because keys like `burnaddr` exist in
    several sections ([bootloader], [system], [cp_system], [pkgflx0], ...) and
    the flat read_ini_value would only ever see the first one."""
    text, _, _ = _read_text_keep_newline(config_path)
    current = None
    for ln in text.splitlines():
        stripped = ln.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1].strip().lower()
            continue
        if (current == section.lower() and stripped
                and not stripped.startswith(("#", ";")) and "=" in stripped):
            k, v = stripped.split("=", 1)
            if k.strip() == key:
                return v.strip()
    return None


def read_ini_uint(value):
    """Parse an ini integer ('0x271000', '594944', ''); None when invalid."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        return int(s, 16) if s.lower().startswith("0x") else int(s, 0)
    except ValueError:
        return None


# ------------------------------------------------------------------- O9 ini --
def parse_ini_sections(text):
    """Ordered {section: [original lines]} - keeps every line verbatim
    (including blank lines and comments) so a regenerated ini stays close to
    the template."""
    sections = OrderedDict()
    current = None
    for ln in text.splitlines():
        stripped = ln.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(ln)
    return sections


def baseini_path_from_config(config_path):
    """The baseini the tool itself recorded in the shared config
    (`selected_base_inicfg_rec = <path>@hash:...`). Returns a Path or None."""
    rec = ""
    if Path(config_path).is_file():
        rec = read_ini_value(config_path, BASEINI_REC_KEY) or ""
    if not rec:
        return None
    candidate = Path(rec.split("@", 1)[0].strip())
    if not candidate.is_absolute():
        candidate = (Path(config_path).parent / candidate).absolute()
    return candidate if candidate.is_file() else None


def build_run_ini(tool_dir, config_path, pkg_stem, pkg_file, product=None,
                  dry_run=False):
    """O9: generate a per-run ini for this burn.

    Layout (validated 2026-10-16 by running the real pkg2img against it):
    the product baseini provides the section skeleton; its [config]
    placeholders are overridden key-by-key with the shared config's human
    choices (ports, baud rates, filters); a [package_info] section is
    inherited from the shared config with `arg_pkg_path_val` pointing at
    this run's package copy and `selected_product` set to the package's
    product. The shared config itself is never written.

    Returns the ini file name (not written in dry-run mode).
    """
    stamp = time.strftime("%Y%m%d_%H%M%S")
    run_name = "%s%s_%s.ini" % (CONFIG_RUN_PREFIX, pkg_stem, stamp)

    baseini = baseini_path_from_config(config_path)
    if baseini is None:
        die(EXIT_PARAM,
            "cannot locate the product baseini (%s in %s) - the shared "
            "config must point at it" % (BASEINI_REC_KEY, config_path))
    product = product or read_ini_value(config_path, "selected_product")
    if not product:
        die(EXIT_PARAM,
            "no product selected: neither %s nor the shared config's "
            "selected_product has one - run download.py once (or set "
            "selected_product in %s)" % (IMAGEDATA_FILE, config_path))

    if dry_run:
        info("[dry-run] would write per-run ini %s (baseini %s, product %s)"
             % (run_name, baseini.name, product))
        return run_name

    base_text = baseini.read_text(encoding="utf-8-sig")
    base_sections = parse_ini_sections(base_text)

    # runtime keys from the shared config, minus the comments
    work_text = config_path.read_text(encoding="utf-8-sig")
    work_sections = parse_ini_sections(work_text)
    pkginfo = []
    for sec in work_sections:
        if sec.strip().lower() == "[%s]" % PKGINFO_SECTION:
            pkginfo = [ln for ln in work_sections[sec]
                       if not ln.strip().startswith(("arg_pkg_path_val_comment",
                                                     "comment_"))]
    if not pkginfo:
        pkginfo = ["pkgflag = 1",
                   "pkg_extract_exe = .\\fcelf.exe",
                   "pkg_bins_regen_targetdir = .\\pkgimg_gen",
                   "select_product_support = 1"]

    # [config] of the shared file overrides the baseini placeholders: ports,
    # baud rates and filter flags are human choices that stay in ONE place.
    work_config_map = OrderedDict()
    for sec in work_sections:
        if sec.strip().lower() == "[config]":
            for ln in work_sections[sec]:
                if ("=" in ln and not ln.strip().startswith(("#", ";"))):
                    k, v = ln.split("=", 1)
                    work_config_map[k.strip()] = v.strip()

    out = []
    for sec, lines in base_sections.items():
        out.append(sec)
        if sec.strip().lower() == "[config]":
            seen = set()
            for ln in lines:
                if "=" in ln and not ln.strip().startswith(("#", ";")):
                    key = ln.split("=", 1)[0].strip()
                    seen.add(key)
                    if key in work_config_map:
                        out.append("%s = %s" % (key, work_config_map[key]))
                        continue
                out.append(ln)
            for key, val in work_config_map.items():  # shared-only keys
                if key not in seen:
                    out.append("%s = %s" % (key, val))
        else:
            out.extend(lines)
        out.append("")
        if sec.strip().lower() == "[config]":
            out.append("[%s]" % PKGINFO_SECTION)
            for ln in pkginfo:
                key = ln.split("=", 1)[0].strip() if "=" in ln else ""
                if key == "arg_pkg_path_val":
                    out.append("arg_pkg_path_val = %s" % pkg_file)
                elif key == "selected_product":
                    out.append("selected_product = %s" % product)
                else:
                    out.append(ln)
            if not any(ln.split("=", 1)[0].strip() == "selected_product"
                       for ln in pkginfo if "=" in ln):
                out.append("selected_product = %s" % product)
            out.append("")

    run_path = tool_dir / run_name
    run_path.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")
    ok("per-run ini: %s (product %s, baseini %s)"
       % (run_name, product, baseini.name))
    prune_run_inis(tool_dir)
    return run_name


def prune_run_inis(tool_dir, keep=CONFIG_RUN_KEEP):
    """Keep only the newest `keep` per-run inis (audit trail without
    unbounded growth)."""
    runs = sorted((p for p in tool_dir.glob(CONFIG_RUN_PREFIX + "*.ini")
                   if p.is_file()),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    for old in runs[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def load_imagedata(tool_dir):
    path = tool_dir / IMAGEDATA_FILE
    if not path.is_file():
        die(EXIT_PARAM, "%s not found in %s - run pkg2img first (drop "
                        "--skip-extract)" % (IMAGEDATA_FILE, tool_dir))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        die(EXIT_PARAM, "cannot parse %s: %s" % (path, e))
    if not isinstance(data, dict):
        die(EXIT_PARAM, "%s must contain a JSON object" % path)
    return data


def derive_imglist(imagedata):
    """O3: build burnbatch --imglist from imagedata.json imageinfo[].type.

    BL/AP/CP map to bootloader/system/cp_system (in canonical order),
    PKGFLX* entries become pkgflx0..N in manifest order. Everything else
    (VIRTUALIMG poison markers, zero-size entries) is not burnable and is
    skipped - which is exactly what the old "count files" heuristic got
    wrong."""
    base, pkgflx_count = [], 0
    for img in imagedata.get("imageinfo", []):
        img_type = (img.get("type") or "").strip().upper()
        if img_type in TYPE_TO_IMG:
            base.append(TYPE_TO_IMG[img_type])
        elif img_type.startswith("PKGFLX"):
            pkgflx_count += 1
    imglist = [n for n in BASE_IMG_ORDER if n in base]
    imglist += ["pkgflx%d" % i for i in range(pkgflx_count)]
    if not imglist:
        die(EXIT_PARAM, "imagedata.json contains no burnable image")
    missing = [n for n in BASE_IMG_ORDER if n not in base]
    if missing:
        warn("package has no image for: %s" % ", ".join(missing))
    return imglist


def find_pkgflxapp(imagedata):
    """Return (pkgflx_index, physical_addr, size) of the PKGFLXAPP image,
    or None. Same address math as the validated scripts (addr - 0x800000)."""
    index = 0
    for img in imagedata.get("imageinfo", []):
        img_type = (img.get("type") or "").strip().upper()
        if not img_type.startswith("PKGFLX"):
            continue
        if img_type == "PKGFLXAPP":
            addr = int(img.get("addr", 0)) - AP_FLASH_BASE
            size = int(img.get("flashsize", 0))
            if addr < 0 or size <= 0:
                die(EXIT_PARAM, "PKGFLXAPP entry looks wrong (addr=%r size=%r)"
                    % (img.get("addr"), size))
            return index, addr, size
        index += 1
    return None


def find_image(imagedata, img_type):
    """(file, physical_addr, flashsize) of the first image of `img_type`
    (e.g. "AP"), or None. Physical address = imagedata addr - 0x800000; for
    L_CT4IT02_1698W this equals the ini burnaddr exactly for all four images
    (BL 0x3000, CP 0x2D000, AP 0x91000, PKGFLXAPP 0x271000). verify_readback
    still accepts the ini burnaddr as a second candidate address so a future
    package whose two sources disagree cannot produce a false failure."""
    for img in imagedata.get("imageinfo", []):
        if (img.get("type") or "").strip().upper() == img_type.upper():
            return (img.get("file"), int(img.get("addr", 0)) - AP_FLASH_BASE,
                    int(img.get("flashsize", 0)))
    return None


def erase_regions(config_path, tool_dir):
    """Erase regions from the format json referenced by format_path."""
    format_path = read_ini_value(config_path, "format_path")
    if not format_path:
        warn("format_path not found in the config; --erase ignored")
        return []
    path = Path(format_path)
    if not path.is_absolute():
        path = tool_dir / path
    if not path.is_file():
        warn("format file not found: %s; --erase ignored" % path)
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        warn("cannot parse %s: %s; --erase ignored" % (path, e))
        return []
    regions = []
    for region in data.get("erallum", []):
        regions.append((region.get("stor_type", ""),
                        str(region.get("begin", "")),
                        str(region.get("length", ""))))
    if not regions:
        warn("no erallum entries in %s; --erase ignored" % path)
    return regions


def locate_tool(explicit=None):
    """Find the extracted FlashToolCLI directory (download.py unpacks it)."""
    if explicit:
        directory = Path(explicit).absolute()
        if (directory / FLASHTOOL_EXE).is_file():
            return directory
        die(EXIT_PARAM, "%s not found under %s" % (FLASHTOOL_EXE, directory))
    script_dir = Path(__file__).parent.absolute()
    # Repository layout: flash_cli/ -> tools/flashtools/. Standalone layout:
    # flash.py lives directly in tools/flashtools/ beside the engine.
    here = script_dir.parent if script_dir.name == "flash_cli" else script_dir
    hits = sorted(p for p in here.glob(FLASHTOOL_DIR_GLOB)
                  if (p / FLASHTOOL_EXE).is_file())
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        die(EXIT_PARAM, "multiple FlashToolCLI copies found: %s - pass --tool-dir"
            % ", ".join(str(h) for h in hits))
    for candidate in sorted(here.rglob(FLASHTOOL_EXE)):
        warn("using %s (no %s directory next to the script)"
             % (candidate.parent, FLASHTOOL_DIR_GLOB))
        return candidate.parent
    die(EXIT_PARAM, "%s not found next to %s - run download.py once to unpack "
                    "it, or pass --tool-dir" % (FLASHTOOL_EXE, __file__))


# ------------------------------------------------------------------ runner ---
class ToolRunner:
    """Runs FlashToolCLI sub-commands with live filtered output, a
    per-command watchdog with heartbeat (O7) and full-output capture for
    failure classification and reporting (O5)."""

    def __init__(self, tool_dir, config_name, verbose=False, dry_run=False):
        self.tool_dir = tool_dir
        self.exe = tool_dir / FLASHTOOL_EXE
        self.config_name = config_name
        self.verbose = verbose
        self.dry_run = dry_run
        self.filter = not verbose
        self.last_output = []  # full, unfiltered output of the last command
        self.plan = []         # every command line, for --dry-run / summary

    def command_line(self, args):
        return [str(self.exe), "--cfgfile", self.config_name] + list(args)

    def run(self, args, check=True, fail_code=EXIT_BURN):
        sub = next((a for a in args if a in KNOWN_SUBCOMMANDS), None)
        timeout = WATCHDOG_TIMEOUTS.get(sub, WATCHDOG_DEFAULT)
        if self.verbose and "--verbose" not in args:
            args = ["--verbose", "1"] + list(args)
        cmd = self.command_line(args)
        self.plan.append(cmd)
        if self.dry_run:
            log("[dry-run] %s" % " ".join(cmd))
            return 0

        label = sub or "command"
        info("running %s: %s" % (label, " ".join(args)))
        started = time.time()
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(self.tool_dir),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError as exc:
            raise BurnError("cannot start FlashToolCLI for '%s': %s"
                            % (label, exc), code=fail_code) from exc

        full_output = []
        last_output = [time.time()]
        timed_out = threading.Event()
        finished = threading.Event()

        def watchdog():
            last_heartbeat = time.time()
            while not finished.wait(1):
                now = time.time()
                idle = now - last_output[0]
                if idle >= HEARTBEAT_IDLE and now - last_heartbeat >= HEARTBEAT_IDLE:
                    warn("'%s' silent for %.0fs (watchdog %ds) - still running"
                         % (label, idle, timeout))
                    last_heartbeat = now
                if idle > timeout:
                    timed_out.set()
                    proc.kill()
                    return

        threading.Thread(target=watchdog, daemon=True).start()
        try:
            for line in proc.stdout:
                last_output[0] = time.time()
                full_output.append(line.rstrip("\n"))
                if self.filter:
                    if any(kw in line for kw in LOG_BLACKLIST):
                        continue
                    if not any(kw in line for kw in LOG_KEYWORDS):
                        continue
                print(line, end="", flush=True)
            returncode = proc.wait()
        finally:
            finished.set()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            close_stdout = getattr(proc.stdout, "close", None)
            if close_stdout is not None:
                close_stdout()
        self.last_output = full_output

        if timed_out.is_set():
            raise BurnError("'%s' produced no output for %ds and was killed "
                            "(module may still be in download mode)"
                            % (label, timeout), code=EXIT_TIMEOUT,
                            output=full_output)
        if check and returncode != 0:
            raise BurnError("'%s' exited with code %d" % (label, returncode),
                            code=fail_code, output=full_output)
        ok("%s finished in %.1fs (exit %d)" % (label, time.time() - started,
                                               returncode))
        return returncode


# ------------------------------------------------------------- failure report --
def classify_probe_failure(output):
    """O6: turn the (unfiltered) probe output into an actionable cause."""
    text = "\n".join(output).lower()
    if "0x99" in text or "download break" in text:
        return "download window missed (download break 0x99)"
    if "rom" in text and ("version" in text or "match" in text):
        return ("ROM version mismatch - add the module ROM version to "
                "'rom_version_append_list' in the ini")
    if "not exist" in text:
        return "tool-internal error (tRst2DldInfo-like) - see the tool log"
    return "unknown cause"


def report_failure(error):
    """O5: unfiltered tail of the failed command + pointer to the tool log."""
    err(str(error))
    if error.output:
        err("---- last output of FlashToolCLI (unfiltered) ----")
        for line in error.output[-40:]:
            print("    " + line, flush=True)
        err("---------------------------------------------------")
    log_path = TOOL_LOG_PATH
    if log_path and log_path.is_file():
        err("full tool log: %s" % log_path)
        try:
            tail = log_path.read_text(encoding="utf-8",
                                      errors="replace").splitlines()[-30:]
            for line in tail:
                print("    " + line, flush=True)
        except Exception as e:
            warn("cannot read %s: %s" % (log_path, e))
    else:
        err("tool log not found (%s); re-run with --verbose for full output"
            % log_path)
    err("note: the module may still be in download mode (QD port present); it "
        "returns to normal mode on its own after a while, or power-cycle it")


# ------------------------------------------------- O4 verification (--verify) --
def sha256_file(path, block=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(block)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def cached_package_identity_problems(pkg_path, imagedata):
    """Check that a reused extraction was produced from this exact binpkg."""
    sync = imagedata.get("ExtractSyncRec")
    if not isinstance(sync, dict):
        return ["imagedata.json has no ExtractSyncRec.PackageHash"]

    recorded = sync.get("PackageHash")
    if not isinstance(recorded, str):
        return ["imagedata.json has no valid ExtractSyncRec.PackageHash"]
    recorded = recorded.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", recorded):
        return ["imagedata.json has no valid ExtractSyncRec.PackageHash"]

    try:
        actual = sha256_file(pkg_path)
    except OSError as exc:
        return ["cannot hash firmware package: %s" % exc]
    if actual != recorded:
        return ["firmware package SHA256 does not match the cached extraction "
                "(%s != %s)" % (actual, recorded)]

    recorded_size = sync.get("PackageSize")
    if recorded_size not in (None, ""):
        try:
            expected_size = int(recorded_size)
        except (TypeError, ValueError):
            return ["imagedata.json has an invalid ExtractSyncRec.PackageSize"]
        actual_size = Path(pkg_path).stat().st_size
        if actual_size != expected_size:
            return ["firmware package size does not match the cached extraction "
                    "(%d != %d)" % (actual_size, expected_size)]
    return []


def check_package_integrity(pkg_path, imagedata):
    """O4 layer 1, local and hardware-free: SHA256 of the .binpkg against
    imagedata.json's ExtractSyncRec.PackageHash, and of every extracted image
    against imageinfo[].hash (the manifest pkg2img itself wrote). Returns a
    list of problems (empty = healthy)."""
    problems = []
    pkg_path = Path(pkg_path)
    sync = imagedata.get("ExtractSyncRec") or {}
    pkg_hash = (sync.get("PackageHash") or "").strip().lower()
    if pkg_hash:
        actual = sha256_file(pkg_path)
        if actual != pkg_hash:
            problems.append("package SHA256 mismatch: %s != %s (recorded in "
                            "ExtractSyncRec when pkg2img ran)" % (actual,
                                                                  pkg_hash))
        else:
            ok("verify: package SHA256 matches ExtractSyncRec.PackageHash")
    pkg_size = sync.get("PackageSize")
    if pkg_size and pkg_path.stat().st_size != int(pkg_size):
        problems.append("package size %d != recorded %d"
                        % (pkg_path.stat().st_size, int(pkg_size)))

    image_dir = Path(imagedata.get("imagepath") or ".")
    checked = 0
    for img in imagedata.get("imageinfo", []):
        name = img.get("file")
        if not name:
            continue
        if (img.get("type") or "").strip().upper() == "VIRTUALIMG":
            continue  # old-tool poison marker, not a real image
        f = image_dir / name
        if not f.is_file():
            problems.append("extracted image missing: %s" % f)
            continue
        checked += 1
        expected = (img.get("hash") or "").strip().lower()
        if expected and expected != "0":
            actual = sha256_file(f)
            if actual != expected:
                problems.append("image %s SHA256 mismatch: %s != %s"
                                % (name, actual, expected))
        size = int(img.get("flashsize") or 0)
        if size and f.stat().st_size > size:
            problems.append("image %s is larger than its flash region "
                            "(%d > %d)" % (name, f.stat().st_size, size))
    if not problems:
        ok("verify: %d extracted image hash(es) match %s"
           % (checked, IMAGEDATA_FILE))
    return problems


def clear_readback_files(tool_dir, base):
    """Remove our own previous readback artifacts (flash_vfy*) before a new
    read, so a failed read can never be mistaken for a fresh one - the tool
    directory is shared between runs and keeps whatever the last run left."""
    for p in Path(tool_dir).glob(base + "*"):
        if p.is_file():
            try:
                p.unlink()
            except Exception as e:
                warn("verify: cannot remove stale readback file %s: %s"
                     % (p, e))


def find_readback_file(tool_dir, base):
    """The readback file naming of --memrbf/--uuidrbf is undocumented ("base
    name of mem bin file"); accept any file starting with `base` (base.bin,
    base_0.bin, base, ...) in the tool directory, newest first."""
    candidates = [p for p in Path(tool_dir).glob(base + "*") if p.is_file()]
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    if len(candidates) > 1:
        warn("verify: several files match '%s*' (%s) - using the newest"
             % (base, ", ".join(p.name for p in candidates)))
    return candidates[0]


def verify_readback(runner, qd_port, addrs, src_file, chunk, label):
    """O4 layer 2: flashread the head and tail of a burned region and compare
    with the source image. `addrs` lists candidate physical addresses
    (package-derived first, ini burnaddr as fallback for the AP region); the
    check passes when head AND tail match at the same address."""
    src = Path(src_file)
    if not src.is_file():
        raise BurnError("verify %s: source image not found: %s"
                        % (label, src), code=EXIT_VERIFY)
    data = src.read_bytes()
    n = min(chunk, len(data))
    if n <= 0:
        warn("verify %s: source image is empty; readback skipped" % label)
        return
    tail_off = max(0, len(data) - n)
    base = "%s_%s" % (READBACK_BASE,
                      re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_"))
    failures = []
    for addr in addrs:
        detail = []
        matched = True
        for off, tag in ((0, "head"), (tail_off, "tail")):
            rb_name = "%s_%s_0x%X" % (base, tag, addr)
            clear_readback_files(runner.tool_dir, rb_name)
            runner.run(["--skipconnect", "1", "--port", qd_port, "flashread",
                        "0x%X" % (addr + off), "0x%X" % n,
                        "--memrbf", rb_name, "--stor_type", "ap_flash"],
                       fail_code=EXIT_VERIFY)
            rb = find_readback_file(runner.tool_dir, rb_name)
            if rb is None:
                matched = False
                detail.append("%s: no file matching '%s*'" % (tag, rb_name))
                continue
            got = rb.read_bytes()
            want = data[off:off + n]
            if got == want:
                detail.append("%s %d B ok" % (tag, n))
            else:
                first = next((i for i in range(min(len(got), len(want)))
                              if got[i] != want[i]), None)
                matched = False
                detail.append("%s MISMATCH (first diff at byte %s, got %d B, "
                              "want %d B)" % (tag, first, len(got), len(want)))
        if matched:
            ok("verify %s @0x%X: head+tail (%d B each) match the source image"
               % (label, addr, n))
            return
        failures.append("address 0x%X: %s" % (addr, "; ".join(detail)))
    raise BurnError("verify %s: flash readback does not match the source "
                    "image at any candidate address (%s)"
                    % (label, " | ".join(failures)), code=EXIT_VERIFY)


def verify_flash_uuid(runner, qd_port):
    """O4 layer 2b: read the flash UUID as a cheap 'flash answers' sanity
    check. A non-zero exit is a failure; a missing output file is only a
    warning (the naming is undocumented, see find_readback_file)."""
    base = "%s_uuid" % READBACK_BASE
    clear_readback_files(runner.tool_dir, base)
    runner.run(["--skipconnect", "1", "--port", qd_port, "flash_uuid_rd",
                "--uuidrbf", base, "--stor_type", "ap_flash"],
               fail_code=EXIT_VERIFY)
    rb = find_readback_file(runner.tool_dir, base)
    if rb is None:
        warn("verify: flash_uuid_rd produced no '%s*' file; UUID check "
             "inconclusive" % base)
        return None
    data = rb.read_bytes()
    if not data:
        raise BurnError("verify: flash UUID readback file is empty (%s)" % rb,
                        code=EXIT_VERIFY)
    ok("verify: flash UUID readback ok (%d bytes: %s)"
       % (len(data), data[:16].hex()))
    return data


def verify_after_boot(at_port, baseline, timeout):
    """O4 layer 3: wait for the AT port to reappear after sysreset and compare
    AT+CGMR with the pre-burn baseline (None when the module did not answer
    before the burn)."""
    port = wait_for_at_port(timeout, explicit=at_port)
    if not port:
        raise BurnError("verify: AT port did not reappear within %.0fs after "
                        "sysreset" % timeout, code=EXIT_VERIFY)
    try:
        lines = at_exchange(port, "AT+CGMR")
    except Exception as e:
        raise BurnError("verify: cannot query AT+CGMR on %s: %s" % (port, e),
                        code=EXIT_VERIFY)
    version = extract_at_version(lines)
    if not version:
        raise BurnError("verify: no version in the AT+CGMR response on %s (%s)"
                        % (port, " / ".join(lines) or "nothing"),
                        code=EXIT_VERIFY)
    if baseline and version == baseline:
        warn("verify: AT+CGMR after the burn is identical to before it (%s) - "
             "expected when re-burning the same package" % version)
    elif baseline:
        ok("verify: firmware version changed %s -> %s" % (baseline, version))
    else:
        ok("verify: module answers AT+CGMR: %s (no pre-burn baseline)"
           % version)
    return version


def package_app_version(imagedata, tool_dir):
    """(SDK release, where) of the package's app image - R3.

    Thin I/O wrapper: resolves imagedata's `imagepath` exactly the way the
    verify layer does, then hands the bytes to pkgversion (pure logic, host
    tested). Everything unparsable comes back as (None, reason)."""
    image_dir = Path(imagedata.get("imagepath") or tool_dir)
    version, where = pkgversion.read_app_version(image_dir, imagedata)
    return version, "%s in %s" % (where, image_dir.name) if version else where


def app_only_precheck(at_port, app_region, args, imagedata, tool_dir):
    """O13 + R3: is this app-only burn safe?

    `--type app` replaces pkgflx0 only: the bootloader, system (AP) and
    cp_system on the module keep the release the last --type full put there.
    The app image must therefore be built from that same SDK release, or the
    module burns and verifies fine and then never enumerates USB again
    (2026-11-02, four for four).

    Two independent checks run here:
      1. `--expect-version` - a caller-stated text contract on AT+CGMR.
      2. the SDK-release guard - the app image's own `V<x.y.z>_appV<n>` string
         (installed by main.c via __Liot_SetAppSdkversion) vs the release
         AT+CGMR reports for the module.
    --force overrides both; a package the parser does not understand is
    reported and allowed through (an invented failure would just teach people
    to pass --force by default). Returns the module's version string (or
    None)."""
    _, app_addr, app_size = app_region
    info("app-only pre-check: only 0x%X..0x%X is replaced; bootloader and "
         "CP stay as they are" % (app_addr, app_addr + app_size))
    current_version = None
    try:
        current_version = extract_at_version(
            at_exchange(at_port, "AT+CGMR"))
    except Exception as e:
        warn("app-only pre-check: cannot read the module version (%s)" % e)
    if current_version:
        ok("module currently runs: %s" % current_version)
        if (args.expect_version
                and args.expect_version not in current_version
                and not args.force):
            die(EXIT_PARAM,
                "the module runs %s, which does not contain the expected "
                "'%s' - app-only flashing a mismatched base package can "
                "brick the module; pass --force to override"
                % (current_version, args.expect_version))
    elif not args.force:
        die(EXIT_PORT,
            "cannot read the module version on %s; app-only flashing "
            "requires the module to be online - fix the connection or "
            "pass --force to skip this check" % at_port)

    # ---- R3: SDK-release guard (app image vs AT+CGMR) -----------------------
    pkg_release, where = package_app_version(imagedata, tool_dir)
    if pkg_release:
        info("package app image: SDK %s (%s)" % (pkg_release, where))
    module_release = pkgversion.extract_cgmr_version(current_version)
    kind, detail = pkgversion.app_only_verdict(pkg_release, module_release)
    if kind == pkgversion.MISMATCH:
        if args.force:
            warn("app-only SDK-release mismatch IGNORED (--force): %s" % detail)
        else:
            die(EXIT_PARAM,
                "app-only SDK-release mismatch: %s. --type app writes pkgflx0 "
                "only, so the base package (bootloader/system/cp_system) keeps "
                "its own release; a mixed-version module burns and verifies "
                "cleanly and then no longer enumerates USB (measured "
                "2026-11-02: 4 of 4 attempts). Burn the full package "
                "(--type full) or rebuild this app against SDK %s; --force "
                "overrides." % (detail, module_release or "?"))
    elif kind == pkgversion.OK:
        ok("app-only SDK-release pre-check: %s" % detail)
    else:
        warn("app-only SDK-release pre-check inconclusive: %s; continuing "
             "(nothing is known to be wrong)" % detail)
    return current_version


def capture_boot_log(port, tool_dir, seconds):
    """O12: capture the post-burn boot log with capture_log.py (same
    directory, run as a child process). Returns the log path or None."""
    script = Path(__file__).parent / "capture_log.py"
    if not script.is_file():
        warn("capture_log.py not found next to flash.py; boot log skipped")
        return None
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = tool_dir / ("boot_log_%s.log" % stamp)
    cmd = [sys.executable, str(script), "--port", port,
           "--seconds", str(seconds), "--out", str(out)]
    info("capturing the boot log for %.0fs -> %s" % (seconds, out.name))
    try:
        subprocess.run(cmd, timeout=seconds + 60)
    except Exception as e:
        warn("boot log capture failed: %s" % e)
        return None
    return out if out.is_file() else None


def post_check(at_port, baseline, tool_dir, args):
    """O12: the manual's gates as one step after the burn.

    Waits for the AT port to reappear (USB re-enumeration), then runs
    ATI / AT+CGMR (hard gates - any Lierda firmware must answer) and
    AT+TONEVOL? (soft gate - only the ES8375 tone demo registers that
    command, so a failure is SKIP unless args.tonevol_gate is set), and
    captures the boot log. Returns ([(gate, ok, detail)], log_path) with
    ok True / False / None (None = skipped); raises BurnError when the
    module never comes back."""
    port = wait_for_at_port(args.at_reappear_timeout, explicit=at_port)
    if not port:
        raise BurnError("post-check: AT port did not reappear within %.0fs "
                        "after sysreset" % args.at_reappear_timeout,
                        code=EXIT_VERIFY)
    results = []

    def gate(name, command, predicate):
        try:
            lines = at_exchange(port, command)
        except Exception as e:
            results.append((name, False, "error: %s" % e))
            return None
        joined = " / ".join(lines) or "no answer"
        good = predicate(joined, lines)
        results.append((name, good, joined))
        return lines

    gate("ATI", "ATI", lambda j, l: "Lierda" in j)
    lines = gate("AT+CGMR", "AT+CGMR",
                 lambda j, l: bool(extract_at_version(l)))
    version = extract_at_version(lines) if lines else None
    if version and baseline and version == baseline:
        warn("post-check: version unchanged (%s) - expected when re-burning "
             "the same package" % version)
    gate("AT+TONEVOL?", "AT+TONEVOL?",
         lambda j, l: bool(j) and "ERROR" not in j.upper())
    if not getattr(args, "tonevol_gate", False):
        # Soft gate: AT+TONEVOL? exists only in the ES8375 tone demo. Other
        # firmware variants (the xiaozhi build, third-party firmware) answer
        # ERROR - record SKIP instead of failing the whole run. A port-level
        # error ("error: ...") is never demoted.
        for i, (name, good, detail) in enumerate(results):
            if (name == "AT+TONEVOL?" and good is False
                    and not detail.startswith("error:")):
                results[i] = (name, None, detail + "  [SKIP: this firmware "
                              "does not register AT+TONEVOL?; --tonevol-gate "
                              "enforces it]")

    log_path = capture_boot_log(port, tool_dir, args.post_check_seconds)
    return results, log_path


# --------------------------------------------------------------------- flow --
def resolve_initial_device(args):
    """Resolve the active AT port, or the explicit QDL-only recovery port."""
    if args.resume_qdl:
        qd_port = normalize_port(args.port)
        info("resuming from explicit QDL port %s without waiting for AT" % qd_port)
        return None, qd_port, None

    at_port = wait_for_at_port(AT_PORT_WAIT_TIMEOUT, explicit=args.at_port,
                               vidpid_match=not args.no_vidpid)
    if not at_port:
        die(EXIT_PORT, 'no "%s" found within %.0fs; pass --at-port COMx'
            % (AT_PORT_NAME, AT_PORT_WAIT_TIMEOUT))
    ok("AT port: %s" % at_port)
    if args.at_port:
        check_port_vidpid(at_port, "at", "AT port")

    baseline_version = None
    if args.verify:
        try:
            baseline_version = extract_at_version(at_exchange(at_port,
                                                              "AT+CGMR"))
            if baseline_version:
                info("verify: pre-burn firmware version: %s"
                     % baseline_version)
            else:
                warn("verify: no pre-burn AT+CGMR baseline (module did not "
                     "answer a version)")
        except Exception as e:
            warn("verify: no pre-burn AT+CGMR baseline (%s)" % e)
    return at_port, None, baseline_version


def require_qdl_port(port):
    """A recovery attempt may only use the selected, currently visible QDL port."""
    if port not in {normalize_port(device)
                    for device in qdport.find(list_ports.comports())}:
        die(EXIT_PORT, "%s is not an active %s; check list_ports.py" %
            (port, QDLOADER_PORT_NAME))


def print_plan(runner, at_port, imglist, app_region, args):
    log("planned sequence (dry-run - nothing was executed):")
    qd = normalize_port(args.port) if args.port else "<auto: Lierda QDLoade Port>"
    if args.resume_qdl:
        download_step = ("resume from explicit QDL port %s; skip AT wait/reset"
                         % qd)
    elif args.port:
        download_step = "use explicit QDL port %s (no AT reset)" % qd
    else:
        download_step = ("send %s on %s, then poll '%s' <= %.0fs"
                         % (AT_COMMAND, at_port or "<auto: Lierda At Port>",
                            QDLOADER_PORT_NAME, QD_WAIT_TIMEOUT))
    steps = [
        ("pkg2img", " ".join(runner.command_line(["pkg2img"]))),
        ("download mode", download_step),
        ("probe", " ".join(runner.command_line(["--port", qd, "probe"]))
         + "   (retries: %d)" % args.retry),
    ]
    if args.app_only:
        precheck = ("AT version check unavailable (--force)"
                    if args.resume_qdl else
                    "read AT+CGMR; --expect-version must match unless --force")
        steps.insert(1, ("app pre-check", precheck))
        if app_region is None:
            steps.append(("flasherase",
                          "application region derived from PKGFLXAPP after pkg2img"))
            if args.app_method == "bindtype":
                image = args.app_bindtype
                method = "--spec_pkgflx_method 1 "
            else:
                image = "pkgflxN derived from imagedata.json"
                method = ""
            steps.append(("burnbatch", "application image %s%s"
                          % (method, image)))
        else:
            _, addr, size = app_region
            steps.append(("flasherase", " ".join(runner.command_line(
                ["--skipconnect", "1", "--port", qd, "flasherase",
                 "0x%X" % addr, "0x%X" % size, "--stor_type", "ap_flash"]))))
            if args.app_method == "bindtype":
                burn = ["--skipconnect", "1", "--verbose", "1", "--port", qd,
                        "burnbatch", "--spec_pkgflx_method", "1",
                        "--imglist", args.app_bindtype]
            else:
                burn = ["--skipconnect", "1", "--verbose", "1", "--port", qd,
                        "burnbatch", "--imglist", "pkgflx%d" % app_region[0]]
            steps.append(("burnbatch", " ".join(runner.command_line(burn))))
    else:
        if args.erase:
            steps.append(("flasherase", "per erallum region from format_path"))
        steps.append(("runtmcfg", " ".join(runner.command_line(
            ["--skipconnect", "1", "--port", qd, "runtmcfg"]))))
        burn = ["--skipconnect", "1", "--verbose", "1", "--port", qd,
                "burnbatch", "--imglist"]
        command = " ".join(runner.command_line(burn))
        if imglist is None:
            command += " <derived from imagedata.json after pkg2img>"
        else:
            command += " " + " ".join(imglist)
        steps.append(("burnbatch", command))
    steps.append(("sysreset", " ".join(runner.command_line(
        ["--skipconnect", "1", "--port", qd, "sysreset"]))))
    if args.verify:
        steps.insert(1, ("chkpkgimg", " ".join(runner.command_line(
            ["chkpkgimg"])) + "   (local image/package check, before the "
            "module is touched)"))
        idx = next(i for i, (n, _) in enumerate(steps) if n == "burnbatch")
        if args.app_only:
            region = ("app region (pkgflx%d)" % app_region[0]
                      if app_region is not None else
                      "app region derived from imagedata.json")
        else:
            region = "AP (system) region"
        steps.insert(idx + 1, ("flashread", "read back head/tail %d B of the "
            "%s and compare with the source image; then flash_uuid_rd"
            % (args.verify_chunk, region)))
        steps.append(("AT+CGMR", "wait <=%.0fs for the AT port to reappear, "
            "compare the version with the pre-burn baseline"
            % args.at_reappear_timeout))
    if args.post_check:
        tone = ("AT+TONEVOL? (enforced)" if args.tonevol_gate
                else "AT+TONEVOL? (informational)")
        steps.append(("post-check", "ATI / AT+CGMR gates + %s + %.0fs boot "
            "log via capture_log.py; a failed ATI/AT+CGMR gate exits 6"
            % (tone, args.post_check_seconds)))
    for i, (name, command) in enumerate(steps, 1):
        print("  %d. %-18s %s" % (i, name, command), flush=True)


def burn(args):
    global TOOL_LOG_PATH
    TOOL_LOG_PATH = None

    # ---- pre-flight (EXIT_PARAM) -------------------------------------------
    pkg_path = Path(args.pkg_path).absolute()
    if not pkg_path.is_file():
        die(EXIT_PARAM, "package not found: %s" % pkg_path)
    if pkg_path.suffix.lower() == ".lsdkapp":
        # A catalog package is a zip with app.json + firmware/*.binpkg. Let the
        # burn entry accept it directly so a CLI install does not need the
        # app-center approval path just to extract the same bytes.
        try:
            with zipfile.ZipFile(pkg_path) as zf:
                members = [n for n in zf.namelist() if n.lower().endswith(".binpkg")]
                if len(members) != 1:
                    die(EXIT_PARAM, "%s: expected exactly one .binpkg, found %d"
                        % (pkg_path.name, len(members)))
                unpack_dir = Path(tempfile.mkdtemp(prefix="lsdkapp_"))
                pkg_path = Path(zf.extract(members[0], unpack_dir))
        except zipfile.BadZipFile:
            die(EXIT_PARAM, "%s is not a valid .lsdkapp zip" % pkg_path.name)
        info("extracted %s -> %s" % (args.pkg_path, pkg_path))
    if pkg_path.suffix.lower() != ".binpkg":
        warn("%s does not end with .binpkg" % pkg_path.name)

    tool_dir = locate_tool(args.tool_dir)
    config_path = tool_dir / CONFIG_FILE
    if not config_path.is_file():
        die(EXIT_PARAM, "config not found: %s" % config_path)
    TOOL_LOG_PATH = tool_dir / LOG_FILE

    have_extract = ((tool_dir / "pkg_extract_tmp").is_dir()
                    and (tool_dir / IMAGEDATA_FILE).is_file())
    cached_imagedata = None
    if args.skip_extract and have_extract:
        cached_imagedata = load_imagedata(tool_dir)
        cache_problems = cached_package_identity_problems(
            pkg_path, cached_imagedata)
        if cache_problems:
            for problem in cache_problems:
                err("cached extraction: %s" % problem)
            die(EXIT_VERIFY,
                "cached extraction does not match the current firmware package; "
                "drop --skip-extract to run pkg2img again")
        ok("cached extraction matches firmware package SHA256")

    # ---- O9: per-run ini (default) or the shared config ---------------------
    # run mode: the shared config is only read (product selection, ports);
    # this run gets its own config_run_<pkg>_<ts>.ini from the baseini, so a
    # failed or repeated burn never mutates shared state. pkg2img needs
    # selected_product before it can extract, so the shared config's current
    # choice is inherited and cross-checked against the package afterwards.
    if args.ini_mode == "run":
        inherited = read_ini_value(config_path, "selected_product")
        active_config_name = build_run_ini(
            tool_dir, config_path, pkg_path.stem, pkg_path.name,
            product=inherited, dry_run=args.dry_run)
        active_config_path = tool_dir / active_config_name
    else:
        active_config_name = CONFIG_FILE
        active_config_path = config_path
    runner = ToolRunner(tool_dir, active_config_name, verbose=args.verbose,
                        dry_run=args.dry_run)
    log("tool dir: %s" % tool_dir)
    log("config:   %s%s" % (active_config_path,
                            "" if args.ini_mode == "run" else " (shared)"))

    # ---- step 1: pkg2img BEFORE touching the module (P0-1 fix) ------------
    step_started = time.time()
    imagedata = None
    if args.skip_extract and have_extract:
        info("reusing existing pkg_extract_tmp / %s (--skip-extract)"
             % IMAGEDATA_FILE)
        imagedata = cached_imagedata
        if args.ini_mode == "run":
            product = (imagedata.get("pkgarg", {}).get("productname", "")
                       or imagedata.get("productname", ""))
            chosen = read_ini_value(active_config_path, "selected_product")
            if product and chosen != product:
                die(EXIT_BURN,
                    "selected_product mismatch: the shared config selects "
                    "%s but %s contains %s - fix selected_product in %s (or "
                    "run download.py once) and retry"
                    % (chosen, IMAGEDATA_FILE, product, config_path))
    elif args.dry_run:
        if args.skip_extract:
            warn("--skip-extract given but no previous extraction found; "
                 "dry-run will include pkg2img")
        info("dry-run: image list and app region will be derived after pkg2img")
    else:
        if args.skip_extract and not have_extract:
            warn("--skip-extract given but no previous extraction found; "
                 "running pkg2img anyway")
        target_pkg = tool_dir / pkg_path.name
        info("copying %s into the tool directory" % pkg_path.name)
        shutil.copy2(pkg_path, target_pkg)
        if args.ini_mode == "shared":
            rewrite_ini_key(active_config_path, "arg_pkg_path_val",
                            pkg_path.name)
        # run mode: build_run_ini already wrote arg_pkg_path_val
        for leftover in (tool_dir / "pkg_extract_tmp",
                         tool_dir / IMAGEDATA_FILE):
            if leftover.is_dir():
                shutil.rmtree(leftover)
            elif leftover.is_file():
                leftover.unlink()
        try:
            runner.run(["pkg2img"], fail_code=EXIT_BURN)
        except BurnError as e:
            report_failure(e)
            die(EXIT_BURN, "pkg2img failed")
        imagedata = load_imagedata(tool_dir)
        product = (imagedata.get("pkgarg", {}).get("productname", "")
                   or imagedata.get("productname", ""))
        if not product:
            die(EXIT_PARAM, "no productname in %s" % IMAGEDATA_FILE)
        info("package product: %s" % product)
        if not args.dry_run:
            if args.ini_mode == "shared":
                rewrite_ini_key(active_config_path, "selected_product",
                                product)
                ok("config updated: selected_product = %s" % product)
            else:
                # run mode: pkg2img already ran with the inherited product.
                # A mismatch means the shared config selects a different
                # product than this package contains - the extraction on
                # disk may belong to the wrong product, so stop here
                # instead of burning it.
                chosen = read_ini_value(active_config_path,
                                        "selected_product")
                if chosen != product:
                    die(EXIT_BURN,
                        "selected_product mismatch: the shared config "
                        "selects %s but the package contains %s - fix "
                        "selected_product in %s (or run download.py once) "
                        "and retry" % (chosen, product, config_path))
                ok("per-run ini matches the package product (%s)" % product)
    ok("extraction stage done in %.1fs" % (time.time() - step_started))

    # ---- O4 verify layer 1 (local, BEFORE the module is touched) ------------
    if args.verify and not args.dry_run:
        info("verify layer 1 (local): package/image SHA256 + chkpkgimg")
        problems = check_package_integrity(pkg_path, imagedata)
        for p in problems:
            err("verify: %s" % p)
        if problems:
            die(EXIT_VERIFY, "package integrity check failed - the package or "
                             "its extraction is corrupted (nothing was sent "
                             "to the module)")
        try:
            runner.run(["chkpkgimg"], fail_code=EXIT_VERIFY)
        except BurnError as e:
            report_failure(e)
            die(EXIT_VERIFY, "chkpkgimg failed - the extracted images do not "
                             "match the package")

    imglist = derive_imglist(imagedata) if imagedata is not None else None
    if imglist is None:
        info("imglist will be derived from %s after pkg2img" % IMAGEDATA_FILE)
    else:
        info("imglist from %s: %s" % (IMAGEDATA_FILE, ", ".join(imglist)))
    app_region = find_pkgflxapp(imagedata) if imagedata is not None else None
    if args.app_only and app_region is None and imagedata is not None:
        die(EXIT_PARAM, "no PKGFLXAPP image in %s; --type app is impossible"
            % IMAGEDATA_FILE)
    if app_region:
        info("app image: pkgflx%d, erase 0x%X size 0x%X, burn via %s"
             % (app_region[0], app_region[1], app_region[2],
                "bindtype" if args.app_method == "bindtype" else "index"))

    # ---- dry-run stops here (plan section 5, step 0) ------------------------
    if args.dry_run:
        at_port = normalize_port(args.at_port) if args.at_port else None
        print_plan(runner, at_port, imglist, app_region, args)
        return EXIT_OK

    # ---- step 2: AT port or explicit QDL-only recovery ----------------------
    # Poll instead of a one-shot lookup: a module that just rebooted (e.g.
    # the previous run of a batch) needs a moment to re-enumerate its USB
    # ports. An explicit --resume-qdl is the only path that skips this wait.
    at_port, qd_port, baseline_version = resolve_initial_device(args)

    # ---- O13 + R3: app-only base-package / SDK-release pre-check -----------
    if args.app_only:
        if args.resume_qdl:
            warn("app-only version check unavailable in QDL mode (--force)")
        elif not args.dry_run:
            app_only_precheck(at_port, app_region, args, imagedata, tool_dir)

    # ---- step 3: enter download mode ---------------------------------------
    step_started = time.time()
    if qd_port is None and args.port:
        qd_port = normalize_port(args.port)
    if qd_port:
        check_port_vidpid(qd_port, "qd", "download port")
        if not args.resume_qdl and not qdport.find(list_ports.comports()):
            warn("%s does not look like a '%s' right now; if the module is not in "
                 "download mode the probe will fail" % (qd_port, QDLOADER_PORT_NAME))
    if not qd_port:
        enter_download_mode(at_port)
        qd_port = wait_for_qd_port(check_vidpid=not args.no_vidpid)
        if not qd_port:
            die(EXIT_PORT, 'no "%s" appeared within %.0fs - check the module '
                           'and USB connection' % (QDLOADER_PORT_NAME,
                                                   QD_WAIT_TIMEOUT))
    ok("download port: %s (%.1fs)" % (qd_port, time.time() - step_started))

    # ---- step 4: probe, with O6 retries -------------------------------------
    step_started = time.time()
    for attempt in range(1, args.retry + 2):
        if args.resume_qdl:
            require_qdl_port(qd_port)
        try:
            runner.run(["--port", qd_port, "probe"], fail_code=EXIT_PROBE)
            break
        except BurnError as e:
            cause = classify_probe_failure(e.output)
            if attempt > args.retry:
                report_failure(e)
                die(EXIT_PROBE, "probe failed after %d attempt(s): %s"
                    % (attempt, cause))
            if args.resume_qdl:
                warn("probe attempt %d/%d failed (%s); retrying explicit QDL "
                     "port %s without AT reset" % (attempt, args.retry + 1,
                                                    cause, qd_port))
            else:
                warn("probe attempt %d/%d failed (%s); re-entering download mode"
                     % (attempt, args.retry + 1, cause))
                qd_port = re_enter_download_mode(
                    at_port, check_vidpid=not args.no_vidpid)
    else:  # pragma: no cover - loop always breaks or dies
        die(EXIT_PROBE, "probe failed")
    ok("device probed (%.1fs)" % (time.time() - step_started))

    # ---- step 5: erase + burn ----------------------------------------------
    step_started = time.time()
    try:
        if args.app_only:
            _, addr, size = app_region
            runner.run(["--skipconnect", "1", "--port", qd_port, "flasherase",
                        "0x%X" % addr, "0x%X" % size,
                        "--stor_type", "ap_flash"])
            if args.app_method == "bindtype":
                runner.run(["--skipconnect", "1", "--verbose", "1",
                            "--port", qd_port, "burnbatch",
                            "--spec_pkgflx_method", "1",
                            "--imglist", args.app_bindtype])
            else:
                runner.run(["--skipconnect", "1", "--verbose", "1",
                            "--port", qd_port, "burnbatch",
                            "--imglist", "pkgflx%d" % app_region[0]])
        else:
            if args.erase:
                for stor_type, begin, length in erase_regions(config_path,
                                                              tool_dir):
                    info("erasing %s begin=%s len=%s" % (stor_type, begin,
                                                         length))
                    runner.run(["--skipconnect", "1", "--port", qd_port,
                                "flasherase", begin, length,
                                "--stor_type", stor_type])
            runner.run(["--skipconnect", "1", "--port", qd_port, "runtmcfg"])
            runner.run(["--skipconnect", "1", "--verbose", "1",
                        "--port", qd_port, "burnbatch",
                        "--imglist"] + imglist)
    except BurnError as e:
        report_failure(e)
        die(EXIT_BURN, "burn stage failed")
    ok("Burnbatch OK: images burned (%.1fs)" % (time.time() - step_started))

    # ---- O4 verify layer 2: read back what was just burned ------------------
    if args.verify and not args.dry_run:
        info("verify layer 2: flash readback of the burned region(s)")
        image_dir = Path(imagedata.get("imagepath") or tool_dir)
        regions = []
        if args.app_only:
            idx, addr, _size = app_region
            app_img = find_image(imagedata, "PKGFLXAPP")
            if app_img:
                addrs = [addr]
                ini_addr = read_ini_uint(read_ini_section_value(config_path,
                                                                "pkgflx0",
                                                                "burnaddr"))
                if ini_addr and ini_addr not in addrs:
                    addrs.append(ini_addr)
                regions.append((addrs, image_dir / app_img[0],
                                "app pkgflx%d" % idx))
        else:
            ap = find_image(imagedata, "AP")
            if ap:
                addrs = [ap[1]]
                ini_addr = read_ini_uint(read_ini_section_value(config_path,
                                                                "system",
                                                                "burnaddr"))
                if ini_addr and ini_addr not in addrs:
                    addrs.append(ini_addr)
                regions.append((addrs, image_dir / ap[0], "system (AP)"))
            else:
                warn("verify: no AP image in %s; readback skipped"
                     % IMAGEDATA_FILE)
        for addrs, src, label in regions:
            verify_readback(runner, qd_port, addrs, src, args.verify_chunk,
                            label)
        verify_flash_uuid(runner, qd_port)

    # ---- step 6: sysreset (non-fatal, as in both existing scripts) ----------
    try:
        runner.run(["--skipconnect", "1", "--port", qd_port, "sysreset"],
                   check=False)
    except BurnError as e:
        warn("sysreset failed (%s); the burn itself succeeded - power-cycle "
             "the module if it does not reboot" % e)

    # ---- O4 verify layer 3: the module must come back with new firmware -----
    if args.verify and not args.dry_run:
        info("verify layer 3: waiting for the module to reboot")
        try:
            verify_after_boot(at_port, baseline_version,
                              args.at_reappear_timeout)
        except BurnError as e:
            die(EXIT_VERIFY, str(e))

    # ---- O12 --post-check: the manual's gates + boot log --------------------
    if args.post_check and not args.dry_run:
        info("post-check: ATI / AT+CGMR gates + AT+TONEVOL? + boot log")
        try:
            results, boot_log = post_check(at_port, baseline_version,
                                           tool_dir, args)
        except BurnError as e:
            die(EXIT_VERIFY, str(e))
        print("", flush=True)
        log("post-check summary:")
        all_ok = True
        for name, good, detail in results:
            mark = {True: "PASS", False: "FAIL", None: "SKIP"}[good]
            print("  %-14s %-4s  %s" % (name, mark, detail[:90]), flush=True)
            if good is not None:
                all_ok = all_ok and good
        if boot_log:
            log("boot log: %s" % boot_log)
        else:
            warn("post-check: no boot log captured")
        if not all_ok:
            die(EXIT_VERIFY, "post-check failed - the gates above say what "
                             "did not answer as expected")
        ok("post-check passed: the module booted the new firmware")

    log("burn sequence finished in %.1fs total; the module reboots into the "
        "new firmware" % (time.time() - _T0))
    if not args.post_check:
        log("capture the boot log with, e.g.:")
        command = "python tools/flashtools/flash_cli/capture_log.py"
        if at_port:
            command += " --port %s" % at_port
        log("  %s --seconds 20" % command)
    return EXIT_OK


TOOL_LOG_PATH = None  # set in burn(); used by report_failure()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Lierda OpenCPU USB firmware flashing",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""examples:
  %(prog)s build.binpkg                        full flash, auto-detect ports
  %(prog)s build.binpkg --type app             application-only flash
  %(prog)s build.binpkg --at-port COMx          explicit AT port
  %(prog)s build.binpkg --port COMx --resume-qdl resume from QDL-only state
  %(prog)s build.binpkg --dry-run              print the planned commands
  %(prog)s build.binpkg --erase --retry 3      erase first, 3 probe retries
  %(prog)s build.binpkg --verify               add post-burn verification
  %(prog)s build.binpkg --post-check           burn + AT gates + boot log
  %(prog)s build.binpkg --type app --expect-version F9D_A_V0101
                                               app-only with version contract
  %(prog)s build.binpkg --app-only              legacy alias for --type app

ports are matched by description ("Lierda At Port" / "Lierda QDLoade Port")
plus the expected USB VID/PID, never by a fixed COM number. exit codes:
0 ok, 2 param, 3 port, 4 probe, 5 burn, 6 verify, 7 watchdog.""")
    parser.add_argument("pkg_path", help="firmware .binpkg produced by the build")
    parser.add_argument("--type", choices=["full", "app"], default="full",
                        help="flash type (default: full)")
    parser.add_argument("--app-only", action="store_true",
                        help="alias of --type app")
    parser.add_argument("--at-port",
                        help='AT port, e.g. COMx (default: auto-detect '
                             '"Lierda At Port")')
    parser.add_argument("--port",
                        help='QDLoader port, e.g. COMx (default: auto-detect '
                             'after the AT reset)')
    parser.add_argument("--resume-qdl", action="store_true",
                        help="resume from the explicitly supplied QDL port "
                             "without waiting for or resetting through AT; "
                             "incompatible with AT verification flags. "
                             "App-only requires explicit --force.")
    parser.add_argument("--erase", action="store_true",
                        help="erase the configured regions (format_path) first")
    parser.add_argument("--retry", type=int, default=2, metavar="N",
                        help="probe retries after re-entering download mode "
                             "(default: 2)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the planned command sequence and exit")
    parser.add_argument("--verbose", action="store_true",
                        help="show all FlashToolCLI output live (and pass -v 1)")
    parser.add_argument("--tool-dir",
                        help="extracted FlashToolCLI directory (default: the "
                             "FlashToolCLI_V* dir (tools/flashtools/) next to this script)")
    parser.add_argument("--ini-mode", choices=["run", "shared"],
                        default="run",
                        help="which ini to run the tool with (default: run): "
                             "run = generate config_run_<pkg>_<ts>.ini from "
                             "the product baseini and leave the shared config "
                             "untouched; shared = rewrite the shared "
                             "config_pkg_product_usb.ini in place (legacy "
                             "behaviour, needs a writable shared config)")
    parser.add_argument("--skip-extract", action="store_true",
                        help="reuse pkg_extract_tmp only when "
                             "ExtractSyncRec.PackageHash matches this package")
    parser.add_argument("--app-method", choices=["index", "bindtype"],
                        default="index",
                        help="how app-only selects the image: index = "
                             "--imglist pkgflxN derived from imagedata.json "
                             "(validated); bindtype = --spec_pkgflx_method 1 "
                             "--imglist <name> (plan O3, pending hardware "
                             "confirmation)")
    parser.add_argument("--app-bindtype", default="pkgflxapp", metavar="NAME",
                        help="bindtype name used with --app-method bindtype "
                             "(default: pkgflxapp, as in the plan; unconfirmed)")
    parser.add_argument("--verify", action="store_true",
                        help="verify the burn: (1) local SHA256 of package and "
                             "extracted images + chkpkgimg, before the module "
                             "is touched; (2) flashread head/tail of the "
                             "burned region compared with the source image, "
                             "plus flash_uuid_rd; (3) after sysreset, AT+CGMR "
                             "compared with the pre-burn baseline. Any failure "
                             "exits with code 6.")
    parser.add_argument("--no-vidpid", action="store_true",
                        help="do not enforce the expected USB VID/PID of "
                             "auto-detected ports (expected: AT %04X:%04X, "
                             "QD %04X:%04X)"
                        % (EXPECTED_VID_PID["at"][0], EXPECTED_VID_PID["at"][1],
                           EXPECTED_VID_PID["qd"][0], EXPECTED_VID_PID["qd"][1]))
    parser.add_argument("--verify-chunk", type=int, default=VERIFY_CHUNK,
                        metavar="N",
                        help="bytes read back from each end of a burned "
                             "region during --verify (default: %(default)s)")
    parser.add_argument("--post-check", action="store_true",
                        help="after the burn, wait for the module to reboot "
                             "and run the operation manual's gates: ATI "
                             "(expect 'Lierda'), AT+CGMR (version, compared "
                             "with the pre-burn baseline when known) and "
                             "AT+TONEVOL? (informational unless "
                             "--tonevol-gate), then capture the boot log. "
                             "A failed ATI/AT+CGMR gate exits with code 6.")
    parser.add_argument("--tonevol-gate", action="store_true",
                        help="make the AT+TONEVOL? post-check gate fatal "
                             "(default: informational). Only an ES8375 tone "
                             "demo registers that command; other firmware "
                             "variants answer ERROR and the gate is SKIP")
    parser.add_argument("--post-check-seconds", type=float, default=15.0,
                        metavar="S",
                        help="boot-log capture duration for --post-check "
                             "(default: %(default)s)")
    parser.add_argument("--expect-version", metavar="TEXT",
                        help="with --type app: the module's AT+CGMR answer "
                             "must contain this text (e.g. 'F9D_A_V0101'); a "
                             "mismatch aborts unless --force is given. The "
                             "SDK-release guard (app image vs AT+CGMR) always "
                             "runs and needs no argument")
    parser.add_argument("--force", action="store_true",
                        help="skip the app-only pre-check even when the SDK "
                             "release of the package app image differs from the "
                             "module's, the module version cannot be read, or "
                             "it does not match --expect-version (a "
                             "release-mismatched app-only burn leaves the "
                             "module unable to enumerate USB)")
    parser.add_argument("--at-reappear-timeout", type=float,
                        default=AT_REAPPEAR_TIMEOUT, metavar="S",
                        help="seconds to wait for the AT port to reappear "
                             "after sysreset during --verify "
                             "(default: %(default)s)")
    args = parser.parse_args(argv)

    if args.app_only:
        args.type = "app"
    args.app_only = (args.type == "app")
    if args.retry < 0:
        die(EXIT_PARAM, "--retry must be >= 0")
    if args.resume_qdl and not normalize_port(args.port):
        die(EXIT_PARAM, "--resume-qdl requires an explicit --port QDL value")
    if args.resume_qdl and (args.verify or args.post_check or args.expect_version
                            or args.tonevol_gate):
        die(EXIT_PARAM, "--resume-qdl cannot be combined with AT version or "
                         "post-boot checks")
    if args.resume_qdl and args.app_only and not args.force:
        die(EXIT_PARAM, "--resume-qdl with --type app requires --force because "
                         "the AT version pre-check is unavailable")
    if args.verify_chunk <= 0:
        die(EXIT_PARAM, "--verify-chunk must be > 0")
    if args.at_reappear_timeout <= 0:
        die(EXIT_PARAM, "--at-reappear-timeout must be > 0")

    try:
        return burn(args)
    except BurnError as e:
        report_failure(e)
        return e.code
    except KeyboardInterrupt:
        print("", flush=True)
        err("cancelled by user")
        return 130


if __name__ == "__main__":
    if sys.platform == "win32" and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
