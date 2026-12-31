#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The only entry point: one verb per question.

    python .agents/tools/lsdk/cli.py ask demo:pomodoro          # four questions, human
    python .agents/tools/lsdk/cli.py ask demo:pomodoro --json   # the same, machine-readable
    python .agents/tools/lsdk/cli.py ask pomodoro --digest      # twenty lines, no sources
    python .agents/tools/lsdk/cli.py ask gate:"sim demo scene"  # what this gate guards
    python .agents/tools/lsdk/cli.py gates --audit              # 99 gates, 42 sim, 13 teeth
    python .agents/tools/lsdk/cli.py why                        # why the last batch is red
    python .agents/tools/lsdk/cli.py show demo:pomodoro         # its reference frame as a PNG

`ask` answers even when the answer is "no": exit 0 means "this call produced an
answer", not "the subject is fine". `--strict` is the other convention, for gates:
then any tier that is not `ok` (and not `not_applicable`) exits 1.

Exit codes: 0 an answer (or a clean audit), 1 the subject is unknown or ambiguous, or
--strict found a tier that is not ok, 2 an argument or environment problem.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lsdk import ask as ask_mod            # noqa: E402 - after the sys.path fix
from lsdk import brief as brief_mod        # noqa: E402
from lsdk import caps as caps_mod          # noqa: E402
from lsdk import gallery as gallery_mod    # noqa: E402
from lsdk import gates as gates_mod        # noqa: E402
from lsdk import show as show_mod          # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python .agents/tools/lsdk/cli.py",
        description="Ask where a thing stands, and read the gate table. Read-only.",
        epilog="exit 0 answered, 1 unknown/ambiguous/strict failure, 2 usage")
    sub = parser.add_subparsers(dest="verb")

    ask_cmd = sub.add_parser("ask", help="answer the four questions about one subject")
    ask_cmd.add_argument("subject", help="demo:<page> | cap:<name> | gate:<name> | plan:<file> | a bare word")
    ask_cmd.add_argument("--json", action="store_true", help="the answer as lsdk-answer/1 (<=4 KB)")
    ask_cmd.add_argument("--digest", action="store_true", help="the human form without the sources line")
    ask_cmd.add_argument("--strict", action="store_true",
                         help="exit 1 unless every tier is ok or not_applicable")
    ask_cmd.add_argument("--root", default=str(ROOT), help="repository root (default: this checkout)")
    ask_cmd.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)

    gates_cmd = sub.add_parser("gates", help="the gate table and the last batch result")
    gates_cmd.add_argument("--audit", action="store_true", help="name, rail, seconds, teeth, script")
    gates_cmd.add_argument("--check", action="store_true",
                           help="duplicate names, missing scripts, teeth that guard nothing")
    gates_cmd.add_argument("--last", action="store_true", help="the last complete batch, as JSON")
    gates_cmd.add_argument("--json", action="store_true", help="the audit as JSON")

    why_cmd = sub.add_parser("why", help="why is this red, from the last complete batch")
    why_cmd.add_argument("name", nargs="?", help="a gate name (or part of one); omit for all")
    why_cmd.add_argument("--json", action="store_true")
    why_cmd.add_argument("--root", default=str(ROOT), help="repository root")

    show_cmd = sub.add_parser("show", help="look at a page: its reference frame as a PNG")
    show_cmd.add_argument("subject", help="demo:<page> or a bare page name")
    show_cmd.add_argument("--mode", choices=("png", "text"), default="png")
    show_cmd.add_argument("--out", default="out/frames", help="where the PNG is written")
    show_cmd.add_argument("--json", action="store_true")
    show_cmd.add_argument("--root", default=str(ROOT), help="repository root")

    caps_cmd = sub.add_parser("caps", help="what links, what refuses: one row per page")
    caps_cmd.add_argument("--audit", action="store_true", help="also print the notes")
    caps_cmd.add_argument("--check", action="store_true",
                          help="exit 1 when the registry, frames, probe and table disagree")
    caps_cmd.add_argument("--json", action="store_true")
    caps_cmd.add_argument("--root", default=str(ROOT), help="repository root")

    gallery_cmd = sub.add_parser("gallery", help="every real frame on one page")
    gallery_cmd.add_argument("--write", action="store_true",
                             help="write out/report/index.html and the covers")
    gallery_cmd.add_argument("--check-covers", action="store_true",
                             help="recompute the six cover rules from the published files")
    gallery_cmd.add_argument("--covers", default="out/report/covers",
                             help="where covers live")
    gallery_cmd.add_argument("--json", action="store_true")
    gallery_cmd.add_argument("--root", default=str(ROOT), help="repository root")

    brief_cmd = sub.add_parser("brief", help="draft the four-section status card")
    brief_cmd.add_argument("subject", nargs="?", default="", help="optional subject")
    brief_cmd.add_argument("--out", default="", help="write the draft here instead of stdout")
    brief_cmd.add_argument("--json", action="store_true")
    brief_cmd.add_argument("--root", default=str(ROOT), help="repository root")
    return parser


