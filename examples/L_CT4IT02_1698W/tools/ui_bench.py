#!/usr/bin/env python3
"""A small host-side facade for the bench UI touch and screenshot commands.

The device keeps its two input paths:

  lvgl     AT+TOUCH / AT+SWIPE -> lvgl.c's existing indev (the app shell)
  ui-core  AT+UI               -> the demo-only ui_touch ring

This script does not merge the queues. It gives an agent one command shape for
both, preserves the explicit stack choice, and delegates the wire work to the
already-tested capture_log.py and screen_shot.py helpers.

Examples:
    python examples/L_CT4IT02_1698W/tools/ui_bench.py --json health
    python examples/L_CT4IT02_1698W/tools/ui_bench.py --json tap 180 294 --stack lvgl
    python examples/L_CT4IT02_1698W/tools/ui_bench.py --json swipe 180 300 180 60 --stack lvgl
    python examples/L_CT4IT02_1698W/tools/ui_bench.py --json shot --out out/page.png

Exit codes: 0 the requested action and its explicit expectations passed;
1 the device did not confirm the action or an expected log line did not appear;
2 usage, port, transport or screenshot-environment failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = "lsdk-ui-bench/1"
SCENARIO_SCHEMA = "lsdk-ui-bench-scenario/1"
ROOT = Path(__file__).resolve().parents[3]
FLASH_CLI = ROOT / "tools" / "flashtools" / "flash_cli"
CAPTURE = FLASH_CLI / "capture_log.py"
SCREEN_SHOT = FLASH_CLI / "screen_shot.py"
DEFAULT_ARTIFACTS = ROOT / "out" / "ui-bench"
AT_PORT_DESC = "Lierda At Port"


class BenchError(Exception):
    """A usage or environment problem that must not look like a failed action."""


def _timestamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-%d" % os.getpid()


def _new_log_path(explicit: str | None, action: str) -> Path:
    if explicit:
        path = Path(explicit)
        if path.exists():
            raise BenchError(
                "log already exists: %s (use a new path so two captures cannot mix)" % path
            )
    else:
        path = DEFAULT_ARTIFACTS / ("%s-%s.log" % (action, _timestamp()))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _success_ack(stack: str, action: str, x: int, y: int, *,
                 x2: int | None = None, y2: int | None = None,
                 hold_ms: int | None = None, duration_ms: int | None = None) -> str:
    """Return the exact success line fragment the firmware emits."""
    if stack == "lvgl":
        if action == "tap":
            return "+TOUCH: %d,%d hold %d ms" % (x, y, hold_ms or 80)
        if action == "swipe":
            return "+SWIPE: %d,%d -> %d,%d %d ms" % (
                x, y, x2, y2, duration_ms or 120
            )
    elif stack == "ui-core":
        if action == "tap":
            return "+UI: tap queued"
        if action == "swipe":
            return "+UI: slide queued"
    raise BenchError("unsupported stack/action: %s/%s" % (stack, action))


def _command(stack: str, action: str, x: int, y: int, *,
             x2: int | None = None, y2: int | None = None,
             hold_ms: int | None = None, duration_ms: int | None = None) -> str:
    if stack == "lvgl":
        if action == "tap":
            return "AT+TOUCH=%d,%d%s" % (x, y, ",%d" % hold_ms if hold_ms is not None else "")
        if action == "swipe":
            return "AT+SWIPE=%d,%d,%d,%d%s" % (
                x, y, x2, y2, ",%d" % duration_ms if duration_ms is not None else ""
            )
    elif stack == "ui-core":
        if action == "tap":
            return "AT+UI=tap,%d,%d" % (x, y)
        if action == "swipe":
            return "AT+UI=slide,%d,%d,%d,%d" % (x, y, x2, y2)
    raise BenchError("unsupported stack/action: %s/%s" % (stack, action))


def _validate_gesture(stack: str, action: str, x: int, y: int, *,
                      x2: int | None = None, y2: int | None = None,
                      hold_ms: int | None = None, duration_ms: int | None = None) -> None:
    if action not in ("tap", "swipe"):
        raise BenchError("unknown gesture action: %s" % action)
    if stack not in ("lvgl", "ui-core"):
        raise BenchError("stack must be lvgl or ui-core")
    coords = (x, y) if action == "tap" else (x, y, x2, y2)
    if any(v is None or v < 0 for v in coords):
        raise BenchError("coordinates must be non-negative integers")
    if action == "tap":
        if stack == "ui-core" and hold_ms is not None:
            raise BenchError("ui-core AT+UI=tap does not support --hold-ms")
        if hold_ms is not None and not (1 <= hold_ms <= 5000):
            raise BenchError("--hold-ms must be 1..5000")
    elif action == "swipe":
        if stack == "ui-core" and duration_ms is not None:
            raise BenchError("ui-core AT+UI=slide does not support --duration-ms")
        if duration_ms is not None and not (40 <= duration_ms <= 2000):
            raise BenchError("--duration-ms must be 40..2000")


def _capture_seconds(timeout: float, *, hold_ms: int | None,
                     duration_ms: int | None) -> float:
    # capture_log sends the AT command after a one-second settle. A long press
    # or swipe handler sleeps before it replies, so the window must cover it.
    delay = 0.0
    if hold_ms is not None:
        delay = max(delay, hold_ms / 1000.0)
    if duration_ms is not None:
        delay = max(delay, duration_ms / 1000.0)
    return max(float(timeout), 2.0 + delay)


def _run_capture(command: str, port: str | None, log: Path,
                 timeout: float) -> tuple[int, str, str | None]:
    """Run capture_log and return (exit, combined stdout, error)."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    argv = [sys.executable, str(CAPTURE), "--seconds", "%g" % timeout,
            "--at", command, "--out", str(log)]
    if port:
        argv += ["--port", port]
    try:
        done = subprocess.run(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", timeout=timeout + 20.0, env=env,
        )
    except subprocess.TimeoutExpired:
        return 2, "", "capture_log did not return within %.0fs" % (timeout + 20.0)
    return done.returncode, done.stdout or "", None


