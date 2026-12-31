#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host unit tests for tools/flashtools/flash_cli/pkgpath.py.

stdlib only - no pyserial, no hardware, no repo state: every case builds its own
temporary tree. The tests pin the behaviour that fixes the measured bug where a
relative `--pkg` passed validation at the caller's cwd and then failed inside
`flash.py`, which runs with cwd=<repo root>.

Run:
    python tools/flashtools/flash_cli/tests/test_pkgpath.py
    python -m unittest discover -s tools/flashtools/tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))          # tools/flashtools/

import pkgpath  # noqa: E402
from pkgpath import SRC_ABSOLUTE, SRC_CWD, SRC_REPO_ROOT  # noqa: E402


class PkgPathTestBase(unittest.TestCase):
    """Builds a fake repo: <tmp>/repo/ with a cwd-able subdirectory."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="pkgpath_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.repo = self.root / "repo"
        self.cwd = self.repo / "tools" / "flashtools"
        self.cwd.mkdir(parents=True)
        self.pkg_dir = self.repo / "gccout" / "BoardA"
        self.pkg_dir.mkdir(parents=True)
        self.pkg = self.pkg_dir / "BoardA_NT26AAA_01.binpkg"
        self.pkg.write_bytes(b"PKGFLXAPP" + b"\x00" * 64)

    def resolve(self, raw, cwd=None, repo_root=None):
        return pkgpath.resolve_pkg_path(
            raw,
            cwd=self.cwd if cwd is None else cwd,
            repo_root=self.repo if repo_root is None else repo_root)


class TestOk(PkgPathTestBase):
    def test_absolute_path(self):
        got, src = self.resolve(str(self.pkg))
        self.assertEqual(got, self.pkg)
        self.assertEqual(src, SRC_ABSOLUTE)

    def test_relative_to_cwd(self):
        got, src = self.resolve("../../gccout/BoardA/BoardA_NT26AAA_01.binpkg")
        self.assertEqual(got, self.pkg)
        self.assertEqual(src, SRC_CWD)
        self.assertNotIn("..", str(got))          # '..' must be collapsed

    def test_relative_falls_back_to_repo_root(self):
        """From tools/flashtools/ a repo-root-relative path still resolves."""
        got, src = self.resolve("gccout/BoardA/BoardA_NT26AAA_01.binpkg")
        self.assertEqual(got, self.pkg)
        self.assertEqual(src, SRC_REPO_ROOT)

    def test_cwd_wins_over_repo_root(self):
        """Same relative string in both bases -> the caller's cwd decides."""
        local = self.cwd / "gccout" / "BoardA"
        local.mkdir(parents=True)
        local_pkg = local / "BoardA_NT26AAA_01.binpkg"
        local_pkg.write_bytes(b"PKGFLXAPP local")
        got, src = self.resolve("gccout/BoardA/BoardA_NT26AAA_01.binpkg")
        self.assertEqual(got, local_pkg)
        self.assertEqual(src, SRC_CWD)

    def test_returns_collapsed_absolute_path(self):
        """The value handed to flash.py must be cwd-independent."""
        got, _ = self.resolve("../../gccout/BoardA/BoardA_NT26AAA_01.binpkg")
        self.assertTrue(got.is_absolute())
        self.assertTrue(got.is_file())
        # Re-resolving from a foreign cwd must land on the same file.
        again, _ = pkgpath.resolve_pkg_path(str(got), cwd=self.root)
        self.assertEqual(again, got)

    def test_suffix_is_case_insensitive(self):
        upper = self.pkg_dir / "BoardA_NT26AAA_01.BINPKG"
        upper.write_bytes(b"PKGFLXAPP")
        got, _ = self.resolve(str(upper))
        self.assertEqual(got, upper)

    def test_environment_variable_is_expanded(self):
        os.environ["PKGPATH_TEST_DIR"] = str(self.pkg_dir)
        self.addCleanup(os.environ.pop, "PKGPATH_TEST_DIR", None)
        got, src = self.resolve("%PKGPATH_TEST_DIR%/BoardA_NT26AAA_01.binpkg")
        self.assertEqual(got, self.pkg)
        self.assertEqual(src, SRC_ABSOLUTE)

    def test_repo_root_optional(self):
        """Without repo_root only the cwd base is used (single-base callers)."""
        got, src = self.resolve(
            "../../gccout/BoardA/BoardA_NT26AAA_01.binpkg", repo_root=None)
        self.assertEqual(got, self.pkg)
        self.assertEqual(src, SRC_CWD)

    def test_tilde_is_expanded(self):
        """'~' must never reach the subprocess literally: the reported location
        is the expanded home path."""
        with self.assertRaises(pkgpath.PkgPathError) as ctx:
            pkgpath.resolve_pkg_path("~/no_such_pkg_for_test.binpkg",
                                     cwd=self.cwd, repo_root=None)
        tried = str(ctx.exception).split("已尝试的位置:")[1]
        self.assertNotIn("~", tried)
        self.assertIn("no_such_pkg_for_test.binpkg", tried)
        self.assertIn(str(Path.home()), tried)


class TestErrors(PkgPathTestBase):
    def test_missing_file_names_both_bases(self):
        with self.assertRaises(pkgpath.PkgPathError) as ctx:
            self.resolve("gccout/BoardA/does_not_exist.binpkg")
        msg = str(ctx.exception)
        self.assertIn("不存在", msg)
        self.assertIn("当前目录", msg)             # cwd base reported
        self.assertIn("仓库根", msg)               # repo-root base reported

    def test_directory_is_rejected(self):
        with self.assertRaises(pkgpath.PkgPathError) as ctx:
            self.resolve(str(self.pkg_dir))
        self.assertIn("目录", str(ctx.exception))

    def test_wrong_suffix_is_rejected(self):
        other = self.pkg_dir / "notes.txt"
        other.write_bytes(b"x")
        with self.assertRaises(pkgpath.PkgPathError) as ctx:
            self.resolve(str(other))
        self.assertIn(".binpkg", str(ctx.exception))

    def test_no_suffix_is_rejected(self):
        other = self.pkg_dir / "noext"
        other.write_bytes(b"x")
        with self.assertRaises(pkgpath.PkgPathError):
            self.resolve(str(other))

    def test_empty_is_rejected(self):
        for raw in (None, "", "   "):
            with self.assertRaises(pkgpath.PkgPathError):
                self.resolve(raw)

    def test_source_labels_cover_all_sources(self):
        for src in (SRC_ABSOLUTE, SRC_CWD, SRC_REPO_ROOT):
            self.assertIn(src, pkgpath.SOURCE_LABEL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
