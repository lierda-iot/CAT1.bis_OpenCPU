#!/usr/bin/env python3
"""Controlled local builds and fail-closed firmware/symbol archives.

SCHEMA is lsdk-artifact-bundle/1. verify_bundle(path, root) returns ok/verified,
integrity_ok, identity_known, identity_status, certified, manifest_path/hash,
firmware ({file, path, size, sha256}) and package ({path, size, sha256}), both
repository-relative, errors and exit_code. Only verified permits strict reuse.
Recheck package.sha256 immediately before a device write. This module never
opens a port; device_identity is always identity_unknown.

bundle.json describes inputs.json, execution.json, outputs.json, effective.json,
package-proof.json, UTF-8 build.log/package-check.log and
payload/{firmware.binpkg,application.elf,application.map,application.bin}.
Verified content additionally includes package-info.json and PKGFLXAPP.bin.
COMPLETE atomically publishes the manifest SHA256 after
validation. Existing directories, including interrupted archives, are refused.
Metadata paths are relative to the repository, or bundle-relative in files.

Native builds require an empty gccout/PROJECT and a gccout-wide cooperative
OS lock at out/locks/build-gccout.lock. The file persists for diagnostics;
process exit releases the lock. MAKEFILES hooks observe actual compiler/linker,
objcopy and fcelf calls.
The checked edge is link -> ELF/MAP -> objcopy BIN -> fcelf -M package.
Unobserved transformations, fixture executors and missing evidence cannot
certify identity. Receipts are local evidence, not signed attestations against
a hostile host. Uncooperative builds can bypass this lock. SDK/git versions
are not unique ELF fingerprints. Native fcelf -E independently extracts the
package in private work. flash.py's pure check_package_integrity verifies the
images; a second objcopy replays ELF -> BIN. Only exact byte equality between
that BIN, the controlled BIN and PKGFLXAPP is supported. No vendor format is
reimplemented. build_identity may be known; device_identity remains unknown.
This is host provenance and never permits deterministic device symbol lookup.

There is deliberately no import/certify command. _executor is a private host
test seam and always produces identity_unknown, regardless of its receipts.
"""

import argparse
import ast
import contextlib
import datetime
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid


SCHEMA = "lsdk-artifact-bundle/1"
EXIT_INVALID = 3
IDENTITY_UNKNOWN = "identity_unknown"
IDENTITY_KNOWN = "known"
PACKAGE_SCHEMA = "lsdk-package-content-proof/1"
_SHA = re.compile(r"^[0-9a-f]{64}$")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
_VALUE = re.compile(r"^[A-Za-z0-9_./+-]+$")
_SENSITIVE = re.compile(r"SECRET|PASSWORD|TOKEN|CREDENTIAL|PRIVATE_KEY|API_KEY", re.I)
_PREFIXES = ("APP_", "HWDEMO_", "BUILD_", "EXDEMO_", "DEMO_", "BOOT_")
_GRAPH = ("PROJECT", "MODEM", "MODEMPKG", "BUILD_MODE", "BINNAME", "APP_VERSION",
          "BASEPKG_OBJ", "OBJS", "LIBS", "LIBURS", "PREBUILDLIBS", "LD_FILE",
          "OUTTARGET", "MAKEFILE_LIST", "CFLAGS", "CFLAGS_DEFS", "LDFLAGS",
          "CODE_REGION_ADJUST", "BASEPKG_PRODUCT")
_FILES = {"inputs": "inputs.json", "execution": "execution.json",
          "outputs": "outputs.json", "effective": "effective.json",
          "log": "build.log", "firmware": "payload/firmware.binpkg",
          "elf": "payload/application.elf", "map": "payload/application.map",
          "bin": "payload/application.bin", "package_proof": "package-proof.json",
          "package_log": "package-check.log"}
_PROOF_FILES = {"package_app": "payload/PKGFLXAPP.bin", "vendor_info": "package-info.json"}
_EXTRACT_ARGV = ["-E", "-input", "firmware.binpkg", "-info", "imagedata.json", "-dir", "images"]
_REPLAY_ARGV = ["-O", "binary", "application.elf", "application-from-elf.bin"]
_LOCAL = {"elf", "map"}


class BundleError(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise BundleError(message)


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)
            + "\n").encode("utf-8")


def _digest(value):
    return hashlib.sha256(_json_bytes(value)).hexdigest()


def _hash(path):
    checksum = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def _write(path, data):
    with Path(path).open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _read_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            _require(key not in result, "duplicate JSON field")
            result[key] = value
        return result
    _require(Path(path).stat().st_size <= 64 * 1024 * 1024, "oversized metadata")
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=pairs)


def _relative(value):
    _require(isinstance(value, str) and value and "\\" not in value,
             "expected a relative POSIX path")
    _require(not PurePosixPath(value).is_absolute()
             and all(part not in (".", "..", "") for part in value.split("/"))
             and ":" not in value and "\x00" not in value, "unsafe relative path")
    return value


def _inside(root, path):
    root = Path(root).resolve()
    path = Path(path)
    if not path.is_absolute():
        path = root / path
    resolved = path.resolve()
    _require(resolved.is_relative_to(root) and resolved != root, "path escapes its root")
    current = path
    while current != root and current.is_relative_to(root):
        _require(not current.is_symlink(), "symlinks are not accepted")
        if current.exists():
            attributes = getattr(current.stat(), "st_file_attributes", 0)
            _require(not attributes & 0x400, "reparse points are not accepted")
        current = current.parent
    return resolved


def _rel(root, path):
    return _inside(root, path).relative_to(Path(root).resolve()).as_posix()


def _record(root, path):
    path = _inside(root, path)
    _require(path.is_file(), "required regular file missing")
    before = path.stat()
    digest = _hash(path)
    after = path.stat()
    _require((before.st_size, before.st_mtime_ns, before.st_ino) ==
             (after.st_size, after.st_mtime_ns, after.st_ino), "file changed during hashing")
    return {"path": _rel(root, path), "size": after.st_size, "sha256": digest}


def _check_record(record):
    _require(isinstance(record, dict) and set(record) == {"path", "size", "sha256"},
             "invalid file record")
    _relative(record["path"])
    _require(type(record["size"]) is int and record["size"] >= 0
             and isinstance(record["sha256"], str) and _SHA.fullmatch(record["sha256"]),
             "invalid file size/hash")


def _inventory(root, directory, *, ignore_cache=False):
    records = []
    for parent, directories, names in os.walk(_inside(root, directory), followlinks=False):
        directories[:] = sorted(name for name in directories if not ignore_cache or name != "__pycache__")
        for name in directories:
            _inside(root, Path(parent) / name)
        for name in sorted(names):
            records.append(_record(root, Path(parent) / name))
    return sorted(records, key=lambda entry: entry["path"])


def _scrub(text, root):
    for variant in (str(root), str(root).replace("\\", "/"), str(root).replace("/", "\\")):
        text = re.sub(re.escape(variant) + r"[/\\]?", "", text, flags=re.I)
    text = re.sub(r"\bCOM\d+\b", "COMx", text, flags=re.I)
    text = re.sub(r"(?i)(?:[A-Z]:[/\\]|\\\\)[^\s\"'<>]*", "<external-path>", text)
    text = re.sub(r"(-[IL])/[^\s\"'<>]*", r"\1<external-path>", text)
    text = re.sub(r"(?<![\w./])/(?!/)[^\s\"'<>]*", "<external-path>", text)
    return re.sub(r"(?i)((?:token|password|secret|api_key)\s*[=:]\s*)[^\s]+",
                  r"\1<redacted>", text)


def _metadata_safe(value):
    if isinstance(value, dict):
        for key, item in value.items():
            _require(isinstance(key, str) and not _SENSITIVE.search(key), "sensitive metadata key")
            _metadata_safe(item)
    elif isinstance(value, list):
        for item in value:
            _metadata_safe(item)
    elif isinstance(value, str):
        _require(not re.search(r"(?i)[A-Z]:[/\\]|\\\\|\bCOM\d+\b", value)
                 and not re.search(r"(?<![\w./])/(?!\s|$)|-[IL]/", value),
                 "absolute path or fixed port in metadata")
        matches = re.finditer(r"(?i)(?:password|token|secret|api_key)\s*[=:]\s*(\S+)", value)
        _require(all(match.group(1) == "<redacted>" for match in matches), "sensitive metadata value")
    else:
        _require(value is None or type(value) in (bool, int), "invalid metadata type")


