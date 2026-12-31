#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-shot, idempotent workstation bootstrap for the LSDK AI toolchain.

This is the single command a user runs on a fresh machine:

    python .agents/skills/lsdk-codegraph/scripts/setup_env.py --dry-run
    python .agents/skills/lsdk-codegraph/scripts/setup_env.py

What it prepares
  1. Python >= 3.10      (checked, never installed - that needs a human)
  2. pyserial            (required by every flash / serial-log script)
  3. py7zr               (optional; bundled 7z.exe is the fallback)
  4. Node.js + npm       (prerequisite of CodeGraph, never installed here)
  5. codegraph CLI       (npm global install, then re-detected)

Why it is lightweight
  * stdlib only, one process, no daemon, no config file, no restart required;
  * a machine that is already ready costs two short subprocess calls and exits
    in about a second - nothing is downloaded or reinstalled;
  * installs run with --no-audit --no-fund and a bounded timeout;
  * the default run does not touch the optional py7zr dependency at all.

Why it is reliable
  * idempotent: satisfied steps are skipped, so re-running is always safe;
  * every install is followed by an independent re-probe, so "npm said ok"
    never becomes the verdict by itself;
  * the measured npm EPERM cache failure is retried once with a workspace-local
    cache instead of giving up;
  * it never prints FAIL while exiting 0 (the false signal banned in this repo):
    the exit code is derived from the FAIL rows, not from a side variable.

Exit codes
  0  every requirement present (warnings allowed, e.g. optional py7zr missing)
  1  at least one requirement is still missing, or an install failed
  2  usage / environment error

