#!/usr/bin/env python3
"""Measure task-plan derivation without builds, devices or arbitrary commands.

API: benchmark(card, request, *, samples=100, root=ROOT, timeout=60,
runner_factory=None, clock=None, validator=None) -> lsdk-plan-benchmark/1 dict.
card/request are normalized repository-relative file paths. runner_factory,
clock and validator are injection seams for host tests, never CLI options.

CLI: benchmark_plan.py --card CARD --request REQUEST.json [--samples 100]
[--out out/plan-benchmarks/baseline.json] [--timeout 60].
Cold samples launch task_plan.py in a fresh Python process. Warm samples use
one persistent Python worker, one recorded priming request, then complete
JSON-lines request/response round trips. Warm timings EXCLUDE process startup
and priming: they do not claim CLI launch-to-output latency. Both timings
include complete output reading and JSON decoding; public validate_plan runs
after the clock stops. Warm requests reread input files and call make_plan;
only imported modules and the existing task_plan font cache are retained.
Neither mode flushes OS/filesystem caches. Python bytecode writes are disabled.

Output records every requested sample, real/logical exit codes, elapsed_ns,
plan/input hashes, startup/priming, input/tool/source snapshots and statistics.
Missing observations are null/NOT RUN, never zero. P95 is nearest-rank ceil(.95*N).
Statistics use successful, validated, identical plans; any failed sample makes
its group FAIL. Fewer than 100 successes leave the 3000 ms target NOT RUN.
Overall status concerns the explicitly named timing scopes, not device or
end-to-end performance. Warm CLI-launch latency is separately NOT RUN.
Exit codes: 0 PASS; 1 measurement/assertion failure; 2 invalid CLI/input;
3 insufficient samples/evidence. No baseline is run on import.
"""
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
from pathlib import Path, PureWindowsPath
import queue
import statistics
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence
from railspec import RailError

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = "lsdk-plan-benchmark/1"
PROTOCOL = "lsdk-plan-benchmark-worker/1"
REQUIRED_SAMPLES = 100
TARGET_MS = 3000
MAX_JSON_BYTES = 16 * 1024 * 1024


class BenchmarkError(ValueError):
    """Invalid benchmark input or worker protocol."""


def _json(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise BenchmarkError("duplicate JSON key")
            result[key] = value
        return result

    def nonfinite(value):
        raise BenchmarkError("non-finite JSON number")

    try:
        return json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise BenchmarkError("invalid UTF-8 JSON") from exc


def _path(root, name, *, output=False):
    if (not isinstance(name, str) or not name or "\\" in name
            or PureWindowsPath(name).drive or name.startswith(("/", "-"))
            or any(ord(character) < 32 or ord(character) == 127 or character in ':*?"<>|'
                   for character in name)
            or any(part in ("", ".", "..") or part.endswith((" ", "."))
                   for part in name.split("/"))):
        raise BenchmarkError("use a normalized repository-relative POSIX path")
    try:
        result = evidence.inside(name, root, must_exist=not output)
    except evidence.EvidenceError as exc:
        raise BenchmarkError(str(exc)) from exc
    if output and (not name.startswith("out/") or result.suffix != ".json"):
        raise BenchmarkError("--out must be a .json file under out/")
    return result


def _file_ref(root, name):
    return {"path": name, "sha256": evidence.digest(_path(root, name))}


def _request(root, name):
    data = _path(root, name).read_bytes()
    if len(data) > 65536:
        raise BenchmarkError("request exceeds 64 KiB")
    value = _json(data.decode("utf-8-sig"))
    if not isinstance(value, dict) or value.get("schema") != "lsdk-task-request/1":
        raise BenchmarkError("request schema must be lsdk-task-request/1")
    return value


def _planner():
    import task_plan
    return task_plan


def _validate(plan, root):
    return _planner().validate_plan(plan, root=root)


def _encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _environment():
    return dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                PYTHONDONTWRITEBYTECODE="1")


