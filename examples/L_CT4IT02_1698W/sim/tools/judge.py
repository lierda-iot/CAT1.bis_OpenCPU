#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turn a folder of frames into a verdict an agent can act on, without eyes.

Why this exists
    The agent that runs this loop may or may not be able to look at an image
    (this session's model cannot). "Does the page look right" therefore has to be
    answered by numbers that anyone can recompute from the artifacts, and the
    picture stays as evidence for a human or a vision-capable model later.

What it measures
    From <demo>/artifacts/sim/<state>.ppm (P6, read with the standard library):
      colours          how many distinct RGB values
      corner_rgb       the colour of the four corner blocks; differs from the
                       background only if the page masks the round panel
      content_pct      share of the disc covered by non-background pixels
      outside_nonmask  pixels outside the disc that are not the corner colour
                       (a page painting past the round edge)
      best_contrast    best WCAG contrast of a colour that covers >= 30 px
      dominant_rgb     the largest non-background colour (a track, a panel)
    From <state>.tree.txt (the object tree):
      label boxes, composed through their parents, checked against the circle.

Rules (each one has a threshold and a reason; a page may add its own)
    text_contrast_min   3.0   below this, body text is hard to read
    outside_disc_max    0     the panel is round; content outside it is clipped
    label_inside_disc   -     every label must fit inside the chord at its row
    track_contrast_min  -     declared per page in page_shots.json / report.json
    corner_mask         warn  pages disagree about masking; report, do not fail

Usage
    python sim/tools/judge.py --all
    python sim/tools/judge.py --page pomodoro --image-capable no
    python sim/tools/judge.py --all --json
    python sim/tools/judge.py --selftest        # no artifacts needed

Exit codes: 0 every rule passed (warnings allowed); 1 a rule failed; 2 no artifacts found.
"""
import argparse
import datetime
import hashlib
import json
import math
import re
import sys
import tempfile
import uuid
from pathlib import Path

from page_artifacts import page_dir, pages_with_artifacts

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT.parents[1]
DEMO_SRC = PROJECT / "demo" / "src"


def _page_sim_dir(page):
    """Artifacts selected through page_artifacts; demo_ names keep legacy tests."""
    if page.startswith("demo_"):
        return Path(DEMO_SRC) / page / "artifacts" / "sim"
    try:
        return page_dir(page)
    except SystemExit:
        return Path(DEMO_SRC) / ("demo_" + page) / "artifacts" / "sim"

CENTRE = 180
RADIUS = 180
TREE_RE = re.compile(r"^TREE (\d+) (\S+) (-?\d+) (-?\d+) (-?\d+) (-?\d+) (\S*) ?(.*)$")

TEXT_CONTRAST_MIN = 3.0
OUTSIDE_DISC_MAX = 0
MIN_COLOUR_PX = 30

# Two tolerances, on purpose. A metric that cries wolf gets ignored, and both of
# these quantities have a legitimate reason to be slightly non-zero:
#   - a rectangular child box on a round panel may poke a few pixels past the
#     circle's edge; below one 128-pixel band that is invisible and is a layout
#     smell, not a defect;
#   - a fixed-width label box can be wider than the glyphs it centres, so the box
#     may leave the chord by a few pixels while no ink does. 16 px is about one
#     character at 14 px.
OUTSIDE_DISC_WARN_PX = 128
LABEL_OVERFLOW_WARN_PX = 16


def severity(value: float, low: float, warn_limit: float) -> str:
    """ok / warn / fail for a value that must stay below `low`, warning to `warn_limit`."""
    if value <= low:
        return "ok"
    if value <= warn_limit:
        return "warn"
    return "fail"


# ---------------------------------------------------------------------------
# PPM + contrast
# ---------------------------------------------------------------------------

def read_ppm(path: Path) -> tuple[int, int, bytes]:
    """(width, height, RGB bytes). P6 only, which is what the simulator writes."""
    with open(path, "rb") as handle:
        magic = handle.readline().strip()
        dims = handle.readline().split()
        maxval = handle.readline().strip()
        if magic != b"P6":
            raise ValueError("%s: not a P6 PPM (%r)" % (path, magic))
        if maxval != b"255":
            raise ValueError("%s: maxval %r is not 255" % (path, maxval))
        width, height = int(dims[0]), int(dims[1])
        data = handle.read(width * height * 3)
        if len(data) != width * height * 3:
            raise ValueError("%s: short pixel payload" % (path,))
        return width, height, data


def luminance(rgb: tuple[int, int, int]) -> float:
    def channel(value: int) -> float:
        c = value / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def half_chord(y: int) -> float:
    """Horizontal half-width of the round panel at row y."""
    dy = abs(y - CENTRE)
    if dy >= RADIUS:
        return 0.0
    return math.sqrt(RADIUS * RADIUS - dy * dy)


# ---------------------------------------------------------------------------
# Frame metrics
# ---------------------------------------------------------------------------

def frame_metrics(path: Path) -> dict:
    width, height, data = read_ppm(path)
    counts: dict[tuple[int, int, int], int] = {}
    for i in range(0, len(data), 3):
        rgb = (data[i], data[i + 1], data[i + 2])
        counts[rgb] = counts.get(rgb, 0) + 1
    ordered = sorted(counts.items(), key=lambda kv: -kv[1])
    bg = ordered[0][0]

    def block(x0: int, y0: int, size: int = 8) -> tuple[int, int, int] | None:
        seen = set()
        for y in range(y0, y0 + size):
            for x in range(x0, x0 + size):
                offset = (y * width + x) * 3
                seen.add((data[offset], data[offset + 1], data[offset + 2]))
                if len(seen) > 1:
                    return None
        return next(iter(seen)) if seen else None

    corners = [block(0, 0), block(width - 8, 0), block(0, height - 8),
               block(width - 8, height - 8)]
    corner = corners[0] if corners[0] is not None and len(set(corners)) == 1 else None

    inside = outside = 0
    for y in range(height):
        dy = y - CENTRE
        span = half_chord(y)
        base = y * width * 3
        for x in range(width):
            offset = base + x * 3
            rgb = (data[offset], data[offset + 1], data[offset + 2])
            if rgb == bg or rgb == corner:
                continue
            if abs(x - CENTRE) <= span:
                inside += 1
            else:
                outside += 1

    disc_area = math.pi * RADIUS * RADIUS
    # The corner colour is the mask, not content: excluding it is what makes the
    # dominant-colour reading meaningful on a page that paints past the circle.
    interesting = [(rgb, n) for rgb, n in ordered if rgb != bg and rgb != corner]
    best = max(((contrast(rgb, bg), rgb, n) for rgb, n in interesting if n >= MIN_COLOUR_PX),
               default=(1.0, bg, 0))
    dominant = next(((rgb, n) for rgb, n in interesting if n >= disc_area * 0.005),
                    (bg, 0))
    return {
        "size": [width, height],
        "colours": len(counts),
        "bg": list(bg),
        "corner_rgb": list(corner) if corner else None,
        "corner_is_mask": corner is not None and corner != bg,
        "content_pct": round(100.0 * inside / disc_area, 2),
        "outside_nonmask": outside,
        "best_contrast": round(best[0], 2),
        "best_rgb": list(best[1]),
        "dominant_rgb": list(dominant[0]),
        "dominant_contrast": round(contrast(dominant[0], bg), 2),
        "dominant_px": dominant[1],
    }


# ---------------------------------------------------------------------------
# Object tree
# ---------------------------------------------------------------------------

def tree_boxes(text: str) -> list[dict]:
    """Absolute boxes, with children composed through their parents."""
    stack: dict[int, tuple[int, int]] = {}
    boxes = []
    for line in text.splitlines():
        match = TREE_RE.match(line)
        if not match:
            continue
        depth, cls = int(match.group(1)), match.group(2)
        x, y, w, h = (int(match.group(i)) for i in (3, 4, 5, 6))
        label = match.group(8).strip()
        if label.startswith('"') and label.endswith('"'):
            label = label[1:-1]
        parent = stack.get(depth - 1, (0, 0))
        ax, ay = parent[0] + x, parent[1] + y
        stack[depth] = (ax, ay)
        boxes.append({"class": cls, "x": ax, "y": ay, "w": w, "h": h, "text": label})
    return boxes


def labels_outside(boxes: list[dict]) -> list[dict]:
    """Labels whose box leaves the round panel at its narrowest row.

    `overflow` is how many pixels past the chord the worst edge is: a fixed-width
    label box can exceed the glyphs it centres, so a couple of pixels is not a
    visible defect and the rule grades it as a warning instead.
    """
    bad = []
    for box in boxes:
        if box["class"] != "label" or not box["text"]:
            continue
        rows = [box["y"], box["y"] + box["h"] - 1]
        if rows[0] <= CENTRE <= rows[1]:
            rows.append(CENTRE)
        span = min(half_chord(row) for row in rows)
        left, right = box["x"], box["x"] + box["w"] - 1
        overflow = max(CENTRE - span - left, right - (CENTRE + span), 0.0)
        if overflow > 0:
            bad.append({**box, "span": round(span, 1), "overflow": round(overflow, 1)})
    return bad


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

def judge_page(demo: str, page_rules: dict, capability: str) -> dict:
    page = demo[len("demo_"):] if demo.startswith("demo_") else demo
    sim_dir = page_dir(page)
    demo = sim_dir.parents[1].name
    frames = sorted(sim_dir.glob("*.ppm"))
    if not frames:
        return {"page": demo, "ok": None, "error": "no frames in %s" % sim_dir}

    items = []
    states = []
    for ppm in frames:
        tree_path = ppm.with_suffix(".tree.txt")
        metrics = frame_metrics(ppm)
        boxes = tree_boxes(tree_path.read_text(encoding="utf-8")) if tree_path.is_file() else []
        bad_labels = labels_outside(boxes)

        items.append({"state": ppm.stem, "rule": "text_contrast",
                      "threshold": TEXT_CONTRAST_MIN,
                      "measured": metrics["best_contrast"],
                      "status": "ok" if metrics["best_contrast"] >= TEXT_CONTRAST_MIN else "fail"})
        items.append({"state": ppm.stem, "rule": "outside_disc",
                      "threshold": OUTSIDE_DISC_MAX,
                      "measured": metrics["outside_nonmask"],
                      "status": severity(metrics["outside_nonmask"], OUTSIDE_DISC_MAX,
                                         OUTSIDE_DISC_WARN_PX),
                      "note": "warn up to %d px: a rectangular child box on a round panel"
                              % OUTSIDE_DISC_WARN_PX})
        worst = max((item["overflow"] for item in bad_labels), default=0.0)
        items.append({"state": ppm.stem, "rule": "label_inside_disc",
                      "threshold": 0, "measured": len(bad_labels),
                      "worst_overflow_px": worst,
                      "status": severity(worst, 0, LABEL_OVERFLOW_WARN_PX),
                      "note": "; ".join("%r by %s px" % (item["text"][:18], item["overflow"])
                                        for item in bad_labels)})
        if "track_contrast_min" in page_rules:
            limit = float(page_rules["track_contrast_min"])
            items.append({"state": ppm.stem, "rule": "track_contrast",
                          "threshold": limit,
                          "measured": metrics["dominant_contrast"],
                          "status": "ok" if metrics["dominant_contrast"] >= limit else "fail",
                          "note": "dominant non-background colour %s" % (metrics["dominant_rgb"],)})
        states.append({"state": ppm.stem, "metrics": metrics,
                       "bad_labels": [item["text"] for item in bad_labels],
                       "tree_objects": len(boxes)})

    masks = {state["metrics"]["corner_is_mask"] for state in states}
    items.append({"state": "*", "rule": "corner_mask",
                  "threshold": "consistent across pages",
                  "measured": [state["metrics"]["corner_rgb"] for state in states],
                  "status": "warn" if len(masks) > 1 else "ok",
                  "note": "corner colour differs from the background only when the "
                          "page masks the round panel"})

    failed = [item for item in items if item["status"] == "fail"]
    return {"page": demo, "capability": {"image": capability},
            "rules": page_rules, "states": states, "items": items,
            "ok": not failed, "failed": len(failed)}


# ---------------------------------------------------------------------------
# Self test
# ---------------------------------------------------------------------------

def _write_ppm(path: Path, width: int, height: int, pixel) -> None:
    with open(path, "wb") as handle:
        handle.write(b"P6\n%d %d\n255\n" % (width, height))
        payload = bytearray()
        for y in range(height):
            for x in range(width):
                payload.extend(pixel(x, y))
        handle.write(bytes(payload))


def selftest() -> int:
    checks = 0
    assert abs(contrast((0, 0, 0), (255, 255, 255)) - 21.0) < 0.01
    checks += 1
    assert abs(half_chord(CENTRE) - RADIUS) < 0.01
    assert half_chord(0) == 0.0
    checks += 2

    # A flat frame has one colour: no text contrast, and it must fail the rule.
    with tempfile.TemporaryDirectory() as tmp:
        flat = Path(tmp) / "flat.ppm"
        _write_ppm(flat, 360, 360, lambda x, y: b"\x00\x04\x08")
        metrics = frame_metrics(flat)
        assert metrics["colours"] == 1 and metrics["best_contrast"] == 1.0, metrics
        assert metrics["best_contrast"] < TEXT_CONTRAST_MIN
        checks += 3

        # A bright pixel block on the same background passes the contrast rule
        # and, because it sits inside the disc, breaks no containment rule.
        lit = Path(tmp) / "lit.ppm"
        _write_ppm(lit, 360, 360,
                   lambda x, y: b"\xff\xff\xff" if 170 <= x < 190 and 170 <= y < 190
                   else b"\x00\x04\x08")
        metrics = frame_metrics(lit)
        assert metrics["best_contrast"] > 20.0 and metrics["outside_nonmask"] == 0, metrics
        assert metrics["corner_is_mask"] is False
        checks += 3

    # Children are composed through their parents: 53+105, 6+81.
    boxes = tree_boxes('TREE 1 obj 105 81 150 26 c ""\nTREE 2 label 53 6 44 15 - "FOCUS"\n')
    assert boxes[-1]["x"] == 158 and boxes[-1]["y"] == 87 and boxes[-1]["text"] == "FOCUS"
    checks += 2

    # A label pushed into the corner is outside the chord and must be reported.
    far = tree_boxes('TREE 1 label 8 8 40 15 - "X"\n')
    assert labels_outside(far), far
    # The same label near the centre row is fine.
    near = tree_boxes('TREE 1 label 160 180 40 15 - "X"\n')
    assert not labels_outside(near), near
    checks += 2

    print("[judge] selftest: %d checks OK" % checks)
    return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def frame_identity(ppm: Path) -> dict:
    """The compared frame: its dimensions, a pixel digest and a short id."""
    width, height, data = read_ppm(ppm)
    digest = hashlib.sha256(data).hexdigest()
    return {"w": width, "h": height, "sha256": digest, "id": "frame:" + digest[:12],
            "frames": 1, "path": str(ppm.relative_to(ROOT)).replace("\\", "/")}


def build_judge_receipt(demo, verdict, argv, started_at=None, finished_at=None):
    """Execution record for one judge run (schema lsdk-execution-record/1)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    started_at = started_at or now
    finished_at = finished_at or started_at
    frames = sorted(_page_sim_dir(demo).glob("*.ppm"))
    if not frames:
        return None
    frame = frame_identity(frames[0])
    tools = str(ROOT / ".agents" / "tools" / "product")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import evidence as receipts                                   # noqa: PLC0415
    artifacts = []
    for ppm in frames:
        artifacts.append(receipts.artifact(ppm, ROOT, "capture"))
        tree = ppm.with_suffix(".tree.txt")
        if tree.is_file():
            artifacts.append(receipts.artifact(tree, ROOT, "tree"))
    ok = verdict.get("ok") is True
    record = {
        "schema": "lsdk-execution-record/1",
        "id": ("judge-" + demo + "-" + uuid.uuid4().hex)[:120],
        "executor": "judge.py",
        "run_id": "sim-judge-" + now.strftime("%Y%m%d"),
        "kind": "sim",
        "check": "judge-frame",
        "subject": "demo:" + demo,
        "acceptance_ids": [],
        "intent_sha256": hashlib.sha256(json.dumps(
            {"check": "judge-frame", "subject": "demo:" + demo, "argv": argv},
            ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "elapsed_s": max(0.0, (finished_at - started_at).total_seconds()),
        "status": "PASS" if ok else "FAIL",
        "exit_code": 0 if ok else 1,
        "argv": [str(item) for item in argv],
        "frame": frame,
        "artifacts": artifacts,
        "observation": {"failed": verdict.get("failed", 0), "states": len(verdict.get("states", []))},
    }
    return record


def write_judge_receipt(demo, verdict, argv, started_at=None):
    """Validate and write out/records/sim/<demo>/judge-receipt.json; never fatal."""
    try:
        tools = str(ROOT / ".agents" / "tools" / "product")
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import evidence as receipts                               # noqa: PLC0415
        record = build_judge_receipt(demo, verdict, argv, started_at)
        if record is None:
            return None
        record["argv"] = [receipts.scrub(item) for item in record["argv"]]
        target = ROOT / "out" / "records" / "sim" / demo / "judge-receipt.json"
        receipts.write_record(record, target, root=ROOT)
        return target
    except Exception as exc:                                      # noqa: BLE001
        print("[judge] no receipt written: %s" % exc, file=sys.stderr)
        return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Metric verdict for the page artifacts")
    parser.add_argument("--page", help="one page (its artifacts/sim directory)")
    parser.add_argument("--all", action="store_true", help="every page with artifacts")
    parser.add_argument("--image-capable", choices=("yes", "no", "unknown"), default="unknown",
                        help="whether the reading model accepts images (recorded, not used)")
    parser.add_argument("--json", action="store_true", help="print the verdict as JSON")
    parser.add_argument("--selftest", action="store_true", help="run checks that need no artifacts")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.page and not args.all:
        parser.error("one of --page/--all/--selftest is required")

    if args.all:
        pages = pages_with_artifacts()
    else:
        pages = [args.page]

    started_at = datetime.datetime.now(datetime.timezone.utc)
    verdicts = []
    for page in pages:
        try:
            sim_dir = page_dir(page)
        except SystemExit as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if not sim_dir.is_dir():
            continue
        report_path = sim_dir / "report.json"
        rules = {}
        if report_path.is_file():
            try:
                rules = json.loads(report_path.read_text(encoding="utf-8")).get("rules", {})
            except (OSError, json.JSONDecodeError):
                rules = {}
        verdict = judge_page(page, rules, args.image_capable)
        (sim_dir / "judge.json").write_text(
            json.dumps(verdict, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        if verdict.get("ok") is not None:
            write_judge_receipt(page, verdict, sys.argv, started_at)
        verdicts.append(verdict)

    if not verdicts:
        print("[judge] no artifacts found; run page_artifacts.py first", file=sys.stderr)
        return 2

    for verdict in verdicts:
        if verdict.get("error"):
            print("[judge] FAIL %-14s %s" % (verdict["page"], verdict["error"]))
            continue
        failed = verdict["failed"]
        print("[judge] %s %-14s states=%d rules=%d failed=%d"
              % ("ok  " if verdict["ok"] else "FAIL", verdict["page"],
                 len(verdict["states"]), len(verdict["items"]), failed))
        for item in verdict["items"]:
            if item["status"] != "ok":
                print("           %-5s %-18s %s=%s (threshold %s)"
                      % (item["status"], item["rule"], "measured",
                         item["measured"], item["threshold"]))

    summary = {"pages": len(verdicts),
               "failed_pages": [v["page"] for v in verdicts if v.get("ok") is False],
               "capability": {"image": args.image_capable}}
    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
    if summary["failed_pages"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
