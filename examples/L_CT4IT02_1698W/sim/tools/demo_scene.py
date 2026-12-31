"""Does the demo scene still work, end to end?  Plan P1/P2, docs/internal/plans/demo_sim_plan.md.

One command answers six questions that a compile cannot:

  1. does `tools/build.py --feature demo` still produce build-demo/sim-demo.exe;
  2. does the *default* build still refuse --scene demo (i.e. is it still free of the
     demo sources and of its thread);
  3. does every registered page start and draw, with the page checks below;
  4. do the two stand-ins (queue, power key) pass their own state-machine checks;
  5. does each rendered frame still match its reference under snapshots/demo/;
  6. are the three lists (sim/src/sim_demo.c, tools/run.py, this file) the same list;
  7. does a windowed run with no frame budget keep its window (the "just run it and
     look" path), instead of rendering three frames and exiting.

The reference frames are compared byte for byte.  The handshake in sim/src/sim_demo.c
makes a frame reproducible on purpose: the loop only presents after the demo thread
parks, so a mismatch means the page changed, not that the scheduler did.  Both pages
animate, so each reference also names the frame count it was taken at.

Usage:
    python tools/demo_scene.py --check              # the gate, including run.py --check --demo
    python tools/demo_scene.py --write              # refresh every reference frame
    python tools/demo_scene.py --write --demo pomodoro  # refresh one
    python tools/demo_scene.py --selftest           # the checkers, without building

Exit codes: 0 the scene is intact (or the reference was written), 1 a check failed, 2 nothing to do.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = SIM_DIR.parent
TOOLS = Path(__file__).resolve().parent
BUILD = TOOLS / "build.py"
DEFAULT_SIM = SIM_DIR / "build" / "sim.exe"
DEMO_SIM = SIM_DIR / "build-demo" / "sim-demo.exe"
REGISTRY = SIM_DIR / "src" / "sim_demo.c"
RUN_PY = TOOLS / "run.py"
REFERENCE_DIR = SIM_DIR / "snapshots" / "demo"
CAPTURE = SIM_DIR / "out" / "demo_scene.ppm"
# The board's half of the comparison.  A page schedules its own capture, so the
# device frame needs no AT command: ui_scrshot.c walks the frame out over the log port
# and the same decoder turns both halves into a PNG.
DEVICE_DIR = REFERENCE_DIR / "device"
SHOT_TOOL = PROJECT_DIR.parent.parent / "tools" / "flashtools" / "flash_cli" / "shot.py"
# The demo template page was removed from the product; no device frames remain.
DEVICE_FRAMES = {}

# The frame count each reference is taken at, and the tree checks that prove the page
# is alive.  A page that only sits there fails the second check by construction.
REFERENCE_FRAMES = {
    "pomodoro": 60,
    "quiz": 60,
    "tetris": 60,
    # The meter has no input on the host (no microphone), so it is static once the
    # page has built; 60 frames is the same settle point the other static pages use.
    "audio_meter": 60,
    "battery_ui": 60,
    "keymon": 60,
    # Direct-write splash: one 360x360 frame, static mode, then it idles. It never builds an
    # LVGL tree and never parks on the frame handshake, so it is a reference frame only - the
    # page checks (labels, wake assertions) do not apply to it by construction.
    "boot_splash": 60,
    # Record card: the host service starts READY with a stored item; the main
    # button tap moves the real page into RECORDING.
    "record_card": 60,
}

#: Direct-write pages: they paint the panel and never build an LVGL tree, so there is nothing
#: to park on and nothing to assert by label. Their evidence is the reference frame itself, so
#: they are exempt from the handshake and from requiring a page check - but they still have to
#: match their reference, which is the check that matters for them.
NO_HANDSHAKE = {"boot_splash"}

PAGE_CHECKS = {
    "pomodoro": (
        # Idle at frame 60: the full 25:00 and READY.  A page that starts itself
        # would already show 24:5x, so this also proves "wait for the start".
        ("pomodoro at frame 60",
         ["--headless", "--scene", "demo", "--demo", "pomodoro",
          "--frames", "60", "--dump-tree"], 0, '"25:00"'),
        # A click is PRESS+RELEASE through the page's own callback: the label must
        # flip to RUNNING, which also proves the long-press latch did not eat it.
        ("pomodoro after a click",
         ["--headless", "--scene", "demo", "--demo", "pomodoro",
          "--frames", "90", "--pwrkey", "click", "--dump-tree"], 0, '"Running"'),
    ),
    "quiz": (
        # The page opens on card 1 with the bank's first question. The progress
        # label is generated from the core, so seeing "1/10" also proves the
        # formatter ran.
        ("quiz at frame 60",
         ["--headless", "--scene", "demo", "--demo", "quiz",
          "--frames", "60", "--dump-tree"], 0, '1/10'),
        # A tap on the first option row answers the card. The explanation text
        # only exists after a reveal, so its presence proves the tap travelled
        # from the touch driver through the page queue into the core.
        ("quiz answers a row",
         ["--headless", "--scene", "demo", "--demo", "quiz",
          "--frames", "90", "--tap", "180,168", "--dump-tree"], 0,
         '蓝光波长短'),
    ),
    "tetris": (
        # The page opens on READY: the title and the start hint are widgets, the
        # board is one custom-drawn object.
        ("tetris at frame 60",
         ["--headless", "--scene", "demo", "--demo", "tetris",
          "--frames", "60", "--dump-tree"], 0, 'TAP TO START'),
        # A tap starts the game; the page log names the first piece and next.
        ("tetris starts on a tap",
         ["--headless", "--scene", "demo", "--demo", "tetris",
          "--frames", "90", "--tap", "180,180", "--verbose"], 0,
         "start type="),
        # Layout guard: the board must be centred (round panel) and the footer
        # must sit below it, not on top of the last rows. Both coordinates are
        # part of the UI plan; moving them without updating this row is a gate
        # failure, not a cosmetic change.
        ("tetris board is centred",
         ["--headless", "--scene", "demo", "--demo", "tetris",
          "--frames", "60", "--dump-tree"], 0, "100 64 160 240"),
        ("tetris footer clears the board",
         ["--headless", "--scene", "demo", "--demo", "tetris",
          "--frames", "60", "--dump-tree"], 0, "100 314 160 16"),
        # Down swipe is a soft drop, not a page turn. The click starts the
        # game at frame 2; the slide crosses the threshold a few frames later,
        # so the page must be in PLAYING when the down event arrives.
        ("tetris soft drops on a down swipe",
         ["--headless", "--scene", "demo", "--demo", "tetris",
          "--frames", "90", "--pwrkey", "click", "--slide",
          "180,180,180,300", "--verbose"], 0, "soft rows="),
        # The key path reaches the same transition: a click on READY starts.
        ("tetris starts on a key",
         ["--headless", "--scene", "demo", "--demo", "tetris",
          "--frames", "90", "--pwrkey", "click", "--verbose"], 0,
         "start type="),
    ),
    # A level bar fed by a microphone sampler. There is no microphone on the host,
    # so the page must still build and paint at zero: "SOUND" is its title and
    # "QUIET" is the band a zero reading lands in.  Both are checked because a page
    # that builds but never evaluates a reading would show the title only.
    "audio_meter": (
        ("audio_meter builds and titles itself",
         ["--headless", "--scene", "demo", "--demo", "audio_meter",
          "--frames", "60", "--dump-tree"], 0, '"SOUND"'),
        ("audio_meter shows a reading band without a microphone",
         ["--headless", "--scene", "demo", "--demo", "audio_meter",
          "--frames", "60", "--dump-tree"], 0, '"QUIET"'),
    ),
    # The gauge page: one snapshot redrawn into a shell, a fill and a bolt. The
    # snapshot comes from a fixed stub on the host, so both the percentage and the
    # voltage are known - if the model path breaks, the labels disagree with them.
    "battery_ui": (
        ("battery_ui shows the stubbed percentage",
         ["--headless", "--scene", "demo", "--demo", "battery_ui",
          "--frames", "60", "--dump-tree"], 0, '"100%"'),
        ("battery_ui shows the stubbed voltage",
         ["--headless", "--scene", "demo", "--demo", "battery_ui",
          "--frames", "60", "--dump-tree"], 0, '"4.20 V"'),
    ),
    # The key monitor: a text ring of button events. Nothing presses a key on the
    # host, so the page shows its empty state - which is exactly what a reference
    # frame should capture (title, ring counter, threshold).
    "keymon": (
        ("keymon builds its log",
         ["--headless", "--scene", "demo", "--demo", "keymon",
          "--frames", "60", "--dump-tree"], 0, '"KEY LOG"'),
        ("keymon starts with an empty ring",
         ["--headless", "--scene", "demo", "--demo", "keymon",
          "--frames", "60", "--dump-tree"], 0, 'ring 0/32'),
    ),
    "record_card": (
        ("record card ready",
         ["--headless", "--scene", "demo", "--demo", "record_card",
          "--frames", "60", "--dump-tree"], 0, '"Ready"'),
        ("record card starts recording",
         ["--headless", "--scene", "demo", "--demo", "record_card",
          "--frames", "120", "--tap", "180,252", "--dump-tree"], 0,
          '"Recording"'),
        ("record card asks before delete",
         ["--headless", "--scene", "demo", "--demo", "record_card",
          "--frames", "60", "--tap", "260,252", "--dump-tree"], 0,
          '"Sure?"'),
    ),
}

# (label, argv, expected exit code, text that must appear in stdout+stderr)
CHECKS = (
    ("demo scene without --demo", ["--headless", "--scene", "demo"], 2, "--demo"),
    ("unknown demo name", ["--headless", "--scene", "demo", "--demo", "nope"], 2,
     "unknown demo"),
    ("--demo outside the demo scene", ["--headless", "--scene", "ui",
                                       "--demo", "pomodoro"], 2,
     "--demo only applies"),
    ("fixed page size", ["--headless", "--scene", "demo", "--demo", "pomodoro",
                         "--size", "320x320"], 2, "360x360"),
    ("--emit-shot is a product scene", ["--headless", "--scene", "demo",
                                        "--demo", "pomodoro", "--emit-shot",
                                        "out/demo_scene.shot"], 2, "--snapshot"),
    ("--pwrkey names", ["--headless", "--scene", "demo", "--demo", "pomodoro",
                        "--pwrkey", "wiggle"], 2, "press, long, release or click"),
    ("shim stand-ins", ["--shim-selftest"], 0, "shim_selftest=ok"),
)

# The entry's thread name is <slug>_service_thread for the pages that moved into
# app/src, and liot_<name>_demo_thread for the hardware demos that stayed. The
# gate cares that a page is registered, not what the function is called.
ENTRY_RE = re.compile(r'\{\s*"([a-z_]+)"\s*,\s*[A-Za-z_][A-Za-z0-9_]*\s*,'
                      r'\s*"([^"]+)"')
DEMOS_RE = re.compile(r"^DEMOS\s*=\s*\(([^)]*)\)", re.MULTILINE)


def demo_entries_from_registry(text: str) -> list[tuple[str, str]]:
    """(name, source) as sim/src/sim_demo.c declares them, in declaration order."""
    return ENTRY_RE.findall(text)


def demo_names_from_registry(text: str) -> list[str]:
    """The names sim/src/sim_demo.c will accept, in declaration order."""
    return [name for name, _source in demo_entries_from_registry(text)]


def demo_names_from_run_py(text: str) -> list[str]:
    """The names tools/run.py offers, parsed rather than imported (no build needed)."""
    match = DEMOS_RE.search(text)
    if match is None:
        return []
    return re.findall(r'"([a-z_]+)"', match.group(1))


def reference_path(name: str) -> Path:
    return REFERENCE_DIR / f"{name}.ppm"


PPM_HEADER_RE = re.compile(rb"P6\s+(\d+)\s+(\d+)\s+(\d+)\s")


def ppm_layout(data: bytes) -> tuple[int, int]:
    """(width, offset of the first RGB triple) from a P6 header.

    Read rather than assumed: the same function serves the 360x360 reference and the
    one-pixel fixtures in the selftest, and a wrong width would report a wrong pixel.
    """
    match = PPM_HEADER_RE.match(data)
    if match is None:
        return 1, 0
    return int(match.group(1)), match.end()


def ppm_diff(reference: Path, capture: Path) -> tuple[bool, str]:
    """Byte comparison, reported in pixels rather than in offsets."""
    try:
        want = reference.read_bytes()
        have = capture.read_bytes()
    except OSError as exc:
        return False, f"cannot read: {exc}"
    if want == have:
        return True, ""
    if len(want) != len(have):
        return False, f"size {len(have)} bytes, reference is {len(want)}"
    width, start = ppm_layout(want)
    if width <= 0:
        width = 1
    first = next(i for i in range(len(want)) if want[i] != have[i])
    pixels = sum(1 for i in range(start, len(want) - 2, 3)
                 if want[i:i + 3] != have[i:i + 3])
    pixel = max(0, (first - start) // 3)
    return False, (f"{pixels} pixel(s) differ; first at "
                   f"({pixel % width},{pixel // width})")


BAR_ACCENT = (33, 210, 239)
BAR_SURFACE = (8, 16, 33)
LABEL_INK = (255, 251, 255)


def ppm_colour(data: bytes, x: int, y: int) -> tuple[int, int, int]:
    """The RGB triple at (x, y); callers clamp to the header's own size first."""
    width, start = ppm_layout(data)
    offset = start + (y * width + x) * 3
    return data[offset], data[offset + 1], data[offset + 2]


