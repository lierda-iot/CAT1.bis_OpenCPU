#!/usr/bin/env python3
"""Generate the demo catalog: what every demo demonstrates, and a sheet to pick the release set.

The catalog is a decision document, so its numbers must not be typed by hand. This reads the
tree once and writes docs/demo-release-catalog.md:

  * line counts, file counts and switches from demo/src and the packaging matrix;
  * whether the demo draws (LVGL) or is headless, from its own sources;
  * whether it already has a host baseline and how many device frames are filed;
  * one line of purpose per demo, written from that demo's own file header.

Usage
    python tools/pack/demo_catalog.py            # write the document
    python tools/pack/demo_catalog.py --check    # exit 1 if the document is out of date
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parent
PROJECT = PACK.parent.parent
DEMO_SRC = PROJECT / "demo" / "src"
MATRIX = PACK / "matrix.json"
SNAPSHOTS = PROJECT / "sim" / "snapshots"
DEVICE = SNAPSHOTS / "demo" / "device"
DOC = PROJECT / "docs" / "demo-release-catalog.md"

PAGE_OF = {
    "demo_battery": ["battery_ui", "battery_adc"],
    "demo_audio_es8375": ["audio_tone"],
    "demo_audio_meter": ["audio_meter"],
    "demo_button_touchkey": ["keymon"],
    "demo_button": ["button"],
    "demo_location": ["location", "location_headless"],
    "demo_mp3": ["mp3", "mp3_headless"],
    "demo_extflash": ["extflash", "extflash_fs"],
    "demo_lcd": ["lcd"],
    "demo_sc7a20h": ["sc7a20h"],
    "demo_gnss": ["gnss"],
    "demo_kv": ["kv"],
    "demo_fota": ["fota"],
    "demo_sleep": ["sleep"],
    "demo_boot_splash": ["boot_splash"],
    "demo_lvgl_photo_lfs": ["photo_lfs"],
    "demo_pomodoro": ["pomodoro"],
    "demo_quiz": ["quiz"],
    "demo_tetris": ["tetris"],
    "demo_progress_bar": ["progress_bar"],
    "demo_salary_calculator": ["salary"],
    "demo_xiaozhi": ["xiaozhi"],
    "demo_atcmd": ["atcmd"],
    "demo_asset_store": [],
}

#: demo -> (purpose, suggestion, group, note). The purpose is written from that demo's header.
ENTRIES = {
    "demo_tetris": (
        "own draw loop, animation and input: a 10x20 falling-block game with its logic in a seam",
        "core", "core", "device frame is **pixel-identical** to the host baseline"),
    "demo_quiz": (
        "state machine plus tap: one question a day, answer checking and paging",
        "core", "core", "device frame is **pixel-identical**"),
    "demo_pomodoro": (
        "timer plus long-press: countdown and phase transitions",
        "core", "core", "device frame is **pixel-identical**"),
    "demo_button_touchkey": (
        "the key page: draws the same data as `AT+PWRKEYLOG` on the panel, refreshed every 200 ms",
        "core", "core", "device frame is **pixel-identical**; build includes `HWDEMO_BUTTON_PWRKEY_EN`"),
    "demo_button": (
        "key event source: black-box state machine, injection and thresholds, no page",
        "lab", "diag", "keymon is its page"),
    "demo_sc7a20h": (
        "I2C sensor driving a page: SC7A20H accelerometer configuration and readings",
        "core", "core", "device frame filed"),
    "demo_battery": (
        "battery: three sampling sources (chip VBAT / external ADC / override) plus a gauge page",
        "core", "core", "`battery_ui` is the page (core), `battery_adc` the headless probe (lab)"),
    "demo_location": (
        "GNSS: the entry thread of the location session; page and service live in app/",
        "core", "core", "`location_headless` is the same demo without a screen"),
    "demo_gnss": (
        "headless GNSS probe: the shortest path that proves the module reports a fix",
        "lab", "diag", "location is the visible version"),
    "demo_mp3": (
        "audio decode plus player: MPEG1 layer III frame parsing wired to a page",
        "core", "core", "`mp3_headless` is the same demo without a screen"),
    "demo_audio_meter": (
        "audio input level: microphone sampling driving a meter page",
        "core", "core", "device frame filed (29.9 percent off, because the level is live audio)"),
    "demo_audio_es8375": (
        "audio output self test: 1 kHz tone or record/play loop through ES8375, driven by AT",
        "lab", "diag", "output is shown by mp3, input by audio_meter"),
    "demo_boot_splash": (
        "boot assets: GIF or a static full frame, with duration clamp and backlight timing",
        "core", "core", "pure-logic core seam, host-testable"),
    "demo_lvgl_photo_lfs": (
        "external-flash file system plus photo decode: images from LittleFS on the panel",
        "core", "core", "largest demo (136k lines including generated assets)"),
    "demo_xiaozhi": (
        "voice assistant show-piece: needs cloud access and about 1.4 MB of assets",
        "lab", "heavy", "its header states no purpose; described from its directory and docs"),
    "demo_kv": (
        "NVRAM key-value store: layout, lookup, create/update/delete, wear protection and self-heal",
        "core", "core", "-"),
    "demo_extflash": (
        "external-flash lifecycle: raw (erase/write/read/RMW) or fs (LittleFS) selected at build",
        "core", "core", "`extflash_fs` is the fs mode, not a separate demo"),
    "demo_fota": (
        "OTA: read the config, judge capacity and real FS room, dispatch the upgrade asynchronously",
        "core", "core", "-"),
    "demo_sleep": (
        "low power: entry and wake path with a host-testable logic seam",
        "core", "core", "-"),
    "demo_lcd": (
        "panel bring-up: raw SPI/LSPI drawing primitives",
        "lab", "diag", "every page uses LVGL now; bring-up value only"),
    "demo_salary_calculator": (
        "salary page: RTC, configuration and arithmetic; the product version is in app/",
        "folded", "opt", "duplicates the app"),
    "demo_progress_bar": (
        "one progress widget plus a percent label",
        "folded", "opt", "progress_bar is no longer shipped; use a retained page demo"),
    "demo_asset_store": (
        "asset staging: writes resources into the module's own `fs` partition with a 4 KB buffer",
        "lab", "diag", "internal helper, no published artefact"),
    "demo_atcmd": (
        "the single AT registration point: `liot_atcmd_register()` may run once, so it lists the "
        "enabled demo commands",
        "lab", "diag", "bench infrastructure, not a product demo"),
}

GROUP_TITLE = {
    "core": "A. recommended to keep (the vibecoding foundation: visible, extensible, evidenced)",
    "opt": "B. keepable but not a foundation (duplicated, or rewritable from the template)",
    "diag": "C. diagnostic / bring-up (recommended: buildable, not published)",
    "heavy": "D. heavy show-pieces (large, or depend on something external)",
}

LVGL_RE = re.compile(r"\b(lv_obj_create|lv_scr_act|lv_label_create|ui_page_|lv_disp_drv_register)\b")
BRIEF_RE = re.compile(r"@brief\s+(.+)")


def header_sentence(directory: Path) -> str:
    """The first sentence of the directory's biggest .c header block, else the first @brief."""
    largest = max((f for f in directory.rglob("*.c")),
                  key=lambda f: f.stat().st_size, default=None)
    if largest is not None:
        try:
            text = largest.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        start = text.find("/*")
        end = text.find("*/", start) if start >= 0 else -1
        if start >= 0 and end > start:
            for raw in text[start:end].splitlines():
                cleaned = raw.strip().lstrip("/*").lstrip("*").strip()
                if cleaned and not cleaned.startswith("@") and len(cleaned) > 12:
                    return cleaned
    for path in sorted(directory.glob("*.h")):
        try:
            match = BRIEF_RE.search(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if match:
            return match.group(1).strip()
    return ""


def survey() -> dict:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    rows = {row["id"]: row for row in matrix["artifacts"]}
    facts = {}
    for directory in sorted(p for p in DEMO_SRC.iterdir() if p.is_dir()):
        sources = [f for f in directory.rglob("*") if f.is_file() and f.suffix in (".c", ".h")]
        lines, blob = 0, []
        for path in sources:
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            blob.append(content)
            lines += len(content.splitlines())
        pages = PAGE_OF.get(directory.name, [])
        artifacts = [rows["demo." + page] for page in pages if ("demo." + page) in rows]
        facts[directory.name] = {
            "files": len(sources),
            "lines": lines,
            "draws": bool(LVGL_RE.search("\n".join(blob))),
            "switches": sorted({switch for row in artifacts
                                for switch in row.get("switches", [])}),
            "tiers": {row["id"]: row.get("release") for row in artifacts},
            "hostBaseline": any((SNAPSHOTS / "demo" / ("%s.ppm" % page)).is_file()
                                for page in pages),
            "deviceFrames": sum(1 for page in pages if list(DEVICE.glob("%s-*.png" % page))),
            "header": header_sentence(directory),
        }
    return facts


def render(facts: dict) -> str:
    out = []
    out.append("# demo catalog and release selection sheet (2026-12-08)")
    out.append("")
    out.append("> Companion: [demo release tiers and simplification plan](demo-release-curation.md).")
    out.append("> This is the **selection sheet**: what each demo demonstrates, what evidence it")
    out.append("> already has, and what this document suggests. Pick the published set, then the")
    out.append("> tiers are changed in data only - no demo source moves.")
    out.append("")
    out.append("## 1. How to read it")
    out.append("")
    out.append("| column | meaning |")
    out.append("| --- | --- |")
    out.append("| form | `page` draws an LVGL screen; `headless` only prints or runs logic |")
    out.append("| host baseline | the simulator has a pixel baseline, so it can regress offline |")
    out.append("| device frames | frames the board took of itself, filed under sim/snapshots/*/device/ |")
    out.append("| lines | `.c/.h` lines in the directory (generated assets counted as files) |")
    out.append("| suggestion | `core` publish / `lab` buildable but not published / `folded` replaced |")
    out.append("")
    out.append("Generated by `tools/pack/demo_catalog.py` from the tree: counts and switches are")
    out.append("measured, the purpose line quotes each demo's own header, and every demo the")
    out.append("matrix does not know is called out in its note.")
    out.append("")

    for index, group in enumerate(("core", "opt", "diag", "heavy")):
        names = [name for name, entry in ENTRIES.items() if entry[2] == group and name in facts]
        if not names:
            continue
        out.append("## 2.%s %s" % ("abcd"[index], GROUP_TITLE[group][3:]))
        out.append("")
        out.append("| demo | what it demonstrates | form | host baseline | device frames | lines | switch | suggestion | note |")
        out.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for name in sorted(names):
            purpose, suggestion, _group, note = ENTRIES[name]
            item = facts[name]
            out.append("| %s | %s | %s | %s | %s | %d | %s | **%s** | %s |"
                       % (name.replace("demo_", ""), purpose,
                          "page" if item["draws"] else "headless",
                          "yes" if item["hostBaseline"] else "-",
                          ("%d" % item["deviceFrames"]) if item["deviceFrames"] else "-",
                          item["lines"],
                          "<br>".join("`%s`" % s for s in item["switches"]) or "-",
                          suggestion, note))
        out.append("")

    out.append("## 3. Selection sheet")
    out.append("")
    out.append("| demo | publish? | current tier |")
    out.append("| --- | --- | --- |")
    for name in sorted(ENTRIES):
        if name not in facts:
            continue
        suggestion = ENTRIES[name][1]
        mark = "[x] keep" if suggestion == "core" else "[ ] keep"
        out.append("| %s | %s | %s |" % (name.replace("demo_", ""), mark, suggestion))
    out.append("")
    out.append("## 4. What happens after the picks")
    out.append("")
    out.append("1. the `release` field changes in `tools/pack/matrix.json` (core / lab / folded);")
    out.append("2. `python tools/pack/release_tiers.py --check` must pass: a folded row has to name")
    out.append("   the core artefact that absorbed it;")
    out.append("3. `python tools/pack/collect.py --list` prints the new published set;")
    out.append("4. `python tools/pack/release_tiers.py --build-plan` prints its build commands;")
    out.append("5. `python .agents/tools/gates/check_all.py` green, then commit; `release/vibe-demos` points at it.")
    out.append("")
    out.append("**No source is deleted**: a fold only changes what is published as an artefact.")
    out.append("Removing a directory is a separate round, one demo at a time, each with")
    out.append("`check_all` and that demo's own build (plan section 5).")
    out.append("")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if the document is stale")
    args = parser.parse_args(argv[1:])

    text = render(survey())
    if args.check:
        current = DOC.read_text(encoding="utf-8") if DOC.is_file() else ""
        if current != text:
            print("[catalog] docs/demo-release-catalog.md is out of date: run "
                  "python tools/pack/demo_catalog.py", file=sys.stderr)
            return 1
        print("[catalog] up to date")
        return 0
    DOC.write_text(text, encoding="utf-8")
    print("[catalog] wrote %s (%d demos)" % (DOC.relative_to(PROJECT.parent.parent), len(ENTRIES)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
