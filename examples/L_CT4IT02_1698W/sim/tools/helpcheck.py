#!/usr/bin/env python3
"""Every tool in this directory must answer --help, and must not do work to answer it.

Round 57 found that `python .agents/tools/gates/check_all.py --help` ran the whole ten-minute batch:
the tool parsed its own flags by hand and had no help path, so "what does this accept?"
was answered by doing everything. Asking a question should not be a side effect.

Two of the two hand-parsed CLIs here had the same hole (check_all in the repository's
tools/, plan_facts in this directory - the second one was written after the first was
fixed, which is the argument for a gate rather than a habit). The nineteen tools that
use argparse got --help for free.

So this asks every *.py in the directory, discovered rather than listed - a new tool is
covered the moment it exists:

    python sim/tools/helpcheck.py --check     # exit 1 on a tool that will not answer
    python sim/tools/helpcheck.py --list      # exit code, seconds, and what it printed
    python sim/tools/helpcheck.py --selftest  # the verdicts, on synthetic runs

Three things are checked per tool: exit 0, usage text in the output, and under ten
seconds. The last one is what catches "helpful" tools that answer by rebuilding a
baseline: ten seconds is long for printing text and short for doing anything.

Exit codes: 0 every tool answers, 1 at least one does not, 2 environment problem.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
BUDGET_S = 10.0
USAGE_WORDS = ("usage", "用法")


def tool_scripts(directory: Path = TOOLS) -> list[Path]:
    """Every tool here, sorted, excluding this one's own name only if it is not a tool."""
    return sorted(path for path in directory.glob("*.py") if path.name != "__init__.py")


def verdict(returncode: int, output: str, seconds: float) -> list[str]:
    """What is wrong with one --help run. Empty list means it answered properly."""
    problems = []
    if returncode != 0:
        problems.append(f"--help exited {returncode}")
    if not any(word in output.lower() for word in USAGE_WORDS):
        problems.append("--help printed no usage text")
    if seconds > BUDGET_S:
        problems.append(f"--help took {seconds:.1f}s (budget {BUDGET_S:.0f}s)")
    return problems


def run_help(script: Path, timeout: float = 30.0) -> tuple[int, str, float]:
    started = time.time()
    try:
        done = subprocess.run([sys.executable, str(script), "--help"],
                              capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", time.time() - started
    except OSError as error:
        return 125, str(error), time.time() - started
    output = (done.stdout or "") + (done.stderr or "")
    return done.returncode, output, time.time() - started


def survey(scripts: list[Path], runner=run_help) -> list[tuple[str, int, float, list[str]]]:
    rows = []
    for script in scripts:
        code, output, seconds = runner(script)
        rows.append((script.name, code, seconds, verdict(code, output, seconds)))
    return rows


def main(argv: list[str]) -> int:
    if "--help" in argv or "-h" in argv:
        print("usage: python sim/tools/helpcheck.py [--check] [--list] [--selftest]")
        print("  --check     every tool answers --help with usage text in under "
              f"{BUDGET_S:.0f}s; exit 1 otherwise")
        print("  --list      per tool: exit code, seconds, verdict")
        print("  --selftest  the verdicts, on synthetic runs")
        return 0
    if "--selftest" in argv:
        return selftest()
    rows = survey(tool_scripts())
    if "--list" in argv:
        for name, code, seconds, problems in rows:
            verdict_text = "ok" if not problems else "; ".join(problems)
            print(f"{name:24} exit {code:<3} {seconds:5.1f}s  {verdict_text}")
    if "--check" not in argv:
        return 0
    failures = [(name, problems) for name, _c, _s, problems in rows if problems]
    if failures:
        for name, problems in failures:
            print(f"[helpcheck] {name}: {'; '.join(problems)}", file=sys.stderr)
        print(f"[helpcheck] {len(failures)} of {len(rows)} tool(s) do not answer --help",
              file=sys.stderr)
        return 1
    slowest = max((seconds for _n, _c, seconds, _p in rows), default=0.0)
    print(f"[helpcheck] {len(rows)} tool(s) answer --help with usage text "
          f"(slowest {slowest:.1f}s)")
    return 0


def selftest() -> int:
    good = verdict(0, "usage: something\n  --check", 0.2)
    assert good == [], good

    failed = verdict(1, "usage: x", 0.2)
    assert failed and "exited 1" in failed[0], failed

    silent = verdict(0, "", 0.2)
    assert silent == ["--help printed no usage text"], silent

    slow = verdict(0, "usage: x", 30.0)
    assert slow and "took 30.0s" in slow[0], slow

    # A run that does work instead of answering is caught by time, not by exit code:
    # check_all --help exited 0 after ten minutes.
    working = verdict(0, "gates: 85 pass: 85 fail: 0", 600.0)
    assert len(working) == 2, working

    scripts = [TOOLS / "sizes.py", TOOLS / "plan_facts.py"]
    rows = survey(scripts, runner=lambda script: (0, f"usage: {script.name}", 0.1))
    assert [row[0] for row in rows] == [script.name for script in scripts], rows
    assert all(not row[3] for row in rows), rows

    dead = survey([TOOLS / "sizes.py"], runner=lambda script: (124, "", 31.0))
    assert len(dead[0][3]) == 3, dead   # exit code, no usage text, over budget
    print("[helpcheck] selftest ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
