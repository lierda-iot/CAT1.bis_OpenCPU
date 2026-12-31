#!/usr/bin/env python3
"""Preview assets, resume read-only checks and consume certified delivery receipts."""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from product import delivery_contract, evidence, resource_audit, task_plan
from build import artifact_bundle, check_app_combo

SCHEMA = "lsdk-wish-state/1"
RECEIPT_SCHEMA = "lsdk-wish-receipt/1"
STAGES = ("planned", "prechecked", "built", "bundled", "device_checked", "accepted")
READ_ONLY_AT = {"AT", "ATI", "AT+CGMR", "AT+CSQ"}
TRANSIENT = re.compile(r"resource temporarily unavailable|\[WinError 32\]|sharing violation", re.I)
PREVIEW_PIXEL_LIMIT = 64 * 1024 * 1024
PREVIEW_FRAME_LIMIT = 1024
PREVIEW_SECONDS = 15


class WishError(ValueError):
    pass


class BusyError(WishError):
    pass


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _json(path, root):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise WishError("duplicate JSON key")
            result[key] = value
        return result

    target = evidence.inside(path, root)
    if target.stat().st_size > 8 * 1024 * 1024:
        raise WishError("JSON input exceeds 8 MiB")
    return json.loads(target.read_text(encoding="utf-8"), object_pairs_hook=unique)


def _path(path, root, exists=True):
    if not isinstance(path, str) or not path or "\\" in path or PureWindowsPath(path).is_absolute():
        raise WishError("use a repository-relative portable path")
    if Path(path).is_absolute() or ".." in Path(path).parts or ":" in path:
        raise WishError("path must stay inside the repository")
    return evidence.inside(path, root, exists)


def _run_dir(root, run_id):
    if not isinstance(run_id, str) or not evidence.TOKEN.fullmatch(run_id) or len(run_id) > 96:
        raise WishError("invalid run ID")
    return _path("out/wish-" + run_id + "/state.json", root, False).parent


