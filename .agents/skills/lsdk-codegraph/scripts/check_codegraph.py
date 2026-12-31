#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Detect (and optionally install) CodeGraph on the LSDK workstation.

CodeGraph (``@colbymchenry/codegraph``) is a local, self-contained code-graph
indexer that agents can query as an MCP server. This script is the machine gate
for "is the CodeGraph part of my workstation ready?":

  1. CLI present on PATH + parseable version             (read-only)
  2. version >= the baseline measured in this repo        (read-only)
  3. optional: repo index state via ``codegraph status --json`` (slow)
  4. optional: supported MCP agent ids of the installed build
  5. optional: ``npm install -g`` when the CLI is missing (mutating)
  6. optional: build / refresh the repo index             (mutating, heavy)

Design rules (same contract as the other scripts under .agents/):
  * stdlib only, no third-party imports;
  * read-only by default - installing and indexing need explicit flags;
  * machine exit code + ``--json`` keys ``ok`` / ``output`` / ``error`` /
    ``hint``, where ``hint`` is a command that can be pasted to fix things;
  * never assume: every reported fact comes from a live subprocess call, and a
    timeout is reported as such instead of being retried forever.

Usage
    python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py
    python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --status
    python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --targets
    python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --install
    python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --sync
    python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --index
    python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --json

Exit codes
    0  CLI present, at/above the minimum version, no FAIL row
    1  CLI missing / too old / any FAIL row (e.g. no index when --status asked)
    2  usage or environment error (bad arguments, unusable project path)
