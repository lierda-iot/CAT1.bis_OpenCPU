#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Explicit, read-only local Codex reviewer adapter for expert handoffs.

This adapter only runs the reviewer role. It never writes product files or
records a review verdict; the caller must inspect the returned response and
record the phase with the packet, session ID and executor metadata.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

TOOLS_ROOT = Path(__file__).resolve().parents[1]
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))
import evidence
import expert_flow

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = "lsdk-expert-dispatch-run/1"
ADAPTER = "codex-reviewer"
MAX_RETRIES = 2
DEFAULT_TIMEOUT = 900


class DispatchError(ValueError):
    pass


def _iso_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _packet(root, packet_path):
    path, document = expert_flow._read_unique_document(
        root, packet_path, "expert handoff packet", 1024 * 1024)
    slug = document.get("run")
    if document.get("to_role") != "reviewer":
        raise DispatchError("codex-reviewer only accepts reviewer handoff packets")
    if not isinstance(slug, str):
        raise DispatchError("review packet has no run ID")
    proof = expert_flow._verified_handoff_packet(root, path, slug, "reviewer",
                                                  expert_flow.load_state(root, slug))
    return path, document, proof


def _prompt(document):
    return "\n".join((
        "You are the read-only reviewer for this LSDK expert handoff.",
        "Inspect the current repository against the supplied spec, build identity, revisions,",
        "role contract, allowed paths, and completion conditions. Do not edit files, run builds,",
        "flash devices, access serial ports, or claim checks you did not perform.",
        "Return a concise review. If implementation issues exist, list concrete blocking or",
        "advisory findings with repository-relative paths and actionable next steps.",
        "Do not claim PASS on behalf of the state machine; the caller records the result.",
        "\nValidated handoff packet (JSON):",
        json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2),
        "",
    ))


def command(codex_executable):
    """Return the fixed argv for the only supported adapter profile."""
    return [codex_executable, "exec", "--config", 'approval_policy="never"',
            "--sandbox", "read-only", "--ephemeral", "--no-subagents", "--json", "-"]


def find_codex():
    """Resolve native executable wrappers, including npm's Windows PowerShell shim."""
    found = shutil.which("codex")
    if found:
        return found
    if os.name == "nt":
        for suffix in (".exe", ".cmd", ".bat", ".ps1"):
            found = shutil.which("codex" + suffix)
            if found:
                return found
    return None


def _invoke_windows_wrapper(argv, prompt, timeout, root, *, shell):
    """Supervise npm's wrapper and the Node/native descendants as one tree."""
    command_line = subprocess.list2cmdline(argv) if shell else argv
    process = subprocess.Popen(command_line, cwd=root, shell=shell,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                               errors="replace", env=dict(os.environ,
                                   PYTHONDONTWRITEBYTECODE="1"),
                               creationflags=getattr(subprocess,
                                   "CREATE_NEW_PROCESS_GROUP", 0))
    try:
        output, _ = process.communicate(input=prompt, timeout=timeout)
    except subprocess.TimeoutExpired as timed_out:
        # The npm .cmd/.ps1 shim starts Node, then the native executable. Ending
        # only the shell leaves descendants holding pipes and the worktree open.
        try:
            killed = subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace",
                                    timeout=15, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            killed = subprocess.CompletedProcess(["taskkill.exe"], 127, str(exc))
        try:
            output, _ = process.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            output, _ = process.communicate(timeout=10)
        partial = output or timed_out.output or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", errors="replace")
        if killed.returncode != 0:
            partial += "\nWindows process-tree cleanup returned %d: %s\n" % (
                killed.returncode, (killed.stdout or "").strip())
        raise subprocess.TimeoutExpired(argv, timeout, output=partial)
    return subprocess.CompletedProcess(argv, process.returncode, output)


def _invoke(argv, prompt, timeout, root):
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    windows_batch = os.name == "nt" and argv[0].lower().endswith((".cmd", ".bat"))
    windows_powershell = os.name == "nt" and argv[0].lower().endswith(".ps1")
    if windows_powershell:
        powershell = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"
        argv = [powershell, "-NoProfile", "-File"] + list(argv)
        return _invoke_windows_wrapper(argv, prompt, timeout, root, shell=False)
    if windows_batch:
        return _invoke_windows_wrapper(argv, prompt, timeout, root, shell=True)
    return subprocess.run(subprocess.list2cmdline(argv) if windows_batch else argv,
                          cwd=root, shell=windows_batch, input=prompt, text=True, encoding="utf-8",
                          errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, check=False, env=environment)


