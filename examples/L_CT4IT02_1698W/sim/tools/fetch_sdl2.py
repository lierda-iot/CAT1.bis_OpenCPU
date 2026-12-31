#!/usr/bin/env python3
"""Prepare the SDL2 development package for the host simulator.

Two sources, in this order:

  1. ``tools/sdl2/sdl2-<ver>-win64.zip`` -- in the repository, see
     ``tools/sdl2/PROVENANCE.md``.  Unpacked with ``zipfile``: no network, no
     ``tar``, no 7z.  This is the normal first run.
  2. the network: ``mingw-w64-x86_64-SDL2`` from repo.msys2.org, then the
     libsdl.org ``SDL2-devel-<ver>-mingw.tar.gz`` as a fallback.  Only needed
     when someone has ``sim/`` without the repository archive.

The result always lands in ``sim/third_party/sdl2``; that unpacked tree is
gitignored (plan D7: the vendor archive may be checked in, the unpacked binary
tree may not).  ``build.py`` picks it up through ``sdl_available()``; ``run.py``
calls ``ensure_sdl2()`` before a windowed or demo run.

Exit codes: 0 ok (including "already present"), 2 no archive / no network /
bad zip.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = SIM_DIR.parents[2]
DEST = SIM_DIR / "third_party" / "sdl2"
STAGING = SIM_DIR / "third_party" / "_staging"
ARCHIVE_DIR = REPO_ROOT / "tools" / "sdl2"
LOCK = SIM_DIR / "third_party" / ".sdl2.lock"

# version present in the mingw64 repository on 2026-11-27; override with
# --version when a newer one is published.
DEFAULT_MSYS_VERSION = "2.32.10-1"
ARCHIVE_NAME = "sdl2-%s-win64.zip" % DEFAULT_MSYS_VERSION
# Written down when the archive was packed (tools/sdl2/PROVENANCE.md).
ARCHIVE_SHA256 = {
    "sdl2-2.32.10-1-win64.zip":
        "83db6d26cc0531bd6317bbdeb78980477d46b9beab0034dce6cd89e7b9ebe7c3",
}
MSYS_SHA256 = {
    "2.32.10-1": "5991afbcfeb2f8b838ab80b2270d713a727199ca392715677a7c1931a0d9ecef",
}
MSYS_URL = (
    "https://repo.msys2.org/mingw/mingw64/"
    "mingw-w64-x86_64-SDL2-{version}-any.pkg.tar.zst"
)
SDL_ORG_URL = "https://www.libsdl.org/release/SDL2-devel-{version}-mingw.tar.gz"
GH_API = "https://api.github.com/repos/libsdl-org/SDL/releases?per_page=40"


def already_present() -> bool:
    return (
        (DEST / "include" / "SDL2" / "SDL.h").is_file()
        and (DEST / "lib").is_dir()
        and (DEST / "bin" / "SDL2.dll").is_file()
    )


def _tree_ok(root: Path) -> bool:
    """The three things the window backend actually links against."""
    return (
        (root / "include" / "SDL2" / "SDL.h").is_file()
        and (root / "lib" / "libSDL2.dll.a").is_file()
        and (root / "bin" / "SDL2.dll").is_file()
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --------------------------------------------------------------------------
# The archive that ships in the repository
# --------------------------------------------------------------------------

def archive_path(archives_dir: Path | None = None) -> Path | None:
    """The pinned repo archive, or None when it is missing or not the one we pinned."""
    folder = ARCHIVE_DIR if archives_dir is None else archives_dir
    path = folder / ARCHIVE_NAME
    if not path.is_file():
        return None
    want = ARCHIVE_SHA256.get(ARCHIVE_NAME)
    if want is not None and _sha256(path) != want:
        print(f"[sdl2] {path.name}: sha256 differs from the pin in fetch_sdl2.py; "
              f"not using it", file=sys.stderr)
        return None
    return path


def _swap_in(new_tree: Path) -> None:
    """Put new_tree at DEST, keeping the old tree until the move succeeded."""
    DEST.parent.mkdir(parents=True, exist_ok=True)
    old = DEST.with_name(DEST.name + ".old-%d" % os.getpid())
    shutil.rmtree(old, ignore_errors=True)
    had_old = DEST.exists()
    if had_old:
        DEST.rename(old)
    try:
        new_tree.rename(DEST)
    except OSError:
        if had_old:
            old.rename(DEST)
        raise
    shutil.rmtree(old, ignore_errors=True)


def unpack_archive(archive: Path, quiet: bool = False) -> bool:
    """Unzip the repository archive into sim/third_party/sdl2, atomically."""
    stage = STAGING / ("unpack-%d" % os.getpid())
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)
    files = 0
    try:
        with zipfile.ZipFile(archive) as z:
            bad = z.testzip()
            if bad is not None:
                raise RuntimeError("corrupt member: %s" % bad)
            files = len(z.namelist())
            z.extractall(stage)
        if not _tree_ok(stage):
            raise RuntimeError("the zip lacks include/SDL2/SDL.h, lib/libSDL2.dll.a or bin/SDL2.dll")
        _swap_in(stage)
    except Exception as exc:                                   # noqa: BLE001 - report, do not raise
        print(f"[sdl2] cannot unpack {archive.name}: {exc}", file=sys.stderr)
        shutil.rmtree(stage, ignore_errors=True)
        return False
    finally:
        shutil.rmtree(STAGING, ignore_errors=True)
    if not quiet:
        try:
            shown = archive.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            shown = archive.name
        print(f"[sdl2] unpacked {shown} -> third_party/sdl2 ({files} files, no network)")
    return True


# --------------------------------------------------------------------------
# A lock, so two first runs cannot fight over third_party/sdl2
# --------------------------------------------------------------------------

def _acquire_lock(timeout: float = 120.0) -> bool:
    deadline = time.time() + timeout
    while True:
        try:
            LOCK.mkdir(parents=True)
            return True
        except FileExistsError:
            # A lock older than ten minutes is left by a run that was killed.
            try:
                if time.time() - LOCK.stat().st_mtime > 600:
                    shutil.rmtree(LOCK, ignore_errors=True)
                    continue
            except OSError:
                pass
            if time.time() > deadline:
                return False
            time.sleep(0.2)


def _release_lock() -> None:
    shutil.rmtree(LOCK, ignore_errors=True)


# --------------------------------------------------------------------------
# The entry point callers use
# --------------------------------------------------------------------------

def ensure_sdl2(allow_network: bool = True, quiet: bool = False,
                version: str | None = None, sdl_org_only: bool = False) -> int:
    """Make sim/third_party/sdl2 usable; 0 when it is, 2 when it is not."""
    if already_present():
        return 0
    if not _acquire_lock():
        # Somebody else is preparing it right now: give them a moment to finish.
        for _ in range(50):
            time.sleep(0.2)
            if already_present():
                return 0
        return 2
    try:
        if already_present():
            return 0
        if not sdl_org_only and (version is None or version == DEFAULT_MSYS_VERSION):
            arc = archive_path()
            if arc is not None and unpack_archive(arc, quiet=quiet):
                return 0
        if not allow_network:
            return 2
        return _download(version or DEFAULT_MSYS_VERSION, sdl_org_only, quiet)
    finally:
        _release_lock()


# --------------------------------------------------------------------------
# The network path
# --------------------------------------------------------------------------

def curl_get(url: str, dest: Path, max_time: int = 300) -> bool:
    curl = shutil.which("curl")
    if curl:
        proc = subprocess.run([curl, "-sL", "--fail", "--max-time", str(max_time),
                               "-o", str(dest), url], capture_output=True, text=True)
        return proc.returncode == 0 and dest.is_file() and dest.stat().st_size > 0
    try:
        with urllib.request.urlopen(urllib.request.Request(
                url, headers={"User-Agent": "lsdk-sim-fetch"}), timeout=60) as resp:
            dest.write_bytes(resp.read())
        return True
    except Exception:
        return False


def download(url: str, dest: Path) -> bool:
    """Try one straight request, then 512 KiB ranges.

    Measured 2026-11-27: a single request for a larger archive stalled at byte 0
    for ten minutes while ranged requests of the same URL completed.
    """
    print(f"[sdl2] GET {url}", flush=True)
    if curl_get(url, dest):
        print(f"[sdl2] got {dest.stat().st_size >> 10} KiB", flush=True)
        return True
    dest.unlink(missing_ok=True)

    total = content_length(url)
    if total <= 0:
        print("[sdl2] cannot determine size; giving up on this mirror", file=sys.stderr)
        return False
    print(f"[sdl2] stream stalled, retrying {total >> 20} MiB in 512 KiB ranges", flush=True)
    parts: list[Path] = []
    chunk = 1 << 19
    done = 0
    while done < total:
        end = min(done + chunk, total) - 1
        part = dest.parent / f".part-{done:09d}"
        ok = False
        for _ in range(3):
            if curl_get(url, part, max_time=120) or ranged_get(url, part, done, end):
                if part.is_file() and part.stat().st_size == end - done + 1:
                    ok = True
                    break
        if not ok:
            for p in parts:
                p.unlink(missing_ok=True)
            print(f"[sdl2] range {done}-{end} failed", file=sys.stderr)
            return False
        parts.append(part)
        done = end + 1
    with dest.open("wb") as out:
        for part in parts:
            with part.open("rb") as src:
                shutil.copyfileobj(src, out)
            part.unlink()
    print(f"[sdl2] got {dest.stat().st_size >> 10} KiB in ranges", flush=True)
    return True


def ranged_get(url: str, dest: Path, start: int, end: int) -> bool:
    curl = shutil.which("curl")
    if not curl:
        return False
    proc = subprocess.run([curl, "-sL", "--fail", "--max-time", "120",
                           "-r", f"{start}-{end}", "-o", str(dest), url],
                          capture_output=True, text=True)
    return proc.returncode == 0 and dest.is_file() and dest.stat().st_size == end - start + 1


def content_length(url: str) -> int:
    curl = shutil.which("curl")
    if not curl:
        return 0
    proc = subprocess.run([curl, "-sIL", "--max-time", "60", url],
                          capture_output=True, text=True)
    size = 0
    for line in proc.stdout.splitlines():
        if line.lower().startswith("content-length:"):
            size = int(line.split(":", 1)[1].strip())
    return size


def _extract_tar(path: Path, into: Path) -> None:
    """Extract into a folder that is not the download folder (the archive must survive)."""
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["tar", "-xf", str(path), "-C", str(into)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"extract failed: {(proc.stderr or proc.stdout)[:300]}")


def _stage_package(root: Path, stage: Path) -> Path:
    """Copy an extracted package root (mingw64/ or x86_64-w64-mingw32/) into stage."""
    if (root / "include").is_dir() and (root / "lib").is_dir() and (root / "bin").is_dir():
        shutil.copytree(root, stage, dirs_exist_ok=True)
    else:
        raise RuntimeError("unexpected package layout: %s" % root)
    return stage


def _download(version: str, sdl_org_only: bool, quiet: bool) -> int:
    """Network path: MSYS2 package first, libsdl.org tarball as the fallback."""
    problems: list[str] = []
    attempts: list[tuple[str, str, Path]] = []   # (label, archive name, url)
    if not sdl_org_only:
        attempts.append(("MSYS2", MSYS_URL.format(version=version).rsplit("/", 1)[-1],
                         MSYS_URL.format(version=version)))
    sdl_org_version = version.split("-", 1)[0]
    attempts.append(("libsdl.org", "SDL2-devel-%s-mingw.tar.gz" % sdl_org_version,
                     SDL_ORG_URL.format(version=sdl_org_version)))

    for label, name, url in attempts:
        try:
            if not quiet:
                print(f"[sdl2] fetching SDL2 from {label} ...", flush=True)
            STAGING.mkdir(parents=True, exist_ok=True)
            archive = STAGING / name
            if not download(url, archive):
                raise RuntimeError("download failed")
            want = MSYS_SHA256.get(version) if label == "MSYS2" else None
            if want is not None and _sha256(archive) != want:
                raise RuntimeError("sha256 differs from the pin for this version")
            into = STAGING / "extracted"
            _extract_tar(archive, into)
            if label == "MSYS2":
                root = into / "mingw64"
            else:
                roots = [p for p in into.iterdir() if p.is_dir()]
                if len(roots) != 1:
                    raise RuntimeError("unexpected tar layout")
                root = roots[0] / "x86_64-w64-mingw32"
            stage = _stage_package(root, STAGING / ("out-%s" % label.replace(".", "")))
            if not _tree_ok(stage):
                raise RuntimeError("package lacks SDL2.dll / libSDL2.dll.a / SDL.h")
            _swap_in(stage)
            if not quiet:
                files = sum(1 for p in DEST.rglob("*") if p.is_file())
                print(f"[sdl2] installed SDL2 {version} into third_party/sdl2 "
                      f"({files} files, from {label})")
            return 0
        except Exception as exc:                              # noqa: BLE001 - try the next mirror
            problems.append("%s: %s" % (label, exc))
            print(f"[sdl2] {label} failed: {exc}", file=sys.stderr)
        finally:
            shutil.rmtree(STAGING, ignore_errors=True)

    print("[sdl2] error: " + "; ".join(problems), file=sys.stderr)
    return 2


def latest_sdl2_version() -> str:
    req = urllib.request.Request(GH_API, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "lsdk-sim-fetch"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.load(resp)
    for release in releases:
        tag = release.get("tag_name", "")
        if tag.startswith("release-2."):
            return tag.split("-", 1)[1]
    raise RuntimeError("no SDL2 release found")


# --------------------------------------------------------------------------
# Command line and selftest
# --------------------------------------------------------------------------

def selftest() -> int:
    """No network: the pinned archive is the one in tools/sdl2, a tampered copy is refused."""
    arc = ARCHIVE_DIR / ARCHIVE_NAME
    assert arc.is_file(), "missing %s" % arc
    assert _sha256(arc) == ARCHIVE_SHA256[ARCHIVE_NAME], "tools/sdl2 archive sha256 differs from the pin"
    with zipfile.ZipFile(arc) as z:
        names = set(z.namelist())
        for need in ("include/SDL2/SDL.h", "lib/libSDL2.dll.a", "bin/SDL2.dll"):
            assert need in names, need
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        bogus = Path(folder) / ARCHIVE_NAME
        data = bytearray(arc.read_bytes())
        data[len(data) // 2] ^= 0xFF
        bogus.write_bytes(bytes(data))
        assert archive_path(Path(folder)) is None, "a tampered archive was accepted"
    print("[sdl2] selftest ok: archive sha256 matches the pin, has the three files, "
          "a tampered copy is refused")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="prepare SDL2 for the host simulator")
    ap.add_argument("--version", default=DEFAULT_MSYS_VERSION,
                    help="MSYS2 package version (default: %s)" % DEFAULT_MSYS_VERSION)
    ap.add_argument("--sdl-org", action="store_true",
                    help="fetch from libsdl.org only (skip the MSYS2 package)")
    ap.add_argument("--force", action="store_true",
                    help="prepare again even when third_party/sdl2 is already there")
    ap.add_argument("--offline", action="store_true",
                    help="only use tools/sdl2's zip, never the network")
    ap.add_argument("--selftest", action="store_true",
                    help="check the pinned archive without touching the network")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if already_present() and not args.force:
        print(f"[sdl2] already present in {DEST.relative_to(SIM_DIR)}")
        return 0
    if args.force:
        shutil.rmtree(DEST, ignore_errors=True)
    code = ensure_sdl2(allow_network=not args.offline, version=args.version,
                       sdl_org_only=args.sdl_org)
    if code != 0:
        print("[sdl2] error: SDL2 is not available; the simulator still builds headless. "
              "Restore tools/sdl2/*.zip or rerun when online.", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
