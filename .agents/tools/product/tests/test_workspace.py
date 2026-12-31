#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host tests for `.agents/tools/product/workspace.py` (no real git, no real tree).

The two rules worth locking down are the ones that already cost time once:
    * a recursive delete must never walk through the toolchain junction,
    * switching a branch must rebuild with `all`, because `-D` changes are
      invisible to make and a `build` quietly keeps stale objects.
"""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import workspace


def run(func, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = func(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue() + err.getvalue()


class FakeGit:
    """Records git calls and answers from a script of replies."""

    def __init__(self, replies=None):
        self.calls = []
        self.replies = replies or {}

    def __call__(self, args, cwd=None):
        key = " ".join(args)
        self.calls.append((key, str(cwd) if cwd else None))
        for pattern, answer in self.replies.items():
            if pattern in key:
                return answer
        return 0, ""


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "w"
        self._saved = (workspace.git, workspace.run, workspace.is_reparse,
                       workspace.tree_size, workspace.worktrees,
                       workspace.status_clean, workspace.link_toolchain,
                       workspace.unlink_toolchain, workspace.assert_compiler,
                       workspace.board_defaults, workspace.main_root,
                       workspace.ROOT)

    def tearDown(self):
        (workspace.git, workspace.run, workspace.is_reparse,
         workspace.tree_size, workspace.worktrees,
         workspace.status_clean, workspace.link_toolchain,
         workspace.unlink_toolchain, workspace.assert_compiler,
         workspace.board_defaults, workspace.main_root,
         workspace.ROOT) = self._saved
        self.tmp.cleanup()

    # -- pure helpers ---------------------------------------------------------

    def test_slug_rejects_unsafe_names(self):
        for bad in ("Progress", "demo app", "a/b", "-x", "", "x" * 40):
            self.assertFalse(workspace.SLUG_RE.match(bad), bad)
        for good in ("progress-bar", "pb", "app2", "x" * 31):
            self.assertTrue(workspace.SLUG_RE.match(good), good)

    def test_default_root_is_a_short_path_on_the_repo_drive(self):
        self.assertEqual(workspace.main_root(), Path(Path(workspace.ROOT).drive + "\\w"))

    def test_worktree_porcelain_is_parsed(self):
        text = ("worktree D:" + "/a\nHEAD 1\nbranch refs/heads/main\n\n"
                "worktree D:" + "/w/pb\nHEAD 2\nbranch refs/heads/feature/pb\n")
        workspace.git = lambda args, cwd=None: (0, text)
        entries = workspace.worktrees()
        self.assertEqual(entries[0][1], "main")
        self.assertEqual(entries[1][0], Path("D:" + "/w/pb"))
        self.assertEqual(entries[1][1], "feature/pb")

    def test_tree_size_skips_reparse_points(self):
        tree = Path(self.tmp.name) / "t"
        (tree / "big").mkdir(parents=True)
        (tree / "a.txt").write_bytes(b"x" * 100)
        (tree / "big" / "b.bin").write_bytes(b"y" * 500)
        workspace.is_reparse = lambda p: Path(p).name == "big"
        self.assertEqual(workspace.tree_size(tree), 100)

    # -- new ------------------------------------------------------------------

    def test_new_refuses_existing_directory(self):
        (self.root / "demo").mkdir(parents=True)
        workspace.main_root = lambda: self.root
        code, out = run(workspace.main, ["new", "demo"])
        self.assertEqual(code, 2)
        self.assertIn("不覆盖", out)

    def test_new_refuses_dirty_main_tree(self):
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: []
        workspace.status_clean = lambda p: False
        code, out = run(workspace.main, ["new", "demo"])
        self.assertEqual(code, 3)
        self.assertIn("git stash", out)
        self.assertFalse((self.root / "demo").exists())

    def test_new_links_toolchain_and_prints_next_step(self):
        fake = FakeGit({"worktree add": (0, "ok"), "rev-parse": (1, "")})
        workspace.git = fake
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: []
        workspace.status_clean = lambda p: True
        workspace.board_defaults = lambda: ("L_CT4IT02_1698W", "NT26F9D0", "F9D_A")
        linked = []
        workspace.link_toolchain = lambda tree: (linked.append(tree), (True, "linked"))[1]
        code, out = run(workspace.main, ["new", "demo"])
        self.assertEqual(code, 0, out)
        self.assertEqual(linked, [self.root / "demo"])
        self.assertIn("-b feature/demo", " ".join(call[0] for call in fake.calls))
        self.assertIn("build.bat all PROJECT=L_CT4IT02_1698W", out)

    def test_new_reuses_an_existing_branch(self):
        fake = FakeGit({"rev-parse --verify": (0, "abc")})
        workspace.git = fake
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: []
        workspace.status_clean = lambda p: True
        workspace.board_defaults = lambda: ("P", "M", "K")
        workspace.link_toolchain = lambda tree: (True, "linked")
        code, out = run(workspace.main, ["new", "demo"])
        self.assertEqual(code, 0)
        self.assertNotIn("-b", " ".join(call[0] for call in fake.calls))
        self.assertIn("复用已有分支", out)

    def test_new_reports_slug_without_quoting_hell(self):
        code, out = run(workspace.main, ["new", "BAD SLUG"])
        self.assertEqual(code, 2)
        self.assertIn("小写字母", out)

    # -- switch ---------------------------------------------------------------

    def test_switch_forces_all_not_build(self):
        calls = []
        workspace.git = lambda args, cwd=None: (0, "")
        workspace.board_defaults = lambda: ("L_CT4IT02_1698W", "NT26F9D0", "F9D_A")
        workspace.run = lambda argv: (calls.append(argv), (0, "Build end"))[1]
        code, out = run(workspace.main, ["switch", "feature/x"])
        self.assertEqual(code, 0, out)
        self.assertEqual(calls[0][3], "all")
        self.assertIn("开关可能变了", out)

    def test_switch_no_build_still_warns(self):
        workspace.git = lambda args, cwd=None: (0, "")
        called = []
        workspace.run = lambda argv: (called.append(argv), (0, ""))[1]
        code, out = run(workspace.main, ["switch", "feature/x", "--no-build"])
        self.assertEqual(code, 0)
        self.assertEqual(called, [])
        self.assertIn("必须 all", out)

    # -- done -----------------------------------------------------------------

    def test_done_unlinks_before_removing(self):
        order = []
        tree = self.root / "demo"
        tree.mkdir(parents=True)
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: [(tree, "feature/demo")]
        workspace.status_clean = lambda p: True
        workspace.unlink_toolchain = lambda t: (order.append("unlink"), True)[1]
        workspace.git = lambda args, cwd=None: (order.append("git " + args[0]), (0, ""))[1]
        workspace.assert_compiler = lambda: order.append("assert")
        code, out = run(workspace.main, ["done", "demo"])
        self.assertEqual(code, 0, out)
        self.assertEqual(order, ["unlink", "git worktree", "assert"])
        self.assertIn("分支保留", out)

    def test_done_refuses_uncommitted_work(self):
        tree = self.root / "demo"
        tree.mkdir(parents=True)
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: [(tree, "feature/demo")]
        workspace.status_clean = lambda p: False
        code, out = run(workspace.main, ["done", "demo"])
        self.assertEqual(code, 3)
        self.assertIn("没提交", out)

    def test_done_refuses_the_main_checkout(self):
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: [(workspace.ROOT, "main")]
        workspace.status_clean = lambda p: True
        code, out = run(workspace.main, ["done", str(workspace.ROOT)])
        self.assertEqual(code, 2)
        self.assertIn("主检出", out)

    def test_done_surfaces_a_missing_compiler_as_six(self):
        tree = self.root / "demo"
        tree.mkdir(parents=True)
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: [(tree, "feature/demo")]
        workspace.status_clean = lambda p: True
        workspace.unlink_toolchain = lambda t: True
        workspace.git = lambda args, cwd=None: (0, "")
        def boom():
            raise workspace.WsError("编译器不见了", code=6)
        workspace.assert_compiler = boom
        code, out = run(workspace.main, ["done", "demo"])
        self.assertEqual(code, 6)
        self.assertIn("编译器不见了", out)

    # -- list -----------------------------------------------------------------

    def test_list_marks_the_current_tree(self):
        workspace.main_root = lambda: self.root
        workspace.worktrees = lambda: [(workspace.ROOT, "main"), (self.root / "pb", "feature/pb")]
        workspace.tree_size = lambda p: 2091 * 1024 * 1024
        workspace.is_reparse = lambda p: True
        code, out = run(workspace.main, ["list"])
        self.assertEqual(code, 0)
        self.assertIn("你现在在这里", out)
        self.assertIn("*", out)
        self.assertIn("2.0G", out)


class SyncTests(unittest.TestCase):
    """Rebasing onto a moving baseline, without ever auto-resolving a conflict."""

    def setUp(self):
        self._saved = (workspace.git, workspace.status_clean, workspace.resolve_base)
        workspace.status_clean = lambda p: True
        workspace.resolve_base = lambda override=None: "origin/master"

    def tearDown(self):
        workspace.git, workspace.status_clean, workspace.resolve_base = self._saved

    def test_dirty_tree_is_refused(self):
        workspace.status_clean = lambda p: False
        workspace.git = lambda args, cwd=None: (0, "")
        code, out = run(workspace.main, ["sync"])
        self.assertEqual(code, 3)
        self.assertIn("没提交", out)

    def test_dry_run_never_rebases(self):
        calls = []
        def fake(args, cwd=None):
            calls.append(" ".join(args))
            key = " ".join(args)
            if "rev-list --count" in key:
                return 0, "3"
            if "log --oneline" in key:
                return 0, "aaa one\nbbb two\nccc three"
            if "diff --name-only" in key:
                return 0, "a.c\nb.c"
            if "rebase" in key:
                raise AssertionError("dry-run 不能真的 rebase")
            return 0, ""
        workspace.git = fake
        code, out = run(workspace.main, ["sync", "--dry-run"])
        self.assertEqual(code, 0, out)
        self.assertIn("没有动手", out)
        self.assertIn("涉及 2 个文件", out)
        self.assertFalse(any("rebase origin" in c for c in calls))

    def test_conflict_prints_files_and_two_ways_out(self):
        def fake(args, cwd=None):
            key = " ".join(args)
            if "rev-list --count" in key:
                return 0, "2"
            if "log --oneline" in key:
                return 0, "aaa one"
            if key.startswith("rebase"):
                return 1, "CONFLICT"
            if "--diff-filter=U" in key:
                return 0, "examples/x/demo.c"
            return 0, ""
        workspace.git = fake
        code, out = run(workspace.main, ["sync"])
        self.assertEqual(code, 7)
        self.assertIn("examples/x/demo.c", out)
        self.assertIn("git rebase --abort", out)
        self.assertNotIn("已把", out)

    def test_up_to_date_is_a_no_op(self):
        def fake(args, cwd=None):
            key = " ".join(args)
            if "rev-list --count" in key:
                return 0, "0"
            raise AssertionError("齐平时不该再调 git")
        workspace.git = fake
        code, out = run(workspace.main, ["sync"])
        self.assertEqual(code, 0)
        self.assertIn("齐平", out)

    def test_missing_baseline_is_eight(self):
        workspace.resolve_base = lambda override=None: (_ for _ in ()).throw(
            workspace.WsError("找不到基线分支", code=8))
        workspace.git = lambda args, cwd=None: (0, "")
        code, out = run(workspace.main, ["sync"])
        self.assertEqual(code, 8)
        self.assertIn("基线", out)

    def test_resolve_base_prefers_the_explicit_ref(self):
        workspace.git = lambda args, cwd=None: (0, "abc")
        self.assertEqual(workspace.resolve_base("origin/master"), "origin/master")


if __name__ == "__main__":
    unittest.main(verbosity=2)
