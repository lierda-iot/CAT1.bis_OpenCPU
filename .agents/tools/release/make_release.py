#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Release discipline for the LSDK AI assets (`.agents/`).

What it does
    --build      pack `.agents/` into `dist/lsdk-agents-<version>.tar.gz` and
                 write the root manifest `release.json` (sha256 / size / file
                 count / every skill version)
    --check      verify that the manifest still matches the tree and, when the
                 package exists, that its sha256 and size still match
    --dry-run    compute everything, write nothing
    --json       machine readable output (`ok` / `output` / `error` / `hint`)

Why it exists: a colleague who gets the skill package must be able to verify
*what version* they hold and *whether it is intact*; and a skill whose
`version` moved without a new release must be detected by a machine, not by
memory (V2 plan P0-3, using the release.json discipline).

Values that are not facts yet (`tag`, `publishedAt`) stay null: this repo is
mirrored over an internal git, there is no download URL to record.

Usage
    python .agents/tools/release/make_release.py --check
    python .agents/tools/release/make_release.py --build --dry-run
    python .agents/tools/release/make_release.py --build
    python .agents/tools/release/make_release.py --check --json

Exit codes
    0 ok   1 manifest/tree mismatch   2 usage or environment error
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import sys
import subprocess
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

SKILLS_DIR = ".agents/skills"
RELEASE_JSON = "release.json"
DIST_DIR = "dist"
SCHEMA = "lsdk-release/1"
# files that must never end up in the package
EXCLUDE_NAMES = {"__pycache__"}
SKILL_GLOB = "lsdk-"
VERSION_KEY = "version"
FRONT_MATTER = re.compile(r"^---\n(.*?)\n---\n", re.S)
KV = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$")


# --------------------------------------------------------------------------
# pure helpers
# --------------------------------------------------------------------------
def skill_dirs():
    """Return sorted skill directory names under `.agents/skills`."""
    base = os.path.join(REPO_ROOT, SKILLS_DIR)
    if not os.path.isdir(base):
        return []
    out = []
    for n in sorted(os.listdir(base)):
        if n.startswith(SKILL_GLOB) and os.path.isfile(
                os.path.join(base, n, "SKILL.md")):
            out.append(n)
    return out


def skill_versions():
    """Return {skill: version} read from each SKILL.md front-matter."""
    versions = {}
    for name in skill_dirs():
        path = os.path.join(REPO_ROOT, SKILLS_DIR, name, "SKILL.md")
        with io.open(path, encoding="utf-8") as fh:
            text = fh.read()
        m = FRONT_MATTER.match(text)
        version = ""
        if m:
            for line in m.group(1).splitlines():
                kv = KV.match(line)
                if kv and kv.group(1) == VERSION_KEY:
                    version = kv.group(2).strip()
        versions[name] = version
    return versions


