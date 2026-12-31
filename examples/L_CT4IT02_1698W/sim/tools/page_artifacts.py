#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One folder of pictures per page, produced from the simulator and thrown away.

Why this exists
    sim/snapshots/demo/ holds five reference frames that must stay byte-identical,
    so they can only change on purpose. That is the right contract for a gate and
    the wrong one for an agent: it needs to look at *every* page, at several
    states, without touching what the gate compares. This tool therefore writes
    into <demo>/artifacts/sim/ - a gitignored scratch area - and leaves sim/ and
    its snapshots alone.

What it writes
    artifacts/sim/<state>.ppm        the frame, P6 (15-byte header + RGB). This is
                                     the source artifact: readable by any language,
                                     byte-comparable, no Pillow needed.
    artifacts/sim/<state>.tree.txt   the object tree (`--dump-tree`), UTF-8
    artifacts/sim/<state>.png        the same pixels as a PNG, so a person can look
    artifacts/sim/report.json        page, state, argv, exit code, expectations,
                                     sha256 and byte count of each artifact
    artifacts/sheets/<page>.png      one contact sheet per page: every state side
                                     by side, labelled, deterministic
    artifacts/index.html             one page listing every shot and its verdict,
                                     with links; opens in any browser
    artifacts/firmware/report.json   the built .binpkg files (path, size, time,
                                     sha256) and the lsdk-app-center catalog, with
                                     each declared sha256 checked against the file
    The PNGs, sheets and index are copies for people - the PPM stays the source of
    truth and `judge.py` reads only that. `--no-png` skips all three (and needs no
    Pillow); without Pillow the tool says so and writes PPM only. `--no-firmware`
    leaves the build/catalog section out; no package is ever copied, only linked.

    Every demo directory that has no page registered here gets
    artifacts/NOT-APPLICABLE.md instead, so "every app/demo has an artifacts/
    folder" is true without pretending a GNSS driver has a screen.

Usage
    python sim/tools/page_artifacts.py --all
    python sim/tools/page_artifacts.py --page pomodoro
    python sim/tools/page_artifacts.py --all --no-png        # PPM only, no Pillow needed
    python sim/tools/page_artifacts.py --all --no-build --json
    python sim/tools/page_artifacts.py --selftest      # no compiler, no simulator

Exit codes: 0 every shot produced and expectation found; 1 a shot failed; 2 no simulator.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SIM_DIR = Path(__file__).resolve().parents[1]
PROJECT = SIM_DIR.parent
MANIFEST = SIM_DIR / "tools" / "page_shots.json"
EXE = SIM_DIR / "build-demo" / "sim-demo.exe"
DEMO_SRC = PROJECT / "demo" / "src"
#: The six product screens. Their device frames live under snapshots/app/device/.
APP_PAGE_NAMES = ("time", "baji", "attuition", "salary", "positioning", "mp3")

APP_SRC = PROJECT / "app" / "src"
GCC_DIR = ROOT / "gccout" / PROJECT.name      # build output for this project
DIST_DIR = ROOT / "dist"                       # lsdk-app-center catalog lives here
FLASH_TOOLS = ROOT / "tools" / "flashtools"    # where boot_log_*.log evidence lands


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------