def run_ask(args) -> int:
    root = Path(args.root).resolve()
    if not (root / ".agents").is_dir():
        print("not a repository root: %s" % root, file=sys.stderr)
        return 2
    try:
        answer = ask_mod.answer_for(root, args.subject)
    except ask_mod.NotFound as missing:
        print("[ask] %s" % missing, file=sys.stderr)
        if missing.candidates:
            print("[ask] candidates: %s" % ", ".join(missing.candidates[:12]),
                  file=sys.stderr)
        return 1
    except ValueError as broken:
        # A budget overrun is a bug in the answer, not a problem with the question.
        print("[ask] %s" % broken, file=sys.stderr)
        return 2

    if args.json:
        try:
            print(answer.to_json())
        except ValueError as broken:
            print("[ask] %s" % broken, file=sys.stderr)
            return 2
    else:
        text = answer.render()
        if args.digest:
            text = "\n".join(line for line in text.splitlines()
                             if not line.strip().startswith("sources:"))
        print(text)

    if args.strict and answer.unmet():
        print("[ask] strict: %s not ok" % ", ".join(
            "%s=%s" % (level.level, level.state) for level in answer.unmet()),
            file=sys.stderr)
        return 1
    return 0


def run_why(args) -> int:
    root = Path(args.root).resolve()
    last = gates_mod.load_last(root / "out" / "gates" / "last.json")
    result = gates_mod.explain(last, args.name)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("\n".join(result["lines"]))
    return 1 if result["state"] in ("no-batch", "unknown-gate") else 0


def run_show(args) -> int:
    root = Path(args.root).resolve()
    try:
        if args.mode == "text":
            answer = ask_mod.answer_for(root, args.subject)
            print(answer.to_json() if args.json else answer.render())
            return 0
        result = show_mod.show_png(root, args.subject, args.out)
    except ask_mod.NotFound as missing:
        print("[show] %s" % missing, file=sys.stderr)
        if missing.candidates:
            print("[show] candidates: %s" % ", ".join(missing.candidates[:12]),
                  file=sys.stderr)
        return 1
    except (ValueError, OSError) as broken:
        print("[show] %s" % broken, file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
          else show_mod.render(result))
    return 0


def run_caps(args) -> int:
    root = Path(args.root).resolve()
    result = caps_mod.truth(root)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(caps_mod.render(result))
    for line in result["problems"]:
        print("PROBLEM " + line)
    if args.audit:
        for line in result["notes"]:
            print("note    " + line)
    return 1 if (args.check and result["problems"]) else 0


def run_gallery(args) -> int:
    root = Path(args.root).resolve()
    result = gallery_mod.judge(root)
    if args.check_covers:
        check = gallery_mod.check_covers(root, args.covers)
        if args.json:
            print(json.dumps(check, ensure_ascii=False, indent=2))
        else:
            for line in check["problems"]:
                print("[covers] " + line)
            print("[covers] %d 张封面：%s" % (check["covers"],
                                             "全过" if check["ok"] else "有违规"))
        return 0 if check["ok"] else 1
    report = {"path": "out/report/index.html", "bytes": 0, "image_bytes": 0,
              "total_bytes": 0, "limit": gallery_mod.MAX_REPORT_BYTES,
              "over_budget": False}
    covers = {"directory": args.covers, "files": [], "index": ""}
    if args.write:
        report = gallery_mod.write_report(root, gallery_mod.REPORT_DIR, result)
        covers = gallery_mod.write_covers(root, args.covers, result)
    if args.json:
        print(json.dumps({"schema": "lsdk-gallery/1", "gallery": result,
                          "report": report, "covers": covers},
                         ensure_ascii=False, indent=2))
        return 0
    print(gallery_mod.render(result))
    if args.write:
        print("report  %s  %d B（图 %d B，上限 %d）"
              % (report["path"], report["bytes"], report["image_bytes"], report["limit"]))
        print("covers  %d 张 → %s" % (len(covers["files"]), covers["directory"]))
        if report["over_budget"]:
            print("[covers] 报告 %d B 超过 %d B" % (report["total_bytes"], report["limit"]))
            return 1
    return 0


def run_brief(args) -> int:
    root = Path(args.root).resolve()
    try:
        result = brief_mod.draft(root, args.subject)
    except ask_mod.NotFound as missing:
        print(str(missing))
        if missing.candidates:
            print("candidates: %s" % ", ".join(missing.candidates[:8]))
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result["text"])
    if args.out:
        Path(args.out).write_text(result["text"] + "\n", encoding="utf-8")
    if result["source"] == "none":
        print("[brief] 没有执行记录：上面只有上一批，四个段里三处是空的", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.verb == "gates":
        forward = [flag for flag in ("--audit", "--check", "--last", "--json",
                                     "--help") if getattr(args, flag.strip("-"), False)]
        return gates_mod.main(forward or ["--audit"])
    if args.verb == "ask":
        return run_ask(args)
    if args.verb == "why":
        return run_why(args)
    if args.verb == "show":
        return run_show(args)
    if args.verb == "caps":
        return run_caps(args)
    if args.verb == "gallery":
        return run_gallery(args)
    if args.verb == "brief":
        return run_brief(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
