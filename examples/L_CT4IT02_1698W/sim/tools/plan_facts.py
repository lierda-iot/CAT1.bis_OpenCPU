#!/usr/bin/env python3
"""Hold the plan to the tree: every repository path it names must exist.

The plan is the first document a newcomer reads, and it was already wrong in the way
that matters most: it listed implementation files under names the tree never used
(`src/sim_snapshot.c`, `src/sim_input.c`, `src/shim_{os,lcd,tp,misc}.c`). Someone
following it would search for four files that do not exist, conclude the work was
never done, and start over - which is worse than having no plan.

This is the same idea as doc_facts.py, one level up: that one checks the numbers in
sim/README.md against the file tree; this one checks the *paths* in the plan.

    python sim/tools/plan_facts.py --check     # exit 1 on a path that is not there
    python sim/tools/plan_facts.py --list      # every path found, and where it resolved
    python sim/tools/plan_facts.py --selftest  # the extractor, on synthetic text

Only backticked tokens that look like repo paths are checked. A mention that is
deliberately about something that does not exist (a fallback never taken, a file the
document says is absent) belongs in plan_facts_allow.json with the reason written out -
the point is not a lower false-positive count, it is that each exemption is a sentence
someone had to write.

Exit codes: 0 every path exists, 1 at least one does not, 2 environment or argument
problem.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
SIM_DIR = TOOLS.parent
PROJECT = SIM_DIR.parent
ROOT = PROJECT.parent.parent
PLAN = ROOT / "docs" / "internal" / "plans" / "pc_sdl2_sim_plan.md"
ALLOW = TOOLS / "plan_facts_allow.json"

# What counts as a claim about this repository. Anything else in backticks (a symbol,
# a flag, a shell fragment) is not a path and is not checked.
PREFIXES = ("sim/", "tools/", "examples/", "docs/", "components/", "rules/", "config/",
            "driver/", "app/", "demo/")
BARE = {"Makefile", "build.bat", "clean.bat"}

# Globs, brace sets, angle-bracket placeholders and line ranges are not paths.
NOT_A_PATH = re.compile(r"[*{}<>\[\]]|:\d|/$")


def candidate_tokens(text: str) -> list[str]:
    """Path-looking backticked tokens, sorted and de-duplicated."""
    found: set[str] = set()
    for span in re.findall(r"`([^`\n]+)`", text):
        for word in re.split(r"[\s,;()=]+", span):
            word = word.strip("`'\"").replace("\\", "/")
            if not word or " " in word:
                continue
            if word in BARE or word.startswith(PREFIXES):
                found.add(word.rstrip(".:"))
    return sorted(found)


def is_path_like(token: str) -> bool:
    return not NOT_A_PATH.search(token)


def resolve(token: str) -> Path | None:
    """Where this token actually lives, or None if it lives nowhere.

    A bare name (build.bat, Makefile) is a claim about the simulator directory, not
    about the repository root, so it is looked up in the tree rather than beside it.
    """
    for base in (ROOT, PROJECT):
        candidate = base / token
        if candidate.exists():
            return candidate
    if "/" not in token:
        hits = sorted(SIM_DIR.rglob(token))
        if hits:
            return hits[0]
    return None


def load_allow(path: Path = ALLOW) -> dict[str, str]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {entry["token"]: entry["why"] for entry in data.get("allow", [])}


PLANS_DIR = ROOT / "docs" / "internal" / "plans"


def plans() -> list[Path]:
    """Every plan, in a stable order. `--all` is about the set, not about one file."""
    if not PLANS_DIR.is_dir():
        return []
    return sorted(PLANS_DIR.glob("*.md"))


def load_allow_entries(path: Path = ALLOW) -> list[dict]:
    """The raw allow list: one object per exemption, with an optional `files` scope."""
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    return [entry for entry in data.get("allow", []) if isinstance(entry, dict)]


def allow_for(entries: list[dict], plan: str) -> dict[str, str]:
    """The exemptions that apply to one plan: unscoped ones (the old shape) and its own."""
    scoped = {}
    for entry in entries:
        files = entry.get("files") or ([entry["file"]] if entry.get("file") else [])
        if files and plan not in files:
            continue
        scoped[entry["token"]] = entry.get("why", "")
    return scoped


def load_live(path: Path = ALLOW) -> list[str]:
    """Plans that are still current, as repository-relative paths.

    Everything else in the directory is history: v8 described a tree that was never
    built that way, v9 named a gate-teeth script that ended up elsewhere. Policing
    history produces eighty findings nobody will fix, and eighty findings is how a
    check gets switched off. So the set is explicit, and adding a plan to it is a
    one-line decision someone makes on purpose.
    """
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    return [str(one).replace("\\", "/") for one in data.get("live", [])]


def check_all_plans(entries: list[dict], deep: bool = False,
                    live: list[str] | None = None) -> tuple[list[str], dict]:
    """Every live plan in the directory. Returns (problems, counts).

    Two failure modes are worth separating, because they need different fixes:

      * a path the plan names that is not there and nobody exempted - the plan is
        wrong, or the file was renamed;
      * an exemption whose path exists again - the exemption expired and must go,
        or the allowlist grows forever and stops meaning "known missing".
    """
    problems: list[str] = []
    counts = {"plans": 0, "paths": 0, "allowed": 0, "missing": 0, "stale": 0,
              "numbers": 0, "deep": 0, "unpoliced": 0}
    for plan in plans():
        rel = str(plan.relative_to(ROOT)).replace("\\", "/")
        if live is not None and rel not in live:
            counts["unpoliced"] += 1
            continue
        text = plan.read_text(encoding="utf-8", errors="replace")
        allow = allow_for(entries, rel)
        result = audit(text, allow)
        counts["plans"] += 1
        counts["paths"] += len(result["checked"]) + len(result["missing"]) + len(result["allowed"])
        counts["allowed"] += len(result["allowed"])
        for token in result["missing"]:
            counts["missing"] += 1
            problems.append(f"{rel}: {token} does not exist and is not exempted")
        for token in result["allowed"]:
            if resolve(token) is not None:
                counts["stale"] += 1
                problems.append(f"{rel}: stale exemption for {token} - it exists now")
        if deep:
            counts["deep"] += 1
            for problem in check_commands(text):
                problems.append(f"{rel}: {problem}")
    return problems, counts


def live_counts() -> dict[str, int]:
    """The numbers the plan claims, recomputed from the tree.

    Imports the same helpers the README gate uses: a count with two implementations is
    a count with two answers.
    """
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import doc_facts

    runs, claims = doc_facts.live_scenario_counts()
    counts = {
        "sources": doc_facts.live_source_count(),
        "baselines": doc_facts.live_baseline_count(),
        "runs": runs,
        "claims": claims,
    }
    try:
        import gate_teeth
        counts["teeth_scenarios"] = len(gate_teeth.CASES)
        counts["teeth_gates"] = len({gate for _l, _f, gate in gate_teeth.CASES})
    except Exception:                     # noqa: BLE001 - reported as unpinned below
        counts["teeth_scenarios"] = -1
        counts["teeth_gates"] = -1
    try:
        # check_all lives in the repository's tools/ and is imported, not run: the
        # gate count has to come from the table itself, not from a copy of the number.
        tools_dir = str(ROOT / ".agents" / "tools" / "gates")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import check_all
        counts["gates"] = len(check_all.GATES)
        # The plan quotes a single-rail timing ("28 道 78.4 s"). The count is the part a
        # script can check; the seconds drift with the machine and stay prose.
        counts["sim_gates"] = len(check_all.select(check_all.GATES, ["sim"]))
    except Exception:                     # noqa: BLE001
        counts["gates"] = -1
        counts["sim_gates"] = -1
    try:
        import shot_contract
        counts["contract_keys"] = shot_contract.contract_key_count()
    except Exception:                     # noqa: BLE001
        counts["contract_keys"] = -1
    counts["screens"] = 6                 # panel table, sim_config.h
    return counts


def claim_table(counts: dict[str, int]) -> list[tuple[str, str, list[int]]]:
    """(label, pattern, expected per capture group) for every number the plan states.

    The negative lookbehind on "道门禁" is load-bearing: without it the teeth sentence
    "13 个场景 / 12 道门禁" also reads as a claim about the whole batch, and 12 != 85
    fails a sentence that is perfectly correct.
    """
    return [
        ("teeth scenarios", r"(\d+) 个场景 / (\d+) 道门禁",
         [counts["teeth_scenarios"], counts["teeth_gates"]]),
        ("sources", r"(\d+) 个源文件", [counts["sources"]]),
        ("baselines", r"([\d一二三四五六七八九十]+) ?[张条]?基线",
         [counts["baselines"]]),
        ("scenario runs", r"(\d+) 个场景 run", [counts["runs"]]),
        ("scenario claims", r"(\d+) 条断言", [counts["claims"]]),
        ("gates", r"(\d+) 道门禁", [counts["gates"]]),
        # The §8 evidence table quotes the batch result, the single-rail size and the
        # number of gates with a broken-copy proof. All three are numbers a script can
        # recount, and all three have been stale before.
        ("gates passing", r"(\d+) pass / (\d+) fail", [counts["gates"], 0]),
        ("single rail", r"(\d+) 道 [\d.]+ s", [counts["sim_gates"]]),
        ("unproven gates", r"其余 (\d+) 道是主张",
         [counts["gates"] - counts["teeth_gates"]]),
        ("contract keys", r"(\d+) 个契约键", [counts["contract_keys"]]),
    ]


def audit(text: str, allow: dict[str, str] | None = None) -> dict:
    allow = allow or {}
    tokens = candidate_tokens(text)
    checked, missing, allowed = [], [], []
    for token in tokens:
        if not is_path_like(token):
            continue
        if token in allow:
            allowed.append(token)
            continue
        hit = resolve(token)
        if hit is None:
            missing.append(token)
        else:
            checked.append(token)
    return {"checked": checked, "missing": missing, "allowed": allowed,
            "total": len(tokens)}


CHINESE_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
                  "七": 7, "八": 8, "九": 9, "十": 10}


COMMAND = re.compile(r"python\s+([\w./\[\]-]+\.py)([^`\n]*)")


def command_claims(text: str) -> list[tuple[str, list[str]]]:
    """(script, flags) for every `python script.py --flag ...` the plan shows."""
    found: list[tuple[str, list[str]]] = []
    for span in re.findall(r"`([^`\n]+)`", text):
        match = COMMAND.search(span.replace("\\", "/"))
        if not match:
            continue
        flags = re.findall(r"(?<!\S)(--[A-Za-z0-9-]+)", match.group(2))
        found.append((match.group(1), flags))
    return found


def accepted_flags(script: Path, cache: dict[Path, set[str]]) -> set[str] | None:
    """Every --flag the script's own --help prints, or None if it cannot be asked.

    Asked rather than parsed: the point is what the tool accepts today, not what its
    argparse calls look like in source.
    """
    if script in cache:
        return cache[script]
    try:
        # errors="replace": some of these scripts print Chinese to a GBK console, and a
        # byte this process cannot decode must not read as "the tool does not accept
        # that flag". The check is about flags, not about the encoding of the banner.
        done = subprocess.run([sys.executable, str(script), "--help"],
                              capture_output=True, text=True, errors="replace",
                              timeout=20)
    except (OSError, subprocess.SubprocessError):
        cache[script] = set()
        return None
    if done.returncode != 0:
        cache[script] = set()
        return None
    flags = set(re.findall(r"--[A-Za-z0-9-]+", (done.stdout or "") + (done.stderr or "")))
    cache[script] = flags
    return flags


def check_commands(text: str, flags_of=None) -> list[str]:
    """Every documented flag must be one the tool accepts. Returns problems.

    flags_of is injectable so the selftest can exercise this without running eleven
    subprocesses.
    """
    cache: dict[Path, set[str]] = {}
    lookup = flags_of or (lambda script: accepted_flags(script, cache))
    problems = []
    for script_token, flags in command_claims(text):
        script = resolve(script_token)
        if script is None:
            continue                      # the path check already reports it
        accepted = lookup(script)
        if accepted is None:
            problems.append(f"{script_token}: --help failed, so its flags are unchecked")
            continue
        for flag in flags:
            if flag not in accepted:
                problems.append(f"{script_token} does not accept {flag}")
    return problems


CITED = re.compile(r"`([a-z_][a-z0-9_]{3,})\(\)`")
SOURCE_DIRS = (("sim",), ("demo", "src"), ("driver", "src"))


def cited_identifiers(text: str) -> list[str]:
    """Names the plan writes as `name()` - the form that claims a function exists."""
    return sorted(set(CITED.findall(text)))


def source_blob() -> str:
    """Every .c/.h/.py under the simulator and the product sources, concatenated.

    Text search, not symbol parsing: the plan may cite a macro, a function or a file-local
    helper, and all three count as "this name is really in the tree". Generated image
    arrays and vendored trees are skipped - they cannot define a cited function and are
    megabytes each.
    """
    parts = []
    base = ROOT / "examples" / "L_CT4IT02_1698W"
    for rel in SOURCE_DIRS:
        for path in (base.joinpath(*rel)).rglob("*"):
            if not path.is_file() or path.suffix not in (".c", ".h", ".py"):
                continue
            if "generated" in path.parts or "third_party" in path.parts:
                continue
            try:
                parts.append(path.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
    return "\n".join(parts)


def check_identifiers(text: str, blob: str | None = None) -> list[str]:
    """Problems for identifiers the plan cites that appear nowhere in the sources."""
    blob = source_blob() if blob is None else blob
    return [f"cites {name}() but no source defines or uses it"
            for name in cited_identifiers(text) if name not in blob]


def check_numbers(text: str, counts: dict[str, int]) -> list[str]:
    """Every count the plan states, compared with the tree. Returns problems.

    A matched claim is blanked out before the next pattern runs: "13 个场景 / 12 道
    门禁" contains a "道门禁" count of its own, and without this the batch-count pattern
    reads the teeth number and fails a correct sentence.
    """
    problems = []
    remaining = text
    for label, pattern, expected in claim_table(counts):
        hits = list(re.finditer(pattern, remaining))
        if not hits:
            problems.append(f"{label}: the plan no longer states this count")
            continue
        if any(value < 0 for value in expected):
            problems.append(f"{label}: cannot be recomputed (import failed)")
            continue
        for match in hits:
            for stated_text, want in zip(match.groups(), expected):
                stated = (int(stated_text) if stated_text.isdigit()
                          else CHINESE_DIGITS.get(stated_text, -1))
                if stated != want:
                    problems.append(
                        f"{label}: the plan says {stated_text}, the tree has {want}")
            width = match.end() - match.start()
            remaining = remaining[:match.start()] + " " * width + remaining[match.end():]
        _ = hits
    return problems


def all_plans(argv: list[str]) -> int:
    """Report on every plan. `--check` is the strict form; bare `--all` only reports.

    The split is deliberate and it is the same split `check_all` uses for new gates:
    a rule that turns red on its first run in a tree full of old documents is a rule
    people disable. So the first pass tells the truth and exits 0, and `--check` is
    what a batch may call once the counts are known.
    """
    strict = "--check" in argv
    deep = "--deep" in argv
    entries = load_allow_entries()
    live = load_live() or None
    problems, counts = check_all_plans(entries, deep=deep, live=live)
    for problem in problems:
        print(f"  {problem}")
    print(f"[plan-facts] {counts['plans']} plan(s) on disk, {counts['unpoliced']} historical "
          f"and not policed; {counts['paths']} path(s) checked in the rest, "
          f"{counts['allowed']} exempted, {counts['missing']} missing, "
          f"{counts['stale']} exemption(s) expired")
    if not problems:
        return 0
    if strict:
        print(f"[plan-facts] {len(problems)} problem(s) across the plans", file=sys.stderr)
        return 1
    print("[plan-facts] reporting only: pass --check to make this an error "
          "(first pass is always a report - a rule that is red on day one gets turned off)")
    return 0


def main(argv: list[str]) -> int:
    if "--help" in argv or "-h" in argv:
        print("usage: python sim/tools/plan_facts.py [--check] [--list] [--selftest]")
        print("  --check     verify every path, count and command the plan states; exit 1")
        print("              on the first class that disagrees with the tree")
        print("  --list      print each path, count and command, and how it resolved")
        print("  --all       every plan in docs/internal/plans, not just this one: paths")
        print("              that do not exist, and exemptions that have expired")
        print("  --deep      with --all: also check that every `python x.py --flag` the")
        print("              plans show is accepted by that script (slower: runs --help)")
        print("  --selftest  the extractors and the comparators, on synthetic text")
        print(f"  plan: {PLAN.relative_to(ROOT)}")
        return 0
    if "--selftest" in argv:
        return selftest()
    if "--all" in argv:
        return all_plans(argv)
    if not PLAN.is_file():
        print(f"[plan-facts] no internal plan at {PLAN} (internal docs are not shipped); skipped")
        return 0
    index = argv.index("--list") if "--list" in argv else -1
    source = PLAN.read_text(encoding="utf-8")
    result = audit(source, load_allow())
    counts = live_counts()
    number_problems = check_numbers(source, counts)
    command_problems = check_commands(source)
    identifier_problems = check_identifiers(source)
    if index >= 0:
        for token in result["checked"]:
            print(f"ok       {token}")
        for token in result["allowed"]:
            print(f"allowed  {token}")
        for token in result["missing"]:
            print(f"MISSING  {token}")
        print(f"{len(result['checked'])} exist, {len(result['allowed'])} allowed, "
              f"{len(result['missing'])} missing, {result['total']} tokens")
        for label, _pattern, expected in claim_table(counts):
            print(f"count    {label:18} {expected}")
        for script, flags in command_claims(source):
            print(f"command  {script:52} {' '.join(flags)}")
        for name in cited_identifiers(source):
            print(f"ident    {name}()")
    if "--check" not in argv:
        return 0
    if result["missing"]:
        for token in result["missing"]:
            print(f"[plan-facts] the plan names a path that does not exist: {token}",
                  file=sys.stderr)
        print(f"[plan-facts] {len(result['missing'])} path(s) missing", file=sys.stderr)
        return 1
    if number_problems or command_problems or identifier_problems:
        for problem in number_problems + command_problems + identifier_problems:
            print(f"[plan-facts] {problem}", file=sys.stderr)
        return 1
    print(f"[plan-facts] {len(result['checked'])} path(s) in the plan exist "
          f"({len(result['allowed'])} allowed with a reason); "
          f"{len(claim_table(counts))} count(s) match the tree; "
          f"{len(command_claims(source))} command(s) accept their flags; "
          f"{len(cited_identifiers(source))} cited identifier(s) exist")
    return 0


def selftest() -> int:
    text = ("`sim/src/sim_main.c` and `sim/tools/build.py` exist; "
            "`sim/src/sim_scenario.c` is gone; "
            "`scenarios/{a,b}.json` is a brace set; `components/**` is a glob; "
            "`--tap` is a flag; `Makefile:1-20` is a line range")
    result = audit(text, allow={"sim/src/sim_scenario.c": "deliberately absent"})
    assert result["missing"] == [], result
    assert "sim/src/sim_main.c" in result["checked"], result
    assert "sim/src/sim_scenario.c" in result["allowed"], result
    assert "components/**" not in result["checked"] + result["missing"], result
    assert "--tap" not in result["checked"] + result["missing"], result

    broken = audit("`sim/does-not-exist.c`")
    assert broken["missing"] == ["sim/does-not-exist.c"], broken

    # Numbers: a stated count that disagrees is a problem, and so is a count the plan
    # simply stops stating - deleting the sentence must not be a way to pass.
    counts = {"sources": 238, "baselines": 8, "runs": 25, "claims": 20, "gates": 85,
              "teeth_scenarios": 13, "teeth_gates": 12, "screens": 6, "sim_gates": 32,
              "contract_keys": 11}
    all_claims = ("238 个源文件，八基线，25 个场景 run，20 条断言，85 道门禁，"
                  "13 个场景 / 12 道门禁；85 pass / 0 fail；32 道 78.4 s；"
                  "其余 73 道是主张；11 个契约键")
    cited = "`sim_port_present()` and `sim_fb_write_ppm()` and `no_such_thing()`"
    assert cited_identifiers(cited) == ["no_such_thing", "sim_fb_write_ppm",
                                       "sim_port_present"], cited_identifiers(cited)
    blob = "void sim_port_present(void); int sim_fb_write_ppm(void);"
    assert check_identifiers("`sim_port_present()` `sim_fb_write_ppm()`", blob) == []
    assert check_identifiers(cited, blob) == [
        "cites no_such_thing() but no source defines or uses it"], check_identifiers(
            cited, blob)

    assert check_numbers(all_claims, counts) == [], check_numbers(all_claims, counts)
    silenced = check_numbers("238 个源文件", counts)
    assert any("baselines" in problem for problem in silenced), silenced
    assert any("the plan no longer states" in problem for problem in silenced), silenced
    wrong = check_numbers(all_claims.replace("238", "237"), counts)
    assert any("237" in problem for problem in wrong), wrong

    # Commands: a flag the tool does not accept is a lie in the document. The lookup
    # is injected so this stays a unit test.
    fake_flags = {str(resolve("sim/tools/build.py")): {"--clean", "--opt", "--help"}}
    good = check_commands("`python sim/tools/build.py --clean`",
                          flags_of=lambda script: fake_flags[str(script)])
    assert good == [], good
    bad = check_commands("`python sim/tools/build.py --ghost`",
                         flags_of=lambda script: fake_flags[str(script)])
    assert bad and "--ghost" in bad[0], bad
    unknown = check_commands("`python sim/tools/build.py --clean`",
                             flags_of=lambda script: None)
    assert "unchecked" in unknown[0], unknown
    print("[plan-facts] selftest ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