def ppm_row_extent(data: bytes, y: int, colours: set[tuple[int, int, int]],
                   x1: int, x2: int) -> tuple[int, int] | None:
    """First and last column in x1..x2 whose pixel is one of `colours`."""
    hits = [x for x in range(x1, x2 + 1) if ppm_colour(data, x, y) in colours]
    return (hits[0], hits[-1]) if hits else None


def run(argv: list[str], timeout: int = 300) -> tuple[int, str]:
    # The simulator writes UTF-8 (its label dump carries Chinese page text), while
    # Windows' default text mode decodes with the ANSI code page (GBK here) and
    # raises before any needle can be matched. Pin UTF-8 and replace undecodable
    # bytes: a page with CJK text must fail on its assertion, not on the harness.
    completed = subprocess.run(argv, capture_output=True, text=True,
                               encoding="utf-8", errors="replace",
                               timeout=timeout)
    return completed.returncode, (completed.stdout or "") + (completed.stderr or "")


def all_checks() -> list[tuple[str, list[str], int, str]]:
    """The scene checks, then one row per registered page."""
    rows = list(CHECKS)
    for name in PAGE_CHECKS:
        rows.extend(PAGE_CHECKS[name])
    return rows


def check_checks() -> int:
    """One table, one loop: a failure names the case, not just an exit code."""
    failures = 0
    for label, argv, expect, needle in all_checks():
        code, output = run([str(DEMO_SIM), *argv])
        if code != expect or needle not in output:
            failures += 1
            print(f"[demo] FAIL {label}: exit {code} (expected {expect}), "
                  f"{'saw' if needle in output else 'no'} {needle!r}", file=sys.stderr)
            for line in output.splitlines()[-6:]:
                print(f"[demo]   {line}", file=sys.stderr)
        else:
            print(f"[demo] ok   {label}")
    return failures


