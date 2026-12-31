"""L0 contract: the page counts the plan quotes are the ones the tool derives.

P1/P2/P3 have each changed size at least once while the simulator work went on - P3 went
from nine pages to seven when battery_ui and audio_meter gained host pages, P2 from four to
eight - and every change was a number edited by hand in prose. One of them stayed nine for
three rounds.

So the plan carries one machine-readable line and nothing else:

    <!-- device-pass: app=6 demo=7 p3=6 all=19 -->

device_pass.py --markers produces it from matrix.json and the baseline directories, and
this case compares the two. Prose around it is free; the numbers are not.
"""
from __future__ import annotations

import re
import subprocess
import sys

from common import Case, FAIL, PASS, PROJECT_DIR, REPO_ROOT, record

TOOL = PROJECT_DIR / "tools" / "pack" / "device_pass.py"
PLAN = REPO_ROOT / "docs" / "internal" / "examples" / "L_CT4IT02_1698W" / "docs" / "visual-regression-plan.md"
MARKER = re.compile(r"<!--\s*device-pass:\s*([^>]*?)\s*-->")


def counts(text: str) -> dict[str, str] | None:
    """'app=6 demo=8 p3=7 all=21' -> {'app': '6', ...}, or None if it is malformed."""
    pairs = dict(piece.split("=", 1) for piece in text.split() if "=" in piece)
    return pairs if set(pairs) == {"app", "demo", "p3", "all"} else None


def case_plan_device_counts(ctx):
    if not TOOL.is_file():
        return FAIL, "tools/pack/device_pass.py is missing"
    if not PLAN.is_file():
        return FAIL, "docs/visual-regression-plan.md is missing"

    found = MARKER.search(PLAN.read_text(encoding="utf-8"))
    if found is None:
        return FAIL, "the plan has no <!-- device-pass: ... --> line to check"
    claimed = counts(found.group(1))
    if claimed is None:
        return FAIL, "the marker is malformed: %r" % found.group(1)

    completed = subprocess.run([sys.executable, str(TOOL), "--markers"],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=120)
    if completed.returncode != 0:
        return FAIL, "device_pass.py --markers exited %d" % completed.returncode
    derived = counts(completed.stdout.strip())
    if derived is None:
        return FAIL, "unexpected --markers output: %r" % completed.stdout.strip()

    record(ctx, "l0_plan_device_counts", "the plan's P1/P2/P3 counts are derived, not typed",
           "the <!-- device-pass: ... --> marker against device_pass.py --markers",
           "app / demo / p3 / all agree",
           "marker says %s, the tool says %s"
           % (found.group(1), completed.stdout.strip()), claimed == derived)

    if claimed != derived:
        return FAIL, ("the plan says %s but the tool derives %s - run "
                      "device_pass.py --markers and update the marker"
                      % (found.group(1), completed.stdout.strip()))
    return PASS, "the plan quotes the derived counts (%s)" % completed.stdout.strip()


CASES = [
    Case("l0_plan_device_counts", "L0", case_plan_device_counts),
]
