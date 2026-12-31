#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What the board can do, and what the simulator refuses to draw.

A capability row says "this works on the board". Whether the same page can be *seen*
on the host is a different question with four different answers - it links, it needs
symbols nobody wrote, it does not compile, it does not fit, or it collides with
another page - and today that answer only exists inside `demo_probe.json`, where no
person or agent looks.

This module turns that file into one vocabulary: `runs` / `needs_shim` / `no_compile` /
`too_big` / `collides` / `unknown`. `ask` uses it to explain why a page has no frame
instead of printing `not_run`; `--audit` prints the whole route table; `--check` is the
gate, and it only fails on drift between artifacts that disagree with each other:

  * a reference frame for a page the registry does not know (tell-tale of a rename),
  * a registry page with no reference frame (the comparer has nothing to compare),
  * a capability row pointing at a directory that is not there,
  * a probe status this file has no code for (silently "unknown" is how a refusal
    stops being a refusal).

It deliberately does NOT fail on "most modules do not link": that is the measured truth
about a host that has no modem, no flash and no 8 MB working set, and a gate that goes
red on reality is a gate people learn to ignore.

Exit codes: 0 consistent, 1 drift, 2 argument or environment problem.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Run as a gate (`python .agents/tools/lsdk/caps.py --check`) this file has no package, and
# imported as `lsdk.caps` it does; the path fix makes both work with one import line.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lsdk import ask as ask_mod          # noqa: E402 - after the sys.path fix
from lsdk import codes as codes_mod      # noqa: E402

ROOT = Path(__file__).resolve().parents[3]

# probe status -> one word. The probe is the measurement; codes.py is the only place
# the mapping lives, so a new status in demo_probe.json shows up as a gate failure
# rather than as `unknown` in a hundred answers.
STATUS_CODE = codes_mod.STATUS_CODE
CODE_MEANING = codes_mod.CODE_MEANING

DEMO_SRC = ask_mod.DEMO_SRC


def demo_dirs(root: Path) -> set[str]:
    """Directory names, with the `demo_` prefix removed - the same shape as a page name."""
    directory = root / DEMO_SRC
    if not directory.is_dir():
        return set()
    return {path.name[len("demo_"):] for path in directory.glob("demo_*") if path.is_dir()}


def route_of(root: Path, page: str, names=None, probe=None) -> dict:
    """One page's route: does the registry know it, does the probe link it, is there a frame."""
    names = ask_mod.demo_names(root) if names is None else names
    probe = ask_mod.probe_table(root) if probe is None else probe
    entry = probe.get("demo_" + page, {})
    verdict = codes_mod.refusal(entry)
    return {
        "page": page,
        "registry": page in names,
        "probe_status": entry.get("status", ""),
        "code": verdict["code"],
        "meaning": verdict["meaning"],
        "detail": verdict["detail"],
        "kb": entry.get("kb"),
        "undefined": len(entry.get("undefined") or []),
        "frame": ask_mod.reference_frame(root, page) is not None,
    }


def table(root: Path) -> list[dict]:
    """Every page anyone knows about: the registry, the probe, and the frames."""
    names = ask_mod.demo_names(root)
    probe = ask_mod.probe_table(root)
    pages = set(names)
    pages |= {key[len("demo_"):] for key in probe}
    pages |= {path.stem for path in (root / ask_mod.REFERENCE_DIR).glob("*.ppm")}
    return [route_of(root, page, names, probe) for page in sorted(pages)]