The script never installs Node.js or Python (no silent large downloads, no
admin prompts) and never edits PATH: when a global install lands but the shim is
not resolvable yet, it says so and asks for a new terminal.
"""
import argparse
import importlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))

CLI_NAME = "codegraph"
NPM_PACKAGE = "@colbymchenry/codegraph"
DEFAULT_MIN_CLI = "1.6.2"
MIN_PYTHON = (3, 10)

PY_REQUIRED = "pyserial"
PY_REQUIRED_MODULE = "serial"
PY_OPTIONAL = "py7zr"
PY_OPTIONAL_MODULE = "py7zr"

T_PIP = 900
T_NPM = 900
T_PROBE = 120

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"

VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


# --------------------------------------------------------------------------
# pure helpers (no probe, no subprocess, no print - covered by host tests)
# --------------------------------------------------------------------------
def parse_version(text):
    """Return (major, minor, patch) from any string carrying a version, or None."""
    if not text:
        return None
    m = VERSION_RE.search(text)
    if not m:
        return None
    return tuple(int(g) for g in m.groups())


def join_version(version):
    """Render a version tuple as ``1.6.2``; None renders as an empty string."""
    if not version:
        return ""
    return ".".join(str(part) for part in version)


def version_state(installed, minimum):
    """``ok`` / ``old`` / ``missing`` for an installed version tuple."""
    if not installed:
        return "missing"
    if not minimum:
        return "ok"
    return "ok" if tuple(installed) >= tuple(minimum) else "old"


def row(level, label, detail="", fix=None, hint=""):
    """One report row. ``fix`` is ``(kind, target)`` or None when only a human
    can repair it (kind is ``pip`` or ``npm``)."""
    return {"level": level, "label": label, "detail": detail,
            "fix": fix, "hint": hint}


def plan(state, min_cli=DEFAULT_MIN_CLI, with_optional=False):
    """Turn a probe snapshot into ordered rows. Pure.

    The order is the dependency order: Python first (everything else runs on
    it), then Python packages, then the Node runtime, then the npm package that
    needs it. A row with ``fix is None`` means this script cannot repair it.
    """
    minimum = parse_version(min_cli)
    rows = []

    py = state.get("python")
    if py and tuple(py) >= MIN_PYTHON:
        rows.append(row(PASS, "Python >= %d.%d" % MIN_PYTHON, join_version(py)))
    else:
        rows.append(row(FAIL, "Python >= %d.%d" % MIN_PYTHON,
                        "running %s" % (join_version(py) or "unknown"),
                        None, "install Python %d.%d+ and re-run this script"
                        % MIN_PYTHON))

    if state.get("pyserial"):
        rows.append(row(PASS, PY_REQUIRED + " importable",
                        state.get("pyserial_version") or ""))
    else:
        rows.append(row(FAIL, PY_REQUIRED + " importable",
                        "required by the flash and serial-log scripts",
                        ("pip", PY_REQUIRED),
                        "python -m pip install " + PY_REQUIRED))

    if state.get("py7zr"):
        rows.append(row(PASS, PY_OPTIONAL + " importable (optional)"))
    elif with_optional:
        rows.append(row(WARN, PY_OPTIONAL + " importable (optional)",
                        "optional; the bundled 7z.exe is the fallback",
                        ("pip", PY_OPTIONAL),
                        "python -m pip install " + PY_OPTIONAL))
    else:
        rows.append(row(WARN, PY_OPTIONAL + " importable (optional)",
                        "optional; pass --with-optional to install it too",
                        None, "python -m pip install " + PY_OPTIONAL))

    node = state.get("node")
    npm = state.get("npm")
    if node and npm:
        rows.append(row(PASS, "Node.js + npm", "node " + join_version(node)))
    else:
        missing = [name for name, present in (("node", node), ("npm", npm))
                   if not present]
        rows.append(row(FAIL, "Node.js + npm", "missing: " + ", ".join(missing),
                        None, "install Node.js 18+ from the official installer, "
                              "then open a new terminal"))

    cli = state.get("codegraph")
    cli_state = version_state(cli, minimum)
    cli_path = state.get("codegraph_path") or ""
    on_path = state.get("codegraph_on_path", True)

    if cli_state == "ok":
        rows.append(row(PASS, "codegraph CLI",
                        "%s (minimum %s)" % (join_version(cli), min_cli)))
        # A successful global install is often invisible to the shell that ran
        # it: npm writes the shim into its own prefix while the process keeps
        # the PATH it started with. One row says "usable", the other says
        # "where" - a located CLI therefore counts as present, and only a
        # genuinely unresolvable one is a FAIL.
        if on_path:
            rows.append(row(PASS, "codegraph on PATH", cli_path))
        else:
            rows.append(row(PASS, "codegraph CLI location",
                            "%s (not on the current PATH yet)" % cli_path))
    elif cli_state == "old":
        rows.append(row(FAIL, "codegraph CLI",
                        "%s is older than %s" % (join_version(cli), min_cli),
                        ("npm", NPM_PACKAGE), "codegraph upgrade"))
    elif npm:
        rows.append(row(FAIL, "codegraph CLI",
                        "not found; it will be npm-installed",
                        ("npm", NPM_PACKAGE),
                        "npm install -g " + NPM_PACKAGE))
    else:
        rows.append(row(FAIL, "codegraph CLI",
                        "not found and npm is unavailable",
                        None, "install Node.js + npm first, then re-run"))
    return rows


def count_failures(rows):
    """Number of FAIL rows, i.e. the only thing that decides exit code 1."""
    return sum(1 for item in rows if item["level"] == FAIL)


def pending_fixes(rows):
    """Rows this script can repair itself, in execution order."""
    return [item for item in rows if item["fix"]]


def summarize(rows):
    """(passes, fails, warnings) for the closing line."""
    return (sum(1 for r in rows if r["level"] == PASS),
            count_failures(rows),
            sum(1 for r in rows if r["level"] == WARN))


def decide(rows):
    """(exit_code, error, hint) from the final rows. A FAIL row always wins."""
    failures = count_failures(rows)
    if failures == 0:
        return 0, "", ""
    first = next(item for item in rows if item["level"] == FAIL)
    return 1, "%d requirement(s) still missing: %s" % (failures, first["label"]), (
        first["hint"] or "re-run with --dry-run to see the plan")


# --------------------------------------------------------------------------
# side effects
# --------------------------------------------------------------------------
def _decode(raw):
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def tail(text, limit=200):
    """Last meaningful chunk of a command's output, for a one-line reason."""
    cleaned = " ".join((text or "").split())
    return cleaned[-limit:] if len(cleaned) > limit else cleaned


def run(cmd, timeout, env=None, cwd=None):
    """Run one command; return (rc, stdout, stderr). rc=None means timeout."""
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "", "TIMEOUT after %ss" % timeout
    except OSError as exc:
        return -1, "", "cannot execute %r: %s" % (cmd[0] if cmd else "", exc)
    return (proc.returncode, _decode(proc.stdout or b""),
            _decode(proc.stderr or b""))