def _atomic_text(path, value):
    temporary = path.with_name(path.name + ".%s.tmp" % uuid.uuid4().hex)
    try:
        temporary.write_text(value, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def run(root, packet_path, *, output_dir=None, retries=0, timeout=DEFAULT_TIMEOUT,
        execute=False, _runner=None, now=None):
    """Run one explicit reviewer handoff with bounded, recorded attempts.

    No CLI process starts unless execute=True. Retries are opt-in (0..2), and
    every invocation gets its own scrubbed log. A successful CLI exit is only
    an adapter response, never a review PASS.
    """
    root = Path(root).resolve()
    if type(retries) is not int or not 0 <= retries <= MAX_RETRIES:
        raise DispatchError("retries must be an integer from 0 to %d" % MAX_RETRIES)
    if type(timeout) not in (int, float) or not 0 < timeout <= 3600:
        raise DispatchError("timeout must be greater than zero and at most 3600 seconds")
    path, document, proof = _packet(root, packet_path)
    session_id = "codex-" + uuid.uuid4().hex
    directory = (Path(output_dir) if output_dir else
                 Path("out/expert") / document["run"] / "dispatch" /
                 document["dispatch_id"] / session_id)
    target_dir = expert_flow._inside(root, directory, must_exist=False, allow_dir=True)
    if not target_dir.is_relative_to((root / "out" / "expert" / document["run"] / "dispatch").resolve()):
        raise DispatchError("dispatch output must stay under out/expert/<run>/dispatch/")
    target_dir.mkdir(parents=True, exist_ok=True)
    if any(target_dir.iterdir()):
        raise DispatchError("dispatch output directory already contains a previous attempt")

    codex = find_codex() if execute else "codex"
    if execute and _runner is None and codex is None:
        raise DispatchError("codex CLI was not found on PATH")
    argv = command(codex or "codex")
    prompt = _prompt(document)
    attempts = []
    if execute:
        for number in range(1, retries + 2):
            started = _iso_now()
            exit_code, category, output = 0, "completed", ""
            try:
                process = (_runner(argv, prompt, timeout) if _runner else
                           _invoke(argv, prompt, timeout, root))
                exit_code = process.returncode
                output = process.stdout or ""
                if exit_code != 0:
                    category = "adapter_error"
            except subprocess.TimeoutExpired as exc:
                raw = exc.stdout or ""
                output = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
                output += "\nCodex reviewer timed out.\n"
                exit_code, category = -1, "infra_error"
            except OSError as exc:
                output = str(exc)
                exit_code, category = -2, "env_error"
            log = target_dir / ("attempt-%d.jsonl" % number)
            _atomic_text(log, evidence.scrub(output, root))
            attempts.append({"attempt": number, "started_at": started, "finished_at": _iso_now(),
                             "exit_code": exit_code, "category": category,
                             "argv": [Path(argv[0]).name] +
                                     [evidence.scrub(item, root) for item in argv[1:]],
                             "log": evidence.artifact(log, root, "adapter-output")})
            if category == "completed":
                break
            if category == "infra_error":
                # Do not retry a timed-out external process; the host may not yet
                # have confirmed that a platform launcher reaped its child.
                break

    receipt = {"schema": SCHEMA, "adapter": ADAPTER, "run": document["run"],
               "dispatch_id": document["dispatch_id"], "input_sha256": document["input_sha256"],
               "packet": proof["artifact"], "session_id": session_id,
               "status": ("NOT RUN" if not execute else
                          "COMPLETED" if attempts[-1]["category"] == "completed" else "BLOCKED"),
               "max_attempts": retries + 1, "attempts": attempts,
               "automatic_phase_verdict": False, "created_at": _iso_now()}
    output = target_dir / "receipt.json"
    evidence.atomic_json(output, receipt)
    return dict(receipt, receipt=evidence.artifact(output, root, "dispatch-run"))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0],
        epilog="--execute sends the reviewer packet and repository context to the configured Codex CLI/model. "
               "Without --execute this command only validates the packet and writes a NOT RUN receipt.")
    parser.add_argument("--packet", required=True, help="current reviewer packet under out/expert/<run>/")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--execute", action="store_true", help="explicitly invoke the read-only Codex reviewer")
    parser.add_argument("--retries", type=int, default=0, help="additional attempts after failure (0..2)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)
    try:
        result = run(ROOT, args.packet, output_dir=args.output_dir, retries=args.retries,
                     timeout=args.timeout, execute=args.execute)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] in ("COMPLETED", "NOT RUN") else 3
    except (DispatchError, expert_flow.FlowError, evidence.EvidenceError, OSError, ValueError) as exc:
        print("expert_dispatch: %s" % evidence.scrub(exc, ROOT), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
