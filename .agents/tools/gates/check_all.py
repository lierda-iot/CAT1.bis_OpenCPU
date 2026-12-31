#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run every non-hardware gate in one command.

This is the single source of truth for "is the repo green?": the CI required
job (.github/workflows/ci.yml) calls exactly this script, so a local
`python .agents/tools/gates/check_all.py` reproduces the required job bit-for-bit.

What it runs (all host-only, no device needed):
  0. logo-show + codegraph/env-setup skill-script unit tests
  1. skill toolkit structure / version discipline
  2. skill reference integrity (dead links / absolute paths)
  3. context-pack drift (AI_CONTEXT.json matches its sources)
  4. release manifest (release.json matches the tree)
  5. skill-roots sync (projections + bridges not stale)
  6. vibe.py loop-logic unit tests
  7. L0 static autotest (contract + the three gates above, wired as cases)

Exit 0 when every gate passes, 1 when any gate fails, 2 on an argument problem, 3 when
another batch is already running in this checkout (see BatchLock).
A full run also writes out/gates/last.json (lsdk-gates-last/1), so the result can be
read without re-running a ten-minute batch. Every gate's own output is kept at
out/checks/<gate-name>.log; --summary prints one line per gate and --json prints a
machine summary (both name the log path), while the default output is unchanged.
Input snapshots accompany each batch in out/checks/batch-inputs.log. Stability is
bounded to the declared scope, never a hermetic-build claim. The legacy `passed`
count includes zero-exit skips; `verified_passed` excludes them.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # .agents/tools/gates/check_all.py -> repo root

# The gate table lives in .agents/tools/gates/gates.py (one datum per gate) so the four readers of it
# - this batch, .agents/tools/gates/check_gate_inputs.py, .agents/tools/build/check_no_regression_baseline.py
# and .agents/tools/lsdk/gates.py - share one object instead of three different parses of this
# file's source (plan V9, finding F13). Loaded by path, not by module name, so it works
# no matter how this file was started or imported. Sibling-relative on purpose: a copy
# of the pair (as gate_teeth makes) carries its own table instead of reaching for one
# at some other root.
GATE_TABLE_REL = ".agents/tools/gates/gates.py"


def _load_gate_table():
    import importlib.util
    path = Path(__file__).resolve().parent / "gates.py"
    spec = importlib.util.spec_from_file_location("_lsdk_gates", path)
    if spec is None or spec.loader is None:            # pragma: no cover - env problem
        raise RuntimeError("cannot load %s" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_GATE_TABLE = _load_gate_table()
GATES = _GATE_TABLE.GATES
RAILS = _GATE_TABLE.RAILS
gate_scripts = _GATE_TABLE.gate_scripts

GATE_TIMEOUT_S = 600


def _decode(raw):
    """Decode a gate's merged output without ever raising.

    Gates are our own scripts, but they do not all agree on an encoding:
    check_feature_wiring.py prints UTF-8 Chinese while the L0 autotest can
    forward GBK bytes from the bundled toolchain. `text=True` decodes with the
    *locale* codec (GBK on a zh-CN Windows host), so one UTF-8 gate was enough
    to kill the reader thread with `UnicodeDecodeError: 'gbk' codec can't
    decode byte 0x80` (measured 2026-11-02). The exit code stayed correct, but
    the gate's stdout was lost and a traceback was printed - exactly the kind
    of noise that makes a red gate look like an environment fault.

    Try the two encodings this repo actually emits, then fall back to a lossy
    decode: the tail is diagnostic text, and a mangled Chinese line is a far
    better outcome than a missing one."""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _slug(name):
    """Gate name as a filename: `docs conventions` -> `docs-conventions`."""
    return name.lower().replace(" ", "-")


def _write_gate_log(name, text):
    """Write a gate's complete output to out/checks/<slug>.log; return its path.

    A log that cannot be written must not change the verdict, so the failure is a
    warning and the path is still reported (the directory may be read-only).
    """
    relative = "out/checks/%s.log" % _slug(name)
    target = ROOT / relative
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as broken:
        print("[check_all] warning: could not write %s (%s)" % (relative, broken),
              file=sys.stderr)
    return relative


def run_gate(name, argv, env=None):
    """Run one gate, return (ok, seconds, lines, exit_code, log_path).

    env is for gates whose tests are opt-in through an environment variable: without
    a way to say "yes, run the real fixture", those tests skip and the gate reports
    success having replayed nothing.

    `lines` is the complete merged output without blank lines: the caller shows its
    last six and scans all of it for SKIPPED, so a skip printed early is not lost.
    """
    started = time.time()
    run_env = None
    if env:
        run_env = dict(os.environ)
        run_env.update(env)
    try:
        proc = subprocess.run(
            argv, cwd=str(ROOT), capture_output=True, timeout=GATE_TIMEOUT_S,
            env=run_env)
    except subprocess.TimeoutExpired:
        message = "TIMEOUT after %ds" % GATE_TIMEOUT_S
        return False, GATE_TIMEOUT_S, [message], -1, _write_gate_log(name, message + "\n")
    elapsed = time.time() - started
    ok = proc.returncode == 0
    blob = _decode((proc.stdout or b"") + (proc.stderr or b""))
    lines = [ln.rstrip() for ln in blob.splitlines() if ln.strip()]
    return ok, elapsed, lines, proc.returncode, _write_gate_log(name, blob)


FIRST_ERROR_RE = re.compile(r"FAIL|ERROR|DIFFERS|Traceback|TIMEOUT")
ABS_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"'<>|]*")
COM_PORT_RE = re.compile(r"COM\d+", re.IGNORECASE)