def run_logged(cmd, timeout, log_path, env=None, cwd=None):
    """Run a chatty installer with output redirected to a file.

    Measured on this host (2026-11-02): ``npm install -g`` dies with exit
    0xC0000005 (access violation) when its stdout is a pipe, and succeeds when
    stdout/stderr go to a file. Installers also print far more than a report
    needs, so a log file is both the reliable and the lighter choice. The tail
    is read back so a failure still gets a one-line reason.
    """
    try:
        handle = open(log_path, "wb")
    except OSError as exc:
        return -1, "cannot open the install log %s: %s" % (log_path, exc)
    try:
        with handle:
            proc = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                  stdout=handle, stderr=subprocess.STDOUT,
                                  timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "TIMEOUT after %ss" % timeout
    except OSError as exc:
        return -1, "cannot execute %r: %s" % (cmd[0] if cmd else "", exc)
    try:
        with open(log_path, "rb") as fh:
            text = _decode(fh.read())
    except OSError:
        text = ""
    return proc.returncode, tail(text)


def _log_path(name):
    """A per-run install log inside ``out/`` (never inside the skill tree)."""
    directory = os.path.join(REPO_ROOT, "out", "setup-logs")
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError:
        directory = os.path.join(REPO_ROOT, "out")
    return os.path.join(directory, name + ".log")


def _rel(path):
    """Repo-relative form for messages (never print an absolute temp path)."""
    try:
        relative = os.path.relpath(path, REPO_ROOT)
    except ValueError:
        return path
    return path if relative.startswith("..") else relative.replace("\\", "/")


def _drop(path):
    try:
        os.remove(path)
    except OSError:
        pass


def module_probe(module_name, attr=None):
    """(present, attribute_value). Imports in-process: no interpreter start."""
    importlib.invalidate_caches()
    try:
        mod = importlib.import_module(module_name)
    except Exception:                      # ImportError, or a broken install
        return False, None
    return True, (getattr(mod, attr, None) if attr else None)


def tool_version(exe, flag="--version", timeout=T_PROBE):
    """Version tuple of an external tool, or None."""
    if not exe:
        return None
    rc, out, err = run([exe, flag], timeout)
    if rc != 0:
        return None
    return parse_version(out or err)


def probe():
    """Snapshot every requirement once. Cheap: no installs, no network."""
    pyserial, version = module_probe(PY_REQUIRED_MODULE, "VERSION")
    py7zr, _ = module_probe(PY_OPTIONAL_MODULE)
    node_exe = shutil.which("node")
    cli_exe, on_path = resolve_cli()
    return {
        "python": tuple(sys.version_info[:3]),
        "pyserial": pyserial,
        "pyserial_version": ("pyserial %s" % version) if version else "",
        "py7zr": py7zr,
        "node": tool_version(node_exe) if node_exe else None,
        "node_path": node_exe,
        "npm": shutil.which("npm"),
        "codegraph": tool_version(cli_exe) if cli_exe else None,
        "codegraph_path": cli_exe,
        "codegraph_on_path": on_path,
    }


def _pip_ready():
    rc, _, _ = run([sys.executable, "-m", "pip", "--version"], T_PROBE)
    return rc == 0


def pip_install(package, timeout=T_PIP):
    """Install one Python package into the running interpreter. (ok, detail).

    Wheels are tried first. Measured on this host (2026-11-02): a source build
    of ``py7zr`` spent the whole 900 s timeout compiling, while the wheel route
    finished in ~4 min and needs no C toolchain - which a freshly prepared
    machine usually lacks. The source route stays as the fallback so a package
    that publishes no wheel for this interpreter still has a chance.
    """
    if not _pip_ready():
        return False, ("`python -m pip` is unavailable; run "
                       "`python -m ensurepip --upgrade` first")
    log = _log_path("pip-" + re.sub(r"[^A-Za-z0-9_.-]", "_", package))
    base = [sys.executable, "-m", "pip", "install",
            "--disable-pip-version-check", "--no-input", "--no-warn-script-location"]
    rc, blob = run_logged(base + ["--only-binary", ":all:", package], timeout, log)
    if rc == 0:
        _drop(log)
        return True, "installed (wheel)"
    if rc is None:
        return False, "pip install timed out after %ss" % timeout
    rc, blob = run_logged(base + [package], timeout, log)
    if rc is None:
        return False, "pip install timed out after %ss (source fallback)" % timeout
    if rc != 0:
        return False, "pip exit %s: %s (log: %s)" % (rc, blob, _rel(log))
    _drop(log)
    return True, "installed (from source)"


