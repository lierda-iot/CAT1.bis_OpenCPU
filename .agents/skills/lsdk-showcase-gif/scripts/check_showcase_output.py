#!/usr/bin/env python3
"""Validate a generated SDK showcase version archive.

Usage:
    python .agents/skills/lsdk-showcase-gif/scripts/check_showcase_output.py \
        --archive docs/internal/examples/L_CT4IT02_1698W/docs/showcase/v17 \
        --gif "examples/L_CT4IT02_1698W/docs/showcase/Lierda CAT.1bit.opensdk-app-showcase.gif"

The evidence archive is internal only. The public tree keeps just the final
GIF, so pass the public GIF path explicitly when it lives outside the archive.

Checks:
  * manifest scene images exist and sha256 matches;
  * every file in evidence/ is referenced by this version's manifest;
  * no chapter references the same source image twice;
  * the GIF is a real GIF89a, frame count/duration match the manifest;
  * prints the actual GIF frame-duration distribution.

Exit codes: 0 pass, 1 validation failure, 2 missing input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[4]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve(path_text: str) -> Path:
    path = Path(path_text)
    return path if path.is_absolute() else ROOT / path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("version_dir", nargs="?",
                        help="internal version archive (legacy positional form)")
    parser.add_argument("--archive",
                        help="internal version archive containing manifest and evidence "
                             "(default: v17 archive under docs/internal)")
    parser.add_argument("--gif",
                        help="public GIF to validate (default: manifest outputs.gif.path)")
    parser.add_argument("--allow-unused", action="store_true",
                        help="allow files in evidence/ that the manifest does not reference")
    args = parser.parse_args()

    archive_arg = args.archive or args.version_dir
    if archive_arg:
        base = Path(archive_arg)
        if not base.is_absolute():
            base = ROOT / base
    else:
        base = ROOT / "docs/internal/examples/L_CT4IT02_1698W/docs/showcase/v17"
    base = base.resolve()
    manifest_path = base / "sdk-app-showcase-source-manifest.json"
    if not manifest_path.is_file():
        print("missing manifest: %s" % manifest_path, file=sys.stderr)
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    problems: list[str] = []

    if manifest.get("version") != base.name:
        problems.append("manifest version %r != directory %r"
                        % (manifest.get("version"), base.name))
    if manifest.get("rendered_counts") is not False:
        problems.append("rendered_counts must be false")
    if manifest.get("version_rendered_in_gif") is not False:
        problems.append("version_rendered_in_gif must be false")

    used_names: set[str] = set()
    for scene in manifest.get("scenes", []):
        hashes: list[str] = []
        for image in scene.get("images", []):
            path = resolve(image["path"])
            used_names.add(path.name)
            if not path.is_file():
                problems.append("%s: missing %s" % (scene.get("id"), image["path"]))
                continue
            actual = sha256(path)
            if actual != image.get("sha256"):
                problems.append("%s: sha256 mismatch for %s"
                                % (scene.get("id"), path.name))
            hashes.append(actual)
        if len(hashes) != len(set(hashes)):
            problems.append("%s: duplicate source image inside the chapter"
                            % scene.get("id"))

    evidence = base / "evidence"
    present = {p.name for p in evidence.iterdir() if p.is_file()} if evidence.is_dir() else set()
    unused = sorted(present - used_names)
    missing = sorted(used_names - present)
    if unused and not args.allow_unused:
        problems.append("unused evidence files: " + ", ".join(unused))
    if missing:
        problems.append("evidence files missing for manifest: " + ", ".join(missing))

    outputs = manifest.get("outputs", {})
    gif_info = outputs.get("gif", {})
    if args.gif:
        gif_path = Path(args.gif)
        if not gif_path.is_absolute():
            gif_path = ROOT / gif_path
    else:
        gif_path = resolve(gif_info.get("path", "")) if gif_info.get("path") else None
    if gif_path is None or not gif_path.is_file():
        problems.append("GIF output missing")
    else:
        if gif_info.get("sha256") and sha256(gif_path) != gif_info["sha256"]:
            problems.append("GIF sha256 mismatch")
        if gif_info.get("bytes") and gif_path.stat().st_size != gif_info["bytes"]:
            problems.append("GIF size mismatch")
        header = gif_path.read_bytes()[:6]
        if header != b"GIF89a":
            problems.append("GIF header is %r, expected GIF89a" % header)
        gif = Image.open(gif_path)
        durations = []
        for index in range(gif.n_frames):
            gif.seek(index)
            durations.append(int(gif.info.get("duration", 0)))
        total_ms = sum(durations)
        print("GIF: %s" % gif_path)
        print("  frames=%d duration_ms=%d bytes=%d"
              % (gif.n_frames, total_ms, gif_path.stat().st_size))
        print("  durations=%s" % dict(sorted(Counter(durations).items())))
        if gif.n_frames != gif_info.get("frames"):
            problems.append("GIF frame count %d != manifest %r"
                            % (gif.n_frames, gif_info.get("frames")))
        if abs(total_ms / 1000.0 - float(gif_info.get("duration_s", -1))) > 0.02:
            problems.append("GIF duration %.2fs != manifest %r"
                            % (total_ms / 1000.0, gif_info.get("duration_s")))

    print("scenes=%d evidence_files=%d used_files=%d"
          % (len(manifest.get("scenes", [])), len(present), len(used_names)))
    if problems:
        print("FAIL:")
        for problem in problems:
            print("  - " + problem)
        return 1
    print("PASS: %s" % base)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
