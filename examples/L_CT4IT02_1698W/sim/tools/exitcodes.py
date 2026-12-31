#!/usr/bin/env python3
"""Audit the exit codes this directory promises against the ones it can emit.

Every tool here is meant to be run by a person or by .agents/tools/gates/check_all.py, and both
care about one thing: was the run a pass. That only works if the number means the
same thing everywhere, and if the meaning is written down where the caller looks.

The audit is static: for each tool, the integer literals returned from main() and
selftest() (plus sys.exit at module level) are the codes it can emit; the codes named
in its "Exit codes:" docstring line are the ones it promises. Anything emitted but
not promised, promised but not emitted, or not promised at all is a finding.

    python tools/exitcodes.py            # table
    python tools/exitcodes.py --check    # exit 1 when a tool disagrees with its line
    python tools/exitcodes.py --selftest # the parser, on synthetic sources
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
CODE_WORDS = re.compile(r"Exit codes?:", re.IGNORECASE)
DIGITS = re.compile(r"\b([0-3])\b")
EXIT_FUNCTIONS = ("main", "selftest")


def emitted_codes(source: str) -> set[int]:
    """Integer exit codes a module can produce.

    Only main() and selftest() count: a helper returning 1 for "one problem found"
    is not an exit code, and treating it as one would make the audit noise. A
    module-level constant such as EXIT_USAGE = 2 is resolved, because naming a code
    is exactly the case where the number is meant to be meaningful.
    """
    tree = ast.parse(source)
    constants = {
        target.id: node.value.value
        for node in tree.body if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant) and isinstance(node.value.value, int)
        for target in node.targets if isinstance(target, ast.Name)
    }
    codes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name in EXIT_FUNCTIONS:
            for inner in ast.walk(node):
                if isinstance(inner, ast.Return):
                    value = inner.value
                    if isinstance(value, ast.Constant) and isinstance(value.value, int):
                        codes.add(value.value)
                    elif isinstance(value, ast.Name) and value.id in constants:
                        codes.add(constants[value.id])
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in ("exit", "SystemExit") and node.args \
                    and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, int):
                codes.add(node.args[0].value)
    return codes


def delegates(source: str) -> bool:
    """True when main() hands its exit code to another function.

    Such a module can still be audited for undocumented codes, but "documented but
    not found" becomes expected rather than wrong: the number is returned by the
    callee, and following it statically is not worth the complexity here.
    """
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name in EXIT_FUNCTIONS:
            for inner in ast.walk(node):
                if isinstance(inner, ast.Return) and isinstance(inner.value, ast.Call):
                    return True
    return False


def documented_codes(source: str) -> set[int] | None:
    """Codes named in the module docstring's "Exit codes:" line, None if absent."""
    docstring = ast.get_docstring(ast.parse(source)) or ""
    for line in docstring.splitlines():
        if CODE_WORDS.search(line):
            return {int(group) for group in DIGITS.findall(line)}
    return None


def audit(path: Path) -> dict:
    source = path.read_text(encoding="utf-8")
    emitted = emitted_codes(source)
    documented = documented_codes(source)
    return {
        "name": path.name,
        "emitted": sorted(emitted),
        "documented": None if documented is None else sorted(documented),
        "missing_doc": documented is None,
        "unpromised": sorted(emitted - documented) if documented is not None else [],
        "stale": sorted(documented - emitted) if documented is not None else [],
        "delegates": delegates(source),
    }


def findings(rows: list[dict]) -> list[dict]:
    """Only the dangerous direction fails the check.

    A code the tool can emit but does not mention will surprise a caller. A
    documented code that the static pass cannot see is expected whenever main()
    delegates, so that is reported in the table and not treated as an error.
    """
    bad = []
    for row in rows:
        if row["missing_doc"] or row["unpromised"]:
            bad.append(row)
        elif row["stale"] and not row["delegates"]:
            bad.append(row)
    return bad


def render(rows: list[dict]) -> str:
    header = f"{'tool':22} {'emits':12} {'documents':12} note"
    lines = [header, "-" * len(header)]
    for row in rows:
        note = ""
        if row["missing_doc"]:
            note = "no 'Exit codes:' line"
        else:
            parts = []
            if row["unpromised"]:
                parts.append("emits " + ",".join(map(str, row["unpromised"])) + " unlisted")
            if row["stale"]:
                parts.append("documents " + ",".join(map(str, row["stale"])) + " never emitted")
            note = "; ".join(parts)
        documented = "-" if row["documented"] is None else ",".join(map(str, row["documented"]))
        if row["stale"] and row["delegates"]:
            note = "main() delegates; " + note
        lines.append(f"{row['name']:22} {','.join(map(str, row['emitted'])):12} "
                     f"{documented:12} {note}")
    return "\n".join(lines)


def selftest() -> int:
    good = '''"""Do a thing.

Exit codes: 0 ok, 2 usage problem.
"""
import sys


def main(argv):
    if not argv:
        return 2
    return 0
'''
    row = audit_source(good)
    assert row["emitted"] == [0, 2], row
    assert row["documented"] == [0, 2], row
    assert not (row["missing_doc"] or row["unpromised"] or row["stale"]), row

    unpromised = '''
"""Exit codes: 0 ok."""
def main():
    return 1
'''
    row = audit_source(unpromised)
    assert row["unpromised"] == [1], row

    stale = '''
"""Exit codes: 0 ok, 3 broke."""
def main():
    return 0
'''
    row = audit_source(stale)
    assert row["stale"] == [3], row

    absent = '"""No contract here."""\ndef main():\n    return 2\n'
    row = audit_source(absent)
    assert row["missing_doc"] is True, row

    # A helper's return is not an exit code, and sys.exit counts where it appears.
    helper = '''"""Exit codes: 0 ok."""
import sys


def count_bad(rows):
    return 1


def main():
    sys.exit(0)
'''
    row = audit_source(helper)
    assert row["emitted"] == [0], row
    print("[exitcodes] selftest ok")
    return 0


def audit_source(source: str) -> dict:
    emitted = emitted_codes(source)
    documented = documented_codes(source)
    return {
        "name": "synthetic",
        "emitted": sorted(emitted),
        "documented": None if documented is None else sorted(documented),
        "missing_doc": documented is None,
        "unpromised": sorted(emitted - documented) if documented is not None else [],
        "stale": sorted(documented - emitted) if documented is not None else [],
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail on any disagreement")
    parser.add_argument("--selftest", action="store_true", help="test the parser only")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    rows = [audit(path) for path in sorted(TOOLS_DIR.glob("*.py"))
            if path.name != Path(__file__).name]
    print(render(rows))
    bad = findings(rows)
    if args.check and bad:
        print(f"[exitcodes] {len(bad)} tool(s) disagree with their own documentation",
              file=sys.stderr)
        return 1
    if not bad:
        print(f"[exitcodes] {len(rows)} tool(s): every emitted code is documented")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
