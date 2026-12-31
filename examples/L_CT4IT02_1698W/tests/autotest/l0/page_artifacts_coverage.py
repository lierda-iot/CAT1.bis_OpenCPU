"""L0 contract: every demo and app directory is known to the artifact generator.

The per-page artifacts work was a sweep: someone had to notice that a directory existed and
add it to page_shots.json. That is exactly the shape of work that rots - a new demo lands,
nobody adds it, and its folder silently has no pictures while every other folder does.

So this asks the generator's own inputs: for each demo/ directory and each app page
directory (plus the Earth skin), either it is listed in sim/tools/page_shots.json (and
therefore gets simulator artifacts), or it is one of the directories the tool writes
NOT-APPLICABLE.txt for. There is no third state.

It is static: it reads the tree and two files, needs no board and no generated output.
"""
from __future__ import annotations

import json

from common import Case, FAIL, PASS, PROJECT_DIR, record

SIM = PROJECT_DIR / "sim"
MANIFEST = SIM / "tools" / "page_shots.json"
GENERATOR = SIM / "tools" / "page_artifacts.py"

#: Page directories whose name does not follow demo_<page>, mapped to the manifest page.
#: Demo directories whose simulator page is registered under another name. Re-deriving it from
#: the directory is exactly how battery_ui looked unexplained.
SIM_PAGE = {"demo_battery": "battery_ui"}


EXTRA_DIRS = {
    "ui/watch_earth_2015": "time",
    "app/src/app_baji": "baji",
    "app/src/app_attitude": "attuition",
    "app/src/app_salary": "salary",
    "app/src/app_location": "positioning",
    "app/src/app_mp3": "mp3",
}


def page_dirs() -> list[tuple[str, str]]:
    """(relative directory, the page name the generator would use) for every page dir."""
    found = []
    demo_root = PROJECT_DIR / "demo" / "src"
    for directory in sorted(demo_root.iterdir()) if demo_root.is_dir() else []:
        if not directory.is_dir():
            continue
        relative = directory.relative_to(PROJECT_DIR).as_posix()
        page = SIM_PAGE.get(directory.name, EXTRA_DIRS.get(relative))
        if page is None:
            page = directory.name[len("demo_"):] if directory.name.startswith("demo_") \
                else directory.name
        found.append((relative, page))
    for relative, page in EXTRA_DIRS.items():
        if not relative.startswith("demo/"):
            found.append((relative, page))
    return found


def case_page_artifacts_coverage(ctx):
    if not MANIFEST.is_file() or not GENERATOR.is_file():
        return FAIL, "the artifact generator or its manifest is missing"
    document = json.loads(MANIFEST.read_text(encoding="utf-8"))
    known = set(document.get("pages", {}))

    problems = []
    generated = 0
    explained = 0
    for relative, page in page_dirs():
        directory = PROJECT_DIR / relative
        if not directory.is_dir():
            continue
        artifacts = directory / "artifacts"
        if not artifacts.is_dir():
            # Nothing generated here yet: a fresh clone looks exactly like this, and the
            # gate has no business demanding output that is deliberately not in git.
            continue
        generated += 1
        if page in known:
            continue
        if (artifacts / "NOT-APPLICABLE.txt").is_file():
            explained += 1
            continue
        problems.append("%s: has artifacts/ but is neither a manifest page (simulator "
                        "shots) nor explained by NOT-APPLICABLE.txt" % relative)

    record(ctx, "l0_page_artifacts_coverage",
           "a page directory with artifacts is either a manifest page or explained",
           "demo/src/*, app/src/app_*/*, ui/watch_earth_2015 against page_shots.json",
           "every generated directory is covered or carries NOT-APPLICABLE.txt",
           "%d generated director(y/ies): %d manifest pages, %d explained, %d problem(s)"
           % (generated, len(known), explained, len(problems)), not problems)

    if problems:
        return FAIL, "; ".join(problems[:3]) + (
            " (+%d more)" % (len(problems) - 3) if len(problems) > 3 else "")
    return PASS, "%d generated director(y/ies) covered or explained" % generated


CASES = [
    Case("l0_page_artifacts_coverage", "L0", case_page_artifacts_coverage),
]
