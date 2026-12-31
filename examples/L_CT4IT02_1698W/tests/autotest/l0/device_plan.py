"""L0 contract: the device-frame plan still maps every screen to a real artefact.

P1 of the visual plan builds one bench firmware per screen. The screen-to-artefact
mapping lives in tools/pack/device_pass.py and is derived against matrix.json, so it can
rot silently: rename an artefact, drop a switch, or retire a baseline, and the plan would
happily print a build that cannot produce that screen.

Rather than duplicate the derivation here, the case runs the tool's own --check, which is
where the mapping and its rules live.
"""
from __future__ import annotations

import subprocess
import sys

from common import Case, FAIL, PASS, PROJECT_DIR, record

TOOL = PROJECT_DIR / "tools" / "pack" / "device_pass.py"


def case_device_pass_plan(ctx):
    if not TOOL.is_file():
        return FAIL, "tools/pack/device_pass.py is missing"
    completed = subprocess.run([sys.executable, str(TOOL), "--check"],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=120)
    text = (completed.stdout or "") + (completed.stderr or "")
    record(ctx, "l0_device_pass_plan", "every screen maps to the artefact that builds it",
           "tools/pack/device_pass.py --check against matrix.json and the host baselines",
           "21 screens (6 app + 8 demo with baselines + 7 evidence-only) map, exit 0",
           text.strip().splitlines()[-1] if text.strip() else "(no output)",
           completed.returncode == 0)
    if completed.returncode != 0:
        return FAIL, text.strip().replace("\n", "; ")[:300]
    return PASS, "21 screen(s) map to an artefact with its switches"


CASES = [
    Case("l0_device_pass_plan", "L0", case_device_pass_plan),
]