def _portable(text):
    """Strip anything that only means something on this machine.

    The batch result is a record other people read, and a record holding
    `C:\\Users\\<someone>\\...` is both useless to them and forbidden by AGENTS.md
    ("records carry repository-relative paths and `COMx`"). Two hundred gate lines is
    exactly the volume that turns a rule into a habit of ignoring it.
    """
    text = text or ""
    for prefix in {str(ROOT), str(ROOT).replace("\\", "/")}:
        text = text.replace(prefix, ".")
    text = ABS_PATH_RE.sub("<external-path>", text)
    return COM_PORT_RE.sub("COMx", text)


def _first_error(tail):
    """The first line that says why a gate failed, or "".

    The tail is the last six non-empty lines; for a Python gate that is a traceback's
    end, and for a checker it is usually the verdict. Searching for the marker catches
    both without parsing either.
    """
    for line in tail:
        if FIRST_ERROR_RE.search(line):
            return _portable(line.strip())[:400]
    return ""


CAUSE_NEXT_RE = re.compile(r"^\s*(?:cause|next)\s*:", re.IGNORECASE)


def _detail_lines(lines, ok):
    """The lines printed for a gate: any `cause:`/`next:` first, then the tail.

    A gate may (not must) say why it failed and what to run next. Those lines are the
    reason someone reads the tail, so they are promoted out of the six-line window
    instead of being pushed out by the gate's own chatter.
    """
    tail = lines[-6:]
    if ok:
        return tail
    promoted = list(dict.fromkeys(line for line in lines if CAUSE_NEXT_RE.match(line)))
    return promoted + [line for line in tail if line not in promoted]


def _unittest_counts(lines):
    totals, skipped = [], []
    for line in lines:
        text = line.strip()
        total = re.match(r"^Ran (\d+) tests? in ", text)
        if total:
            totals.append(int(total.group(1)))
        if text.startswith(("OK (", "FAILED (")):
            count = re.search(r"\bskipped=(\d+)", text)
            if count:
                skipped.append(int(count.group(1)))
    return {"ran": sum(totals), "skipped": sum(skipped)} if totals else None


def _gate_script(argv):
    """The repository script a gate runs, as a root-relative posix path, or ""."""
    for argument in argv:
        text = str(argument).replace("\\", "/")
        if not text.endswith((".py", ".bat", ".cmd")):
            continue
        candidate = Path(text) if Path(text).is_absolute() else ROOT / text
        if candidate.exists():
            return _portable(text)
    return ""


