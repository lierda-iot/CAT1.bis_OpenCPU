#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Answer "where is this thing" from artifacts that already exist. Read-only.

The four questions are fixed - runs / proven / missing / next - because the sixth
place the same fact gets written down is always "in a reply to someone who asked".
Collecting them in one place is the whole point of this module; running anything to
answer is not, and would turn one question into a 400-second rebuild.

What it reads (all of it already on disk, none of it re-derived):

    examples/L_CT4IT02_1698W/sim/tools/run.py        the DEMOS registry (3 pages)
    examples/L_CT4IT02_1698W/sim/demo_probe.json     what the linker said, per module
    examples/L_CT4IT02_1698W/sim/snapshots/demo/     reference frames + device frames
    docs/product/capabilities.md                     the declared capability table
    .agents/tools/gates/check_all.py                               the gate table
    out/gates/last.json                              the last complete batch
    out/**/receipt.json                              execution records (S1 writes these)

Nothing here decides whether a claim is true. It reports which tier has which evidence
and, when a tier is empty, why - so the reader can go and fill it.

Exit codes: 0 an answer was produced (even when the answer is "no"), 1 the subject is
not unique or does not exist, 2 an argument or environment problem.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from product import evidence

from . import answer as answer_mod
from . import codes as codes_mod
from . import gates as gates_mod
from . import png as png_mod

SIM = "examples/L_CT4IT02_1698W/sim"
REGISTRY = SIM + "/tools/run.py"
PROBE = SIM + "/demo_probe.json"
REFERENCE_DIR = SIM + "/snapshots/demo"
DEVICE_DIR = SIM + "/snapshots/demo/device"
DEMO_SRC = "examples/L_CT4IT02_1698W/demo/src"
CAPABILITIES = "docs/product/capabilities.md"
PLANS_DIR = "docs/internal/plans"

DEMOS_RE = re.compile(r"^DEMOS\s*=\s*\(([^)]*)\)", re.M)
PAGE_RE = re.compile(r"`(demo_[a-z0-9_]+)`")
RECORD_STATES = {"PASS": "ok", "FAIL": "fail", "UNKNOWN": "unknown",
                 "BLOCKED": "blocked", "NOT RUN": "not_run",
                 "NOT APPLICABLE": "not_applicable"}


class _VerifiedRecord(dict):
    """An in-memory receipt that passed this collection's validation."""


def record_status(record: dict) -> str:
    return record["status"] if isinstance(record, _VerifiedRecord) else "UNKNOWN"


class NotFound(LookupError):
    """The subject does not exist. Exit 1, with candidates when there are any."""

    def __init__(self, message: str, candidates: list[str] | None = None):
        super().__init__(message)
        self.candidates = candidates or []


# ---------------------------------------------------------------------------- facts


def read_text(root: Path, relative: str) -> str:
    path = root / relative
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def demo_names(root: Path) -> list[str]:
    """The pages `run.py --demo` accepts, parsed from the registry line.

    Parsed rather than imported: importing run.py builds argv and reads a config, and
    this must work on a tree where the simulator has never been built.
    """
    match = DEMOS_RE.search(read_text(root, REGISTRY))
    if not match:
        return []
    return re.findall(r'"([a-z0-9_]+)"', match.group(1))


def probe_table(root: Path) -> dict:
    raw = read_text(root, PROBE)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def page_exists(root: Path, page: str) -> bool:
    """Does anything in the tree claim this page exists?

    Four independent witnesses: the registry, the demo directory, a host reference
    frame, a board frame. A page the probe measured but nobody can run still exists -
    "not wired" and "not there" are different answers and only the second one is a typo.
    """
    return (page in demo_names(root) or (root / DEMO_SRC / ("demo_" + page)).is_dir()
            or reference_frame(root, page) is not None or bool(device_frames(root, page)))


def reference_frame(root: Path, page: str) -> Path | None:
    path = root / REFERENCE_DIR / (page + ".ppm")
    return path if path.is_file() else None


def device_frames(root: Path, page: str) -> list[Path]:
    directory = root / DEVICE_DIR
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.glob(page + "*.png") if path.is_file())


