#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Three-expert workflow: spec lock, revisions, reports, actors and handoff.

The vocabulary is ours, not a chat platform: one on-disk state machine any
agent can advance with a shell.

  product expert   confirm the spec before anything can be built
  firmware expert  record a build against that spec, run virtual checks
  reviewer         read the build and record a review without editing it
  testing expert   record evidence from the user's board; never edits code

Every report stores the executor and the revision snapshots it was produced
against. Code and wiring inputs are an explicit whitelist (`set-inputs`): a
source edit newer than the build makes the build and all downstream reports
STALE. A publish record is bound to one build and becomes stale when a newer
build is recorded. The checks use content digests, not mtime.

A report is bound to the spec digest and build id it was produced for.  If the
spec is re-confirmed or a new build is recorded, every report that names an
older value reports as `stale` - it is history, never evidence for the current
delivery.  Blocking handoff issues stop delivery until a NEW passing build
resolves them.

Usage:
    python .agents/tools/product/expert_flow.py start --slug <slug> --title "<title>"
    python .agents/tools/product/expert_flow.py confirm-spec --slug <slug> --spec <spec> --confirm
    python .agents/tools/product/expert_flow.py record --slug <slug> --phase build --role firmware \
        --status PASS --build-id B1
    python .agents/tools/product/expert_flow.py record --slug <slug> --phase review --role reviewer --status PASS
    python .agents/tools/product/expert_flow.py record --slug <slug> --phase device --role testing \
        --status PASS --evidence out/device.log
    python .agents/tools/product/expert_flow.py status --slug <slug> [--json]
    python .agents/tools/product/expert_flow.py set-inputs --slug <slug> --kind code --path examples/.../app_myapp
    python .agents/tools/product/expert_flow.py assign --slug <slug> --role reviewer --executor reviewer-b --routing pipeline
    python .agents/tools/product/expert_flow.py record-publish --slug <slug>
    python .agents/tools/product/expert_flow.py final-read --slug <slug> [--json] [--write]

State lives under out/expert/<slug>/state.json.  Exit codes: 0 written/read,
1 policy refusal (wrong role, unconfirmed spec, stale upstream, unsubmitted
evidence), 2 usage or I/O problem.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sys
import uuid
TOOLS_ROOT = Path(__file__).resolve().parents[1]
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))
import railspec
import evidence
import board_profiles
from build import artifact_bundle

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = "lsdk-expert-state/2"
LEGACY_SCHEMAS = ("lsdk-expert-state/1",)
REPORT_SCHEMA = "lsdk-expert-report/2"
LEGACY_REPORT_SCHEMAS = ("lsdk-expert-report/1",)
PHASES = ("build", "review", "sim", "device")
STATUSES = ("PASS", "FAIL", "NOT RUN", "BLOCKED")
BUILD_KINDS = ("product", "bench", "unknown")
PROFILES = {"quick": {"required": ("build",)},
            "thorough": {"required": ("build", "review", "sim")}}
ROUTINGS = ("solo", "pipeline")
PHASE_ROLES = {"build": ("firmware",), "review": ("reviewer",),
               "sim": ("firmware", "testing"), "device": ("testing",)}
SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,47}$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
ROLES = ("product", "firmware", "reviewer", "testing")
ROLE_CONTRACT_SCHEMA = "lsdk-expert-role-contract/1"
HANDOFF_SCHEMA_V1 = "lsdk-expert-handoff/1"
HANDOFF_SCHEMA = "lsdk-expert-handoff/2"
WIRING_VIEW_SCHEMA = "lsdk-wiring-view/1"
ROLE_CONTRACTS = {
    "product": {
        "stage": "product_description",
        "focus": "把用户意图整理为可确认、可观察的产品规格。",
        "inputs": ("原始需求、用户答复与阻塞问题", "有来源的板卡和能力事实", "当前功能清单"),
        "deliverables": ("逐条可观察的验收句和 feature ID", "板卡/显示/输入输出需求及来源，或明确的未知项和问题", "板级连接逐项记录 signal/from/to 与可逐字核对的来源摘录"),
        "guardrails": ("不得猜板型、引脚、电平、功耗或模组能力", "连接来源摘录未覆盖信号和两个端点时不得确认", "未获用户确认不得锁定规格", "不得修改固件、执行构建或写入测试 PASS"),
        "allowed_write_paths": ("docs/product/", "out/expert/{slug}/"),
        "done_when": "可观察验收项与功能清单一致；硬件事实有来源，阻塞问题已由用户回答且规格已确认。",
    },
    "firmware": {
        "stage": "code_writing",
        "focus": "根据当前已确认规格和板级事实实现最小固件改动。",
        "inputs": ("当前规格摘要和验收项", "板级事实与代码/接线输入白名单",
                   "来源哈希绑定的逐变体接线视图（结构化规格具备时）", "当前构建 ID 和未解决 blocking handoff"),
        "deliverables": ("源码改动和对应宿主测试", "硬件相关改动引用适用 variant/connection ID",
                         "实际构建记录及界面相关的同构建模拟器结果"),
        "guardrails": ("不得改写已确认规格来匹配实现", "不得从接线来源视图推断电气兼容或实机连线已验证",
                       "未运行的构建/测试必须标 NOT RUN", "模拟器结果不代表真机通过"),
        "allowed_write_paths": ("examples/", "out/expert/{slug}/reports/"),
        "done_when": "当前规格与输入修订下的构建通过，blocking handoff 已解决，相关 UI 变化有当前构建模拟结果或明确缺口。",
    },
    "reviewer": {
        "stage": "code_review",
        "focus": "独立审查当前规格、构建和改动范围，并给出可执行问题。",
        "inputs": ("当前规格摘要、构建 ID 和源码/接线修订", "当前构建输出及已有测试报告", "已有问题和允许写路径"),
        "deliverables": ("blocking/advisory 分类", "每条问题的具体原因、来源路径或位置及建议下一步"),
        "guardrails": ("只读被审源码和规格", "PASS 不能包含 blocking 问题", "pipeline 审查者必须不同于构建执行者"),
        "allowed_write_paths": ("out/expert/{slug}/reports/review/",),
        "done_when": "当前构建的审查记录 PASS 且无 blocking 问题，或已记录带原因的 FAIL 和 handoff。",
    },
    "testing": {
        "stage": "product_testing",
        "focus": "按当前产品验收项验证行为，并准确报告各测试层的证明范围。",
        "inputs": ("当前 feature/acceptance 清单", "当前构建身份、构建类型和目标设备",
                   "逐变体接线视图与来源摘要（结构化规格具备时）",
                   "AT/log 的严格 vibe 收据和 manual observation 回执", "测试环境与既有 checklist"),
        "deliverables": ("一项行为对应一项检查及预期结果", "需要硬件的检查注明适用 variant/connection ID",
                         "AT 按 acceptance ID 匹配 strict vibe record；log 按逐字 marker 匹配同轮 record",
                         "人工 PASS 使用绑定当前包/设备的 manual observation；未执行项保留 NOT RUN"),
        "guardrails": ("不得修改产品实现或伪造观察", "来源核对不等于实机连线或信号行为验证",
                       "bench 构建不能冒充产品构建", "AT/log/human 不接受任意文件作为 PASS 依据",
                       "sim、AT、UI bench 和人工观察分别记账；缺设备不得报 PASS",
                       "UI 触摸 ACK 不能单独证明页面验收；UI bench PASS 必须匹配清单预期日志"),
        "allowed_write_paths": ("out/expert/{slug}/evidence/", "out/expert/{slug}/checklists/"),
        "done_when": "当前构建的所有 blocking 检查都有匹配证据 PASS；缺设备或未执行项明确保留 NOT RUN。",
    },
}
PRODUCT_SPEC_SCHEMA = "lsdk-product-spec/1"
PRODUCT_SPEC_REVIEW_SCHEMA = "lsdk-product-spec-review/1"
PRODUCT_SPEC_SCHEMA_V2 = "lsdk-product-spec/2"
PRODUCT_SPEC_REVIEW_SCHEMA_V2 = "lsdk-product-spec-review/2"
PRODUCT_SPEC_SCHEMA_V3 = "lsdk-product-spec/3"
PRODUCT_SPEC_REVIEW_SCHEMA_V3 = "lsdk-product-spec-review/3"
PRODUCT_SPEC_MAX_BYTES = 65536
PRODUCT_EVIDENCE_KINDS = ("ui_bench", "at", "log", "human", "other")


class FlowError(ValueError):
    """A refused transition; the message says which rule and what to do next."""


def _now(now=None):
    return now or datetime.datetime.now(datetime.timezone.utc)


def _iso(value):
    return value.isoformat()


def state_dir(root, slug):
    return Path(root) / "out" / "expert" / slug


def state_path(root, slug):
    return state_dir(root, slug) / "state.json"


def _inside(root, value, *, must_exist=False, allow_dir=False):
    root = Path(root).resolve()
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise FlowError("path must stay inside the repository: %s" % value) from exc
    if must_exist:
        if allow_dir:
            if not path.exists():
                raise FlowError("path is missing: %s" % value)
        elif not path.is_file():
            raise FlowError("evidence file is missing: %s" % value)
    return path


def _sha_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact(root, value, label):
    if not value:
        return None
    path = _inside(root, value, must_exist=True)
    return {"path": path.relative_to(Path(root).resolve()).as_posix(),
            "sha256": _sha_file(path), "role": label}


def _artifact_is_current(root, reference):
    if not isinstance(reference, dict) or not isinstance(reference.get("path"), str):
        return False
    try:
        current = _artifact(root, reference["path"], reference.get("role", "evidence"))
        if "size" in reference:
            current["size"] = _inside(root, reference["path"], must_exist=True).stat().st_size
        return current == reference
    except (FlowError, OSError, ValueError, TypeError):
        return False


def _input_files(root, paths):
    """Expand an explicit product-input whitelist into sorted repo paths.

    A directory is allowed, but generated output and tool caches are never
    silently part of a content digest. A directory entry containing such a
    part simply skips it; the caller remains responsible for the whitelist.
    """
    root = Path(root).resolve()
    skipped = {".git", "__pycache__", "out"}
    found = {}
    for value in paths:
        entry = _inside(root, value, must_exist=True, allow_dir=True)
        if entry.is_dir():
            candidates = [item for item in entry.rglob("*") if item.is_file()]
        else:
            candidates = [entry]
        for item in candidates:
            relative = item.relative_to(root).as_posix()
            parts = set(Path(relative).parts)
            if parts & skipped:
                continue
            found[relative] = item
    return sorted(found.items())