def package_files():
    """Every file that belongs to the package, repo-relative and sorted.

    Deterministic order matters: the manifest is a contract, and two runs on
    the same tree must produce the same list.
    """
    base = os.path.join(REPO_ROOT, ".agents")
    out = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in EXCLUDE_NAMES and not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), REPO_ROOT)
            out.append(rel.replace("\\", "/"))
    return sorted(out)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_package(dest_rel, files):
    """Write a deterministic tar.gz of `files`; return (sha256, size, count)."""
    dest = os.path.join(REPO_ROOT, dest_rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for rel in files:
            full = os.path.join(REPO_ROOT, rel)
            data = open(full, "rb").read()
            info = tarfile.TarInfo(rel)
            info.size = len(data)
            info.mtime = 0            # reproducible builds
            info.mode = 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    # gzip without mtime -> the same tree always yields the same digest
    with open(dest, "wb") as out, gzip.GzipFile(filename="", mode="wb",
                                               fileobj=out, mtime=0) as gz:
        gz.write(raw)
    return sha256_of(dest), os.path.getsize(dest), len(files)


def manifest_body(version, files, versions, pkg):
    return {
        "schemaVersion": SCHEMA,
        "version": version,
        "tag": None,
        "publishedAt": None,
        "generatedBy": ".agents/tools/release/make_release.py",
        "skills": {"count": len(versions),
                   "versions": dict(sorted(versions.items()))},
        "package": {"path": pkg["path"], "sha256": pkg["sha256"],
                    "size": pkg["size"], "file_count": pkg["file_count"]},
        "files": files,
    }


def _git_ignored(rel_path):
    """True when git ignores this path (so a clone will not have it)."""
    try:
        proc = subprocess.run(["git", "check-ignore", "-q", rel_path],
                              cwd=REPO_ROOT, capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def read_manifest():
    path = os.path.join(REPO_ROOT, RELEASE_JSON)
    if not os.path.isfile(path):
        return None
    try:
        with io.open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (ValueError, OSError):
        return None


def do_check(manifest):
    """Return (ok, problems, files, versions) for the manifest vs the tree."""
    files = package_files()
    versions = skill_versions()
    if manifest is None:
        return False, ["release.json missing; run: python .agents/tools/release/make_release.py --build"], files, versions
    problems = []
    if not versions:
        problems.append("no skill found under %s" % SKILLS_DIR)
    recorded = (manifest.get("skills") or {}).get("versions") or {}
    for name, ver in sorted(versions.items()):
        if name not in recorded:
            problems.append("release.json: no version recorded for %s" % name)
        elif recorded[name] != ver:
            problems.append("release.json: %s recorded %r != SKILL.md %r"
                            % (name, recorded[name], ver))
    for name in sorted(recorded):
        if name not in versions:
            problems.append("release.json: unknown skill %s" % name)
    if (manifest.get("skills") or {}).get("count") not in (None, len(versions)):
        problems.append("release.json: skills.count %r != %d"
                        % ((manifest.get("skills") or {}).get("count"), len(versions)))
    m_files = manifest.get("files") or []
    if m_files != files:
        missing = [f for f in files if f not in m_files]
        extra = [f for f in m_files if f not in files]
        problems.append("release.json: file list differs (missing=%s, extra=%s)"
                        % (missing, extra))
    pkg = manifest.get("package") or {}
    pkg_path = pkg.get("path")
    if pkg_path:
        full = os.path.join(REPO_ROOT, pkg_path)
        if not os.path.isfile(full):
            # `dist/` is gitignored: the tarball only ever exists on the
            # machine that built it. Absent there means "not built yet here",
            # not "the manifest is wrong" - the file list and versions above
            # are the parts every checkout can verify.
            if not _git_ignored(pkg_path):
                problems.append("package missing: %s" % pkg_path)
        else:
            actual = sha256_of(full)
            if actual != pkg.get("sha256"):
                problems.append("package sha256 %s != manifest %s"
                                % (actual[:12], str(pkg.get("sha256"))[:12]))
            if os.path.getsize(full) != pkg.get("size"):
                problems.append("package size %d != manifest %r"
                                % (os.path.getsize(full), pkg.get("size")))
    return (not problems), problems, files, versions


# --------------------------------------------------------------------------
# actions
# --------------------------------------------------------------------------
def do_build(version, dry_run=False):
    files = package_files()
    versions = skill_versions()
    if not versions:
        return None, "no skill found under %s" % SKILLS_DIR
    pkg_path = "%s/lsdk-agents-%s.tar.gz" % (DIST_DIR, version)
    if dry_run:
        pkg = {"path": pkg_path, "sha256": None, "size": None,
               "file_count": len(files)}
    else:
        sha, size, count = build_package(pkg_path, files)
        pkg = {"path": pkg_path, "sha256": sha, "size": size,
               "file_count": count}
    if not dry_run:
        body = manifest_body(version, files, versions, pkg)
        with io.open(os.path.join(REPO_ROOT, RELEASE_JSON), "w",
                     encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(body, ensure_ascii=False, indent=2) + "\n")
    return pkg, ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="verify release.json against the tree")
    ap.add_argument("--build", action="store_true",
                    help="pack .agents/ and (re)write release.json")
    ap.add_argument("--dry-run", action="store_true",
                    help="compute without writing anything")
    ap.add_argument("--set-version", default=None,
                    help="release version to record (default: keep current)")
    ap.add_argument("--json", action="store_true", help="machine readable output")
    args = ap.parse_args(argv)

    manifest = read_manifest()
    version = args.set_version or (
        (manifest or {}).get("version") or "1.0.0")

    if args.check or not args.build:
        ok, problems, files, versions = do_check(manifest)
        res = {"ok": ok,
               "output": {"version": version, "skills": versions,
                          "files": len(files),
                          "package": (manifest or {}).get("package")},
               "error": "" if ok else "release.json does not match the tree",
               "hint": "" if ok else "python .agents/tools/release/make_release.py --build"}
        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print("== make_release --check: %d skills, %d files =="
                  % (len(versions), len(files)))
            for p in problems:
                print("  - %s" % p)
            print("== result: %s ==" % ("PASS" if ok else "FAIL (%d)" % len(problems)))
            if not ok:
                print("  hint: %s" % res["hint"])
        return 0 if ok else 1

    pkg, err = do_build(version, args.dry_run)
    if err:
        res = {"ok": False, "output": {}, "error": err,
               "hint": "run from the repository root"}
        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print("FAIL: %s" % err)
        return 2
    files = package_files()
    versions = skill_versions()
    res = {"ok": True,
           "output": {"version": version, "skills": versions,
                      "files": len(files), "package": pkg,
                      "written": [] if args.dry_run
                      else [pkg["path"], RELEASE_JSON]},
           "error": "", "hint": ""}
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("== make_release --build%s: version %s, %d skills, %d files =="
              % (" (dry-run)" if args.dry_run else "", version,
                 len(versions), len(files)))
        if args.dry_run:
            print("  [would write] %s" % pkg["path"])
            print("  [would write] %s" % RELEASE_JSON)
        else:
            print("  [write] %s (%d bytes, sha256 %s)"
                  % (pkg["path"], pkg["size"], pkg["sha256"][:16]))
            print("  [write] %s" % RELEASE_JSON)
    return 0


if __name__ == "__main__":
    sys.exit(main())
