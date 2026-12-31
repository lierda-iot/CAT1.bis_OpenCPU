"""Portable execution receipts shared by product delivery tools."""
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = "lsdk-execution-record/1"
# "sim" is not a flavour of "host": the simulator runs the same firmware sources, so a
# green simulator frame is evidence about the product, not about a test double. It is
# still a different kind, because it must never be able to say "the device works".
KINDS = {"build", "host", "device", "visual", "manual", "sim"}
EXECUTORS = {"wish.py", "vibe.py", "artifact_bundle.py", "delivery_contract.py",
             "run.py", "demo_scene.py", "snapshot.py", "judge.py"}
STATUSES = {"PASS", "FAIL", "NOT RUN", "BLOCKED", "NOT APPLICABLE",
            # "ran, but the conclusion cannot be read" is not "did not run": they cost
            # different things and one of them is nobody's fault yet.
            "UNKNOWN"}
TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


class EvidenceError(ValueError):
    pass


def digest(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def inside(path, root=ROOT, must_exist=True):
    root = Path(root).resolve()
    value = Path(path)
    if not value.is_absolute():
        value = root / value
    value = value.resolve()
    try:
        value.relative_to(root)
    except ValueError as exc:
        raise EvidenceError("path must stay inside the repository") from exc
    if must_exist and not value.is_file():
        raise EvidenceError("evidence file is missing")
    return value


def relative(path, root=ROOT):
    return inside(path, root, False).relative_to(Path(root).resolve()).as_posix()


def artifact(path, root=ROOT, role="log"):
    value = inside(path, root)
    return {"path": relative(value, root), "sha256": digest(value),
            "size": value.stat().st_size, "role": role}


def scrub(text, root=ROOT):
    text = str(text).replace(str(Path(root).resolve()), ".")
    text = text.replace(str(Path(root).resolve()).replace("\\", "/"), ".")
    text = re.sub(r"[A-Za-z]:[\\/][^\s\"'<>]*", "<local-path>", text)
    text = re.sub(r"\\\\[^\s]+", "<local-path>", text)
    text = re.sub(r"(?<!\S)/(?:[^\s/]+/)+[^\s]*", "<local-path>", text)
    return re.sub(r"\bCOM\d+\b", "COMx", text, flags=re.IGNORECASE)


def atomic_json(path, document):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(document, ensure_ascii=False, sort_keys=True,
                                        indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def validate_record(record, root=ROOT, run_id=None, intent_sha256=None):
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        raise EvidenceError("unknown execution record schema")
    for field in ("id", "run_id"):
        if not isinstance(record.get(field), str) or not TOKEN.fullmatch(record[field]):
            raise EvidenceError("invalid execution record " + field)
    if record.get("executor") not in EXECUTORS or record.get("kind") not in KINDS:
        raise EvidenceError("unknown execution record producer or kind")
    if run_id is not None and record["run_id"] != run_id:
        raise EvidenceError("execution record belongs to another run")
    if not SHA256.fullmatch(str(record.get("intent_sha256", ""))):
        raise EvidenceError("execution record has no intent digest")
    if intent_sha256 is not None and record["intent_sha256"] != intent_sha256:
        raise EvidenceError("execution record belongs to another intent")
    if not isinstance(record.get("check"), str) or not record["check"]:
        raise EvidenceError("execution record has no check")
    if not isinstance(record.get("acceptance_ids"), list) or not all(
            isinstance(value, str) and value for value in record["acceptance_ids"]):
        raise EvidenceError("invalid acceptance references")
    if "variant_id" in record and (not isinstance(record["variant_id"], str) or
                                    not TOKEN.fullmatch(record["variant_id"])):
        raise EvidenceError("invalid variant reference")
    status = record.get("status")
    if status not in STATUSES:
        raise EvidenceError("invalid execution record status")
    try:
        started = datetime.datetime.fromisoformat(record["started_at"])
        finished = datetime.datetime.fromisoformat(record["finished_at"])
        if started.tzinfo is None or finished.tzinfo is None:
            raise ValueError("execution times need a timezone")
        if finished < started:
            raise ValueError("time reversed")
    except (KeyError, TypeError, ValueError) as exc:
        raise EvidenceError("execution record needs valid execution times") from exc
    files = record.get("artifacts")
    if not isinstance(files, list) or (status == "PASS" and not files):
        raise EvidenceError("PASS requires hashed evidence files")
    for entry in files:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise EvidenceError("invalid artifact entry")
        path = inside(entry["path"], root)
        if entry["path"] != relative(path, root) or ":" in entry["path"]:
            raise EvidenceError("artifact paths must be portable")
        if entry.get("size") != path.stat().st_size or entry.get("sha256") != digest(path):
            raise EvidenceError("evidence changed after execution")
    if record["kind"] == "manual":
        observation = record.get("observation", {})
        if not isinstance(observation, dict):
            raise EvidenceError("manual observation must be an object")
        required = ("action", "observed_at", "method", "firmware_sha256")
        if status == "PASS" and (not all(isinstance(observation.get(key), str) and observation[key].strip() for key in required)
                or not SHA256.fullmatch(str(observation.get("firmware_sha256", "")))):
            raise EvidenceError("manual PASS needs action, time, method and firmware")
        if status == "PASS":
            try:
                observed = datetime.datetime.fromisoformat(observation["observed_at"])
                if observed.tzinfo is None or not started <= observed <= finished:
                    raise ValueError("observation must belong to this execution interval")
            except (TypeError, ValueError) as exc:
                raise EvidenceError("invalid observation time") from exc
    elif status == "PASS":
        if type(record.get("exit_code")) is not int or record["exit_code"] != 0:
            raise EvidenceError("machine PASS needs an actual zero exit code")
        if not isinstance(record.get("argv"), list) or not record["argv"] or not all(
                isinstance(value, str) and value for value in record["argv"]):
            raise EvidenceError("machine PASS needs an executed argv")
        if record["kind"] == "sim":
            # A simulator PASS is a statement about pixels. Without the frame it compared,
            # "I ran the simulator" is exactly the kind of claim this schema exists to
            # refuse - the artifacts prove a file existed, not that it was compared.
            frame = record.get("frame")
            if not isinstance(frame, dict) or not SHA256.fullmatch(str(frame.get("sha256", ""))):
                raise EvidenceError("a simulator PASS needs the frame it compared")
    return record


def load_record(path, root=ROOT, **expected):
    try:
        record = json.loads(inside(path, root).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise EvidenceError("cannot read execution record") from exc
    return validate_record(record, root, **expected)


def write_record(document, path, root=ROOT):
    """Validate, then write atomically. Returns the path.

    The order is the point: a producer that writes first and validates later leaves
    records that no reader can use, and the producer's own green line has already been
    printed by then. `run_check` above wraps a subprocess; this is for the tools that
    already know what they just did (`run.py --check`), so they hand over the finished
    document instead of being run through a wrapper.
    """
    validate_record(document, root)
    target = Path(path)
    if not target.is_absolute():
        target = Path(root) / target
    atomic_json(target, document)
    return target


def run_check(argv, log, *, run_id, intent_sha256, check, kind, root=ROOT,
              acceptance_ids=(), timeout=600):
    started = datetime.datetime.now(datetime.timezone.utc).isoformat()
    clock = time.monotonic()
    status = "FAIL"
    try:
        process = subprocess.run(argv, cwd=root, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=timeout,
                                 env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        exit_code = process.returncode
        output = process.stdout.decode("utf-8", errors="replace")
        status = "PASS" if exit_code == 0 else "FAIL"
    except subprocess.TimeoutExpired as exc:
        exit_code = -1
        output = (exc.stdout or b"").decode("utf-8", errors="replace") + "\nTIMEOUT\n"
        status = "BLOCKED"
    except OSError as exc:
        exit_code, output, status = -2, str(exc), "BLOCKED"
    target = inside(log, root, False)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(scrub(output, root), encoding="utf-8")
    record = {"schema": SCHEMA, "id": check + "-" + uuid.uuid4().hex[:12],
              "executor": "wish.py", "run_id": run_id, "kind": kind,
              "check": check, "acceptance_ids": list(acceptance_ids),
              "intent_sha256": intent_sha256, "started_at": started,
              "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "elapsed_s": round(time.monotonic() - clock, 6),
              "status": status, "exit_code": exit_code,
              "argv": [scrub(arg, root) for arg in argv],
              "artifacts": [artifact(target, root)]}
    return validate_record(record, root)
