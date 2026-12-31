#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the answer surface, on a tree built in a temporary directory.

Hermetic on purpose: every test paints its own tiny repository, so a test never
depends on which demos this checkout happens to have, and never reads the real
out/gates/last.json (whose whole job is to change between runs).

    python .agents/tools/lsdk/tests/test_lsdk.py --ask       # answer building + resolution
    python .agents/tools/lsdk/tests/test_lsdk.py --gates     # gate table audit
    python .agents/tools/lsdk/tests/test_lsdk.py             # both

Exit codes: 0 every test passed, 1 at least one failed, 2 usage.
"""

from __future__ import annotations

import copy
import io
import hashlib
import json
import struct
import sys
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[2]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lsdk import answer as answers      # noqa: E402
from lsdk import ask as ask_mod         # noqa: E402
from lsdk import brief as brief_mod     # noqa: E402
from lsdk import caps as caps_mod       # noqa: E402
from lsdk import cli as cli_mod         # noqa: E402
from lsdk import codes as codes_mod     # noqa: E402
from lsdk import gallery as gallery_mod  # noqa: E402
from lsdk import gates as gates_mod     # noqa: E402
from lsdk import png as png_mod         # noqa: E402
from lsdk import redact                 # noqa: E402
from lsdk import show as show_mod       # noqa: E402
from product import evidence, wish

SIM = ask_mod.SIM                # the fixture mirrors the real layout, not a copy of it
CHECK_ALL = """GATES = [
    ("sim build", ["python", "%s/.agents/tools/build.py"]),
    ("sim demo scene", ["python", "%s/tools/demo_scene.py", "--check"]),
]
""" % (SIM, SIM)

TEETH = """CASES = [
    ("demo frame drift", demo_frame_drift, "sim demo scene"),
    ("broken device log", broken_device_log, "sim device capture"),
]
"""

CAPS = """# 能力

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| 番茄钟：专注 / 短休 | `HWDEMO_POMODORO_EN` | n | `demo_pomodoro` · [doc](x.md) | 睡眠 | 无 | 单页 |
| 按键黑匣子 | `HWDEMO_BUTTON_PWRKEY_EN` | n | `demo_button` · [doc](y.md) | — | 无 | 积木 |
| 离线示例页 | `HWDEMO_SAMPLEPAGE_EN` | n | `demo_samplepage` · [doc](z.md) | 睡眠 | 无 | 单页 |
"""

LAST = {
    "schema": "lsdk-gates-last/1", "at": "2026-11-30T10:00:00+08:00", "scope": "full",
    "patterns": [], "total": 2, "ran": 2, "passed": 1, "failed": ["sim demo scene"],
    "seconds": 3.0,
    "inputs": {"stable": True, "status": "stable_within_scope"},
    "verified_passed": 1, "skipped": [],
    "gates": [
        {"name": "sim build", "exit": 0, "seconds": 1.0,
         "script": SIM + "/.agents/tools/build.py", "first_error": ""},
        {"name": "sim demo scene", "exit": 1, "seconds": 2.0,
         "script": SIM + "/tools/demo_scene.py",
         "first_error": "FAIL demo ui_sample differs at 12,40"},
    ],
    "untracked": {"scripts": [], "modules": []},
}

PIXELS = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])


def write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_root(tmp: Path, demos=("ui_sample", "pomodoro")) -> Path:
    write(tmp, ".agents/tools/gates/check_all.py", CHECK_ALL)
    write(tmp, SIM + "/.agents/tools/build.py", "# fixture\n")
    write(tmp, SIM + "/tools/demo_scene.py", "# fixture\n")
    write(tmp, SIM + "/tools/gate_teeth.py", TEETH)
    write(tmp, SIM + "/tools/run.py",
          'DEMOS = (%s)\n' % ", ".join('"%s"' % name for name in demos))
    write(tmp, SIM + "/demo_probe.json",
          json.dumps({"demo_ui_sample": {"status": "links", "files": 2, "kb": 40},
                      "demo_samplepage": {"status": "too-big", "kb": 4245}}))
    write(tmp, "docs/product/capabilities.md", CAPS)
    write(tmp, "docs/internal/plans/pc_sdl2_sim_plan.md", "# plan\n\n## 1\n")
    write(tmp, "out/gates/last.json", json.dumps(LAST))
    for name in ("ui_sample", "pomodoro", "button", "samplepage"):
        (tmp / "examples/L_CT4IT02_1698W/demo/src" / ("demo_" + name)).mkdir(
            parents=True, exist_ok=True)
    (tmp / SIM / "snapshots/demo").mkdir(parents=True, exist_ok=True)
    write_ppm(tmp / SIM / "snapshots/demo/ui_sample.ppm", PIXELS)
    write_ppm(tmp / SIM / "snapshots/demo/pomodoro.ppm", bytes([7]) * 12)
    (tmp / SIM / "snapshots/demo/device").mkdir(parents=True, exist_ok=True)
    (tmp / SIM / "snapshots/demo/device/ui_sample-board.png").write_bytes(b"\x89PNG")
    return tmp


def write_ppm(path: Path, pixels: bytes, header: bytes = b"P6\n2 2\n255\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + pixels)


# ------------------------------------------------------------------------- the tests


def test_frame_id_ignores_header() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        write_ppm(root / "a.ppm", PIXELS)
        write_ppm(root / "b.ppm", PIXELS, header=b"P6\n# a comment\n2 2\n255\n")
        first = ask_mod.frame_id_of_ppm(root / "a.ppm")
        # A comment in the header must not change the identity: the pixels did not.
        second = ask_mod.frame_id_of_ppm(root / "b.ppm")
        assert first and first.startswith("frame:") and len(first) == 18, first
        assert first == second, (first, second)
        write_ppm(root / "c.ppm", bytes([9]) * 12)
        assert ask_mod.frame_id_of_ppm(root / "c.ppm") != first


def test_frame_id_rejects_non_ppm() -> None:
    with tempfile.TemporaryDirectory() as raw:
        path = Path(raw) / "x.png"
        path.write_bytes(b"\x89PNG\r\n")
        assert ask_mod.frame_id_of_ppm(path) is None


def test_answer_has_five_tiers() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        answer = ask_mod.answer_for(root, "demo:ui_sample")
        levels = {level.level for level in answer.levels}
        assert levels == set(answers.LEVEL_ORDER), levels
        assert answer.route == "both", answer.route
        by_name = {level.level: level for level in answer.levels}
        assert by_name["wired"].state == "ok"
        assert by_name["device"].state == "not_run" and by_name["device"].frames == 1
        assert by_name["sim"].state == "not_run"
        assert by_name["sim"].frame.startswith("frame:")


def test_answer_is_deterministic() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        one = ask_mod.answer_for(root, "demo:ui_sample").to_dict(with_time=False)
        two = ask_mod.answer_for(root, "demo:ui_sample").to_dict(with_time=False)
        assert one == two
        assert "generated_at" not in one
        with_time = ask_mod.answer_for(root, "demo:ui_sample").to_dict()
        assert with_time["generated_at"].endswith("+08:00"), with_time["generated_at"]


def test_json_is_small_and_portable() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        text = ask_mod.answer_for(root, "demo:ui_sample").to_json()
        assert len(text.encode("utf-8")) <= answers.MAX_JSON_BYTES
        payload = json.loads(text)
        assert payload["schema"] == "lsdk-answer/1"
        # An absolute path in an answer that gets pasted into a ticket is a leak.
        assert str(root).replace("\\", "/") not in text, text
        assert ":\\" not in text and ":/" not in text.replace("://", "")


def test_human_render_asks_four_questions() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        text = ask_mod.answer_for(root, "demo:ui_sample").render()
        for label in ("runs?", "proven?", "missing?", "next?"):
            assert label in text, (label, text)
        assert len(text.splitlines()) <= answers.MAX_HUMAN_LINES


def test_strict_reports_unmet() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        answer = ask_mod.answer_for(root, "demo:ui_sample")
        unmet = {level.level for level in answer.unmet()}
        assert "device" in unmet, unmet
        assert "host" in unmet and "sim" in unmet, unmet


def test_ambiguous_bare_word_lists_candidates() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw), demos=("ui_sample", "ui_sample_pro"))
        try:
            ask_mod.answer_for(root, "ui")
        except ask_mod.NotFound as missing:
            assert sorted(missing.candidates) == ["ui_sample", "ui_sample_pro"], missing.candidates
        else:
            raise AssertionError("an ambiguous word must not resolve to a guess")


def test_unknown_subject_is_not_found() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        try:
            ask_mod.answer_for(root, "demo:no_such_page")
        except ask_mod.NotFound as missing:
            assert "no_such_page" in str(missing), str(missing)
        else:
            raise AssertionError("a missing page must not be answered")


def test_gate_answer_reads_last_json() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        answer = ask_mod.answer_for(root, "gate:sim demo scene")
        by_name = {level.level: level for level in answer.levels}
        assert by_name["host"].state == "fail", by_name["host"]
        assert "differs" in by_name["host"].note, by_name["host"].note
        assert by_name["sim"].state == "not_applicable"
        assert answer.runs.startswith("脚本 "), answer.runs


def test_gate_without_tooth_says_so() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        answer = ask_mod.answer_for(root, "gate:sim build")
        assert any("没有牙" in item for item in answer.missing), answer.missing


def test_capability_answer_links_page() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        answer = ask_mod.answer_for(root, "cap:番茄钟")
        assert answer.route == "sim", answer.route
        by_name = {level.level: level for level in answer.levels}
        assert by_name["declared"].state == "ok"
        assert any("完整产品" in item for item in answer.missing), answer.missing


def test_plan_not_covered_is_flagged() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        answer = ask_mod.answer_for(root, "plan:demo")
        by_name = {level.level: level for level in answer.levels}
        assert by_name["wired"].state == "not_applicable"
        assert any("没有门禁在管" in item for item in answer.missing), answer.missing


def test_cli_exit_codes() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_mod.main(["ask", "demo:ui_sample", "--root", str(root)])
        assert code == 0, (code, err.getvalue())
        assert "proven?" in out.getvalue()

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli_mod.main(["ask", "demo:nope", "--root", str(root)])
        assert code == 1, code

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = cli_mod.main(["ask", "demo:ui_sample", "--root", str(root), "--json"])
        assert code == 0, code


def test_cli_json_is_one_object() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            cli_mod.main(["ask", "demo:ui_sample", "--root", str(root), "--json"])
        payload = json.loads(out.getvalue())
        assert payload["subject"] == "demo:ui_sample"
        assert len(payload["levels"]) == 5


def test_audit_counts_gates_and_teeth() -> None:
    gates = [("sim build", ["python", SIM + "/.agents/tools/build.py"]),
             ("sim demo scene", ["python", SIM + "/tools/demo_scene.py"])]
    result = gates_mod.audit(gates, {"sim demo scene"}, LAST)
    assert result["counts"] == {"gates": 2, "sim": 2, "teeth": 1, "teeth_scenarios": 0}
    rows = {row["name"]: row for row in result["rows"]}
    assert rows["sim demo scene"]["exit"] == 1
    assert rows["sim demo scene"]["teeth"] is True
    assert rows["sim build"]["seconds"] == 1.0


def test_problems_find_dead_tooth_and_duplicate() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        gates = [("sim build", ["python", SIM + "/.agents/tools/build.py"]),
                 ("sim build", ["python", SIM + "/.agents/tools/build.py"]),
                 ("sim ghost", ["python", SIM + "/tools/not_there.py"])]
        found = gates_mod.problems(gates, {"sim gone"}, root)
    joined = " | ".join(found)
    assert "duplicate gate name" in joined, joined
    assert "runs no repository script" in joined, joined
    assert "does not exist" in joined, joined


def test_problems_clean_on_fixture() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        gates = gates_mod.load_gates(root / ".agents" / "tools" / "gates" / "check_all.py")
        teeth = gates_mod.teeth_gates(root / SIM / "tools/gate_teeth.py")
        # The fixture teeth deliberately name one gate that does not exist, so this
        # asserts the detection rather than a clean tree.
        found = gates_mod.problems(gates, teeth, root)
        assert any("sim device capture" in line for line in found), found
        clean = [line for line in found if "sim device capture" not in line]
        assert clean == [], clean


def test_png_round_trip() -> None:
    pixels = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 9, 9, 9])
    png = show_mod.encode_png(2, 2, pixels)
    assert png.startswith(b"\x89PNG\r\n\x1a\n"), png[:8]
    width, height = struct.unpack(">II", png[16:24])
    assert (width, height) == (2, 2), (width, height)
    # IHDR at 8..; IDAT payload follows its own length+tag, and zlib.decompress must
    # return filter bytes interleaved with rows - that is what makes it a real PNG.
    index = 8
    chunks = {}
    while index < len(png):
        size = struct.unpack(">I", png[index:index + 4])[0]
        tag = png[index + 4:index + 8]
        chunks[tag] = png[index + 8:index + 8 + size]
        index += 12 + size
    raw = zlib.decompress(chunks[b"IDAT"])
    assert raw[:1] == b"\x00" and raw[7:8] == b"\x00", raw
    assert raw[1:7] == pixels[:6]
    assert raw[8:] == pixels[6:]


def test_show_writes_a_named_png() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        result = show_mod.show_png(root, "ui_sample")
        frame = ask_mod.frame_id_of_ppm(root / SIM / "snapshots/demo/ui_sample.ppm")
        assert result["frame"] == frame, (result["frame"], frame)
        assert frame.split(":")[1] in result["path"], result["path"]
        written = root / result["path"]
        assert written.is_file() and written.read_bytes().startswith(b"\x89PNG")
        assert (result["width"], result["height"]) == (2, 2)
        assert not Path(result["path"]).is_absolute()


def test_show_refuses_a_non_page() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        try:
            show_mod.show_png(root, "gate:sim build")
        except ask_mod.NotFound as missing:
            assert "not a page" in str(missing), str(missing)
        else:
            raise AssertionError("a gate has no frame and must not get one")


def test_explain_reads_red_and_green() -> None:
    red = gates_mod.explain(LAST)
    assert red["state"] == "red", red
    assert red["failed"] == ["sim demo scene"], red
    assert any("--only" in line for line in red["lines"]), red["lines"]

    one = gates_mod.explain(LAST, "sim demo scene")
    assert one["state"] == "red", one
    assert any("differs" in line for line in one["lines"]), one["lines"]

    passed = gates_mod.explain(LAST, "sim build")
    assert passed["state"] == "ok", passed

    green = gates_mod.explain({"schema": "lsdk-gates-last/1", "passed": 1, "ran": 1,
                               "inputs": {"stable": True}, "verified_passed": 1,
                               "seconds": 3.0, "at": "2026-11-30T10:00:00+08:00",
                               "scope": "full", "gates": LAST["gates"][:1]})
    assert green["state"] == "green", green


def test_explain_without_a_batch() -> None:
    result = gates_mod.explain(None)
    assert result["state"] == "no-batch", result
    assert any("check_all" in line for line in result["lines"]), result["lines"]


def test_explain_unknown_gate() -> None:
    result = gates_mod.explain(LAST, "no such gate")
    assert result["state"] == "unknown-gate", result


def test_why_and_show_via_cli() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            assert cli_mod.main(["why", "--root", str(root)]) == 0
        assert "red: 1" in out.getvalue(), out.getvalue()

        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            assert cli_mod.main(["show", "ui_sample", "--root", str(root)]) == 0
        assert "ui_sample-ref-" in out.getvalue(), out.getvalue()
        assert (root / "out/frames").is_dir()

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            assert cli_mod.main(["show", "gate:sim build", "--root", str(root)]) == 1


def test_codes_map_every_probe_status() -> None:
    for status, code in codes_mod.STATUS_CODE.items():
        verdict = codes_mod.refusal({"status": status})
        assert verdict["code"] == code, (status, verdict)
        assert verdict["meaning"], verdict
    assert codes_mod.refusal({})["code"] == "unknown"
    assert codes_mod.refusal({"status": "who knows"})["code"] == "unknown"
    assert "3 个" in codes_mod.refusal({"status": "missing",
                                        "undefined": ["a", "b", "c"]})["detail"]
    assert "4245" in codes_mod.refusal({"status": "too-big", "kb": 4245})["detail"]
    # A compiler line carries an absolute temp path; the detail must not.
    verdict = codes_mod.refusal({"status": "no-compile",
                                 "error": ["C:\\Users\\x\\AppData\\t.s: Error: junk"]})
    assert "C:\\Users" not in verdict["detail"], verdict["detail"]
    assert verdict["detail"].startswith("<external-path>"), verdict["detail"]


def test_redact_hides_machine_details() -> None:
    assert redact.scrub("C:\\Users\\forest\\a.s: Assembler messages:") == \
        "<external-path> Assembler messages:"
    assert redact.scrub("open COM" + "7 failed") == "open COMx failed"
    assert redact.scrub("") == ""
    assert redact.scrub("nothing to hide") == "nothing to hide"


def test_caps_truth_is_clean_on_the_fixture() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        result = caps_mod.truth(root)
        assert result["problems"] == [], result["problems"]
        assert result["counts"]["registry"] == 2, result["counts"]
        assert result["counts"]["frames"] == 2, result["counts"]
        joined = " | ".join(result["notes"])
        assert "demo_button was never probed" in joined, joined
        assert "demo_pomodoro was never probed" in joined, joined
        assert "demo_samplepage" not in joined, joined


def test_caps_truth_catches_a_frame_without_a_registry_entry() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        write_ppm(root / SIM / "snapshots/demo/ui_sample_pro.ppm", PIXELS)
        found = caps_mod.truth(root)["problems"]
        assert any("ui_sample_pro" in line and "registry" in line for line in found), found


def test_caps_truth_catches_a_missing_directory() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        write(root, "docs/product/capabilities.md",
              CAPS + "| 幽灵页 | `HWDEMO_GHOST_EN` | n | `demo_ghost` · x | — | 无 | 积木 |\n")
        found = caps_mod.truth(root)["problems"]
        assert any("demo_ghost" in line for line in found), found


def test_caps_truth_catches_an_unknown_probe_status() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        write(root, SIM + "/demo_probe.json",
              json.dumps({"demo_ui_sample": {"status": "links"},
                          "demo_button": {"status": "explodes"}}))
        found = caps_mod.truth(root)["problems"]
        assert any("explodes" in line for line in found), found


def test_ask_reports_the_refusal_code() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        answer = ask_mod.answer_for(root, "demo:samplepage")
        by_name = {level.level: level for level in answer.levels}
        assert "too_big" in by_name["sim"].note, by_name["sim"].note
        assert any("跑不起来" in item for item in answer.missing), answer.missing
        assert answer.next_steps[0]["cmd"].endswith("caps --audit"), answer.next_steps


def test_caps_cli_prints_a_table() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            assert cli_mod.main(["caps", "--audit", "--root", str(root)]) == 0
        text = out.getvalue()
        assert "samplepage" in text and "too_big" in text, text
        assert "note" in text, text


# ------------------------------------------------------------------------ gallery

PALETTE = [(20 + i * 7, 40 + i * 11, 60 + i * 13) for i in range(16)]


def big_pixels(width: int = 360, height: int = 360, colours: int = 16) -> bytes:
    """A frame with `colours` blocks: recognisable, dominant share ~1/colours."""
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            index = ((x // 40) + (y // 40) * 9) % colours
            row += bytes(PALETTE[index % len(PALETTE)])
        rows.append(bytes(row))
    return b"".join(rows)


def write_big_ppm(path: Path, width: int = 360, height: int = 360,
                  colours: int = 16) -> bytes:
    pixels = big_pixels(width, height, colours)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"P6\n%d %d\n255\n" % (width, height) + pixels)
    return pixels


def gallery_root(tmp: Path) -> Path:
    write(tmp, SIM + "/tools/run.py", 'DEMOS = ("pomodoro",)\n')
    write(tmp, SIM + "/demo_probe.json", "{}")
    write(tmp, "docs/product/capabilities.md", CAPS)
    write(tmp, "docs/internal/plans/pc_sdl2_sim_plan.md", "# plan\n")
    baseline = tmp / SIM / "snapshots/app-time.ppm"
    write_big_ppm(baseline)
    write(tmp, SIM + "/snapshots/app-time.json", json.dumps({
        "baseline": "app-time.ppm", "source": "host", "commit": "abc1234",
        "sim_args": ["--scene", "app", "--screen", "time"],
        "sha256": hashlib.sha256(baseline.read_bytes()).hexdigest(),
    }))
    write_big_ppm(tmp / SIM / "snapshots/demo/pomodoro.ppm")
    (tmp / SIM / "snapshots/demo/device").mkdir(parents=True, exist_ok=True)
    board = png_mod.encode_png(180, 180, big_pixels(180, 180, 12)[:180 * 180 * 3])
    (tmp / SIM / "snapshots/demo/device/ui_sample-page1-180x180.png").write_bytes(board)
    return tmp


def test_png_round_trip_and_bad_input() -> None:
    pixels = big_pixels(8, 8, 4)
    data = png_mod.encode_png(8, 8, pixels)
    back = png_mod.decode_png(data)
    assert (back["width"], back["height"], back["mode"]) == (8, 8, "RGB")
    assert back["pixels"] == pixels
    for broken in (b"not a png at all", data[:40]):
        try:
            png_mod.decode_png(broken)
        except png_mod.BadPng:
            continue
        raise AssertionError("decode_png accepted %r" % broken[:8])


def test_thumbnail_keeps_the_colours() -> None:
    pixels = big_pixels(360, 360, 16)
    width, height, small = png_mod.thumbnail(pixels, 360, 360, 64)
    assert (width, height) == (60, 60), (width, height)
    measured = png_mod.stats(small)
    assert measured["colours"] >= 8, measured
    assert measured["dominant_share"] < 0.95, measured


def test_gallery_accepts_a_traceable_frame() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = gallery_root(Path(raw))
        result = gallery_mod.judge(root)
        by_id = {item["id"]: item for item in result["items"]}
        assert by_id["app-time"]["eligible"], by_id["app-time"]["problems"]
        assert by_id["pomodoro"]["eligible"], by_id["pomodoro"]["problems"]
        assert not by_id["ui_sample-page1-180x180"]["eligible"]
        assert any("360x360" in line for line in by_id["ui_sample-page1-180x180"]["problems"])


def test_gallery_refuses_a_flat_frame() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = gallery_root(Path(raw))
        flat = root / SIM / "snapshots/demo/flat.ppm"
        flat.parent.mkdir(parents=True, exist_ok=True)
        flat.write_bytes(b"P6\n360 360\n255\n" + bytes([9, 9, 9]) * 360 * 360)
        item = [i for i in gallery_mod.judge(root)["items"] if i["id"] == "flat"][0]
        assert not item["eligible"]
        assert any("种颜色" in line for line in item["problems"]), item["problems"]


def test_gallery_refuses_a_baseline_without_a_sidecar() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = gallery_root(Path(raw))
        write_big_ppm(root / SIM / "snapshots/loose.ppm")
        item = [i for i in gallery_mod.judge(root)["items"] if i["id"] == "loose"][0]
        assert not item["eligible"]
        assert any("旁证" in line for line in item["problems"]), item["problems"]


def test_gallery_refuses_alpha() -> None:
    item = {"kind": "board", "id": "x", "width": 360, "height": 360, "mode": "RGBA",
            "bytes": 1000, "colours": 12, "paint": "abc",
            "thumbnail": {"width": 60, "height": 60, "colours": 12, "dominant": 0.5},
            "record": {}, "error": ""}
    problems = gallery_mod.cover_problems(Path("."), item)
    assert any("alpha" in line for line in problems), problems


def test_gallery_refuses_a_baseline_whose_sidecar_disagrees() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = gallery_root(Path(raw))
        # A sidecar that no longer matches its file is refused: the file was swapped.
        sidecar = root / SIM / "snapshots/app-time.json"
        record = json.loads(sidecar.read_text(encoding="utf-8"))
        record["sha256"] = "0" * 64
        sidecar.write_text(json.dumps(record), encoding="utf-8")
        item = [i for i in gallery_mod.judge(root)["items"] if i["id"] == "app-time"][0]
        assert not item["eligible"]
        assert any("sha256" in line for line in item["problems"]), item["problems"]


def test_gallery_report_is_static_and_fits_budget() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = gallery_root(Path(raw))
        result = gallery_mod.judge(root)
        report = gallery_mod.write_report(root, "out/report", result)
        html = (root / "out/report/index.html").read_text(encoding="utf-8")
        assert "<script" not in html.lower()
        assert "http://" not in html and "https://" not in html
        assert '<img src="frames/' in html
        assert not report["over_budget"], report
        assert report["total_bytes"] <= gallery_mod.MAX_REPORT_BYTES, report
        assert '</html>' in html


def test_check_covers_catches_a_swapped_cover() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = gallery_root(Path(raw))
        result = gallery_mod.judge(root)
        gallery_mod.write_covers(root, "out/report/covers", result)
        assert gallery_mod.check_covers(root, "out/report/covers")["ok"]
        target = root / "out/report/covers/baselines-app-time.png"
        target.write_bytes(png_mod.encode_png(
            360, 360, big_pixels(360, 360, 6)))
        check = gallery_mod.check_covers(root, "out/report/covers")
        assert not check["ok"], check
        assert any("像素" in line for line in check["problems"]), check["problems"]


def test_gallery_cli_writes_and_checks() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = gallery_root(Path(raw))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            assert cli_mod.main(["gallery", "--write", "--root", str(root)]) == 0
            assert cli_mod.main(["gallery", "--check-covers", "--root", str(root)]) == 0
        assert (root / "out/report/index.html").is_file()
        assert "cover" in out.getvalue(), out.getvalue()
        assert (root / "out/report/covers/covers.json").is_file()


def test_brief_drafts_from_a_subject() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        result = brief_mod.draft(root, "demo:ui_sample")
        text = result["text"]
        # The headings are statuscard.py's, not ours: a draft the validator refuses is
        # a draft nobody pastes.
        for section in ("## 这次做完了什么", "## 证据在哪", "## 下一步要你做什么",
                        "## 风险与未验证", "## 四行体检"):
            assert section in text, text
        assert "- Build: NOT RUN" in text, text   # the machine did not look, and says so
        assert "画面：" in text, text             # the reference frame is cited as a frame
        assert "frame:fe07b53dcb01" not in text  # the fixture's own frame, not a guess
        assert len(text.splitlines()) < 40, text


def test_brief_without_records_says_so() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        result = brief_mod.draft(root)
        assert result["source"] == "none", result["source"]
        assert "没有执行记录" in result["text"], result["text"]
        # The batch line is still worth printing: "no records" is not "no work".
        assert "verified" in result["text"], result["text"]


def test_brief_cli_writes_when_asked() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        target = Path(raw) / "card.md"
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            assert cli_mod.main(["brief", "demo:ui_sample", "--out", str(target),
                                 "--root", str(root)]) == 0
        assert target.is_file()
        assert "证据在哪" in target.read_text(encoding="utf-8")
        assert "证据在哪" in out.getvalue()


def sim_record(root: Path, subject: str = "demo:ui_sample", status: str = "PASS",
               frame: dict | None = None) -> Path:
    """A synthetic execution record with actual hashed fixture evidence."""
    path = root / "out" / "records" / "sim" / subject.split(":")[-1] / "receipt.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    log = path.with_name("check.log")
    log.write_text("synthetic simulator check\n", encoding="utf-8")
    path.write_text(json.dumps({
        "schema": "lsdk-execution-record/1",
        "id": "demo-frame-" + subject.split(":")[-1] + "-abc123",
        "executor": "run.py", "run_id": "sim-check-20261130", "kind": "sim",
        "check": "demo-frame", "subject": subject, "acceptance_ids": [],
        "intent_sha256": "0" * 64,
        "started_at": "2026-11-30T14:00:00+00:00",
        "finished_at": "2026-11-30T14:00:01+00:00",
        "status": status, "exit_code": 0 if status == "PASS" else 1,
        "argv": ["sim-demo.exe", "--demo", subject.split(":")[-1]],
        "frame": frame if frame is not None else {
            "w": 360, "h": 360, "sha256": "a" * 64, "id": "frame:aaaaaaaaaaaa",
            "frames": 240},
        "artifacts": [{"path": log.relative_to(root).as_posix(),
                       "size": log.stat().st_size,
                       "sha256": hashlib.sha256(log.read_bytes()).hexdigest(), "role": "log"}],
    }, ensure_ascii=False), encoding="utf-8")
    return path


def test_ask_reads_a_simulation_record() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        sim_record(root)
        answer = ask_mod.answer_for(root, "demo:ui_sample").complete()
        level = next(one for one in answer.levels if one.level == "sim")
        assert level.state == "ok", level
        assert level.frame == "frame:" + "a" * 12, level.frame
        assert level.frames == 240, level.frames
        # The next step stops suggesting the command that just ran.
        assert not any("run.py --check" in step["cmd"] for step in answer.next_steps), \
            answer.next_steps


def test_ask_says_the_host_side_has_no_producer() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        sim_record(root)
        answer = ask_mod.answer_for(root, "demo:ui_sample").complete()
        # A gap that is stated, not hidden and not dressed up as a command.
        assert any("宿主侧" in line for line in answer.missing), answer.missing


def test_brief_drafts_did_from_the_record() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        sim_record(root)
        result = brief_mod.draft(root, "demo:ui_sample")
        assert result["source"] == "records", result["source"]
        assert result["did"][0]["check"] == "demo-frame", result["did"]
        assert result["did"][0]["status"] == "PASS", result["did"]
        # Local time, not UTC with a T in the middle: 14:00Z is not what a person saw.
        assert "2026-11-30" in result["did"][0]["at"], result["did"]


def test_brief_keeps_a_failing_record_as_the_reason() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = make_root(Path(raw))
        sim_record(root, status="FAIL")
        answer = ask_mod.answer_for(root, "demo:ui_sample").complete()
        level = next(one for one in answer.levels if one.level == "sim")
        assert level.state == "fail", level
        assert "FAIL" in (level.note or ""), level.note
        result = brief_mod.draft(root, "demo:ui_sample")
        assert result["did"][0]["status"] == "FAIL", result["did"]


class ReceiptTrustTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="lsdk-receipt-fixture-")
        self.addCleanup(temporary.cleanup)
        self.root = make_root(Path(temporary.name))
        self.path = sim_record(self.root)
        self.record = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, document, path=None):
        target = path or self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document), encoding="utf-8")
        return target

    def level(self, kind="sim"):
        return next(item for item in ask_mod.answer_for(self.root, "demo:ui_sample").levels
                    if item.level == kind)

    def assert_untrusted(self, kind="sim"):
        self.assertNotEqual(self.level(kind).state, "ok")
        for subject in ("", "demo:ui_sample"):
            draft = brief_mod.draft(self.root, subject)
            self.assertFalse(any(item["status"] == "PASS" for item in draft["did"]), draft)
            self.assertTrue(draft["unproven"], draft)

    def checkpoint(self):
        write(self.root, "intent.md", "synthetic intent\n")
        write(self.root, "examples/fixture/source.c", "int source_value = 0;\n")
        write(self.root, "tools/flashtools/flash_cli/specs/identity.json", "{}")
        self.record["intent_sha256"] = evidence.digest(self.root / "intent.md")
        self.plan = {"schema": "lsdk-task-plan/1", "source": evidence.artifact("intent.md", self.root),
                     "request": {}, "recipe": {}, "defaults": {}, "board": {"project": "fixture"},
                     "input_sha256": "b" * 64, "delivery_contract": {}}
        self.directory = self.root / "out" / ("wish-" + self.record["run_id"])
        self.state = {"schema": wish.SCHEMA, "run_id": self.record["run_id"],
                      "intent_sha256": self.record["intent_sha256"], "input_sha256": "b" * 64,
                      "plan": self.plan, "device_id": None, "resource_request": None,
                      "write_interrupted": False, "checks": {}, "receipt_sources": [],
                      "invalidations": [], "retired_records": [],
                      "stages": {name: {"input_sha256": digest, "status": "passed"}
                                 for name, digest in wish._inputs(self.plan, self.root).items()}}
        self.save(self.record)
        reference = evidence.artifact(self.path, self.root)
        self.state["checks"]["fixture"] = {"reusable": True, "stage": "prechecked", "record": reference}
        self.save(self.state, self.directory / "state.json")
        self.addCleanup(mock.patch.stopall)
        self.plan_check = mock.patch.object(wish.task_plan, "validate_plan",
                                           side_effect=lambda plan, **kwargs: plan).start()
        mock.patch.object(wish, "_plan", side_effect=lambda plan, root:
                          wish.task_plan.validate_plan(plan, root=root)).start()

    def fixture_bundle(self):
        write(self.root, "out/bundle/bundle.json", "synthetic bundle\n")
        write(self.root, "out/bundle/firmware.bin", "synthetic package\n")
        manifest = self.root / "out/bundle/bundle.json"
        package = self.root / "out/bundle/firmware.bin"
        self.state["bundle"] = {"path": "out/bundle", "manifest_sha256": evidence.digest(manifest),
                                "package_sha256": evidence.digest(package)}
        self.save(self.state, self.directory / "state.json")
        verifier = mock.patch.object(wish.artifact_bundle, "verify_bundle", side_effect=lambda *args: {
            "ok": True, "certified": True, "run_id": self.state["run_id"],
            "manifest_sha256": evidence.digest(manifest), "package": {"sha256": evidence.digest(package)}}).start()
        return manifest, package, verifier

    def wish_receipt(self):
        self.checkpoint()
        self.envelope = {"schema": wish.RECEIPT_SCHEMA, "run_id": self.state["run_id"],
                         "intent_sha256": self.state["intent_sha256"],
                         "input_sha256": self.state["input_sha256"], "records": [self.record]}
        return self.save(self.envelope, self.directory / "receipt.json")

    def test_six_statuses_keep_their_meaning_in_ask_and_brief(self):
        states = {"PASS": "ok", "FAIL": "fail", "UNKNOWN": "unknown", "BLOCKED": "blocked",
                  "NOT RUN": "not_run", "NOT APPLICABLE": "not_applicable"}
        self.assertEqual(set(states), evidence.STATUSES)
        for status, state in states.items():
            with self.subTest(status=status):
                self.record["status"] = status
                self.record["exit_code"] = 0 if status == "PASS" else None
                self.save(self.record)
                self.assertEqual(self.level().state, state)
                for subject in ("", "demo:ui_sample"):
                    result = brief_mod.draft(self.root, subject)
                    self.assertEqual(result["did"][0]["status"], status)
                    if status != "PASS":
                        self.assertTrue(any(item["state"] == state for item in result["unproven"]), result)

    def test_missing_evidence_is_not_pass(self):
        self.record["artifacts"] = []
        self.save(self.record)
        self.assert_untrusted()

    def test_tampered_evidence_is_not_pass(self):
        write(self.root, self.record["artifacts"][0]["path"], "tampered\n")
        self.assert_untrusted()

    def test_missing_evidence_file_is_not_pass(self):
        self.record["artifacts"][0]["path"] = "out/missing.log"
        self.save(self.record)
        self.assert_untrusted()

    def test_escape_evidence_is_not_pass(self):
        self.record["artifacts"][0]["path"] = "../outside.log"
        self.save(self.record)
        self.assert_untrusted()

    def test_invalid_producer_and_exit_are_not_pass(self):
        for key, value in (("executor", "untrusted.py"), ("exit_code", 1), ("started_at", "yesterday")):
            with self.subTest(key=key):
                self.save(dict(self.record, **{key: value}))
                self.assert_untrusted()

    def test_malformed_json_is_ignored(self):
        self.path.write_bytes(b"\xff")
        self.assertNotEqual(self.level().state, "ok")

    def test_unvalidated_in_memory_record_is_unknown(self):
        record = dict(self.record, _path="out/fixture/receipt.json", _verified=True, _wish_bound=True)
        self.assertEqual(ask_mod.level_from_records([record], "demo:ui_sample", "sim").state, "unknown")
        result = brief_mod.from_records([record])
        self.assertNotEqual(result["did"][0]["status"], "PASS")
        self.assertFalse(result["evidence"])

    def test_old_device_png_is_not_a_device_pass(self):
        self.assertEqual(self.level("device").state, "not_run")

    def test_historical_verified_record_is_labelled_with_identity(self):
        self.assertEqual(self.level().state, "ok")
        self.assertIn(self.record["run_id"], self.level().note)
        self.assertIn("\u5f53\u524d", self.level().note)
        result = brief_mod.draft(self.root)
        self.assertIn(self.record["run_id"], result["text"])
        self.assertIn("\u5f53\u524d", result["text"])

    def test_current_wish_envelope_and_active_record_are_verified(self):
        path = self.wish_receipt()
        self.assertEqual(self.level().state, "ok")
        self.plan_check.assert_called()
        self.assertTrue(any(item["_path"] == path.relative_to(self.root).as_posix()
                            for item in ask_mod.receipts(self.root)))

    def test_wish_envelope_cannot_cross_run_or_intent(self):
        path = self.wish_receipt()
        for key, value in (("run_id", "other-run"), ("intent_sha256", "c" * 64),
                           ("input_sha256", "c" * 64)):
            with self.subTest(key=key):
                self.save(dict(self.envelope, **{key: value}), path)
                self.assert_untrusted()

    def test_wish_receipt_needs_available_checkpoint(self):
        self.save({"schema": wish.RECEIPT_SCHEMA, "run_id": self.record["run_id"],
                   "intent_sha256": self.record["intent_sha256"], "input_sha256": "b" * 64,
                   "records": [self.record]})
        self.assert_untrusted()

    def test_changed_wish_source_invalidates_standalone_record(self):
        self.checkpoint()
        write(self.root, "examples/fixture/source.c", "int source_value = 1;\n")
        self.assert_untrusted()

    def test_changed_wish_intent_invalidates_record(self):
        self.checkpoint()
        write(self.root, "intent.md", "changed intent\n")
        self.assert_untrusted()

    def test_changed_plan_and_input_invalidate_record(self):
        self.checkpoint()
        for field in ("intent_sha256", "input_sha256"):
            with self.subTest(field=field):
                self.save(dict(self.state, **{field: "c" * 64}), self.directory / "state.json")
                self.assert_untrusted()

    def test_invalidated_checkpoint_record_is_not_current(self):
        self.checkpoint()
        self.state["checks"]["fixture"]["reusable"] = False
        self.save(self.state, self.directory / "state.json")
        self.assert_untrusted()

    def test_changed_origin_receipt_invalidates_current_record(self):
        self.checkpoint()
        source = self.save({"records": [self.record]}, self.root / "out/source.json")
        self.state["receipt_sources"] = [evidence.artifact(source, self.root)]
        self.save(self.state, self.directory / "state.json")
        self.save({}, source)
        self.assert_untrusted()

    def test_multiple_runs_cannot_be_selected_by_receipt_mtime(self):
        self.save(dict(self.record, run_id="other-run", id="other-check"),
                  self.root / "out/other/receipt.json")
        self.assertEqual(self.level().state, "unknown")

    def test_current_device_package_and_target_must_match(self):
        self.checkpoint()
        self.state["device_id"] = "usb-" + "d" * 64
        self.state["bundle"] = {"package_sha256": "e" * 64}
        self.record.update(kind="device", executor="vibe.py", device_id="usb-" + "f" * 64,
                           device_binding="flash_verified_this_run", package_sha256="e" * 64)
        self.save(self.record)
        self.state["checks"]["fixture"]["record"] = evidence.artifact(self.path, self.root)
        current = wish._inputs(self.plan, self.root, self.state["device_id"])
        for stage, digest in current.items():
            self.state["stages"][stage]["input_sha256"] = digest
        self.save(self.state, self.directory / "state.json")
        self.assert_untrusted("device")

    def test_changed_bundle_or_package_cannot_keep_current_pass(self):
        self.checkpoint()
        manifest, package, verifier = self.fixture_bundle()
        for target in (manifest, package):
            with self.subTest(target=target.name):
                original = target.read_text(encoding="utf-8")
                self.assertEqual(self.level().state, "ok")
                before = (self.directory / "state.json").read_bytes()
                target.write_text("changed payload\n", encoding="utf-8")
                self.assert_untrusted()
                self.assertEqual(before, (self.directory / "state.json").read_bytes())
                target.write_text(original, encoding="utf-8")
        verifier.assert_called()

    def test_changed_stage_checkpoint_cannot_keep_current_pass(self):
        self.checkpoint()
        checkpoint = self.save({"synthetic": True}, self.directory / "prechecked.json")
        self.state["stages"]["prechecked"]["checkpoint"] = evidence.artifact(checkpoint, self.root)
        self.save(self.state, self.directory / "state.json")
        self.assertEqual(self.level().state, "ok")
        before = (self.directory / "state.json").read_bytes()
        self.save({"synthetic": False}, checkpoint)
        self.assert_untrusted()
        self.assertEqual(before, (self.directory / "state.json").read_bytes())

    def test_running_device_write_is_unknown_without_old_interrupted_flag(self):
        self.checkpoint()
        self.state["stages"]["device_checked"]["status"] = "running"
        self.state["device_operation"] = {"effect": "write"}
        self.save(self.state, self.directory / "state.json")
        before = (self.directory / "state.json").read_bytes()
        self.assert_untrusted()
        self.assertEqual(before, (self.directory / "state.json").read_bytes())

    def test_refresh_is_read_only_and_does_not_execute(self):
        self.checkpoint()
        self.fixture_bundle()
        before = (self.directory / "state.json").read_bytes()
        with mock.patch.object(wish, "_save", side_effect=AssertionError("unexpected write")), \
                mock.patch.object(wish, "_execute", side_effect=AssertionError("unexpected execution")), \
                mock.patch.object(evidence.subprocess, "run", side_effect=AssertionError("unexpected subprocess")):
            self.assertEqual(self.level().state, "ok")
        self.assertEqual(before, (self.directory / "state.json").read_bytes())

    def test_manual_firmware_cannot_hide_behind_matching_package_field(self):
        self.checkpoint()
        self.fixture_bundle()
        self.state["device_id"] = "usb-" + "d" * 64
        for stage, digest in wish._inputs(self.plan, self.root, self.state["device_id"]).items():
            self.state["stages"][stage]["input_sha256"] = digest
        self.record.update(kind="manual", executor="delivery_contract.py", check="manual", argv=[],
                           device_id=self.state["device_id"], device_binding="flash_verified_this_run",
                           package_sha256=self.state["bundle"]["package_sha256"],
                           observation={"action": "synthetic observation", "method": "fixture",
                               "observed_at": self.record["started_at"],
                               "firmware_sha256": self.state["bundle"]["package_sha256"]})
        self.save(self.record)
        self.state["checks"]["fixture"]["record"] = evidence.artifact(self.path, self.root)
        self.save(self.state, self.directory / "state.json")
        self.assertEqual(brief_mod.draft(self.root)["did"][0]["status"], "PASS")
        self.record["observation"]["firmware_sha256"] = "f" * 64
        self.save(self.record)
        self.state["checks"]["fixture"]["record"] = evidence.artifact(self.path, self.root)
        self.save(self.state, self.directory / "state.json")
        self.assert_untrusted()


class BatchTrustTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="lsdk-batch-fixture-")
        self.addCleanup(temporary.cleanup)
        self.root = make_root(Path(temporary.name))
        self.batch = copy.deepcopy(LAST)
        self.batch.update(passed=2, verified_passed=2, failed=[], skipped=[],
                          inputs={"stable": True, "status": "stable_within_scope"})
        for entry in self.batch["gates"]:
            entry.update(exit=0, status="PASS", first_error="")

    def save(self):
        write(self.root, "out/gates/last.json", json.dumps(self.batch))

    def host(self, name="sim build"):
        return next(level for level in ask_mod.answer_for(self.root, "gate:" + name).levels
                    if level.level == "host")

    def test_unstable_input_overrides_zero_exits_everywhere(self):
        for inputs in ({"stable": False}, {"stable": None}, {"stable": "true"}, {"stable": 1}, {}, None):
            with self.subTest(inputs=inputs):
                self.batch["inputs"] = inputs
                self.save()
                self.assertEqual(self.host().state, "unknown")
                self.assertIn("input unstable", self.host().note)
                self.assertEqual(gates_mod.explain(self.batch)["state"], "unknown")
                self.assertEqual(gates_mod.explain(self.batch, "sim build")["state"], "unknown")
                summary = brief_mod.batch_line(self.root)
                self.assertIn("UNKNOWN", summary)
                self.assertIn("input unstable", summary)

    def test_skipped_is_not_run_not_green(self):
        self.batch.update(verified_passed=1, skipped=["sim build"])
        self.batch["gates"][0]["status"] = "SKIPPED"
        self.save()
        self.assertEqual(self.host().state, "not_run")
        self.assertEqual(gates_mod.explain(self.batch, "sim build")["state"], "not_run")
        self.assertNotEqual(gates_mod.explain(self.batch)["state"], "green")
        self.assertIn("SKIPPED: 1", brief_mod.batch_line(self.root))

    def test_top_level_skipped_list_also_blocks_pass(self):
        self.batch["skipped"] = ["sim build"]
        self.save()
        self.assertEqual(self.host().state, "not_run")

    def test_unstable_batch_still_lists_skipped(self):
        self.batch.update(inputs={"stable": False}, skipped=["sim build"], verified_passed=1)
        self.batch["gates"][0]["status"] = "SKIPPED"
        self.save()
        self.assertEqual(self.host().state, "not_run")
        self.assertEqual(gates_mod.explain(self.batch)["state"], "unknown")
        summary = brief_mod.batch_line(self.root)
        self.assertIn("UNKNOWN", summary)
        self.assertIn("SKIPPED: 1", summary)

    def test_legacy_batch_is_historical_not_current_completion(self):
        del self.batch["inputs"]
        self.save()
        self.assertEqual(self.host().state, "unknown")
        self.assertEqual(gates_mod.explain(self.batch)["state"], "unknown")
        self.assertEqual(gates_mod.explain(self.batch, "sim build")["state"], "unknown")
        self.assertIn("unfixed inputs", brief_mod.batch_line(self.root))

    def test_stable_scope_pass_can_be_reported(self):
        self.save()
        self.assertEqual(self.host().state, "ok")
        self.assertEqual(gates_mod.explain(self.batch)["state"], "green")
        self.assertIn("2/2", brief_mod.batch_line(self.root))

    def test_stable_scope_failure_is_not_hidden(self):
        self.batch["gates"][0].update(exit=1, status="FAIL", first_error="fixture failure")
        self.batch.update(passed=1, verified_passed=1, failed=["sim build"])
        self.save()
        self.assertEqual(self.host().state, "fail")
        self.assertEqual(gates_mod.explain(self.batch)["state"], "red")
        self.assertIn("fixture failure", self.host().note)


# -------------------------------------------------------------------------- runner


def main(argv: list[str]) -> int:
    known = {"--ask", "--gates", "--help", "-h"}
    unknown = [word for word in argv if word not in known]
    if unknown or "--help" in argv or "-h" in argv:
        print(__doc__.strip().splitlines()[0])
        print("  --ask    answer building, subjects, exit codes")
        print("  --gates  gate audit, teeth, problems")
        print("  (none)   both")
        return 0 if ("--help" in argv or "-h" in argv) else 2
    ask_tests = [test_frame_id_ignores_header, test_frame_id_rejects_non_ppm,
                 test_answer_has_five_tiers, test_answer_is_deterministic,
                 test_json_is_small_and_portable, test_human_render_asks_four_questions,
                 test_strict_reports_unmet, test_ambiguous_bare_word_lists_candidates,
                 test_unknown_subject_is_not_found, test_gate_answer_reads_last_json,
                 test_gate_without_tooth_says_so, test_capability_answer_links_page,
                 test_plan_not_covered_is_flagged, test_cli_exit_codes,
                 test_cli_json_is_one_object, test_png_round_trip,
                 test_show_writes_a_named_png, test_show_refuses_a_non_page,
                 test_explain_reads_red_and_green, test_explain_without_a_batch,
                 test_explain_unknown_gate, test_why_and_show_via_cli,
                 test_codes_map_every_probe_status, test_redact_hides_machine_details,
                 test_caps_truth_is_clean_on_the_fixture,
                 test_caps_truth_catches_a_frame_without_a_registry_entry,
                 test_caps_truth_catches_a_missing_directory,
                 test_caps_truth_catches_an_unknown_probe_status,
                 test_ask_reports_the_refusal_code, test_caps_cli_prints_a_table,
                 test_png_round_trip_and_bad_input, test_thumbnail_keeps_the_colours,
                 test_gallery_accepts_a_traceable_frame,
                 test_gallery_refuses_a_flat_frame,
                 test_gallery_refuses_a_baseline_without_a_sidecar,
                 test_gallery_refuses_alpha,
                 test_gallery_refuses_a_baseline_whose_sidecar_disagrees,
                 test_gallery_report_is_static_and_fits_budget,
                 test_check_covers_catches_a_swapped_cover,
                 test_gallery_cli_writes_and_checks,
                 test_ask_reads_a_simulation_record,
                 test_ask_says_the_host_side_has_no_producer,
                 test_brief_drafts_did_from_the_record,
                 test_brief_keeps_a_failing_record_as_the_reason,
                 test_brief_drafts_from_a_subject,
                 test_brief_without_records_says_so,
                 test_brief_cli_writes_when_asked]
    gate_tests = [test_audit_counts_gates_and_teeth, test_problems_find_dead_tooth_and_duplicate,
                  test_problems_clean_on_fixture]
    chosen = ask_tests if "--ask" in argv else gate_tests if "--gates" in argv else ask_tests + gate_tests
    failed = 0
    for test in chosen:
        try:
            test()
        except Exception as broken:                    # noqa: BLE001 - report, keep going
            failed += 1
            print("[FAIL] %s: %s: %s" % (test.__name__, type(broken).__name__, broken))
        else:
            print("[ok]   %s" % test.__name__)
    total = len(chosen)
    test_cases = (BatchTrustTests,) if "--gates" in argv else (ReceiptTrustTests, BatchTrustTests)
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(test_case)
                               for test_case in test_cases)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    total += result.testsRun
    failed += len(result.failures) + len(result.errors)
    print("[lsdk] %d/%d tests passed" % (total - failed, total))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