def _snapshot_digest(root, paths):
    """Content digest of an explicit input set; None when the set is empty."""
    entries = _input_files(root, paths)
    if not entries:
        return None
    digest = hashlib.sha256()
    for relative, path in entries:
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(_sha_file(path).encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def _current_revisions(root, state):
    inputs = state.get("inputs") or {}
    revisions = {}
    for kind, paths in sorted(inputs.items()):
        if paths:
            revisions[kind] = _snapshot_digest(root, paths)
    return revisions


def _atomic_json(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".%s.tmp" % uuid.uuid4().hex[:8])
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    os.replace(temporary, path)


def load_state(root, slug):
    if not SLUG_RE.fullmatch(slug or ""):
        raise FlowError("invalid slug: %r (lowercase letters, digits, hyphens)" % slug)
    path = state_path(root, slug)
    if not path.is_file():
        raise FlowError("no expert state for %r; run start first" % slug)
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FlowError("cannot read expert state: %s" % exc) from exc
    if state.get("schema") not in (SCHEMA,) + LEGACY_SCHEMAS or state.get("slug") != slug:
        raise FlowError("expert state schema/slug mismatch")
    # v1 files are readable as-is; the next write upgrades them to v2. Missing
    # v2 fields default to the conservative legacy meaning: no declared input
    # whitelist, solo routing, no publish record.
    state["schema"] = SCHEMA
    state.setdefault("routing", "solo")
    state.setdefault("assignments", {})
    state.setdefault("inputs", {})
    state.setdefault("consumed_dispatches", [])
    state.setdefault("publish", None)
    state.setdefault("questions", [])
    state.setdefault("question_seq", 0)
    state.setdefault("checklist", None)
    state.setdefault("features", [])
    state.setdefault("board_selection", None)
    return state


def start(root, slug, title="", profile="thorough", now=None, routing="solo"):
    if not SLUG_RE.fullmatch(slug or ""):
        raise FlowError("invalid slug: %r (lowercase letters, digits, hyphens)" % slug)
    if profile not in PROFILES:
        raise FlowError("profile must be one of: %s" % ", ".join(sorted(PROFILES)))
    if routing not in ROUTINGS:
        raise FlowError("routing must be one of: %s" % ", ".join(ROUTINGS))
    path = state_path(root, slug)
    if path.exists():
        raise FlowError("expert state already exists for %r; refusing to overwrite" % slug)
    state = {"schema": SCHEMA, "slug": slug, "title": title or slug,
             "profile": profile, "created_at": _iso(_now(now)),
             "routing": routing, "assignments": {}, "inputs": {},
             "consumed_dispatches": [],
             "board_selection": None,
             "spec": {"file": None, "sha256": None, "confirmed_at": None,
                      "confirmed_by": None},
             "phases": {}, "publish": None, "handoffs": [], "handoff_seq": 0,
             "questions": [], "question_seq": 0, "checklist": None}
    state["features"] = []
    _atomic_json(path, state)
    return state


def selectable_boards(root):
    """Return currently supported, source-checked target profiles."""
    try:
        return board_profiles.list_targets(root)
    except board_profiles.BoardProfileError as exc:
        raise FlowError("board target catalog is blocked: %s" % exc) from exc


def select_board(root, slug, target_id, *, confirmed_by="user", now=None):
    """Persist an explicit target selection; this is not live device evidence."""
    state = load_state(root, slug)
    if not isinstance(confirmed_by, str) or not confirmed_by.strip() or confirmed_by.strip().lower() == "ai":
        raise FlowError("board selection must be confirmed by the user")
    try:
        target = board_profiles.get_target(root, target_id)
    except board_profiles.BoardProfileError as exc:
        raise FlowError(str(exc)) from exc
    selection = {"schema": "lsdk-board-selection/1",
                 "target_id": target["target_id"], "project": target["project"],
                 "platform": target["platform"], "variant": target["variant"],
                 "modem": target["modem"], "modem_pkg": target["modem_pkg"],
                 "build_switches": target["build_switches"],
                 "profile_sha256": target["profile_sha256"],
                 "confirmed_by": confirmed_by.strip(), "confirmed_at": _iso(_now(now))}
    state["board_selection"] = selection
    _atomic_json(state_path(root, slug), state)
    return selection


def _board_selection_current(root, state):
    selection = state.get("board_selection")
    if not isinstance(selection, dict) or selection.get("schema") != "lsdk-board-selection/1":
        return False
    try:
        target = board_profiles.get_target(root, selection.get("target_id"))
    except (board_profiles.BoardProfileError, TypeError, ValueError):
        return False
    return all(selection.get(key) == target.get(key) for key in
               ("target_id", "project", "platform", "variant", "modem", "modem_pkg",
                "build_switches", "profile_sha256"))


def _require_board_selection(root, state):
    if not state.get("board_selection"):
        raise FlowError("select a supported board target before reviewing or confirming the product spec")
    if not _board_selection_current(root, state):
        raise FlowError("selected board profile changed or is no longer supported; select the target again")


def set_inputs(root, slug, kind, paths):
    """Set the explicit content whitelist for code or wiring revisions."""
    if kind not in ("code", "wiring"):
        raise FlowError("input kind must be code or wiring")
    if not paths:
        raise FlowError("--path needs at least one repository path")
    normalized = []
    for value in paths:
        entry = _inside(root, value, must_exist=True, allow_dir=True)
        rel = entry.relative_to(Path(root).resolve()).as_posix()
        if rel not in normalized:
            normalized.append(rel)
    state = load_state(root, slug)
    state.setdefault("inputs", {})[kind] = normalized
    _atomic_json(state_path(root, slug), state)
    return state


def assign(root, slug, role, executor_id, routing=None):
    """Assign an executor id to a role; routing can be switched explicitly."""
    if role not in ROLES:
        raise FlowError("role must be one of: %s" % ", ".join(ROLES))
    if not isinstance(executor_id, str) or not executor_id.strip():
        raise FlowError("--executor needs a non-empty id")
    if routing is not None and routing not in ROUTINGS:
        raise FlowError("routing must be one of: %s" % ", ".join(ROUTINGS))
    state = load_state(root, slug)
    state.setdefault("assignments", {})[role] = executor_id.strip()
    if routing is not None:
        state["routing"] = routing
    _atomic_json(state_path(root, slug), state)
    return state


def add_question(root, slug, text, blocking=True, role="product", now=None):
    """Product expert queues a question; a user must answer blocking ones."""
    if role != "product":
        raise FlowError("only the product role asks product questions")
    if not isinstance(text, str) or not text.strip():
        raise FlowError("question needs concrete text")
    state = load_state(root, slug)
    state["question_seq"] = state.get("question_seq", 0) + 1
    item = {"id": "q-%03d" % state["question_seq"], "text": text.strip(),
            "blocking": bool(blocking), "asked_by": role, "status": "open",
            "asked_at": _iso(_now(now))}
    state.setdefault("questions", []).append(item)
    _atomic_json(state_path(root, slug), state)
    return item


def answer_question(root, slug, question_id, answer, by="user", now=None):
    """Record a user's answer; AI actors are not allowed to answer for the user."""
    if by != "user":
        raise FlowError("question must be answered by the user, not %r" % by)
    if not isinstance(answer, str) or not answer.strip():
        raise FlowError("answer cannot be empty")
    state = load_state(root, slug)
    target = next((item for item in state.get("questions", [])
                   if item.get("id") == question_id), None)
    if target is None:
        raise FlowError("no question with id %r" % question_id)
    if target.get("status") == "answered":
        raise FlowError("question %s is already answered" % question_id)
    target.update({"status": "answered", "answer": answer.strip(), "by": by,
                   "answered_at": _iso(_now(now))})
    _atomic_json(state_path(root, slug), state)
    return target


def _blocking_questions(state):
    return [item for item in state.get("questions", [])
            if item.get("status") == "open" and item.get("blocking")]


def _unique_spec_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FlowError("structured spec contains a duplicate JSON key: %s" % key)
        result[key] = value
    return result


def _canonical_sha(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _reject_nonfinite_json(value):
    raise FlowError("structured spec contains non-finite number: " + value)


def _read_product_spec(root, spec_file):
    path = _inside(root, spec_file, must_exist=True)
    if path.stat().st_size > PRODUCT_SPEC_MAX_BYTES:
        raise FlowError("structured spec exceeds %d bytes" % PRODUCT_SPEC_MAX_BYTES)
    data = path.read_bytes()
    if not (path.suffix.lower() == ".json" or data.lstrip().startswith((b"{", b"["))):
        return path, data, None
    try:
        parsed = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_spec_pairs,
                            parse_constant=_reject_nonfinite_json)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise FlowError("structured spec must be valid UTF-8 JSON: %s" % exc) from exc
    return path, data, parsed


def _spec_string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise FlowError("structured spec needs non-empty %s" % label)
    if len(value.encode("utf-8")) > 4096:
        raise FlowError("structured spec %s exceeds 4096 bytes" % label)
    return value.strip()


def _spec_source(root, state, raw, label):
    if not isinstance(raw, dict):
        return None, {"severity": "blocking", "code": "source-missing",
                      "target": label,
                      "message": "confirmed hardware fact needs a repository or answered-user source"}
    kind = raw.get("kind")
    if kind == "repository":
        if set(raw) != {"kind", "path"}:
            raise FlowError("repository hardware source fields must be kind and path")
        value = raw.get("path")
        if (not isinstance(value, str) or not value or Path(value).is_absolute() or
                PureWindowsPath(value).drive or ".." in Path(value).parts or "\\" in value):
            return None, {"severity": "blocking", "code": "source-path-invalid",
                          "target": label, "message": "repository source must be a portable relative path"}
        try:
            path = _inside(root, value, must_exist=True)
        except FlowError:
            return None, {"severity": "blocking", "code": "source-file-missing",
                          "target": label, "message": "repository source file is missing: " + value}
        return {"kind": kind, "path": path.relative_to(Path(root).resolve()).as_posix(),
                "sha256": _sha_file(path)}, None
    if kind == "user_answer":
        if set(raw) != {"kind", "question_id"}:
            raise FlowError("user hardware source fields must be kind and question_id")
        question_id = raw.get("question_id")
        question = next((item for item in state.get("questions", [])
                         if item.get("id") == question_id and item.get("status") == "answered" and
                         item.get("by") == "user" and isinstance(item.get("answer"), str)), None)
        if question is None:
            return None, {"severity": "blocking", "code": "user-source-unresolved",
                          "target": label,
                          "message": "user hardware source must reference an answered user question"}
        return {"kind": kind, "question_id": question_id,
                "answer_sha256": hashlib.sha256(question["answer"].encode("utf-8")).hexdigest()}, None
    return None, {"severity": "blocking", "code": "source-kind-invalid",
                  "target": label, "message": "hardware source kind must be repository or user_answer"}


def _connection_evidence_text(root, state, raw):
    """Return the cited text so a wiring claim can be checked against its source."""
    if not isinstance(raw, dict):
        return None
    if raw.get("kind") == "repository":
        try:
            path = _inside(root, raw.get("path"), must_exist=True)
            return path.read_text(encoding="utf-8-sig")
        except (FlowError, OSError, UnicodeError):
            return None
    if raw.get("kind") == "user_answer":
        question_id = raw.get("question_id")
        question = next((item for item in state.get("questions", [])
                         if item.get("id") == question_id and item.get("status") == "answered" and
                         item.get("by") == "user" and isinstance(item.get("answer"), str)), None)
        return question["answer"] if question else None
    return None


def _review_multi_variant_spec(root, slug, path, data, document, state):
    """Review shared product behaviour against each explicitly scoped board/display variant."""
    expected = {"schema", "title", "summary", "variants", "features",
                "constraints", "safety"}
    if set(document) != expected:
        raise FlowError("multi-variant spec fields must be exactly: " + ", ".join(sorted(expected)))
    title = _spec_string(document["title"], "title")
    summary = _spec_string(document["summary"], "summary")
    variants = document["variants"]
    if not isinstance(variants, list) or len(variants) < 2:
        raise FlowError("product spec v3 needs at least two explicit variants; use v1/v2 for one target")

    findings, questions, sources, reviewed_variants = [], [], [], []
    variant_ids = set()
    variant_order = []
    for variant in variants:
        if not isinstance(variant, dict) or set(variant) != {
                "id", "title", "target", "hardware", "connections"}:
            raise FlowError("each product variant needs exactly id, title, target, hardware and connections")
        variant_id = _spec_string(variant.get("id"), "variant ID")
        variant_title = _spec_string(variant.get("title"), "variant title")
        if not ID_RE.fullmatch(variant_id) or variant_id in variant_ids:
            raise FlowError("variant ID is invalid or duplicated: " + variant_id)
        variant_ids.add(variant_id)
        variant_order.append(variant_id)
        prefix = variant_id + "/"

        target = variant["target"]
        if not isinstance(target, dict) or set(target) - {"status", "description", "source", "question"}:
            raise FlowError("variant target has invalid fields: " + variant_id)
        if target.get("status") == "confirmed":
            if set(target) != {"status", "description", "source"}:
                raise FlowError("confirmed variant target fields must be status, description and source")
            description = _spec_string(target.get("description"), "variant target description")
            reference, finding = _spec_source(root, state, target.get("source"), prefix + "target")
            if finding:
                findings.append(finding)
            else:
                sources.append(dict(target=prefix + "target", description=description, **reference))
        elif target.get("status") == "unknown":
            if set(target) != {"status", "question"}:
                raise FlowError("unknown variant target fields must be status and question")
            question = _spec_string(target.get("question"), "variant target question")
            questions.append({"id": prefix + "target", "text": question, "blocking": True})
            findings.append({"severity": "blocking", "code": "target-unconfirmed",
                             "target": prefix + "target", "message": question})
        else:
            raise FlowError("variant target status must be confirmed or unknown: " + variant_id)

        hardware = variant["hardware"]
        if not isinstance(hardware, list):
            raise FlowError("variant hardware must be a list: " + variant_id)
        if not hardware:
            text = "请列出该变体硬件需求；若无额外硬件，请明确标记 not_required 并说明理由。"
            questions.append({"id": prefix + "hardware-scope", "text": text, "blocking": True})
            findings.append({"severity": "blocking", "code": "hardware-not-assessed",
                             "target": prefix + "hardware", "message": text})
        seen_hardware = set()
        for item in hardware:
            if not isinstance(item, dict) or set(item) - {
                    "id", "requirement", "status", "source", "question", "reason"}:
                raise FlowError("variant hardware requirements have invalid fields: " + variant_id)
            identifier = _spec_string(item.get("id"), "hardware requirement ID")
            requirement = _spec_string(item.get("requirement"), "hardware requirement")
            if not ID_RE.fullmatch(identifier) or identifier in seen_hardware:
                raise FlowError("variant hardware requirement ID is invalid or duplicated: " + prefix + identifier)
            seen_hardware.add(identifier)
            status = item.get("status")
            if status == "confirmed":
                if set(item) != {"id", "requirement", "status", "source"}:
                    raise FlowError("confirmed variant hardware needs one source and no unresolved question")
                reference, finding = _spec_source(root, state, item.get("source"), prefix + identifier)
                if finding:
                    findings.append(finding)
                else:
                    sources.append(dict(target=prefix + identifier, requirement=requirement, **reference))
            elif status == "unknown":
                if set(item) != {"id", "requirement", "status", "question"}:
                    raise FlowError("unknown variant hardware needs one question and no asserted source")
                question = _spec_string(item.get("question"), "variant hardware question")
                questions.append({"id": prefix + identifier, "text": question, "blocking": True})
                findings.append({"severity": "blocking", "code": "hardware-unconfirmed",
                                 "target": prefix + identifier, "message": question})
            elif status == "not_required":
                if set(item) != {"id", "requirement", "status", "reason"}:
                    raise FlowError("not-required variant hardware needs a reason and no claimed source")
                _spec_string(item.get("reason"), "variant hardware non-applicability reason")
            else:
                raise FlowError("variant hardware status must be confirmed, unknown or not_required")

        connections = variant["connections"]
        if not isinstance(connections, list):
            raise FlowError("variant connections must be a list: " + variant_id)
        if not connections:
            text = "请逐项说明该变体板级连接；若无需新增连接，请明确标记 not_required 并说明理由。"
            questions.append({"id": prefix + "connection-scope", "text": text, "blocking": True})
            findings.append({"severity": "blocking", "code": "connections-not-assessed",
                             "target": prefix + "connections", "message": text})
        seen_connections = set()
        reviewed_connections = []
        for item in connections:
            if not isinstance(item, dict):
                raise FlowError("variant connections must be documented objects: " + variant_id)
            identifier = _spec_string(item.get("id"), "connection ID")
            requirement = _spec_string(item.get("requirement"), "connection requirement")
            if not ID_RE.fullmatch(identifier) or identifier in seen_connections:
                raise FlowError("variant connection ID is invalid or duplicated: " + prefix + identifier)
            seen_connections.add(identifier)
            status = item.get("status")
            if status == "confirmed":
                if set(item) != {"id", "requirement", "status", "signal", "from", "to", "source", "evidence"}:
                    raise FlowError("confirmed variant connections need signal, from, to, source and evidence")
                signal = _spec_string(item.get("signal"), "connection signal")
                source_endpoint = _spec_string(item.get("from"), "connection source endpoint")
                target_endpoint = _spec_string(item.get("to"), "connection target endpoint")
                excerpt = _spec_string(item.get("evidence"), "connection source excerpt")
                reference, finding = _spec_source(root, state, item.get("source"), prefix + identifier)
                if finding:
                    findings.append(finding)
                else:
                    cited_text = _connection_evidence_text(root, state, item["source"])
                    if (cited_text is None or excerpt not in cited_text or
                            any(value not in excerpt for value in (signal, source_endpoint, target_endpoint))):
                        findings.append({"severity": "blocking", "code": "connection-evidence-mismatch",
                                         "target": prefix + identifier,
                                         "message": "connection signal and endpoints must occur in the cited exact excerpt"})
                    else:
                        sources.append(dict(target=prefix + identifier, requirement=requirement,
                                            signal=signal, source_endpoint=source_endpoint,
                                            target_endpoint=target_endpoint, evidence=excerpt, **reference))
                reviewed_connections.append(item)
            elif status == "unknown":
                if set(item) != {"id", "requirement", "status", "question"}:
                    raise FlowError("unknown variant connections need one question and no asserted endpoints")
                question = _spec_string(item.get("question"), "variant connection question")
                questions.append({"id": prefix + identifier, "text": question, "blocking": True})
                findings.append({"severity": "blocking", "code": "connection-unconfirmed",
                                 "target": prefix + identifier, "message": question})
                reviewed_connections.append(item)
            elif status == "not_required":
                if set(item) != {"id", "requirement", "status", "reason"}:
                    raise FlowError("not-required variant connections need a reason and no claimed endpoints")
                _spec_string(item.get("reason"), "variant connection non-applicability reason")
                reviewed_connections.append(item)
            else:
                raise FlowError("variant connection status must be confirmed, unknown or not_required")
        reviewed_variants.append(dict(id=variant_id, title=variant_title, target=target,
                                      hardware=hardware, connections=reviewed_connections))

    features = document["features"]
    if not isinstance(features, list) or not features:
        raise FlowError("multi-variant spec needs at least one feature")
    seen_features, seen_acceptance, proposed = set(), set(), []
    for feature in features:
        if not isinstance(feature, dict) or set(feature) != {"id", "title", "behavior", "acceptance"}:
            raise FlowError("multi-variant feature fields must be id, title, behavior and acceptance")
        feature_id = _spec_string(feature.get("id"), "feature ID")
        feature_title = _spec_string(feature.get("title"), "feature title")
        behavior = _spec_string(feature.get("behavior"), "feature behavior")
        if not ID_RE.fullmatch(feature_id) or feature_id in seen_features:
            raise FlowError("feature ID is invalid or duplicated: " + feature_id)
        seen_features.add(feature_id)
        acceptance = feature.get("acceptance")
        if not isinstance(acceptance, list) or not acceptance:
            raise FlowError("feature %s needs observable acceptance items" % feature_id)
        for item in acceptance:
            if not isinstance(item, dict) or set(item) - {
                    "id", "text", "evidence_kind", "variant_ids", "evidence_match"}:
                raise FlowError("multi-variant acceptance has unsupported evidence fields")
            acceptance_id = _spec_string(item.get("id"), "acceptance ID")
            text = _spec_string(item.get("text"), "acceptance text")
            kind = item.get("evidence_kind", "human")
            if not ID_RE.fullmatch(acceptance_id) or acceptance_id in seen_acceptance:
                raise FlowError("acceptance ID is invalid or duplicated: " + acceptance_id)
            if kind not in PRODUCT_EVIDENCE_KINDS:
                raise FlowError("unsupported acceptance evidence kind: %r" % kind)
            evidence_match = item.get("evidence_match")
            if kind == "log":
                evidence_match = _spec_string(evidence_match, "literal log evidence_match")
            elif evidence_match is not None:
                raise FlowError("evidence_match is only valid for evidence_kind=log")
            seen_acceptance.add(acceptance_id)
            raw_variant_ids = item.get("variant_ids")
            selected = list(variant_ids) if raw_variant_ids is None else raw_variant_ids
            if (not isinstance(selected, list) or not selected or
                    any(not isinstance(value, str) for value in selected) or
                    len(set(selected)) != len(selected) or
                    any(value not in variant_ids for value in selected)):
                findings.append({"severity": "blocking", "code": "acceptance-variant-scope-invalid",
                                 "target": acceptance_id,
                                 "message": "acceptance variant_ids must reference known variants"})
                selected = []
            else:
                selected = [variant_id for variant_id in variant_order if variant_id in selected]
            if not railspec.observable(text) or railspec.vague_only(text):
                findings.append({"severity": "blocking", "code": "acceptance-not-observable",
                                 "target": acceptance_id,
                                 "message": "acceptance must describe a visible/audible result: " + text})
            for variant_id in selected:
                proposed_item = {"variant_id": variant_id, "feature_id": feature_id,
                                 "feature": feature_title, "behavior": behavior,
                                 "acceptance_id": acceptance_id, "expect": text,
                                 "evidence_kind": kind, "status": "NOT RUN"}
                if evidence_match is not None:
                    proposed_item["evidence_match"] = evidence_match
                proposed.append(proposed_item)

    constraints = document["constraints"]
    if (not isinstance(constraints, dict) or set(constraints) != {"in_scope", "out_of_scope"} or
            not isinstance(constraints["in_scope"], list) or not isinstance(constraints["out_of_scope"], list) or
            not constraints["in_scope"] or not constraints["out_of_scope"]):
        raise FlowError("constraints must explicitly list non-empty in_scope and out_of_scope")
    for label in ("in_scope", "out_of_scope"):
        for value in constraints[label]:
            _spec_string(value, label + " item")
    safety = document["safety"]
    if not isinstance(safety, list) or not safety:
        raise FlowError("multi-variant spec needs an explicit safety list")
    for value in safety:
        _spec_string(value, "safety decision")

    review = {"schema": PRODUCT_SPEC_REVIEW_SCHEMA_V3, "run": slug,
              "source": {"path": path.relative_to(Path(root).resolve()).as_posix(),
                         "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)},
              "status": "BLOCKED" if any(item["severity"] == "blocking" for item in findings)
              else "READY_FOR_USER_CONFIRMATION", "user_confirmation_required": True,
              "title": title, "summary": summary, "variants": reviewed_variants,
              "features": features, "constraints": constraints, "safety": safety,
              "sources": sources, "questions": questions, "proposed_checks": proposed,
              "findings": findings}
    review["review_sha256"] = _canonical_sha(review)
    return review


def _bind_review_to_board(review, state):
    selection = state.get("board_selection") or {}
    review.pop("review_sha256", None)
    review["board_selection"] = {
        "target_id": selection.get("target_id"),
        "profile_sha256": selection.get("profile_sha256"),
    }
    review["review_sha256"] = _canonical_sha(review)
    return review


def review_spec(root, slug, spec_file):
    """Build a read-only review sheet for a versioned structured product spec."""
    state = load_state(root, slug)
    _require_board_selection(root, state)
    path, data, document = _read_product_spec(root, spec_file)
    if not isinstance(document, dict) or document.get("schema") not in (
            PRODUCT_SPEC_SCHEMA, PRODUCT_SPEC_SCHEMA_V2, PRODUCT_SPEC_SCHEMA_V3):
        if isinstance(document, dict) and "schema" in document:
            raise FlowError("unsupported structured product spec schema: %r" % document.get("schema"))
        raise FlowError("review-spec requires schema %s, %s or %s" %
                        (PRODUCT_SPEC_SCHEMA, PRODUCT_SPEC_SCHEMA_V2, PRODUCT_SPEC_SCHEMA_V3))
    schema = document["schema"]
    if schema == PRODUCT_SPEC_SCHEMA_V3:
        return _bind_review_to_board(
            _review_multi_variant_spec(root, slug, path, data, document, state), state)
    expected = {"schema", "title", "summary", "target", "hardware", "features", "constraints", "safety"}
    if schema == PRODUCT_SPEC_SCHEMA_V2:
        expected.add("connections")
    if set(document) != expected:
        raise FlowError("structured spec fields must be exactly: " + ", ".join(sorted(expected)))
    findings, questions, sources, proposed = [], [], [], []
    _spec_string(document["title"], "title")
    _spec_string(document["summary"], "summary")
    target = document["target"]
    if not isinstance(target, dict) or set(target) - {"status", "description", "source", "question"}:
        raise FlowError("structured spec target has invalid fields")
    target_status = target.get("status")
    if target_status == "confirmed":
        if set(target) != {"status", "description", "source"}:
            raise FlowError("confirmed target fields must be status, description and source")
        description = _spec_string(target.get("description"), "target description")
        reference, finding = _spec_source(root, state, target.get("source"), "target")
        if finding:
            findings.append(finding)
        else:
            sources.append(dict(target="target", description=description, **reference))
    elif target_status == "unknown":
        if set(target) != {"status", "question"}:
            raise FlowError("unknown target fields must be status and question")
        question = _spec_string(target.get("question"), "target question")
        questions.append({"id": "target", "text": question, "blocking": True})
        findings.append({"severity": "blocking", "code": "target-unconfirmed",
                         "target": "target", "message": question})
    else:
        raise FlowError("structured spec target status must be confirmed or unknown")
    hardware = document["hardware"]
    if not isinstance(hardware, list):
        raise FlowError("structured spec hardware must be a list")
    if not hardware:
        questions.append({"id": "hardware-scope", "text": "请列出硬件需求；若无额外硬件，请明确标记 not_required 并说明理由。",
                          "blocking": True})
        findings.append({"severity": "blocking", "code": "hardware-not-assessed",
                         "target": "hardware", "message": questions[-1]["text"]})
    seen_hardware = set()
    for item in hardware:
        if not isinstance(item, dict) or set(item) - {"id", "requirement", "status", "source", "question", "reason"}:
            raise FlowError("hardware requirements must be objects with documented fields")
        identifier = _spec_string(item.get("id"), "hardware requirement ID")
        requirement = _spec_string(item.get("requirement"), "hardware requirement")
        if not ID_RE.fullmatch(identifier) or identifier in seen_hardware:
            raise FlowError("hardware requirement ID is invalid or duplicated: " + identifier)
        seen_hardware.add(identifier)
        status = item.get("status")
        if status == "confirmed":
            if set(item) != {"id", "requirement", "status", "source"}:
                raise FlowError("confirmed hardware fields must include one source and no unresolved question")
            reference, finding = _spec_source(root, state, item.get("source"), identifier)
            if finding:
                findings.append(finding)
            else:
                sources.append(dict(target=identifier, requirement=requirement, **reference))
        elif status == "unknown":
            if set(item) != {"id", "requirement", "status", "question"}:
                raise FlowError("unknown hardware fields must include one question and no asserted source")
            question = _spec_string(item.get("question"), "hardware question")
            questions.append({"id": identifier, "text": question, "blocking": True})
            findings.append({"severity": "blocking", "code": "hardware-unconfirmed",
                             "target": identifier, "message": question})
        elif status == "not_required":
            if set(item) != {"id", "requirement", "status", "reason"}:
                raise FlowError("not-required hardware fields must include a reason and no claimed source")
            _spec_string(item.get("reason"), "hardware non-applicability reason")
        else:
            raise FlowError("hardware requirement status must be confirmed, unknown or not_required")
    connections = document.get("connections")
    if schema == PRODUCT_SPEC_SCHEMA_V2:
        if not isinstance(connections, list):
            raise FlowError("structured spec connections must be a list")
        if not connections:
            text = "请逐项说明需要的板级连接；若无需新增连接，请明确标记 not_required 并说明理由。"
            questions.append({"id": "connection-scope", "text": text, "blocking": True})
            findings.append({"severity": "blocking", "code": "connections-not-assessed",
                             "target": "connections", "message": text})
        seen_connections = set()
        reviewed_connections = []
        for item in connections:
            if not isinstance(item, dict):
                raise FlowError("connections must be documented objects")
            identifier = _spec_string(item.get("id"), "connection ID")
            requirement = _spec_string(item.get("requirement"), "connection requirement")
            if not ID_RE.fullmatch(identifier) or identifier in seen_connections:
                raise FlowError("connection ID is invalid or duplicated: " + identifier)
            seen_connections.add(identifier)
            status = item.get("status")
            if status == "confirmed":
                required_fields = {"id", "requirement", "status", "signal", "from", "to",
                                   "source", "evidence"}
                if set(item) != required_fields:
                    raise FlowError("confirmed connections need signal, from, to, source and evidence")
                signal = _spec_string(item.get("signal"), "connection signal")
                source_endpoint = _spec_string(item.get("from"), "connection source endpoint")
                target_endpoint = _spec_string(item.get("to"), "connection target endpoint")
                evidence = _spec_string(item.get("evidence"), "connection source excerpt")
                reference, finding = _spec_source(root, state, item.get("source"), identifier)
                if finding:
                    findings.append(finding)
                else:
                    cited_text = _connection_evidence_text(root, state, item["source"])
                    if (cited_text is None or evidence not in cited_text or
                            any(value not in evidence for value in
                                (signal, source_endpoint, target_endpoint))):
                        findings.append({"severity": "blocking", "code": "connection-evidence-mismatch",
                                         "target": identifier,
                                         "message": "connection signal and both endpoints must appear in an exact excerpt from the cited source"})
                    else:
                        sources.append(dict(target=identifier, requirement=requirement,
                                            signal=signal, source_endpoint=source_endpoint,
                                            target_endpoint=target_endpoint, evidence=evidence,
                                            **reference))
                reviewed_connections.append(item)
            elif status == "unknown":
                if set(item) != {"id", "requirement", "status", "question"}:
                    raise FlowError("unknown connections need one question and no asserted endpoints")
                question = _spec_string(item.get("question"), "connection question")
                questions.append({"id": identifier, "text": question, "blocking": True})
                findings.append({"severity": "blocking", "code": "connection-unconfirmed",
                                 "target": identifier, "message": question})
                reviewed_connections.append(item)
            elif status == "not_required":
                if set(item) != {"id", "requirement", "status", "reason"}:
                    raise FlowError("not-required connections need a reason and no claimed endpoints")
                _spec_string(item.get("reason"), "connection non-applicability reason")
                reviewed_connections.append(item)
            else:
                raise FlowError("connection status must be confirmed, unknown or not_required")
        connections = reviewed_connections
    features = document["features"]
    if not isinstance(features, list) or not features:
        raise FlowError("structured spec needs at least one feature")
    seen_features, seen_acceptance = set(), set()
    for feature in features:
        if not isinstance(feature, dict) or set(feature) != {"id", "title", "behavior", "acceptance"}:
            raise FlowError("feature fields must be id, title, behavior and acceptance")
        feature_id = _spec_string(feature.get("id"), "feature ID")
        title = _spec_string(feature.get("title"), "feature title")
        behavior = _spec_string(feature.get("behavior"), "feature behavior")
        if not ID_RE.fullmatch(feature_id) or feature_id in seen_features:
            raise FlowError("feature ID is invalid or duplicated: " + feature_id)
        seen_features.add(feature_id)
        acceptance = feature.get("acceptance")
        if not isinstance(acceptance, list) or not acceptance:
            raise FlowError("feature %s needs observable acceptance items" % feature_id)
        for item in acceptance:
            if not isinstance(item, dict) or set(item) - {"id", "text", "evidence_kind", "evidence_match"}:
                raise FlowError("acceptance items need id/text and optional evidence_kind/evidence_match")
            acceptance_id = _spec_string(item.get("id"), "acceptance ID")
            text = _spec_string(item.get("text"), "acceptance text")
            evidence_kind = item.get("evidence_kind", "human")
            if not ID_RE.fullmatch(acceptance_id) or acceptance_id in seen_acceptance:
                raise FlowError("acceptance ID is invalid or duplicated: " + acceptance_id)
            if evidence_kind not in PRODUCT_EVIDENCE_KINDS:
                raise FlowError("unsupported acceptance evidence kind: %r" % evidence_kind)
            evidence_match = item.get("evidence_match")
            if evidence_kind == "log":
                evidence_match = _spec_string(evidence_match, "literal log evidence_match")
            elif evidence_match is not None:
                raise FlowError("evidence_match is only valid for evidence_kind=log")
            seen_acceptance.add(acceptance_id)
            if not railspec.observable(text) or railspec.vague_only(text):
                findings.append({"severity": "blocking", "code": "acceptance-not-observable",
                                 "target": acceptance_id,
                                 "message": "acceptance must describe a visible/audible result: " + text})
            proposed_item = {"feature_id": feature_id, "feature": title, "behavior": behavior,
                             "acceptance_id": acceptance_id, "expect": text,
                             "evidence_kind": evidence_kind, "status": "NOT RUN"}
            if evidence_match is not None:
                proposed_item["evidence_match"] = evidence_match
            proposed.append(proposed_item)
    constraints = document["constraints"]
    if (not isinstance(constraints, dict) or set(constraints) != {"in_scope", "out_of_scope"} or
            not isinstance(constraints["in_scope"], list) or not isinstance(constraints["out_of_scope"], list) or
            not constraints["in_scope"] or not constraints["out_of_scope"]):
        raise FlowError("constraints must explicitly list non-empty in_scope and out_of_scope")
    for label in ("in_scope", "out_of_scope"):
        for value in constraints[label]:
            _spec_string(value, label + " item")
    if not isinstance(document["safety"], list) or not document["safety"]:
        raise FlowError("structured spec needs an explicit safety list; use a not-applicable statement when appropriate")
    for value in document["safety"]:
        _spec_string(value, "safety decision")
    source = {"path": path.relative_to(Path(root).resolve()).as_posix(),
              "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    review_schema = (PRODUCT_SPEC_REVIEW_SCHEMA_V2 if schema == PRODUCT_SPEC_SCHEMA_V2
                     else PRODUCT_SPEC_REVIEW_SCHEMA)
    review = {"schema": review_schema, "run": slug, "source": source,
              "status": "BLOCKED" if any(item["severity"] == "blocking" for item in findings)
              else "READY_FOR_USER_CONFIRMATION", "user_confirmation_required": True,
              "target": target, "hardware": hardware, "features": features,
              "constraints": constraints, "safety": document["safety"],
              "sources": sources, "questions": questions, "proposed_checks": proposed,
              "findings": findings}
    if schema == PRODUCT_SPEC_SCHEMA_V2:
        review["connections"] = connections
    review["review_sha256"] = _canonical_sha(review)
    return _bind_review_to_board(review, state)


def set_features(root, slug, items, now=None):
    """Keep a small product feature list; its state follows the current build."""
    if not isinstance(items, list) or not items:
        raise FlowError("features need a non-empty list")
    normalized, seen = [], set()
    for index, raw in enumerate(items, 1):
        if not isinstance(raw, dict):
            raise FlowError("feature must be an object with id/title")
        feature_id = str(raw.get("id") or "f-%03d" % index)
        title = str(raw.get("title") or raw.get("text") or "").strip()
        if not title:
            raise FlowError("feature %s needs a title" % feature_id)
        if feature_id in seen:
            raise FlowError("duplicate feature id: %s" % feature_id)
        kind = raw.get("evidence_kind", "human")
        evidence_match = raw.get("evidence_match")
        if kind == "log":
            evidence_match = _spec_string(evidence_match, "literal log evidence_match")
        elif evidence_match is not None:
            raise FlowError("evidence_match is only valid for evidence_kind=log")
        entry = {"id": feature_id, "title": title}
        for key in ("evidence_kind", "expect", "acceptance", "steps", "evidence_match"):
            if raw.get(key):
                entry[key] = evidence_match if key == "evidence_match" else str(raw[key])
        normalized.append(entry)
        seen.add(feature_id)
    state = load_state(root, slug)
    state["features"] = normalized
    _atomic_json(state_path(root, slug), state)
    return state["features"]


def effective_features(state, root):
    features = state.get("features") or []
    if not features:
        return []
    if not (state.get("spec") or {}).get("confirmed_at"):
        status = "draft"
    else:
        build = _current_build(state)
        if build and _build_is_current(root, state, build) and build.get("status") == "PASS":
            status = "built"
        elif build:
            status = "stale"
        else:
            status = "draft"
    return [dict(item, status=status) for item in features]


def _checklist_items_from_state(root, slug, state):
    """Derive checklist source rows without changing the run state."""
    spec = state.get("spec") or {}
    if spec.get("file") and spec.get("contract_schema") in (
            PRODUCT_SPEC_SCHEMA, PRODUCT_SPEC_SCHEMA_V2, PRODUCT_SPEC_SCHEMA_V3):
        spec_path = _inside(root, state_dir(root, slug) / spec["file"], must_exist=True)
        if _sha_file(spec_path) != spec.get("sha256"):
            raise FlowError("confirmed spec file changed; reconfirm before generating a checklist")
        _, _, document = _read_product_spec(root, spec_path)
        if not isinstance(document, dict) or document.get("schema") != spec.get("contract_schema"):
            raise FlowError("confirmed structured spec schema changed; reconfirm before generating a checklist")
        review = review_spec(root, slug, spec_path)
        reviewed_sources = spec.get("reviewed_sources_sha256")
        needs_source_pin = spec.get("contract_schema") == PRODUCT_SPEC_SCHEMA_V3
        if (review["status"] != "READY_FOR_USER_CONFIRMATION" or
                (needs_source_pin and not reviewed_sources) or
                (reviewed_sources and _canonical_sha(review["sources"]) != reviewed_sources)):
            raise FlowError("confirmed spec hardware sources changed; review and reconfirm before generating a checklist")
        items = []
        for feature in document.get("features", []):
            for acceptance in feature.get("acceptance", []):
                variants = ([item["id"] for item in document["variants"]]
                            if spec["contract_schema"] == PRODUCT_SPEC_SCHEMA_V3 and
                            "variant_ids" not in acceptance else acceptance.get("variant_ids", [None]))
                for variant_id in variants:
                    variant_title = ""
                    if variant_id is not None:
                        variant_title = next(item["title"] for item in document["variants"]
                                             if item["id"] == variant_id)
                    label = ("[%s] " % variant_title) if variant_title else ""
                    entry = {"id": "c-%03d" % (len(items) + 1),
                             "feature_id": feature["id"],
                             "acceptance_id": acceptance["id"],
                             "feature": label + feature["title"],
                             "expect": acceptance["text"],
                             "steps": feature["behavior"],
                             "evidence_kind": acceptance.get("evidence_kind", "human"),
                             "blocking": True}
                    if "evidence_match" in acceptance:
                        entry["evidence_match"] = acceptance["evidence_match"]
                    if variant_id is not None:
                        entry["variant_id"] = variant_id
                    items.append(entry)
        if not items:
            raise FlowError("confirmed structured spec has no acceptance items for the testing checklist")
        return items
    features = state.get("features") or []
    if not features:
        raise FlowError("no product features; call set-features first")
    items = []
    for index, feature in enumerate(features, 1):
        kind = feature.get("evidence_kind") or "human"
        if kind not in ("ui_bench", "at", "log", "human", "other"):
            kind = "other"
        items.append({"id": "c-%03d" % index, "feature_id": feature["id"],
                      "feature": feature["title"],
                      "expect": feature.get("expect") or feature["title"],
                      "steps": feature.get("steps", ""), "evidence_kind": kind,
                      "blocking": True})
        if feature.get("evidence_match"):
            items[-1]["evidence_match"] = feature["evidence_match"]
    return items


def _normalize_checklist(state, items, now=None):
    """Build the canonical NOT RUN checklist object without writing state."""
    if not isinstance(items, list) or not items:
        raise FlowError("checklist needs a non-empty list of items")
    normalized, seen = [], set()
    for index, raw in enumerate(items, 1):
        if not isinstance(raw, dict):
            raise FlowError("checklist item must be an object")
        item_id = str(raw.get("id") or "c-%03d" % index)
        if item_id in seen:
            raise FlowError("duplicate checklist id: %s" % item_id)
        feature = str(raw.get("feature") or raw.get("title") or "").strip()
        expect = str(raw.get("expect") or raw.get("expected") or "").strip()
        if not feature or not expect:
            raise FlowError("checklist item %s needs feature and expect" % item_id)
        kind = str(raw.get("evidence_kind") or "other")
        if kind not in ("ui_bench", "at", "log", "human", "other"):
            raise FlowError("checklist evidence_kind must be ui_bench|at|log|human|other")
        entry = {"id": item_id, "feature": feature, "expect": expect,
                 "steps": raw.get("steps", ""), "evidence_kind": kind,
                 "blocking": bool(raw.get("blocking", True)),
                 "status": "NOT RUN", "note": "",
                 "recorded_at": None, "build_id": None}
        if "bench_expect" in raw:
            entry["bench_expect"] = _spec_string(raw["bench_expect"], "UI bench expected log")
        if "evidence_match" in raw:
            if kind != "log":
                raise FlowError("evidence_match is only valid for evidence_kind=log")
            entry["evidence_match"] = _spec_string(raw["evidence_match"], "literal log evidence_match")
        elif kind == "log":
            raise FlowError("log checklist item needs evidence_match: an exact log substring")
        if raw.get("feature_id"):
            entry["feature_id"] = str(raw["feature_id"])
        if raw.get("acceptance_id"):
            entry["acceptance_id"] = str(raw["acceptance_id"])
        if raw.get("variant_id"):
            entry["variant_id"] = str(raw["variant_id"])
        normalized.append(entry)
        seen.add(item_id)
    return {"schema": "lsdk-device-checklist/1",
            "spec_sha256": state["spec"]["sha256"],
            "created_at": _iso(_now(now)), "items": normalized}


def checklist_preview(root, slug, now=None):
    """Derive the current checklist without modifying the expert state."""
    state = load_state(root, slug)
    _require_confirmed(state)
    return _normalize_checklist(state, _checklist_items_from_state(root, slug, state), now)


def export_checklist(root, slug, output, now=None):
    """Write a source-bound checklist candidate without changing state.json."""
    root = Path(root).resolve()
    checklist = checklist_preview(root, slug, now=now)
    target = _inside(root, output, must_exist=False)
    allowed = (state_dir(root, slug) / "checklists").resolve()
    if (target.suffix.lower() != ".json" or target == allowed or
            not target.is_relative_to(allowed)):
        raise FlowError("checklist export must be a .json file under out/expert/%s/checklists/" % slug)
    _atomic_json(target, checklist)
    return {"checklist": checklist, "artifact": _artifact(root, target, "testing-checklist-candidate")}


def checklist_from_features(root, slug, now=None):
    """Install a NOT RUN checklist from confirmed acceptance items or legacy features."""
    state = load_state(root, slug)
    _require_confirmed(state)
    checklist = _normalize_checklist(
        state, _checklist_items_from_state(root, slug, state), now)
    state["checklist"] = checklist
    _atomic_json(state_path(root, slug), state)
    return checklist


CHECK_STATUSES = ("PASS", "FAIL", "NOT RUN", "UNVERIFIED", "BLOCKED")


def set_checklist(root, slug, items, now=None):
    """Install a device-test checklist bound to the confirmed spec."""
    state = load_state(root, slug)
    _require_confirmed(state)
    state["checklist"] = _normalize_checklist(state, items, now)
    _atomic_json(state_path(root, slug), state)
    return state["checklist"]


def effective_checklist(state, root):
    checklist = state.get("checklist")
    if not checklist:
        return {"status": "NOT RUN", "items": [], "summary": {"PASS": 0, "FAIL": 0,
                "NOT RUN": 0, "UNVERIFIED": 0, "BLOCKED": 0, "STALE": 0}}
    spec_now = state.get("spec", {}).get("sha256")
    build = _current_build(state) or {}
    spec_stale = checklist.get("spec_sha256") != spec_now
    build_current = bool(build and _build_is_current(root, state, build)
                         and build.get("status") == "PASS")
    effective, summary = [], {"PASS": 0, "FAIL": 0, "NOT RUN": 0, "UNVERIFIED": 0,
                              "BLOCKED": 0, "STALE": 0}
    stale_any = False
    for raw in checklist.get("items", []):
        item = dict(raw)
        reason = ""
        if spec_stale:
            reason = "spec changed"
        elif item.get("status") in ("PASS", "FAIL") and item.get("build_id") != build.get("build_id"):
            reason = "build changed"
            item["recorded_status"] = item["status"]
            item["status"] = "STALE"
            stale_any = True
        elif (item.get("status") == "PASS" and not build_current):
            reason = "build is not current"
            item["recorded_status"] = item["status"]
            item["status"] = "STALE"
            stale_any = True
        elif item.get("status") in ("PASS", "FAIL"):
            references = [item.get("evidence")]
            additional = item.get("additional_evidence", [])
            references.extend(item.get(key) for key in ("vibe_receipt", "manual_record", "matched_log")
                              if item.get(key) is not None)
            malformed_additional = not isinstance(additional, list)
            if isinstance(additional, list):
                malformed_additional = any(not isinstance(reference, dict)
                                           for reference in additional)
                references.extend(additional)
            if (malformed_additional or
                    (item.get("status") == "PASS" and not any(references)) or
                    any(reference is not None and not _artifact_is_current(root, reference)
                        for reference in references) or
                    (item.get("status") == "PASS" and
                     not _checklist_proof_is_current(root, item, build))):
                reason = "checklist evidence changed or is missing"
                item["recorded_status"] = item["status"]
                item["status"] = "STALE"
                stale_any = True
        if item.get("status") not in summary:
            summary[item["status"]] = 0
        summary[item["status"]] += 1
        if reason:
            item["reason"] = reason
        effective.append(item)
    if spec_stale:
        status = "STALE"
    elif stale_any or (not build_current and any(i["status"] in ("PASS", "FAIL") for i in effective)):
        status = "STALE"
    elif effective and all(i["status"] == "PASS" for i in effective if i.get("blocking")):
        status = "PASS" if all(i["status"] == "PASS" for i in effective) else "PARTIAL"
    elif any(i["status"] == "FAIL" for i in effective):
        status = "FAIL"
    else:
        status = "NOT RUN"
    return {"status": status, "items": effective, "summary": summary}


def _checklist_blockers(state, root):
    checklist = effective_checklist(state, root)
    return [item for item in checklist["items"]
            if item.get("blocking") and item.get("status") != "PASS"]


def _checklist_proof_is_current(root, item, build):
    kind = item.get("evidence_kind")
    try:
        if kind == "ui_bench":
            return True
        if kind in ("at", "log"):
            receipt = item.get("vibe_receipt")
            if not isinstance(receipt, dict):
                return False
            check = "at" if kind == "at" else "boot"
            proof = _verified_vibe_check(root, receipt["path"], build, item, check,
                                         expected_status=item.get("status"),
                                         require_log_match=kind == "log")
            if (proof["record"].get("id") != item.get("vibe_record_id") or
                    proof["record"].get("status") != item.get("status")):
                return False
            if kind == "log":
                return proof["matched_artifact"] == item.get("matched_log")
            return True
        if kind == "human":
            manual = item.get("manual_record")
            receipt = item.get("vibe_receipt")
            if not isinstance(manual, dict) or not isinstance(receipt, dict):
                return False
            verified = _verified_manual_observation(
                root, manual["path"], receipt["path"], build, item)
            return (verified["record"].get("id") == item.get("manual_record_id") and
                    verified["record"].get("status") == item.get("status"))
        return False
    except (evidence.EvidenceError, FlowError, OSError, ValueError, KeyError, TypeError):
        return False


def record_checklist_item(root, slug, item_id, status, evidence=None, note="",
                          actor="testing", build_id=None, now=None,
                          additional_evidence=None, _verified_evidence_kind=None,
                          _proof_refs=None):
    """Test expert records one live checklist result; PASS requires evidence."""
    if actor != "testing":
        raise FlowError("checklist results must be recorded by the testing role")
    if status not in CHECK_STATUSES:
        raise FlowError("checklist status must be one of: %s" % ", ".join(CHECK_STATUSES))
    state = load_state(root, slug)
    if not state.get("checklist"):
        raise FlowError("no checklist; call set-checklist first")
    build = _require_build_pass(root, state)
    if build_id is not None and build_id != build.get("build_id"):
        raise FlowError("checklist result must name the current build")
    additional_evidence = list(additional_evidence or [])
    if status == "PASS" and not evidence and not additional_evidence:
        if not _proof_refs:
            raise FlowError("a checklist PASS needs validated evidence (or --evidence for a human artifact)")
    target = next((item for item in state["checklist"].get("items", [])
                   if item.get("id") == item_id), None)
    if target is None:
        raise FlowError("no checklist item %r" % item_id)
    if status in ("PASS", "FAIL"):
        kind = target.get("evidence_kind")
        if kind == "ui_bench" and status == "PASS" and _verified_evidence_kind != "ui_bench":
            raise FlowError("ui_bench checklist PASS needs record-check --ui-bench-json with a matching bench_expect")
        if kind in ("at", "log", "human") and _verified_evidence_kind != kind:
            raise FlowError("%s checklist %s needs its type-specific validated receipt" % (status, kind))
        if kind == "other" and status == "PASS":
            raise FlowError("evidence_kind=other has no PASS verifier; select ui_bench, at, log or human")
    target.update({"status": status, "note": note, "build_id": build.get("build_id"),
                   "recorded_at": _iso(_now(now)),
                   "spec_sha256": state["spec"]["sha256"]})
    if evidence:
        target["evidence"] = _artifact(root, evidence, "evidence")
    if additional_evidence:
        target["additional_evidence"] = [
            _artifact(root, path, "evidence") for path in additional_evidence]
    if _proof_refs:
        target.update(_proof_refs)
    _atomic_json(state_path(root, slug), state)
    return target


def record_check_from_ui_bench(root, slug, item_id, bench_json, evidence=None, note="", now=None):
    """Accept an lsdk-ui-bench/1 JSON result as a checklist PASS receipt.

    The JSON file is itself hashed as evidence; an optional screenshot/log can
    be supplied separately. Only a successful bench result can mark the item
    PASS, and the checklist item must declare evidence_kind=ui_bench.
    """
    source = _inside(root, bench_json, must_exist=True)
    try:
        result = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FlowError("cannot read ui_bench result JSON: %s" % exc) from exc
    if (not isinstance(result, dict)
            or result.get("schema") != "lsdk-ui-bench/1"
            or result.get("ok") is not True
            or result.get("action") not in ("tap", "swipe")
            or type(result.get("exit_code")) is not int or result["exit_code"] != 0):
        raise FlowError("ui_bench JSON must be a successful lsdk-ui-bench/1 result")
    state = load_state(root, slug)
    if not state.get("checklist"):
        raise FlowError("no checklist; call set-checklist first")
    target = next((item for item in state["checklist"].get("items", [])
                   if item.get("id") == item_id), None)
    if target is None:
        raise FlowError("no checklist item %r" % item_id)
    if target.get("evidence_kind") != "ui_bench":
        raise FlowError("checklist item %s is not evidence_kind=ui_bench" % item_id)
    expected_log = result.get("expected_log")
    expected_ack = result.get("expected_ack")
    command = result.get("command")
    log_value = result.get("log")
    if not isinstance(target.get("bench_expect"), str) or not target["bench_expect"].strip():
        raise FlowError("checklist item needs bench_expect before UI bench can prove a PASS")
    if expected_log != target["bench_expect"]:
        raise FlowError("ui_bench expected_log does not match this checklist item bench_expect")
    if not all(isinstance(value, str) and value.strip()
               for value in (expected_log, expected_ack, command, log_value)):
        raise FlowError("ui_bench PASS needs command, device acknowledgement, expected log and log path")
    log_path = _inside(root, log_value, must_exist=True)
    try:
        log_text = log_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise FlowError("cannot read ui_bench capture log: %s" % exc) from exc
    marker = "[capture] sent " + command
    sent_at = log_text.rfind(marker)
    if sent_at < 0:
        raise FlowError("ui_bench capture log does not contain the executed command")
    after = log_text[sent_at + len(marker):]
    if expected_ack not in after or expected_log not in after:
        raise FlowError("ui_bench capture log does not contain the command acknowledgement and expected log")
    supporting = [log_path]
    if evidence:
        supporting.append(evidence)
    return record_checklist_item(root, slug, item_id, "PASS",
                                 evidence=source, additional_evidence=supporting,
                                 note=note or "ui_bench %s expected %s" %
                                 (result["action"], expected_log),
                                 actor="testing", now=now,
                                 _verified_evidence_kind="ui_bench")


def record_check_from_vibe(root, slug, item_id, vibe_receipt=None, manual_record=None,
                           evidence_file=None, note="", now=None, expected_status="PASS"):
    """Record an acceptance-matched pass or failure from current typed evidence."""
    if expected_status not in ("PASS", "FAIL"):
        raise FlowError("typed receipt result must be PASS or FAIL")
    state = load_state(root, slug)
    checklist = state.get("checklist") or {}
    target = next((item for item in checklist.get("items", []) if item.get("id") == item_id), None)
    if target is None:
        raise FlowError("no checklist item %r" % item_id)
    build = _require_build_pass(root, state)
    kind = target.get("evidence_kind")
    if kind not in ("at", "log", "human"):
        raise FlowError("type-specific receipt applies only to at, log or human checklist items")
    if not vibe_receipt:
        raise FlowError("%s checklist evidence needs --vibe-receipt" % kind)
    if kind == "human":
        if not manual_record:
            raise FlowError("human checklist evidence also needs --manual-record")
        verified = _verified_manual_observation(root, manual_record, vibe_receipt, build, target)
        record = verified["record"]
        status = record["status"]
        if status != expected_status:
            raise FlowError("manual observation result does not match requested checklist status")
        artifact = verified["artifact"]
        receipt_artifact = evidence.artifact(vibe_receipt, root, "vibe-verdict")
        proof_refs = {"manual_record": artifact, "manual_record_id": record["id"],
                      "vibe_receipt": receipt_artifact, "vibe_run_id": verified["vibe"]["run_id"],
                      "package_sha256": verified["vibe"]["package_sha256"],
                      "device_id": verified["vibe"]["device_id"]}
        support = [entry["path"] for entry in record["artifacts"]]
    else:
        if manual_record:
            raise FlowError("--manual-record is only valid for evidence_kind=human")
        check = "at" if kind == "at" else "boot"
        verified = _verified_vibe_check(root, vibe_receipt, build, target, check,
                                        expected_status=expected_status,
                                        require_log_match=kind == "log")
        record = verified["record"]
        status = record["status"]
        receipt_artifact = evidence.artifact(vibe_receipt, root, "vibe-verdict")
        proof_refs = {"vibe_receipt": receipt_artifact, "vibe_record_id": record["id"],
                      "vibe_run_id": verified["proof"]["run_id"],
                      "package_sha256": verified["proof"]["package_sha256"],
                      "device_id": verified["proof"]["device_id"]}
        support = []
        if verified["matched_artifact"] is not None:
            proof_refs["matched_log"] = verified["matched_artifact"]
            support.append(verified["matched_artifact"]["path"])
    if status != expected_status:
        raise FlowError("type-specific receipt result does not match requested checklist status")
    return record_checklist_item(root, slug, item_id, status, evidence=evidence_file,
                                 additional_evidence=support, note=note or
                                 "%s evidence from %s record %s" % (kind, record["executor"], record["id"]),
                                 actor="testing", now=now,
                                 _verified_evidence_kind=kind, _proof_refs=proof_refs)


def confirm_spec(root, slug, spec_file, confirmed_by="user", now=None, reviewed_sha256=None):
    """Product expert's exit gate: copy the spec in and lock its digest."""
    state = load_state(root, slug)
    _require_board_selection(root, state)
    if not confirmed_by or confirmed_by == "ai":
        raise FlowError("spec confirmation must be by the user, not an AI role")
    open_blocking = _blocking_questions(state)
    if open_blocking:
        raise FlowError("blocking product question(s) still open: %s"
                        % ", ".join(item["id"] for item in open_blocking))
    source, data, document = _read_product_spec(root, spec_file)
    if not data.strip():
        raise FlowError("spec file is empty: %s" % spec_file)
    review = None
    if isinstance(document, dict) and "schema" in document:
        if document.get("schema") not in (PRODUCT_SPEC_SCHEMA, PRODUCT_SPEC_SCHEMA_V2,
                                           PRODUCT_SPEC_SCHEMA_V3):
            raise FlowError("unsupported structured product spec schema: %r" % document.get("schema"))
        review = review_spec(root, slug, spec_file)
        if review["status"] != "READY_FOR_USER_CONFIRMATION":
            raise FlowError("structured spec review is not ready; resolve blocking findings first")
        if review["source"]["sha256"] != hashlib.sha256(data).hexdigest():
            raise FlowError("spec changed while its review was being confirmed; review it again")
        if reviewed_sha256 != review["review_sha256"]:
            raise FlowError("structured spec review hash is missing or stale; run review-spec again")
    suffix = source.suffix.lower()
    if suffix not in (".json", ".yaml", ".yml", ".md", ".txt"):
        suffix = ".txt"
    target = state_dir(root, slug) / ("spec%s" % suffix)
    target.write_bytes(data)
    state["spec"] = {"file": target.name, "sha256": hashlib.sha256(data).hexdigest(),
                      "confirmed_at": _iso(_now(now)), "confirmed_by": confirmed_by,
                      "target_id": state["board_selection"]["target_id"],
                      "board_profile_sha256": state["board_selection"]["profile_sha256"]}
    if review:
        state["spec"].update(contract_schema=document["schema"],
                             reviewed_sha256=review["review_sha256"],
                             reviewed_sources_sha256=_canonical_sha(review["sources"]))
    _atomic_json(state_path(root, slug), state)
    return state["spec"]


def _current_build(state):
    return state.get("phases", {}).get("build")


def _normalize_executor(value, legacy_role):
    """Keep executor metadata opaque; a missing executor is legacy-role scoped."""
    if value is None:
        return {"id": "legacy:%s" % legacy_role, "kind": "legacy"}
    if isinstance(value, str):
        value = {"id": value}
    if not isinstance(value, dict) or not str(value.get("id", "")).strip():
        raise FlowError("executor must be an id or an object with a non-empty id")
    result = {"id": str(value["id"]).strip(), "kind": str(value.get("kind") or "agent")}
    for key in ("model", "prompt_variant", "session"):
        if value.get(key) not in (None, ""):
            result[key] = str(value[key])
    return result


def _resolve_executor(state, phase, role, executor):
    if executor is None:
        assignments = state.get("assignments") or {}
        assigned = assignments.get(role)
        if not assigned and role != PHASE_ROLES[phase][0]:
            assigned = assignments.get(PHASE_ROLES[phase][0])
        if assigned:
            executor = assigned
    return _normalize_executor(executor, role)


def _build_is_current(root, state, build):
    spec = state.get("spec") or {}
    if not (build and spec.get("sha256") and build.get("spec_sha256") == spec["sha256"]):
        return False
    selection = state.get("board_selection") or {}
    if (not _board_selection_current(root, state) or
            build.get("target_id") != selection.get("target_id") or
            build.get("board_profile_sha256") != selection.get("profile_sha256")):
        return False
    if root is not None and not _confirmed_spec_sources_current(root, state):
        return False
    if root is not None:
        recorded = build.get("revisions") or {}
        current = _current_revisions(root, state)
        if recorded != current:
            return False
    build_kind = build.get("build_kind") if build.get("build_kind") in BUILD_KINDS else "unknown"
    if build_kind == "product":
        try:
            return bool(build.get("bundle") and
                        _verified_product_bundle(root, build["bundle"]["path"],
                                                 build.get("build_id")) == build["bundle"])
        except (FlowError, OSError, ValueError, KeyError, TypeError):
            return False
    if build.get("bundle"):
        return False
    return True


def _confirmed_spec_sources_current(root, state):
    """Revalidate pinned hardware facts before treating any product stage as current."""
    spec = state.get("spec") or {}
    selection = state.get("board_selection") or {}
    if (not _board_selection_current(root, state) or
            spec.get("target_id") != selection.get("target_id") or
            spec.get("board_profile_sha256") != selection.get("profile_sha256")):
        return False
    schema = spec.get("contract_schema")
    supported = (PRODUCT_SPEC_SCHEMA, PRODUCT_SPEC_SCHEMA_V2, PRODUCT_SPEC_SCHEMA_V3)
    if schema not in supported:
        return True
    reviewed_sources = spec.get("reviewed_sources_sha256")
    if not reviewed_sources:
        # Older product-spec/1 states predate source-digest pinning; preserve their
        # readable legacy semantics. Newer schemas must always have a source pin.
        return schema == PRODUCT_SPEC_SCHEMA
    try:
        path = _inside(root, state_dir(root, state["slug"]) / spec["file"], must_exist=True)
        if _sha_file(path) != spec.get("sha256"):
            return False
        review = review_spec(root, state["slug"], path)
        return (review["status"] == "READY_FOR_USER_CONFIRMATION" and
                _canonical_sha(review["sources"]) == reviewed_sources)
    except (FlowError, OSError, ValueError, KeyError, TypeError):
        return False


def _verified_product_bundle(root, bundle_path, expected_build_id=None):
    path = _inside(root, bundle_path, must_exist=True, allow_dir=True)
    result = artifact_bundle.verify_bundle(path, root)
    if (not isinstance(result, dict) or result.get("certified") is not True or
            result.get("identity_known") is not True or
            result.get("identity_status") != artifact_bundle.IDENTITY_KNOWN or
            result.get("device_identity") != artifact_bundle.IDENTITY_UNKNOWN):
        raise FlowError("product build needs a currently certified host bundle; bundle never proves device identity")
    run_id = result.get("run_id")
    if not isinstance(run_id, str) or not ID_RE.fullmatch(run_id):
        raise FlowError("certified bundle has no valid build run identity")
    if expected_build_id is not None and expected_build_id != run_id:
        raise FlowError("build ID must equal the certified artifact bundle run ID")
    manifest_path = result.get("manifest_path")
    package = result.get("package")
    if (not isinstance(manifest_path, str) or not evidence.SHA256.fullmatch(str(result.get("manifest_sha256", ""))) or
            not isinstance(package, dict) or not evidence.SHA256.fullmatch(str(package.get("sha256", "")))):
        raise FlowError("certified bundle has no valid package SHA256")
    manifest = evidence.artifact(manifest_path, root, "artifact-bundle-manifest")
    if manifest["sha256"] != result.get("manifest_sha256"):
        raise FlowError("artifact bundle manifest changed after verification")
    package_artifact = evidence.artifact(package.get("path"), root, "firmware-package")
    if (package_artifact["sha256"] != package["sha256"] or
            package_artifact["size"] != package.get("size")):
        raise FlowError("artifact bundle package changed after verification")
    return {"path": path.relative_to(Path(root).resolve()).as_posix(), "run_id": run_id,
            "manifest": manifest, "package": package_artifact}


def _unique_receipt_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise FlowError("execution receipt contains a duplicate JSON key: %s" % key)
        result[key] = value
    return result


def _read_unique_document(root, value, label, max_bytes=8 * 1024 * 1024):
    path = _inside(root, value, must_exist=True)
    if path.stat().st_size > max_bytes:
        raise FlowError("%s exceeds %d bytes" % (label, max_bytes))
    try:
        document = json.loads(path.read_text(encoding="utf-8"),
                              object_pairs_hook=_unique_receipt_pairs)
    except FlowError:
        raise
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise FlowError("cannot parse %s" % label) from exc
    if not isinstance(document, dict):
        raise FlowError("%s must contain a JSON object" % label)
    return path, document


def _read_execution_receipt(root, receipt_path, label):
    path, document = _read_unique_document(root, receipt_path, label + " receipt")
    return path, document


def _verified_sim_receipt(root, receipt_path, build=None):
    path, raw = _read_execution_receipt(root, receipt_path, "simulator")
    try:
        record = evidence.validate_record(raw, root)
    except (evidence.EvidenceError, TypeError) as exc:
        raise FlowError("simulator execution record is invalid: " + str(exc)) from exc
    if (record["executor"] not in {"run.py", "judge.py"} or record["kind"] != "sim" or
            record["status"] != "PASS" or record.get("exit_code") != 0 or
            not isinstance(record.get("frame"), dict)):
        raise FlowError("sim PASS needs a successful run.py/judge.py frame comparison receipt")
    if build is not None:
        try:
            executed = datetime.datetime.fromisoformat(record["started_at"])
            built = datetime.datetime.fromisoformat(build["recorded_at"])
        except (KeyError, TypeError, ValueError) as exc:
            raise FlowError("simulator receipt cannot be ordered after the current build") from exc
        if executed < built:
            raise FlowError("simulator receipt predates the current build record")
    return {"artifact": evidence.artifact(path, root, "sim-receipt"),
            "record_id": record["id"], "run_id": record["run_id"],
            "executor": record["executor"], "frame_sha256": record["frame"]["sha256"]}


def _sim_receipt_is_current(root, record, build):
    reference = record.get("sim_receipt")
    if not isinstance(reference, dict):
        return False
    try:
        if evidence.artifact(reference["path"], root, reference.get("role", "sim-receipt")) != reference:
            return False
        proof = _verified_sim_receipt(root, reference["path"], build)
        return (record.get("sim_record_id") == proof["record_id"] and
                record.get("sim_run_id") == proof["run_id"] and
                record.get("sim_executor") == proof["executor"] and
                record.get("frame_sha256") == proof["frame_sha256"])
    except (evidence.EvidenceError, FlowError, OSError, ValueError, KeyError, TypeError):
        return False


def _verified_vibe_device_receipt(root, receipt_path, build, allow_failed_delivery=False):
    path, document = _read_execution_receipt(root, receipt_path, "vibe")
    successful = (document.get("verdict") == "PASS" and type(document.get("exit_code")) is int and
                  document.get("exit_code") == 0 and document.get("delivery_complete") is True and
                  isinstance(document.get("coverage"), dict) and document["coverage"].get("complete") is True)
    failed = (document.get("verdict") == "FAIL" and type(document.get("exit_code")) is int and
              document.get("exit_code") != 0 and document.get("delivery_complete") is False and
              isinstance(document.get("coverage"), dict) and document["coverage"].get("complete") is False)
    if document.get("tool") != "vibe.py" or not successful and not (allow_failed_delivery and failed):
        raise FlowError("typed checklist evidence needs a strict vibe.py PASS receipt or a real failed-check receipt")
    run_id, intent_sha256 = document.get("run_id"), document.get("intent_sha256")
    if not isinstance(run_id, str) or not ID_RE.fullmatch(run_id) or not evidence.SHA256.fullmatch(str(intent_sha256 or "")):
        raise FlowError("vibe receipt is missing its run or intent identity")
    package_sha256 = build["bundle"]["package"]["sha256"]
    if document.get("package_sha256") != package_sha256:
        raise FlowError("vibe receipt package does not match the current certified build")
    raw_records = document.get("records")
    if not isinstance(raw_records, list) or not raw_records:
        raise FlowError("vibe receipt has no execution records")
    records = []
    try:
        for raw in raw_records:
            records.append(evidence.validate_record(raw, root, run_id=run_id,
                                                    intent_sha256=intent_sha256))
    except (evidence.EvidenceError, TypeError) as exc:
        raise FlowError("vibe execution record is invalid: " + str(exc)) from exc
    if successful:
        identity_records = [record for record in records if record["executor"] == "vibe.py" and
                            record["kind"] == "device" and record["check"] in {"boot", "at"} and
                            record["status"] == "PASS" and record.get("exit_code") == 0 and
                            record.get("device_binding") == "flash_verified_this_run" and
                            record.get("package_sha256") == package_sha256 and
                            re.fullmatch(r"usb-[0-9a-f]{64}", str(record.get("device_id", "")))]
    else:
        identity_records = [record for record in records if record["executor"] == "vibe.py" and
                            record["kind"] == "device" and record.get("check") in {"flash", "boot", "at"} and
                            record.get("status") in {"PASS", "FAIL"} and
                            record.get("device_binding") == "flash_verified_this_run" and
                            record.get("package_sha256") == package_sha256 and
                            re.fullmatch(r"usb-[0-9a-f]{64}", str(record.get("device_id", "")))]
    device_ids = {record["device_id"] for record in identity_records}
    if not identity_records or len(device_ids) != 1:
        raise FlowError("vibe receipt needs records bound to one stable USB identity and this package")
    matches = [record for record in records if record["executor"] == "vibe.py" and
               record["kind"] == "device" and record["check"] in {"boot", "at"} and
               record.get("device_binding") == "flash_verified_this_run" and
               record.get("package_sha256") == package_sha256 and record.get("device_id") in device_ids]
    return {"artifact": evidence.artifact(path, root, "vibe-verdict"), "run_id": run_id,
            "verdict": document["verdict"], "intent_sha256": intent_sha256,
            "package_sha256": package_sha256,
            "device_id": next(iter(device_ids)),
            "record_ids": [record["id"] for record in matches], "records": records}


def _verified_vibe_check(root, receipt_path, build, item, check, expected_status="PASS",
                         require_log_match=False):
    acceptance_id = item.get("acceptance_id")
    if not isinstance(acceptance_id, str) or not acceptance_id:
        raise FlowError("%s checklist result needs an acceptance_id" % check)
    if expected_status not in ("PASS", "FAIL"):
        raise FlowError("typed vibe evidence status must be PASS or FAIL")
    proof = _verified_vibe_device_receipt(root, receipt_path, build,
                                          allow_failed_delivery=expected_status == "FAIL")
    if proof["verdict"] != expected_status:
        raise FlowError("strict vibe verdict does not match the requested checklist result")
    matches = [record for record in proof["records"]
               if record.get("executor") == "vibe.py" and record.get("kind") == "device" and
               record.get("check") == check and record.get("status") == expected_status and
               (expected_status != "PASS" or record.get("exit_code") == 0) and
               (expected_status != "FAIL" or type(record.get("exit_code")) is int) and
               isinstance(record.get("argv"), list) and bool(record["argv"]) and
               all(isinstance(arg, str) and arg for arg in record["argv"]) and
               isinstance(record.get("artifacts"), list) and bool(record["artifacts"]) and
               record.get("acceptance_ids") and
               acceptance_id in record["acceptance_ids"] and
               record.get("device_binding") == "flash_verified_this_run" and
               record.get("package_sha256") == proof["package_sha256"] and
               record.get("device_id") == proof["device_id"]]
    if not matches:
        raise FlowError("strict vibe receipt has no %s %s record for acceptance %s" %
                        (expected_status, check, acceptance_id))
    if require_log_match:
        expected = item.get("evidence_match")
        if not isinstance(expected, str) or not expected:
            raise FlowError("log checklist result needs an exact evidence_match substring")
        found = []
        for record in matches:
            for artifact_ref in record.get("artifacts", []):
                artifact_path = _inside(root, artifact_ref["path"], must_exist=True)
                data = artifact_path.read_bytes()
                for encoding in ("utf-8", "gbk"):
                    try:
                        text = data.decode(encoding)
                        break
                    except UnicodeDecodeError:
                        text = None
                if text is None:
                    text = data.decode("utf-8", errors="replace")
                if (expected in text) == (expected_status == "PASS"):
                    found.append((record, artifact_ref))
        if not found:
            message = ("strict vibe evidence log does not contain evidence_match" if expected_status == "PASS"
                       else "strict vibe evidence log still contains evidence_match")
            raise FlowError(message)
        record, matched_artifact = found[0]
        return {"proof": proof, "record": record, "matched_artifact": matched_artifact}
    return {"proof": proof, "record": matches[0], "matched_artifact": None}


def _verified_manual_observation(root, record_path, vibe_receipt, build, item):
    path, record = _read_unique_document(root, record_path, "manual observation record", 1024 * 1024)
    try:
        evidence.validate_record(record, root)
    except evidence.EvidenceError as exc:
        raise FlowError("manual observation record is invalid: " + str(exc)) from exc
    acceptance_id = item.get("acceptance_id")
    if not isinstance(acceptance_id, str) or not acceptance_id:
        raise FlowError("human checklist PASS needs an acceptance_id")
    if (record.get("executor") != "delivery_contract.py" or record.get("kind") != "manual" or
            record.get("check") != "manual" or record.get("status") not in ("PASS", "FAIL") or
            acceptance_id not in record.get("acceptance_ids", [])):
        raise FlowError("human checklist evidence must be a delivery_contract manual record for this acceptance")
    if item.get("variant_id") and record.get("variant_id") != item["variant_id"]:
        raise FlowError("manual observation variant does not match the checklist variant")
    proof = _verified_vibe_device_receipt(root, vibe_receipt, build)
    if (record.get("run_id") != proof["run_id"] or
            record.get("intent_sha256") != proof["intent_sha256"]):
        raise FlowError("manual observation and device evidence must belong to the same strict vibe run and intent")
    flashes = [entry for entry in proof["records"]
               if entry.get("executor") == "vibe.py" and entry.get("kind") == "device" and
               entry.get("check") == "flash" and entry.get("status") == "PASS" and
               entry.get("device_binding") == "flash_verified_this_run" and
               entry.get("package_sha256") == proof["package_sha256"] and
               entry.get("device_id") == proof["device_id"]]
    if len(flashes) != 1:
        raise FlowError("manual observation needs exactly one verified flash in the current vibe receipt")
    observation = record.get("observation")
    if (not isinstance(observation, dict) or
            observation.get("firmware_sha256") != proof["package_sha256"] or
            record.get("package_sha256") != proof["package_sha256"] or
            record.get("device_binding") != "flash_verified_this_run" or
            record.get("device_id") != proof["device_id"]):
        raise FlowError("manual observation is not bound to the current package and USB identity")
    try:
        observed = datetime.datetime.fromisoformat(observation["observed_at"])
        flashed = datetime.datetime.fromisoformat(flashes[0]["finished_at"])
        if observed < flashed:
            raise ValueError("observation predates flash")
    except (KeyError, TypeError, ValueError) as exc:
        raise FlowError("manual observation time does not follow the current verified flash") from exc
    return {"record": record, "artifact": evidence.artifact(path, root, "manual-observation-record"),
            "vibe": proof}


def _device_receipt_is_current(root, record, build):
    reference = record.get("vibe_receipt")
    if not isinstance(reference, dict):
        return False
    try:
        if evidence.artifact(reference["path"], root, reference.get("role", "vibe-verdict")) != reference:
            return False
        proof = _verified_vibe_device_receipt(root, reference["path"], build)
        return (record.get("vibe_run_id") == proof["run_id"] and
                record.get("package_sha256") == proof["package_sha256"] and
                record.get("device_id") == proof["device_id"] and
                record.get("vibe_record_ids") == proof["record_ids"])
    except (evidence.EvidenceError, FlowError, OSError, ValueError, KeyError, TypeError):
        return False


def _handoff_content(document):
    return {key: value for key, value in document.items()
            if key not in {"dispatch_id", "input_sha256", "created_at"}}


def _wiring_source_ref(reference):
    return {key: reference[key] for key in
            ("kind", "path", "sha256", "question_id", "answer_sha256") if key in reference}


def _wiring_view(review, confirmed_spec):
    """Derive a source-bound wiring summary without claiming physical verification."""
    view = {"schema": WIRING_VIEW_SCHEMA, "status": "not_assessed",
            "spec": confirmed_spec, "review_sha256": None, "physical_verified": False,
            "variants": [], "proves": [],
            "does_not_prove": ["physical wiring", "electrical compatibility", "runtime signal behavior"]}
    if not confirmed_spec:
        view["reason"] = "product spec has not been confirmed"
    elif confirmed_spec.get("schema") not in (PRODUCT_SPEC_SCHEMA_V2, PRODUCT_SPEC_SCHEMA_V3):
        view["reason"] = "confirmed spec schema does not declare sourced connections"
    elif not isinstance(review, dict) or review.get("status") != "READY_FOR_USER_CONFIRMATION":
        raise FlowError("source-checked wiring view requires a current ready structured spec review")
    else:
        view["status"] = "source_checked"
        view["proves"] = ["declared targets and connections were checked against cited sources"]
        view["review_sha256"] = review.get("review_sha256")
        sources = {item.get("target"): item for item in review.get("sources", [])
                   if isinstance(item, dict) and isinstance(item.get("target"), str)}
        if confirmed_spec["schema"] == PRODUCT_SPEC_SCHEMA_V3:
            variants = [(item["id"], item["title"], item["target"], item["hardware"],
                         item["connections"], item["id"] + "/")
                        for item in review.get("variants", [])]
        else:
            variants = [("default", review.get("title", "default"), review.get("target", {}),
                         review.get("hardware", []), review.get("connections", []), "")]

        def source_for(target, label):
            source = sources.get(target)
            if not source or not source.get("kind"):
                raise FlowError("wiring view source is missing for " + label)
            return _wiring_source_ref(source)

        for variant_id, title, target, hardware, connections, prefix in variants:
            target_ref = source_for(prefix + "target", variant_id + "/target")
            hardware_view = []
            for item in hardware:
                status = item.get("status")
                row = {"id": item["id"], "requirement": item["requirement"], "status": status}
                if status == "confirmed":
                    row["source"] = source_for(prefix + item["id"], variant_id + "/" + item["id"])
                elif status == "not_required":
                    row["reason"] = item["reason"]
                else:
                    raise FlowError("confirmed spec contains unresolved hardware for " + variant_id)
                hardware_view.append(row)

            connection_view = []
            for item in connections:
                status = item.get("status")
                row = {"id": item["id"], "requirement": item["requirement"], "status": status}
                if status == "confirmed":
                    row.update({"signal": item["signal"], "from": item["from"], "to": item["to"],
                                "source_excerpt": item["evidence"],
                                "source": source_for(prefix + item["id"],
                                                     variant_id + "/" + item["id"])})
                elif status == "not_required":
                    row["reason"] = item["reason"]
                else:
                    raise FlowError("confirmed spec contains unresolved connections for " + variant_id)
                connection_view.append(row)
            view["variants"].append({"id": variant_id, "title": title,
                                     "target": target.get("description", ""),
                                     "target_source": target_ref, "hardware": hardware_view,
                                     "connections": connection_view})
    view["view_sha256"] = _canonical_sha(view)
    return view


def _wiring_view_prompt(view):
    """Render the machine-readable wiring view as plain prompt lines."""
    def cell(value):
        text = str(value).replace("`", "'").replace("\r", " ").replace("\n", " ")
        return "`%s`" % text

    lines = ["## 板级连接视图（来源核对，不是实机验收）",
             "- wiring view：`%s`；spec：`%s`" %
             (view["view_sha256"], (view.get("spec") or {}).get("sha256") or "NOT RUN"),
             "- physical_verified：`false`；此视图不证明真实接线、电气兼容或运行时信号行为。"]
    if view["status"] != "source_checked":
        lines.append("- status：`%s`；%s。不得猜测板卡或连接。" %
                     (view["status"], view.get("reason", "no confirmed connection source")))
        return lines
    for variant in view["variants"]:
        lines.append("- variant %s — %s — target %s (source %s)" %
                     (cell(variant["id"]), cell(variant["title"]), cell(variant["target"]),
                      cell(variant["target_source"].get("path") or
                           variant["target_source"].get("question_id"))))
        for item in variant["hardware"]:
            if item["status"] == "confirmed":
                source = item["source"].get("path") or item["source"].get("question_id")
                lines.append("  - hardware %s: %s; source %s" %
                             (cell(item["id"]), cell(item["requirement"]), cell(source)))
            else:
                lines.append("  - hardware %s: NOT REQUIRED (%s)" %
                             (cell(item["id"]), cell(item["reason"])))
        for item in variant["connections"]:
            if item["status"] == "confirmed":
                source = item["source"].get("path") or item["source"].get("question_id")
                lines.append("  - connection %s: %s; %s from %s to %s; source %s sha256 %s; excerpt %s" %
                             (cell(item["id"]), cell(item["requirement"]), cell(item["signal"]),
                              cell(item["from"]), cell(item["to"]), cell(source),
                              cell(item["source"].get("sha256") or
                                   item["source"].get("answer_sha256")), cell(item["source_excerpt"])))
            else:
                lines.append("  - connection %s: NOT REQUIRED (%s)" %
                             (cell(item["id"]), cell(item["reason"])))
    return lines


def _verified_handoff_packet(root, packet_path, slug, role, state):
    path, document = _read_unique_document(root, packet_path, "expert handoff packet", 1024 * 1024)
    packet_schema = document.get("schema")
    if (packet_schema not in (HANDOFF_SCHEMA_V1, HANDOFF_SCHEMA) or document.get("run") != slug or
            document.get("from_role") != "lead" or
            document.get("to_role") != role or not ID_RE.fullmatch(str(document.get("dispatch_id", ""))) or
            not evidence.SHA256.fullmatch(str(document.get("input_sha256", "")))):
        raise FlowError("dispatch packet schema, run, role or identity is invalid")
    if (document["dispatch_id"] in state.get("consumed_dispatches", []) or
            any(item.get("dispatch_id") == document["dispatch_id"]
                for item in state.get("phases", {}).values())):
        raise FlowError("dispatch packet was already consumed; create a fresh dispatch")
    if _canonical_sha(_handoff_content(document)) != document["input_sha256"]:
        raise FlowError("dispatch packet input digest does not match its contents")
    current = dispatch_bundle(root, slug, role)
    if packet_schema == HANDOFF_SCHEMA_V1:
        if document.get("wiring_view") is not None:
            raise FlowError("legacy dispatch packet has unexpected wiring view data")
        if current["wiring_view"]["status"] == "source_checked":
            raise FlowError("legacy dispatch packet has no source-checked wiring view; create a fresh dispatch")
        expected = dict(current)
        expected["schema"] = HANDOFF_SCHEMA_V1
        expected.pop("wiring_view", None)
        immutable = ("schema", "run", "from_role", "to_role", "stage", "role_contract",
                     "spec_sha256", "confirmed_spec", "build_id", "open_questions", "open_handoffs",
                     "build_kind", "inputs", "allowed_write_paths", "done_when")
    else:
        expected = current
        immutable = ("schema", "run", "from_role", "to_role", "stage", "role_contract",
                 "spec_sha256", "confirmed_spec", "build_id", "open_questions", "open_handoffs",
                 "build_kind", "inputs", "allowed_write_paths", "done_when", "wiring_view",
                 "board_selection")
    if any(document.get(key) != expected.get(key) for key in immutable):
        raise FlowError("dispatch packet inputs changed; create a fresh dispatch")
    if role != "firmware" and document.get("revisions") != current.get("revisions"):
        raise FlowError("dispatch packet source revisions changed; create a fresh dispatch")
    return {"artifact": evidence.artifact(path, root, "expert-handoff"),
            "dispatch_id": document["dispatch_id"], "input_sha256": document["input_sha256"]}


def _handoff_artifact_is_current(root, record):
    reference = record.get("dispatch_packet")
    if not isinstance(reference, dict):
        return False
    try:
        if evidence.artifact(reference["path"], root, "expert-handoff") != reference:
            return False
        _path, document = _read_unique_document(root, reference["path"], "expert handoff packet", 1024 * 1024)
        return (document.get("dispatch_id") == record.get("dispatch_id") and
                document.get("input_sha256") == record.get("input_sha256"))
    except (evidence.EvidenceError, FlowError, OSError, ValueError, KeyError, TypeError):
        return False


def _require_confirmed(state):
    spec = state.get("spec") or {}
    if not spec.get("sha256") or not spec.get("confirmed_at"):
        raise FlowError("spec is not confirmed; product expert must confirm it before any build")
    open_blocking = _blocking_questions(state)
    if open_blocking:
        raise FlowError("blocking product question(s) still open: %s"
                        % ", ".join(item["id"] for item in open_blocking))


def _require_build_pass(root, state):
    build = _current_build(state)
    if not build:
        raise FlowError("no build recorded yet")
    if not _build_is_current(root, state, build):
        raise FlowError("build is stale (spec/code/wiring changed); record a new build first")
    if build.get("status") != "PASS":
        raise FlowError("current build did not pass; fix it and record a new passing build")
    return build


def record_phase(root, slug, phase, status, role, build_id=None, report=None,
                 evidence=None, note="", executor=None, now=None, build_kind="unknown",
                 artifact_bundle_path=None, sim_receipt=None, vibe_receipt=None,
                 dispatch_packet=None, session_id=None):
    """Record one phase verdict, enforcing role, order, spec and build binding."""
    if phase not in PHASES:
        raise FlowError("phase must be one of: %s" % ", ".join(PHASES))
    if status not in STATUSES:
        raise FlowError("status must be one of: %s" % ", ".join(STATUSES))
    if role not in ROLES:
        raise FlowError("actor role must be one of: %s" % ", ".join(ROLES))
    if role not in PHASE_ROLES[phase]:
        raise FlowError("%s may only be recorded by role %s, not %s"
                        % (phase, "/".join(PHASE_ROLES[phase]), role))
    if vibe_receipt is not None and phase != "device":
        raise FlowError("vibe receipt is only valid for the device phase")
    if vibe_receipt is not None and status != "PASS":
        raise FlowError("vibe receipt binding is only recorded with a device PASS")
    if sim_receipt is not None and phase != "sim":
        raise FlowError("simulator receipt is only valid for the sim phase")
    if sim_receipt is not None and status != "PASS":
        raise FlowError("simulator receipt binding is only recorded with a sim PASS")
    if (dispatch_packet is None) != (session_id is None):
        raise FlowError("dispatch packet and opaque session ID must be recorded together")
    state = load_state(root, slug)
    _require_board_selection(root, state)
    _require_confirmed(state)
    spec = state["spec"]
    selection = state["board_selection"]
    executor_doc = _resolve_executor(state, phase, role, executor)
    handoff = None
    if dispatch_packet is not None:
        if executor_doc.get("kind") == "legacy":
            raise FlowError("consuming a dispatch packet needs an explicit or assigned executor")
        if not isinstance(session_id, str) or not ID_RE.fullmatch(session_id):
            raise FlowError("session ID must be a portable opaque token of at most 64 characters")
        handoff = _verified_handoff_packet(root, dispatch_packet, slug, role, state)
    revisions = _current_revisions(root, state)
    entry = {"schema": REPORT_SCHEMA, "phase": phase, "status": status,
             "role": role, "spec_sha256": spec["sha256"],
             "target_id": selection["target_id"],
             "board_profile_sha256": selection["profile_sha256"],
             "executor": executor_doc, "revisions": revisions,
             "recorded_at": _iso(_now(now)), "note": note}
    if handoff is not None:
        entry.update(dispatch_packet=handoff["artifact"], dispatch_id=handoff["dispatch_id"],
                     input_sha256=handoff["input_sha256"], session_id=session_id)

    if phase == "build":
        if not build_id or not ID_RE.fullmatch(str(build_id)):
            raise FlowError("build needs --build-id (letters, digits, _ . -)")
        if build_kind not in BUILD_KINDS:
            raise FlowError("build kind must be product, bench or unknown")
        entry["build_id"] = str(build_id)
        entry["build_kind"] = build_kind
        if build_kind == "product":
            if status == "PASS":
                if not artifact_bundle_path:
                    raise FlowError("product build needs --artifact-bundle for a certified package identity")
                entry["bundle"] = _verified_product_bundle(root, artifact_bundle_path, str(build_id))
            elif artifact_bundle_path:
                raise FlowError("only a passing product build may bind a certified artifact bundle")
        elif artifact_bundle_path:
            raise FlowError("only a product build may bind a certified artifact bundle")
        if report:
            entry["report"] = _artifact(root, report, "report")
        state.setdefault("phases", {})["build"] = entry
    else:
        current_build = _current_build(state) or {}
        if build_id is not None and build_id != current_build.get("build_id"):
            raise FlowError("--build-id must name the current build")
        build = _require_build_pass(root, state)
        current_build_kind = build.get("build_kind") if build.get("build_kind") in BUILD_KINDS else "unknown"
        if phase == "review":
            previous = state.get("phases", {}).get("review") or {}
            if (previous.get("build_id") == build.get("build_id")
                    and previous.get("status") == "FAIL" and status == "PASS"):
                raise FlowError("a failed review needs a NEW build before it can pass")
            independent = executor_doc["id"] != (build.get("executor") or {}).get("id")
            if state.get("routing") == "pipeline" and not independent:
                raise FlowError("pipeline review needs a different executor from the build")
            entry["independent"] = independent
            entry["build_id"] = build["build_id"]
            entry["build_kind"] = current_build_kind
        elif phase == "sim":
            review = state.get("phases", {}).get("review")
            if not review or review.get("status") != "PASS" or review.get("build_id") != build["build_id"]:
                raise FlowError("virtual test requires a passing review of the current build")
            if status == "PASS":
                if not sim_receipt:
                    raise FlowError("sim PASS needs --sim-receipt from run.py or judge.py")
                if entry["revisions"] != (build.get("revisions") or {}):
                    raise FlowError("sim source revisions do not match the current build")
                receipt = _verified_sim_receipt(root, sim_receipt, build)
                entry.update(sim_receipt=receipt["artifact"], sim_record_id=receipt["record_id"],
                             sim_run_id=receipt["run_id"], sim_executor=receipt["executor"],
                             frame_sha256=receipt["frame_sha256"])
            entry["build_id"] = build["build_id"]
            entry["build_kind"] = current_build_kind
        else:  # device
            review = state.get("phases", {}).get("review")
            sim = state.get("phases", {}).get("sim")
            if not review or review.get("status") != "PASS" or review.get("build_id") != build["build_id"]:
                raise FlowError("board test requires a passing review of the current build")
            if not sim or sim.get("status") != "PASS" or sim.get("build_id") != build["build_id"]:
                raise FlowError("board test requires a passing virtual check of the current build")
            if status == "PASS":
                if current_build_kind == "bench":
                    raise FlowError("a bench build cannot pass the product device phase")
                if current_build_kind != "product":
                    raise FlowError("device PASS needs an explicit product build kind; unknown build kind is not product")
                if not vibe_receipt:
                    raise FlowError("device PASS needs --vibe-receipt from the current product package and target")
                receipt = _verified_vibe_device_receipt(root, vibe_receipt, build)
                blockers = _checklist_blockers(state, root)
                if blockers:
                    raise FlowError("device PASS needs blocking checklist items PASS: %s"
                                    % ", ".join(item["id"] for item in blockers))
                entry.update(vibe_receipt=receipt["artifact"], vibe_run_id=receipt["run_id"],
                             package_sha256=receipt["package_sha256"], device_id=receipt["device_id"],
                             vibe_record_ids=receipt["record_ids"])
            entry["build_id"] = build["build_id"]
            entry["build_kind"] = current_build_kind
        if report:
            entry["report"] = _artifact(root, report, "report")
        if evidence:
            entry["evidence"] = _artifact(root, evidence, "evidence")
        state.setdefault("phases", {})[phase] = entry

    if handoff is not None:
        state.setdefault("consumed_dispatches", []).append(handoff["dispatch_id"])
    _atomic_json(state_path(root, slug), state)
    return state


def _normalize_review_issues(issues):
    normalized = []
    for index, item in enumerate(issues or [], 1):
        if not isinstance(item, dict):
            raise FlowError("review issue must be an object with severity and cause")
        severity = item.get("severity", "blocking")
        if severity not in ("blocking", "advisory"):
            raise FlowError("review issue severity must be blocking or advisory")
        cause = str(item.get("cause") or item.get("title") or "").strip()
        if not cause:
            raise FlowError("review issue needs a concrete cause")
        entry = {"id": str(item.get("id") or "r-%03d" % index),
                 "severity": severity, "cause": cause}
        for key in ("next", "evidence"):
            if item.get(key) not in (None, ""):
                entry[key] = str(item[key])
        normalized.append(entry)
    return normalized


def record_review(root, slug, status, issues=(), report=None, executor=None, now=None,
                 dispatch_packet=None, session_id=None):
    """Record a review with classified issues and hand blocking ones to firmware.

    PASS requires zero blocking issues; FAIL requires at least one. Advisory
    issues are `worthALook`, blocking ones are `toFix`; a clean PASS is
    `nothing`. Blocking issues become open handoffs bound to this build.
    """
    if status not in ("PASS", "FAIL"):
        raise FlowError("review status must be PASS or FAIL")
    normalized = _normalize_review_issues(issues)
    blocking = [item for item in normalized if item["severity"] == "blocking"]
    advisory = [item for item in normalized if item["severity"] == "advisory"]
    if status == "PASS" and blocking:
        raise FlowError("a review PASS cannot contain blocking issues")
    if status == "FAIL" and not blocking:
        raise FlowError("a review FAIL needs at least one blocking issue")
    state = record_phase(root, slug, "review", status, "reviewer",
                         report=report, executor=executor, now=now,
                         dispatch_packet=dispatch_packet, session_id=session_id)
    entry = state["phases"]["review"]
    entry["issues"] = normalized
    entry["summary"] = {"toFix": len(blocking), "worthALook": len(advisory),
                        "nothing": not normalized}
    _atomic_json(state_path(root, slug), state)
    for issue in blocking:
        add_handoff(root, slug, "review", issue["cause"], severity="blocking",
                    issue_id=issue["id"], now=now)
    return state


def record_publish(root, slug, build_id=None, now=None):
    """Bind the current build to a publish artifact; newer builds stale it."""
    state = load_state(root, slug)
    _require_confirmed(state)
    build = _require_build_pass(root, state)
    if build_id is not None and build_id != build.get("build_id"):
        raise FlowError("publish must name the current build")
    entry = {"schema": REPORT_SCHEMA, "phase": "publish", "status": "PASS",
             "spec_sha256": state["spec"]["sha256"],
             "revisions": _current_revisions(root, state),
             "build_id": build["build_id"],
             "recorded_at": _iso(_now(now))}
    state["publish"] = entry
    _atomic_json(state_path(root, slug), state)
    return entry


def _phase_evidence_scope(state, phase, record):
    if phase == "build":
        kind = record.get("build_kind") if record.get("build_kind") in BUILD_KINDS else "unknown"
        if kind == "product" and record.get("bundle"):
            return {"proves": "certified host build inputs and firmware package bytes",
                    "does_not_prove": "device flash, boot, or physical hardware behavior"}
        if kind == "bench":
            return {"proves": "the recorded bench build result only",
                    "does_not_prove": "product package identity or device behavior"}
        return {"proves": "the recorded build label and outcome only",
                "does_not_prove": "certified product package or device behavior"}
    if phase == "review":
        return {"proves": "the recorded review of the bound spec and build",
                "does_not_prove": "host execution, simulator behavior, or device behavior"}
    if phase == "sim":
        return {"proves": "a host simulator frame comparison recorded by run.py or judge.py",
                "does_not_prove": "device flash, boot, or physical hardware behavior"}
    return {"proves": "the recorded device verdict and, for PASS, strict vibe boot/AT evidence bound to package and USB identity",
            "does_not_prove": "acceptance items that were not exercised or recorded"}


def effective_phase(state, phase, root=None):
    """Current status of one phase, with staleness recomputed on every read."""
    record = state.get("phases", {}).get(phase)
    if not record:
        return {"status": "NOT RUN", "recorded_status": None, "stale": False,
                "reason": "not recorded",
                "evidence_scope": _phase_evidence_scope(state, phase, {})}
    spec_sha = state.get("spec", {}).get("sha256")
    selection = state.get("board_selection") or {}
    stale_reason = None
    if root is not None and not _board_selection_current(root, state):
        stale_reason = "board selection or profile changed"
    elif (record.get("target_id") != selection.get("target_id") or
          record.get("board_profile_sha256") != selection.get("profile_sha256")):
        stale_reason = "board target changed"
    elif record.get("spec_sha256") != spec_sha:
        stale_reason = "spec changed"
    elif (root is not None and record.get("dispatch_packet") and
          not _handoff_artifact_is_current(root, record)):
        stale_reason = "dispatch packet changed"
    elif root is not None and not _confirmed_spec_sources_current(root, state):
        stale_reason = "confirmed spec hardware sources changed"
    elif phase == "build":
        if root is not None:
            recorded = record.get("revisions") or {}
            current = _current_revisions(root, state)
            for kind in ("wiring", "code"):
                if kind in current and recorded.get(kind) != current[kind]:
                    stale_reason = "%s changed" % kind
                    break
            if (not stale_reason and record.get("status") == "PASS" and
                    not _build_is_current(root, state, record)):
                stale_reason = "build artifact bundle is stale"
    elif phase == "sim" and record.get("status") == "PASS" and root is not None:
        build = _current_build(state)
        if not build or record.get("build_id") != build.get("build_id"):
            stale_reason = "build changed"
        elif not _build_is_current(root, state, build):
            stale_reason = "build is stale"
        elif build.get("status") != "PASS":
            stale_reason = "build did not pass"
        elif not _sim_receipt_is_current(root, record, build):
            stale_reason = "simulator receipt or frame evidence changed"
    else:
        build = _current_build(state)
        if not build or record.get("build_id") != build.get("build_id"):
            stale_reason = "build changed"
        elif root is not None and not _build_is_current(root, state, build):
            stale_reason = "build is stale"
        elif build.get("status") != "PASS":
            stale_reason = "build did not pass"
        elif (phase == "device" and record.get("status") == "PASS" and root is not None and
              not _device_receipt_is_current(root, record, build)):
            stale_reason = "device receipt or current package binding changed"
        elif (phase == "device" and record.get("status") == "PASS" and root is not None and
              (effective_phase(state, "review", root)["status"] != "PASS" or
               effective_phase(state, "sim", root)["status"] != "PASS")):
            stale_reason = "review or simulator evidence is stale"
    if stale_reason:
        result = {"status": "STALE", "recorded_status": record.get("status"),
                "stale": True, "reason": stale_reason,
                "build_id": record.get("build_id"),
                "build_kind": record.get("build_kind", "unknown") if record.get("build_kind") in BUILD_KINDS else "unknown",
                "recorded_at": record.get("recorded_at"),
                "executor": record.get("executor"),
                "independent": record.get("independent"),
                "issues": record.get("issues"), "summary": record.get("summary")}
    else:
        result = {"status": record.get("status"), "recorded_status": record.get("status"),
            "stale": False, "reason": "", "build_id": record.get("build_id"),
            "build_kind": record.get("build_kind", "unknown") if record.get("build_kind") in BUILD_KINDS else "unknown",
            "recorded_at": record.get("recorded_at"),
            "executor": record.get("executor"),
            "independent": record.get("independent"),
            "issues": record.get("issues"), "summary": record.get("summary")}
    if phase == "sim":
        for field in ("sim_receipt", "sim_record_id", "sim_run_id", "sim_executor", "frame_sha256"):
            if field in record:
                result[field] = record[field]
    elif phase == "device":
        for field in ("vibe_receipt", "vibe_run_id", "package_sha256", "device_id", "vibe_record_ids"):
            if field in record:
                result[field] = record[field]
    if "dispatch_id" in record:
        for field in ("dispatch_packet", "dispatch_id", "input_sha256", "session_id"):
            result[field] = record[field]
    result["evidence_scope"] = _phase_evidence_scope(state, phase, record)
    return result


def effective_publish(state, root):
    record = state.get("publish")
    if not record:
        return {"status": "NOT RUN", "stale": False, "reason": "not recorded"}
    build = _current_build(state)
    reason = None
    if record.get("spec_sha256") != state.get("spec", {}).get("sha256"):
        reason = "spec changed"
    elif not build or record.get("build_id") != build.get("build_id"):
        reason = "build changed"
    elif not _build_is_current(root, state, build) or build.get("status") != "PASS":
        reason = "build is stale"
    if reason:
        return {"status": "STALE", "stale": True, "reason": reason,
                "build_id": record.get("build_id")}
    return {"status": record.get("status"), "stale": False, "reason": "",
            "build_id": record.get("build_id")}


def add_handoff(root, slug, from_phase, text, severity="blocking", issue_id=None, now=None):
    if from_phase not in PHASES or from_phase == "build":
        raise FlowError("handoff comes from review, sim or device to firmware")
    if severity not in ("blocking", "advisory"):
        raise FlowError("handoff severity must be blocking or advisory")
    if not isinstance(text, str) or not text.strip():
        raise FlowError("handoff needs a concrete problem text")
    state = load_state(root, slug)
    build = _current_build(state)
    if not build:
        raise FlowError("record a build before opening a handoff")
    state["handoff_seq"] = state.get("handoff_seq", 0) + 1
    item = {"id": "h-%03d" % state["handoff_seq"], "from_phase": from_phase,
            "to_role": "firmware", "severity": severity, "text": text.strip(),
            "status": "open", "build_id": build.get("build_id"),
            "spec_sha256": state.get("spec", {}).get("sha256"),
            "revisions": build.get("revisions") or {},
            "created_at": _iso(_now(now))}
    if issue_id:
        item["issue_id"] = issue_id
    state.setdefault("handoffs", []).append(item)
    _atomic_json(state_path(root, slug), state)
    return item


def resolve_handoff(root, slug, handoff_id, now=None):
    state = load_state(root, slug)
    target = next((item for item in state.get("handoffs", []) if item.get("id") == handoff_id), None)
    if target is None:
        raise FlowError("no handoff with id %r" % handoff_id)
    if target.get("status") != "open":
        raise FlowError("handoff %s is already %s" % (handoff_id, target.get("status")))
    build = _current_build(state)
    if not build or not _build_is_current(root, state, build):
        raise FlowError("resolve a handoff by recording a new passing build first")
    if build.get("status") != "PASS":
        raise FlowError("the new build must pass before its fixes resolve a handoff")
    if build.get("build_id") == target.get("build_id"):
        raise FlowError("a handoff is resolved by a NEW build, not the build it was raised on")
    target.update({"status": "resolved", "resolved_at": _iso(_now(now)),
                   "resolved_by_build": build.get("build_id")})
    _atomic_json(state_path(root, slug), state)
    return target


def status(root, slug):
    state = load_state(root, slug)
    selection_current = _board_selection_current(root, state)
    board_selection = state.get("board_selection")
    profile = state.get("profile", "thorough")
    required = PROFILES.get(profile, PROFILES["thorough"])["required"]
    phases = {phase: effective_phase(state, phase, root) for phase in PHASES}
    blocking = [item for item in state.get("handoffs", [])
                if item.get("status") == "open" and item.get("severity") == "blocking"]
    blocking_questions = _blocking_questions(state)
    checklist = effective_checklist(state, root)
    checklist_blockers = [item["id"] for item in checklist["items"]
                          if item.get("blocking") and item.get("status") != "PASS"]
    spec_confirmed = bool((state.get("spec") or {}).get("sha256")
                          and (state.get("spec") or {}).get("confirmed_at"))
    review_node = phases.get("review") or {}
    independent_review = (review_node.get("status") == "PASS"
                          and review_node.get("independent") is not False)
    ready = selection_current and spec_confirmed and all(phases[p]["status"] == "PASS" for p in required) \
        and not blocking and not blocking_questions and not checklist_blockers \
        and (("review" not in required) or independent_review)
    signed_off = ready and all(phases[p]["status"] == "PASS" for p in PHASES) \
        and not any(item.get("status") == "open" for item in state.get("handoffs", [])) \
        and independent_review and not checklist_blockers
    next_phase = next((p for p in PHASES if phases[p]["status"] != "PASS"), None)
    return {"schema": "lsdk-expert-status/1", "slug": slug, "profile": profile,
            "routing": state.get("routing", "solo"),
            "assignments": state.get("assignments", {}),
            "inputs": state.get("inputs", {}),
            "board_selection": board_selection,
            "board_selection_current": selection_current,
            "revisions": _current_revisions(root, state),
            "spec": state.get("spec", {}), "phases": phases,
            "publish": effective_publish(state, root),
            "review_independent": independent_review,
            "review_summary": phases.get("review", {}).get("summary"),
            "questions": list(state.get("questions", [])),
            "blocking_questions": [item["id"] for item in blocking_questions],
            "checklist": checklist,
            "checklist_blockers": checklist_blockers,
            "features": effective_features(state, root),
            "required_phases": list(required), "blocking_handoffs": [item["id"] for item in blocking],
            "open_handoffs": [item["id"] for item in state.get("handoffs", []) if item.get("status") == "open"],
            "ready": ready, "signed_off": signed_off, "next_phase": next_phase}


def dispatch_bundle(root, slug, to_role, now=None):
    """Small, file-friendly handoff packet; no chat transcript is passed."""
    if to_role not in ROLES:
        raise FlowError("to_role must be one of: %s" % ", ".join(ROLES))
    state = load_state(root, slug)
    _require_board_selection(root, state)
    report = status(root, slug)
    build = _current_build(state) or {}
    spec = state.get("spec") or {}
    confirmed_spec = None
    review = None
    if spec.get("sha256") and spec.get("file"):
        spec_path = _inside(root, state_dir(root, slug) / spec["file"], must_exist=True)
        if _sha_file(spec_path) != spec["sha256"]:
            raise FlowError("confirmed spec file changed; reconfirm the spec before dispatch")
        if spec.get("contract_schema") in (PRODUCT_SPEC_SCHEMA, PRODUCT_SPEC_SCHEMA_V2,
                                            PRODUCT_SPEC_SCHEMA_V3):
            review = review_spec(root, slug, spec_path)
            reviewed_sources_sha256 = spec.get("reviewed_sources_sha256")
            if (review["status"] != "READY_FOR_USER_CONFIRMATION" or
                    (spec.get("contract_schema") in (PRODUCT_SPEC_SCHEMA_V2, PRODUCT_SPEC_SCHEMA_V3) and
                     not reviewed_sources_sha256) or
                    (reviewed_sources_sha256 and
                     _canonical_sha(review["sources"]) != reviewed_sources_sha256)):
                raise FlowError("confirmed spec sources changed; review and reconfirm before dispatch")
        confirmed_spec = {"path": spec_path.relative_to(Path(root).resolve()).as_posix(),
                          "sha256": spec["sha256"],
                          "schema": spec.get("contract_schema", "legacy-markdown"),
                          "reviewed_sources_sha256": spec.get("reviewed_sources_sha256"),
                          "target_id": spec.get("target_id"),
                          "board_profile_sha256": spec.get("board_profile_sha256")}
    contract = ROLE_CONTRACTS[to_role]
    allowed = [path.format(slug=slug) for path in contract["allowed_write_paths"]]
    role_contract = {"schema": ROLE_CONTRACT_SCHEMA, "role": to_role,
                     "focus": contract["focus"], "inputs": list(contract["inputs"]),
                     "deliverables": list(contract["deliverables"]),
                     "guardrails": list(contract["guardrails"]),
                     "allowed_write_paths": allowed, "done_when": contract["done_when"]}
    bundle = {"schema": HANDOFF_SCHEMA, "run": slug, "from_role": "lead",
              "to_role": to_role, "stage": contract["stage"], "role_contract": role_contract,
              "spec_sha256": spec.get("sha256"), "confirmed_spec": confirmed_spec,
              "wiring_view": _wiring_view(review, confirmed_spec),
              "revisions": report.get("revisions", {}),
              "phases": {phase: {"status": node.get("status"), "build_id": node.get("build_id"),
                                 "reason": node.get("reason", "")}
                         for phase, node in report.get("phases", {}).items()},
              "build_id": build.get("build_id"),
              "board_selection": {"target_id": state["board_selection"]["target_id"],
                                  "profile_sha256": state["board_selection"]["profile_sha256"]},
              "open_questions": [q for q in state.get("questions", []) if q.get("status") == "open"],
              "open_handoffs": [h for h in state.get("handoffs", []) if h.get("status") == "open"],
              "checklist": report.get("checklist", {}).get("summary", {}),
              "build_kind": build.get("build_kind", "unknown") if build.get("build_kind") in BUILD_KINDS else "unknown",
              "inputs": state.get("inputs", {}),
              "allowed_write_paths": allowed, "done_when": contract["done_when"],
              "created_at": _iso(_now(now))}
    bundle["input_sha256"] = _canonical_sha(_handoff_content(bundle))
    bundle["dispatch_id"] = uuid.uuid4().hex
    return bundle


def agent_prompt(root, slug, to_role):
    """Render the handoff packet as a role prompt any agent client can consume."""
    bundle = dispatch_bundle(root, slug, to_role)
    report = status(root, slug)
    next_step = next_action(root, slug)
    lines = [
        "# LSDK 三专家任务：%s（%s）" % (to_role, bundle["stage"]),
        "",
        "你是 LSDK 三专家协作中的 `%s` 角色。只完成本阶段；以文件状态与真实命令输出为准，"
        "不猜测板卡、不伪造证据、不修改允许范围之外的路径。" % to_role,
        "",
        "## 当前状态",
        "- run：`%s`；routing：%s；profile：%s" % (
            slug, report.get("routing"), report.get("profile")),
        "- 目标板：`%s` / %s；模组 `%s`；底包 `%s`" % (
            bundle["board_selection"]["target_id"],
            (report.get("board_selection") or {}).get("variant"),
            (report.get("board_selection") or {}).get("modem"),
            (report.get("board_selection") or {}).get("modem_pkg")),
        "- 规格摘要：`%s`" % (bundle.get("spec_sha256") or "未确认"),
        "- 已确认规格文件：`%s`（schema=%s；sha256=%s）" % (
            bundle["confirmed_spec"]["path"], bundle["confirmed_spec"]["schema"],
            bundle["confirmed_spec"]["sha256"])
        if bundle.get("confirmed_spec") else "- 已确认规格文件：未确认",
        "- 当前构建：`%s`（kind=%s）；修订摘要：`%s`" % (
            bundle.get("build_id") or "无", bundle.get("build_kind", "unknown"),
            json.dumps(bundle.get("revisions", {}), sort_keys=True)),
        "- 下一步（编排器判断）：`%s` / `%s`（%s）" % (
            next_step.get("role"), next_step.get("action"), next_step.get("reason")),
        "",
        "## 允许写入路径",
    ]
    contract = bundle["role_contract"]
    lines += ["- `%s`" % item for item in contract["allowed_write_paths"]]
    lines += ["", "## 角色合同（%s）" % contract["schema"],
              "- 目标：" + contract["focus"], "- 必需输入："]
    lines += ["  - " + item for item in contract["inputs"]]
    lines.append("- 交付物：")
    lines += ["  - " + item for item in contract["deliverables"]]
    lines.append("- 边界：")
    lines += ["  - " + item for item in contract["guardrails"]]
    lines.append("- 完成条件：" + contract["done_when"])
    lines += [""] + _wiring_view_prompt(bundle["wiring_view"])
    lines += ["", "## 待处理交接/问题"]
    if not bundle["open_questions"] and not bundle["open_handoffs"]:
        lines.append("- 无。")
    for item in bundle["open_questions"]:
        lines.append("- 产品问题 `%s`：%s（blocking=%s）" % (
            item["id"], item["text"], item.get("blocking")))
    for item in bundle["open_handoffs"]:
        lines.append("- handoff `%s` [%s]：%s" % (
            item["id"], item["severity"], item["text"]))
    lines += [
        "",
        "## 本角色应做的事（用 shell + 文件，不依赖特定客户端）",
    ]
    if to_role == "product":
        lines += [
            "- 读规格/问题：`python .agents/tools/product/expert_flow.py status --slug <slug> --json`。",
            "- 用 `question` 提问、`answer` 只记录用户回答；`set-features --file ...` 维护功能清单。",
            "- 新建结构化规格先 `review-spec --slug <slug> --spec <file> --json`；只有评审无阻塞后，用户才能用同一 `review_sha256` 确认。",
            "- 用户确认后才 `confirm-spec --spec <file> --review-sha256 <review_sha256> --confirm`；未结构化的旧规格沿用兼容路径；不得写固件代码或 build。",
        ]
    elif to_role == "firmware":
        lines += [
            "- 在已确认规格下写源码并构建；用 `set-inputs --kind code --path ...` 声明输入白名单。",
            "- 记录 `record --phase build --build-id ...`；sim PASS 用 `record --phase sim --sim-receipt <out/records/sim/.../receipt.json>` 消费 run.py/judge.py 帧比较收据。",
            "- 源码/包/receipt 改动后旧 build、sim 及依赖阶段会自动 STALE。",
            "- 不要改已确认规格；要改规格走问题/产品专家重新确认；不要直接写测试证据。",
        ]
    elif to_role == "reviewer":
        lines += [
            "- 只读当前构建代码/规格/报告；不修改被审代码。",
            "- 用 `record-review --status PASS|FAIL --issues-file ...`；PASS 不能含 blocking 问题。",
            "- blocking 问题会生成 handoff，必须由新构建修复后重新审查。",
            "- 可在明确执行时用 `expert_dispatch.py --packet <packet.json> --execute` 生成只读辅助评审；"
            "adapter exit 0 只表示 Agent 已返回，不代表 review PASS，须核实 findings 后手动记审查结论。",
        ]
    elif to_role == "testing":
        lines += [
            "- 从功能清单/验收生成或读取 checklist；只写清单、证据与报告路径。",
            "- 构建类型或目标身份缺失时先报告缺口，不根据构建名或历史设备记录推断。",
            "- `evidence_kind=at` 用 `record-check --vibe-receipt <strict-verdict.json>`，只消费同轮、当前包、稳定 USB 身份且 acceptance ID 匹配的 AT record。",
            "- `evidence_kind=log` 必须有规格定义的精确 `evidence_match`，并在 `--vibe-receipt` 的同轮 boot log 中逐字找到。",
            "- `evidence_kind=human` 先用 `delivery_contract.py --observation ... --device-receipt <strict-verdict.json>` 生成人工观察 record，再把同轮文件传给 `--vibe-receipt` 与 `--manual-record`；variant checklist 还需匹配 observation.variant_id。",
            "- 任意截图/日志的 `--evidence` 仅作补充材料，不能单独让 at/log/human checklist PASS；证据变化会使清单项 STALE。",
            "- 真机动作先走 `lsdk-ui-bench`/`ui_bench.py`，显式 `--stack lvgl|ui-core`；"
            "UI 清单须填写 `bench_expect` 并用相同 `--expect` 运行；仅触摸 ACK 不证明页面行为。",
            "用 `record-check --ui-bench-json <file>` 记录 UI PASS；未分类的 `other` 不可记录 PASS。",
            "- 当前 build 的 blocking 项全部 PASS 才可 `record --phase device --evidence ...`；"
            "不得改代码或伪造 PASS。",
        ]
    if to_role in ("firmware", "reviewer", "testing"):
        lines += [
            "- 若由 `dispatch --out <packet.json>` 交接，记录本阶段时带 `--dispatch-packet <packet.json>`、"
            "`--session-id <opaque-token>` 和 `--executor <opaque-id>`；输入摘要变化时须重新派发。",
        ]
    lines += [
        "",
        "## 完成条件",
        "- %s" % bundle["done_when"],
        "- 结束时运行 `python .agents/tools/product/expert_flow.py status --slug %s --json`，"
        "只报告实际 `PASS`/`NOT RUN`/`STALE`/`BLOCKED`，未做的写 `NOT RUN`。" % slug,
        "- 机器可读交接：`python .agents/tools/product/expert_flow.py dispatch --slug %s --to-role %s`。"
        % (slug, to_role),
    ]
    return "\n".join(lines) + "\n"


def next_action(root, slug):
    """Return the single next owner/action to move a product run forward."""
    report = status(root, slug)
    if not report.get("board_selection_current"):
        try:
            choices = [{key: item[key] for key in
                        ("target_id", "project", "variant", "title", "modem", "modem_pkg",
                         "build_switches", "profile_sha256")}
                       for item in selectable_boards(root)]
        except FlowError as exc:
            choices = []
            reason = str(exc)
        else:
            reason = "开始前先选择当前支持的板卡目标；未选择时不生成规格确认或构建步骤"
        return {"role": "user", "action": "select-board", "choices": choices,
                "reason": reason}
    blocking_questions = report.get("blocking_questions") or []
    if blocking_questions:
        return {"role": "user", "action": "answer", "ids": blocking_questions,
                "reason": "仍有 blocking 产品问题未回答，不能确认规格或构建"}
    if not ((report.get("spec") or {}).get("confirmed_at")):
        return {"role": "product", "action": "confirm-spec",
                "reason": "规格尚未由用户确认"}
    phases = report["phases"]
    build = phases.get("build", {})
    if build.get("status") != "PASS":
        return {"role": "firmware", "action": "build",
                "reason": build.get("reason") or "当前没有 PASS 构建"}
    if report.get("blocking_handoffs"):
        return {"role": "firmware", "action": "fix-handoffs",
                "ids": report["blocking_handoffs"],
                "reason": "仍有 blocking handoff，需要新构建后重新审查/测试"}
    review = phases.get("review", {})
    if review.get("status") != "PASS":
        return {"role": "reviewer", "action": "review",
                "reason": review.get("reason") or "当前构建没有 PASS 审查"}
    if not report.get("review_independent"):
        return {"role": "reviewer", "action": "independent-review",
                "reason": "当前审查不是独立执行者的审查，不能 signed-off"}
    if phases.get("sim", {}).get("status") != "PASS":
        return {"role": "firmware", "action": "sim",
                "reason": phases.get("sim", {}).get("reason") or "缺少当前构建虚拟测试或成功帧比较收据"}
    if report.get("checklist_blockers"):
        return {"role": "testing", "action": "checklist",
                "ids": report["checklist_blockers"],
                "reason": "当前构建的 blocking 真机检查项尚未 PASS"}
    if phases.get("device", {}).get("status") != "PASS":
        return {"role": "testing", "action": "device-test",
                "reason": phases.get("device", {}).get("reason") or "缺少当前构建真机测试"}
    if not report.get("signed_off"):
        return {"role": "lead", "action": "final-read",
                "reason": "阶段已齐，但还有未关闭 handoff 或交付缺口，先看 final-read"}
    return {"role": "lead", "action": "done", "reason": "当前构建已 signed_off"}


def _resume_handoff_packet(root, slug, role, dispatch_id):
    """Load one explicit prior packet and revalidate it against current state."""
    if not isinstance(dispatch_id, str) or not ID_RE.fullmatch(dispatch_id):
        raise FlowError("resume dispatch ID is invalid")
    packet_path = state_dir(root, slug) / "dispatch" / dispatch_id / "packet.json"
    if not packet_path.is_file():
        raise FlowError("resume dispatch packet is missing: %s" % dispatch_id)
    state = load_state(root, slug)
    proof = _verified_handoff_packet(root, packet_path, slug, role, state)
    _path, packet = _read_unique_document(
        root, packet_path, "expert handoff packet", 1024 * 1024)
    current = dispatch_bundle(root, slug, role)
    if packet.get("revisions") != current.get("revisions"):
        raise FlowError("resume packet source revisions changed")
    return packet_path, packet, proof


def _product_orchestration_receipt(root, packet_path, packet, now=None):
    """Record a non-executing product handoff for the user-interactive stage."""
    receipt = {
        "schema": "lsdk-expert-orchestration-receipt/1",
        "adapter": "manual-product",
        "run": packet["run"],
        "dispatch_id": packet["dispatch_id"],
        "input_sha256": packet["input_sha256"],
        "packet": evidence.artifact(packet_path, root, "expert-handoff"),
        "status": "NOT RUN",
        "reason": "product confirmation requires user interaction; no automatic adapter is enabled",
        "automatic_phase_verdict": False,
        "created_at": _iso(_now(now)),
    }
    output = packet_path.parent / "product-receipt.json"
    _atomic_json(output, receipt)
    return evidence.artifact(output, root, "orchestration-receipt")


def orchestrate(root, slug, *, execute=False, retries=0, timeout=900,
                resume=None, now=None, _reviewer_run=None, _worktree_run=None):
    """Materialize and optionally run the one safe next expert handoff.

    This is a bridge over the existing adapters, not a second state machine:
    packet creation and adapter receipts are persisted, while expert phase
    verdicts remain caller-owned and the expert state file must stay unchanged.
    """
    if type(retries) is not int or not 0 <= retries <= 2:
        raise FlowError("orchestrate retries must be an integer from 0 to 2")
    if type(timeout) not in (int, float) or not 0 < timeout <= 3600:
        raise FlowError("orchestrate timeout must be greater than zero and at most 3600 seconds")
    root = Path(root).resolve()
    state_file = state_path(root, slug)
    before = state_file.read_bytes()
    step = next_action(root, slug)
    plan = {"schema": "lsdk-expert-orchestration/1", "run": slug,
            "next": step, "execute": bool(execute),
            "automatic_phase_verdict": False, "status": "PLANNED",
            "packet": None, "adapter": None, "receipt": None,
            "resume_dispatch_id": resume,
            "created_at": _iso(_now(now))}
    role = step.get("role")
    if role not in ROLES:
        if resume is not None:
            raise FlowError("cannot resume a packet when the next action is %s" % role)
        if state_file.read_bytes() != before:
            raise FlowError("orchestrate changed expert state while planning")
        return plan

    if resume is None:
        packet = dispatch_bundle(root, slug, role, now=now)
        packet_path = state_dir(root, slug) / "dispatch" / packet["dispatch_id"] / "packet.json"
        _atomic_json(packet_path, packet)
    else:
        packet_path, packet, _proof = _resume_handoff_packet(root, slug, role, resume)
    plan["packet"] = evidence.artifact(packet_path, root, "expert-handoff")
    if role == "product":
        plan["adapter"] = "manual-product"
        plan["status"] = "NOT RUN"
        plan["receipt"] = _product_orchestration_receipt(root, packet_path, packet, now)
    elif role == "reviewer":
        import expert_dispatch
        runner = _reviewer_run or expert_dispatch.run
        result = runner(root, packet_path, retries=retries, timeout=timeout, execute=execute)
        plan["adapter"] = "codex-reviewer"
    elif role in ("firmware", "testing"):
        import expert_worktree
        runner = _worktree_run or expert_worktree.run
        result = runner(root, packet_path, timeout=timeout, execute=execute)
        plan["adapter"] = "codex-worktree"
    else:  # pragma: no cover - ROLES is closed, kept as a defensive boundary.
        raise FlowError("no adapter for role: " + str(role))
    if role != "product":
        plan["status"] = result.get("status", "PROPOSED")
        plan["receipt"] = result.get("receipt")
    if state_file.read_bytes() != before:
        raise FlowError("orchestrate adapter changed expert state; phase verdicts remain caller-owned")
    return plan


def verify_write_scope(root, slug, role, changed_paths):
    """Check changed repository paths against the role's allowed write scope."""
    if role not in ROLES:
        raise FlowError("role must be one of: %s" % ", ".join(ROLES))
    allowed = dispatch_bundle(root, slug, role)["allowed_write_paths"]
    root = Path(root).resolve()
    normalized, violations = [], []
    for value in changed_paths:
        try:
            target = _inside(root, value, must_exist=False)
        except FlowError:
            violations.append({"path": str(value), "reason": "outside repository"})
            continue
        rel = target.relative_to(root).as_posix()
        normalized.append(rel)
        if not any(rel == item or rel.startswith(item.rstrip("/") + "/")
                   or (item.endswith("/") and rel.startswith(item)) for item in allowed):
            violations.append({"path": rel, "reason": "not in %s write scope" % role})
    return {"ok": not violations, "role": role, "allowed": allowed,
            "paths": normalized, "violations": violations}


def final_read(root, slug, now=None):
    """One-page readable handoff: current/STALE/NOT RUN, never hides gaps."""
    state = load_state(root, slug)
    report = status(root, slug)
    selection = report.get("board_selection") or {}
    lines = ["# 最终检查：%s（%s）" % (state.get("title", slug), slug), "",
             "- 目标板：%s（profile=%s）" % (
                 selection.get("target_id") or "未选择",
                 "有效" if report.get("board_selection_current") else "STALE/BLOCKED"),
             "- 规格 sha256：%s" % (report["spec"].get("sha256") or "未确认"),
             "- 确认时间：%s" % (report["spec"].get("confirmed_at") or "-"),
             "- 构建设置：%s（required: %s）；执行路由：%s"
             % (report["profile"], ", ".join(report["required_phases"]), report["routing"]),
             "- ready：%s；signed_off：%s" % ("yes" if report["ready"] else "no",
                                               "yes" if report["signed_off"] else "no"),
             "", "## 各阶段", "", "| 阶段 | 状态 | 说明 |", "| --- | --- | --- |"]
    for phase in PHASES:
        node = report["phases"][phase]
        note = node.get("reason") or ("build=%s" % (node.get("build_id") or "-"))
        if node.get("stale"):
            note = "STALE：%s（旧结论：%s）" % (note, node.get("recorded_status"))
        executor = node.get("executor") or {}
        if executor.get("id"):
            note += "；执行者=%s" % executor["id"]
        if phase == "build":
            note += "；build_kind=%s" % node.get("build_kind", "unknown")
        if phase == "review" and node.get("independent") is False:
            note += "；独立审查=no"
        lines.append("| %s | %s | %s |" % (phase, node["status"], note))
    publish = report.get("publish") or {}
    lines.append("")
    lines.append("- 发布：%s%s" % (publish.get("status", "NOT RUN"),
                                   ("；build=%s" % publish["build_id"]) if publish.get("build_id") else ""))
    review_summary = report.get("review_summary")
    if review_summary:
        lines.append("- 审查摘要：toFix=%d，worthALook=%d，nothing=%s"
                     % (review_summary.get("toFix", 0), review_summary.get("worthALook", 0),
                        "yes" if review_summary.get("nothing") else "no"))
    lines += ["", "## 未关闭的交接问题", ""]
    open_items = [item for item in state.get("handoffs", []) if item.get("status") == "open"]
    if not open_items:
        lines.append("无。")
    else:
        for item in open_items:
            lines.append("- `%s` [%s/%s] %s" % (item["id"], item["severity"],
                                                 item["from_phase"], item["text"]))
    open_questions = [q for q in state.get("questions", []) if q.get("status") == "open"]
    lines += ["", "## 待回答的产品问题", ""]
    if not open_questions:
        lines.append("无。")
    else:
        for item in open_questions:
            lines.append("- `%s` %s（blocking=%s）" % (
                item["id"], item["text"], "yes" if item.get("blocking") else "no"))
    features = report.get("features") or []
    if features:
        lines += ["", "## 功能清单", ""]
        for item in features:
            lines.append("- `%s` [%s] %s" % (item["id"], item["status"], item["title"]))
    checklist = report.get("checklist") or {}
    lines += ["", "## 真机检查清单", ""]
    if not checklist.get("items"):
        lines.append("未生成检查清单（NOT RUN）。")
    else:
        lines.append("summary：" + "，".join("%s=%s" % (k, v) for k, v in
                                               sorted(checklist.get("summary", {}).items())))
        for item in checklist["items"]:
            lines.append("- `%s` %s — %s%s" % (
                item["id"], item.get("status"),
                item.get("feature", ""),
                "（blocking）" if item.get("blocking") else ""))
    lines += ["", "## Unverified", ""]
    gaps = [phase for phase in PHASES if report["phases"][phase]["status"] != "PASS"]
    if not gaps:
        lines.append("无（四个阶段都有当前 PASS 证据）。")
    else:
        lines.append("以下阶段当前不是 PASS：" + "、".join(
            "%s=%s" % (phase, report["phases"][phase]["status"]) for phase in gaps))
    lines += ["", "> `sim`/虚拟测试只证明主机行为，不等于 `Device tests`；没有当前构建的 live 证据时设备行必须保持 NOT RUN/未验证。"]
    return "\n".join(lines) + "\n", report


def _emit(args, payload):
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    boards_p = sub.add_parser("boards", help="list currently supported board targets")
    boards_p.add_argument("--json", action="store_true")
    select_board_p = sub.add_parser("select-board", help="confirm the target board for one expert run")
    select_board_p.add_argument("--slug", required=True)
    select_board_p.add_argument("--target-id", required=True)
    select_board_p.add_argument("--confirmed-by", default="user")
    select_board_p.add_argument("--confirm", action="store_true")
    select_board_p.add_argument("--json", action="store_true")
    start_p = sub.add_parser("start")
    start_p.add_argument("--slug", required=True)
    start_p.add_argument("--title", default="")
    start_p.add_argument("--profile", choices=tuple(sorted(PROFILES)), default="thorough")
    start_p.add_argument("--routing", choices=ROUTINGS, default="solo")
    start_p.add_argument("--json", action="store_true")
    confirm_p = sub.add_parser("confirm-spec")
    confirm_p.add_argument("--slug", required=True)
    confirm_p.add_argument("--spec", required=True)
    confirm_p.add_argument("--confirmed-by", default="user")
    confirm_p.add_argument("--review-sha256", default=None,
                           help="exact review-spec digest for a structured product spec")
    confirm_p.add_argument("--confirm", action="store_true")
    confirm_p.add_argument("--json", action="store_true")
    review_p = sub.add_parser("review-spec")
    review_p.add_argument("--slug", required=True)
    review_p.add_argument("--spec", required=True)
    review_p.add_argument("--out", default=None,
                          help="optional JSON review sheet under out/expert/<slug>/reports/")
    review_p.add_argument("--json", action="store_true")
    record_p = sub.add_parser("record")
    record_p.add_argument("--slug", required=True)
    record_p.add_argument("--phase", required=True, choices=PHASES)
    record_p.add_argument("--status", required=True, choices=STATUSES)
    record_p.add_argument("--role", required=True, choices=ROLES)
    record_p.add_argument("--build-id", default=None)
    record_p.add_argument("--build-kind", choices=BUILD_KINDS, default="unknown",
                          help="required evidence label for builds; unknown never authorizes device PASS")
    record_p.add_argument("--artifact-bundle", default=None,
                          help="certified bundle required when build-kind=product")
    record_p.add_argument("--sim-receipt", default=None,
                          help="passing run.py/judge.py frame receipt required for sim PASS")
    record_p.add_argument("--vibe-receipt", default=None,
                          help="strict current-package vibe.py verdict required for device PASS")
    record_p.add_argument("--dispatch-packet", default=None,
                          help="current role handoff packet to bind this result to")
    record_p.add_argument("--session-id", default=None,
                          help="opaque executor session token; requires --dispatch-packet")
    record_p.add_argument("--report", default=None)
    record_p.add_argument("--evidence", default=None)
    record_p.add_argument("--note", default="")
    record_p.add_argument("--executor", default=None,
                          help="executor id; default from assign or legacy:<role>")
    record_p.add_argument("--executor-kind", choices=("agent", "subagent", "human"), default="agent")
    record_p.add_argument("--json", action="store_true")
    review_p = sub.add_parser("record-review")
    review_p.add_argument("--slug", required=True)
    review_p.add_argument("--status", required=True, choices=("PASS", "FAIL"))
    review_p.add_argument("--issues-file", default=None,
                          help="JSON list or {issues:[{severity,cause,next?}]} inside the repo")
    review_p.add_argument("--report", default=None)
    review_p.add_argument("--executor", default=None)
    review_p.add_argument("--dispatch-packet", default=None)
    review_p.add_argument("--session-id", default=None)
    review_p.add_argument("--json", action="store_true")
    inputs_p = sub.add_parser("set-inputs")
    inputs_p.add_argument("--slug", required=True)
    inputs_p.add_argument("--kind", required=True, choices=("code", "wiring"))
    inputs_p.add_argument("--path", action="append", required=True)
    inputs_p.add_argument("--json", action="store_true")
    assign_p = sub.add_parser("assign")
    assign_p.add_argument("--slug", required=True)
    assign_p.add_argument("--role", required=True, choices=ROLES)
    assign_p.add_argument("--executor", required=True)
    assign_p.add_argument("--routing", choices=ROUTINGS)
    assign_p.add_argument("--json", action="store_true")
    publish_p = sub.add_parser("record-publish")
    publish_p.add_argument("--slug", required=True)
    publish_p.add_argument("--build-id", default=None)
    publish_p.add_argument("--json", action="store_true")
    question_p = sub.add_parser("question")
    question_p.add_argument("--slug", required=True)
    question_p.add_argument("--text", required=True)
    question_p.add_argument("--nonblocking", action="store_true")
    question_p.add_argument("--json", action="store_true")
    answer_p = sub.add_parser("answer")
    answer_p.add_argument("--slug", required=True)
    answer_p.add_argument("--id", required=True)
    answer_p.add_argument("--answer", required=True)
    answer_p.add_argument("--by", default="user", choices=("user",))
    answer_p.add_argument("--json", action="store_true")
    dispatch_p = sub.add_parser("dispatch")
    dispatch_p.add_argument("--slug", required=True)
    dispatch_p.add_argument("--to-role", required=True, choices=ROLES)
    dispatch_p.add_argument("--out", default=None)
    dispatch_p.add_argument("--json", action="store_true")
    orchestrate_p = sub.add_parser("orchestrate")
    orchestrate_p.add_argument("--slug", required=True)
    orchestrate_p.add_argument("--execute", action="store_true",
                               help="explicitly run the selected local adapter; never records a phase verdict")
    orchestrate_p.add_argument("--retries", type=int, default=0,
                               help="reviewer adapter retries after failure (0..2)")
    orchestrate_p.add_argument("--timeout", type=float, default=900)
    orchestrate_p.add_argument("--resume", metavar="DISPATCH_ID", default=None,
                               help="reuse and revalidate an existing packet after an interrupted adapter run")
    orchestrate_p.add_argument("--json", action="store_true")
    prompt_p = sub.add_parser("agent-prompt")
    prompt_p.add_argument("--slug", required=True)
    prompt_p.add_argument("--role", required=True, choices=ROLES)
    prompt_p.add_argument("--out", default=None)
    prompt_p.add_argument("--json", action="store_true")
    checklist_p = sub.add_parser("set-checklist")
    checklist_p.add_argument("--slug", required=True)
    checklist_p.add_argument("--file", required=True,
                             help="JSON list or {items:[{id,feature,expect,evidence_kind,bench_expect?,blocking?}]}")
    checklist_p.add_argument("--json", action="store_true")
    check_p = sub.add_parser("record-check")
    check_p.add_argument("--slug", required=True)
    check_p.add_argument("--id", required=True)
    check_p.add_argument("--status", required=True, choices=CHECK_STATUSES)
    check_p.add_argument("--evidence", default=None)
    check_p.add_argument("--ui-bench-json", default=None,
                         help="expectation-backed tap/swipe receipt matching checklist bench_expect")
    check_p.add_argument("--vibe-receipt", default=None,
                         help="strict current-package vibe verdict for at/log/human evidence")
    check_p.add_argument("--manual-record", default=None,
                         help="delivery_contract manual execution record for evidence_kind=human")
    check_p.add_argument("--note", default="")
    check_p.add_argument("--build-id", default=None)
    check_p.add_argument("--json", action="store_true")
    features_p = sub.add_parser("set-features")
    features_p.add_argument("--slug", required=True)
    features_p.add_argument("--file", required=True,
                            help="JSON list or {features:[{id,title,evidence_kind?}]}")
    features_p.add_argument("--json", action="store_true")
    checklist_gen_p = sub.add_parser("checklist-from-features")
    checklist_gen_p.add_argument("--slug", required=True)
    checklist_gen_p.add_argument("--json", action="store_true")
    checklist_export_p = sub.add_parser("checklist-export")
    checklist_export_p.add_argument("--slug", required=True)
    checklist_export_p.add_argument("--out", required=True,
                                    help="candidate JSON under out/expert/<slug>/checklists/")
    checklist_export_p.add_argument("--json", action="store_true")
    handoff_p = sub.add_parser("handoff")
    handoff_p.add_argument("--slug", required=True)
    handoff_p.add_argument("--from-phase", required=True, choices=PHASES)
    handoff_p.add_argument("--severity", choices=("blocking", "advisory"), default="blocking")
    handoff_p.add_argument("--text", required=True)
    handoff_p.add_argument("--json", action="store_true")
    resolve_p = sub.add_parser("resolve")
    resolve_p.add_argument("--slug", required=True)
    resolve_p.add_argument("--id", required=True)
    resolve_p.add_argument("--json", action="store_true")
    status_p = sub.add_parser("status")
    status_p.add_argument("--slug", required=True)
    status_p.add_argument("--json", action="store_true")
    next_p = sub.add_parser("next")
    next_p.add_argument("--slug", required=True)
    next_p.add_argument("--json", action="store_true")
    scope_p = sub.add_parser("check-writes")
    scope_p.add_argument("--slug", required=True)
    scope_p.add_argument("--role", required=True, choices=ROLES)
    scope_p.add_argument("--path", action="append", required=True)
    scope_p.add_argument("--json", action="store_true")
    read_p = sub.add_parser("final-read")
    read_p.add_argument("--slug", required=True)
    read_p.add_argument("--write", action="store_true")
    read_p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "boards":
            _emit(args, {"ok": True, "targets": selectable_boards(ROOT)})
        elif args.command == "select-board":
            if not args.confirm:
                raise FlowError("select-board requires --confirm after the user chooses a listed target")
            selection = select_board(ROOT, args.slug, args.target_id,
                                     confirmed_by=args.confirmed_by)
            _emit(args, {"ok": True, "board_selection": selection})
        elif args.command == "start":
            s = start(ROOT, args.slug, args.title, args.profile, routing=args.routing)
            _emit(args, {"ok": True, "state": s})
        elif args.command == "confirm-spec":
            if not args.confirm:
                raise FlowError("confirm-spec requires --confirm (the user must confirm the spec)")
            spec = confirm_spec(ROOT, args.slug, args.spec, args.confirmed_by,
                                reviewed_sha256=args.review_sha256)
            _emit(args, {"ok": True, "spec": spec})
        elif args.command == "review-spec":
            review = review_spec(ROOT, args.slug, args.spec)
            if args.out:
                target = _inside(ROOT, args.out)
                reports = (state_dir(ROOT, args.slug) / "reports").resolve()
                if target.suffix.lower() != ".json" or not target.is_relative_to(reports):
                    raise FlowError("review output must be a .json file under out/expert/%s/reports/" % args.slug)
                _atomic_json(target, review)
            _emit(args, {"ok": True, "review": review})
        elif args.command == "record":
            executor = None
            if args.executor:
                executor = {"id": args.executor, "kind": args.executor_kind}
            s = record_phase(ROOT, args.slug, args.phase, args.status, args.role,
                             build_id=args.build_id, report=args.report,
                             evidence=args.evidence, note=args.note,
                             executor=executor, build_kind=args.build_kind,
                             artifact_bundle_path=args.artifact_bundle,
                             sim_receipt=args.sim_receipt,
                             vibe_receipt=args.vibe_receipt,
                             dispatch_packet=args.dispatch_packet,
                             session_id=args.session_id)
            _emit(args, {"ok": True, "phase": s["phases"][args.phase]})
        elif args.command == "set-inputs":
            s = set_inputs(ROOT, args.slug, args.kind, args.path)
            _emit(args, {"ok": True, "inputs": s.get("inputs", {})})
        elif args.command == "assign":
            s = assign(ROOT, args.slug, args.role, args.executor, args.routing)
            _emit(args, {"ok": True, "routing": s.get("routing"),
                         "assignments": s.get("assignments", {})})
        elif args.command == "record-publish":
            entry = record_publish(ROOT, args.slug, args.build_id)
            _emit(args, {"ok": True, "publish": entry})
        elif args.command == "record-review":
            issues = []
            if args.issues_file:
                source = _inside(ROOT, args.issues_file, must_exist=True)
                try:
                    data = json.loads(source.read_text(encoding="utf-8"))
                except ValueError as exc:
                    raise FlowError("invalid issues file JSON: %s" % exc) from exc
                issues = data.get("issues") if isinstance(data, dict) else data
                if not isinstance(issues, list):
                    raise FlowError("issues file must be a JSON list or {issues:[...]}")
            s = record_review(ROOT, args.slug, args.status, issues=issues,
                              report=args.report, executor=args.executor,
                              dispatch_packet=args.dispatch_packet,
                              session_id=args.session_id)
            _emit(args, {"ok": True, "phase": s["phases"]["review"]})
        elif args.command == "question":
            item = add_question(ROOT, args.slug, args.text,
                                blocking=not args.nonblocking)
            _emit(args, {"ok": True, "question": item})
        elif args.command == "answer":
            item = answer_question(ROOT, args.slug, args.id, args.answer, args.by)
            _emit(args, {"ok": True, "question": item})
        elif args.command == "dispatch":
            bundle = dispatch_bundle(ROOT, args.slug, args.to_role)
            if args.out:
                target = _inside(ROOT, args.out, must_exist=False)
                packet_dir = state_dir(ROOT, args.slug).resolve()
                if target.suffix.lower() != ".json" or not target.is_relative_to(packet_dir):
                    raise FlowError("dispatch packet output must be a .json file under out/expert/%s/" % args.slug)
                target.parent.mkdir(parents=True, exist_ok=True)
                _atomic_json(target, bundle)
            _emit(args, {"ok": True, "handoff": bundle})
        elif args.command == "orchestrate":
            result = orchestrate(ROOT, args.slug, execute=args.execute,
                                 retries=args.retries, timeout=args.timeout,
                                 resume=args.resume)
            _emit(args, {"ok": True, "orchestration": result})
        elif args.command == "agent-prompt":
            text = agent_prompt(ROOT, args.slug, args.role)
            if args.out:
                target = _inside(ROOT, args.out, must_exist=False)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            if args.json:
                print(json.dumps({"ok": True, "role": args.role,
                                  "bytes": len(text.encode("utf-8")), "text": text},
                                 ensure_ascii=False, indent=2))
            else:
                print(text, end="")
        elif args.command == "set-checklist":
            source = _inside(ROOT, args.file, must_exist=True)
            try:
                data = json.loads(source.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise FlowError("invalid checklist JSON: %s" % exc) from exc
            items = data.get("items") if isinstance(data, dict) else data
            checklist = set_checklist(ROOT, args.slug, items)
            _emit(args, {"ok": True, "checklist": checklist})
        elif args.command == "record-check":
            if args.ui_bench_json:
                if args.vibe_receipt or args.manual_record:
                    raise FlowError("--ui-bench-json cannot be combined with device or manual receipts")
                if args.status != "PASS":
                    raise FlowError("--ui-bench-json can only record PASS")
                if args.build_id:
                    state = load_state(ROOT, args.slug)
                    if args.build_id != (_current_build(state) or {}).get("build_id"):
                        raise FlowError("checklist result must name the current build")
                item = record_check_from_ui_bench(ROOT, args.slug, args.id,
                                                  args.ui_bench_json,
                                                  evidence=args.evidence,
                                                  note=args.note)
            elif args.vibe_receipt or args.manual_record:
                if args.status not in ("PASS", "FAIL"):
                    raise FlowError("type-specific receipt recording requires PASS or FAIL evidence")
                item = record_check_from_vibe(ROOT, args.slug, args.id,
                                              vibe_receipt=args.vibe_receipt,
                                              manual_record=args.manual_record,
                                              evidence_file=args.evidence, note=args.note,
                                              expected_status=args.status)
            else:
                item = record_checklist_item(ROOT, args.slug, args.id, args.status,
                                             evidence=args.evidence, note=args.note,
                                             build_id=args.build_id)
            _emit(args, {"ok": True, "item": item})
        elif args.command == "set-features":
            source = _inside(ROOT, args.file, must_exist=True)
            try:
                data = json.loads(source.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise FlowError("invalid features JSON: %s" % exc) from exc
            items = data.get("features") if isinstance(data, dict) else data
            features = set_features(ROOT, args.slug, items)
            _emit(args, {"ok": True, "features": features})
        elif args.command == "checklist-from-features":
            checklist = checklist_from_features(ROOT, args.slug)
            _emit(args, {"ok": True, "checklist": checklist})
        elif args.command == "checklist-export":
            result = export_checklist(ROOT, args.slug, args.out)
            _emit(args, {"ok": True, **result})
        elif args.command == "handoff":
            item = add_handoff(ROOT, args.slug, args.from_phase, args.text, args.severity)
            _emit(args, {"ok": True, "handoff": item})
        elif args.command == "resolve":
            item = resolve_handoff(ROOT, args.slug, args.id)
            _emit(args, {"ok": True, "handoff": item})
        elif args.command == "status":
            _emit(args, {"ok": True, "status": status(ROOT, args.slug)})
        elif args.command == "next":
            _emit(args, {"ok": True, "next": next_action(ROOT, args.slug)})
        elif args.command == "check-writes":
            report = verify_write_scope(ROOT, args.slug, args.role, args.path)
            _emit(args, {"ok": report["ok"], "scope": report})
            if not report["ok"]:
                return 1
        else:
            text, report = final_read(ROOT, args.slug)
            if args.write:
                (state_dir(ROOT, args.slug) / "final_read.md").write_text(text, encoding="utf-8")
            if args.json:
                print(json.dumps({"ok": True, "status": report, "text": text},
                                 ensure_ascii=False, indent=2))
            else:
                print(text, end="")
        return 0
    except FlowError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc), "hint":
                              "fix the named rule above or run status to see current phases"},
                             ensure_ascii=False))
        else:
            print("refused: %s" % exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print("io error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
