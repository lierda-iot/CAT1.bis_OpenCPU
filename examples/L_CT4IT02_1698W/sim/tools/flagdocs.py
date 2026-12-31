#!/usr/bin/env python3
"""Check that the simulator's options are the same three options everywhere.

An option exists in three places: the parser accepts it, --help lists it, and the
README's option table documents it. Any disagreement produces a specific kind of
wasted time - a documented flag that is not accepted ("unknown argument", and the
reader trusts the table), an accepted flag nobody documented (found only by reading
sim_main.c), a help entry that no longer parses (the help lies).

Static on purpose: it runs in every gate batch without a built exe, and it reads the
same strings a person reads.

    python tools/flagdocs.py            # table
    python tools/flagdocs.py --check    # exit 1 on any disagreement
    python tools/flagdocs.py --selftest # the extractors, on synthetic text

Exit codes: 0 the three lists agree, 1 they disagree, 2 argument problem.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
MAIN_C = SIM_DIR / "src" / "sim_main.c"
README = SIM_DIR / "README.md"

ACCEPTED_RE = re.compile(r'strcmp\(argv\[i\],\s*"(--[a-z0-9-]+)"\)')
HELP_RE = re.compile(r'printf\("  (--[a-z0-9-]+)')
README_RE = re.compile(r"^\|\s*`(--[a-z0-9-]+)")


def accepted_flags(source: str) -> set[str]:
    return set(ACCEPTED_RE.findall(source))


def help_flags(source: str) -> set[str]:
    return set(HELP_RE.findall(source))


def readme_flags(source: str) -> set[str]:
    return {match for line in source.splitlines()
            for match in README_RE.findall(line)}


def compare(accepted: set[str], helped: set[str], documented: set[str]) -> dict:
    return {
        "accepted_not_help": sorted(accepted - helped),
        "help_not_accepted": sorted(helped - accepted),
        "accepted_not_readme": sorted(accepted - documented),
        "readme_not_accepted": sorted(documented - accepted),
    }


def findings(result: dict) -> list[str]:
    labels = {
        "accepted_not_help": "accepted but missing from --help",
        "help_not_accepted": "listed in --help but no longer accepted",
        "accepted_not_readme": "accepted but missing from the README table",
        "readme_not_accepted": "documented in the README but not accepted",
    }
    return [f"{len(result[key])}: {labels[key]}: {', '.join(result[key])}"
            for key in labels if result[key]]


def render(accepted: set[str], helped: set[str], documented: set[str],
           result: dict) -> str:
    lines = [
        f"accepted by the parser: {len(accepted)}",
        f"listed by --help:       {len(helped)}",
        f"documented in README:   {len(documented)}",
    ]
    problems = findings(result)
    if problems:
        lines.append("disagreements:")
        lines.extend(f"  {problem}" for problem in problems)
    else:
        lines.append("all three agree")
    return "\n".join(lines)


def selftest() -> int:
    main_c = '''
    printf("  --size <WxH>   geometry\\n");
    printf("  --stats        counters\\n");
    printf("  --gone         removed but still printed\\n");
    if (strcmp(argv[i], "--size") == 0) { }
    else if (strcmp(argv[i], "--stats") == 0) { }
    '''
    accepted = accepted_flags(main_c)
    helped = help_flags(main_c)
    assert accepted == {"--size", "--stats"}, accepted
    assert helped == {"--size", "--stats", "--gone"}, helped

    readme = """
| 参数 | 说明 |
| --- | --- |
| `--size <WxH>` | geometry |
| `--stats` | counters |
prose mentioning `--verbose` outside a table must not count
"""
    documented = readme_flags(readme)
    assert documented == {"--size", "--stats"}, documented

    result = compare(accepted, helped, documented)
    assert result["help_not_accepted"] == ["--gone"], result
    assert result["accepted_not_readme"] == [], result
    assert len(findings(result)) == 1, findings(result)

    # A missing README row and a missing help line are both findings.
    result = compare({"a"}.__class__({"--x", "--y"}), {"--x"}, {"--x"})
    assert result["accepted_not_help"] == ["--y"], result
    assert result["accepted_not_readme"] == ["--y"], result
    assert len(findings(result)) == 2, findings(result)
    print("[flagdocs] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail on any disagreement")
    parser.add_argument("--selftest", action="store_true", help="test the extractors")
    parser.add_argument("--main", type=Path, default=MAIN_C,
                        help="sim_main.c to read (default: this tree)")
    parser.add_argument("--readme", type=Path, default=README,
                        help="README to read (default: this tree)")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()

    main_source = args.main.read_text(encoding="utf-8")
    readme_source = args.readme.read_text(encoding="utf-8")
    accepted = accepted_flags(main_source)
    helped = help_flags(main_source)
    documented = readme_flags(readme_source)
    result = compare(accepted, helped, documented)
    print(render(accepted, helped, documented, result))

    if args.check and findings(result):
        print(f"[flagdocs] {len(findings(result))} disagreement(s)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