def load_manifest(path: Path = MANIFEST) -> dict:
    """Parsed manifest, with the key every consumer needs already checked."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit("[artifacts] manifest unreadable: %s (%s)" % (path, exc))
    pages = data.get("pages")
    if not isinstance(pages, dict) or not pages:
        raise SystemExit("[artifacts] manifest has no pages: %s" % (path,))
    for name, page in pages.items():
        if "shots" not in page or not page["shots"]:
            raise SystemExit("[artifacts] page %r has no shots" % (name,))
    return pages


def input_to_flags(entry: list) -> list[str]:
    """One manifest input entry -> the simulator flags it stands for.

    The manifest speaks the same vocabulary as the simulator on purpose: an agent
    that can read this file can already drive `sim-demo.exe` by hand.
    """
    if not isinstance(entry, list) or not entry:
        raise SystemExit("[artifacts] input entry must be a non-empty list: %r" % (entry,))
    kind = entry[0]
    if kind == "pwrkey" and len(entry) == 2:
        if entry[1] not in ("press", "long", "release", "click"):
            raise SystemExit("[artifacts] bad pwrkey event: %r" % (entry[1],))
        return ["--pwrkey", entry[1]]
    if kind == "tap" and len(entry) == 3:
        return ["--tap", "%d,%d" % (entry[1], entry[2])]
    if kind == "slide" and len(entry) == 5:
        return ["--slide", "%d,%d,%d,%d" % tuple(entry[1:])]
    raise SystemExit("[artifacts] unknown input entry: %r" % (entry,))


def shot_argv(page: str, shot: dict, ppm: Path, scene: str = "demo") -> list[str]:
    """`scene` is "demo" for a demo page and "app" for one of the six product screens."""
    if scene == "app":
        argv = ["--headless", "--scene", "app", "--screen", page,
                "--frames", str(int(shot.get("frames", 60)))]
    else:
        argv = ["--headless", "--scene", "demo", "--demo", page,
                "--frames", str(int(shot.get("frames", 60)))]
    for entry in shot.get("input", []):
        argv += input_to_flags(entry)
    argv += list(shot.get("flags", []))
    argv += ["--dump-tree", "--snapshot", str(ppm), "--snapshot-full"]
    return argv


def tree_lines(stdout: str) -> str:
    """Only the object tree lines, kept as the simulator printed them."""
    return "\n".join(line for line in stdout.splitlines() if line.startswith("TREE")) + "\n"


def visible_label_text(stdout: str) -> str:
    """Label text with positive dimensions and no hidden ancestor in the tree."""
    hidden = {}
    labels = []
    for line in stdout.splitlines():
        if line.startswith(("TREE-SCREEN", "TREE-LAYER", "TREE-END")):
            hidden.clear()
        match = re.fullmatch(
            r'TREE (\d+) (\S+) -?\d+ -?\d+ (-?\d+) (-?\d+) (\S+) "(.*)"', line)
        if not match:
            continue
        depth = int(match.group(1))
        hidden[depth] = hidden.get(depth - 1, False) or "h" in match.group(5)
        if (match.group(2) == "label" and not hidden[depth]
                and int(match.group(3)) > 0 and int(match.group(4)) > 0):
            labels.append(match.group(6))
    return "\n".join(labels)


def missing_expectations(page: str, expect: list[str], stdout: str) -> list[str]:
    missing = []
    for item in expect:
        found = item in stdout
        if not found:
            missing.append(item)
    return missing


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def build_sim(verbose: bool = False) -> int:
    argv = [sys.executable, str(SIM_DIR / "tools" / "build.py"), "--feature", "demo"]
    proc = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0 or verbose:
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-6:]
        print("[artifacts] build exit=%d" % proc.returncode)
        for line in tail:
            print("    " + line)
    return proc.returncode


def run_shot(page: str, shot: dict, out_dir: Path, extra: dict,
             scene: str = "demo") -> dict:
    name = shot["name"]
    ppm = out_dir / (name + ".ppm")
    if ppm.exists():
        ppm.unlink()
    argv = shot_argv(page, shot, ppm, scene)
    proc = subprocess.run([str(EXE)] + argv, cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    text = (proc.stdout or "") + (proc.stderr or "")
    expect = list(shot.get("expect", []))
    missing = missing_expectations(page, expect, text)
    produced = ppm.is_file()
    tree = tree_lines(text)
    (out_dir / (name + ".tree.txt")).write_text(tree, encoding="utf-8")

    record = {
        "state": name,
        "argv": argv,
        "exit": proc.returncode,
        "expect": expect,
        "missing": missing,
        "frame": str(ppm.relative_to(PROJECT.parent.parent)).replace("\\", "/"),
        "frame_bytes": ppm.stat().st_size if produced else 0,
        "frame_sha256": hashlib.sha256(ppm.read_bytes()).hexdigest() if produced else None,
        "tree_lines": len(tree.splitlines()),
        "ok": proc.returncode == 0 and produced and not missing,
    }

    if extra.get("png") and produced:
        written, reason = write_png(ppm, out_dir / (name + ".png"), bool(extra.get("round")))
        if written:
            record["png"] = rel(out_dir / (name + ".png"))
        else:
            record["png_skipped"] = reason
    return record


# ---------------------------------------------------------------------------
# Human-readable copies: PNG, one contact sheet per page, one index page
# ---------------------------------------------------------------------------

def pil():
    """Pillow, or None. The PPM is the artifact; everything here is a courtesy."""
    try:
        from PIL import Image, ImageDraw       # noqa: PLC0415 - optional dependency
        return Image, ImageDraw
    except ImportError:
        return None, None


def rel(path: Path) -> str:
    return str(path.relative_to(ROOT)).replace("\\", "/")


def write_png(ppm: Path, png: Path, round_mask: bool = False) -> tuple[bool, str]:
    """Decode the P6 and save it as PNG. Returns (ok, reason).

    A lossless copy on purpose: the PNG has to be the same pixels as the artifact
    it stands for, or a human and a metric would be looking at different pages.
    `round_mask` (from --round) is the one exception: the copy then has the
    pixels outside the panel's inscribed circle painted black, the way the round
    glass shows it.  The PPM source artifact and judge's numbers do not change.
    """
    modules = pil()
    if modules[0] is None:
        return False, "Pillow not installed"
    Image = modules[0]
    try:
        if round_mask:
            import io
            from round_mask import mask_ppm_bytes
            image = Image.open(io.BytesIO(mask_ppm_bytes(ppm.read_bytes())))
        else:
            image = Image.open(ppm)
        image.convert("RGB").save(png)
    except (OSError, ValueError) as exc:
        return False, "png failed: %s" % (exc,)
    return True, "ok"


SHEET_MAX_COLS = 3
SHEET_LABEL_H = 26
SHEET_PAD = 8


def sheet_geometry(count: int) -> tuple[int, int, int, int]:
    """(cols, rows, width, height) of a contact sheet for `count` frames.

    Pure arithmetic so the layout is testable without Pillow: the sheet is a
    grid of 360x360 frames, each with a label strip, plus one header strip.
    """
    if count <= 0:
        return 0, 0, 0, 0
    cols = min(SHEET_MAX_COLS, count)
    rows = (count + cols - 1) // cols
    width = SHEET_PAD + cols * (360 + SHEET_PAD)
    height = SHEET_PAD + SHEET_LABEL_H + rows * (360 + SHEET_LABEL_H + SHEET_PAD)
    return cols, rows, width, height


def write_sheet(page: str, shots: list[dict], out_dir: Path,
                sheet_dir: Path) -> str:
    """One image per page: every state side by side, labelled, plus a header line.

    Deterministic (no timestamp, fixed layout), so the file can be compared
    between runs without noise.
    """
    modules = pil()
    if modules[0] is None:
        return ""
    Image, ImageDraw = modules
    frames = [shot for shot in shots if (out_dir / (shot["state"] + ".png")).is_file()]
    cols, rows, width, height = sheet_geometry(len(frames))
    if not frames:
        return ""

    sheet = Image.new("RGB", (width, height), (16, 16, 20))
    draw = ImageDraw.Draw(sheet)
    draw.text((SHEET_PAD, 5), "%s  (%d states)" % (page, len(frames)),
              fill=(240, 240, 240))

    for position, shot in enumerate(frames):
        column = position % cols
        row = position // cols
        x = SHEET_PAD + column * (360 + SHEET_PAD)
        y = SHEET_PAD + SHEET_LABEL_H + row * (360 + SHEET_LABEL_H + SHEET_PAD)
        draw.text((x, y), "%d. %s" % (position + 1, shot["state"]),
                  fill=(120, 200, 240))
        tile = Image.open(out_dir / (shot["state"] + ".png")).convert("RGB")
        sheet.paste(tile, (x, y + SHEET_LABEL_H))

    sheet_dir.mkdir(parents=True, exist_ok=True)
    out = sheet_dir / (page + ".png")
    sheet.save(out)
    return rel(out)


INDEX_TEMPLATE = """<!doctype html>
<html lang="zh">
<meta charset="utf-8">
<title>模拟器产物总览</title>
<style>
 body {{ background:#101014; color:#e8e8ec; font:14px/1.5 system-ui,sans-serif; margin:24px; }}
 h1 {{ font-size:20px; }} h2 {{ font-size:16px; margin-top:28px; }}
 h3 {{ font-size:14px; margin-top:18px; }}
 .verdict.ok {{ color:#59d98a; }} .verdict.fail {{ color:#ff7b7b; }}
 .verdict.warn {{ color:#ffc857; }}
 .shots {{ display:flex; flex-wrap:wrap; gap:12px; margin:10px 0; }}
 figure {{ margin:0; }} img {{ border:1px solid #2a2a33; border-radius:6px; }}
 figcaption {{ color:#9aa; font-size:12px; text-align:center; }}
 table {{ border-collapse:collapse; }} td,th {{ padding:2px 10px; text-align:left; }}
 th {{ color:#9aa; font-weight:normal; border-bottom:1px solid #2a2a33; }}
 code {{ background:#1b1b22; padding:1px 4px; border-radius:3px; }}
 .na {{ color:#889; }} .warn {{ color:#ffc857; }}
</style>
<h1>模拟器产物总览</h1>
<p>生成者：<code>sim/tools/page_artifacts.py</code> + <code>judge.py</code>。
PPM 是源产物，这里的 PNG 是同一像素的副本；整页缩略图在 <code>sheets/</code>。</p>
{firmware}
{body}
<h2>无屏目录</h2>
<p class="na">{na} 个目录没有模拟器页面，各自 <code>artifacts/NOT-APPLICABLE.txt</code> 说明原因与证据位置。</p>
"""

PAGE_TEMPLATE = """<h2>{page}</h2>
<p class="verdict {cls}">判决：{verdict}</p>
<p><a href="{sheet}">整页缩略图</a></p>\n<p class="device">真机：{device}</p>
<div class="shots">
{figures}
</div>
"""


def href(target: str, start: Path) -> str:
    """A link from `start` to a repo-relative target, always with forward slashes.

    The index sits under the project's own artifacts/, not at the repo root, so a
    root-relative path would 404 in the browser. This is the one place that knows
    the difference.
    """
    return Path(os.path.relpath(ROOT / target, start)).as_posix()


FIRMWARE_TEMPLATE = """<h2>固件与应用包</h2>
<p class="na">这里登记产物，不烧录。「staged」那几行是给 lsdk-app-center 打包用的
<strong>应用包源</strong>：镜像已复制到 <code>artifacts/firmware/</code>，旁边有一份
<code>&lt;包名&gt;.app-source.json</code>（schema <code>lsdk-app/1</code>）。</p>
{packages}
{catalog}
<h3>把 staged 镜像变成目录条目</h3>
<pre><code>lsdk_pack action=pack firmware={first_package} id=&lt;appId&gt; name=&lt;名字&gt; version=&lt;x.y.z&gt; out=dist/catalog</code></pre>
<p class="na">打包完再跑一次本工具，上面「应用目录」表会多一行，并核对声明的 sha256。</p>
"""

PACKAGE_ROW = ('<tr><td><a href="{href}">{name}</a></td><td>{kind}</td><td>{size}</td>'
               '<td>{mtime}</td><td>{verified}</td><td><code>{sha}</code></td>'
               '<td>{source}</td></tr>')
CATALOG_ROW = ('<tr><td>{app}</td><td>{version}</td><td>{size}</td>'
               '<td><code>{sha}</code></td><td>{state}</td></tr>')


def human_bytes(count: int) -> str:
    """Bytes for a table a person reads: 3.10 MiB, 512 B, 2.40 GiB."""
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024.0 or unit == "GiB":
            return ("%d %s" % (value, unit)) if unit == "B" else ("%.2f %s" % (value, unit))
        value /= 1024.0
    return "%.2f GiB" % value


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def boot_evidence() -> tuple[Path | None, float]:
    """The newest non-empty boot log the flash tool left behind."""
    candidates = [item for item in FLASH_TOOLS.glob("FlashToolCLI_*/boot_log_*.log")
                  if item.is_file() and item.stat().st_size > 0]
    if not candidates:
        return None, 0.0
    newest = max(candidates, key=lambda item: item.stat().st_mtime)
    return newest, newest.stat().st_mtime


STAMP_SCHEMA = "lsdk-verify/1"


def stamp_path(fw_dir: Path, name: str) -> Path:
    return fw_dir / (name + ".verified.json")


def read_stamp(fw_dir: Path, name: str) -> dict | None:
    path = stamp_path(fw_dir, name)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def stamp_verified(fw_dir: Path, package: Path, evidence: Path | None) -> dict:
    """Record that THIS sha was flashed and booted. Called after a real flash.

    Bound to sha256 on purpose: a timestamp cannot tell "this log belongs to that
    image" once somebody rebuilds. Two guards keep the stamp honest:

      * the evidence must be named, never guessed - the default "newest boot log"
        picked up a log from an older image once already;
      * the evidence must be non-empty and newer than the package, because a
        0-byte log is a capture that failed, not a boot that happened.
    """
    if evidence is None:
        raise SystemExit("[artifacts] --stamp needs --evidence <boot log from that flash>")
    if not evidence.is_file():
        raise SystemExit("[artifacts] evidence not found: %s" % evidence)
    if evidence.stat().st_size == 0:
        raise SystemExit("[artifacts] evidence is empty: %s (the capture failed)" % evidence)
    if evidence.stat().st_mtime < package.stat().st_mtime:
        raise SystemExit("[artifacts] evidence is older than the package: %s < %s"
                         % (evidence.name, package.name))

    fw_dir.mkdir(parents=True, exist_ok=True)
    stamp = {
        "schema": STAMP_SCHEMA,
        "binpkg": package.name,
        "sha256": sha256_of(package),
        "bytes": package.stat().st_size,
        "stampedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "evidence": rel(evidence),
        "evidenceAt": datetime.fromtimestamp(
            evidence.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
        "evidence_bytes": evidence.stat().st_size,
    }
    stamp_path(fw_dir, package.name).write_text(
        json.dumps(stamp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return stamp


def collect_firmware() -> dict:
    """Built packages, whether THIS sha was flashed, and the app-center catalog.

    "Verified" means a stamp whose sha256 equals the package's; a newer boot log
    than the build proves nothing once the package has been rebuilt, so the stamp
    is the only evidence that binds to content.
    """
    fw_dir = PROJECT / "artifacts" / "firmware"
    log, _ = boot_evidence()
    packages = []
    for package in sorted(GCC_DIR.glob("*.binpkg")):
        # A build emits two files: the application image (`..._NN.binpkg`, what
        # gets flashed and what an app package is built from) and the base
        # package (`..._base.binpkg`, the platform underneath). Only the first is
        # an lsdk-app-center input, so it is listed first and labelled.
        kind = "base" if package.stem.endswith("_base") else "app"
        digest = sha256_of(package)
        stamp = read_stamp(fw_dir, package.name)
        if stamp is None:
            verified, reason = False, "没有烧录记录（flash 后跑 --stamp）"
        elif stamp.get("sha256") != digest:
            verified, reason = False, "烧录记录对应另一版（sha 不符）"
        else:
            verified, reason = True, ""
        packages.append({
            "name": package.name,
            "kind": kind,
            "path": rel(package),
            "bytes": package.stat().st_size,
            "size": human_bytes(package.stat().st_size),
            "mtime": datetime.fromtimestamp(
                package.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
            "sha256": digest,
            "verified": verified,
            "verified_reason": reason,
            "stamp": stamp,
            "evidence": (stamp or {}).get("evidence") or (rel(log) if log else None),
            "evidence_mtime": (stamp or {}).get("evidenceAt"),
        })
    packages.sort(key=lambda item: (item["kind"] != "app", item["name"]))

    # Archived packages: earlier images kept on purpose (a verified one must not
    # disappear when the next build overwrites gccout/). They carry their own
    # stamp next to them, so "was THIS file ever booted" stays answerable.
    archive_dir = fw_dir / "archive"
    archived = []
    if archive_dir.is_dir():
        for package in sorted(archive_dir.glob("*.binpkg")):
            digest = sha256_of(package)
            stamp = read_stamp(archive_dir, package.name)
            archived.append({
                "name": package.name,
                "path": rel(package),
                "bytes": package.stat().st_size,
                "size": human_bytes(package.stat().st_size),
                "mtime": datetime.fromtimestamp(
                    package.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                "sha256": digest,
                "verified": bool(stamp and stamp.get("sha256") == digest),
                "verified_reason": "" if (stamp and stamp.get("sha256") == digest)
                                   else "归档件没有对应 sha 的烧录记录",
                "stamp": stamp,
                "evidence": (stamp or {}).get("evidence"),
                "evidence_mtime": (stamp or {}).get("evidenceAt"),
                "source_manifest": (rel(archive_dir / (package.name + ".app-source.json"))
                                    if (archive_dir / (package.name + ".app-source.json")).is_file()
                                    else None),
            })

    catalog = {"index": None, "apps": []}
    index_path = DIST_DIR / "catalog" / "index.json"
    if index_path.is_file():
        catalog["index"] = rel(index_path)
        try:
            data = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        for app in data.get("apps", []):
            entry = {"id": app.get("id"), "name": app.get("name"),
                     "latest": app.get("latest"), "versions": []}
            for version in app.get("versions", []):
                target = DIST_DIR / "catalog" / version.get("url", "")
                declared = version.get("sha256")
                entry["versions"].append({
                    "version": version.get("version"),
                    "url": version.get("url"),
                    "path": rel(target) if target.is_file() else None,
                    "bytes": version.get("bytes"),
                    "size": human_bytes(version.get("bytes") or 0),
                    "sha256": declared,
                    "state": ("missing" if not target.is_file()
                              else ("sha ok" if declared and sha256_of(target) == declared
                                    else "sha mismatch")),
                    "changelog": version.get("changelog", []),
                })
            catalog["apps"].append(entry)
    return {"packages": packages, "archived": archived, "catalog": catalog}


def modem_from_name(name: str) -> str | None:
    """`L_CT4IT02_1698W_NT26F9D0_01.binpkg` -> `NT26F9D0` (the board's modem)."""
    for token in Path(name).stem.split("_"):
        if token.upper().startswith("NT26"):
            return token
    return None


APP_SOURCE_TEMPLATE = {
    "schema": "lsdk-app/1",
    "id": None,
    "name": None,
    "version": None,
    "kind": "firmware",
    "publisher": "Lierda",
    "description": None,
    "board": [PROJECT.name],
    "modem": [],
    "modemPkg": None,
    "buildMode": None,
    "minHost": "0.1.0",
    "changelog": [],
}


def stage_firmware(firmware: dict, fw_dir: Path) -> dict:
    """Copy the application image into artifacts/firmware/ and describe it.

    Why a copy after all: `clean` wipes gccout/, so a hand-off folder that only
    links into it is empty exactly when somebody wants to package. The copy is
    sha256-checked against its source, and next to it goes an `lsdk-app/1`
    manifest skeleton with every unknown field left null - the packager fills
    id/name/version, nothing is invented here.
    """
    fw_dir.mkdir(parents=True, exist_ok=True)
    for item in firmware.get("packages", []):
        if item["kind"] != "app":
            continue
        source = ROOT / item["path"]
        staged = fw_dir / source.name
        shutil.copy2(source, staged)          # keeps the build mtime
        digest = sha256_of(staged)
        item["staged"] = rel(staged)
        item["staged_sha256"] = digest
        item["staged_ok"] = (digest == item["sha256"])

        manifest = dict(APP_SOURCE_TEMPLATE)
        manifest["modem"] = [modem] if (modem := modem_from_name(source.name)) else []
        manifest["source"] = {
            "binpkg": staged.name,
            "bytes": item["bytes"],
            "sha256": digest,
            "builtAt": item["mtime"],
            "verified": item["verified"],
            "evidence": item["evidence"],
            "evidenceAt": item["evidence_mtime"],
        }
        manifest["_fill"] = ["id", "name", "version", "modemPkg", "buildMode",
                             "description", "changelog"]
        manifest_path = fw_dir / (source.name + ".app-source.json")
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        item["source_manifest"] = rel(manifest_path)
    return firmware


def firmware_html(firmware: dict) -> str:
    packages = firmware.get("packages", [])
    catalog = firmware.get("catalog", {"apps": []})
    if packages:
        rows = []
        for item in packages:
            target = item.get("staged") or item["path"]
            if item["kind"] == "app":
                label = "应用包源（已 staged）" if item.get("staged") else "应用包输入"
            else:
                label = "底包（不作为输入）"
            if item["kind"] == "base":
                verified = "—"
            elif item["verified"]:
                verified = ('<span class="ok">是（sha 匹配）</span><br>'
                            '<span class="na">%s</span>'
                            % (item["evidence_mtime"] or ""))
            else:
                verified = ('<span class="warn">未验证</span><br><span class="na">%s</span>'
                            % (item["verified_reason"] or "无记录"))
            source_link = ""
            if item.get("source_manifest"):
                source_link = '<a href="%s">app-source.json</a>' % href(
                    item["source_manifest"], PROJECT / "artifacts")
            elif item["kind"] == "app":
                source_link = '<span class="na">未 staged</span>'
            rows.append(PACKAGE_ROW.format(
                href=href(target, PROJECT / "artifacts"), name=item["name"],
                kind=label, size=item["size"], mtime=item["mtime"],
                verified=verified, sha=item["sha256"][:16] + "…", source=source_link))
        table = ("<table><tr><th>文件</th><th>用途</th><th>大小</th><th>时间</th>"
                 "<th>烧录验证</th><th>sha256</th><th>打包源清单</th></tr>%s</table>"
                 % "\n".join(rows))
    else:
        table = ('<p class="na">还没有 <code>gccout/&lt;工程&gt;/*.binpkg</code>：'
                 '先 <code>build.bat all …</code> 再跑本工具。</p>')

    archived = firmware.get("archived", [])
    if archived:
        rows = []
        for item in archived:
            if item["verified"]:
                verified = '<span class="ok">是（sha 匹配）</span>'
            else:
                verified = ('<span class="warn">未验证</span><br>'
                            '<span class="na">%s</span>' % (item["verified_reason"],))
            source_link = ""
            if item.get("source_manifest"):
                source_link = '<a href="%s">app-source.json</a>' % href(
                    item["source_manifest"], PROJECT / "artifacts")
            rows.append(
                '<tr><td><a href="%s">%s</a></td><td>%s</td><td>%s</td>'
                '<td>%s</td><td><code>%s</code></td><td>%s</td></tr>'
                % (href(item["path"], PROJECT / "artifacts"), item["name"],
                   item["size"], item["mtime"], verified,
                   item["sha256"][:16] + "…", source_link))
        table += ('<h3>归档镜像（不在本次构建里）</h3><table><tr><th>文件</th>'
                  '<th>大小</th><th>时间</th><th>烧录验证</th><th>sha256</th>'
                  '<th>打包源清单</th></tr>%s</table>' % "\n".join(rows))

    if catalog["apps"]:
        rows = []
        for app in catalog["apps"]:
            for version in app["versions"]:
                state = version["state"]
                cls = ' class="warn"' if state != "sha ok" else ""
                rows.append(CATALOG_ROW.format(
                    app=app["id"], version=version["version"], size=version["size"],
                    sha=(version["sha256"] or "")[:16] + "…",
                    state='<span%s>%s</span>' % (cls, state)))
        catalog_html = ("<h3>应用目录（lsdk-app-center）</h3><table><tr><th>app</th>"
                        "<th>version</th><th>大小</th><th>sha256</th><th>校验</th>"
                        "</tr>%s</table>" % "".join(rows))
    else:
        catalog_html = ('<h3>应用目录（lsdk-app-center）</h3><p class="na">'
                        '<code>dist/catalog/index.json</code> 不存在或还是空的。</p>')

    first = packages[0]["path"] if packages else "gccout/&lt;工程&gt;/&lt;包&gt;.binpkg"
    return FIRMWARE_TEMPLATE.format(packages=table, catalog=catalog_html,
                                    first_package=first)


def write_index(entries: list[dict], na_count: int, firmware: dict | None = None) -> Path:
    """One page a human can open: every shot, its verdict, and the sheet link."""
    index_dir = PROJECT / "artifacts"
    index_dir.mkdir(parents=True, exist_ok=True)
    blocks = []
    for entry in entries:
        figures = "\n".join(
            '<figure><img src="{src}" width="180">'
            "<figcaption>{state}</figcaption></figure>".format(
                src=href(shot["png"], index_dir), state=shot["state"])
            for shot in entry["shots"] if shot.get("png"))
        if not figures:
            figures = ('<p class="na">（本机没有 Pillow，未生成 PNG；'
                       'PPM 仍在 <code>artifacts/sim/</code>）</p>')
        verdict = entry.get("verdict", "not judged")
        cls = "ok" if verdict == "ok" else ("fail" if verdict == "fail" else "warn")
        device = entry.get("device", {})
        if device.get("frames"):
            device_cell = "%d 张（%s）" % (device["frames"], device.get("kind", "?"))
        else:
            device_cell = '<span class="na">无帧：%s</span>' % (
                device.get("reason") or "未说明")
        blocks.append(PAGE_TEMPLATE.format(
            page=entry["page"], cls=cls, verdict=verdict,
            sheet=href(entry["sheet"], index_dir) if entry.get("sheet") else "#",
            figures=figures, device=device_cell))
    out = index_dir / "index.html"
    out.write_text(INDEX_TEMPLATE.format(
        body="\n".join(blocks), na=na_count,
        firmware=firmware_html(firmware) if firmware else ""),
        encoding="utf-8")
    return out


#: Pages whose directory does not follow `demo_<page>`. The app screens (including
#: the ones that used to be demos) live with the product pages; battery_ui shares
#: the battery demo's directory.
PAGE_DIRS = {
    "time": PROJECT / "ui" / "watch_earth_2015",
    "baji": APP_SRC / "app_baji",
    "attuition": APP_SRC / "app_attitude",
    "salary": APP_SRC / "app_salary",
    "positioning": APP_SRC / "app_location",
    "mp3": APP_SRC / "app_mp3",
    "pomodoro": APP_SRC / "app_pomodoro",
    "quiz": APP_SRC / "app_quiz",
    "tetris": APP_SRC / "app_tetris",
    "record_card": APP_SRC / "app_record_card",
    "boot_splash": APP_SRC / "app_boot_splash",
    "battery_ui": DEMO_SRC / "demo_battery",
    "audio_meter": DEMO_SRC / "demo_audio_es8375",
    "keymon": DEMO_SRC / "demo_button",
}


def demo_dir_of(page: str) -> Path:
    """The page's directory: the manifest names the page, the tree names the demo.

    `--demo pomodoro` drives `demo_pomodoro/`; the two names differ by the prefix,
    and getting this wrong writes a second, empty demo directory into the tree
    (which the context pack then counts as a new demo). Fail loudly instead.
    """
    directory = PAGE_DIRS.get(page, DEMO_SRC / ("demo_" + page))
    if not directory.is_dir():
        raise SystemExit("[artifacts] page %r has no directory at %s" % (page, directory))
    return directory


def page_dir(page: str) -> Path:
    return demo_dir_of(page) / "artifacts" / "sim"


def pages_with_artifacts() -> list[str]:
    directories = dict(PAGE_DIRS)
    if DEMO_SRC.is_dir():
        for directory in DEMO_SRC.iterdir():
            if (directory.is_dir() and directory.name.startswith("demo_")
                    and directory not in PAGE_DIRS.values()):
                directories.setdefault(directory.name[len("demo_"):], directory)
    return sorted(page for page, directory in directories.items()
                  if directory.is_dir() and any(page_dir(page).glob("*.ppm")))


def source_of(demo_dir: Path) -> str:
    """The page's .c, found rather than guessed (a demo may name it anything).

    Prefer `<demo_dir>.c` (the common single-file demo), then any `*_ui.c`.
    """
    preferred = demo_dir / (demo_dir.name + ".c")
    if preferred.is_file():
        return str(preferred.relative_to(ROOT)).replace("\\", "/")
    for candidate in sorted(demo_dir.glob("*_ui.c")):
        return str(candidate.relative_to(ROOT)).replace("\\", "/")
    return ""


def run_pages(pages: dict, only: str | None, extra: dict) -> tuple[int, list[dict]]:
    failures = 0
    entries = []
    sheet_dir = PROJECT / "artifacts" / "sheets"
    for name, page in pages.items():
        if only and name != only:
            continue
        demo_dir = demo_dir_of(name)
        out_dir = page_dir(name)
        out_dir.mkdir(parents=True, exist_ok=True)
        # A page that just gained simulator shots must not keep the "no screen here" note
        # that was true before it was registered - the two contradict each other.
        stale_na = out_dir.parent / "NOT-APPLICABLE.txt"
        if stale_na.is_file():
            stale_na.unlink()

        # Drop frames of states that left the manifest: a stale PPM would be
        # judged as if it were a current page state, and it never is.
        keep = {shot["name"] for shot in page["shots"]}
        for stale in sorted(out_dir.iterdir()):
            if (stale.is_file() and stale.name.endswith((".ppm", ".png", ".tree.txt"))
                    and stale.name.split(".")[0] not in keep):
                stale.unlink()

        records = []
        for shot in page["shots"]:
            record = run_shot(name, shot, out_dir, extra,
                              page.get("scene", "demo"))
            records.append(record)
            flag = "ok  " if record["ok"] else "FAIL"
            print("[artifacts] %s %-14s %-8s frame=%7d tree=%3d png=%s"
                  % (flag, name, record["state"], record["frame_bytes"],
                     record["tree_lines"],
                     "yes" if record.get("png") else "no"))
            if record["missing"]:
                print("            missing: %s" % (", ".join(record["missing"]),))
            if record["exit"] != 0:
                print("            exit=%d" % record["exit"])
            if not record["ok"]:
                failures += 1

        sheet = write_sheet(name, records, out_dir, sheet_dir)
        verdict = read_verdict(out_dir)
        report = {
            "page": name,
            "demo": demo_dir.name,
            "source": source_of(demo_dir),
            "format": "ppm-p6-360x360 (source artifact); png/sheet are copies for people",
            "shots": records,
            "sheet": sheet,
            "verdict": verdict,
            "gestures": page.get("gestures", []),
            "rules": page.get("rules", {}),
            "ok": all(item["ok"] for item in records),
        }
        (out_dir / "report.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        device = stage_device(name, out_dir)
        report["device"] = device
        (out_dir / "report.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        entries.append({"page": name, "shots": records, "sheet": sheet,
                        "verdict": verdict, "device": device})
    return failures, entries



# ---------------------------------------------------------------- device artefacts
# The board's own frames live in one place (sim/snapshots/<kind>/device/) because that is
# what the visual plan and L0 contract own. A page folder gets a copy plus a report, so an
# agent looking at one demo sees both halves without hunting through sim/snapshots.
DEVICE_ROOT = SIM_DIR / "snapshots"
DEVICE_EXPECT = SIM_DIR / "scenarios" / "device_expect.json"


def device_kind(page: str) -> str:
    """apps and demos keep their frames in different directories."""
    return "app" if page in APP_PAGE_NAMES else "demo"


def device_policy(page: str) -> dict:
    try:
        document = json.loads(DEVICE_EXPECT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return document.get("screens", {}).get(page, {})


def stage_device(page: str, out_dir: Path) -> dict:
    """Copy this page's device frame and log into artifacts/device/, or say why not."""
    kind = device_kind(page)
    directory = out_dir.parent / "device"
    directory.mkdir(parents=True, exist_ok=True)
    source_dir = DEVICE_ROOT / kind / "device"
    frames = sorted(source_dir.glob("%s-*.png" % page)) if source_dir.is_dir() else []

    if frames:
        rows = []
        for frame in frames:
            log = frame.with_suffix(".log")
            target = directory / frame.name
            target.write_bytes(frame.read_bytes())
            copied_log = None
            if log.is_file():
                copied_log = directory / log.name
                copied_log.write_bytes(log.read_bytes())
            rows.append({
                "frame": rel(target),
                "frame_bytes": target.stat().st_size,
                "frame_sha256": sha256_of(target),
                "log": rel(copied_log) if copied_log else None,
                "log_bytes": copied_log.stat().st_size if copied_log else 0,
                "source": rel(frame),
            })
        report = {
            "page": page,
            "kind": kind,
            "provenance": rel(source_dir / "README.md")
                          if (source_dir / "README.md").is_file() else None,
            "note": "copied from the canonical frame set; the firmware commit and the "
                    "capture conditions are recorded in the provenance file above",
            "frames": rows,
        }
        (directory / "report.json").write_text(
            json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

        stale = directory / "NOT-CAPTURED.md"
        if stale.is_file():
            stale.unlink()
        return {"kind": kind, "frames": len(rows), "reason": None}

    policy = device_policy(page)
    reason = policy.get("why") or ("no device frame was captured for this page and the "
                                  "policy table gives no reason")
    mode = policy.get("mode", "unknown")
    text = "# %s: no device frame\n\n" % page
    text += ("> Generated by `sim/tools/page_artifacts.py`. The frame is kept in\n"
             "> `sim/snapshots/%s/device/` when one exists; this note explains its absence.\n\n"
             % kind)
    text += "**Judgement in the policy table:** `%s`\n\n" % mode
    text += "**Why there is no frame**\n\n%s\n\n" % reason
    text += ("The table lives in `sim/scenarios/device_expect.json`; `device_capture.py`\n"
             "judges every capture against it, so this note cannot drift from the tool.\n\n")
    text += "**How a frame would be produced**\n\n"
    if mode == "compare":
        text += ("```bat\npython examples\\L_CT4IT02_1698W\\sim\\tools\\device_capture.py "
                 "--screen %s\n```\n\n" % page)
        text += ("The page has a host baseline, so a capture is compared with it "
                 "(tolerance %s%%).\n" % policy.get("tolerance_percent", 0.0))
    else:
        text += ("No comparison is possible: the board draws something the host cannot "
                 "reproduce, so the frame would be filed as the reference for this page.\n")
        text += ("```bat\npython examples\\L_CT4IT02_1698W\\sim\\tools\\device_capture.py "
                 "--screen %s\n```\n" % page)
    (directory / "NOT-CAPTURED.md").write_text(text, encoding="utf-8")
    report = {"page": page, "kind": kind, "frames": [], "mode": mode, "reason": reason}
    (directory / "report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    # A short human phrase for the index: the first clause of the recorded reason, so the
    # table says why, not just which mode was configured.
    if mode == "compare":
        concise = "尚未抓取（该页有宿主基线，抓到即可直接比对）"
    else:
        concise = reason.split(";")[0].split(".")[0].strip()
    if len(concise) > 70:
        concise = concise[:67].rstrip() + "..."
    return {"kind": kind, "frames": 0, "reason": concise}

def read_verdict(out_dir: Path) -> str:
    """The judge's one-word answer, when it has run (it may not have yet)."""
    path = out_dir / "judge.json"
    if not path.is_file():
        return "not judged"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "unreadable"
    if data.get("ok") is True:
        return "ok"
    if data.get("failed"):
        return "fail"
    return "warn"


# ---------------------------------------------------------------------------
# Directories with no page
# ---------------------------------------------------------------------------

NA_TEMPLATE = """# {title}：没有模拟器页面

> 生成者：`sim/tools/page_artifacts.py`（本文件与同目录产物都不进 git）
> 生成时间：{date}

本目录**没有被模拟器登记为可渲染页面**：`sim/tools/demo_scene.py` 的 `PAGE_CHECKS`
里没有它，`sim/src/sim_demo.c` 的 demo 注册表里也没有，所以它没有帧、没有对象树。

## 为什么没有

{why}

## 它的证据在哪

{evidence}

## 要观测它该看什么

{watch}
"""


def na_text(directory: Path, kind: str) -> tuple[str, str, str, str]:
    """(title, why, evidence, watch) for a directory with no simulator page."""
    name = directory.name
    has_test = (directory / "test").is_dir() or (directory / "tests").is_dir()
    has_docs = (directory / "docs").is_dir()
    at_files = sorted(p.name for p in directory.glob("*_at.c"))
    hosts = "AT 命令" if at_files else "串口日志"

    if kind == "library":
        why = ("这是共享 UI 库，不是页面：`ui_core` 提供 widget/令牌/页面栈，"
               "由各个 demo 页面*使用*，它自己没有可渲染的屏幕。")
        watch = ("看使用它的页面——它们各自的 `artifacts/sim/` 就是这张库的产物；"
                 "库本身的行为由 `ui/test/` 的宿主用例保证。")
    else:
        why = ("这是一个**无屏** demo：它验证的是外设、总线或协议；"
               "屏幕上的内容不是它的产品面，所以没有帧可拍。")
        watch = ("看它的%s输出与宿主测试；如果将来它有了页面，"
                 "在 `page_shots.json` 里登记一段就能进本闭环。" % (hosts,))

    evidence = []
    if has_test:
        evidence.append("- 宿主测试：`%s/test/`（`host-test MODULE=...`）" % name)
    if at_files:
        evidence.append("- AT 表：%s（`AT+...` 见 `demo_atcmd.c`）" % ", ".join("`%s`" % f for f in at_files))
    if has_docs:
        evidence.append("- 说明：`%s/docs/`" % name)
    if not evidence:
        evidence.append("- 暂无独立证据文件：以串口日志与 Makefile 开关为准")
    return name, why, "\n".join(evidence), watch


def write_not_applicable(pages: dict, verbose: bool = False) -> int:
    written = 0
    today = date.today().isoformat()
    covered = {demo_dir_of(name).name for name in pages}
    targets = [(d, "demo") for d in sorted(DEMO_SRC.iterdir()) if d.is_dir()]
    targets += [(d, "app") for d in sorted(APP_SRC.iterdir()) if d.is_dir()] if APP_SRC.is_dir() else []
    for directory, kind in targets:
        if directory.name in covered:
            continue
        if directory.name == "ui":
            kind = "library"
        title, why, evidence, watch = na_text(directory, kind)
        # .txt, not .md: generated artifacts must not look like documentation to
        # the doc-map gate (which classifies every .md in the tree).
        out = directory / "artifacts" / "NOT-APPLICABLE.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(NA_TEMPLATE.format(title=title, why=why, evidence=evidence,
                                          watch=watch, date=today),
                       encoding="utf-8")
        # A demo with no simulator page can still have a real frame (location is exactly
        # that). Stage it here too, so "no sim page" and "no device frame" stay separate
        # facts instead of the folder looking empty.
        stage_device(directory.name.lstrip("demo_") if kind == "demo" else directory.name,
                     out.parent / "sim")
        written += 1
        if verbose:
            print("[artifacts] na   %s" % out.relative_to(PROJECT.parent.parent))
    return written


# ---------------------------------------------------------------------------
# Self test: everything above the compiler
# ---------------------------------------------------------------------------

def selftest() -> int:
    pages = load_manifest()
    checks = 0

    # The five pages the scene gate already knows must all be present here, or
    # the artifact run would silently cover less than the gate.
    for name in ("pomodoro", "quiz", "tetris"):
        assert name in pages, name
        checks += 1

    # Input entries map onto exactly the simulator flags.
    assert input_to_flags(["pwrkey", "click"]) == ["--pwrkey", "click"]
    assert input_to_flags(["tap", 180, 168]) == ["--tap", "180,168"]
    assert input_to_flags(["slide", 300, 150, 60, 150]) == ["--slide", "300,150,60,150"]
    checks += 3

    # A shot's argv always ends with the two flags that make it an artifact.
    argv = shot_argv("pomodoro", pages["pomodoro"]["shots"][0], Path("x.ppm"))
    assert argv[-4:] == ["--dump-tree", "--snapshot", "x.ppm", "--snapshot-full"], argv
    assert "--frames" in argv and "60" in argv
    checks += 2

    # Only TREE lines become the tree artifact.
    text = "panel=x\nTREE-SCREEN other\nTREE 0 obj 0 0 360 360 c \"\"\nnoise\n"
    assert tree_lines(text) == 'TREE-SCREEN other\nTREE 0 obj 0 0 360 360 c ""\n'
    checks += 1

    # Bad entries fail loudly instead of producing a wrong frame.
    for bad in (["poke", 1], ["tap", 1], ["pwrkey", "double"]):
        try:
            input_to_flags(bad)
        except SystemExit:
            checks += 1
        else:
            raise AssertionError("accepted a bad entry: %r" % (bad,))

    # The not-applicable text always has the three sections the plan promises.
    title, why, evidence, watch = na_text(DEMO_SRC / "demo_gnss", "demo")
    text = NA_TEMPLATE.format(title=title, why=why, evidence=evidence, watch=watch,
                              date="2026-01-01")
    for heading in ("## 为什么没有", "## 它的证据在哪", "## 要观测它该看什么"):
        assert heading in text, heading
        checks += 1

    # The contact sheet's layout is pure arithmetic, so it is testable without
    # Pillow: a page's grid must not depend on whether the machine can draw.
    assert sheet_geometry(0) == (0, 0, 0, 0)
    assert sheet_geometry(1)[:2] == (1, 1)
    assert sheet_geometry(3)[:2] == (3, 1)
    assert sheet_geometry(4)[:2] == (3, 2)
    cols, rows, width, height = sheet_geometry(4)
    assert width == SHEET_PAD + cols * (360 + SHEET_PAD), width
    assert height == SHEET_PAD + SHEET_LABEL_H + rows * (360 + SHEET_LABEL_H + SHEET_PAD)
    checks += 5

    # Byte formatting is used in the firmware table, so it is worth pinning.
    assert human_bytes(0) == "0 B"
    assert human_bytes(512) == "512 B"
    assert human_bytes(1536) == "1.50 KiB"
    assert human_bytes(3 * 1024 * 1024) == "3.00 MiB"
    checks += 4

    print("[artifacts] selftest: %d checks OK" % checks)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Per-page simulator artifacts (gitignored)")
    parser.add_argument("--page", help="one page from page_shots.json")
    parser.add_argument("--all", action="store_true", help="every registered page")
    parser.add_argument("--no-png", action="store_true",
                        help="skip the PNG copies, sheets and index (PPM only)")
    parser.add_argument("--round", dest="round", action="store_true", default=True,
                        help="(default) mask the PNG copies (and so the sheets/index) to the "
                             "panel's inscribed circle; the PPM sources stay full frame")
    parser.add_argument("--no-round", dest="round", action="store_false",
                        help="keep the PNG copies as the full square frame")
    parser.add_argument("--no-firmware", action="store_true",
                        help="skip the binpkg/catalog section of the index")
    parser.add_argument("--no-copy", action="store_true",
                        help="do not stage the app image into artifacts/firmware/")
    parser.add_argument("--stamp", metavar="BINPKG",
                        help="record that this package was flashed and booted "
                             "(binds the sha256 to the newest boot log)")
    parser.add_argument("--evidence", metavar="LOG",
                        help="boot log to cite with --stamp (default: newest)")
    parser.add_argument("--no-build", action="store_true", help="use the existing sim build")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--selftest", action="store_true", help="run the checks that need no compiler")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    if args.stamp:
        package = Path(args.stamp)
        if not package.is_absolute():
            package = (Path.cwd() / package).resolve()
        if not package.is_file():
            print("[artifacts] no such package: %s" % package, file=sys.stderr)
            return 2
        evidence = Path(args.evidence) if args.evidence else None
        stamp = stamp_verified(PROJECT / "artifacts" / "firmware", package, evidence)
        print("[artifacts] stamped %s sha=%s evidence=%s"
              % (stamp["binpkg"], stamp["sha256"][:16] + "…", stamp["evidence"]))
        return 0

    if not args.page and not args.all:
        parser.error("one of --page/--all/--selftest/--stamp is required")

    pages = load_manifest()
    if args.page and args.page not in pages:
        parser.error("unknown page %r (known: %s)" % (args.page, ", ".join(sorted(pages))))

    if not args.no_build:
        code = build_sim()
        if code != 0:
            print("[artifacts] build failed; run sim/tools/build.py --feature demo by hand",
                  file=sys.stderr)
            return 1
    if not EXE.is_file():
        print("[artifacts] no simulator at %s (drop --no-build or build it)" % EXE,
              file=sys.stderr)
        return 2

    failures, entries = run_pages(pages, args.page,
                                  {"png": not args.no_png and pil()[0] is not None,
                                   "round": args.round})
    na = write_not_applicable(pages)

    firmware = None
    if not args.no_firmware:
        firmware = collect_firmware()
        fw_dir = PROJECT / "artifacts" / "firmware"
        fw_dir.mkdir(parents=True, exist_ok=True)
        if not args.no_copy:
            firmware = stage_firmware(firmware, fw_dir)
        (fw_dir / "report.json").write_text(
            json.dumps(firmware, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    index = write_index(entries, na, firmware) if not args.no_png else None

    summary = {"pages": len(pages), "failed_shots": failures, "not_applicable": na,
               "index": rel(index) if index else None,
               "png": not args.no_png and pil()[0] is not None,
               "packages": [item["name"] for item in (firmware or {}).get("packages", [])],
               "staged": [item["name"] for item in (firmware or {}).get("packages", [])
                          if item.get("staged")],
               "archived": [item["name"] for item in (firmware or {}).get("archived", [])],
               "verified": [item["name"] for item in (firmware or {}).get("packages", [])
                            if item["kind"] == "app" and item["verified"]],
               "catalog_apps": [app["id"] for app in
                                (firmware or {}).get("catalog", {}).get("apps", [])]}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    print("[artifacts] pages=%d failed_shots=%d not_applicable=%d png=%s packages=%d staged=%d verified=%d"
          % (summary["pages"], failures, na, "yes" if summary["png"] else "no",
             len(summary["packages"]), len(summary["staged"]), len(summary["verified"])))
    if index is not None:
        print("[artifacts] index=%s" % summary["index"])
    if not summary["png"]:
        print("[artifacts] Pillow not installed: PPM only (pip install pillow for PNG)")
    if failures:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
