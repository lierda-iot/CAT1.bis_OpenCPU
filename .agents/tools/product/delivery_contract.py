"""Fail-closed acceptance coverage for validated six-question intent cards."""
import argparse
import copy
import datetime
import json
from pathlib import Path
import re
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence
import intent_card
import railspec

ROOT = evidence.ROOT
SCHEMA = "lsdk-delivery-contract/1"
CHECK_KINDS = {"boot": {"device"}, "at": {"device"},
               "golden": {"visual", "sim"}, "manual": {"manual"},
               "build": {"build"}, "host": {"host", "sim"}, "sim": {"sim"}}
STATUS_PRIORITY = ("BLOCKED", "FAIL", "UNKNOWN", "NOT RUN", "NOT APPLICABLE", "PASS")


class ContractError(ValueError):
    pass


def normalize_intent(path, root=ROOT):
    try:
        target = evidence.inside(path, root)
        report = intent_card.check(target)
        if not report["ok"]:
            raise ContractError("intent card validation failed")
        sections = railspec.split_sections(railspec.read_text(target), intent_card.KEYS)
        answers = intent_card.acceptance_sentences(sections["Q6"])
        if not answers or any(not railspec.observable(text) or railspec.vague_only(text)
                              for text in answers):
            raise ContractError("every acceptance sentence needs an observable outcome")
        return {"source": {"path": evidence.relative(target, root),
                           "sha256": evidence.digest(target)},
                "questions": {key: sections[key] for key in intent_card.QUESTION_NAMES},
                "out_of_scope": sections["NOT"],
                "acceptance": [{"id": "AC-%03d" % (index + 1), "text": text}
                               for index, text in enumerate(answers)]}
    except (OSError, railspec.RailError, evidence.EvidenceError) as exc:
        raise ContractError(str(exc)) from exc


def make_contract(intent, requirements=None):
    if requirements is None:
        requirements = [{"id": "accept-" + item["id"], "acceptance_id": item["id"],
                         "required": True, "kind": "manual", "check": "manual",
                         "applicability": "core user acceptance; observation required"}
                        for item in intent["acceptance"]]
    return {"schema": SCHEMA, "intent": copy.deepcopy(intent["source"]),
            "requirements": copy.deepcopy(requirements)}


def validate_contract(contract, root=ROOT):
    if not isinstance(contract, dict) or contract.get("schema") != SCHEMA:
        raise ContractError("unknown delivery contract schema")
    source = contract.get("intent", {})
    if not isinstance(source, dict) or not source.get("path"):
        raise ContractError("delivery contract needs an intent source")
    intent = normalize_intent(source["path"], root)
    if source != intent["source"]:
        raise ContractError("intent changed after the contract was derived")
    required = contract.get("requirements")
    if not isinstance(required, list) or not required:
        raise ContractError("required set cannot be missing or empty")
    known = {item["id"] for item in intent["acceptance"]}
    seen, mapped, product_mapped = set(), set(), set()
    for item in required:
        if not isinstance(item, dict) or not evidence.TOKEN.fullmatch(str(item.get("id", ""))):
            raise ContractError("invalid requirement id")
        if item["id"] in seen:
            raise ContractError("duplicate requirement id")
        seen.add(item["id"])
        if item.get("required") is not True:
            raise ContractError("core acceptance cannot be made optional")
        if item.get("acceptance_id") not in known:
            raise ContractError("requirement has no matching acceptance sentence")
        mapped.add(item["acceptance_id"])
        if not isinstance(item.get("check"), str) or not isinstance(item.get("kind"), str):
            raise ContractError("check and evidence kind must be strings")
        if item["kind"] not in CHECK_KINDS.get(item["check"], set()):
            raise ContractError("unsupported check or evidence kind")
        if item["kind"] in {"manual", "device", "visual"}:
            product_mapped.add(item["acceptance_id"])
        if not isinstance(item.get("applicability"), str) or not item["applicability"].strip():
            raise ContractError("each requirement needs an applicability reason")
    if mapped != known:
        raise ContractError("acceptance sentences are missing from the required set")
    if product_mapped != known:
        raise ContractError("each product acceptance needs device, visual or manual evidence")
    return contract


