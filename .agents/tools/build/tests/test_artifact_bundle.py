#!/usr/bin/env python3
"""Host tests; opt in to offline vendor replay with LSDK_BUNDLE_NATIVE_FIXTURE=1.

python -B .agents/tools/build/tests/test_artifact_bundle.py
No test compiles, cleans shared outputs, opens ports or flashes hardware.
"""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import artifact_bundle as bundle


SCRIPT = Path(bundle.__file__).resolve()
PROJECT = "test_board"
PREFIX = "gccout/test_board/test_board_NT26F9D0"
ARGV = ["make", "build", "PROJECT=" + PROJECT, "MODEM=NT26F9D0", "MODEMPKG=F9D_A", "BUILD_MODE=demo"]


def put(root, path, content):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return target


def effective(explicit):
    values = dict(explicit, BINNAME="test_board_NT26F9D0", APP_VERSION="01",
                  BASEPKG_OBJ=PREFIX + ".bin", OBJS="gccout/test_board/main.o",
                  LIBS="", LIBURS="", PREBUILDLIBS="components/basePkg/F9D_A/base.a")
    return {key: {"origin": "fixture", "value": value} for key, value in values.items()}


def fixture(*, omit=None, tamper=None, receipts=True, returncode=0, mutate=None, foreign=False):
    def execute(root, argv, work, tools):
        inputs = bundle._read_json(work.parent / "inputs.json")
        if not inputs.get("input_id"):
            raise AssertionError("input identity must be persisted before execution")
        for relative, value in ((PREFIX + ".elf", b"\x7fELF-new"), (PREFIX + ".map", b"new map"),
                                (PREFIX + ".bin", b"new binary"), (PREFIX + "_01.binpkg", b"new vendor package"),
                                ("gccout/test_board/main.o", b"object"), (PREFIX + ".lds", b"linker script")):
            if relative != omit:
                put(root, relative, value)
        def records(names):
            return [bundle._record(root, name) for name in names if (root / name).exists()]
        def event(kind, started, ended, incoming, outgoing, arguments):
            return {"run_id": "foreign" if foreign else work.parent.name, "kind": kind,
                    "start_ns": started, "end_ns": ended, "returncode": 0, "error": None,
                    "inputs": records(incoming), "outputs": records(outgoing), "argv": arguments}
        events = [event("link", 110, 120,
                        ["gccout/test_board/main.o", "components/basePkg/F9D_A/base.a", PREFIX + ".lds"],
                        [PREFIX + ".elf", PREFIX + ".map"], ["-o", PREFIX + ".elf"]),
                  event("objcopy", 130, 140, [PREFIX + ".elf"], [PREFIX + ".bin"],
                        ["-O", "binary", PREFIX + ".elf", PREFIX + ".bin"]),
                  event("package", 150, 160,
                        [PREFIX + ".bin", "components/basePkg/F9D_A/base.bin"], [PREFIX + "_01.binpkg"],
                        ["-M", "-input", PREFIX + ".bin", "-outfile", PREFIX + "_01.binpkg"])]
        if tamper:
            put(root, tamper, b"old artifact imported after link")
        if mutate:
            put(root, mutate, b"changed input")
        return {"returncode": returncode, "start_ns": 100, "end_ns": 200,
                "log": "Build start\n" + str(root / "examples/test_board/main.c") + "\nBuild end\n",
                "effective": effective(dict(token.split("=", 1) for token in argv[2:])),
                "receipts": events if receipts else [], "certified": True, "executor": "native"}
    return execute


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="lsdk-bundle-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        for name, content in (("Makefile", "build:\n"), ("build.bat", "@make.exe %*\n"),
                              ("examples/Makefile", "include project\n"),
                              ("rules/Makefile.defs", "APP_VERSION ?= 01\nBUILD_COMP_SECBOOT_EN ?= n\n"),
                              ("rules/Makefile.modem", "F9D_A_SUPPORT_MODEMS := NT26F9D0\nF8D_A_SUPPORT_MODEMS := NT26F8D0\n"),
                              ("config/default.ini", "config\n"),
                              ("examples/test_board/Makefile", "BUILD_MODE ?= demo\n"),
                              ("examples/test_board/config", "HWDEMO_LCD_EN ?= n\n"),
                              ("examples/test_board/main.c", "int main(void) { return 0; }\n"),
                              ("components/basePkg/F9D_A/base.a", b"library"),
                              ("components/basePkg/F9D_A/base.bin", b"base image"),
                              ("requirements/card.json", '{"goal":"fixture"}\n'),
                              ("resources/manifest.json", '{"assets":[]}\n')):
            put(self.root, name, content)
        put(self.root, ".agents/tools/build/artifact_bundle.py", SCRIPT.read_bytes())
        self.destination = self.root / "out/bundle-one"

    def create(self, executor=None, **keywords):
        return bundle.build_bundle(self.root, "out/bundle-one", ARGV,
                                   requirement="requirements/card.json",
                                   resources=["resources/manifest.json"],
                                   _executor=executor or fixture(), **keywords)

    def reseal(self, modifier):
        manifest_path = self.destination / "bundle.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        modifier(manifest)
        manifest_path.write_bytes(bundle._json_bytes(manifest))
        (self.destination / "COMPLETE").write_text(bundle._hash(manifest_path) + "\n", encoding="ascii")

    def test_closed_fixture_is_integrity_checked_but_never_certified(self):
        result = self.create()
        self.assertTrue(result["integrity_ok"], result)
        self.assertEqual(result["relationship_status"], "observed")
        self.assertEqual(result["identity_status"], "identity_unknown")
        self.assertFalse(result["ok"])
        self.assertFalse(result["certified"])
        self.assertFalse(result["verified"])
        self.assertFalse(result["identity_known"])
        self.assertEqual(result["exit_code"], 3)
        self.assertEqual(result["package"]["path"], "out/bundle-one/payload/firmware.binpkg")
        self.assertEqual(result["package"]["sha256"], bundle._hash(self.destination / "payload/firmware.binpkg"))
        self.assertEqual(result["firmware"]["file"], result["package"]["path"])
        self.assertEqual(result["firmware"]["path"], result["package"]["path"])
        self.assertEqual(result["firmware"]["sha256"], result["package"]["sha256"])
        self.assertEqual(result["manifest_path"], "out/bundle-one/bundle.json")
        self.assertEqual(result["manifest_sha256"], bundle._hash(self.destination / "bundle.json"))
        manifest = json.loads((self.destination / "bundle.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], "lsdk-artifact-bundle/1")
        for role in ("elf", "map"):
            self.assertEqual(manifest["files"][role]["scope"], "local_debug_payload_review_before_sharing")
        self.assertTrue(any("vendor package" in reason for reason in result["errors"]))

    def test_verify_is_read_only_and_no_subprocess(self):
        self.create()
        before = {path.relative_to(self.root): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        with patch.object(bundle.subprocess, "run", side_effect=AssertionError("verify executed a command")):
            self.assertTrue(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])
        after = {path.relative_to(self.root): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_every_required_payload_replacement_fails(self):
        self.create()
        for name in bundle._FILES.values():
            with self.subTest(name=name):
                path = self.destination / name
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                result = bundle.verify_bundle(self.destination, self.root)
                self.assertFalse(result["integrity_ok"], result)
                self.assertIsNone(result["package"])
                path.write_bytes(original)

    def test_current_config_resource_requirement_and_tool_inputs_are_pinned(self):
        self.create()
        for name in ("examples/test_board/config", "resources/manifest.json", "requirements/card.json",
                     ".agents/tools/build/artifact_bundle.py", "components/basePkg/F9D_A/base.bin"):
            with self.subTest(name=name):
                path = self.root / name
                original = path.read_bytes()
                path.write_bytes(original + b"changed")
                self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])
                path.write_bytes(original)

    def test_first_archive_rejects_old_elf_even_with_readable_files(self):
        with self.assertRaisesRegex(bundle.BundleError, "closed output set changed"):
            self.create(fixture(tamper=PREFIX + ".elf"))
        self.assertFalse(self.destination.exists())

    def test_first_archive_rejects_old_map(self):
        with self.assertRaisesRegex(bundle.BundleError, "closed output set changed"):
            self.create(fixture(tamper=PREFIX + ".map"))

    def test_first_archive_rejects_old_package(self):
        with self.assertRaisesRegex(bundle.BundleError, "closed output set changed"):
            self.create(fixture(tamper=PREFIX + "_01.binpkg"))

    def test_preexisting_project_output_never_runs_executor_or_cleans(self):
        old = put(self.root, PREFIX + ".elf", b"unrelated old ELF")
        with self.assertRaisesRegex(bundle.BundleError, "nonempty"), patch.object(bundle, "_native_executor") as execute:
            self.create()
        execute.assert_not_called()
        self.assertEqual(old.read_bytes(), b"unrelated old ELF")

    def test_missing_map_fails_closed(self):
        with self.assertRaisesRegex(bundle.BundleError, "complete firmware"):
            self.create(fixture(omit=PREFIX + ".map"))
        self.assertFalse(self.destination.exists())

    def test_missing_receipts_cannot_claim_identity(self):
        result = self.create(fixture(receipts=False))
        self.assertTrue(result["integrity_ok"], result)
        self.assertFalse(result["ok"])
        self.assertEqual(result["relationship_status"], "identity_unknown")
        self.assertTrue(any("link edge" in reason for reason in result["errors"]))

    def test_failed_build_has_log_and_inputs_but_no_published_bundle(self):
        with self.assertRaisesRegex(bundle.BundleError, "controlled build failed"):
            self.create(fixture(returncode=2))
        self.assertFalse(self.destination.exists())
        partial = next((self.root / "out").glob(".bundle-partial-*"))
        self.assertTrue((partial / "inputs.json").is_file())
        self.assertTrue((partial / "build.log").is_file())
        self.assertFalse((partial / "private").exists())
        self.assertFalse(bundle.verify_bundle(partial, self.root)["ok"])

    def test_changed_inputs_during_build_never_publish(self):
        with self.assertRaisesRegex(bundle.BundleError, "build inputs/tools changed"):
            self.create(fixture(mutate="examples/test_board/main.c"))
        self.assertFalse(self.destination.exists())

    def test_foreign_run_receipts_fail(self):
        with self.assertRaisesRegex(bundle.BundleError, "different controlled run"):
            self.create(fixture(foreign=True))

    def test_unknown_schema_and_missing_fields_fail_even_with_new_marker(self):
        self.create()
        original = (self.destination / "bundle.json").read_bytes()
        for modifier in (lambda manifest: manifest.update(schema="lsdk-artifact-bundle/999"),
                         lambda manifest: manifest.pop("tools"),
                         lambda manifest: manifest["files"].pop("execution"),
                         lambda manifest: manifest.update(identity_status="certified")):
            with self.subTest(modifier=modifier):
                (self.destination / "bundle.json").write_bytes(original)
                self.reseal(modifier)
                self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])

    def test_metadata_contains_no_machine_paths_or_fixed_ports(self):
        self.create()
        for path in self.destination.glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            bundle._metadata_safe(data)
            self.assertNotIn(str(self.root), path.read_text(encoding="utf-8"))
        text = bundle._scrub("C:" + "/private/file.c /home/user/a.c COM" + "77 token=abc", self.root)
        bundle._metadata_safe(text)
        self.assertNotIn("abc", text)
        self.assertNotIn("COM" + "77", text)
        text = bundle._scrub("-I/usr/include -L/opt/lib /private token=123 password=456", self.root)
        bundle._metadata_safe(text)
        self.assertNotIn("/usr", text)
        self.assertNotIn("/private", text)
        with self.assertRaises(bundle.BundleError):
            bundle._metadata_safe("token=<redacted> password=still-secret")

    def test_missing_completion_marker_fails(self):
        self.create()
        marker = self.destination / "COMPLETE"
        marker.unlink()
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])

    def test_additional_file_or_payload_directory_fails_closed(self):
        self.create()
        extra = put(self.destination, "payload/__pycache__/hidden", b"undeclared")
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])
        extra.unlink()

    def test_duplicate_destination_never_overwrites(self):
        self.create()
        before = (self.destination / "COMPLETE").read_bytes()
        with self.assertRaisesRegex(bundle.BundleError, "already exists"):
            self.create()
        self.assertEqual(before, (self.destination / "COMPLETE").read_bytes())

    def test_interrupted_publish_never_exposes_complete_destination(self):
        with patch.object(bundle.os, "rename", side_effect=OSError("injected interruption")):
            with self.assertRaises(OSError):
                self.create()
        self.assertFalse(self.destination.exists())
        partial = next((self.root / "out").glob(".bundle-partial-*"))
        self.assertFalse(bundle.verify_bundle(partial, self.root)["integrity_ok"])

    def test_lock_excludes_another_process(self):
        with bundle.build_lock(self.root):
            process = subprocess.run([sys.executable, "-B", str(SCRIPT), "build", "out/other",
                                      "--root", str(self.root), "--"] + ARGV,
                                     capture_output=True, text=True, check=False, timeout=15)
        self.assertEqual(process.returncode, 3, process.stderr)
        self.assertIn("lock is busy", process.stdout)

    def test_concurrent_build_does_not_publish_or_overwrite_other_run(self):
        entered, release = threading.Event(), threading.Event()
        completed, errors = [], []
        def delayed(root, argv, work, tools):
            entered.set()
            if not release.wait(10):
                raise AssertionError("test release timed out")
            return fixture()(root, argv, work, tools)
        def first():
            try:
                completed.append(self.create(delayed))
            except Exception as exc:
                errors.append(exc)
        thread = threading.Thread(target=first)
        thread.start()
        try:
            self.assertTrue(entered.wait(10))
            self.assertFalse(self.destination.exists())
            with self.assertRaisesRegex(bundle.BundleError, "lock is busy"):
                self.create()
        finally:
            release.set()
            thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(completed[0]["integrity_ok"])

    def test_argv_validation_rejects_wrong_target_matrix_and_injection(self):
        invalid = [ARGV[:1] + ["cleanall"] + ARGV[2:], ARGV + ["PROJECT=test_board"],
                   ARGV + ["SHELL=cmd"], ARGV + ["HWDEMO_LCD_EN=1"],
                   ARGV + ["HWDEMO_LCD_EN=$(shell_whoami)"], ARGV + ["HWDEMO_LCD_EN=y&whoami"],
                   ARGV + ["API_TOKEN=secret"], ARGV[:3] + ["MODEM=NT26F8D0"] + ARGV[4:],
                   ARGV[:-1] + ["BUILD_MODE=other"], ARGV[:-1],
                   ARGV[:2] + ["PROJECT=../outside"] + ARGV[3:],
                   ["cmd", "/c"] + ARGV, ARGV + ["-j4"]]
        for arguments in invalid:
            with self.subTest(arguments=arguments), self.assertRaises(bundle.BundleError):
                bundle.validate_build_argv(arguments, self.root)
        self.assertEqual(bundle.validate_build_argv(ARGV + ["HWDEMO_LCD_EN=y"], self.root)["HWDEMO_LCD_EN"], "y")

    def test_verify_cli_returns_nonzero_for_unknown_and_rejects_import_command(self):
        self.create()
        for command in ("verify", "inspect"):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = bundle.main([command, "out/bundle-one", "--root", str(self.root)])
            self.assertEqual(code, 3)
            self.assertFalse(json.loads(output.getvalue())["ok"])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            bundle.main(["import", "out/made-up", "--root", str(self.root)])
        self.assertEqual(error.exception.code, 2)

    def test_returned_record_conforms_to_shared_evidence_contract(self):
        path = SCRIPT.parents[1] / "product/evidence.py"
        if not path.exists():
            self.skipTest("shared evidence.py is not installed")
        spec = importlib.util.spec_from_file_location("shared_bundle_evidence", path)
        evidence = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(evidence)
        result = self.create()
        record = evidence.validate_record(result["record"], root=self.root,
                                          run_id=result["run_id"],
                                          intent_sha256=bundle._hash(self.root / "requirements/card.json"))
        self.assertEqual(record["status"], "BLOCKED")
        self.assertEqual(record["executor"], "artifact_bundle.py")
        self.assertEqual(record["kind"], "build")
        self.assertEqual(record["check"], "build")

    def test_input_identity_changes_with_uncommitted_source_or_switches(self):
        first = bundle._source_snapshot(self.root, PROJECT, ["resources/manifest.json"], "requirements/card.json")
        first["explicit"] = bundle.validate_build_argv(ARGV, self.root)
        changed_switch = dict(first, explicit=dict(first["explicit"], HWDEMO_LCD_EN="y"))
        self.assertNotEqual(bundle._digest(first), bundle._digest(changed_switch))
        put(self.root, "examples/test_board/main.c", "different source without a commit\n")
        changed_source = bundle._source_snapshot(self.root, PROJECT, ["resources/manifest.json"], "requirements/card.json")
        changed_source["explicit"] = first["explicit"]
        self.assertNotEqual(bundle._digest(first), bundle._digest(changed_source))

    def test_first_archive_checks_consumer_digest_not_only_output_digests(self):
        def mixed(root, argv, work, tools):
            result = fixture()(root, argv, work, tools)
            result["receipts"][1]["inputs"][0]["sha256"] = "0" * 64
            return result
        with self.assertRaisesRegex(bundle.BundleError, "unlinked elf"):
            self.create(mixed)

    def test_missing_requirement_is_unknown_and_has_no_claimable_record(self):
        result = bundle.build_bundle(self.root, "out/no-card", ARGV, _executor=fixture())
        self.assertTrue(result["integrity_ok"], result)
        self.assertIsNone(result["record"])
        self.assertFalse(result["verified"])

    def test_manifest_path_and_directory_have_same_public_result(self):
        first = self.create()
        second = bundle.verify_bundle(first["manifest_path"], root=self.root)
        self.assertEqual(first, second)

    def test_default_asset_manifest_is_also_an_input_pin(self):
        asset_manifest = put(self.root, ".agents/tools/assets/manifest.json", '{"schema":"lsdk-assets/1","assets":[]}\n')
        result = self.create()
        self.assertTrue(result["integrity_ok"], result)
        asset_manifest.write_text("changed resource manifest", encoding="utf-8")
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])

    def test_rehashed_invalid_utf8_log_fails(self):
        self.create()
        (self.destination / "build.log").write_bytes(b"\xff\xfeinvalid utf16")
        self.reseal(lambda manifest: manifest["files"]["log"].update(record=bundle._record(self.destination, "build.log")))
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])

    def test_path_traversal_and_fixed_ports_in_metadata_fail(self):
        self.create()
        original = (self.destination / "bundle.json").read_bytes()
        for modify in (lambda manifest: manifest["files"]["elf"]["record"].update(path="../foreign.elf"),
                       lambda manifest: manifest["limitations"].append("COM" + "88"),
                       lambda manifest: manifest["limitations"].append("C:" + "/host/private")):
            (self.destination / "bundle.json").write_bytes(original)
            self.reseal(modify)
            self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])

    def test_partial_copy_never_publishes(self):
        with patch.object(bundle.shutil, "copyfileobj", side_effect=OSError("copy interrupted")):
            with self.assertRaises(OSError):
                self.create()
        self.assertFalse(self.destination.exists())
        for partial in (self.root / "out").glob(".bundle-partial-*"):
            self.assertFalse(bundle.verify_bundle(partial, self.root)["ok"])


class BuildLockTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="lsdk-bundle-lock-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.lock = self.root / "out/locks/build-gccout.lock"

    def stop_holder(self, process):
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=10)

    def holder(self, ending):
        code = (
            "import os, sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, sys.argv[1])\nimport artifact_bundle as bundle\n"
            "with bundle.build_lock(Path(sys.argv[2])):\n"
            "    print('LOCKED', flush=True)\n"
            "    sys.stdin.readline()\n"
            "    if sys.argv[3] == 'abrupt':\n        os._exit(23)\n"
            "    if sys.argv[3] == 'exception':\n        raise RuntimeError('owner failed')\n"
        )
        process = subprocess.Popen([sys.executable, "-B", "-c", code, str(SCRIPT.parent),
                                    str(self.root), ending], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8")
        self.addCleanup(self.stop_holder, process)
        ready = queue.Queue()
        threading.Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
        self.assertEqual(ready.get(timeout=10), "LOCKED\n")
        return process

    def contender(self):
        code = (
            "import sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, sys.argv[1])\nimport artifact_bundle as bundle\n"
            "try:\n"
            "    with bundle.build_lock(Path(sys.argv[2])):\n        print('acquired')\n"
            "except bundle.BundleError as exc:\n    print(str(exc))\n    sys.exit(3)\n"
        )
        return subprocess.run([sys.executable, "-B", "-c", code, str(SCRIPT.parent), str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", check=False, timeout=10)

    def assert_owner_release(self, ending):
        owner = self.holder(ending)
        inode = self.lock.stat().st_ino
        denied = self.contender()
        self.assertEqual(denied.returncode, 3, denied.stderr)
        self.assertIn("lock is busy", denied.stdout)
        self.assertTrue(self.lock.is_file())
        self.assertEqual(self.lock.stat().st_ino, inode)
        if ending == "terminate":
            owner.terminate()
            owner.communicate(timeout=10)
            self.assertNotEqual(owner.returncode, 0)
        else:
            _, errors = owner.communicate("release\n", timeout=10)
            self.assertEqual(owner.returncode, {"normal": 0, "exception": 1, "abrupt": 23}[ending], errors)
        previous = bundle._read_json(self.lock)
        self.assertEqual(previous["pid"], owner.pid)
        admitted = self.contender()
        self.assertEqual(admitted.returncode, 0, admitted.stderr)
        self.assertEqual(admitted.stdout.strip(), "acquired")
        self.assertEqual(self.lock.stat().st_ino, inode)
        self.assertNotEqual(bundle._read_json(self.lock)["owner"], previous["owner"])

    def test_child_holder_excludes_competitors_until_normal_exit(self):
        self.assert_owner_release("normal")

    def test_child_exception_releases_os_lock(self):
        self.assert_owner_release("exception")

    def test_abrupt_child_exit_without_cleanup_releases_os_lock(self):
        self.assert_owner_release("abrupt")

    def test_terminated_child_releases_os_lock(self):
        self.assert_owner_release("terminate")

    def test_stale_or_corrupt_diagnostics_do_not_hold_an_os_lock(self):
        put(self.root, "out/locks/build-gccout.lock", "partial stale diagnostic")
        inode = self.lock.stat().st_ino
        with bundle.build_lock(self.root):
            self.assertTrue(self.lock.is_file())
        self.assertEqual(self.lock.stat().st_ino, inode)
        self.assertEqual(bundle._read_json(self.lock)["pid"], os.getpid())
        self.assertFalse((self.root / ".artifact-bundle-gccout.lock").exists())


class NativeProofFixture:
    def setUp(self):
        BundleTests.setUp(self)
        suffix = ".exe" if os.name == "nt" else ""
        self.tools = {name: "tools/mock/" + name + suffix for name in ("gcc", "objcopy", "fcelf")}
        for name, path in self.tools.items():
            put(self.root, path, "mock native " + name)
        put(self.root, "tools/flashtools/flash_cli/flash.py",
            (SCRIPT.parents[3] / "tools/flashtools/flash_cli/flash.py").read_bytes())
        self.original_snapshot = bundle._source_snapshot

    def tool_records(self, root):
        records = {name: bundle._record(root, path) for name, path in self.tools.items()}
        records["package_integrity"] = bundle._record(root, "tools/flashtools/flash_cli/flash.py")
        return dict(self.tools), records

    def snapshot(self, *args):
        snapshot = self.original_snapshot(*args)
        snapshot["source"] = {"commit": "a" * 40, "dirty_sha256": bundle._digest(snapshot["files"])}
        return snapshot

    def native_build(self, root, argv, work, tools):
        result = fixture()(root, argv, work, tools)
        result["effective"]["BASEPKG_PRODUCT"] = {"origin": "file", "value": "EC718HM_PRD"}
        result["receipts"][0]["argv"] = ["-T", PREFIX + ".lds", "-o", PREFIX + ".elf",
                                          "gccout/test_board/main.o", "components/basePkg/F9D_A/base.a",
                                          "-Wl,-Map=" + PREFIX + ".map"]
        result["receipts"][2]["argv"] = ["-M", "-input", "components/basePkg/F9D_A/base.bin",
                                          "-input", PREFIX + ".bin", "-addrname", "PKGFLXAPP_APP0_LNA",
                                          "-flashsize", "PKGFLXAPP_APP0_SIZE", "-productname", "EC718HM_PRD",
                                          "-outfile", PREFIX + "_01.binpkg"]
        for receipt, tool in zip(result["receipts"], ("gcc", "objcopy", "fcelf")):
            receipt["tool"] = tool
            receipt["executable"] = bundle._record(root, tools[tool])
        return result

    def offline_command(self, command, *, cwd, **keywords):
        work = Path(cwd)
        self.assertNotIn("shell", keywords)
        self.assertEqual(keywords["timeout"], 60)
        if command[1:] == bundle._EXTRACT_ARGV:
            app = put(work, "images/app.bin", b"new binary")
            base = put(work, "images/base.bin", b"base image")
            document = {"HashAlgorithm": "SHA256", "imagepath": "images/", "version": "111",
                        "pkgarg": {"pkgmode": 1, "productname": "EC718HM_PRD"},
                        "imageinfo": [{"file": path.name, "type": kind, "hash": bundle._hash(path).upper(),
                                       "addr": 100, "flashsize": 1024}
                                      for path, kind in ((base, "AP"), (app, "PKGFLXAPP"))]}
            put(work, "imagedata.json", bundle._json_bytes(document))
        elif command[1:] == bundle._REPLAY_ARGV:
            put(work, "application-from-elf.bin", b"new binary")
        else:
            raise AssertionError("unexpected subprocess; only extraction and objcopy are allowed")
        return subprocess.CompletedProcess(command, 0, b"offline command done\n", b"")

    def create_native(self, *, command=None, executor=None, requirement="requirements/card.json"):
        with patch.object(bundle, "_source_snapshot", side_effect=self.snapshot), \
                patch.object(bundle, "_tool_paths", side_effect=self.tool_records), \
                patch.object(bundle, "_native_executor", side_effect=executor or self.native_build), \
                patch.object(bundle.subprocess, "run", side_effect=command or self.offline_command):
            return bundle.build_bundle(self.root, "out/bundle-one", ARGV,
                                       requirement=requirement, resources=["resources/manifest.json"])

    def rewrite(self, role, modifier):
        path = self.destination / bundle._FILES.get(role, bundle._PROOF_FILES.get(role))
        document = bundle._read_json(path)
        modifier(document)
        path.write_bytes(bundle._json_bytes(document))
        BundleTests.reseal(self, lambda manifest: manifest["files"][role].update(record=bundle._record(self.destination, path)))

class NativeProofTests(NativeProofFixture, unittest.TestCase):
    def test_native_protocol_can_prove_host_and_pass_build_contract_while_device_stays_unknown(self):
        result = self.create_native()
        self.assertTrue(result["verified"], result)
        self.assertTrue(result["identity_known"])
        self.assertTrue(result["certified"])
        self.assertEqual(result["build_identity"], "known")
        self.assertEqual(result["identity_status"], "known")
        self.assertEqual(result["device_identity"], "identity_unknown")
        self.assertEqual(result["record"]["check"], "build")
        self.assertEqual(result["record"]["status"], "PASS")
        self.assertEqual(result["exit_code"], 0)
        evidence_path = SCRIPT.parents[3] / ".agents/tools/product/evidence.py"
        spec = importlib.util.spec_from_file_location("native_build_evidence", evidence_path)
        evidence = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(evidence)
        self.assertEqual(evidence.validate_record(result["record"], root=self.root)["status"], "PASS")
        with patch.object(bundle.subprocess, "run", side_effect=AssertionError("verify must remain read-only")):
            self.assertTrue(bundle.verify_bundle(result["manifest_path"], root=self.root)["verified"])
        for name in ("package-proof.json", "package-info.json", "package-check.log"):
            self.assertNotIn(str(self.root), (self.destination / name).read_text(encoding="utf-8"))

    def test_native_extracted_payload_and_vendor_manifest_are_pinned(self):
        self.create_native()
        for relative in bundle._PROOF_FILES.values():
            with self.subTest(relative=relative):
                path = self.destination / relative
                original = path.read_bytes()
                path.write_bytes(original + b"tampered")
                self.assertFalse(bundle.verify_bundle(self.destination, self.root)["verified"])
                path.write_bytes(original)

    def test_resealed_unknown_package_proof_schema_fails_closed(self):
        self.create_native()
        self.rewrite("package_proof", lambda proof: proof.update(schema="unknown/99"))
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["integrity_ok"])

    def test_resealed_extraction_command_cannot_be_switched_to_hardware_command(self):
        self.create_native()
        self.rewrite("package_proof", lambda proof: proof["commands"][0].update(argv=["burnbatch"]))
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["verified"])

    def test_resealed_package_content_digest_cannot_disagree_with_controlled_bin(self):
        self.create_native()
        self.rewrite("package_proof", lambda proof: proof["replayed_bin"].update(sha256="0" * 64))
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["verified"])

    def test_resealed_vendor_manifest_cannot_disagree_with_extracted_app(self):
        self.create_native()
        self.rewrite("vendor_info", lambda document: document["imageinfo"][1].update(hash="0" * 64))
        self.rewrite("package_proof", lambda proof: proof.update(vendor_info=bundle._record(self.destination, "package-info.json")))
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["verified"])

    def test_resealed_native_link_argv_cannot_disagree_with_receipts(self):
        self.create_native()
        self.rewrite("execution", lambda execution: execution["receipts"][0].update(argv=["-o", "old.elf"]))
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["verified"])

    def test_unproven_device_identity_cannot_be_promoted(self):
        self.create_native()
        BundleTests.reseal(self, lambda manifest: manifest.update(device_identity="known"))
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["verified"])

    def test_valid_package_content_without_requirement_cannot_pass(self):
        result = self.create_native(requirement=None)
        self.assertFalse(result["verified"])
        self.assertIsNone(result["record"])
        self.assertTrue(result["integrity_ok"], result)

    def test_new_native_input_files_invalidate_certified_bundle(self):
        self.assertTrue(self.create_native()["certified"])
        for name in ("components/basePkg/F9D_A/lib/new-native-input.a", "rules/new-rule.mk",
                     "config/new-config.ini", "examples/test_board/new-source.c"):
            with self.subTest(path=name):
                added = put(self.root, name, b"new input absent from original closure")
                result = bundle.verify_bundle(self.destination, self.root)
                self.assertFalse(result["certified"], result)
                self.assertFalse(result["verified"], result)
                self.assertEqual(result["exit_code"], 3)
                self.assertIsNone(result["package"])
                self.assertIn("repository input scope changed", result["errors"][0])
                added.unlink()
                self.assertTrue(bundle.verify_bundle(self.destination, self.root)["certified"])

    def test_new_automatic_asset_manifest_invalidates_certified_bundle(self):
        self.assertTrue(self.create_native()["certified"])
        put(self.root, ".agents/tools/assets/manifest.json", '{"assets": []}\n')
        result = bundle.verify_bundle(self.destination, self.root)
        self.assertFalse(result["certified"], result)
        self.assertIn("repository input scope changed", result["errors"][0])

    def test_unrelated_output_changes_preserve_certification_without_subprocesses(self):
        self.assertTrue(self.create_native()["certified"])
        put(self.root, "out/other-session/partial-build.log", b"independent output")
        put(self.root, "gccout/other-project/new-output.a", b"independent project output")
        with patch.object(bundle.subprocess, "run", side_effect=AssertionError("verify executed a command")):
            self.assertTrue(bundle.verify_bundle(self.destination, self.root)["certified"])

    def test_native_tool_change_invalidates_proven_bundle(self):
        self.create_native()
        put(self.root, self.tools["fcelf"], b"different vendor tool")
        self.assertFalse(bundle.verify_bundle(self.destination, self.root)["verified"])

    def test_native_check_failure_blocks_build_record(self):
        def fail(command, **keywords):
            return subprocess.CompletedProcess(command, 9, b"bad vendor package", b"")
        result = self.create_native(command=fail)
        self.assertTrue(result["integrity_ok"], result)
        self.assertFalse(result["verified"])
        self.assertEqual(result["record"]["status"], "BLOCKED")
        self.assertEqual(result["record"]["check"], "build")
        self.assertEqual(result["exit_code"], 3)

    def test_fixture_cannot_promote_itself_by_returning_native_package_proof(self):
        def impersonate(root, argv, work, tools):
            result = fixture()(root, argv, work, tools)
            result.update(package_check="verified", proof={"status": "verified"}, identity_status="known")
            return result
        result = BundleTests.create(self, impersonate)
        self.assertFalse(result["verified"])
        self.assertEqual(result["record"]["status"], "BLOCKED")


