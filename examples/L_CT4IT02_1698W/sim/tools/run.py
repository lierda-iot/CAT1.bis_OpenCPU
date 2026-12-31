#!/usr/bin/env python3
"""One command to see the product UI on this PC.

The simulator itself has a dozen flags; this is the entry point for someone who
just wants the screen to come up, change a line, and look again:

    python tools/run.py                 # build if stale, open the watch face
    python tools/run.py --screen salary # straight to a screen
    python tools/run.py --check         # no window: scenario + baselines + sizes
    python tools/run.py --check --keep out/why
                                        # same checks, keeping the evidence
    python tools/run.py --list          # what can be shown

In the window: LEFT/RIGHT step the screen ring; the mouse is a finger, but only a
page that binds touch (the demo pages, the menu screens) reacts to it; ESC or Q
quits.

Building first is cheap because tools/build.py is incremental (a no-op is about
a second, one changed file a few); --no-build skips even that.
--keep <dir> adds each tool's own evidence flag without adding a render: scenario.py
keeps the frame of every step (measured 2026-11-28: 25 frames, 9.5 MB, green or red) and
baselines.py is handed --diff, which writes expected/actual/difference frames only for a
baseline that actually differs.  So a green run leaves the walk through the pages, and a
red one leaves that plus the frames the mismatch is between.  sizes.py is deliberately not
given --snapshots: that one re-renders every size, which is the cost this flag promises
not to add.
Exit codes: 0 all checks passed, 2 environment problem.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import subprocess
import sys
import uuid
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
TOOLS = Path(__file__).resolve().parent

# The demo page's reference frames and comparison live in one place: the gate. Using
# them here rather than copying the frame counts keeps "what is the baseline" single.
sys.path.insert(0, str(TOOLS))
import demo_scene                                     # noqa: E402 - path set above
BUILD = TOOLS / "build.py"
SIM = SIM_DIR / "build" / "sim.exe"
# The demo scene lives in its own build (tools/build.py --feature demo), next to its
# own objects, so the default simulator stays exactly what it was.
DEMO_SIM = SIM_DIR / "build-demo" / "sim-demo.exe"
SCREENS = ("time", "baji", "attuition", "salary", "positioning", "mp3")
# Mirrors g_demos in sim/src/sim_demo.c; tools/demo_scene.py --check fails when the
# two lists disagree, so this cannot rot silently.
DEMOS = ("pomodoro", "quiz", "tetris", "audio_meter",
         "battery_ui", "boot_splash", "keymon", "record_card")


def build_command(demo: bool = False) -> list[str]:
    command = [sys.executable, str(BUILD)]
    if demo:
        command += ["--feature", "demo"]
    return command


def sim_command(args: argparse.Namespace) -> list[str]:
    demo = getattr(args, "demo", None)
    command = [str(DEMO_SIM) if demo is not None else str(SIM)]
    if demo is not None:
        command += ["--scene", "demo", "--demo", demo]
    if args.screen is not None:
        command += ["--scene", "app", "--screen", args.screen]
    elif demo is None:
        # The default run is the product page. The verification page (the sim's own
        # default scene) has no navigation at all, so opening it as "the product UI"
        # left "how do I get to the next screen" with no answer; --check and
        # --scene sim still reach it.
        command += ["--scene", "app"]
    if args.size is not None:
        command += ["--size", args.size]
    if args.scale != 1:
        command += ["--scale", str(args.scale)]
    if args.headless:
        command += ["--headless", "--frames", str(args.frames)]
    return command


def window_hint(args: argparse.Namespace) -> str:
    """What actually works in the scene this run opens.

    One sentence for every scene was wrong twice over: the verification page has no
    navigation, and a demo page does not listen to LEFT/RIGHT at all.
    """
    demo = getattr(args, "demo", None)
    if demo is not None:
        return ("flick to swipe: 40 px within 600 ms turns the page; a click asks the "
                "page for a screenshot; ESC / q / the close button ends the run")
    return ("LEFT/RIGHT step the screen ring; a mouse release only reaches a page that "
            "binds touch (the watch face does not); ESC / q / the close button ends the run")


def _display(command: list[str]) -> str:
    """A command line fit to paste: tool and arguments, no machine paths.

    The repo forbids absolute paths in anything that can end up quoted into a
    document, and these lines are exactly that - someone pasting a run transcript
    into a handover note.  The interpreter is dropped too; it adds nothing.
    """
    def rel(item: str) -> str:
        try:
            return Path(item).resolve().relative_to(SIM_DIR).as_posix()
        except (ValueError, OSError):
            return item

    parts = [] if Path(command[0]).name == Path(sys.executable).name else [rel(command[0])]
    return " ".join(parts + [rel(item) for item in command[1:]])


def check_command(keep: Path | None = None) -> list[list[str]]:
    """The three checks that need a built simulator, in increasing cost.

    `keep` adds each tool's evidence flag; none of them change what is verified, and the
    two that are passed cost no extra render.
    """
    scenario = [sys.executable, str(TOOLS / "scenario.py"),
                str(SIM_DIR / "scenarios" / "smoke.json")]
    baselines = [sys.executable, str(TOOLS / "baselines.py"), "--check"]
    sizes = [sys.executable, str(TOOLS / "sizes.py")]
    if keep is not None:
        scenario += ["--keep", str(keep / "scenario")]
        baselines += ["--diff", str(keep / "baselines")]
    return [scenario, baselines, sizes]


def demo_check_command(name: str, destination: Path) -> list[str]:
    """Render one demo page at the frame count its reference was taken at."""
    frames = demo_scene.REFERENCE_FRAMES[name]
    return [str(DEMO_SIM), "--headless", "--scene", "demo", "--demo", name,
            "--frames", str(frames), "--snapshot", str(destination), "--snapshot-full"]


def check_demo(name: str, keep: Path | None) -> int:
    """The demo page's own verdict: one line, or the pixel count and where it is."""
    frames = demo_scene.REFERENCE_FRAMES[name]
    reference = demo_scene.reference_path(name)
    destination = ((keep / "demo" / f"{name}.ppm") if keep is not None
                   else SIM_DIR / "out" / "run-check" / f"{name}.ppm")
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = demo_check_command(name, destination)
    print(f"[run] {_display(command)}")
    code = subprocess.run(command).returncode
    if code != 0:
        print(f"[run] {name}: the page did not render (exit {code})", file=sys.stderr)
        return code
    ok, why = demo_scene.ppm_diff(reference, destination)
    record = write_demo_record(name, reference, destination, frames, ok, why, command)
    where = f" · record {shown(record)}" if record is not None else ""
    if not ok:
        print(f"[run] {name}: DIFFERS from {shown(reference)}: {why}{where}", file=sys.stderr)
        print(f"[run] the frame is at {shown(destination)}; "
              f"demo_scene.py --write --demo {name} accepts it", file=sys.stderr)
        return 1
    print(f"[run] {name}: same as {shown(reference)} ({frames} frames){where}")
    return 0


