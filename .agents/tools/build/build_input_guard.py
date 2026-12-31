#!/usr/bin/env python3
"""Fail closed when an incremental build would reuse another configuration.

The SDK makefiles intentionally keep incremental objects for fast iteration,
but compiler flags and source selection are make variables rather than tracked
dependencies.  This guard records the expanded build inputs next to the object
tree and refuses to continue when those inputs change while old objects remain.
``make all`` and ``make clean`` remove the tree, so the next build can record
the new inputs without changing the resulting firmware.

For a small, reviewed set of local UI switches, the guard can instead remove
only the objects that consume that switch and continue incrementally.  Any
unreviewed macro, global ABI/compiler change, or unknown input still fails
closed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path


SCHEMA = "lsdk-build-input/2"
RECOVERY = "run 'build.bat all' (Windows) or 'make all' (Linux) before rebuilding."
ENV_FIELDS = (
    "PROJECT",
    "MODEM",
    "MODEMPKG",
    "BUILD_MODE",
    "LIOT_BOARD_EC718_L_CT4IT02_HW_V02",
    "BUILD_COMP_SECBOOT_EN",
    "BUILD_COMP_OTA_EN",
    "APP_SLOT",
    "TOOLCHAIN",
    "GCC_PATH",
    "CC",
    "LD",
    "AR",
    "OBJCOPY",
    "LDFLAGS",
    "LD_FILE",
    "DEFINI",
    "GCCLIB1_PATH",
    "GCCLIB2_PATH",
    "CFLAGS",
    "CFLAGS_CPU",
    "CFLAGS_ASM",
    "CFLAGS_DEFS",
    "CFLAGS_INC",
    "CUSTOM_COBJSTEMP",
    "CUSTOM_SRC_DIRS",
    "BUILD_INPUT_OBJECTS",
)

# Reviewed local switches and the source trees that consume them.  A changed
# switch only removes matching .o/.d/.pp files from the build tree; if no
# matching object exists the guard fails closed rather than guessing.
LOCAL_SWITCH_SCOPES = {
    "APP_BOARD_MAP_SETTINGS_ICON_EN": ("app/src/common/board_map",),
    "BOARD_MAP_MOTION": ("app/src/common/board_map",),
    "BOOT_ASSET_TAG": ("app/src/app_boot_splash",),
    "BOOT_SPLASH_ASSET": ("app/src/app_boot_splash",),
    "BOOT_SPLASH_MODE_STATIC": ("app/src/app_boot_splash",),
}


def _inputs(environ: dict[str, str]) -> dict[str, object]:
    # Expanded compiler options can contain credentials. Keep the fingerprints
    # comparable by field without persisting the original values.
    return {
        "schema": SCHEMA,
        "inputs": {name: hashlib.sha256(os.fsencode(environ.get(name, ""))).hexdigest()
                   for name in ENV_FIELDS},
    }


def _defines(value: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for token in value.split():
        if not token.startswith("-D"):
            continue
        body = token[2:]
        name, separator, definition = body.partition("=")
        if name:
            result[name] = definition if separator else ""
    return result


def _define_hashes(value: str) -> dict[str, str]:
    return {
        name: hashlib.sha256(os.fsencode(definition)).hexdigest()
        for name, definition in sorted(_defines(value).items())
    }


def _stamp_value(inputs: dict[str, str], defines: dict[str, str]) -> dict[str, object]:
    return {"schema": SCHEMA, "inputs": inputs, "defines": defines}


def _invalidate_local_objects(build_dir: Path, scopes: tuple[str, ...]) -> tuple[int, int]:
    """Remove compiled artifacts for the reviewed local source scopes."""
    marker = "/examples/L_CT4IT02_1698W/"
    removed_objects = 0
    removed_files = 0
    for path in build_dir.rglob("*"):
        if not path.is_file() or path.suffix not in {".o", ".d", ".pp"}:
            continue
        relative = "/" + path.relative_to(build_dir).as_posix()
        if any(marker + scope.strip("/") + "/" in relative for scope in scopes):
            path.unlink()
            removed_files += 1
            if path.suffix == ".o":
                removed_objects += 1
    return removed_objects, removed_files


def _has_old_artifacts(build_dir: Path) -> bool:
    if not build_dir.is_dir():
        return False
    stamps = {".lsdk-build-input.json", ".lsdk-build-input.json.tmp"}
    return any(path.name not in stamps and path.is_file() for path in build_dir.rglob("*"))


def _read_stamp(stamp: Path) -> dict[str, object] | None:
    try:
        with stamp.open("r", encoding="utf-8") as stream:
            value = json.load(stream)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        return None
    inputs = value.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != set(ENV_FIELDS):
        return None
    return value


def _write_stamp(stamp: Path, value: dict[str, object]) -> None:
    stamp.parent.mkdir(parents=True, exist_ok=True)
    temporary = stamp.with_name(stamp.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=True, sort_keys=True, indent=2)
        stream.write("\n")
    os.replace(temporary, stamp)


def check(stamp: Path, build_dir: Path, environ: dict[str, str] | None = None) -> int:
    environ = os.environ if environ is None else environ
    current = _inputs(environ)
    current_defines = _define_hashes(environ.get("CFLAGS_DEFS", ""))
    previous = _read_stamp(stamp)
    if (previous is not None
            and previous.get("schema") == SCHEMA
            and previous.get("inputs") == current["inputs"]):
        # Back-fill the per-define index for stamps written before it existed.
        if previous.get("defines") != current_defines:
            _write_stamp(stamp, _stamp_value(current["inputs"], current_defines))
        print("BUILD_INPUT_GUARD: inputs unchanged; incremental build allowed")
        return 0

    if previous is None:
        missing = not stamp.exists()
        if _has_old_artifacts(build_dir):
            reason = "missing" if missing else "invalid"
            print(
                f"ERROR: build input stamp is {reason} while old build artifacts exist; {RECOVERY}",
                file=sys.stderr,
            )
            return 2
        _write_stamp(stamp, _stamp_value(current["inputs"], current_defines))
        action = "recorded initial inputs" if missing else "repaired stamp in an empty build tree"
        print(f"BUILD_INPUT_GUARD: {action}")
        return 0

    before = previous["inputs"]
    after = current["inputs"]
    changed = [name for name in ENV_FIELDS if before.get(name) != after.get(name)]
    if _has_old_artifacts(build_dir):
        if changed == ["CFLAGS_DEFS"]:
            previous_defines = previous.get("defines")
            if isinstance(previous_defines, dict) and previous_defines:
                changed_defines = sorted(
                    name for name in set(previous_defines) | set(current_defines)
                    if previous_defines.get(name) != current_defines.get(name)
                )
                unreviewed = [name for name in changed_defines
                              if name not in LOCAL_SWITCH_SCOPES]
                if changed_defines and not unreviewed:
                    scopes = tuple(sorted({
                        scope
                        for name in changed_defines
                        for scope in LOCAL_SWITCH_SCOPES[name]
                    }))
                    removed_objects, removed_files = _invalidate_local_objects(build_dir, scopes)
                    if removed_objects:
                        _write_stamp(stamp, _stamp_value(after, current_defines))
                        print(
                            "BUILD_INPUT_GUARD: local switches changed (%s); "
                            "invalidated %d object(s)/%d file(s); incremental build allowed"
                            % (", ".join(changed_defines), removed_objects, removed_files)
                        )
                        return 0
                detail = (", ".join(changed_defines) if changed_defines
                          else "no identifiable definition change")
                print(
                    f"ERROR: incremental build inputs changed (CFLAGS_DEFS: {detail}); {RECOVERY}",
                    file=sys.stderr,
                )
                return 2
            print(
                f"ERROR: incremental build inputs changed (CFLAGS_DEFS; per-definition index missing); {RECOVERY}",
                file=sys.stderr,
            )
            return 2
        print(
            f"ERROR: incremental build inputs changed ({', '.join(changed)}); {RECOVERY}",
            file=sys.stderr,
        )
        return 2

    _write_stamp(stamp, _stamp_value(after, current_defines))
    print("BUILD_INPUT_GUARD: recorded inputs after clean")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stamp", required=True, type=Path)
    parser.add_argument("--build-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    return check(args.stamp, args.build_dir)


if __name__ == "__main__":
    raise SystemExit(main())
