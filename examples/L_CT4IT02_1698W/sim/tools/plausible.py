#!/usr/bin/env python3
"""Eight different screens, or the same one eight times?

baselines.py answers "did this frame change since yesterday". It cannot answer "was it
a picture of the right screen yesterday", and that is the failure that survives
forever: capture the mp3 baseline while the time page was showing, and every later
comparison agrees with it.

So this asks the questions a comparison cannot:

  1. every baseline is a P6 frame of the panel size, with exactly w*h*3 bytes
  2. every baseline is a picture of something: at least six distinct colours, and at
     least 5% of the disc differs from the corner colour (a flat fill is not a UI)
  3. no two baselines are the same picture, except the documented aliases below

The alias list is the interesting part. watch.ppm and app-time.ppm are byte-identical,
and sim_main.c says why: "the watch scene is the time screen, kept as an alias". An
identity that is explained is a fact; an identity nobody wrote down is a capture bug.

    python sim/tools/plausible.py --check     # exit 1 on any violated property
    python sim/tools/plausible.py --list      # per baseline: colours, disc coverage, pair
    python sim/tools/plausible.py --selftest  # the verdicts, on synthetic frames

What this deliberately does NOT check (measured 2026-11-28, all eight baselines): the
corners. Six of them are "full-bleed" - the page background is white and reaches every
corner, with 4 to 11 colours out there, because the product draws a full-square page and
the physical panel is round. The other two are disc-clipped but for ~380 pixels of dial
halo. Both are legitimate, so a shape rule would only encode today's screenshots.

Exit codes: 0 the baselines are distinct non-empty frames, 1 one is not, 2 environment.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
SNAP_DIR = TOOLS.parent / "snapshots"

PANEL = (360, 360)
MIN_COLOURS = 6  # the intentional six-band MP3 poster gradient is a real baseline
MIN_COVERAGE = 0.05
BACKGROUND = 8

# Baselines that are the same picture on purpose, with the reason in the source.
ALIASES = {
    frozenset({"watch.ppm", "app-time.ppm"}):
        "sim/src/sim_main.c:740 - 'the watch scene is the time screen, kept as an alias'",
}


def read_ppm(blob: bytes) -> tuple[int, int, bytes]:
    """(width, height, pixels) or ValueError if the file is not what it claims."""
    if not blob.startswith(b"P6"):
        raise ValueError("not a P6 PPM")
    fields: list[bytes] = []
    index = 2
    while len(fields) < 3:
        while index < len(blob) and blob[index:index + 1].isspace():
            index += 1
        if blob[index:index + 1] == b"#":
            while index < len(blob) and blob[index:index + 1] != b"\n":
                index += 1
            continue
        start = index
        while index < len(blob) and not blob[index:index + 1].isspace():
            index += 1
        fields.append(blob[start:index])
    index += 1                              # the single whitespace after maxval
    width, height, maxval = (int(value) for value in fields)
    if maxval != 255:
        raise ValueError(f"maxval is {maxval}, not 255")
    pixels = blob[index:]
    if len(pixels) != width * height * 3:
        raise ValueError(f"{len(pixels)} bytes for {width}x{height}x3")
    return width, height, pixels


def inspect(width: int, height: int, pixels: bytes,
            panel: tuple[int, int] = PANEL) -> dict:
    """Colours, disc coverage and problems for one frame."""
    problems: list[str] = []
    if (width, height) != panel:
        problems.append(f"frame is {width}x{height}, the panel is {panel[0]}x{panel[1]}")

    def pixel(x: int, y: int) -> tuple[int, int, int]:
        offset = (y * width + x) * 3
        return (pixels[offset], pixels[offset + 1], pixels[offset + 2])

    corner = pixel(0, 0)
    radius = min(width, height) / 2.0
    cx, cy = width / 2.0, height / 2.0
    disc = disc_lit = 0
    colours: set[bytes] = set()
    for y in range(height):
        row = y * width * 3
        for x in range(width):
            offset = row + x * 3
            triple = pixels[offset:offset + 3]
            colours.add(triple)
            dx, dy = x + 0.5 - cx, y + 0.5 - cy
            if dx * dx + dy * dy <= radius * radius:
                disc += 1
                if triple != bytes(corner):
                    disc_lit += 1

    coverage = disc_lit / disc if disc else 0.0
    if len(colours) < MIN_COLOURS:
        problems.append(f"{len(colours)} distinct colour(s), below {MIN_COLOURS}")
    if coverage < MIN_COVERAGE:
        problems.append(f"the disc is {coverage:.1%} unlike its corner, "
                        f"below {MIN_COVERAGE:.0%}")
    return {"width": width, "height": height, "colours": len(colours),
            "coverage": coverage, "problems": problems}


def duplicates(frames: dict[str, bytes]) -> list[tuple[str, str]]:
    """Baseline pairs with identical pixels, aliases removed."""
    by_hash: dict[str, list[str]] = {}
    for name, blob in frames.items():
        by_hash.setdefault(hashlib.sha256(blob).hexdigest(), []).append(name)
    pairs = []
    for names in by_hash.values():
        names = sorted(names)
        for index, first in enumerate(names):
            for second in names[index + 1:]:
                if frozenset({first, second}) in ALIASES:
                    continue
                pairs.append((first, second))
    return pairs


def audit(directory: Path = SNAP_DIR) -> dict:
    """Frames, per-frame results, and the duplicate pairs."""
    frames: dict[str, bytes] = {}
    results: list[tuple[str, dict | str]] = []
    for path in sorted(directory.glob("*.ppm")):
        blob = path.read_bytes()
        try:
            width, height, pixels = read_ppm(blob)
        except ValueError as error:
            results.append((path.name, str(error)))
            continue
        frames[path.name] = blob
        results.append((path.name, inspect(width, height, pixels)))
    return {"frames": frames, "results": results, "duplicates": duplicates(frames)}


def main(argv: list[str]) -> int:
    if "--help" in argv or "-h" in argv:
        print("usage: python sim/tools/plausible.py [--check] [--list] [--selftest]")
        print("  --check     the baselines are distinct, non-empty pictures of the panel;")
        print("              exit 1 otherwise")
        print("  --list      per baseline: distinct colours and how much of the disc is lit")
        print("  --selftest  the verdicts, on synthetic frames")
        print(f"  directory: {SNAP_DIR}")
        return 0
    if "--selftest" in argv:
        return selftest()
    report = audit()
    if not report["results"]:
        print(f"[plausible] no baseline in {SNAP_DIR}", file=sys.stderr)
        return 2
    if "--list" in argv:
        hashes = {name: hashlib.sha256(blob).hexdigest()[:12]
                  for name, blob in report["frames"].items()}
        for name, result in report["results"]:
            if isinstance(result, str):
                print(f"{name:20} unreadable: {result}")
                continue
            print(f"{name:20} {hashes.get(name, '?'):12} {result['colours']:>4} colours  "
                  f"{result['coverage']:6.1%} of the disc unlike its corner")
        for first, second in report["duplicates"]:
            print(f"duplicate: {first} == {second}")
        for names, why in ALIASES.items():
            first, second = sorted(names)
            if first in report["frames"] and second in report["frames"]:
                print(f"alias:     {first} == {second}  ({why})")
    if "--check" not in argv:
        return 0
    problems = []
    for name, result in report["results"]:
        if isinstance(result, str):
            problems.append(f"{name}: {result}")
            continue
        problems.extend(f"{name}: {problem}" for problem in result["problems"])
    for first, second in report["duplicates"]:
        problems.append(f"{first} and {second} are the same picture, and are not a "
                        f"documented alias")
    if problems:
        for problem in problems:
            print(f"[plausible] {problem}", file=sys.stderr)
        return 1
    aliases = sum(1 for pair in ALIASES if pair <= set(report["frames"]))
    print(f"[plausible] {len(report['results'])} baseline(s): "
          f"{len(report['results']) - aliases} distinct pictures, {aliases} documented "
          f"alias pair(s), none empty")
    return 0


def selftest() -> int:
    def frame(size: int, fill: tuple[int, int, int], empty: bool = False,
              stripe: bool = False, smooth: bool = True) -> tuple[int, int, bytes]:
        """A disc of `fill`; `smooth` varies it per column, as real UI text does."""
        body = bytearray()
        for y in range(size):
            for x in range(size):
                dx, dy = x + 0.5 - size / 2, y + 0.5 - size / 2
                inside = dx * dx + dy * dy <= (size / 2) ** 2
                if empty or not inside:
                    body.extend(bytes((0, 0, 0)))
                elif stripe and (x // 2) % 2:
                    body.extend(bytes((255, 255, 255)))
                elif smooth:
                    body.extend(bytes((fill[0], (fill[1] + 4 * x) % 256, fill[2])))
                else:
                    body.extend(bytes(fill))
        return size, size, bytes(body)

    small = (40, 40)
    good = inspect(*frame(40, (10, 180, 70)), panel=small)
    assert good["problems"] == [], good

    blank = inspect(*frame(40, (0, 0, 0), empty=True), panel=small)
    assert any("unlike its corner" in problem for problem in blank["problems"]), blank

    flat = inspect(*frame(40, (1, 2, 3), smooth=False), panel=small)
    assert any("distinct colour" in problem for problem in flat["problems"]), flat

    wrong = inspect(*frame(24, (10, 180, 70)), panel=small)
    assert any("panel" in problem for problem in wrong["problems"]), wrong

    # Distinctness: two different frames are fine, the same frame twice is not, and the
    # documented alias is exempt. This is the property the comparison check cannot have.
    a = frame(40, (10, 180, 70))[2]
    b = frame(40, (10, 180, 70), stripe=True)[2]
    assert duplicates({"a.ppm": a, "b.ppm": b}) == []
    assert duplicates({"a.ppm": a, "b.ppm": a}) == [("a.ppm", "b.ppm")]
    assert duplicates({"watch.ppm": a, "app-time.ppm": a}) == []
    assert duplicates({"app-time.ppm": a, "other.ppm": a}) == [("app-time.ppm", "other.ppm")]

    assert read_ppm(b"P6\n2 1\n255\n" + bytes(6))[0:2] == (2, 1)
    # Comments are legal in the header and must not be read as dimensions.
    assert read_ppm(b"P6\n# made by hand\n2 1\n255\n" + bytes(6))[0:2] == (2, 1)
    for broken in (b"P5\n2 1\n255\n" + bytes(2), b"P6\n2 1\n254\n" + bytes(6),
                   b"P6\n2 1\n255\n" + bytes(3)):
        try:
            read_ppm(broken)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted a broken frame: {broken[:12]!r}")
    print("[plausible] selftest ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
