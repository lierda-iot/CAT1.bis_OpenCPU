#!/usr/bin/env python3
"""Human and CI entry for the L_CT4IT02_1698W offline app publication set.

The publish policy is the single source of truth for which active app-center IDs
are allowed into dist/offline-apps.  A normal workflow is:

    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py list
    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py hold app.quiz --reason "..."
    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py sync --dry-run
    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py sync --apply
    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py release status --json
    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py release verify

Offline directory layout is consolidated under dist/offline-apps/release/<model>/.
Legacy backups and factory archives can be inspected/moved (never deleted) with:

    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py migrate-offline-root --dry-run
    python examples/L_CT4IT02_1698W/tools/pack/releasectl.py migrate-offline-root --apply --confirm

Mutating commands preview by default and only write policy with --apply.
`sync --apply` derives the release catalog from the receipt-verified
<SDK>/dist/catalog (never raw binpkgs), invokes offline-bundle, and records
tools/pack/publish-lock.json.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import webbrowser
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import hardware_policy as hardware
import factory_acceptance

PACK_DIR = Path(__file__).resolve().parent
PROJECT_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = PROJECT_DIR.parents[1]
MATRIX_PATH = PACK_DIR / "matrix.json"
META_POLICY_PATH = PACK_DIR / "app-center-meta" / "policy.json"
PUBLISH_POLICY_PATH = PACK_DIR / "publish-policy.json"
PUBLISH_LOCK_PATH = PACK_DIR / "publish-lock.json"
MANUAL_ASSETS_PATH = PACK_DIR / "manual-assets.json"
PACKAGES_DIR = PROJECT_DIR / "artifacts" / "packages"
MANUAL_DOCS_DIR = PROJECT_DIR / "docs" / "store"
DIST_DIR = REPO_ROOT / "dist" / "offline-apps"
ARCHIVE_DIR = REPO_ROOT / "dist" / "archive"
VERIFIED_CATALOG_DIR = REPO_ROOT / "dist" / "catalog"
RELEASE_DIR = DIST_DIR / "release"
HISTORY_DIR = DIST_DIR / "history"
try:
    _matrix_for_release = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    RELEASE_MODEL = str(_matrix_for_release.get("board") or "L_CT4IT02_1698W")
except (OSError, ValueError):
    RELEASE_MODEL = "L_CT4IT02_1698W"
if not re.fullmatch(r"[A-Za-z0-9_.-]+", RELEASE_MODEL):
    RELEASE_MODEL = "L_CT4IT02_1698W"
RELEASE_MODEL_DIR = RELEASE_DIR / RELEASE_MODEL
CATALOG_DIR = RELEASE_MODEL_DIR / "catalog"
BUNDLE_PATH = RELEASE_MODEL_DIR / "lsdk-offline.zip"
RELEASE_MANIFEST_PATH = RELEASE_MODEL_DIR / "release-manifest.json"
RELEASE_SHA_PATH = RELEASE_MODEL_DIR / "SHA256SUMS"
RELEASE_README_PATH = RELEASE_MODEL_DIR / "README.txt"
MODEL_HISTORY_DIR = HISTORY_DIR / RELEASE_MODEL

SCHEMA = "lsdk-publish-policy/1"
PROPOSAL_SCHEMA = "lsdk-release-proposal/1"
MANUAL_ASSETS_SCHEMA = "lsdk-manual-assets/1"
STATES = ("published", "held", "retired")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
MANUAL_ID_RE = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9][a-z0-9_-]*)+$")
MANUAL_CATEGORIES = (
    "显示与 UI", "音频", "传感器与输入", "电池与电源", "存储与升级",
    "网络与定位", "游戏与演示", "应用", "其它",
)


class ProposalError(Exception):
    """A release-proposal validation failure with a user-facing HTTP status."""
    def __init__(self, messages: list[str] | str, status: int = 400,
                 code: str = "INVALID_PROPOSAL") -> None:
        if isinstance(messages, str):
            messages = [messages]
        self.messages = list(messages)
        self.status = int(status)
        self.code = code
        super().__init__("; ".join(self.messages))


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".manual.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load_matrix() -> dict:
    return read_json(MATRIX_PATH)


def load_meta_policy() -> dict:
    return read_json(META_POLICY_PATH)


def load_publish_policy() -> dict:
    return read_json(PUBLISH_POLICY_PATH)


def load_publish_lock() -> dict | None:
    if not PUBLISH_LOCK_PATH.is_file():
        return None
    try:
        return read_json(PUBLISH_LOCK_PATH)
    except (OSError, ValueError):
        return None


def load_manual_assets() -> dict:
    if not MANUAL_ASSETS_PATH.is_file():
        return {"schema": MANUAL_ASSETS_SCHEMA, "apps": [], "extras": []}
    data = read_json(MANUAL_ASSETS_PATH)
    if not isinstance(data, dict) or data.get("schema") != MANUAL_ASSETS_SCHEMA:
        raise ValueError("manual-assets.json schema 必须是 %s" % MANUAL_ASSETS_SCHEMA)
    if not isinstance(data.get("apps", []), list):
        raise ValueError("manual-assets.json apps 必须是数组")
    if not isinstance(data.get("extras", []), list):
        raise ValueError("manual-assets.json extras 必须是数组")
    return data


def _manual_package_name(identifier: str, version: str) -> str:
    return "%s_%s.binpkg" % (identifier.replace(".", "_").replace("-", "_"), version)


EXTERNAL_VARIANT = hardware.DEFAULT


def _string_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [str(item) for item in value if isinstance(item, str) and item]
    return []


def _hardware_package_errors(identifier: str, version: str, manifest: dict) -> list[str]:
    """A published package must declare only the external V02 modem baseline."""
    errors: list[str] = []
    modems = _string_values(manifest.get("modem"))
    modem_pkgs = _string_values(manifest.get("modemPkg"))
    if modems != [EXTERNAL_VARIANT.modem]:
        errors.append("%s@%s: 对外发布要求 modem=%s，包内为 %s"
                      % (identifier, version, EXTERNAL_VARIANT.modem, modems or "空"))
    if modem_pkgs and modem_pkgs != [EXTERNAL_VARIANT.modem_pkg]:
        errors.append("%s@%s: 对外发布要求 modemPkg=%s，包内为 %s"
                      % (identifier, version, EXTERNAL_VARIANT.modem_pkg, modem_pkgs))
    return errors


def catalog_hardware_errors(catalog_dir: Path) -> list[str]:
    """Inspect actual .lsdkapp manifests in a catalog, not just outer metadata."""
    index_path = catalog_dir / "index.json"
    if not index_path.is_file():
        return ["已验证/发布目录缺少 index.json：%s" % index_path]
    try:
        index = read_json(index_path)
    except (OSError, ValueError) as exc:
        return ["catalog/index.json 不可解析：%s" % exc]
    errors: list[str] = []
    if not isinstance(index, dict) or not isinstance(index.get("apps"), list):
        return ["catalog/index.json 缺少 apps 数组"]
    for app in index["apps"]:
        if not isinstance(app, dict):
            continue
        identifier = str(app.get("id") or "")
        versions = app.get("versions") if isinstance(app.get("versions"), list) else []
        version = next((item for item in versions
                        if isinstance(item, dict)
                        and str(item.get("version")) == str(app.get("latest"))), None)
        if version is None:
            continue
        version_text = str(version.get("version") or "")
        package = catalog_dir / str(version.get("url") or "").lstrip("/")
        if not package.is_file():
            continue
        try:
            with zipfile.ZipFile(package) as archive:
                manifest = json.loads(archive.read("app.json").decode("utf-8"))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            errors.append("%s@%s: 无法读取包内 app.json（%s）" % (
                identifier, version_text, exc))
            continue
        if isinstance(manifest, dict):
            errors.extend(_hardware_package_errors(identifier, version_text, manifest))
        else:
            errors.append("%s@%s: 包内 app.json 不是对象" % (identifier, version_text))
    return errors


def _manual_doc_errors(identifier: str, text: str) -> list[str]:
    errors: list[str] = []
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ["缺少 docs front-matter"]
    try:
        closing = lines.index("---", 1)
    except ValueError:
        return ["docs front-matter 没有结束 ---"]
    fields: dict[str, str] = {}
    for line in lines[1:closing]:
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip()
    for key in ("id", "name", "summary", "category"):
        if not fields.get(key):
            errors.append("docs 缺少必填字段 %s" % key)
    if fields.get("id") and fields["id"] != identifier:
        errors.append("docs id=%s 与登记 ID=%s 不一致" % (fields["id"], identifier))
    if fields.get("category") and fields["category"] not in MANUAL_CATEGORIES:
        errors.append("docs category 不在允许列表：%s" % fields["category"])
    for heading in ("玩法", "预期", "依赖", "适合"):
        marker = "## " + heading
        indices = [index for index, line in enumerate(lines) if line.strip() == marker]
        if not indices:
            errors.append("docs 缺少小节 %s" % marker)
            continue
        start = indices[0] + 1
        end = next(
            (index for index in range(start, len(lines)) if lines[index].startswith("## ")),
            len(lines))
        if not any(line.strip() for line in lines[start:end]):
            errors.append("docs 小节为空：%s" % marker)
    return errors


def active_ids(matrix: dict, meta_policy: dict) -> list[str]:
    ids = [str(row.get("id", "")) for row in matrix.get("artifacts", [])]
    ids += [str(value) for value in meta_policy.get("manualIds", [])]
    return ids


def _version_key(value: str) -> tuple[int, int, int]:
    try:
        return tuple(int(part) for part in value.split("."))  # type: ignore[return-value]
    except (ValueError, AttributeError):
        return (0, 0, 0)


def validate_policy(policy: dict, matrix: dict, meta_policy: dict) -> list[str]:
    """Pure validation shared by --check and the unit tests."""
    errors: list[str] = []
    if not isinstance(policy, dict):
        return ["发布策略不是 JSON 对象"]
    if policy.get("schema") != SCHEMA:
        errors.append("schema 必须是 %s" % SCHEMA)
    if policy.get("board") != matrix.get("board"):
        errors.append("board %r != matrix.board %r" % (policy.get("board"), matrix.get("board")))
    revision = policy.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        errors.append("revision 必须是正整数")
    if policy.get("defaultState") not in (None, "held"):
        errors.append("defaultState 必须是 held（新 ID 默认不可发布）")

    ids = active_ids(matrix, meta_policy)
    active = set(ids)
    duplicates = sorted({identifier for identifier in ids if ids.count(identifier) > 1})
    if duplicates:
        errors.append("活动 ID 重复：%s" % ", ".join(duplicates))
    entries = policy.get("entries")
    if not isinstance(entries, dict):
        errors.append("entries 必须是对象")
        return errors
    for identifier in sorted(active - set(entries)):
        errors.append("活动 ID 未分类：%s" % identifier)
    for identifier in sorted(set(entries) - active):
        errors.append("entries 含未知 ID：%s" % identifier)
    for identifier, entry in sorted(entries.items()):
        if not isinstance(entry, dict):
            errors.append("%s: entry 必须是对象" % identifier)
            continue
        state = entry.get("state")
        if state not in STATES:
            errors.append("%s: state 必须是 %s" % (identifier, "/".join(STATES)))
            continue
        version = entry.get("version")
        if version is not None and (not isinstance(version, str) or not VERSION_RE.match(version)):
            errors.append("%s: version 必须是 x.y.z" % identifier)
        if state in ("held", "retired"):
            reason = entry.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                errors.append("%s: %s 必须有非空 reason" % (identifier, state))
        if state == "published":
            row = matrix_rows(matrix).get(identifier)
            if row is not None:
                try:
                    variant = hardware.variant_for_row(row)
                except ValueError as exc:
                    errors.append("%s: %s" % (identifier, exc))
                else:
                    if not variant.external_release:
                        errors.append(
                            "%s: published 只能使用对外变体 %s/%s/%s，矩阵行选择了 %s/%s/%s"
                            % (identifier, EXTERNAL_VARIANT.label,
                               EXTERNAL_VARIANT.modem, EXTERNAL_VARIANT.modem_pkg,
                               variant.label, variant.modem, variant.modem_pkg))
    yanked = policy.get("yanked", {})
    if not isinstance(yanked, dict):
        errors.append("yanked 必须是对象")
    else:
        for identifier, versions in sorted(yanked.items()):
            if identifier not in active:
                errors.append("yanked 含未知 ID：%s" % identifier)
                continue
            if not isinstance(versions, dict):
                errors.append("yanked.%s 必须是对象" % identifier)
                continue
            for version, detail in sorted(versions.items()):
                if not VERSION_RE.match(str(version)):
                    errors.append("yanked.%s.%s: version 必须是 x.y.z" % (identifier, version))
                if not isinstance(detail, dict) or not str(detail.get("reason", "")).strip():
                    errors.append("yanked.%s.%s: 必须有非空 reason" % (identifier, version))
    return errors


def published_ids(policy: dict) -> list[str]:
    return sorted(
        identifier for identifier, entry in policy.get("entries", {}).items()
        if isinstance(entry, dict) and entry.get("state") == "published"
    )


def matrix_rows(matrix: dict) -> dict[str, dict]:
    return {str(row.get("id")): row for row in matrix.get("artifacts", [])}


def manual_versions(identifier: str, packages_dir: Path | None = None) -> list[str]:
    if packages_dir is None:
        packages_dir = PACKAGES_DIR
    prefix = identifier.replace(".", "_").replace("-", "_") + "_"
    pattern = re.compile(r"^" + re.escape(prefix) + r"(\d+\.\d+\.\d+)\.binpkg$", re.I)
    if not packages_dir.is_dir():
        return []
    versions = []
    for path in packages_dir.iterdir():
        match = pattern.match(path.name)
        if match:
            versions.append(match.group(1))
    return sorted(set(versions), key=_version_key)


def package_path(identifier: str, version: str, matrix: dict,
                 packages_dir: Path | None = None) -> Path:
    if packages_dir is None:
        packages_dir = PACKAGES_DIR
    row = matrix_rows(matrix).get(identifier)
    if row:
        name = "%s_%s_%s.binpkg" % (row.get("kind"), row.get("name"), version)
    else:
        name = "%s_%s.binpkg" % (identifier.replace(".", "_").replace("-", "_"), version)
    return packages_dir / name


def resolve_published(policy: dict, matrix: dict,
                      packages_dir: Path | None = None) -> tuple[list[dict], list[str]]:
    if packages_dir is None:
        packages_dir = PACKAGES_DIR
    """Resolve the concrete id/version/path rows that should enter the catalog."""
    errors: list[str] = []
    rows: list[dict] = []
    by_id = matrix_rows(matrix)
    yanked = policy.get("yanked", {}) or {}
    for identifier in published_ids(policy):
        entry = policy["entries"][identifier]
        version = entry.get("version")
        if not version:
            row = by_id.get(identifier)
            if row:
                version = str(row.get("version"))
            else:
                versions = manual_versions(identifier, packages_dir)
                version = versions[-1] if versions else ""
        if not version:
            errors.append("%s: 找不到可用版本（矩阵无行且 artifacts/packages 无包）" % identifier)
            continue
        if version in (yanked.get(identifier) or {}):
            errors.append("%s@%s 已 yanked：%s" % (
                identifier, version, yanked[identifier][version].get("reason", "")))
        path = package_path(identifier, version, matrix, packages_dir)
        if not path.is_file():
            errors.append("%s@%s: 缺少包 %s" % (identifier, version, path.name))
        rows.append({"id": identifier, "version": version, "path": str(path)})
    return rows, errors


def resolve_published_from_catalog(policy: dict, matrix: dict,
                                   verified_apps: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """Resolve published id/version targets using the verified catalog as the version fallback."""
    errors: list[str] = []
    rows: list[dict] = []
    by_id = matrix_rows(matrix)
    yanked = policy.get("yanked", {}) or {}
    for identifier in published_ids(policy):
        entry = policy["entries"][identifier]
        version = entry.get("version")
        if not version:
            row = by_id.get(identifier)
            if row:
                version = str(row.get("version") or "")
        if not version:
            catalog_app = verified_apps.get(identifier)
            if catalog_app:
                version = str(catalog_app.get("latest") or "")
        if not version:
            errors.append("%s: 找不到可用版本（矩阵无行且已验证目录无应用）" % identifier)
            continue
        if version in (yanked.get(identifier) or {}):
            errors.append("%s@%s 已 yanked：%s" % (
                identifier, version, yanked[identifier][version].get("reason", "")))
        rows.append({"id": identifier, "version": version})
    return rows, errors


def verified_catalog_errors(planned: list[dict], verified_apps: dict[str, dict]) -> list[str]:
    """Every policy-published target must exist in the managed catalog with a passing receipt snapshot."""
    errors: list[str] = []
    for row in planned:
        identifier = str(row["id"])
        version = str(row["version"])
        app = verified_apps.get(identifier)
        if not app:
            errors.append("%s@%s: 已验证目录缺少该应用（先让 SDK 验证并同步）" % (identifier, version))
            continue
        item = next(
            (entry for entry in app.get("versions", []) if entry.get("version") == version),
            None,
        )
        if item is None:
            errors.append("%s@%s: 已验证目录缺少该版本（先同步/验证 SDK 应用）" % (identifier, version))
            continue
        if (item.get("verification") or {}).get("verdict") != "pass":
            errors.append("%s@%s: 验证目录条目没有 pass 回执快照" % (identifier, version))
    return errors


def release_version_errors(planned: list[dict], verified_apps: dict[str, dict],
                           lock: dict | None) -> list[str]:
    """Refuse silent byte changes for an already published id@version."""
    if not isinstance(lock, dict):
        return []
    existing = {
        (str(item.get("id")), str(item.get("version"))): item
        for item in lock.get("published", [])
        if isinstance(item, dict)
    }
    errors: list[str] = []
    for row in planned:
        identifier = str(row["id"])
        version = str(row["version"])
        prior = existing.get((identifier, version))
        if prior is None:
            continue
        app = verified_apps.get(identifier) or {}
        item = next(
            (entry for entry in app.get("versions", [])
             if str(entry.get("version")) == version),
            None,
        )
        source_sha = str((item or {}).get("sha256") or "")
        prior_sha = str(prior.get("lsdkappSha256") or "")
        if source_sha and prior_sha and source_sha != prior_sha:
            errors.append(
                "%s@%s: 已发布版本内容哈希变化（%s -> %s）；请提升版本号，不能静默替换"
                % (identifier, version, prior_sha[:12], source_sha[:12])
            )
    return errors


def _catalog_member(root: Path, relative: str) -> Path:
    text = str(relative or "")
    if not text or text.startswith("/") or "\\" in text:
        raise ValueError("非法的目录内相对路径：%r" % relative)
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("非法的目录内相对路径：%r" % relative)
    candidate = (root / relative).resolve()
    resolved_root = root.resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError("路径越出目录：%r" % relative) from exc
    return candidate


def _factory_target(planned: list[dict], apps: dict[str, dict]) -> tuple[str, dict] | None:
    for row in planned:
        if row["id"] == factory_acceptance.APP_ID:
            version = row["version"]
            entry = next((value for value in apps.get(row["id"], {}).get("versions", [])
                          if value.get("version") == version), None)
            if entry is None:
                raise ValueError(f"app.factory@{version} is missing from the verified catalog")
            return version, entry
    return None


def _factory_sync_check(
    catalog_dir: Path, planned: list[dict], apps: dict[str, dict],
    *, bundle: Path | None = None, expected_sha: str | None = None,
) -> tuple[str | None, list[str]]:
    try:
        target = _factory_target(planned, apps)
        if target is None:
            return None, []
        version, entry = target
        member = entry.get("url")
        if not isinstance(member, str) or not member.endswith(".lsdkapp"):
            raise ValueError("factory catalog must name a .lsdkapp file")
        path = _catalog_member(catalog_dir, member)
        sha = factory_acceptance.validate_package(path, version, entry, REPO_ROOT)
        if expected_sha is not None and sha != expected_sha:
            raise ValueError("factory catalog changed during sync; run a fresh preview")
        if bundle is not None:
            factory_acceptance.validate_bundle(bundle, member, sha)
        return sha, []
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        return None, [f"app.factory: {exc}"]


def build_release_catalog_from_verified(
        verified_dir: Path, planned: list[dict], staging_dir: Path
    ) -> tuple[dict | None, list[dict], list[str]]:
    """Derive the release-only catalog from verified <SDK>/dist/catalog.

    Copies only policy-published, receipt-verified versions; never reads raw binpkgs.
    """
    errors: list[str] = []
    index_path = verified_dir / "index.json"
    if not index_path.is_file():
        return None, [], ["已验证目录不存在：%s" % index_path]
    try:
        index = read_json(index_path)
    except (OSError, ValueError) as exc:
        return None, [], ["已验证目录 index.json 不可解析：%s" % exc]
    verified_apps = {str(app.get("id")): app for app in index.get("apps", [])}
    errors.extend(verified_catalog_errors(planned, verified_apps))
    if errors:
        return None, [], errors

    staging_dir.mkdir(parents=True, exist_ok=True)
    selected: list[dict] = []
    for row in planned:
        identifier = str(row["id"])
        version_text = str(row["version"])
        app = verified_apps[identifier]
        version = next(
            entry for entry in app.get("versions", [])
            if entry.get("version") == version_text
        )
        try:
            relative = str(version.get("url", ""))
            source = _catalog_member(verified_dir, relative)
            if not source.is_file():
                raise ValueError("包文件不存在：%s" % relative)
            actual_sha = sha256_file(source)
            expected_sha = str(version.get("sha256", "")).lower()
            if expected_sha and actual_sha != expected_sha:
                raise ValueError("包 SHA256 与已验证索引不一致：%s" % relative)
            target = _catalog_member(staging_dir, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            cover = app.get("cover")
            if isinstance(cover, str) and cover:
                cover_src = _catalog_member(verified_dir, cover)
                if not cover_src.is_file():
                    raise ValueError("缩略图不存在：%s" % cover)
                cover_dst = _catalog_member(staging_dir, cover)
                cover_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cover_src, cover_dst)
        except (OSError, ValueError) as exc:
            errors.append("%s@%s: %s" % (identifier, version_text, exc))
            continue
        cloned = copy.deepcopy(app)
        cloned["versions"] = [copy.deepcopy(version)]
        cloned["latest"] = version_text
        selected.append(cloned)
    if errors:
        return None, [], errors
    release_index = {
        "schema": index.get("schema", "lsdk-catalog/1"),
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "apps": selected,
    }
    write_json(staging_dir / "index.json", release_index)
    return release_index, selected, []


def catalog_state(catalog_dir: Path | None = None) -> tuple[dict, dict[str, dict]] | tuple[None, dict[str, dict]]:
    if catalog_dir is None:
        catalog_dir = CATALOG_DIR
    index_path = catalog_dir / "index.json"
    if not index_path.is_file():
        return None, {}
    try:
        index = read_json(index_path)
    except (OSError, ValueError):
        return None, {}
    apps = {str(app.get("id")): app for app in index.get("apps", [])}
    return index, apps


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _entry_version(identifier: str, entry: dict, matrix: dict) -> str:
    version = entry.get("version")
    if version:
        return str(version)
    row = matrix_rows(matrix).get(identifier)
    if row:
        return str(row.get("version"))
    versions = manual_versions(identifier)
    return versions[-1] if versions else "?"


def _print_policy_change(identifier: str, before: dict, after: dict) -> None:
    if before == after:
        print("= %s: no change" % identifier)
        return
    old = before.get("state", "?")
    new = after.get("state", "?")
    old_ver = before.get("version", "")
    new_ver = after.get("version", "")
    extra = ""
    if after.get("reason"):
        extra = "  reason: %s" % after["reason"]
    print("~ %s: %s%s -> %s%s%s" % (
        identifier, old, ("@" + old_ver) if old_ver else "",
        new, ("@" + new_ver) if new_ver else "", extra))


def _policy_for_output(policy: dict) -> dict:
    return policy


def _policy_errors_except_unclassified(errors: list[str], policy: dict,
                                       matrix: dict, meta: dict) -> list[str]:
    """Allow board classification when only newly active IDs are unclassified."""
    entries = policy.get("entries")
    if not isinstance(entries, dict):
        return list(errors)
    missing = set(active_ids(matrix, meta)) - set(entries)
    if not missing:
        return list(errors)
    ignored = {"活动 ID 未分类：%s" % identifier for identifier in missing}
    return [error for error in errors if error not in ignored]


def prepare_proposal(proposal: Any, matrix: dict, meta: dict, policy: dict,
                     current_sha: str | None = None
                     ) -> tuple[dict, int, list[tuple[str, dict, dict]]]:
    """Validate a proposal and return (new_policy, changed_count, changes)."""
    current_errors = validate_policy(policy, matrix, meta)
    current_errors = _policy_errors_except_unclassified(
        current_errors, policy, matrix, meta)
    if current_errors:
        raise ProposalError(current_errors, status=500, code="POLICY_INVALID")
    if not isinstance(proposal, dict) or proposal.get("schema") != PROPOSAL_SCHEMA:
        raise ProposalError("proposal schema 必须是 " + PROPOSAL_SCHEMA)
    if proposal.get("board") not in (None, matrix.get("board")):
        raise ProposalError("proposal board 与当前工程不一致")
    if proposal.get("baseRevision") != policy.get("revision"):
        raise ProposalError(
            "proposal 已过期：baseRevision=%r 当前 revision=%r；请重新生成 HTML 报告"
            % (proposal.get("baseRevision"), policy.get("revision")),
            status=409, code="STALE_PROPOSAL")
    if current_sha is None:
        current_sha = sha256_file(PUBLISH_POLICY_PATH)
    proposed_sha = str(proposal.get("basePolicySha256", "")).lower()
    if proposed_sha != current_sha.lower():
        raise ProposalError(
            "proposal 已过期：basePolicySha256 与当前 publish-policy.json 不一致；"
            "请重新生成 HTML 报告",
            status=409, code="STALE_PROPOSAL")
    actions = proposal.get("actions")
    if not isinstance(actions, list) or not actions:
        raise ProposalError("proposal.actions 必须是非空数组")
    active = set(active_ids(matrix, meta))
    original_entries = json.loads(json.dumps(policy["entries"]))
    new_policy = json.loads(json.dumps(policy))
    entries = new_policy["entries"]
    seen: set[str] = set()
    action_errors: list[str] = []
    for action in actions:
        if not isinstance(action, dict):
            action_errors.append("action 必须是对象")
            continue
        identifier = str(action.get("id", ""))
        state = action.get("state")
        if identifier not in active:
            action_errors.append("%s: 未知活动 ID" % identifier)
            continue
        if identifier in seen:
            action_errors.append("%s: proposal 重复声明" % identifier)
            continue
        seen.add(identifier)
        if state not in ("published", "held"):
            action_errors.append(
                "%s: proposal 只允许 published/held；yank/retire 仍用 CLI" % identifier)
            continue
        if identifier not in entries:
            entries[identifier] = {
                "state": "held",
                "reason": "未分类活动 ID（默认 held）",
                "since": datetime.now().strftime("%Y-%m-%d"),
            }
        after = json.loads(json.dumps(entries[identifier]))
        version = action.get("version")
        if version is not None and (
                not isinstance(version, str) or not VERSION_RE.match(version)):
            action_errors.append("%s: version 必须是 x.y.z" % identifier)
            continue
        if state == "held":
            reason = str(action.get("reason", "")).strip()
            if not reason:
                action_errors.append("%s: held 必须填写非空 reason" % identifier)
                continue
            after["state"] = "held"
            after["reason"] = reason
            after["since"] = datetime.now().strftime("%Y-%m-%d")
            if version is not None:
                after["version"] = version
        else:
            after["state"] = "published"
            after.pop("reason", None)
            after.pop("since", None)
            if version is not None:
                after["version"] = version
        entries[identifier] = after
    if action_errors:
        raise ProposalError(action_errors)
    new_policy["revision"] = int(policy.get("revision", 0)) + 1
    new_policy["updatedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
    new_errors = validate_policy(new_policy, matrix, meta)
    if new_errors:
        raise ProposalError(new_errors, code="INVALID_POLICY")
    _rows, package_errors = resolve_published(new_policy, matrix)
    if package_errors:
        raise ProposalError(package_errors, status=409, code="PACKAGE_UNAVAILABLE")
    changes: list[tuple[str, dict, dict]] = []
    for identifier in sorted(set(original_entries) | set(entries)):
        before = original_entries.get(identifier, {})
        after = entries.get(identifier, {})
        if before != after:
            changes.append((identifier, before, after))
    return new_policy, len(changes), changes


def command_check(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    errors = validate_policy(policy, matrix, meta)
    if errors:
        print("发布策略 FAIL：")
        for error in errors:
            print("  - " + error)
        print("hint: 编辑 publish-policy.json，或运行 releasectl.py hold/publish")
        return 1
    unpublished = [identifier for identifier, entry in sorted(policy["entries"].items())
                   if entry["state"] != "published"]
    print("发布策略 PASS：%d active，%d published，%d held/retired，revision %s" % (
        len(active_ids(matrix, meta)), len(published_ids(policy)), len(unpublished),
        policy.get("revision")))
    return 0


def command_list(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    policy = load_publish_policy()
    entries = policy.get("entries", {})
    rows = []
    for identifier in active_ids(matrix, load_meta_policy()):
        entry = entries.get(identifier, {})
        state = entry.get("state", "?")
        if args.state and state != args.state:
            continue
        version = _entry_version(identifier, entry, matrix)
        reason = entry.get("reason", "")
        rows.append((identifier, state, version, reason))
    print("%-26s %-10s %-8s %s" % ("id", "state", "version", "reason"))
    for identifier, state, version, reason in sorted(rows):
        print("%-26s %-10s %-8s %s" % (identifier, state, version, reason))
    print("\n%d active; %d displayed" % (len(entries), len(rows)))
    return 0


def docs_ids(project_dir: Path | None = None) -> set[str]:
    """Canonical docs/store/<id>.md stems for the board's docs existence column."""
    if project_dir is None:
        project_dir = PROJECT_DIR
    found: set[str] = set()
    for base in (project_dir / "app" / "src", project_dir / "demo" / "src"):
        for path in base.glob("*/docs/store/*.md"):
            found.add(path.stem)
    manual_store = project_dir / "docs" / "store"
    if manual_store.is_dir():
        for path in manual_store.glob("*.md"):
            found.add(path.stem)
    return found