def load_contract(path, root=ROOT):
    try:
        document = json.loads(evidence.inside(path, root).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ContractError("cannot read delivery contract") from exc
    return validate_contract(document, root)


def requirements_for(contract, check, requested=()):
    items = list(contract["requirements"])
    for name in requested:
        items.append({"id": "requested-" + name, "acceptance_id": "request-" + name,
                      "required": True, "kind": "visual" if name == "golden" else "device",
                      "check": name, "applicability": "explicit CLI request"})
    return [item for item in items if item["check"] == check]


def evaluate(contract, records, run_id, root=ROOT, requested=()):
    validate_contract(contract, root)
    if set(STATUS_PRIORITY) != evidence.STATUSES:
        raise ContractError("execution statuses need an explicit aggregation policy")
    required = list(contract["requirements"])
    for name in requested:
        required.extend(requirements_for({"requirements": []}, name, (name,)))
    checked, ids = [], set()
    try:
        for record in records:
            evidence.validate_record(record, root, run_id=run_id,
                                     intent_sha256=contract["intent"]["sha256"])
            if record["id"] in ids:
                raise evidence.EvidenceError("duplicate execution record id")
            ids.add(record["id"])
            checked.append(record)
    except evidence.EvidenceError as exc:
        raise ContractError(str(exc)) from exc
    firmware_ids = set()
    device_ids = set()
    for record in checked:
        if record["status"] != "PASS" or record["kind"] not in {"manual", "device", "visual"}:
            continue
        firmware = (record.get("observation", {}).get("firmware_sha256") if record["kind"] == "manual"
                    else record.get("package_sha256"))
        if firmware:
            firmware_ids.add(firmware)
        if record.get("device_id"):
            device_ids.add(record["device_id"])
    if len(firmware_ids) > 1 or len(device_ids) > 1:
        raise ContractError("product evidence must describe one firmware and device")
    results = []
    def record_matches(item, record):
        if record["check"] != item["check"]:
            return False
        if record["kind"] == item["kind"]:
            return True
        # A golden/visual requirement may be backed by a simulator frame; a
        # device requirement never can (sim runs on the host, without a board).
        return (item["kind"] == "visual" and record["kind"] == "sim"
                and item["check"] == "golden")

    for item in required:
        matches = [record for record in checked
                   if record_matches(item, record)
                   and item["acceptance_id"] in record["acceptance_ids"]]
        status, detail = "NOT RUN", "no matching execution record"
        if matches:
            statuses = {record["status"] for record in matches}
            status = next(value for value in STATUS_PRIORITY if value in statuses)
            detail = "matching execution evidence"
            if status == "PASS" and item["kind"] in {"device", "visual"}:
                if any(record["kind"] != "sim" and
                       (record.get("device_binding") != "flash_verified_this_run"
                        or not evidence.SHA256.fullmatch(str(record.get("package_sha256", "")))
                        or not isinstance(record.get("device_id"), str)
                        or not re.fullmatch(r"usb-[0-9a-f]{64}", record["device_id"]))
                       for record in matches):
                    status, detail = "BLOCKED", "device firmware identity is unverified"
        results.append(dict(item, status=status, detail=detail,
                            records=[record["id"] for record in matches]))
    gaps = [item["id"] for item in results if item["status"] != "PASS"]
    blocked = any(item["status"] in {"BLOCKED", "NOT APPLICABLE"} for item in results)
    return {"schema": "lsdk-delivery-coverage/1", "run_id": run_id,
            "complete": not gaps, "exit_code": 2 if blocked else 1 if gaps else 0,
            "requirements": results, "gaps": gaps,
            "next_action": "delivery accepted" if not gaps else "collect the missing requirement evidence"}


def observe(contract, observation, device_receipt, root=ROOT):
    """Record an explicitly supplied human observation against a live-run receipt."""
    validate_contract(contract, root)
    if not isinstance(observation, dict) or observation.get("schema") != "lsdk-manual-observation/1":
        raise ContractError("unknown manual observation schema")
    run_id = observation.get("run_id")
    if not isinstance(run_id, str) or not evidence.TOKEN.fullmatch(run_id):
        raise ContractError("manual observation needs a valid run id")
    known = {item["acceptance_id"] for item in contract["requirements"]}
    selected = observation.get("acceptance_ids")
    if not isinstance(selected, list) or not selected or any(not isinstance(item, str) for item in selected):
        raise ContractError("manual observation needs explicit acceptance ids")
    if len(set(selected)) != len(selected) or not set(selected) <= known:
        raise ContractError("unknown or duplicate observed acceptance ids")
    variant_id = observation.get("variant_id")
    if variant_id is not None and (not isinstance(variant_id, str) or
                                   not evidence.TOKEN.fullmatch(variant_id)):
        raise ContractError("manual observation variant_id is invalid")
    if observation.get("status") not in {"PASS", "FAIL"}:
        raise ContractError("manual observation status must be PASS or FAIL")
    records = device_receipt.get("records", []) if isinstance(device_receipt, dict) else []
    try:
        for record in records:
            evidence.validate_record(record, root, run_id, contract["intent"]["sha256"])
        flashes = [record for record in records if record["check"] == "flash" and record["status"] == "PASS"
                   and record.get("device_binding") == "flash_verified_this_run"
                   and record.get("device_id") and record.get("package_sha256")]
        if len(flashes) != 1:
            raise ContractError("observation requires one verified flash receipt for this run")
        flash = flashes[0]
        if observation.get("device_id") != flash["device_id"] or observation.get("firmware_sha256") != flash["package_sha256"]:
            raise ContractError("observation does not describe the verified device and firmware")
        when = datetime.datetime.fromisoformat(observation["observed_at"])
        if when < datetime.datetime.fromisoformat(flash["finished_at"]):
            raise ContractError("observation predates the verified device installation")
        paths = observation.get("files")
        if not isinstance(paths, list) or not paths or any(not isinstance(path, str) for path in paths):
            raise ContractError("manual observation needs evidence files")
        document = {"schema": evidence.SCHEMA, "id": "manual-" + uuid.uuid4().hex[:12],
                    "executor": "delivery_contract.py", "run_id": run_id, "kind": "manual", "check": "manual",
                    "intent_sha256": contract["intent"]["sha256"], "acceptance_ids": selected,
                    "status": observation["status"], "exit_code": None, "argv": [],
                    "started_at": observation["observed_at"],
                    "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "device_id": flash["device_id"], "device_binding": "flash_verified_this_run",
                    "package_sha256": flash["package_sha256"],
                    "observation": {key: observation.get(key) for key in
                                    ("action", "method", "observed_at", "firmware_sha256")},
                    "artifacts": [evidence.artifact(path, root, "human-observation") for path in paths]}
        if variant_id is not None:
            document["variant_id"] = variant_id
        if "resource_request_sha256" in observation and not evidence.SHA256.fullmatch(str(observation["resource_request_sha256"])):
            raise ContractError("invalid resource request digest")
        for key in ("resource_check_ids", "resource_not_applicable", "resource_request_sha256"):
            if key in observation:
                document[key] = copy.deepcopy(observation[key])
        return evidence.validate_record(document, root)
    except (evidence.EvidenceError, KeyError, TypeError, ValueError) as exc:
        raise ContractError(str(exc)) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate or derive delivery coverage")
    parser.add_argument("--intent")
    parser.add_argument("--contract")
    parser.add_argument("--out")
    parser.add_argument("--observation")
    parser.add_argument("--device-receipt")
    args = parser.parse_args(argv)
    try:
        document = (load_contract(args.contract) if args.contract else
                    make_contract(normalize_intent(args.intent)))
        validate_contract(document)
        if args.observation:
            if not args.device_receipt:
                raise ContractError("manual observation needs --device-receipt")
            observation = json.loads(evidence.inside(args.observation).read_text(encoding="utf-8"))
            receipt = json.loads(evidence.inside(args.device_receipt).read_text(encoding="utf-8"))
            document = observe(document, observation, receipt)
        if args.out:
            evidence.atomic_json(evidence.inside(args.out, must_exist=False), document)
        else:
            print(json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2))
    except (ContractError, evidence.EvidenceError, OSError, TypeError) as exc:
        print("BLOCKED: " + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