"""
import argparse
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
# The version this repo's facts were measured with. Older builds may lack
# `status --json`, `install --print-config` or the target ids seen on this host.
DEFAULT_MIN_VERSION = "1.6.2"

# Per-call ceilings. `status` on the ~1 GiB index measured 17-64 s here and was
# recorded as >120 s in an earlier session, so it needs a generous ceiling but
# must never end up in an automatic gate.
TIMEOUT_VERSION = 90
TIMEOUT_TARGETS = 90
TIMEOUT_STATUS = 300
TIMEOUT_HEAVY = 3600

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"
SKIP = "SKIP"

VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
TARGETS_RE = re.compile(r"Known:\s*(.+)$", re.MULTILINE)


# --------------------------------------------------------------------------
# pure helpers (no side effects; covered by host tests)
# --------------------------------------------------------------------------
def parse_version(text):
    """Return (major, minor, patch) from any string carrying a version, else None.

    >>> parse_version("1.6.2")
    (1, 6, 2)
    >>> parse_version("CodeGraph v1.6.2 (build 7)")
    (1, 6, 2)
    >>> parse_version("no version here") is None
    True
    """
    if not text:
        return None
    m = VERSION_RE.search(text)
    if not m:
        return None
    return tuple(int(g) for g in m.groups())


def version_state(installed, minimum):
    """Classify an installed version tuple against the minimum -> ok/outdated.

    A missing CLI is the caller's business (state ``missing``), not this helper's.
    """
    if not installed:
        return "outdated"
    if not minimum:
        return "ok"
    return "ok" if tuple(installed) >= tuple(minimum) else "outdated"


def parse_targets(text):
    """Extract the supported MCP agent ids from a bad-target error message.

    The CLI answers an unknown id with
    ``[ERR] Unknown target "x". Known: a, b, c.`` and exit 1, so one cheap call
    (~4 s) reveals the whole list instead of probing one id at a time.
    """
    if not text:
        return []
    m = TARGETS_RE.search(text)
    if not m:
        return []
    ids = []
    for raw in m.group(1).replace("\n", " ").split(","):
        token = raw.strip().strip(".")
        if re.match(r"^[a-z][a-z0-9-]*$", token):
            ids.append(token)
    return ids


def format_size(num_bytes):
    """Human-readable binary size; unknown input passes through as 'unknown'."""
    if num_bytes is None:
        return "unknown"
    try:
        value = float(num_bytes)
    except (TypeError, ValueError):
        return "unknown"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            if unit == "B":
                return "%d %s" % (value, unit)
            return "%.2f %s" % (value, unit)
        value /= 1024.0
    return "unknown"


def summarize_status(payload):
    """Flatten the JSON of ``codegraph status --json`` into stable keys.

    Returns ``initialized`` / ``file_count`` / ``node_count`` / ``edge_count`` /
    ``db_size_bytes`` / ``pending`` (added+modified+removed) / ``index_state`` /
    ``reindex_recommended`` / ``last_indexed``. An unknown shape degrades to
    None instead of raising: a shifted CLI schema must not crash the gate.
    """
    if not isinstance(payload, dict):
        return {"initialized": None}
    pending = payload.get("pendingChanges") or {}
    total_pending = 0
    for key in ("added", "modified", "removed"):
        try:
            total_pending += int(pending.get(key) or 0)
        except (TypeError, ValueError):
            pass
    index = payload.get("index") or {}
    return {
        "initialized": payload.get("initialized"),
        "version": payload.get("version"),
        "file_count": payload.get("fileCount"),
        "node_count": payload.get("nodeCount"),
        "edge_count": payload.get("edgeCount"),
        "db_size_bytes": payload.get("dbSizeBytes"),
        "last_indexed": payload.get("lastIndexed"),
        "pending": total_pending,
        "index_state": index.get("state"),
        "reindex_recommended": index.get("reindexRecommended"),
    }


def status_warnings(summary):
    """Turn an index summary into (level, message) pairs an agent can act on.

    "There is no index at all" is reported by the caller because it drives the
    exit code; repeating it here would make an agent read the same sentence
    twice.
    """
    out = []
    if not summary or summary.get("initialized") is None:
        out.append((SKIP, "index state unknown (status not requested or unparsable)"))
        return out
    if not summary.get("initialized"):
        return out
    if summary.get("index_state") not in (None, "complete"):
        out.append((FAIL, "index.state=%r (not complete); run --index"
                    % summary.get("index_state")))
    if summary.get("reindex_recommended"):
        out.append((WARN, "the CLI recommends a rebuild (extraction schema "
                          "moved); run --index"))
    if summary.get("pending"):
        out.append((WARN, "%d pending change(s) not in the index; run --sync"
                    % summary["pending"]))
    return out


def decide(args, cli_found, state):
    """Map the detected facts to (exit_code, error, hint). Pure."""
    if cli_found and state == "ok":
        return 0, "", ""
    if not cli_found:
        hint = "npm install -g %s" % NPM_PACKAGE
        if not args.install:
            hint += "  # or re-run this script with --install"
        return 1, "codegraph CLI not found on PATH", hint
    return 1, "codegraph CLI is older than %s" % args.min_version, (
        "codegraph upgrade")


# --------------------------------------------------------------------------
# side effects
# --------------------------------------------------------------------------
def _decode(raw):
    """Decode CLI output without assuming the console code page."""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def run(cmd, timeout, cwd=None):
    """Run one command; return (rc, stdout, stderr). rc=None means timeout."""
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "", "TIMEOUT after %ss: %s" % (timeout, " ".join(cmd))
    except OSError as exc:
        return -1, "", "cannot execute %r: %s" % (cmd[0] if cmd else "", exc)
    return (proc.returncode, _decode(proc.stdout or b""),
            _decode(proc.stderr or b""))


def find_cli():
    """Absolute path of the codegraph shim, or None.

    On Windows the npm shim is a ``.CMD`` file, so a bare ``codegraph`` argv
    raises FileNotFoundError from subprocess; always resolve it first and pass
    the absolute path.
    """
    return shutil.which(CLI_NAME)


def read_version(exe):
    """(version_tuple, problem) - problem is empty when the tuple is usable."""
    rc, out, err = run([exe, "--version"], TIMEOUT_VERSION)
    if rc != 0:
        return None, "`codegraph --version` exit %s: %s" % (
            rc, (err or out).strip()[:200])
    parsed = parse_version(out)
    if parsed is None:
        return None, "cannot parse a version out of %r" % (out.strip()[:120])
    return parsed, ""


def read_targets(exe):
    """Supported MCP agent ids, parsed from the CLI's own error message."""
    rc, out, err = run([exe, "install", "--print-config", "__lsdk_probe__"],
                       TIMEOUT_TARGETS)
    ids = parse_targets(err or out)
    if not ids:
        return [], "cannot read the supported target list (exit %s): %s" % (
            rc, (err or out).strip()[:200])
    return ids, ""