_BOARD_STATE_ORDER = {"published": 0, "held": 1, "retired": 2}


def board_rows(policy: dict, matrix: dict, meta_policy: dict,
               lock: dict | None, catalog_apps: dict[str, dict] | None,
               packages_dir: Path | None = None,
               docs_present: set[str] | None = None) -> list[dict]:
    """Pure-ish read-only aggregate rows; only filesystem probes, never writes."""
    if packages_dir is None:
        packages_dir = PACKAGES_DIR
    if docs_present is None:
        docs_present = docs_ids()
    rows_by_id = matrix_rows(matrix)
    lock_items = {item.get("id"): item for item in (lock or {}).get("published", [])}
    entries = policy.get("entries", {})
    result: list[dict] = []
    for identifier in active_ids(matrix, meta_policy):
        entry = entries.get(identifier) or {}
        state = entry.get("state", "unclassified")
        row = rows_by_id.get(identifier)
        version = _entry_version(identifier, entry, matrix)
        path = package_path(identifier, version, matrix, packages_dir) if version != "?" else None
        package_ok = bool(path and path.is_file())
        docs_ok = identifier in docs_present
        issues: list[str] = []
        if not package_ok and state == "published":
            issues.append("MISSING_PACKAGE")
        if not docs_ok:
            issues.append("MISSING_DOCS")
        if state == "unclassified":
            issues.append("UNCLASSIFIED")
        yanked = (policy.get("yanked") or {}).get(identifier) or {}
        if version in yanked:
            issues.append("YANKED_VERSION")
        if state == "published":
            if lock is None:
                lock_state = "absent"
                issues.append("LOCK_MISSING")
            elif identifier not in lock_items:
                lock_state = "mismatch"
                issues.append("LOCK_MISMATCH")
            elif str(lock_items[identifier].get("version")) != version:
                lock_state = "mismatch"
                issues.append("LOCK_MISMATCH")
            else:
                lock_state = "match"
        elif identifier in lock_items:
            lock_state = "stale"
            issues.append("LOCK_STALE")
        else:
            lock_state = "-"
        catalog_state_value = "unknown"
        if catalog_apps is not None:
            app = catalog_apps.get(identifier)
            if state == "published":
                if app is None:
                    catalog_state_value = "missing"
                    issues.append("CATALOG_MISSING")
                elif str(app.get("latest", "")) != version:
                    catalog_state_value = "version-mismatch"
                    issues.append("CATALOG_VERSION_MISMATCH")
                else:
                    catalog_state_value = "match"
            elif app is not None:
                catalog_state_value = "unexpected"
                issues.append("CATALOG_UNEXPECTED")
            else:
                catalog_state_value = "-"
        reason = entry.get("reason", "") or ""
        note = reason
        if entry.get("version"):
            note = (note + " [pin]" if note else "[pin]")
        in_release = state == "published" and catalog_state_value == "match"
        result.append({
            "id": identifier,
            "state": state,
            "version": version,
            "kind": row.get("kind") if row else "manual",
            "tier": row.get("release") if row else "manual",
            "package": "present" if package_ok else "missing",
            "docs": "present" if docs_ok else "missing",
            "lock": lock_state,
            "catalog": catalog_state_value,
            "inRelease": in_release,
            "pinned": bool(entry.get("version")),
            "reason": reason,
            "since": entry.get("since", ""),
            "note": note,
            "issues": issues,
        })
    result.sort(key=lambda row: (_BOARD_STATE_ORDER.get(row["state"], 9), row["id"]))
    return result


def _html_escape(value: Any) -> str:
    return html.escape(str(value), quote=True)