# The pixel-level parsers live in png.py (one parser for the whole package: the frame
# id, `show`'s PNG and `gallery`'s colour count all have to agree about the pixels).
read_ppm = png_mod.read_ppm
frame_id_of_ppm = png_mod.frame_id_of_ppm


def capability_rows(root: Path) -> list[list[str]]:
    """The `| 能力 | 开关 | ... |` table, as lists of cells, header excluded."""
    rows = []
    for line in read_text(root, CAPABILITIES).splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 4 or cells[0] in ("能力（用户看到的）",) or set(cells[0]) <= {"-"}:
            continue
        rows.append(cells)
    return rows


def page_of_row(cells: list[str]) -> str | None:
    """The demo directory a capability row points at, if it points at one."""
    for cell in cells:
        match = PAGE_RE.search(cell)
        if match:
            return match.group(1)[len("demo_"):]
    return None


def _wish_context(root: Path, run_id: str, cache: dict):
    """Recheck an available checkpoint without calling wish status or any executor."""
    if run_id in cache:
        state, error = cache[run_id]
        if error:
            raise evidence.EvidenceError(error)
        return state
    try:
        path = evidence.inside("out/wish-" + run_id + "/state.json", root, False)
        state = None
        if path.exists():
            from product import wish
            state, _directory = wish._load(root, run_id)
            plan = state["plan"]
            if (state["intent_sha256"] != plan["source"]["sha256"] or
                    state["input_sha256"] != plan["input_sha256"] or
                    evidence.digest(evidence.inside(plan["source"]["path"], root)) != state["intent_sha256"]):
                raise evidence.EvidenceError("wish intent or input changed")
            before = evidence.canonical_digest(state)
            wish._refresh(state, root, plan=plan)
            if before != evidence.canonical_digest(state) or state.get("write_interrupted"):
                raise evidence.EvidenceError("wish inputs, checkpoint, bundle or device operation are no longer reusable")
            state["_active"] = {evidence.canonical_digest(record) for record in wish._records(state, root)}
        cache[run_id] = (state, "")
        return state
    except (OSError, ValueError, KeyError, TypeError) as exc:
        cache[run_id] = (None, evidence.scrub(str(exc), root))
        raise evidence.EvidenceError(cache[run_id][1]) from exc


def _untrusted(record: dict, reason: str) -> dict:
    """Keep a failed validation visible, but never expose its purported evidence."""
    result = {key: record.get(key, "") for key in
              ("id", "run_id", "intent_sha256", "subject", "kind", "check", "_path")}
    result.update(status="UNKNOWN", artifacts=[], _validation_error=" ".join(reason.split()))
    return result