def read_status(exe, path, timeout=TIMEOUT_STATUS):
    """(summary, problem) from ``codegraph status --json``."""
    rc, out, err = run([exe, "status", "--json", path], timeout, cwd=path)
    if rc is None:
        return None, ("`codegraph status --json` timed out after %ss; a ~1 GiB "
                      "index is slow, which is not itself an index failure"
                      % timeout)
    if rc != 0:
        return None, "`codegraph status --json` exit %s: %s" % (
            rc, (err or out).strip()[:200])
    text = out.strip()
    try:
        payload = json.loads(text.splitlines()[0] if text else "")
    except ValueError as exc:
        return None, "cannot parse the status JSON: %s" % exc
    return summarize_status(payload), ""


def npm_prefix():
    """Global npm prefix (only used to explain PATH problems). None if no npm."""
    exe = shutil.which("npm")
    if not exe:
        return None
    rc, out, _ = run([exe, "prefix", "-g"], TIMEOUT_VERSION)
    if rc != 0:
        return None
    return (out or "").strip() or None


def do_install():
    """Global npm install. Returns (ok, detail). Mutates the user environment."""
    exe = shutil.which("npm")
    if not exe:
        return False, ("npm not found on PATH; use the vendor installer from "
                       "the project README instead of npm")
    rc, out, err = run([exe, "install", "-g", NPM_PACKAGE], TIMEOUT_HEAVY)
    if rc is None:
        return False, "npm install timed out after %ss" % TIMEOUT_HEAVY
    if rc != 0:
        blob = (err or out).strip()
        if "EPERM" in blob or "EACCES" in blob:
            return False, ("npm cannot write its cache/prefix (EPERM/EACCES); "
                           "point npm_config_cache at a writable directory or "
                           "use the vendor installer")
        return False, "npm install exit %s: %s" % (rc, blob[:300])
    return True, ("installed; a new shell may be needed before `codegraph` "
                  "resolves on PATH")


