"""L0 contract: a matrix row must enable the switches its feature depends on.

Three rows in the first packaging sweep were wrong the same way: the row turned on a
switch that is only read inside another one, so the build produced the do-nothing
demo (23,092 B) or died on a header. Each cost a build to find.

What this case does NOT do is infer dependencies by walking the Makefile's nested
`ifeq` blocks. That was tried and produced nonsense ("HWDEMO_LCD_EN needs
HWDEMO_SLEEP_EN"): a switch is often *mentioned* inside another switch's block for
an unrelated reason (a filter, a comment, a shared variable), which is not the same
as its effect being gated.

So the rules are declared, each with the evidence that produced it, and the case
also honours the Makefile's own `$(error X needs Y=y ...)` guards - those are
authoritative because the build itself refuses without them.
"""
from __future__ import annotations

import json
import re

from common import Case, FAIL, PASS, PROJECT_DIR, record

MAKEFILE = PROJECT_DIR / "Makefile"
MATRIX_PATH = PROJECT_DIR / "tools" / "pack" / "matrix.json"

ERROR_NEEDS_RE = re.compile(
    r"\$\(error\s+((?:HWDEMO|APP)_[A-Z0-9_]+)\s+needs\s+((?:HWDEMO|APP)_[A-Z0-9_]+)=y")

#: switch -> switches that must be on too. Every entry cites the measurement that
#: established it; add a line here only when a build proved the rule.
KNOWN_REQUIRES = {
    # 2026-12-06: HWDEMO_BUTTON_TOUCHKEY_EN=y alone died on "demo_button_pwrkey.h: No such file";
    # keymon reads the button demo's ring and threshold. Also enforced by an
    # $(error) guard in the Makefile, so this entry and that guard must agree.
    "HWDEMO_BUTTON_TOUCHKEY_EN": ["HWDEMO_BUTTON_PWRKEY_EN"],
}

#: switch -> the switch that gates it by *value* rather than by y/n.
VALUE_GATES = {"HWDEMO_EXTFLASH_MODE": "HWDEMO_EXTFLASH_EN"}


def declared_guards(text: str) -> dict[str, set[str]]:
    guards: dict[str, set[str]] = {}
    for match in ERROR_NEEDS_RE.finditer(text):
        guards.setdefault(match.group(1), set()).add(match.group(2))
    return guards


def case_pack_switch_dependencies(ctx):
    if not MAKEFILE.is_file() or not MATRIX_PATH.is_file():
        return FAIL, "Makefile or matrix.json missing"
    guards = declared_guards(MAKEFILE.read_text(encoding="utf-8", errors="ignore"))
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))

    # The declared table and the Makefile's own guards must not disagree.
    disagreements = []
    for switch, deps in guards.items():
        for dep in deps:
            if dep not in KNOWN_REQUIRES.get(switch, []):
                disagreements.append("%s: Makefile guard says it needs %s, the table does not"
                                     % (switch, dep))

    rules = {name: set(deps) for name, deps in KNOWN_REQUIRES.items()}
    for switch, deps in guards.items():
        rules.setdefault(switch, set()).update(deps)

    offending = list(disagreements)
    for row in matrix["artifacts"]:
        enabled = {}
        for switch in row.get("switches", []):
            name, _, value = switch.partition("=")
            enabled[name] = value
        for name, value in list(enabled.items()):
            gate = VALUE_GATES.get(name)
            if gate and enabled.get(gate) != "y":
                offending.append("%s: %s=%s requires %s=y" % (row["id"], name, value, gate))
        for switch, deps in rules.items():
            if switch not in enabled:
                continue
            missing = sorted(dep for dep in deps if enabled.get(dep) != "y")
            if missing:
                offending.append("%s: %s set without %s" % (
                    row["id"], switch, ", ".join("%s=y" % dep for dep in missing)))

    record(ctx, "l0_pack_switch_dependencies", "matrix rows satisfy known dependencies",
           "tools/pack/matrix.json + the Makefile's $(error ... needs ...) guards",
           "every row that turns on a gated switch also turns on its gate",
           "%d rule(s) (%d from the Makefile); %d offending row(s)"
           % (len(rules), len(guards), len(offending)),
           not offending)

    if offending:
        return FAIL, "; ".join(offending[:4]) + (
            " (+%d more)" % (len(offending) - 4) if len(offending) > 4 else "")
    return PASS, "%d dependency rule(s) hold for all %d matrix rows" % (
        len(rules), len(matrix["artifacts"]))


CASES = [
    Case("l0_pack_switch_dependencies", "L0", case_pack_switch_dependencies),
]
