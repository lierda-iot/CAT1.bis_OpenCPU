#!/usr/bin/env python3
"""What is actually on each screen, in the product's own widget tree.

plausible.py proves a baseline is a non-empty picture; it cannot say whose picture.
The simulator can: --dump-tree walks the live LVGL tree after the render, so the page's
widgets, their boxes and their label texts are readable without a display, a device or
a screenshot.

That is how the baji page turns out to hold a button at (136,24) 88x38 whose label says
"Unbind" - a fact a pixel diff can never state, because a diff only says "different from
last time", and green means "same as the wrong picture" just as readily as the right one.

    python sim/tools/screens.py --check     # every screen matches scenarios/screens.json
    python sim/tools/screens.py --list      # per screen: active name, widget count, labels
    python sim/tools/screens.py --selftest  # the parser and the verdicts, on synthetic dumps
    python sim/tools/screens.py --check --save out/shots
                                            # also keep <screen>.ppm for each page

Four things are checked per screen:

  1. the simulator reports the screen that was asked for - a silent fallback to another
     page is the failure this catches, and it looks exactly like success otherwise
  2. the widget count is at least what the expectation says, and at most a sanity cap
  3. every expected label text is present among the labels
  4. every widget box lies inside the panel: content at x+w > 360 is off-screen, which a
     circular 360 panel punishes harder than a square one

Expectations live in sim/scenarios/screens.json next to the smoke scenario, and they are
deliberately shallow - widget counts and one label per page. This is a smoke test for
page identity, not a layout specification; a layout regression is what --check in
baselines.py is for.

`--save <dir>` keeps the frame it already rendered - the same run, with --snapshot added,
so the picture and the widget tree cannot disagree about which page they describe.  That
matters when the verdict is "the page is wrong": the tree says the button moved, the frame
says where it moved to, and both come from one render.

Exit codes: 0 every screen matches, 1 a screen does not, 2 environment or argument
problem (no simulator binary, no expectations).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from functools import partial
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from snapshot import read_ppm, write_ppm  # noqa: E402  same-dir, already selftested

SIM_DIR = TOOLS.parent
EXE = SIM_DIR / "build" / "sim.exe"
EXPECT = SIM_DIR / "scenarios" / "screens.json"

PANEL = 360
WIDGET_CAP = 64
# Board-map home boots with hotspot 0 ("lcd") selected: board_map_select(0u) in
# board_map_page.c, and g_board_map_hotspots[0].hit is {131,10,229,71} (orange
# LCD block). The blink check diffs two frames of that default selection and only
# tolerates changes inside this box (expanded by --pad). pad=12 covers the S4
# glow halo (10 px) plus the stroke, so a leak past the halo is still caught as
# "outside".
BLINK_BBOX_DEFAULT = (131, 10, 229, 71)
BLINK_PAD_DEFAULT = 12
BLINK_FRAMES_DEFAULT = (20, 40)
WIDGET = re.compile(r'^TREE (\d+) (\w+) (-?\d+) (-?\d+) (-?\d+) (-?\d+) ([-dhc]+) '
                    r'"(.*)"$')
LAYER = re.compile(r"^TREE-LAYER (\S+)$")
STATS = re.compile(r"\binput=(\d+)")
SCREEN = re.compile(r"^TREE-SCREEN (\S+)$")


def parse_dump(text: str) -> dict:
    """Screen, layer, widgets and completeness from --dump-tree output.

    Widgets are dicts with their state flags: d = disabled, h = hidden, c = clickable.
    A disabled widget ignoring a tap is not a delivery failure, and a dump that cannot
    say so invites exactly that wrong conclusion.
    """
    screen = None
    layer = "screen"
    widgets = []
    finished = False
    delivered = None
    for line in text.splitlines():
        match = SCREEN.match(line)
        if match:
            screen = match.group(1)
            continue
        match = LAYER.match(line)
        if match:
            layer = match.group(1)
            continue
        if line.strip() == "TREE-END":
            finished = True
            continue
        match = STATS.search(line)
        if match:
            delivered = int(match.group(1))
            continue
        match = WIDGET.match(line)
        if not match:
            continue
        depth, klass, x, y, w, h, flags, label = match.groups()
        if int(depth) == 0:
            continue                      # the layer root itself, not its content
        stack = [index for index, seen in enumerate(widgets)
                 if seen["depth"] < int(depth) and seen["layer"] == layer]
        widgets.append({"depth": int(depth), "class": klass, "x": int(x), "y": int(y),
                        "w": int(w), "h": int(h), "text": label, "layer": layer,
                        "disabled": "d" in flags, "hidden": "h" in flags,
                        "clickable": "c" in flags,
                        "parent": stack[-1] if stack else None})
    return {"screen": screen, "widgets": widgets, "finished": finished,
            "input": delivered}


#: Expectation names that are not a --screen: "menu" runs the product's setup_ui()
#: entry, which is what a multi-app build boots into. Board-map cases use the same
#: boot path with different taps, so their names share one prefix.
NOT_A_SCREEN = ("menu",)
PRODUCT_ENTRY_PREFIX = "board_map_"


def run_dump(name: str, exe: Path = EXE, tap: dict | None = None,
             snapshot: Path | None = None,
             slide: dict | None = None,
             pwrkey: str | None = None,
             tap_first: bool = False) -> tuple[int, str]:
    """(exit code, output) for one screen dump, optionally after tap, swipe or key."""
    argv = [str(exe), "--scene", "app",
            "--frames", "40" if tap or slide or pwrkey else "20"]
    if name not in NOT_A_SCREEN and not name.startswith(PRODUCT_ENTRY_PREFIX):
        argv += ["--screen", name]
    argv += ["--headless", "--stats", "--dump-tree"]
    if snapshot is not None:
        argv += ["--snapshot", str(snapshot), "--snapshot-full"]
    if tap:
        argv += ["--tap", f"{tap['x']},{tap['y']}"]
    if tap_first:
        argv += ["--tap-first"]
    if slide:
        start, end = slide["from"], slide["to"]
        argv += ["--slide", f"{start[0]},{start[1]},{end[0]},{end[1]}"]
    if pwrkey:
        argv += ["--pwrkey", pwrkey]
    try:
        # The tree carries the product's own label text, which is not ASCII. Decoding
        # with the locale codec (GBK here) raised before any label could be matched, and
        # the empty output then failed every check for the menu.
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120,
                              encoding="utf-8", errors="replace")
    except OSError as error:
        return 126, str(error)
    except subprocess.TimeoutExpired:
        return 124, ""
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def check_one(name: str, expect: dict, dump: dict) -> list[str]:
    """Problems for one screen, given its expectation and its parsed dump."""
    problems = []
    wanted = expect.get("screen", name)
    if dump["screen"] is None:
        return [f"no TREE-SCREEN line: the dump did not run"]
    if dump["screen"] != wanted:
        problems.append(f"active screen is {dump['screen']!r}, expected {wanted!r}")
    if not dump["finished"]:
        problems.append("the dump never reached TREE-END, so it is truncated")

    widgets = dump["widgets"]
    minimum = expect.get("widgets_min", 0)
    if len(widgets) < minimum:
        problems.append(f"{len(widgets)} widget(s), expected at least {minimum}")
    if len(widgets) > WIDGET_CAP:
        problems.append(f"{len(widgets)} widgets, above the {WIDGET_CAP} cap")

    texts = [widget["text"] for widget in widgets]
    for label in expect.get("labels", []):
        if not any(label == text for text in texts):
            problems.append(f"no widget says {label!r}; labels are {texts}")

    for widget in widgets:
        right, bottom = widget["x"] + widget["w"], widget["y"] + widget["h"]
        if widget["x"] < 0 or widget["y"] < 0 or right > PANEL or bottom > PANEL:
            problems.append(
                f"{widget['class']} at ({widget['x']},{widget['y']}) "
                f"{widget['w']}x{widget['h']} leaves the {PANEL} panel")

    # Disabled state, named by the label inside the widget: the baji page's Unbind
    # button is disabled while no device is bound, which the tap check depends on.
    for label in expect.get("disabled_labels", []):
        holders = [index for index, widget in enumerate(widgets)
                   if widget["text"] == label]
        if not holders:
            problems.append(f"no widget holds the label {label!r}")
            continue
        for holder in holders:
            chain = []
            cursor = widgets[holder]["parent"]
            while cursor is not None:
                chain.append(widgets[cursor])
                cursor = widgets[cursor]["parent"]
            if not any(widget["disabled"] for widget in chain):
                problems.append(f"{label!r} is on an enabled widget, expected disabled")
    for label in expect.get("enabled_labels", []):
        owners = [widget for widget in widgets if widget["text"] == label]
        if owners and all(owner["disabled"] for owner in owners):
            problems.append(f"{label!r} is on a disabled widget, expected enabled")
    return problems


def interruptible(dump: dict) -> list[str]:
    """Labels that a tap could reach: on an enabled, clickable widget or inside one."""
    reachable = []
    for index, widget in enumerate(dump["widgets"]):
        if not widget["text"]:
            continue
        cursor, ok = index, False
        while cursor is not None:
            node = dump["widgets"][cursor]
            if node["clickable"] and not node["disabled"]:
                ok = True
            cursor = node["parent"]
        if ok:
            reachable.append(widget["text"])
    return reachable


def check_slide(name: str, expect: dict, run=run_dump) -> list[str]:
    """Swipe the menu and require the next poster to be the active one.

    The menu's drawer carries the active poster's name, so the assertion is a label:
    after one leftward swipe it says the second app, not the first. This is the only
    state-changing interaction the app scene has - the baji Unbind button is disabled
    by design - so without it the app half of the closed loop had no input path that
    proves anything.

    The label is read from the swiped dump, not compared with the unswiped tree: the
    menu keeps the same screen id and re-labels the drawer, so a tree diff would be
    noise while the name is the fact worth pinning.
    """
    slide = expect.get("slide")
    if not slide:
        return []
    code, output = run(name, slide=slide)
    if code != 0:
        return [f"the swipe run exited {code}"]
    swiped = parse_dump(output)
    problems = []
    if not swiped["finished"]:
        problems.append("the swipe run's dump is truncated")
    if swiped["input"] is not None and swiped["input"] < 2:
        problems.append(f"the swipe was not delivered (input={swiped['input']})")
    labels = [widget["text"] for widget in swiped["widgets"]]
    wanted = slide.get("expect_label")
    if wanted and wanted not in labels:
        problems.append(f"after the swipe no widget says {wanted!r}; labels are {labels}")
    return problems


def check_back(name: str, expect: dict, run=run_dump) -> list[str]:
    """Tap into a page, swipe up, and require the home screen back.

    Only map builds carry the back binding: the same input in a drawer build
    opens the drawer instead. The case states its own home screen and labels so
    a page that simply stayed on screen fails the check.
    """
    back = expect.get("back")
    if not back:
        return []
    code, output = run(name, tap=back.get("tap"), slide=back.get("slide"),
                       tap_first=True)
    if code != 0:
        return [f"the tap-then-swipe run exited {code}"]
    dump = parse_dump(output)
    problems = []
    if not dump["finished"]:
        problems.append("the tap-then-swipe dump is truncated")
    wants_home = expect.get("back_screen", expect.get("screen", name))
    if dump["screen"] != wants_home:
        problems.append(f"after the tap-then-swipe run the active screen is "
                        f"{dump['screen']!r}, expected {wants_home!r}")
    labels = [widget["text"] for widget in dump["widgets"]]
    for label in expect.get("back_labels", []):
        if label not in labels:
            problems.append(f"after swipe up no widget says {label!r}; labels are {labels}")
    return problems


def check_tap(name: str, expect: dict, plain: dict, run=run_dump) -> list[str]:
    """Tap where the expectation says and compare the tree with the untapped one.

    A tap on a disabled widget must change nothing - that is a real assertion about
    the product (the baji Unbind button is disabled while no device is bound), and it
    is also the negative case that proves the harness is not simply reporting success.
    """
    tap = expect.get("tap")
    if not tap:
        return []
    code, output = run(name, tap=tap)
    if code != 0:
        return [f"the tapping run exited {code}"]
    tapped = parse_dump(output)
    problems = []
    if not tapped["finished"]:
        problems.append("the tapping run's dump is truncated")
    # A tap that was never delivered changes nothing either, and looks identical. The
    # press and the release are two input events, so anything below two is a harness
    # problem rather than a product one.
    if tapped["input"] is not None and tapped["input"] < 2:
        problems.append(f"the tap was not delivered (input={tapped['input']}, "
                        f"expected press and release)")
    changed = (tapped["screen"] != plain["screen"]
               or _widgets_key(tapped) != _widgets_key(plain))
    expectation = tap.get("expect", "no-change")
    if expectation == "no-change" and changed:
        problems.append(f"tapping ({tap['x']},{tap['y']}) changed the tree, expected no "
                        f"change")
    elif expectation == "change" and not changed:
        problems.append(f"tapping ({tap['x']},{tap['y']}) changed nothing, expected a "
                        f"change")

    # Host entry stubs deliberately prove navigation, not backend behaviour. A
    # marker must accompany the tap; a tree change alone could be just selection.
    entry = tap.get("expect_entry")
    if entry and f"SIM-ENTRY {entry}" not in output.splitlines():
        problems.append(f"tap did not report SIM-ENTRY {entry}")
    expected_screen = tap.get("expect_screen")
    if expected_screen and tapped["screen"] != expected_screen:
        problems.append(f"tap reached {tapped['screen']!r}, expected {expected_screen!r}")
    tapped_labels = [widget["text"] for widget in tapped["widgets"]]
    for label in tap.get("expect_labels", []):
        if label not in tapped_labels:
            problems.append(f"after the tap no widget says {label!r}; "
                            f"labels are {tapped_labels}")
    return problems


def _widgets_key(dump: dict) -> list:
    return [(widget["class"], widget["x"], widget["y"], widget["text"],
             widget["disabled"]) for widget in dump["widgets"]]


def load_expectations(path: Path = EXPECT) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["screens"]


def _argv_value(argv: list[str], name: str, default: str) -> str:
    if name in argv:
        index = argv.index(name)
        if index + 1 < len(argv):
            return argv[index + 1]
    return default


def bbox_diff(reference: tuple, candidate: tuple, bbox: tuple, pad: int) -> dict:
    """Split a frame diff into pixels inside vs. outside an expanded bbox.

    reference/candidate are (w, h, body) tuples from read_ppm(). bbox is the
    inclusive LVGL area (x1, y1, x2, y2) of the selected member; pad expands it.
    The split is the dirty-area contract: the blink must only touch the selected
    hotspot, so every changed pixel outside the box is a regression worth failing
    on, while pixels inside are the proof that the blink is alive at all.
    """
    rw, rh, rb = reference
    cw, ch, cb = candidate
    if (rw, rh) != (cw, ch):
        return {"reason": "size", "inside": 0, "outside": 0,
                "worst_inside": 0, "worst_outside": 0, "equal": False}
    x1, y1, x2, y2 = bbox
    ix1 = max(0, x1 - pad)
    iy1 = max(0, y1 - pad)
    ix2 = min(rw - 1, x2 + pad)
    iy2 = min(rh - 1, y2 + pad)
    inside = outside = 0
    worst_in = worst_out = 0
    for y in range(rh):
        row = y * rw * 3
        in_row = iy1 <= y <= iy2
        for x in range(rw):
            off = row + x * 3
            delta = max(abs(rb[off] - cb[off]),
                        abs(rb[off + 1] - cb[off + 1]),
                        abs(rb[off + 2] - cb[off + 2]))
            if delta == 0:
                continue
            if in_row and ix1 <= x <= ix2:
                inside += 1
                if delta > worst_in:
                    worst_in = delta
            else:
                outside += 1
                if delta > worst_out:
                    worst_out = delta
    return {"reason": None, "inside": inside, "outside": outside,
            "worst_inside": worst_in, "worst_outside": worst_out,
            "equal": inside == 0 and outside == 0}


def _render_home_frame(exe: Path, frames: int, out_path: Path) -> tuple[int, str]:
    """Render one board-map home frame (default lcd selection) to a PPM.

    No --screen: board-map cases boot the product's own home surface, which calls
    board_map_select(0u) on create. --frames picks where in the 1200 ms breath the
    snapshot lands: 20 is the dim half, 40 the bright half, so the two differ only
    because the blink timer ran between them.
    """
    argv = [str(exe), "--scene", "app", "--frames", str(frames),
            "--headless", "--stats", "--snapshot", str(out_path), "--snapshot-full"]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120,
                              encoding="utf-8", errors="replace")
    except OSError as error:
        return 126, str(error)
    except subprocess.TimeoutExpired:
        return 124, ""
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _parse_blink_args(argv: list[str]) -> tuple:
    """(frames, bbox, pad, static) from the blink flags, or (None, error)."""
    raw = _argv_value(argv, "--blink-frames",
                      "%d,%d" % BLINK_FRAMES_DEFAULT)
    try:
        frames = tuple(int(part) for part in raw.split(","))
        if len(frames) != 2 or frames[0] == frames[1]:
            raise ValueError
    except ValueError:
        return None, f"--blink-frames needs two different integers, got {raw!r}"
    raw = _argv_value(argv, "--bbox", "%d,%d,%d,%d" % BLINK_BBOX_DEFAULT)
    try:
        bbox = tuple(int(part) for part in raw.split(","))
        if len(bbox) != 4:
            raise ValueError
    except ValueError:
        return None, f"--bbox needs x1,y1,x2,y2, got {raw!r}"
    raw = _argv_value(argv, "--pad", str(BLINK_PAD_DEFAULT))
    try:
        pad = int(raw)
        if pad < 0:
            raise ValueError
    except ValueError:
        return None, f"--pad needs a non-negative integer, got {raw!r}"
    return (frames, bbox, pad, "--static" in argv), None


def blink_check(exe: Path, frames: tuple, bbox: tuple, pad: int, static: bool) -> int:
    """Render two home frames and diff them by bbox.

    Default: the selected box must change (inside > 0) and nothing else may
    (outside == 0) -- G1 + G2 of the blink plan. With --static (a
    BOARD_MAP_MOTION=0 build) the whole frame must be identical (G4).
    """
    with tempfile.TemporaryDirectory(prefix="bm-blink-") as tmp:
        root = Path(tmp)
        a_path = root / f"f{frames[0]}.ppm"
        b_path = root / f"f{frames[1]}.ppm"
        for label, count, path in (("A", frames[0], a_path), ("B", frames[1], b_path)):
            code, output = _render_home_frame(exe, count, path)
            if code != 0:
                print(f"[screens] blink frame {label} (--frames {count}) exited {code}",
                      file=sys.stderr)
                if output.strip():
                    print(output.rstrip(), file=sys.stderr)
                return 2
            if not path.is_file():
                print(f"[screens] blink frame {label} wrote no snapshot",
                      file=sys.stderr)
                return 2
        try:
            a = read_ppm(a_path)
            b = read_ppm(b_path)
        except ValueError as error:
            print(f"[screens] {error}", file=sys.stderr)
            return 2
    result = bbox_diff(a, b, bbox, pad)
    x1, y1, x2, y2 = bbox
    print(f"[screens] blink diff frames {frames[0]} vs {frames[1]}: "
          f"bbox ({x1},{y1})-({x2},{y2}) pad={pad} "
          f"inside={result['inside']} (worst {result['worst_inside']}) "
          f"outside={result['outside']} (worst {result['worst_outside']})")
    if result.get("reason") == "size":
        print("[screens] blink: frame sizes differ", file=sys.stderr)
        return 1
    if static:
        if result["equal"]:
            print("[screens] blink static: whole frame identical (G4)")
            return 0
        print("[screens] blink static FAILED: motion is not fully off "
              f"(inside={result['inside']} outside={result['outside']})",
              file=sys.stderr)
        return 1
    if result["outside"] != 0:
        print(f"[screens] blink FAILED: {result['outside']} pixel(s) changed "
              f"outside the selected box (dirty area leaked)", file=sys.stderr)
        return 1
    if result["inside"] == 0:
        print("[screens] blink FAILED: no change inside the selected box "
              "(the blink is not running)", file=sys.stderr)
        return 1
    print("[screens] blink ok: motion confined to the selected box "
          "(G1 inside>0, G2 outside==0)")
    return 0


def blink_diff_files(a_path: Path, b_path: Path, bbox: tuple, pad: int,
                     static: bool) -> int:
    """Diff two existing PPMs by bbox -- the cross-build isolation workflow.

    Builds two motion levels, grabs the same frame from each, and the only
    allowed difference is inside the selected box (the gated feature). Outside
    must stay zero; with --static even inside must be zero.
    """
    try:
        a = read_ppm(a_path)
        b = read_ppm(b_path)
    except ValueError as error:
        print(f"[screens] {error}", file=sys.stderr)
        return 2
    result = bbox_diff(a, b, bbox, pad)
    x1, y1, x2, y2 = bbox
    print(f"[screens] blink-diff {a_path.name} vs {b_path.name}: "
          f"bbox ({x1},{y1})-({x2},{y2}) pad={pad} "
          f"inside={result['inside']} (worst {result['worst_inside']}) "
          f"outside={result['outside']} (worst {result['worst_outside']})")
    if result.get("reason") == "size":
        print("[screens] blink-diff: frame sizes differ", file=sys.stderr)
        return 1
    if result["outside"] != 0:
        print(f"[screens] blink-diff: {result['outside']} pixel(s) outside the box",
              file=sys.stderr)
        return 1
    if static and result["inside"] != 0:
        print("[screens] blink-diff: --static but the box changed", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    if "--help" in argv or "-h" in argv:
        print("usage: python sim/tools/screens.py [--check] [--list] [--selftest] [--save DIR]")
        print("                           [--feature board_map]")
        print("  --check     every screen matches the selected scenario; exit 1 otherwise")
        print("  --list      per screen: active name, widget count, label texts")
        print("  --selftest  the parser and the verdicts, on synthetic dumps")
        print("  --save DIR  also write <screen>.ppm for every screen, from the same render")
        print("  --feature board_map  use build-demo/sim-board_map.exe and board_map.json")
        print("  --blink-check       render two home frames; assert the blink only changes")
        print("                      the selected hotspot (inside>0, outside==0)")
        print("  --blink-diff A B    diff two existing PPMs by the selected-box bbox")
        print("  --blink-frames A,B  frame counts for --blink-check (default 20,40)")
        print("  --bbox X1,Y1,X2,Y2  selected member box (default lcd 130,14,230,80)")
        print("  --pad N             expand the bbox by N px (default 12, covers S4 glow)")
        print("  --static            assert the whole frame is identical (motion=0 build)")
        print(f"  binary:     {EXE}")
        print(f"  expectations: {EXPECT}")
        return 0
    if "--selftest" in argv:
        return selftest()

    parsed, err = _parse_blink_args(argv)
    if err:
        print(f"[screens] {err}", file=sys.stderr)
        return 2
    frames, bbox, pad, static = parsed

    # --blink-diff compares two PPMs the developer already rendered (the
    # cross-build isolation workflow); it needs no simulator, so handle it
    # before the executable is resolved.
    if "--blink-diff" in argv:
        index = argv.index("--blink-diff")
        if index + 2 >= len(argv):
            print("[screens] --blink-diff needs two PPM paths", file=sys.stderr)
            return 2
        return blink_diff_files(Path(argv[index + 1]), Path(argv[index + 2]),
                                bbox, pad, static)

    exe = EXE
    expect_path = EXPECT
    if "--feature" in argv:
        index = argv.index("--feature")
        if index + 1 >= len(argv) or argv[index + 1] != "board_map":
            print("[screens] --feature currently accepts board_map", file=sys.stderr)
            return 2
        exe = SIM_DIR / "build-demo" / "sim-board_map.exe"
        expect_path = SIM_DIR / "scenarios" / "board_map.json"
    if not exe.is_file():
        print(f"[screens] no simulator at {exe}; build it first", file=sys.stderr)
        return 2
    if "--blink-check" in argv:
        return blink_check(exe, frames, bbox, pad, static)
    if not expect_path.is_file():
        print(f"[screens] no expectations at {expect_path}", file=sys.stderr)
        return 2

    save_dir = None
    if "--save" in argv:
        index = argv.index("--save")
        if index + 1 >= len(argv):
            print("[screens] --save needs a directory", file=sys.stderr)
            return 2
        save_dir = Path(argv[index + 1])
        save_dir.mkdir(parents=True, exist_ok=True)

    expectations = load_expectations(expect_path)
    run = partial(run_dump, exe=exe)
    rows = []
    saved = []
    for name, expect in expectations.items():
        frame = None if save_dir is None else save_dir / f"{name}.ppm"
        code, output = run(name, snapshot=frame, pwrkey=expect.get("pwrkey"))
        dump = parse_dump(output)
        problems = ([f"the simulator exited {code}"] if code != 0 else []) + \
            check_one(name, expect, dump) + check_tap(name, expect, dump, run=run) + \
            check_slide(name, expect, run=run) + check_back(name, expect, run=run)
        rows.append((name, dump, problems))
        if frame is not None and frame.is_file():
            saved.append(frame)

    if "--list" in argv:
        for name, dump, problems in rows:
            texts = [widget["text"] for widget in dump["widgets"] if widget["text"]]
            flags = [f"{widget['text'] or widget['class']}"
                     f"({'disabled' if widget['disabled'] else 'enabled'})"
                     for widget in dump["widgets"] if widget["class"] != "img"]
            reachable = interruptible(dump)
            print(f"{name:12} {str(dump['screen']):12} {len(dump['widgets']):>3} widget(s)"
                  f"  {flags if flags else ''}  {texts if texts else ''}"
                  f"  reachable={reachable}")
            for problem in problems:
                print(f"    ! {problem}")

    if saved:
        print(f"[screens] wrote {len(saved)} frame(s) in {save_dir}")
    if "--check" not in argv:
        return 0
    failures = [(name, problems) for name, _dump, problems in rows if problems]
    if failures:
        for name, problems in failures:
            for problem in problems:
                print(f"[screens] {name}: {problem}", file=sys.stderr)
        return 1
    total = sum(len(dump["widgets"]) for _name, dump, _problems in rows)
    # "N screen(s) match" reads like every screen was verified. Four of them build no
    # widgets at all on the host - their content needs the sensor, the keyboard, the
    # GNSS or the track list - so their pixel baseline is the backdrop and this check is
    # page identity only. Say so instead of letting the total hide it.
    bare = [name for name, dump, _problems in rows if not dump["widgets"]]
    for name in bare:
        print(f"[screens] note  {name}: builds no widgets on the host; the expectation "
              f"allows it, so this check is page identity and the baseline is the backdrop")
    built = len(rows) - len(bare)
    print(f"[screens] {len(rows)} screen(s) match ({built} with widgets), {total} "
          f"widget(s) seen, all inside the {PANEL} panel")
    return 0


def selftest() -> int:
    dump = ("TREE-SCREEN baji\n"
            "TREE 0 obj 0 0 360 360 c \"\"\n"
            "TREE 1 btn 136 24 88 38 dc \"\"\n"
            "TREE 2 label 1 1 55 16 - \"Unbind\"\n"
            "TREE-LAYER top\n"
            "TREE 0 obj 0 0 360 360 - \"\"\n"
            "TREE-END\n")
    parsed = parse_dump(dump)
    assert parsed["screen"] == "baji", parsed
    assert len(parsed["widgets"]) == 2, parsed
    assert parsed["widgets"][1]["text"] == "Unbind", parsed
    assert parsed["widgets"][1]["parent"] == 0, parsed
    assert parsed["finished"] is True, parsed
    assert parsed["widgets"][0]["disabled"] is True, parsed
    assert interruptible(parsed) == [], interruptible(parsed)

    expect = {"screen": "baji", "widgets_min": 2, "labels": ["Unbind"],
              "disabled_labels": ["Unbind"]}
    assert check_one("baji", expect, parsed) == [], check_one("baji", expect, parsed)

    # Enabled: the same tree without the disabled flag must fail the expectation, which
    # is how "the button became clickable" would be noticed.
    enabled = parse_dump(dump.replace("88 38 dc", "88 38 -c"))
    assert any("expected disabled" in problem
               for problem in check_one("baji", expect, enabled)), enabled
    assert interruptible(enabled) == ["Unbind"], interruptible(enabled)

    # A silent fallback to another page is the failure this exists for.
    wrong = parse_dump(dump.replace("TREE-SCREEN baji", "TREE-SCREEN time"))
    assert any("active screen" in problem for problem in check_one("baji", expect, wrong))

    # A label that changed: the button is still there, the text is not.
    renamed = parse_dump(dump.replace("Unbind", "Bind"))
    assert any("no widget says" in problem
               for problem in check_one("baji", expect, renamed))

    # Content off the panel: x + w = 380 on a 360 panel.
    spilled = parse_dump(dump.replace("136 24 88 38", "300 24 80 38"))
    assert any("leaves the 360 panel" in problem
               for problem in check_one("baji", expect, spilled)), spilled

    # Truncated dump: no TREE-END means the walk stopped early.
    cut = parse_dump(dump.replace("TREE-END\n", ""))
    assert any("truncated" in problem for problem in check_one("baji", expect, cut))

    # The tap check: a disabled target must not change the tree, and a check that claims
    # otherwise has to notice. The runner is injected, so this stays a unit test.
    # The fixtures carry an --stats line because delivery (input=2, press and release) is
    # part of the assertion: a tap that never arrived changes nothing either.
    stats = "frames=20 flushes=0 timers=320 input=2 lcd_writes=7 elapsed_ms=2\n"
    with_stats = dump + stats
    parsed = parse_dump(with_stats)
    tap = {"x": 180, "y": 43, "expect": "no-change"}
    same = lambda name, tap=None: (0, with_stats)      # noqa: E731
    assert check_tap("baji", {"tap": tap}, parsed, run=same) == [], \
        check_tap("baji", {"tap": tap}, parsed, run=same)
    # input=0 in the tapping run means the tap never reached the product.
    not_delivered = with_stats.replace("input=2", "input=0")
    assert any("not delivered" in problem
               for problem in check_tap("baji", {"tap": tap}, parsed,
                                        run=lambda name, tap=None: (0, not_delivered)))
    other = dump.replace('"Unbind"', '"Bind"')
    moved = lambda name, tap=None: (0, other)          # noqa: E731
    assert any("changed the tree" in problem
               for problem in check_tap("baji", {"tap": tap}, parsed, run=moved))
    want = {"x": 180, "y": 43, "expect": "change"}
    assert any("changed nothing" in problem
               for problem in check_tap("baji", {"tap": want}, parsed, run=same))

    # A selection/tree change is not enough for a hosted entry link: the marker
    # must be present, and a missing marker has to fail even when the tap is delivered.
    entry = {"x": 180, "y": 40, "expect": "no-change", "expect_entry": "baji"}
    entered = lambda name, tap=None: (0, with_stats + "SIM-ENTRY baji\n")  # noqa: E731
    assert check_tap("board_map_baji", {"tap": entry}, parsed, run=entered) == []
    assert any("did not report SIM-ENTRY baji" in problem
               for problem in check_tap("board_map_baji", {"tap": entry}, parsed, run=same))

    # Text with a quote and a backslash survives the round trip.
    tricky = parse_dump('TREE-SCREEN x\nTREE 1 label 0 0 10 10 - "say \\"hi\\" \\\\ ok"\n'
                        'TREE-END\n')
    assert tricky["widgets"][0]["text"] == 'say \\"hi\\" \\\\ ok', tricky

    # A swipe must move the menu to the next poster, and a wrong label must fail.
    def swipe_run(label):
        def inner(name, **kwargs):
            assert kwargs.get("slide"), "check_slide must pass the swipe through"
            return 0, ('TREE-SCREEN time\nTREE 1 label 30 224 300 23 - "%s"\nTREE-END\n' % label)
        return inner

    slide = {"from": [300, 180], "to": [60, 180], "expect_label": "Photos"}
    assert check_slide("menu", {"slide": slide}, run=swipe_run("Photos")) == [], \
        check_slide("menu", {"slide": slide}, run=swipe_run("Photos"))
    assert any("no widget says" in problem
               for problem in check_slide("menu", {"slide": slide}, run=swipe_run("Watch")))
    assert check_slide("menu", {}, run=swipe_run("Watch")) == [], "no slide means no check"

    # The expectations file is real and covers the six panel screens plus the menu.
    loaded = load_expectations()
    assert set(loaded) == {"time", "baji", "attuition", "salary", "positioning", "mp3",
                           "menu"}, loaded
    assert loaded["menu"].get("slide"), "the menu expectation must carry the swipe"

    board = load_expectations(SIM_DIR / "scenarios" / "board_map.json")
    assert set(board) == {"board_map_home", "board_map_baji", "board_map_location",
                          "board_map_attitude", "board_map_attitude_back",
                          "board_map_attitude_down", "board_map_xiaozhi",
                          "board_map_pwrkey", "board_map_es8375_speaker",
                          "board_map_es8375_codec", "board_map_es8375_mic",
                          "board_map_ant_left", "board_map_ant_gnss",
                          "board_map_gnss_bottom", "board_map_lcd_below"}, board
    entries = {"board_map_baji": "baji", "board_map_location": "location",
               "board_map_xiaozhi": "xiaozhi"}
    for name, entry_id in entries.items():
        assert board[name]["tap"]["expect_entry"] == entry_id, name
    assert board["board_map_attitude"]["tap"]["expect_screen"] == "other"

    # check_back: the tap must run before the swipe, and a page that stays where
    # it was has to fail the "returns home" claim.
    back_text = ('TREE-SCREEN board_map\n'
                 'TREE 1 label 0 248 270 20 - "Tap to open Photos"\n'
                 'TREE-END\n')
    back_expect = {"back": {"tap": {"x": 300, "y": 200},
                            "slide": {"from": [180, 300], "to": [180, 60]}},
                   "screen": "board_map", "back_labels": ["Tap to open Photos"]}

    def back_run(name, **kwargs):
        assert kwargs.get("tap_first"), "check_back must ask for tap-first"
        return 0, back_text

    assert check_back("board_map_attitude_back", back_expect, run=back_run) == [], \
        check_back("board_map_attitude_back", back_expect, run=back_run)
    stuck_text = ('TREE-SCREEN other\n'
                  'TREE 1 label 0 0 10 10 - "X:0 Y:0 Z:0"\n'
                  'TREE-END\n')
    assert any("expected 'board_map'" in problem
               for problem in check_back("board_map_attitude_back", back_expect,
                                         run=lambda name, **kwargs: (0, stuck_text)))

    # --save: the frame comes from the same render as the tree, so --snapshot has to be on
    # the same argv, and each screen needs its own file name or five pictures vanish.
    captured = {}

    class Completed:
        returncode = 0
        stderr = ""
        stdout = "TREE-SCREEN time\nTREE-END\n"

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        return Completed()

    original = subprocess.run
    subprocess.run = fake_run
    try:
        run_dump("time", snapshot=Path("shots/time.ppm"))
    finally:
        subprocess.run = original
    argv = captured["argv"]
    assert "--dump-tree" in argv and "--snapshot" in argv, argv
    assert argv[argv.index("--snapshot") + 1] == str(Path("shots/time.ppm")), argv

    captured.clear()
    subprocess.run = fake_run
    try:
        run_dump("time")
    finally:
        subprocess.run = original
    assert "--snapshot" not in captured["argv"], captured["argv"]

    captured.clear()
    subprocess.run = fake_run
    try:
        run_dump("board_map_home")
    finally:
        subprocess.run = original
    assert "--screen" not in captured["argv"], "a board-map case must use the product boot path"

    names = [f"{name}.ppm" for name in loaded]
    assert len(names) == len(set(names)) == 7, names   # six screens + the menu

    # --blink-check's bbox split is the dirty-area gate: a change inside the
    # selected box is allowed (it is the blink), a change outside is a leak.
    with tempfile.TemporaryDirectory(prefix="screens-blink-") as temporary:
        broot = Path(temporary)
        write_ppm(broot / "base.ppm", 6, 4, bytes([0, 0, 0] * 24))
        base = read_ppm(broot / "base.ppm")
        changed = bytearray(base[2])
        changed[((1 * 6) + 3) * 3] = 200   # inside box (2,1)-(4,2) at (3,1)
        changed[0] = 100                    # outside at (0,0)
        write_ppm(broot / "two.ppm", 6, 4, bytes(changed))
        two = read_ppm(broot / "two.ppm")
        split = bbox_diff(base, two, (2, 1, 4, 2), 0)
        assert split["inside"] == 1 and split["outside"] == 1, split
        assert split["worst_inside"] == 200 and split["worst_outside"] == 100, split
        # pad=1 grows the box to (1,0)-(5,3); (0,0) stays outside because x<1.
        padded = bbox_diff(base, two, (2, 1, 4, 2), 1)
        assert padded["inside"] == 1 and padded["outside"] == 1, padded
        identical = bbox_diff(base, base, (2, 1, 4, 2), 0)
        assert identical["equal"] is True and identical["inside"] == 0, identical

    ok, err = _parse_blink_args(["--blink-frames", "20,40", "--pad", "12"])
    assert err is None and ok[0] == (20, 40) and ok[2] == 12, (ok, err)
    ok, err = _parse_blink_args(["--bbox", "1,2,3,4", "--static"])
    assert err is None and ok[1] == (1, 2, 3, 4) and ok[3] is True, (ok, err)
    assert _parse_blink_args(["--blink-frames", "20"])[1] is not None
    assert _parse_blink_args([])[0][0] == BLINK_FRAMES_DEFAULT
    print("[screens] selftest ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
