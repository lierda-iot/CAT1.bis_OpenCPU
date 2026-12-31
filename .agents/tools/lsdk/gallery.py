#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Every real frame in the repo, on one page nobody has to install anything to read.

The frames were already here: nine app baselines, three demo reference frames and four
board captures. They were reachable only by knowing four directory names and opening a
PPM with a tool this machine does not have. That is the gap this closes - not "generate
more images", but "show the ones that exist, with the numbers that make them evidence".

Two outputs, and the difference matters:

  * `out/report/index.html` is a *report*. Generated, git-ignored, never gated as a
    deliverable. Images by relative path, no script, no CDN, no absolute URL, so it can
    be mailed or opened from a USB stick.
  * a *cover* is an image that may be published as "this is the product". It survives
    six rules (COVER_RULES), and `--check-covers` recomputes all six from the published
    file's own pixels, then compares those pixels with the frame the index says they
    came from. A cover that was edited by hand fails on pixels, not on the name.

Exit codes: 0 fine, 1 a cover or the report violates a rule, 2 bad arguments.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lsdk import ask as ask_mod          # noqa: E402 - after the sys.path fix
from lsdk import png as png_mod          # noqa: E402

ROOT = Path(__file__).resolve().parents[3]

REPORT_DIR = "out/report"
DEFAULT_COVERS = "out/report/covers"
COVERS_INDEX = "covers.json"

# The six rules. Each is a sentence a person can disagree with, and each is checked
# against decoded pixels rather than against a filename or a comment.
COVER_RULES = (
    ("size", "360x360 - the panel's native size; a scaled cover is a different picture"),
    ("bytes", "<= 64 KiB - flat UI plus text is normally under 8 KiB, so 64 is generous"),
    ("colours", ">= 8 distinct RGB - one colour means the wrong frame was captured"),
    ("thumbnail", "at 64x64 still >= 8 colours and < 95% one colour - 'recognisable small'"),
    ("alpha", "no alpha channel - the device has none, so alpha means it is not a frame"),
    ("trace", "traceable to a sidecar sha256 or a committed reference frame, and pixel-equal to it"),
)
MIN_COLOURS = 8
THUMBNAIL = 64
MAX_DOMINANT = 0.95
MAX_COVER_BYTES = 64 * 1024
COVER_SIZE = (360, 360)
MAX_REPORT_BYTES = 256 * 1024
# The report shows the frame at half size on the long side. Two baselines (app-time,
# watch) have 678 colours and re-encode to 75 KB each as lossless PNG, so twelve
# full-size frames plus the page blow the 256 KB budget. The report is an index, not a
# pixel proof - the full frames stay where they were, and covers keep their native size.
DISPLAY_SIZE = 180

GROUPS = (
    ("baselines", "应用基线", "app 场景的 9 张基线，每张有 sim_args 与 commit 旁证"),
    ("pages", "页面参考帧", "demo 页的参考帧，比较器哈希的就是它们"),
    ("board", "板上帧", "真机截图：180×180，只能看，不能当封面"),
)


def paint(rgb: bytes) -> str:
    """A short identity for a picture: the hash of its RGB buffer."""
    return hashlib.sha256(rgb).hexdigest()[:12]


def sidecar_of(ppm: Path) -> dict:
    """The `snapshots/*.json` next to a baseline, or {}."""
    path = ppm.with_suffix(".json")
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def collect(root: Path) -> list[dict]:
    """One entry per frame file, with the measurements the rules need."""
    items = []
    for kind, directory, suffix in (("baselines", ask_mod.SIM + "/snapshots", ".ppm"),
                                    ("pages", ask_mod.REFERENCE_DIR, ".ppm"),
                                    ("board", ask_mod.DEVICE_DIR, ".png")):
        folder = root / directory
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*" + suffix)):
            items.append(measure(root, path, kind))
    return items


