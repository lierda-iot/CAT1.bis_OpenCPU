"""Bounded host checks; no real planner baseline, build or device operation."""
import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import benchmark_plan as bench


PLAN = {"schema": "lsdk-task-plan/1", "status": "ready", "dry_run": True,
        "execution_allowed": False, "input_sha256": "a" * 64, "sources": []}
REQUEST = {"schema": "lsdk-task-request/1", "recipe": "existing-page",
           "parameters": {"page": "quiz"}}


class Clock:
    def __init__(self):
        self.value = 0

    def __call__(self):
        return self.value

    def advance(self, nanoseconds):
        self.value += nanoseconds


class FakeRunner:
    def __init__(self, mode, clock):
        self.mode, self.clock = mode, clock
        self.calls = []
        self.closed = False
        self.on_exchange = None
        self.start_error = None
        self.close_code = 0 if mode == "warm" else None

    def start(self):
        self.clock.advance(10_000_000)
        if self.start_error:
            raise self.start_error
        return {"schema": bench.PROTOCOL, "event": "ready", "process_id": 900}

    def exchange(self, payload):
        self.calls.append(copy.deepcopy(payload))
        self.clock.advance(2_000_000)
        plan = copy.deepcopy(PLAN)
        value = plan if self.mode == "cold" else {
            "schema": bench.PROTOCOL, "id": payload["id"], "exit_code": 0, "plan": plan}
        result = {"stdout": (json.dumps(value) + "\n").encode(), "stderr": b"",
                  "exit_code": 0 if self.mode == "cold" else None,
                  "process_exit_code": 0 if self.mode == "cold" else None,
                  "process_id": 900 if self.mode == "warm" else 100 + len(self.calls)}
        if self.on_exchange:
            self.on_exchange(payload, result)
        return result

    def close(self):
        self.closed = True
        return self.close_code


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="plan-benchmark-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.write("card.md", "six-question test input")
        self.write("request.json", json.dumps(REQUEST))
        for name in ("benchmark_plan.py", "task_plan.py", "evidence.py", "railspec.py"):
            self.write(".agents/tools/product/" + name, "test tool identity\n")
        self.clock = Clock()
        self.runners = {mode: FakeRunner(mode, self.clock) for mode in ("cold", "warm")}
        self.validation_calls = []

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def validate(self, plan, root):
        self.validation_calls.append((plan, root))
        self.clock.advance(50_000_000)

    def run_benchmark(self, samples=2):
        return bench.benchmark("card.md", "request.json", samples=samples, root=self.root,
                               clock=self.clock, validator=self.validate,
                               runner_factory=lambda mode, root, timeout: self.runners[mode])

    def test_round_trips_include_decoding_and_exclude_external_validation(self):
        original = bench._json

        def decode(text):
            self.clock.advance(3_000_000)
            return original(text)

        with mock.patch.object(bench, "_json", side_effect=decode):
            report = self.run_benchmark()
        self.assertEqual(("NOT RUN", 3), (report["status"], report["exit_code"]))
        self.assertEqual(5, len(self.validation_calls))
        for group in report["groups"].values():
            self.assertEqual([5_000_000, 5_000_000],
                             [sample["elapsed_ns"] for sample in group["samples"]])
            self.assertFalse(group["validation_included"])
            self.assertEqual("NOT RUN", group["summary"]["target_status"])
        warm = report["groups"]["warm"]
        self.assertEqual(10_000_000, warm["startup"]["elapsed_ns"])
        self.assertEqual(5_000_000, warm["warmup"]["elapsed_ns"])
        self.assertFalse(warm["launch_included"])
        self.assertTrue(report["groups"]["cold"]["launch_included"])
        self.assertEqual("NOT RUN", report["warm_cli_launch_latency"]["status"])
        self.assertIsNone(report["warm_cli_launch_latency"]["p95_ms"])
        self.assertTrue(all(runner.closed for runner in self.runners.values()))

    def test_nearest_rank_is_nineteenth_of_twenty_not_interpolation(self):
        records = [{"status": "PASS", "elapsed_ns": index * 1_000_000}
                   for index in range(1, 21)]
        stats = bench.summarize(records)
        self.assertEqual((19, 19, 10.5), (stats["p95_rank"], stats["p95_ms"], stats["median_ms"]))
        self.assertEqual("NOT RUN", stats["target_status"])
        stats = bench.summarize(records, required_samples=20, target_ms=19)
        self.assertEqual("PASS", stats["target_status"])
        self.assertEqual("FAIL", bench.summarize(records, required_samples=20, target_ms=18.99)["status"])

    def test_official_target_requires_one_hundred_samples_and_includes_equality(self):
        records = [{"status": "PASS", "elapsed_ns": 3_000_000_000} for unused in range(100)]
        self.assertEqual("NOT RUN", bench.summarize(records[:-1])["target_status"])
        stats = bench.summarize(records)
        self.assertEqual(("PASS", 95, 3000), (stats["target_status"], stats["p95_rank"], stats["p95_ms"]))
        for record in records:
            record["elapsed_ns"] += 1
        self.assertEqual("FAIL", bench.summarize(records)["target_status"])

    def test_missing_observations_never_become_zero_or_pass(self):
        for records in ([], [bench._not_run(1, "not attempted")]):
            with self.subTest(records=records):
                stats = bench.summarize(records)
                self.assertIsNone(stats["p95_ms"])
                self.assertIsNone(stats["median_ms"])
                self.assertIsNone(stats["p95_rank"])
                self.assertEqual("NOT RUN", stats["status"])

    def test_a_fast_failed_sample_cannot_pass_the_target(self):
        records = [{"status": "PASS", "elapsed_ns": 1_000_000},
                   {"status": "FAIL", "elapsed_ns": 1}]
        stats = bench.summarize(records, required_samples=1)
        self.assertEqual(("FAIL", "NOT RUN", 1), (stats["status"], stats["target_status"], stats["successful"]))

    def test_exit_code_and_all_cold_attempts_survive_failure(self):
        def fail_first(payload, result):
            if payload["id"] == "1":
                result["exit_code"] = result["process_exit_code"] = 7

        self.runners["cold"].on_exchange = fail_first
        report = self.run_benchmark(samples=3)
        samples = report["groups"]["cold"]["samples"]
        self.assertEqual(("FAIL", 1), (report["status"], report["exit_code"]))
        self.assertEqual(["FAIL", "PASS", "PASS"], [sample["status"] for sample in samples])
        self.assertEqual(7, samples[0]["exit_code"])
        self.assertEqual(3, len(self.runners["cold"].calls))

    def test_malformed_json_and_blocked_plans_are_failures(self):
        for stdout in (b'{"unfinished":', b'{}\n{}', b'NaN',
                       json.dumps(dict(PLAN, status="blocked")).encode()):
            with self.subTest(stdout=stdout):
                self.runners["cold"].on_exchange = lambda payload, result: result.update(stdout=stdout)
                report = self.run_benchmark(samples=1)
                self.assertEqual("FAIL", report["groups"]["cold"]["samples"][0]["status"])

    def test_invalid_worker_identity_stops_without_restarting_or_faking_samples(self):
        def mismatch(payload, result):
            if payload["id"] == "1":
                value = json.loads(result["stdout"])
                value["id"] = "previous-response"
                result["stdout"] = json.dumps(value).encode()

        self.runners["warm"].on_exchange = mismatch
        report = self.run_benchmark(samples=3)
        samples = report["groups"]["warm"]["samples"]
        self.assertEqual(["FAIL", "NOT RUN", "NOT RUN"], [sample["status"] for sample in samples])
        self.assertIsNone(samples[1]["elapsed_ns"])
        self.assertIsNone(samples[1]["exit_code"])
        self.assertEqual(2, len(self.runners["warm"].calls))

    def test_warm_startup_failure_has_no_invented_timings(self):
        self.runners["warm"].start_error = OSError("launch unavailable")
        report = self.run_benchmark()
        warm = report["groups"]["warm"]
        self.assertEqual("FAIL", warm["summary"]["status"])
        self.assertEqual("NOT RUN", warm["warmup"]["status"])
        self.assertTrue(all(sample["elapsed_ns"] is None for sample in warm["samples"]))
        self.assertIsNone(warm["summary"]["median_ms"])
        self.assertFalse(self.runners["warm"].calls)

    def test_worker_shutdown_errors_and_nonzero_exits_are_not_discarded(self):
        self.runners["warm"].close_code = 9
        report = self.run_benchmark(samples=1)
        self.assertEqual(9, report["groups"]["warm"]["worker_process_exit_code"])
        self.assertEqual("FAIL", report["status"])
        with mock.patch.object(self.runners["warm"], "close", side_effect=OSError("cannot close worker")):
            report = self.run_benchmark(samples=1)
        self.assertEqual("FAIL", report["groups"]["warm"]["shutdown"]["status"])

    def test_changed_input_and_changed_plan_are_explicit_failures(self):
        self.runners["warm"].on_exchange = lambda payload, result: self.write("card.md", "changed")
        report = self.run_benchmark(samples=1)
        self.assertEqual({"status": "FAIL", "changed": ["card.md"]}, report["input_stability"])
        self.runners["warm"].on_exchange = lambda payload, result: result.update(
            stdout=result["stdout"].replace(b'"ready"', b'"ready", "extra": true'))
        report = self.run_benchmark(samples=1)
        self.assertEqual("FAIL", report["groups"]["warm"]["warmup"]["status"])

    def test_validation_failure_and_timeout_remain_failures(self):
        for failure in (ValueError("stale plan"), bench.RailError("card changed"), RuntimeError("validator unavailable")):
            with self.subTest(failure=failure), mock.patch.object(self, "validate", side_effect=failure):
                report = self.run_benchmark(samples=1)
            self.assertEqual("FAIL", report["status"])
        self.runners["cold"].on_exchange = lambda payload, result: result.update(
            timed_out=True, process_exit_code=-9, exit_code=-9)
        report = self.run_benchmark(samples=1)
        sample = report["groups"]["cold"]["samples"][0]
        self.assertEqual(("FAIL", -9), (sample["status"], sample["exit_code"]))
        self.assertIn("timed out", sample["message"])

    def test_invalid_counts_and_unsafe_paths_fail_before_start(self):
        for samples in (0, -1, True, 1.5):
            with self.subTest(samples=samples), self.assertRaises(bench.BenchmarkError):
                self.run_benchmark(samples=samples)
        for name in ("../card.md", "./card.md", "C:" + "/card.md", "/card.md", "folder\\card.md"):
            with self.subTest(path=name), self.assertRaises(bench.BenchmarkError):
                bench.benchmark(name, "request.json", samples=1, root=self.root)
        self.assertTrue(all(not runner.calls for runner in self.runners.values()))

    def test_output_is_portable_and_records_input_digests(self):
        report = self.run_benchmark(samples=1)
        text = json.dumps(report)
        self.assertNotIn(str(self.root), text)
        self.assertEqual(64, len(report["inputs"]["sha256"]))
        self.assertEqual(bench.evidence.canonical_digest(REQUEST), report["inputs"]["request_sha256"])
        self.assertEqual(["priming", "1"], [call["id"] for call in self.runners["warm"].calls])
        self.assertEqual("injected test runner", report["measurement_origin"])

    def test_bom_request_has_the_same_semantics_as_task_plan_cli(self):
        (self.root / "request.json").write_text(json.dumps(REQUEST), encoding="utf-8-sig")
        report = self.run_benchmark(samples=1)
        self.assertEqual(bench.evidence.canonical_digest(REQUEST), report["inputs"]["request_sha256"])

    def test_cli_defaults_and_atomic_report_without_running_baseline(self):
        report = {"schema": bench.SCHEMA, "status": "NOT RUN", "exit_code": 3}
        output = io.StringIO()
        with mock.patch.object(bench, "ROOT", self.root), mock.patch.object(
                bench, "benchmark", return_value=report) as run, contextlib.redirect_stdout(output):
            code = bench.main(["--card", "card.md", "--request", "request.json"])
        self.assertEqual(3, code)
        self.assertEqual(100, run.call_args.kwargs["samples"])
        stored = json.loads((self.root / "out/plan-benchmarks/baseline.json").read_text(encoding="utf-8"))
        self.assertEqual(stored, json.loads(output.getvalue()))
        self.assertEqual(bench.SCHEMA, stored["schema"])

    def test_worker_protocol_is_complete_io_and_rereads_request(self):
        identifiers = ["priming", "1", "2"]
        source = io.BytesIO(b"".join((json.dumps({"schema": bench.PROTOCOL, "id": identifier,
                                                 "card": "card.md", "request": "request.json"}) + "\n").encode()
                                     for identifier in identifiers))
        output = io.BytesIO()
        seen = []

        def make_plan(card, request, *, root):
            seen.append(copy.deepcopy(request))
            if len(seen) == 1:
                self.write("request.json", json.dumps(dict(REQUEST, parameters={"page": "quiz"})))
            return copy.deepcopy(PLAN)

        planner = SimpleNamespace(make_plan=make_plan)
        code = bench._worker(source, output, planner=planner, root=self.root)
        frames = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(0, code)
        self.assertEqual("ready", frames[0]["event"])
        self.assertEqual(identifiers, [frame["id"] for frame in frames[1:]])
        self.assertTrue(all(frame["plan"] == PLAN for frame in frames[1:]))
        self.assertEqual(["quiz", "quiz", "quiz"],
                         [value["parameters"]["page"] for value in seen])

    def test_worker_rejects_commands_and_outside_paths_without_calling_planner(self):
        requests = [{"schema": bench.PROTOCOL, "id": "1", "card": "../card.md", "request": "request.json"},
                    {"schema": bench.PROTOCOL, "id": "2", "card": "card.md", "request": "request.json", "argv": ["anything"]}]
        source = io.BytesIO(b"".join((json.dumps(value) + "\n").encode() for value in requests))
        output, planner = io.BytesIO(), mock.Mock()
        bench._worker(source, output, planner=planner, root=self.root)
        frames = [json.loads(line) for line in output.getvalue().splitlines()][1:]
        self.assertEqual([2, 2], [frame["exit_code"] for frame in frames])
        planner.make_plan.assert_not_called()


