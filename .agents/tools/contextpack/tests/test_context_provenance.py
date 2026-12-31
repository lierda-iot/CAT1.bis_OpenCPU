#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the provenance record inside the context pack.

`docs/AI_CONTEXT.json` is generated per branch and records which branch/commit
it came from. Content blocks are diffed by `--check`, but the identity record
used to be skipped, so a pack generated on one branch could be committed and
then read on another while still claiming the old branch - an agent would then
trust a demo list and switch table that the current tree does not have
(measured 2026-11-24: the base branch carried a pack claiming to be from
`L_CT4IT02_1698W-vibecoding` while the checkout was `feature/legacy-page`).

These tests pin the rule: the recorded branch must be the branch we are on, and
the recorded commit must be one that branch contains (it may lag behind HEAD,
because the pack says "as of this commit" and content drift is checked
separately).

Run with: python .agents/tools/contextpack/tests/test_context_provenance.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gen_context  # noqa: E402


class ProvenanceTest(unittest.TestCase):
    def setUp(self):
        # One commit that certainly exists on this branch, whatever it is.
        self.head_commit = gen_context._git(["rev-parse", "--short", "HEAD"])
        self.head_branch = gen_context._git(["rev-parse", "--abbrev-ref", "HEAD"])
        if not self.head_commit or not self.head_branch:
            self.skipTest("not a git checkout, provenance cannot be verified")

    def _pack(self, branch, commit):
        return {"repo": {"branch": branch, "commit": commit, "source": ["git rev-parse"]}}

    def test_same_branch_and_commit_is_clean(self):
        pack = self._pack(self.head_branch, self.head_commit)
        self.assertEqual([], gen_context.check_provenance(pack, pack))

    def test_other_branch_is_reported(self):
        disk = self._pack("some-other-branch", self.head_commit)
        pack = self._pack(self.head_branch, self.head_commit)
        problems = gen_context.check_provenance(disk, pack)
        self.assertEqual(1, len(problems))
        self.assertIn("some-other-branch", problems[0])
        self.assertIn(self.head_branch, problems[0])

    def test_older_commit_on_this_branch_is_accepted(self):
        """The record may lag: content drift is what proves the facts still hold."""
        root = gen_context._git(["rev-list", "--max-parents=0", "HEAD"])
        if not root:
            self.skipTest("no root commit available")
        disk = self._pack(self.head_branch, root.split()[0][:7])
        pack = self._pack(self.head_branch, self.head_commit)
        self.assertEqual([], gen_context.check_provenance(disk, pack))

    def test_commit_from_another_branch_is_reported(self):
        foreign = "0" * 7  # cannot exist, so it cannot be an ancestor either
        disk = self._pack(self.head_branch, foreign)
        pack = self._pack(self.head_branch, self.head_commit)
        problems = gen_context.check_provenance(disk, pack)
        self.assertEqual(1, len(problems))
        self.assertIn(foreign, problems[0])

    def test_missing_repo_block_is_tolerated(self):
        """Older packs predate the record; do not fail them for that."""
        self.assertEqual([], gen_context.check_provenance({}, self._pack(self.head_branch, self.head_commit)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
