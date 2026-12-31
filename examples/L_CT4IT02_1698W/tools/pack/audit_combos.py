#!/usr/bin/env python3
"""Every shipped artefact: is its switch combination one the project allows?

matrix.json names 35 artefacts - 7 apps and 28 demos - and each row carries the switches
that build it. The project Makefile refuses illegal combinations, and check_app_combo.py
can answer for one, but nothing asked the question for the whole shipping list. A row that
the Makefile rejects is an artefact the app centre advertises and nobody can build, and the
only way to find out today is to spend a build on it (8 to 19 minutes) and read the error.

This runs check_app_combo.py once per row and reports the refusals. It is static - no
toolchain, no board - so it belongs in the gate suite rather than in a build session.

    python tools/pack/audit_combos.py            # one line per artefact, then a summary
    python tools/pack/audit_combos.py --quiet    # only refusals
    python tools/pack/audit_combos.py --json out/combos.json

Exit codes: 0 every row is a legal combination; 1 at least one row is refused; 2 the matrix
or the checker is missing.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parent
# pack -> tools -> L_CT4IT02_1698W -> examples -> the repository root
ROOT = PACK.parents[3]
MATRIX = PACK / "matrix.json"
CHECKER = ROOT / ".agents" / "tools" / "build" / "check_app_combo.py"

#: The switch names the checker knows, read from its SWITCHES table. A row whose switch is
#: missing there is refused as "unknown switch" - which is what happened to retired app switches and
#: three demos: the config declared them, the table did not. Checked here so the drift is
#: reported as drift instead of as an illegal combination.
SWITCH_RE = re.compile(r'^\s+"([A-Z][A-Z0-9_]+)":\s*\(', re.M)


CONFIG = PACK.parents[1] / "config"   # pack -> tools -> the project


def declared_defaults() -> dict[str, str]:
    """Switch defaults as the project config declares them (NAME ?= value)."""
    if not CONFIG.is_file():
        return {}
    text = CONFIG.read_text(encoding="utf-8", errors="replace")
    return {m.group(1): m.group(2).strip() for m in
            re.finditer(r"^\s*([A-Z][A-Z0-9_]+)\s*[?:]?=\s*([^\s#]*)", text, re.M)}


DEFAULT_RE = re.compile(r'^\s+"([A-Z][A-Z0-9_]+)":\s*\("([^"]*)",\s*"(\w+)"\),', re.M)


def checker_defaults() -> dict[str, str]:
    """name -> default, read from the checker's SWITCHES table."""
    text = CHECKER.read_text(encoding="utf-8", errors="replace")
    return {name: default for name, default, _scope in DEFAULT_RE.findall(text)}


def known_switches() -> set[str]:
    return set(SWITCH_RE.findall(CHECKER.read_text(encoding="utf-8", errors="replace")))


def ask(switches: list[str], mode: str) -> tuple[int, str]:
    """(exit code, combined output) for one combination."""
    argv = [sys.executable, str(CHECKER), *switches, "--mode", mode]
    completed = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=120)
    return completed.returncode, ((completed.stdout or "") + (completed.stderr or "")).strip()


def first_meaningful(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("="):
            return stripped
    return ""


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quiet", action="store_true", help="only print refusals")
    parser.add_argument("--json", type=Path, default=None, help="write the audit as JSON")
    args = parser.parse_args(argv[1:])

    if not MATRIX.is_file():
        print("[combos] no matrix at %s" % MATRIX, file=sys.stderr)
        return 2
    if not CHECKER.is_file():
        print("[combos] no checker at %s" % CHECKER, file=sys.stderr)
        return 2

    artifacts = json.loads(MATRIX.read_text(encoding="utf-8")).get("artifacts", [])
    if not artifacts:
        print("[combos] the matrix names no artefacts", file=sys.stderr)
        return 2

    # Claim 2: the checker's defaults are the project's defaults. A wrong default does not
    # refuse anything outright - it makes the rules reason about a build nobody has.
    declared = declared_defaults()
    checker = checker_defaults()
    drifted = 0
    for name, default in sorted(checker.items()):
        if name not in declared:
            drifted += 1
            print("[combos] %s is in the checker's table but not declared in the project "
                  "config - add a '?=' line there so the default is discoverable" % name,
                  file=sys.stderr)
        elif declared[name] != default:
            drifted += 1
            print("[combos] %s: checker default %r, config default %r"
                  % (name, default, declared[name]), file=sys.stderr)

    # Claim 3: every switch a shipping row uses is declared by the project. Independent of
    # the checker's table - this catches a row naming a switch that does not exist at all.
    undeclared = 0
    for row in artifacts:
        for switch in row.get("switches", []):
            name = switch.split("=", 1)[0]
            if declared and name not in declared:
                undeclared += 1
                print("[combos] %-24s uses %s, which the project config does not declare"
                      % (row["id"], name), file=sys.stderr)

    known = known_switches()
    rows = []
    unknown = 0
    for row in artifacts:
        for switch in row.get("switches", []):
            name = switch.split("=", 1)[0]
            if known and name not in known:
                unknown += 1
                print("[combos] %-24s uses %s, which the checker does not know - add it to "
                      ".agents/tools/build/check_app_combo.py SWITCHES" % (row["id"], name),
                      file=sys.stderr)
    refused = 0
    for row in artifacts:
        switches = list(row.get("switches", []))
        mode = row.get("buildMode", row.get("kind", "demo"))
        code, output = ask(switches, mode)
        row_result = {"id": row["id"], "mode": mode, "switches": switches,
                      "ok": code == 0, "detail": first_meaningful(output)}
        rows.append(row_result)
        if code != 0:
            refused += 1
            print("[combos] %-24s refused: %s" % (row["id"], row_result["detail"]),
                  file=sys.stderr)
        elif not args.quiet:
            print("[combos] %-24s ok  %s" % (row["id"], " ".join(switches) or "(defaults)"))

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"artifacts": rows, "refused": refused},
                                        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if drifted:
        print("[combos] %d of %d checker defaults disagree with the project config"
              % (drifted, len(checker)), file=sys.stderr)
        return 1
    if undeclared:
        print("[combos] %d switch name(s) used by the matrix are not declared in the config"
              % undeclared, file=sys.stderr)
        return 1
    if unknown:
        print("[combos] %d switch name(s) missing from the checker's vocabulary"
              % unknown, file=sys.stderr)
        return 1
    if refused:
        print("[combos] %d of %d artefacts have a refused combination"
              % (refused, len(rows)), file=sys.stderr)
        return 1
    print("[combos] %d artefact(s): every switch combination is one the project allows, "
          "and all %d checker defaults match the config" % (len(rows), len(checker)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