def receipts(root: Path) -> list[dict]:
    """Bounded receipt discovery; failed verification is UNKNOWN, never PASS."""
    found = []
    contexts, rejected_runs = {}, {}
    base = root / "out"
    if not base.is_dir():
        return found
    for path in sorted(base.glob("**/receipt.json"), key=lambda p: p.stat().st_mtime,
                       reverse=True)[:200]:
        try:
            data = json.loads(evidence.inside(path, root).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if data.get("schema") not in {evidence.SCHEMA, "lsdk-wish-receipt/1"}:
            continue
        envelope = data if data.get("schema") == "lsdk-wish-receipt/1" else None
        records = data.get("records", []) if envelope is not None else [data]
        if not isinstance(records, list):
            continue
        for raw in records:
            if not isinstance(raw, dict):
                continue
            record = dict(raw, _path=path.relative_to(root).as_posix())
            try:
                evidence.validate_record(raw, root,
                    run_id=envelope["run_id"] if envelope is not None else None,
                    intent_sha256=envelope["intent_sha256"] if envelope is not None else None)
                state = _wish_context(root, raw["run_id"], contexts)
                if envelope is not None:
                    if state is None or any(envelope[key] != state[key] for key in
                                            ("run_id", "intent_sha256", "input_sha256")):
                        raise evidence.EvidenceError("wish receipt does not match its checkpoint")
                if path.parent.name.startswith("wish-") and path.parent.parent == base:
                    if path.parent.name != "wish-" + raw["run_id"] or state is None:
                        raise evidence.EvidenceError("receipt belongs to another wish directory")
                if state is not None:
                    if (raw["intent_sha256"] != state["intent_sha256"] or
                            evidence.canonical_digest(raw) not in state["_active"] or
                            raw.get("input_sha256", state["input_sha256"]) != state["input_sha256"]):
                        raise evidence.EvidenceError("record is not active in this wish run and intent")
                if raw["status"] == "PASS" and raw["kind"] in {"device", "manual", "visual"}:
                    firmware = (raw.get("observation", {}).get("firmware_sha256") if raw["kind"] == "manual"
                                else raw.get("package_sha256"))
                    if (not state or state.get("write_interrupted") or not state.get("device_id") or
                            raw.get("device_id") != state["device_id"] or
                            not (state.get("bundle") or {}).get("package_sha256") or
                            firmware != state["bundle"]["package_sha256"] or
                            raw.get("package_sha256", firmware) != firmware or
                            raw.get("device_binding") != "flash_verified_this_run"):
                        raise evidence.EvidenceError("device target or package is not bound to this wish")
                record.update(_verified=True, _wish_bound=state is not None)
                record = _VerifiedRecord(record)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                reason = evidence.scrub(str(exc), root)
                record = _untrusted(record, reason)
                if isinstance(raw.get("run_id"), str):
                    rejected_runs[raw["run_id"]] = reason
            found.append(record)
    return [_untrusted(record, rejected_runs[record["run_id"]])
            if isinstance(record.get("run_id"), str) and record["run_id"] in rejected_runs
            else record for record in found]


def level_from_records(records, subject: str, kind: str) -> answer_mod.Level | None:
    if set(RECORD_STATES) != evidence.STATUSES:
        raise ValueError("execution statuses need an explicit display policy")
    matching = [record for record in records if record.get("subject") == subject and record.get("kind") == kind]
    if not matching:
        return None
    if len({(str(record.get("run_id")), str(record.get("intent_sha256"))) for record in matching}) != 1:
        return answer_mod.Level(kind, "unknown", note="存在多轮 run/intent 记录，无法确认当前愿望")
    priority = ("FAIL", "BLOCKED", "UNKNOWN", "NOT RUN", "NOT APPLICABLE", "PASS")
    record = min(matching, key=lambda item: priority.index(record_status(item)))
    if not isinstance(record, _VerifiedRecord):
        return answer_mod.Level(kind, "unknown", note="记录未验证：" + record.get("_validation_error", "未校验"))
    frame = record.get("frame")
    note = "记录里是 %s；Run %s；Intent %s；%s" % (
        record["status"], record["run_id"], record["intent_sha256"],
        "已核对对应 wish 输入" if record.get("_wish_bound") else "历史记录，未确认当前 wish 输入")
    return answer_mod.Level(kind, RECORD_STATES[record["status"]],
        source=record["_path"] + "#" + record["id"], note=note,
        frame="frame:" + frame["sha256"][:12] if isinstance(frame, dict) and frame.get("sha256") else None,
        frames=frame.get("frames") if isinstance(frame, dict) else None)


# ------------------------------------------------------------------------- subjects


@dataclass
class Resolution:
    kind: str                       # demo | cap | gate | plan
    value: str
    candidates: list[str] = field(default_factory=list)


def resolve(root: Path, text: str) -> Resolution:
    """Decide what a subject string means, or refuse to.

    Explicit prefixes never fuzzy-match. A bare word is tried as a page, then a gate,
    then a capability, then a plan - and if one class yields several names, the caller
    gets the list instead of a guess. Guessing here would make the tool's answer depend
    on table order, which is the kind of silent wrongness this file exists to avoid.
    """
    text = text.strip()
    if not text:
        raise NotFound("empty subject")
    if ":" in text:
        prefix, value = text.split(":", 1)
        prefix = prefix.strip().lower()
        value = value.strip()
        if prefix == "demo":
            return Resolution("demo", value[len("demo_"):] if value.startswith("demo_") else value)
        if prefix == "cap":
            return Resolution("cap", value)
        if prefix == "gate":
            return Resolution("gate", value)
        if prefix == "plan":
            return Resolution("plan", value)
        raise NotFound("unknown subject prefix %r (demo: cap: gate: plan:)" % (prefix,))

    names = demo_names(root)
    exact = [name for name in names if name == text]
    if exact:
        return Resolution("demo", exact[0])
    prefixed = [name for name in names if text in name]
    if len(prefixed) == 1:
        return Resolution("demo", prefixed[0])
    if len(prefixed) > 1:
        return Resolution("demo", "", candidates=sorted(prefixed))

    gate_names = [name for name, _argv in gates_mod.load_gates(root / ".agents" / "tools" / "gates" / "check_all.py")]
    hits = [name for name in gate_names if text in name]
    if len(hits) == 1:
        return Resolution("gate", hits[0])
    if len(hits) > 1:
        return Resolution("gate", "", candidates=sorted(hits))

    rows = [cells for cells in capability_rows(root) if text in cells[0]]
    if len(rows) == 1:
        return Resolution("cap", rows[0][0])
    if len(rows) > 1:
        return Resolution("cap", "", candidates=[cells[0][:24] for cells in rows])

    plans = [path.name for path in (root / PLANS_DIR).glob("*.md") if text in path.name]
    if len(plans) == 1:
        return Resolution("plan", plans[0])
    if len(plans) > 1:
        return Resolution("plan", "", candidates=sorted(plans))
    raise NotFound("no page, gate, capability or plan matches %r" % (text,),
                   candidates=sorted(names) + gate_names[:6])


# -------------------------------------------------------------------------- answers


def answer_demo(root: Path, page: str, records=None) -> answer_mod.Answer:
    names = demo_names(root)
    records = receipts(root) if records is None else records
    frames = device_frames(root, page)
    probe = probe_table(root).get("demo_" + page, {})
    verdict = codes_mod.refusal(probe)
    wired = page in names

    answer = answer_mod.Answer("demo:" + page, runs="", levels=[])
    answer.route = ("both" if wired and frames else "sim" if wired
                    else "device" if frames else "none")
    answer.runs = "sim %s（注册表 %d 页） · device %s" % (
        "本页在" if wired else "本页不在", len(names),
        "%d 帧" % len(frames) if frames else "无")

    declared = "demo_" + page in read_text(root, CAPABILITIES)
    answer.levels.append(answer_mod.Level(
        "declared", "ok" if declared else "unknown", source=CAPABILITIES,
        note="" if declared else "能力表里没有它（可能是新页，也可能是漏登记）"))
    wired_note = ""
    if not wired:
        wired_note = "不在 DEMOS 里，--demo 选不到它"
        if verdict["code"] not in ("runs", "unknown"):
            wired_note = "不在 DEMOS 里：模拟器跑不了（%s），要看只能上板" % verdict["code"]
    answer.levels.append(answer_mod.Level(
        "wired", "ok" if wired else "fail", source=REGISTRY + ":51", note=wired_note))

    host = level_from_records(records, "demo:" + page, "host") or answer_mod.Level(
        "host", "not_run", note="没有执行记录（读 out/**/receipt.json）")
    answer.levels.append(host)

    sim = level_from_records(records, "demo:" + page, "sim")
    if sim is None:
        frame = reference_frame(root, page)
        frame_id = frame_id_of_ppm(frame) if frame else None
        if verdict["code"] not in ("runs", "unknown"):
            note = "模拟器跑不了：%s（%s）" % (verdict["code"],
                                              verdict["detail"] or verdict["meaning"])
        elif frame:
            note = "参考帧在，没有本轮记录"
        else:
            note = "没有参考帧"
        sim = answer_mod.Level(
            "sim", "not_run", source=REFERENCE_DIR + "/" + page + ".ppm",
            frame=frame_id, note=note)
    answer.levels.append(sim)

    answer.levels.append(level_from_records(records, "demo:" + page, "device") or answer_mod.Level(
        "device", "not_run", source=DEVICE_DIR,
        frames=len(frames) if frames else None,
        note="只有历史板上帧，没有已验证的本轮设备记录" if frames else "没有板上帧（上板要人确认）"))

    if "demo_" + page not in probe_table(root):
        answer.missing.append("探针表里没有这一页（%s）" % PROBE)
    if not frames:
        answer.missing.append("没有板上帧：这一页只在宿主上验过")
    if verdict["code"] not in ("runs", "unknown") and not wired:
        answer.missing.append("这一页在模拟器里跑不起来：%s（%s）——要看只能上板"
                              % (verdict["code"], verdict["detail"] or verdict["meaning"]))
    elif sim.state == "not_run":
        answer.missing.append("没有模拟器执行记录：跑一次才会变成证据")

    if wired:
        # Only suggest the command that produces the missing evidence. Once a simulator
        # record exists, "run it again" is not a next step - it is the thing already
        # done, and repeating it would teach people that `next` is decoration.
        if sim.state == "ok":
            answer.next_steps = []
        else:
            answer.next_steps = [{
                "why": "复核这一页的画面没变",
                "cmd": "python %s/tools/run.py --check --demo %s" % (SIM, page),
            }]
        if sim.state == "ok" and host.state != "ok":
            # The honest gap, stated instead of papered over with a command that does not
            # exist: the simulator can write a record now, the host side cannot yet.
            answer.missing.append(
                "宿主侧还没有这一页的记录：模拟器已入账，host 级还没有生产者")
    else:
        # Suggesting `run.py --demo <page>` here would send the reader to a command that
        # fails for a reason already known; the useful next step is the refusal itself.
        answer.next_steps = [{
            "why": "看它在模拟器里为什么跑不起来",
            "cmd": "python .agents/tools/lsdk/cli.py caps --audit",
        }]
    if frames:
        answer.next_steps.append({
            "why": "看一眼（出 PNG 并打帧指纹）",
            "cmd": "python .agents/tools/lsdk/cli.py show demo:%s --mode png" % page,
        })
    answer.sources = [REGISTRY + ":51", CAPABILITIES]
    if frames:
        answer.sources.append(DEVICE_DIR)
    return answer


def answer_gate(root: Path, name: str, gate_list=None, teeth=None, last=None) -> answer_mod.Answer:
    gate_list = (gates_mod.load_gates(root / ".agents" / "tools" / "gates" / "check_all.py")
                 if gate_list is None else gate_list)
    teeth = (gates_mod.teeth_gates(root / SIM / "tools" / "gate_teeth.py")
             if teeth is None else teeth)
    last = (gates_mod.load_last(root / "out" / "gates" / "last.json")
            if last is None else last)
    names = [entry[0] for entry in gate_list]
    if name not in names:
        matches = [candidate for candidate in names if name in candidate]
        if len(matches) == 1:
            name = matches[0]
        else:
            raise NotFound("no gate named %r" % (name,), candidates=matches)
    script = gates_mod.script_of(dict(gate_list)[name], root)
    entry = {}
    for candidate in (last or {}).get("gates", []):
        if isinstance(candidate, dict) and candidate.get("name") == name:
            entry = candidate
    state = gates_mod.gate_state(last, entry)
    answer = answer_mod.Answer("gate:" + name, route="host")
    answer.runs = "脚本 %s · 上次 %s" % (
        script or "（无）", "%.1f s" % entry["seconds"] if entry.get("seconds") else "没跑过")
    answer.levels = [
        answer_mod.Level("declared", "ok", source=".agents/tools/gates/check_all.py"),
        answer_mod.Level("wired", "ok" if script else "unknown", source=script,
                         note="" if script else "看不到它跑的是哪个脚本"),
        answer_mod.Level("host", state,
                         note=gates_mod.input_note(last) + (
                             " · " + entry["first_error"] if entry.get("first_error") else "")),
        answer_mod.Level("sim", "not_applicable", note="门禁本身不产生设备级证据"),
        answer_mod.Level("device", "not_applicable", note="门禁本身不产生设备级证据"),
    ]
    if name not in teeth:
        answer.missing.append("这道门没有牙：没有任何一次被弄红的证明")
    if state == "not_run":
        answer.missing.append("上一轮全批里没有它（out/gates/last.json 缺失或不含此门）")
    answer.next_steps = [{
        "why": "单独复跑这一道",
        "cmd": 'python .agents/tools/gates/check_all.py --only "%s"' % name,
    }]
    answer.sources = [".agents/tools/gates/check_all.py"]
    return answer


def answer_cap(root: Path, label: str, records=None) -> answer_mod.Answer:
    rows = capability_rows(root)
    match = [cells for cells in rows if cells[0] == label]
    if not match:
        match = [cells for cells in rows if label in cells[0]]
    if len(match) != 1:
        raise NotFound("capability %r is %s" % (label, "ambiguous" if match else "unknown"),
                       candidates=[cells[0][:24] for cells in match])
    cells = match[0]
    grade = cells[-1]
    page = page_of_row(cells)
    records = receipts(root) if records is None else records
    # The first column is a paragraph ("番茄钟：专注 25:00 / 短休 05:00 / …"). Naming the
    # page it points at is shorter and unambiguous; otherwise cut at a word boundary.
    label = ("demo_" + page) if page else (cells[0][:24] + ("…" if len(cells[0]) > 24 else ""))
    answer = answer_mod.Answer("cap:" + label, route="none")
    answer.runs = "产品化 %s · 落点 %s" % (grade, ("demo_" + page) if page else "（无屏上页面）")
    answer.levels = [answer_mod.Level("declared", "ok", source=CAPABILITIES)]
    if page:
        demo = answer_demo(root, page, records=records)
        answer.levels.extend(demo.levels[1:])
        answer.route = demo.route
        answer.missing.extend(demo.missing)
        answer.next_steps = demo.next_steps[:1]
    else:
        answer.levels.append(answer_mod.Level("wired", "not_applicable",
                                              note="这一行没有指到 demo 目录"))
        for tier in ("host", "sim", "device"):
            answer.levels.append(answer_mod.Level(tier, "not_applicable",
                                                  note="没有屏上页面可验"))
    if grade == "单页":
        answer.missing.append("缺验收单或屏图，所以还不是完整产品（docs/product/apps/）")
    answer.sources = [CAPABILITIES]
    return answer


def answer_plan(root: Path, name: str, last=None) -> answer_mod.Answer:
    if not name.endswith(".md"):
        name += ".md"
    path = root / PLANS_DIR / name
    covered = name == "pc_sdl2_sim_plan.md"
    last = (gates_mod.load_last(root / "out" / "gates" / "last.json")
            if last is None else last)
    entry = {}
    for candidate in (last or {}).get("gates", []):
        if isinstance(candidate, dict) and candidate.get("name") == "sim plan facts":
            entry = candidate
    state = "not_run" if not entry else ("ok" if entry.get("exit") == 0 else "fail")
    answer = answer_mod.Answer("plan:" + name, route="host")
    lines = len(read_text(root, PLANS_DIR + "/" + name).splitlines())
    answer.runs = "%s · %d 行" % ("在" if path.is_file() else "不在了", lines)
    answer.levels = [
        answer_mod.Level("declared", "ok" if path.is_file() else "fail", source=PLANS_DIR + "/" + name),
        answer_mod.Level("wired", "ok" if covered else "not_applicable",
                         source=SIM + "/tools/plan_facts.py",
                         note="" if covered else "plan_facts 目前只审一份计划"),
        answer_mod.Level("host", state if covered else "not_applicable",
                         note="" if covered else "不受检，所以没有结论"),
        answer_mod.Level("sim", "not_applicable", note="计划不是模拟器证据"),
        answer_mod.Level("device", "not_applicable", note="计划不是设备证据"),
    ]
    if not covered:
        answer.missing.append("这份计划没有门禁在管：路径写错也不会红")
    answer.next_steps = [{
        "why": "看这份计划里的路径还在不在",
        "cmd": "python %s/tools/plan_facts.py --check" % SIM,
    }] if covered else []
    answer.sources = [PLANS_DIR + "/" + name]
    return answer


def answer_for(root: Path, subject: str) -> answer_mod.Answer:
    """Resolve and answer. Always returns five tiers; never runs anything."""
    resolution = resolve(root, subject)
    if resolution.candidates:
        raise NotFound("%s is ambiguous" % resolution.kind,
                       candidates=resolution.candidates)
    if resolution.kind == "demo":
        page = resolution.value
        # An explicit prefix is a claim that the thing exists. Answering a typo with
        # "wired: fail" looks like a finding and sends someone to fix a page that was
        # never meant; the honest reply is the list of pages that do exist.
        if not page_exists(root, page):
            raise NotFound("no page named %r" % (page,), candidates=sorted(demo_names(root)))
        return answer_demo(root, page).complete().trim()
    if resolution.kind == "gate":
        return answer_gate(root, resolution.value).complete().trim()
    if resolution.kind == "cap":
        return answer_cap(root, resolution.value).complete().trim()
    return answer_plan(root, resolution.value).complete().trim()
