#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_assets.py - the byte-level truth about the assets that cost flash.

The board ships 259 KB of boot frame, 526 KB of GIF and 1.8 MB of dex data. None
of that is reviewable by reading C, so the only honest check is mechanical:

  1. every asset listed in .agents/tools/assets/manifest.json exists with the recorded
     size and hash (a silent edit to generated data is a rendered difference
     nobody diffs in a pull request);
  2. every *generated* asset is produced again from its source by its logged
     command and compared byte for byte - this is what turns "we think this is
     reproducible" into a fact;
  3. every tracked asset file is registered, so a new 300 KB blob cannot land
     without someone writing down where it came from;
  4. sources are tracked too - a manifest that points at an uncommitted file
     proves nothing on a fresh clone.

Outcome is one line per asset plus a summary. `pinned` assets (no source in the
repo) print WARN and still pass: hiding a gap behind a red gate would just make
people delete the gate, so the gap is required to have a written explanation
instead.

Exit codes: 0 all good (warnings allowed), 1 a check failed.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
MANIFEST = os.path.join(ROOT, ".agents", "tools", "assets", "manifest.json")
GENERATED_MARK = "GENERATED FILE - do not edit by hand"
# Files whose extension marks them as converted payload rather than source. Any
# tracked file with one of these extensions must be in the manifest.
ASSET_SUFFIXES = (".rgb565", ".bin", ".png", ".gif")


