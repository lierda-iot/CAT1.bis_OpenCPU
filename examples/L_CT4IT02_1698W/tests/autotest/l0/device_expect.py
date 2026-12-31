"""L0 contract: every capturable screen has a judgement, and the judgement has a reason.

Device frames used to be compared with zero tolerance against host baselines that cannot
reproduce the page: the watchface differs only where the clock is, and the other five
differ by 99-100 percent because the host draws a generated backdrop while the board draws
photos, a keyboard, a map or a track list. A blanket tolerance would hide real differences,
and no tolerance at all made every frame a permanent red - so the decision lives per screen
in sim/scenarios/device_expect.json, with the measurement that justified it.

This case keeps that table honest: every screen the capture tool knows must have an entry
(so a new screen cannot silently inherit "compare, zero tolerance"), every entry must name
a real screen, and every entry must say why.
"""
from __future__ import annotations

import json
import re

from common import Case, FAIL, PASS, PROJECT_DIR, record

SIM = PROJECT_DIR / "sim"
CAPTURE = SIM / "tools" / "device_capture.py"
POLICY = SIM / "scenarios" / "device_expect.json"
SCREENS_RE = re.compile(r"^SCREENS = \(([^)]*)\)", re.M)
DEMO_RE = re.compile(r"^DEMO_PAGES = \(([^)]*)\)", re.M, )
P3_RE = re.compile(r"^P3_SCREENS = \(([^)]*)\)", re.M)
P3_FILE = PROJECT_DIR / "tools" / "pack" / "device_pass.py"


def _names(text: str, pattern) -> list[str]:
    match = pattern.search(text)
    if match is None:
        return []
    return [name.strip().strip('"') for name in match.group(1).split(",") if name.strip()]


def screens() -> list[str]:
    """Every page the capture tool may be asked for.

    Three families: the app screens, the demo pages with a host baseline, and the P3
    evidence-only pages that have no baseline at all. All of them need a judgement.
    """
    capture = CAPTURE.read_text(encoding="utf-8")
    known = _names(capture, SCREENS_RE) + _names(capture, DEMO_RE)
    if P3_FILE.is_file():
        known += _names(P3_FILE.read_text(encoding="utf-8"), P3_RE)
    return known


def case_device_expect_policy(ctx):
    if not POLICY.is_file():
        return FAIL, "sim/scenarios/device_expect.json is missing"
    try:
        document = json.loads(POLICY.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return FAIL, "device_expect.json does not parse: %s" % error

    known = screens()
    if not known:
        return FAIL, "could not read SCREENS out of device_capture.py"
    table = document.get("screens", {})

    problems = []
    for screen in known:
        entry = table.get(screen)
        if entry is None:
            problems.append("%s: no judgement (it would compare with zero tolerance)"
                            % screen)
            continue
        if entry.get("mode") not in ("compare", "reference"):
            problems.append("%s: mode must be compare or reference, not %r"
                            % (screen, entry.get("mode")))
        if entry.get("mode") == "compare" and "tolerance_percent" not in entry:
            problems.append("%s: compare without a tolerance_percent" % screen)
        if not entry.get("why"):
            problems.append("%s: no reason recorded" % screen)
    for name in table:
        if name not in known:
            problems.append("%s: in the table but not a screen device_capture knows"
                            % name)

    counts = {mode: sum(1 for entry in table.values() if entry.get("mode") == mode)
              for mode in ("compare", "reference")}
    record(ctx, "l0_device_expect_policy",
           "every capturable screen has a judgement and a reason",
           "sim/scenarios/device_expect.json against device_capture.py's SCREENS",
           "each screen covered, each entry well formed, each entry reasoned",
           "%d screen(s): %d compare, %d reference, %d problem(s)"
           % (len(known), counts["compare"], counts["reference"], len(problems)),
           not problems)

    if problems:
        return FAIL, "; ".join(problems[:3]) + (
            " (+%d more)" % (len(problems) - 3) if len(problems) > 3 else "")
    return PASS, "%d screen(s) judged: %d compare, %d reference" % (
        len(known), counts["compare"], counts["reference"])


CASES = [
    Case("l0_device_expect_policy", "L0", case_device_expect_policy),
]