def measure(root: Path, path: Path, kind: str, record: dict | None = None,
            ident: str | None = None) -> dict:
    """Decode one file and describe it. An unreadable frame keeps `error` and no pixels."""
    item = {
        "id": ident or path.stem, "kind": kind,
        "source": relative(root, path),
        "bytes": path.stat().st_size if path.is_file() else 0,
        "record": record if record is not None else {},
        "width": None, "height": None, "mode": "",
        "frame": None, "paint": "", "colours": 0, "dominant": 1.0,
        "thumbnail": {"width": 0, "height": 0, "colours": 0, "dominant": 1.0},
        "error": "",
    }
    try:
        if path.suffix.lower() == ".ppm":
            parsed = png_mod.read_ppm(path)
            if parsed is None:
                item["error"] = "not a readable P6 PPM"
                return item
            width, height, pixels = parsed
            item["frame"] = png_mod.frame_id_of_ppm(path)
            rgb = pixels
        else:
            image = png_mod.read_png(path)
            width, height, rgb = image["width"], image["height"], png_mod.rgb_pixels(image)
            item["mode"] = image["mode"]
        if path.suffix.lower() == ".ppm":
            item["mode"] = "RGB"
        item["width"], item["height"] = width, height
        item["paint"] = paint(rgb)
        item["bytes"] = len(png_mod.encode_png(width, height, rgb)) if path.suffix == ".ppm" \
            else item["bytes"]
        measured = png_mod.stats(rgb)
        item["colours"] = measured["colours"]
        item["dominant"] = round(measured["dominant_share"], 4)
        tiny = png_mod.thumbnail(rgb, width, height, THUMBNAIL)
        small = png_mod.stats(tiny[2])
        item["thumbnail"] = {"width": tiny[0], "height": tiny[1],
                             "colours": small["colours"],
                             "dominant": round(small["dominant_share"], 4)}
    except png_mod.BadPng as error:
        item["error"] = str(error)
    if kind == "baselines" and not item["record"]:
        item["record"] = sidecar_of(path)
    if kind == "pages" and not item["record"]:
        item["record"] = {"baseline": path.name, "source": "snapshot", "frame": item["frame"]}
    return item


