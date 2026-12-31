"""L0 contract: the UI visual artefacts stay findable, checked and attributable.

Three kinds of rot happen quietly here:

  * a baseline exists that nothing checks (or a check points at a file that is
    gone) - the sim silently stops protecting that page;
  * the list of screens a capture tool knows diverges from the baselines that
    exist, so a "capture all" run quietly covers fewer pages than it claims;
  * a device frame is committed without its log or without any record of where it
    came from, which turns a measurement into an unsourced image.

This case is static: it reads files and source text, needs no board, and runs in
milliseconds. It does not judge the pixels - `baselines.py --check` and the
`sim demo scene` gate do that.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from common import Case, FAIL, PASS, PROJECT_DIR, record


def tracked(path: Path) -> bool:
    """True when git tracks this file. A capture log outside git is not provenance."""
    root = PROJECT_DIR.parent.parent
    completed = subprocess.run(["git", "ls-files", "--error-unmatch",
                                path.relative_to(root).as_posix()],
                               capture_output=True, text=True, cwd=str(root))
    return completed.returncode == 0

SIM = PROJECT_DIR / "sim"
SNAPSHOTS = SIM / "snapshots"
BASELINES = SIM / "tools" / "baselines.py"
DEMO_SCENE = SIM / "tools" / "demo_scene.py"
SIM_DEMO = SIM / "src" / "sim_demo.c"
DEVICE_CAPTURE = SIM / "tools" / "device_capture.py"

ENTRY_RE = re.compile(r'\("([\w.-]+)",\s*\(([^)]*)\),\s*"([^"]+)"\)')
# The tables carry two shapes: PAGE_CHECKS rows ("name": ( ... )) and REFERENCE_FRAMES rows
# ("name": 60). A reference-only page is still a page, so both count.
DEMO_PAGE_RE = re.compile(r'^    "([a-z_0-9]+)": [\d(]', re.M)
SCREENS_RE = re.compile(r"^SCREENS\s*=\s*\(([^)]*)\)", re.M)
# { "name", entry, source } rows in the simulator demo registry.
SIM_PAGE_RE = re.compile(r'^\s*\{ "([a-z_]+)",', re.M)
QUOTED_RE = re.compile(r'"([\w.-]+)"')


def _entries(text: str, marker: str) -> list[tuple[str, str]]:
    """(name, baseline file) for the tuple table that follows `marker`."""
    start = text.find(marker)
    if start < 0:
        return []
    end = text.find(")\n", text.find("= (", start))
    body = text[start:end if end > 0 else len(text)]
    return [(m.group(1), m.group(3)) for m in ENTRY_RE.finditer(body)]


def case_visual_artifact_index(ctx):
    problems = []

    # 1. Every app baseline is under a check, and every check has its file.
    baselines_text = BASELINES.read_text(encoding="utf-8")
    entries = _entries(baselines_text, "ENTRIES")
    listed = {name for name, _ in entries}
    checked_files = {name for _, name in entries}
    for entry_name, baseline in entries:
        if not (SNAPSHOTS / baseline).is_file():
            problems.append("%s: baseline %s is missing" % (entry_name, baseline))
    for path in sorted(SNAPSHOTS.glob("*.ppm")):
        if path.name not in checked_files:
            problems.append("%s: baseline exists but no check runs it" % path.name)

    # 2. Every demo baseline has a page definition in demo_scene.py.
    demo_text = DEMO_SCENE.read_text(encoding="utf-8")
    pages = set(DEMO_PAGE_RE.findall(demo_text))
    for path in sorted((SNAPSHOTS / "demo").glob("*.ppm")):
        if path.stem not in pages:
            problems.append("demo/%s: no page named %s in demo_scene.py"
                            % (path.name, path.stem))
    for page in sorted(pages):
        if not (SNAPSHOTS / "demo" / ("%s.ppm" % page)).is_file():
            problems.append("demo_scene.py: page %s has no baseline" % page)

    # 3. Every page the simulator offers is under a check. Adding a page to
    #    sim_demo.c without a demo_scene.py entry leaves it unverified, and adding it
    #    to the scene without run.py's DEMOS makes the gate's own consistency check
    #    fail - both are the same omission seen from two sides.
    sim_pages = set(SIM_PAGE_RE.findall(SIM_DEMO.read_text(encoding="utf-8")))
    for page in sorted(sim_pages - pages):
        problems.append("%s: the simulator offers this page but demo_scene.py has no check"
                        % page)

    # 4. The capture tool's screen list is exactly the set of app baselines.
    capture = SCREENS_RE.search(DEVICE_CAPTURE.read_text(encoding="utf-8"))
    screens = set(QUOTED_RE.findall(capture.group(1))) if capture else set()
    app_screens = {name.split("app-", 1)[1].removesuffix(".ppm")
                   for name in checked_files if name.startswith("app-")}
    if screens != app_screens:
        problems.append("device_capture.py screens %s != app baselines %s"
                        % (sorted(screens), sorted(app_screens)))

    # 5. Every committed device frame has its log and a README that says where it
    #    came from. An image without provenance is not evidence.
    for device_dir in sorted(SNAPSHOTS.glob("**/device")):
        files = [p for p in device_dir.iterdir() if p.is_file()]
        pngs = [p for p in files if p.suffix == ".png"]
        logs = [p for p in files if p.suffix == ".log"]
        if pngs and not (device_dir / "README.md").is_file():
            problems.append("%s: %d device frame(s) but no README.md recording provenance"
                            % (device_dir.relative_to(SIM), len(pngs)))
        if pngs and not logs:
            problems.append("%s: device frames without a capture log"
                            % device_dir.relative_to(SIM))
        # Presence on disk is not enough: *.log is gitignored globally, so a capture log
        # can sit next to its frame and never reach a clone - which is exactly what had
        # happened to the old template frames and their boot log.
        untracked = [p for p in logs if not tracked(p)]
        if untracked:
            problems.append("%s: %d capture log(s) are not tracked by git (%s); the .gitignore"
                            " exception for snapshots/**/device/*.log is what keeps the frame"
                            " and its provenance together"
                            % (device_dir.relative_to(SIM), len(untracked),
                               ", ".join(p.name for p in untracked[:2])))

    record(ctx, "l0_visual_artifact_index", "visual artefacts are indexed and attributable",
           "sim/snapshots + baselines.py + demo_scene.py + device_capture.py",
           "every baseline is checked, every page has a baseline, every committed "
           "device frame has a log and a README",
           "%d app baseline(s), %d demo page(s), %d problem(s)"
           % (len(checked_files), len(pages), len(problems)),
           not problems)

    if problems:
        return FAIL, "; ".join(problems[:4]) + (
            " (+%d more)" % (len(problems) - 4) if len(problems) > 4 else "")
    return PASS, ("%d baselines all checked, %d demo pages paired, device frames attributed"
                  % (len(checked_files), len(pages)))


CASES = [
    Case("l0_visual_artifact_index", "L0", case_visual_artifact_index),
]
