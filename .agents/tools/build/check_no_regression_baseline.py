#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""No-regression baseline checker (V9-01, stage 1).

WHAT THIS ANSWERS
    Did a capability disappear?  It compares an audited snapshot of the
    *gate-name set* against the tree right now.  A count is useless here:
    other sessions add gates in parallel, so both "count >= N" and
    "count < N" give wrong answers.  The set is the baseline.

DESIGN
    gates      historical, append-only set of every gate name ever registered.
    retired    gate names that are allowed to be absent, each with a reason,
               a replacement gate that must exist NOW, and a date.
    check      (gates - current) must be a subset of retired names; skills,
               context schema, budget constants and evidence anchors must
               match the snapshot.  New gates and new skills are fine.
    --update   the ONLY write path.  It may append new gates and register
               absences; it never deletes a gate name and never touches
               schema / budget / anchors / skills.  Those require review.

STAGE 1 SCOPE
    New file only.  NOT registered in .agents/tools/gates/check_all.py GATES, so it cannot
    change existing gate behaviour.  Rollback = delete this file and
    .agents/tools/build/gates_baseline.json.  Default mode is strictly read-only.

USAGE
    python .agents/tools/build/check_no_regression_baseline.py
    python .agents/tools/build/check_no_regression_baseline.py --json
    python .agents/tools/build/check_no_regression_baseline.py --selftest
    python .agents/tools/build/check_no_regression_baseline.py --update --reason "<why>"
    python .agents/tools/build/check_no_regression_baseline.py --update --reason "<why>" --replacement "<gate>"

EXIT
    0 clean / selftest passed / update written
    1 regression detected / selftest failed / invalid update
    2 sources unreadable (environment, not a regression)
