#!/usr/bin/env python3
"""Check the numbers the simulator's own README claims.

Documentation drifts by arithmetic: a source file is added, a baseline appears, a
scenario grows a run, and the paragraph that said "238 个源文件" keeps saying it.
Nobody notices, because a stale number in prose fails no gate - it just quietly
misleads the next person who budgets from it.

So the counts in README.md are treated as claims about the tree, and this checks
them against the tree:

    python tools/doc_facts.py --check      # every claim, exit 1 on a mismatch
    python tools/doc_facts.py --selftest    # the checker itself, on planted lies

What it does not check: prose, measurements with dates on them (a 2026-11-28
timed reading is a historical fact, not a claim about today), or anything the
tree cannot answer. Only counts that have a single machine-readable source.
Exit codes: 0 every claim matches the tree, 1 a count or path is wrong, 2 environment or argument problem.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
README = SIM_DIR / "README.md"
SNAPSHOTS = SIM_DIR / "snapshots"
SCENARIO = SIM_DIR / "scenarios" / "smoke.json"


def live_source_count() -> int:
    """How many .c the build actually compiles (PRODUCT_SOURCES, deduped)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build as build_module
    return len(build_module.collect_sources())


def live_baseline_count() -> int:
    return len(sorted(SNAPSHOTS.glob("*.ppm")))


def live_scenario_counts() -> tuple[int, int]:
    data = json.loads(SCENARIO.read_text(encoding="utf-8"))
    return len(data["runs"]), len(data["expect"])


def claims(text: str) -> list[tuple[str, str, int]]:
    """(label, pattern, expected) for every claim the README makes.

    Anchored on the phrase, not on the number, so the number can move without the
    pattern having to be edited.
    """
    return [
        ("sources", r"(\d+) 个源文件", live_source_count()),
        # The timing table's denominator is the source count; the numerator is
        # however many files were stale, so only the denominator is a claim.
        ("sources (timing table)", r"\|\s*\d+ / (\d+) \|", live_source_count()),
        ("baselines", r"(\d+|[一二三四五六七八九十])张基线", live_baseline_count()),
        ("scenario runs", r"(\d+) 个 run", live_scenario_counts()[0]),
        ("scenario claims", r"(\d+) 条场景断言", live_scenario_counts()[1]),
    ]


CHINESE_NUMBERS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
                   "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def as_number(token: str) -> int:
    if token.isdigit():
        return int(token)
    return CHINESE_NUMBERS[token]


def path_claims(text: str) -> list[str]:
    """Paths the README names in backticks, which had better exist.

    Only tokens that look like this repository's own files (a known root and a
    real extension) are checked.  Command lines, flags and illustrative names
    with placeholders are left alone: a checker that cries wolf gets ignored,
    which is worse than not having one.
    """
    found = []
    for token in re.findall(r"`([^`\n]+)`", text):
        candidate = token.strip().replace("\\", "/")
        if "<" in candidate or ">" in candidate or "*" in candidate:
            continue
        if not re.match(r"(tools|src|shim|platform|snapshots|scenarios|include)/"
                        r"[\w./-]+\.(py|c|h|json|ppm|md|txt)$", candidate):
            continue
        found.append(candidate)
    return found


def missing_paths(text: str) -> list[str]:
    missing = []
    for candidate in path_claims(text):
        if (SIM_DIR / candidate).exists():
            continue
        # A README may name a path relative to the repository instead.
        if (SIM_DIR.parents[2] / candidate).exists():
            continue
        missing.append(candidate)
    return missing


def check(text: str) -> list[str]:
    """Return one problem per claim that does not match the tree."""
    problems = []
    for label, pattern, expected in claims(text):
        found = re.findall(pattern, text)
        if not found:
            problems.append(f"{label}: no claim found (expected {expected})")
            continue
        actual = {as_number(token) for token in found}
        if actual != {expected}:
            problems.append(f"{label}: README says {sorted(actual)}, tree says {expected}")
    for candidate in missing_paths(text):
        problems.append(f"path: README names {candidate}, which does not exist")
    return problems


def selftest() -> int:
    # The fixture is built from the live tree on purpose: hard-coding "238 个源文件" and
    # "八张基线" made the positive case fail the day the ninth baseline was added, which
    # tests the tree rather than the checker.
    sources = live_source_count()
    baselines = live_baseline_count()
    runs, claims = live_scenario_counts()
    good = f"""
    {sources} 个源文件
    | 什么都没改 | 0 / {sources} | 1.3 s |
    {baselines}张基线全比一遍
    {runs} 个 run
    {claims} 条场景断言
    """
    assert check(good) == [], check(good)

    # A Chinese numeral is a claim too: 九 is nine, not "unknown".
    numeral = next((word for word, value in CHINESE_NUMBERS.items() if value == baselines),
                   None)
    if numeral is not None:
        assert check(good.replace(f"{baselines}张基线", f"{numeral}张基线")) == [], \
            "a Chinese numeral is a claim"

    for broken, label in (
        (good.replace(f"{sources} 个源文件", f"{sources - 44} 个源文件"), "sources"),
        (good.replace(f"{baselines}张基线", f"{baselines - 2}张基线"), "baselines"),
        (good.replace(f"{runs} 个 run", f"{runs - 1} 个 run"), "scenario runs"),
        (good.replace(f"{claims} 条场景断言", f"{claims - 1} 条场景断言"), "scenario claims"),
        (good.replace(f"{sources} 个源文件", "很多个源文件"), "sources"),
    ):
        problems = check(broken)
        assert problems, f"{label} should have been caught"

    # Paths: a real one passes, a renamed one is caught, and a command line
    # (which contains paths that are not this repository's files) is ignored.
    assert not missing_paths("run `tools/soak.py` and `snapshots/app-time.ppm`"), \
        missing_paths("run `tools/soak.py` and `snapshots/app-time.ppm`")
    assert missing_paths("run `tools/soak_renamed.py`") == ["tools/soak_renamed.py"]
    assert missing_paths("`python tools/x.py --log out/y.json`") == []
    assert missing_paths("`scenarios/<name>.json`") == []
    assert path_claims("`tools/soak.py`") == ["tools/soak.py"]

    print("[doc-facts] selftest ok")
    return 0

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="check the README's counts")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--readme", type=Path, default=README)
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.readme.is_file():
        print(f"[doc-facts] no README at {args.readme}", file=sys.stderr)
        return 2
    text = args.readme.read_text(encoding="utf-8")
    problems = check(text)
    for label, pattern, expected in claims(text):
        found = re.findall(pattern, text)
        shown = sorted({as_number(token) for token in found}) if found else "missing"
        mark = "ok" if found and {as_number(t) for t in found} == {expected} else "FAIL"
        print(f"[doc-facts] {mark:4} {label:24} README={shown} tree={expected}")
    named = path_claims(text)
    missing = missing_paths(text)
    print(f"[doc-facts] {'ok' if not missing else 'FAIL':4} {'paths':24} "
          f"README={len(named) - len(missing)}/{len(named)} exist")
    if problems:
        for problem in problems:
            print(f"[doc-facts] {problem}", file=sys.stderr)
        return 1
    print("[doc-facts] every README count matches the tree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