def rel(path):
    return path.replace(ROOT + os.sep, "").replace(os.sep, "/")


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def tracked_files():
    """Tracked paths under examples/ - git is the registry of record."""
    proc = subprocess.run(["git", "ls-files", "examples"], cwd=ROOT,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("git ls-files failed: %s" % proc.stderr.strip()[:400])
    return set(proc.stdout.splitlines())


def check_manifest(entry, tracked, problems, warnings, in_repo=True):
    eid = entry.get("id", "<no id>")
    path = entry.get("path")
    kind = entry.get("kind")
    if not path:
        problems.append("%s: no path" % eid)
        return
    if kind not in ("generated", "pinned", "source", "payload"):
        problems.append("%s: unknown kind %r" % (eid, kind))
        return
    full = os.path.join(ROOT, path)
    if not os.path.isfile(full):
        problems.append("%s: missing file %s" % (eid, path))
        return
    # Git has no opinion about a file outside the repository; the repository
    # manifest only ever names files inside it, so this branch is for callers
    # that point the gate at a manifest of their own (tests, one-off audits).
    if in_repo and path not in tracked:
        problems.append("%s: %s is not tracked by git" % (eid, path))
    data = read_bytes(full)
    if entry.get("bytes") != len(data):
        problems.append("%s: %d B on disk, manifest says %s"
                        % (eid, len(data), entry.get("bytes")))
    if entry.get("sha256") != sha256(data):
        problems.append("%s: sha256 does not match (%s)" % (eid, sha256(data)[:16]))
    source = entry.get("source")
    if source:
        if not os.path.isfile(os.path.join(ROOT, source)):
            problems.append("%s: source %s is missing" % (eid, source))
        elif in_repo and source not in tracked:
            problems.append("%s: source %s is not tracked by git" % (eid, source))
    if kind == "pinned":
        if not entry.get("gap"):
            problems.append("%s: pinned without a 'gap' explanation" % eid)
        else:
            # The gap must be a sentence, not a shrug: "unknown" tells the next
            # reader nothing about whether the file can be regenerated.
            if len(entry["gap"].split()) < 6:
                problems.append("%s: the gap note is too short to be useful" % eid)
            warnings.append("%s: pinned (%s)" % (eid, entry["gap"][:80]))
    if kind == "source" and entry.get("producer"):
        problems.append("%s: kind=source must not name a producer" % eid)


def regenerate(entry, problems):
    """Run the logged command into a temp file and compare bytes."""
    eid = entry["id"]
    argv = list(entry.get("producer") or [])
    if not argv:
        problems.append("%s: generated without a producer command" % eid)
        return
    tmp = tempfile.mktemp(suffix=os.path.splitext(entry["path"])[1])
    try:
        if argv[0].endswith(".py"):
            cmd = [sys.executable, argv[0]]
        else:
            cmd = [argv[0]]
        for arg in argv[1:]:
            cmd.append(arg.replace("{source}", entry.get("source") or "")
                           .replace("{tmp}", tmp).replace("{path}", entry["path"]))
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            problems.append("%s: producer failed (%d): %s"
                            % (eid, proc.returncode,
                               (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ""))
            return
        if not os.path.isfile(tmp):
            problems.append("%s: producer wrote no file to {tmp}" % eid)
            return
        want = sha256(read_bytes(os.path.join(ROOT, entry["path"])))
        got = sha256(read_bytes(tmp))
        if want != got:
            problems.append("%s: regenerated bytes differ from the committed file "
                            "(%s vs %s)" % (eid, got[:16], want[:16]))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def unregistered_assets(tracked, registered, problems):
    """A tracked payload file that nobody explained is exactly the rot to stop."""
    for path in sorted(tracked):
        if not path.endswith(ASSET_SUFFIXES):
            continue
        if path in registered:
            continue
        # Component libraries ship their own example images; only this board's
        # tree is under audit.
        if not path.startswith("examples/L_CT4IT02_1698W/"):
            continue
        problems.append("unregistered asset: %s (add it to .agents/tools/assets/manifest.json)"
                        % path)


def unregistered_generated(registered, problems):
    """Any tracked C file carrying the generated marker must be in the manifest."""
    proc = subprocess.run(["git", "grep", "-l", GENERATED_MARK, "--",
                           "examples/L_CT4IT02_1698W/demo"], cwd=ROOT,
                          capture_output=True, text=True)
    if proc.returncode not in (0, 1):
        problems.append("git grep failed: %s" % proc.stderr.strip()[:200])
        return
    for line in proc.stdout.splitlines():
        if line.strip() and line.strip() not in registered:
            problems.append("generated file not in the manifest: %s" % line.strip())


def main(argv=None):
    argv = argv or sys.argv[1:]
    if "--json" in argv:
        as_json = True
        argv = [a for a in argv if a != "--json"]
    else:
        as_json = False
    manifest_path = MANIFEST
    if argv and not argv[0].startswith("-"):
        manifest_path = os.path.abspath(argv[0])
    if not os.path.isfile(manifest_path):
        print("FAIL: no manifest at %s" % rel(manifest_path))
        return 1
    try:
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.loads(fh.read())
    except ValueError as exc:
        print("FAIL: %s is not valid JSON: %s" % (rel(manifest_path), exc))
        return 1
    entries = manifest.get("assets") or []
    problems, warnings = [], []
    seen = set()
    if not entries:
        problems.append("manifest lists no assets")
    tracked = tracked_files()
    in_repo = os.path.abspath(manifest_path) == os.path.abspath(MANIFEST)
    for entry in entries:
        if entry.get("id") in seen:
            problems.append("duplicate id: %s" % entry.get("id"))
        seen.add(entry.get("id"))
        check_manifest(entry, tracked, problems, warnings, in_repo)
        if entry.get("kind") == "generated":
            regenerate(entry, problems)
    # The registry rules are about *this* tree, so they only run for the
    # repository manifest: an audit copy elsewhere lists a subset on purpose.
    if in_repo:
        registered = {e.get("path") for e in entries}
        registered |= {e.get("source") for e in entries if e.get("source")}
        unregistered_assets(tracked, registered, problems)
        unregistered_generated(registered, problems)

    if as_json:
        print(json.dumps({"assets": len(entries), "problems": problems,
                          "warnings": warnings}, ensure_ascii=False, indent=2))
    else:
        for entry in entries:
            print("  %-22s %-9s %9s B  %s" % (entry.get("id"), entry.get("kind"),
                                              entry.get("bytes"), entry.get("path")))
        for warning in warnings:
            print("[WARN] %s" % warning)
        for problem in problems:
            print("[FAIL] %s" % problem)
        print("== assets: %d checked, %d problem(s), %d warning(s) =="
              % (len(entries), len(problems), len(warnings)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