def validate_build_argv(argv, root):
    """Validate literal argv, refusing make options and variable/shell expansion."""
    root = Path(root).resolve()
    _require(isinstance(argv, (list, tuple)) and len(argv) >= 6
             and all(isinstance(item, str) for item in argv), "build argv is incomplete")
    executable = argv[0].replace("\\", "/")
    _require(executable in ("make", "build.bat", "./build.bat"), "unsupported build entry")
    _require(argv[1] in ("all", "build"), "only all/build targets are accepted")
    explicit = {}
    for token in argv[2:]:
        _require(token.count("=") == 1, "expected one NAME=value per argv element")
        key, value = token.split("=", 1)
        _require(re.fullmatch(r"[A-Z][A-Z0-9_]*", key) and key not in explicit,
                 "invalid or duplicate build variable")
        _require(not _SENSITIVE.search(key) and _VALUE.fullmatch(value)
                 and not value.startswith(("/", "-")) and ".." not in value.split("/"),
                 "unsafe build value")
        explicit[key] = value
    for key in ("PROJECT", "MODEM", "MODEMPKG", "BUILD_MODE"):
        _require(key in explicit, "explicit " + key + " is required")
    project = explicit["PROJECT"]
    _require(_NAME.fullmatch(project), "invalid project name")
    project_dir = _inside(root, "examples/" + project)
    _require((project_dir / "Makefile").is_file() and (project_dir / "config").is_file(), "unknown project")
    known = set()
    for name in ("rules/Makefile.defs", "examples/" + project + "/Makefile", "examples/" + project + "/config"):
        known.update(re.findall(r"^\s*(?:override\s+)?([A-Z][A-Z0-9_]*)\s*[:?+]?=",
                                _inside(root, name).read_text(encoding="utf-8"), re.M))
    for key, value in explicit.items():
        _require(key in ("PROJECT", "MODEM", "MODEMPKG", "BUILD_MODE", "APP_VERSION",
                         "CODE_REGION_ADJUST", "BOOT_ASSET_TAG") or
                 (key.startswith(_PREFIXES) and key in known), "unsupported build variable: " + key)
        _require(not (key.endswith("_EN") and key != "APP_BOOT_SPLASH_EN")
                 or value in ("y", "n"), "enable switches require y/n")
    matches = re.findall(r"^([A-Z0-9_]+)_SUPPORT_MODEMS\s*:?=\s*([^\n]*)",
                         _inside(root, "rules/Makefile.modem").read_text(encoding="utf-8"), re.M)
    _require(any(package == explicit["MODEMPKG"] and explicit["MODEM"] in modems.split()
                 for package, modems in matches), "modem/base-package mismatch")
    _require(_inside(root, "components/basePkg/" + explicit["MODEMPKG"]).is_dir(), "base package missing")
    _require(explicit["BUILD_MODE"] in ("demo", "app"), "invalid BUILD_MODE")
    _metadata_safe(explicit)
    return explicit


def _advisory_lock(stream, *, release=False):
    stream.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextlib.contextmanager
def build_lock(root):
    """Cooperative only; OS ownership ends on close/exit, diagnostics persist."""
    root = Path(root).resolve()
    lock = _inside(root, "out/locks/build-gccout.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(descriptor, "r+b", buffering=0) as stream:
        try:
            _advisory_lock(stream)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise BundleError("gccout build lock is busy (cooperative only)") from exc
            raise
        try:
            stream.write(_json_bytes({"owner": uuid.uuid4().hex, "pid": os.getpid()}))
            stream.truncate()
            os.fsync(stream.fileno())
            yield
        finally:
            _advisory_lock(stream, release=True)


def _input_snapshot(root, project, resources, requirement):
    records = []
    for name in ("rules", "config", "components", "examples/" + project):
        _require(_inside(root, name).is_dir(), "required input directory missing")
        records.extend(_inventory(root, name, ignore_cache=True))
    for name in ("Makefile", "build.bat", "examples/Makefile", ".agents/tools/build/artifact_bundle.py"):
        records.append(_record(root, name))
    resources = set(resources)
    if (root / ".agents/tools/assets/manifest.json").is_file():
        resources.add(".agents/tools/assets/manifest.json")
    resource_records = [_record(root, _relative(name)) for name in sorted(resources)]
    card = _record(root, _relative(requirement)) if requirement else None
    records = sorted({entry["path"]: entry for entry in records}.values(), key=lambda entry: entry["path"])
    return {"files": records, "resources": resource_records,
            "requirement": card, "requirement_status": "known" if card else "unknown"}


def _source_snapshot(root, project, resources, requirement):
    snapshot = _input_snapshot(root, project, resources, requirement)
    source = {"commit": "unknown", "dirty_sha256": "unknown"}
    if not (root / ".git").exists():
        return dict(snapshot, source=source)
    try:
        revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                                  capture_output=True, timeout=15, check=False)
        diff = subprocess.run(["git", "diff", "HEAD", "--binary", "--no-ext-diff"], cwd=root,
                              capture_output=True, timeout=15, check=False)
        commit = revision.stdout.decode("ascii", errors="replace").strip()
        if revision.returncode == diff.returncode == 0 and re.fullmatch(r"[0-9a-f]{40,64}", commit):
            source = {"commit": commit, "dirty_sha256": _digest({"diff": hashlib.sha256(diff.stdout).hexdigest(),
                                                                  "files": snapshot["files"]})}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return dict(snapshot, source=source)


def _tool_paths(root):
    suffix = ".exe" if os.name == "nt" else ""
    paths = {"gcc": "tools/toolchain/gcc/bin/arm-none-eabi-gcc" + suffix,
             "objcopy": "tools/toolchain/gcc/bin/arm-none-eabi-objcopy" + suffix,
             "fcelf": "tools/fcelf/fcelf" + suffix}
    records = {name: _record(root, path) for name, path in paths.items()}
    records["package_integrity"] = _record(root, "tools/flashtools/flash_cli/flash.py")
    for name, relative in (("libgcc", "lib/gcc/arm-none-eabi/10.2.1/thumb/v7-m/nofp/libgcc.a"),
                           ("libc_nano", "arm-none-eabi/lib/thumb/v7-m/nofp/libc_nano.a"),
                           ("libc", "arm-none-eabi/lib/thumb/v7-m/nofp/libc.a"),
                           ("libm", "arm-none-eabi/lib/thumb/v7-m/nofp/libm.a"),
                           ("cc1", "lib/gcc/arm-none-eabi/10.2.1/cc1" + suffix),
                           ("collect2", "lib/gcc/arm-none-eabi/10.2.1/collect2" + suffix),
                           ("assembler", "bin/arm-none-eabi-as" + suffix),
                           ("linker", "bin/arm-none-eabi-ld" + suffix)):
        records[name] = _record(root, "tools/toolchain/gcc/" + relative)
    for name, path in (("ar", "tools/toolchain/gcc/bin/arm-none-eabi-gcc-ar" + suffix),
                       ("size", "tools/toolchain/gcc/bin/arm-none-eabi-size" + suffix),
                       ("defaultCfg", "tools/precfg/defaultCfg" + suffix),
                       ("ioResource", "tools/precfg/ioResource" + suffix)):
        records[name] = _record(root, path)
    for name, path in (("python", sys.executable), ("make", shutil.which("make"))):
        if name == "make" and os.name == "nt":
            records[name] = _record(root, "tools/msys64/usr/bin/make.exe")
        else:
            _require(path and Path(path).is_file(), name + " is unavailable")
            records[name] = {"path": "external/" + name, "size": Path(path).stat().st_size,
                             "sha256": _hash(path)}
    return paths, records


