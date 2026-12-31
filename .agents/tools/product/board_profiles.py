#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Source-checked selectable board targets for product and wish workflows."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import re

ROOT = Path(__file__).resolve().parents[3]
CATALOG = ".agents/tools/product/board_profiles.json"
SCHEMA = "lsdk-board-catalog/1"
TARGET_ID_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")


class BoardProfileError(ValueError):
    """The selected target is missing, stale or inconsistent with source facts."""


def _read(root, relative):
    if (not isinstance(relative, str) or not relative or "\\" in relative or
            PureWindowsPath(relative).drive or Path(relative).is_absolute() or
            any(part in ("", ".", "..") for part in PurePosixPath(relative).parts)):
        raise BoardProfileError("board profile source path is unsafe")
    path = (Path(root).resolve() / Path(relative)).resolve()
    if not path.is_relative_to(Path(root).resolve()) or not path.is_file() or path.is_symlink():
        raise BoardProfileError("board profile source is missing or unsafe: " + relative)
    return path.read_bytes()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _document(root):
    try:
        data = json.loads(_read(root, CATALOG).decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise BoardProfileError("board target catalog is invalid JSON") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("targets"), list):
        raise BoardProfileError("board target catalog schema is unknown")
    return data


def _source_facts(root, profile):
    paths = profile.get("sources")
    if not isinstance(paths, list) or not paths or len(set(paths)) != len(paths):
        raise BoardProfileError("board target must declare unique source files")
    records = [{"path": path, "sha256": _sha(_read(root, path))} for path in sorted(paths)]
    profile_bytes = json.dumps(profile, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")
    identity = {"profile": json.loads(profile_bytes), "sources": records}
    digest = _sha(json.dumps(identity, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8"))
    return records, digest


def _validate(root, profile):
    required = {"target_id", "project", "platform", "variant", "title", "modem",
                "modem_pkg", "build_switches", "identity_spec", "support_level", "sources"}
    if not isinstance(profile, dict) or set(profile) != required:
        raise BoardProfileError("board target profile has unsupported or missing fields")
    for field in ("target_id", "project", "platform", "variant", "modem", "modem_pkg"):
        if not isinstance(profile.get(field), str) or not TOKEN_RE.fullmatch(profile[field]):
            raise BoardProfileError("board target field is invalid: " + field)
    if not TARGET_ID_RE.fullmatch(profile["target_id"]):
        raise BoardProfileError("board target ID is invalid")
    if not isinstance(profile.get("title"), str) or not profile["title"].strip():
        raise BoardProfileError("board target title is missing")
    if profile.get("support_level") != "build_ready":
        raise BoardProfileError("target is not selectable for executable plans")
    switches = profile.get("build_switches")
    if not isinstance(switches, dict) or any(
            not isinstance(key, str) or not TOKEN_RE.fullmatch(key) or
            not isinstance(value, str) or value not in ("0", "1", "y", "n")
            for key, value in switches.items()):
        raise BoardProfileError("board build switches must be a fixed string map")
    if profile["identity_spec"] not in profile["sources"]:
        raise BoardProfileError("identity spec must be pinned as a profile source")

    source_data = {path: _read(root, path).decode("utf-8", errors="replace")
                   for path in profile["sources"]}
    board_doc = source_data.get("examples/%s/AGENTS.md" % profile["project"])
    if board_doc is None:
        raise BoardProfileError("target project has no board AGENTS.md source")
    row = re.compile(r"\|\s*" + re.escape(profile["variant"]) + r"\s*\|\s*`" +
                     re.escape(profile["modem"]) + r"`\s*\|\s*`" +
                     re.escape(profile["modem_pkg"]) + r"`\s*\|")
    if not row.search(board_doc):
        raise BoardProfileError("board source does not confirm target variant/modem/package")

    mapping = source_data.get("rules/Makefile.modem", "")
    supported = re.search(r"^" + re.escape(profile["modem_pkg"]) +
                          r"_SUPPORT_MODEMS\s*:=([^\n]+)", mapping, re.M)
    if not supported or profile["modem"] not in supported.group(1).split():
        raise BoardProfileError("modem and modem package are not paired in rules/Makefile.modem")

    config = source_data.get("examples/%s/config" % profile["project"], "")
    makefile = source_data.get("examples/%s/Makefile" % profile["project"], "")
    for key, value in switches.items():
        default = re.search(r"^" + re.escape(key) + r"\s*\?=\s*(\S+)", config, re.M)
        if not default:
            raise BoardProfileError("board config does not declare switch: " + key)
        if default.group(1) != value and not re.search(
                r"CFLAGS_DEFS\s*\+=\s*-D" + re.escape(key) + r"=\$\(" +
                re.escape(key) + r"\)", makefile):
            raise BoardProfileError("board makefile does not propagate switch: " + key)

    identity = json.loads(source_data[profile["identity_spec"]])
    checks = identity.get("checks") if isinstance(identity, dict) else None
    ati = [item for item in checks or [] if item.get("command") == "ATI"]
    cgmr = [item for item in checks or [] if item.get("command") == "AT+CGMR"]
    if (not ati or not any(profile["modem"] in item.get("expect", []) for item in ati) or
            not cgmr or not any(any(value.startswith(profile["modem_pkg"] + "_")
                                    for value in item.get("expect", [])) for item in cgmr)):
        raise BoardProfileError("identity spec does not match board modem/package")
    records, digest = _source_facts(root, profile)
    return dict(profile, source_facts=records, profile_sha256=digest)


def list_targets(root=ROOT):
    """Return validated selectable targets in catalog order."""
    document = _document(root)
    seen = set()
    result = []
    for profile in document["targets"]:
        if not isinstance(profile, dict) or profile.get("target_id") in seen:
            raise BoardProfileError("board target IDs must be unique")
        seen.add(profile.get("target_id"))
        result.append(_validate(root, profile))
    return result


def get_target(root, target_id):
    matches = [item for item in list_targets(root) if item["target_id"] == target_id]
    if len(matches) != 1:
        raise BoardProfileError("target is not currently selectable: " + str(target_id))
    return matches[0]


def referenced_sources(root=ROOT):
    """List catalog and profile fact files, useful to validators and fixtures."""
    document = _document(root)
    paths = {CATALOG}
    for profile in document["targets"]:
        if isinstance(profile, dict) and isinstance(profile.get("sources"), list):
            paths.update(path for path in profile["sources"] if isinstance(path, str))
    return sorted(paths)


def resolve_selection(root, board):
    """Resolve an explicit confirmed request to one source-checked target."""
    if not isinstance(board, dict) or board.get("confirmed") is not True:
        return None
    target_id = board.get("target_id")
    targets = list_targets(root)
    if target_id:
        profile = next((item for item in targets if item["target_id"] == target_id), None)
        if profile is None:
            raise BoardProfileError("target is not currently selectable: " + str(target_id))
    else:
        matches = [item for item in targets if all(
            board.get(key) == item.get(key) for key in ("project", "modem", "modem_pkg"))]
        if len(matches) != 1:
            raise BoardProfileError("explicit project/modem/package does not identify one supported board target")
        profile = matches[0]
    for key in ("project", "modem", "modem_pkg"):
        if key in board and board[key] != profile[key]:
            raise BoardProfileError("selected target conflicts with " + key)
    for key in ("build_switches",):
        if key in board and board[key] != profile[key]:
            raise BoardProfileError("selected target conflicts with " + key)
    return dict(profile, confirmed=True)