def relative(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def source_of(root: Path, item: dict) -> Path | None:
    """The committed frame a cover must be pixel-equal to."""
    if item["kind"] == "pages":
        candidate = root / ask_mod.REFERENCE_DIR / (item["id"] + ".ppm")
        return candidate if candidate.is_file() else None
    baseline = (item.get("record") or {}).get("baseline")
    if baseline:
        candidate = root / ask_mod.SIM / "snapshots" / baseline
        if candidate.is_file():
            return candidate
    candidate = root / ask_mod.SIM / "snapshots" / (item["id"] + ".ppm")
    return candidate if candidate.is_file() else None


def trace_problem(root: Path, item: dict) -> str:
    """Rule six: the file must descend from something that was measured.

    Three kinds, three different kinds of provenance, and one of them has none: a board
    capture is a photograph of a different machine - the repo keeps the .log next to it,
    not a sha256 of the pixels - so it can be shown but never published as a cover.
    """
    record = item.get("record") or {}
    if item["kind"] == "board":
        return "板上帧只有 .log 旁证，没有可比的 sha256 或基线"
    source = source_of(root, item)
    if source is None:
        return "追不到来源：没有同名基线"
    if item["kind"] == "baselines" and not record.get("sha256"):
        return "没有旁证（缺 snapshots/%s.json）" % item["id"]
    if record.get("sha256"):
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        if digest != record["sha256"]:
            return "旁证 sha256 与 %s 不符（基线被换过）" % source.name
    parsed = png_mod.read_ppm(source)
    if parsed is not None and item.get("paint") and paint(parsed[2]) != item["paint"]:
        return "像素与来源 %s 不同（被改过）" % source.name
    return ""


def cover_problems(root: Path, item: dict) -> list[str]:
    """All six rules, as sentences. Empty list means this frame may be published."""
    if item.get("error"):
        return ["读不出来：%s" % item["error"]]
    problems = []
    if (item["width"], item["height"]) != COVER_SIZE:
        problems.append("尺寸 %dx%d，不是 360x360" % (item["width"], item["height"]))
    if item["bytes"] > MAX_COVER_BYTES:
        problems.append("%d 字节，超过 64 KiB" % item["bytes"])
    if item["colours"] < MIN_COLOURS:
        problems.append("只有 %d 种颜色（至少要 8）" % item["colours"])
    small = item["thumbnail"]
    if small["colours"] < MIN_COLOURS or small["dominant"] >= MAX_DOMINANT:
        problems.append("缩到 %dx%d 后 %d 色、主色占 %.0f%%（要求 ≥8 色且 <95%%）"
                        % (small["width"], small["height"], small["colours"],
                           small["dominant"] * 100))
    if item["mode"] in ("RGBA", "LA"):
        problems.append("带 alpha 通道（%s）" % item["mode"])
    trace = trace_problem(root, item)
    if trace:
        problems.append(trace)
    return problems


def judge(root: Path) -> dict:
    """Every item with its verdict, and the counts the report and the gate print."""
    items = collect(root)
    for item in items:
        item["problems"] = cover_problems(root, item)
        item["eligible"] = not item["problems"]
    return {
        "schema": "lsdk-gallery/1",
        "rules": [{"name": name, "rule": text} for name, text in COVER_RULES],
        "items": items,
        "counts": {
            "frames": len(items),
            "host": sum(1 for item in items if item["kind"] != "board"),
            "board": sum(1 for item in items if item["kind"] == "board"),
            "eligible": sum(1 for item in items if item["eligible"]),
            "refused": sum(1 for item in items if not item["eligible"]),
        },
    }


# ----------------------------------------------------------------------------- write


def cover_bytes(root: Path, item: dict) -> bytes:
    """The published bytes: the frame re-encoded as RGB PNG (never the PPM's header)."""
    source = root / item["source"]
    if source.suffix.lower() == ".ppm":
        parsed = png_mod.read_ppm(source)
        if parsed is None:
            raise png_mod.BadPng("%s is not a readable P6 PPM" % item["source"])
        return png_mod.encode_png(parsed[0], parsed[1], parsed[2])
    image = png_mod.read_png(source)
    return png_mod.encode_png(image["width"], image["height"],
                              png_mod.rgb_pixels(image), "RGB")


def write_covers(root: Path, directory: str, result: dict) -> dict:
    """One PNG per eligible frame, plus the index that `--check-covers` reads."""
    target = root / directory
    target.mkdir(parents=True, exist_ok=True)
    index = {"schema": "lsdk-covers/1", "rules": result["rules"], "covers": []}
    for item in result["items"]:
        if not item["eligible"]:
            continue
        name = "%s-%s.png" % (item["kind"], item["id"])
        data = cover_bytes(root, item)
        (target / name).write_bytes(data)
        index["covers"].append({
            "id": item["id"], "kind": item["kind"], "file": name,
            "frame": item["frame"], "paint": item["paint"],
            "source": item["source"], "record": item["record"],
            "colours": item["colours"], "bytes": len(data),
        })
    (target / COVERS_INDEX).write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"directory": directory, "index": relative(root, target / COVERS_INDEX),
            "files": [entry["file"] for entry in index["covers"]]}


def check_covers(root: Path, directory: str) -> dict:
    """The gate: recompute all six rules from the published files themselves."""
    target = root / directory
    index_path = target / COVERS_INDEX
    empty = {"schema": "lsdk-covers-check/1", "ok": False, "problems": [], "covers": 0}
    if not index_path.is_file():
        empty["problems"] = ["%s 不存在：没有可查的封面" % relative(root, index_path)]
        return empty
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except ValueError as error:
        empty["problems"] = ["%s 不是 JSON：%s" % (relative(root, index_path), error)]
        return empty
    covers = index.get("covers") or []
    problems = [] if covers else ["索引里一张封面都没有"]
    for entry in covers:
        name = entry.get("file", "")
        path = target / name
        if not name or not path.is_file():
            problems.append("%s：索引里有，文件不在" % name)
            continue
        measured = measure(root, path, entry.get("kind", "pages"),
                           record=entry.get("record") or {}, ident=entry.get("id"))
        for problem in cover_problems(root, measured):
            problems.append("%s：%s" % (name, problem))
        if entry.get("paint") and measured.get("paint") != entry["paint"]:
            problems.append("%s：索引记的像素 %s，文件是 %s"
                            % (name, entry["paint"], measured.get("paint")))
        if entry.get("bytes") and entry["bytes"] != path.stat().st_size:
            problems.append("%s：索引记 %d 字节，文件是 %d"
                            % (name, entry["bytes"], path.stat().st_size))
    return {"schema": "lsdk-covers-check/1", "ok": not problems,
            "problems": problems, "covers": len(covers)}