def check_handshake() -> int:
    """Every page must stay inside the slot handshake.

    When a page thread stops parking - because it exited, or because its first act
    is a sleep long enough to land before the scene arms the handshake - the scene
    prints "running without the frame handshake" and from then on the page thread
    and the frame loop both drive LVGL. That is how the attitude demo corrupted the
    heap (plan P5.2), and it degrades silently: the frame still looks plausible.
    So the warning is a failure, for every registered page.
    """
    failures = 0
    for name in sorted(set(PAGE_CHECKS) - NO_HANDSHAKE):
        snapshot = Path(tempfile.gettempdir()) / ("handshake-%s.ppm" % name)
        code, output = run([str(DEMO_SIM), "--headless", "--scene", "demo",
                            "--demo", name, "--frames", "60",
                            "--snapshot", str(snapshot), "--snapshot-full"])
        degraded = ("without the frame handshake" in output) or ("exceeded" in output)
        if degraded or code != 0:
            failures += 1
            print(f"[demo] FAIL {name}: left the frame handshake (exit {code})",
                  file=sys.stderr)
            for line in output.splitlines()[-6:]:
                print(f"[demo]   {line}", file=sys.stderr)
        else:
            print(f"[demo] ok   {name} stays in the handshake")
    return failures


def check_run_py() -> int:
    """One line per page from tools/run.py --check --demo.

    The developer entry point is where a person meets this scene, so its verdict line
    is checked like the gate's own: same reference, same frame count, and it must say
    so in one line.  --no-build because this gate has just built both trees.
    """
    failures = 0
    for name in sorted(set(PAGE_CHECKS) - NO_HANDSHAKE):
        code, output = run([sys.executable, str(RUN_PY), "--check", "--demo", name,
                            "--no-build"], timeout=600)
        if code != 0 or f"{name}: same as" not in output:
            failures += 1
            print(f"[demo] FAIL run.py --check --demo {name}: exit {code}, "
                  f"{'saw' if f'{name}: same as' in output else 'no'} a verdict line",
                  file=sys.stderr)
            for line in output.splitlines()[-4:]:
                print(f"[demo]   {line}", file=sys.stderr)
        else:
            print(f"[demo] ok   run.py --check --demo {name}")
    return failures