def _stamp():
    """Timezone-aware: a batch result read from another machine must be comparable."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


LOCK_WAIT_S = 30          # how long to wait for the other batch before giving up
LOCK_POLL_S = 0.5
# A batch touches the lock between gates, and no single gate may run longer than
# GATE_TIMEOUT_S, so a lock untouched for twice that belongs to a process that died.
LOCK_STALE_S = 2 * GATE_TIMEOUT_S


def lock_path():
    """`.git/check_all.lock`, or `out/check_all.lock` outside a checkout.

    Inside `.git` because a lock is state, not a deliverable: it must not appear in
    `git status`, and it must not be swept by whatever cleans `out/`.
    """
    git = ROOT / ".git"
    return (git if git.is_dir() else ROOT / "out") / "check_all.lock"


class BatchLock:
    """One batch at a time per checkout.

    Two people (or two agents) running the batch in the same tree do not just get
    slower results - they get *wrong* ones. Measured 2026-11-30 16:12: one session was
    editing `ui_page.c` while the other ran the batch, `sim build` failed on a symbol
    that did not exist yet, and thirteen simulator gates went red in five seconds. The
    same gate was green two minutes later. A batch that fails because someone else was
    typing is worse than no batch: it teaches people to re-run until green.

    Creation is O_EXCL, so two processes cannot both win. A crashed batch leaves a file
    behind, so an untouched lock expires - the alternative is a lockout that only a
    human with `rm` can clear.
    """

    def __init__(self, path=None, wait=LOCK_WAIT_S, stale=LOCK_STALE_S,
                 poll=LOCK_POLL_S):
        self.path = Path(path) if path else lock_path()
        self.wait = wait
        self.stale = stale
        self.poll = poll
        self.held = False

    def holder(self):
        """{"pid", "at", "scope"} of whoever holds it, or {} when unreadable."""
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def is_stale(self):
        """Old enough that whoever wrote it is gone (a batch touches it per gate)."""
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:
            return False
        return age > self.stale

    def acquire(self, scope=""):
        """True when this process now holds the lock; False when someone else does."""
        payload = json.dumps({"pid": os.getpid(), "at": _stamp(), "scope": scope},
                             ensure_ascii=False)
        deadline = time.time() + self.wait
        announced = False
        while True:
            try:
                handle = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if self.is_stale():
                    self._discard()
                    continue
                if time.time() >= deadline:
                    return False
                if not announced:
                    old = self.holder()
                    print("[lock] waiting for %s (pid %s, %s, scope %s); up to %.0fs"
                          % (self.path, old.get("pid", "?"), old.get("at", "?"),
                             old.get("scope", "?"), self.wait), file=sys.stderr)
                    announced = True
                time.sleep(self.poll)
                continue
            except OSError as broken:
                # A checkout on a read-only volume cannot lock, and must not be unable
                # to run the batch because of it.
                print("[lock] warning: cannot create %s (%s); running unlocked"
                      % (self.path, broken), file=sys.stderr)
                self.held = False
                return True
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(payload + "\n")
            self.held = True
            return True

    def touch(self):
        """Say "still alive". Called between gates; a long gate is covered by `stale`."""
        if not self.held:
            return
        try:
            os.utime(self.path, None)
        except OSError:
            pass

    def release(self):
        if self.held:
            self._discard()
            self.held = False

    def _discard(self):
        try:
            self.path.unlink()
        except OSError:
            pass


def write_last(payload, path=None):
    """Write the batch result atomically. A failure here must not change the verdict.

    `ask` and `why` are useful without it and broken by a batch that dies on a
    read-only checkout, so an unwritable `out/` downgrades the review ability and
    nothing else: no exception, no new exit code.
    """
    target = Path(path) if path else (ROOT / "out" / "gates" / "last.json")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        temporary.replace(target)
    except OSError as broken:
        print("[check_all] warning: could not write %s (%s)" % (target, broken),
              file=sys.stderr)
        return None
    return target


INPUT_LIMIT_BYTES = 4 * 1024 * 1024
INPUT_EXCLUDED_PREFIXES = ("out/", "dist/", "tools/toolchain/", "tools/msys64/",
                           "tools/flashtools/FlashToolCLI_V")
INPUT_ARCHIVES = (".7z", ".zip", ".tar", ".gz", ".xz", ".rar")
INPUT_SOURCE_SUFFIXES = {".c", ".h", ".cc", ".cpp", ".hpp", ".s", ".asm", ".py",
                         ".json", ".mk", ".ld", ".ini", ".toml", ".yaml", ".yml", ".md"}


def _input_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()


def capture_inputs(gates):
    """Snapshot bounded working-tree inputs, not an isolated or hermetic build."""
    snapshot = {
        "at": _stamp(), "files": {}, "errors": [], "configuration": [],
        "registry": {"path": GATE_TABLE_REL, "registered": GATES, "selected": gates,
                     "rails": RAILS},
        "tools": {"python": {"version": _portable(sys.version), "implementation": sys.implementation.name,
                             "executable_name": Path(sys.executable).name}},
        "generated_provenance": {},
        "coverage": {
            "complete": False,
            "scope": "git cached + nonignored untracked working-tree files",
            "excluded_prefixes": list(INPUT_EXCLUDED_PREFIXES) + ["gccout*/"],
            "excluded_archives": list(INPUT_ARCHIVES), "max_bytes": INPUT_LIMIT_BYTES,
            "max_bytes_applies_to": "non-source files",
            "unbounded_source_suffixes": sorted(INPUT_SOURCE_SUFFIXES),
            "omitted": {},
            "limitations": ["ignored untracked files and generated out are not inventoried",
                            "excluded paths/archives and oversized non-source files are not content-hashed",
                            "external tools, packages, environment and binaries are not pinned",
                            "changes restored between snapshots cannot be detected",
                            "existing generation metadata is recorded, not certified"],
        },
    }
    snapshot["registry"] = json.loads(_portable(json.dumps(snapshot["registry"])))
    try:
        listing = subprocess.run(["git", "ls-files", "--cached", "--others",
                                  "--exclude-standard", "--full-name", "-z"], cwd=ROOT,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 check=True, timeout=30)
        version = subprocess.run(["git", "--version"], cwd=ROOT, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, check=True, timeout=30)
        snapshot["tools"]["git"] = _portable(_decode(version.stdout).strip())
        names = sorted({os.fsdecode(name) for name in listing.stdout.split(b"\0") if name})
    except (OSError, subprocess.SubprocessError) as broken:
        snapshot["errors"].append(_portable("inventory: %s" % broken))
        names = []
    for relative in names:
        path = ROOT / relative
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT.resolve()):
                raise OSError("source path is a symlink or outside the root")
            reason = ("excluded path" if relative.startswith(INPUT_EXCLUDED_PREFIXES) or
                      relative.split("/")[0].startswith("gccout") else
                      "archive" if relative.lower().endswith(INPUT_ARCHIVES) else "")
            source = path.suffix.lower() in INPUT_SOURCE_SUFFIXES
            if not reason and path.stat().st_size > INPUT_LIMIT_BYTES and not source:
                reason = "exceeds max_bytes"
            if reason:
                snapshot["coverage"]["omitted"][relative] = reason
                continue
            initial = path.stat()
            hasher, length = hashlib.sha256(), 0
            metadata_chunks = [] if relative in ("docs/AI_CONTEXT.json", "release.json") else None
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    length += len(chunk)
                    if not source and length > INPUT_LIMIT_BYTES:
                        raise OSError("source changed during snapshot")
                    hasher.update(chunk)
                    if metadata_chunks is not None:
                        metadata_chunks.append(chunk)
            final = path.stat()
            if (length != initial.st_size or
                    (initial.st_size, initial.st_mtime_ns, initial.st_ino) !=
                    (final.st_size, final.st_mtime_ns, final.st_ino)):
                raise OSError("source changed during snapshot")
            snapshot["files"][relative] = {"bytes": length, "sha256": hasher.hexdigest()}
            if relative.startswith(("config/", "rules/")) or relative in (
                    ".gitignore", ".gitattributes", "Makefile", "build.bat", GATE_TABLE_REL):
                snapshot["configuration"].append(relative)
            if relative in ("docs/AI_CONTEXT.json", "release.json"):
                metadata = json.loads(b"".join(metadata_chunks))
                if not isinstance(metadata, dict):
                    raise ValueError("generation metadata must be an object")
                snapshot["generated_provenance"][relative] = {
                    key: metadata[key] for key in ("generator", "repo", "generated_at", "generatedBy")
                    if key in metadata}
        except (OSError, ValueError) as broken:
            snapshot["errors"].append(_portable("%s: %s" % (relative, broken)))
    snapshot["generated_provenance"] = json.loads(
        _portable(json.dumps(snapshot["generated_provenance"])))
    snapshot["sha256"] = _input_digest({key: snapshot[key] for key in (
        "files", "configuration", "registry", "tools", "coverage", "generated_provenance")})
    return snapshot


def compare_inputs(before, after):
    previous, current = before["files"], after["files"]
    stable = not (before["errors"] or after["errors"]) and before["sha256"] == after["sha256"]
    return {"stable": stable, "status": "stable_within_scope" if stable else "input unstable",
            "added": sorted(current.keys() - previous.keys()),
            "removed": sorted(previous.keys() - current.keys()),
            "changed": sorted(name for name in previous.keys() & current.keys()
                              if previous[name] != current[name]),
            "before": before, "after": after}


def select(gates, patterns, always=("sim build",), rails=None):
    """Gates whose name - or rail tag - contains any pattern, plus the build they assume.

    Iterating on one rail meant running all 82 gates: a 568 s round trip to check one
    thing. --only makes the subset runnable, and prepends the build gate because
    every gate that touches build/sim.exe assumes it exists - a cold tree would
    otherwise fail for a reason the caller did not cause.

    A gate can also be reached by a rail tag it is not named for (plan V9 H6): the
    documentation rail used to be invisible to `--only docs` because "doc map" and the
    "sim doc/plan facts" pair do not carry the word. The tags live in .agents/tools/gates/gates.py
    RAILS and are empty for a gate that defines none, so every existing pattern selects
    exactly what it did before.
    """
    if not patterns:
        return list(gates)
    rails = RAILS if rails is None else rails
    chosen = [gate for gate in gates
              if any(pattern in gate[0] or pattern in rails.get(gate[0], ())
                     for pattern in patterns)]
    chosen_names = {gate[0] for gate in chosen}
    missing = [gate for gate in gates
               if gate[0] in always and gate[0] not in chosen_names]
    return missing + chosen


def rail_gaps(gates):
    """Gates that touch the simulator but are invisible to --only sim.

    The fast rail selects by name, so a gate that runs a script under the sim tree
    under some other name is skipped by it - silently, which is the only failure mode
    that matters here: a person iterating on the simulator sees 32 green and never
    learns that their change also broke a gate called "shot golden unit".

    Measured on 2026-11-28: zero such gates, by name or by command. This keeps it that
    way, because the next one will be added by someone who is not thinking about rails.
    """
    gaps = []
    for gate in gates:
        name, command = gate[0], " ".join(gate[1]).replace("\\", "/")
        touches_sim = "L_CT4IT02_1698W/sim" in command
        if touches_sim and "sim" not in name.lower():
            gaps.append((name, command))
    return gaps


def untracked_blocks_clone(untracked, modules, allow):
    """True when the batch must fail because a gate input is not in git.

    Pure so the negative case (a made-up untracked path must go red) is testable
    without touching the tree - plan section 8, "reverse verification".
    """
    return bool(untracked or modules) and not allow


def untracked_gate_scripts():
    """Gate inputs that exist here but are not in git, so a clone cannot run them.

    Two kinds, because fixing only the first does not fix the batch: the script a gate
    names, and the repository modules that script imports. A test script committed
    without its helper still fails on ImportError in a clone.

    The gate table module is audited by name on top of that: this batch imports it
    through importlib with a path, which no `import x` regex can see, yet without it
    the batch cannot even start on a clone (H6 made the table a file of its own).
    """
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import check_gate_inputs
        result = check_gate_inputs.audit(gate_scripts(GATES) + [GATE_TABLE_REL])
    except Exception:                     # noqa: BLE001 - a report must not fail a batch
        return [], []
    return result["untracked"], result["untracked_imports"]


def selftest():
    gates = [("sim build", ["b"]), ("sim build unit", ["u"]), ("sim soak short", ["s"]),
             ("artifact bundle unit", ["a"])]
    assert [gate[0] for gate in select(gates, [])] == [gate[0] for gate in gates]
    picked = select(gates, ["soak"])
    assert [gate[0] for gate in picked] == ["sim build", "sim soak short"], picked
    # The build gate is already selected by a "sim build" pattern: not twice.
    assert [gate[0] for gate in select(gates, ["sim build"])] == \
        ["sim build", "sim build unit"]
    assert select(gates, ["no such gate"]) == [("sim build", ["b"])]
    assert len(select(gates, ["unit"])) == 3

    # Doc rail (H6): a gate tagged "docs" is reachable by --only docs even though its
    # name lacks the word, and the tag does not leak into an unrelated pattern. The
    # fixture passes rails explicitly, so this tests the selector rather than the table.
    tagged = gates + [("doc map", ["d"]), ("context budget", ["c"])]
    rail = {"doc map": ("docs",), "context budget": ("docs",)}
    docs_pick = [gate[0] for gate in select(tagged, ["docs"], rails=rail)]
    assert docs_pick == ["sim build", "doc map", "context budget"], docs_pick
    assert [g[0] for g in select(tagged, ["unit"], rails=rail)] == \
        [g[0] for g in select(gates, ["unit"])], "a docs tag leaked into --only unit"

    # Rail completeness: a gate that runs a simulator script must be findable by name.
    # The fixture uses scripts that exist: this selftest's text is itself an input of
    # the "gate inputs" gate, which would otherwise report the made-up names as missing.
    reachable = [("sim snapshot", ["python",
                                   "examples/L_CT4IT02_1698W/sim/tools/plan_facts.py"]),
                 ("shot golden unit", ["python", "tools/flashtools/flash_cli/shot.py"])]
    assert rail_gaps(reachable) == [], rail_gaps(reachable)
    hidden = reachable + [("shot contract", [
        "python", "examples/L_CT4IT02_1698W/sim/tools/doc_facts.py"])]
    gaps = rail_gaps(hidden)
    assert [name for name, _command in gaps] == ["shot contract"], gaps

    # H3 reverse verification: an untracked gate input must fail the batch by default,
    # a clean tree must not, and --allow-untracked must suppress only that failure.
    # Names carry no tools/ or examples/ prefix on purpose: this selftest's own text is
    # an input of the "gate inputs" gate, so a made-up repo path here would be reported
    # as missing there (the same trap noted above for the rail-completeness fixture).
    assert untracked_blocks_clone([], [], False) is False
    assert untracked_blocks_clone(["made-up.py"], [], False) is True
    assert untracked_blocks_clone([], ["impl.py"], False) is True
    assert untracked_blocks_clone(["made-up.py"], [], True) is False

    # The script list is derived from the in-memory table, not re-parsed from source:
    # every gate's argv is walked, and non-script arguments are ignored.
    fixture = [("a", [sys.executable, "plain.py"]),
               ("b", ["make", "all"]),
               ("c", [sys.executable, "plain.py", "--x"])]
    assert gate_scripts(fixture) == ["plain.py"], gate_scripts(fixture)

    # The batch lock: exclusive, expiring, and releasable on any path out.
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "check_all.lock"
        first = BatchLock(path=path, wait=0)
        assert first.acquire("full") is True
        assert first.holder()["pid"] == os.getpid(), first.holder()
        second = BatchLock(path=path, wait=0)
        assert second.acquire("subset sim") is False, "two batches both took the lock"
        first.release()
        assert not path.exists(), "release left the lock behind"
        # A lock whose owner died must expire, or the checkout is locked out until
        # someone deletes a file they have never heard of. Aged by hand rather than with
        # `stale=0`: "older than zero seconds" is a race with the filesystem's clock, and
        # it failed that way once - a flaky assertion in the very check that guards
        # against flaky batches.
        dead = BatchLock(path=path, wait=0)
        assert dead.acquire("full") is True
        an_hour_ago = time.time() - 3600
        os.utime(path, (an_hour_ago, an_hour_ago))
        stale = BatchLock(path=path, wait=0)
        assert stale.acquire("subset sim") is True, "an expired lock was not replaced"
        assert second.holder()["scope"] == "subset sim", second.holder()
        stale.release()
    _input_selftest()
    print("[check_all] selftest ok")
    return 0


def _input_selftest():
    import io
    from contextlib import redirect_stderr, redirect_stdout
    from unittest.mock import patch

    scenarios = ("added", "removed", "modified", "large_source_modified", "config", "registry",
                 "source_error", "hash_error", "inventory_error", "tool_version", "loaded_registry",
                 "stable", "skipped", "unittest_skipped", "unittest_partial")
    for scenario in scenarios:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            contents = {"sample.c": "same", "twin.c": "same",
                        "config/default.ini": "mode=demo", GATE_TABLE_REL: "GATES=[]",
                        "docs/AI_CONTEXT.json": '{"generator":{"tool":"generator.py"}}',
                        "out/ignored.bin": "output", "vendor.7z": "archive"}
            if scenario == "large_source_modified":
                contents["oversized.c"] = "same" * (INPUT_LIMIT_BYTES // 4 + 1)
            for relative, text in contents.items():
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            inventory = set(contents)
            version = [b"git version fixture-1"]
            fixture = [("fixture", [sys.executable])]

            def fake_git(command, **kwargs):
                if scenario == "inventory_error":
                    raise subprocess.CalledProcessError(1, command, stderr=b"inventory error")
                output = (version[0] if command == ["git", "--version"] else
                          b"\0".join(os.fsencode(name) for name in sorted(inventory)) + b"\0")
                return subprocess.CompletedProcess(command, 0, output, b"")

            def success_gate(*args):
                if scenario == "added":
                    (root / "copy.c").write_text("same", encoding="utf-8")
                    inventory.add("copy.c")
                elif scenario == "removed":
                    (root / "twin.c").unlink()
                elif scenario in ("modified", "config", "registry"):
                    relative = {"modified": "sample.c", "config": "config/default.ini",
                                "registry": GATE_TABLE_REL}[scenario]
                    (root / relative).write_text("diff", encoding="utf-8")
                elif scenario == "large_source_modified":
                    (root / "oversized.c").write_text("diff" * (INPUT_LIMIT_BYTES // 4 + 1),
                                                     encoding="utf-8")
                elif scenario == "tool_version":
                    version[0] = b"git version fixture-2"
                elif scenario == "loaded_registry":
                    fixture.append(("extra", [sys.executable]))
                if scenario in ("unittest_skipped", "unittest_partial"):
                    count = 1 if scenario == "unittest_skipped" else 2
                    return True, 0.01, ["Ran %d tests in 0.001s" % count,
                                        "OK (skipped=1)"], 0, "fixture.log"
                return True, 0.01, ["SKIPPED" if scenario == "skipped" else "ok"], 0, "fixture.log"

            if scenario == "source_error":
                (root / "sample.c").unlink()
            original_open = Path.open

            def checked_open(path, *args, **kwargs):
                if args and args[0] == "rb":
                    assert path not in (root / "out/ignored.bin", root / "vendor.7z")
                    if scenario == "hash_error" and path == root / "sample.c":
                        raise PermissionError("fixture hash read denied")
                return original_open(path, *args, **kwargs)

            stdout, stderr = io.StringIO(), io.StringIO()
            with patch.dict(globals(), ROOT=root, GATES=fixture, RAILS={},
                            run_gate=success_gate, untracked_gate_scripts=lambda: ([], [])), \
                    patch.object(subprocess, "run", side_effect=fake_git), \
                    patch.object(Path, "open", checked_open), \
                    redirect_stdout(stdout), redirect_stderr(stderr):
                code = main(["--no-lock", "--json"])
            stable = scenario in ("stable", "skipped", "unittest_skipped", "unittest_partial")
            assert (code == 0) == stable, (scenario, code, "input drift must fail main")
            assert ("ALL_GATES_PASS" in stderr.getvalue()) == stable, scenario
            summary = json.loads(stdout.getvalue())
            saved = json.loads((root / "out/gates/last.json").read_text(encoding="utf-8"))
            guard = saved["inputs"]
            assert summary["inputs"] == guard, scenario
            assert guard["stable"] == stable, (scenario, guard)
            assert guard["status"] == ("stable_within_scope" if stable else "input unstable")
            assert guard["before"]["coverage"]["complete"] is False
            assert "out/ignored.bin" not in guard["before"]["files"]
            assert not ABS_PATH_RE.search(json.dumps(guard)), scenario
            assert not COM_PORT_RE.search(json.dumps(guard)), scenario
            if scenario != "inventory_error":
                assert "vendor.7z" in guard["before"]["coverage"]["omitted"]
                assert guard["before"]["generated_provenance"]["docs/AI_CONTEXT.json"]["generator"]
            if scenario == "added":
                assert guard["added"] == ["copy.c"], guard
            elif scenario == "removed":
                assert guard["removed"] == ["twin.c"], guard
            elif scenario == "large_source_modified":
                assert guard["changed"] == ["oversized.c"], guard
            elif scenario in ("source_error", "hash_error", "inventory_error"):
                assert guard["before"]["errors"], guard
            elif scenario in ("skipped", "unittest_skipped"):
                assert saved["skipped"] == ["fixture"] and saved["verified_passed"] == 0
                assert saved["gates"][0]["status"] == "SKIPPED"
            if scenario in ("unittest_skipped", "unittest_partial"):
                assert saved["gates"][0]["tests"] == {
                    "ran": 1 if scenario == "unittest_skipped" else 2, "skipped": 1}
                if scenario == "unittest_partial":
                    assert saved["skipped"] == [] and saved["verified_passed"] == 1
            print("[check_all] input selftest %s ok" % scenario)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    # With --json the human log moves to stderr and stdout carries one object. Swapping
    # the stream instead of guarding forty print calls keeps the human rendering
    # byte-identical to what it was before this flag existed - the batch log is read by
    # people every day, and "small refactor of the reporter" is how a log loses a line.
    as_json = "--json" in argv
    as_summary = "--summary" in argv
    # H3: a gate input that is not in git means this batch cannot pass from a clean
    # clone, so it is now a FAIL by default (it used to be a warning, and --strict
    # opted into the failure). --allow-untracked restores the old local-only behaviour
    # for the short window where a new gate script is being written. `--strict` is still
    # accepted, but it is now a no-op because the default already fails.
    allow_untracked = "--allow-untracked" in argv
    real_stdout = sys.stdout
    if "--help" in argv or "-h" in argv:
        # Without this, asking the batch what it accepts runs it: 10 minutes, then a
        # green that answers a question nobody asked.
        print("usage: python .agents/tools/gates/check_all.py [--only PATTERN]... [--list] [--selftest]")
        print("  --only PATTERN  run gates whose name contains it (repeatable);")
        print("                  'sim build' is prepended because every gate needs it")
        print("  --list          print the gate names, one per line")
        print("  --selftest      test selection, locking and input-drift rejection with fixtures")
        print("  --audit-rail    check that --only sim reaches every simulator gate")
        print("  --summary       one line per gate; failures show the tail and log path")
        print("  --json          print a machine summary (same fields, plus log paths)")
        print("  --strict        accepted for backward compatibility; this is now the default")
        print("  --allow-untracked  do not fail when a gate script is not in git (local use)")
        print("  --wait SECONDS  how long to wait for another batch (default %d)"
              % LOCK_WAIT_S)
        print("  --no-lock       run even if another batch holds the lock")
        print("  (no flag)       run all %d gates" % len(GATES))
        return 0
    patterns = [argv[index + 1] for index, word in enumerate(argv)
                if word == "--only" and index + 1 < len(argv)]
    if "--list" in argv:
        for entry in GATES:
            print(entry[0])
        return 0
    if "--selftest" in argv:
        return selftest()
    if "--audit-rail" in argv:
        gaps = rail_gaps(GATES)
        chosen = select(GATES, ["sim"])
        if gaps:
            for name, command in gaps:
                print(f"[rail] '{name}' runs a simulator script but --only sim misses it",
                      file=sys.stderr)
                print(f"       {command[:120]}", file=sys.stderr)
            print(f"[rail] {len(gaps)} gate(s) unreachable by --only sim", file=sys.stderr)
            return 1
        print(f"[rail] --only sim selects {len(chosen)} of {len(GATES)} gates, and every "
              f"gate that runs a simulator script is among them")
        return 0
    gates = select(GATES, patterns)
    (ROOT / "out").mkdir(exist_ok=True)
    lock = None
    if "--no-lock" not in argv:
        wait = LOCK_WAIT_S
        for index, word in enumerate(argv):
            if word == "--wait" and index + 1 < len(argv):
                try:
                    wait = max(0, int(argv[index + 1]))
                except ValueError:
                    print("[lock] --wait needs a number of seconds", file=sys.stderr)
                    return 2
        scope = "subset %s" % " ".join(patterns) if patterns else "full"
        lock = BatchLock(wait=wait)
        if not lock.acquire(scope):
            old = lock.holder()
            print("[lock] another batch is running in this checkout: pid %s since %s "
                  "(scope %s). Nothing was run; %s"
                  % (old.get("pid", "?"), old.get("at", "?"), old.get("scope", "?"),
                     lock.path), file=sys.stderr)
            print("[lock] wait for it, pass --wait SECONDS, or --no-lock if you know "
                  "the two runs cannot collide", file=sys.stderr)
            return 3
    if as_json:
        # Only now: --list and --selftest answer on stdout and are not a batch.
        sys.stdout = sys.stderr
    if patterns:
        print("== check_all: %d of %d gates, --only %s =="
              % (len(gates), len(GATES), " ".join(repr(p) for p in patterns)))
    else:
        print("== check_all: %d gates (cwd=%s) ==" % (len(gates), ROOT))
    passed = 0
    skipped = []
    timings = []
    results = []
    outcomes = []
    try:
        inputs_before = capture_inputs(gates)
        for entry in gates:
            name, gate_argv = entry[0], entry[1]
            extra_env = entry[2] if len(entry) > 2 else None
            ok, elapsed, lines, code, log = run_gate(name, gate_argv, extra_env)
            if lock:
                lock.touch()
            tail = lines[-6:]
            timings.append((elapsed, name))
            results.append({"name": name, "exit": code, "seconds": round(elapsed, 2),
                            "script": _gate_script(gate_argv),
                            "first_error": "" if ok else _first_error(tail)})
            tests = _unittest_counts(lines)
            is_skipped = ok and (any("SKIPPED" in line for line in lines) or
                                 (tests is not None and tests["ran"] == tests["skipped"]))
            status = "SKIPPED" if is_skipped else ("PASS" if ok else "FAIL")
            results[-1]["status"] = status
            if tests is not None:
                results[-1]["tests"] = tests
            if ok:
                passed += 1
                if is_skipped:
                    skipped.append(name)
            detail = _detail_lines(lines, ok)
            outcomes.append({
                "name": name,
                "status": status,
                "seconds": round(elapsed, 2),
                "log": log,
                "tail": detail,
                "tests": tests,
            })
            if as_summary:
                print("[%s] %s %.1fs" % (status, name, elapsed))
                if not ok:
                    for line in detail[:8]:
                        print("       %s" % line)
                    print("log: %s" % log)
            else:
                print("[%s] %-20s %.1fs" % (status, name, elapsed))
                for line in detail:
                    print("       %s" % line)
                if not ok:
                    print("log: %s" % log)
        inputs = compare_inputs(inputs_before, capture_inputs(gates))
    finally:
        # Released even when a gate raises or the operator hits Ctrl-C: a lock that
        # outlives its batch is a lockout, and the next person reads it as "busy".
        if lock:
            lock.release()
    print("-" * 60)
    if skipped:
        # A gate that says SKIPPED verified nothing. It is not a failure - the
        # tool was asked to tolerate a missing prerequisite - but a batch made
        # mostly of skips must not read like a batch that measured everything.
        print("skipped: %d gate(s) checked nothing: %s"
              % (len(skipped), ", ".join(skipped)))
    print("gates: %d  pass: %d  skip: %d  fail: %d"
          % (len(gates), passed - len(skipped), len(skipped), len(gates) - passed))
    inputs_log = _write_gate_log("batch inputs", json.dumps(inputs, ensure_ascii=False, indent=2))
    print("inputs: %s (bounded scope; not fully pinned); log: %s"
          % (inputs["status"], inputs_log))
    if not inputs["stable"]:
        print("inputs: added %d, removed %d, changed %d; errors before %d, after %d"
              % (len(inputs["added"]), len(inputs["removed"]), len(inputs["changed"]),
                 len(inputs["before"]["errors"]), len(inputs["after"]["errors"])))
    total = sum(elapsed for elapsed, _name in timings)
    slowest = sorted(timings, reverse=True)[:3]
    share = 100.0 * sum(elapsed for elapsed, _name in slowest) / total if total else 0.0
    print("time: %.1fs  slowest: %s  (%.0f%% of the batch)"
          % (total, ", ".join("%s %.1fs" % (name, elapsed) for elapsed, name in slowest),
             share))
    # Green here and red on a clone is the worst combination: the person who ran it
    # sees PASS, and the failure lands on whoever tries to reproduce it.
    untracked, untracked_modules = ([], []) if patterns else untracked_gate_scripts()
    untracked_failed = untracked_blocks_clone(untracked, untracked_modules,
                                              allow_untracked)
    if untracked or untracked_modules:
        shown = ", ".join(sorted(untracked)[:2])
        more = "" if len(untracked) <= 2 else ", +%d more" % (len(untracked) - 2)
        print("untracked: %d gate script(s) and %d module(s) they import are not in git, "
              "so this batch cannot pass from a clone: %s%s"
              % (len(untracked), len(untracked_modules), shown, more))
        print("           full list: python .agents/tools/gates/check_gate_inputs.py --strict")
        if allow_untracked:
            print("           --allow-untracked: not treated as a failure for this run")
    if untracked_failed:
        for path in sorted(untracked) + sorted(untracked_modules):
            print("           git add %s" % path)
        print("           commit them to make a clone match this run, or pass "
              "--allow-untracked for a local-only result")
    payload = {
        "schema": "lsdk-gates-last/1",
        "at": _stamp(),
        "scope": "subset" if patterns else "full",
        "patterns": list(patterns),
        "total": len(GATES),
        "ran": len(gates),
        "passed": passed,
        "verified_passed": passed - len(skipped),
        "skipped": list(skipped),
        "skipped_tests": sum(row.get("tests", {}).get("skipped", 0) for row in results),
        "inputs": inputs,
        "inputs_log": inputs_log,
        "failed": [row["name"] for row in results if row["exit"] != 0],
        "seconds": round(sum(elapsed for elapsed, _name in timings), 1),
        "gates": results,
        "untracked": {"scripts": sorted(untracked), "modules": sorted(untracked_modules)},
    }
    if not patterns:
        # A subset run must not overwrite this: "last" means "last complete batch", or
        # the answer to "why is it red" starts depending on which gate someone re-ran.
        write_last(payload)
    if as_json:
        sys.stdout = real_stdout
        print(json.dumps({
            "gates": len(gates),
            "pass": passed,
            "fail": len(gates) - passed,
            "skipped": len(skipped),
            "skipped_tests": payload["skipped_tests"],
            "verified_pass": passed - len(skipped),
            "inputs": inputs,
            "inputs_log": inputs_log,
            "time_s": round(total, 1),
            "results": outcomes,
        }, ensure_ascii=False, indent=2))
    if passed == len(gates) and not untracked_failed and inputs["stable"]:
        # The verdict follows stdout's owner: a machine reading the object must not find
        # a human word after it, and a person reading the log must still see the word.
        print("ALL_GATES_PASS", file=sys.stderr if as_json else sys.stdout)
        return 0
    print("GATES_FAILED", file=sys.stderr if as_json else sys.stdout)
    return 1


if __name__ == "__main__":
    sys.exit(main())