def npm_install(package, timeout=T_NPM):
    """Global npm install with one retry when the cache is not writable.

    Measured on this host: npm fails with ``EPERM ... npm-cache\\_cacache\\tmp``
    when the per-user cache lives under a directory the process may not write.
    Redirecting ``npm_config_cache`` to a workspace-local directory fixes it, so
    the retry is worth it - a cache-permission problem must not read as
    "CodeGraph could not be installed".
    """
    exe = shutil.which("npm")
    if not exe:
        return False, "npm not found on PATH"
    cmd = [exe, "install", "-g", "--no-audit", "--no-fund", package]
    log = _log_path("npm-" + re.sub(r"[^A-Za-z0-9_.-]", "_", package))
    rc, blob = run_logged(cmd, timeout, log)
    if rc == 0:
        _drop(log)
        return True, "installed"
    if rc is None:
        return False, "npm install timed out after %ss" % timeout
    if "EPERM" not in blob and "EACCES" not in blob:
        return False, "npm exit %s: %s (log: %s)" % (rc, blob, _rel(log))
    cache = os.path.join(REPO_ROOT, "out", ".npm-cache")
    try:
        os.makedirs(cache, exist_ok=True)
    except OSError as exc:
        return False, "npm cache is not writable and cannot be redirected: %s" % exc
    env = dict(os.environ, npm_config_cache=cache)
    rc2, blob2 = run_logged(cmd, timeout, log, env=env)
    shutil.rmtree(cache, ignore_errors=True)
    if rc2 == 0:
        _drop(log)
        return True, "installed (npm cache redirected to a writable directory)"
    return False, "npm exit %s even with a writable cache: %s (log: %s)" % (
        rc2, blob2, _rel(log))


def apply_fix(fix, timeout_pip=T_PIP, timeout_npm=T_NPM,
              min_cli=DEFAULT_MIN_CLI):
    """Execute one repair and re-probe it independently. (ok, detail).

    ``ok`` means "the requirement is met now", not "the installer exited 0":
    every installer is followed by the same probe the plan uses. That is the
    reliability contract - an exit code alone is never the verdict.
    """
    kind, target = fix
    if kind == "pip":
        ok, detail = pip_install(target, timeout_pip)
        module = PY_REQUIRED_MODULE if target == PY_REQUIRED else target
        present = module_probe(module)[0]
        return (ok and present), ("%s %s" % (target, detail) if ok else detail)
    installed = tool_version(resolve_cli()[0])
    minimum = parse_version(min_cli)
    if installed and minimum and version_state(installed, minimum) != "ok":
        newest = latest_available(target)
        if newest and version_state(newest, minimum) != "ok":
            return False, ("the registry only offers %s, so %s cannot be met; "
                           "lower --min-cli or wait for a release"
                           % (join_version(newest), min_cli))
    ok, detail = npm_install(target, timeout_npm)
    exe, on_path = resolve_cli()
    version = tool_version(exe) if exe else None
    if version is None:
        return False, detail + " (the CLI is still not resolvable)"
    if version_state(version, parse_version(min_cli)) != "ok":
        return False, ("installed %s but %s is still required; the registry may "
                       "not carry a newer release"
                       % (join_version(version), min_cli))
    if not on_path:
        detail += "; open a new terminal to use it from PATH"
    return True, "%s %s" % (join_version(version), detail)


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------
def emit(rows, echo=True):
    for item in rows:
        if echo:
            print("[%s] %s%s" % (item["level"], item["label"],
                                 (" - " + item["detail"]) if item["detail"] else ""))
    return count_failures(rows)


def npm_prefix():
    """Global npm prefix (where the CLI shim is written), or an empty string."""
    exe = shutil.which("npm")
    if not exe:
        return ""
    rc, out, _ = run([exe, "prefix", "-g"], T_PROBE)
    prefix = (out or "").strip()
    return prefix if rc == 0 else ""


def latest_available(package, timeout=T_PROBE):
    """Newest version the registry offers for ``package``, or None.

    One short ``npm view`` (~8 s here) is much cheaper than running a global
    install that cannot possibly satisfy a pinned minimum.
    """
    exe = shutil.which("npm")
    if not exe:
        return None
    rc, out, err = run([exe, "view", package, "version"], timeout)
    if rc != 0:
        return None
    return parse_version(out or err)