def do_index(exe, path, rebuild):
    """Build (--index) or refresh (--sync) the index. Returns (ok, detail)."""
    cmd = [exe, "index", path] if rebuild else [exe, "sync", path]
    label = "codegraph index" if rebuild else "codegraph sync"
    rc, out, err = run(cmd, TIMEOUT_HEAVY, cwd=path)
    if rc is None:
        return False, ("%s timed out after %ss (heavy; run it as a background "
                       "job)" % (label, TIMEOUT_HEAVY))
    if rc != 0:
        blob = (err or out).strip()
        if "lock" in blob.lower():
            return False, ("%s exit %s: the index is locked, another writer is "
                           "active; run `codegraph unlock`" % (label, rc))
        return False, "%s exit %s: %s" % (label, rc, blob[:300])
    return True, "%s completed" % label


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------
def report(rows, echo=True):
    """Print ``[LEVEL] label - detail`` rows; return the FAIL count."""
    failures = 0
    for level, label, detail in rows:
        if echo:
            print("[%s] %s%s" % (level, label, (" - " + detail) if detail else ""))
        if level == FAIL:
            failures += 1
    return failures


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="detect (and optionally install) CodeGraph for this repo")
    ap.add_argument("--install", action="store_true",
                    help="npm install -g the CLI when it is missing")
    ap.add_argument("--status", action="store_true",
                    help="also read the repo index state (slow: ~20-60 s)")
    ap.add_argument("--targets", action="store_true",
                    help="list the MCP agent ids the installed build supports")
    ap.add_argument("--sync", action="store_true",
                    help="refresh the existing index (no-op when not indexed)")
    ap.add_argument("--index", action="store_true",
                    help="build the index from scratch (heavy: minutes)")
    ap.add_argument("--path", default=None,
                    help="project path to inspect/index (default: repo root)")
    ap.add_argument("--min-version", default=DEFAULT_MIN_VERSION,
                    help="minimum accepted CLI version (default: %(default)s)")
    ap.add_argument("--json", action="store_true", help="machine readable output")
    args = ap.parse_args(argv)

    project = os.path.abspath(args.path or REPO_ROOT)
    if not os.path.isdir(project):
        if args.json:
            print(json.dumps({"ok": False, "output": {"project": project},
                              "error": "not a directory: %s" % project,
                              "hint": "pass a real project path with --path"},
                             ensure_ascii=False))
        else:
            print("[%s] project path - not a directory: %s" % (FAIL, project))
        return 2

    rows = []
    payload = {"repo_root": REPO_ROOT, "project": project}
    warnings = 0

    # 1. CLI presence
    exe = find_cli()
    payload["cli_path"] = exe
    if exe:
        rows.append((PASS, "codegraph on PATH", exe))
    else:
        rows.append((FAIL, "codegraph on PATH",
                     "not found; re-run with --install to npm install it"))

    # 2. optional install, then re-detect
    if not exe and args.install:
        ok, detail = do_install()
        rows.append((PASS if ok else FAIL, "npm install -g %s" % NPM_PACKAGE,
                     detail))
        if ok:
            exe = find_cli()
            if not exe:
                prefix = npm_prefix()
                rows.append((FAIL, "codegraph on PATH after install",
                             "installed but not resolvable; put %s on PATH and "
                             "open a new terminal" % (prefix or "<npm prefix>")))

    # 3. version vs the measured baseline
    installed = None
    minimum = parse_version(args.min_version)
    state = "missing"
    if exe:
        installed, problem = read_version(exe)
        if installed:
            state = version_state(installed, minimum)
            rows.append((PASS if state == "ok" else FAIL, "version",
                         "%s (minimum %s)" % (
                             ".".join(str(p) for p in installed),
                             ".".join(str(p) for p in minimum) if minimum else "-")))
        else:
            state = "outdated"
            rows.append((FAIL, "version", problem or "unparsable version output"))

    # 4. supported MCP agent ids (a bad target id prints the whole list)
    if args.targets and exe:
        ids, problem = read_targets(exe)
        payload["targets"] = ids
        if ids:
            rows.append((PASS, "MCP targets", ", ".join(ids)))
            if "dsh" in ids:
                rows.append((PASS, "DeepSeek Harness target", "supported"))
            else:
                rows.append((WARN, "DeepSeek Harness target",
                             "no `dsh` id in this build, so it cannot wire the "
                             "harness automatically; drive the CLI by hand"))
                warnings += 1
        else:
            rows.append((WARN, "MCP targets", problem))
            warnings += 1

    # 5. index action (mutating) - a failure here must not be masked by step 3
    action_failed = False
    if exe and (args.sync or args.index):
        ok, detail = do_index(exe, project, rebuild=args.index)
        rows.append((PASS if ok else FAIL,
                     "index" if args.index else "sync", detail))
        action_failed = not ok
        args.status = True

    # 6. index state (slow; opt-in only - never put this in an automatic gate)
    if args.status and exe:
        summary, problem = read_status(exe, project)
        payload["index"] = summary
        if summary:
            if summary.get("initialized"):
                rows.append((PASS, "index present",
                             "%s files / %s nodes / %s edges / %s" % (
                                 summary.get("file_count"),
                                 summary.get("node_count"),
                                 summary.get("edge_count"),
                                 format_size(summary.get("db_size_bytes")))))
            else:
                rows.append((FAIL, "index present",
                             "no .codegraph/ in this project; run --index to "
                             "build one"))
            for level, message in status_warnings(summary):
                if level != FAIL:
                    warnings += 1
                rows.append((level, "index health", message))
        else:
            rows.append((WARN, "index health", problem))
            warnings += 1

    # 7. verdict: decide() sets the baseline, then any FAIL row downgrades it.
    # A row printing FAIL while the process exits 0 is exactly the false signal
    # this repo bans, so the two can never disagree.
    code, error, hint = decide(args, exe is not None, state)
    if not args.json:
        print("== LSDK CodeGraph check ==")
        print("repo root: %s" % REPO_ROOT)
    failures = report(rows, echo=not args.json)
    if code == 0 and (failures or action_failed):
        code = 1
        error = error or "one or more checks failed"
        hint = hint or "fix the FAIL rows above, then re-run"
    verdict = {0: "ready", 1: "not ready", 2: "environment error"}[code]

    if args.json:
        print(json.dumps({
            "ok": code == 0,
            "output": dict(payload,
                           installed_version=(
                               ".".join(str(p) for p in installed)
                               if installed else None),
                           failed=failures,
                           warnings=warnings),
            "error": error,
            "hint": hint,
        }, ensure_ascii=False))
    else:
        print("== result: %s (%d FAIL, %d warning(s)) ==" % (
            verdict, failures, warnings))
        if hint:
            print("  hint: %s" % hint)
    return code


if __name__ == "__main__":
    sys.dont_write_bytecode = True     # never leave __pycache__ in the skill tree
    sys.exit(main())