class OfflineFailureTests(NativeProofFixture, unittest.TestCase):
    def run_content_check(self, mutation, *, app_bounds=None):
        package = put(self.root, "inputs/firmware.binpkg", b"new vendor package")
        elf = put(self.root, "inputs/application.elf", b"new ELF")
        binary = put(self.root, "inputs/application.bin", b"new binary")
        name = "offline" if app_bounds is None else f"offline-{app_bounds[0]}-{app_bounds[1]}"
        work = self.root / "out" / name
        def execute(command, **keywords):
            result = self.offline_command(command, **keywords)
            mutation(command[1:], Path(keywords["cwd"]))
            return result
        with patch.object(bundle.subprocess, "run", side_effect=execute):
            return bundle._native_package_check(self.root, package, elf, binary, work, self.tools,
                                                product="EC718HM_PRD", app_bounds=app_bounds)

    def test_application_payload_must_fit_the_vetted_partition(self):
        payload_end = 100 + len(b"new binary")
        for bounds, accepted in (((100, payload_end), True),
                                 ((100, payload_end - 1), False),
                                 ((99, payload_end), False)):
            with self.subTest(bounds=bounds):
                proof, _ = self.run_content_check(lambda *_: None, app_bounds=bounds)
                if accepted:
                    self.assertEqual(proof["status"], "verified")
                    self.assertEqual((proof["app_address"], proof["app_end_exclusive"]), bounds)
                else:
                    self.assertIn("PKGFLXAPP payload outside the application partition",
                                  proof["problems"][-1])

    def assert_content_failure(self, mutation, reason):
        proof, log = self.run_content_check(mutation)
        self.assertEqual(proof["status"], "identity_unknown", proof)
        self.assertIn(reason, " ".join(proof["problems"]))
        self.assertNotIn("flash.check_package_integrity: PASS", log)
        bundle._metadata_safe(proof)
        bundle._metadata_safe(log)

    def mutate_vendor(self, modifier):
        def mutate(arguments, work):
            if arguments == bundle._EXTRACT_ARGV:
                path = work / "imagedata.json"
                document = bundle._read_json(path)
                modifier(document, work)
                path.write_bytes(bundle._json_bytes(document))
        return mutate

    def test_valid_vendor_extraction_with_different_app_bytes_is_blocked(self):
        def replace(document, work):
            path = put(work, "images/app.bin", b"old application from another build")
            document["imageinfo"][1]["hash"] = bundle._hash(path)
        self.assert_content_failure(self.mutate_vendor(replace), "unsupported transformation")

    def test_missing_image_hash_does_not_use_flash_checkers_optional_hash_fallback(self):
        self.assert_content_failure(self.mutate_vendor(lambda doc, work: doc["imageinfo"][1].pop("hash")),
                                    "unsupported vendor image fields")

    def test_wrong_extracted_hash_is_rejected_by_reused_flash_checker(self):
        self.assert_content_failure(self.mutate_vendor(lambda doc, work: doc["imageinfo"][1].update(hash="0" * 64)),
                                    "flash.check_package_integrity")

    def test_missing_or_ambiguous_app_image_fails_closed(self):
        self.assert_content_failure(self.mutate_vendor(lambda doc, work: doc["imageinfo"][1].update(type="AP")),
                                    "missing/ambiguous PKGFLXAPP")

    def test_extra_extracted_file_fails_closure(self):
        self.assert_content_failure(self.mutate_vendor(lambda doc, work: put(work, "images/foreign.bin", b"old")),
                                    "not a closed set")

    def test_vendor_traversal_filename_fails_closed(self):
        self.assert_content_failure(self.mutate_vendor(lambda doc, work: doc["imageinfo"][1].update(file="../app.bin")),
                                    "unsafe relative path")

    def test_unsupported_vendor_product_fails_closed(self):
        self.assert_content_failure(self.mutate_vendor(lambda doc, work: doc["pkgarg"].update(productname="OTHER_PRODUCT")),
                                    "vendor product differs")

    def test_replayed_elf_must_produce_controlled_bin_bytes(self):
        def mutate(arguments, work):
            if arguments == bundle._REPLAY_ARGV:
                put(work, "application-from-elf.bin", b"different ELF binary")
        self.assert_content_failure(mutate, "objcopy replay differs")

    def test_original_elf_change_during_offline_check_fails_closed(self):
        def mutate(arguments, work):
            if arguments == bundle._REPLAY_ARGV:
                put(self.root, "inputs/application.elf", b"changed original")
        self.assert_content_failure(mutate, "verification input changed")

    def test_original_vendor_tool_change_during_check_fails_closed(self):
        def mutate(arguments, work):
            if arguments == bundle._REPLAY_ARGV:
                put(self.root, self.tools["fcelf"], b"different vendor executable")
        self.assert_content_failure(mutate, "verification tools changed")

    def test_timeout_does_not_create_content_proof(self):
        def timeout(command, **keywords):
            raise subprocess.TimeoutExpired(command, 60)
        result = self.create_native(command=timeout)
        self.assertFalse(result["verified"])
        self.assertEqual(result["record"]["status"], "BLOCKED")
        self.assertTrue(any("TimeoutExpired" in reason for reason in result["errors"]))

    def test_missing_vendor_dependency_returns_specific_unknown(self):
        (self.root / self.tools["fcelf"]).unlink()
        package = put(self.root, "inputs/firmware.binpkg", b"vendor package")
        elf = put(self.root, "inputs/application.elf", b"ELF")
        binary = put(self.root, "inputs/application.bin", b"BIN")
        proof, log = bundle._native_package_check(self.root, package, elf, binary,
                                                  self.root / "out/offline", self.tools)
        self.assertEqual(proof["status"], "identity_unknown")
        self.assertIn("required regular file missing", log)

    def test_flash_reuse_executes_only_pure_functions_without_importing_serial_or_main(self):
        path = self.root / "tools/flashtools/flash_cli/flash.py"
        path.write_text("raise AssertionError('flash CLI imported')\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
        with patch.dict(sys.modules, {"serial": None, "serial.tools": None}):
            proof, log = self.run_content_check(lambda arguments, work: None)
        self.assertEqual(proof["status"], "verified", proof)
        self.assertIn("flash.check_package_integrity: PASS", log)


@unittest.skipUnless(os.environ.get("LSDK_BUNDLE_NATIVE_FIXTURE") == "1", "offline native fixture is opt-in")
class NativeVendorTests(unittest.TestCase):
    def setUp(self):
        self.source_root = SCRIPT.parents[3]
        self.temporary = tempfile.TemporaryDirectory(prefix="lsdk-real-vendor-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        suffix = ".exe" if os.name == "nt" else ""
        files = ["tools/fcelf/fcelf" + suffix, "tools/toolchain/gcc/bin/arm-none-eabi-objcopy" + suffix,
                 "tools/flashtools/flash_cli/flash.py"]
        prefix = "gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F9D0"
        sources = {"inputs/firmware.binpkg": prefix + "_01.binpkg", "inputs/application.elf": prefix + ".elf",
                   "inputs/application.bin": prefix + ".bin", "inputs/application.map": prefix + ".map"}
        sources.update({name: name for name in files})
        if not all((self.source_root / name).is_file() for name in sources.values()):
            self.skipTest("native tool or explicitly named existing build artifact unavailable")
        self.before = {name: bundle._record(self.source_root, name) for name in sources.values()}
        for target, source in sources.items():
            put(self.root, target, (self.source_root / source).read_bytes())
        self.assertEqual(self.before, {name: bundle._record(self.source_root, name) for name in sources.values()},
                         "existing artifacts changed concurrently; no coherent offline fixture")

    def check(self):
        return bundle.check_package_content("inputs/firmware.binpkg", "inputs/application.elf",
                                            "inputs/application.bin", root=self.root)

    def test_real_fcelf_extract_and_objcopy_replay_match_existing_package_without_certifying_import(self):
        result = self.check()
        self.assertTrue(result["content_ok"], result)
        self.assertFalse(result["verified"])
        self.assertFalse(result["identity_known"])
        self.assertEqual(result["build_identity"], "identity_unknown")
        self.assertEqual(result["device_identity"], "identity_unknown")
        self.assertEqual(result["proof"]["binary"]["sha256"], result["proof"]["extracted_app"]["sha256"])
        print("NATIVE_OFFLINE_CONTENT_PASS " + json.dumps({"size": result["proof"]["binary"]["size"],
                                                          "sha256": result["proof"]["binary"]["sha256"],
                                                          "product": result["proof"]["product"],
                                                          "device_identity": result["device_identity"]}))
        self.assertEqual(self.before, {name: bundle._record(self.source_root, name) for name in self.before})

    def test_real_vendor_package_rejects_a_different_real_elf(self):
        alternate = self.source_root / "components/basePkg/F9D_A/ap_lierda_app.elf"
        if not alternate.is_file():
            self.skipTest("alternate vendor ELF unavailable")
        put(self.root, "inputs/application.elf", alternate.read_bytes())
        result = self.check()
        self.assertFalse(result["content_ok"], result)
        self.assertFalse(result["verified"])
        self.assertTrue(any("objcopy replay differs" in reason for reason in result["proof"]["problems"]), result)

    def test_real_vendor_extraction_rejects_truncated_package(self):
        path = self.root / "inputs/firmware.binpkg"
        path.write_bytes(path.read_bytes()[:128])
        result = self.check()
        self.assertFalse(result["content_ok"], result)
        self.assertFalse(result["verified"])
        self.assertTrue(result["proof"]["problems"], result)


class ToolReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="lsdk-tools-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.work = self.root / "out/session/private"
        (self.work / "receipts").mkdir(parents=True)
        self.executable = put(self.root, "tools/fake-objcopy", b"unexecuted fixture tool")
        put(self.root, "gccout/project/input.elf", b"\x7fELF")
        put(self.work, "session.json", bundle._json_bytes({"root": str(self.root), "work": str(self.work),
                                                        "run_id": "session", "tools": {"objcopy": "tools/fake-objcopy"}}))

    def tool(self, action):
        arguments = ["-O", "binary", "gccout/project/input.elf", "gccout/project/output.bin"]
        with patch.object(bundle.Path, "cwd", return_value=self.root):
            with patch.object(bundle.subprocess, "run", side_effect=action) as execute:
                code = bundle._tool_main(self.work / "session.json", "objcopy", arguments)
        receipt = json.loads(next((self.work / "receipts").glob("*.json")).read_text(encoding="utf-8"))
        return code, receipt, execute

    def test_tool_receipt_hashes_inputs_and_outputs_around_actual_executor(self):
        def execute(command, **keywords):
            self.assertEqual(command[0], str(self.executable))
            put(self.root, "gccout/project/output.bin", b"binary")
            return subprocess.CompletedProcess(command, 0)
        code, receipt, process = self.tool(execute)
        self.assertEqual(code, 0, receipt)
        process.assert_called_once()
        self.assertEqual(receipt["inputs"], [bundle._record(self.root, "gccout/project/input.elf")])
        self.assertEqual(receipt["outputs"], [bundle._record(self.root, "gccout/project/output.bin")])
        self.assertEqual(receipt["executable"], bundle._record(self.root, self.executable))
        bundle._metadata_safe(receipt)

    def test_tool_refuses_old_output_before_execution(self):
        put(self.root, "gccout/project/output.bin", b"old binary")
        code, receipt, process = self.tool(AssertionError("must not run"))
        self.assertEqual(code, 3)
        self.assertIn("already exists", receipt["error"])
        process.assert_not_called()

    def test_tool_fails_when_input_changes_during_execution(self):
        def execute(command, **keywords):
            put(self.root, "gccout/project/output.bin", b"binary")
            put(self.root, "gccout/project/input.elf", b"changed ELF")
            return subprocess.CompletedProcess(command, 0)
        code, receipt, process = self.tool(execute)
        self.assertEqual(code, 3)
        self.assertIn("inputs changed", receipt["error"])

    def test_tool_nonzero_exit_is_recorded_and_has_no_success_outputs(self):
        code, receipt, process = self.tool(lambda *args, **keywords: subprocess.CompletedProcess(args, 7))
        self.assertEqual(code, 7)
        self.assertEqual(receipt["returncode"], 7)
        self.assertEqual(receipt["outputs"], [])

    def test_tool_receipt_normalizes_absolute_and_relative_make_paths_to_same_root(self):
        arguments = ["-O", "binary", str(self.root / "gccout/project/input.elf"),
                     "../gccout/project/output.bin"]
        (self.root / "rules").mkdir()
        def execute(command, **keywords):
            self.assertEqual(command[1:], arguments)
            put(self.root, "gccout/project/output.bin", b"binary")
            return subprocess.CompletedProcess(command, 0)
        with patch.object(bundle.Path, "cwd", return_value=self.root / "rules"), \
                patch.object(bundle.subprocess, "run", side_effect=execute):
            code = bundle._tool_main(self.work / "session.json", "objcopy", arguments)
        receipt = bundle._read_json(next((self.work / "receipts").glob("*.json")))
        self.assertEqual(code, 0, receipt)
        self.assertEqual(receipt["argv"], ["-O", "binary", "gccout/project/input.elf", "gccout/project/output.bin"])

    def test_mem_map_header_preprocessing_has_a_captured_input(self):
        result = bundle._tool_io("gcc", ["-E", "-dD", "-P", "components/kernel/include/mem_map.h", "-o", "gccout/app/mem_map.txt"])
        self.assertEqual(result, ("preprocess", ["components/kernel/include/mem_map.h"], ["gccout/app/mem_map.txt"]))

    def test_vendor_invocation_parser_tracks_exact_link_objcopy_and_package_inputs(self):
        kind, inputs, outputs = bundle._tool_io("gcc", ["-T", "app.lds", "-o", "app.elf", "main.o",
                                                        "lib.a", "-Wl,libgcc.a", "-Wl,-Map=app.map"])
        self.assertEqual((kind, inputs, outputs), ("link", ["main.o", "lib.a", "libgcc.a", "app.lds"], ["app.elf", "app.map"]))
        kind, inputs, outputs = bundle._tool_io("fcelf", ["-M", "-input", "base.bin", "-input", "app.bin",
                                                          "-def", "mem_map.txt", "-outfile", "app_01.binpkg"])
        self.assertEqual((kind, inputs, outputs), ("package", ["base.bin", "app.bin", "mem_map.txt"], ["app_01.binpkg"]))
        for arguments in (["-O", "binary", "one", "two", "three"], ["-I", "elf", "one", "two"]):
            with self.assertRaises(bundle.BundleError):
                bundle._tool_io("objcopy", arguments)

    def test_repo_makefiles_really_have_the_observed_dependency_edges(self):
        root = SCRIPT.parents[3]
        rules = (root / "rules/Makefile.rules").read_text(encoding="utf-8")
        package = (root / "components/basePkg/Makefile").read_text(encoding="utf-8")
        self.assertIn("$(BUILDDIR)/$(BINNAME).bin: $(BUILDDIR)/$(BINNAME).elf", rules)
        self.assertIn("-Wl,-Map=$(BUILDDIR)/$(BINNAME).map", rules)
        self.assertIn("_Generate_binpkg_: $(BASEPKG_OBJ) $(BUILDDIR)/mem_map.txt", package)
        self.assertIn("-input $< -addrname PKGFLXAPP_APP0_LNA", package)
        self.assertIn("-outfile $(BUILDDIR)/$(BINNAME)_$(APP_VERSION).binpkg", package)

    def test_native_executor_writes_utf8_and_drops_inherited_make_overrides(self):
        hook_work = self.root / "out/native/private"
        hook_work.mkdir(parents=True)
        put(self.root, ".agents/tools/build/artifact_bundle.py", SCRIPT.read_bytes())
        def execute(command, **keywords):
            self.assertNotIn("MAKEFLAGS", keywords["env"])
            self.assertNotIn("APP_VERSION", keywords["env"])
            self.assertIn("MAKEFILES", keywords["env"])
            keywords["stdout"].write("\u6d4b\u8bd5\n".encode("gb18030"))
            put(hook_work, "effective.txt", "bundle-effective/1\nPROJECT|command line|project\n")
            return subprocess.CompletedProcess(command, 0)
        argv = ["build.bat" if os.name == "nt" else "make", "build", "PROJECT=project"]
        with patch.dict(os.environ, {"MAKEFLAGS": "-f hostile.mk", "APP_VERSION": "uncontrolled"}):
            with patch.object(bundle.subprocess, "run", side_effect=execute):
                result = bundle._native_executor(self.root, argv, hook_work, {"objcopy": "tools/fake-objcopy"})
        self.assertEqual(result["log"], "\u6d4b\u8bd5\n")
        self.assertEqual(result["effective"]["PROJECT"]["value"], "project")
        self.assertEqual(result["returncode"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