def shown(path: Path) -> str:
    """A path fit to paste: repo-relative when it is inside the tree, else its name."""
    for base in (SIM_DIR, ROOT):
        try:
            return path.resolve().relative_to(base.resolve()).as_posix()
        except (ValueError, OSError):
            continue
    return str(path)


ROOT = SIM_DIR.parents[2]
RECORDS = ROOT / "out" / "records" / "sim"


def frame_of(path: Path, frames: int = 0):
    """{w, h, sha256, id, frames} for a PPM, or None when this tree cannot compute it.

    The digest is the same one `lsdk` prints (`frame:<12 hex>` over the pixel buffer, not
    over the file), because two identities for one frame is the bug this field exists to
    prevent. `id` is the short form for humans, `sha256` the full one for the record.

    Imported lazily and tolerated: the simulator tools get copied into scratch trees by
    the teeth gate, and a copy must not fail because a repository-level helper is not
    there. A record without a frame is not written at all (the schema refuses a
    simulator PASS without one), so the fallback costs a record, never a wrong one.
    """
    try:
        tools = str(ROOT / "tools")
        if tools not in sys.path:
            sys.path.insert(0, tools)
        from lsdk import png                              # noqa: PLC0415 - see docstring
        parsed = png.read_ppm(path)
        if parsed is None:
            return None
        width, height, pixels = parsed
        digest = hashlib.sha256(pixels).hexdigest()
        return {"w": width, "h": height, "sha256": digest,
                "id": "frame:" + digest[:12], "frames": frames}
    except Exception:                                     # noqa: BLE001
        return None