def _after_sent(text: str, command: str) -> str | None:
    marker = "[capture] sent " + command
    at = text.rfind(marker)
    if at < 0:
        return None
    return text[at + len(marker):]


def _evaluate(text: str, command: str, success: str,
              expect: str | None) -> tuple[bool, str]:
    after = _after_sent(text, command)
    if after is None:
        return False, "capture_log did not report sending the AT command"
    if success not in after:
        tail = [line.strip() for line in after.splitlines() if line.strip()][-8:]
        return False, "device did not confirm %r; tail: %s" % (success, " | ".join(tail))
    if expect and expect not in after:
        return False, "expected log text %r did not appear after the command" % expect
    return True, ""


def _print_result(result: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    elif result.get("ok"):
        print("OK %s%s%s" % (
            result.get("action", ""),
            (" " + result["command"]) if result.get("command") else "",
            (" log=" + result["log"]) if result.get("log") else "",
        ))
    else:
        print("ERROR %s" % result.get("message", "failed"), file=sys.stderr)
    return int(result.get("exit_code", 0))


def _fail(action: str, code: int, message: str, *, as_json: bool,
          **extra) -> int:
    result = {"schema": SCHEMA, "ok": False, "action": action,
              "exit_code": code, "message": message}
    result.update(extra)
    return _print_result(result, as_json)


def _gesture(args, action: str) -> int:
    stack = args.stack
    coords = (args.x, args.y) if action == "tap" else (
        args.x, args.y, args.x2, args.y2
    )
    try:
        _validate_gesture(stack, action, args.x, args.y,
                          x2=getattr(args, "x2", None),
                          y2=getattr(args, "y2", None),
                          hold_ms=getattr(args, "hold_ms", None),
                          duration_ms=getattr(args, "duration_ms", None))
        command = _command(stack, action, args.x, args.y,
                           x2=getattr(args, "x2", None), y2=getattr(args, "y2", None),
                           hold_ms=getattr(args, "hold_ms", None),
                           duration_ms=getattr(args, "duration_ms", None))
        success = _success_ack(stack, action, args.x, args.y,
                               x2=getattr(args, "x2", None), y2=getattr(args, "y2", None),
                               hold_ms=getattr(args, "hold_ms", None),
                               duration_ms=getattr(args, "duration_ms", None))
        log = _new_log_path(args.log, action)
    except BenchError as bad:
        return _fail(action, 2, str(bad), as_json=args.json)

    if args.dry_run:
        return _print_result({
            "schema": SCHEMA, "ok": True, "action": action, "stack": stack,
            "command": command, "expected_ack": success,
            "expected_log": args.expect, "log": str(log), "exit_code": 0,
        }, args.json)

    seconds = _capture_seconds(args.timeout, hold_ms=getattr(args, "hold_ms", None),
                               duration_ms=getattr(args, "duration_ms", None))
    rc, text, err = _run_capture(command, args.port, log, seconds)
    if err:
        return _fail(action, 2, err, as_json=args.json,
                     command=command, log=str(log))
    if args.verbose:
        print(text, file=sys.stderr)
    if rc != 0:
        return _fail(action, 2, "capture failed; see log or replug the board",
                     as_json=args.json, command=command, log=str(log))
    ok, why = _evaluate(text, command, success, args.expect)
    if not ok:
        return _fail(action, 1, why, as_json=args.json,
                     command=command, log=str(log))
    return _print_result({
        "schema": SCHEMA, "ok": True, "action": action, "stack": stack,
        "command": command, "expected_ack": success, "expected_log": args.expect,
        "log": str(log), "exit_code": 0,
    }, args.json)


def _health(args) -> int:
    log = _new_log_path(None, "health")
    if args.dry_run:
        return _print_result({
            "schema": SCHEMA, "ok": True, "action": "health",
            "command": "AT", "log": str(log), "exit_code": 0,
        }, args.json)
    rc, text, err = _run_capture("AT", args.port, log, args.timeout)
    if err:
        return _fail("health", 2, err, as_json=args.json, log=str(log))
    after = _after_sent(text, "AT")
    if rc != 0:
        return _fail("health", 2, "port did not open or stopped draining writes",
                     as_json=args.json, log=str(log))
    if after is None or re.search(r"(?m)^OK\s*$", after) is None:
        return _fail("health", 2, "AT did not answer OK", as_json=args.json,
                     log=str(log))
    return _print_result({
        "schema": SCHEMA, "ok": True, "action": "health", "command": "AT",
        "log": str(log), "exit_code": 0,
    }, args.json)


def _shot(args) -> int:
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    timeout = args.timeout if args.timeout is not None else (90.0 if args.scale == 1 else 30.0)
    argv = [sys.executable, str(SCREEN_SHOT), "--out", str(out),
            "--scale", str(args.scale), "--timeout", "%g" % timeout]
    if args.port:
        argv += ["--port", args.port]
    if args.zoom is not None:
        argv += ["--zoom", str(args.zoom)]
    if args.keep_text:
        argv += ["--keep-text", args.keep_text]
    if args.dry_run:
        return _print_result({
            "schema": SCHEMA, "ok": True, "action": "shot", "command": " ".join(argv),
            "out": str(out), "scale": args.scale, "exit_code": 0,
        }, args.json)
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        done = subprocess.run(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", timeout=timeout + 20.0, env=env,
        )
    except subprocess.TimeoutExpired:
        return _fail("shot", 2, "screen_shot did not return within %.0fs" % (timeout + 20.0),
                     as_json=args.json, out=str(out))
    if args.verbose:
        print(done.stdout or "", file=sys.stderr)
    if done.returncode != 0:
        width = 1 if done.returncode == 1 else 2
        return _fail("shot", width, (done.stdout or "screenshot failed").strip(),
                     as_json=args.json, out=str(out))
    return _print_result({
        "schema": SCHEMA, "ok": True, "action": "shot", "out": str(out),
        "scale": args.scale, "exit_code": 0,
    }, args.json)


_STEP_KEYS = {
    "health": ({"action", "timeout"}, {"action"}),
    "tap": ({"action", "x", "y", "hold_ms", "timeout", "expect"},
            {"action", "x", "y"}),
    "swipe": ({"action", "x", "y", "x2", "y2", "duration_ms", "timeout", "expect"},
              {"action", "x", "y", "x2", "y2"}),
    "shot": ({"action", "out", "scale", "timeout", "zoom", "keep_text"},
             {"action", "out"}),
}


def _positive_number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise BenchError("%s must be a positive number" % name)
    return float(value)


def _scenario_int(value, name: str, *, minimum: int | None = None,
                 maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BenchError("%s must be an integer" % name)
    if minimum is not None and value < minimum:
        raise BenchError("%s must be >= %d" % (name, minimum))
    if maximum is not None and value > maximum:
        raise BenchError("%s must be <= %d" % (name, maximum))
    return value


def _validate_scenario_step(step, stack: str, index: int) -> None:
    where = "steps[%d]" % index
    if not isinstance(step, dict):
        raise BenchError("%s must be an object" % where)
    action = step.get("action")
    if action not in _STEP_KEYS:
        raise BenchError("%s.action must be health, tap, swipe or shot" % where)
    allowed, required = _STEP_KEYS[action]
    missing = sorted(required - set(step))
    extra = sorted(set(step) - allowed)
    if missing:
        raise BenchError("%s missing: %s" % (where, ", ".join(missing)))
    if extra:
        raise BenchError("%s has unknown fields: %s" % (where, ", ".join(extra)))
    if "timeout" in step:
        _positive_number(step["timeout"], where + ".timeout")
    if action == "health":
        return
    if action == "shot":
        if not isinstance(step["out"], str) or not step["out"].strip():
            raise BenchError("%s.out must be a non-empty path" % where)
        if "scale" in step:
            _scenario_int(step["scale"], where + ".scale", minimum=1, maximum=4)
        if "zoom" in step:
            _scenario_int(step["zoom"], where + ".zoom", minimum=0, maximum=4)
        if "keep_text" in step and (not isinstance(step["keep_text"], str)
                                    or not step["keep_text"].strip()):
            raise BenchError("%s.keep_text must be a non-empty path" % where)
        return
    x = _scenario_int(step["x"], where + ".x", minimum=0)
    y = _scenario_int(step["y"], where + ".y", minimum=0)
    if action == "swipe":
        x2 = _scenario_int(step["x2"], where + ".x2", minimum=0)
        y2 = _scenario_int(step["y2"], where + ".y2", minimum=0)
        duration = step.get("duration_ms")
        if duration is not None:
            _scenario_int(duration, where + ".duration_ms")
        _validate_gesture(stack, action, x, y, x2=x2, y2=y2,
                          duration_ms=duration)
    else:
        hold = step.get("hold_ms")
        if hold is not None:
            _scenario_int(hold, where + ".hold_ms")
        _validate_gesture(stack, action, x, y, hold_ms=hold)
    if "expect" in step and (not isinstance(step["expect"], str)
                             or not step["expect"]):
        raise BenchError("%s.expect must be a non-empty string" % where)


def _load_scenario(path: Path) -> dict:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BenchError("cannot read scenario %s: %s" % (path, exc)) from exc
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BenchError("scenario is not valid JSON: %s" % exc) from exc
    if not isinstance(document, dict):
        raise BenchError("scenario root must be an object")
    allowed = {"schema", "stack", "steps"}
    missing = sorted({"schema", "stack", "steps"} - set(document))
    extra = sorted(set(document) - allowed)
    if missing:
        raise BenchError("scenario missing: %s" % ", ".join(missing))
    if extra:
        raise BenchError("scenario has unknown fields: %s" % ", ".join(extra))
    if document["schema"] != SCENARIO_SCHEMA:
        raise BenchError("scenario.schema must be %r" % SCENARIO_SCHEMA)
    stack = document["stack"]
    if stack not in ("lvgl", "ui-core"):
        raise BenchError("scenario.stack must be lvgl or ui-core")
    steps = document["steps"]
    if not isinstance(steps, list) or not steps:
        raise BenchError("scenario.steps must be a non-empty list")
    for index, step in enumerate(steps):
        _validate_scenario_step(step, stack, index)
    return document


def _scenario_step_argv(step: dict, stack: str, port: str | None,
                         dry_run: bool, verbose: bool) -> list[str]:
    action = step["action"]
    argv = [sys.executable, str(Path(__file__).resolve()), "--json", action]
    if action == "health":
        pass
    elif action == "tap":
        argv += [str(step["x"]), str(step["y"]), "--stack", stack]
        if "hold_ms" in step:
            argv += ["--hold-ms", str(step["hold_ms"])]
    elif action == "swipe":
        argv += [str(step["x"]), str(step["y"]),
                 str(step["x2"]), str(step["y2"]), "--stack", stack]
        if "duration_ms" in step:
            argv += ["--duration-ms", str(step["duration_ms"])]
    elif action == "shot":
        argv += ["--out", str(step["out"])]
        if "scale" in step:
            argv += ["--scale", str(step["scale"])]
        if "zoom" in step:
            argv += ["--zoom", str(step["zoom"])]
        if "keep_text" in step:
            argv += ["--keep-text", str(step["keep_text"])]
    if "timeout" in step:
        argv += ["--timeout", "%g" % step["timeout"]]
    if "expect" in step:
        argv += ["--expect", step["expect"]]
    if port:
        argv += ["--port", port]
    if dry_run:
        argv.append("--dry-run")
    if verbose:
        argv.append("--verbose")
    return argv


def _run_one(argv: list[str], timeout_s: float) -> dict:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    timed_out = False
    try:
        done = subprocess.run(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace", timeout=timeout_s, env=env,
        )
        stdout, stderr, rc = done.stdout or "", done.stderr or "", done.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        rc = 2
        timed_out = True
    if stderr.strip():
        print(stderr, file=sys.stderr, end="" if stderr.endswith("\n") else "\n")
    try:
        result = json.loads(stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        result = {
            "schema": SCHEMA, "ok": False, "action": "step", "exit_code": rc,
            "message": ("child timed out" if timed_out else
                        "child did not return one JSON object"),
            "stdout": stdout[-2000:],
        }
    return result


def _run_scenario(args) -> int:
    path = Path(args.file)
    try:
        scenario = _load_scenario(path)
    except BenchError as bad:
        return _fail("run", 2, str(bad), as_json=args.json, scenario=str(path))
    stack = scenario["stack"]
    steps_out = []
    exit_code = 0
    for index, step in enumerate(scenario["steps"]):
        argv = _scenario_step_argv(step, stack, args.port, args.dry_run, args.verbose)
        action = step["action"]
        if action == "shot":
            base_timeout = float(step.get("timeout") or
                                 (90.0 if step.get("scale", 2) == 1 else 30.0))
        else:
            base_timeout = max(5.0, float(step.get("timeout", 5.0)))
            if action in ("tap", "swipe"):
                base_timeout += max(step.get("hold_ms", 0),
                                    step.get("duration_ms", 0)) / 1000.0
        child_timeout = max(60.0, base_timeout + 60.0)
        result = _run_one(argv, child_timeout)
        result = dict(result, step=index, action=step["action"])
        steps_out.append(result)
        if not result.get("ok"):
            exit_code = int(result.get("exit_code") or 1)
            break
    ok = exit_code == 0 and len(steps_out) == len(scenario["steps"])
    report = {
        "schema": SCHEMA, "action": "run", "ok": ok,
        "exit_code": 0 if ok else (exit_code or 1),
        "scenario": str(path), "stack": stack, "steps": steps_out,
    }
    if not ok:
        failed = next((s for s in steps_out if not s.get("ok")), steps_out[-1] if steps_out else {})
        report["message"] = "step %s failed: %s" % (
            failed.get("step", "?"), failed.get("message", "not confirmed"))
    if args.report:
        report_path = Path(args.report)
    elif args.dry_run:
        report_path = None
    else:
        report_path = DEFAULT_ARTIFACTS / ("run-%s.json" % _timestamp())
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        report["report"] = str(report_path)
    return _print_result(report, args.json)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", action="store_true", help="print one JSON object")
    sub = p.add_subparsers(dest="command", required=True)

    def common(x):
        x.add_argument("--port", help="serial port; default: find %r" % AT_PORT_DESC)
        x.add_argument("--dry-run", action="store_true", help="show the plan; do not open a port")
        x.add_argument("--verbose", action="store_true", help="print child output to stderr")
        x.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                       help="print one JSON object")

    h = sub.add_parser("health", help="send plain AT and require OK")
    common(h)
    h.add_argument("--timeout", type=float, default=5.0)
    h.set_defaults(handler=_health)

    t = sub.add_parser("tap", help="tap or hold one point")
    common(t)
    t.add_argument("x", type=int)
    t.add_argument("y", type=int)
    t.add_argument("--stack", choices=("lvgl", "ui-core"), required=True)
    t.add_argument("--hold-ms", type=int)
    t.add_argument("--timeout", type=float, default=5.0)
    t.add_argument("--log")
    t.add_argument("--expect", help="text that must appear in the log after the command")
    t.set_defaults(handler=lambda a: _gesture(a, "tap"))

    s = sub.add_parser("swipe", help="drag between two points")
    common(s)
    s.add_argument("x", type=int)
    s.add_argument("y", type=int)
    s.add_argument("x2", type=int)
    s.add_argument("y2", type=int)
    s.add_argument("--stack", choices=("lvgl", "ui-core"), required=True)
    s.add_argument("--duration-ms", type=int)
    s.add_argument("--timeout", type=float, default=5.0)
    s.add_argument("--log")
    s.add_argument("--expect")
    s.set_defaults(handler=lambda a: _gesture(a, "swipe"))

    sh = sub.add_parser("shot", help="capture one verified frame as PNG")
    common(sh)
    sh.add_argument("--out", required=True)
    sh.add_argument("--scale", type=int, choices=(1, 2, 3, 4), default=2)
    sh.add_argument("--timeout", type=float)
    sh.add_argument("--zoom", type=int, choices=(0, 1, 2, 3, 4))
    sh.add_argument("--keep-text")
    sh.set_defaults(handler=_shot)

    r = sub.add_parser("run", help="run a JSON scenario of existing actions")
    common(r)
    r.add_argument("--file", required=True, help="scenario JSON file")
    r.add_argument("--report", help="write the aggregate JSON result here")
    r.set_defaults(handler=_run_scenario)
    return p


def selftest() -> int:
    assert _command("lvgl", "tap", 180, 294) == "AT+TOUCH=180,294"
    assert _command("lvgl", "tap", 180, 294, hold_ms=1500) == "AT+TOUCH=180,294,1500"
    assert _command("ui-core", "tap", 180, 294) == "AT+UI=tap,180,294"
    assert _command("lvgl", "swipe", 1, 2, x2=3, y2=4) == "AT+SWIPE=1,2,3,4"
    assert _command("ui-core", "swipe", 1, 2, x2=3, y2=4) == "AT+UI=slide,1,2,3,4"
    assert _success_ack("lvgl", "tap", 180, 294, hold_ms=1500) == "+TOUCH: 180,294 hold 1500 ms"
    assert _success_ack("ui-core", "swipe", 1, 2, x2=3, y2=4) == "+UI: slide queued"
    for stack in ("lvgl", "ui-core"):
        for action in ("tap", "swipe"):
            _validate_gesture(stack, action, 1, 2, x2=3, y2=4)
    bad_cases = (
        dict(stack="ui-core", action="tap", x=180, y=294, hold_ms=10),
        dict(stack="ui-core", action="swipe", x=1, y=2, x2=3, y2=4,
             duration_ms=100),
    )
    for bad in bad_cases:
        try:
            _validate_gesture(**bad)
        except BenchError:
            pass
        else:
            raise AssertionError("invalid gesture accepted: %r" % (bad,))
    command = "AT+TOUCH=180,294"
    text = ("[capture] sent " + command + "\n"
            "+TOUCH: 180,294 hold 80 ms\n"
            "OK\n[menu] page_shown\n")
    assert _evaluate(text, command, "+TOUCH: 180,294 hold 80 ms", "[menu] page_shown")[0]
    assert not _evaluate(text, command, "+TOUCH: 180,294 hold 80 ms", "missing")[0]
    before_only = ("[menu] page_shown\n[capture] sent " + command + "\n"
                   "+TOUCH: 180,294 hold 80 ms\nOK\n")
    assert _evaluate(before_only, command, "+TOUCH: 180,294 hold 80 ms",
                     "[menu] page_shown")[0] is False
    assert not _evaluate("[capture] sent AT\nOK\n", "AT+TOUCH=1,2",
                         "+TOUCH: 1,2 hold 80 ms", None)[0]
    assert _capture_seconds(5, hold_ms=5000, duration_ms=None) >= 7
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "scenario.json"
        path.write_text(json.dumps({
            "schema": SCENARIO_SCHEMA,
            "stack": "lvgl",
            "steps": [
                {"action": "health"},
                {"action": "tap", "x": 1, "y": 2, "expect": "state"},
                {"action": "shot", "out": "frame.png"},
            ],
        }), encoding="utf-8")
        scenario = _load_scenario(path)
        assert scenario["stack"] == "lvgl" and len(scenario["steps"]) == 3
        argv = _scenario_step_argv(scenario["steps"][1], "lvgl", None, True, False)
        assert argv[-1] == "--dry-run" and "--expect" in argv
        assert "--stack" in argv and argv[argv.index("--stack") + 1] == "lvgl"
        for bad in (
            {"schema": SCENARIO_SCHEMA, "stack": "ui-core",
             "steps": [{"action": "tap", "x": 1, "y": 2, "hold_ms": 10}]},
            {"schema": SCENARIO_SCHEMA, "stack": "lvgl",
             "steps": [{"action": "tap", "x": 1, "y": 2, "unknown": 1}]},
            {"schema": SCENARIO_SCHEMA, "stack": "lvgl", "steps": []},
        ):
            bad_path = Path(folder) / "bad.json"
            bad_path.write_text(json.dumps(bad), encoding="utf-8")
            try:
                _load_scenario(bad_path)
            except BenchError:
                pass
            else:
                raise AssertionError("invalid scenario accepted: %r" % (bad,))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if getattr(args, "timeout", None) is not None and args.timeout <= 0:
        return _fail(args.command, 2, "--timeout must be positive",
                     as_json=args.json)
    try:
        return args.handler(args)
    except BenchError as bad:
        return _fail(args.command, 2, str(bad), as_json=args.json)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    sys.exit(main())