def render_board_html(matrix: dict, policy: dict, lock: dict | None,
                      counts: dict, rows: list[dict],
                      generated_at: str | None = None,
                      policy_sha: str = "",
                      server_mode: bool = False,
                      needs_generate: bool = False,
                      policy_complete: bool = True) -> str:
    """Render the offline board, or the same board served on loopback."""
    if generated_at is None:
        generated_at = datetime.now().astimezone().isoformat(timespec="seconds")
    board = _html_escape(matrix.get("board", "L_CT4IT02_1698W"))
    revision = _html_escape(policy.get("revision", "?"))
    policy_sha_html = _html_escape(policy_sha)
    lock_revision = _html_escape((lock or {}).get("policyRevision", "-"))
    if server_mode:
        banner = (
            '<strong>本机 serve 模式 · 仅 127.0.0.1 · 不对外监听</strong> · '
            '改每行 state 下拉框进入草稿；先「保存策略」只写 policy，再'
            '「生成新的离线应用包」执行 sync；「保存并生效」保留为一步快捷方式。'
        )
        server_controls = (
            '\n    <button type="button" id="save-policy" disabled>保存策略</button>'
            '\n    <button type="button" id="generate-bundle" disabled>生成新的离线应用包</button>'
            '\n    <button type="button" id="save-apply" disabled>保存并生效</button>'
            '\n    <button type="button" id="retry-sync" hidden>重试同步</button>'
        )
        if not policy_complete:
            sync_label = '离线包状态：待先完成策略分类（选择所有 unclassified 行并保存策略）。'
            sync_css = 'warn'
        elif needs_generate:
            sync_label = (
                '离线包状态：待生成（policy revision %s / lock revision %s）。'
                % (revision, lock_revision))
            sync_css = 'warn'
        else:
            sync_label = '离线包状态：最新（policy / lock / catalog 一致）。'
            sync_css = 'ok'
        server_status = (
            '\n<div id="sync-status" class="banner %s">%s</div>'
            '\n<div id="server-message" class="banner" role="status" hidden></div>'
            % (sync_css, sync_label)
        )
        csp_connect = "; connect-src 'self'"
    else:
        banner = (
            '<strong>只读视图 + 状态下拉草稿</strong> · 本页不会直接写 policy 或 dist。'
            '改每行 state 下拉框（published/held）进入浏览器内存草稿，再下载 '
            '<code>release-proposal.json</code>，到终端执行 '
            '<code>releasectl.py proposal-apply</code>；只改内存，刷新即清空。'
        )
        server_controls = ""
        server_status = ""
        csp_connect = ""
    cards = [
        ("active", "Active 活动 ID", counts.get("active", 0), ""),
        ("published", "Published 已发布", counts.get("published", 0), "ok"),
        ("inRelease", "In release 在发布目录", counts.get("inRelease", 0), "ok"),
        ("held", "Held 暂不发布", counts.get("held", 0), "warn"),
        ("retired", "Retired 已退役", counts.get("retired", 0), "muted"),
        ("review", "Needs review 待处理", counts.get("needsReview", 0), "bad" if counts.get("needsReview") else ""),
    ]
    cards_html = "\n".join(
        '<div class="card %s"><div class="num">%s</div><div class="label">%s</div></div>'
        % (css, _html_escape(value), _html_escape(label))
        for _key, label, value, css in cards)
    row_html: list[str] = []
    base_cmd = "python examples/L_CT4IT02_1698W/tools/pack/releasectl.py"
    for row in rows:
        state = row.get("state", "?")
        state_css = state if state in STATES else "unclassified"
        issues = row.get("issues") or []
        issue_text = " ".join(
            '<span class="issue">%s</span>' % _html_escape(issue) for issue in issues)
        if state == "published":
            command = '%s hold %s --reason "本轮暂不发布" --apply' % (base_cmd, row["id"])
            action_label = "复制 hold"
        else:
            command = "%s publish %s --apply" % (base_cmd, row["id"])
            action_label = "复制 publish"
        search_text = " ".join(str(value or "") for value in (
            row.get("id"), state, row.get("version"), row.get("kind"),
            row.get("tier"), row.get("note"), " ".join(issues),
            "in release" if row.get("inRelease") else "not in release"))
        notes = []
        if row.get("note"):
            notes.append('<span class="note">%s</span>' % _html_escape(row["note"]))
        if issue_text:
            notes.append(issue_text)
        if state in ("published", "held", "unclassified"):
            placeholder = ""
            if state == "unclassified":
                placeholder = (
                    '<option value="unclassified" selected disabled>'
                    'unclassified（请选择）</option>')
            state_cell = (
                '<select class="state-select state-select-%s" data-state-select '
                'data-state-id="%s" data-original-state="%s" aria-label="发布状态 %s">'
                '%s'
                '<option value="published"%s>published</option>'
                '<option value="held"%s>held</option></select>'
                % (
                    _html_escape(state_css), _html_escape(row["id"]),
                    _html_escape(state), _html_escape(row["id"]),
                    placeholder,
                    " selected" if state == "published" else "",
                    " selected" if state == "held" else "",
                )
            )
        else:
            state_cell = (
                '<span class="state state-%s">%s</span><br><small>retired · CLI only</small>'
                % (_html_escape(state_css), _html_escape(state))
            )
        if row.get("inRelease"):
            state_cell += '<br><span class="ok">in release</span>'
        else:
            state_cell += '<br><small>not in release</small>'
        reason_input = (
            '<input type="text" class="reason-input" data-reason-input data-reason-id="%s" '
            'value="%s" placeholder="held 原因（必填）" hidden>'
            % (_html_escape(row["id"]), _html_escape(row.get("reason", "")))
        )
        row_html.append(
            '<tr data-row="1" data-state="%s" data-review="%s" data-search="%s">'
            '<td>%s</td>'
            '<td class="mono">%s</td>'
            '<td>%s%s</td>'
            '<td>%s<br><small>%s</small></td>'
            '<td>%s</td><td>%s</td><td>%s</td>'
            '<td>%s</td><td class="actions">%s '
            '<button type="button" class="copy" data-copy-command="%s">%s</button></td>'
            '</tr>' % (
                _html_escape(state), "1" if issues else "0", _html_escape(search_text),
                state_cell, _html_escape(row["id"]),
                _html_escape(row["version"]),
                ' <span class="pin">PIN</span>' if row.get("pinned") else "",
                _html_escape(row["kind"]), _html_escape(row["tier"]),
                '<span class="ok">✓</span>' if row.get("package") == "present" else '<span class="bad">✗</span>',
                '<span class="ok">✓</span>' if row.get("docs") == "present" else '<span class="bad">✗</span>',
                _html_escape(row["lock"]),
                " ".join(notes), reason_input,
                _html_escape(command), _html_escape(action_label),
            ))
    if not row_html:
        row_html.append('<tr class="empty"><td colspan="9">没有匹配的数据</td></tr>')
    rows_joined = "\n".join(row_html)
    return """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:%(csp_connect)s">
<title>Release Board · %(board)s</title>
<style>
:root{color-scheme:light dark;--bg:#0f172a;--fg:#e2e8f0;--muted:#94a3b8;--panel:#162033;--line:#26364f;--accent:#38bdf8;--ok:#22c55e;--warn:#f59e0b;--bad:#ef4444;--muted2:#64748b}
@media (prefers-color-scheme:light){:root{--bg:#f8fafc;--fg:#0f172a;--muted:#64748b;--panel:#ffffff;--line:#e2e8f0;--accent:#0284c7;--muted2:#64748b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1600px;margin:0 auto;padding:24px}h1{font-size:22px;margin:0 0 4px}.sub{color:var(--muted);margin-bottom:16px}
.cards{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 16px;min-width:150px}.card .num{font-size:26px;font-weight:700}.card .label{font-size:12px;color:var(--muted)}.card.ok .num{color:var(--ok)}.card.warn .num{color:var(--warn)}.card.bad .num{color:var(--bad)}.card.muted .num{color:var(--muted2)}
.toolbar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:16px 0}input[type=search]{min-width:260px;padding:9px 12px;border-radius:8px;border:1px solid var(--line);background:var(--panel);color:var(--fg)}button{border:1px solid var(--line);background:var(--panel);color:var(--fg);border-radius:8px;padding:7px 12px;cursor:pointer}button.active{border-color:var(--accent);color:var(--accent);font-weight:600}button.copy{font-size:12px;padding:5px 8px;white-space:nowrap}
.tablewrap{overflow:auto;border:1px solid var(--line);border-radius:10px;background:var(--panel)}table{border-collapse:collapse;width:100%%;min-width:1100px}th,td{padding:9px 10px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}th{font-size:12px;color:var(--muted);position:sticky;top:0;background:var(--panel)}tr:last-child td{border-bottom:0}.mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace}small{color:var(--muted)}
.state{padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600}.state-published{background:#16a34a22;color:var(--ok)}.state-held{background:#f59e0b22;color:var(--warn)}.state-retired{background:#64748b22;color:var(--muted)}.state-unclassified{background:#ef444422;color:var(--bad)}.ok{color:var(--ok);font-weight:700}.bad{color:var(--bad);font-weight:700}.pin{font-size:10px;border:1px solid var(--accent);color:var(--accent);border-radius:4px;padding:1px 4px;margin-left:4px}.issue{display:inline-block;font-size:11px;color:var(--bad);border:1px solid #ef444466;border-radius:4px;padding:1px 4px;margin:2px 4px 0 0}.note{color:var(--muted)}.legend{color:var(--muted);font-size:12px;margin-top:10px}.banner{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--accent);padding:10px 14px;border-radius:8px;margin:12px 0;color:var(--muted)}.banner strong{color:var(--fg)}.empty td{text-align:center;color:var(--muted);padding:24px}
.state-select{padding:5px 8px;border-radius:7px;border:1px solid var(--line);background:var(--panel);color:var(--fg);font-weight:600}.state-select-held{border-color:var(--warn);color:var(--warn)}.state-select-published{border-color:var(--ok);color:var(--ok)}.state-select-unclassified{border-color:var(--bad);color:var(--bad)}.reason-input{width:170px;padding:5px 7px;border-radius:6px;border:1px solid var(--line);background:var(--panel);color:var(--fg);margin:3px 0}.actions .copy{display:block;margin-top:3px}button:disabled{opacity:.45;cursor:not-allowed}.draft-row td{background:#f59e0b12}.draft-panel{margin:12px 0;padding:10px 14px;border:1px solid var(--line);border-left:4px solid var(--warn);border-radius:8px;background:var(--panel)}.draft-panel h2{font-size:15px;margin:0 0 8px}.draft-panel ul{margin:8px 0 0;padding-left:20px}.draft-panel li{margin:5px 0}.draft-x{margin-left:8px;padding:1px 6px}.banner.ok{border-left-color:var(--ok)}.banner.warn{border-left-color:var(--warn)}.banner.bad{border-left-color:var(--bad)}.banner.pending{border-left-color:var(--accent)}
</style>
</head>
<body><main id="board-root" data-board="%(board)s" data-policy-revision="%(revision)s" data-policy-sha="%(policy_sha)s" data-server-mode="%(server_mode)s" data-can-generate="%(can_generate)s">
<h1>LSDK Release Board · %(board)s</h1>
<div class="sub">policy revision %(revision)s · lock revision %(lock_revision)s · generated %(generated_at)s</div>
<div class="cards">%(cards)s</div>
<div class="banner">%(banner)s</div>
%(server_status)s
<div class="toolbar">
  <input id="search" type="search" placeholder="搜索 id / 版本 / kind / reason / issue…">
  <button type="button" class="active" data-filter-state="all">全部</button>
  <button type="button" data-filter-state="published">Published</button>
  <button type="button" data-filter-state="held">Held</button>
  <button type="button" data-filter-state="retired">Retired</button>
  <button type="button" data-filter-state="unclassified">Unclassified</button>
  <button type="button" id="only-review" data-filter-review="1">只看问题</button>
  <span id="shown-count" class="legend"></span>
</div>
<div id="draft-panel" class="draft-panel">
  <h2>草稿 <span id="draft-count">0</span> 项
    <button type="button" id="download-proposal" disabled>下载 release-proposal.json</button>
    <button type="button" id="clear-draft">清空草稿</button>%(server_controls)s
  </h2>
  <span class="legend">下拉框选 published/held 即加入草稿；选 held 时填写行内原因，选回原值自动移除。retired / pin / yank 仍用 CLI；下载后执行 <code>python .../releasectl.py proposal-apply &lt;file&gt; --apply</code>。</span>
  <ul id="draft-list"></ul>
</div>
<div class="tablewrap"><table>
<thead><tr><th>STATE（下拉调整）</th><th>ID</th><th>VERSION</th><th>KIND / TIER</th><th>PKG</th><th>DOCS</th><th>LOCK</th><th>NOTE / ISSUES</th><th>操作（原因 / 复制）</th></tr></thead>
<tbody id="rows">
%(rows)s
</tbody></table></div>
<div class="legend">STATE: published/held/retired · PKG/DOCS: 是否存在 · LOCK: match / mismatch / stale / - · 问题用红色徽标显示。</div>
<div class="legend">CLI：<code>python examples/L_CT4IT02_1698W/tools/pack/releasectl.py board --html out/release-board.html</code> 重新生成本页。</div>
</main>
<script>
(function(){
  var root = document.getElementById('board-root');
  var board = root.dataset.board;
  var revision = Number(root.dataset.policyRevision);
  var policySha = root.dataset.policySha;
  var serverMode = root.dataset.serverMode === '1';
  var token = '';
  if (serverMode) {
    var pathParts = window.location.pathname.split('/').filter(function(part){ return !!part; });
    token = pathParts.length ? decodeURIComponent(pathParts[0]) : '';
  }
  var serverMessage = document.getElementById('server-message');
  var savePolicyBtn = document.getElementById('save-policy');
  var generateBtn = document.getElementById('generate-bundle');
  var saveApplyBtn = document.getElementById('save-apply');
  var retrySyncBtn = document.getElementById('retry-sync');
  var canGenerate = root.dataset.canGenerate === '1';
  var rows = Array.prototype.slice.call(document.querySelectorAll('tr[data-row]'));
  var selects = Array.prototype.slice.call(document.querySelectorAll('[data-state-select]'));
  var selectById = {};
  selects.forEach(function(sel){ selectById[sel.getAttribute('data-state-id')] = sel; });
  var reasonInputs = Array.prototype.slice.call(document.querySelectorAll('[data-reason-input]'));
  var reasonById = {};
  reasonInputs.forEach(function(input){ reasonById[input.getAttribute('data-reason-id')] = input; });
  var search = document.getElementById('search');
  var shown = document.getElementById('shown-count');
  var stateFilter = 'all'; var onlyReview = false;
  var drafts = new Map();
  var draftList = document.getElementById('draft-list');
  var draftCount = document.getElementById('draft-count');
  var downloadBtn = document.getElementById('download-proposal');
  var clearBtn = document.getElementById('clear-draft');
  var busy = false;
  var serverDirty = false;
  function refreshDraftUi(){
    var invalid = false;
    draftCount.textContent = String(drafts.size);
    draftList.textContent = '';
    drafts.forEach(function(item){
      var validReason = item.state !== 'held' || !!item.reason;
      if (!validReason) invalid = true;
      var li = document.createElement('li');
      var text = item.id + ' → ' + item.state;
      if (item.reason) text += ' · ' + item.reason;
      if (!validReason) text += ' · 需要填写 held 原因';
      if (item.version) text += ' @ ' + item.version;
      li.appendChild(document.createTextNode(text + ' '));
      var remove = document.createElement('button');
      remove.type = 'button'; remove.className = 'draft-x'; remove.textContent = '移除';
      remove.disabled = busy || serverDirty;
      remove.setAttribute('data-draft-remove', item.id);
      li.appendChild(remove); draftList.appendChild(li);
    });
    downloadBtn.disabled = drafts.size === 0 || invalid || busy;
    downloadBtn.title = invalid ? '请先填写所有 held 草稿的原因' : '';
    if (savePolicyBtn) savePolicyBtn.disabled = drafts.size === 0 || invalid || busy || serverDirty;
    if (generateBtn) generateBtn.disabled = !canGenerate || drafts.size > 0 || busy || serverDirty;
    if (saveApplyBtn) saveApplyBtn.disabled = drafts.size === 0 || invalid || busy || serverDirty;
    if (retrySyncBtn && !retrySyncBtn.hidden) retrySyncBtn.disabled = busy;
    clearBtn.disabled = busy || serverDirty;
    selects.forEach(function(sel){
      var identifier = sel.getAttribute('data-state-id');
      var drafted = drafts.get(identifier);
      var wanted = drafted ? drafted.state : sel.getAttribute('data-original-state');
      sel.disabled = busy || serverDirty;
      if (sel.value !== wanted) sel.value = wanted;
      var tr = sel.closest('tr'); if (tr) tr.classList.toggle('draft-row', !!drafted);
      var input = reasonById[identifier];
      if (!input) return;
      var showReason = !!drafted && drafted.state === 'held';
      input.hidden = !showReason;
      input.disabled = busy || serverDirty;
      if (showReason && document.activeElement !== input && input.value !== drafted.reason) {
        input.value = drafted.reason;
      }
    });
  }
  function onStateChange(){
    var identifier = this.getAttribute('data-state-id');
    var targetState = this.value;
    var originalState = this.getAttribute('data-original-state');
    if (targetState === originalState || targetState === 'unclassified') {
      drafts.delete(identifier);
    } else if (targetState === 'published') {
      drafts.set(identifier, {id: identifier, state: 'published'});
    } else {
      var input = reasonById[identifier];
      drafts.set(identifier, {id: identifier, state: 'held', reason: ((input && input.value) || '').trim()});
    }
    refreshDraftUi();
    if (targetState === 'held' && originalState !== 'held' && reasonById[identifier]) {
      reasonById[identifier].focus();
    }
  }
  selects.forEach(function(sel){ sel.addEventListener('change', onStateChange); });
  reasonInputs.forEach(function(input){
    input.addEventListener('input', function(){
      var identifier = input.getAttribute('data-reason-id');
      var current = drafts.get(identifier);
      if (current && current.state === 'held') {
        current.reason = input.value.trim();
        refreshDraftUi();
      }
    });
  });
  function apply(){
    var q = (search.value || '').toLowerCase().trim(); var count = 0;
    rows.forEach(function(tr){
      var okState = stateFilter === 'all' || tr.dataset.state === stateFilter;
      var okReview = !onlyReview || tr.dataset.review === '1';
      var okSearch = !q || (tr.dataset.search || '').toLowerCase().indexOf(q) !== -1;
      var show = okState && okReview && okSearch;
      tr.style.display = show ? '' : 'none'; if (show) count++;
    });
    shown.textContent = '显示 ' + count + ' / ' + rows.length + ' 项';
  }
  document.querySelectorAll('[data-filter-state]').forEach(function(btn){
    btn.addEventListener('click', function(){
      document.querySelectorAll('[data-filter-state]').forEach(function(b){ b.classList.remove('active'); });
      btn.classList.add('active'); stateFilter = btn.dataset.filterState; apply();
    });
  });
  document.getElementById('only-review').addEventListener('click', function(){
    onlyReview = !onlyReview; this.classList.toggle('active', onlyReview); apply();
  });
  search.addEventListener('input', apply);
  document.addEventListener('click', function(event){
    var removeButton = event.target.closest('[data-draft-remove]');
    if (removeButton) {
      var removeId = removeButton.getAttribute('data-draft-remove');
      drafts.delete(removeId);
      var removeSelect = selectById[removeId];
      if (removeSelect) removeSelect.value = removeSelect.getAttribute('data-original-state');
      refreshDraftUi(); return;
    }
    var button = event.target.closest('[data-copy-command]'); if (!button) return;
    var command = button.getAttribute('data-copy-command');
    function fallback(){
      var area = document.createElement('textarea'); area.value = command; document.body.appendChild(area);
      area.select(); try { document.execCommand('copy'); button.textContent = '已复制'; } catch (e) { window.prompt('复制命令', command); }
      document.body.removeChild(area);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(command).then(function(){ button.textContent = '已复制'; }).catch(fallback);
    } else { fallback(); }
  });
  clearBtn.addEventListener('click', function(){
    drafts.clear();
    selects.forEach(function(sel){ sel.value = sel.getAttribute('data-original-state'); });
    refreshDraftUi();
  });
  function setBusy(value){
    busy = !!value;
    refreshDraftUi();
  }
  function buildProposal(){
    return {
      schema: 'lsdk-release-proposal/1', board: board,
      baseRevision: revision, basePolicySha256: policySha,
      createdAt: new Date().toISOString(),
      actions: Array.from(drafts.values())
    };
  }
  function showServerMessage(text, kind){
    if (!serverMessage) return;
    serverMessage.textContent = text;
    serverMessage.className = 'banner ' + (kind || '');
    serverMessage.hidden = false;
  }
  function errorText(data, fallback){
    if (data && data.error) return data.error;
    if (data && data.errors && data.errors.length) return data.errors.join('; ');
    return fallback;
  }
  function postJson(path, body){
    return fetch('/' + encodeURIComponent(token) + path, {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: {'Content-Type': 'application/json', 'X-Release-Token': token},
      body: JSON.stringify(body || {})
    }).then(function(response){
      return response.json().catch(function(){ return {}; }).then(function(data){
        return {status: response.status, data: data};
      });
    });
  }
  function afterSyncSuccess(data){
    showServerMessage('已生效：policy revision ' + data.revision + '，catalog ' + (data.catalogApps == null ? '?' : data.catalogApps) + ' 个应用；正在刷新…', 'ok');
    drafts.clear();
    serverDirty = true;
    busy = true;
    refreshDraftUi();
    setTimeout(function(){ window.location.reload(); }, 700);
  }
  function formatBundleSize(bytes){
    if (bytes == null) return '?';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / 1048576).toFixed(2) + ' MB';
  }
  function afterGenerateSuccess(data){
    showServerMessage('离线包已生成：catalog ' + (data.catalogApps == null ? '?' : data.catalogApps) + ' 个应用，zip ' + formatBundleSize(data.bundleBytes) + '，lock revision ' + (data.lockRevision == null ? '?' : data.lockRevision) + '；正在刷新…', 'ok');
    drafts.clear();
    serverDirty = true;
    busy = true;
    refreshDraftUi();
    setTimeout(function(){ window.location.reload(); }, 700);
  }
  function requestSavePolicy(){
    if (busy || serverDirty || drafts.size === 0 || !serverMode) return;
    setBusy(true);
    showServerMessage('正在校验并保存策略（不生成离线包）…', 'pending');
    postJson('/api/save', buildProposal()).then(function(result){
      var data = result.data || {};
      if (result.status >= 200 && result.status < 300 && data.ok) {
        if (data.saved === false) {
          showServerMessage(data.message || '没有有效变更；未写入 policy', 'ok');
          setBusy(false);
          return;
        }
        showServerMessage('策略已保存 revision ' + data.revision + '；离线包待生成，正在刷新…', 'ok');
        drafts.clear();
        serverDirty = true;
        busy = true;
        refreshDraftUi();
        setTimeout(function(){ window.location.reload(); }, 700);
        return;
      }
      showServerMessage('保存策略失败（HTTP ' + result.status + '）：' + errorText(data, '未知错误'), 'bad');
      setBusy(false);
    }).catch(function(error){
      showServerMessage('无法连接本机服务：' + (error && error.message ? error.message : error), 'bad');
      setBusy(false);
    });
  }
  function requestGenerate(){
    if (busy || serverDirty || !serverMode || !canGenerate || drafts.size > 0) return;
    setBusy(true);
    showServerMessage('正在生成新的离线应用包（不修改策略）…', 'pending');
    postJson('/api/generate', {baseRevision: revision, basePolicySha256: policySha}).then(function(result){
      var data = result.data || {};
      if (result.status >= 200 && result.status < 300 && data.ok && data.synced) {
        afterGenerateSuccess(data);
        return;
      }
      showServerMessage('生成离线应用包失败（HTTP ' + result.status + '）：' + errorText(data, '未知错误'), 'bad');
      setBusy(false);
    }).catch(function(error){
      showServerMessage('无法连接本机服务：' + (error && error.message ? error.message : error), 'bad');
      setBusy(false);
    });
  }
  function requestApply(){
    if (busy || serverDirty || drafts.size === 0 || !serverMode) return;
    setBusy(true);
    showServerMessage('正在校验、写入 policy 并同步 catalog/zip/lock…', 'pending');
    postJson('/api/apply', buildProposal()).then(function(result){
      var data = result.data || {};
      if (result.status >= 200 && result.status < 300 && data.ok) {
        if (data.saved === false) {
          showServerMessage(data.message || '没有有效变更；未写入 policy', 'ok');
          setBusy(false);
          return;
        }
        if (data.synced) {
          afterSyncSuccess(data);
          return;
        }
      }
      if (data.saved && data.synced === false) {
        serverDirty = true;
        showServerMessage('policy 已保存到 revision ' + (data.revision == null ? '?' : data.revision) + '，但 sync 失败：' + errorText(data, 'HTTP ' + result.status) + '。请修复后点击重试同步，或刷新页面查看新状态。', 'bad');
        if (retrySyncBtn) retrySyncBtn.hidden = false;
      } else {
        showServerMessage('保存失败（HTTP ' + result.status + '）：' + errorText(data, '未知错误'), 'bad');
      }
      setBusy(false);
    }).catch(function(error){
      showServerMessage('无法连接本机服务：' + (error && error.message ? error.message : error), 'bad');
      setBusy(false);
    });
  }
  if (savePolicyBtn) savePolicyBtn.addEventListener('click', requestSavePolicy);
  if (generateBtn) generateBtn.addEventListener('click', requestGenerate);
  if (saveApplyBtn) saveApplyBtn.addEventListener('click', requestApply);
  if (retrySyncBtn) retrySyncBtn.addEventListener('click', function(){
    if (busy) return;
    setBusy(true);
    showServerMessage('正在重试 sync…', 'pending');
    postJson('/api/sync', {}).then(function(result){
      var data = result.data || {};
      if (result.status >= 200 && result.status < 300 && data.ok && data.synced) {
        afterSyncSuccess(data);
        return;
      }
      showServerMessage('sync 仍未成功：' + errorText(data, 'HTTP ' + result.status), 'bad');
      setBusy(false);
    }).catch(function(error){
      showServerMessage('无法连接本机服务：' + (error && error.message ? error.message : error), 'bad');
      setBusy(false);
    });
  });
  downloadBtn.addEventListener('click', function(){
    if (drafts.size === 0) return;
    var proposal = buildProposal();
    var blob = new Blob([JSON.stringify(proposal, null, 2) + '\\n'], {type: 'application/json'});
    var link = document.createElement('a');
    link.href = URL.createObjectURL(blob); link.download = 'release-proposal.json';
    document.body.appendChild(link); link.click(); document.body.removeChild(link);
    setTimeout(function(){ URL.revokeObjectURL(link.href); }, 1000);
  });
  window.addEventListener('beforeunload', function(event){
    if (drafts.size > 0) { event.preventDefault(); event.returnValue = ''; }
  });
  refreshDraftUi();
  apply();
})();
</script>
</body></html>
""" % {
        "board": board, "revision": revision, "lock_revision": lock_revision,
        "generated_at": _html_escape(generated_at), "cards": cards_html, "rows": rows_joined,
        "policy_sha": policy_sha_html,
        "server_mode": "1" if server_mode else "0",
        "can_generate": "1" if server_mode and policy_complete else "0",
        "banner": banner,
        "server_controls": server_controls,
        "server_status": server_status,
        "csp_connect": csp_connect,
    }


