#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read the gate table and the last batch result. Never run a gate.

The gate count, the simulator-rail size and the number of gates with a "can be made
red" proof are recomputed here from the table itself, because every prose copy of them
has already drifted: sim/README.md says 82, 83 and 22 in three places, .agents/tools/gates/check_all.py
says 82 in a comment, and the real numbers are 98 / 42 / 13 (measured 2026-11-30).

    python .agents/tools/lsdk/gates.py --audit     # one table, three counts, computed
    python .agents/tools/lsdk/gates.py --check     # duplicate names, missing scripts, dead teeth
    python .agents/tools/lsdk/gates.py --last      # what the last full batch said, per gate
    python .agents/tools/lsdk/gates.py --json      # the same, for a program

The batch result is read from out/gates/last.json, which .agents/tools/gates/check_all.py writes at
the end of a full run. A subset run (--only) does not overwrite it: "last" has to mean
"last complete batch", or the answer to "why is it red" starts depending on which
single gate someone happened to re-run.

Exit codes: 0 everything asked for is consistent, 1 an inconsistency, 2 an argument or
environment problem.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CHECK_ALL = ROOT / ".agents" / "tools" / "gates" / "check_all.py"
GATE_TEETH = ROOT / "examples" / "L_CT4IT02_1698W" / "sim" / "tools" / "gate_teeth.py"
LAST = ROOT / "out" / "gates" / "last.json"

SCRIPT_SUFFIXES = (".py", ".bat", ".cmd")


