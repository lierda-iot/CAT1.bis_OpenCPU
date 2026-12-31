#!/usr/bin/env python3
"""Host self-regression baselines for every compiled scene.

snapshot.py compares one run against one baseline.  This file knows *which* runs
are worth keeping, so a shim or LVGL-config change that shifts a pixel on any
screen is caught instead of only on the ui page.

    python tools/baselines.py --check          # compare all baselines
    python tools/baselines.py --update         # regenerate them (host source)
    python tools/baselines.py --selftest       # table integrity only
    python tools/baselines.py --check --diff out/diff
                                              # also save expected/actual/mask for
                                              # every baseline that differs

`--check` renders and compares when build/sim.exe exists.  Without it - a fresh
clone, where build/ is gitignored - it degrades to checking that each baseline
file is present and that its recorded sha256 still matches the pixels next to it,
and says so.  That is weaker, not silent.

These baselines are the *host's* self-consistency record, not device baselines:
they pin "the renderer keeps drawing what it drew", and they are tied to this
toolchain.  A compiler or SDL upgrade can legitimately move every byte; that is
what --update is for, and the commit should say why.
A mismatch otherwise reports one line - "DIFFERS ... 1234 px in 84x96 box" - which says
how much moved but not what the change looks like.  `--diff <dir>` writes three frames per
differing baseline: `<name>-expected.ppm` (the recorded baseline), `<name>-actual.ppm` (what
this run rendered) and `<name>-diff.ppm` (compare_device.py's difference image: black
where identical, brighter as the change grows), so the next question - "is that the layout
I meant to change?" - is answered
by looking instead of by re-running the simulator by hand.
Exit codes: 0 every baseline matches (or was written), 1 a baseline differs, 2 environment or argument problem.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
SNAPSHOT = Path(__file__).resolve().parent / "snapshot.py"
COMPARE = Path(__file__).resolve().parent / "compare_device.py"
DEFAULT_SIM = SIM_DIR / "build" / "sim.exe"
BASELINE_DIR = SIM_DIR / "snapshots"

# name, snapshot.py args, baseline file.  Frames are the settle points measured
# for each screen: baji needs 10, the others are static after 1-3.
ENTRIES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    # The verification scene had no baseline until the demo work started: it is the
    # page most likely to drift when shared sources change, and nothing was watching it.
    ("sim", ("--scene", "sim", "--frames", "3"), "sim.ppm"),
    ("ui", ("--scene", "ui", "--frames", "6"), "ui.ppm"),
    ("watch", ("--scene", "watch", "--frames", "3"), "watch.ppm"),
    # The multi-app boot path: --scene app with no --screen runs the product
    # setup_ui() and lands on the menu. It was the one rendered surface with no
    # baseline at all, which is why the naming follows sim/ui/watch.
    ("menu", ("--scene", "app", "--frames", "20"), "menu.ppm"),
    # The default menu baseline opens on Watch, which has no icon.  Pinning one
    # icon cell catches a drawer that falls back to the glyph or loses the
    # transparent 128x128 image without any of the other baselines noticing.
    ("menu-photos", ("--scene", "app", "--frames", "40", "--slide", "300,180,60,180"),
     "menu-photos.ppm"),
    ("app-time", ("--scene", "app", "--screen", "time", "--frames", "20"), "app-time.ppm"),
    ("app-baji", ("--scene", "app", "--screen", "baji", "--frames", "20"), "app-baji.ppm"),
    ("app-attuition", ("--scene", "app", "--screen", "attuition", "--frames", "20"), "app-attuition.ppm"),
    ("app-salary", ("--scene", "app", "--screen", "salary", "--frames", "20"), "app-salary.ppm"),
    ("app-positioning", ("--scene", "app", "--screen", "positioning", "--frames", "20"), "app-positioning.ppm"),
    ("app-mp3", ("--scene", "app", "--screen", "mp3", "--frames", "20"), "app-mp3.ppm"),
)


class BaselineError(Exception):
    pass


def snapshot_command(entry: tuple[str, ...], baseline: Path, sim: Path, update: bool) -> list[str]:
    name, args, _ = entry
    command = [sys.executable, str(SNAPSHOT), *args, "--sim", str(sim),
               "--baseline", str(baseline)]
    if update:
        command += ["--update", "--source", "host"]
    return command


def render_command(entry: tuple[str, ...], sim: Path, out: Path) -> list[str]:
    """The render snapshot.py performs, but keeping the frame instead of comparing it.

    Same flags and same --headless, so a saved frame is the frame --check judged.
    """
    name, args, _ = entry
    return [str(sim), "--headless", "--snapshot", str(out), *args, "--snapshot-full"]


def diff_artifacts(entry: tuple[str, ...], sim: Path, baseline: Path, out_dir: Path,
                   run=None) -> list[Path]:
    """Save expected/actual/mask for one differing baseline; return the paths written.

    `run` is injectable so the selftest can drive this without a simulator.
    """
    runner = subprocess.run if run is None else run
    name, _, _ = entry
    out_dir.mkdir(parents=True, exist_ok=True)
    expected = out_dir / f"{name}-expected.ppm"
    actual = out_dir / f"{name}-actual.ppm"
    mask = out_dir / f"{name}-diff.ppm"
    completed = runner(render_command(entry, sim, actual), capture_output=True, text=True)
    if getattr(completed, "returncode", 0) != 0:
        raise BaselineError(f"{name}: render for --diff failed")
    expected.write_bytes(baseline.read_bytes())
    compared = runner([sys.executable, str(COMPARE), "--device", str(actual),
                       "--baseline", str(expected), "--save-diff", str(mask)],
                      capture_output=True, text=True)
    written = [expected, actual]
    if mask.is_file():
        written.append(mask)
    else:
        detail = ((getattr(compared, "stderr", "") or "") +
                  (getattr(compared, "stdout", "") or "")).strip().splitlines()
        print(f"[baselines] {name}: no difference image "
              f"({detail[-1] if detail else 'compare_device.py wrote nothing'})",
              file=sys.stderr)
    return written


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_integrity(baseline: Path) -> str:
    """Baseline file plus its sidecar must agree, without rendering anything."""
    ppm = baseline
    meta = baseline.with_suffix(".json")
    if not ppm.is_file():
        raise BaselineError(f"missing baseline image: {ppm.name}")
    if not meta.is_file():
        raise BaselineError(f"missing baseline metadata: {meta.name}")
    try:
        record = json.loads(meta.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise BaselineError(f"{meta.name} is not valid JSON: {error}") from error
    recorded = record.get("sha256")
    if not recorded:
        raise BaselineError(f"{meta.name} has no sha256")
    actual = _digest(ppm)
    if recorded != actual:
        raise BaselineError(f"{meta.name} sha256 does not match {ppm.name}")
    return actual


def run_check(sim: Path, entries: tuple[tuple[str, tuple[str, ...], str], ...],
              baseline_dir: Path, diff_dir: Path | None = None) -> int:
    have_sim = sim.is_file()
    if not have_sim:
        print("[baselines] no build/sim.exe: checking baseline files only", file=sys.stderr)
    failures = 0
    for entry in entries:
        name, _, filename = entry
        baseline = baseline_dir / filename
        try:
            digest = check_integrity(baseline)
        except BaselineError as error:
            print(f"[baselines] {name}: FAIL integrity: {error}", file=sys.stderr)
            failures += 1
            continue
        if not have_sim:
            print(f"[baselines] {name}: ok (file only, {digest[:12]})")
            continue
        completed = subprocess.run(
            snapshot_command(entry, baseline, sim, update=False),
            capture_output=True, text=True,
        )
        detail = (completed.stdout or completed.stderr).strip().splitlines()
        summary = detail[-1] if detail else ""
        if completed.returncode == 0:
            print(f"[baselines] {name}: same ({digest[:12]})")
        else:
            print(f"[baselines] {name}: DIFFERS {summary}", file=sys.stderr)
            if diff_dir is not None:
                try:
                    written = diff_artifacts(entry, sim, baseline, diff_dir)
                except BaselineError as error:
                    print(f"[baselines] {name}: {error}", file=sys.stderr)
                else:
                    print(f"[baselines] {name}: wrote "
                          f"{', '.join(path.name for path in written)} in {diff_dir}",
                          file=sys.stderr)
            failures += 1
    if failures:
        print(f"[baselines] {failures} baseline(s) failed", file=sys.stderr)
        return 1
    print("[baselines] all baselines match")
    return 0


def check_sheet(baseline_dir: Path) -> int:
    """The committed contact sheet must show what the baselines hold right now.

    preview-sheet.png is a committed artefact - it is what a reviewer looks at
    instead of opening PPMs - and nothing checked it, so re-baselining a page would
    quietly leave the sheet showing the old one. Compared on pixels, not bytes: the
    PNG encoder is allowed to differ between Pillow builds.

    A missing Pillow is not a baseline failure, so it only warns: the per-page checks
    are what the gate is for.
    """
    sheet = baseline_dir / "preview-sheet.png"
    if baseline_dir.resolve() != BASELINE_DIR.resolve():
        # The gate-teeth tool copies the baselines into a scratch directory to mutate
        # them. The sheet is not part of that copy, and failing here would turn a
        # deliberate mutation red for the wrong reason, so scratch runs skip it.
        return 0
    if not sheet.is_file():
        print("[baselines] preview-sheet.png is missing: run tools/preview_sheet.py",
              file=sys.stderr)
        return 1
    try:
        from PIL import Image
    except ImportError:
        print("[baselines] Pillow is missing: the contact sheet was not checked",
              file=sys.stderr)
        return 0

    with tempfile.TemporaryDirectory() as folder:
        fresh = Path(folder) / "sheet.png"
        completed = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("preview_sheet.py")),
             "--out", str(fresh)],
            capture_output=True, text=True)
        if completed.returncode != 0 or not fresh.is_file():
            print("[baselines] could not regenerate the contact sheet", file=sys.stderr)
            return 1
        same = (Image.open(fresh).convert("RGB").tobytes()
                == Image.open(sheet).convert("RGB").tobytes())

    if not same:
        print("[baselines] preview-sheet.png differs from the baselines: run "
              "tools/preview_sheet.py and commit the result", file=sys.stderr)
        return 1
    print("[baselines] preview-sheet: same")
    return 0


def run_update(sim: Path, entries: tuple[tuple[str, tuple[str, ...], str], ...],
               baseline_dir: Path) -> int:
    if not sim.is_file():
        print(f"[baselines] no simulator at {sim}; build it first", file=sys.stderr)
        return 2
    baseline_dir.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        name, _, filename = entry
        completed = subprocess.run(
            snapshot_command(entry, baseline_dir / filename, sim, update=True),
            capture_output=True, text=True,
        )
        if completed.returncode != 0:
            print(f"[baselines] {name}: update failed", file=sys.stderr)
            print((completed.stderr or completed.stdout).strip(), file=sys.stderr)
            return 2
        print(f"[baselines] {name}: written {filename}")
    return 0


def selftest() -> int:
    names = [entry[0] for entry in ENTRIES]
    assert len(names) == len(set(names)), "duplicate entry name"
    baselines = [entry[2] for entry in ENTRIES]
    assert len(baselines) == len(set(baselines)), "two entries share a baseline file"
    for name, args, filename in ENTRIES:
        assert args[0] == "--scene", f"{name}: first arg must be --scene"
        assert "--frames" in args, f"{name}: frames must be explicit"
        assert filename.endswith(".ppm"), f"{name}: baseline must be a .ppm"
        assert filename != "app.ppm", f"{name}: app screens need their own baseline"
    # The command builder must actually ask snapshot.py for an update.
    entry = ENTRIES[0]
    command = snapshot_command(entry, Path("x.ppm"), Path("sim.exe"), update=True)
    assert "--update" in command and "--source" in command, command
    assert str(SNAPSHOT).endswith("snapshot.py"), command
    assert "--update" not in snapshot_command(entry, Path("x.ppm"), Path("sim.exe"), update=False)

    # --diff: the render must be the same command snapshot.py uses (--headless, then the
    # scene args), and the three artifacts must be named after the entry, not the file.
    rendered = render_command(entry, Path("sim.exe"), Path("a.ppm"))
    assert rendered[1] == "--headless", rendered
    assert "--snapshot" in rendered and rendered[3] == "a.ppm", rendered
    # The baseline compares the raw frame buffer: the render asks for --snapshot-full.
    assert rendered[4:-1] == list(entry[1]), rendered
    assert rendered[-1] == "--snapshot-full", rendered

    class FakeRun:
        """Writes the artefact the code expects and records the argv it was given."""

        def __init__(self):
            self.commands = []

        def __call__(self, command, **kwargs):
            self.commands.append([str(part) for part in command])

            class Completed:
                returncode = 0
                stdout = ""
                stderr = ""

            # The first call renders; the second is compare_device.py.  Both must leave
            # their output file behind, which the caller then reports.
            target = Path(command[command.index("--snapshot") + 1]) if "--snapshot" \
                in command else Path(command[command.index("--save-diff") + 1])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"P6\n1 1\n255\n\x00\x00\x00")
            return Completed()

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Pick by name, not by index: inserting a baseline at the front of ENTRIES must
        # not silently point this test at a different entry (it did, once).
        mp3 = next(entry for entry in ENTRIES if entry[0] == "app-mp3")
        recorded = root / "app-mp3.ppm"
        recorded.write_bytes(b"P6\n1 1\n255\n\xff\xff\xff")
        runner = FakeRun()
        written = diff_artifacts(mp3, Path("sim.exe"), recorded, root / "diff", run=runner)
        assert [path.name for path in written] == [
            "app-mp3-expected.ppm", "app-mp3-actual.ppm", "app-mp3-diff.ppm"], written
        assert all(path.is_file() for path in written), written
        assert written[0].read_bytes() == recorded.read_bytes(), "expected is a copy"
        assert len(runner.commands) == 2, runner.commands
        assert runner.commands[1][1].endswith("compare_device.py"), runner.commands[1]
        assert "--save-diff" in runner.commands[1], runner.commands[1]

        def failing(command, **kwargs):
            class Completed:
                returncode = 1
                stdout = ""
                stderr = "boom"
            return Completed()

        try:
            diff_artifacts(mp3, Path("sim.exe"), recorded, root / "d2", run=failing)
        except BaselineError:
            pass
        else:
            raise AssertionError("a failed render must raise, not write a half set")

        class NoMask:
            """Renders, then behaves like a compare that cannot write (no Pillow)."""

            def __call__(self, command, **kwargs):
                class Completed:
                    returncode = 0
                    stdout = ""
                    stderr = "[compare] SKIPPED: Pillow is required"

                if "--snapshot" in command:
                    target = Path(command[command.index("--snapshot") + 1])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"P6\n1 1\n255\n\x00\x00\x00")
                return Completed()

        partial = diff_artifacts(mp3, Path("sim.exe"), recorded, root / "d3",
                                 run=NoMask())
        assert [path.name for path in partial] == [
            "app-mp3-expected.ppm", "app-mp3-actual.ppm"], partial

    print("[baselines] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="host self-regression baselines")
    parser.add_argument("--sim", type=Path, default=DEFAULT_SIM)
    parser.add_argument("--dir", type=Path, default=BASELINE_DIR)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--diff", type=Path, default=None,
                        help="on a mismatch, write expected/actual/diff frames here")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.update and args.check:
        print("[baselines] pick one of --check or --update", file=sys.stderr)
        return 2
    if args.diff is not None and not args.check:
        print("[baselines] --diff only means something with --check", file=sys.stderr)
        return 2
    if not args.update and not args.check:
        print("[baselines] nothing to do: pass --check or --update", file=sys.stderr)
        return 2
    if args.update:
        return run_update(args.sim, ENTRIES, args.dir)
    code = run_check(args.sim, ENTRIES, args.dir, args.diff)
    if code == 0:
        code = check_sheet(args.dir)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
