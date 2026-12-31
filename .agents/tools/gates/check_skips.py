#!/usr/bin/env python3
"""Keep every skipped test visible, justified, and accounted for.

A skip is a test that ran nothing. unittest prints the reason, which is the minimum:
the run still says OK. The failure mode this file exists to prevent is the quiet kind -
someone adds a skip because a test is inconvenient today, the suite stays green, and
the coverage that skip removed is never mentioned again.

So: a ledger lists the skips this repository accepts, each with a written reason. The
audit is two-way. A skip that is not in the ledger fails (new skips have to be argued
for); a ledger entry with no matching skip fails (a justification that outlives its
skip is a claim about code that is not there).

Identity is (file, enclosing name) - the test method, the class whose decorator
applies, or "<module>" for a module-level skip constant - because line numbers move
and reason strings can be computed.

    python .agents/tools/gates/check_skips.py            # the ledger next to this file
    python .agents/tools/gates/check_skips.py --check    # exit 1 on any disagreement
    python .agents/tools/gates/check_skips.py --discover # every skip found, for building the ledger
    python .agents/tools/gates/check_skips.py --selftest

Exit codes: 0 every skip is listed with a reason, 1 a disagreement, 2 argument problem.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER = Path(__file__).resolve().parent / "skip_ledger.json"
SCAN_ROOTS = ("tools", ".agents/tools", "examples")
SKIP_NAMES = {"skip", "skipIf", "skipUnless", "skipTest"}


class Collector(ast.NodeVisitor):
    """Find skip sites with the name that encloses them."""

    def __init__(self) -> None:
        self.enclosing = ["<module>"]
        self.sites: list[dict] = []

    def _name(self) -> str:
        # "<module>" only when the skip really is module level; a test method is
        # named Case.test_x, which is what a reader looks for in the file.
        return ".".join(self.enclosing[1:]) or "<module>"

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.enclosing.append(node.name)
        self.generic_visit(node)
        self.enclosing.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.enclosing.append(node.name)
        self.generic_visit(node)
        self.enclosing.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node: ast.Call) -> None:
        name = ""
        if isinstance(node.func, ast.Attribute):
            name = node.func.attr
        elif isinstance(node.func, ast.Name):
            name = node.func.id
        if name in SKIP_NAMES:
            self.sites.append({
                "site": self._name(),
                "line": node.lineno,
                "has_reason": _has_reason(name, node),
            })
        self.generic_visit(node)


def _reason_index(name: str) -> int:
    return 0 if name in ("skipTest", "skip") else 1


def _has_reason(name: str, node: ast.Call) -> bool:
    index = _reason_index(name)
    if len(node.args) <= index:
        return False
    reason = node.args[index]
    if isinstance(reason, ast.Constant) and isinstance(reason.value, str):
        return bool(reason.value.strip())
    # A computed reason ("build the demo first: %s" % path) still names a cause;
    # requiring a literal would push people towards a vague constant.
    return True


def skip_sites(path: Path) -> list[dict]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    collector = Collector()
    collector.visit(tree)
    return collector.sites


def test_files() -> list[Path]:
    found: list[Path] = []
    for root in SCAN_ROOTS:
        base = ROOT / root
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            parts = path.parts
            if "tests" in parts or "test" in parts:
                found.append(path)
    return found


def discover() -> list[dict]:
    rows = []
    for path in test_files():
        for site in skip_sites(path):
            rows.append({
                "file": path.relative_to(ROOT).as_posix(),
                "site": site["site"],
                "line": site["line"],
                "has_reason": site["has_reason"],
            })
    return rows


def load_ledger(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("entries", [])


def _counts(rows: list[dict]) -> dict:
    counts: dict[tuple[str, str], int] = {}
    for row in rows:
        key = (row["file"], row["site"])
        counts[key] = counts.get(key, 0) + 1
    return counts


def compare(rows: list[dict], ledger: list[dict]) -> dict:
    present = _counts(rows)
    known = {(entry["file"], entry["site"]): int(entry.get("count", 1))
             for entry in ledger}
    return {
        "unlisted": sorted(set(present) - set(known)),
        "stale": sorted(set(known) - set(present)),
        "miscounted": sorted(f"{path} {site}: {present[(path, site)]} site(s), "
                             f"ledger says {known[(path, site)]}"
                             for (path, site) in set(present) & set(known)
                             if present[(path, site)] != known[(path, site)]),
        "missing_reason": [row for row in rows if not row["has_reason"]],
    }


def findings(result: dict) -> list[str]:
    problems = []
    if result["missing_reason"]:
        problems.append("a skip without a reason: " + ", ".join(
            f"{row['file']}:{row['line']} {row['site']}" for row in result["missing_reason"]))
    for path, site in result["unlisted"]:
        problems.append(f"not in the ledger: {path} {site}")
    for detail in result["miscounted"]:
        problems.append(f"skip count changed: {detail}")
    for path, site in result["stale"]:
        problems.append(f"ledger entry has no skip: {path} {site}")
    return problems


def selftest() -> int:
    source = '''
import unittest

SKIPPED = unittest.skipUnless(False, "module level")


class Case(unittest.TestCase):
    @unittest.skip("no fixture")
    def test_one(self):
        self.skipTest("because")

    def test_two(self):
        self.skipTest()

    def test_three(self):
        self.skipTest("")
'''
    import tempfile

    with tempfile.TemporaryDirectory(prefix="skips-") as raw:
        path = Path(raw) / "tests" / "test_sample.py"
        path.parent.mkdir(parents=True)
        path.write_text(source, encoding="utf-8")
        sites = skip_sites(path)
    names = sorted(site["site"] for site in sites)
    assert names == ["<module>", "Case.test_one", "Case.test_one", "Case.test_three",
                     "Case.test_two"], names
    without = [site["site"] for site in sites if not site["has_reason"]]
    assert sorted(without) == ["Case.test_three", "Case.test_two"], without

    rows = [{"file": "a.py", "site": "Case.test_one", "line": 1, "has_reason": True}]
    result = compare(rows, [{"file": "a.py", "site": "Case.test_one", "count": 1,
                             "why": "x"}])
    assert not findings(result), findings(result)

    # A second skip hiding inside an already-listed test still has to be justified.
    result = compare(rows + [dict(rows[0], line=9)],
                     [{"file": "a.py", "site": "Case.test_one", "count": 1, "why": "x"}])
    assert result["miscounted"], result
    assert findings(result), "a changed count must be a finding"

    result = compare(rows + [{"file": "a.py", "site": "Case.test_new", "line": 2,
                              "has_reason": True}],
                     [{"file": "a.py", "site": "Case.test_one", "count": 1, "why": "x"}])
    assert result["unlisted"] == [("a.py", "Case.test_new")], result

    result = compare(rows, [{"file": "a.py", "site": "Case.test_one", "count": 1,
                             "why": "x"},
                            {"file": "a.py", "site": "Case.test_gone", "count": 1,
                             "why": "x"}])
    assert result["stale"] == [("a.py", "Case.test_gone")], result
    print("[skips] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail on any disagreement")
    parser.add_argument("--discover", action="store_true", help="print every skip site")
    parser.add_argument("--ledger", type=Path, default=LEDGER)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    rows = discover()
    if args.discover:
        for row in rows:
            mark = "" if row["has_reason"] else "   (NO REASON)"
            print(f"{row['file']}:{row['line']}  {row['site']}{mark}")
        print(f"{len(rows)} skip site(s) in {len({row['file'] for row in rows})} file(s)")
        return 0

    ledger = load_ledger(args.ledger)
    result = compare(rows, ledger)
    print(f"skips found: {len(rows)}   ledger entries: {len(ledger)}")
    problems = findings(result)
    for problem in problems:
        print(f"  {problem}")
    if not problems:
        print(f"[skips] every skip is listed with a reason ({len(rows)} site(s))")
    if args.check and problems:
        print(f"[skips] {len(problems)} disagreement(s)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
