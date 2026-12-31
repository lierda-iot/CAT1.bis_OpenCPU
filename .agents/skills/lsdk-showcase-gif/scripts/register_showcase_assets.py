#!/usr/bin/env python3
"""Register the single public showcase GIF in the asset manifest.

Usage:
    python .agents/skills/lsdk-showcase-gif/scripts/register_showcase_assets.py
    python .agents/skills/lsdk-showcase-gif/scripts/register_showcase_assets.py \
        --gif "examples/L_CT4IT02_1698W/docs/showcase/Lierda CAT.1bit.opensdk-app-showcase.gif"

Only the published GIF is a tracked public asset. The evidence archive and
preview PNGs live under docs/internal and must not be added to the public asset
manifest. This script replaces the GIF's entry only and never stages git
changes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_MANIFEST = ROOT / ".agents" / "tools" / "assets" / "manifest.json"
DEFAULT_GIF = (ROOT / "examples" / "L_CT4IT02_1698W" / "docs" / "showcase" /
               "Lierda CAT.1bit.opensdk-app-showcase.gif")
DEFAULT_VERSION = "v17"
GAP = (
    "Showcase review evidence image, not a firmware payload: its captures and "
    "composed frames come from the versioned showcase builder and are not "
    "reproducible from one tracked source file here."
)
WHY = "SDK app showcase evidence or composed frame, kept for review traceability"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gif", default=str(DEFAULT_GIF),
                        help="public showcase GIF to register (the only public showcase image)")
    parser.add_argument("--version", default=DEFAULT_VERSION,
                        help="display version used in the asset id (default: v17)")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    args = parser.parse_args()

    gif = Path(args.gif)
    if not gif.is_absolute():
        gif = ROOT / gif
    gif = gif.resolve()
    if not gif.is_file():
        print("missing public showcase GIF: %s" % gif, file=sys.stderr)
        return 2
    try:
        gif_rel = gif.relative_to(ROOT).as_posix()
    except ValueError:
        print("--gif must be inside the repository", file=sys.stderr)
        return 2
    version = args.version
    asset_id = f"showcase-{version}-{gif.stem}"

    manifest_path = Path(args.manifest)
    if not manifest_path.is_absolute():
        manifest_path = ROOT / manifest_path
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assets = manifest.setdefault("assets", [])

    old = [e for e in assets
           if e.get("path") == gif_rel or e.get("id") == asset_id]
    assets[:] = [e for e in assets
                 if e.get("path") != gif_rel and e.get("id") != asset_id]
    assets.append({
        "id": asset_id,
        "kind": "pinned",
        "path": gif_rel,
        "bytes": gif.stat().st_size,
        "sha256": sha256(gif),
        "gap": GAP,
        "why": WHY,
    })

    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("replaced %d old entries with 1 entry for %s" % (len(old), gif_rel))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
