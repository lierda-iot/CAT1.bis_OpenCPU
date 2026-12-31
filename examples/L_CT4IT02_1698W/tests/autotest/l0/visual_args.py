"""L0 contract: a baseline was captured with the arguments its check uses today.

The app baselines carry their capture arguments in a sidecar (`snapshots/app-*.json`
holds `sim_args`). `baselines.py` holds the arguments the check wants *now*. Nothing
compared the two, so changing a settle frame count in the table - or adding a
`--screen` - would keep comparing a frame captured under different conditions, and
the check would pass or fail for the wrong reason.

Order is not part of the argument: the sidecar records what argparse happened to see
(`--frames 20 --screen baji`) while the table lists them the other way round, so the
comparison is on the option map, not the list.

Kept separate from l0_visual_artifact_index because it reads a different pair of
files and fails for a different reason.
"""
from __future__ import annotations

import ast
import json
import re

from common import Case, FAIL, PASS, PROJECT_DIR, record

SIM = PROJECT_DIR / "sim"
SNAPSHOTS = SIM / "snapshots"
BASELINES = SIM / "tools" / "baselines.py"

ENTRY_RE = re.compile(r'\("([\w.-]+)",\s*\(([^)]*)\),\s*"([^"]+)"\)')


def option_map(args) -> dict[str, str]:
    """['--frames','20','--screen','baji'] -> {'--frames': '20', '--screen': 'baji'}."""
    result: dict[str, str] = {}
    index = 0
    while index < len(args):
        token = args[index]
        if token.startswith("--") and index + 1 < len(args) and not args[index + 1].startswith("--"):
            result[token] = args[index + 1]
            index += 2
        else:
            result[token] = ""
            index += 1
    return result


def entries(text: str) -> list[tuple[str, list[str], str]]:
    start = text.find("ENTRIES")
    end = text.find("\n)\n", start)
    body = text[start:end if end > 0 else len(text)]
    rows = []
    for match in ENTRY_RE.finditer(body):
        raw_args = match.group(2)
        try:
            args = list(ast.literal_eval("(" + raw_args + ")"))
        except (SyntaxError, ValueError):
            args = [piece.strip().strip('"') for piece in raw_args.split(",")
                    if piece.strip()]
        rows.append((match.group(1), args, match.group(3)))
    return rows


def case_visual_baseline_args(ctx):
    if not BASELINES.is_file():
        return FAIL, "sim/tools/baselines.py is missing"
    rows = entries(BASELINES.read_text(encoding="utf-8"))
    if not rows:
        return FAIL, "could not read any entry out of baselines.py"

    problems = []
    compared = 0
    for name, args, baseline in rows:
        sidecar = (SNAPSHOTS / baseline).with_suffix(".json")
        if not sidecar.is_file():
            problems.append("%s: %s has no metadata sidecar" % (name, baseline))
            continue
        try:
            recorded = json.loads(sidecar.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            problems.append("%s: %s does not parse: %s" % (name, sidecar.name, exc))
            continue
        if "sim_args" not in recorded:
            problems.append("%s: %s records no sim_args" % (name, sidecar.name))
            continue
        now, then = option_map(args), option_map(recorded["sim_args"])
        if now != then:
            diffs = sorted(set(now) | set(then))
            detail = ", ".join("%s: table=%r recorded=%r" % (k, now.get(k), then.get(k))
                               for k in diffs if now.get(k) != then.get(k))
            problems.append("%s: %s" % (name, detail))
        compared += 1

    record(ctx, "l0_visual_baseline_args", "baselines were captured with today's arguments",
           "snapshots/*.json sim_args against baselines.py's ENTRIES",
           "every baseline's recorded arguments match the ones the check passes now",
           "%d compared, %d problem(s)" % (compared, len(problems)), not problems)

    if problems:
        return FAIL, "; ".join(problems[:3]) + (
            " (+%d more)" % (len(problems) - 3) if len(problems) > 3 else "")
    return PASS, "%d baseline(s) were captured with the arguments the checks use" % compared


CASES = [
    Case("l0_visual_baseline_args", "L0", case_visual_baseline_args),
]