def _environment(root):
    names = ("SystemRoot", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP")
    environment = {name: os.environ[name] for name in names if name in os.environ}
    environment.update({"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C"})
    if os.name == "nt":
        environment["OS"] = "Windows_NT"
        environment["PATH"] = str(root / "tools/msys64/usr/bin") + os.pathsep + str(Path(os.environ.get("SystemRoot", "C:" + "/Windows")) / "System32")
    else:
        environment["PATH"] = os.defpath
    return environment


def _hook(root, work, tools):
    _write(work / "session.json", _json_bytes({"run_id": work.parent.name, "root": str(root),
                                             "work": str(work), "tools": tools}))
    (work / "receipts").mkdir()
    script = root / ".agents/tools/build/artifact_bundle.py"
    _require(not any(re.search(r"[\s#$'\";]", str(path)) for path in (root, Path(sys.executable))),
             "native hook requires root/Python paths without whitespace or make metacharacters")
    command = " ".join(path.as_posix() for path in (Path(sys.executable), script))
    command += " _tool " + (work / "session.json").as_posix()
    definitions = ["override %s := %s %s" % (variable, command, tool)
                   for variable, tool in (("CC", "gcc"), ("LD", "gcc"),
                                          ("OBJCOPY", "objcopy"), ("FCELF", "fcelf"))]
    config_path = (work / "effective.txt").as_posix()
    names = " ".join(_GRAPH) + " $(filter APP_% HWDEMO_% BUILD_% EXDEMO_% DEMO_% BOOT_%,$(.VARIABLES))"
    text = "\n".join(definitions) + "\nifneq ($(MAKELEVEL),0)\n"
    text += ".PHONY: _artifact_bundle_configuration\nbuild: _artifact_bundle_configuration\n"
    text += "_artifact_bundle_configuration:\n\t$(file >" + config_path + ",bundle-effective/1)"
    text += "$(foreach v,$(sort " + names + "),$(file >>" + config_path + ",$(v)|$(origin $(v))|$(strip $($(v)))))\n\t@:\nendif\n"
    _write(work / "hook.mk", text.encode("utf-8"))


def _read_effective(root, work):
    lines = (work / "effective.txt").read_text(encoding="utf-8").splitlines()
    _require(lines and lines[0] == "bundle-effective/1", "invalid effective configuration")
    config = {}
    for line in lines[1:]:
        key, origin, value = line.split("|", 2)
        _require(not _SENSITIVE.search(key), "sensitive effective configuration")
        config[key] = {"origin": origin, "value": _scrub(value, root)}
    _metadata_safe(config)
    return config


def _output_arg(arguments, option):
    indexes = [index for index, value in enumerate(arguments) if value == option]
    _require(len(indexes) == 1 and indexes[0] + 1 < len(arguments), "missing/ambiguous tool output")
    return arguments[indexes[0] + 1]


def _tool_io(tool, arguments):
    if tool == "objcopy":
        _require(len(arguments) == 4 and arguments[:2] == ["-O", "binary"], "unsupported objcopy invocation")
        return "objcopy", [arguments[2]], [arguments[3]]
    if tool == "fcelf":
        _require(arguments and arguments[0] == "-M", "unsupported fcelf transformation")
        inputs = [arguments[index + 1] for index, token in enumerate(arguments[:-1])
                  if token in ("-input", "-def")]
        _require(inputs, "package inputs missing")
        return "package", inputs, [_output_arg(arguments, "-outfile")]
    output = _output_arg(arguments, "-o")
    if output.endswith(".elf"):
        inputs = [value.removeprefix("-Wl,") for value in arguments if value.endswith((".o", ".a"))]
        inputs.append(_output_arg(arguments, "-T"))
        maps = [value.split("=", 1)[1] for value in arguments if value.startswith("-Wl,-Map=")]
        _require(len(maps) == 1 and inputs, "link input/MAP missing")
        return "link", inputs, [output, maps[0]]
    sources = [value for value in arguments if value.endswith((".c", ".s", ".S", ".ld", ".h"))]
    _require(sources and ("-c" in arguments or "-E" in arguments), "unsupported compiler invocation")
    return "compile" if "-c" in arguments else "preprocess", sources, [output]


def _tool_main(session_path, tool, arguments):
    session = _read_json(session_path)
    root, work = Path(session["root"]).resolve(), Path(session["work"]).resolve()
    receipt = {"run_id": session["run_id"], "tool": tool, "start_ns": time.time_ns(),
               "argv": [_scrub(value, root) for value in arguments], "inputs": [], "outputs": [],
               "returncode": EXIT_INVALID, "kind": "unknown", "error": None}
    try:
        _require(tool in session["tools"], "unsupported wrapped tool")
        kind, inputs, outputs = _tool_io(tool, arguments)
        receipt["kind"] = kind
        input_paths = [_inside(root, Path.cwd() / path) for path in inputs]
        output_paths = [_inside(root, Path.cwd() / path) for path in outputs]
        normalized = {name: _rel(root, path) for name, path in zip(inputs + outputs, input_paths + output_paths)}
        receipt["argv"] = []
        for argument in arguments:
            if argument in normalized:
                argument = normalized[argument]
            elif argument.startswith("-Wl,-Map="):
                argument = "-Wl,-Map=" + normalized[argument.split("=", 1)[1]]
            elif argument.startswith("-Wl,") and argument[4:] in normalized:
                argument = "-Wl," + normalized[argument[4:]]
            receipt["argv"].append(_scrub(argument, root))
        _require(all(path.is_relative_to(root / "gccout") and not path.exists() for path in output_paths),
                 "tool output already exists or escapes gccout")
        receipt["inputs"] = [_record(root, path) for path in input_paths]
        executable = _inside(root, session["tools"][tool])
        receipt["executable"] = _record(root, executable)
        result = subprocess.run([str(executable)] + arguments, check=False)
        receipt["returncode"] = result.returncode
        if result.returncode == 0:
            _require(receipt["inputs"] == [_record(root, path) for path in input_paths],
                     "tool inputs changed while executing")
            receipt["outputs"] = [_record(root, path) for path in output_paths]
            if kind == "compile" and "-MF" in arguments:
                dependency = _inside(root, Path.cwd() / _output_arg(arguments, "-MF"))
                receipt["outputs"].append(_record(root, dependency))
    except (OSError, ValueError, KeyError) as exc:
        receipt["error"] = _scrub(str(exc), root)
        receipt["returncode"] = EXIT_INVALID
    receipt["end_ns"] = time.time_ns()
    _write(work / "receipts" / (uuid.uuid4().hex + ".json"), _json_bytes(receipt))
    return receipt["returncode"]


def _native_executor(root, argv, work, tools):
    _hook(root, work, tools)
    session_hash = _hash(work / "session.json")
    environment = _environment(root)
    environment["MAKEFILES"] = (work / "hook.mk").as_posix()
    if os.name == "nt":
        _require(argv[0].replace("\\", "/") in ("build.bat", "./build.bat"), "Windows requires build.bat")
        command = [environment.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", "build.bat " + " ".join(argv[1:])]
    else:
        _require(argv[0] == "make", "Linux requires make")
        command = list(argv)
    started = time.time_ns()
    raw_log = work / "raw.log"
    with raw_log.open("xb") as stream:
        result = subprocess.run(command, cwd=root, env=environment, stdout=stream,
                                stderr=subprocess.STDOUT, check=False)
    _require(_hash(work / "session.json") == session_hash, "tool session changed")
    raw = raw_log.read_bytes()
    try:
        text, encoding = raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        text, encoding = raw.decode("gb18030", errors="replace"), "gb18030/replacement"
    return {"returncode": result.returncode, "start_ns": started, "end_ns": time.time_ns(),
            "log": _scrub(text, root), "log_encoding": encoding,
            "effective": _read_effective(root, work) if (work / "effective.txt").exists() else {},
            "receipts": [_read_json(path) for path in sorted((work / "receipts").glob("*.json"))]}


def _flash_integrity(root, package, document):
    """Load only flash.py's two pure functions, without serial imports or main."""
    source = _inside(root, "tools/flashtools/flash_cli/flash.py")
    tree = ast.parse(source.read_text(encoding="utf-8"), filename="flash.py")
    names = {"sha256_file", "check_package_integrity"}
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    _require({node.name for node in functions} == names and len(functions) == 2
             and all(not node.decorator_list for node in functions), "flash integrity functions unavailable")
    namespace = {"Path": Path, "hashlib": hashlib, "ok": lambda message: None,
                 "IMAGEDATA_FILE": "imagedata.json"}
    exec(compile(ast.Module(body=functions, type_ignores=[]), "flash.py", "exec"), namespace)
    return namespace["check_package_integrity"](package, document)


def _same_bytes(first, second):
    with Path(first).open("rb") as left, Path(second).open("rb") as right:
        while True:
            chunk = left.read(1024 * 1024)
            if chunk != right.read(1024 * 1024):
                return False
            if not chunk:
                return True


def _empty_package_proof():
    return {"schema": PACKAGE_SCHEMA, "status": "not_run", "commands": [], "tools": {},
            "package": None, "elf": None, "binary": None, "extracted_app": None,
            "replayed_bin": None, "vendor_info": None, "product": None,
            "comparison": None, "package_binding": "exclusive-input-before-after",
            "problems": ["vendor package content not independently checked"]}


def _vendor_images(document, work, product=None):
    _metadata_safe(document)
    _require(document.get("HashAlgorithm") == "SHA256" and document.get("imagepath") == "images/",
             "unsupported vendor hash algorithm or extraction directory")
    package = document["pkgarg"]
    _require(package.get("pkgmode") == 1 and _NAME.fullmatch(package.get("productname", "")),
             "unsupported vendor product")
    _require(product is None or package["productname"] == product, "vendor product differs from build")
    images = document["imageinfo"]
    _require(isinstance(images, list) and images, "missing vendor images")
    files, applications = set(), []
    for image in images:
        _require(set(image) == {"file", "type", "hash", "addr", "flashsize"}, "unsupported vendor image fields")
        name = _relative(image["file"])
        _require("/" not in name and isinstance(image["type"], str), "unsafe vendor image filename")
        if image["type"] == "VIRTUALIMG":
            _require(image["hash"] == "0" and image["addr"] == image["flashsize"] == 0,
                     "unsupported virtual image")
            continue
        _require(name not in files and _SHA.fullmatch(image["hash"].lower())
                 and type(image["addr"]) is int and image["addr"] >= 0
                 and type(image["flashsize"]) is int and image["flashsize"] > 0,
                 "missing/duplicate vendor image hash or region")
        files.add(name)
        path = _inside(work, "images/" + name)
        _require(path.is_file() and 0 < path.stat().st_size <= image["flashsize"], "invalid extracted image size")
        if image["type"] == "PKGFLXAPP":
            applications.append(path)
    _require(len(applications) == 1, "missing/ambiguous PKGFLXAPP")
    _require({entry["path"] for entry in _inventory(work, work / "images")} ==
             {"images/" + name for name in files}, "extracted images are not a closed set")
    return applications[0], package["productname"]


def _native_package_check(root, package, elf, binary, work, tools, *, product=None,
                          app_bounds=None):
    """Offline extraction/replay only. This cannot certify a historical import."""
    root, work = Path(root).resolve(), Path(work).resolve()
    proof, log = _empty_package_proof(), []
    proof.update(status=IDENTITY_UNKNOWN, problems=[])
    try:
        work.mkdir(parents=True)
        originals = {role: _record(root, path) for role, path in
                     (("firmware", package), ("elf", elf), ("bin", binary))}
        for role, name in (("firmware", "firmware.binpkg"), ("elf", "application.elf"), ("bin", "application.bin")):
            shutil.copyfile(_inside(root, originals[role]["path"]), work / name)
            record = dict(_record(work, name), path=_FILES[role])
            _require(all(record[key] == originals[role][key] for key in ("size", "sha256")),
                     "package verification input changed while copying")
            proof[{"firmware": "package", "elf": "elf", "bin": "binary"}[role]] = record
        paths = {name: _inside(root, tools[name]) for name in ("fcelf", "objcopy")}
        paths["package_integrity"] = _inside(root, "tools/flashtools/flash_cli/flash.py")
        proof["tools"] = {name: _record(root, path) for name, path in paths.items()}
        for name in ("fcelf", "objcopy"):
            executable = work / (name + (".exe" if os.name == "nt" else ""))
            shutil.copyfile(paths[name], executable)
            _require(_hash(executable) == proof["tools"][name]["sha256"], "offline tool changed while copying")
            if os.name != "nt":
                executable.chmod(0o700)
            arguments = _EXTRACT_ARGV if name == "fcelf" else _REPLAY_ARGV
            command = {"tool": name, "argv": list(arguments), "start_ns": time.time_ns(),
                       "end_ns": None, "returncode": None}
            proof["commands"].append(command)
            try:
                result = subprocess.run([str(executable)] + arguments, cwd=work, env=_environment(root),
                                        capture_output=True, timeout=60, check=False)
                command["returncode"] = result.returncode
                raw = result.stdout + result.stderr
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    text = raw.decode("gb18030", errors="replace")
                log.append(name + " " + " ".join(arguments) + "\n" + _scrub(text, root))
            finally:
                command["end_ns"] = time.time_ns()
            _require(command["returncode"] == 0, "offline " + name + " failed")
            _require(_hash(executable) == proof["tools"][name]["sha256"], "offline tool changed while executing")
        document = _read_json(work / "imagedata.json")
        application, proof["product"] = _vendor_images(document, work, product)
        integrity = dict(document, imagepath=str(work / "images"),
                         ExtractSyncRec={"PackageHash": proof["package"]["sha256"],
                                         "PackageSize": proof["package"]["size"]})
        problems = _flash_integrity(root, work / "firmware.binpkg", integrity)
        _require(not problems, "flash.check_package_integrity: " + "; ".join(problems))
        _require(_same_bytes(work / "application.bin", work / "application-from-elf.bin"),
                 "objcopy replay differs from controlled BIN")
        _require(_same_bytes(work / "application.bin", application),
                 "PKGFLXAPP differs from controlled BIN; unsupported transformation")
        if app_bounds is not None:
            app = next(image for image in document["imageinfo"] if image["type"] == "PKGFLXAPP")
            start, limit = app_bounds
            payload_end = app["addr"] + application.stat().st_size
            _require(app["addr"] == start and payload_end <= limit,
                     "PKGFLXAPP payload outside the application partition")
            proof["app_address"] = app["addr"]
            proof["app_end_exclusive"] = payload_end
        for role, name in (("firmware", "firmware.binpkg"), ("elf", "application.elf"), ("bin", "application.bin")):
            _require(_record(root, originals[role]["path"]) == originals[role]
                     and _hash(work / name) == originals[role]["sha256"], "offline verification input changed")
        _require(proof["tools"] == {name: _record(root, path) for name, path in paths.items()},
                 "offline verification tools changed")
        shutil.copyfile(application, work / "extracted-application.bin")
        proof.update(extracted_app=dict(_record(work, "extracted-application.bin"), path=_PROOF_FILES["package_app"]),
                     replayed_bin=_record(work, "application-from-elf.bin"),
                     vendor_info=dict(_record(work, "imagedata.json"), path=_PROOF_FILES["vendor_info"]),
                     comparison="exact_bytes", status="verified")
        log.append("flash.check_package_integrity: PASS; PKGFLXAPP == controlled BIN == replayed ELF binary\n")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, NameError, SyntaxError,
            subprocess.TimeoutExpired) as exc:
        proof["problems"].append(_scrub(type(exc).__name__ + ": " + str(exc), root))
        log.append(proof["problems"][-1] + "\n")
    return proof, _scrub("\n".join(log), root).replace("\x00", "<NUL>").replace("\ufeff", "")


def check_package_content(package, elf, binary, *, root, app_bounds=None):
    """Check existing files offline; content equality alone never certifies a build.

    This uses temporary copies and native fcelf/objcopy, with no make, ports or
    shared tool configuration. The returned proof can diagnose existing files;
    build_bundle is the sole public producer of a verified controlled bundle.
    app_bounds, when provided, is the virtual (start, exclusive limit) for the
    application payload, independent of the vendor linker-region size.
    """
    root = Path(root).resolve()
    suffix = ".exe" if os.name == "nt" else ""
    tools = {"fcelf": "tools/fcelf/fcelf" + suffix,
             "objcopy": "tools/toolchain/gcc/bin/arm-none-eabi-objcopy" + suffix}
    # ignore_cleanup_errors: on Windows a just-executed fcelf.exe/objcopy.exe can
    # still be mapped when the directory is removed, and the resulting PermissionError
    # turns a passing check into an ERROR (measured: 2 of 4 runs failed this way,
    # 2026-11-28). Leaving a temp directory behind is the lesser fault.
    with tempfile.TemporaryDirectory(prefix="lsdk-package-proof-",
                                     ignore_cleanup_errors=True) as directory:
        proof, log = _native_package_check(root, package, elf, binary,
                                           Path(directory) / "work", tools, app_bounds=app_bounds)
    return {"content_ok": proof["status"] == "verified", "verified": False,
            "identity_known": False, "certified": False, "identity_status": IDENTITY_UNKNOWN,
            "build_identity": IDENTITY_UNKNOWN,
            "device_identity": IDENTITY_UNKNOWN, "proof": proof, "log": log,
            "exit_code": 0 if proof["status"] == "verified" else EXIT_INVALID}


def _value(config, key):
    entry = config.get(key)
    _require(isinstance(entry, dict) and set(entry) == {"origin", "value"}
             and isinstance(entry["value"], str), "missing effective configuration: " + key)
    return entry["value"]


def _expected_outputs(explicit, effective):
    for key in ("PROJECT", "MODEM", "MODEMPKG", "BUILD_MODE"):
        _require(_value(effective, key) == explicit[key], "effective configuration mismatch: " + key)
    binary, version = _value(effective, "BINNAME"), _value(effective, "APP_VERSION")
    _require(_NAME.fullmatch(binary) and _NAME.fullmatch(version), "unsafe effective artifact name")
    prefix = "gccout/" + explicit["PROJECT"] + "/" + binary
    return {"firmware": prefix + "_" + version + ".binpkg", "elf": prefix + ".elf",
            "map": prefix + ".map", "bin": prefix + ".bin"}


def _relationship(execution, outputs, expected):
    """Validate captured edges. Unknown edges never become evidence by hashing."""
    problems, selected = [], {}
    by_path = {entry["path"]: entry for entry in outputs}
    receipts = execution.get("receipts", [])
    _require(isinstance(receipts, list), "missing execution receipts")
    for kind, role in (("link", "elf"), ("objcopy", "bin"), ("package", "firmware")):
        matches = [receipt for receipt in receipts if receipt.get("kind") == kind and
                   any(item.get("path") == expected[role] for item in receipt.get("outputs", []))]
        if len(matches) != 1:
            problems.append("missing/ambiguous observed " + kind + " edge")
        else:
            selected[kind] = matches[0]
    for receipt in receipts:
        _require(isinstance(receipt, dict) and receipt.get("run_id") == execution["run_id"], "foreign tool receipt")
        _require(receipt.get("returncode") == 0 and not receipt.get("error"), "failed tool receipt")
        _require(type(receipt.get("start_ns")) is int and type(receipt.get("end_ns")) is int
                 and execution["start_ns"] <= receipt["start_ns"] <= receipt["end_ns"] <= execution["end_ns"],
                 "tool event outside build interval")
        for collection in (receipt.get("inputs", []), receipt.get("outputs", [])):
            _require(isinstance(collection, list), "invalid tool file set")
            for item in collection:
                _check_record(item)
        for item in receipt.get("outputs", []):
            _require(by_path.get(item["path"]) == item, "closed output set changed after tool execution")
    if len(selected) == 3:
        link, objcopy, package = (selected[kind] for kind in ("link", "objcopy", "package"))
        _require(link["end_ns"] <= objcopy["start_ns"] and objcopy["end_ns"] <= package["start_ns"],
                 "link/objcopy/package ordering mismatch")
        for producer, consumer, role in ((link, objcopy, "elf"), (objcopy, package, "bin")):
            entry = by_path[expected[role]]
            _require(entry in producer["outputs"] and entry in consumer["inputs"],
                     "first archive contains an unlinked " + role + " input")
        _require(by_path[expected["map"]] in link["outputs"], "MAP was not produced with ELF")
        _require(package["argv"] and package["argv"][0] == "-M", "unsupported package transformation")
        _require(_value(execution["effective"], "BASEPKG_OBJ") == expected["bin"],
                 "secure/transformed application has no proven edge")
        for key in ("OBJS", "LIBS", "LIBURS", "PREBUILDLIBS"):
            for name in _value(execution["effective"], key).split():
                _require(any(item["path"] == name for item in link["inputs"]), "missing actual link input")
        for receipt in receipts:
            for entry in receipt["inputs"]:
                if entry["path"].startswith("gccout/"):
                    _require(by_path.get(entry["path"]) == entry, "dependency changed after consumption")
    return problems


def _native_edges(execution, inputs, outputs, expected):
    by_path = {entry["path"]: entry for entry in outputs + inputs["files"] + list(inputs["tools"].values())}
    seen = set()
    for receipt in execution["receipts"]:
        tool = receipt.get("tool")
        _require(tool in ("gcc", "objcopy", "fcelf") and tool in inputs["tools"]
                 and receipt.get("executable") == inputs["tools"][tool], "unidentified native tool receipt")
        kind, incoming, outgoing = _tool_io(tool, receipt["argv"])
        _require(kind == receipt["kind"], "tool argv does not describe the captured edge")
        _require(set(incoming) == {item["path"] for item in receipt["inputs"]}, "tool argv/input edge mismatch")
        _require(set(outgoing).issubset({item["path"] for item in receipt["outputs"]}),
                 "tool argv/output edge mismatch")
        for item in receipt["inputs"]:
            _require(by_path.get(item["path"]) == item, "native input is outside the pinned closure")
        for item in receipt["outputs"]:
            _require(item["path"] not in seen, "multiple writers of a controlled output")
            seen.add(item["path"])
        if kind == "package" and expected["firmware"] in outgoing:
            arguments = receipt["argv"]
            applications = [arguments[index + 1] for index, token in enumerate(arguments[:-4])
                            if token == "-input" and arguments[index + 2:index + 4] ==
                            ["-addrname", "PKGFLXAPP_APP0_LNA"]]
            _require(applications == [expected["bin"]]
                     and _output_arg(arguments, "-productname") == _value(execution["effective"], "BASEPKG_PRODUCT"),
                     "package argv does not bind PKGFLXAPP to the controlled BIN/product")


def _package_problems(manifest, data):
    proof, execution = data["package_proof"], data["execution"]
    fields = set(_empty_package_proof())
    _require(isinstance(proof, dict) and set(proof) == fields and proof["schema"] == PACKAGE_SCHEMA,
             "unsupported package proof schema or fields")
    _require(proof["status"] in ("not_run", IDENTITY_UNKNOWN, "verified")
             and execution["package_check"] == proof["status"]
             and isinstance(proof["problems"], list)
             and all(isinstance(problem, str) for problem in proof["problems"]), "invalid package check status")
    if proof["status"] != "verified":
        _require(set(manifest["files"]) == set(_FILES), "unverified package has claimed payload proof")
        return proof["problems"] or ["vendor package content not independently checked"]
    _require(set(manifest["files"]) == set(_FILES) | set(_PROOF_FILES) and not proof["problems"]
             and proof["comparison"] == "exact_bytes"
             and proof["package_binding"] == "exclusive-input-before-after", "unsupported package content relation")
    for field, role in (("package", "firmware"), ("elf", "elf"), ("binary", "bin"),
                        ("extracted_app", "package_app"), ("vendor_info", "vendor_info")):
        _check_record(proof[field])
        _require(proof[field] == manifest["files"][role]["record"], "package proof payload mismatch: " + field)
    _check_record(proof["replayed_bin"])
    _require(proof["replayed_bin"]["path"] == "application-from-elf.bin", "unexpected replayed binary")
    for field in ("extracted_app", "replayed_bin"):
        _require(all(proof[field][key] == proof["binary"][key] for key in ("size", "sha256")),
                 "package/ELF/BIN content relation differs")
    _require(set(proof["tools"]) == {"fcelf", "objcopy", "package_integrity"}, "missing vendor verification tools")
    for name, record in proof["tools"].items():
        _check_record(record)
        _require(record == data["inputs"]["tools"].get(name), "package proof tool is not pinned")
    commands = proof["commands"]
    _require(isinstance(commands, list) and len(commands) == 2, "missing native extraction/replay commands")
    previous = execution["end_ns"]
    for command, tool, arguments in zip(commands, ("fcelf", "objcopy"), (_EXTRACT_ARGV, _REPLAY_ARGV)):
        _require(set(command) == {"tool", "argv", "returncode", "start_ns", "end_ns"}
                 and command["tool"] == tool and command["argv"] == arguments
                 and type(command["returncode"]) is int and command["returncode"] == 0
                 and type(command["start_ns"]) is int and type(command["end_ns"]) is int
                 and previous <= command["start_ns"] <= command["end_ns"], "invalid native verification command")
        previous = command["end_ns"]
    document = data["vendor_info"]
    _require(document["HashAlgorithm"] == "SHA256" and document["imagepath"] == "images/"
             and document["pkgarg"]["pkgmode"] == 1
             and document["pkgarg"]["productname"] == proof["product"] ==
             _value(execution["effective"], "BASEPKG_PRODUCT"), "package product proof mismatch")
    applications = [image for image in document["imageinfo"] if image["type"] == "PKGFLXAPP"]
    _require(len(applications) == 1 and applications[0]["hash"].lower() == proof["binary"]["sha256"]
             and applications[0]["flashsize"] >= proof["binary"]["size"], "vendor PKGFLXAPP proof mismatch")
    return []


def _identity_problems(execution, inputs, relationship):
    problems = list(relationship)
    if execution["executor"] != "native":
        problems.append("fixture executor is never certified")
    if (inputs["source"]["commit"] == "unknown" or inputs["source"]["dirty_sha256"] == "unknown"
            or inputs["requirement"] is None):
        problems.append("source/requirement identity unknown; cache reuse forbidden")
    if not execution["inputs_unchanged"]:
        problems.append("build inputs changed; cache reuse forbidden")
    return problems


def _validate_data(manifest, data):
    _require(isinstance(manifest, dict) and manifest.get("schema") == SCHEMA, "unsupported bundle schema")
    required = {"schema", "bundle_path", "run_id", "identity_status", "build_identity", "device_identity", "input_id",
                "explicit", "effective", "source", "requirement", "tools", "resources", "files", "limitations"}
    _require(set(manifest) == required and isinstance(manifest["run_id"], str)
             and _NAME.fullmatch(manifest["run_id"]), "invalid bundle fields")
    _relative(manifest["bundle_path"])
    _require(manifest["device_identity"] == IDENTITY_UNKNOWN, "device ELF identity is unproven")
    execution, inputs, output_data, effective = (data[key] for key in ("execution", "inputs", "outputs", "effective"))
    _require(set(inputs) == {"files", "source", "resources", "requirement", "requirement_status",
                             "explicit", "tools", "input_id"}, "invalid input snapshot fields")
    _require(inputs["input_id"] == manifest["input_id"] and
             _digest({key: value for key, value in inputs.items() if key != "input_id"}) == inputs["input_id"],
             "input identity mismatch")
    for collection in (inputs["files"], inputs["resources"], list(inputs["tools"].values())):
        _require(isinstance(collection, list), "missing input collection")
        for item in collection:
            _check_record(item)
        _require(len({item["path"] for item in collection}) == len(collection), "duplicate input records")
    if inputs["requirement"] is not None:
        _check_record(inputs["requirement"])
    _require(inputs["requirement_status"] == ("known" if inputs["requirement"] else "unknown"),
             "requirement status mismatch")
    _require(set(inputs["source"]) == {"commit", "dirty_sha256"}, "invalid source identity")
    _require(inputs["source"]["commit"] == "unknown" or
             re.fullmatch(r"[0-9a-f]{40,64}", inputs["source"]["commit"]), "invalid source commit")
    _require(inputs["source"]["dirty_sha256"] == "unknown" or
             _SHA.fullmatch(inputs["source"]["dirty_sha256"]), "invalid source dirty digest")
    _require(set(output_data) == {"run_id", "files", "selected"}
             and output_data["run_id"] == manifest["run_id"], "missing closed output manifest")
    outputs = output_data["files"]
    _require(isinstance(outputs, list) and outputs, "empty output set")
    for item in outputs:
        _check_record(item)
        _require(item["path"].startswith("gccout/" + manifest["explicit"]["PROJECT"] + "/"), "mixed build directories")
    _require(len({item["path"] for item in outputs}) == len(outputs), "duplicate outputs")
    _require(manifest["explicit"] == inputs["explicit"] == execution["explicit"]
             and manifest["effective"] == execution["effective"] == effective, "configuration identity mismatch")
    for name in ("source", "tools", "resources", "requirement"):
        _require(manifest[name] == inputs[name], "input metadata mismatch: " + name)
    execution_fields = {"schema", "run_id", "executor", "argv", "explicit", "effective", "start_ns", "end_ns",
                        "returncode", "receipts", "input_id", "inputs_unchanged", "output_id", "log",
                        "log_encoding", "package_check"}
    _require(set(execution) == execution_fields and execution["schema"] == "lsdk-build-execution/1"
             and execution["run_id"] == manifest["run_id"] and execution["returncode"] == 0
             and execution["input_id"] == inputs["input_id"] and execution["output_id"] == _digest(outputs)
             and execution["log"] == manifest["files"]["log"]["record"], "invalid execution manifest")
    _require(type(execution["inputs_unchanged"]) is bool and execution["executor"] in ("native", "fixture")
             and type(execution["start_ns"]) is int and type(execution["end_ns"]) is int
             and execution["start_ns"] <= execution["end_ns"], "invalid execution interval")
    _require(isinstance(execution["argv"], list) and len(execution["argv"]) >= 6
             and execution["argv"][0] in ("make", "build.bat", "./build.bat")
             and execution["argv"][1] in ("all", "build")
             and len(execution["argv"][2:]) == len(execution["explicit"])
             and dict(token.split("=", 1) for token in execution["argv"][2:]) == execution["explicit"],
             "execution argv mismatch")
    expected = _expected_outputs(manifest["explicit"], effective)
    _require(expected == output_data["selected"], "selected output mismatch")
    by_path = {item["path"]: item for item in outputs}
    for role, path in expected.items():
        _require(path in by_path and by_path[path]["size"] > 0, "missing/empty " + role)
        record = manifest["files"][role]["record"]
        _require(all(record[key] == by_path[path][key] for key in ("size", "sha256")), "payload outside closed output set")
    relationship = _relationship(execution, outputs, expected)
    problems = _identity_problems(execution, inputs, relationship)
    problems.extend(_package_problems(manifest, data))
    if execution["executor"] == "native":
        _native_edges(execution, inputs, outputs, expected)
    identity = IDENTITY_KNOWN if not problems else IDENTITY_UNKNOWN
    _require(manifest["identity_status"] == manifest["build_identity"] == identity,
             "claimed identity is unsupported by execution evidence")
    return identity, problems, "observed" if not relationship else IDENTITY_UNKNOWN


def verify_bundle(path, root=Path(__file__).resolve().parents[3]):
    """Read-only strict check, including current repository inputs/resources.

    No writes, subprocesses or hardware access. A historical bundle can fail
    against changed repository inputs. package.path is repository-relative and
    is returned only after file closure and metadata validation. verified and
    build_identity describe host provenance only; device_identity is unknown.
    """
    result = {"ok": False, "verified": False, "identity_known": False,
              "integrity_ok": False, "identity_status": IDENTITY_UNKNOWN,
              "build_identity": IDENTITY_UNKNOWN,
              "relationship_status": IDENTITY_UNKNOWN, "certified": False,
              "device_identity": IDENTITY_UNKNOWN, "package": None, "firmware": None,
              "manifest_path": None, "manifest_sha256": None, "record": None, "schema": None,
              "run_id": None, "errors": [], "exit_code": EXIT_INVALID}
    try:
        root = Path(root).resolve()
        bundle = _inside(root, path)
        if bundle.name == "bundle.json":
            bundle = _inside(root, bundle.parent)
        marker = _inside(bundle, "COMPLETE")
        manifest_path = _inside(bundle, "bundle.json")
        _require(marker.is_file() and marker.read_text(encoding="ascii") == _hash(manifest_path) + "\n",
                 "bundle is incomplete or manifest hash changed")
        manifest = _read_json(manifest_path)
        _metadata_safe(manifest)
        _require(isinstance(manifest, dict) and manifest.get("schema") == SCHEMA, "unsupported bundle schema")
        _require(manifest["bundle_path"] == _rel(root, bundle), "bundle is unpublished or its relative path changed")
        result.update({"schema": manifest["schema"], "run_id": manifest.get("run_id")})
        files = manifest["files"]
        _require(isinstance(files, dict) and set(files) in (set(_FILES), set(_FILES) | set(_PROOF_FILES)),
                 "missing/unknown bundle payload")
        file_paths = dict(_FILES, **_PROOF_FILES)
        expected_paths, data = {"bundle.json", "COMPLETE"}, {}
        for role, entry in files.items():
            _require(isinstance(entry, dict) and set(entry) == {"record", "scope"}, "invalid payload metadata")
            record = entry["record"]
            _check_record(record)
            _require(record["path"] == file_paths[role], "unexpected payload path")
            _require(entry["scope"] == ("local_debug_payload_review_before_sharing" if role in _LOCAL else "bundle"),
                     "missing local ELF/MAP payload marking")
            _require(_record(bundle, record["path"]) == record, "payload hash/size mismatch: " + role)
            expected_paths.add(record["path"])
            if role in ("inputs", "execution", "outputs", "effective", "package_proof", "vendor_info"):
                data[role] = _read_json(bundle / record["path"])
                _metadata_safe(data[role])
        actual_paths = {record["path"] for record in _inventory(bundle, bundle / "payload")}
        actual_paths.update(path.name for path in bundle.iterdir() if path.is_file())
        _require(actual_paths == expected_paths and
                 {path.name for path in bundle.iterdir() if path.is_dir()} == {"payload"},
                 "bundle contains undeclared or missing files")
        for role in ("log", "package_log"):
            log = (bundle / _FILES[role]).read_text(encoding="utf-8")
            _require("\x00" not in log and not log.startswith("\ufeff"), "build log is not plain UTF-8")
            _metadata_safe(log)
        identity, problems, relationship = _validate_data(manifest, data)
        inputs = data["inputs"]
        current = _input_snapshot(root, manifest["explicit"]["PROJECT"],
                                  [record["path"] for record in inputs["resources"]],
                                  inputs["requirement"]["path"] if inputs["requirement"] else None)
        _require(current == {key: inputs[key] for key in current},
                 "repository input scope changed: file set or content differs")
        for record in data["inputs"]["tools"].values():
            if not record["path"].startswith("external/"):
                _require(_record(root, record["path"]) == record, "build tool changed")
        package = dict(files["firmware"]["record"])
        package["path"] = _rel(root, bundle / package["path"])
        verified = identity == IDENTITY_KNOWN and not problems
        result.update({"integrity_ok": True, "identity_status": identity, "build_identity": identity,
                       "ok": verified, "verified": verified, "identity_known": verified, "certified": verified,
                       "exit_code": 0 if verified else EXIT_INVALID, "relationship_status": relationship,
                       "package": package, "firmware": {"file": package["path"], "path": package["path"], "size": package["size"],
                                                         "sha256": package["sha256"]},
                       "manifest_path": _rel(root, manifest_path), "errors": problems,
                       "manifest_sha256": _hash(manifest_path)})
        _require(marker.read_text(encoding="ascii") == result["manifest_sha256"] + "\n",
                 "manifest changed during verification")
        if data["inputs"]["requirement"] is not None:
            execution = data["execution"]
            artifacts = []
            for role in ("inputs", "execution", "outputs", "effective", "log", "firmware", "package_proof", "package_log"):
                record = dict(files[role]["record"])
                record.update(path=_rel(root, bundle / record["path"]), role=role)
                artifacts.append(record)
            finished = max([execution["end_ns"]] + [command["end_ns"] for command in data["package_proof"]["commands"]
                                                   if type(command.get("end_ns")) is int])
            result["record"] = {"schema": "lsdk-execution-record/1", "executor": "artifact_bundle.py",
                                "id": "bundle-" + manifest["run_id"], "run_id": manifest["run_id"],
                                "intent_sha256": data["inputs"]["requirement"]["sha256"],
                                "kind": "build", "check": "build", "acceptance_ids": [],
                                "status": "PASS" if verified else "BLOCKED", "exit_code": execution["returncode"],
                                "argv": execution["argv"], "artifacts": artifacts,
                                "started_at": datetime.datetime.fromtimestamp(execution["start_ns"] / 1000000000,
                                                                             datetime.timezone.utc).isoformat(),
                                "finished_at": datetime.datetime.fromtimestamp(finished / 1000000000,
                                                                              datetime.timezone.utc).isoformat(),
                                "detail": "; ".join(problems) if problems else
                                          "host link/MAP, objcopy BIN and native package content verified; device identity unknown"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError) as exc:
        result.update(ok=False, verified=False, identity_known=False, integrity_ok=False,
                      certified=False, build_identity=IDENTITY_UNKNOWN, identity_status=IDENTITY_UNKNOWN,
                      package=None, firmware=None, record=None, exit_code=EXIT_INVALID)
        result["errors"] = ["invalid bundle: " + (str(exc) if isinstance(exc, BundleError) else type(exc).__name__)]
    return result


def build_bundle(root, path, argv, *, requirement=None, resources=(), run_id=None, _executor=None):
    """Execute once from an empty project output; never clean shared gccout.

    The injected executor is only for host tests. Failed attempts leave a
    hidden incomplete archive with no usable completion marker. Private hook
    state, which contains machine paths, is removed before publication.
    """
    root = Path(root).resolve()
    explicit = validate_build_argv(argv, root)
    run_id = run_id or uuid.uuid4().hex
    _require(isinstance(run_id, str) and _NAME.fullmatch(run_id), "invalid run ID")
    destination = _inside(root, path)
    _require(destination.is_relative_to(root / "out") and destination != root / "out", "bundles must be under out/")
    _require(not destination.exists(), "bundle destination already exists")
    with build_lock(root):
        _require(not destination.exists(), "bundle destination already exists")
        output_dir = _inside(root, "gccout/" + explicit["PROJECT"])
        _require(not output_dir.exists() or (output_dir.is_dir() and not any(output_dir.iterdir())),
                 "project gccout is nonempty; refusing stale outputs and automatic cleanup")
        destination.parent.mkdir(parents=True, exist_ok=True)
        stage = destination.parent / (".bundle-partial-" + uuid.uuid4().hex)
        stage.mkdir()
        work = stage / "private"
        work.mkdir()
        try:
            tools, tool_records = _tool_paths(root) if _executor is None else ({}, {})
            inputs = _source_snapshot(root, explicit["PROJECT"], resources, requirement)
            inputs.update({"explicit": explicit, "tools": tool_records})
            inputs["input_id"] = _digest(inputs)
            _metadata_safe(inputs)
            _write(stage / "inputs.json", _json_bytes(inputs))
            result = (_executor or _native_executor)(root, list(argv), work, tools)
            log = _scrub(result["log"], root).replace("\ufeff", "").replace("\x00", "<NUL>")
            _metadata_safe(log)
            _write(stage / "build.log", log.encode("utf-8"))
            if type(result["returncode"]) is not int or result["returncode"] != 0:
                failure = {"returncode": result["returncode"], "run_id": run_id,
                           "argv": list(argv), "input_id": inputs["input_id"],
                           "log": _record(stage, "build.log")}
                _metadata_safe(failure)
                _write(stage / "failed-execution.json", _json_bytes(failure))
                raise BundleError("controlled build failed; no complete archive published")
            effective = result["effective"]
            expected = _expected_outputs(explicit, effective)
            outputs = _inventory(root, output_dir)
            by_path = {item["path"]: item for item in outputs}
            _require(all(name in by_path and by_path[name]["size"] > 0 for name in expected.values()),
                     "build did not produce the complete firmware/ELF/MAP/BIN set")
            for role, name in expected.items():
                target = stage / _FILES[role]
                target.parent.mkdir(exist_ok=True)
                with _inside(root, name).open("rb") as source, target.open("xb") as sink:
                    shutil.copyfileobj(source, sink)
                    sink.flush()
                    os.fsync(sink.fileno())
                _require(_hash(target) == by_path[name]["sha256"], "artifact changed while copying")
            _require(outputs == _inventory(root, output_dir), "output closure changed while copying")
            proof, package_log = _empty_package_proof(), "fixture executor: native package check not run\n"
            file_paths = dict(_FILES)
            if _executor is None:
                check_work = work / "package-check"
                proof, package_log = _native_package_check(root, stage / _FILES["firmware"], stage / _FILES["elf"],
                                                           stage / _FILES["bin"], check_work, tools,
                                                           product=_value(effective, "BASEPKG_PRODUCT"))
                if proof["status"] == "verified":
                    shutil.copyfile(check_work / "extracted-application.bin", stage / _PROOF_FILES["package_app"])
                    shutil.copyfile(check_work / "imagedata.json", stage / _PROOF_FILES["vendor_info"])
                    file_paths.update(_PROOF_FILES)
            _metadata_safe(proof)
            _metadata_safe(package_log)
            _write(stage / _FILES["package_proof"], _json_bytes(proof))
            _write(stage / _FILES["package_log"], package_log.encode("utf-8"))
            _require(outputs == _inventory(root, output_dir), "output closure changed during package verification")
            after = _source_snapshot(root, explicit["PROJECT"], resources, requirement)
            before = {key: inputs[key] for key in ("files", "source", "resources", "requirement", "requirement_status")}
            unchanged = after == before
            if _executor is None:
                unchanged = unchanged and _tool_paths(root)[1] == tool_records
            _require(unchanged, "build inputs/tools changed; no complete archive published")
            execution = {"schema": "lsdk-build-execution/1", "run_id": run_id,
                         "executor": "native" if _executor is None else "fixture",
                         "argv": [argv[0].replace("\\", "/")] + list(argv[1:]),
                         "explicit": explicit, "effective": effective,
                         "start_ns": result["start_ns"], "end_ns": result["end_ns"],
                         "returncode": result["returncode"], "receipts": result["receipts"],
                         "input_id": inputs["input_id"], "inputs_unchanged": unchanged,
                         "output_id": _digest(outputs), "log": _record(stage, "build.log"),
                         "log_encoding": result.get("log_encoding", "utf-8"), "package_check": proof["status"]}
            for receipt in execution["receipts"]:
                _require(receipt.get("run_id") == work.parent.name, "receipt from a different controlled run")
                receipt["run_id"] = run_id
            relationship = _relationship(execution, outputs, expected)
            if _executor is None:
                _native_edges(execution, inputs, outputs, expected)
            output_data = {"run_id": run_id, "files": outputs, "selected": expected}
            for name, value in (("execution", execution), ("outputs", output_data), ("effective", effective)):
                _metadata_safe(value)
                _write(stage / _FILES[name], _json_bytes(value))
            files = {role: {"record": _record(stage, name),
                            "scope": "local_debug_payload_review_before_sharing" if role in _LOCAL else "bundle"}
                     for role, name in file_paths.items()}
            known = not _identity_problems(execution, inputs, relationship) and proof["status"] == "verified"
            identity = IDENTITY_KNOWN if known else IDENTITY_UNKNOWN
            manifest = {"schema": SCHEMA, "bundle_path": _rel(root, destination), "run_id": run_id,
                        "identity_status": identity, "build_identity": identity, "device_identity": IDENTITY_UNKNOWN,
                        "input_id": inputs["input_id"], "explicit": explicit, "effective": effective,
                        "source": inputs["source"], "requirement": inputs["requirement"], "tools": tool_records,
                        "resources": inputs["resources"], "files": files,
                        "limitations": ["local cooperative build evidence; not a signed attestation",
                                        "only exact PKGFLXAPP/BIN equality is supported; other transformations fail closed",
                                        "device ELF identity unknown; SDK/git versions are not unique",
                                        "ELF/MAP are local payloads requiring review before sharing"]}
            _metadata_safe(manifest)
            validation = {"inputs": inputs, "execution": execution, "outputs": output_data,
                          "effective": effective, "package_proof": proof}
            if proof["status"] == "verified":
                validation["vendor_info"] = _read_json(stage / _PROOF_FILES["vendor_info"])
            _validate_data(manifest, validation)
            _write(stage / "bundle.json", _json_bytes(manifest))
            for entry in files.values():
                _require(_record(stage, entry["record"]["path"]) == entry["record"], "staged payload changed")
            checked_work = _inside(root, work)
            _require(checked_work.parent == stage and checked_work.name == "private", "unsafe private work cleanup")
            shutil.rmtree(checked_work)
            _write(stage / "COMPLETE", (_hash(stage / "bundle.json") + "\n").encode("ascii"))
            _require(not destination.exists(), "bundle destination appeared before publication")
            os.rename(stage, destination)
            return verify_bundle(destination, root)
        finally:
            if work.exists():
                checked_work = _inside(root, work)
                _require(checked_work.parent == stage and checked_work.name == "private", "unsafe private work cleanup")
                shutil.rmtree(checked_work)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "_tool":
        _require(len(argv) >= 4, "invalid tool wrapper invocation")
        return _tool_main(argv[1], argv[2], argv[3:])
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("verify", "inspect"):
        command = commands.add_parser(name, help="read-only verification; unknown identity exits 3")
        command.add_argument("path")
        command.add_argument("--root", default=str(Path(__file__).resolve().parents[3]))
    content = commands.add_parser("check-content", help="offline native check of existing files; never certifies a build")
    content.add_argument("package")
    content.add_argument("elf")
    content.add_argument("binary")
    content.add_argument("--root", default=str(Path(__file__).resolve().parents[3]))
    build = commands.add_parser("build", help="fresh controlled build; literal argv follows --")
    build.add_argument("path")
    build.add_argument("--root", default=str(Path(__file__).resolve().parents[3]))
    build.add_argument("--requirement", help="repository-relative requirement card")
    build.add_argument("--resource", action="append", default=[], help="repository-relative required resource/manifest")
    build.add_argument("--run-id")
    if "--" in argv:
        separator = argv.index("--")
        arguments, build_argv = parser.parse_args(argv[:separator]), argv[separator + 1:]
    else:
        arguments, build_argv = parser.parse_args(argv), []
    try:
        if arguments.command == "build":
            result = build_bundle(arguments.root, arguments.path, build_argv,
                                  requirement=arguments.requirement, resources=arguments.resource,
                                  run_id=arguments.run_id)
        elif arguments.command == "check-content":
            _require(not build_argv, "offline content check does not accept a build argv")
            result = check_package_content(arguments.package, arguments.elf, arguments.binary, root=arguments.root)
        else:
            _require(not build_argv, "read-only commands do not accept a build argv")
            result = verify_bundle(arguments.path, arguments.root)
    except (BundleError, OSError, KeyError, TypeError, ValueError) as exc:
        result = {"ok": False, "identity_status": IDENTITY_UNKNOWN,
                  "errors": [type(exc).__name__ + ": " + _scrub(str(exc), Path(arguments.root).resolve())],
                  "exit_code": EXIT_INVALID}
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