def command_board(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    errors = validate_policy(policy, matrix, meta)
    errors = _policy_errors_except_unclassified(errors, policy, matrix, meta)
    if errors:
        print("发布策略 FAIL（先修 policy 再看板）：", file=sys.stderr)
        for error in errors:
            print("  - " + error, file=sys.stderr)
        return 1
    policy_sha = sha256_file(PUBLISH_POLICY_PATH)
    lock = load_publish_lock()
    _index, catalog_apps = catalog_state()
    rows = board_rows(policy, matrix, meta, lock, catalog_apps)
    counts = {
        "active": len(rows),
        "published": sum(1 for row in rows if row["state"] == "published"),
        "inRelease": sum(1 for row in rows if row.get("inRelease")),
        "held": sum(1 for row in rows if row["state"] == "held"),
        "retired": sum(1 for row in rows if row["state"] == "retired"),
        "needsReview": sum(1 for row in rows if row["issues"]),
    }
    if args.state:
        rows = [row for row in rows if row["state"] == args.state]
    if args.needs_review:
        rows = [row for row in rows if row["issues"]]
    if args.html is not None and args.json:
        print("--html 与 --json 不能同时使用", file=sys.stderr)
        return 2
    if args.html is not None:
        document = render_board_html(matrix, policy, lock, counts, rows, policy_sha=policy_sha)
        if args.html == "-":
            print(document, end="")
            return 0
        path = Path(args.html).expanduser()
        if not path.is_absolute():
            path = REPO_ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(document, encoding="utf-8")
        os.replace(tmp, path)
        print("wrote HTML board: %s (%d rows)" % (path, len(rows)))
        return 0
    if args.json:
        print(json.dumps({
            "board": matrix.get("board"),
            "policyRevision": policy.get("revision"),
            "policySha256": policy_sha,
            "lockRevision": (lock or {}).get("policyRevision"),
            "counts": counts,
            "rows": rows,
        }, ensure_ascii=False, indent=2))
        return 0
    print("release-board  board=%s  revision=%s  published=%d in-release=%d held=%d retired=%d" % (
        matrix.get("board"), policy.get("revision"),
        counts["published"], counts["inRelease"], counts["held"], counts["retired"]))
    if not rows:
        print("no rows (state=%s needs-review=%s)" % (args.state or "*", args.needs_review))
        return 0
    print("%-10s %-26s %-8s %-6s %-4s %-4s %-7s %-7s %s" % (
        "STATE", "ID", "VERSION", "KIND", "PKG", "DOCS", "LOCK",
        "RELEASE", "NOTE / ISSUES"))
    for row in rows:
        note = row["note"]
        if row["issues"]:
            issue_text = "issue: " + ",".join(row["issues"])
            note = (note + "  " + issue_text) if note else issue_text
        print("%-10s %-26s %-8s %-6s %-4s %-4s %-7s %-7s %s" % (
            row["state"], row["id"], row["version"], row["kind"],
            "yes" if row["package"] == "present" else "MISS",
            "yes" if row["docs"] == "present" else "MISS",
            row["lock"], "yes" if row.get("inRelease") else "no", note))
    print("summary: active=%d published=%d in-release=%d held=%d retired=%d needs-review=%d" % (
        counts["active"], counts["published"], counts["inRelease"], counts["held"],
        counts["retired"], counts["needsReview"]))
    return 0


def command_proposal_apply(args: argparse.Namespace) -> int:
    """Validate a downloadable HTML draft; preview by default, write with --apply."""
    proposal_path = Path(args.file).expanduser()
    if not proposal_path.is_absolute():
        proposal_path = REPO_ROOT / proposal_path
    try:
        proposal = read_json(proposal_path)
    except (OSError, ValueError) as exc:
        print("无法读取 proposal：%s" % exc, file=sys.stderr)
        return 2
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    try:
        new_policy, changed, changes = prepare_proposal(
            proposal, matrix, meta, policy)
    except ProposalError as exc:
        prefix = "BLOCK: " if exc.code == "PACKAGE_UNAVAILABLE" else "FAIL: "
        for message in exc.messages:
            print(prefix + message, file=sys.stderr)
        return 1
    for identifier, before, after in changes:
        _print_policy_change(identifier, before, after)
    if changed == 0:
        print("no effective changes; nothing written")
        return 0
    print("proposal: %d change(s), revision %s -> %s" % (
        changed, policy.get("revision"), new_policy["revision"]))
    if not args.apply:
        print("preview only; 加 --apply 写入 publish-policy.json；随后运行 sync --dry-run / sync --apply")
        return 0
    write_json(PUBLISH_POLICY_PATH, new_policy)
    print("written publish-policy.json revision %s; 尚未更新 dist；请运行 sync --apply" % new_policy["revision"])
    return 0


def _manual_project_relative(path: Path) -> str:
    return path.resolve().relative_to(PROJECT_DIR.resolve()).as_posix()


def _manual_project_path(value: str) -> Path:
    path = (PROJECT_DIR / value).resolve()
    path.relative_to(PROJECT_DIR.resolve())
    return path


def _factory_active_version() -> str:
    """Find the currently published bytes before pinning an unpinned factory ID."""
    identifier = factory_acceptance.APP_ID
    lock = load_publish_lock()
    published = (lock or {}).get("published", []) if isinstance(lock, dict) else []
    if not isinstance(published, list):
        published = []
    rows = [row for row in published if isinstance(row, dict) and row.get("id") == identifier]
    release_index, release_apps = catalog_state()
    version = release_apps.get(identifier, {}).get("latest")
    if (len(rows) != 1 or not isinstance(version, str) or not VERSION_RE.fullmatch(version)
            or version != rows[0].get("version") or release_index is None
            or sha256_file(CATALOG_DIR / "index.json") != lock.get("catalogSha256")):
        raise ValueError("无法确认当前 app.factory 发布版本；请先核对 release/catalog 与 publish-lock")
    planned = [{"id": identifier, "version": version}]
    release_sha, errors = _factory_sync_check(CATALOG_DIR, planned, release_apps)
    if errors or release_sha != rows[0].get("lsdkappSha256"):
        raise ValueError("当前 app.factory 发布包与发布锁不一致")
    _, verified_apps = catalog_state(VERIFIED_CATALOG_DIR)
    verified_sha, errors = _factory_sync_check(VERIFIED_CATALOG_DIR, planned, verified_apps)
    if errors or verified_sha != release_sha:
        raise ValueError("当前 app.factory 发布包在已验证目录中不可用；无法保留原版本")
    return version


def command_manual_add(args: argparse.Namespace) -> int:
    identifier = args.id.strip()
    version = args.version.strip()
    upgrade = getattr(args, "upgrade_factory", False)
    expected_sha = getattr(args, "expected_sha256", None)
    if not MANUAL_ID_RE.match(identifier):
        print("id 不合法：%s（应为小写点分 ID）" % identifier, file=sys.stderr)
        return 2
    if not VERSION_RE.match(version):
        print("version 必须是 x.y.z", file=sys.stderr)
        return 2
    if upgrade and identifier != factory_acceptance.APP_ID:
        print("--upgrade-factory 仅适用于 app.factory", file=sys.stderr)
        return 2
    if (upgrade or expected_sha is not None) and (
            not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha)):
        print("--expected-sha256 需要 64 位十六进制值", file=sys.stderr)
        return 2
    matrix = load_matrix()
    meta = load_meta_policy()
    if identifier in matrix_rows(matrix):
        print("%s 已在 matrix 中；矩阵构建项请走正常 build/collect 流程" % identifier, file=sys.stderr)
        return 2

    source_binpkg = Path(args.binpkg).expanduser()
    if not source_binpkg.is_absolute():
        source_binpkg = REPO_ROOT / source_binpkg
    if not source_binpkg.is_file() or source_binpkg.suffix.lower() != ".binpkg":
        print("binpkg 不存在或不是 .binpkg：%s" % source_binpkg, file=sys.stderr)
        return 2
    if source_binpkg.stat().st_size == 0:
        print("binpkg 是空文件：%s" % source_binpkg, file=sys.stderr)
        return 2
    source_docs = Path(args.docs).expanduser()
    if not source_docs.is_absolute():
        source_docs = REPO_ROOT / source_docs
    if not source_docs.is_file():
        print("docs 不存在：%s" % source_docs, file=sys.stderr)
        return 2

    digest = sha256_file(source_binpkg)
    if expected_sha is not None and digest != expected_sha.lower():
        print("候选 binpkg SHA-256 与预期不一致", file=sys.stderr)
        return 1
    package_name = _manual_package_name(identifier, version)
    target_package = PACKAGES_DIR / package_name
    target_docs = MANUAL_DOCS_DIR / (identifier + ".md")
    docs_bytes = source_docs.read_bytes()
    try:
        docs_text = docs_bytes.decode("utf-8")
    except UnicodeDecodeError:
        print("docs 必须是 UTF-8 文本：%s" % source_docs, file=sys.stderr)
        return 2
    doc_errors = _manual_doc_errors(identifier, docs_text)
    if doc_errors:
        for error in doc_errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    if target_package.is_file() and sha256_file(target_package) != digest:
        print("目标包已存在且 sha 不同，拒绝覆盖：%s" % target_package, file=sys.stderr)
        return 1

    cover_source = None
    cover_target = None
    cover_bytes = None
    if args.cover:
        cover_source = Path(args.cover).expanduser()
        if not cover_source.is_absolute():
            cover_source = REPO_ROOT / cover_source
        if not cover_source.is_file() or cover_source.suffix.lower() not in (".png", ".webp", ".jpg", ".jpeg"):
            print("cover 必须是存在的 png/webp/jpg/jpeg 文件", file=sys.stderr)
            return 2
        cover_target = MANUAL_DOCS_DIR / (identifier + cover_source.suffix.lower())
        cover_bytes = cover_source.read_bytes()

    data = load_manual_assets()
    apps = list(data.get("apps", []))
    existing = next(
        (app for app in apps if isinstance(app, dict) and app.get("id") == identifier),
        None)
    if upgrade:
        prior_version = (existing or {}).get("version")
        if (not isinstance(prior_version, str) or not VERSION_RE.fullmatch(prior_version)
                or _version_key(version) <= _version_key(prior_version)):
            print("app.factory 升级需要已有登记且候选版本严格更新", file=sys.stderr)
            return 1
    elif existing is not None and (
            str(existing.get("version")) != version
            or str(existing.get("sha256", "")).lower() != digest):
        print("%s 已登记为 %s@%s；如需新版本请提升版本并更新登记" % (
            identifier, existing.get("version"), identifier), file=sys.stderr)
        return 1
    apps = [app for app in apps if not (
        isinstance(app, dict) and app.get("id") == identifier)]

    manual_ids = list(meta.get("manualIds", []))
    if identifier not in manual_ids:
        manual_ids.append(identifier)
    new_meta = json.loads(json.dumps(meta))
    new_meta["manualIds"] = manual_ids

    policy = load_publish_policy()
    new_policy = json.loads(json.dumps(policy))
    entries = new_policy.setdefault("entries", {})
    policy_added = identifier not in entries
    pinned = None
    if upgrade and policy_added:
        print("现有 app.factory 缺少发布策略；拒绝登记升级", file=sys.stderr)
        return 1
    if policy_added:
        entries[identifier] = {
            "state": "held",
            "reason": "手动登记，待确认发布",
            "since": datetime.now().strftime("%Y-%m-%d"),
        }
    entry = {
        **(existing if upgrade else {}),
        "id": identifier,
        "version": version,
        "file": _manual_project_relative(target_package),
        "sha256": digest,
        "docs": _manual_project_relative(target_docs),
        "sourceKind": args.source_kind,
        "variant": args.variant or "",
        "board": [part.strip() for part in (args.board or matrix.get("board", "")).split(",") if part.strip()],
        "modem": [part.strip() for part in args.modem.split(",") if part.strip()],
        "modemPkg": [part.strip() for part in args.modem_pkg.split(",") if part.strip()],
        "publisher": args.publisher or (existing.get("publisher", "") if upgrade else ""),
        "license": args.license or (existing.get("license", "") if upgrade else ""),
    }
    if not entry["board"] or not entry["modem"] or not entry["modemPkg"]:
        print("board/modem/modemPkg 不能为空", file=sys.stderr)
        return 2
    if upgrade:
        tuple_fields = {
            "sourceKind": "factory", "variant": factory_acceptance.V02["variant"],
            **{name: [factory_acceptance.V02[name]] for name in ("board", "modem", "modemPkg")},
        }
        if any(entry.get(key) != value or existing.get(key) != value
               for key, value in tuple_fields.items()):
            print("app.factory 升级必须保持 V02 / NT26F8D0 / F8D_A", file=sys.stderr)
            return 1
        factory_policy = entries[identifier]
        if not isinstance(factory_policy, dict):
            raise ValueError("app.factory 发布策略必须是对象")
        if factory_policy.get("state") == "published" and not factory_policy.get("version"):
            pinned = _factory_active_version()
            if _version_key(version) <= _version_key(pinned):
                print("app.factory 候选版本必须高于当前发布版本", file=sys.stderr)
                return 1
            factory_policy["version"] = pinned
    policy_changed = policy_added or pinned is not None
    if policy_changed:
        new_policy["revision"] = int(new_policy.get("revision", 0)) + 1
        new_policy["updatedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
    errors = validate_policy(new_policy, matrix, new_meta)
    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    apps.append(entry)
    data["schema"] = MANUAL_ASSETS_SCHEMA
    data["apps"] = sorted(apps, key=lambda item: str(item.get("id", "")))
    data.setdefault("extras", [])

    print("manual-add: %s@%s (%s%s)" % (
        identifier, version, args.source_kind,
        ("/" + args.variant) if args.variant else ""))
    print("  binpkg: %s -> %s" % (source_binpkg, target_package))
    print("  docs:   %s -> %s" % (source_docs, target_docs))
    if cover_target is not None:
        print("  cover:  %s -> %s" % (cover_source, cover_target))
    print("  manualIds: %s" % ("+" + identifier if identifier not in meta.get("manualIds", []) else "present"))
    policy_result = "preserved"
    if pinned:
        policy_result = f"保留当前发布版本 {pinned}"
    elif policy_added:
        policy_result = "+held (revision %s -> %s)" % (policy.get("revision"), new_policy.get("revision"))
    print("  policy:   " + policy_result)
    if not args.apply:
        print("preview only; 加 --apply 写入 manual-assets/docs/manualIds/policy")
        return 0

    # Hash and write the same bytes, even if the source changes after preview.
    package_bytes = source_binpkg.read_bytes()
    if hashlib.sha256(package_bytes).hexdigest() != digest:
        print("候选 binpkg 在登记期间发生变化", file=sys.stderr)
        return 1
    writes: list[tuple[Path, Any, bool]] = [
        (target_package, package_bytes, False), (target_docs, docs_bytes, False),
    ]
    if cover_target is not None and cover_bytes is not None:
        writes.append((cover_target, cover_bytes, False))
    writes.append((MANUAL_ASSETS_PATH, data, True))
    if not upgrade or new_meta != meta:
        writes.append((META_POLICY_PATH, new_meta, True))
    if pinned:
        # Pin the in-use version before making the candidate visible.
        writes.insert(0, (PUBLISH_POLICY_PATH, new_policy, True))
    elif policy_added:
        writes.append((PUBLISH_POLICY_PATH, new_policy, True))
    snapshots = {
        path: (path.read_bytes() if path.is_file() else None)
        for path, _, _ in writes}
    prior_package = snapshots[target_package]
    if prior_package is not None and hashlib.sha256(prior_package).hexdigest() != digest:
        print("目标包已存在且 sha 不同，拒绝覆盖：%s" % target_package, file=sys.stderr)
        return 1
    written = []
    try:
        for path, value, json_record in writes:
            if json_record:
                write_json(path, value)
                written.append(path)
            elif not upgrade or value != snapshots[path]:
                write_bytes_atomic(path, value)
                written.append(path)
    except Exception as exc:
        for path in reversed(written):
            before = snapshots[path]
            if before is None:
                if path.is_file():
                    path.unlink()
            else:
                write_bytes_atomic(path, before)
        print("FAIL manual-add，已回滚文件：%s" % exc, file=sys.stderr)
        return 1
    if upgrade:
        print("registered %s@%s as a candidate; 当前发布包未更新" % (identifier, version))
    else:
        print("registered %s@%s; state=%s. 下一步：manual-verify / 页面选择发布后 sync" % (
            identifier, version, entries[identifier].get("state")))
    return 0


def command_manual_list(args: argparse.Namespace) -> int:
    data = load_manual_assets()
    policy = load_publish_policy()
    apps = data.get("apps", [])
    print("%-28s %-8s %-12s %-6s %-10s %s" % (
        "ID", "VERSION", "SOURCE", "VARIANT", "STATE", "SHA256"))
    for app in sorted(apps, key=lambda item: str(item.get("id", ""))):
        identifier = str(app.get("id", ""))
        entry = (policy.get("entries") or {}).get(identifier, {})
        print("%-28s %-8s %-12s %-6s %-10s %s" % (
            identifier, app.get("version", "?"), app.get("sourceKind", "?"),
            app.get("variant", "-") or "-", entry.get("state", "missing"),
            str(app.get("sha256", ""))[:12]))
    print("manual apps: %d" % len(apps))
    return 0


def command_manual_verify(args: argparse.Namespace) -> int:
    try:
        data = load_manual_assets()
    except (OSError, ValueError) as exc:
        print("FAIL: %s" % exc, file=sys.stderr)
        return 1
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    errors: list[str] = []
    seen: set[str] = set()
    for app in data.get("apps", []):
        if not isinstance(app, dict):
            errors.append("apps[] 条目不是对象")
            continue
        identifier = str(app.get("id", ""))
        version = str(app.get("version", ""))
        if identifier in seen:
            errors.append("%s: 重复登记" % identifier)
            continue
        seen.add(identifier)
        if not MANUAL_ID_RE.match(identifier):
            errors.append("%s: 非法 ID" % identifier)
        if not VERSION_RE.match(version):
            errors.append("%s: version 必须是 x.y.z" % identifier)
        if identifier in matrix_rows(matrix):
            errors.append("%s: 已在 matrix 中，不能作为 manual app" % identifier)
        if app.get("sourceKind") not in ("factory", "third-party"):
            errors.append("%s: sourceKind 必须是 factory/third-party" % identifier)
        for key in ("board", "modem", "modemPkg"):
            values = app.get(key)
            if not isinstance(values, list) or not values or any(
                    not isinstance(value, str) or not value for value in values):
                errors.append("%s: %s 必须是非空字符串数组" % (identifier, key))
        try:
            package_path = _manual_project_path(str(app.get("file", "")))
        except (ValueError, OSError):
            errors.append("%s: 包路径越界或非法" % identifier)
            package_path = None
        if package_path is not None:
            if not package_path.is_file():
                errors.append("%s: 包不存在 %s" % (identifier, package_path))
            elif package_path.name != _manual_package_name(identifier, version):
                errors.append("%s: 包文件名必须是 %s" % (
                    identifier, _manual_package_name(identifier, version)))
            elif sha256_file(package_path) != str(app.get("sha256", "")).lower():
                errors.append("%s: binpkg sha256 不一致" % identifier)
        try:
            docs_path = _manual_project_path(str(app.get("docs", "")))
        except (ValueError, OSError):
            errors.append("%s: docs 路径越界或非法" % identifier)
            docs_path = None
        if docs_path is not None:
            if not docs_path.is_file():
                errors.append("%s: docs 不存在 %s" % (identifier, docs_path))
            else:
                try:
                    docs_text = docs_path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError) as exc:
                    errors.append("%s: docs 不可读：%s" % (identifier, exc))
                else:
                    errors.extend("%s: %s" % (identifier, error)
                                  for error in _manual_doc_errors(identifier, docs_text))
        if identifier not in meta.get("manualIds", []):
            errors.append("%s: 不在 app-center-meta/policy.json.manualIds" % identifier)
        if identifier not in (policy.get("entries") or {}):
            errors.append("%s: 不在 publish-policy.json.entries" % identifier)
        if (policy.get("entries", {}).get(identifier) or {}).get("state") == "published":
            if app.get("modem") != [EXTERNAL_VARIANT.modem]:
                errors.append("%s: 对外发布要求 modem=%s，当前登记为 %r"
                              % (identifier, EXTERNAL_VARIANT.modem, app.get("modem")))
            if app.get("modemPkg") != [EXTERNAL_VARIANT.modem_pkg]:
                errors.append("%s: 对外发布要求 modemPkg=%s，当前登记为 %r"
                              % (identifier, EXTERNAL_VARIANT.modem_pkg,
                                 app.get("modemPkg")))

    for extra in data.get("extras", []):
        if not isinstance(extra, dict):
            errors.append("extras[] 条目不是对象")
            continue
        key = str(extra.get("key", ""))
        if not key:
            errors.append("extras[] 缺少 key")
            continue
        try:
            extra_path = _manual_project_path(str(extra.get("file", "")))
        except (ValueError, OSError):
            errors.append("extra %s: 文件路径越界或非法" % key)
            continue
        if not extra_path.is_file():
            errors.append("extra %s: 文件不存在" % key)
        elif sha256_file(extra_path) != str(extra.get("sha256", "")).lower():
            errors.append("extra %s: sha256 不一致" % key)

    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    print("manual-verify OK: %d app(s), %d extra(s)" % (
        len(data.get("apps", [])), len(data.get("extras", []))))
    return 0


