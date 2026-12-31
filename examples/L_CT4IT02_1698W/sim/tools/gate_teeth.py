#!/usr/bin/env python3
"""Make sure the gates can fail.

A gate that passes on everything is worse than no gate: it certifies. This runs the
real tools against deliberately broken *copies* (never the tree - a mutation of a
tracked file that gets interrupted would leave the repository wrong), and requires
each one to go red for the stated reason. One unmodified copy is expected to stay
green, so an always-red mutant gate cannot pass either.

    python tools/gate_teeth.py            # part of .agents/tools/gates/check_all.py
    python tools/gate_teeth.py --verbose  # also print the message each gate gave

Cost: about ten seconds - the baseline case renders the eight frames once.
Exit codes: 0 the teeth are sharp (or skipped), 1 a mutation did not turn its gate red, 2 environment problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
GAPS = SIM_DIR / "scenarios" / "ui_loop_gaps.json"
TOOLS = Path(__file__).resolve().parent
SNAPSHOTS = SIM_DIR / "snapshots"
README = SIM_DIR / "README.md"
SMOKE = SIM_DIR / "scenarios" / "smoke.json"
SIM = SIM_DIR / "build" / "sim.exe"


class TeethError(Exception):
    pass


def run(command: list[str]) -> tuple[int, str]:
    done = subprocess.run(command, capture_output=True, text=True)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def expect_red(label: str, code: int, text: str, needle: str, verbose: bool) -> None:
    if code == 0:
        raise TeethError(f"{label}: the gate stayed green on broken input")
    if needle not in text:
        raise TeethError(f"{label}: went red, but not for the expected reason "
                         f"(looked for {needle!r})")
    if verbose:
        print(f"[teeth] {label}: red as expected")


def expect_green(label: str, code: int, text: str, verbose: bool) -> None:
    if code != 0:
        tail = text.strip().splitlines()[-1] if text.strip() else "(no output)"
        raise TeethError(f"{label}: the gate went red on good input: {tail}")
    if verbose:
        print(f"[teeth] {label}: green as expected")


def baseline_drift(work: Path, verbose: bool) -> None:
    """One pixel changed in a copy of the baselines, sidecar hash repaired.

    The repaired hash matters: without it the integrity check fires first and the
    pixel comparison never runs, which would leave half the gate untested.
    """
    copy = work / "snapshots"
    shutil.copytree(SNAPSHOTS, copy)
    image = copy / "app-time.ppm"
    sidecar = copy / "app-time.json"
    body = bytearray(image.read_bytes())
    body[len(body) // 2] ^= 0x5A
    image.write_bytes(bytes(body))
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    meta["sha256"] = hashlib.sha256(bytes(body)).hexdigest()
    sidecar.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    code, text = run([sys.executable, str(TOOLS / "baselines.py"), "--check",
                      "--dir", str(copy), "--sim", str(SIM)])
    expect_red("baseline drift", code, text, "failed", verbose)


def impossible_claim(work: Path, verbose: bool) -> None:
    """Two screens that cannot be identical, claimed identical."""
    data = json.loads(SMOKE.read_text(encoding="utf-8"))
    data["expect"].append({"same": ["ui", "baji"]})
    mutated = work / "smoke-broken.json"
    mutated.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    code, text = run([sys.executable, str(TOOLS / "scenario.py"), str(mutated),
                      "--sim", str(SIM)])
    expect_red("impossible claim", code, text, "FAILED", verbose)


def stale_count(work: Path, verbose: bool) -> None:
    """A README that undercounts the sources the tree actually has.

    The number is read from the tree, not hard-coded: a fixture that names the
    count it expects stops testing the checker the day the tree grows a file.
    """
    sys.path.insert(0, str(TOOLS))
    import doc_facts  # noqa: E402  (same directory, loaded on demand)

    text = README.read_text(encoding="utf-8")
    sources = doc_facts.live_source_count()
    claim = f"{sources} 个源文件"
    assert claim in text, "the README no longer makes this claim"
    broken = work / "README-wrong.md"
    broken.write_text(text.replace(claim, f"{sources - 44} 个源文件", 1),
                      encoding="utf-8")
    code, out = run([sys.executable, str(TOOLS / "doc_facts.py"), "--check",
                     "--readme", str(broken)])
    expect_red("stale README count", code, out, "sources", verbose)


def good_copy_stays_green(work: Path, verbose: bool) -> None:
    """The same checker, unmodified: an always-red gate must not pass this test."""
    good = work / "README-good.md"
    shutil.copyfile(README, good)
    code, out = run([sys.executable, str(TOOLS / "doc_facts.py"), "--check",
                     "--readme", str(good)])
    expect_green("intact README", code, out, verbose)


def broken_device_log(work: Path, verbose: bool) -> None:
    """Text where SHOT lines are expected: the decode step must say so."""
    junk = work / "not-a-shot.log"
    junk.write_text("this is not a capture\n", encoding="utf-8")
    code, text = run([sys.executable, str(TOOLS / "device_capture.py"),
                      "--screen", "time", "--log", str(junk),
                      "--work", str(work / "device")])
    expect_red("broken device log", code, text, "no SHOT", verbose)


def flag_drift(work: Path, verbose: bool) -> None:
    """A README that documents a switch the parser does not accept."""
    text = README.read_text(encoding="utf-8")
    assert "| `--stats` |" in text, "the README table no longer lists --stats"
    broken = work / "README-ghost-flag.md"
    broken.write_text(
        text.replace("| `--stats` |", "| `--ghost` | 不存在的开关 |\n| `--stats` |", 1),
        encoding="utf-8")
    code, out = run([sys.executable, str(TOOLS / "flagdocs.py"), "--check",
                     "--readme", str(broken)])
    expect_red("documented flag that does not exist", code, out, "not accepted", verbose)

    code, out = run([sys.executable, str(TOOLS / "flagdocs.py"), "--check"])
    expect_green("intact flag documentation", code, out, verbose)


def contract_drift(work: Path, verbose: bool) -> None:
    """The encoder's checksum field widened: the decoder still reads six hex digits.

    Nothing in C fails to compile when the wire format changes. The two sides agree
    only because someone compares them, so the proof that the comparison works is a
    copy of ui_scrshot.c that writes four digits instead of six.
    """
    sys.path.insert(0, str(TOOLS))
    from shot_contract import ENCODER as SHOT_ENCODER
    source = SHOT_ENCODER.read_text(encoding="utf-8")
    assert "& 0xFFFFu, 4);" in source, "the encoder no longer writes this way"
    broken = work / "ui_scrshot-broken.c"
    broken.write_text(source.replace("& 0xFFFFu, 4);", "& 0xFFFFu, 3);", 1),
                      encoding="utf-8")
    code, out = run([sys.executable, str(TOOLS / "shot_contract.py"), "--check",
                     "--encoder", str(broken)])
    expect_red("frame contract drift", code, out, "color digits", verbose)

    code, out = run([sys.executable, str(TOOLS / "shot_contract.py"), "--check"])
    expect_green("intact frame contract", code, out, verbose)


def skip_ledger_drift(work: Path, verbose: bool) -> None:
    """A skip site with no ledger entry: the ledger must notice the gap, not the site."""
    ledger = Path(".agents/tools/gates/skip_ledger.json")
    data = json.loads(ledger.read_text(encoding="utf-8"))
    entries = data["entries"]
    assert entries, "the ledger has no entries"
    # Dropping one entry leaves its skip unaccounted for: that is the direction the
    # ledger is supposed to notice, and the one that lets a new skip in unnoticed.
    data["entries"] = entries[1:]
    broken = work / "skip_ledger-broken.json"
    broken.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    code, out = run([sys.executable, ".agents/tools/gates/check_skips.py", "--check",
                     "--ledger", str(broken)])
    expect_red("skip ledger gap", code, out, "not in the ledger", verbose)

    code, out = run([sys.executable, ".agents/tools/gates/check_skips.py", "--check"])
    expect_green("intact skip ledger", code, out, verbose)


FLASH_CLI = Path(__file__).resolve().parents[4] / "tools" / "flashtools" / "flash_cli"


def copy_flash_cli(work: Path) -> Path:
    """A private copy of the capture module and its two test files.

    The tests put their parent directory on sys.path themselves, so the copy runs
    exactly as the real one does - no import tricks, no monkeypatching the code under
    test.
    """
    target = work / "flash_cli"
    (target / "tests").mkdir(parents=True, exist_ok=True)
    for name in ("line_until.py", "capture_log.py"):
        shutil.copyfile(FLASH_CLI / name, target / name)
    for name in ("test_line_until.py", "test_capture_log_until.py"):
        shutil.copyfile(FLASH_CLI / "tests" / name, target / "tests" / name)
    return target


def early_stop_removed(work: Path, verbose: bool) -> None:
    """capture_log that never checks for the marker: the loop test must notice.

    Without this, the --until option could rot into a no-op and both the option and
    its tests would keep reporting success - the window would silently go back to
    being a fixed wait, which is slower but never wrong enough to fail anything.
    """
    target = copy_flash_cli(work)
    source = (target / "capture_log.py").read_text(encoding="utf-8")
    assert "scanner.feed(chunk)" in source, "the marker check has moved"
    (target / "capture_log.py").write_text(
        source.replace("if scanner is not None and scanner.feed(chunk):",
                       "if False:  # mutated: the marker is never read", 1),
        encoding="utf-8")
    code, out = run([sys.executable, str(target / "tests" / "test_capture_log_until.py")])
    expect_red("early stop removed", code, out, "should stop at the marker", verbose)


def matcher_ignores_line_starts(work: Path, verbose: bool) -> None:
    """A matcher that accepts the marker anywhere in a line: its unit tests must fail."""
    target = copy_flash_cli(work)
    source = (target / "line_until.py").read_text(encoding="utf-8")
    rule = 'at_line_start = hit == 0 or self._tail[hit - 1:hit] == b"\\n"'
    assert rule in source, "the line-start rule has moved"
    (target / "line_until.py").write_text(
        source.replace(rule, "at_line_start = True  # mutated: any occurrence counts", 1),
        encoding="utf-8")
    code, out = run([sys.executable, str(target / "tests" / "test_line_until.py")])
    expect_red("matcher ignores line starts", code, out, "FAILED", verbose)


# What each scenario proves can fail. The gates named here have a demonstrated red
# path; a gate that is not named is covered by intent, not by evidence, and this table
# is the honest place to say so.
def exit_code_undocumented(work: Path, verbose: bool) -> None:
    """A tool that emits a code its docstring does not list.

    This gate scans a directory rather than taking a file, so the copy is the whole
    tools/ tree: the checker resolves its own neighbours, and a copy is the only way to
    break one neighbour without touching the working tree.
    """
    target = work / "sim-tools"
    shutil.copytree(TOOLS, target,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    victim = target / "sizes.py"
    source = victim.read_text(encoding="utf-8")
    assert "import sys" in source, "sizes.py no longer imports sys"
    victim.write_text(source + "\n\ndef _teeth_probe():\n    raise SystemExit(7)\n",
                      encoding="utf-8")
    code, out = run([sys.executable, str(target / "exitcodes.py"), "--check"])
    expect_red("undocumented exit code", code, out, "unlisted", verbose)

    code, out = run([sys.executable, str(TOOLS / "exitcodes.py"), "--check"])
    expect_green("intact exit codes", code, out, verbose)


def gate_names_a_missing_script(work: Path, verbose: bool) -> None:
    """A gate in the batch that points at a script nobody has.

    The gate list is the batch's source of truth, and the way it rots is a rename: the
    gate keeps its name, points at a path that no longer exists, and the batch reports
    a failure that looks like the code's fault. The list lives in .agents/tools/gates/gates.py (plan
    V9 H6), so that is the file this copies and breaks; check_gate_inputs resolves
    ROOT/tools from its own __file__ and imports the neighbour it finds there.
    """
    target = work / ".agents" / "tools" / "gates"
    target.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(".agents/tools/gates/check_gate_inputs.py", target / "check_gate_inputs.py")
    table = Path(".agents/tools/gates/gates.py").read_text(encoding="utf-8")
    assert '".agents/tools/gates/check_skips.py"' in table, "the gate table no longer names check_skips"
    broken = table.replace('".agents/tools/gates/check_skips.py"', '".agents/tools/gates/check_skips-gone.py"', 1)
    (target / "gates.py").write_text(broken, encoding="utf-8")
    code, out = run([sys.executable, str(target / "check_gate_inputs.py"), "--check"])
    expect_red("gate names a missing script", code, out, "missing", verbose)


def selector_ignores_patterns(work: Path, verbose: bool) -> None:
    """A --only that returns every gate: its own selftest must refuse to pass.

    The selector decides what a batch measures. Broken, it does not fail - it runs all
    83 gates, takes ten minutes, and reports the full green the caller asked to skip.
    """
    target = work / ".agents" / "tools" / "gates"
    target.mkdir(parents=True, exist_ok=True)
    copy = target / "check_all.py"
    # check_all.py now builds its GATES from the sibling .agents/tools/gates/gates.py, so the copy
    # has to bring that module along or the run dies on import instead of the selector.
    shutil.copyfile(".agents/tools/gates/gates.py", target / "gates.py")
    source = Path(".agents/tools/gates/check_all.py").read_text(encoding="utf-8")
    assert "if not patterns:" in source, "the selector has moved"
    copy.write_text(source.replace("if not patterns:",
                                   "if True:  # mutated: the filter never runs", 1),
                    encoding="utf-8")
    code, out = run([sys.executable, str(copy), "--selftest"])
    expect_red("selector ignores patterns", code, out, "AssertionError", verbose)


def demo_frame_drift(work: Path, verbose: bool) -> None:
    """One pixel changed in a copy of the demo scene's reference frame."""
    reference = SNAPSHOTS / "demo" / "pomodoro.ppm"
    if not reference.is_file():
        raise TeethError(f"no {reference.name}: run tools/demo_scene.py --write")
    copy = work / "pomodoro.ppm"
    body = bytearray(reference.read_bytes())
    body[len(body) // 2] ^= 0x5A
    copy.write_bytes(bytes(body))
    code, text = run([sys.executable, str(TOOLS / "demo_scene.py"), "--check",
                      "--reference", str(copy)])
    expect_red("demo frame drift", code, text, "differ", verbose)


def ui_loop_gap_lied(work: Path, verbose: bool) -> None:
    """A registered demo declared as an uncovered gap: the coverage gate must refuse it."""
    import json
    table = json.loads((GAPS).read_text(encoding="utf-8"))
    table["uncovered"].append({"demo": "demo_battery", "page": "battery_ui",
                               "needs": "invented", "cost": "low"})
    liar = work / "gaps-with-a-registered-demo.json"
    liar.write_text(json.dumps(table, ensure_ascii=False), encoding="utf-8")
    code, text = run([sys.executable, str(TOOLS / "ui_loop_coverage.py"),
                      "--check", "--gaps", str(liar)])
    expect_red("ui loop gap lied", code, text, "registered but still listed", verbose)


def device_frame_damaged(work: Path, verbose: bool) -> None:
    """One block of a filed frame changed: the frame gate must refuse it."""
    source = SNAPSHOTS / "demo" / "device" / "quiz-180x180.png"
    if not source.is_file():
        raise TeethError(f"no {source.name} to damage")
    damaged = work / "quiz-180x180.png"
    # Re-encoded with one pixel changed, so the decoder is happy and only the picture differs: a
    # byte flipped inside the IDAT would test the decoder instead of the comparison.
    from PIL import Image
    image = Image.open(source).convert("RGB")
    image.putpixel((0, 0), (255, 0, 255) if image.getpixel((0, 0)) != (255, 0, 255) else (0, 0, 0))
    image.save(damaged)
    code, text = run([sys.executable, str(TOOLS / "compare_device.py"), "--expect",
                      "--page", "quiz", "--device", str(damaged)])
    expect_red("device frame damaged", code, text, "differs in", verbose)


CASES = [
    ("baseline drift", baseline_drift, "sim host baselines"),
    ("demo frame drift", demo_frame_drift, "sim demo scene"),
    ("impossible claim", impossible_claim, "sim scenario"),
    ("stale README count", stale_count, "sim doc facts"),
    ("intact README", good_copy_stays_green, "sim doc facts"),
    ("broken device log", broken_device_log, "sim device capture all"),
    ("flag documentation drift", flag_drift, "sim flag docs"),
    ("frame contract drift", contract_drift, "sim shot contract"),
    ("skip ledger gap", skip_ledger_drift, "skip ledger"),
    ("early stop removed", early_stop_removed, "capture until loop"),
    ("matcher ignores line starts", matcher_ignores_line_starts, "capture until unit"),
    ("undocumented exit code", exit_code_undocumented, "sim exit codes"),
    ("gate names a missing script", gate_names_a_missing_script, "gate inputs"),
    ("selector ignores patterns", selector_ignores_patterns, "gate select unit"),
    ("ui loop gap lied", ui_loop_gap_lied, "sim ui loop coverage"),
    ("device frame damaged", device_frame_damaged, "sim device frames"),
]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="check that the gates can fail")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--skip-missing-sim", action="store_true")
    parser.add_argument("--list", action="store_true",
                        help="the gates with a demonstrated red path, and how")
    args = parser.parse_args(argv)

    if args.list:
        for label, _function, gate in CASES:
            print(f"{gate:24} {label}")
        print(f"{len(CASES)} scenario(s) over {len({gate for _l, _f, gate in CASES})} gate(s)")
        return 0

    if not SIM.is_file():
        if args.skip_missing_sim:
            print(f"[teeth] no {SIM.name}: SKIPPED, nothing broken")
            return 0
        print(f"[teeth] no {SIM.name}: build the simulator first", file=sys.stderr)
        return 2

    try:
        with tempfile.TemporaryDirectory(prefix="sim-teeth-") as raw:
            work = Path(raw)
            for _label, function, _gate in CASES:
                function(work, args.verbose)
    except TeethError as error:
        print(f"[teeth] {error}", file=sys.stderr)
        return 1
    print("[teeth] %d/%d: the gates go red on broken input, and stay green on good input"
          % (len(CASES), len(CASES)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