@contextlib.contextmanager
def exclusive(root, kind, identity):
    """OS locks recover abandoned files without stealing a live lock."""
    token = evidence.canonical_digest([kind, identity])
    name = ("out/locks/vibe-hardware.lock" if kind == "hardware" else
            "out/.wish-locks/" + kind + "-" + token + ".lock")
    path = _path(name, root, False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BusyError(kind + " is busy; retry after its owner finishes") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _host_commands(plan, root):
    source = plan["source"]["path"]
    _path(source, root)
    checked = {name: value for name, value in plan["effective_configuration"].items()
               if name in check_app_combo.SWITCHES and
               (not name.startswith("APP_") or name in plan["request"].get("switches", {}))}
    commands = {
        "card": ["python", ".agents/tools/product/intent_card.py", source, "--json"],
        "capabilities": ["python", ".agents/tools/contextpack/ctx.py", "capabilities", "--brief"],
        "combo": ["python", ".agents/tools/build/check_app_combo.py", "--mode", "demo", "--json"] +
                 [name + "=" + value for name, value in sorted(checked.items())],
        "assets": ["python", ".agents/tools/build/check_assets.py"],
    }
    parameters = plan["request"]["parameters"]
    if plan["recipe"]["id"] == "logo" and parameters.get("asset") is not None:
        asset = parameters["asset"]
        _path(asset, root)
        default = "examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/" + (
            "lierda_boot_360x360_30f.gif" if parameters["mode"] == "gif" else "lierda_logo_360x360.rgb565")
        media = [] if asset == default else [asset]
        commands["inspect-logo"] = ["python", "tools/flashtools/flash_cli/logo_show.py", *media,
                                    "--kind", parameters["mode"], "--stage", "inspect", "--json"]
    steps = {item["id"]: item for item in plan["steps"]}
    for name, argv in commands.items():
        if steps.get(name, {}).get("kind") != "host" or steps[name].get("argv") != argv:
            raise WishError("plan command is outside the independently derived allowlist: " + name)
        _path(argv[1], root)
    return commands


def _plan(document, root, expected_sha256=None):
    task_plan.validate_plan(document, root=root, **(
        {"expected_sha256": expected_sha256} if expected_sha256 is not None else {}))
    if document["status"] == "ready":
        _host_commands(document, root)
    delivery_contract.validate_contract(document["delivery_contract"], root)
    return document


def _resource_inputs(path, root):
    if path is None:
        return None
    request = _json(_path(path, root), root)
    files = [evidence.artifact(path, root)]

    def visit(value):
        if isinstance(value, dict):
            if "path" in value and "sha256" in value:
                target = _path(value["path"], root, False)
                files.append(evidence.artifact(target, root) if target.is_file() else
                             {"path": value["path"], "missing": True})
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(request)
    return {"request": request, "files": files}


def _inputs(plan, root, target=None, resource=None):
    planned = evidence.canonical_digest({key: plan.get(key) for key in
                                         ("source", "request", "recipe", "defaults")})
    controls = [evidence.digest(module.__file__) for module in
                (evidence, delivery_contract, resource_audit)]
    prechecked = evidence.canonical_digest([planned, plan["input_sha256"], evidence.digest(__file__),
                                           controls, _resource_inputs(resource, root)])
    files = []
    project = (plan.get("board") or {}).get("project")
    if project:
        for path in sorted((root / "examples" / project).rglob("*")):
            if path.is_file() and (path.suffix in {".c", ".h", ".mk", ".ld", ".ini"}
                                   or path.name in {"Makefile", "config"}):
                files.append({"path": evidence.relative(path, root), "sha256": evidence.digest(path)})
    built = evidence.canonical_digest([prechecked, files, evidence.digest(artifact_bundle.__file__)])
    spec = plan["request"].get("identity_spec", "tools/flashtools/flash_cli/specs/identity.json")
    device = evidence.canonical_digest([built, target, evidence.artifact(spec, root)])
    return dict(zip(STAGES, (planned, prechecked, built, built, device,
                            evidence.canonical_digest([device, plan["delivery_contract"]]))))


def _new_state(plan, run_id, root, target=None, resource=None):
    if target is not None and not re.fullmatch(r"usb-[0-9a-f]{64}", target):
        raise WishError("device ID must be usb- followed by the serial SHA256")
    inputs = _inputs(plan, root, target, resource)
    return {"schema": SCHEMA, "run_id": run_id, "intent_sha256": plan["source"]["sha256"],
            "input_sha256": plan["input_sha256"], "created_at": _now(), "updated_at": _now(),
            "plan": plan, "device_id": target, "bundle": None, "receipt_sources": [],
            "checks": {}, "invalidations": [], "write_interrupted": False,
            "retired_records": [], "resource_request": resource, "resource_report": None,
            "stages": {name: {"status": "not_run", "input_sha256": inputs[name], "attempts": [],
                              "records": [], "exit_code": None, "failure": None} for name in STAGES}}


def _invalidate(state, stage, reason):
    start = STAGES.index(stage)
    state["invalidations"].append({"stage": stage, "reason": reason, "at": _now()})
    for name in STAGES[start:]:
        state["stages"][name].update(status="not_run", records=[], exit_code=None, failure=None,
                                     invalidated_reason=reason)
    for check in state["checks"].values():
        if STAGES.index(check["stage"]) >= start:
            if check.get("imported") and check.get("record"):
                state["retired_records"].append(check["record_digest"])
            check["reusable"] = False
    if start <= STAGES.index("device_checked"):
        state["receipt_sources"] = []


def _record(reference, state, root):
    path = _path(reference["path"], root)
    if evidence.digest(path) != reference["sha256"]:
        raise evidence.EvidenceError("checkpoint receipt changed after publication")
    return evidence.validate_record(_json(path, root), root, run_id=state["run_id"],
                                    intent_sha256=state["intent_sha256"])


def _records(state, root):
    result, seen = [], set()
    for check in state["checks"].values():
        if check.get("reusable") and check.get("record"):
            record = _record(check["record"], state, root)
            if record["id"] in seen:
                raise WishError("duplicate execution record ID")
            seen.add(record["id"])
            result.append(record)
    return result


def _store(record, directory, root):
    evidence.validate_record(record, root)
    path = directory / "records" / (record["id"] + "-" + evidence.canonical_digest(record)[:16] + ".json")
    if path.exists() and _json(path, root) != record:
        raise WishError("execution record ID collision")
    evidence.atomic_json(path, record)
    return evidence.artifact(path, root, "execution-record")


def _save(state, directory, root):
    state["updated_at"] = _now()
    evidence.atomic_json(directory / "state.json", state)


def _stage(state, name, status, directory, root, references=(), exit_code=None, failure=None, *, pin_plan=False):
    entry = state["stages"][name]
    entry.update(status=status, records=list(references), exit_code=exit_code, failure=failure)
    checkpoint = dict(entry, schema="lsdk-wish-checkpoint/1", stage=name,
                      run_id=state["run_id"], intent_sha256=state["intent_sha256"], at=_now())
    if pin_plan:
        if name != "planned":
            raise WishError("only a verified planned checkpoint can pin the plan")
        checkpoint["plan_sha256"] = hashlib.sha256(task_plan.canonical_json(state["plan"]).encode("utf-8")).hexdigest()
    path = directory / "checkpoints" / (name + "-" + uuid.uuid4().hex + ".json")
    evidence.atomic_json(path, checkpoint)
    entry["checkpoint"] = evidence.artifact(path, root, "checkpoint")
    _save(state, directory, root)


def _classify(record, root):
    timeout = record["exit_code"] == -1 and record["status"] == "BLOCKED"
    code = record["exit_code"]
    category = "infra" if timeout else "env" if code in (-2, 2) else "test" if code == 1 else "infra"
    for item in record.get("artifacts", []):
        if item.get("role") == "log":
            text = _path(item["path"], root).read_text(encoding="utf-8")
            for original, mapped in (("env_error", "env"), ("test_fail", "test"), ("infra_error", "infra")):
                if re.search(r'"(?:category|failure_category)"\s*:\s*"' + original + '"', text):
                    category = mapped
    return {"category": category, "child_exit_code": code, "timeout": timeout}


def _transient(record, root):
    if record["status"] == "PASS" or record["exit_code"] in (-1, 1):
        return None
    for item in record["artifacts"]:
        if item.get("role") == "log":
            match = TRANSIENT.search(_path(item["path"], root).read_text(encoding="utf-8"))
            if match:
                return "observed transient OS condition: " + match.group(0)
    return None


def _execute(state, name, argv, stage, directory, root, timeout, retries, *, check=None,
             kind="host", acceptance_ids=()):
    fingerprint = evidence.canonical_digest([state["stages"][stage]["input_sha256"], argv])
    entry = state["checks"].setdefault(name, {"stage": stage, "attempts": []})
    matching = [item for item in entry["attempts"] if item["input_sha256"] == fingerprint]
    if entry.get("reusable") and entry.get("record"):
        previous = _record(entry["record"], state, root)
        if previous["status"] == "PASS":
            return previous
        if len(matching) >= retries + 1 or not _transient(previous, root):
            return previous
    while True:
        matching = [item for item in entry["attempts"] if item["input_sha256"] == fingerprint]
        if len(matching) >= 3:
            raise WishError("retry limit reached for " + name)
        attempt = {"input_sha256": fingerprint, "started_at": _now(), "status": "running",
                   "reason": "first attempt" if not matching else "interrupted read-only check"}
        if matching and entry.get("record") and entry.get("reusable"):
            previous = _record(entry["record"], state, root)
            reason = _transient(previous, root)
            if len(matching) >= retries + 1 or not reason:
                return previous
            attempt["reason"] = reason
        entry["attempts"].append(attempt)
        state["stages"][stage]["attempts"].append(dict(attempt, check=name))
        entry["reusable"] = False
        state["stages"][stage]["status"] = "running"
        _save(state, directory, root)
        log = directory / "logs" / (name + "-" + str(len(entry["attempts"])) + ".log")
        command = [sys.executable if argv[0] == "python" else argv[0], *argv[1:]]
        record = evidence.run_check(command, log, run_id=state["run_id"],
                                    intent_sha256=state["intent_sha256"], check=check or name,
                                    kind=kind, root=root, acceptance_ids=acceptance_ids, timeout=timeout)
        evidence.validate_record(record, root, run_id=state["run_id"],
                                 intent_sha256=state["intent_sha256"])
        attempt.update(status=record["status"], exit_code=record["exit_code"], finished_at=_now())
        entry.update(record=_store(record, directory, root), reusable=True)
        if record["status"] != "PASS":
            attempt["failure"] = _classify(record, root)
        state["stages"][stage]["attempts"][-1] = dict(attempt, check=name)
        _save(state, directory, root)
        if record["status"] == "PASS" or len(matching) >= retries or not _transient(record, root):
            return record


def _refresh(state, root, plan=None, target=None, resource=None, *, read_only=False):
    old = state["plan"]
    if (state["stages"]["device_checked"]["status"] == "running" and
            state.get("device_operation", {}).get("effect") != "read_only"):
        state["write_interrupted"] = True
    if read_only:
        reference = state["stages"]["planned"].get("checkpoint")
        if not reference or evidence.digest(_path(reference["path"], root)) != reference["sha256"]:
            raise WishError("read-only status needs a pinned plan checkpoint; explicitly resume to revalidate")
        checkpoint = _json(reference["path"], root)
        if (checkpoint.get("schema") != "lsdk-wish-checkpoint/1" or checkpoint.get("stage") != "planned" or
                checkpoint.get("run_id") != state["run_id"] or
                checkpoint.get("intent_sha256") != state["intent_sha256"] or not checkpoint.get("plan_sha256")):
            raise WishError("plan checkpoint lacks a current identity; explicitly resume to revalidate")
        plan = _plan(old, root, checkpoint["plan_sha256"])
    elif plan is None:
        try:
            plan = _plan(old, root)
        except (task_plan.PlanError, delivery_contract.ContractError, evidence.EvidenceError, WishError):
            plan = task_plan.make_plan(old["source"]["path"], old["request"], root=root)
            _plan(plan, root)
    else:
        _plan(plan, root)
    target = state.get("device_id") if target is None else target
    if target is not None and not re.fullmatch(r"usb-[0-9a-f]{64}", target):
        raise WishError("device ID must be usb- followed by the serial SHA256")
    resource = state.get("resource_request") if resource is None else resource
    inputs = _inputs(plan, root, target, resource)
    for name in STAGES:
        if state["stages"][name]["input_sha256"] != inputs[name]:
            _invalidate(state, name, "input digest changed")
            break
    state.update(plan=plan, intent_sha256=plan["source"]["sha256"],
                 input_sha256=plan["input_sha256"], device_id=target, resource_request=resource)
    for name in STAGES:
        entry = state["stages"][name]
        entry["input_sha256"] = inputs[name]
        if name == "device_checked" and state["write_interrupted"]:
            _invalidate(state, name, "device operation interrupted; only a read-only identity probe is allowed")
        checkpoint = entry.get("checkpoint")
        if checkpoint and entry["status"] == "passed":
            try:
                if evidence.digest(_path(checkpoint["path"], root)) != checkpoint["sha256"]:
                    raise WishError("checkpoint digest mismatch")
            except (OSError, evidence.EvidenceError, WishError):
                _invalidate(state, name, "checkpoint missing or changed")
                break
    for entry in state["checks"].values():
        if entry.get("reusable") and entry.get("record"):
            try:
                _record(entry["record"], state, root)
            except (OSError, evidence.EvidenceError, WishError, ValueError):
                _invalidate(state, entry["stage"], "execution evidence missing, stale or from a different run/intent")
                break
    if state.get("bundle"):
        result = artifact_bundle.verify_bundle(state["bundle"]["path"], root)
        if (not result.get("ok") or not result.get("certified") or
                result.get("run_id") != state["run_id"] or
                result.get("manifest_sha256") != state["bundle"]["manifest_sha256"] or
                (result.get("package") or {}).get("sha256") != state["bundle"]["package_sha256"]):
            _invalidate(state, "built", "bundle is missing, changed or no longer certifies current inputs")
    for reference in state.get("receipt_sources", []):
        if not _path(reference["path"], root, False).is_file() or evidence.digest(_path(reference["path"], root)) != reference["sha256"]:
            _invalidate(state, "device_checked", "source receipt changed or disappeared")
            break
    return state


def _bundle_metadata(path, result, root):
    target = _path(path + "/bundle.json", root)
    if evidence.digest(target) != result["manifest_sha256"]:
        raise WishError("bundle manifest changed during verification")
    manifest = _json(target, root)
    if (not isinstance(manifest, dict) or manifest.get("schema") != artifact_bundle.SCHEMA or
            manifest.get("run_id") != result["run_id"] or not isinstance(manifest.get("files"), dict)):
        raise WishError("unknown bundle schema or run")
    data = {}
    for role in ("inputs", "effective"):
        entry = manifest["files"].get(role)
        if not isinstance(entry, dict) or not isinstance(entry.get("record"), dict):
            raise WishError("bundle metadata mapping is missing: " + role)
        record = entry["record"]
        relative_path = record.get("path")
        _path(relative_path, root, False)
        target = _path(path + "/" + relative_path, root)
        if evidence.digest(target) != record.get("sha256") or target.stat().st_size != record.get("size"):
            raise WishError("bundle metadata hash or size mismatch: " + role)
        data[role] = _json(target, root)
        if not isinstance(data[role], dict):
            raise WishError("bundle metadata must be an object: " + role)
    return data


def _bundle(state, directory, root, path, timeout, retries):
    path = evidence.relative(_path(path.rstrip("/") + "/bundle.json", root), root).rsplit("/", 1)[0]
    result = artifact_bundle.verify_bundle(path, root)
    if not result.get("certified") or not result.get("ok") or result.get("run_id") != state["run_id"]:
        raise WishError("bundle must certify the current run and unchanged build inputs")
    data = _bundle_metadata(path, result, root)
    requirement = data["inputs"].get("requirement") or {}
    if requirement.get("sha256") != state["intent_sha256"] or requirement.get("path") != state["plan"]["source"]["path"]:
        raise WishError("bundle requirement does not match this intent")
    board = state["plan"].get("board") or {}
    expected = {"PROJECT": board.get("project"), "MODEM": board.get("modem"),
                "MODEMPKG": board.get("modem_pkg"), "BUILD_MODE": "demo"}
    expected.update(board.get("build_switches") or {})
    expected.update(state["plan"]["effective_configuration"])
    effective = data["effective"]
    if any(effective.get(key, {}).get("value") != value for key, value in expected.items()):
        raise WishError("bundle effective configuration differs from the plan")
    selected = [item for item in state["plan"]["resources"] if item.get("path") and item.get("sha256")]
    resources = data["inputs"].get("resources", [])
    if any(not any(item.get("path") == resource["path"] and item.get("sha256") == resource["sha256"]
                   for item in resources) for resource in selected):
        raise WishError("bundle does not prove the selected resources")
    binding = {"path": path, "manifest_sha256": result["manifest_sha256"],
               "package_sha256": result["package"]["sha256"],
               "built_at": (result.get("record") or {}).get("finished_at")}
    if state.get("bundle") != binding:
        _invalidate(state, "built", "selected bundle or package changed")
    state["bundle"] = binding
    ids = [item["acceptance_id"] for item in state["plan"]["delivery_contract"]["requirements"]
           if item["check"] == "build"]
    inspection = _execute(state, "bundle-verify", ["python", ".agents/tools/build/artifact_bundle.py", "verify", path],
                          "built", directory, root, timeout, retries, check="artifact-bundle-check")
    if inspection["status"] != "PASS":
        raise WishError("bundle verification command did not pass")
    record = dict(result.get("record") or {})
    evidence.validate_record(record, root, run_id=state["run_id"], intent_sha256=state["intent_sha256"])
    if record["status"] != "PASS" or record["check"] != "build" or record["executor"] != "artifact_bundle.py":
        raise WishError("certified bundle is missing its actual successful build receipt")
    record["acceptance_ids"] = sorted(set(record["acceptance_ids"]) | set(ids))
    reference = _store(record, directory, root)
    state["checks"]["bundle-build"] = {"stage": "built", "reusable": True, "attempts": [], "record": reference}
    _stage(state, "built", "passed", directory, root, [reference], record["exit_code"])
    _stage(state, "bundled", "passed", directory, root, [reference], record["exit_code"])


def _import_receipts(state, paths, directory, root):
    references = {item["path"]: item for item in state.get("receipt_sources", [])}
    ids = {record["id"] for record in _records(state, root)}
    for path in paths:
        document = _json(_path(path, root), root)
        records = document.get("records") if isinstance(document, dict) else None
        if records is None and isinstance(document, dict) and document.get("schema") == evidence.SCHEMA:
            records = [document]
        if not isinstance(records, list) or not records:
            raise WishError("receipt needs a nonempty records array or one execution record")
        for record in records:
            evidence.validate_record(record, root, run_id=state["run_id"], intent_sha256=state["intent_sha256"])
            if evidence.canonical_digest(record) in state["retired_records"]:
                raise WishError("receipt was invalidated; collect fresh evidence with a new execution ID")
            if record["id"] in ids:
                existing = next(item for item in _records(state, root) if item["id"] == record["id"])
                if existing != record:
                    raise WishError("execution record ID collision")
                continue
            if record["status"] == "PASS" and record["kind"] in {"device", "visual", "manual"}:
                bundle = state.get("bundle") or {}
                firmware = record.get("package_sha256") or record.get("observation", {}).get("firmware_sha256")
                if (not state.get("device_id") or record.get("device_id") != state["device_id"] or
                        firmware != bundle.get("package_sha256") or
                        record.get("device_binding") != "flash_verified_this_run"):
                    raise WishError("device receipt does not prove this target and package")
                observed = record.get("observation", {}).get("observed_at", record["started_at"])
                started = datetime.datetime.fromisoformat(observed.replace("Z", "+00:00"))
                built = datetime.datetime.fromisoformat(bundle["built_at"].replace("Z", "+00:00"))
                if started.utcoffset() is None or built.utcoffset() is None or started < built:
                    raise WishError("device observation predates the selected build or has no timezone")
            state["checks"]["import-" + record["id"]] = {
                "stage": "device_checked", "attempts": [], "reusable": True, "imported": True,
                "record_digest": evidence.canonical_digest(record),
                "record": _store(record, directory, root)}
            ids.add(record["id"])
        references[path] = evidence.artifact(path, root, "source-receipt")
    state["receipt_sources"] = list(references.values())
    if not state["write_interrupted"]:
        for name in ("device_checked", "accepted"):
            if state["stages"][name]["status"] == "blocked":
                _stage(state, name, "not_run", directory, root)
    _save(state, directory, root)


def _probe(state, directory, root, timeout):
    spec = state["plan"]["request"].get("identity_spec", "tools/flashtools/flash_cli/specs/identity.json")
    document = _json(spec, root)
    if (not isinstance(document, dict) or not isinstance(document.get("checks", []), list) or
            any(not isinstance(item, dict) for item in document.get("checks", [])) or
            not isinstance(document.get("ready", {}), dict) or
            not isinstance(document.get("setup", []), list)):
        raise WishError("identity probe spec is malformed")
    commands = [item.get("command") for item in document.get("checks", [])]
    if document.get("ready"):
        commands.append(document["ready"].get("command"))
    commands.extend(document.get("setup", []))
    if not commands or any(not isinstance(command, str) or command not in READ_ONLY_AT for command in commands):
        raise WishError("identity probe spec contains a write or unsupported AT command")
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise WishError("identity probe requires pyserial") from exc
    with exclusive(root, "hardware", "vibe"), exclusive(root, "device", state["device_id"]):
        ports = []
        for port in list_ports.comports():
            if "Lierda At Port" in (port.description or "") and port.serial_number:
                identifier = "usb-" + hashlib.sha256(port.serial_number.encode("utf-8")).hexdigest()
                ports.append((identifier, port.device))
        selected = [port for identifier, port in ports if identifier == state.get("device_id")]
        if len(selected) != 1:
            raise WishError("no uniquely identified AT device matches --device-id")
        snapshot = directory / "identity" / (evidence.canonical_digest(document) + ".json")
        evidence.atomic_json(snapshot, document)
        previous_status = state["stages"]["device_checked"]["status"]
        state["device_operation"] = {"effect": "read_only", "status": "running"}
        name = "read-only-identity-" + uuid.uuid4().hex[:12]
        record = _execute(state, name, ["python", "tools/flashtools/flash_cli/at_check.py",
                          "--spec", evidence.relative(snapshot, root), "--port", selected[0]],
                          "device_checked", directory, root, timeout, 0, check="identity-probe", kind="device")
        state["device_operation"]["status"] = "finished"
        status = "blocked" if state["write_interrupted"] or record["status"] != "PASS" else previous_status
        if status == "running":
            status = "not_run"
        _stage(state, "device_checked", status, directory, root,
               failure={"category": "env", "detail": "read-only identity cannot certify the current package",
                        "child_exit_code": record["exit_code"]}
               if status == "blocked" else None)
        return record


def _audit_resources(state, directory, root):
    path = state.get("resource_request")
    if path is None:
        state["resource_report"] = None
        return None
    report = resource_audit.audit(_json(_path(path, root), root), root)
    output = directory / "resources" / (report["request_sha256"] + ".json")
    evidence.atomic_json(output, report)
    state["resource_report"] = evidence.artifact(output, root, "resource-audit")
    _save(state, directory, root)
    return report


def _resources(state, records, root):
    path = state.get("resource_request")
    request = _json(_path(path, root), root) if path else {}
    report = resource_audit.audit(request, root) if path else None
    pending = [item["id"] for item in report["checks"] if item["status"] != "PASS"] if report else ["resource-request"]
    checks = report["checks"] if report else []
    if not any(item["id"].startswith("memory.runtime.") for item in checks):
        pending.append("runtime")
    if not any(item["id"].endswith(".visibility") for item in checks):
        pending.append("page-live")
    runtime = request.get("memory", {}).get("runtime", {}) if report and report["exit_code"] != 2 else {}
    runtime_pass = any(item["id"].startswith("memory.runtime.") and item["status"] == "PASS"
                       for item in checks)
    runtime_bound = (runtime.get("run_id") == state["run_id"] and
                     runtime.get("firmware", {}).get("sha256") ==
                     (state.get("bundle") or {}).get("package_sha256"))
    if runtime_pass and not runtime_bound:
        pending.append("runtime-current-package")
    unresolved, reasons = [], {}
    for identifier in pending:
        satisfied = False
        for record in records:
            if record["kind"] not in {"manual", "visual"} or record["status"] != "PASS":
                continue
            if record.get("resource_request_sha256") != (report["request_sha256"] if report else None):
                continue
            exemptions = record.get("resource_not_applicable", {})
            checked = record.get("resource_check_ids", [])
            if not isinstance(exemptions, dict) or not isinstance(checked, list) or not all(
                    isinstance(value, str) and value for value in checked):
                raise WishError("invalid resource observation declarations")
            reason = exemptions.get(identifier)
            if isinstance(reason, str) and reason.strip():
                reasons[identifier], satisfied = reason.strip(), True
            if (identifier in checked and
                    identifier not in {"runtime", "resource-request"} and
                    not identifier.startswith("memory.runtime.")):
                satisfied = True
        if not satisfied:
            unresolved.append(identifier)
    failed = bool(report and report["counts"].get("FAIL")) or bool(
        runtime_pass and state.get("bundle") and not runtime_bound)
    return {"status": "FAIL" if failed else "NOT RUN" if unresolved else "PASS",
            "pending": sorted(set(unresolved)), "not_applicable": reasons,
            "request_sha256": report["request_sha256"] if report else None,
            "report": state.get("resource_report")}


def _preview_tools():
    from lsdk import png
    sys.path.insert(0, str(ROOT / "tools/flashtools/flash_cli"))
    import logo_show_core
    modules = (logo_show_core, logo_show_core.logo_asset, png)
    identity = {module.__name__: evidence.digest(module.__file__) for module in modules}
    identity["wish.py"] = evidence.digest(__file__)
    identity["pillow"] = getattr(logo_show_core.logo_asset.Image, "__version__", None)
    return logo_show_core, png, identity


def _preview_status(state, root):
    preview = state.get("preview")
    if not preview or preview.get("status") != "ready":
        return preview
    try:
        if any(preview[key] != state[key] for key in ("run_id", "intent_sha256", "input_sha256")):
            raise WishError("preview belongs to different run, intent or inputs")
        if (preview.get("scope") != "asset-only" or preview.get("hardware_verified") is not False or
                preview.get("simulator_verified") is not False):
            raise WishError("preview cannot claim firmware, simulator or hardware verification")
        if preview["tools"] != _preview_tools()[2]:
            raise WishError("preview renderer changed")
        if not preview.get("source") or not preview.get("artifact"):
            raise WishError("preview is missing source or output identity")
        core = _preview_tools()[0]
        if (preview["source"]["path"] in (core.DEFAULT_GIF.as_posix(), core.DEFAULT_FRAME.as_posix()) and
                (preview.get("manifest") or {}).get("path") != ".agents/tools/assets/manifest.json"):
            raise WishError("default preview is missing its pinned asset manifest")
        output = preview["artifact"]
        prefix = "out/wish-" + state["run_id"] + "/preview/asset-" + output["sha256"]
        if output["path"] not in (prefix + ".gif", prefix + ".png"):
            raise WishError("preview output belongs to a different run or payload")
        for key in ("source", "artifact", "manifest"):
            reference = preview.get(key)
            if reference and evidence.artifact(_path(reference["path"], root), root, reference["role"]) != reference:
                raise WishError("preview " + key + " changed or disappeared")
        selected = next(item for item in state["plan"]["resources"] if item["id"] == "selected-asset")
        if (selected["sha256"] != preview["selected_asset_sha256"] or
                selected.get("resource") != preview["source"]["path"]):
            raise WishError("preview no longer matches the selected asset")
        return dict(preview)
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
        return {"status": "stale", "scope": "asset-only", "reason": evidence.scrub(str(exc), root),
                "hardware_verified": False, "simulator_verified": False}


def _prepare_preview(state, directory, root):
    preview = {"status": "blocked", "scope": "asset-only", "hardware_verified": False,
               "simulator_verified": False, "run_id": state["run_id"],
               "intent_sha256": state["intent_sha256"], "input_sha256": state["input_sha256"]}
    state["preview"] = preview
    try:
        if state["plan"]["recipe"]["id"] != "logo":
            raise WishError("asset preview currently supports only the logo recipe")
        core, png, tools = _preview_tools()
        parameters = state["plan"]["request"]["parameters"]
        mode = parameters["mode"]
        default = (core.DEFAULT_GIF if mode == "gif" else core.DEFAULT_FRAME).as_posix()
        source = _path(parameters.get("asset") or default, root)
        reference = evidence.artifact(source, root, "preview-source")
        asset = core.select(root, None if reference["path"] == default else source, mode)
        selected = next(item for item in state["plan"]["resources"] if item["id"] == "selected-asset")
        if selected["sha256"] != asset.tag or reference != evidence.artifact(source, root, "preview-source"):
            raise WishError("selected asset changed during preview")
        if reference["path"] == default:
            manifest = _path(".agents/tools/assets/manifest.json", root)
            preview["manifest"] = evidence.artifact(manifest, root, "asset-manifest")
            document = _json(manifest, root)
            entries = [item for item in document["assets"] if item.get("path") == default]
            if (document.get("schema") != "lsdk-assets/1" or len(entries) != 1 or
                    entries[0].get("sha256") != reference["sha256"] or entries[0].get("bytes") != reference["size"]):
                raise WishError("default asset does not match its registered manifest")
        if asset.kind == "gif":
            image_module = core.logo_asset.Image
            if image_module is None:
                raise WishError("GIF preview requires the existing Pillow decoder; no dependency was installed")
            from PIL import ImageFile
            if ImageFile.LOAD_TRUNCATED_IMAGES:
                raise WishError("GIF preview refuses permissive truncated-image decoding")
            info = core.gif_info(asset.payload)
            if (info["frames"] > PREVIEW_FRAME_LIMIT or
                    info["width"] * info["height"] * info["frames"] > PREVIEW_PIXEL_LIMIT):
                raise WishError("GIF exceeds the bounded preview pixel budget")
            started = time.monotonic()
            with image_module.open(io.BytesIO(asset.payload)) as animation:
                if (animation.format != "GIF" or animation.n_frames != info["frames"] or
                        animation.size != (info["width"], info["height"])):
                    raise WishError("GIF decoder and structural frame counts disagree")
                for frame_index in range(info["frames"]):
                    animation.seek(frame_index)
                    animation.load()
                    if time.monotonic() - started > PREVIEW_SECONDS:
                        raise WishError("GIF exceeded the preview decode time budget")
            payload, suffix = asset.payload, ".gif"
            validation = "Pillow decoded every frame; original animation bytes preserved"
        else:
            core.check_frame_size(asset.payload, "selected preview frame")
            pixels = bytearray()
            for offset in range(0, len(asset.payload), 2):
                word = int.from_bytes(asset.payload[offset:offset + 2], "little")
                red, green, blue = (word >> 11) & 31, (word >> 5) & 63, word & 31
                pixels.extend(((red << 3) | (red >> 2), (green << 2) | (green >> 4),
                               (blue << 3) | (blue >> 2)))
            payload, suffix = png.encode_png(360, 360, bytes(pixels)), ".png"
            validation = "selected RGB565 frame expanded to RGB888; asset preview only"
        target = _path("out/wish-" + state["run_id"] + "/preview/asset-" +
                       hashlib.sha256(payload).hexdigest() + suffix, root, False)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
        temporary.write_bytes(payload)
        os.replace(temporary, target)
        preview.update(status="ready", source=reference, selected_asset_sha256=asset.tag,
                       artifact=evidence.artifact(target, root, "asset-preview"), tools=tools,
                       validation=validation, created_at=_now(), **asset.info)
        if _preview_status(state, root)["status"] != "ready":
            raise WishError("preview inputs changed during generation")
    except (OSError, ValueError, KeyError, TypeError, StopIteration, ImportError, EOFError) as exc:
        preview.pop("artifact", None)
        preview.update(status="blocked", reason=evidence.scrub(str(exc), root))


def _summary(state, root):
    records = _records(state, root)
    coverage = delivery_contract.evaluate(state["plan"]["delivery_contract"], records, state["run_id"], root=root)
    resources = _resources(state, records, root)
    if state["stages"]["accepted"]["status"] == "passed" and (
            not coverage["complete"] or resources["status"] != "PASS" or state["write_interrupted"] or
            any(state["stages"][name]["status"] != "passed" for name in STAGES[:-1])):
        _invalidate(state, "accepted", "current acceptance or resource coverage is incomplete")
    completed = [name for name in STAGES if state["stages"][name]["status"] == "passed"]
    pending = [name for name in STAGES if name not in completed]
    complete = coverage["complete"] and resources["status"] == "PASS" and not pending and not state["write_interrupted"]
    failed = any(item["status"] == "failed" for item in state["stages"].values())
    blocked = any(item["status"] == "blocked" for item in state["stages"].values()) or coverage["exit_code"] == 2
    references = {kind: ["out/wish-" + state["run_id"] + "/receipt.json#" + item["id"]
                         for item in records if item["kind"] == kind and item["status"] == "PASS" and
                         (kind != "host" or item["check"] == "host") and
                         (kind != "build" or item["check"] == "build" and item["executor"] == "artifact_bundle.py") and
                         (kind != "device" or item["check"] in {"at", "boot"} and
                          item.get("device_binding") == "flash_verified_this_run")]
                  for kind in ("build", "host", "device", "manual", "visual")}
    summary = {"schema": RECEIPT_SCHEMA, "run_id": state["run_id"],
            "intent_sha256": state["intent_sha256"], "input_sha256": state["input_sha256"],
            "receipt_path": "out/wish-" + state["run_id"] + "/receipt.json",
            "complete": complete, "stage": completed[-1] if completed else None,
            "status": "accepted" if complete else "blocked" if blocked else "failed" if failed else "not_run",
            "exit_code": 0 if complete else 2 if blocked else 1,
            "completed": completed, "pending": pending, "coverage": coverage, "records": records,
            "resources": resources,
            "ledger": {"run": state["run_id"], "intent": state["intent_sha256"], "references": references},
            "device_id": state.get("device_id"), "bundle": state.get("bundle"),
            "write_interrupted": state["write_interrupted"], "stages": state["stages"],
            "next_action": "delivery accepted" if complete else
            "read-only identity inspection; device writes remain blocked" if state["write_interrupted"] else
            "provide current-run certified build, target-bound device receipts and missing acceptance evidence"}
    if state.get("preview") is not None:
        summary["preview"] = _preview_status(state, root)
    return summary


def _publish(state, summary, directory, root):
    evidence.atomic_json(directory / "receipt.json", summary)
    refs = summary["ledger"]["references"]
    health = {"Build": "PASS" if refs["build"] and state["stages"]["built"]["status"] == "passed" else "NOT RUN",
              "Host tests": "PASS" if refs["host"] else "NOT RUN",
              "Device tests": "PASS" if refs["device"] and state["stages"]["device_checked"]["status"] == "passed" else "NOT RUN"}
    labels = dict(zip(STAGES, ("需求整理", "本地预检", "固件构建", "固件归档", "设备验证", "逐项验收")))
    completed = [labels[name] + "已完成" for name in summary["completed"]]
    preview = summary.get("preview")
    if preview and preview["status"] == "ready":
        completed.append("本轮素材预览已生成（非固件验证）")
    gaps = [labels[name] + "待完成" for name in summary["pending"]]
    if summary["resources"]["status"] != "PASS":
        gaps.append("资源与运行情况待验")
    if summary["write_interrupted"]:
        actions = ["确认设备的只读检查结果，先核对恢复条件。"]
        gaps.append("设备写入曾中断，尚不能继续")
    elif summary["complete"]:
        actions = ["打开交付记录，查看逐项验收结果。"]
    elif state["stages"]["prechecked"]["status"] in {"failed", "blocked"}:
        actions = ["把检查结果交给开发者，先解决本地预检问题。"]
    elif state["stages"]["bundled"]["status"] != "passed":
        actions = ["确认需求与素材，等待固件构建和归档结果。"]
    else:
        actions = ["按需求卡约定的操作，确认设备上的显示和交互。",
                   "把本次观察结果交给开发者，补齐待验项目。"]
    if summary["pending"]:
        gaps.append("本次交付尚未完成")
    risk = "；".join(gaps) or "无未验证项。"
    text = "# 状态卡：本次交付进展\n\n## 这次做完了什么\n\n"
    text += "；".join(completed) or "需求尚未整理完成"
    text += "\n\n## \u8bc1\u636e\u5728\u54ea\n\n- Run: " + state["run_id"]
    text += "\n- Intent: " + state["intent_sha256"] + "\n"
    text += "- 文件：" + summary["receipt_path"] + "\n"
    if preview and preview["status"] == "ready":
        text += "- 素材预览：" + preview["artifact"]["path"] + "\n"
        text += "- 范围：仅素材效果，未运行固件、模拟器或设备；不计入交付验收。\n"
    elif preview:
        text += "- 素材预览：" + preview["status"] + "（" + preview.get("reason", "未生成") + "）\n"
    for references in refs.values():
        for reference in references:
            text += "- \u6267\u884c\uff1a" + reference + "\n"
    text += "\n## \u4e0b\u4e00\u6b65\u8981\u4f60\u505a\u4ec0\u4e48\n\n"
    text += "\n".join(str(index) + ". " + action for index, action in enumerate(actions, 1))
    text += "\n\n## \u98ce\u9669\u4e0e\u672a\u9a8c\u8bc1\n\n"
    text += risk
    text += "\n\n## \u56db\u884c\u4f53\u68c0\n\n"
    text += "\n".join("- " + name + ": " + status for name, status in health.items())
    text += "\n- Unverified: " + risk + "\n"
    target = directory / "status.md"
    temporary = target.with_name("status-" + uuid.uuid4().hex + ".tmp")
    temporary.write_text(evidence.scrub(text, root), encoding="utf-8")
    os.replace(temporary, target)


def _finish(state, directory, root):
    _plan(state["plan"], root)
    current = _inputs(state["plan"], root, state.get("device_id"), state.get("resource_request"))
    for name in STAGES:
        if state["stages"][name]["input_sha256"] != current[name]:
            _invalidate(state, name, "inputs changed during this invocation; resume after stabilizing inputs")
            _stage(state, name, "blocked", directory, root,
                   failure={"category": "env", "detail": "input changed during execution"})
            break
    records = _records(state, root)
    coverage = delivery_contract.evaluate(state["plan"]["delivery_contract"], records, state["run_id"], root=root)
    required = [item for item in coverage["requirements"] if item["kind"] in {"device", "visual", "manual"}]
    device_ok = bool(required) and all(item["status"] == "PASS" for item in required)
    binding_ok = any(record["kind"] == "device" and record["executor"] == "vibe.py" and
                     record["status"] == "PASS" and record.get("device_binding") == "flash_verified_this_run"
                     for record in records)
    upstream = all(state["stages"][name]["status"] == "passed" for name in STAGES[:4])
    if device_ok and binding_ok and upstream and not state["write_interrupted"] and state["stages"]["device_checked"]["status"] != "blocked":
        _stage(state, "device_checked", "passed", directory, root)
    elif state["stages"]["device_checked"]["status"] == "passed":
        _stage(state, "device_checked", "not_run", directory, root)
    prerequisites = all(state["stages"][name]["status"] == "passed" for name in STAGES[:-1])
    resources = _resources(state, records, root)
    if (coverage["complete"] and prerequisites and not state["write_interrupted"] and
            resources["status"] == "PASS" and state["stages"]["accepted"]["status"] != "blocked"):
        _stage(state, "accepted", "passed", directory, root)
    elif state["stages"]["accepted"]["status"] == "passed":
        _stage(state, "accepted", "not_run", directory, root)
    if state["write_interrupted"]:
        _stage(state, "device_checked", "blocked", directory, root,
               failure={"category": "infra", "detail": "interrupted device write cannot be replayed"})
    summary = _summary(state, root)
    _publish(state, summary, directory, root)
    return summary


def _load(root, run_id):
    directory = _run_dir(root, run_id)
    state = _json(directory / "state.json", root)
    if state.get("schema") != SCHEMA or state.get("run_id") != run_id:
        raise WishError("unknown checkpoint schema or run identity")
    if set(state.get("stages", {})) != set(STAGES):
        raise WishError("checkpoint is missing a stage")
    return state, directory


def _reject(state, directory, root, detail, category, *, read_only=False):
    if (state["stages"]["device_checked"]["status"] == "running" and
            state.get("device_operation", {}).get("effect") != "read_only"):
        state["write_interrupted"] = True
    if read_only:
        _invalidate(state, "planned", detail)
        state["stages"]["planned"].update(status="blocked", failure={"category": category, "detail": detail})
        if state["write_interrupted"]:
            state["stages"]["device_checked"].update(status="blocked", failure={
                "category": "infra", "detail": "interrupted device write cannot be replayed"})
        if state.get("preview"):
            state["preview"] = {"status": "stale", "scope": "asset-only", "reason": detail,
                                "hardware_verified": False, "simulator_verified": False}
        _save(state, directory, root)
        summary = {"schema": RECEIPT_SCHEMA, "run_id": state["run_id"],
                   "intent_sha256": state["intent_sha256"], "input_sha256": state["input_sha256"],
                   "receipt_path": "out/wish-" + state["run_id"] + "/receipt.json",
                   "complete": False, "stage": None, "status": "blocked", "exit_code": 2,
                   "completed": [], "pending": list(STAGES), "coverage": {"complete": False, "exit_code": 2,
                   "requirements": []}, "records": [], "resources": {"status": "NOT RUN"},
                   "ledger": {"run": state["run_id"], "intent": state["intent_sha256"],
                              "references": {kind: [] for kind in ("build", "host", "device", "manual", "visual")}},
                   "device_id": state.get("device_id"), "bundle": None,
                   "write_interrupted": state["write_interrupted"], "stages": state["stages"], "next_action": detail}
        if state.get("preview"):
            summary["preview"] = state["preview"]
        _publish(state, summary, directory, root)
        return summary
    current = next((name for name in STAGES if state["stages"][name]["status"] != "passed"), "accepted")
    _invalidate(state, current, detail)
    _stage(state, current, "blocked", directory, root,
           failure={"category": category, "detail": detail})
    try:
        return _finish(state, directory, root)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        summary = {"schema": RECEIPT_SCHEMA, "run_id": state["run_id"],
                   "intent_sha256": state.get("intent_sha256"), "input_sha256": state.get("input_sha256"),
                   "complete": False, "status": "blocked", "exit_code": 2, "records": [],
                   "completed": [], "pending": list(STAGES), "next_action": detail}
        evidence.atomic_json(directory / "receipt.json", summary)
        return summary


def _latest_run(root):
    """The newest run that has published a state file, or None."""
    try:
        candidates = [item for item in (root / "out").iterdir()
                      if item.is_dir() and item.name.startswith("wish-") and
                      evidence.TOKEN.fullmatch(item.name[len("wish-"):]) and
                      (item / "state.json").is_file()]
    except OSError:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item.stat().st_mtime, item.name)).name[len("wish-"):]