# ------------------------------------------------------------------------------ html


def render_html(root: Path, result: dict) -> str:
    """The report: inline CSS, relative images, no script and no absolute URL."""
    counts = result["counts"]
    groups = {key: [item for item in result["items"] if item["kind"] == key]
              for key, _, _ in GROUPS}
    parts = [
        "<!doctype html>",
        '<html lang="zh-Hans"><head><meta charset="utf-8">',
        "<title>LSDK 画面索引 · %d 帧</title>" % counts["frames"],
        "<style>",
        "body{font:14px/1.5 -apple-system,'Segoe UI',sans-serif;margin:0;padding:24px;"
        "background:#fafafa;color:#222}",
        "h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:32px 0 8px}",
        ".meta{color:#666;margin:0 0 16px;font-weight:400;font-size:13px}",
        ".grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:16px}",
        "figure{margin:0;background:#fff;border:1px solid #e3e3e3;border-radius:6px;"
        "padding:8px;overflow:hidden}",
        "figure img{width:100%;image-rendering:pixelated;display:block;border-radius:3px}",
        "figcaption{font-size:12px;color:#555;margin-top:6px}",
        "figcaption b{color:#222}",
        "table{border-collapse:collapse;font-size:12px;margin-top:8px}",
        "td,th{border:1px solid #e3e3e3;padding:3px 8px;text-align:left}",
        ".no{color:#a33}.yes{color:#276}.board{opacity:.92}",
        "</style></head><body>",
        "<h1>LSDK 画面索引</h1>",
        '<p class="meta">%d 帧：宿主 %d · 板上 %d · 可当封面 %d。'
        "本页是生成物：无 JS、无外链、图走相对路径。</p>"
        % (counts["frames"], counts["host"], counts["board"], counts["eligible"]),
        "<p>" + " ".join('<a href="#%s">%s</a>' % (key, title)
                          for key, title, _ in GROUPS) + "</p>",
    ]
    for key, title, note in GROUPS:
        parts.append('<h2 id="%s">%s <span class="meta">%s</span></h2>' % (key, title, note))
        parts.append('<div class="grid">')
        for item in groups[key]:
            verdict = ("可当封面" if item["eligible"]
                       else "不可当封面：%s" % "；".join(item["problems"]))
            parts.append(
                '<figure%s><img src="%s" alt="%s" loading="lazy">'
                "<figcaption><b>%s</b> · %dx%d · %d 色<br>%s<br>%s<br>"
                '<span class="%s">%s</span></figcaption></figure>'
                % (' class="board"' if key == "board" else "",
                   report_image(item), item["id"], item["id"],
                   item["width"] or 0, item["height"] or 0, item["colours"],
                   item["frame"] or "—",
                   (item["record"] or {}).get("commit", "") or "—",
                   "yes" if item["eligible"] else "no", verdict))
        parts.append("</div>")
    parts.append('<h2 id="rules">封面判据</h2><table><tr><th>判据</th><th>规则</th></tr>')
    for entry in result["rules"]:
        parts.append("<tr><td>%s</td><td>%s</td></tr>" % (entry["name"], entry["rule"]))
    parts.append("</table></body></html>")
    return "\n".join(parts) + "\n"


def report_image(item: dict) -> str:
    """Relative path the report should load: a PNG copy for PPMs, the original for PNGs."""
    if item["source"].endswith(".ppm"):
        return "frames/%s-%s.png" % (item["kind"], item["id"])
    return "../../" + item["source"]