def command_show(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    policy = load_publish_policy()
    if args.id not in active_ids(matrix, load_meta_policy()):
        print("未知活动 ID：%s" % args.id, file=sys.stderr)
        return 2
    entry = policy["entries"][args.id]
    row = matrix_rows(matrix).get(args.id)
    print("id: %s" % args.id)
    print("state: %s" % entry.get("state"))
    print("version: %s%s" % (
        _entry_version(args.id, entry, matrix),
        " (pinned)" if entry.get("version") else ""))
    if entry.get("reason"):
        print("reason: %s" % entry["reason"])
    if entry.get("since"):
        print("since: %s" % entry["since"])
    if row:
        print("matrix: kind=%s buildMode=%s release=%s" % (
            row.get("kind"), row.get("buildMode"), row.get("release")))
        if row.get("switches"):
            print("switches: %s" % " ".join(row["switches"]))
    else:
        print("matrix: <none> (manualIds)")
    version = _entry_version(args.id, entry, matrix)
    path = package_path(args.id, version, matrix) if version != "?" else None
    print("package: %s" % (str(path) if path and path.is_file() else "MISSING"))
    yanked = (policy.get("yanked") or {}).get(args.id) or {}
    if yanked:
        print("yanked: %s" % ", ".join(sorted(yanked)))
    return 0


def sync_drift(policy: dict, matrix: dict
               ) -> tuple[list[str], list[str], int, int, bool]:
    """Return (drift, plan_errors, published_count, catalog_count, lock_present)."""
    verified_index, verified_apps = catalog_state(VERIFIED_CATALOG_DIR)
    planned, plan_errors = resolve_published_from_catalog(policy, matrix, verified_apps)
    if verified_index is None:
        plan_errors.append("已验证目录不存在：%s（先同步 SDK 应用）" % (VERIFIED_CATALOG_DIR / "index.json"))
    else:
        plan_errors.extend(verified_catalog_errors(planned, verified_apps))
    drift: list[str] = list(plan_errors)
    expected = {row["id"]: row["version"] for row in planned}
    index, apps = catalog_state()
    if index is None:
        drift.append("catalog: release/catalog/index.json 不存在")
    else:
        actual = set(apps)
        missing = sorted(set(expected) - actual)
        extra = sorted(actual - set(expected))
        if missing:
            drift.append("catalog 缺少：%s" % ", ".join(missing))
        if extra:
            drift.append("catalog 多出（应 held/未发布）：%s" % ", ".join(extra))
        for identifier in sorted(set(expected) & actual):
            latest = str(apps[identifier].get("latest", ""))
            if latest != expected[identifier]:
                drift.append("版本漂移：%s catalog=%s policy=%s" % (
                    identifier, latest, expected[identifier]))
    lock = load_publish_lock()
    if lock is None:
        if PUBLISH_LOCK_PATH.is_file():
            drift.append("publish-lock.json 不可解析")
        else:
            drift.append("publish-lock.json 不存在（运行 sync --apply）")
    else:
        if lock.get("policyRevision") != policy.get("revision"):
            drift.append("lock policyRevision=%s != policy revision=%s" % (
                lock.get("policyRevision"), policy.get("revision")))
        locked = {item.get("id"): item.get("version") for item in lock.get("published", [])}
        if locked != expected:
            drift.append("lock published 与 policy 发布集合不一致")
        if index is not None and lock.get("catalogSha256") != sha256_file(CATALOG_DIR / "index.json"):
            drift.append("catalog index SHA256 与 lock 不一致")
        if BUNDLE_PATH.is_file() and lock.get("bundle", {}).get("sha256") != sha256_file(BUNDLE_PATH):
            drift.append("lsdk-offline.zip SHA256 与 lock 不一致")
    version_errors = release_version_errors(planned, verified_apps, lock)
    plan_errors.extend(version_errors)
    drift.extend(version_errors)
    if not plan_errors:
        _, factory_errors = _factory_sync_check(VERIFIED_CATALOG_DIR, planned, verified_apps)
        plan_errors.extend(factory_errors)
        drift.extend(factory_errors)
    return drift, plan_errors, len(expected), len(apps), lock is not None


def command_status(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    errors = validate_policy(policy, matrix, meta)
    if errors:
        for error in errors:
            print("FAIL: " + error)
        return 1
    drift, plan_errors, published_count, catalog_count, has_lock = sync_drift(
        policy, matrix)
    for error in plan_errors:
        print("BLOCK: " + error)
    print("policy revision: %s" % policy.get("revision"))
    print("published: %d  catalog: %d  lock: %s" % (
        published_count, catalog_count, "yes" if has_lock else "missing"))
    if drift:
        print("DRIFT:")
        for item in drift:
            print("  - " + item)
        return 1
    print("OK: policy / catalog / lock 一致")
    return 0


def _dedupe_texts(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        text = str(item)
        if text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _release_checksum_errors(root: Path) -> tuple[int, list[str]]:
    sums_path = root / "SHA256SUMS"
    if not sums_path.is_file():
        return 0, ["缺少 SHA256SUMS"]
    errors: list[str] = []
    try:
        lines = sums_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        return 0, ["SHA256SUMS 不可解析：%s" % exc]
    listed: dict[str, str] = {}
    for line_number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64})  (.+)", line)
        if match is None:
            errors.append("SHA256SUMS 第 %d 行格式非法" % line_number)
            continue
        relative = match.group(2)
        if relative in listed:
            errors.append("SHA256SUMS 重复路径：%s" % relative)
            continue
        listed[relative] = match.group(1).lower()

    actual: dict[str, Path] = {}
    try:
        for path in root.rglob("*"):
            if path.is_file() and path.name != "SHA256SUMS":
                actual[path.relative_to(root).as_posix()] = path
    except OSError as exc:
        errors.append("无法枚举 release 文件：%s" % exc)
    for relative, expected in sorted(listed.items()):
        try:
            member = _catalog_member(root, relative)
        except ValueError as exc:
            errors.append("SHA256SUMS 路径非法：%s（%s）" % (relative, exc))
            continue
        if not member.is_file():
            errors.append("SHA256SUMS 列出的文件不存在：%s" % relative)
            continue
        if sha256_file(member) != expected:
            errors.append("SHA256SUMS 哈希不一致：%s" % relative)
    for relative in sorted(set(actual) - set(listed)):
        errors.append("文件未列入 SHA256SUMS：%s" % relative)
    return len(listed), errors


def release_tree_errors(release_dir: Path | None = None,
                        lock_path: Path | None = None) -> list[str]:
    """Verify release files, hashes, manifest, catalog and lock without network access."""
    root = Path(release_dir or RELEASE_MODEL_DIR)
    lock_file = Path(lock_path or PUBLISH_LOCK_PATH)
    errors: list[str] = []
    if not root.is_dir():
        return ["release 目录不存在：%s" % root]
    _listed_count, checksum_errors = _release_checksum_errors(root)
    errors.extend(checksum_errors)

    manifest: dict | None = None
    manifest_path = root / "release-manifest.json"
    if not manifest_path.is_file():
        errors.append("缺少 release-manifest.json")
    else:
        try:
            manifest = read_json(manifest_path)
        except (OSError, ValueError) as exc:
            errors.append("release-manifest.json 不可解析：%s" % exc)
        else:
            if not isinstance(manifest, dict):
                errors.append("release-manifest.json 顶层必须是对象")
                manifest = None
            elif manifest.get("schema") != "lsdk-release-manifest/1":
                errors.append("release-manifest.json schema 不匹配")

    index: dict | None = None
    if manifest is not None:
        catalog_info = manifest.get("catalog")
        catalog_info = catalog_info if isinstance(catalog_info, dict) else {}
        index_path = root / "catalog" / "index.json"
        if not index_path.is_file():
            errors.append("缺少 catalog/index.json")
        else:
            try:
                index = read_json(index_path)
            except (OSError, ValueError) as exc:
                errors.append("catalog/index.json 不可解析：%s" % exc)
            if catalog_info.get("sha256") != sha256_file(index_path):
                errors.append("catalog/index.json 哈希与 release-manifest 不一致")

        bundle_info = manifest.get("bundle")
        bundle_info = bundle_info if isinstance(bundle_info, dict) else {}
        bundle_name = str(bundle_info.get("file") or "lsdk-offline.zip")
        try:
            bundle_path = _catalog_member(root, bundle_name)
        except ValueError as exc:
            errors.append("离线整包路径非法：%s（%s）" % (bundle_name, exc))
        else:
            if not bundle_path.is_file():
                errors.append("缺少离线整包：%s" % bundle_name)
            else:
                if bundle_info.get("sha256") != sha256_file(bundle_path):
                    errors.append("离线整包哈希与 release-manifest 不一致")
                if bundle_info.get("bytes") != bundle_path.stat().st_size:
                    errors.append("离线整包字节数与 release-manifest 不一致")

        if isinstance(index, dict) and isinstance(index.get("apps"), list):
            index_apps = {
                str(app.get("id")): app
                for app in index["apps"]
                if isinstance(app, dict) and app.get("id")
            }
            published = manifest.get("published")
            published = published if isinstance(published, list) else []
            published_apps: set[str] = set()
            for item in published:
                if not isinstance(item, dict):
                    errors.append("release-manifest 的 published 含非法项")
                    continue
                identifier = str(item.get("id") or "")
                version = str(item.get("version") or "")
                relative = str(item.get("lsdkapp") or "")
                if not identifier or not version or not relative:
                    errors.append("release-manifest 的 published 缺少 id/version/lsdkapp")
                    continue
                published_apps.add(identifier)
                try:
                    package = _catalog_member(root, relative)
                except ValueError as exc:
                    errors.append("%s@%s: 包路径非法（%s）" % (identifier, version, exc))
                    continue
                if not package.is_file():
                    errors.append("%s@%s: release 缺少包 %s" % (identifier, version, relative))
                else:
                    if item.get("sha256") != sha256_file(package):
                        errors.append("%s@%s: 包哈希与 release-manifest 不一致" % (identifier, version))
                    if item.get("bytes") != package.stat().st_size:
                        errors.append("%s@%s: 包字节数与 release-manifest 不一致" % (identifier, version))
                app = index_apps.get(identifier)
                version_entry = next(
                    (entry for entry in (app or {}).get("versions", [])
                     if str(entry.get("version")) == version),
                    None,
                ) if app else None
                if version_entry is None:
                    errors.append("%s@%s: release catalog 缺少该版本" % (identifier, version))
                    continue
                url = str(version_entry.get("url") or "").lstrip("/")
                if ("catalog/" + url) != relative:
                    errors.append("%s@%s: catalog URL 与 manifest 包路径不一致" % (identifier, version))
                if (version_entry.get("verification") or {}).get("verdict") != "pass":
                    errors.append("%s@%s: release catalog 缺少 pass 验证快照" % (identifier, version))
            if set(index_apps) != published_apps:
                errors.append("release catalog 应用集合与 release-manifest published 不一致")
        else:
            errors.append("catalog/index.json 缺少 apps 数组")

    lock: dict | None = None
    if not lock_file.is_file():
        errors.append("缺少 publish-lock.json：%s" % lock_file)
    else:
        try:
            lock = read_json(lock_file)
        except (OSError, ValueError) as exc:
            errors.append("publish-lock.json 不可解析：%s" % exc)
        else:
            if not isinstance(lock, dict):
                errors.append("publish-lock.json 顶层必须是对象")
                lock = None
            elif lock.get("schema") != "lsdk-publish-lock/1":
                errors.append("publish-lock.json schema 不匹配")

    if manifest is not None and lock is not None:
        if lock.get("board") != manifest.get("board"):
            errors.append("release-manifest 与 lock 的 board 不一致")
        if str(lock.get("policyRevision")) != str(manifest.get("policyRevision")):
            errors.append("release-manifest 与 lock 的 policyRevision 不一致")
        if str(lock.get("catalogSha256") or "") != str(
                (manifest.get("catalog") or {}).get("sha256") or ""):
            errors.append("release-manifest 与 lock 的 catalog SHA256 不一致")
        lock_bundle = lock.get("bundle") if isinstance(lock.get("bundle"), dict) else {}
        manifest_bundle = manifest.get("bundle") if isinstance(manifest.get("bundle"), dict) else {}
        if str(lock_bundle.get("sha256") or "") != str(manifest_bundle.get("sha256") or ""):
            errors.append("release-manifest 与 lock 的整包 SHA256 不一致")
        if lock_bundle.get("bytes") != manifest_bundle.get("bytes"):
            errors.append("release-manifest 与 lock 的整包字节数不一致")
        locked = {
            (str(item.get("id")), str(item.get("version"))): (
                str(item.get("lsdkappSha256") or ""),
                item.get("lsdkappBytes"),
            )
            for item in lock.get("published", [])
            if isinstance(item, dict)
        }
        manifested = {
            (str(item.get("id")), str(item.get("version"))): (
                str(item.get("sha256") or ""),
                item.get("bytes"),
            )
            for item in manifest.get("published", [])
            if isinstance(item, dict)
        }
        if locked != manifested:
            errors.append("release-manifest 与 lock 的已发布包清单不一致")
        if (lock.get("sourceCatalog") or None) != (manifest.get("sourceCatalog") or None):
            errors.append("release-manifest 与 lock 的源 catalog 指纹不一致")
    return _dedupe_texts(errors)


def release_verify_errors() -> list[str]:
    errors = list(release_tree_errors()) + catalog_hardware_errors(CATALOG_DIR)
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    validation = validate_policy(policy, matrix, meta)
    if validation:
        return _dedupe_texts(errors + validation)
    manifest = None
    if RELEASE_MANIFEST_PATH.is_file():
        try:
            manifest = read_json(RELEASE_MANIFEST_PATH)
        except (OSError, ValueError):
            manifest = None
    if isinstance(manifest, dict):
        if manifest.get("board") != policy.get("board"):
            errors.append("release-manifest.board 与 publish-policy.board 不一致")
        if manifest.get("model") != RELEASE_MODEL:
            errors.append("release-manifest.model 与当前板卡目录不一致")
    drift, plan_errors, _published, _catalog, _has_lock = sync_drift(policy, matrix)
    blockers = _dedupe_texts(plan_errors)
    drift_only = [item for item in drift if item not in set(blockers)]
    return _dedupe_texts(errors + blockers + drift_only)


def release_status_snapshot() -> dict:
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    validation_errors = validate_policy(policy, matrix, meta)
    drift, plan_errors, resolved_count, release_catalog_count, has_lock = sync_drift(
        policy, matrix)
    verified_index, verified_apps = catalog_state(VERIFIED_CATALOG_DIR)
    lock = load_publish_lock()
    manifest = None
    if RELEASE_MANIFEST_PATH.is_file():
        try:
            manifest = read_json(RELEASE_MANIFEST_PATH)
        except (OSError, ValueError):
            manifest = None
    integrity_errors = release_tree_errors() + catalog_hardware_errors(CATALOG_DIR)
    blockers = _dedupe_texts(validation_errors + plan_errors)
    drift_only = [item for item in drift if item not in set(blockers)]
    errors = _dedupe_texts(blockers + drift_only + integrity_errors)
    entries = policy.get("entries") if isinstance(policy.get("entries"), dict) else {}
    published_count = sum(1 for entry in entries.values()
                          if isinstance(entry, dict) and entry.get("state") == "published")
    verified_versions = sum(
        len(app.get("versions", [])) for app in verified_apps.values()
        if isinstance(app, dict)
    )
    manifest_summary = None
    if isinstance(manifest, dict):
        manifest_summary = {
            "generatedAt": manifest.get("generatedAt"),
            "policyRevision": manifest.get("policyRevision"),
            "catalogSha256": (manifest.get("catalog") or {}).get("sha256"),
            "bundleSha256": (manifest.get("bundle") or {}).get("sha256"),
            "publishedCount": len(manifest.get("published") or []),
        }
    return {
        "schema": "lsdk-release-status/1",
        "ok": not errors,
        "status": "ok" if not errors else "blocked",
        "board": policy.get("board"),
        "releaseModel": RELEASE_MODEL,
        "policyRevision": policy.get("revision"),
        "published": {
            "count": published_count,
            "resolved": resolved_count,
            "held": sum(1 for entry in entries.values()
                        if isinstance(entry, dict) and entry.get("state") == "held"),
            "retired": sum(1 for entry in entries.values()
                           if isinstance(entry, dict) and entry.get("state") == "retired"),
        },
        "verifiedCatalog": {
            "path": str(VERIFIED_CATALOG_DIR),
            "exists": verified_index is not None,
            "apps": len(verified_apps),
            "versions": verified_versions,
            "indexSha256": sha256_file(VERIFIED_CATALOG_DIR / "index.json")
            if (VERIFIED_CATALOG_DIR / "index.json").is_file() else None,
        },
        "release": {
            "path": str(RELEASE_MODEL_DIR),
            "exists": (CATALOG_DIR / "index.json").is_file(),
            "catalogApps": release_catalog_count,
            "manifest": manifest_summary,
        },
        "lock": {
            "path": str(PUBLISH_LOCK_PATH),
            "exists": has_lock,
            "policyRevision": lock.get("policyRevision") if isinstance(lock, dict) else None,
        },
        "blockers": blockers,
        "drift": drift_only,
        "integrityErrors": integrity_errors,
        "errors": errors,
    }


def command_release_status(args: argparse.Namespace) -> int:
    snapshot = release_status_snapshot()
    if getattr(args, "json", False):
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
        return 0 if snapshot["ok"] else 1
    print("release status: %s" % str(snapshot["status"]).upper())
    print("board: %s  release model: %s" % (snapshot["board"], snapshot["releaseModel"]))
    print("policy revision: %s  published: %s (resolved: %s)  held: %s  retired: %s" % (
        snapshot["policyRevision"],
        snapshot["published"]["count"],
        snapshot["published"]["resolved"],
        snapshot["published"]["held"],
        snapshot["published"]["retired"],
    ))
    verified = snapshot["verifiedCatalog"]
    print("verified catalog: %d app(s), %d version(s), exists=%s" % (
        verified["apps"], verified["versions"], "yes" if verified["exists"] else "no"))
    release = snapshot["release"]
    print("release catalog: %d app(s), exists=%s, manifest=%s" % (
        release["catalogApps"], "yes" if release["exists"] else "no",
        "yes" if release["manifest"] is not None else "no"))
    print("lock: %s" % ("yes" if snapshot["lock"]["exists"] else "no"))
    for label, key in (("BLOCK", "blockers"), ("DRIFT", "drift"), ("FAIL", "integrityErrors")):
        for item in snapshot[key]:
            print("%s: %s" % (label, item))
    if snapshot["ok"]:
        print("OK: source / policy / lock / release 一致")
    return 0 if snapshot["ok"] else 1


def command_release_verify(args: argparse.Namespace) -> int:
    errors = release_verify_errors()
    payload = {
        "schema": "lsdk-release-verify/1",
        "ok": not errors,
        "releaseModel": RELEASE_MODEL,
        "release": str(RELEASE_MODEL_DIR),
        "errors": errors,
    }
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if payload["ok"] else 1
    if errors:
        print("FAIL: release 校验失败：%s" % RELEASE_MODEL_DIR)
        for item in errors:
            print("  - " + item)
        return 1
    print("OK: release 校验通过：%s" % RELEASE_MODEL_DIR)
    return 0


def _mutate(args: argparse.Namespace, identifier: str, action: str,
            change, extra_reason: str | None = None) -> int:
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    if identifier not in set(active_ids(matrix, meta)):
        print("未知活动 ID：%s" % identifier, file=sys.stderr)
        return 2
    entries = policy.setdefault("entries", {})
    if identifier not in entries:
        # A newly registered matrix/manual id starts unclassified (held default).
        # The explicit publish/hold command is the deliberate classification step.
        entries[identifier] = {
            "state": "held",
            "reason": "未分类活动 ID（默认 held）",
            "since": datetime.now().strftime("%Y-%m-%d"),
        }
    before = json.loads(json.dumps(entries[identifier]))
    after = json.loads(json.dumps(before))
    try:
        change(policy, after)
    except ValueError as exc:
        print("无法%s %s：%s" % (action, identifier, exc), file=sys.stderr)
        return 1
    if after == before:
        print("%s: no change" % identifier)
        return 0
    _print_policy_change(identifier, before, after)
    entries[identifier] = after
    policy["revision"] = int(policy.get("revision", 0)) + 1
    policy["updatedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
    errors = validate_policy(policy, matrix, meta)
    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    if not args.apply:
        print("preview only; nothing written. 加 --apply 写入 publish-policy.json")
        return 0
    write_json(PUBLISH_POLICY_PATH, policy)
    print("written publish-policy.json revision %s（尚未更新 dist；然后运行 sync --dry-run / sync --apply）" % (policy["revision"]))
    return 0


def command_hold(args: argparse.Namespace) -> int:
    reason = (args.reason or "暂不发布（releasectl hold）").strip()

    def change(policy: dict, entry: dict) -> None:
        entry["state"] = "held"
        entry["reason"] = reason
        entry["since"] = datetime.now().strftime("%Y-%m-%d")

    return _mutate(args, args.id, "held", change)


def command_publish(args: argparse.Namespace) -> int:
    version = args.version
    matrix = load_matrix()
    policy = load_publish_policy()
    entry = policy["entries"].get(args.id, {})
    resolved = version or entry.get("version")
    if not resolved:
        row = matrix_rows(matrix).get(args.id)
        resolved = str(row.get("version")) if row else ""
        if not resolved:
            versions = manual_versions(args.id)
            resolved = versions[-1] if versions else ""
    if not resolved:
        print("没有可用版本：%s" % args.id, file=sys.stderr)
        return 1
    if str(resolved) in ((policy.get("yanked") or {}).get(args.id) or {}):
        print("%s@%s 已被 yank；先 --version 指定其他版本" % (args.id, resolved), file=sys.stderr)
        return 1
    if not package_path(args.id, str(resolved), matrix).is_file():
        print("缺包：%s@%s；请先构建/归档" % (args.id, resolved), file=sys.stderr)
        return 1

    def change(policy: dict, entry: dict) -> None:
        entry["state"] = "published"
        if version:
            entry["version"] = version
        entry.pop("reason", None)
        entry.pop("since", None)

    return _mutate(args, args.id, "published", change)


def command_pin(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    if not VERSION_RE.match(args.version):
        print("版本必须为 x.y.z", file=sys.stderr)
        return 2
    if not package_path(args.id, args.version, matrix).is_file():
        print("缺包：%s@%s；请先构建/归档" % (args.id, args.version), file=sys.stderr)
        return 1
    policy = load_publish_policy()
    if args.version in ((policy.get("yanked") or {}).get(args.id) or {}):
        print("%s@%s 已被 yank" % (args.id, args.version), file=sys.stderr)
        return 1

    def change(policy: dict, entry: dict) -> None:
        entry["state"] = "published"
        entry["version"] = args.version
        entry.pop("reason", None)
        entry.pop("since", None)

    return _mutate(args, args.id, "pin", change)


def command_yank(args: argparse.Namespace) -> int:
    if not VERSION_RE.match(args.version):
        print("版本必须为 x.y.z", file=sys.stderr)
        return 2
    policy = load_publish_policy()
    if args.id not in policy.get("entries", {}):
        print("未知活动 ID：%s" % args.id, file=sys.stderr)
        return 2
    entry = policy["entries"][args.id]
    selected = _entry_version(args.id, entry, load_matrix())

    def change(policy: dict, entry: dict) -> None:
        policy.setdefault("yanked", {}).setdefault(args.id, {})[args.version] = {
            "reason": (args.reason or "已撤回").strip(),
            "at": datetime.now().strftime("%Y-%m-%d"),
        }
        if entry.get("state") == "published" and selected == args.version:
            entry["state"] = "held"
            entry["reason"] = "yanked %s: %s" % (args.version, args.reason or "已撤回")
            entry["since"] = datetime.now().strftime("%Y-%m-%d")
            entry.pop("version", None)

    return _mutate(args, args.id, "yank", change)


def command_retire(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("retire 是永久退役动作；先确认，再加 --confirm（仍不会删除源码/文件）", file=sys.stderr)
        return 2

    def change(policy: dict, entry: dict) -> None:
        entry["state"] = "retired"
        entry["reason"] = (args.reason or "永久退役").strip()
        entry["since"] = datetime.now().strftime("%Y-%m-%d")

    return _mutate(args, args.id, "retire", change)


def command_build_plan(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    policy = load_publish_policy()
    rows = matrix_rows(matrix)
    count = 0
    for identifier in published_ids(policy):
        row = rows.get(identifier)
        if not row:
            print("# manual id %s: no matrix build recipe" % identifier)
            continue
        try:
            variant = hardware.variant_for_row(row)
        except ValueError as exc:
            print("BLOCK: %s: %s" % (identifier, exc), file=sys.stderr)
            return 1
        if not variant.external_release:
            print("BLOCK: %s: published 只能使用对外变体 %s/%s/%s，矩阵行选择了 %s/%s/%s"
                  % (identifier, EXTERNAL_VARIANT.label, EXTERNAL_VARIANT.modem,
                     EXTERNAL_VARIANT.modem_pkg, variant.label,
                     variant.modem, variant.modem_pkg), file=sys.stderr)
            return 1
        command = [
            ".\\build.bat", "all", "PROJECT=L_CT4IT02_1698W",
            *variant.build_args,
            "BUILD_MODE=" + str(row.get("buildMode", "app")),
        ] + list(row.get("switches", []))
        print("%-26s %s" % (identifier, " ".join(command)))
        count += 1
    print("# [publish] %d artefact(s) to build for published set" % count)
    return 0


def _git_show_policy(ref: str) -> dict:
    rel = PUBLISH_POLICY_PATH.relative_to(REPO_ROOT).as_posix()
    proc = subprocess.run(["git", "show", "%s:%s" % (ref, rel)],
                          cwd=REPO_ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ValueError("无法读取 %s 的 publish-policy：%s" % (ref, proc.stderr.strip()))
    return json.loads(proc.stdout)


def command_diff(args: argparse.Namespace) -> int:
    policy = load_publish_policy()
    if args.from_ref:
        old = _git_show_policy(args.from_ref)
        old_entries = old.get("entries", {})
        new_entries = policy.get("entries", {})
        changed = 0
        for identifier in sorted(set(old_entries) | set(new_entries)):
            before = old_entries.get(identifier, {})
            after = new_entries.get(identifier, {})
            if before != after:
                _print_policy_change(identifier, before, after)
                changed += 1
        print("diff %s -> working tree: %d entry change(s)" % (args.from_ref, changed))
        return 0
    matrix = load_matrix()
    rows, errors = resolve_published(policy, matrix)
    expected = {row["id"]: row["version"] for row in rows}
    _index, apps = catalog_state()
    actual = {identifier: str(app.get("latest", "")) for identifier, app in apps.items()}
    for identifier in sorted(set(expected) | set(actual)):
        if identifier not in actual:
            print("+ %s@%s (not in catalog)" % (identifier, expected[identifier]))
        elif identifier not in expected:
            print("- %s@%s (in catalog, not published)" % (identifier, actual[identifier]))
        elif expected[identifier] != actual[identifier]:
            print("~ %s: catalog %s -> policy %s" % (
                identifier, actual[identifier], expected[identifier]))
    if errors:
        for error in errors:
            print("BLOCK: " + error)
        return 1
    return 0


def _find_app_center(argument: str | None) -> Path | None:
    candidates = []
    if argument:
        candidates.append(Path(argument).expanduser())
    env_path = os.environ.get("LSDK_APP_CENTER")
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend([
        REPO_ROOT.parent / "lsdk-dsh-app-center-app-meta",
        REPO_ROOT.parent / "lsdk-dsh-app-center",
    ])
    for candidate in candidates:
        candidate = candidate.resolve()
        if (candidate / "scripts" / "offline-bundle.mjs").is_file():
            return candidate
    return None


def _make_lock(policy: dict, catalog_dir: Path, bundle: Path, builder: Path,
               source_catalog_dir: Path | None = None) -> dict:
    index_bytes = (catalog_dir / "index.json").read_bytes()
    index = json.loads(index_bytes.decode("utf-8"))
    published = []
    for app in index.get("apps", []):
        versions = app.get("versions", [])
        version = next((item for item in versions if item.get("version") == app.get("latest")), None)
        if version is None:
            raise ValueError("catalog %s 无 latest 版本" % app.get("id"))
        package_file = catalog_dir / version["url"]
        with zipfile.ZipFile(package_file) as archive:
            manifest = json.loads(archive.read("app.json").decode("utf-8"))
        firmware = manifest.get("firmware", {})
        published.append({
            "id": app.get("id"),
            "version": version.get("version"),
            "binpkgSha256": firmware.get("sha256"),
            "lsdkappSha256": version.get("sha256"),
            "lsdkappBytes": version.get("bytes"),
        })
    builder_commit = ""
    builder_dirty = True
    try:
        proc = subprocess.run(["git", "-C", str(builder), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True)
        if proc.returncode == 0:
            builder_commit = proc.stdout.strip()
            status = subprocess.run(
                ["git", "-C", str(builder), "status", "--porcelain", "--untracked-files=no",
                 "--", "scripts/offline-bundle.mjs"],
                capture_output=True, text=True)
            builder_dirty = bool(status.stdout.strip())
    except OSError:
        pass
    lock = {
        "schema": "lsdk-publish-lock/1",
        "board": policy.get("board"),
        "policyRevision": policy.get("revision"),
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "published": published,
        "catalogSha256": hashlib.sha256(index_bytes).hexdigest(),
        "bundle": {
            "file": bundle.name,
            "sha256": sha256_file(bundle),
            "bytes": bundle.stat().st_size,
        },
        "builder": {
            "name": builder.name,
            "commit": builder_commit,
            "dirty": builder_dirty,
        },
    }
    if source_catalog_dir is not None and (source_catalog_dir / "index.json").is_file():
        lock["sourceCatalog"] = {
            "indexSha256": sha256_file(source_catalog_dir / "index.json"),
        }
    return lock


def _release_stamp() -> str:
    return datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%f")


def render_release_manifest(policy: dict, lock: dict,
                            catalog_dir: Path) -> dict:
    index = read_json(catalog_dir / "index.json")
    urls: dict[str, str] = {}
    for app in index.get("apps", []):
        identifier = str(app.get("id", ""))
        version = next(
            (item for item in app.get("versions", [])
             if item.get("version") == app.get("latest")), None)
        if version is not None:
            urls[identifier] = str(version.get("url", "")).lstrip("/")
    published = []
    for item in sorted(lock.get("published", []),
                       key=lambda value: str(value.get("id", ""))):
        identifier = str(item.get("id", ""))
        url = urls.get(identifier, "")
        published.append({
            "id": identifier,
            "version": item.get("version"),
            "lsdkapp": ("catalog/" + url) if url else "",
            "sha256": item.get("lsdkappSha256"),
            "bytes": item.get("lsdkappBytes"),
        })
    entries = policy.get("entries") or {}
    excluded = {
        "held": sum(1 for entry in entries.values()
                    if isinstance(entry, dict) and entry.get("state") == "held"),
        "retired": sum(1 for entry in entries.values()
                       if isinstance(entry, dict) and entry.get("state") == "retired"),
    }
    return {
        "schema": "lsdk-release-manifest/1",
        "model": RELEASE_MODEL,
        "board": policy.get("board"),
        "generatedAt": lock.get("generatedAt"),
        "policyRevision": lock.get("policyRevision"),
        "lockRevision": lock.get("policyRevision"),
        "published": published,
        "excluded": excluded,
        "catalog": {
            "index": "catalog/index.json",
            "sha256": lock.get("catalogSha256"),
        },
        "bundle": {
            "file": "lsdk-offline.zip",
            "sha256": (lock.get("bundle") or {}).get("sha256"),
            "bytes": (lock.get("bundle") or {}).get("bytes"),
        },
        "sourceCatalog": lock.get("sourceCatalog"),
    }


def render_release_readme(policy: dict, lock: dict,
                          catalog_dir: Path) -> str:
    index = read_json(catalog_dir / "index.json")
    apps = sorted(index.get("apps", []), key=lambda app: str(app.get("id", "")))
    lines = [
        "LSDK 离线应用包正式发布目录",
        "",
        "生成时间：%s" % (lock.get("generatedAt") or ""),
        "板型：%s" % (policy.get("board") or index.get("board") or ""),
        "发布策略 revision：%s" % lock.get("policyRevision"),
        "产品型号：%s" % RELEASE_MODEL,
        "应用数：%d" % len(apps),
        "",
        "用法（二选一）：",
        "  目录源：dist/offline-apps/release/%s/catalog" % RELEASE_MODEL,
        "  单文件源：dist/offline-apps/release/%s/lsdk-offline.zip" % RELEASE_MODEL,
        "",
        "文件：",
        "  catalog/index.json",
        "  catalog/apps/<id>/<version>.lsdkapp",
        "  catalog/media/（缩略图）",
        "  lsdk-offline.zip",
        "  release-manifest.json",
        "  SHA256SUMS",
        "",
        "应用列表：",
    ]
    for app in apps:
        lines.append("  %-26s %-8s %s" % (
            app.get("id", ""), app.get("latest", ""), app.get("name", "")))
    lines.extend([
        "",
        "说明：",
        "  - 本目录只包含 published；held/retired 不在此目录，也不在 zip 中。",
        "  - 不包含历史备份或整机固件归档；held/retired 用 board/serve 查看。",
        "  - 发布白名单：tools/pack/publish-policy.json；发布证据：tools/pack/publish-lock.json。",
        "  - 校验：SHA256SUMS 和 release-manifest.json；不要手改 catalog/index.json 或 zip。",
    ])
    return "\n".join(lines) + "\n"


def write_release_metadata(staging: Path, policy: dict, lock: dict) -> dict:
    catalog_dir = staging / "catalog"
    manifest = render_release_manifest(policy, lock, catalog_dir)
    write_json(staging / "release-manifest.json", manifest)
    (staging / "README.txt").write_text(
        render_release_readme(policy, lock, catalog_dir), encoding="utf-8")
    checksum_lines = []
    for path in sorted(staging.rglob("*")):
        if not path.is_file() or path.name == "SHA256SUMS":
            continue
        checksum_lines.append("%s  %s" % (
            sha256_file(path), path.relative_to(staging).as_posix()))
    (staging / "SHA256SUMS").write_text(
        "\n".join(checksum_lines) + "\n", encoding="utf-8")
    return manifest


def command_sync(args: argparse.Namespace) -> int:
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    errors = validate_policy(policy, matrix, meta)
    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    verified_index, verified_apps = catalog_state(VERIFIED_CATALOG_DIR)
    planned, plan_errors = resolve_published_from_catalog(policy, matrix, verified_apps)
    if verified_index is None:
        plan_errors.append("已验证目录不存在：%s（先同步 SDK 应用）" % (VERIFIED_CATALOG_DIR / "index.json"))
    else:
        plan_errors.extend(verified_catalog_errors(planned, verified_apps))
    plan_errors.extend(release_version_errors(planned, verified_apps, load_publish_lock()))
    factory_sha = None
    if not plan_errors:
        factory_sha, factory_errors = _factory_sync_check(VERIFIED_CATALOG_DIR, planned, verified_apps)
        plan_errors.extend(factory_errors)
    _index, apps = catalog_state()
    expected_ids = set(published_ids(policy))
    actual_ids = set(apps)
    published_count = sum(1 for entry in policy["entries"].values() if entry["state"] == "published")
    print("sync plan: published=%d held/retired=%d" % (
        published_count, len(policy["entries"]) - published_count))
    for identifier in sorted(expected_ids - actual_ids):
        print("  + " + identifier)
    for identifier in sorted(actual_ids - expected_ids):
        print("  - " + identifier)
    for identifier in sorted(expected_ids & actual_ids):
        latest = str(apps[identifier].get("latest", ""))
        target = next((row["version"] for row in planned if row["id"] == identifier), "")
        if latest != target:
            print("  ~ %s: %s -> %s" % (identifier, latest, target))
    if plan_errors:
        for error in plan_errors:
            print("BLOCK: " + error)
        return 1
    if not args.apply:
        print("preview only; 未写 dist。加 --apply 才会从 dist/catalog 派生 release/%s/catalog + zip 并写 publish-lock.json" % RELEASE_MODEL)
        return 0
    builder = _find_app_center(args.app_center)
    if builder is None:
        print("找不到离线打包工具；用 --app-center <path> 或设置 LSDK_APP_CENTER", file=sys.stderr)
        return 2
    bundle_script = builder / "scripts" / "offline-bundle.mjs"
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    staging = DIST_DIR / (".release-staging-%s-%s" % (RELEASE_MODEL, secrets.token_hex(6)))
    if staging.exists():
        print("staging 目录已存在：%s" % staging, file=sys.stderr)
        return 1
    staging.mkdir(parents=True, exist_ok=True)
    bundle_cmd = [
        "node", str(bundle_script),
        "--catalog", str(staging / "catalog"),
        "--out", str(staging / "lsdk-offline.zip"),
    ]
    capture = bool(getattr(args, "capture", False))
    run_kwargs: dict[str, Any] = {"cwd": str(REPO_ROOT), "capture_output": capture}
    if capture:
        run_kwargs.update({"text": True, "encoding": "utf-8", "errors": "replace"})
    try:
        _release_index, _selected, build_errors = build_release_catalog_from_verified(
            VERIFIED_CATALOG_DIR, planned, staging / "catalog")
        if build_errors:
            for error in build_errors:
                print("BLOCK: " + error)
            return 1
        hardware_errors = catalog_hardware_errors(staging / "catalog")
        if hardware_errors:
            for error in hardware_errors:
                print("BLOCK: " + error)
            return 1
        proc = subprocess.run(bundle_cmd, **run_kwargs)
        if capture:
            if proc.stdout:
                print(proc.stdout, end="")
            if proc.stderr:
                print(proc.stderr, end="", file=sys.stderr)
        if proc.returncode != 0:
            return proc.returncode or 1
        index, apps = catalog_state(staging / "catalog")
        if index is None:
            print("同步失败：新 catalog/index.json 不存在", file=sys.stderr)
            return 1
        if set(apps) != expected_ids:
            print("同步失败：catalog ID 集合 != publish-policy.published", file=sys.stderr)
            return 1
        if factory_sha is not None:
            _, factory_errors = _factory_sync_check(
                staging / "catalog", planned, apps,
                bundle=staging / "lsdk-offline.zip", expected_sha=factory_sha)
            if factory_errors:
                for error in factory_errors:
                    print("BLOCK: " + error)
                return 1
        lock = _make_lock(
            policy, staging / "catalog", staging / "lsdk-offline.zip", builder,
            source_catalog_dir=VERIFIED_CATALOG_DIR)
        lock["release"] = {
            "model": RELEASE_MODEL,
            "manifest": "release/%s/release-manifest.json" % RELEASE_MODEL,
            "catalog": "release/%s/catalog/index.json" % RELEASE_MODEL,
            "bundle": "release/%s/lsdk-offline.zip" % RELEASE_MODEL,
        }
        write_release_metadata(staging, policy, lock)
        lock["release"]["manifestSha256"] = sha256_file(
            staging / "release-manifest.json")
        RELEASE_MODEL_DIR.parent.mkdir(parents=True, exist_ok=True)
        MODEL_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        backup = None
        in_place_update = False
        if RELEASE_MODEL_DIR.exists():
            backup = MODEL_HISTORY_DIR / ("release.pre-meta-" + _release_stamp())
            try:
                os.replace(RELEASE_MODEL_DIR, backup)
            except PermissionError:
                # Some Windows environments deny renaming the release directory
                # (an open directory handle is enough). Keep the atomic path
                # above; only when it is denied, preserve a full backup and
                # update the existing tree in place, including stale-file cleanup.
                print("note: release directory rename denied; using in-place update with backup")
                shutil.copytree(RELEASE_MODEL_DIR, backup)
                old_files = {
                    path.relative_to(RELEASE_MODEL_DIR).as_posix()
                    for path in RELEASE_MODEL_DIR.rglob("*") if path.is_file()
                }
                new_files = {
                    path.relative_to(staging).as_posix()
                    for path in staging.rglob("*") if path.is_file()
                }
                stale = sorted(old_files - new_files)
                metadata = {
                    "README.txt", "SHA256SUMS", "release-manifest.json",
                    "catalog/index.json", "lsdk-offline.zip",
                }
                try:
                    # Versioned payload first, then the index/manifest switch,
                    # then remove stale files. Readers never follow a new index
                    # to a missing package during the fallback window.
                    new_payload = sorted(
                        item for item in new_files
                        if item not in metadata and not item.startswith("catalog/media/"))
                    new_media = sorted(
                        item for item in new_files if item.startswith("catalog/media/"))
                    for relative in new_payload + new_media:
                        source = staging / relative
                        target = RELEASE_MODEL_DIR / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, target)
                    for relative in sorted(new_files & metadata):
                        source = staging / relative
                        target = RELEASE_MODEL_DIR / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, target)
                    for relative in stale:
                        target = RELEASE_MODEL_DIR / relative
                        if target.is_file():
                            target.unlink()
                    for directory in sorted(
                            (path for path in RELEASE_MODEL_DIR.rglob("*")
                             if path.is_dir()),
                            key=lambda path: len(path.parts),
                            reverse=True):
                        try:
                            directory.rmdir()
                        except OSError:
                            pass
                    in_place_update = True
                except Exception:
                    # Best-effort restore from the full backup before surfacing
                    # the error. Deleting new-only files is required because a
                    # failed copy may have already introduced them.
                    for relative in sorted(new_files - old_files):
                        target = RELEASE_MODEL_DIR / relative
                        if target.is_file():
                            try:
                                target.unlink()
                            except OSError:
                                pass
                    for relative in sorted(old_files):
                        source = backup / relative
                        target = RELEASE_MODEL_DIR / relative
                        if source.is_file():
                            target.parent.mkdir(parents=True, exist_ok=True)
                            try:
                                shutil.copy2(source, target)
                            except OSError:
                                pass
                    raise
                if stale:
                    print("note: in-place release update removed %d stale file(s)" % len(stale))
        installed = False
        try:
            if not in_place_update:
                os.replace(staging, RELEASE_MODEL_DIR)
            installed = True
            write_json(PUBLISH_LOCK_PATH, lock)
        except Exception:
            # Lock writes replace the old file atomically. Restore its matching
            # release even if the new directory was already installed.
            if installed and not in_place_update:
                os.replace(RELEASE_MODEL_DIR, staging)
            if backup is not None and backup.exists() and not RELEASE_MODEL_DIR.exists():
                os.replace(backup, RELEASE_MODEL_DIR)
            raise
        print("sync complete: release catalog %d apps, zip %d B, lock revision %s" % (
            len(apps), lock["bundle"]["bytes"], lock["policyRevision"]))
        print("release: %s" % RELEASE_MODEL_DIR)
        return 0
    except Exception as exc:
        print("同步失败：%s" % exc, file=sys.stderr)
        return 1
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


class HttpRequestError(Exception):
    """An authenticated loopback request failed before reaching the CLI."""
    def __init__(self, status: int, code: str, message: str) -> None:
        self.status = int(status)
        self.code = code
        self.message = message
        super().__init__(message)


def serve_board_document() -> str:
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    raw_errors = validate_policy(policy, matrix, meta)
    policy_complete = not raw_errors
    errors = _policy_errors_except_unclassified(raw_errors, policy, matrix, meta)
    if errors:
        raise ProposalError(
            ["发布策略 FAIL（先修 policy 再刷新页面）："] + ["  - " + error for error in errors],
            status=500, code="POLICY_INVALID")
    policy_sha = sha256_file(PUBLISH_POLICY_PATH)
    lock = load_publish_lock()
    _index, catalog_apps = catalog_state()
    needs_generate = False
    if policy_complete:
        drift, _plan_errors, _published, _catalog, _has_lock = sync_drift(
            policy, matrix)
        needs_generate = bool(drift)
    rows = board_rows(policy, matrix, meta, lock, catalog_apps)
    counts = {
        "active": len(rows),
        "published": sum(1 for row in rows if row["state"] == "published"),
        "inRelease": sum(1 for row in rows if row.get("inRelease")),
        "held": sum(1 for row in rows if row["state"] == "held"),
        "retired": sum(1 for row in rows if row["state"] == "retired"),
        "needsReview": sum(1 for row in rows if row["issues"]),
    }
    return render_board_html(
        matrix, policy, lock, counts, rows,
        policy_sha=policy_sha, server_mode=True,
        needs_generate=needs_generate, policy_complete=policy_complete)


def _run_sync_command(app_center: str | None) -> tuple[int, str]:
    buffer = io.StringIO()
    sync_args = argparse.Namespace(
        apply=True, dry_run=False, app_center=app_center, capture=True)
    try:
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = command_sync(sync_args)
    except Exception as exc:  # Keep the local server alive and report the failure.
        return 1, buffer.getvalue() + "\nsync exception: %s" % exc
    return int(code), buffer.getvalue()


def _sync_result_fields(policy: dict, lock: dict | None) -> dict:
    bundle = (lock or {}).get("bundle") or {}
    return {
        "revision": policy.get("revision"),
        "policySha256": sha256_file(PUBLISH_POLICY_PATH),
        "catalogApps": len((lock or {}).get("published", [])),
        "lockRevision": (lock or {}).get("policyRevision"),
        "bundleBytes": bundle.get("bytes"),
    }


def _tail_text(text: str, limit: int = 2000) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[-limit:]


class ReleaseBoardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler: type,
                 token: str, app_center: str | None = None) -> None:
        self.token = token
        self.app_center = app_center
        self.write_lock = threading.Lock()
        super().__init__(server_address, handler)


class ReleaseBoardHandler(BaseHTTPRequestHandler):
    server_version = "ReleaseBoard/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        # Never log the tokenized URL or request paths.
        return

    def _token_parts(self) -> tuple[str | None, list[str]]:
        path = urlsplit(self.path).path
        parts = path.split("/")
        if len(parts) < 2 or not parts[1]:
            return None, []
        return unquote(parts[1]), parts[2:]

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in {
            "127.0.0.1:%d" % port, "localhost:%d" % port}

    def _origin_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Origin", "") in {
            "http://127.0.0.1:%d" % port, "http://localhost:%d" % port}

    def _token_header_ok(self) -> bool:
        provided = self.headers.get("X-Release-Token", "")
        return bool(provided) and hmac.compare_digest(provided, self.server.token)

    def _api_preconditions(self, post: bool) -> None:
        if not self._host_ok():
            raise HttpRequestError(403, "BAD_HOST", "Host 必须是本机 loopback 地址")
        if not self._token_header_ok():
            raise HttpRequestError(401, "BAD_TOKEN", "缺少或错误的 X-Release-Token")
        if post:
            if not self._origin_ok():
                raise HttpRequestError(403, "BAD_ORIGIN", "Origin 必须与本机服务同源")
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                raise HttpRequestError(415, "BAD_CONTENT_TYPE", "Content-Type 必须是 application/json")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        self._send(
            status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8")

    def _send_text(self, status: int, text: str) -> None:
        self._send(status, text.encode("utf-8"), "text/plain; charset=utf-8")

    def _read_json(self) -> Any:
        length_header = self.headers.get("Content-Length")
        try:
            length = int(length_header) if length_header is not None else 0
        except ValueError:
            raise HttpRequestError(400, "BAD_LENGTH", "Content-Length 无效")
        if length < 0 or length > 1000000:
            raise HttpRequestError(413, "TOO_LARGE", "请求体过大")
        if length == 0:
            self._body_read = True
            return {}
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise HttpRequestError(400, "BAD_LENGTH", "请求体不完整")
        self._body_read = True
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HttpRequestError(400, "BAD_JSON", "请求体必须是完整 JSON")

    def _discard_unread_body(self) -> None:
        if getattr(self, "_body_read", True):
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return
        remaining = min(max(length, 0), 1000000)
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass
        self._body_read = True

    def _send_api_error(self, status: int, code: str, error: str,
                        saved: bool = False, synced: bool = False,
                        detail: str = "", revision: int | None = None,
                        policy_sha: str | None = None) -> None:
        payload = {
            "ok": False, "saved": saved, "synced": synced,
            "code": code, "error": error,
        }
        if detail:
            payload["detail"] = detail
        if revision is not None:
            payload["revision"] = revision
        if policy_sha is not None:
            payload["policySha256"] = policy_sha
        self._send_json(status, payload)

    def _state_payload(self) -> dict:
        policy = load_publish_policy()
        matrix = load_matrix()
        meta = load_meta_policy()
        raw_errors = validate_policy(policy, matrix, meta)
        complete = not raw_errors
        if complete:
            drift, _plan_errors, _published, _catalog, _has_lock = sync_drift(
                policy, matrix)
        else:
            drift = list(raw_errors)
        lock = load_publish_lock()
        payload = {
            "ok": True,
            "board": policy.get("board"),
            "policyComplete": complete,
            "needsGenerate": (not complete) or bool(drift),
            "drift": drift,
            "message": "state",
        }
        payload.update(_sync_result_fields(policy, lock))
        return payload

    def do_GET(self) -> None:
        try:
            token, rest = self._token_parts()
            if token is None or not hmac.compare_digest(token, self.server.token):
                self._send_json(404, {"ok": False, "code": "NOT_FOUND", "error": "not found"})
                return
            if not self._host_ok():
                raise HttpRequestError(403, "BAD_HOST", "Host 必须是本机 loopback 地址")
            if rest in ([], [""]):
                try:
                    document = serve_board_document()
                except ProposalError as exc:
                    self._send_text(exc.status, "\n".join(exc.messages))
                    return
                self._send(200, document.encode("utf-8"), "text/html; charset=utf-8")
                return
            if rest == ["api", "state"]:
                self._api_preconditions(post=False)
                self._send_json(200, self._state_payload())
                return
            self._send_json(404, {"ok": False, "code": "NOT_FOUND", "error": "not found"})
        except HttpRequestError as exc:
            self._send_api_error(exc.status, exc.code, exc.message)
        except Exception as exc:
            self._send_api_error(500, "INTERNAL_ERROR", "服务端内部错误：%s" % exc)

    def do_POST(self) -> None:
        self._body_read = False
        try:
            token, rest = self._token_parts()
            if token is None or not hmac.compare_digest(token, self.server.token):
                self._discard_unread_body()
                self._send_json(404, {"ok": False, "code": "NOT_FOUND", "error": "not found"})
                return
            if rest == ["api", "apply"]:
                self._api_preconditions(post=True)
                self._handle_apply(self._read_json())
                return
            if rest == ["api", "save"]:
                self._api_preconditions(post=True)
                self._handle_save(self._read_json())
                return
            if rest == ["api", "generate"]:
                self._api_preconditions(post=True)
                self._handle_generate(self._read_json())
                return
            if rest == ["api", "sync"]:
                self._api_preconditions(post=True)
                self._read_json()
                self._handle_sync()
                return
            self._discard_unread_body()
            self._send_json(404, {"ok": False, "code": "NOT_FOUND", "error": "not found"})
        except HttpRequestError as exc:
            self._discard_unread_body()
            self._send_api_error(exc.status, exc.code, exc.message)
        except Exception as exc:
            self._discard_unread_body()
            self._send_api_error(500, "INTERNAL_ERROR", "服务端内部错误：%s" % exc)

    def _save_policy_locked(self, proposal: Any) -> dict:
        raw_policy = PUBLISH_POLICY_PATH.read_bytes()
        policy_sha = hashlib.sha256(raw_policy).hexdigest()
        policy = json.loads(raw_policy.decode("utf-8"))
        matrix = load_matrix()
        meta = load_meta_policy()
        new_policy, changed, _changes = prepare_proposal(
            proposal, matrix, meta, policy, current_sha=policy_sha)
        if changed == 0:
            return {
                "ok": True, "saved": False, "synced": False,
                "revision": policy.get("revision"), "policySha256": policy_sha,
                "changed": 0, "message": "no effective changes; nothing written",
            }
        if sha256_file(PUBLISH_POLICY_PATH) != policy_sha:
            raise ProposalError(
                ["proposal 已过期：publish-policy.json 在写入前已变化；请刷新页面"],
                status=409, code="STALE_PROPOSAL")
        write_json(PUBLISH_POLICY_PATH, new_policy)
        return {
            "ok": True, "saved": True, "synced": False,
            "revision": new_policy["revision"],
            "policySha256": sha256_file(PUBLISH_POLICY_PATH),
            "changed": changed, "needsGenerate": True,
            "message": "policy saved; dist not generated",
        }

    def _check_generate_base(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            raise ProposalError(
                ["generate 请求必须是 JSON 对象"], code="INVALID_REQUEST")
        policy = load_publish_policy()
        current_sha = sha256_file(PUBLISH_POLICY_PATH)
        if payload.get("baseRevision") != policy.get("revision"):
            raise ProposalError(
                ["离线包生成已过期：baseRevision=%r 当前 revision=%r；请刷新页面"
                 % (payload.get("baseRevision"), policy.get("revision"))],
                status=409, code="STALE_POLICY")
        expected_sha = str(payload.get("basePolicySha256", "")).lower()
        if expected_sha != current_sha.lower():
            raise ProposalError(
                ["离线包生成已过期：basePolicySha256 与当前 publish-policy.json 不一致；请刷新页面"],
                status=409, code="STALE_POLICY")

    def _generate_locked(self) -> tuple[int, str, dict | None]:
        code, output = _run_sync_command(self.server.app_center)
        if code != 0:
            return code, output, None
        policy = load_publish_policy()
        lock = load_publish_lock()
        payload = {
            "ok": True, "saved": False, "synced": True,
            "needsGenerate": False, "message": "sync complete",
        }
        payload.update(_sync_result_fields(policy, lock))
        return 0, output, payload

    def _handle_save(self, proposal: Any) -> None:
        try:
            with self.server.write_lock:
                payload = self._save_policy_locked(proposal)
            self._send_json(200, payload)
        except ProposalError as exc:
            self._send_api_error(exc.status, exc.code, "; ".join(exc.messages))
        except (OSError, ValueError) as exc:
            self._send_api_error(500, "SAVE_FAILED", "保存失败：%s" % exc)

    def _handle_apply(self, proposal: Any) -> None:
        try:
            with self.server.write_lock:
                saved = self._save_policy_locked(proposal)
                if not saved["saved"]:
                    self._send_json(200, saved)
                    return
                code, output, generated = self._generate_locked()
                if code != 0:
                    self._send_api_error(
                        500, "SYNC_FAILED",
                        "policy 已保存，但 sync 失败（exit %s）；dist 未确认同步" % code,
                        saved=True, synced=False, detail=_tail_text(output),
                        revision=saved["revision"], policy_sha=saved["policySha256"])
                    return
                payload = dict(generated or {})
                payload.update({
                    "ok": True, "saved": True, "synced": True,
                    "changed": saved["changed"], "message": "saved and synced",
                })
                self._send_json(200, payload)
        except ProposalError as exc:
            self._send_api_error(exc.status, exc.code, "; ".join(exc.messages))
        except (OSError, ValueError) as exc:
            self._send_api_error(500, "APPLY_FAILED", "保存失败：%s" % exc)

    def _handle_generate(self, payload: Any) -> None:
        try:
            with self.server.write_lock:
                self._check_generate_base(payload)
                code, output, generated = self._generate_locked()
                if code != 0:
                    self._send_api_error(
                        500, "SYNC_FAILED", "sync 失败（exit %s）" % code,
                        saved=False, synced=False, detail=_tail_text(output))
                    return
                self._send_json(200, generated or {})
        except ProposalError as exc:
            self._send_api_error(exc.status, exc.code, "; ".join(exc.messages))
        except (OSError, ValueError) as exc:
            self._send_api_error(500, "SYNC_FAILED", "sync 失败：%s" % exc)

    def _handle_sync(self) -> None:
        try:
            with self.server.write_lock:
                code, output, generated = self._generate_locked()
                if code != 0:
                    self._send_api_error(
                        500, "SYNC_FAILED", "sync 失败（exit %s）" % code,
                        saved=False, synced=False, detail=_tail_text(output))
                    return
                self._send_json(200, generated or {})
        except (OSError, ValueError) as exc:
            self._send_api_error(500, "SYNC_FAILED", "sync 失败：%s" % exc)


def command_serve(args: argparse.Namespace) -> int:
    if args.port < 0 or args.port > 65535:
        print("--port 必须在 0..65535", file=sys.stderr)
        return 2
    token = secrets.token_urlsafe(32)
    try:
        server = ReleaseBoardServer(
            ("127.0.0.1", args.port), ReleaseBoardHandler, token, args.app_center)
    except OSError as exc:
        print("无法监听 127.0.0.1:%s：%s" % (args.port, exc), file=sys.stderr)
        return 2
    port = server.server_address[1]
    url = "http://127.0.0.1:%d/%s/" % (port, token)
    print("本机发布看板服务已启动（仅 127.0.0.1，Ctrl+C 停止）：")
    print(url)
    if args.open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\n服务已停止")
    finally:
        server.server_close()
    return 0


def command_log(args: argparse.Namespace) -> int:
    rels = [
        PUBLISH_POLICY_PATH.relative_to(REPO_ROOT).as_posix(),
        PUBLISH_LOCK_PATH.relative_to(REPO_ROOT).as_posix(),
    ]
    proc = subprocess.run(
        ["git", "log", "-n", str(args.last), "--oneline", "--", *rels],
        cwd=str(REPO_ROOT), capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stderr.strip() or "git log 失败", file=sys.stderr)
        return 1
    print(proc.stdout.rstrip() or "no commits yet for publish-policy/publish-lock")
    return 0


def _gc_size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(child.stat().st_size for child in path.rglob("*") if child.is_file())


def offline_root_migration_plan(
        dist_dir: Path | None = None,
        history_dir: Path | None = None,
        archive_dir: Path | None = None,
    ) -> tuple[list[dict], list[Path]]:
    """Plan moving legacy offline-apps root artifacts; current release is never touched."""
    root = Path(dist_dir or DIST_DIR)
    history = Path(history_dir or HISTORY_DIR)
    archive = Path(archive_dir or ARCHIVE_DIR)
    if not root.is_dir():
        return [], []
    allowed = {"README.txt", "release", "history"}
    moves: list[dict] = []
    unknown: list[Path] = []
    for path in sorted(root.iterdir(), key=lambda item: item.name):
        name = path.name
        if name in allowed:
            continue
        if path.is_dir() and re.fullmatch(r"catalog\.pre-meta-.+", name):
            kind, target = "catalog-backup", history / "catalog-backups" / name
        elif path.is_file() and re.fullmatch(r"lsdk-offline\.pre-meta-.+\.zip", name):
            kind, target = "bundle-backup", history / "bundle-backups" / name
        elif path.is_file() and re.fullmatch(r"catalog-index\.pre-.+\.json", name):
            kind, target = "index-backup", history / "index-backups" / name
        elif path.is_dir() and re.fullmatch(r"factory-default-.+", name):
            kind, target = "factory-archive", archive / name
        else:
            unknown.append(path)
            continue
        moves.append({
            "kind": kind,
            "source": path,
            "target": target,
            "is_dir": path.is_dir(),
            "bytes": _gc_size(path),
        })
    return moves, unknown


def gc_candidates(dist_dir: Path | None = None, keep_last: int = 1) -> list[dict]:
    """Select old generated backups under dist/offline-apps; never current files."""
    if dist_dir is None:
        dist_dir = DIST_DIR
    root = Path(dist_dir).resolve()
    if not root.is_dir():
        return []
    groups = [
        ("catalog-backup", sorted(
            (path for path in root.iterdir()
             if path.is_dir() and re.fullmatch(r"catalog\.pre-meta-.+", path.name)),
            key=lambda path: path.name), True),
        ("zip-backup", sorted(
            (path for path in root.iterdir()
             if path.is_file() and re.fullmatch(r"lsdk-offline\.pre-meta-.+\.zip", path.name)),
            key=lambda path: path.name), False),
        ("index-backup", sorted(
            (path for path in root.iterdir()
             if path.is_file() and re.fullmatch(r"catalog-index\.pre-.+\.json", path.name)),
            key=lambda path: path.name), False),
    ]
    history = root / "history"
    model_history = history / RELEASE_MODEL
    for kind, folder, pattern, is_dir in (
        ("history-catalog-backup", history / "catalog-backups", r"catalog\.pre-meta-.+", True),
        ("history-bundle-backup", history / "bundle-backups", r"lsdk-offline\.pre-meta-.+\.zip", False),
        ("history-index-backup", history / "index-backups", r"catalog-index\.pre-.+\.json", False),
    ):
        if folder.is_dir():
            groups.append((
                kind,
                sorted(
                    (path for path in folder.iterdir()
                     if (path.is_dir() if is_dir else path.is_file())
                     and re.fullmatch(pattern, path.name)),
                    key=lambda path: path.name),
                is_dir))
    if model_history.is_dir():
        groups.append((
            "release-backup",
            sorted(
                (path for path in model_history.iterdir()
                 if path.is_dir() and re.fullmatch(r"release\.pre-meta-.+", path.name)),
                key=lambda path: path.name),
            True))
    if history.is_dir():
        groups.append((
            "legacy-release-backup",
            sorted(
                (path for path in history.iterdir()
                 if path.is_dir() and re.fullmatch(r"release\.pre-meta-.+", path.name)),
                key=lambda path: path.name),
            True))
    candidates: list[dict] = []
    for kind, paths, is_dir in groups:
        if keep_last > 0:
            paths = paths[:-keep_last]
        for path in paths:
            candidates.append({
                "kind": kind,
                "path": path,
                "is_dir": is_dir,
                "bytes": _gc_size(path),
            })
    return candidates


def command_gc(args: argparse.Namespace) -> int:
    if args.keep_last < 0:
        print("--keep-last 不能为负数", file=sys.stderr)
        return 2
    candidates = gc_candidates(keep_last=args.keep_last)
    if not candidates:
        print("没有可清理的旧 catalog/zip/index 备份（keep-last=%d）" % args.keep_last)
        return 0
    total = sum(item["bytes"] for item in candidates)
    print("gc candidates（keep-last=%d，当前 release/catalog/zip/factory 永不删除）:" % args.keep_last)
    for item in candidates:
        print("  %-16s %-65s %s" % (
            item["kind"], item["path"].name, "{:,} B".format(item["bytes"])))
    print("total: %d item(s), %s B" % (len(candidates), "{:,}".format(total)))
    if not args.apply:
        print("preview only; 加 --apply --confirm 才删除上述备份")
        return 0
    if not args.confirm:
        print("gc --apply 需要再给 --confirm；本次未删除任何文件", file=sys.stderr)
        return 2
    root = DIST_DIR.resolve()
    history = (DIST_DIR / "history").resolve()
    model_history = (DIST_DIR / "history" / RELEASE_MODEL).resolve()
    catalog_backups = (history / "catalog-backups").resolve()
    bundle_backups = (history / "bundle-backups").resolve()
    index_backups = (history / "index-backups").resolve()
    deleted = 0
    for item in candidates:
        path = Path(item["path"])
        # Re-check both name and parent immediately before the destructive step.
        valid_dir = path.is_dir() and re.fullmatch(r"catalog\.pre-meta-.+", path.name)
        valid_file = path.is_file() and (
            re.fullmatch(r"lsdk-offline\.pre-meta-.+\.zip", path.name) or
            re.fullmatch(r"catalog-index\.pre-.+\.json", path.name))
        valid_release_dir = (
            path.is_dir() and path.parent.resolve() in (history, model_history) and
            re.fullmatch(r"release\.pre-meta-.+", path.name))
        parent = path.parent.resolve()
        valid_catalog_history = (
            parent == catalog_backups and path.is_dir() and
            re.fullmatch(r"catalog\.pre-meta-.+", path.name))
        valid_bundle_history = (
            parent == bundle_backups and path.is_file() and
            re.fullmatch(r"lsdk-offline\.pre-meta-.+\.zip", path.name))
        valid_index_history = (
            parent == index_backups and path.is_file() and
            re.fullmatch(r"catalog-index\.pre-.+\.json", path.name))
        if ((parent != root or not (valid_dir or valid_file))
                and not valid_release_dir
                and not (valid_catalog_history or valid_bundle_history or valid_index_history)):
            print("拒绝删除不在白名单的路径：%s" % path, file=sys.stderr)
            return 1
        if item["is_dir"]:
            shutil.rmtree(path)
        else:
            path.unlink()
        deleted += 1
    print("gc deleted %d item(s), %s B" % (deleted, "{:,}".format(total)))
    return 0


def command_migrate_release(args: argparse.Namespace) -> int:
    """Move legacy root catalog/zip into history; never delete them."""
    legacy = [
        (DIST_DIR / "catalog", "catalog"),
        (DIST_DIR / "lsdk-offline.zip", "lsdk-offline.zip"),
    ]
    existing = [(path, name) for path, name in legacy if path.exists()]
    if not existing:
        print("没有旧根 catalog/lsdk-offline.zip 需要迁移")
        return 0
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    errors = validate_policy(policy, matrix, meta)
    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    drift, _plan_errors, _published, _catalog, _has_lock = sync_drift(
        policy, matrix)
    if drift:
        print("release 尚未与 policy/lock 一致，先运行 sync --apply 再迁移：", file=sys.stderr)
        for error in drift:
            print("  - " + error, file=sys.stderr)
        return 1
    destination = HISTORY_DIR / ("legacy-" + _release_stamp())
    print("migrate-release: 旧根路径 -> %s" % destination)
    for path, name in existing:
        print("  %s -> %s" % (path, destination / name))
    if not args.apply:
        print("preview only; 加 --apply --confirm 才移动（保留在 history，不删除）")
        return 0
    if not args.confirm:
        print("migrate-release --apply 需要再给 --confirm；本次未移动任何文件", file=sys.stderr)
        return 2
    destination.mkdir(parents=True, exist_ok=False)
    moved: list[tuple[Path, Path]] = []
    try:
        for path, name in existing:
            target = destination / name
            os.replace(path, target)
            moved.append((path, target))
    except Exception as exc:
        for original, target in reversed(moved):
            if target.exists() and not original.exists():
                os.replace(target, original)
        print("迁移失败，已回滚：%s" % exc, file=sys.stderr)
        return 1
    print("migrated legacy paths to %s" % destination)
    print("请把 app-center 目录源更新为 %s（或 zip 为 %s）" % (
        CATALOG_DIR, BUNDLE_PATH))
    return 0


def command_migrate_release_model(args: argparse.Namespace) -> int:
    """Move flat release files and flat release backups into the model layout."""
    flat_names = (
        "catalog", "lsdk-offline.zip", "release-manifest.json",
        "SHA256SUMS", "README.txt",
    )
    flat = [
        (RELEASE_DIR / name, name)
        for name in flat_names
        if (RELEASE_DIR / name).exists()
    ]
    legacy_release_backups = sorted(
        path for path in HISTORY_DIR.glob("release.pre-meta-*")
        if path.is_dir()) if HISTORY_DIR.is_dir() else []
    if not flat and not legacy_release_backups:
        print("没有 flat release 需要迁移")
        return 0
    matrix = load_matrix()
    meta = load_meta_policy()
    policy = load_publish_policy()
    errors = validate_policy(policy, matrix, meta)
    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        return 1
    drift, _plan_errors, _published, _catalog, _has_lock = sync_drift(
        policy, matrix)
    if drift or not (RELEASE_MODEL_DIR / "catalog" / "index.json").is_file():
        print("型号 release 尚未构建或尚未与 policy/lock 一致，先运行 sync --apply：", file=sys.stderr)
        for error in drift:
            print("  - " + error, file=sys.stderr)
        return 1
    destination = HISTORY_DIR / ("legacy-flat-release-" + _release_stamp())
    print("migrate-release-model: flat release -> %s" % destination)
    for path, name in flat:
        print("  %s -> %s" % (path, destination / name))
    for path in legacy_release_backups:
        print("  %s -> %s" % (path, MODEL_HISTORY_DIR / path.name))
    if not args.apply:
        print("preview only; 加 --apply --confirm 才移动（保留在 history，不删除）")
        return 0
    if not args.confirm:
        print("migrate-release-model --apply 需要再给 --confirm；本次未移动任何文件", file=sys.stderr)
        return 2
    destination.mkdir(parents=True, exist_ok=False)
    MODEL_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    try:
        for path, name in flat:
            target = destination / name
            os.replace(path, target)
            moved.append((path, target))
        for path in legacy_release_backups:
            target = MODEL_HISTORY_DIR / path.name
            if target.exists():
                raise FileExistsError("目标备份已存在：%s" % target)
            os.replace(path, target)
            moved.append((path, target))
    except Exception as exc:
        for original, target in reversed(moved):
            if target.exists() and not original.exists():
                original.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, original)
        print("型号 release 迁移失败，已回滚：%s" % exc, file=sys.stderr)
        return 1
    print("migrated flat release to %s" % destination)
    print("请把 app-center 目录源更新为 %s（或 zip 为 %s）" % (
        CATALOG_DIR, BUNDLE_PATH))
    return 0


def command_migrate_offline_root(args: argparse.Namespace) -> int:
    """Move old root backups/archives into history/ or dist/archive; keep current release untouched."""
    moves, unknown = offline_root_migration_plan()
    conflicts = [item for item in moves if item["target"].exists()]
    if not moves and not unknown:
        print("offline-apps 根已整洁，无需迁移")
        return 0
    if unknown:
        print("存在不在迁移白名单的条目，未移动任何文件：", file=sys.stderr)
        for path in unknown:
            print("  UNKNOWN %s" % path, file=sys.stderr)
        return 1
    if conflicts:
        print("存在目标冲突，未移动任何文件：", file=sys.stderr)
        for item in conflicts:
            print("  CONFLICT %s -> %s" % (item["source"], item["target"]), file=sys.stderr)
        return 1
    print("migrate-offline-root: 将整理 %d 项（release/ 与根 README 不动）" % len(moves))
    for item in moves:
        print("  %-16s %s -> %s" % (
            item["kind"],
            item["source"].relative_to(DIST_DIR).as_posix(),
            item["target"].relative_to(DIST_DIR.parent).as_posix(),
        ))
    print("release 保持不变：%s" % RELEASE_MODEL_DIR)
    if not args.apply:
        print("preview only; 加 --apply --confirm 才移动（仅目录整理，不重建发布物）")
        return 0
    if not args.confirm:
        print("migrate-offline-root --apply 需要再给 --confirm；本次未移动任何文件", file=sys.stderr)
        return 2
    moved: list[tuple[Path, Path]] = []
    try:
        for item in moves:
            target = item["target"]
            if target.exists():
                raise FileExistsError("目标已存在：%s" % target)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(item["source"], target)
            moved.append((item["source"], target))
    except Exception as exc:
        for original, target in reversed(moved):
            if target.exists() and not original.exists():
                original.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, original)
        print("offline-apps 根迁移失败，已回滚：%s" % exc, file=sys.stderr)
        return 1
    print("migrated %d offline root item(s); release 未改动" % len(moved))
    return 0


def command_rollback(args: argparse.Namespace) -> int:
    old = _git_show_policy(args.to_ref)
    matrix = load_matrix()
    meta = load_meta_policy()
    errors = validate_policy(old, matrix, meta)
    if errors:
        for error in errors:
            print("FAIL: " + error, file=sys.stderr)
        print("旧版本策略与当前活动 ID 不兼容，不能直接回滚", file=sys.stderr)
        return 1
    current = load_publish_policy()
    before_entries = current.get("entries", {})
    after_entries = old.get("entries", {})
    for identifier in sorted(set(before_entries) | set(after_entries)):
        before = before_entries.get(identifier, {})
        after = after_entries.get(identifier, {})
        if before != after:
            _print_policy_change(identifier, before, after)
    if before_entries == after_entries and current.get("yanked") == old.get("yanked"):
        print("policy entries 与 %s 相同，无需回滚" % args.to_ref)
        return 0
    if not args.apply:
        print("preview only; 加 --apply 恢复 %s 的 entries（revision 递增，不降级历史号）" % args.to_ref)
        return 0
    old["revision"] = int(current.get("revision", 0)) + 1
    old["updatedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
    write_json(PUBLISH_POLICY_PATH, old)
    print("rollback written revision %s；再运行 sync --dry-run / sync --apply 更新 dist" % old["revision"])
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="校验发布策略与 activity 完整性")
    check.set_defaults(func=command_check)
    listing = sub.add_parser("list", help="按状态列出所有活动 ID")
    listing.add_argument("--state", choices=STATES)
    listing.set_defaults(func=command_list)
    board = sub.add_parser("board", help="只读聚合视图：状态/版本/包/docs/lock 问题一屏看")
    board.add_argument("--state", choices=STATES)
    board.add_argument("--needs-review", action="store_true",
                       help="只显示有缺失/漂移/yanked/未分类问题的 ID")
    board.add_argument("--json", action="store_true")
    board.add_argument("--html", nargs="?", const="out/release-board.html", metavar="PATH",
                       help="生成自包含只读 HTML 看板（默认 out/release-board.html；- 为 stdout）")
    board.set_defaults(func=command_board)
    proposal = sub.add_parser("proposal-apply",
                              help="校验 HTML 草稿 proposal；默认预览，--apply 写入 policy")
    proposal.add_argument("file")
    proposal.add_argument("--apply", action="store_true")
    proposal.set_defaults(func=command_proposal_apply)
    manual_add = sub.add_parser(
        "manual-add", help="登记第三方/出厂 manual app（默认预览；默认 held）")
    manual_add.add_argument("--id", required=True)
    manual_add.add_argument("--version", required=True)
    manual_add.add_argument("--binpkg", required=True)
    manual_add.add_argument("--docs", required=True)
    manual_add.add_argument("--cover")
    manual_add.add_argument("--publisher", default="")
    manual_add.add_argument("--license", default="")
    manual_add.add_argument("--source-kind", choices=("third-party", "factory"),
                            default="third-party")
    manual_add.add_argument("--variant", default="")
    manual_add.add_argument("--board", default=None)
    manual_add.add_argument("--modem", required=True)
    manual_add.add_argument("--modem-pkg", required=True)
    manual_add.add_argument("--upgrade-factory", action="store_true",
                            help="登记 app.factory 的较新 V02 候选，保留当前发布版本")
    manual_add.add_argument("--expected-sha256", help="预期候选 binpkg SHA-256")
    manual_add.add_argument("--apply", action="store_true")
    manual_add.set_defaults(func=command_manual_add)
    manual_list = sub.add_parser("manual-list", help="列出手动登记的 manual app")
    manual_list.set_defaults(func=command_manual_list)
    manual_verify = sub.add_parser(
        "manual-verify", help="校验 manual-assets / binpkg / docs / manualIds / policy")
    manual_verify.set_defaults(func=command_manual_verify)
    show = sub.add_parser("show", help="查看一个 ID 的状态、版本、包与来源")
    show.add_argument("id")
    show.set_defaults(func=command_show)
    status = sub.add_parser("status", help="对比 policy / catalog / lock 是否有一致性漂移")
    status.set_defaults(func=command_status)
    release = sub.add_parser("release", help="正式 release 的状态与产物校验")
    release_sub = release.add_subparsers(dest="release_command", required=True)
    release_status = release_sub.add_parser(
        "status", help="只读显示验证源、策略、lock、release 与阻断项")
    release_status.add_argument("--json", action="store_true")
    release_status.set_defaults(func=command_release_status)
    release_verify = release_sub.add_parser(
        "verify", help="校验 release manifest、SHA256SUMS、包哈希、源与 lock")
    release_verify.add_argument("--json", action="store_true")
    release_verify.set_defaults(func=command_release_verify)
    hold = sub.add_parser("hold", help="暂不发布（不删 matrix / docs / 源码）")
    hold.add_argument("id")
    hold.add_argument("--reason", default="")
    hold.add_argument("--apply", action="store_true")
    hold.set_defaults(func=command_hold)
    publish = sub.add_parser("publish", help="恢复发布；可指定 --version")
    publish.add_argument("id")
    publish.add_argument("--version")
    publish.add_argument("--apply", action="store_true")
    publish.set_defaults(func=command_publish)
    pin = sub.add_parser("pin", help="发布并锁定某版本")
    pin.add_argument("id")
    pin.add_argument("version")
    pin.add_argument("--apply", action="store_true")
    pin.set_defaults(func=command_pin)
    yank = sub.add_parser("yank", help="撤回某版本（不删除文件）")
    yank.add_argument("id")
    yank.add_argument("version")
    yank.add_argument("--reason", default="")
    yank.add_argument("--apply", action="store_true")
    yank.set_defaults(func=command_yank)
    retire = sub.add_parser("retire", help="永久退役一个 ID（需 --confirm）")
    retire.add_argument("id")
    retire.add_argument("--reason", default="")
    retire.add_argument("--confirm", action="store_true")
    retire.add_argument("--apply", action="store_true")
    retire.set_defaults(func=command_retire)
    plan = sub.add_parser("build-plan", help="只打印 published 的 matrix 构建命令")
    plan.set_defaults(func=command_build_plan)
    diff = sub.add_parser("diff", help="对比 policy 与 catalog 或 --from 指定 git 版本")
    diff.add_argument("--from", dest="from_ref")
    diff.set_defaults(func=command_diff)
    sync = sub.add_parser("sync", help="重建 catalog + zip 并写 lock（默认预览）")
    sync.add_argument("--apply", action="store_true")
    sync.add_argument("--dry-run", action="store_true")
    sync.add_argument("--app-center")
    sync.set_defaults(func=command_sync)
    serve = sub.add_parser(
        "serve", help="本机 127.0.0.1 管理页：保存策略 / 生成离线应用包（policy + sync）")
    serve.add_argument("--port", type=int, default=0,
                       help="监听端口；默认 0 由系统分配，仅绑定 127.0.0.1")
    serve.add_argument("--open", dest="open_browser", action="store_true",
                       help="启动后尝试打开本机浏览器")
    serve.add_argument("--app-center")
    serve.set_defaults(func=command_serve)
    log = sub.add_parser("log", help="查看 policy/lock 的 git 提交历史")
    log.add_argument("--last", type=int, default=10)
    log.set_defaults(func=command_log)
    rollback = sub.add_parser("rollback", help="从 git 版本恢复 publish-policy（默认预览）")
    rollback.add_argument("--to", dest="to_ref", required=True)
    rollback.add_argument("--apply", action="store_true")
    rollback.set_defaults(func=command_rollback)
    gc = sub.add_parser("gc", help="列出/清理旧 catalog、zip、index 备份（默认 dry-run）")
    gc.add_argument("--apply", action="store_true")
    gc.add_argument("--confirm", action="store_true")
    gc.add_argument("--keep-last", type=int, default=1)
    gc.add_argument("--dry-run", action="store_true")
    gc.set_defaults(func=command_gc)
    migrate = sub.add_parser(
        "migrate-release",
        help="将旧根 catalog/lsdk-offline.zip 移入 history（默认预览，需 --apply --confirm）")
    migrate.add_argument("--apply", action="store_true")
    migrate.add_argument("--confirm", action="store_true")
    migrate.set_defaults(func=command_migrate_release)
    migrate_model = sub.add_parser(
        "migrate-release-model",
        help="将 flat release/备份移入 release/<model>/ 与 history/<model>/（默认预览）")
    migrate_model.add_argument("--apply", action="store_true")
    migrate_model.add_argument("--confirm", action="store_true")
    migrate_model.set_defaults(func=command_migrate_release_model)
    migrate_root = sub.add_parser(
        "migrate-offline-root",
        help="将 offline-apps 旧根备份/整机归档移入 history/ 与 dist/archive（默认预览）")
    migrate_root.add_argument("--apply", action="store_true")
    migrate_root.add_argument("--confirm", action="store_true")
    migrate_root.add_argument("--dry-run", action="store_true")
    migrate_root.set_defaults(func=command_migrate_offline_root)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "dry_run", False) and getattr(args, "apply", False):
        parser.error("--apply 与 --dry-run 不能同时使用")
    try:
        return int(args.func(args))
    except FileNotFoundError as exc:
        print("缺少文件：%s" % exc, file=sys.stderr)
        return 2
    except (ValueError, json.JSONDecodeError) as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
