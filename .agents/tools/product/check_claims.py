#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""声明—证据账本：每个 PASS 都要指向可核对的东西。

为什么需要
    状态卡与验收单已经要求写"证据在哪"，但"写了"不等于"能核对"。
    一句 `Device tests: PASS` 可以来自刚烧的板子，也可以来自昨天的日志截图。
    机器 PASS 按类型核对本轮执行记录、需求摘要、退出码与产物哈希。
    文件与白名单命令保留为复跑说明，不证明命令执行或设备验收。

两种合法写法
    - Run: wish-example
    - Intent: <需求卡 SHA256>
    - 执行：out/wish-example/receipt.json#record-id

用法
    python .agents/tools/product/check_claims.py out/statuscard/20261124-101500.md
    python .agents/tools/product/check_claims.py out/acceptance/20261124-101500.md --json
    python .agents/tools/product/check_claims.py --all      # 扫 out/statuscard 与 out/acceptance
    python .agents/tools/product/check_claims.py --self-check

退出码
    0  没有不可核对的 PASS
    1  PASS 没有匹配本轮、需求及声明类型的执行证据
    2  用法 / I/O 问题
"""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acceptance
import railspec as spec
import statuscard
import evidence as receipts

ALLOWED_SCRIPTS = (
    ".agents/tools/gates/check_all.py",
    ".agents/tools/product/acceptance.py",
    ".agents/tools/product/statuscard.py",
    ".agents/tools/product/check_claims.py",
    ".agents/tools/build/check_testlog_index.py",
    "tools/flashtools/flash_cli/vibe.py",
    "build.bat",
)
AUTOTEST_SUFFIX = "tests/autotest/run_autotest.py"
RUNNERS = ("python", "py", "make", "bash", "powershell", "build.bat", ".\\build.bat")
CLAIM_RE = re.compile(
    r"^\s*[-*]?\s*(Build|Host tests|Device tests)\s*[:：]\s*(PASS|FAIL|NOT RUN)\s*$",
    re.IGNORECASE)
ARROW_RE = re.compile(r"(?:->|→)\s*(\S.*)$")
SCRIPT_RE = re.compile(r"([A-Za-z0-9_.\-/\\]+\.(?:py|bat|sh))")


def _clean(value):
    return value.strip().strip("`").strip()


def script_allowed(command):
    """(ok, reason) for the script a command invokes."""
    found = SCRIPT_RE.search(command)
    if not found:
        return False, "没有可识别的脚本（.py / .bat / .sh）"
    script = found.group(1).replace("\\", "/").lstrip("./")
    if script.endswith(AUTOTEST_SUFFIX) and script.startswith("examples/"):
        return True, ""
    if script in ALLOWED_SCRIPTS:
        if (spec.ROOT / script).exists():
            return True, ""
        return False, "引用的脚本不存在：%s" % script
    return False, "命令不在白名单：%s" % script


def evidence_usable(label, value):
    """(ok, detail) for one evidence bullet, without judging sufficiency."""
    value = _clean(value)
    if not value:
        return False, "证据是空的"
    if label == "命令":
        arrow = ARROW_RE.search(value)
        if not arrow:
            return False, "命令证据缺「-> 关键输出」：%s" % value
        head = value[:arrow.start()].strip()
        if not head.lower().startswith(RUNNERS):
            return False, "命令不以可复跑的解释器开头：%s" % head
        ok, reason = script_allowed(head)
        return ok, reason
    if statuscard.PATHISH_RE.search(value):
        candidate = (spec.ROOT / value).resolve()
        try:
            candidate.relative_to(spec.ROOT.resolve())
        except ValueError:
            return False, "证据路径必须在仓库内：%s" % value
        if not candidate.exists():
            return False, "证据文件不存在：%s" % value
        return True, ""
    return False, "自由文本不算证据：%s" % value


def _bullets(body):
    out = []
    for line in body.splitlines():
        match = statuscard.EVID_ITEM_RE.match(line.strip())
        if match:
            out.append((match.group(1), match.group(2)))
    return out


def verify_status(text):
    """Require a matching execution receipt for each machine PASS."""
    sections = spec.split_sections(text, statuscard.KEYS)
    usable, unusable = [], []
    for label, value in _bullets(sections.get("EVID", "")):
        ok, detail = evidence_usable(label, value)
        if ok:
            usable.append("%s：%s" % (label, _clean(value)))
        else:
            unusable.append(detail)

    health = {}
    for line in sections.get("CHECK", "").splitlines():
        match = CLAIM_RE.match(line.strip())
        if match:
            health[match.group(1)] = match.group(2).upper()

    items = []
    passes = [name for name, state in health.items() if state == "PASS"]
    if not passes:
        items.append(("账本", "PASS", "没有 PASS 声明，无需核对证据"))
        return items
    run_id, intent_sha256 = context(text)
    records, problems = read_references(_bullets(sections.get("EVID", "")), run_id, intent_sha256)
    problems.extend(product_identity_errors(records))
    kinds = {"build": {"build"}, "host tests": {"host", "sim"},
             "device tests": {"device"}}
    for name in passes:
        matching = [record for record in records if record["kind"] in kinds[name.lower()]
                    and record["status"] == "PASS"]
        if name.lower() == "host tests":
            matching = [record for record in matching
                        if record["kind"] == "host" or record.get("frame")]
        if name.lower() == "device tests":
            matching = [record for record in matching if record.get("device_binding") == "flash_verified_this_run"
                        and record["check"] in {"at", "boot"}
                        and receipts.SHA256.fullmatch(str(record.get("package_sha256", "")))]
        if matching:
            items.append(("账本", "PASS", "%s 引用执行记录：%s" % (name, ", ".join(record["id"] for record in matching))))
        else:
            items.append(("账本", "FAIL", "%s 没有一条可用证据匹配本轮及声明类型；需要执行记录，文件或复跑命令不证明执行" % name))
    if problems:
        items.append(("账本", "FAIL", "；".join(problems)))
    if unusable:
        items.append(("账本", "WARN", "另有 %d 条证据无法核对：%s"
                      % (len(unusable), "；".join(unusable[:2]))))
    return items


def context(text):
    run_match = re.findall(r"^\s*[-*]?\s*Run\s*:\s*(\S+)\s*$", text, re.MULTILINE)
    intent_match = re.findall(r"^\s*[-*]?\s*Intent\s*:\s*([0-9a-f]{64})\s*$", text, re.MULTILINE)
    return (run_match[0] if len(run_match) == 1 else None,
            intent_match[0] if len(intent_match) == 1 else None)


def read_references(bullets, run_id, intent_sha256):
    records, problems = [], []
    for label, value in bullets:
        value = _clean(value)
        if label not in {"执行", "记录", "证据"} or ".json#" not in value:
            continue
        if not run_id or not intent_sha256:
            problems.append("执行证据需要唯一 Run 与 Intent 摘要")
            continue
        path, record_id = value.rsplit("#", 1)
        try:
            document = json.loads(receipts.inside(path, spec.ROOT).read_text(encoding="utf-8"))
            if not isinstance(document, dict):
                raise receipts.EvidenceError("receipt must be an object")
            candidates = ([document] if document.get("schema") == receipts.SCHEMA
                          else document.get("records", []))
            selected = [record for record in candidates if isinstance(record, dict) and record.get("id") == record_id]
            if len(selected) != 1:
                raise receipts.EvidenceError("record reference is missing or ambiguous")
            records.append(receipts.validate_record(selected[0], spec.ROOT, run_id, intent_sha256))
        except (ValueError, OSError, TypeError) as exc:
            problems.append("无效执行记录：" + receipts.scrub(str(exc), spec.ROOT))
    return records, problems


def product_identity_errors(records):
    firmware, devices = set(), set()
    for record in records:
        if record["status"] != "PASS" or record["kind"] not in {"manual", "device", "visual"}:
            continue
        package = (record.get("observation", {}).get("firmware_sha256") if record["kind"] == "manual"
                   else record.get("package_sha256"))
        if package:
            firmware.add(package)
        if record.get("device_id"):
            devices.add(record["device_id"])
        if record["kind"] != "manual" and not re.fullmatch(r"usb-[0-9a-f]{64}", str(record.get("device_id", ""))):
            return ["设备身份没有被证明"]
    return ["不能把不同固件或设备的验收拼成一次交付"] if len(firmware) > 1 or len(devices) > 1 else []


def verify_acceptance(text):
    sections = spec.split_sections(text, acceptance.KEYS)
    items = []
    pending = []
    run_id, intent_sha256 = context(text)
    all_records = []
    for key, name in acceptance.NAMES.items():
        checks, evidence = acceptance.parse(sections.get(key, ""))
        ticked = [text_ for box, text_ in checks if box == "x"]
        if not ticked:
            continue
        records, problems = read_references(evidence, run_id, intent_sha256)
        all_records.extend(records)
        backed = [record for record in records if record["status"] == "PASS"
                  and key in record["acceptance_ids"] and record["kind"] in {"manual", "device", "visual"}]
        backed = [record for record in backed if record["kind"] == "manual" or
                  (record.get("device_binding") == "flash_verified_this_run" and
                   receipts.SHA256.fullmatch(str(record.get("package_sha256", ""))))]
        if not backed or problems:
            pending.append(name)
        else:
            items.append(("账本", "PASS", "%s 有证据" % name))
    if pending:
        items.append(("账本", "FAIL", "这些勾选没有可用证据：%s" % "、".join(pending)))
    elif not items:
        items.append(("账本", "PASS", "没有已勾选项，无需核对证据"))
    for problem in product_identity_errors(all_records):
        items.append(("账本", "FAIL", problem))
    return items


def verify(path):
    text = spec.read_text(path)
    name = str(path).replace("\\", "/").lower()
    if "# 状态卡" in text or "statuscard" in name:
        return verify_status(text)
    if "# 用户验收单" in text or "acceptance" in name:
        return verify_acceptance(text)
    raise spec.RailError("认不出这是状态卡还是验收单：%s" % path)


def verify_expert(text, root=spec.ROOT, slug=None):
    """Cross-check status-card health claims against the expert stage state.

    A status card may be internally well-formed and backed by old execution
    records while the expert flow has since gone STALE. This optional gate makes
    the card's Build / Host tests / Device tests lines agree with the current
    spec/build/checklist view. It does not replace execution receipts; it adds
    the expert freshness rule on top of them.
    """
    import expert_flow

    if not slug:
        return [("专家账本", "FAIL", "--expert 需要一个 expert_flow slug")]
    sections = spec.split_sections(text, statuscard.KEYS)
    health = {}
    for line in sections.get("CHECK", "").splitlines():
        match = CLAIM_RE.match(line.strip())
        if match:
            health[match.group(1)] = match.group(2).upper()
    try:
        report = expert_flow.status(root, slug)
    except (expert_flow.FlowError, OSError, ValueError) as exc:
        return [("专家账本", "FAIL", "无法读取 expert_flow 状态：%s" % exc)]
    phase_for = {"Build": "build", "Host tests": "sim", "Device tests": "device"}
    items = []
    for name, claimed in health.items():
        if claimed != "PASS":
            continue
        phase = phase_for.get(name)
        node = report["phases"].get(phase, {})
        if node.get("status") != "PASS":
            items.append(("专家账本", "FAIL",
                          "%s 声明 PASS，但 expert_flow 的 %s 状态为 %s（%s）"
                          % (name, phase, node.get("status", "NOT RUN"),
                             node.get("reason") or "未验证")))
        elif phase == "device" and report.get("checklist_blockers"):
            items.append(("专家账本", "FAIL",
                          "Device tests PASS 需要当前构建的 blocking 清单全部 PASS：%s"
                          % ", ".join(report["checklist_blockers"])))
    green = ("Build", "Host tests", "Device tests")
    if all(health.get(name) == "PASS" for name in green) and not report.get("signed_off"):
        reasons = []
        if not report.get("review_independent"):
            reasons.append("review 不是独立审查")
        if report.get("blocking_handoffs"):
            reasons.append("仍有 blocking handoff")
        if report.get("blocking_questions"):
            reasons.append("仍有未答问题")
        if report.get("checklist_blockers"):
            reasons.append("清单未全 PASS")
        items.append(("专家账本", "FAIL",
                      "三行都 PASS，但 expert_flow 尚未 signed_off：%s"
                      % ("；".join(reasons) or "规格/构建/报告仍有缺口")))
    if not items:
        items.append(("专家账本", "PASS",
                      "状态卡与 expert_flow 当前状态一致（slug=%s）" % slug))
    return items


def _receipt_fixture():
    """A minimal but valid execution receipt, plus the card that cites it."""
    import datetime
    import tempfile

    (spec.ROOT / "out").mkdir(parents=True, exist_ok=True)
    folder = tempfile.mkdtemp(dir=str(spec.ROOT / "out"), prefix="claims-selfcheck-")
    log = Path(folder) / "host.log"
    log.write_text("host check ok\n", encoding="utf-8")
    started = datetime.datetime.now(datetime.timezone.utc)
    finished = started + datetime.timedelta(seconds=1)
    record = {
        "schema": receipts.SCHEMA,
        "id": "host-selfcheck01",
        "executor": "wish.py",
        "run_id": "selfcheck",
        "kind": "host",
        "check": "host-tests",
        "acceptance_ids": [],
        "intent_sha256": "a" * 64,
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "elapsed_s": 0.01,
        "status": "PASS",
        "exit_code": 0,
        "argv": ["python", ".agents/tools/gates/check_all.py"],
        "artifacts": [receipts.artifact(log, spec.ROOT, "log")],
    }
    receipt = Path(folder) / "receipt.json"
    receipt.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    relative = receipts.relative(receipt, spec.ROOT)
    return log, receipt, relative


def self_check():
    """A valid receipt must pass; anything weaker must not."""
    items = []
    for needle in ("文件：", "命令："):
        if needle not in statuscard.TEMPLATE:
            items.append(("自检", "FAIL", "状态卡模板丢了「%s」写法" % needle))
    filled = (
        "# 状态卡：自检\n\n"
        "## 这次做完了什么\n\n做完了。\n\n"
        "## 证据在哪\n\n- 文件：docs/README.md\n\n"
        "## 下一步要你做什么\n\n1. 按一下 UP 键。\n\n"
        "## 风险与未验证\n\n- 无。\n\n"
        "## 四行体检\n\n"
        "- Build: PASS\n- Host tests: PASS\n- Device tests: PASS\n- Unverified: 无\n"
    )
    if not any(level == "FAIL" for _, level, _ in verify_status(filled)):
        items.append(("自检", "FAIL", "无关文件错误支撑了设备 PASS"))
    stripped = filled.replace("- 文件：docs/README.md\n", "")
    if not any(level == "FAIL" for _, level, _ in verify_status(stripped)):
        items.append(("自检", "FAIL", "抽掉证据后仍然通过"))
    command_only = filled.replace("- 文件：docs/README.md", "- 命令：python .agents/tools/gates/check_all.py -> ALL_GATES_PASS")
    if not any(level == "FAIL" for _, level, _ in verify_status(command_only)):
        items.append(("自检", "FAIL", "未执行的命令错误支撑了 PASS"))

    log, receipt, relative = _receipt_fixture()
    try:
        backed = (
            "# 状态卡：自检\n\n## 这次做完了什么\n\n做完了。\n\n"
            "## 证据在哪\n\n- Run: selfcheck\n- Intent: " + "a" * 64 + "\n"
            "- 执行：" + relative + "#host-selfcheck01\n\n"
            "## 下一步要你做什么\n\n1. 按一下 UP 键。\n\n"
            "## 风险与未验证\n\n- 无。\n\n"
            "## 四行体检\n\n- Build: NOT RUN\n- Host tests: PASS\n"
            "- Device tests: NOT RUN\n- Unverified: 无\n"
        )
        verdict = verify_status(backed)
        if any(level == "FAIL" for _, level, _ in verdict) or not any(
                level == "PASS" for _, level, _ in verdict):
            items.append(("自检", "FAIL", "有效执行记录没有支撑 Host PASS"))
        wrong_run = verify_status(backed.replace("- Run: selfcheck", "- Run: otherrun"))
        if not any(level == "FAIL" for _, level, _ in wrong_run):
            items.append(("自检", "FAIL", "别的轮次的记录错误支撑了本轮 PASS"))
        log.write_text("tampered\n", encoding="utf-8")
        tampered = verify_status(backed)
        if not any(level == "FAIL" for _, level, _ in tampered):
            items.append(("自检", "FAIL", "被改动的证据文件仍然支撑 PASS"))
    finally:
        import shutil
        shutil.rmtree(receipt.parent, ignore_errors=True)

    items.append(("自检", "PASS", "有效记录通过；文件、命令、别的轮次与改动过的文件都不能支撑 PASS"))
    return items


def main(argv=None):
    parser = argparse.ArgumentParser(description="声明—证据账本")
    parser.add_argument("path", nargs="?", help="状态卡或验收单")
    parser.add_argument("--all", action="store_true", help="扫 out/statuscard 与 out/acceptance")
    parser.add_argument("--self-check", action="store_true", help="模板与判定自检")
    parser.add_argument("--expert", metavar="SLUG",
                        help="同时对照 out/expert/<slug>/state.json 的当前状态（只配单个状态卡）")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    items = []
    try:
        if args.self_check or (not args.path and not args.all):
            items = self_check()
        elif args.all:
            targets = []
            for folder, pattern in (("out/statuscard", "*.md"), ("out/acceptance", "*.md")):
                base = spec.ROOT / folder
                if base.is_dir():
                    targets.extend(sorted(base.glob(pattern)))
            if not targets:
                items = [("账本", "PASS", "没有待核对的状态卡或验收单")]
            for target in targets:
                for where, level, detail in verify(target):
                    items.append(("%s:%s" % (target.name, where), level, detail))
        else:
            items = verify(args.path)
            if args.expert:
                text = spec.read_text(args.path)
                if "# 状态卡" in text or "statuscard" in str(args.path).lower():
                    items.extend(verify_expert(text, spec.ROOT, args.expert))
                else:
                    items.append(("专家账本", "FAIL", "--expert 只能对照状态卡，不用于验收单"))
    except spec.RailError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2

    fails, warns = spec.summarize(items)
    if args.json:
        print(json.dumps({"items": [
            {"where": w, "status": s, "detail": d} for w, s, d in items
        ], "fails": len(fails), "warnings": len(warns)}, ensure_ascii=False, indent=2))
    else:
        for where, level, detail in items:
            print("[%s] %-10s %s" % (level, where, detail))
        print("--")
        print("账本：%d 项失败，%d 项提醒" % (len(fails), len(warns)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