def write_report(root: Path, directory: str, result: dict) -> dict:
    """Write the report directory: display-sized PNGs of host frames plus index.html."""
    target = root / directory
    frames = target / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    image_bytes = 0
    for item in result["items"]:
        if not item["source"].endswith(".ppm"):
            continue
        parsed = png_mod.read_ppm(root / item["source"])
        if parsed is None:
            continue
        width, height, pixels = parsed
        width, height, pixels = png_mod.thumbnail(pixels, width, height, DISPLAY_SIZE)
        data = png_mod.encode_png(width, height, pixels)
        (frames / ("%s-%s.png" % (item["kind"], item["id"]))).write_bytes(data)
        image_bytes += len(data)
    html = render_html(root, result)
    (target / "index.html").write_text(html, encoding="utf-8")
    size = len(html.encode("utf-8"))
    return {
        "schema": "lsdk-report/1",
        "path": relative(root, target / "index.html"),
        "bytes": size, "image_bytes": image_bytes,
        "total_bytes": size + image_bytes,
        "limit": MAX_REPORT_BYTES,
        "display_size": DISPLAY_SIZE,
        "over_budget": size + image_bytes > MAX_REPORT_BYTES,
    }


def render(result: dict) -> str:
    counts = result["counts"]
    lines = ["%d 帧：宿主 %d · 板上 %d · 可当封面 %d · 被拒 %d"
             % (counts["frames"], counts["host"], counts["board"],
                counts["eligible"], counts["refused"])]
    for item in result["items"]:
        lines.append("%-9s %-20s %4dx%-4d %4d 色 %-7s %s"
                     % (item["kind"], item["id"], item["width"] or 0, item["height"] or 0,
                        item["colours"], "cover" if item["eligible"] else "refused",
                        "；".join(item["problems"])[:64]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        print("gallery: every real frame on one page; covers only if six rules pass")
        print("  --write          write %s/index.html + frames/, and the covers" % REPORT_DIR)
        print("  --check-covers   recompute the six rules for every published cover")
        print("  --covers DIR     where covers live (default %s)" % DEFAULT_COVERS)
        print("  --json           the same as JSON")
        return 0
    directory = DEFAULT_COVERS
    rest = []
    for index, word in enumerate(argv):
        if word == "--covers" and index + 1 < len(argv):
            directory = argv[index + 1]
            continue
        if word in ("--write", "--check-covers", "--json"):
            continue
        if index and argv[index - 1] == "--covers":
            continue
        rest.append(word)
    if rest:
        print("unknown argument(s): %s" % " ".join(rest), file=sys.stderr)
        return 2
    result = judge(ROOT)
    if "--check-covers" in argv:
        check = check_covers(ROOT, directory)
        if "--json" in argv:
            print(json.dumps(check, ensure_ascii=False, indent=2))
        else:
            for line in check["problems"]:
                print("[covers] " + line, file=sys.stderr)
            print("[covers] %d 张封面：%s" % (check["covers"],
                                             "全过" if check["ok"] else "有违规"))
        return 0 if check["ok"] else 1
    report = {"path": REPORT_DIR + "/index.html", "bytes": 0, "image_bytes": 0,
              "total_bytes": 0, "limit": MAX_REPORT_BYTES, "over_budget": False}
    covers = {"directory": directory, "files": [], "index": ""}
    if "--write" in argv:
        report = write_report(ROOT, REPORT_DIR, result)
        covers = write_covers(ROOT, directory, result)
    if "--json" in argv:
        print(json.dumps({"schema": "lsdk-gallery/1", "gallery": result,
                          "report": report, "covers": covers},
                         ensure_ascii=False, indent=2))
        return 0
    print(render(result))
    if "--write" in argv:
        print("report  %s  %d B（图 %d B，上限 %d）"
              % (report["path"], report["bytes"], report["image_bytes"], report["limit"]))
        print("covers  %d 张 → %s" % (len(covers["files"]), covers["directory"]))
        if report["over_budget"]:
            print("[covers] 报告 %d B 超过 %d B" % (report["total_bytes"], report["limit"]),
                  file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