def write_demo_record(name: str, reference: Path, destination: Path, frames: int,
                      ok: bool, why: str, argv: list[str]) -> Path | None:
    """One execution record per demo check: this page, this frame, this verdict.

    Records go under `out/records/sim/<page>/receipt.json` - one file per page, holding
    the latest check. The directory is generated (`out/`), so keeping a per-run history
    would grow without bound for a thing whose only question is "did it match just now";
    `started_at` inside the record says when "now" was.
    """
    frame = frame_of(reference, frames)
    if not frame:
        return None
    tools = str(ROOT / ".agents" / "tools" / "product")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import evidence as receipts                           # noqa: PLC0415 - after sys.path

    subject = "demo:" + name
    now = datetime.datetime.now(datetime.timezone.utc)
    document = {
        "schema": receipts.SCHEMA,
        "id": ("demo-frame-" + name + "-" + uuid.uuid4().hex)[:128],
        "executor": "run.py",
        "run_id": "sim-check-" + now.strftime("%Y%m%d"),
        "kind": "sim",
        "check": "demo-frame",
        "subject": subject,
        "acceptance_ids": [],
        # The "intent" of a simulator check is what it was asked to compare, and it is
        # hashed from that rather than read from a wish file: nothing orchestrated this.
        "intent_sha256": receipts.canonical_digest(
            {"check": "demo-frame", "subject": subject, "argv": argv}),
        "started_at": now.isoformat(),
        "finished_at": now.isoformat(),
        "elapsed_s": 0.0,
        "status": "PASS" if ok else "FAIL",
        "exit_code": 0 if ok else 1,
        "argv": [receipts.scrub(arg) for arg in argv],
        "frame": frame,
        "artifacts": [receipts.artifact(reference, role="reference"),
                      receipts.artifact(destination, role="capture")],
        "observation": {"why": why} if why else {},
    }
    target = RECORDS / name / "receipt.json"
    try:
        receipts.write_record(document, target, root=ROOT)
    except (receipts.EvidenceError, OSError) as broken:
        print(f"[run] no record written: {broken}", file=sys.stderr)
        return None
    return target


def evidence(root: Path) -> list[Path]:
    """What a --keep run actually wrote, in walk order."""
    if not root.is_dir():
        return []
    return sorted(path for path in root.rglob("*") if path.is_file())


def ensure_built(demo: bool = False) -> int:
    completed = subprocess.run(build_command(demo))
    return completed.returncode


def needs_sdl(args: argparse.Namespace) -> bool:
    """Will this run need SDL2?  A window does; so does the demo scene build.

    The demo scene runs its task on an SDL thread, so --feature demo refuses to
    build without SDL2 even when the run itself is --headless.  --check and
    --headless without --demo never open a window and must not fetch anything.
    """
    if getattr(args, "demo", None) is not None:
        return True
    return not getattr(args, "headless", False) and not getattr(args, "check", False)