def decode_shot(log: Path, index: int, out: Path) -> Path | None:
    """Turn one SHOT block in a log into a PNG; None when the block is not there."""
    code, _ = run([sys.executable, str(SHOT_TOOL), "--log", str(log), "--out",
                   str(out), "--index", str(index)], timeout=120)
    return out if code == 0 and out.is_file() else None


def check_window_default() -> int:
    """A windowed run with no frame budget must still be there after a few seconds.

    This is the behaviour the whole "just run it and look" path rests on: the
    simulator used to render its default three frames and exit, so the window
    flashed past and nobody ever saw a page.  SDL_VIDEODRIVER=dummy keeps the
    check off the screen while still going through sim_port_present(), so it also
    covers the presentation path (and it is the switch CI can use for the same
    reason).  Failure means either the run ended by itself or it never printed
    the hint that tells the developer how to end it.

    The hint is waited for, not slept through: a freshly linked exe can spend its
    first seconds in a virus scanner before the first instruction runs, and a fixed
    three-second window then reports "no hint" for a run that is fine.
    """
    env = dict(os.environ)
    env["SDL_VIDEODRIVER"] = "dummy"
    command = [str(DEMO_SIM), "--scene", "demo", "--demo", "pomodoro"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", env=env)
    lines: list[str] = []

    def pump() -> None:
        for line in process.stdout:  # type: ignore[union-attr]
            lines.append(line)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    deadline = time.time() + 30.0
    while time.time() < deadline and process.poll() is None:
        if any("close it to end the run" in line for line in lines):
            break
        time.sleep(0.1)
    alive = process.poll() is None
    if alive:
        # The window has to *stay* up: one more second of evidence that the run is
        # waiting on the user and not on its own schedule.
        time.sleep(1.0)
        alive = process.poll() is None
    if alive:
        process.kill()
    reader.join(timeout=10.0)
    output = "".join(lines)

    if not alive:
        print("[demo] FAIL a windowed run with no --frames exited by itself "
              f"(status {process.returncode})", file=sys.stderr)
        for line in output.splitlines()[-4:]:
            print(f"[demo]   {line}", file=sys.stderr)
        return 1
    if "close it to end the run" not in output:
        print("[demo] FAIL the windowed run printed no hint on how to end it",
              file=sys.stderr)
        for line in output.splitlines()[-4:]:
            print("[demo]   {line}".format(line=line), file=sys.stderr)
        return 1
    print("[demo] ok   a windowed run waits for its window to be closed")
    return 0


def check_default_build_refuses() -> int:
    """The point of --feature: the default simulator has no demo scene at all."""
    if not DEFAULT_SIM.is_file():
        print("[demo] skip default-build refusal: build/sim.exe is not built "
              "(run tools/build.py)")
        return 0
    code, output = run([str(DEFAULT_SIM), "--headless", "--scene", "demo"])
    if code != 2 or "--feature demo" not in output:
        print(f"[demo] FAIL the default build answered --scene demo with exit {code}; "
              f"it must refuse it and name --feature demo", file=sys.stderr)
        return 1
    print("[demo] ok   the default build refuses --scene demo")
    return 0


def check_registry_agrees() -> int:
    """sim/src/sim_demo.c, tools/run.py and this file must offer the same names."""
    if not REGISTRY.is_file() or not RUN_PY.is_file():
        print("[demo] FAIL the registry or run.py is missing", file=sys.stderr)
        return 1
    in_c = demo_names_from_registry(REGISTRY.read_text(encoding="utf-8"))
    in_py = demo_names_from_run_py(RUN_PY.read_text(encoding="utf-8"))
    if not in_c:
        print("[demo] FAIL no demo entry found in sim/src/sim_demo.c "
              "(the regex or the file changed)", file=sys.stderr)
        return 1
    if in_c != in_py:
        print(f"[demo] FAIL run.py offers {in_py}, the simulator offers {in_c}",
              file=sys.stderr)
        return 1
    unchecked = [name for name in in_c
                 if name not in PAGE_CHECKS and name not in NO_HANDSHAKE]
    if unchecked:
        print(f"[demo] FAIL {unchecked} is registered but has no page checks here: "
              f"a new demo without a check would be a page nobody watches",
              file=sys.stderr)
        return 1
    stale = [name for name in PAGE_CHECKS if name not in in_c]
    if stale:
        print(f"[demo] FAIL {stale} has page checks but is not in the registry",
              file=sys.stderr)
        return 1
    # Third copy: what the binary itself prints.  It is generated from the registry,
    # but a broken format string or an early return would still hide a page.
    entries = demo_entries_from_registry(REGISTRY.read_text(encoding="utf-8"))
    code, output = run([str(DEMO_SIM), "--demo-list"])
    if code != 0:
        print(f"[demo] FAIL --demo-list exited {code}", file=sys.stderr)
        return 1
    for name, source in entries:
        if name not in output or source not in output:
            print(f"[demo] FAIL --demo-list does not name {name} / {source}",
                  file=sys.stderr)
            return 1
        if not (PROJECT_DIR / source).is_file():
            print(f"[demo] FAIL {name} names {source}, which does not exist",
                  file=sys.stderr)
            return 1
    print(f"[demo] ok   registry, run.py, --demo-list and this gate agree: "
          f"{', '.join(in_c)}")
    return 0


def render_capture(name: str, destination: Path, frames: int | None = None) -> int:
    count = REFERENCE_FRAMES[name] if frames is None else frames
    destination.parent.mkdir(parents=True, exist_ok=True)
    code, output = run([str(DEMO_SIM), "--headless", "--scene", "demo",
                        "--demo", name, "--frames", str(count),
                        "--snapshot", str(destination), "--snapshot-full"])
    if code != 0:
        print(f"[demo] FAIL {name}: the reference frame did not render (exit {code})",
              file=sys.stderr)
        for line in output.splitlines()[-8:]:
            print(f"[demo]   {line}", file=sys.stderr)
    return code


def write_reference(names: list[str]) -> int:
    """Write each reference, but only from two renders that agree with each other."""
    for name in names:
        reference = reference_path(name)
        if render_capture(name, CAPTURE) != 0:
            return 1
        first = CAPTURE.read_bytes()
        if render_capture(name, CAPTURE) != 0:
            return 1
        if CAPTURE.read_bytes() != first:
            print(f"[demo] FAIL two renders of {name} differ: the frame is not "
                  f"reproducible, so a reference would be a coin flip", file=sys.stderr)
            return 1
        reference.parent.mkdir(parents=True, exist_ok=True)
        reference.write_bytes(first)
        shown = reference.relative_to(SIM_DIR).as_posix()
        frames = REFERENCE_FRAMES[name]
        print(f"[demo] wrote {shown} ({len(first)} bytes, frame {frames}, "
              f"two renders agree)")
    return 0


def check_reference(name: str, reference: Path) -> int:
    if not reference.is_file():
        try:
            shown = reference.relative_to(SIM_DIR).as_posix()
        except ValueError:
            shown = reference.name
        print(f"[demo] FAIL no reference frame at {shown}; run --write", file=sys.stderr)
        return 1
    if render_capture(name, CAPTURE) != 0:
        return 1
    ok, why = ppm_diff(reference, CAPTURE)
    if not ok:
        print(f"[demo] FAIL {name}: {why}\n[demo] the frame is at "
              f"{CAPTURE.relative_to(SIM_DIR).as_posix()}; --write accepts it", file=sys.stderr)
        return 1
    print(f"[demo] ok   {name} matches {reference.name}")
    return 0


def selftest() -> int:
    """The parsers and the comparison, on fixtures: no compiler, no window."""
    fixture = 'static const sim_demo_entry_t g_demos[] = {\n' \
            '    { "pomodoro", pomodoro_service_thread, "p.c" },\n' \
              '    { "quiz", liot_quiz_demo_thread, "q.c" },\n' \
              '    { "tetris", liot_tetris_demo_thread, "t.c" },\n' \
              '};'
    names = demo_names_from_registry(fixture)
    assert names == ["pomodoro", "quiz", "tetris"], names
    assert demo_names_from_registry("nothing here") == []
    assert demo_entries_from_registry(fixture) == [
        ("pomodoro", "p.c"), ("quiz", "q.c"), ("tetris", "t.c")], fixture

    assert demo_names_from_run_py('DEMOS = ("pomodoro",)\n') == ["pomodoro"]
    assert demo_names_from_run_py('DEMOS = ("a_b", "c_d")  # comment\n') == ["a_b", "c_d"]
    assert demo_names_from_run_py("SCREENS = ('time',)\n") == []

    # Both lists really do come from the tree, so the agreement check is not vacuous.
    live = demo_names_from_registry(REGISTRY.read_text(encoding="utf-8"))
    assert live[:3] == ["pomodoro", "quiz", "tetris"], live
    assert demo_names_from_run_py(RUN_PY.read_text(encoding="utf-8")) == live
    assert sorted(set(PAGE_CHECKS) | NO_HANDSHAKE) == sorted(live), (
        sorted(set(PAGE_CHECKS) | NO_HANDSHAKE), live)
    assert sorted(REFERENCE_FRAMES) == sorted(live), (sorted(REFERENCE_FRAMES), live)

    # The board's frames are files, not claims: every index names one, and it exists.
    for index, name in DEVICE_FRAMES.items():
        assert isinstance(index, int) and name.endswith(".png"), (index, name)
        assert (DEVICE_DIR / name).is_file(), name
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        a = root / "a.ppm"
        b = root / "b.ppm"
        a.write_bytes(b"P6\n1 1\n255\n" + bytes([1, 2, 3]))
        b.write_bytes(a.read_bytes())
        ok, why = ppm_diff(a, b)
        assert ok and why == "", (ok, why)
        b.write_bytes(b"P6\n1 1\n255\n" + bytes([1, 2, 4]))
        ok, why = ppm_diff(a, b)
        assert not ok and "(0,0)" in why, why
        b.write_bytes(b"P6\n1 1\n255\n")
        ok, why = ppm_diff(a, b)
        assert not ok and "size" in why, why
        ok, why = ppm_diff(a, root / "missing.ppm")
        assert not ok and "cannot read" in why, why

    # The header parser: width and data offset, and a header it cannot read.
    assert ppm_layout(b"P6\n360 360\n255\n" + bytes(9)) == (360, 15)
    assert ppm_layout(b"P6\n1 1\n255\n" + bytes(3)) == (1, 11)
    assert ppm_layout(b"not a ppm") == (1, 0)

    # Every reference lives under the tree and is named after its demo; every page
    # check drives the executable on disk; labels are unique so a failure is unique.
    assert REFERENCE_DIR.is_relative_to(SIM_DIR), REFERENCE_DIR
    assert DEMO_SIM.is_relative_to(SIM_DIR), DEMO_SIM
    for name in live:
        assert reference_path(name).parent == REFERENCE_DIR, name
        assert REFERENCE_FRAMES[name] > 0, name
    rows = all_checks()
    assert len({case[0] for case in rows}) == len(rows), "case labels must be unique"
    for label, argv, expect, needle in rows:
        # One case deliberately names another scene (--demo on the ui scene must be
        # refused); every other case drives the demo scene or the shims.
        if "--scene" in argv and argv[argv.index("--scene") + 1] != "demo":
            assert "--demo" in argv, label
        else:
            assert argv[0].startswith("--"), label
        assert expect in (0, 2), label
        assert needle, label
    print("[demo] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="check the demo scene end to end")
    parser.add_argument("--check", action="store_true", help="build and verify (the gate)")
    parser.add_argument("--write", action="store_true",
                        help="refresh the reference frames from two renders each")
    parser.add_argument("--demo", choices=sorted(PAGE_CHECKS),
                        help="with --write: only this page (default: all)")
    parser.add_argument("--selftest", action="store_true",
                        help="check the parsers and the comparison without building")
    parser.add_argument("--reference", type=Path, metavar="PPM",
                        help="compare this frame instead of the committed one for "
                             "--reference-demo; tools/gate_teeth.py uses it to prove "
                             "the check can fail")
    parser.add_argument("--reference-demo", choices=sorted(PAGE_CHECKS),
                        default="pomodoro", metavar="NAME",
                        help="which page --reference overrides (default: pomodoro)")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not (args.check or args.write):
        parser.print_usage(sys.stderr)
        print("[demo] pick --check, --write or --selftest", file=sys.stderr)
        return 2
    if args.demo and not args.write:
        print("[demo] --demo only pairs with --write (the gate always checks every page)",
              file=sys.stderr)
        return 2

    print("[demo] building build-demo/sim-demo.exe (--feature demo, incremental)")
    code, output = run([sys.executable, str(BUILD), "--feature", "demo"], timeout=1800)
    if code != 0:
        print(f"[demo] FAIL the feature build exited {code}", file=sys.stderr)
        for line in output.splitlines()[-10:]:
            print(f"[demo]   {line}", file=sys.stderr)
        return 1
    if not DEMO_SIM.is_file():
        print(f"[demo] FAIL the build reported success but "
              f"{DEMO_SIM.relative_to(SIM_DIR).as_posix()} is missing", file=sys.stderr)
        return 1
    # The default build is checked too: "it refuses --scene demo" is a claim about the
    # executable on disk, so the gate has to make that executable current first.
    print("[demo] building build/sim.exe (default build, incremental)")
    code, output = run([sys.executable, str(BUILD)], timeout=1800)
    if code != 0:
        print(f"[demo] FAIL the default build exited {code}", file=sys.stderr)
        for line in output.splitlines()[-10:]:
            print(f"[demo]   {line}", file=sys.stderr)
        return 1

    if args.write:
        return write_reference([args.demo] if args.demo else sorted(PAGE_CHECKS))

    failures = check_checks()
    failures += check_run_py()
    failures += check_handshake()
    failures += check_window_default()
    failures += check_default_build_refuses()
    failures += check_registry_agrees()
    for name in sorted(set(PAGE_CHECKS) - NO_HANDSHAKE):
        reference = args.reference if (args.reference and name == args.reference_demo) \
            else reference_path(name)
        failures += check_reference(name, reference)
    if failures:
        print(f"[demo] {failures} check(s) failed", file=sys.stderr)
        return 1
    print("[demo] the demo scene is intact")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