def _handoff(summary, run_id=None):
    """At most 20 lines a new session reads instead of the whole receipt."""
    if summary is None:
        return ["run: none",
                "next: python .agents/tools/product/wish.py plan --plan out/task-plans/<name>.json --run-id <name>"]
    run_id = run_id or summary.get("run_id")
    stages = summary.get("stages") or {}
    done = [name for name in STAGES if (stages.get(name) or {}).get("status") == "passed"]
    pending = [name for name in STAGES if name not in done]
    label = "complete" if summary.get("complete") else "partial" if done else "not-run"
    lines = ["run: " + str(run_id) + "   status: " + label]
    if done:
        lines.append("done: " + ", ".join(done))
    if pending:
        reasons = []
        for name in pending:
            detail = ((stages.get(name) or {}).get("failure") or {}).get("detail")
            if isinstance(detail, str) and detail.strip():
                reasons.append(name + ": " + detail.strip())
        line = "not done: " + ", ".join(pending)
        if reasons:
            line += " (" + "; ".join(reasons[:2]) + ")"
        lines.append(line)
    paths = []
    for record in summary.get("records") or []:
        for item in record.get("artifacts") or []:
            path = item.get("path")
            if isinstance(path, str) and path and path not in paths:
                paths.append(path)
    if paths:
        lines.append("evidence: " + ", ".join(paths[:3]))
    if not summary.get("complete") and run_id:
        lines.append("next: python .agents/tools/product/wish.py resume --run-id " + str(run_id))
    return lines[:20]