def load_gates(path: Path = CHECK_ALL) -> list[tuple[str, list[str]]]:
    """The GATES table, imported rather than parsed.

    Importing runs the module's top level, which only builds the table - and it is the
    same object the batch runs, so this cannot describe a different gate list than the
    one that executes. A regex over the source would drift the first time a gate is
    built from a variable.
    """
    spec = importlib.util.spec_from_file_location("_lsdk_check_all", path)
    if spec is None or spec.loader is None:            # pragma: no cover - env problem
        raise RuntimeError("cannot load %s" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [(entry[0], list(entry[1])) for entry in module.GATES]


def teeth_gates(path: Path = GATE_TEETH) -> set[str]:
    """Gate names with a broken-copy proof, read from gate_teeth.CASES.

    Read through the AST, not by importing: gate_teeth builds temporary trees and
    copies binaries at import-adjacent cost, and a reader has no business paying that.
    """
    if not path.is_file():
        return set()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:                                # pragma: no cover - source broken
        return set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        targets = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if "CASES" not in targets or not isinstance(node.value, ast.List):
            continue
        names = set()
        for element in node.value.elts:
            if not isinstance(element, ast.Tuple) or len(element.elts) < 3:
                continue
            third = element.elts[2]
            if isinstance(third, ast.Constant) and isinstance(third.value, str):
                names.add(third.value)
        return names
    return set()


def script_of(argv: list[str], root: Path = ROOT) -> str:
    """The repository script a gate runs, as a root-relative posix path, or "".

    Gates are `[sys.executable, "path.py", ...]` by convention, but a few are `python`
    spelled out and one is a .bat, so the rule is "the first argument that is a script
    and exists relative to the root" rather than "argv[1]". `root` is a parameter so the
    tests can audit a fixture tree instead of this checkout.
    """
    for argument in argv:
        text = str(argument).replace("\\", "/")
        if not text.endswith(SCRIPT_SUFFIXES):
            continue
        candidate = Path(text)
        if not candidate.is_absolute():
            candidate = root / candidate
        if candidate.exists():
            return text
    return ""


def load_last(path: Path = LAST) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def inputs_stable(last: dict | None) -> bool:
    inputs = (last or {}).get("inputs")
    return isinstance(inputs, dict) and inputs.get("stable") is True


def input_note(last: dict | None) -> str:
    if "inputs" not in (last or {}):
        return "historical result; unfixed inputs; not current completion"
    return ("recorded input scope stable (not fully pinned)" if inputs_stable(last)
            else "UNKNOWN: input unstable")


def gate_state(last: dict | None, entry: dict) -> str:
    if not entry:
        return "not_run"
    skipped = (last or {}).get("skipped") or []
    if entry.get("status") == "SKIPPED" or entry.get("name") in skipped:
        return "not_run"
    if not inputs_stable(last):
        return "unknown"
    if entry.get("status") not in (None, "PASS", "FAIL"):
        return "unknown"
    if type(entry.get("exit")) is not int:
        return "unknown"
    return "ok" if entry["exit"] == 0 and entry.get("status") != "FAIL" else "fail"


def batch_counts(last: dict) -> tuple[int, int]:
    entries = [entry for entry in last.get("gates", []) if isinstance(entry, dict)]
    skipped = {entry.get("name") for entry in entries if entry.get("status") == "SKIPPED"}
    skipped.update(last.get("skipped") or [])
    verified = sum(gate_state(last, entry) == "ok" for entry in entries)
    declared = last.get("verified_passed", verified)
    verified = min(verified, declared) if type(declared) is int and declared >= 0 else 0
    return verified, len(skipped)


def audit(gates, teeth: set[str], last: dict | None, root: Path = ROOT) -> dict:
    """(rows, counts) for one table. Pure: no I/O, so the tests can feed it fixtures."""
    by_name = {}
    if last:
        for entry in last.get("gates", []):
            if isinstance(entry, dict) and entry.get("name"):
                by_name[entry["name"]] = entry
    rows = []
    for name, argv in gates:
        entry = by_name.get(name, {})
        rows.append({
            "name": name,
            "script": script_of(argv, root),
            "seconds": entry.get("seconds"),
            "exit": entry.get("exit"),
            "teeth": name in teeth,
            "first_error": entry.get("first_error", ""),
            "state": gate_state(last, entry),
            "note": input_note(last),
        })
    counts = {
        "gates": len(gates),
        "sim": sum(1 for name, _argv in gates if "sim" in name),
        "teeth": sum(1 for name, _argv in gates if name in teeth),
        "teeth_scenarios": int((last or {}).get("teeth_scenarios") or 0),
    }
    return {"rows": rows, "counts": counts}


def problems(gates, teeth: set[str], root: Path = ROOT) -> list[str]:
    """What is wrong with the table itself, as opposed to with the code it guards."""
    found = []
    seen = set()
    for name, _argv in gates:
        if name in seen:
            found.append("duplicate gate name: %r" % (name,))
        seen.add(name)
    for name, argv in gates:
        script = script_of(argv, root)
        if not script:
            found.append("gate %r runs no repository script: %s" % (name, argv))
        elif not (root / script).exists():
            found.append("gate %r names a script that is not there: %s" % (name, script))
    for name in sorted(teeth - seen):
        # A tooth guarding a gate that was renamed is a tooth guarding nothing, and it
        # is the quietest failure in this file: the proof still passes, it just proves
        # something else now.
        found.append("gate_teeth.CASES references a gate that does not exist: %r" % (name,))
    return found


def render(result: dict, width: int = 34) -> str:
    counts = result["counts"]
    lines = ["%d gates · %d sim · %d teeth-backed · last batch %s"
             % (counts["gates"], counts["sim"], counts["teeth"],
                "unknown" if not result.get("batch") else "%.1f s" % result["batch"])]
    lines.append("%-*s %-5s %-7s %-6s %s" % (width, "name", "rail", "sec", "teeth", "script"))
    for row in result["rows"]:
        rail = "sim" if "sim" in row["name"] else "-"
        seconds = "-" if row["seconds"] is None else "%.1f" % row["seconds"]
        lines.append("%-*s %-5s %-7s %-6s %s"
                     % (width, row["name"], rail, seconds,
                        "yes" if row["teeth"] else "no", row["script"]))
    return "\n".join(lines)


MAX_WHY_LINES = 20


def explain(last: dict | None, name: str | None = None) -> dict:
    """Why is it red? Answered from the last complete batch, never by re-running.

    A red gate's own first error line is the only thing that explains it without a
    ten-minute rebuild; the rest of the answer is the one command that reproduces it.
    """
    if last is None:
        return {"state": "no-batch", "lines": [
            "没有全批结果（out/gates/last.json 不存在）",
            "跑一次：python .agents/tools/gates/check_all.py",
        ]}
    entries = [entry for entry in last.get("gates", []) if isinstance(entry, dict)]
    stamp = str(last.get("at", ""))[:16].replace("T", " ")
    verified, skipped = batch_counts(last)
    head = "last %s batch: %s/%s verified  SKIPPED: %d  %s s  %s" % (
        last.get("scope", "?"), verified, last.get("ran"), skipped,
        last.get("seconds"), stamp)
    head += " · " + input_note(last)

    if name:
        match = [entry for entry in entries if entry.get("name") == name]
        if not match:
            hits = [entry for entry in entries if name in str(entry.get("name", ""))]
            if len(hits) != 1:
                return {"state": "unknown-gate", "lines": [head, "没有这道门：%r" % (name,)]}
            match = hits
        entry = match[0]
        state = gate_state(last, entry)
        label = {"ok": "passed", "fail": "FAILED", "unknown": "UNKNOWN", "not_run": "NOT RUN / SKIPPED"}[state]
        lines = [head, "%s  %s  %.1f s" % (entry.get("name"), label,
                                           entry.get("seconds") or 0.0)]
        if state != "ok" and entry.get("first_error"):
            lines.append("  " + str(entry["first_error"])[:200])
        lines.append('复跑：python .agents/tools/gates/check_all.py --only "%s"' % entry.get("name"))
        return {"state": "red" if state == "fail" else state, "lines": lines}

    if not inputs_stable(last):
        return {"state": "unknown", "lines": [head, "输入未固定，不能据此声称本次完成"]}
    failed = [entry for entry in entries if gate_state(last, entry) == "fail"]
    if not failed:
        if skipped:
            return {"state": "not_run", "lines": [head, "SKIPPED 项没有执行，不能算通过"]}
        if not entries or verified != last.get("ran") or len(entries) != last.get("ran"):
            return {"state": "unknown", "lines": [head, "缺少已验证的逐门结论"]}
        return {"state": "green", "lines": [head, "没有红的：这份结果里每一道都 exit 0"]}
    lines = [head, "red: %d 道" % len(failed)]
    for entry in failed[:5]:
        lines.append("  %-26s %6.1f s  %s" % (entry.get("name"), entry.get("seconds") or 0.0,
                                              str(entry.get("first_error") or "")[:110]))
        lines.append('    python .agents/tools/gates/check_all.py --only "%s"' % entry.get("name"))
    if len(failed) > 5:
        lines.append("  ...还有 %d 道" % (len(failed) - 5))
    return {"state": "red", "lines": lines[:MAX_WHY_LINES],
            "failed": [entry.get("name") for entry in failed]}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    known = {"--audit", "--check", "--last", "--json", "--help", "-h"}
    unknown = [word for word in argv if word not in known]
    if unknown:
        print("unknown argument(s): %s" % " ".join(unknown), file=sys.stderr)
        print("usage: python .agents/tools/lsdk/gates.py [--audit] [--check] [--last] [--json]",
              file=sys.stderr)
        return 2
    if "--help" in argv or "-h" in argv or not argv:
        print(__doc__.strip().splitlines()[0])
        print("  --audit  one table: name, rail, seconds, teeth, script, plus 3 counts")
        print("  --check  duplicate names, missing scripts, teeth that guard nothing")
        print("  --last   the last complete batch, per gate")
        print("  --json   the same as machine-readable JSON")
        return 0
    gates = load_gates()
    teeth = teeth_gates()
    last = load_last()
    result = audit(gates, teeth, last)
    result["batch"] = (last or {}).get("seconds")
    if "--check" in argv:
        found = problems(gates, teeth)
        for line in found:
            print("[gates] " + line, file=sys.stderr)
        if found:
            return 1
        print("[gates] %d gates, %d teeth-backed, no duplicates, no dead teeth"
              % (result["counts"]["gates"], result["counts"]["teeth"]))
        return 0
    if "--json" in argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if "--last" in argv:
        if last is None:
            print("[gates] no out/gates/last.json: run a full `python .agents/tools/gates/check_all.py`",
                  file=sys.stderr)
            return 1
        print(json.dumps(last, ensure_ascii=False, indent=2))
        return 0
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
