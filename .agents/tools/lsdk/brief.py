#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A status card, drafted from the records instead of from memory.

The four-section card (what I did / where the evidence is / next / what is not proven)
is still written by a person - the machine does not get to decide what mattered. But
three of its four sections are already sitting in files this repo keeps: execution
records, the frames they name, and the answers `ask` gives. Retyping them is where a
card stops matching the tree (B7), so this prints a draft and refuses to write anything
unless `--out` says where.

What it will NOT do: fill the `health` lines. Those must come from looking at a real
run; a machine-written "all good" is the exact failure this whole package exists to
prevent.

Two sources, in order:

  * `out/**/receipt.json` with schema `lsdk-execution-record/1` - the real thing, once
    the producers write them (S1);
  * nothing at all - in which case the draft says so and falls back to the batch result,
    because "no records" and "no work" are different sentences.

Exit codes: 0 draft printed, 1 nothing to draft from, 2 bad arguments.
"""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lsdk import answer as answer_mod     # noqa: E402 - after the sys.path fix
from lsdk import ask as ask_mod           # noqa: E402

ROOT = Path(__file__).resolve().parents[3]

MAX_DID = 5
MAX_NEXT = 2
LEVEL_LABEL = answer_mod.LEVEL_LABEL


def batch_line(root: Path) -> str:
    """One line about the last complete batch, or "" when there is none."""
    path = root / "out" / "gates" / "last.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    ran, passed = data.get("ran"), data.get("passed")
    if ran is None or passed is None:
        return ""
    verified, skipped = ask_mod.gates_mod.batch_counts(data)
    return "%s：%s · %d/%d verified · SKIPPED: %d · %.1f s" % (
        data.get("at", "上一批"), ask_mod.gates_mod.input_note(data), verified, ran,
        skipped, float(data.get("seconds") or 0))


def _when(value: str) -> str:
    """A timestamp a person reads: local time, minute precision.

    Records carry UTC with an offset (the schema requires a timezone), and a card that
    says 14:12 for something done at 22:12 is worse than no timestamp at all.
    """
    try:
        moment = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value[:16].replace("T", " ")
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%Y-%m-%d %H:%M")


def from_records(records: list[dict]) -> dict:
    """The four sections, from execution records alone."""
    did, evidence, next_steps, unproven = [], [], [], []
    for record in records[:MAX_DID]:
        did.append({
            "check": record.get("check") or record.get("subject") or "?",
            "status": ask_mod.record_status(record),
            "at": _when(record.get("at") or record.get("started_at") or ""),
            "run_id": record.get("run_id", ""),
            "intent_sha256": record.get("intent_sha256", ""),
            "scope": "对应 wish 输入已核对" if record.get("_wish_bound") else "未确认当前 wish 输入",
        })
        if ask_mod.record_status(record) == "UNKNOWN" and not isinstance(record, ask_mod._VerifiedRecord):
            continue
        for artifact in record.get("artifacts") or []:
            path = artifact.get("path") if isinstance(artifact, dict) else str(artifact)
            if not path:
                continue
            evidence.append({"path": path,
                             "frame": (artifact.get("frame") if isinstance(artifact, dict)
                                       else None) or record.get("frame")})
    for record in records:
        status = ask_mod.record_status(record)
        if status != "PASS" or not record.get("_wish_bound"):
            unproven.append({"level": record.get("kind", "?"),
                             "state": ask_mod.RECORD_STATES[status] if status != "PASS" else "unknown",
                             "note": record.get("_validation_error") or (
                                 "记录里是 " + status if status != "PASS" else "历史记录，未确认当前 wish 输入")})
        for level in record.get("levels") or []:
            if isinstance(level, dict) and level.get("state") in ("unknown", "not_run"):
                unproven.append({"level": level.get("level", "?"),
                                 "state": level.get("state"),
                                 "subject": record.get("subject", "")})
    return {"did": did, "evidence": evidence, "next": next_steps,
            "unproven": unproven, "source": "records"}


def from_subject(root: Path, subject: str) -> dict:
    """One `ask` answer, plus the records that answer is standing on.

    The answer knows there *is* evidence (a level came from a record); the records know
    what was done. So "did" comes from the records when they exist, and the answer
    supplies the three sections it is actually the source of: where the evidence is, what
    is missing, and which levels never got a conclusion.
    """
    answer = ask_mod.answer_for(root, subject).complete().trim()
    mine = [record for record in ask_mod.receipts(root)
            if record.get("subject") == answer.subject]
    if mine:
        collected = from_records(mine)
        did = collected["did"]
    else:
        did = [{"check": "没有执行记录：下面只有能力表与产物", "status": "", "at": ""}]
    evidence = []
    for level in answer.levels:
        if level.source:
            evidence.append({"path": level.source, "frame": level.frame,
                             "level": level.level})
    next_steps = [{"why": step["why"], "cmd": step["cmd"]}
                  for step in answer.next_steps[:MAX_NEXT]]
    unproven = [{"level": level.level, "state": level.state,
                 "note": level.note} for level in answer.levels
                if level.state != "ok"]
    if mine:
        unproven.extend(collected["unproven"])
    return {"did": did, "evidence": evidence, "next": next_steps,
            "unproven": unproven, "source": "records" if mine else "answer",
            "subject": answer.subject, "runs": answer.runs}


def draft(root: Path, subject: str = "") -> dict:
    """The draft, as data. `text` is what a person pastes and then edits."""
    if subject:
        result = from_subject(root, subject)
    else:
        records = ask_mod.receipts(root)
        result = (from_records(records) if records
                  else {"did": [], "evidence": [], "next": [],
                        "unproven": [{"level": "host", "state": "unknown", "note": "没有已验证执行记录"}],
                        "source": "none"})
    result["schema"] = "lsdk-brief/1"
    result["batch"] = batch_line(root)
    result["text"] = render(result)
    return result


def render(result: dict) -> str:
    """The card's own grammar: `statuscard.py` decides what a card looks like.

    Headings and evidence labels are copied from that tool, not invented here - a draft
    the validator refuses is a draft nobody uses, and the whole point is to stop
    retyping a card that already exists in pieces.
    """
    title = result.get("subject") or "执行记录（未指定当前愿望）"
    lines = ["# 状态卡：%s" % title, "", "## 这次做完了什么", ""]
    if result["did"]:
        for item in result["did"][:MAX_DID]:
            lines.append("- %s%s%s" % (item["check"],
                                        ("：" + item["status"]) if item["status"] else "",
                                        ("（%s）" % item["at"]) if item["at"] else ""))
            if item.get("run_id"):
                lines.append("  Run: %s · Intent: %s · %s" % (
                    item["run_id"], item.get("intent_sha256", ""), item.get("scope", "")))
    else:
        lines.append("- 没有执行记录（out/**/receipt.json 里没有 lsdk-execution-record/1）")
        if result.get("batch"):
            lines.append("- 上一批：%s" % result["batch"])
    lines.append("")
    lines.append("## 证据在哪")
    lines.append("")
    if result["evidence"]:
        for item in result["evidence"][:MAX_DID]:
            frame = item.get("frame")
            level = ("（%s 级）" % item["level"]) if item.get("level") else ""
            label = "画面" if frame else "文件"
            where = ("`%s` %s" % (item["path"], frame)) if frame else ("`%s`" % item["path"])
            lines.append("- %s：%s%s" % (label, where, level))
    else:
        lines.append("- 没有可指的产物：这一条还只是主张")
    lines.append("")
    lines.append("## 下一步要你做什么")
    lines.append("")
    if result["next"]:
        for item in result["next"][:MAX_NEXT]:
            lines.append("- 确认 %s：`%s`" % (item["why"], item["cmd"]))
    else:
        lines.append("- 无（没有非 ok 的层，或没有答案可读）")
    lines.append("")
    lines.append("## 风险与未验证")
    lines.append("")
    if result["unproven"]:
        for item in result["unproven"]:
            label = LEVEL_LABEL.get(item["level"], item["level"])
            note = item.get("note") or item.get("subject") or ""
            lines.append("- %s：%s%s" % (label, item["state"],
                                         ("（%s）" % note) if note else ""))
    else:
        lines.append("- 仅汇总上述已验证记录，不代表五层齐全或本轮交付完成")
    lines.append("")
    # The four health lines are a *template*, not an answer: NOT RUN is what the
    # machine actually knows, and it is the card's own vocabulary for "nobody looked".
    # A person replaces them after looking; a machine that wrote PASS would be the
    # exact failure this section exists to prevent.
    lines.append("## 四行体检")
    lines.append("")
    lines.append("- Build: NOT RUN")
    lines.append("- Host tests: NOT RUN")
    lines.append("- Device tests: NOT RUN")
    unverified = ("、".join(LEVEL_LABEL.get(item["level"], item["level"])
                            for item in result["unproven"]) or "无")
    lines.append("- Unverified: %s" % unverified)
    lines.append("")
    lines.append("> 草稿：`health` 四行是人填的，机器只写了 NOT RUN（它确实没验）；"
                 "别把 NOT RUN 改成 PASS 除非你真的看着它跑过。")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--help" in argv or "-h" in argv:
        print("brief: draft the four-section status card from what the repo already knows")
        print("  brief [subject]   a demo:/cap:/gate:/plan: subject, or nothing for records")
        print("  --out FILE        write the draft there (default: stdout)")
        print("  --json            the draft as lsdk-brief/1")
        return 0
    subject = ""
    out = ""
    as_json = "--json" in argv
    rest = list(argv)
    for flag in ("--json", "--help", "-h"):
        while flag in rest:
            rest.remove(flag)
    if "--out" in rest:
        index = rest.index("--out")
        if index + 1 >= len(rest):
            print("--out needs a path", file=sys.stderr)
            return 2
        out = rest[index + 1]
        del rest[index:index + 2]
    if rest:
        subject = rest[0]
    try:
        result = draft(ROOT, subject)
    except ask_mod.NotFound as missing:
        print(str(missing), file=sys.stderr)
        if missing.candidates:
            print("candidates: %s" % ", ".join(missing.candidates[:8]), file=sys.stderr)
        return 1
    if result["source"] == "none" and not subject:
        # Nothing to draft from is an answer, not an error - but it must not look like
        # a card that says "no work was needed".
        print(result["text"])
        if out:
            Path(out).write_text(result["text"] + "\n", encoding="utf-8")
        print("[brief] 没有执行记录可依，草稿里只有上一批与空段" , file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(result["text"])
    if out:
        Path(out).write_text(result["text"] + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
