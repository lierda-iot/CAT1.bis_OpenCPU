#!/usr/bin/env python3
"""Unit tests for tools/pack/releasectl.py (no compiler, no board, no network)."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("releasectl", HERE / "releasectl.py")
releasectl = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(releasectl)


def fixture():
    matrix = {
        "board": "L_CT4IT02_1698W",
        "artifacts": [
            {"id": "app.alpha", "kind": "app", "name": "alpha", "version": "1.0.0"},
            {"id": "demo.gamma", "kind": "demo", "name": "gamma", "version": "2.0.0"},
        ],
    }
    meta = {"manualIds": ["demo.beta"]}
    policy = {
        "schema": "lsdk-publish-policy/1",
        "board": "L_CT4IT02_1698W",
        "revision": 1,
        "defaultState": "held",
        "entries": {
            "app.alpha": {"state": "published"},
            "demo.beta": {"state": "held", "reason": "manual demo held"},
            "demo.gamma": {"state": "published", "version": "2.0.0"},
        },
        "yanked": {},
    }
    return matrix, meta, policy


class PublishPolicyValidationTests(unittest.TestCase):
    def test_real_repository_policy_is_valid(self):
        errors = releasectl.validate_policy(
            releasectl.load_publish_policy(), releasectl.load_matrix(), releasectl.load_meta_policy())
        self.assertEqual([], errors)

    def test_missing_active_id_fails(self):
        matrix, meta, policy = fixture()
        del policy["entries"]["demo.beta"]
        errors = releasectl.validate_policy(policy, matrix, meta)
        self.assertTrue(any("未分类：demo.beta" in error for error in errors), errors)

    def test_unknown_entry_fails(self):
        matrix, meta, policy = fixture()
        policy["entries"]["demo.ghost"] = {"state": "held", "reason": "x"}
        errors = releasectl.validate_policy(policy, matrix, meta)
        self.assertTrue(any("未知 ID：demo.ghost" in error for error in errors), errors)

    def test_held_and_retired_need_reason(self):
        matrix, meta, policy = fixture()
        policy["entries"]["demo.beta"]["reason"] = ""
        errors = releasectl.validate_policy(policy, matrix, meta)
        self.assertTrue(any("demo.beta: held 必须有非空 reason" in error for error in errors), errors)
        policy["entries"]["demo.beta"] = {"state": "retired", "reason": ""}
        errors = releasectl.validate_policy(policy, matrix, meta)
        self.assertTrue(any("demo.beta: retired 必须有非空 reason" in error for error in errors), errors)

    def test_bad_state_version_and_yanked_fail(self):
        matrix, meta, policy = fixture()
        policy["entries"]["app.alpha"]["state"] = "maybe"
        policy["entries"]["demo.gamma"]["version"] = "latest"
        policy["yanked"] = {"app.alpha": {"9.0.0": {"reason": ""}}}
        errors = releasectl.validate_policy(policy, matrix, meta)
        self.assertTrue(any("app.alpha: state" in error for error in errors), errors)
        self.assertTrue(any("demo.gamma: version" in error for error in errors), errors)
        self.assertTrue(any("yanked.app.alpha.9.0.0: 必须有非空 reason" in error for error in errors), errors)

    def test_duplicate_active_id_fails(self):
        matrix, meta, policy = fixture()
        meta["manualIds"].append("app.alpha")
        errors = releasectl.validate_policy(policy, matrix, meta)
        self.assertTrue(any("活动 ID 重复：app.alpha" in error for error in errors), errors)

    def test_published_ids_only_returns_published(self):
        _matrix, _meta, policy = fixture()
        self.assertEqual(["app.alpha", "demo.gamma"], releasectl.published_ids(policy))

    def test_published_v01_matrix_row_is_rejected(self):
        matrix, meta, policy = fixture()
        matrix["artifacts"][0]["hwVariant"] = "V01"
        errors = releasectl.validate_policy(policy, matrix, meta)
        self.assertTrue(any("published 只能使用对外变体" in error for error in errors), errors)


class PublishResolutionTests(unittest.TestCase):
    def test_resolve_pin_and_missing_package(self):
        matrix, _meta, policy = fixture()
        policy["entries"]["app.alpha"]["version"] = "0.9.0"
        with tempfile.TemporaryDirectory() as tmp:
            packages = Path(tmp)
            (packages / "app_alpha_0.9.0.binpkg").write_bytes(b"x")
            (packages / "demo_gamma_2.0.0.binpkg").write_bytes(b"x")
            rows, errors = releasectl.resolve_published(policy, matrix, packages)
            self.assertEqual([], errors)
            self.assertEqual("0.9.0", next(r["version"] for r in rows if r["id"] == "app.alpha"))
            (packages / "app_alpha_0.9.0.binpkg").unlink()
            rows, errors = releasectl.resolve_published(policy, matrix, packages)
            self.assertTrue(any("app.alpha@0.9.0: 缺少包" in error for error in errors), errors)

    def test_real_published_set_has_no_missing_current_packages_after_sync(self):
        if not (releasectl.PACKAGES_DIR / "manifest.json").is_file():
            self.skipTest("artifacts/packages is a local ignored build product")
        rows, errors = releasectl.resolve_published(
            releasectl.load_publish_policy(), releasectl.load_matrix())
        self.assertEqual([], errors)
        self.assertEqual(len(releasectl.published_ids(releasectl.load_publish_policy())), len(rows))


class BoardTests(unittest.TestCase):
    def test_board_marks_release_membership(self):
        matrix, meta, policy = fixture()
        rows = releasectl.board_rows(
            policy, matrix, meta, None,
            {"app.alpha": {"latest": "1.0.0"},
             "demo.gamma": {"latest": "2.0.0"}},
            Path("/does/not/exist"),
            {"app.alpha", "demo.gamma", "demo.beta"})
        by_id = {row["id"]: row for row in rows}
        self.assertTrue(by_id["app.alpha"]["inRelease"])
        self.assertTrue(by_id["demo.gamma"]["inRelease"])
        self.assertFalse(by_id["demo.beta"]["inRelease"])

    def test_board_allows_unclassified_new_ids_but_keeps_other_policy_errors(self):
        matrix, meta, policy = fixture()
        del policy["entries"]["app.alpha"]
        errors = releasectl.validate_policy(policy, matrix, meta)
        filtered = releasectl._policy_errors_except_unclassified(
            errors, policy, matrix, meta)
        self.assertEqual([], filtered)
        policy["entries"]["demo.ghost"] = {"state": "held", "reason": "x"}
        errors = releasectl.validate_policy(policy, matrix, meta)
        filtered = releasectl._policy_errors_except_unclassified(
            errors, policy, matrix, meta)
        self.assertTrue(any("未知 ID：demo.ghost" in error for error in filtered), filtered)

    def test_board_groups_and_held_reason(self):
        matrix, meta, policy = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            packages = Path(tmp)
            (packages / "app_alpha_1.0.0.binpkg").write_bytes(b"alpha")
            (packages / "demo_gamma_2.0.0.binpkg").write_bytes(b"gamma")
            docs = {"app.alpha", "demo.gamma", "demo.beta"}
            lock = {"published": [
                {"id": "app.alpha", "version": "1.0.0"},
                {"id": "demo.gamma", "version": "2.0.0"},
            ]}
            catalog = {
                "app.alpha": {"latest": "1.0.0"},
                "demo.gamma": {"latest": "2.0.0"},
            }
            rows = releasectl.board_rows(policy, matrix, meta, lock, catalog, packages, docs)
            self.assertEqual(["app.alpha", "demo.gamma", "demo.beta"], [row["id"] for row in rows])
            by_id = {row["id"]: row for row in rows}
            self.assertEqual("published", by_id["app.alpha"]["state"])
            self.assertEqual("held", by_id["demo.beta"]["state"])
            self.assertEqual("manual demo held", by_id["demo.beta"]["reason"])
            self.assertEqual("missing", by_id["demo.beta"]["package"])
            self.assertEqual([], by_id["demo.beta"]["issues"])
            self.assertEqual([], by_id["app.alpha"]["issues"])
            self.assertEqual("match", by_id["app.alpha"]["lock"])
            self.assertEqual("match", by_id["app.alpha"]["catalog"])

    def test_board_marks_missing_and_drift_issues(self):
        matrix, meta, policy = fixture()
        policy["yanked"] = {"app.alpha": {"1.0.0": {"reason": "bad"}}}
        with tempfile.TemporaryDirectory() as tmp:
            rows = releasectl.board_rows(
                policy, matrix, meta, None, {}, Path(tmp), set())
            by_id = {row["id"]: row for row in rows}
            alpha_issues = set(by_id["app.alpha"]["issues"])
            self.assertIn("MISSING_PACKAGE", alpha_issues)
            self.assertIn("MISSING_DOCS", alpha_issues)
            self.assertIn("YANKED_VERSION", alpha_issues)
            self.assertIn("LOCK_MISSING", alpha_issues)
            self.assertIn("CATALOG_MISSING", alpha_issues)
            self.assertEqual(["MISSING_DOCS"], by_id["demo.beta"]["issues"])

    def test_docs_ids_includes_project_store_for_manual_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            store = project / "docs" / "store"
            store.mkdir(parents=True)
            (store / "app.factory.md").write_text("# factory\n", encoding="utf-8")
            self.assertIn("app.factory", releasectl.docs_ids(project))

    def test_board_marks_held_stale_lock_and_unexpected_catalog(self):
        matrix, meta, policy = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            packages = Path(tmp)
            (packages / "app_alpha_1.0.0.binpkg").write_bytes(b"alpha")
            (packages / "demo_gamma_2.0.0.binpkg").write_bytes(b"gamma")
            lock = {"published": [{"id": "demo.beta", "version": "1.0.0"}]}
            catalog = {"demo.beta": {"latest": "1.0.0"}}
            rows = releasectl.board_rows(
                policy, matrix, meta, lock, catalog, packages,
                {"app.alpha", "demo.gamma", "demo.beta"})
            beta = next(row for row in rows if row["id"] == "demo.beta")
            self.assertEqual("stale", beta["lock"])
            self.assertIn("LOCK_STALE", beta["issues"])
            self.assertIn("CATALOG_UNEXPECTED", beta["issues"])

    def test_board_html_is_self_contained_read_only_and_escaped(self):
        matrix, meta, policy = fixture()
        policy["entries"]["demo.beta"]["reason"] = '<img src=x onerror="alert(1)">'
        with tempfile.TemporaryDirectory() as tmp:
            packages = Path(tmp)
            (packages / "app_alpha_1.0.0.binpkg").write_bytes(b"alpha")
            (packages / "demo_gamma_2.0.0.binpkg").write_bytes(b"gamma")
            lock = {"policyRevision": 1, "published": [
                {"id": "app.alpha", "version": "1.0.0"},
                {"id": "demo.gamma", "version": "2.0.0"},
            ]}
            catalog = {"app.alpha": {"latest": "1.0.0"}, "demo.gamma": {"latest": "2.0.0"}}
            rows = releasectl.board_rows(
                policy, matrix, meta, lock, catalog, packages,
                {"app.alpha", "demo.gamma", "demo.beta"})
            document = releasectl.render_board_html(
                matrix, policy, lock,
                {"active": 3, "published": 2, "held": 1, "retired": 0, "needsReview": 0},
                rows, "2026-12-29T13:00:00+08:00", policy_sha="abc123")
            self.assertTrue(document.startswith("<!doctype html>"))
            self.assertIn("LSDK Release Board", document)
            self.assertIn("data-copy-command", document)
            self.assertIn("data-filter-state", document)
            self.assertIn("data-state-select", document)
            self.assertIn("data-reason-input", document)
            self.assertIn('data-original-state="published"', document)
            self.assertIn('<option value="published" selected>published</option>', document)
            self.assertIn('<option value="held">held</option>', document)
            self.assertIn('data-policy-sha="abc123"', document)
            self.assertIn("release-proposal.json", document)
            self.assertIn("lsdk-release-proposal/1", document)
            self.assertIn("in release", document)
            self.assertIn("not in release", document)
            self.assertIn('data-server-mode="0"', document)
            self.assertNotIn('id="save-apply"', document)
            self.assertNotIn("connect-src 'self'", document)
            self.assertIn("已发布", document)
            self.assertNotIn('<img src=x', document)
            self.assertIn("&lt;img src=x", document)
            self.assertNotIn("http://", document)
            self.assertNotIn("https://", document)

    def test_board_html_retired_row_has_no_state_select_and_reason_escaped(self):
        matrix, meta, policy = fixture()
        policy["entries"]["demo.gamma"] = {"state": "retired", "reason": "不再维护 <b>x</b>"}
        rows = releasectl.board_rows(
            policy, matrix, meta, None, {}, Path("/does/not/exist"),
            {"app.alpha", "demo.beta", "demo.gamma"})
        document = releasectl.render_board_html(
            matrix, policy, None,
            {"active": 3, "published": 1, "held": 1, "retired": 1, "needsReview": 0},
            rows, "2026-12-29T13:00:00+08:00", policy_sha="abc123")
        self.assertIn("retired · CLI only", document)
        self.assertIn("不再维护 &lt;b&gt;x&lt;/b&gt;", document)
        self.assertNotIn("不再维护 <b>x</b>", document)


class ProposalTests(unittest.TestCase):
    def _write_policy(self, path, policy):
        path.write_text(json.dumps(policy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return releasectl.sha256_file(path)

    def _write_packages(self, directory, matrix, policy):
        directory.mkdir(parents=True, exist_ok=True)
        rows = releasectl.matrix_rows(matrix)
        manual = {
            str(item.get("id")): item
            for item in releasectl.load_manual_assets().get("apps", [])
            if isinstance(item, dict)
        }
        for identifier in releasectl.published_ids(policy):
            row = rows.get(identifier)
            if row:
                (directory / ("%s_%s_%s.binpkg" % (
                    row["kind"], row["name"], row["version"]))).write_bytes(b"x")
            else:
                entry = (policy.get("entries") or {}).get(identifier) or {}
                version = entry.get("version") or (manual.get(identifier) or {}).get("version")
                if version:
                    (directory / releasectl._manual_package_name(
                        identifier, str(version))).write_bytes(b"x")

    def test_proposal_preview_and_apply_roundtrip(self):
        matrix = releasectl.load_matrix()
        meta = releasectl.load_meta_policy()
        policy = releasectl.load_publish_policy()
        original_revision = policy["revision"]
        original_state = policy["entries"]["app.quiz"]["state"]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy_path = tmp_path / "publish-policy.json"
            base_sha = self._write_policy(policy_path, policy)
            packages = tmp_path / "packages"
            self._write_packages(packages, matrix, policy)
            proposal_path = tmp_path / "release-proposal.json"
            proposal = {
                "schema": "lsdk-release-proposal/1",
                "board": matrix["board"],
                "baseRevision": original_revision,
                "basePolicySha256": base_sha,
                "createdAt": "2026-12-29T14:00:00+08:00",
                "actions": [{"id": "app.quiz", "state": "held", "reason": "unit test proposal"}],
            }
            proposal_path.write_text(json.dumps(proposal, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(
                        ["proposal-apply", str(proposal_path)]))
                preview = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual(original_revision, preview["revision"])
                self.assertEqual(original_state, preview["entries"]["app.quiz"]["state"])
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(
                        ["proposal-apply", str(proposal_path), "--apply"]))
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual(original_revision + 1, after["revision"])
                self.assertEqual("held", after["entries"]["app.quiz"]["state"])
                self.assertEqual("unit test proposal", after["entries"]["app.quiz"]["reason"])

    def test_proposal_classifies_multiple_unclassified_ids(self):
        matrix = releasectl.load_matrix()
        meta = releasectl.load_meta_policy()
        original = releasectl.load_publish_policy()
        published = [identifier for identifier, entry in original["entries"].items()
                     if entry["state"] == "published"]
        held = [identifier for identifier, entry in original["entries"].items()
                if entry["state"] == "held"]
        new_published, new_held = published[-1], held[0]
        policy = json.loads(json.dumps(original))
        del policy["entries"][new_published]
        del policy["entries"][new_held]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy_path = tmp_path / "publish-policy.json"
            packages = tmp_path / "packages"
            self._write_packages(packages, matrix, original)
            base_sha = self._write_policy(policy_path, policy)
            proposal_path = tmp_path / "release-proposal.json"
            proposal = {
                "schema": "lsdk-release-proposal/1", "board": matrix["board"],
                "baseRevision": policy["revision"], "basePolicySha256": base_sha,
                "actions": [
                    {"id": new_published, "state": "published"},
                    {"id": new_held, "state": "held", "reason": "SDK update classification"},
                ],
            }
            proposal_path.write_text(
                json.dumps(proposal, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(
                        ["proposal-apply", str(proposal_path), "--apply"]))
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("published", after["entries"][new_published]["state"])
                self.assertEqual("held", after["entries"][new_held]["state"])
                self.assertEqual("SDK update classification",
                                 after["entries"][new_held]["reason"])
                self.assertEqual(policy["revision"] + 1, after["revision"])
                self.assertEqual([], releasectl.validate_policy(after, matrix, meta))

    def test_proposal_stale_base_hash_and_revision_rejected(self):
        matrix = releasectl.load_matrix()
        meta = releasectl.load_meta_policy()
        policy = releasectl.load_publish_policy()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy_path = tmp_path / "publish-policy.json"
            base_sha = self._write_policy(policy_path, policy)
            proposal_path = tmp_path / "release-proposal.json"
            proposal = {
                "schema": "lsdk-release-proposal/1", "board": matrix["board"],
                "baseRevision": policy["revision"], "basePolicySha256": "deadbeef",
                "actions": [{"id": "app.quiz", "state": "held", "reason": "stale"}],
            }
            proposal_path.write_text(json.dumps(proposal), encoding="utf-8")
            before = policy_path.read_bytes()
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path):
                with contextlib.redirect_stdout(io.StringIO()), \
                     contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, releasectl.main(["proposal-apply", str(proposal_path), "--apply"]))
                self.assertEqual(before, policy_path.read_bytes())
            proposal["basePolicySha256"] = base_sha
            proposal["baseRevision"] = policy["revision"] + 1
            proposal_path.write_text(json.dumps(proposal), encoding="utf-8")
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path):
                with contextlib.redirect_stdout(io.StringIO()), \
                     contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, releasectl.main(["proposal-apply", str(proposal_path), "--apply"]))
                self.assertEqual(before, policy_path.read_bytes())

    def test_proposal_rejects_invalid_actions_without_write(self):
        matrix = releasectl.load_matrix()
        policy = releasectl.load_publish_policy()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy_path = tmp_path / "publish-policy.json"
            base_sha = self._write_policy(policy_path, policy)
            proposal_path = tmp_path / "release-proposal.json"
            before = policy_path.read_bytes()
            bad_actions = [
                [{"id": "app.quiz", "state": "held"}],
                [{"id": "demo.ghost", "state": "held", "reason": "x"}],
                [{"id": "demo.lcd", "state": "retired", "reason": "x"}],
                [{"id": "app.quiz", "state": "held", "reason": "x"},
                 {"id": "app.quiz", "state": "published"}],
            ]
            for actions in bad_actions:
                proposal = {
                    "schema": "lsdk-release-proposal/1", "board": matrix["board"],
                    "baseRevision": policy["revision"], "basePolicySha256": base_sha,
                    "actions": actions,
                }
                proposal_path.write_text(json.dumps(proposal), encoding="utf-8")
                with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path):
                    with contextlib.redirect_stdout(io.StringIO()), \
                         contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(1, releasectl.main(
                            ["proposal-apply", str(proposal_path), "--apply"]))
                self.assertEqual(before, policy_path.read_bytes())


class ServeTests(unittest.TestCase):
    TOKEN = "unit-test-token"

    def _write_env(self, tmp_path):
        policy = releasectl.load_publish_policy()
        policy_path = tmp_path / "publish-policy.json"
        policy_path.write_text(
            json.dumps(policy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        packages = tmp_path / "packages"
        packages.mkdir()
        rows = releasectl.matrix_rows(releasectl.load_matrix())
        manual = {
            str(item.get("id")): item
            for item in releasectl.load_manual_assets().get("apps", [])
            if isinstance(item, dict)
        }
        for identifier in releasectl.published_ids(policy):
            row = rows.get(identifier)
            if row:
                (packages / ("%s_%s_%s.binpkg" % (
                    row["kind"], row["name"], row["version"]))).write_bytes(b"x")
            else:
                entry = (policy.get("entries") or {}).get(identifier) or {}
                version = entry.get("version") or (manual.get(identifier) or {}).get("version")
                if version:
                    (packages / releasectl._manual_package_name(
                        identifier, str(version))).write_bytes(b"x")
        return policy, policy_path, packages

    def _start_server(self):
        server = releasectl.ReleaseBoardServer(
            ("127.0.0.1", 0), releasectl.ReleaseBoardHandler, self.TOKEN, None)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def _request(self, server, path, method="GET", data=None, token=TOKEN,
                 origin=None, content_type="application/json"):
        port = server.server_address[1]
        headers = {}
        if token is not None:
            headers["X-Release-Token"] = token
        headers["Origin"] = origin or ("http://127.0.0.1:%d" % port)
        body = None
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = content_type
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (port, path),
            data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8")

    def _proposal(self, policy, base_sha, identifier):
        return {
            "schema": "lsdk-release-proposal/1",
            "board": policy["board"],
            "baseRevision": policy["revision"],
            "basePolicySha256": base_sha,
            "actions": [{"id": identifier, "state": "held",
                         "reason": "serve unit test"}],
        }

    def test_serve_page_token_origin_and_stale_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy, policy_path, packages = self._write_env(tmp_path)
            lock_path = tmp_path / "publish-lock.json"
            identifier = releasectl.published_ids(policy)[0]
            base_sha = releasectl.sha256_file(policy_path)
            proposal = self._proposal(policy, base_sha, identifier)
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages), \
                 mock.patch.object(releasectl, "CATALOG_DIR", tmp_path / "catalog"), \
                 mock.patch.object(releasectl, "PUBLISH_LOCK_PATH", lock_path), \
                 mock.patch.object(releasectl, "command_sync") as sync_mock:
                server = self._start_server()
                self.assertEqual("127.0.0.1", server.server_address[0])
                status, body = self._request(server, "/%s/" % self.TOKEN, token=None)
                self.assertEqual(200, status)
                self.assertIn('data-server-mode="1"', body)
                self.assertIn('id="save-policy"', body)
                self.assertIn('id="generate-bundle"', body)
                self.assertIn('id="save-apply"', body)
                self.assertIn("保存策略", body)
                self.assertIn("生成新的离线应用包", body)
                self.assertIn("保存并生效", body)
                self.assertIn('data-can-generate="1"', body)
                self.assertIn("connect-src 'self'", body)
                self.assertIn("X-Release-Token", body)
                self.assertNotIn("http://", body)

                status, _body = self._request(server, "/wrong/", token=None)
                self.assertEqual(404, status)
                status, _body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST",
                    data=proposal, token=None)
                self.assertEqual(401, status)
                status, _body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST",
                    data=proposal, origin="http://evil.example")
                self.assertEqual(403, status)
                status, _body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST",
                    data=proposal, content_type="text/plain")
                self.assertEqual(415, status)
                status, body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST",
                    data=dict(proposal, baseRevision=policy["revision"] + 1))
                self.assertEqual(409, status)
                self.assertEqual("STALE_PROPOSAL", json.loads(body)["code"])
                sync_mock.assert_not_called()

    def test_serve_apply_saves_policy_and_runs_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy, policy_path, packages = self._write_env(tmp_path)
            lock_path = tmp_path / "publish-lock.json"
            identifier = releasectl.published_ids(policy)[0]
            base_sha = releasectl.sha256_file(policy_path)
            proposal = self._proposal(policy, base_sha, identifier)

            def fake_sync(args):
                self.assertTrue(args.capture)
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                lock = {
                    "schema": "lsdk-publish-lock/1",
                    "board": after["board"],
                    "policyRevision": after["revision"],
                    "published": [
                        {"id": item} for item in releasectl.published_ids(after)],
                }
                lock_path.write_text(json.dumps(lock), encoding="utf-8")
                return 0

            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages), \
                 mock.patch.object(releasectl, "CATALOG_DIR", tmp_path / "catalog"), \
                 mock.patch.object(releasectl, "PUBLISH_LOCK_PATH", lock_path), \
                 mock.patch.object(releasectl, "command_sync", side_effect=fake_sync) as sync_mock:
                server = self._start_server()
                status, body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST", data=proposal)
                self.assertEqual(200, status, body)
                payload = json.loads(body)
                self.assertTrue(payload["ok"])
                self.assertTrue(payload["saved"])
                self.assertTrue(payload["synced"])
                self.assertEqual(policy["revision"] + 1, payload["revision"])
                self.assertEqual(policy["revision"] + 1, payload["lockRevision"])
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("held", after["entries"][identifier]["state"])
                self.assertEqual(policy["revision"] + 1, after["revision"])
                sync_mock.assert_called_once()
                before_stale = policy_path.read_bytes()
                status, body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST", data=proposal)
                self.assertEqual(409, status, body)
                self.assertEqual("STALE_PROPOSAL", json.loads(body)["code"])
                self.assertEqual(before_stale, policy_path.read_bytes())
                self.assertEqual(1, sync_mock.call_count)

    def test_serve_save_policy_then_generate_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy, policy_path, packages = self._write_env(tmp_path)
            # This HTTP fixture uses stub .binpkg rows; the factory suite
            # exercises its real .lsdkapp and evidence format separately.
            policy["entries"]["app.factory"] = {"state": "held", "reason": "generic HTTP fixture"}
            policy_path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
            lock_path = tmp_path / "publish-lock.json"
            catalog_dir = tmp_path / "catalog"
            bundle_path = tmp_path / "lsdk-offline.zip"
            identifier = releasectl.published_ids(policy)[0]
            base_sha = releasectl.sha256_file(policy_path)
            proposal = self._proposal(policy, base_sha, identifier)

            def fake_sync(args):
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                rows, errors = releasectl.resolve_published(after, releasectl.load_matrix())
                self.assertEqual([], errors)
                index = {
                    "apps": [
                        {
                            "id": row["id"], "latest": row["version"],
                            "versions": [
                                {"version": row["version"],
                                 "url": "packages/%s.binpkg" % row["id"],
                                 "verification": {"verdict": "pass"}},
                            ],
                        }
                        for row in rows
                    ]
                }
                index_bytes = json.dumps(index, ensure_ascii=False).encode("utf-8")
                catalog_dir.mkdir(exist_ok=True)
                (catalog_dir / "index.json").write_bytes(index_bytes)
                bundle_payload = b"fake-offline-bundle"
                bundle_path.write_bytes(bundle_payload)
                lock = {
                    "schema": "lsdk-publish-lock/1",
                    "board": after["board"],
                    "policyRevision": after["revision"],
                    "published": [
                        {"id": row["id"], "version": row["version"]} for row in rows],
                    "catalogSha256": releasectl.hashlib.sha256(index_bytes).hexdigest(),
                    "bundle": {
                        "file": bundle_path.name,
                        "sha256": releasectl.hashlib.sha256(bundle_payload).hexdigest(),
                        "bytes": len(bundle_payload),
                    },
                }
                lock_path.write_text(
                    json.dumps(lock, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
                return 0

            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages), \
                 mock.patch.object(releasectl, "CATALOG_DIR", catalog_dir), \
                 mock.patch.object(releasectl, "VERIFIED_CATALOG_DIR", catalog_dir), \
                 mock.patch.object(releasectl, "BUNDLE_PATH", bundle_path), \
                 mock.patch.object(releasectl, "PUBLISH_LOCK_PATH", lock_path), \
                 mock.patch.object(releasectl, "command_sync", side_effect=fake_sync) as sync_mock:
                server = self._start_server()
                status, body = self._request(
                    server, "/%s/api/save" % self.TOKEN, method="POST", data=proposal)
                self.assertEqual(200, status, body)
                saved = json.loads(body)
                self.assertTrue(saved["ok"])
                self.assertTrue(saved["saved"])
                self.assertFalse(saved["synced"])
                self.assertTrue(saved["needsGenerate"])
                self.assertEqual(policy["revision"] + 1, saved["revision"])
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("held", after["entries"][identifier]["state"])
                self.assertFalse(catalog_dir.exists())
                self.assertFalse(lock_path.exists())
                sync_mock.assert_not_called()

                status, body = self._request(
                    server, "/%s/api/state" % self.TOKEN, token=self.TOKEN)
                self.assertEqual(200, status, body)
                state = json.loads(body)
                self.assertTrue(state["policyComplete"])
                self.assertTrue(state["needsGenerate"])

                stale = {
                    "baseRevision": policy["revision"],
                    "basePolicySha256": base_sha,
                }
                status, body = self._request(
                    server, "/%s/api/generate" % self.TOKEN, method="POST", data=stale)
                self.assertEqual(409, status, body)
                self.assertEqual("STALE_POLICY", json.loads(body)["code"])
                sync_mock.assert_not_called()

                current = {
                    "baseRevision": saved["revision"],
                    "basePolicySha256": saved["policySha256"],
                }
                status, body = self._request(
                    server, "/%s/api/generate" % self.TOKEN, method="POST", data=current)
                self.assertEqual(200, status, body)
                generated = json.loads(body)
                self.assertTrue(generated["ok"])
                self.assertFalse(generated["saved"])
                self.assertTrue(generated["synced"])
                self.assertEqual(saved["revision"], generated["lockRevision"])
                self.assertEqual(len(releasectl.published_ids(after)), generated["catalogApps"])
                self.assertEqual(len(b"fake-offline-bundle"), generated["bundleBytes"])
                sync_mock.assert_called_once()

                status, body = self._request(
                    server, "/%s/api/state" % self.TOKEN, token=self.TOKEN)
                self.assertEqual(200, status, body)
                state = json.loads(body)
                self.assertFalse(state["needsGenerate"])

    def test_serve_classifies_new_active_id_from_unclassified_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy, policy_path, packages = self._write_env(tmp_path)
            target = next(identifier for identifier, entry in policy["entries"].items()
                          if entry["state"] == "held")
            del policy["entries"][target]
            policy_path.write_text(
                json.dumps(policy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            base_sha = releasectl.sha256_file(policy_path)
            proposal = self._proposal(policy, base_sha, target)
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages), \
                 mock.patch.object(releasectl, "CATALOG_DIR", tmp_path / "catalog"), \
                 mock.patch.object(releasectl, "PUBLISH_LOCK_PATH", tmp_path / "publish-lock.json"), \
                 mock.patch.object(releasectl, "command_sync", return_value=0):
                server = self._start_server()
                status, body = self._request(server, "/%s/" % self.TOKEN, token=None)
                self.assertEqual(200, status, body)
                self.assertIn('data-original-state="unclassified"', body)
                self.assertIn("unclassified（请选择）", body)
                self.assertIn('data-can-generate="0"', body)
                status, body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST", data=proposal)
                self.assertEqual(200, status, body)
                self.assertTrue(json.loads(body)["ok"])
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("held", after["entries"][target]["state"])
                self.assertEqual("serve unit test", after["entries"][target]["reason"])

    def test_serve_sync_failure_reports_partial_save_and_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy, policy_path, packages = self._write_env(tmp_path)
            lock_path = tmp_path / "publish-lock.json"
            identifier = releasectl.published_ids(policy)[0]
            base_sha = releasectl.sha256_file(policy_path)
            proposal = self._proposal(policy, base_sha, identifier)
            calls = {"count": 0}

            def fake_sync(args):
                calls["count"] += 1
                if calls["count"] == 1:
                    return 1
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                lock = {
                    "schema": "lsdk-publish-lock/1",
                    "board": after["board"],
                    "policyRevision": after["revision"],
                    "published": [
                        {"id": item} for item in releasectl.published_ids(after)],
                }
                lock_path.write_text(json.dumps(lock), encoding="utf-8")
                return 0

            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages), \
                 mock.patch.object(releasectl, "CATALOG_DIR", tmp_path / "catalog"), \
                 mock.patch.object(releasectl, "PUBLISH_LOCK_PATH", lock_path), \
                 mock.patch.object(releasectl, "command_sync", side_effect=fake_sync):
                server = self._start_server()
                status, body = self._request(
                    server, "/%s/api/apply" % self.TOKEN, method="POST", data=proposal)
                self.assertEqual(500, status, body)
                payload = json.loads(body)
                self.assertFalse(payload["ok"])
                self.assertTrue(payload["saved"])
                self.assertFalse(payload["synced"])
                self.assertEqual("SYNC_FAILED", payload["code"])
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("held", after["entries"][identifier]["state"])
                self.assertEqual(policy["revision"] + 1, after["revision"])

                status, body = self._request(
                    server, "/%s/api/sync" % self.TOKEN, method="POST", data={})
                self.assertEqual(200, status, body)
                payload = json.loads(body)
                self.assertTrue(payload["ok"])
                self.assertTrue(payload["synced"])
                self.assertEqual(2, calls["count"])


class ManualAssetTests(unittest.TestCase):
    def _doc(self, identifier, name="Vendor Demo"):
        return (
            "---\n"
            "id: %s\n"
            "name: %s\n"
            "summary: vendor demo for unit test\n"
            "category: 其它\n"
            "tags: unit, manual\n"
            "publisher: Vendor\n"
            "---\n\n# %s\n\n"
            "## 玩法\n1. Test step\n\n"
            "## 预期\nTest result\n\n"
            "## 依赖\nTest dependency\n\n"
            "## 适合\nTest audience\n"
        ) % (identifier, name, name)

    def _env(self, tmp_path):
        matrix, meta, policy = fixture()
        project = tmp_path / "L_CT4IT02_1698W"
        pack = project / "tools" / "pack"
        meta_dir = pack / "app-center-meta"
        meta_dir.mkdir(parents=True)
        matrix_path = pack / "matrix.json"
        meta_path = meta_dir / "policy.json"
        policy_path = pack / "publish-policy.json"
        matrix_path.write_text(json.dumps(matrix), encoding="utf-8")
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        policy_path.write_text(json.dumps(policy), encoding="utf-8")
        source_docs = tmp_path / "factory.demo_v02.md"
        source_docs.write_text(self._doc("factory.demo_v02"), encoding="utf-8")
        source_binpkg = tmp_path / "factory_v02.binpkg"
        source_binpkg.write_bytes(b"fake-factory-v02")
        return {
            "PROJECT_DIR": project,
            "REPO_ROOT": tmp_path,
            "MATRIX_PATH": matrix_path,
            "META_POLICY_PATH": meta_path,
            "PUBLISH_POLICY_PATH": policy_path,
            "MANUAL_ASSETS_PATH": pack / "manual-assets.json",
            "PACKAGES_DIR": project / "artifacts" / "packages",
            "MANUAL_DOCS_DIR": project / "docs" / "store",
            "source_docs": source_docs,
            "source_binpkg": source_binpkg,
            "policy": policy,
        }

    def _args(self, env):
        return [
            "manual-add", "--id", "factory.demo_v02", "--version", "1.2.3",
            "--binpkg", str(env["source_binpkg"]), "--docs", str(env["source_docs"]),
            "--source-kind", "factory", "--variant", "V02",
            "--board", "L_CT4IT02_1698W", "--modem", "NT26F8D0",
            "--modem-pkg", "F8D_A", "--apply",
        ]

    def _patches(self, env):
        return [
            mock.patch.object(releasectl, key, env[key])
            for key in (
                "PROJECT_DIR", "REPO_ROOT", "MATRIX_PATH", "META_POLICY_PATH",
                "PUBLISH_POLICY_PATH", "MANUAL_ASSETS_PATH", "PACKAGES_DIR",
                "MANUAL_DOCS_DIR")
        ]

    def test_manual_add_registers_factory_v02_metadata_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self._env(Path(tmp))
            patches = self._patches(env)
            for patch in patches:
                patch.start()
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(self._args(env)))
                manifest = json.loads(
                    env["MANUAL_ASSETS_PATH"].read_text(encoding="utf-8"))
                self.assertEqual(1, len(manifest["apps"]))
                entry = manifest["apps"][0]
                self.assertEqual("factory.demo_v02", entry["id"])
                self.assertEqual("factory", entry["sourceKind"])
                self.assertEqual("V02", entry["variant"])
                self.assertEqual(["NT26F8D0"], entry["modem"])
                self.assertEqual(["F8D_A"], entry["modemPkg"])
                self.assertTrue((env["PACKAGES_DIR"] /
                                 "factory_demo_v02_1.2.3.binpkg").is_file())
                self.assertTrue((env["MANUAL_DOCS_DIR"] /
                                 "factory.demo_v02.md").is_file())
                policy = json.loads(
                    env["PUBLISH_POLICY_PATH"].read_text(encoding="utf-8"))
                self.assertEqual("held", policy["entries"]["factory.demo_v02"]["state"])
                self.assertEqual(env["policy"]["revision"] + 1, policy["revision"])
                meta = json.loads(
                    env["META_POLICY_PATH"].read_text(encoding="utf-8"))
                self.assertIn("factory.demo_v02", meta["manualIds"])
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(["manual-verify"]))
            finally:
                for patch in reversed(patches):
                    patch.stop()

    def test_manual_add_preview_and_bad_doc_do_not_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self._env(Path(tmp))
            env["source_docs"].write_text(self._doc("wrong.id"), encoding="utf-8")
            patches = self._patches(env)
            for patch in patches:
                patch.start()
            try:
                with contextlib.redirect_stdout(io.StringIO()), \
                     contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, releasectl.main(self._args(env)))
                self.assertFalse(env["MANUAL_ASSETS_PATH"].exists())
                self.assertFalse((env["PACKAGES_DIR"] /
                                  "factory_demo_v02_1.2.3.binpkg").exists())
                env["source_docs"].write_text(
                    self._doc("factory.demo_v02"), encoding="utf-8")
                args = [arg for arg in self._args(env) if arg != "--apply"]
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(args))
                self.assertFalse(env["MANUAL_ASSETS_PATH"].exists())
                self.assertFalse((env["PACKAGES_DIR"] /
                                  "factory_demo_v02_1.2.3.binpkg").exists())
            finally:
                for patch in reversed(patches):
                    patch.stop()


class ReleaseMetadataTests(unittest.TestCase):
    def test_release_manifest_readme_and_checksums(self):
        with tempfile.TemporaryDirectory() as tmp:
            release = Path(tmp) / "release"
            catalog = release / "catalog"
            package = catalog / "apps" / "factory.demo_v02" / "1.0.0.lsdkapp"
            package.parent.mkdir(parents=True)
            package.write_bytes(b"package")
            index_bytes = json.dumps({
                "schema": "lsdk-catalog/1",
                "apps": [{
                    "id": "factory.demo_v02", "name": "出厂演示固件 V02",
                    "latest": "1.0.0",
                    "versions": [{
                        "version": "1.0.0", "url": "apps/factory.demo_v02/1.0.0.lsdkapp",
                    }],
                }],
            }, ensure_ascii=False).encode("utf-8")
            (catalog / "index.json").write_bytes(index_bytes)
            bundle_bytes = b"bundle"
            (release / "lsdk-offline.zip").write_bytes(bundle_bytes)
            lock = {
                "schema": "lsdk-publish-lock/1",
                "policyRevision": 7,
                "generatedAt": "2026-12-29T18:00:00+08:00",
                "published": [{
                    "id": "factory.demo_v02", "version": "1.0.0",
                    "lsdkappSha256": releasectl.hashlib.sha256(b"package").hexdigest(),
                    "lsdkappBytes": 7,
                }],
                "catalogSha256": releasectl.hashlib.sha256(index_bytes).hexdigest(),
                "bundle": {
                    "file": "lsdk-offline.zip",
                    "sha256": releasectl.hashlib.sha256(bundle_bytes).hexdigest(),
                    "bytes": len(bundle_bytes),
                },
            }
            manifest = releasectl.write_release_metadata(
                release, {
                    "board": "L_CT4IT02_1698W",
                    "entries": {
                        "factory.demo_v02": {"state": "published"},
                        "demo.held": {"state": "held"},
                        "demo.retired": {"state": "retired"},
                    },
                }, lock)
            self.assertEqual("lsdk-release-manifest/1", manifest["schema"])
            self.assertEqual("factory.demo_v02", manifest["published"][0]["id"])
            self.assertEqual("catalog/apps/factory.demo_v02/1.0.0.lsdkapp",
                             manifest["published"][0]["lsdkapp"])
            self.assertEqual(lock["catalogSha256"], json.loads(
                (release / "release-manifest.json").read_text(encoding="utf-8")
            )["catalog"]["sha256"])
            self.assertEqual({"held": 1, "retired": 1}, manifest["excluded"])
            readme = (release / "README.txt").read_text(encoding="utf-8")
            self.assertIn("release/%s/catalog" % releasectl.RELEASE_MODEL, readme)
            self.assertIn("factory.demo_v02", readme)
            sums = (release / "SHA256SUMS").read_text(encoding="utf-8")
            self.assertIn("  catalog/index.json", sums)
            self.assertIn("  catalog/apps/factory.demo_v02/1.0.0.lsdkapp", sums)
            self.assertIn("  lsdk-offline.zip", sums)
            self.assertIn("  release-manifest.json", sums)
            self.assertNotIn("  SHA256SUMS", sums)


class ReleasectlMutationTests(unittest.TestCase):
    def test_gc_includes_release_history_but_not_current_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "release").mkdir()
            history = root / "history"
            history.mkdir()
            for name in ("release.pre-meta-2026-01-01", "release.pre-meta-2026-01-02"):
                (history / name).mkdir()
            candidates = releasectl.gc_candidates(root, keep_last=1)
            names = {item["path"].name for item in candidates}
            self.assertEqual({"release.pre-meta-2026-01-01"}, names)
            self.assertNotIn("release", names)

    def test_hold_and_publish_roundtrip_preview_and_apply(self):
        policy = releasectl.load_publish_policy()
        old_revision = policy["revision"]
        old_state = policy["entries"]["app.quiz"]["state"]
        matrix = releasectl.load_matrix()
        version = str(releasectl.matrix_rows(matrix)["app.quiz"]["version"])
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy_path = tmp_path / "publish-policy.json"
            packages = tmp_path / "packages"
            packages.mkdir()
            (packages / f"app_quiz_{version}.binpkg").write_bytes(b"x")
            policy_path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(
                        ["hold", "app.quiz", "--reason", "unit test hold"]))
                after_preview = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual(old_state, after_preview["entries"]["app.quiz"]["state"])
                self.assertEqual(old_revision, after_preview["revision"])
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(
                        ["hold", "app.quiz", "--reason", "unit test hold", "--apply"]))
                held = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("held", held["entries"]["app.quiz"]["state"])
                self.assertEqual("unit test hold", held["entries"]["app.quiz"]["reason"])
                self.assertEqual(old_revision + 1, held["revision"])
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(["publish", "app.quiz", "--apply"]))
                published = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("published", published["entries"]["app.quiz"]["state"])
                self.assertEqual(old_revision + 2, published["revision"])

    def test_yank_holds_current_version_and_records_reason(self):
        policy = releasectl.load_publish_policy()
        matrix = releasectl.load_matrix()
        version = str(releasectl.matrix_rows(matrix)["app.quiz"]["version"])
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp) / "publish-policy.json"
            policy_path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(
                        ["yank", "app.quiz", version, "--reason", "unit test yank", "--apply"]))
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("held", after["entries"]["app.quiz"]["state"])
                self.assertIn(version, after["yanked"]["app.quiz"])
                self.assertIn("unit test yank", after["yanked"]["app.quiz"][version]["reason"])

    def test_publish_new_active_id_classifies_missing_entry(self):
        policy = releasectl.load_publish_policy()
        policy["entries"].pop("app.quiz", None)
        matrix = releasectl.load_matrix()
        version = str(releasectl.matrix_rows(matrix)["app.quiz"]["version"])
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            policy_path = tmp_path / "publish-policy.json"
            packages = tmp_path / "packages"
            packages.mkdir()
            (packages / f"app_quiz_{version}.binpkg").write_bytes(b"x")
            policy_path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(releasectl, "PUBLISH_POLICY_PATH", policy_path), \
                 mock.patch.object(releasectl, "PACKAGES_DIR", packages):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(["publish", "app.quiz", "--apply"]))
                after = json.loads(policy_path.read_text(encoding="utf-8"))
                self.assertEqual("published", after["entries"]["app.quiz"]["state"])
                self.assertEqual(policy["revision"] + 1, after["revision"])

    def test_gc_keeps_current_and_newest_backups_until_confirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "catalog").mkdir()
            (root / "catalog" / "index.json").write_text("{}", encoding="utf-8")
            (root / "lsdk-offline.zip").write_bytes(b"current")
            (root / "factory-default-20261229").mkdir()
            (root / "factory-default-20261229" / "fw.binpkg").write_bytes(b"fw")
            for name in ("catalog.pre-meta-2026-01-01", "catalog.pre-meta-2026-01-02"):
                (root / name).mkdir()
                (root / name / "index.json").write_text("{}", encoding="utf-8")
            for name in ("lsdk-offline.pre-meta-2026-01-01.zip", "lsdk-offline.pre-meta-2026-01-02.zip"):
                (root / name).write_bytes(b"old")
            for name in ("catalog-index.pre-2026-01-01.json", "catalog-index.pre-2026-01-02.json"):
                (root / name).write_text("{}", encoding="utf-8")
            candidates = releasectl.gc_candidates(root, keep_last=1)
            names = {item["path"].name for item in candidates}
            self.assertEqual({
                "catalog.pre-meta-2026-01-01",
                "lsdk-offline.pre-meta-2026-01-01.zip",
                "catalog-index.pre-2026-01-01.json",
            }, names)
            self.assertNotIn("catalog", names)
            self.assertNotIn("lsdk-offline.zip", names)
            self.assertFalse(any(name.startswith("factory-default") for name in names))
            with mock.patch.object(releasectl, "DIST_DIR", root):
                with contextlib.redirect_stdout(io.StringIO()), \
                     contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(2, releasectl.main(["gc", "--apply"]))
                self.assertTrue((root / "catalog.pre-meta-2026-01-01").is_dir())
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.main(
                        ["gc", "--apply", "--confirm", "--keep-last", "0"]))
                self.assertFalse((root / "catalog.pre-meta-2026-01-01").exists())
                self.assertFalse((root / "lsdk-offline.pre-meta-2026-01-01.zip").exists())
                self.assertTrue((root / "catalog" / "index.json").is_file())
                self.assertTrue((root / "lsdk-offline.zip").is_file())
                self.assertTrue((root / "factory-default-20261229" / "fw.binpkg").is_file())


class VerifiedCatalogSyncTests(unittest.TestCase):
    """The offline release set is derived from <SDK>/dist/catalog, not raw binpkgs."""

    @staticmethod
    def _write_verified_catalog(root: Path, *, verify: bool = True) -> Path:
        catalog = root / "dist" / "catalog"
        package = catalog / "apps" / "app.alpha" / "1.0.0.lsdkapp"
        package.parent.mkdir(parents=True, exist_ok=True)
        app_json = json.dumps({
            "schema": "lsdk-app/1",
            "id": "app.alpha",
            "name": "Alpha",
            "version": "1.0.0",
            "modem": ["NT26F8D0"],
            "modemPkg": ["F8D_A"],
            "firmware": {"sha256": hashlib.sha256(b"firmware").hexdigest(), "bytes": 8},
        }).encode("utf-8")
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("app.json", app_json)
        sha = hashlib.sha256(package.read_bytes()).hexdigest()
        version = {
            "version": "1.0.0",
            "url": "apps/app.alpha/1.0.0.lsdkapp",
            "bytes": package.stat().st_size,
            "sha256": sha,
        }
        if verify:
            version["verification"] = {"verdict": "pass"}
        (catalog / "index.json").write_text(json.dumps({
            "schema": "lsdk-catalog/1",
            "generatedAt": "2026-12-29T00:00:00.000Z",
            "apps": [{
                "id": "app.alpha",
                "name": "Alpha",
                "latest": "1.0.0",
                "versions": [version],
            }],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return catalog

    @staticmethod
    def _write_fake_builder(root: Path) -> Path:
        builder = root / "builder"
        scripts = builder / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "offline-bundle.mjs").write_text(
            "import { writeFileSync } from 'node:fs'\n"
            "const argv = process.argv.slice(2)\n"
            "const out = argv[argv.indexOf('--out') + 1]\n"
            "writeFileSync(out, Buffer.from('fake-offline'))\n",
            encoding="utf-8",
        )
        return builder

    def test_release_catalog_copies_only_verified_published_subset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verified = self._write_verified_catalog(root)
            staging = root / "staging"
            planned = [{"id": "app.alpha", "version": "1.0.0"}]
            index, apps, errors = releasectl.build_release_catalog_from_verified(
                verified, planned, staging)
            self.assertEqual([], errors)
            self.assertEqual(["app.alpha"], [app["id"] for app in index["apps"]])
            self.assertEqual(["app.alpha"], [app["id"] for app in apps])
            self.assertEqual("1.0.0", index["apps"][0]["latest"])
            self.assertTrue((staging / "apps" / "app.alpha" / "1.0.0.lsdkapp").is_file())
            self.assertEqual(
                (verified / "apps" / "app.alpha" / "1.0.0.lsdkapp").read_bytes(),
                (staging / "apps" / "app.alpha" / "1.0.0.lsdkapp").read_bytes(),
            )

    def test_missing_or_unverified_catalog_version_blocks_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verified = self._write_verified_catalog(root)
            errors = releasectl.verified_catalog_errors(
                [{"id": "demo.gamma", "version": "2.0.0"}],
                {"app.alpha": json.loads((verified / "index.json").read_text(encoding="utf-8"))["apps"][0]},
            )
            self.assertTrue(any("demo.gamma@2.0.0" in error for error in errors), errors)

            unverified_root = root / "unverified"
            unverified = self._write_verified_catalog(unverified_root, verify=False)
            _index, _apps, errors = releasectl.build_release_catalog_from_verified(
                unverified, [{"id": "app.alpha", "version": "1.0.0"}], root / "staging-unverified")
            self.assertTrue(any("没有 pass 回执快照" in error for error in errors), errors)

    def test_command_sync_uses_verified_catalog_without_raw_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            verified = self._write_verified_catalog(root)
            builder = self._write_fake_builder(root)
            dist = root / "dist" / "offline-apps"
            release = dist / "release"
            release_model = release / "L_CT4IT02_1698W"
            matrix = {
                "board": "L_CT4IT02_1698W",
                "artifacts": [
                    {"id": "app.alpha", "kind": "app", "name": "alpha", "version": "1.0.0"},
                ],
            }
            meta = {"manualIds": []}
            policy = {
                "schema": "lsdk-publish-policy/1",
                "board": "L_CT4IT02_1698W",
                "revision": 3,
                "entries": {"app.alpha": {"state": "published"}},
                "yanked": {},
            }
            lock_path = root / "publish-lock.json"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch.multiple(
                releasectl,
                VERIFIED_CATALOG_DIR=verified,
                DIST_DIR=dist,
                RELEASE_DIR=release,
                RELEASE_MODEL_DIR=release_model,
                CATALOG_DIR=release_model / "catalog",
                BUNDLE_PATH=release_model / "lsdk-offline.zip",
                RELEASE_MANIFEST_PATH=release_model / "release-manifest.json",
                RELEASE_SHA_PATH=release_model / "SHA256SUMS",
                RELEASE_README_PATH=release_model / "README.txt",
                HISTORY_DIR=dist / "history",
                MODEL_HISTORY_DIR=dist / "history" / "L_CT4IT02_1698W",
                PUBLISH_LOCK_PATH=lock_path,
            ), mock.patch.object(releasectl, "load_matrix", return_value=matrix), \
                 mock.patch.object(releasectl, "load_meta_policy", return_value=meta), \
                 mock.patch.object(releasectl, "load_publish_policy", return_value=policy), \
                 contextlib.redirect_stdout(stdout), \
                 contextlib.redirect_stderr(stderr):
                rc = releasectl.command_sync(SimpleNamespace(
                    apply=True, capture=True, app_center=str(builder)))
            self.assertEqual(0, rc, "stdout=%s stderr=%s" % (stdout.getvalue(), stderr.getvalue()))
            self.assertFalse((root / "examples").exists(), "release must not require raw artifacts/packages")
            self.assertTrue((release_model / "catalog" / "index.json").is_file())
            self.assertTrue((release_model / "lsdk-offline.zip").is_file())
            self.assertTrue((release_model / "release-manifest.json").is_file())
            lock = json.loads(lock_path.read_text(encoding="utf-8"))
            self.assertEqual(
                hashlib.sha256((verified / "index.json").read_bytes()).hexdigest(),
                lock["sourceCatalog"]["indexSha256"],
            )
            index = json.loads((release_model / "catalog" / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(["app.alpha"], [app["id"] for app in index["apps"]])


class FactoryAcceptanceTests(unittest.TestCase):
    version = "1.0.2"
    identity = {
        "board": "L_CT4IT02_1698W", "variant": "V02",
        "modem": "NT26F8D0", "modemPkg": "F8D_A", "hwV02": 1,
        "buildMode": "app", "defaultHome": "board-map",
    }
    pages = ["baji", "record_card", "attitude", "location", "xiaozhi", "explore", "settings"]
    checks = pages + ["dual-home", "audio-handoff", "persistence"]

    @staticmethod
    def _sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _json(self, name: str, value: dict) -> str:
        path = self.evidence / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return self._sha(path.read_bytes())

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.verified = self.root / "verified"
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.legacy_lock = self.root / "publish-lock.json"
        self.release = self.root / "release" / self.identity["board"]
        self.release.mkdir(parents=True)
        self.original = self.release / "previous-package.txt"
        self.original.write_bytes(b"previous release")
        self.legacy_lock.write_bytes(b"original lock")
        self.firmware = b"test factory firmware"
        self.firmware_sha = self._sha(self.firmware)
        self.package = self._package(self.version)
        identity = dict(self.identity, version=self.version)
        preset_path = Path(__file__).with_name("factory-v02.json")
        self.preset = {**json.loads(preset_path.read_text(encoding="utf-8")), "version": self.version}
        preset_sha = self._json("factory-v02.json", self.preset)
        self.boot = (
            b"raw uart prefix \xff\r\n"
            + f"[boot-splash] tag={self.preset['bootSplash']['assetSha256']}\r\n".encode()
            + b"[boot-splash] loop=1 frames=30 elapsed=3000ms write_err=0\r\n"
            + b"[boot-splash] stop reason=complete loops=1 elapsed_ms=3000\r\n"
            + b"[map] screen built hotspots=9 members=9\r\n"
        )
        self.stamp = {
            "schema": "lsdk-verify/1", "binpkg": "factory-v02.binpkg",
            "sha256": self.firmware_sha, "bytes": len(self.firmware),
            "evidence": "out/capture/boot.log", "evidenceAt": "2026-12-31 09:00",
        }
        self.receipt = {
            "schema": "lsdk-receipt/1", "appId": "app.factory", "version": self.version,
            "board": identity["board"], "buildMode": "app", "verdict": "pass",
            "binpkg": {"sha256": self.firmware_sha, "bytes": len(self.firmware)},
            "checks": [
                {"name": name, "status": "pass", "detail":
                 f"boot log contains {self.preset['bootMarker']!r}" if name == "boot-marker" else ""}
                for name in ("build", "size", "flash", "identity", "boot-marker", "at-ui")
            ],
        }
        self.build = {
            **identity, "project": identity["board"], "layout": "board-map",
            "ok": True, "dryRun": False, "presetSha256": preset_sha, "sourceUnchanged": True,
            "git": {"dirty": False, "commit": "a1" * 20},
            "build": {"exitCode": 0, "buildEnd": True},
            "artifact": {"exists": True, "sha256": self.firmware_sha, "bytes": len(self.firmware)},
            "artifactChecks": {
                "contentVerified": True, "binpkgSha256": self.firmware_sha,
                "appsdkBytes": 0x2B4000, "appBinBytes": 100, "appBinSha256": "ab" * 32,
                "appAddress": 0xA71000, "appEndExclusive": 0xA71000 + 100,
            },
            **{name: self.preset[name] for name in (
                "switches", "recordCardMaxSeconds", "bootMarker", "bootSplash", "bootSplashMarker")},
        }
        build_sha = self._json("build-info.json", self.build)
        observations = "observations.log"
        report = b"Fixture coverage for the factory UI, audio handoff, and persisted data."
        (self.evidence / observations).write_bytes(report)
        self.acceptance = {
            **identity, "schema": "lsdk-factory-acceptance/1", "appId": "app.factory",
            "firmwareSha256": self.firmware_sha,
            "presetSha256": preset_sha, "buildInfoSha256": build_sha,
            "checks": {name: {"status": "pass", "evidence": observations,
                              "evidenceSha256": self._sha(report)} for name in self.checks},
        }
        self.entry = self._entry(self.package, self.version)
        self.entry["verification"]["receipt"] = "evidence/receipt.json"
        self.acceptance.update(self._bind_boot(self.boot))

    def _bind_boot(self, boot, *, stamp_change=None, receipt_detail=None, receipt_evidence=None):
        (self.evidence / "boot.log").write_bytes(boot)
        stamp = {**self.stamp, "evidence_bytes": len(boot), **(stamp_change or {})}
        stamp_sha = self._json("verified.json", stamp)
        decoded = io.StringIO(boot.decode("utf-8", errors="replace"), newline=None).read()
        if receipt_detail is None:
            receipt_detail = f"boot log {len(decoded)} B, cited at {stamp['evidenceAt']}"
        checks = [
            {**row, "detail": receipt_detail, "evidence": receipt_evidence or stamp["evidence"]}
            if row["name"] == "flash" else row for row in self.receipt["checks"]
        ]
        receipt_sha = self._json("receipt.json", {**self.receipt, "checks": checks})
        bindings = {"receiptSha256": receipt_sha, "bootLogSha256": self._sha(boot),
                    "flashStampSha256": stamp_sha}
        self._json("factory-acceptance.json", {**self.acceptance, **bindings})
        self.entry["verification"]["receiptSha256"] = receipt_sha
        self._catalog()
        return bindings

    def _package(self, version, payload=None) -> Path:
        path = self.verified / "apps" / "app.factory" / (version + ".lsdkapp")
        path.parent.mkdir(parents=True, exist_ok=True)
        member = "firmware/app_factory_" + version + ".binpkg"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("app.json", json.dumps({
                "schema": "lsdk-app/1", "id": "app.factory", "version": version,
                **{key: [self.identity[key]] for key in ("board", "modem", "modemPkg")},
                "firmware": {"file": member, "sha256": self.firmware_sha, "bytes": len(self.firmware)},
            }))
            archive.writestr(member, self.firmware if payload is None else payload)
        return path

    def _entry(self, path, version) -> dict:
        return {
            "version": version, "url": path.relative_to(self.verified).as_posix(),
            "bytes": path.stat().st_size, "sha256": self._sha(path.read_bytes()),
            "verification": {"verdict": "pass", "firmwareSha256": self.firmware_sha,
                             "firmwareBytes": len(self.firmware)},
        }

    def _catalog(self, entries=None):
        (self.verified / "index.json").write_text(json.dumps({
            "schema": "lsdk-catalog/1",
            "apps": [{"id": "app.factory", "name": "Factory", "latest": self.version,
                      "versions": entries if entries is not None else [self.entry]}],
        }), encoding="utf-8")

    def _sync(self, *, apply=False, pin=None, bundle_payload=None):
        board = self.identity["board"]
        row = {"state": "published"}
        if pin:
            row["version"] = pin
        policy = {
            "schema": "lsdk-publish-policy/1", "board": board,
            "revision": 3, "entries": {"app.factory": row}, "yanked": {},
        }
        stdout = io.StringIO()
        stderr = io.StringIO()

        def pack(argv, **_kwargs):
            if argv[0] == "node":
                catalog_path = Path(argv[argv.index("--catalog") + 1])
                bundle_path = Path(argv[argv.index("--out") + 1])
                package = self.verified / "apps" / "app.factory" / ((pin or self.version) + ".lsdkapp")
                member = package.relative_to(self.verified).as_posix()
                payload = (catalog_path / member).read_bytes() if bundle_payload is None else bundle_payload
                with zipfile.ZipFile(bundle_path, "w") as archive:
                    archive.writestr(member, payload)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with mock.patch.multiple(
            releasectl, REPO_ROOT=self.root, VERIFIED_CATALOG_DIR=self.verified,
            RELEASE_MODEL_DIR=self.release, CATALOG_DIR=self.release / "catalog",
            DIST_DIR=self.root, MODEL_HISTORY_DIR=self.root / "history",
            PUBLISH_LOCK_PATH=self.legacy_lock,
        ), mock.patch.object(releasectl, "load_matrix", return_value={"board": board, "artifacts": []}), \
             mock.patch.object(releasectl, "load_meta_policy", return_value={"manualIds": ["app.factory"]}), \
             mock.patch.object(releasectl, "load_publish_policy", return_value=policy), \
             mock.patch.object(releasectl, "_find_app_center", return_value=self.root / "builder"), \
             mock.patch.object(releasectl.subprocess, "run", side_effect=pack), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = releasectl.command_sync(SimpleNamespace(apply=apply, capture=True, app_center=None))
        return code, stdout.getvalue() + stderr.getvalue()

    def _old_release_is_untouched(self):
        self.assertEqual(b"previous release", self.original.read_bytes())
        self.assertEqual(b"original lock", self.legacy_lock.read_bytes())
        self.assertFalse((self.root / "history").exists())

    def test_verified_board_map_candidate_can_publish_and_repeat(self):
        self._bind_boot(self.boot, receipt_evidence=r".\out\capture\boot.log")
        result = self._sync(apply=True)
        self.assertEqual(0, result[0], result[1])
        result = self._sync(apply=True)
        self.assertEqual(0, result[0], result[1])
        released = self.release / "catalog" / self.entry["url"]
        self.assertEqual(self.package.read_bytes(), released.read_bytes())
        self.assertFalse((self.root / "artifacts" / "packages").exists())

    def test_boot_only_receipt_cannot_publish_future_factory_candidate(self):
        (self.evidence / "factory-acceptance.json").unlink()
        for apply in (False, True):
            result = self._sync(apply=apply)
            self.assertEqual(1, result[0], result[1])
            self.assertIn("factory acceptance record", result[1])
            self._old_release_is_untouched()

    def test_receipt_modified_after_catalog_capture_is_rejected(self):
        path = self.evidence / "receipt.json"
        receipt = json.loads(path.read_text(encoding="utf-8"))
        receipt["binpkg"]["sha256"] = "0" * 64
        self._json("receipt.json", receipt)
        result = self._sync(apply=True)
        self.assertEqual(1, result[0], result[1])
        self.assertIn("receiptSha256", result[1])
        self._old_release_is_untouched()

    def test_matching_hashes_do_not_replace_the_preset_boot_marker(self):
        receipt = json.loads((self.evidence / "receipt.json").read_text(encoding="utf-8"))
        marker = next(item for item in receipt["checks"] if item["name"] == "boot-marker")
        marker["detail"] = "boot log contains '[menu] icon drawer open count=7'"
        receipt_sha = self._json("receipt.json", receipt)
        self.entry["verification"]["receiptSha256"] = receipt_sha
        self._json("factory-acceptance.json", {**self.acceptance, "receiptSha256": receipt_sha})
        self._catalog()
        result = self._sync(apply=True)
        self.assertEqual(1, result[0], result[1])
        self.assertIn("boot-marker must match the factory preset", result[1])
        self._old_release_is_untouched()

    def test_matching_boot_receipt_and_snapshot_cannot_claim_the_wrong_home(self):
        wrong_marker = "[menu] icon drawer open count=7"
        receipt = json.loads((self.evidence / "receipt.json").read_text(encoding="utf-8"))
        check = next(item for item in receipt["checks"] if item["name"] == "boot-marker")
        check["detail"] = f"boot log contains {wrong_marker!r}"
        receipt_sha = self._json("receipt.json", receipt)
        preset_sha = self._json("factory-v02.json", {**self.preset, "bootMarker": wrong_marker})
        build_sha = self._json("build-info.json", {**self.build, "presetSha256": preset_sha})
        self._json("factory-acceptance.json", {
            **self.acceptance, "receiptSha256": receipt_sha,
            "presetSha256": preset_sha, "buildInfoSha256": build_sha,
        })
        self.entry["verification"]["receiptSha256"] = receipt_sha
        self._catalog()

        result = self._sync(apply=True)
        self.assertEqual(1, result[0], result[1])
        self.assertIn("factory-v02.json.bootMarker", result[1])
        self._old_release_is_untouched()

    def test_boot_without_a_completed_approved_gif_before_the_home_is_rejected(self):
        loop = b"[boot-splash] loop=1 frames=30 elapsed=3000ms write_err=0\r\n"
        home = b"[map] screen built hotspots=9 members=9\r\n"
        for boot, marker in (
            (self.boot.replace(loop, b""), "one completed factory GIF"),
            (self.boot.replace(b"write_err=0", b"write_err=1"), "one completed factory GIF"),
            (self.boot.replace(loop, loop + loop.replace(b"loop=1", b"loop=2")), "one completed factory GIF"),
            (self.boot.replace(self.preset["bootSplash"]["assetSha256"].encode(), b"other"), "approved GIF tag"),
            (self.boot.replace(home, b"") + home.replace(b"hotspots=9", b"hotspots=90"), "board map after"),
            (home + self.boot.removesuffix(home), "board map after"),
            (self.boot + b"[boot-splash] stop reason=deadline\n", "startup failure"),
            (self.boot + b"[factory] lvgl_init_failed\n", "startup failure"),
        ):
            with self.subTest(boot=boot):
                self._bind_boot(boot)
                result = self._sync(apply=True)
                self.assertEqual(1, result[0], result[1])
                self.assertIn(marker, result[1])
                self._old_release_is_untouched()

    def test_stale_flash_stamp_or_archived_boot_log_is_rejected(self):
        (self.evidence / "boot.log").write_bytes(self.boot + b"added log line\n")
        result = self._sync()
        self.assertIn("factory-acceptance.json.bootLogSha256", result[1])
        self.assertEqual(1, result[0], result[1])
        for change, detail, marker in (
            ({"sha256": "0" * 64}, None, "verified.json.sha256"),
            ({"bytes": len(self.firmware) + 1}, None, "verified.json.bytes"),
            ({"evidence_bytes": 10}, None, "verified.json.evidence_bytes"),
            ({"evidenceAt": "invalid"}, None, "verified.json.evidenceAt"),
            ({}, "boot log 1 B, cited at 2026-12-31 09:00", "receipt.json flash check"),
        ):
            with self.subTest(change=change, detail=detail):
                self._bind_boot(self.boot, stamp_change=change, receipt_detail=detail)
                result = self._sync(apply=True)
                self.assertEqual(1, result[0], result[1])
                self.assertIn(marker, result[1])
                self._old_release_is_untouched()
        self._bind_boot(self.boot, receipt_evidence="out/older/boot.log")
        result = self._sync(apply=True)
        self.assertEqual(1, result[0], result[1])
        self.assertIn("receipt.json flash check", result[1])
        self._old_release_is_untouched()
        self._bind_boot(self.boot)
        self._json("verified.json", {**self.stamp, "evidence_bytes": len(self.boot), "stampedAt": "changed"})
        result = self._sync()
        self.assertEqual(1, result[0], result[1])
        self.assertIn("factory-acceptance.json.flashStampSha256", result[1])

    def test_archived_build_must_match_the_opus_gif_profile(self):
        for change, marker in (
            ({"switches": {**self.build["switches"], "APP_RECORD_CARD_OPUS_EN": "n"}}, "switches"),
            ({"recordCardMaxSeconds": 301}, "recordCardMaxSeconds"),
            ({"bootSplash": {**self.build["bootSplash"], "mode": "static"}}, "bootSplash"),
            ({"bootSplashMarker": "[boot-splash] loop=1 frames=25"}, "bootSplashMarker"),
        ):
            with self.subTest(marker=marker):
                build_sha = self._json("build-info.json", {**self.build, **change})
                self._json("factory-acceptance.json", {**self.acceptance, "buildInfoSha256": build_sha})
                result = self._sync()
                self.assertEqual(1, result[0], result[1])
                self.assertIn("build-info.json." + marker, result[1])

    def test_app_content_and_v02_partition_must_be_verified(self):
        for change, marker in (
            ({"contentVerified": False}, "contentVerified"),
            ({"binpkgSha256": "0" * 64}, "binpkgSha256"),
            ({"appsdkBytes": 0x2B4001}, "appsdkBytes"),
            ({"appBinBytes": 0x2B4001}, "appBinBytes"),
            ({"appBinBytes": True}, "appBinBytes"),
            ({"appAddress": 0xA71001}, "appAddress"),
            ({"appEndExclusive": 0xA71000 + 99}, "appEndExclusive"),
        ):
            with self.subTest(marker=marker, change=change):
                proof = {**self.build["artifactChecks"], **change}
                build_sha = self._json("build-info.json", {**self.build, "artifactChecks": proof})
                self._json("factory-acceptance.json", {**self.acceptance, "buildInfoSha256": build_sha})
                result = self._sync()
                self.assertEqual(1, result[0], result[1])
                self.assertIn("build-info.json.artifactChecks." + marker, result[1])

    def test_nested_firmware_mismatch_is_rejected_even_if_outer_digest_matches(self):
        self.package = self._package(self.version, self.firmware[::-1])
        self.entry["sha256"] = self._sha(self.package.read_bytes())
        self._catalog()
        result = self._sync()
        self.assertEqual(1, result[0], result[1])
        self.assertIn("app.json.firmware.sha256", result[1])

    def test_stale_snapshot_or_failed_check_blocks_publication(self):
        for change, marker in (
            ({"defaultHome": "one-cell"}, "factory-acceptance.json.defaultHome"),
            ({"presetSha256": "0" * 64}, "factory-acceptance.json.presetSha256"),
            ({"firmwareSha256": "0" * 64}, "factory-acceptance.json.firmwareSha256"),
            ({"modemPkg": "F9D_A"}, "factory-acceptance.json.modemPkg"),
            ({"checks": {**self.acceptance["checks"], "audio-handoff": {"status": "not-run"}}},
             "audio-handoff must pass"),
            ({"checks": {name: item for name, item in self.acceptance["checks"].items()
                         if name != "record_card"}}, "factory check record_card"),
            ({"checks": {**self.acceptance["checks"], "persistence": {
                **self.acceptance["checks"]["persistence"], "evidenceSha256": "0" * 64}}},
             "persistence evidence SHA-256 changed"),
        ):
            with self.subTest(marker=marker):
                self._json("factory-acceptance.json", {**self.acceptance, **change})
                result = self._sync()
                self.assertEqual(1, result[0], result[1])
                self.assertIn(marker, result[1])
                self._old_release_is_untouched()

    def test_legacy_exception_is_exact_and_supports_a_pinned_rollback(self):
        package = self._package("1.0.1")
        legacy = self._entry(package, "1.0.1")
        self._catalog([legacy, self.entry])
        (self.evidence / "factory-acceptance.json").unlink()
        # Synthetic package cannot impersonate the published 1.0.1.
        result = self._sync(pin="1.0.1")
        self.assertEqual(1, result[0], result[1])
        self.assertIn("retain its exact bytes", result[1])
        self._old_release_is_untouched()
        # Substitute both pin digests with synthetic bytes to exercise the
        # no-sidecar rollback and repeat behavior without real release files.
        with mock.patch.dict(releasectl.factory_acceptance.LEGACY_PACKAGES, {
            "1.0.1": (legacy["sha256"], self.firmware_sha),
        }):
            for _ in range(2):
                result = self._sync(apply=True, pin="1.0.1")
                self.assertEqual(0, result[0], result[1])
        self.assertEqual(package.read_bytes(), (self.release / "catalog" / legacy["url"]).read_bytes())

    def test_wrong_factory_firmware_in_offline_bundle_preserves_old_release(self):
        result = self._sync(apply=True, bundle_payload=b"old firmware")
        self.assertEqual(1, result[0], result[1])
        self.assertIn("offline bundle factory package SHA-256", result[1])
        self._old_release_is_untouched()

    def test_lock_write_failure_restores_the_previous_release(self):
        original_write = releasectl.write_json

        def fail_lock(path, value):
            if path == self.legacy_lock:
                self.assertTrue((self.release / "catalog" / self.entry["url"]).exists())
                raise OSError("fixture lock write failed")
            original_write(path, value)

        with mock.patch.object(releasectl, "write_json", side_effect=fail_lock):
            result = self._sync(apply=True)
        self.assertEqual(1, result[0], result[1])
        self.assertIn("fixture lock write failed", result[1])
        self.assertEqual(b"previous release", self.original.read_bytes())
        self.assertEqual(b"original lock", self.legacy_lock.read_bytes())
        self.assertFalse(any((self.root / "history").iterdir()))

    @contextlib.contextmanager
    def _upgrade_fixture(self, pin=None):
        project = self.root / "project"
        packages = project / "artifacts" / "packages"
        docs = project / "docs" / "store"
        packages.mkdir(parents=True)
        docs.mkdir(parents=True)
        prior_package = self._package("1.0.1")
        prior = self._entry(prior_package, "1.0.1")
        self._catalog([prior, self.entry])  # New candidate is the verified catalog's latest.
        published = self.release / "catalog"
        published_package = published / prior["url"]
        published_package.parent.mkdir(parents=True)
        published_package.write_bytes(prior_package.read_bytes())
        published_index = published / "index.json"
        published_index.write_text(json.dumps({"apps": [{
            "id": "app.factory", "latest": "1.0.1", "versions": [prior],
        }]}), encoding="utf-8")
        self.legacy_lock.write_text(json.dumps({
            "catalogSha256": self._sha(published_index.read_bytes()),
            "published": [{
                "id": "app.factory", "version": "1.0.1", "lsdkappSha256": prior["sha256"],
            }],
        }), encoding="utf-8")
        lock = self.legacy_lock.read_bytes()

        doc = docs / "app.factory.md"
        doc.write_text(ManualAssetTests()._doc("app.factory", "Factory demo"), encoding="utf-8")
        old_raw = packages / "app_factory_1.0.1.binpkg"
        old_raw.write_bytes(self.firmware)
        files = {
            "MATRIX_PATH": project / "matrix.json",
            "META_POLICY_PATH": project / "meta.json",
            "PUBLISH_POLICY_PATH": project / "policy.json",
            "MANUAL_ASSETS_PATH": project / "manual-assets.json",
        }
        entry = {"state": "published"}
        if pin:
            entry["version"] = pin
        contents = {
            "MATRIX_PATH": {"board": self.identity["board"], "artifacts": [
                {"id": "app.alpha", "kind": "app", "name": "alpha", "version": "1.0.0"},
            ]},
            "META_POLICY_PATH": {"manualIds": ["app.factory"]},
            "PUBLISH_POLICY_PATH": {
                "schema": "lsdk-publish-policy/1", "board": self.identity["board"], "revision": 6,
                "entries": {"app.factory": entry, "app.alpha": {"state": "held", "reason": "retained"}},
            },
            "MANUAL_ASSETS_PATH": {"schema": "lsdk-manual-assets/1", "apps": [{
                "id": "app.factory", "version": "1.0.1", "file": old_raw.relative_to(project).as_posix(),
                "sha256": self.firmware_sha, "docs": doc.relative_to(project).as_posix(),
                "sourceKind": "factory", "variant": "V02",
                **{key: [self.identity[key]] for key in ("board", "modem", "modemPkg")},
                "publisher": "Original publisher", "license": "Original license",
            }]},
        }
        for key, path in files.items():
            path.write_text(json.dumps(contents[key]), encoding="utf-8")
        candidate = self.root / "candidate.binpkg"
        candidate.write_bytes(b"new candidate bytes")
        argv = [
            "manual-add", "--id", "app.factory", "--version", self.version, "--upgrade-factory",
            "--binpkg", candidate.name, "--expected-sha256", self._sha(candidate.read_bytes()),
            "--docs", doc.relative_to(self.root).as_posix(), "--source-kind", "factory",
            "--variant", "V02", "--board", self.identity["board"],
            "--modem", "NT26F8D0", "--modem-pkg", "F8D_A",
        ]
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.multiple(
            releasectl, REPO_ROOT=self.root, PROJECT_DIR=project,
            PACKAGES_DIR=packages, MANUAL_DOCS_DIR=docs, CATALOG_DIR=published,
            VERIFIED_CATALOG_DIR=self.verified, PUBLISH_LOCK_PATH=self.legacy_lock, **files,
        ), mock.patch.dict(releasectl.factory_acceptance.LEGACY_PACKAGES, {
            "1.0.1": (prior["sha256"], self.firmware_sha),
        }), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            yield SimpleNamespace(
                argv=argv, files=files, contents=contents, candidate=candidate, stdout=stdout, stderr=stderr,
                old_raw=old_raw, doc=doc, lock=lock, published_index=published_index,
                target=packages / ("app_factory_" + self.version + ".binpkg"),
            )

    def test_manual_upgrade_pins_active_release_and_only_stages_new_candidate(self):
        with self._upgrade_fixture() as env:
            before = {path: path.read_bytes() for path in (*env.files.values(), env.doc, env.published_index)}
            self.assertEqual(0, releasectl.main(env.argv), env.stderr.getvalue())
            self.assertFalse(env.target.exists())
            for path, data in before.items():
                self.assertEqual(data, path.read_bytes())
            self.assertEqual(0, releasectl.main([*env.argv, "--apply"]), env.stderr.getvalue())
            self.assertEqual(env.candidate.read_bytes(), env.target.read_bytes())
            self.assertEqual(self.firmware, env.old_raw.read_bytes())
            self.assertEqual(before[env.doc], env.doc.read_bytes())
            self.assertEqual(before[env.published_index], env.published_index.read_bytes())
            self.assertEqual(env.lock, self.legacy_lock.read_bytes())
            self.assertEqual(before[env.files["META_POLICY_PATH"]], env.files["META_POLICY_PATH"].read_bytes())
            policy = releasectl.load_publish_policy()
            expected_policy = env.contents["PUBLISH_POLICY_PATH"]
            self.assertEqual(expected_policy["revision"] + 1, policy["revision"])
            self.assertEqual({"state": "published", "version": "1.0.1"}, policy["entries"]["app.factory"])
            self.assertEqual(expected_policy["entries"]["app.alpha"], policy["entries"]["app.alpha"])
            registered = releasectl.load_manual_assets()["apps"][0]
            self.assertEqual(self.version, registered["version"])
            self.assertEqual("Original publisher", registered["publisher"])
            self.assertEqual("Original license", registered["license"])
            self.assertEqual(0, releasectl.main(["manual-verify"]), env.stderr.getvalue())
            self.assertEqual(0, releasectl.main(["sync"]), env.stderr.getvalue())

    def test_manual_upgrade_preserves_explicit_pin_and_rejects_wrong_input(self):
        with self._upgrade_fixture(pin="1.0.0") as env:
            policy = env.files["PUBLISH_POLICY_PATH"].read_bytes()
            for flag, value in (
                ("--version", "1.0.1"), ("--modem", "NT26F9D0"),
                ("--variant", "V01"), ("--expected-sha256", "0" * 64),
            ):
                with self.subTest(flag=flag):
                    args = env.argv.copy()
                    args[args.index(flag) + 1] = value
                    self.assertNotEqual(0, releasectl.main([*args, "--apply"]))
                    self.assertFalse(env.target.exists())
            env.target.write_bytes(b"already staged different bytes")
            self.assertNotEqual(0, releasectl.main([*env.argv, "--apply"]))
            self.assertEqual(b"already staged different bytes", env.target.read_bytes())
            env.target.write_bytes(env.candidate.read_bytes())
            self.assertEqual(0, releasectl.main([*env.argv, "--apply"]), env.stderr.getvalue())
            self.assertEqual(policy, env.files["PUBLISH_POLICY_PATH"].read_bytes())

    def test_manual_upgrade_rolls_back_pin_and_candidates_on_write_failure(self):
        with self._upgrade_fixture() as env:
            before = {path: path.read_bytes() for path in (*env.files.values(), env.doc)}
            original_write = releasectl.write_json

            def write(path, value):
                if path == env.files["MANUAL_ASSETS_PATH"]:
                    raise OSError("fixture write failure")
                return original_write(path, value)

            with mock.patch.object(releasectl, "write_json", side_effect=write):
                self.assertNotEqual(0, releasectl.main([*env.argv, "--apply"]))
            self.assertFalse(env.target.exists())
            self.assertEqual(self.firmware, env.old_raw.read_bytes())
            for path, data in before.items():
                self.assertEqual(data, path.read_bytes())
            self.assertEqual(env.lock, self.legacy_lock.read_bytes())

    def test_manual_upgrade_requires_the_retained_version_in_the_verified_catalog(self):
        with self._upgrade_fixture() as env:
            self._catalog()  # Remove the currently published 1.0.1 from the source index.
            policy = env.files["PUBLISH_POLICY_PATH"].read_bytes()
            self.assertNotEqual(0, releasectl.main([*env.argv, "--apply"]))
            self.assertEqual(policy, env.files["PUBLISH_POLICY_PATH"].read_bytes())
            self.assertEqual(self.firmware, env.old_raw.read_bytes())
            self.assertFalse(env.target.exists())
            self.assertEqual(env.lock, self.legacy_lock.read_bytes())

    def test_changed_source_build_cannot_pass_factory_acceptance(self):
        for change, marker in (
            ({"sourceUnchanged": False}, "sourceUnchanged"),
            ({"git": {"dirty": True, "commit": "a1" * 20}}, "git.dirty"),
            ({"git": {"dirty": False, "commit": "a1"}}, "git.commit"),
        ):
            with self.subTest(marker=marker):
                build_sha = self._json("build-info.json", {**self.build, **change})
                self._json("factory-acceptance.json", {**self.acceptance, "buildInfoSha256": build_sha})
                result = self._sync(apply=True)
                self.assertEqual(1, result[0], result[1])
                self.assertIn(marker, result[1])
                self._old_release_is_untouched()


class OfflineRootMigrationTests(unittest.TestCase):
    def _env(self, root: Path) -> dict:
        offline = root / "dist" / "offline-apps"
        history = offline / "history"
        archive = root / "dist" / "archive"
        model_dir = offline / "release" / "L_CT4IT02_1698W"
        (model_dir / "catalog").mkdir(parents=True)
        (model_dir / "lsdk-offline.zip").write_bytes(b"current-release")
        (model_dir / "catalog" / "index.json").write_text('{"apps":[]}\n', encoding="utf-8")
        history.mkdir(parents=True)
        (offline / "README.txt").write_text("release pointer\n", encoding="utf-8")
        (offline / "catalog.pre-meta-old").mkdir()
        (offline / "catalog.pre-meta-old" / "old.txt").write_text("old catalog", encoding="utf-8")
        (offline / "lsdk-offline.pre-meta-old.zip").write_bytes(b"old zip")
        (offline / "catalog-index.pre-old.json").write_text("{}\n", encoding="utf-8")
        (offline / "factory-default-20260101").mkdir()
        (offline / "factory-default-20260101" / "fw.binpkg").write_bytes(b"factory")
        return {
            "offline": offline,
            "history": history,
            "archive": archive,
            "model_dir": model_dir,
        }

    def test_offline_root_migration_preview_confirm_and_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self._env(Path(tmp))
            patches = mock.patch.multiple(
                releasectl,
                DIST_DIR=env["offline"],
                HISTORY_DIR=env["history"],
                ARCHIVE_DIR=env["archive"],
                RELEASE_MODEL_DIR=env["model_dir"],
            )
            patches.start()
            try:
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    self.assertEqual(0, releasectl.command_migrate_offline_root(
                        SimpleNamespace(apply=False, confirm=False, dry_run=False)))
                self.assertIn("migrate-offline-root", stdout.getvalue())
                self.assertTrue((env["offline"] / "catalog.pre-meta-old").is_dir())
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(2, releasectl.command_migrate_offline_root(
                        SimpleNamespace(apply=True, confirm=False, dry_run=False)))
                self.assertTrue((env["offline"] / "catalog.pre-meta-old").is_dir())

                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.command_migrate_offline_root(
                        SimpleNamespace(apply=True, confirm=True, dry_run=False)))
                self.assertEqual({"README.txt", "release", "history"},
                                 {p.name for p in env["offline"].iterdir()})
                self.assertTrue((env["history"] / "catalog-backups" / "catalog.pre-meta-old").is_dir())
                self.assertTrue((env["history"] / "bundle-backups" / "lsdk-offline.pre-meta-old.zip").is_file())
                self.assertTrue((env["history"] / "index-backups" / "catalog-index.pre-old.json").is_file())
                self.assertTrue((env["archive"] / "factory-default-20260101" / "fw.binpkg").is_file())
                self.assertEqual(b"current-release",
                                 (env["model_dir"] / "lsdk-offline.zip").read_bytes())
                self.assertEqual("release pointer\n", (env["offline"] / "README.txt").read_text(encoding="utf-8"))
                self.assertEqual([], releasectl.offline_root_migration_plan()[1])
            finally:
                patches.stop()

    def test_unknown_or_target_conflict_blocks_without_moving(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self._env(Path(tmp))
            unknown = env["offline"] / "mystery.bin"
            unknown.write_bytes(b"user data")
            patches = mock.patch.multiple(
                releasectl,
                DIST_DIR=env["offline"],
                HISTORY_DIR=env["history"],
                ARCHIVE_DIR=env["archive"],
                RELEASE_MODEL_DIR=env["model_dir"],
            )
            patches.start()
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, releasectl.command_migrate_offline_root(
                        SimpleNamespace(apply=True, confirm=True, dry_run=False)))
                self.assertTrue((env["offline"] / "catalog.pre-meta-old").is_dir())
                self.assertTrue(unknown.is_file())
                unknown.unlink()

                conflict = env["history"] / "catalog-backups" / "catalog.pre-meta-old"
                conflict.mkdir(parents=True)
                (conflict / "existing.txt").write_text("keep", encoding="utf-8")
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(1, releasectl.command_migrate_offline_root(
                        SimpleNamespace(apply=True, confirm=True, dry_run=False)))
                self.assertTrue((env["offline"] / "catalog.pre-meta-old").is_dir())
                self.assertEqual("keep", (conflict / "existing.txt").read_text(encoding="utf-8"))
                self.assertTrue((env["offline"] / "factory-default-20260101").is_dir())
            finally:
                patches.stop()

    def test_gc_reads_migrated_history_and_never_current_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "offline-apps"
            history = root / "history"
            (root / "release" / "L_CT4IT02_1698W" / "catalog").mkdir(parents=True)
            (root / "release" / "L_CT4IT02_1698W" / "lsdk-offline.zip").write_bytes(b"current")
            for folder, names, is_dir in (
                ("catalog-backups", ("catalog.pre-meta-1", "catalog.pre-meta-2"), True),
                ("bundle-backups", ("lsdk-offline.pre-meta-1.zip", "lsdk-offline.pre-meta-2.zip"), False),
                ("index-backups", ("catalog-index.pre-1.json", "catalog-index.pre-2.json"), False),
            ):
                base = history / folder
                base.mkdir(parents=True)
                for name in names:
                    if is_dir:
                        (base / name).mkdir()
                        (base / name / "x").write_bytes(b"x")
                    else:
                        (base / name).write_bytes(b"x")
            patches = mock.patch.multiple(
                releasectl,
                DIST_DIR=root,
                HISTORY_DIR=history,
                RELEASE_MODEL="L_CT4IT02_1698W",
            )
            patches.start()
            try:
                candidates = releasectl.gc_candidates(root, keep_last=1)
                names = {item["path"].name for item in candidates}
                self.assertEqual({
                    "catalog.pre-meta-1",
                    "lsdk-offline.pre-meta-1.zip",
                    "catalog-index.pre-1.json",
                }, names)
                self.assertNotIn("L_CT4IT02_1698W", names)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(0, releasectl.command_gc(
                        SimpleNamespace(apply=True, confirm=True, keep_last=1, dry_run=False)))
                self.assertFalse((history / "catalog-backups" / "catalog.pre-meta-1").exists())
                self.assertTrue((history / "catalog-backups" / "catalog.pre-meta-2").is_dir())
                self.assertTrue((root / "release" / "L_CT4IT02_1698W" / "lsdk-offline.zip").is_file())
            finally:
                patches.stop()


class ReleaseMaintenanceTests(unittest.TestCase):
    @staticmethod
    def _release_tree(root: Path) -> tuple[Path, Path, dict]:
        release = root / "release"
        catalog = release / "catalog"
        package = catalog / "apps" / "factory.demo_v02" / "1.0.0.lsdkapp"
        package.parent.mkdir(parents=True)
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("app.json", json.dumps({
                "id": "factory.demo_v02",
                "version": "1.0.0",
                "modem": ["NT26F8D0"],
                "modemPkg": ["F8D_A"],
            }))
        package_bytes = package.read_bytes()
        package_sha = hashlib.sha256(package_bytes).hexdigest()
        index = {
            "schema": "lsdk-catalog/1",
            "generatedAt": "2026-12-30T09:00:00+08:00",
            "apps": [{
                "id": "factory.demo_v02",
                "name": "出厂演示固件 V02",
                "latest": "1.0.0",
                "versions": [{
                    "version": "1.0.0",
                    "url": "apps/factory.demo_v02/1.0.0.lsdkapp",
                    "sha256": package_sha,
                    "bytes": len(package_bytes),
                    "board": ["L_CT4IT02_1698W"],
                    "verification": {"verdict": "pass", "firmwareSha256": "f" * 64},
                }],
            }],
        }
        (catalog / "index.json").write_text(
            json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        bundle = release / "lsdk-offline.zip"
        bundle.write_bytes(b"bundle")
        lock = {
            "schema": "lsdk-publish-lock/1",
            "board": "L_CT4IT02_1698W",
            "policyRevision": 7,
            "generatedAt": "2026-12-30T09:00:00+08:00",
            "published": [{
                "id": "factory.demo_v02",
                "version": "1.0.0",
                "lsdkappSha256": package_sha,
                "lsdkappBytes": len(package_bytes),
            }],
            "catalogSha256": hashlib.sha256((catalog / "index.json").read_bytes()).hexdigest(),
            "bundle": {
                "file": "lsdk-offline.zip",
                "sha256": hashlib.sha256(b"bundle").hexdigest(),
                "bytes": len(b"bundle"),
            },
            "sourceCatalog": {"indexSha256": "c" * 64},
        }
        policy = {
            "schema": "lsdk-publish-policy/1",
            "board": "L_CT4IT02_1698W",
            "revision": 7,
            "entries": {"factory.demo_v02": {"state": "published"}},
        }
        releasectl.write_release_metadata(release, policy, lock)
        lock_path = root / "publish-lock.json"
        releasectl.write_json(lock_path, lock)
        return release, lock_path, lock

    def test_release_tree_checks_checksums_manifest_lock_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, lock_path, _lock = self._release_tree(Path(tmp))
            self.assertEqual([], releasectl.release_tree_errors(release, lock_path))
            package = release / "catalog" / "apps" / "factory.demo_v02" / "1.0.0.lsdkapp"
            package.write_bytes(b"TAMPER!")
            errors = releasectl.release_tree_errors(release, lock_path)
            self.assertTrue(any("SHA256SUMS 哈希不一致" in error for error in errors), errors)
            self.assertTrue(any("包哈希与 release-manifest 不一致" in error for error in errors), errors)

    def test_old_release_without_verification_snapshot_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, lock_path, _lock = self._release_tree(Path(tmp))
            index_path = release / "catalog" / "index.json"
            index = json.loads(index_path.read_text(encoding="utf-8"))
            index["apps"][0]["versions"][0].pop("verification")
            index_path.write_text(
                json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            errors = releasectl.release_tree_errors(release, lock_path)
            self.assertTrue(any("release catalog 缺少 pass 验证快照" in error for error in errors), errors)

    def test_published_same_version_cannot_change_bytes(self):
        verified = {"app.alpha": {"versions": [{
            "version": "1.0.0", "sha256": "b" * 64,
        }]}}
        planned = [{"id": "app.alpha", "version": "1.0.0"}]
        lock = {"published": [{
            "id": "app.alpha", "version": "1.0.0", "lsdkappSha256": "a" * 64,
        }]}
        errors = releasectl.release_version_errors(planned, verified, lock)
        self.assertEqual(1, len(errors))
        self.assertIn("已发布版本内容哈希变化", errors[0])
        self.assertIn("请提升版本号", errors[0])
        lock["published"][0]["lsdkappSha256"] = "b" * 64
        self.assertEqual([], releasectl.release_version_errors(planned, verified, lock))
        self.assertEqual([], releasectl.release_version_errors(planned, verified, None))

    def test_release_status_json_reports_source_release_and_blockers(self):
        with tempfile.TemporaryDirectory() as tmp:
            release, lock_path, lock = self._release_tree(Path(tmp))
            matrix = {"board": "L_CT4IT02_1698W", "artifacts": []}
            meta = {"manualIds": []}
            policy = {
                "schema": "lsdk-publish-policy/1",
                "board": "L_CT4IT02_1698W",
                "revision": 7,
                "entries": {"factory.demo_v02": {"state": "published"}},
                "yanked": {},
            }
            verified_apps = {"factory.demo_v02": {
                "latest": "1.0.0", "versions": [{"version": "1.0.0"}],
            }}
            patches = mock.patch.multiple(
                releasectl,
                RELEASE_MODEL="L_CT4IT02_1698W",
                RELEASE_MODEL_DIR=release,
                CATALOG_DIR=release / "catalog",
                BUNDLE_PATH=release / "lsdk-offline.zip",
                RELEASE_MANIFEST_PATH=release / "release-manifest.json",
                PUBLISH_LOCK_PATH=lock_path,
                VERIFIED_CATALOG_DIR=Path(tmp) / "dist" / "catalog",
            )
            patches.start()
            try:
                with mock.patch.object(releasectl, "load_matrix", return_value=matrix), \
                     mock.patch.object(releasectl, "load_meta_policy", return_value=meta), \
                     mock.patch.object(releasectl, "load_publish_policy", return_value=policy), \
                     mock.patch.object(releasectl, "validate_policy", return_value=[]), \
                     mock.patch.object(releasectl, "sync_drift", return_value=([], [], 1, 1, True)), \
                     mock.patch.object(releasectl, "catalog_state",
                                       return_value=({"apps": [{"id": "factory.demo_v02"}]}, verified_apps)), \
                     mock.patch.object(releasectl, "load_publish_lock", return_value=lock):
                    snapshot = releasectl.release_status_snapshot()
                    self.assertTrue(snapshot["ok"], snapshot)
                    self.assertEqual(1, snapshot["published"]["count"])
                    self.assertEqual(1, snapshot["verifiedCatalog"]["apps"])
                    self.assertEqual(1, snapshot["release"]["catalogApps"])
                    self.assertEqual("ok", snapshot["status"])

                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        rc = releasectl.command_release_status(SimpleNamespace(json=True))
                    self.assertEqual(0, rc)
                    printed = json.loads(output.getvalue())
                    self.assertEqual("lsdk-release-status/1", printed["schema"])
                    self.assertEqual(1, printed["release"]["manifest"]["publishedCount"])
            finally:
                patches.stop()

    def test_release_parser_accepts_status_and_verify_json(self):
        parser = releasectl.build_parser()
        status = parser.parse_args(["release", "status", "--json"])
        verify = parser.parse_args(["release", "verify", "--json"])
        self.assertTrue(status.json)
        self.assertTrue(verify.json)
        self.assertEqual(releasectl.command_release_status, status.func)
        self.assertEqual(releasectl.command_release_verify, verify.func)


class HardwareReleaseGateTests(unittest.TestCase):
    def test_build_plan_uses_v02_and_blocks_v01(self):
        matrix, _meta, policy = fixture()
        with mock.patch.object(releasectl, "load_matrix", return_value=matrix), \
                mock.patch.object(releasectl, "load_publish_policy", return_value=policy):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(0, releasectl.command_build_plan(SimpleNamespace()))
            text = out.getvalue()
            self.assertIn("MODEM=NT26F8D0", text)
            self.assertIn("MODEMPKG=F8D_A", text)
            self.assertIn("LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1", text)
            self.assertNotIn("NT26F9D0", text)
            self.assertNotIn("F9D_A", text)

            matrix["artifacts"][0]["hwVariant"] = "V01"
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(1, releasectl.command_build_plan(SimpleNamespace()))
            self.assertIn("BLOCK: app.alpha", err.getvalue())
            self.assertIn("NT26F9D0", err.getvalue())

    def test_catalog_hardware_gate_inspects_actual_lsdkapp(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = Path(tmp)
            package = catalog / "apps" / "app.alpha" / "1.0.0.lsdkapp"
            package.parent.mkdir(parents=True)
            index = {
                "schema": "lsdk-catalog/1",
                "apps": [{
                    "id": "app.alpha", "latest": "1.0.0",
                    "versions": [{
                        "version": "1.0.0",
                        "url": "apps/app.alpha/1.0.0.lsdkapp",
                    }],
                }],
            }
            (catalog / "index.json").write_text(json.dumps(index), encoding="utf-8")

            def write_package(modem, modem_pkg):
                with zipfile.ZipFile(package, "w") as archive:
                    archive.writestr("app.json", json.dumps({
                        "id": "app.alpha", "version": "1.0.0",
                        "modem": [modem], "modemPkg": [modem_pkg],
                    }))

            write_package("NT26F8D0", "F8D_A")
            self.assertEqual([], releasectl.catalog_hardware_errors(catalog))
            write_package("NT26F9D0", "F9D_A")
            errors = releasectl.catalog_hardware_errors(catalog)
            self.assertTrue(any("NT26F9D0" in error for error in errors), errors)
            self.assertTrue(any("F9D_A" in error for error in errors), errors)

    def test_manifest_without_modem_is_rejected(self):
        errors = releasectl._hardware_package_errors("app.alpha", "1.0.0", {})
        self.assertTrue(any("对外发布要求 modem=NT26F8D0" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main(verbosity=2)
