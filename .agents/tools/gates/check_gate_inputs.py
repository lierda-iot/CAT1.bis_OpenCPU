#!/usr/bin/env python3
"""Check that every script a gate runs is actually in the repository.

A gate names a script; the batch runs it; both happen on a working tree where a file
can exist without being committed. Then the batch is green here and red on any clone,
which is the worst arrangement: the person who ran it sees green, and the failure
lands on whoever tries to reproduce it.

Measured 2026-11-28: a clean clone of this branch failed 11 of 76 gates, seven of them
because the test script the gate names was untracked in the original tree.

Two levels:

- existence (always checked): a gate whose script cannot be found is a broken batch.
- tracking (--strict): the script exists but git does not carry it, so the green is
  local to this machine. The same probe runs over the repository modules each gate script
  imports, because a test script alone is not a runnable gate: committing the tests
  without the modules they import would leave those gates failing on ImportError in a
  clone, and would look fixed here.

The strict half is now the default in .agents/tools/gates/check_all.py: a full batch fails when a gate
input exists here but is not in git, because that green cannot be reproduced from a
clone (plan V9 item H3). Pass `--allow-untracked` to that batch for local-only iteration.
The seven scripts and six modules measured untracked on 2026-11-28 have since been
committed, so `--strict` below reports zero.

    python .agents/tools/gates/check_gate_inputs.py --strict

    python .agents/tools/gates/check_gate_inputs.py            # table
    python .agents/tools/gates/check_gate_inputs.py --check    # fail if a script is missing
    python .agents/tools/gates/check_gate_inputs.py --strict   # also fail if a script is untracked
    python .agents/tools/gates/check_gate_inputs.py --selftest

Exit codes: 0 every gate input is present (and tracked, with --strict), 1 a problem,
2 argument problem.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GATES_SRC = ROOT / ".agents" / "tools" / "gates" / "gates.py"
IMPORT_RE = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][\w.]*)", re.M)
# Trees whose .py files are vendored or generated: they can share a module name with a
# stdlib one (`gdb/types.py` matched `import types`) and are never a gate's own helper.
VENDOR_PARTS = {"toolchain", "thirdparty", "msys64", "node_modules", "__pycache__",
                "vendor", "gi", "test", "upstream"}


def module_index(root=None):
    """{module name: [repo-relative .py paths]} for resolving an import name.

    Built from the filesystem rather than from git: a module that is untracked is exactly
    the case being looked for, so it must be findable. Stdlib and installed packages
    resolve to nothing and are skipped.
    """
    root = root or ROOT
    index = {}
    for base in ("tools", "examples", ".agents"):
        for candidate in (root / base).rglob("*.py"):
            if VENDOR_PARTS.intersection(candidate.parts):
                continue
            index.setdefault(candidate.stem, []).append(
                candidate.relative_to(root).as_posix())
    return index


def imported_modules(script, index, text=None):
    """The repository files a gate script imports, deduplicated, in source order.

    Resolution is by module name, which can collide (two `helper.py` in different trees).
    The preference is: a candidate that contains the script (same subtree), then the
    shallowest path, then the name. A missed import costs one line of the report and never
    a false alarm, so no import syntax beyond plain `import x` / `from x import y` is
    attempted.
    """
    if text is None:
        try:
            text = (ROOT / script).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
    script_dir = Path(script).parent.as_posix()
    found = []

    def rank(candidate):
        parent = Path(candidate).parent.as_posix()
        inside = script_dir == parent or script_dir.startswith(parent + "/")
        return (0 if inside else 1, -len(parent), candidate)

    for name in IMPORT_RE.findall(text):
        candidates = index.get(name.split(".")[0])
        if not candidates:
            continue
        best = min(candidates, key=rank)
        if best not in found:
            found.append(best)
    return found


def load_gate_table(path=None):
    """The gate table module, imported by path (default .agents/tools/gates/gates.py).

    The old version regex-scanned .agents/tools/gates/check_all.py's source for quoted .py paths. A
    change to the table's shape in that file could make the regex match nothing and the
    audit still report "0 untracked" (plan V9, finding F13). Importing the table module
    it shares with the batch cannot describe a different gate list than the one that runs.
    """
    path = Path(path) if path else GATES_SRC
    spec = importlib.util.spec_from_file_location("_lsdk_gates", path)
    if spec is None or spec.loader is None:            # pragma: no cover - env problem
        raise RuntimeError("cannot load %s" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def gate_scripts(entries) -> list[str]:
    """Every .py/.bat/.cmd path a gate entry names, in order, without duplicates.

    Derived from each entry's argv, never from a source regex: shape-tolerant, so a gate
    whose argv is built from a variable still contributes its script.
    """
    seen: list[str] = []
    for entry in entries:
        for argument in entry[1]:
            text = str(argument).replace("\\", "/")
            if text.endswith((".py", ".bat", ".cmd")) and text not in seen:
                seen.append(text)
    return seen


def tracked_files() -> set[str]:
    """Every path git tracks, in one call: 66 single-file probes cost 17 s.

    Bytes, not text: the tree has non-ASCII file names and the console code page is
    GBK, so decoding the listing as text raised UnicodeDecodeError (measured).
    """
    done = subprocess.run(["git", "ls-files", "-z"], cwd=str(ROOT), capture_output=True)
    blob = done.stdout or b""
    if done.returncode != 0:
        return set()
    return {entry.decode("utf-8", "surrogateescape")
            for entry in blob.split(b"\0") if entry}


def is_tracked(path: str) -> bool:
    return path in tracked_files()


def audit(scripts: list[str], tracker=None, exists=None, index=None) -> dict:
    """Classify each script and the repository modules it imports.

    All three probes are injectable so the selftest can lie without touching the tree.
    """
    if exists is None:
        exists = lambda path: (ROOT / path).is_file()      # noqa: E731 - one call site
    if tracker is None:
        tracked = tracked_files()
        tracker = lambda path: path in tracked             # noqa: E731 - one map, 66 lookups
    if index is None:
        index = module_index()
    missing, untracked, untracked_imports = [], [], []
    for script in scripts:
        if not exists(script):
            missing.append(script)
            continue
        if not tracker(script):
            untracked.append(script)
        for module in imported_modules(script, index):
            if module in scripts or module in untracked_imports or module in missing:
                continue
            if not tracker(module):
                untracked_imports.append(module)
    return {"missing": missing, "untracked": untracked,
            "untracked_imports": untracked_imports, "total": len(scripts)}


def findings(result: dict, strict: bool) -> list[str]:
    problems = [f"missing: {path}" for path in result["missing"]]
    if strict:
        problems += [f"untracked: {path}" for path in result["untracked"]]
        problems += [f"untracked (imported): {path}"
                     for path in result["untracked_imports"]]
    return problems


def render(result: dict) -> str:
    lines = [f"gate scripts: {result['total']}",
             f"missing on disk: {len(result['missing'])}",
             f"present but untracked: {len(result['untracked'])}",
             f"imported by them, untracked: {len(result['untracked_imports'])}"]
    for path in result["missing"]:
        lines.append(f"  MISSING    {path}")
    for path in result["untracked"]:
        lines.append(f"  UNTRACKED  {path}")
    for path in result["untracked_imports"]:
        lines.append(f"  UNTRACKED  {path}  (imported)")
    return "\n".join(lines)


def selftest() -> int:
    sample = [
        ("a", [sys.executable, "tools/one.py"]),
        ("b", [sys.executable, "tools/two.py", "--levels", "0", "2"],
         {"SOME_VAR": "1"}),
        ("c", [sys.executable, "examples/x/tests/test_three.py"]),
        ("d", [sys.executable, "-c", "print('tools/not_a_path.py')"]),
    ]
    scripts = gate_scripts(sample)
    assert scripts == ["tools/one.py", "tools/two.py",
                       "examples/x/tests/test_three.py"], scripts

    def tracker(path: str) -> bool:
        return path != "tools/two.py"

    def exists(path: str) -> bool:
        return path != "tools/gone.py"

    # An import index that can lie, including a name that exists in two trees: the
    # candidate containing the importing script must win over the shallower stranger.
    index = {"helper": ["tools/helper.py", ".agents/tools/product/helper.py"],
             "shared": ["tools/shared.py"]}
    fixture = "import os\nimport helper\nfrom shared import thing\n"
    assert imported_modules(".agents/tools/product/tests/test_x.py", index, fixture) == [
        ".agents/tools/product/helper.py", "tools/shared.py"], imported_modules(
            ".agents/tools/product/tests/test_x.py", index, fixture)
    assert imported_modules("tools/tests/test_y.py", {"nothing": []}, fixture) == []

    result = audit(["tools/one.py", "tools/two.py", "tools/gone.py"], tracker, exists,
                   index={})
    assert result["missing"] == ["tools/gone.py"], result
    assert result["untracked"] == ["tools/two.py"], result
    assert result["untracked_imports"] == [], result
    assert len(findings(result, strict=False)) == 1
    assert len(findings(result, strict=True)) == 2
    assert "UNTRACKED  tools/two.py" in render(result)

    # A tracked script importing an untracked module is the case that motivated this: the
    # gate looks fine in the working tree and cannot run in a clone.
    imports_result = {"missing": [], "untracked": [],
                      "untracked_imports": [".agents/tools/product/notes.py"], "total": 1}
    assert findings(imports_result, strict=False) == []
    assert findings(imports_result, strict=True) == [
        "untracked (imported): .agents/tools/product/notes.py"]
    assert "(imported)" in render(imports_result)
    print("[gate-inputs] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail when a script is missing")
    parser.add_argument("--strict", action="store_true",
                        help="also fail when a script exists but is untracked")
    parser.add_argument("--gates", "--check-all", dest="gates", type=Path, default=GATES_SRC,
                        help="the gate table module (default: .agents/tools/gates/gates.py; "
                             "--check-all is the old name and still works)")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    table = load_gate_table(args.gates)
    result = audit(gate_scripts(table.GATES))
    print(render(result))
    problems = findings(result, args.strict)
    if problems:
        for problem in problems:
            print(f"  {problem}")
        print(f"[gate-inputs] {len(problems)} problem(s)", file=sys.stderr)
        if args.check or args.strict:
            return 1
    else:
        print(f"[gate-inputs] {result['total']} script(s): present"
              + (", tracked" if args.strict else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