class ColdRunner:
    def __init__(self, root, timeout):
        self.root, self.timeout = root, timeout

    def start(self):
        return None

    def exchange(self, payload):
        command = [sys.executable, "-B", ".agents/tools/product/task_plan.py",
                   payload["card"], "--request", payload["request"]]
        with subprocess.Popen(command, cwd=self.root, env=_environment(),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            timed_out = False
            try:
                stdout, stderr = process.communicate(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                process.kill()
                stdout, stderr = process.communicate()
            return {"stdout": stdout, "stderr": stderr, "exit_code": process.returncode,
                    "process_exit_code": process.returncode, "process_id": process.pid,
                    "timed_out": timed_out}

    def close(self):
        return None


class WarmRunner:
    def __init__(self, root, timeout):
        self.root, self.timeout = root, timeout
        self.process = None
        self.errors = None
        self.reader = None
        self.responses = queue.Queue()

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(MAX_JSON_BYTES + 1)
                self.responses.put(line)
                if not line or len(line) > MAX_JSON_BYTES:
                    return
        except (OSError, ValueError):
            self.responses.put(b"")

    def _line(self):
        try:
            line = self.responses.get(timeout=self.timeout)
        except queue.Empty as exc:
            raise BenchmarkError("worker response timed out") from exc
        if not line or not line.endswith(b"\n") or len(line) > MAX_JSON_BYTES:
            raise BenchmarkError("worker did not return a complete JSON line")
        return line

    def start(self):
        self.errors = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            [sys.executable, "-B", ".agents/tools/product/benchmark_plan.py", "--worker"],
            cwd=self.root, env=_environment(), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self.errors)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        ready = _json(self._line().decode("utf-8"))
        if ready != {"schema": PROTOCOL, "event": "ready", "process_id": self.process.pid}:
            raise BenchmarkError("invalid worker handshake")
        return ready

    def exchange(self, payload):
        self.process.stdin.write(_encode(payload))
        self.process.stdin.flush()
        stdout = self._line()
        return {"stdout": stdout, "stderr": b"", "exit_code": None,
                "process_exit_code": self.process.poll(), "process_id": self.process.pid,
                "timed_out": False}

    def close(self):
        code = None
        if self.process is not None:
            try:
                self.process.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                code = self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                code = self.process.wait()
            if self.reader is not None:
                self.reader.join(timeout=2)
            self.process.stdout.close()
        if self.errors is not None:
            self.errors.close()
        return code


def _worker(input_stream=None, output_stream=None, *, planner=None, root=ROOT):
    input_stream = input_stream or sys.stdin.buffer
    output_stream = output_stream or sys.stdout.buffer
    planner = planner or _planner()
    output_stream.write(_encode({"schema": PROTOCOL, "event": "ready", "process_id": os.getpid()}))
    output_stream.flush()
    while True:
        line = input_stream.readline(MAX_JSON_BYTES + 1)
        if not line:
            return 0
        identifier = None
        try:
            if len(line) > MAX_JSON_BYTES or not line.endswith(b"\n"):
                raise BenchmarkError("worker input is not a bounded complete JSON line")
            payload = _json(line.decode("utf-8"))
            if (not isinstance(payload, dict)
                    or set(payload) != {"schema", "id", "card", "request"}
                    or payload["schema"] != PROTOCOL
                    or not isinstance(payload["id"], str) or not payload["id"]):
                raise BenchmarkError("invalid worker request")
            identifier = payload["id"]
            _path(root, payload["card"])
            request = _request(root, payload["request"])
            plan = planner.make_plan(payload["card"], request, root=root)
            response = {"schema": PROTOCOL, "id": identifier,
                        "exit_code": 2 if plan["status"] == "blocked" else 0, "plan": plan}
        except Exception as exc:
            response = {"schema": PROTOCOL, "id": identifier,
                        "exit_code": 2 if isinstance(exc, (ValueError, OSError, RailError)) else 1,
                        "error": evidence.scrub(str(exc), root)}
        output_stream.write(_encode(response))
        output_stream.flush()


def _not_run(index, message):
    return {"index": index, "status": "NOT RUN", "elapsed_ns": None,
            "elapsed_ms": None, "exit_code": None, "process_exit_code": None,
            "process_id": None, "message": message}


def _sample(runner, mode, payload, clock, validator, root):
    record = _not_run(payload["id"], "")
    record["status"] = "FAIL"
    plan = None
    started = clock()
    try:
        raw = runner.exchange(payload)
        record.update({key: raw.get(key) for key in
                       ("exit_code", "process_exit_code", "process_id")})
        record["stdout_bytes"] = len(raw["stdout"])
        record["stderr"] = evidence.scrub(raw.get("stderr", b"").decode("utf-8", "replace")[:4096], root)
        if raw.get("timed_out"):
            raise BenchmarkError("CLI timed out")
        if len(raw["stdout"]) > MAX_JSON_BYTES:
            raise BenchmarkError("JSON output exceeds limit")
        value = _json(raw["stdout"].decode("utf-8"))
        if mode == "warm":
            if record["process_exit_code"] is not None:
                raise BenchmarkError("persistent worker exited before shutdown")
            if (not isinstance(value, dict) or value.get("schema") != PROTOCOL
                    or value.get("id") != payload["id"]
                    or type(value.get("exit_code")) is not int):
                raise BenchmarkError("worker response identity or exit code mismatch")
            record["exit_code"] = value["exit_code"]
            plan = value.get("plan")
            if value.get("error"):
                record["message"] = evidence.scrub(value["error"], root)
        else:
            plan = value
    except Exception as exc:
        record["message"] = evidence.scrub(type(exc).__name__ + ": " + str(exc), root)
    finally:
        elapsed = clock() - started
        if elapsed >= 0:
            record.update(elapsed_ns=elapsed, elapsed_ms=elapsed / 1_000_000)
        else:
            record["message"] = "monotonic clock moved backwards"
    if record["message"]:
        return record, None
    try:
        if (record["exit_code"] != 0 or not isinstance(plan, dict)
                or plan.get("schema") != "lsdk-task-plan/1"
                or plan.get("status") != "ready" or plan.get("dry_run") is not True
                or plan.get("execution_allowed") is not False):
            raise BenchmarkError("CLI did not return a successful ready dry-run plan")
        validator(plan, root)
        record.update(status="PASS", plan_sha256=evidence.canonical_digest(plan),
                      input_sha256=plan["input_sha256"])
        return record, plan
    except Exception as exc:
        record["message"] = evidence.scrub(type(exc).__name__ + ": " + str(exc), root)
        return record, None


def summarize(records, *, required_samples=REQUIRED_SAMPLES, target_ms=TARGET_MS):
    """Keep exploratory statistics, without passing an undersampled baseline."""
    values = sorted(record["elapsed_ns"] for record in records
                    if record["status"] == "PASS" and record["elapsed_ns"] is not None)
    count = len(values)
    rank = (95 * count + 99) // 100 if count else None
    p95 = values[rank - 1] / 1_000_000 if values else None
    complete = count == len(records) and count >= required_samples
    target_status = ("PASS" if p95 <= target_ms else "FAIL") if complete else "NOT RUN"
    status = ("FAIL" if any(record["status"] == "FAIL" for record in records)
              else target_status)
    return {"status": status, "requested": len(records), "successful": count,
            "attempted": sum(record["status"] != "NOT RUN" for record in records),
            "failed": sum(record["status"] == "FAIL" for record in records),
            "not_run": sum(record["status"] == "NOT RUN" for record in records),
            "required_samples": required_samples, "target_ms": target_ms,
            "sample_count_status": "PASS" if complete else "NOT RUN",
            "target_status": target_status, "p95_rank": rank, "p95_ms": p95,
            "median_ms": statistics.median(values) / 1_000_000 if values else None,
            "minimum_ms": values[0] / 1_000_000 if values else None,
            "maximum_ms": values[-1] / 1_000_000 if values else None,
            "statistics_basis": "successful validated identical plans; failures remain blocking"}


def _status(statuses):
    return "FAIL" if "FAIL" in statuses else "NOT RUN" if "NOT RUN" in statuses else "PASS"


def benchmark(card, request, *, samples=100, root=ROOT, timeout=60,
              runner_factory=None, clock=None, validator=None):
    root = Path(root).resolve()
    if type(samples) is not int or samples < 1:
        raise BenchmarkError("samples must be a positive integer")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise BenchmarkError("timeout must be positive and finite")
    _path(root, card)
    normalized = _request(root, request)
    names = {card, request, ".agents/tools/product/benchmark_plan.py", ".agents/tools/product/task_plan.py",
             ".agents/tools/product/evidence.py", ".agents/tools/product/railspec.py"}
    refs = [_file_ref(root, name) for name in sorted(names)]
    snapshot = {"files": refs, "request_sha256": evidence.canonical_digest(normalized)}
    snapshot["sha256"] = evidence.canonical_digest(snapshot)
    origin = "injected test runner" if runner_factory else "subprocess"
    clock_name = "injected test clock" if clock else "time.perf_counter_ns (monotonic)"
    clock = clock or time.perf_counter_ns
    validator = validator or _validate
    runner_factory = runner_factory or (lambda mode, root, timeout:
                                        ColdRunner(root, timeout) if mode == "cold" else WarmRunner(root, timeout))
    groups = {}
    baseline = None
    source_refs = []
    for mode in ("cold", "warm"):
        runner = runner_factory(mode, root, timeout)
        group = {"samples": [], "warmup": None, "startup": None,
                 "timing_scope": "CLI launch to complete JSON read and decode" if mode == "cold"
                 else "persistent worker request write to complete JSON response read and decode",
                 "launch_included": mode == "cold", "validation_included": False,
                 "cache_conditions": (["new Python process for every sample", "no application state shared between samples"]
                                      if mode == "cold" else
                                      ["one Python process; imports retained", "existing task_plan._FONT_CACHE retained when populated (two digest-keyed entries)",
                                       "one recorded priming request excluded", "input files reread; plans are never memoized"])}
        setup_error = None
        try:
            started = clock()
            try:
                ready = runner.start()
                if mode == "warm":
                    group["startup"] = {"status": "PASS", "elapsed_ns": clock() - started,
                                        "handshake": ready, "exit_code": None}
            except (ValueError, OSError) as exc:
                setup_error = evidence.scrub(str(exc), root)
                group["startup"] = {"status": "FAIL", "elapsed_ns": clock() - started,
                                    "message": setup_error, "exit_code": None}
            indices = (["priming"] if mode == "warm" else []) + list(range(1, samples + 1))
            for index in indices:
                payload = {"schema": PROTOCOL, "id": str(index), "card": card, "request": request}
                if setup_error:
                    record, plan = _not_run(index, setup_error), None
                else:
                    record, plan = _sample(runner, mode, payload, clock, validator, root)
                    record["index"] = index
                    if plan is not None:
                        if baseline is None:
                            baseline = record["plan_sha256"]
                            source_refs = plan.get("sources", [])
                        elif baseline != record["plan_sha256"]:
                            record.update(status="FAIL", message="derived plan changed within the fixed-input benchmark")
                    if mode == "warm" and record["status"] == "FAIL":
                        setup_error = "worker sequence stopped after a failed response; no replacement process"
                if index == "priming":
                    group["warmup"] = record
                else:
                    group["samples"].append(record)
        finally:
            try:
                group["worker_process_exit_code"] = runner.close()
                group["shutdown"] = {"status": "PASS"}
            except (OSError, ValueError) as exc:
                group["worker_process_exit_code"] = None
                group["shutdown"] = {"status": "FAIL", "message": evidence.scrub(str(exc), root)}
        group["summary"] = summarize(group["samples"])
        extra = [item["status"] for item in (group["startup"], group["warmup"]) if item]
        if mode == "warm" and group["worker_process_exit_code"] not in (None, 0):
            extra.append("FAIL")
        group["summary"]["status"] = _status([group["summary"]["status"], group["shutdown"]["status"]] + extra)
        groups[mode] = group
    changed = []
    for entry in refs + source_refs:
        try:
            if _file_ref(root, entry["path"])["sha256"] != entry["sha256"]:
                changed.append(entry["path"])
        except (OSError, ValueError, KeyError, TypeError):
            changed.append(entry.get("path", "invalid plan source"))
    stability = {"status": "FAIL" if changed else "PASS", "changed": sorted(set(changed))}
    status = _status([stability["status"]] + [group["summary"]["status"] for group in groups.values()])
    return {"schema": SCHEMA, "status": status, "exit_code": {"PASS": 0, "FAIL": 1, "NOT RUN": 3}[status],
            "measured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "measurement_origin": origin, "clock": clock_name,
            "claim_scope": "cold CLI launch-to-JSON; warm persistent worker round trip only",
            "environment": {"platform": sys.platform, "python": sys.version.split()[0],
                            "python_implementation": sys.implementation.name,
                            "os_filesystem_cache": "uncontrolled; not flushed",
                            "bytecode_writes": False},
            "inputs": snapshot, "input_stability": stability, "plan_sha256": baseline,
            "plan_sources": source_refs, "groups": groups,
            "commands": {"cold": ["python", "-B", ".agents/tools/product/task_plan.py", card, "--request", request],
                         "warm": ["python", "-B", ".agents/tools/product/benchmark_plan.py", "--worker"]},
            "protocol": {"schema": PROTOCOL, "framing": "UTF-8 JSON lines; full request and full plan response",
                         "request": {"schema": PROTOCOL, "id": "sample index or priming", "card": card, "request": request}},
            "warm_cli_launch_latency": {"status": "NOT RUN", "p95_ms": None,
                                        "reason": "warm measurements exclude worker startup; not a repeated CLI-launch baseline"}}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Cold CLI and warm persistent-worker task-plan baseline")
    parser.add_argument("--card")
    parser.add_argument("--request")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--out", default="out/plan-benchmarks/baseline.json")
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        return _worker()
    if not args.card or not args.request:
        parser.error("--card and --request are required")
    try:
        target = _path(ROOT, args.out, output=True)
        if target in {_path(ROOT, args.card), _path(ROOT, args.request)}:
            raise BenchmarkError("output cannot overwrite benchmark inputs")
        report = benchmark(args.card, args.request, samples=args.samples, timeout=args.timeout)
        report["command"] = ["python", "-B", ".agents/tools/product/benchmark_plan.py", "--card", args.card,
                             "--request", args.request, "--samples", str(args.samples),
                             "--out", args.out, "--timeout", str(args.timeout)]
        evidence.atomic_json(target, report)
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        return report["exit_code"]
    except (ValueError, OSError, UnicodeError) as exc:
        print(evidence.scrub(str(exc), ROOT), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