def main(argv=None, *, root=ROOT):
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["status"] and "--handoff" in arguments and not any(
            item == "--run-id" or item.startswith("--run-id=") for item in arguments):
        latest = _latest_run(Path(root).resolve())
        if latest is None:
            print("\n".join(_handoff(None)))
            return 0
        arguments.extend(["--run-id", latest])
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run", "status", "resume", "preview"):
        command = commands.add_parser(name)
        command.add_argument("--run-id", required=name in {"status", "resume"})
        if name == "status":
            command.add_argument("--handoff", action="store_true", help=argparse.SUPPRESS)
        if name != "status":
            command.add_argument("--plan")
            command.add_argument("--card")
            command.add_argument("--request")
        if name in {"run", "resume"}:
            command.add_argument("--artifact-bundle")
            command.add_argument("--resource-request")
            command.add_argument("--receipt", action="append", default=[])
            command.add_argument("--device-id")
            command.add_argument("--probe-device", action="store_true")
            command.add_argument("--timeout", type=float, default=120)
            command.add_argument("--retries", type=int, choices=(0, 1, 2), default=0)
    args = parser.parse_args(arguments)
    root = Path(root).resolve()
    run_id = args.run_id or datetime.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    try:
        directory = _run_dir(root, run_id)
        with exclusive(root, "run", run_id):
            if args.command in {"status", "resume"} or (args.command == "preview" and (directory / "state.json").exists()):
                state, directory = _load(root, run_id)
            plan = None
            if args.command != "status":
                if args.plan and (args.card or args.request):
                    raise WishError("choose --plan or --card with --request")
                if args.plan:
                    plan = _plan(_json(_path(args.plan, root), root), root)
                elif args.card or args.request:
                    if not args.card or not args.request:
                        raise WishError("--card and --request must be supplied together")
                    plan = _plan(task_plan.make_plan(args.card, _json(_path(args.request, root), root), root=root), root)
            if args.command in {"plan", "run"} or (args.command == "preview" and "state" not in locals()):
                if plan is None:
                    raise WishError("provide --plan or --card with --request")
                if (directory / "state.json").exists():
                    raise WishError("run already exists; use resume")
                state = _new_state(plan, run_id, root, getattr(args, "device_id", None),
                                   getattr(args, "resource_request", None))
                _stage(state, "planned", "passed" if plan["status"] == "ready" else "blocked", directory, root, pin_plan=True)
            else:
                state = _refresh(state, root, plan, getattr(args, "device_id", None),
                                 getattr(args, "resource_request", None), read_only=args.command == "status")
                if args.command == "status":
                    summary = _summary(state, root)
                    _save(state, directory, root)
                    _publish(state, summary, directory, root)
                    if args.handoff:
                        print("\n".join(_handoff(summary, run_id)))
                        return summary["exit_code"]
                    print(json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2))
                    return summary["exit_code"]
            if args.command == "preview":
                _stage(state, "planned", "passed" if state["plan"]["status"] == "ready" else "blocked", directory, root, pin_plan=True)
                _prepare_preview(state, directory, root)
                _save(state, directory, root)
                summary = _finish(state, directory, root)
                print(json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2))
                return 0 if summary["preview"]["status"] == "ready" else 2
            if args.command == "plan":
                summary = _finish(state, directory, root)
                print(json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2))
                return 2 if plan["status"] == "blocked" else 0
            if not 0 < args.timeout <= 3600:
                raise WishError("timeout must be greater than zero and at most 3600 seconds")
            if state["plan"]["status"] != "ready":
                _stage(state, "planned", "blocked", directory, root,
                       failure={"category": "env", "detail": "task plan is blocked"}, pin_plan=True)
            else:
                _stage(state, "planned", "passed", directory, root, pin_plan=True)
                report = _audit_resources(state, directory, root)
                if report and report["exit_code"] in (1, 2):
                    _stage(state, "prechecked", "failed" if report["exit_code"] == 1 else "blocked",
                           directory, root, exit_code=report["exit_code"],
                           failure={"category": "test" if report["exit_code"] == 1 else "env", "detail": "resource audit failed"})
                    summary = _finish(state, directory, root)
                    print(json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2))
                    return summary["exit_code"]
                references = []
                for name, command in _host_commands(state["plan"], root).items():
                    record = _execute(state, "precheck-" + name, command, "prechecked", directory,
                                      root, args.timeout, args.retries)
                    references.append(state["checks"]["precheck-" + name]["record"])
                    if record["status"] != "PASS":
                        failure = _classify(record, root)
                        _stage(state, "prechecked", "blocked" if record["status"] == "BLOCKED" or failure["category"] == "env" else "failed",
                               directory, root, references, record["exit_code"], failure)
                        break
                else:
                    _stage(state, "prechecked", "passed", directory, root, references, 0)
                    _plan(state["plan"], root)
                    bundle = args.artifact_bundle or (state.get("bundle") or {}).get("path")
                    if bundle:
                        _bundle(state, directory, root, bundle, args.timeout, args.retries)
                    sources = args.receipt or [item["path"] for item in state.get("receipt_sources", [])]
                    if sources:
                        _import_receipts(state, sources, directory, root)
                    if args.probe_device:
                        _probe(state, directory, root, args.timeout)
            summary = _finish(state, directory, root)
            print(json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2))
            return summary["exit_code"]
    except (WishError, evidence.EvidenceError, delivery_contract.ContractError, task_plan.PlanError,
            OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        detail = evidence.scrub(str(exc), root)
        try:
            if "state" in locals():
                inputs = (WishError, OSError, evidence.EvidenceError, task_plan.PlanError,
                          delivery_contract.ContractError, json.JSONDecodeError)
                with exclusive(root, "run", run_id):
                    if (directory / "state.json").is_file():
                        state, directory = _load(root, run_id)
                    summary = _reject(state, directory, root, detail,
                                      "env" if isinstance(exc, inputs) else "infra", read_only=args.command == "status")
                    print(json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            pass
        print("BLOCKED: " + detail, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
