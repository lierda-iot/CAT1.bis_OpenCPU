#!/usr/bin/env python3
"""Which demo pages can run on this PC, decided by the linker instead of by reading code.

The demo build starts 21 tasks from `0demo_main.c`, and the simulator cannot run any of them:
the shim's `liot_rtos_task_create` throws the entry point away, so nothing is ever called. The
question this tool answers is the one before that: if a demo's own sources were compiled
against the shim as it stands, would the linker accept them? That is a fact, and it is the
only honest basis for a roadmap.

It does not guess from symbol names. It compiles the module's `.c` files with the simulator's
own flags, adds the objects the simulator already built, links, and reads the linker's answer:

    [demo-probe] progress_bar  missing 6: liot_get_pwrkey_status, liot_rtos_queue_create, ...
    [demo-probe] demo_page      missing 7: ...
    [demo-probe] oversize-page  too big: 4292 KB of C, above the 512 KB adoption cap

Modules above the cap are not compiled at all - a module that size is out of scope by the
project's own budget (demo_sim_plan.md §6), and compiling 12 MB of C to prove that would cost
the batch more than the answer is worth. They are reported as `too-big` with the size, never
as "missing", so the table cannot pretend to have probed them.

    python tools/demo_probe.py --check      # compare the tree against demo_probe.json
    python tools/demo_probe.py --write      # record what is true now
    python tools/demo_probe.py --selftest   # the report parser and the cache, without gcc

Exit codes: 0 the table matches (or was written), 1 it does not, 2 environment or argument
problem. `--check` re-probes only modules whose sources changed: the recorded entry carries a
digest of the module's files, so an unchanged tree costs a hash and nothing else.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = SIM_DIR.parent
DEMO_DIR = PROJECT_DIR / "demo" / "src"
BUILD_DIR = SIM_DIR / "build"
TABLE = SIM_DIR / "demo_probe.json"
WORK = SIM_DIR / "out" / "demo-probe"
# The firmware builds from one level below the repository root, and some demo sources
# .incbin assets with "../examples/..." spelled for exactly that cwd.
BUILD_CWD = PROJECT_DIR.parent

# A module larger than this is out of scope by budget, not by capability (plan §6).
SIZE_CAP_KB = 512

THREAD = re.compile(r"^void\s+(liot_\w+_demo_thread)\s*\(", re.M)
UNDEFINED = re.compile(r"undefined reference to [`'\"]([^`'\"]+)[`'\"]")
COLLISION = re.compile(r"multiple definition of [`'\"]([^`'\"]+)[`'\"]")


def load_build():
    """Import build.py for its flags, so the probe compiles with the simulator's own."""
    spec = importlib.util.spec_from_file_location("sim_build", SIM_DIR / "tools" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def modules() -> list[Path]:
    return sorted(path for path in DEMO_DIR.iterdir()
                  if path.is_dir() and any(path.glob("*.c")))


# Host unit tests live beside the code they test and link Unity, which the firmware build
# never sees.  Skipping them is not a convenience: compiling them answers a different
# question ("does the host test build?") and its answer would mask the one being asked.
SKIP_PARTS = {"test", "tests", "docs"}


def module_sources(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*.c")
                  if path.is_file() and not (set(path.relative_to(folder).parts) & SKIP_PARTS))


def digest(sources: list[Path]) -> str:
    spot = hashlib.sha256()
    for path in sources:
        spot.update(path.name.encode())
        spot.update(path.read_bytes())
    return spot.hexdigest()[:16]


def has_thread(sources: list[Path]) -> bool:
    return any(THREAD.search(path.read_text(encoding="utf-8", errors="replace"))
               for path in sources)


def undefined_symbols(stderr: str) -> list[str]:
    """The linker's own words, de-duplicated and sorted."""
    found = {match.group(1) for match in UNDEFINED.finditer(stderr)}
    return sorted(found)


def collisions(stderr: str) -> list[str]:
    """Symbols defined twice: the demo and the shim disagree about who owns them."""
    found = {match.group(1) for match in COLLISION.finditer(stderr)}
    return sorted(found)


def collision_partner(stderr: str) -> str:
    """The object holding the other definition, as a basename (never a full path).

    A linker line looks like:
      ld.exe: <probe>.o:src:(.rodata+0x0): multiple definition of `x'; <other>.o:src:96:
      first defined here
    so the object that is not ours is the last .o named on that line.
    """
    for line in stderr.splitlines():
        if "multiple definition of" not in line:
            continue
        objects = re.findall(r"[\w.+-]+\.o\b", line)
        if len(objects) >= 2:
            return objects[-1]
    return ""


def probe(folder: Path, build, cc: str, base_objects: list[Path],
          keep: bool = True) -> dict:
    """Compile one module against the simulator's flags and link it with the sim objects."""
    sources = module_sources(folder)
    size_kb = sum(path.stat().st_size for path in sources) // 1024
    entry = {"kb": size_kb, "files": len(sources), "sha": digest(sources),
             "status": "unknown", "undefined": []}
    if size_kb > SIZE_CAP_KB:
        entry["status"] = "too-big"
        return entry

    out = WORK / folder.name
    out.mkdir(parents=True, exist_ok=True)
    sim_flags, _ = build.flags_for(True)
    # The firmware adds the module's own include directory; the probe must too, or a
    # module with a private header fails for a reason that has nothing to do with the shim.
    # Sibling demo headers and the assembler's own asset root are included for the same
    # reason: they decide whether a file is found, never whether a symbol resolves.
    compile_flags = [*sim_flags, "-I", str(folder), "-include", "stdbool.h",
                     f"-Wa,-I{PROJECT_DIR.parents[1].as_posix()}"]
    for sibling in sorted(path for path in DEMO_DIR.iterdir() if path.is_dir()):
        compile_flags += ["-I", str(sibling)]
    already = {source.resolve() for source in build.collect_sources()}
    objects = []
    for source in sources:
        if source.resolve() in already:
            # Already in the simulator's object pool: linking it twice is a duplicate
            # definition, not a missing symbol.
            continue
        target = out / (source.stem + ".o")
        command = [cc, *compile_flags, "-c", str(source), "-o", str(target)]
        done = subprocess.run(command, capture_output=True, text=True, cwd=BUILD_CWD)
        if done.returncode != 0:
            entry["status"] = "no-compile"
            entry["undefined"] = []
            entry["error"] = (done.stderr or "").strip().splitlines()[:6]
            return entry
        objects.append(target)

    rsp = out / "link.rsp"
    every = [*base_objects, *objects]
    rsp.write_text("\n".join(f'"{path.as_posix()}"' if " " in path.as_posix()
                             else path.as_posix() for path in every) + "\n",
                   encoding="utf-8")
    sdl = SIM_DIR / "third_party" / "sdl2"
    link = [cc, "-o", str(out / "probe.exe"), "@" + str(rsp),
            "-L", str(sdl / "lib"), "-lmingw32", "-lSDL2", "-lm"]
    done = subprocess.run(link, capture_output=True, text=True)
    if done.returncode == 0:
        entry["status"] = "links"
        if not keep:
            (out / "probe.exe").unlink(missing_ok=True)
        return entry
    missing = undefined_symbols(done.stderr)
    clashes = collisions(done.stderr)
    if missing:
        entry["status"] = "missing"
        entry["undefined"] = missing
    elif clashes:
        entry["status"] = "collides"
        entry["undefined"] = clashes
        partner = collision_partner(done.stderr)
        if partner:
            entry["with"] = partner
    else:
        entry["status"] = "link-error"
        entry["error"] = (done.stderr or "").strip().splitlines()[:6]
    return entry


def report(table: dict) -> int:
    for name in sorted(table):
        entry = table[name]
        status = entry["status"]
        if status == "links":
            print(f"[demo-probe] {name:24} links       ({entry['kb']} KB, {entry['files']} file(s))")
        elif status == "missing":
            shown = ", ".join(entry["undefined"][:8])
            more = len(entry["undefined"]) - 8
            print(f"[demo-probe] {name:24} missing {len(entry['undefined']):2}: {shown}"
                  + (f", +{more}" if more > 0 else ""))
        elif status == "collides":
            shown = ", ".join(entry["undefined"][:4])
            partner = entry.get("with") or "an unknown object"
            print(f"[demo-probe] {name:24} collides {len(entry['undefined']):2} "
                  f"vs {partner}: {shown}")
        elif status == "too-big":
            print(f"[demo-probe] {name:24} too-big     ({entry['kb']} KB > {SIZE_CAP_KB} KB cap)")
        else:
            print(f"[demo-probe] {name:24} {status}")
    links = sum(1 for entry in table.values() if entry["status"] == "links")
    print(f"[demo-probe] {len(table)} module(s), {links} link against the shim as it stands")
    return links


def base_objects(build) -> list[Path]:
    """The objects the simulator already built: the pool a demo link may draw on."""
    objects = []
    for source in build.collect_sources():
        path = build.object_for(source, True)
        if path.is_file():
            objects.append(path)
    return objects


def run_probe(table: dict, only: list[str] | None = None) -> tuple[dict, int]:
    if not (BUILD_DIR / "sim.exe").is_file():
        print("[demo-probe] no simulator build; run tools/build.py first", file=sys.stderr)
        return table, 2
    build = load_build()
    cc = build.find_compiler()
    pool = base_objects(build)
    total = 0
    for folder in modules():
        sources = module_sources(folder)
        if not has_thread(sources):
            continue
        name = folder.name
        if only is not None and name not in only and name.removeprefix("demo_") not in only:
            continue
        table[name] = probe(folder, build, cc, pool)
        total += 1
    return table, 0


def compare(recorded: dict, live: dict) -> list[str]:
    problems = []
    for name in sorted(set(recorded) | set(live)):
        if name not in recorded:
            problems.append(f"{name}: not in the table (new module?)")
            continue
        if name not in live:
            problems.append(f"{name}: in the table but no longer a demo module")
            continue
        old, new = recorded[name], live[name]
        if old["status"] != new["status"]:
            problems.append(f"{name}: table says {old['status']}, tree says {new['status']}")
        elif sorted(old.get("undefined") or []) != sorted(new.get("undefined") or []):
            gained = len(new.get("undefined") or []) - len(old.get("undefined") or [])
            problems.append(f"{name}: missing symbols changed by {gained:+d}")
    return problems


def selftest() -> int:
    assert undefined_symbols("x: undefined reference to `liot_rtos_queue_create'") == [
        "liot_rtos_queue_create"]
    assert undefined_symbols("") == []
    twice = "ld: x.o: multiple definition of `Liot_AudioPlay'; y.o: first defined here"
    assert collisions(twice) == ["Liot_AudioPlay"]
    assert collision_partner(twice) == "y.o", collision_partner(twice)
    assert collision_partner("nothing to see") == ""
    twice = ("undefined reference to `a'\nundefined reference to `a'\n"
             "undefined reference to `b'")
    assert undefined_symbols(twice) == ["a", "b"]

    # The digest notices a byte of change and nothing else.
    here = Path(__file__).resolve()
    first = digest([here])
    assert digest([here]) == first
    assert THREAD.search("void liot_kit_demo_thread(void *argv)\n{") is not None
    assert THREAD.search("void not_a_thread(void)\n{") is None

    recorded = {"ok": {"status": "links", "undefined": []},
                "half": {"status": "missing", "undefined": ["a", "b"]}}
    assert compare(recorded, recorded) == []
    assert compare(recorded, {"ok": {"status": "missing", "undefined": ["a"]},
                              "half": {"status": "missing", "undefined": ["a", "b"]}})
    assert compare({}, {"ok": {"status": "links", "undefined": []}})
    assert compare(recorded, {}) 
    print("[demo-probe] selftest ok")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="which demo modules link against the simulator's shim")
    parser.add_argument("--check", action="store_true",
                        help="re-probe what changed and compare with demo_probe.json")
    parser.add_argument("--write", action="store_true", help="record the table")
    parser.add_argument("--only", nargs="*", default=None, help="restrict to these modules")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.check and not args.write:
        parser.error("give --check or --write")

    recorded = json.loads(TABLE.read_text(encoding="utf-8")) if TABLE.is_file() else {}
    live = dict(recorded) if args.check else {}
    if args.check:
        stale = [name for name, entry in recorded.items()
                 if entry["sha"] != digest(module_sources(DEMO_DIR / name))
                 or not (DEMO_DIR / name).is_dir()]
        live, code = run_probe(live, only=stale or None if stale else [])
        if code != 0:
            return code
    else:
        live, code = run_probe({}, only=args.only)
        if code != 0:
            return code
        TABLE.write_text(json.dumps(live, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    report(live)
    if args.write:
        print(f"[demo-probe] wrote {TABLE.name}")
        return 0
    problems = compare(recorded, live)
    for problem in problems:
        print(f"[demo-probe] {problem}", file=sys.stderr)
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