def cli_candidates(prefix):
    """Shim names to try inside the npm prefix, in platform order (pure)."""
    if not prefix:
        return []
    names = [CLI_NAME + ".CMD", CLI_NAME + ".EXE", CLI_NAME + ".BAT"] \
        if os.name == "nt" else [CLI_NAME]
    return [os.path.join(prefix, name) for name in names]


def resolve_cli(prefix=""):
    """(path, on_path) for the CLI. Falls back to the npm prefix when the
    current process still holds a stale PATH - that is exactly the state right
    after a successful global install."""
    found = shutil.which(CLI_NAME)
    if found:
        return found, True
    for candidate in cli_candidates(prefix or npm_prefix()):
        if os.path.isfile(candidate):
            return candidate, False
    return "", False


def npm_prefix_hint():
    """One extra line when a global install landed but PATH has not caught up."""
    prefix = npm_prefix()
    if not prefix:
        return ""
    return ("  the new shim lands in %s - open a new terminal if `codegraph` "
            "is still not found" % prefix)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="install the LSDK workstation prerequisites (CodeGraph etc.)")
    ap.add_argument("--dry-run", "--check", dest="dry_run", action="store_true",
                    help="show the plan and change nothing")
    ap.add_argument("--with-optional", action="store_true",
                    help="also install the optional py7zr dependency")
    ap.add_argument("--min-cli", default=DEFAULT_MIN_CLI,
                    help="minimum accepted codegraph version (default: %(default)s)")
    ap.add_argument("--timeout", type=int, default=T_NPM,
                    help="per-install timeout in seconds (default: %(default)s)")
    ap.add_argument("--json", action="store_true", help="machine readable output")
    args = ap.parse_args(argv)

    state = probe()
    rows = plan(state, args.min_cli, args.with_optional)
    fixes = pending_fixes(rows)
    echo = not args.json

    if echo:
        print("== LSDK workstation setup ==")
        print("repo root: %s" % REPO_ROOT)
        print("python:    %s" % join_version(state["python"]))
        print("codegraph: %s" % (state.get("codegraph_path") or "not on PATH"))

    installed = []
    failed = []
    if fixes and not args.dry_run:
        if echo:
            print("== installing %d missing item(s) (this can take minutes) =="
                  % len(fixes))
        for item in fixes:
            ok, detail = apply_fix(item["fix"], args.timeout, args.timeout,
                                   args.min_cli)
            if ok:
                installed.append(item["label"])
            else:
                failed.append((item["label"], detail))
            if echo:
                print("[ %s ] %s - %s" % ("ok" if ok else "!!", item["label"], detail))
        # Re-probe and re-plan: the report must describe the machine as it is
        # now. Patching the old rows by hand went stale (it kept the label
        # "installed" after a failure and could duplicate the CLI row).
        state = probe()
        rows = plan(state, args.min_cli, args.with_optional)

    if failed:
        reasons = dict(failed)
        for item in rows:
            if item["level"] == FAIL and item["label"] in reasons:
                item["detail"] = "%s; automatic install: %s" % (
                    item["detail"], reasons[item["label"]])

    emit(rows, echo)
    passes, fails, warns = summarize(rows)
    code, error, hint = decide(rows)

    if echo:
        print("-" * 60)
        print("== result: %s ==" % ("ready" if code == 0 else "not ready"))
        print("   present: %d   fail: %d   warn: %d   installed now: %d"
              % (passes, fails, warns, len(installed)))
        if args.dry_run and fixes:
            print("   dry run: nothing was installed. To apply:")
            print("     python .agents/skills/lsdk-codegraph/scripts/setup_env.py")
            for item in fixes:
                print("     would run: %s" % item["hint"])
        if installed:
            extra = npm_prefix_hint()
            if extra:
                print(extra)
        if hint:
            print("   next: %s" % hint)

    if args.json:
        print(json.dumps({
            "ok": code == 0,
            "output": {
                "repo_root": REPO_ROOT,
                "dry_run": bool(args.dry_run),
                "installed": installed,
                "failed": [label for label, _ in failed],
                "rows": rows,
                "state": {key: (join_version(value) if isinstance(value, tuple)
                                else value)
                          for key, value in state.items()},
            },
            "error": error,
            "hint": hint,
        }, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main())