class ProcessBoundaryTests(unittest.TestCase):
    def test_real_pipes_with_a_fake_worker_service_do_not_run_the_planner(self):
        service = """import json, os, sys
print(json.dumps({'schema': 'lsdk-plan-benchmark-worker/1', 'event': 'ready', 'process_id': os.getpid()}), flush=True)
for line in sys.stdin:
    payload = json.loads(line)
    print(json.dumps({'id': payload['id'], 'text': '中文'}), flush=True)
"""
        with tempfile.TemporaryDirectory(prefix="benchmark-worker-service-") as directory:
            script = Path(directory) / ".agents/tools/product/benchmark_plan.py"
            script.parent.mkdir(parents=True)
            script.write_text(service, encoding="utf-8")
            runner = bench.WarmRunner(Path(directory), 5)
            try:
                ready = runner.start()
                for identifier in ("1", "2"):
                    raw = runner.exchange({"id": identifier})
                    self.assertEqual({"id": identifier, "text": "中文"}, json.loads(raw["stdout"]))
                    self.assertEqual(ready["process_id"], raw["process_id"])
            finally:
                self.assertEqual(0, runner.close())

    def test_cold_spawns_an_independent_cli_for_every_exchange(self):
        process = mock.MagicMock()
        process.__enter__.return_value = process
        process.communicate.return_value = (b'{}\n', b'')
        process.returncode, process.pid = 0, 123
        with mock.patch.object(bench.subprocess, "Popen", return_value=process) as launch:
            runner = bench.ColdRunner(Path("."), 1)
            for unused in range(2):
                runner.exchange({"card": "card.md", "request": "request.json"})
        self.assertEqual(2, launch.call_count)
        args, kwargs = launch.call_args
        self.assertEqual(["-B", ".agents/tools/product/task_plan.py", "card.md", "--request", "request.json"], args[0][1:])
        self.assertEqual("1", kwargs["env"]["PYTHONDONTWRITEBYTECODE"])
        self.assertNotIn("shell", kwargs)

    def test_warm_process_reuses_pipes_and_waits_for_complete_json_line(self):
        process = mock.Mock(pid=345)
        process.stdin, process.stdout = io.BytesIO(), io.BytesIO()
        process.poll.return_value = None
        runner = bench.WarmRunner(Path("."), 0.1)
        runner.process = process
        for identifier in ("1", "2"):
            runner.responses.put((json.dumps({"id": identifier}) + "\n").encode())
            raw = runner.exchange({"id": identifier})
            self.assertEqual(identifier, json.loads(raw["stdout"])["id"])
            self.assertEqual(345, raw["process_id"])
        self.assertEqual([{"id": "1"}, {"id": "2"}],
                         [json.loads(line) for line in process.stdin.getvalue().splitlines()])
        runner.responses.put(b'{"partial": true}')
        with self.assertRaises(bench.BenchmarkError):
            runner.exchange({"id": "3"})


if __name__ == "__main__":
    unittest.main()
