#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描、校验并投影源码目录里的 DSH 应用中心说明。

唯一文案来源是：
    <project>/app/src/<source>/docs/store/<app-id>.md
    <project>/demo/src/<source>/docs/store/<app-id>.md
    <project>/docs/store/<manual-id>.md（仅 policy.json.manualIds 中的 manual app）

上架 ID 来自 ``tools/pack/matrix.json`` 的 ``artifacts[].id`` 与本目录
``policy.json`` 的 ``manualIds``。历史 catalog-only 项只能出现在
``policy.json.historical`` 中，不能回流到活动清单。

用法：
    python scan.py --check
    python scan.py --check --json
    python scan.py --check --catalog <dist/offline-apps/catalog/index.json>

退出码：0 通过（warning 不阻断；加 --strict 才阻断），1 校验失败，2 输入错误。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

CATEGORIES = (
    "显示与 UI",
    "音频",
    "传感器与输入",
    "电池与电源",
    "存储与升级",
    "网络与定位",
    "游戏与演示",
    "应用",
    "其它",
)
REQUIRED_FIELDS = ("id", "name", "summary", "category")
ALLOWED_FIELDS = tuple(REQUIRED_FIELDS) + ("tags", "publisher")
FORBIDDEN_FIELDS = ("verified", "trust", "capabilities", "sha256", "version")
REQUIRED_SECTIONS = ("玩法", "预期", "依赖", "适合")
OPTIONAL_SECTIONS = ("备注",)
ALL_SECTIONS = REQUIRED_SECTIONS + OPTIONAL_SECTIONS
NAME_MAX = 24
SUMMARY_MAX = 40
TAGS_MAX = 6
DOC_DIR = "store"
LEGACY_DOC_DIR = "app-center"
APP_ID_RE = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9][a-z0-9_-]*)+$")
FIELD_LINE_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$")
HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
STEP_RE = re.compile(r"^(\d+)[.．、)]\s+(.+)$")
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\n]+)\)")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
UNTESTED_RE = re.compile(r"未实测|待实测|未上板|未复测")
POSITIVE_RE = re.compile(r"已实测|实测通过|实测正常|真机通过|复测通过")


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (AttributeError, ValueError):
                pass


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _unquote(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
        return text[1:-1]
    return text


def _split_tags(raw: str) -> tuple[list[str], str | None]:
    if raw.strip() == "":
        return [], None
    parts = [part.strip() for part in re.split(r"[,，]", raw)]
    if any(not part for part in parts):
        return [], "tags 含空项"
    return parts, None


def _relative_link_target(raw_target: str) -> str | None:
    """返回相对路径；URL / 页内锚点返回 None；绝对路径返回原值供报错。"""
    text = raw_target.strip()
    if text.startswith("<") and ">" in text:
        text = text[1:text.find(">")]
    else:
        text = text.split()[0] if text.split() else ""
    if not text or text.startswith("#"):
        return None
    if SCHEME_RE.match(text):
        return None
    return text


def _extract_links(text: str, base_dir: Path) -> tuple[list[dict[str, Any]], list[str]]:
    links: list[dict[str, Any]] = []
    errors: list[str] = []
    for match in LINK_RE.finditer(text):
        raw = _relative_link_target(match.group(1))
        if raw is None:
            continue
        path_part = raw.split("#", 1)[0].split("?", 1)[0]
        if not path_part:
            continue
        display = path_part
        try:
            from urllib.parse import unquote

            path_part = unquote(path_part)
        except Exception:  # pragma: no cover - unquote 对字符串不会抛
            pass
        candidate = Path(path_part)
        if candidate.is_absolute() or re.match(r"^[A-Za-z]:[\\/]", path_part):
            errors.append("[M10] 相对链接不能是绝对路径：%s" % display)
            links.append({"target": raw, "resolved": None, "ok": False, "absolute": True})
            continue
        resolved = (base_dir / candidate).resolve()
        ok = resolved.exists()
        links.append({"target": raw, "resolved": str(resolved), "ok": ok, "absolute": False})
        if not ok:
            errors.append("[M10] 断链：%s（解析为 %s）" % (display, resolved))
    return links, errors


def parse_document(text: str, *, file_path: Path | None = None) -> dict[str, Any]:
    """解析一份说明；返回 {meta, errors, warnings}，errors 为空才算有效。"""
    errors: list[str] = []
    warnings: list[str] = []
    raw = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")
    meta: dict[str, Any] = {
        "id": "",
        "name": "",
        "summary": "",
        "category": "",
        "tags": [],
        "publisher": "Lierda",
        "copy": {},
        "sections": {},
    }
    links: list[dict[str, Any]] = []
    if not lines or lines[0].strip() != "---":
        errors.append("[M5] 缺少开头的 --- front-matter")
        return {"meta": meta, "errors": errors, "warnings": warnings, "links": links}
    closing = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            closing = index
            break
    if closing is None:
        errors.append("[M5] front-matter 缺少结束的 ---")
        return {"meta": meta, "errors": errors, "warnings": warnings, "links": links}

    fields: dict[str, str] = {}
    for index in range(1, closing):
        line = lines[index].strip()
        if not line:
            continue
        match = FIELD_LINE_RE.match(line)
        if not match:
            errors.append("[M5] 第 %d 行不是 key: value：%s" % (index + 1, line))
            continue
        key, value = match.group(1), _unquote(match.group(2))
        if key in fields:
            errors.append("[M5] 字段 %s 重复（第 %d 行）" % (key, index + 1))
        if key in FORBIDDEN_FIELDS:
            errors.append("[M8] 禁止字段 %s：验证/能力/哈希/版本事实不能写进说明" % key)
        elif key not in ALLOWED_FIELDS:
            errors.append("[M5] 未知字段 %s（允许：%s）" % (key, ", ".join(ALLOWED_FIELDS)))
        fields[key] = value

    for key in REQUIRED_FIELDS:
        if fields.get(key, "") == "":
            errors.append("[M5] 缺少必填字段 %s" % key)
    if len(fields.get("id", "")) == 0 and "id" not in fields:
        pass
    app_id = fields.get("id", "")
    if app_id and not APP_ID_RE.match(app_id):
        errors.append("[M3] id 不合法：%r（应为小写点分上架 ID）" % app_id)
    meta["id"] = app_id
    meta["name"] = fields.get("name", "")
    meta["summary"] = fields.get("summary", "")
    meta["category"] = fields.get("category", "")
    meta["publisher"] = fields.get("publisher", "").strip() or "Lierda"
    if len(meta["name"]) > NAME_MAX:
        errors.append("[M6] name 超长：实际 %d 字符，上限 %d" % (len(meta["name"]), NAME_MAX))
    if len(meta["summary"]) > SUMMARY_MAX:
        errors.append("[M6] summary 超长：实际 %d 字符，上限 %d" % (len(meta["summary"]), SUMMARY_MAX))
    if meta["category"] and meta["category"] not in CATEGORIES:
        errors.append("[M5] category 非法：%s（允许：%s）" % (meta["category"], " / ".join(CATEGORIES)))
    if "tags" in fields:
        tags, tag_error = _split_tags(fields["tags"])
        if tag_error:
            errors.append("[M5] " + tag_error)
        elif len(tags) > TAGS_MAX:
            errors.append("[M6] tags 超量：实际 %d 个，上限 %d" % (len(tags), TAGS_MAX))
        meta["tags"] = tags

    body_start = closing + 1
    heading_indices: list[tuple[int, str]] = []
    for index in range(body_start, len(lines)):
        match = HEADING_RE.match(lines[index])
        if match:
            heading_indices.append((index, match.group(1).strip()))
    sections: dict[str, dict[str, Any]] = {}
    for position, (index, heading) in enumerate(heading_indices):
        end = heading_indices[position + 1][0] if position + 1 < len(heading_indices) else len(lines)
        content_lines = lines[index + 1:end]
        content = "\n".join(content_lines).strip()
        if heading not in ALL_SECTIONS:
            errors.append("[M7] 未知小节 ## %s（第 %d 行；只允许 %s）" % (heading, index + 1, " / ".join(ALL_SECTIONS)))
            continue
        if heading in sections:
            errors.append("[M7] 小节 ## %s 重复（第 %d 行）" % (heading, index + 1))
            continue
        sections[heading] = {"text": content, "line": index + 1}
    for heading in REQUIRED_SECTIONS:
        if heading not in sections:
            errors.append("[M7] 缺少必填小节 ## %s（第 %d 行之后）" % (heading, body_start + 1))
        elif not sections[heading]["text"]:
            errors.append("[M7] 小节 ## %s 为空（第 %d 行）" % (heading, sections[heading]["line"]))

    how_to: list[str] = []
    raw_how = sections.get("玩法", {}).get("text", "")
    if raw_how:
        step_lines = [(num, line.strip()) for num, line in enumerate(lines, 1)
                      if sections.get("玩法", {}).get("line", 0) < num < _section_end(lines, sections, "玩法")
                      and line.strip()]
        expected = 1
        for number, line in step_lines:
            match = STEP_RE.match(line)
            if not match:
                errors.append("[M7] ## 玩法 第 %d 行不是编号步骤：%s" % (number, line))
                continue
            step_no = int(match.group(1))
            if step_no != expected:
                errors.append("[M7] ## 玩法 第 %d 行步骤编号应为 %d，实际 %d" % (number, expected, step_no))
            expected += 1
            how_to.append(match.group(2).strip())
        if not how_to:
            errors.append("[M7] ## 玩法 至少需要 1 个编号步骤（1–5 步）")
        elif len(how_to) > 5:
            errors.append("[M7] ## 玩法 最多 5 步，实际 %d 步" % len(how_to))

    meta["sections"] = {name: item["text"] for name, item in sections.items()}
    meta["copy"] = {
        "howTo": how_to,
        "expect": sections.get("预期", {}).get("text", ""),
        "requires": sections.get("依赖", {}).get("text", ""),
        "audience": sections.get("适合", {}).get("text", ""),
        **({"note": sections["备注"]["text"]} if sections.get("备注", {}).get("text") else {}),
    }

    base_dir = file_path.parent if file_path is not None else Path.cwd()
    links, link_errors = _extract_links(raw, base_dir)
    errors.extend(link_errors)

    expected = sections.get("预期", {}).get("text", "")
    if expected:
        has_untested = bool(UNTESTED_RE.search(expected))
        has_positive = bool(POSITIVE_RE.search(expected))
        if has_untested and has_positive:
            warnings.append("[M9] ## 预期 同时出现已实测与未实测表述，请人工核对")
        elif has_positive:
            has_relative_evidence = any(link["ok"] and not link["absolute"] for link in links)
            if not has_relative_evidence:
                warnings.append("[M9] ## 预期 声称已实测但没有可解析的相对证据链接，请补证据或改未实测")
        elif not has_untested:
            warnings.append("[M9] ## 预期 没写已实测/未实测状态（人工复核项）")
    return {"meta": meta, "errors": errors, "warnings": warnings, "links": links}


def _section_end(lines: list[str], sections: dict[str, dict[str, Any]], name: str) -> int:
    start = sections.get(name, {}).get("line", 0)
    if start == 0:
        return start
    for index in range(start, len(lines)):
        if HEADING_RE.match(lines[index]):
            return index + 1
    return len(lines) + 1


def _files_under(project_dir: Path, dir_name: str) -> list[Path]:
    files: list[Path] = []
    for kind in ("app", "demo"):
        root = project_dir / kind / "src"
        if not root.is_dir():
            continue
        for source in sorted(path for path in root.iterdir() if path.is_dir()):
            center = source / "docs" / dir_name
            if center.is_dir():
                files.extend(sorted(path for path in center.rglob("*.md") if path.is_file()))
    return files


def _candidate_files(project_dir: Path) -> list[Path]:
    files = _files_under(project_dir, DOC_DIR)
    manual_store = project_dir / "docs" / DOC_DIR
    if manual_store.is_dir():
        files.extend(sorted(path for path in manual_store.rglob("*.md") if path.is_file()))
    return sorted(files)


def _legacy_files(project_dir: Path) -> list[Path]:
    return _files_under(project_dir, LEGACY_DOC_DIR)


def _valid_location(project_dir: Path, path: Path,
                    manual_ids: set[str]) -> tuple[bool, str]:
    relative = path.relative_to(project_dir).as_posix()
    parts = relative.split("/")
    source_location = (
        len(parts) == 6
        and parts[0] in ("app", "demo")
        and parts[1] == "src"
        and parts[3] == "docs"
        and parts[4] == DOC_DIR
        and parts[5].endswith(".md")
    )
    manual_location = (
        len(parts) == 3
        and parts[0] == "docs"
        and parts[1] == DOC_DIR
        and parts[2].endswith(".md")
        and parts[2][:-3] in manual_ids
    )
    return (source_location or manual_location), relative


def _load_policy(project_dir: Path) -> tuple[dict[str, Any], list[str]]:
    file = project_dir / "tools" / "pack" / "app-center-meta" / "policy.json"
    errors: list[str] = []
    if not file.is_file():
        return {"manualIds": [], "historical": {}, "matrixCopyMode": "warn"}, [
            "缺少 %s" % file.relative_to(project_dir).as_posix()
        ]
    try:
        policy = _read_json(file)
    except Exception as error:  # noqa: BLE001 - 输出给用户
        return {}, ["policy.json 解析失败：%s" % error]
    if policy.get("schema") != "lsdk-app-center-meta-policy/1":
        errors.append("policy.json schema 不是 lsdk-app-center-meta-policy/1")
    if not isinstance(policy.get("manualIds", []), list):
        errors.append("policy.json manualIds 必须是数组")
    if not isinstance(policy.get("historical", {}), dict):
        errors.append("policy.json historical 必须是对象")
    return policy, errors


def scan_project(
    project_dir: Path | str,
    *,
    catalog_path: Path | str | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    project = Path(project_dir).resolve()
    errors: list[str] = []
    warnings: list[str] = []
    matrix_path = project / "tools" / "pack" / "matrix.json"
    matrix_rows: list[dict[str, Any]] = []
    if not matrix_path.is_file():
        errors.append("缺少 matrix：%s" % matrix_path.relative_to(project).as_posix())
    else:
        try:
            matrix = _read_json(matrix_path)
            matrix_rows = matrix.get("artifacts", [])
            if not isinstance(matrix_rows, list):
                raise ValueError("artifacts 不是数组")
        except Exception as error:  # noqa: BLE001
            errors.append("matrix.json 解析失败：%s" % error)
    policy, policy_errors = _load_policy(project)
    errors.extend(policy_errors)
    matrix_ids = [str(row.get("id", "")) for row in matrix_rows if isinstance(row, dict)]
    manual_ids = [str(value) for value in policy.get("manualIds", []) if isinstance(policy.get("manualIds", []), list)]
    manual_id_set = set(manual_ids)
    active_ids = matrix_ids + manual_ids
    duplicates_active = sorted({value for value in active_ids if active_ids.count(value) > 1})
    for value in duplicates_active:
        errors.append("[M12] 上架 ID 重复声明：%s" % value)
    active_set = set(active_ids)
    matrix_by_id = {row.get("id"): row for row in matrix_rows if isinstance(row, dict)}

    historical = policy.get("historical", {})
    if not isinstance(historical, dict):
        historical = {}
    for old_id, decision in historical.items():
        if old_id in active_set:
            errors.append("[M12] 历史 ID 仍在活动上架清单：%s" % old_id)
        if not isinstance(decision, dict):
            errors.append("[M12] historical.%s 必须是对象" % old_id)
            continue
        disposition = decision.get("disposition")
        if disposition == "alias":
            target = decision.get("target")
            if not isinstance(target, str) or target not in active_set:
                errors.append("[M12] 历史别名 %s -> %s 的目标不在活动清单" % (old_id, target))
        elif disposition == "retired":
            if not str(decision.get("reason", "")).strip():
                errors.append("[M12] 历史退役项 %s 缺少 reason" % old_id)
        else:
            errors.append("[M12] 历史项 %s 的 disposition 必须是 alias/retired" % old_id)

    candidates = _candidate_files(project)
    records: list[dict[str, Any]] = []
    by_stem: dict[str, list[Path]] = {}
    by_field: dict[str, list[Path]] = {}
    for file in _legacy_files(project):
        relative = file.relative_to(project).as_posix()
        errors.append(
            "[M2] 旧目录 docs/%s/ 已改名 docs/%s/，请迁移：%s"
            % (LEGACY_DOC_DIR, DOC_DIR, relative)
        )
    for file in candidates:
        valid_location, relative = _valid_location(project, file, manual_id_set)
        if not valid_location:
            errors.append(
                "[M2] 越界路径：%s（允许 <app|demo>/src/<source>/docs/%s/<id>.md；"
                "policy.manualIds 可使用 docs/%s/<id>.md）"
                % (relative, DOC_DIR, DOC_DIR)
            )
            continue
        stem = file.stem
        by_stem.setdefault(stem, []).append(file)
        parsed = parse_document(file.read_text(encoding="utf-8"), file_path=file)
        meta = parsed["meta"]
        field_id = meta.get("id", "")
        if field_id:
            by_field.setdefault(field_id, []).append(file)
        for message in parsed["errors"]:
            errors.append("%s: %s" % (relative, message))
        for message in parsed["warnings"]:
            warnings.append("%s: %s" % (relative, message))
        if field_id and field_id != stem:
            errors.append("[M3] %s: 文件名 %s.md 与 front-matter id=%s 不一致" % (relative, stem, field_id))
        records.append({
            "file": relative,
            "stem": stem,
            "source": "manual" if relative.startswith("docs/") else relative.split("/")[2],
            "parsed": parsed,
        })

    for identifier in sorted(set(by_stem) | set(by_field)):
        files = sorted({path.as_posix() for path in (by_stem.get(identifier, []) + by_field.get(identifier, []))})
        if len(files) > 1:
            errors.append("[M4] 重复 ID %s：%s" % (identifier, "；".join(files)))

    doc_ids = set(by_stem)
    for identifier in active_ids:
        if identifier not in doc_ids and identifier not in by_field:
            if identifier in manual_id_set:
                expected = "docs/%s/%s.md" % (DOC_DIR, identifier)
            else:
                kind = "demo" if identifier.startswith("demo.") else "app"
                expected = "%s/src/<source>/docs/%s/%s.md" % (kind, DOC_DIR, identifier)
            errors.append(
                "[M1] 缺少说明 %s：期望 %s" % (identifier, expected)
            )
    for record in records:
        field_id = record["parsed"]["meta"].get("id", "")
        if field_id and field_id not in active_set:
            errors.append("[M12] %s: 说明 ID %s 不在活动上架清单（无源/未映射幽灵项）" % (record["file"], field_id))

    mode = policy.get("matrixCopyMode", "warn")
    for record in records:
        meta = record["parsed"]["meta"]
        row = matrix_by_id.get(meta.get("id"))
        if row is None:
            continue
        for field, column in (("name", "title"), ("summary", "summary")):
            old = str(row.get(column, ""))
            new = str(meta.get(field, ""))
            if old != new:
                message = "[M11] %s: matrix.%s=%r 与说明 %s=%r 不一致" % (
                    meta.get("id"), column, old, field, new
                )
                if mode == "fail":
                    errors.append(message)
                elif mode == "warn":
                    warnings.append(message)
                else:
                    errors.append("policy.matrixCopyMode 必须是 warn/fail，实际 %r" % mode)

    if catalog_path is not None:
        file = Path(catalog_path)
        try:
            index = _read_json(file)
            catalog_apps = index.get("apps", [])
            if not isinstance(catalog_apps, list):
                raise ValueError("apps 不是数组")
        except Exception as error:  # noqa: BLE001
            errors.append("[M12] 目录 %s 读取失败：%s" % (file, error))
            catalog_apps = []
        seen: set[str] = set()
        for app in catalog_apps:
            if not isinstance(app, dict):
                errors.append("[M12] 目录 apps 条目不是对象")
                continue
            identifier = str(app.get("id", ""))
            if identifier in seen:
                errors.append("[M12] 目录 ID 重复：%s" % identifier)
            seen.add(identifier)
            if identifier in active_set and identifier in doc_ids:
                continue
            if identifier in active_set:
                errors.append("[M12] 目录仍上架缺少说明的 ID：%s" % identifier)
            elif identifier in historical:
                decision = historical[identifier]
                if isinstance(decision, dict) and decision.get("disposition") == "alias":
                    errors.append(
                        "[M12] 目录仍上架历史别名 %s -> %s；请改为重新打包后的目标 ID"
                        % (identifier, decision.get("target"))
                    )
                else:
                    errors.append("[M12] 目录仍上架已退役 ID：%s" % identifier)
            else:
                errors.append("[M12] 目录项无历史归属：%s" % identifier)

    if strict:
        errors.extend(warnings)
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "activeIds": sorted(active_set),
        "docs": [record["file"] for record in records],
    }


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="执行 M1–M12 校验（默认）")
    parser.add_argument("--project", default=str(Path(__file__).resolve().parents[3]),
                        help="L_CT4IT02_1698W 工程目录")
    parser.add_argument("--catalog", help="同时校验一个 lsdk-catalog/1 index.json 的 ID 归属")
    parser.add_argument("--strict", action="store_true", help="把 warning 也当作失败")
    parser.add_argument("--json", action="store_true", help="输出机器可读结果")
    args = parser.parse_args(argv)
    result = scan_project(args.project, catalog_path=args.catalog, strict=args.strict)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for warning in result["warnings"]:
            print("WARNING " + warning)
        for message in result["errors"]:
            print("ERROR   " + message)
        print(
            "[app-center-meta] %s: %d active, %d docs, %d errors, %d warnings"
            % ("PASS" if result["ok"] else "FAIL", len(result["activeIds"]),
               len(result["docs"]), len(result["errors"]), len(result["warnings"]))
        )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