"""
import argparse
import ast
import copy
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BASELINE = ROOT / ".agents" / "tools" / "build" / "gates_baseline.json"
GATES_SRC = ROOT / ".agents" / "tools" / "gates" / "gates.py"
SKILL_ROOT = ROOT / ".agents" / "skills"
PACK = ROOT / "docs" / "AI_CONTEXT.json"
BUDGET_SRC = ROOT / ".agents" / "tools" / "contextpack" / "context_cost.py"
QUALITY = ROOT / "docs" / "development" / "output-quality.md"

SCHEMA_ID = "lsdk-no-regression-baseline/1"
BUDGET_KEYS = (
    "WARN_KB", "FAIL_KB", "RED_LINE_KB", "ALWAYS_WARN_KB", "ALWAYS_FAIL_KB",
)
# Verified present in docs/development/output-quality.md on 2026-11-28.
EVIDENCE_ANCHORS = (
    "文件与命令另作复跑说明",
    "不能上推为机器测试通过",
    "不得用于",
)
TODAY = date.today().isoformat()


def read_gates():
    """Gate names from the AST of .agents/tools/gates/gates.py (never execute it).

    The table moved out of .agents/tools/gates/check_all.py into this shared module (plan V9 H6), so
    the AST walk follows it there. gates.py is a plain literal assignment, so parsing
    stays as cheap as it was.
    """
    tree = ast.parse(GATES_SRC.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "GATES" for t in node.targets
        ):
            return [e.elts[0].value for e in node.value.elts]
    raise ValueError("GATES assignment not found in .agents/tools/gates/gates.py")


def read_budget():
    """Budget constants from context_cost.py, so widening one is detectable."""
    tree = ast.parse(BUDGET_SRC.read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name):
                continue
            if target.id in BUDGET_KEYS:
                out[target.id] = ast.literal_eval(node.value)
            elif target.id == "BLOCK_CAPS":
                out["BLOCK_CAPS_FAIL"] = {
                    key: value[1]
                    for key, value in ast.literal_eval(node.value).items()
                }
    if not out:
        raise ValueError("budget constants not found in context_cost.py")
    return out


def collect():
    """Read the current tree. Pure read; nothing is written."""
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    return {
        "gates": sorted(set(read_gates())),
        "skills": sorted(p.parent.name for p in SKILL_ROOT.glob("lsdk-*/SKILL.md")),
        "context_schema": pack["schema_version"],
        "budget": read_budget(),
        "evidence_text": QUALITY.read_text(encoding="utf-8"),
    }


def make_snapshot(current, reason, today):
    return {
        "schema": SCHEMA_ID,
        "generated_at": today,
        "reason": reason,
        "gates": list(current["gates"]),
        "retired": [],
        "skills": list(current["skills"]),
        "context_schema": current["context_schema"],
        "budget": current["budget"],
        "evidence_anchors": list(EVIDENCE_ANCHORS),
        "note": (
            "gates is a historical append-only set; retired records allowed "
            "absences. Do not hand-edit: --update --reason is the only write path. "
            "No commit hash or gate count is stored on purpose: branch switches "
            "and parallel additions would cause false reds."
        ),
        "history": [
            {"date": today, "reason": reason, "added": [], "retired": []}
        ],
    }


def check(snapshot, current):
    """Pure function: return a list of problems. Empty means no regression."""
    problems = []
    if snapshot.get("schema") != SCHEMA_ID:
        problems.append("baseline schema mismatch: %r" % snapshot.get("schema"))

    known = set(snapshot.get("gates") or [])
    current_gates = set(current["gates"])
    if not known:
        problems.append("baseline has no gates")

    retired_names = set()
    for index, entry in enumerate(snapshot.get("retired") or []):
        if not isinstance(entry, dict):
            problems.append("retired[%d] is not an object" % index)
            continue
        for field in ("name", "replacement", "reason", "date"):
            if not entry.get(field):
                problems.append("retired[%d] missing %s" % (index, field))
        name = entry.get("name")
        if name in retired_names:
            problems.append("duplicate retired name: %s" % name)
        retired_names.add(name)
        replacement = entry.get("replacement")
        if replacement and replacement not in current_gates:
            problems.append(
                "retired[%d].replacement not in current GATES: %s"
                % (index, replacement)
            )

    missing = sorted(known - current_gates)
    unregistered = [g for g in missing if g not in retired_names]
    if unregistered:
        problems.append(
            "gates disappeared without a retired entry: " + ", ".join(unregistered)
        )

    skills = set(snapshot.get("skills") or [])
    if not skills:
        problems.append("baseline has no skills")
    missing_skills = sorted(skills - set(current["skills"]))
    if missing_skills:
        problems.append("skills disappeared: " + ", ".join(missing_skills))

    if snapshot.get("context_schema") != current["context_schema"]:
        problems.append(
            "context schema changed: %r -> %r"
            % (snapshot.get("context_schema"), current["context_schema"])
        )
    if snapshot.get("budget") != current["budget"]:
        problems.append("budget constants changed (widening is not allowed)")
    for anchor in snapshot.get("evidence_anchors") or list(EVIDENCE_ANCHORS):
        if anchor not in current["evidence_text"]:
            problems.append("evidence anchor missing from output-quality.md: %s" % anchor)

    history = snapshot.get("history")
    if not isinstance(history, list) or not history:
        problems.append("history missing (append-only audit trail required)")
    else:
        for index, entry in enumerate(history):
            if not isinstance(entry, dict) or not entry.get("date") or not entry.get("reason"):
                problems.append("history[%d] incomplete" % index)
    return problems


def plan_update(snapshot, current, reason, replacement, today):
    """Pure function: return (new_snapshot, None) or (None, error)."""
    if not reason or not reason.strip():
        return None, "--reason is required for any baseline write"
    if snapshot is None:
        return make_snapshot(current, reason, today), None

    updated = copy.deepcopy(snapshot)
    known = set(updated["gates"])
    current_gates = set(current["gates"])
    added = sorted(current_gates - known)
    missing = sorted(known - current_gates)
    retired_names = {entry.get("name") for entry in updated.get("retired", [])}
    fresh = [gate for gate in missing if gate not in retired_names]

    if fresh:
        if not replacement:
            return None, (
                "gates disappeared; --replacement is required: " + ", ".join(fresh)
            )
        if replacement not in current_gates:
            return None, "--replacement is not a current gate: " + replacement
        for gate in fresh:
            updated.setdefault("retired", []).append({
                "name": gate,
                "replacement": replacement,
                "reason": reason,
                "date": today,
            })

    updated["gates"] = sorted(known | set(added))
    updated["generated_at"] = today
    updated.setdefault("history", []).append({
        "date": today,
        "reason": reason,
        "added": added,
        "retired": fresh,
    })
    # context_schema / budget / evidence_anchors / skills are deliberately
    # untouched: --update cannot silently relax a capability ceiling.
    return updated, None


def load_baseline():
    if not BASELINE.is_file():
        return None
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def write_baseline(snapshot):
    tmp = BASELINE.with_name(BASELINE.name + ".tmp")
    tmp.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(BASELINE)


def selftest():
    """Positive + negative cases, entirely in memory. Never writes a file."""
    current = collect()
    snapshot = make_snapshot(current, "selftest", TODAY)
    cases = []

    def probe(name, expect_problems, got):
        cases.append((name, bool(got) == expect_problems, got))

    def cur_with(**changes):
        value = dict(current)
        value.update(changes)
        return value

    probe("positive: clean tree", False, check(snapshot, current))

    probe("1 gate deleted", True,
          check(snapshot, cur_with(gates=current["gates"][1:])))
    renamed = current["gates"][:-1] + ["renamed-probe-gate"]
    probe("2 gate renamed, unregistered", True,
          check(snapshot, cur_with(gates=renamed)))
    probe("3 skill removed", True,
          check(snapshot, cur_with(skills=current["skills"][1:])))
    probe("4 context schema changed", True,
          check(snapshot, cur_with(context_schema="other/1")))
    widened = dict(current["budget"])
    widened["FAIL_KB"] = widened["FAIL_KB"] * 10
    probe("5 budget widened", True, check(snapshot, cur_with(budget=widened)))
    probe("6 evidence anchor deleted", True,
          check(snapshot, cur_with(evidence_text="nothing here")))

    incomplete = copy.deepcopy(snapshot)
    incomplete["retired"] = [{
        "name": "probe", "replacement": current["gates"][0], "date": TODAY,
    }]
    probe("7 retired entry missing reason", True, check(incomplete, current))

    gone = current["gates"][0]
    with_bad_replacement = copy.deepcopy(snapshot)
    with_bad_replacement["retired"] = [{
        "name": gone, "replacement": gone, "reason": "probe", "date": TODAY,
    }]
    probe("8 retired replacement absent", True,
          check(with_bad_replacement, cur_with(gates=current["gates"][1:])))

    _, error = plan_update(snapshot, current, "", None, TODAY)
    probe("update without reason refused", True, [error] if error else [])
    shorter = cur_with(gates=current["gates"][1:])
    _, error = plan_update(snapshot, shorter, "probe", None, TODAY)
    probe("update silently dropping a gate refused", True, [error] if error else [])
    _, error = plan_update(snapshot, shorter, "probe", "not-a-real-gate", TODAY)
    probe("update with bogus replacement refused", True, [error] if error else [])

    with_new_gate = cur_with(gates=current["gates"] + ["new-probe-gate"])
    updated, error = plan_update(snapshot, with_new_gate, "probe add", None, TODAY)
    probe("update adding a gate is allowed", False,
          [error] if error else check(updated, with_new_gate))

    for name, ok, got in cases:
        detail = "" if ok else " -> " + "; ".join(str(item) for item in got[:2])
        print("[%s] %s%s" % ("OK" if ok else "FAIL", name, detail))
    failed = sum(1 for _, ok, _ in cases if not ok)
    print("-- selftest: %d cases, %d failed" % (len(cases), failed))
    return 0 if failed == 0 else 1


def main():
    parser = argparse.ArgumentParser(
        description="Check the append-only gate-name baseline for regressions."
    )
    parser.add_argument("--check", action="store_true", help="default read-only check")
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    parser.add_argument("--selftest", action="store_true", help="positive/negative cases, no writes")
    parser.add_argument("--update", action="store_true", help="the only write path")
    parser.add_argument("--reason", help="required with --update")
    parser.add_argument("--replacement", help="current gate replacing a disappeared one")
    args = parser.parse_args()

    try:
        if args.selftest:
            return selftest()

        current = collect()
        if args.update:
            snapshot = load_baseline()
            updated, error = plan_update(
                snapshot, current, args.reason, args.replacement, TODAY
            )
            if error:
                print("[FAIL] " + error)
                return 1
            write_baseline(updated)
            print(
                "[OK] baseline written: %d gates, %d retired, %d history entries"
                % (len(updated["gates"]), len(updated["retired"]),
                   len(updated["history"]))
            )
            return 0

        snapshot = load_baseline()
        if snapshot is None:
            print("[FAIL] baseline missing; run --update --reason \"<why>\" first")
            return 2
        problems = check(snapshot, current)
        if args.json:
            print(json.dumps({
                "ok": not problems,
                "problems": problems,
                "baseline_gates": len(snapshot["gates"]),
                "current_gates": len(current["gates"]),
                "current_skills": len(current["skills"]),
                "context_schema": current["context_schema"],
            }, ensure_ascii=False, indent=2))
        elif problems:
            for problem in problems:
                print("[FAIL] " + problem)
        else:
            print(
                "[OK] no regression: %d/%d baseline gates present, %d skills, "
                "schema %s" % (len(snapshot["gates"]), len(current["gates"]),
                               len(current["skills"]), current["context_schema"])
            )
        return 1 if problems else 0
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print("[ENV] cannot read sources: %s" % exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