def truth(root: Path) -> dict:
    """The gate: only failures that mean two artifacts disagree."""
    rows = table(root)
    registry = set(ask_mod.demo_names(root))
    frame_pages = {row["page"] for row in rows if row["frame"]}
    probe = ask_mod.probe_table(root)
    probe_pages = {key[len("demo_"):] for key in probe}
    cited = set()
    for cells in ask_mod.capability_rows(root):
        page = ask_mod.page_of_row(cells)
        if page:
            cited.add(page)
    dirs = demo_dirs(root)

    problems = []
    for page in sorted(frame_pages - registry):
        problems.append("reference frame for %r, but the registry has no such page" % page)
    for page in sorted(registry - frame_pages):
        problems.append("registry page %r has no reference frame under %s"
                        % (page, ask_mod.REFERENCE_DIR))
    for page in sorted(cited - dirs):
        problems.append("capability table points at demo_%s, which is not a directory" % page)
    for page in sorted(probe_pages - dirs):
        problems.append("probe has demo_%s, which is not a directory" % page)
    for status in sorted({str(entry.get("status", "")) for entry in probe.values()}):
        if status and status not in STATUS_CODE:
            problems.append("probe status %r has no code in STATUS_CODE" % status)

    notes = []
    for page in sorted(dirs - cited):
        notes.append("demo_%s exists but no capability row points at it" % page)
    for page in sorted(dirs - probe_pages):
        notes.append("demo_%s was never probed" % page)
    # The probe and run.py do not measure the same build: the probe can ask for
    # symbols the simulator links while another harness does not. That is a fact
    # about two harnesses, not a defect, so it is a note - but a silent one would
    # let someone "fix" a page
    # that already works.
    for row in rows:
        if row["registry"] and row["frame"] and row["code"] not in ("runs", "unknown"):
            notes.append("demo_%s 在注册表且有帧，但探针说 %s（%s）：探针口径 ≠ run.py 的构建"
                         % (row["page"], row["code"], row["detail"] or row["meaning"]))

    return {
        "schema": "lsdk-caps/1",
        "problems": problems,
        "notes": notes,
        "counts": {
            "pages": len(rows),
            "registry": len(registry),
            "frames": len(frame_pages),
            "probed": len(probe_pages),
            "cited": len(cited),
            "dirs": len(dirs),
            "runs": sum(1 for row in rows if row["code"] == "runs"),
        },
        "rows": rows,
    }


def render(result: dict, width: int = 22) -> str:
    counts = result["counts"]
    lines = ["%d 页：%d 在注册表 / %d 有参考帧 / %d 被探过 / %d 被能力表引用（%d 个 demo 目录）"
             % (counts["pages"], counts["registry"], counts["frames"], counts["probed"],
                counts["cited"], counts["dirs"]),
             "%-*s %-11s %-6s %-6s %s" % (width, "页", "route", "注册表", "帧", "说明")]
    for row in result["rows"]:
        detail = row["detail"] or ("%s KB" % row["kb"] if row["kb"] else row["meaning"])
        lines.append("%-*s %-11s %-6s %-6s %s"
                     % (width, row["page"], row["code"], "yes" if row["registry"] else "-",
                        "yes" if row["frame"] else "-", detail))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    known = {"--check", "--audit", "--json", "--help", "-h"}
    unknown = [word for word in argv if word not in known]
    if unknown:
        print("unknown argument(s): %s" % " ".join(unknown), file=sys.stderr)
        print("usage: python .agents/tools/lsdk/caps.py [--check] [--audit] [--json]", file=sys.stderr)
        return 2
    if "--help" in argv or "-h" in argv:
        print("capability truth: what links, what refuses, and where the artifacts disagree")
        print("  --check  exit 1 when the registry, the frames, the probe and the table disagree")
        print("  --audit  the whole route table, one row per page")
        print("  --json   the same as JSON")
        return 0
    result = truth(ROOT)
    if "--check" in argv:
        for line in result["problems"]:
            print("[caps] " + line, file=sys.stderr)
        if result["problems"]:
            return 1
        print("[caps] %d page(s): registry, frames, probe and capability table agree"
              % result["counts"]["pages"])
        return 0
    if "--json" in argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(render(result))
    for line in result["problems"]:
        print("PROBLEM " + line)
    if "--audit" in argv:
        for line in result["notes"]:
            print("note    " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
