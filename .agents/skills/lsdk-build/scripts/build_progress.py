#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Poll an LSDK build log and report trustworthy progress."""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

BUILD_END = re.compile(r"Build end\s*:\s*Time-used\s+([0-9.]+)s", re.I)
FATAL = re.compile(r"(?:make: \*\*\*|fatal error|error:|undeclared|cannot create)", re.I)
NOISE = re.compile(r"(?:make\[\d+\]:\s*)?/bin/sh:\s*Command not found", re.I)


def read_text(path: Path) -> str:
    raw = path.read_bytes() if path.exists() else b""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def snapshot(log: Path, artifact_dir: Path | None, started_ns: int) -> dict:
    text = read_text(log)
    lines = text.splitlines()
    cc = sum(1 for line in lines if re.search(r"\bCC\s+", line, re.I))
    link = sum(1 for line in lines if re.search(r"\b(?:AR|LINK)\s+", line, re.I))
    package = sum(1 for line in lines if re.search(r"\b(?:OBJCOPY|Generate:)\s*", line, re.I))
    noise = sum(1 for line in lines if NOISE.search(line))
    fatal = [line.strip() for line in lines if FATAL.search(line)]
    end = BUILD_END.search(text)
    artifacts = []
    if artifact_dir and artifact_dir.is_dir():
        for path in sorted(artifact_dir.glob("*.binpkg")) + sorted(artifact_dir.glob("*.bin")):
            try:
                if path.stat().st_mtime_ns >= started_ns and path.stat().st_size:
                    artifacts.append({"path": path.as_posix(), "bytes": path.stat().st_size})
            except OSError:
                pass
    if end:
        stage = "complete"
    elif package:
        stage = "package"
    elif link:
        stage = "link"
    elif cc:
        stage = "compile"
    else:
        stage = "starting"
    return {
        "log": log.as_posix(), "stage": stage, "cc": cc, "link": link,
        "package_steps": package, "noise_lines": noise, "fatal_lines": fatal[-3:],
        "build_seconds": float(end.group(1)) if end else None, "artifacts": artifacts,
        "complete": bool(end and artifacts and not fatal),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def render(state: dict) -> str:
    artifact = ", ".join(Path(item["path"]).name for item in state["artifacts"]) or "none yet"
    noise = " (single-line MSYS noise ignored)" if state["noise_lines"] else ""
    return (f"[{state['updated_at']}] stage={state['stage']} CC={state['cc']} "
            f"link={state['link']} package={state['package_steps']} "
            f"artifacts={artifact}{noise}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Poll an LSDK build log")
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--artifact-dir", type=Path)
    parser.add_argument("--interval", type=float, default=15.0)
    parser.add_argument("--timeout", type=float, default=0.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    started_ns = time.time_ns()
    deadline = time.monotonic() + args.timeout if args.timeout else None
    while True:
        state = snapshot(args.log, args.artifact_dir, started_ns)
        print(json.dumps(state, ensure_ascii=True) if args.json else render(state), flush=True)
        if state["complete"]:
            return 0
        if args.once:
            return 1
        if deadline and time.monotonic() >= deadline:
            return 2
        time.sleep(max(0.5, args.interval))


if __name__ == "__main__":
    sys.exit(main())