def selftest() -> int:
    """The command builders are what a wrong flag would break, so test those."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--screen", default=None)
    parser.add_argument("--size", default=None)
    parser.add_argument("--scale", type=int, default=1)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--demo", default=None)

    windowed = parser.parse_args([])
    command = sim_command(windowed)
    assert command == [str(SIM), "--scene", "app"], command
    # The default run is the product page: opening the verification page instead
    # was what made "how do I reach the next screen" unanswerable.
    assert command[1:3] == ["--scene", "app"], command
    assert "--headless" not in command
    # No frame budget either: a windowed run ends when its window is closed, so
    # passing --frames here would (and once did) close the window in milliseconds.
    assert "--frames" not in command and "--duration" not in command, command
    # Preparing SDL2 is for the runs that need it: a window, or the demo scene
    # (whose build refuses without SDL2).  Headless/--check must stay network-free.
    assert needs_sdl(windowed), "a windowed run needs SDL2 prepared"
    quiet_run = parser.parse_args(["--headless"])
    assert not needs_sdl(quiet_run), "a --headless run must not prepare SDL2"
    flat = parser.parse_args([])
    flat.check = True
    assert not needs_sdl(flat), "--check must not prepare SDL2"
    with_demo = parser.parse_args(["--demo", "ui_kit", "--headless"])
    assert needs_sdl(with_demo), "the demo build needs SDL2 even with --headless"

    straight = parser.parse_args(["--screen", "salary"])
    assert sim_command(straight) == [str(SIM), "--scene", "app", "--screen", "salary"]

    headless = parser.parse_args(["--headless", "--frames", "12", "--scale", "2"])
    command = sim_command(headless)
    assert "--headless" in command and "--frames" in command and "--scale" in command, command
    assert "2" in command

    checks = check_command()
    assert len(checks) == 3
    for command in checks:
        assert command[0] == sys.executable
        assert Path(command[1]).is_file(), command
    # --keep reaches the two tools whose evidence is free, and never sizes.py: its
    # --snapshots re-renders every size, which is exactly the cost this flag promises not
    # to add.
    kept = check_command(Path("out") / "why")
    assert len(kept) == 3, kept
    assert kept[0][-2:] == ["--keep", str(Path("out") / "why" / "scenario")], kept[0]
    assert kept[1][-2:] == ["--diff", str(Path("out") / "why" / "baselines")], kept[1]
    assert "--snapshots" not in kept[2], kept[2]
    assert "--keep" not in kept[2] and "--diff" not in kept[2], kept[2]

    # evidence() lists files and nothing else, and an absent directory is not an error.
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        assert evidence(root) == [], evidence(root)
        (root / "a").mkdir()
        (root / "a" / "one.ppm").write_bytes(b"P6\n")
        assert [path.name for path in evidence(root)] == ["one.ppm"], evidence(root)
        assert evidence(root / "missing") == []

    # Paths printed for a transcript stay relative when they are inside the tree.
    assert shown(SIM_DIR / "out" / "why") == "out/why", shown(SIM_DIR / "out" / "why")
    assert ":" not in shown(Path("elsewhere") / "why"), shown(Path("elsewhere") / "why")

    # The printed form must not leak a machine path into a pasted transcript.
    printed = _display(checks[0])
    assert printed.startswith("tools/"), printed
    assert ":\\" not in printed and ":/" not in printed, printed
    assert str(SIM_DIR) not in printed, printed
    assert build_command()[1].endswith("build.py")
    assert str(SIM).endswith("sim.exe")
    assert "time" in SCREENS and "mp3" in SCREENS

    # --demo picks the feature build and its own executable, and never mixes the two
    # scenes on one command line.
    assert build_command(True)[-2:] == ["--feature", "demo"], build_command(True)
    demo = parser.parse_args(["--demo", "pomodoro", "--headless", "--frames", "30"])
    command = sim_command(demo)
    assert command[0] == str(DEMO_SIM), command
    assert command[1:5] == ["--scene", "demo", "--demo", "pomodoro"], command
    assert "--screen" not in command, command
    assert str(DEMO_SIM).endswith("sim-demo.exe")
    # Even the executable is printed relative to the tree: a transcript pasted into a
    # note must not carry a machine path.
    printed_demo = _display(command)
    assert printed_demo.startswith("build-demo/sim-demo.exe"), printed_demo
    assert ":\\" not in printed_demo and ":/" not in printed_demo, printed_demo
    assert DEMOS, "the demo list must not be empty"
    for name in DEMOS:
        # The simulator refuses a name it does not know, so this list has to be real.
        assert name.isidentifier(), name
        # --check --demo renders at the frame count the reference was taken at, so the
        # page must have one and the file must be there (it is committed).
        assert name in demo_scene.REFERENCE_FRAMES, name
        assert demo_scene.reference_path(name).is_file(), name
        demo_names = demo_check_command(name, Path("out") / f"{name}.ppm")
        assert demo_names[0] == str(DEMO_SIM), demo_names
        assert "--frames" in demo_names, demo_names
        assert str(demo_scene.REFERENCE_FRAMES[name]) in demo_names, demo_names
    print("[run] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="build and open the product UI")
    parser.add_argument("--screen", default=None, choices=SCREENS,
                        help="start on this screen (default: the product's own entry)")
    parser.add_argument("--size", default=None, help="panel geometry, e.g. 360x360")
    parser.add_argument("--scale", type=int, default=1, help="window scale factor")
    parser.add_argument("--headless", action="store_true", help="no window, just run frames")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--check", action="store_true",
                        help="run the scenario, baseline and size checks instead of a "
                             "window; with --demo, compare that page's reference frame")
    parser.add_argument("--keep", type=Path, default=None,
                        help="write the evidence of --check into this directory")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--demo", default=None, choices=DEMOS, metavar="NAME",
                        help="run a firmware demo page in the demo scene "
                             "(needs the --feature demo build, which --demo asks for)")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.keep is not None and not args.check:
        print("[run] --keep only means something with --check", file=sys.stderr)
        return 2
    if args.list:
        print("screens: " + ", ".join(SCREENS))
        print("demos:   " + ", ".join(DEMOS) + "   (run.py --demo <name>)")
        return 0


    if args.demo is not None and args.screen is not None:
        print("[run] --demo and --screen are different scenes; pick one",
              file=sys.stderr)
        return 2
    exe = DEMO_SIM if args.demo is not None else SIM
    if not args.no_build and needs_sdl(args):
        # First run: the repository ships SDL2 as tools/sdl2/*.zip, so this normally
        # unpacks without the network.  A machine without either source still builds
        # headless; --headless and --check never come through here.
        import fetch_sdl2
        if fetch_sdl2.ensure_sdl2() != 0:
            print("[run] SDL2 is not available (no tools/sdl2/*.zip and the download "
                  "failed); rerun when online, or use --headless to run without a window",
                  file=sys.stderr)
            return 2
    if not args.no_build:
        code = ensure_built(args.demo is not None)
        if code != 0:
            print("[run] build failed; not starting the window", file=sys.stderr)
            return code
    if not exe.is_file():
        print(f"[run] no simulator at {exe}; drop --no-build", file=sys.stderr)
        return 2

    if args.check:
        if args.demo is not None:
            return check_demo(args.demo, args.keep)
        for command in check_command(args.keep):
            print(f"[run] {_display(command)}")
            code = subprocess.run(command).returncode
            if code == 0:
                continue
            print(f"[run] check failed: {Path(command[1]).name}", file=sys.stderr)
            written = evidence(args.keep) if args.keep is not None else []
            if written:
                print(f"[run] {len(written)} frame(s) kept in {shown(args.keep)}:",
                      file=sys.stderr)
                for path in written[:12]:
                    print(f"[run]   {path.relative_to(args.keep).as_posix()}",
                          file=sys.stderr)
                if len(written) > 12:
                    print(f"[run]   ... {len(written) - 12} more", file=sys.stderr)
            else:
                print("[run] rerun with --keep out/why to get the frames that explain "
                      "this (scenario keeps its frames, baselines writes --diff)",
                      file=sys.stderr)
            return code
        written = evidence(args.keep) if args.keep is not None else []
        if args.keep is not None:
            print(f"[run] all checks passed; {len(written)} frame(s) in "
                  f"{shown(args.keep)}")
        else:
            print("[run] all checks passed")
        return 0

    command = sim_command(args)
    print(f"[run] {_display(command)}")
    if not args.headless:
        print("[run] the window stays open: " + window_hint(args))
    return subprocess.run(command).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
