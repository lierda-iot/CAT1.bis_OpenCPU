#!/usr/bin/env python3
"""Derive a dry-run plan from a six-question card and an explicit recipe.

make_plan(card, request, *, root=ROOT, board=None, environment=None) returns a
lsdk-task-plan/1 dict. Invalid inputs raise PlanError; unresolved capabilities
or an unconfirmed board produce a blocked plan. No command is executed.

request uses schema lsdk-task-request/1, recipe logo/existing-page/chinese-text,
and a parameters object. CLI: task_plan.py CARD --request REQUEST.json, or
task_plan.py CARD --recipe existing-page --parameters '{"page":"<page>"}'.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))
import intent_card
import railspec
import board_profiles
from build import check_app_combo, check_capabilities
from contextpack import ctx

PROJECT = "L_CT4IT02_1698W"
EXAMPLE = "examples/" + PROJECT
RECIPE_IDS = ("logo", "existing-page", "chinese-text")
MAX_JSON_BYTES = 65536
MAX_MANIFEST_BYTES = 1024 * 1024
TOOLS = {
    "logo": ("tools/flashtools/flash_cli/logo_show.py", ("--kind", "--stage", "--modem", "--modempkg", "--json")),
    "combo": (".agents/tools/build/check_app_combo.py", ("--mode", "--json")),
    "boot": ("tools/flashtools/flash_cli/capture_log.py", ("--reset", "--seconds")),
    "at": ("tools/flashtools/flash_cli/at_check.py", ("--spec",)),
    "font": (".agents/tools/fonts/build_ui_font.py", ("--app", "--tier", "--check")),
    "assets": (".agents/tools/build/check_assets.py", ()),
}
REQUEST_KEYS = {"schema", "recipe", "parameters", "board", "switches", "capabilities", "operations", "allowed_write_paths", "identity_spec"}
PATH_BAD = re.compile(r'[\x00-\x1f\x7f:;|&<>$`!%()*?"\']')
TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*\Z")
_FONT_CACHE = {}


class PlanError(ValueError):
    """Invalid or unsafe input; the message includes the smallest next step."""


def canonical_json(value):
    """Stable UTF-8 JSON, with a final newline and no timestamps or run IDs."""
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                          allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise PlanError("输入必须是普通 JSON 值；请移除非 JSON 对象或非有限数字") from exc


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _digest(value):
    return _sha(canonical_json(value).encode("utf-8"))


def _object(value, keys, label):
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise PlanError(label + "必须是 JSON 对象")
    if set(value) - set(keys):
        raise PlanError(label + "含未约定字段；请按有限配方提供参数")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PlanError("JSON 存在重复字段；请只保留一个明确值")
        result[key] = value
    return result


def _nonfinite(value):
    raise PlanError("JSON 数字必须有限")


def _json(text):
    try:
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_nonfinite)
    except PlanError:
        raise
    except (ValueError, TypeError) as exc:
        raise PlanError("JSON 无效；请提供 UTF-8 规范化需求") from exc
    canonical_json(value)
    return value


def _path(root, value, *, file=False):
    if not isinstance(value, str) or not value or PATH_BAD.search(value):
        raise PlanError("路径含命令字符或为空；请使用仓库内相对路径")
    name = value.replace("\\", "/")
    if PureWindowsPath(name).drive or name.startswith("/"):
        raise PlanError("不接受绝对路径；请使用仓库内相对路径")
    parts = name.split("/")
    if any(part in ("", ".", "..") or part.endswith((" ", ".")) for part in parts):
        raise PlanError("路径越界或不规范；请移除空段、点段和父目录")
    if parts[0].startswith("-"):
        raise PlanError("路径不能以选项标记开头；请使用普通仓库相对路径")
    reserved = {"CON", "PRN", "AUX", "NUL"} | {prefix + str(number) for prefix in ("COM", "LPT") for number in range(1, 10)}
    if any(part.split(".", 1)[0].upper() in reserved for part in parts):
        raise PlanError("路径使用 Windows 保留设备名；请改用普通文件名")
    target = root.joinpath(*parts)
    current = root
    for part in parts:
        current = current / part
        try:
            attributes = getattr(current.lstat(), "st_file_attributes", 0)
        except FileNotFoundError:
            attributes = 0
        if current.is_symlink() or attributes & 0x400:
            raise PlanError("路径经过符号链接或 junction；请使用仓库内实际目录")
    if not target.resolve().is_relative_to(root):
        raise PlanError("路径越界；请把输入放在仓库内")
    if file and not target.is_file():
        raise PlanError("所需文件缺失：%s；请补齐该文件" % name)
    return target


def _input_path(root, value):
    if not isinstance(value, (str, os.PathLike)):
        raise PlanError("输入文件必须是仓库内路径")
    path = Path(value)
    if path.is_absolute():
        try:
            value = path.relative_to(root).as_posix()
        except ValueError as exc:
            raise PlanError("输入文件必须在仓库内；请提供相对路径") from exc
    return _path(root, str(value), file=True).relative_to(root).as_posix()


class _Facts:
    def __init__(self, root):
        self.root = root
        self.data = {}

    def read(self, name):
        if isinstance(name, str) and name in self.data:
            return self.data[name]
        path = _path(self.root, name, file=True)
        name = path.relative_to(self.root).as_posix()
        if name not in self.data:
            self.data[name] = path.read_bytes()
        return self.data[name]

    def text(self, name):
        try:
            return self.read(name).decode("utf-8-sig")
        except UnicodeError as exc:
            raise PlanError("文件不是 UTF-8：%s；请先修正编码" % name) from exc

    def json(self, name, max_bytes=MAX_JSON_BYTES):
        raw = self.read(name)
        if len(raw) > max_bytes:
            raise PlanError("JSON 输入超过 64 KiB；请缩小规范化需求")
        return _json(self.text(name))

    def records(self):
        return [{"path": name, "sha256": _sha(data), "bytes": len(data)}
                for name, data in sorted(self.data.items())]

    def verify(self):
        for name, data in self.data.items():
            try:
                unchanged = (self.root / name).read_bytes() == data
            except OSError as exc:
                raise PlanError("输入在派生期间不可读；请稳定来源文件后重试") from exc
            if not unchanged:
                raise PlanError("输入在派生期间发生变化；请稳定来源文件后重试")


def _config(facts):
    text = facts.text(EXAMPLE + "/config")
    return dict(re.findall(r"^((?:HWDEMO|APP)_[A-Z0-9_]+)\s*[?:]?=\s*(\S+)", text, re.M))


def _capabilities(facts, config):
    pack = facts.json("docs/AI_CONTEXT.json")
    try:
        entries = ctx.pick(pack, ctx.SECTIONS["capabilities"])["entries"]
    except (KeyError, TypeError) as exc:
        raise PlanError("能力索引缺失；请先修复上下文事实源") from exc
    rows = check_capabilities.table_rows(facts.text("docs/product/capabilities.md"))
    result = {}
    for entry in entries:
        matches = [row for row in rows if len(row) >= 7
                   and check_capabilities.SWITCH_RE.findall(row[1]) == entry["switches"]
                   and entry.get("doc") in check_capabilities.LINK_RE.findall(row[3])]
        if len(matches) == 1:
            row = matches[0]
            result[entry["id"]] = dict(entry, what=row[0], grade=row[6],
                                      evidence=[item for item in check_capabilities.CODE_RE.findall(row[5]) if item.startswith("l0_")])
    return result


def _capability(facts, entries, capability, config):
    if capability not in entries:
        return None
    entry = dict(entries[capability])
    for name in entry["switches"]:
        if name not in config:
            raise PlanError("能力引用已删除的开关：%s；请修复事实源" % name)
    document = (facts.root / "docs/product" / entry["doc"]).resolve()
    if not document.is_relative_to(facts.root):
        raise PlanError("能力文档越界；请修复事实源")
    document_name = document.relative_to(facts.root).as_posix()
    facts.read(document_name)
    entry["doc"] = document_name
    cases = {}
    for path in sorted((facts.root / EXAMPLE / "tests/autotest/l0").glob("*.py")):
        text = path.read_text(encoding="utf-8-sig")
        for name in entry["evidence"]:
            if '"' + name + '"' in text or "'" + name + "'" in text:
                cases[name] = path.relative_to(facts.root).as_posix()
    for name in entry["evidence"]:
        if name not in cases:
            raise PlanError("能力引用已删除的测试：%s；请恢复登记或修正配方" % name)
        facts.read(cases[name])
    entry["test_sources"] = sorted(set(cases.values()))
    return entry


def _recipes(facts, config, entries):
    result = {}
    test_map = facts.text(EXAMPLE + "/tests/Makefile")
    for recipe_id in RECIPE_IDS:
        recipe = facts.json(".agents/tools/product/recipes/" + recipe_id + ".json")
        if not isinstance(recipe, dict) or recipe.get("schema") != "lsdk-task-recipe/1" or recipe.get("id") != recipe_id or type(recipe.get("version")) is not int or recipe["version"] < 1:
            raise PlanError("配方标识或版本无效；请修复有限配方")
        variants = [recipe] + list(recipe.get("pages", {}).values())
        for variant in variants:
            for name in variant.get("sources", []):
                if name not in variant.get("allowed_write_paths", []) or _path(facts.root, name).exists():
                    facts.read(name)
            for name in variant.get("allowed_write_paths", []):
                _path(facts.root, name)
                if not (name.startswith(EXAMPLE + "/demo/src/")
                        or name.startswith(EXAMPLE + "/app/src/")
                        or name == "out/logo-assets"):
                    raise PlanError("配方写路径超出页面与隔离素材范围；请收窄配方")
            for name in variant.get("tools", []):
                if name not in TOOLS:
                    raise PlanError("配方引用未知工具；请使用已有入口")
            for name, value in variant.get("switches", {}).items():
                if name not in config or value not in ("y", "n"):
                    raise PlanError("配方开关不存在或值无效；请修复开关引用")
            if "capability" in variant and _capability(facts, entries, variant["capability"], config) is None:
                raise PlanError("配方能力已不在当前事实源；请先修复配方")
            if "host_module" in variant and not re.search(r"\b" + re.escape(variant["host_module"]) + r":\S+", test_map):
                raise PlanError("配方宿主测试已删除；请恢复 MODULE_MAP 登记")
            for operation in variant.get("operations", []):
                if operation["literal"] not in facts.text(operation["source"]):
                    raise PlanError("本板操作资料已变化；请复核动作，不能套用通用按键")
        result[recipe_id] = recipe
    return result


def _interfaces(facts):
    result = []
    for name, (path, options) in sorted(TOOLS.items()):
        text = facts.text(path)
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            raise PlanError("工具源码无法解析：%s；请先修复工具接口" % name) from exc
        declared = {argument.value for call in ast.walk(tree)
                    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "add_argument"
                    for argument in call.args if isinstance(argument, ast.Constant) and isinstance(argument.value, str)}
        if not set(options).issubset(declared):
            raise PlanError("工具接口已变化：%s；请更新配方而非猜测参数" % name)
        result.append({"id": name, "path": path, "sha256": _sha(facts.read(path)), "options": list(options)})
    for path in (".agents/tools/product/intent_card.py", ".agents/tools/product/railspec.py", ".agents/tools/contextpack/ctx.py", ".agents/tools/build/check_capabilities.py", ".agents/tools/product/task_plan.py", "build.bat", "Makefile", EXAMPLE + "/Makefile", "rules/Makefile.modem", EXAMPLE + "/AGENTS.md"):
        facts.read(path)
    return {"schema": "lsdk-tool-interface/1", "tools": result}


def _delivery_module():
    try:
        return importlib.import_module("delivery_contract")
    except ModuleNotFoundError as exc:
        if exc.name != "delivery_contract":
            raise
        return None


def _intent(facts, card, delivery):
    path = facts.root / card
    report = intent_card.check(path)
    if not report["ok"]:
        details = [item["detail"] for item in report["output"]["items"] if item["status"] == "FAIL"]
        raise PlanError("六问需求卡未通过：%s；请先补齐需求卡" % "；".join(details))
    text = facts.text(card)
    sections = railspec.split_sections(text, intent_card.KEYS)
    for name in railspec.ASSET_RE.findall(sections.get("Q5", "")):
        _path(facts.root, name, file=not any(word in sections.get("Q5", "") for word in railspec.DECLARED_LATER))
    if delivery is not None:
        try:
            normalized = delivery.normalize_intent(path, facts.root)
        except ValueError as exc:
            raise PlanError("需求契约校验失败：%s" % exc) from exc
    else:
        answers = intent_card.acceptance_sentences(sections["Q6"])
        if any(not railspec.observable(answer) or railspec.vague_only(answer) for answer in answers):
            raise PlanError("每条验收句均须有可观察的结果；请写清看到或听到什么")
        normalized = {"source": {"path": card, "sha256": _sha(facts.read(card))},
                      "questions": {key: sections[key] for key in sorted(intent_card.QUESTION_NAMES)},
                      "out_of_scope": sections["NOT"],
                      "acceptance": [{"id": "AC-%03d" % index, "text": text} for index, text in enumerate(answers, 1)]}
    if normalized["source"] != {"path": card, "sha256": _sha(facts.read(card))} or not normalized.get("acceptance"):
        raise PlanError("来源卡摘要或验收条目不一致；请重新规范化需求")
    return normalized, report["output"]["items"]


def _board(facts, board):
    if board is None:
        return None
    try:
        resolved = board_profiles.resolve_selection(facts.root, board)
    except board_profiles.BoardProfileError as exc:
        raise PlanError(str(exc)) from exc
    if resolved is None:
        return None
    for path in [board_profiles.CATALOG, *resolved["sources"]]:
        facts.read(path)
    if resolved["project"] != PROJECT:
        raise PlanError("目标已识别，但当前有限配方尚未为该 project 完成 onboarding")
    return resolved


def _environment(facts, value):
    if value is None:
        value = {"platform": "windows" if os.name == "nt" else "linux" if sys.platform.startswith("linux") else "unsupported",
                 "python": ".".join(str(part) for part in sys.version_info[:3]), "device": "unknown", "probes": []}
    _object(value, {"platform", "python", "device", "probes"}, "环境快照")
    if value.get("platform") not in ("windows", "linux", "unsupported") or not isinstance(value.get("python"), str) or not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", value["python"]) or value.get("device", "unknown") not in ("unknown", "absent"):
        raise PlanError("环境快照无效；请只记录平台、Python 版本与未确认的设备状态")
    probes = value.get("probes", [])
    if not isinstance(probes, list):
        raise PlanError("环境 probes 必须是列表")
    normalized = []
    for probe in probes:
        _object(probe, {"id", "status", "evidence"}, "探针")
        if not isinstance(probe.get("id"), str) or not TOKEN.fullmatch(probe["id"]) or probe.get("status") not in ("pass", "fail", "unknown"):
            raise PlanError("探针标识或状态无效；请记录有来源的结果")
        evidence = probe.get("evidence")
        if probe["status"] != "unknown" and not evidence:
            raise PlanError("探针结论缺证据；请提供本轮结果文件")
        normalized.append(dict(probe, **({"evidence_sha256": _sha(facts.read(evidence))} if evidence else {})))
    if len({probe["id"] for probe in normalized}) != len(normalized):
        raise PlanError("探针 ID 重复；请保留唯一快照")
    return {"platform": value["platform"], "python": value["python"], "device": value.get("device", "unknown"),
            "probes": sorted(normalized, key=lambda probe: probe["id"])}


def _selection(request, recipes):
    recipe_id = request.get("recipe")
    if recipe_id not in RECIPE_IDS:
        raise PlanError("请选择 logo、existing-page 或 chinese-text；本工具不猜测自然语言意图")
    recipe = recipes[recipe_id]
    supplied = request.get("parameters")
    allowed = {"mode", "asset"} if recipe_id == "logo" else {"page", "change"} if recipe_id == "existing-page" else {"page", "text", "tier"}
    _object(supplied, allowed, "配方 parameters")
    parameters = dict(recipe["defaults"], **supplied)
    variant = recipe
    if recipe_id == "logo":
        if parameters["mode"] not in ("gif", "static"):
            raise PlanError("开机图 mode 只接受 gif/static；请明确素材模式")
        if parameters.get("asset") is not None and (not isinstance(parameters["asset"], str) or not parameters["asset"]):
            raise PlanError("asset 必须是仓库相对路径或 null；请明确素材")
    else:
        page = parameters.get("page")
        if not isinstance(page, str) or page not in recipes["existing-page"]["pages"]:
            raise PlanError("page 只接受已登记配方页面；其他页面须先建立配方")
        variant = recipes["existing-page"]["pages"][page]
        if recipe_id == "existing-page" and parameters["change"] not in ("reuse", "text", "layout", "behavior"):
            raise PlanError("change 只接受 reuse/text/layout/behavior；请显式说明适配种类")
        if recipe_id == "chinese-text":
            if not isinstance(parameters.get("text"), str) or not parameters["text"].strip() or len(parameters["text"].encode("utf-8")) > railspec.MAX_CARD_BYTES:
                raise PlanError("中文文案为空或过长；请提供本次确切文案")
            if parameters["tier"] not in ("ui", "common", "gb2312"):
                raise PlanError("字体 tier 只接受 ui/common/gb2312；工具不存在 --limit 参数")
            variant = dict(variant, font=recipe.get("pages", {}).get(page))
    return recipe, variant, parameters


def _switches(facts, config, required, supplied):
    _object(supplied, set(config), "switches")
    allowed = set(check_app_combo.SWITCHES)
    for name, value in supplied.items():
        if name not in allowed or not isinstance(value, str) or not TOKEN.fullmatch(value):
            raise PlanError("开关或值不在已校验接口内；请使用现有开关的单个字面值")
        if name in required and value != required[name]:
            raise PlanError("显式开关与配方必需值冲突；请修改规范化参数")
    effective = dict(config, **required, **supplied)
    for name, value in effective.items():
        if not TOKEN.fullmatch(value):
            raise PlanError("配置含未求值表达式或非法值；请先固化有效配置")
        if name.endswith("_EN") and value not in ("y", "n"):
            raise PlanError("开关 %s 只接受 y/n；请修正值" % name)
    enums = {"HWDEMO_BOOT_SPLASH_MODE": ("gif", "static"), "HWDEMO_EXTFLASH_MODE": ("raw", "fs"), "HWDEMO_AUDIO_MODE": ("tone", "record")}
    for name, values in enums.items():
        if name in effective and effective[name] not in values:
            raise PlanError("枚举开关值不受工具支持：%s；请查现有接口" % name)
    checked = {name: value for name, value in effective.items()
               if name in check_app_combo.SWITCHES and (not name.startswith("APP_") or name in supplied)}
    findings = []
    check_app_combo.rule("demo", checked, findings)
    failures = [finding["message"] for finding in findings if finding["level"] == "FAIL"]
    display = ("HWDEMO_LCD_EN", "HWDEMO_BOOT_SPLASH_EN", "HWDEMO_BATTERY_UI_LVGL_EN", "HWDEMO_LVGL_PHOTO_LFS_EN")
    if sum(effective.get(name) == "y" for name in display) > 1:
        failures.append("有限配方只允许一个显示入口；请关闭竞争的显示 demo")
    if failures:
        raise PlanError("开关组合被拒绝：%s" % "；".join(failures))
    return effective, checked, findings


def _logo(facts, parameters, board):
    directory = "tools/flashtools/flash_cli"
    for name in ("logo_show_core.py", "logo_asset.py"):
        facts.read(directory + "/" + name)
    sys.path.insert(0, str(ROOT / directory))
    core = importlib.import_module("logo_show_core")
    default = (core.DEFAULT_GIF if parameters["mode"] == "gif" else core.DEFAULT_FRAME).as_posix()
    name = parameters.get("asset") or default
    path = _path(facts.root, name, file=True)
    name = path.relative_to(facts.root).as_posix()
    if name != default and path.suffix.lower() not in ((".gif",) if parameters["mode"] == "gif" else (".png", ".bmp", ".ppm")):
        raise PlanError("素材格式与显式 mode 不符；GIF 用 gif，PNG/BMP/PPM 用 static")
    if not 0 < path.stat().st_size <= core.MAX_MEDIA_BYTES:
        raise PlanError("素材必须非空且不超过现有工具的 16 MiB 上限")
    facts.read(name)
    try:
        asset = core.select(facts.root, None if name == default else path, parameters["mode"])
    except (ValueError, OSError) as exc:
        raise PlanError("素材不能被现有 logo 工具读取；请提供有效 GIF 或可转换的 PNG/BMP/PPM") from exc
    parameters["asset"] = name
    staging = None if name == default and asset.kind == "gif" else core.staged_path(facts.root, asset).relative_to(facts.root).as_posix()
    _path(facts.root, staging or core.STAGE_ID)
    switches = {core.ENABLE_SWITCH: "y", core.MODE_SWITCH: asset.kind}
    switches.update({name: "n" for name in _config(facts) if name.startswith("HWDEMO_") and name.endswith("_EN") and name != core.ENABLE_SWITCH})
    if board:
        params = core.make_parameters(facts.root, asset, staging, board["modem"], board["modem_pkg"])
        switches.update(dict(item.split("=", 1) for item in params if item.startswith("HWDEMO_")))
        switches[core.ENABLE_SWITCH] = "y"
    return asset.record(facts.root), switches


def _font_tool(facts, path):
    namespace = {"__name__": "_task_plan_" + Path(path).stem,
                 "__file__": str(_path(facts.root, path, file=True))}
    exec(compile(facts.text(path), path, "exec"), namespace)
    return SimpleNamespace(**namespace)


def _parsed_font(facts, generator, name):
    data = facts.read(name)
    cache_key = (_sha(data), _sha(facts.read(".agents/tools/fonts/gen_font_subset.py")))
    if cache_key not in _FONT_CACHE:
        try:
            parsed = generator.Font(str(_path(facts.root, name, file=True)))
            expected_text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        except (ValueError, SystemExit, OSError, IndexError, KeyError) as exc:
            raise PlanError("字体不可解析；请先修复现有字体事实源") from exc
        if parsed.text != expected_text:
            raise PlanError("字体在读取时变化或编码不规范；请稳定输入后重试")
        if len(_FONT_CACHE) >= 2:
            _FONT_CACHE.pop(next(iter(_FONT_CACHE)))
        _FONT_CACHE[cache_key] = parsed
    return _FONT_CACHE[cache_key]


def _private_font(facts, build_ui_font, generator, resource, source_bytes, source_characters, requested, fallback, glyph):
    if resource["tier"] != "ui" or not resource["integrated"]:
        return None
    files = {Path(name).suffix: name for name in resource["outputs"]}
    if any(not _path(facts.root, name).is_file() for name in files.values()):
        return None
    manifest_path = ".agents/tools/assets/manifest.json"
    if not _path(facts.root, manifest_path).is_file():
        return None
    try:
        # The asset manifest is a repository-owned registry, not user input.
        # It grows with the tracked evidence images and now exceeds the
        # request cap, so validate it against its own larger limit.
        manifest = facts.json(manifest_path, MAX_MANIFEST_BYTES)
        entries = [entry for entry in manifest["assets"] if entry.get("path") == files[".c"]]
        data = facts.read(files[".c"])
        producer = [".agents/tools/fonts/gen_font_subset.py", "--font", resource["source"],
                    "--chars", files[".txt"], "--name", build_ui_font.FONT_NAME,
                    "--fallback", build_ui_font.FALLBACK, "--out", "{tmp}"]
        if manifest.get("schema") != "lsdk-assets/1" or len(entries) != 1:
            return None
        entry = entries[0]
        if entry.get("kind") != "generated" or entry.get("sha256") != _sha(data) or entry.get("bytes") != len(data) or entry.get("producer") != producer:
            return None
        listed = set(generator.read_chars(str(facts.root / files[".txt"])))
        if listed != source_characters or not {character for character in requested if generator.is_cjk(character)}.issubset(listed):
            return None
        parsed = _parsed_font(facts, generator, files[".c"])
        if parsed.fallback != build_ui_font.FALLBACK or not all(glyph(parsed, ord(character)) or glyph(fallback, ord(character)) for character in source_characters | requested):
            return None
        source = re.search(r" \* Source: ([^\r\n]+)\r?\n \* Source sha256: ([0-9a-f]{16})\.\.\.", parsed.text)
        size = re.search(r"source font: (\d+) B", parsed.text)
        if source is None or size is None or source.group(1) != resource["source"] or source.group(2) != _sha(source_bytes)[:16]:
            return None
        subset = generator.Subset(parsed, [ord(character) for character in listed])
        subset.font = SimpleNamespace(**vars(parsed))
        subset.font.path = str(facts.root / resource["source"])
        subset.font.bitmap = range(int(size.group(1)))
        arguments = SimpleNamespace(name=build_ui_font.FONT_NAME, fallback=build_ui_font.FALLBACK,
                                    guard=re.sub(r"\W", "_", build_ui_font.FONT_NAME).upper())
        if generator._emit_c(subset, arguments).encode("utf-8") != data or generator._emit_h(subset, arguments).encode("utf-8") != facts.read(files[".h"]):
            return None
        return parsed
    except (ValueError, SystemExit, OSError, IndexError, KeyError, TypeError, AttributeError):
        return None


def _font(facts, parameters, variant):
    build_ui_font = _font_tool(facts, ".agents/tools/fonts/build_ui_font.py")
    resource = {"tier": parameters["tier"], "page": parameters["page"], "owner": None,
                "source": build_ui_font.SOURCE_FONT, "binding": None, "integrated": False,
                "generator": ".agents/tools/fonts/build_ui_font.py", "scope": [], "source_files": [],
                "outputs": [], "glyphs": None, "bitmap_bytes": None, "missing": [],
                "linked_size": "unknown", "projected": True,
                "evaluation": None, "evaluated_font": None, "fallback": None}
    specification = variant.get("font")
    if specification is None:
        return resource
    app = specification["app"]
    directory = build_ui_font.font_dir(app)
    outputs = sorted(directory + "/" + build_ui_font.FONT_NAME + suffix
                     for suffix in (".c", ".h", "_chars.txt"))
    if outputs != sorted(specification["allowed_write_paths"]):
        raise PlanError("字体工具输出已变化；请按本页私有输出更新配方")
    consumer = facts.text(specification["consumer"])
    mount = facts.text(EXAMPLE + "/Makefile")
    blocks = [match.group(1) for switch in variant["switches"]
              for match in re.finditer(r"^ifeq\s*\(\$\(" + re.escape(switch) + r"\),\s*y\)\s*\n(.*?)(?=^endif\b)", mount, re.M | re.S)]
    # A page's objects are mounted from demo/src for a hardware demo and from
    # app/src for an app: both are the same recipe line, so accept either root.
    integrated = any(
        all("CUSTOM_COBJSTEMP += $(DEMO_DIR)/" + name in block
            or "CUSTOM_COBJSTEMP += $(APP_DIR)/" + name in block
            or "CUSTOM_COBJSTEMP += $(APP_DIR_REL)/" + name in block
            for name in specification["objects"])
        for block in blocks)
    integrated = integrated and '#include "ui_font.h"' in consumer and "ui_font_zh()" in consumer
    integrated = integrated and all(specification["binding"] + "(" in facts.text(directory + "/ui_font" + suffix)
                                    for suffix in (".c", ".h"))
    resource.update(owner=app, binding=specification["binding"], integrated=integrated,
                    scope=[build_ui_font.scope_root(name) + "/" + name
                           for name in build_ui_font.scope_dirs(app)],
                    outputs=outputs)
    generator = _font_tool(facts, ".agents/tools/fonts/gen_font_subset.py")
    source_bytes = facts.read(build_ui_font.SOURCE_FONT)
    sources = []
    for path in build_ui_font.source_files(app):
        name = _input_path(facts.root, path)
        facts.read(name)
        sources.append(name)
    source_characters = set(generator.scan_sources([str(facts.root / name) for name in sources]))
    text = parameters["text"]
    requested = set(text) - {"\r", "\n", "\t"}
    requested_characters = {character for character in text if generator.is_cjk(character)}
    glyph = _font_tool(facts, ".agents/tools/product/resource_audit.py")._glyph
    if not re.fullmatch(r"lv_font_[A-Za-z0-9_]+", build_ui_font.FALLBACK):
        raise PlanError("字体回落接口已变化；请更新已验证的字体路径")
    fallback_path = "components/thirdparty/lvgl/lvgl-8.3.10/src/font/" + build_ui_font.FALLBACK + ".c"
    fallback = _parsed_font(facts, generator, fallback_path)
    if fallback.fallback is not None or not re.search(r"\blv_font_t\s+" + re.escape(build_ui_font.FALLBACK) + r"\s*=\s*\{", fallback.text):
        raise PlanError("回落字体符号或链已变化；请先验证实际回落链")
    resource["fallback"] = {"path": fallback_path, "symbol": build_ui_font.FALLBACK}
    font = _private_font(facts, build_ui_font, generator, resource, source_bytes, source_characters, requested, fallback, glyph)
    resource["evaluation"] = "private-subset" if font is not None else "full-source"
    resource["evaluated_font"] = directory + "/" + build_ui_font.FONT_NAME + ".c" if font is not None else build_ui_font.SOURCE_FONT
    if font is None:
        font = _parsed_font(facts, generator, build_ui_font.SOURCE_FONT)
    missing = {character for character in requested if not (glyph(font, ord(character)) or glyph(fallback, ord(character)))}
    if parameters["tier"] == "ui":
        characters = source_characters | requested_characters
    else:
        characters = set(build_ui_font.gb2312_ideographs(level=1 if parameters["tier"] == "common" else None))
        missing.update((source_characters | requested_characters) - characters)
    missing = sorted(missing | {character for character in characters if not glyph(font, ord(character))})
    bitmap_bytes = None
    if not missing:
        bitmap_bytes = len(generator.Subset(font, [ord(character) for character in characters]).bitmap)
    resource.update(glyphs=len(characters), bitmap_bytes=bitmap_bytes, missing=missing,
                    source_files=sorted(sources))
    return resource


def _requirements(intent):
    first = intent["acceptance"][0]["id"]
    definitions = [(first, "build", "build", "本次配方必须形成可追溯的构建结果"),
                   (first, "host", "host", "复用模块的宿主逻辑必须通过"),
                   (first, "device", "boot", "本轮固件须有真实启动结果；历史日志不算"),
                   (first, "device", "at", "本轮设备身份须与已确认板型一致"),
                   (first, "manual", "manual", "显示配方须在本轮固件上逐项观察画面与字形")]
    definitions += [(item["id"], "manual", "manual", "用户核心验收句必须逐条观察并留证；不从自然语言猜测自动检查") for item in intent["acceptance"]]
    return [{"id": "R-%03d" % index, "acceptance_id": acceptance_id, "required": True,
             "kind": kind, "check": check, "applicability": reason}
            for index, (acceptance_id, kind, check, reason) in enumerate(definitions, 1)]


def _steps(card, recipe, variant, parameters, board, snapshot, effective, checked, request, facts, blockers):
    def command(tool, *arguments):
        return ["python", TOOLS[tool][0], *arguments]

    steps = [{"id": "card", "kind": "host", "argv": ["python", ".agents/tools/product/intent_card.py", card, "--json"]},
             {"id": "capabilities", "kind": "host", "argv": ["python", ".agents/tools/contextpack/ctx.py", "capabilities", "--brief"]},
             {"id": "combo", "kind": "host", "argv": command("combo", "--mode", "demo", "--json", *[name + "=" + value for name, value in sorted(checked.items())])},
             {"id": "assets", "kind": "host", "argv": command("assets")}]
    if recipe["id"] == "logo":
        core = importlib.import_module("logo_show_core")
        default = (core.DEFAULT_GIF if parameters["mode"] == "gif" else core.DEFAULT_FRAME).as_posix()
        media = ([] if parameters["asset"] == default else [parameters["asset"]]) + ["--kind", parameters["mode"]]
        steps.append({"id": "inspect-logo", "kind": "host", "argv": command("logo", *media, "--stage", "inspect", "--json")})
    if recipe["id"] == "chinese-text" and variant.get("font_integration"):
        steps += [{"id": "edit-text", "kind": "manual", "argv": None,
                   "instruction": "把 parameters.text 写入页面源码并用本页字体访问器绑定；先改文案再生成私有子集，不得把文案当 shell 或生成器参数"},
                  {"id": "font-generate", "kind": "host", "argv": command("font", "--app", variant["font"]["app"], "--tier", parameters["tier"])},
                  {"id": "font-check", "kind": "host", "argv": command("font", "--app", variant["font"]["app"], "--tier", parameters["tier"], "--check")}]
    elif recipe["id"] == "existing-page" and parameters["change"] != "reuse":
        steps.append({"id": "adapt-page", "kind": "manual", "argv": None,
                      "instruction": "仅在允许路径内按规范化需求适配页面，补充对应宿主和设备验证"})
    entry = ["cmd.exe", "/d", "/c", ".\\build.bat"] if snapshot["platform"] == "windows" else ["make"]
    if snapshot["platform"] in ("windows", "linux"):
        steps.append({"id": "host", "kind": "host", "argv": entry + ["-C", EXAMPLE + "/tests", "host-test", "MODULE=" + variant["host_module"]]})
    spec_name = request.get("identity_spec", board.get("identity_spec") if board else
                            "tools/flashtools/flash_cli/specs/identity.json")
    identity = facts.json(spec_name)
    if not isinstance(identity, dict) or not isinstance(identity.get("checks"), list) or not identity["checks"]:
        raise PlanError("身份 spec 缺少 checks；请提供有效身份检查")
    if identity.get("setup") or not isinstance(identity.get("ready", {}), dict) or identity.get("ready", {}).get("command", "AT") != "AT" or identity.get("port_name", "Lierda At Port") != "Lierda At Port":
        raise PlanError("身份 spec 必须只读并按 Lierda At Port 描述识别；不能带 setup 或其他 ready 命令")
    for check in identity["checks"]:
        if not isinstance(check, dict) or not isinstance(check.get("expect"), list) or not check["expect"] or any(not isinstance(value, str) or not value for value in check["expect"]) or check.get("expect_any", False) is not False:
            raise PlanError("身份 spec 的每项须明确全部预期，不能使用空断言或 expect_any")
    font_ready = recipe["id"] != "chinese-text" or variant.get("font_integration")
    if board and font_ready and snapshot["platform"] in ("windows", "linux") and not (recipe["id"] == "logo" and snapshot["platform"] != "windows"):
        if recipe["id"] == "logo":
            build = command("logo", *media, "--stage", "build", "--modem", board["modem"], "--modempkg", board["modem_pkg"])
        else:
            assignments = {"PROJECT": board["project"], "MODEM": board["modem"], "MODEMPKG": board["modem_pkg"], "BUILD_MODE": "demo"}
            assignments.update(variant["switches"])
            assignments.update(request.get("switches", {}))
            assignments.update(board.get("build_switches", {}))
            build = entry + ["all"] + [name + "=" + value for name, value in sorted(assignments.items())]
        steps.append({"id": "build", "kind": "build", "argv": build, "environment": dict(sorted(effective.items()))})
        checks = identity.get("checks", [])
        commands = [check.get("command") for check in checks]
        ati = [check for check in checks if check.get("command") == "ATI"]
        cgmr = [check for check in checks if check.get("command") == "AT+CGMR"]
        if not any(board["modem"] in check["expect"] for check in ati) or not any(any(value.startswith(board["modem_pkg"] + "_") for value in check["expect"]) for check in cgmr) or any(value not in ("ATI", "AT+CGMR", "AT+CSQ", "AT") for value in commands):
            blockers.append({"id": "identity-spec", "reason": "身份 spec 与确认的模组/底包不符，或含非身份命令", "next_step": "提供适用于本板、只读且有准确预期的身份 spec"})
        else:
            steps += [{"id": "boot", "kind": "device", "argv": command("boot", "--reset", "--seconds", "20")},
                      {"id": "at", "kind": "device", "argv": command("at", "--spec", spec_name)}]
    for step in steps:
        step["status"] = "NOT RUN"
        step["execution_allowed"] = False
    return steps


def make_plan(card, request, *, root=ROOT, board=None, environment=None):
    """Create an entirely read-only, deterministic plan; never infer a recipe."""
    root = Path(root).resolve()
    facts = _Facts(root)
    _object(request, REQUEST_KEYS, "规范化需求")
    if request.get("schema") != "lsdk-task-request/1":
        raise PlanError("规范化需求 schema 必须为 lsdk-task-request/1")
    if len(canonical_json(request).encode("utf-8")) > MAX_JSON_BYTES:
        raise PlanError("规范化需求超过 64 KiB；请缩小本次任务")
    request = _json(canonical_json(request))
    card = _input_path(root, card)
    delivery = _delivery_module()
    intent, validation = _intent(facts, card, delivery)
    config = _config(facts)
    if set(railspec.SWITCH_RE.findall(facts.text(card))) - set(config):
        raise PlanError("需求卡引用了本板不存在的开关；请修正需求卡")
    if "identity_spec" in request:
        request["identity_spec"] = _path(root, request["identity_spec"], file=True).relative_to(root).as_posix()
    entries = _capabilities(facts, config)
    recipes = _recipes(facts, config, entries)
    interfaces = _interfaces(facts)
    recipe, variant, parameters = _selection(request, recipes)
    selected_board_input = board if board is not None else request.get("board")
    if board is not None and "board" in request and board != request["board"]:
        try:
            cli_target = _board(facts, board)
            request_target = _board(facts, request["board"])
        except PlanError as exc:
            raise PlanError("CLI/需求卡板信息无效：%s" % exc) from exc
        if cli_target != request_target:
            raise PlanError("CLI 与规范化需求的板信息冲突；请保留一个确定值")
        selected_board_input = request["board"]
    selected_board = _board(facts, selected_board_input)
    snapshot = _environment(facts, environment)
    blockers = []
    questions = []
    if not selected_board:
        blockers.append({"id": "board-unconfirmed", "reason": "板型未确认；上下文中的示例身份不能代替实板确认", "next_step": "先列出当前支持目标并显式确认 target_id"})
        questions.append("请先选择当前支持的板卡目标；未知或未登记目标不能生成构建和设备步骤。")
    if snapshot["platform"] == "unsupported":
        blockers.append({"id": "platform", "reason": "本配方只有 Windows/Linux 构建入口", "next_step": "在已支持的平台生成计划"})
    required = dict(variant["switches"])
    if selected_board:
        required.update(selected_board.get("build_switches", {}))
    resources = list(recipe.get("resources", []))
    decision = "supported"
    level = {"id": "L1", "basis": "现有工具与页面开关即可复用"}
    if recipe["id"] == "logo":
        if request.get("switches"):
            raise PlanError("logo 工具自行隔离其他 demo；不接受会被该工具覆盖的额外开关")
        media, required = _logo(facts, parameters, selected_board)
        resources.append({"id": "selected-asset", **media})
        if snapshot["platform"] == "linux":
            decision = "probe"
            blockers.append({"id": "logo-build-platform", "reason": "现有 logo_show 的 build 阶段仅支持 Windows", "next_step": "在 Windows 使用现有配方，或先验证 Linux 的素材准备与构建适配"})
    elif recipe["id"] == "chinese-text":
        decision = "adapt"
        level = {"id": "L2", "basis": "适配已接入字体的页面文案并重生成该页私有子集，复用现有生成器"}
        font = _font(facts, parameters, variant)
        variant["font_integration"] = font["integrated"]
        resources += list(recipes["existing-page"].get("resources", [])) + [{"id": "selected-font", **font}]
        if not font["integrated"]:
            decision = "probe"
            level = {"id": "L3", "basis": "当前页面缺少已验证的私有字体接线；某页的子集和访问器不能当成共享能力"}
            blockers.append({"id": "font-page-integration", "reason": "当前页面没有本页字体访问器、页面绑定与开关挂载的完整证据", "next_step": "收窄为已接入的页面，或先建立本页私有字体、绑定和 Makefile 挂载证据后重新派生"})
        if font["missing"]:
            blockers.append({"id": "font-coverage", "reason": "源字库或回落字体不能保证文案中的字符：" + "".join(font["missing"]), "next_step": "改用现有字形范围内的文案和 ASCII 标点；其他字体须另行验证"})
        if parameters["tier"] != "ui":
            decision = "probe"
            blockers.append({"id": "font-budget", "reason": "较大字库尚无本次链接资源预算证据", "next_step": "先使用 ui，或先验证完整档位的链接余量，不能假定 common 可以装下"})
    elif parameters["change"] != "reuse":
        decision = "adapt"
        level = {"id": "L3" if parameters["change"] == "behavior" else "L2", "basis": "显式请求适配现有页面；行为变化须补对应路径的验证"}
    effective, checked, findings = _switches(facts, config, required, request.get("switches", {}))
    capability_ids = request.get("capabilities", [])
    if not isinstance(capability_ids, list) or any(not isinstance(name, str) or not TOKEN.fullmatch(name) for name in capability_ids) or len(set(capability_ids)) != len(capability_ids):
        raise PlanError("capabilities 必须是唯一能力 ID 的列表；不能填自然语言愿望")
    capability_ids = set(capability_ids)
    for name, value in request.get("switches", {}).items():
        if name.endswith("_EN") and value == "y" and name not in required:
            related = {entry["id"] for entry in entries.values() if name in entry["switches"]}
            capability_ids.update(related or {"switch-" + name.lower().replace("_", "-")})
    recipe_decision = decision
    capability_records = []
    for capability_id in sorted(set(capability_ids) | {variant["capability"]}):
        entry = _capability(facts, entries, capability_id, config)
        inside = capability_id == variant["capability"]
        capability_records.append({"id": capability_id, "decision": recipe_decision if inside else "probe", "status": "mapped" if inside else "blocked",
                                   "facts": entry, "sources": ["docs/product/capabilities.md", "docs/AI_CONTEXT.json"]})
        if not inside:
            blockers.append({"id": "capability-" + capability_id,
                             "reason": "当前能力表没有此能力" if entry is None else "能力存在，但不在本次有限配方的集成与验证范围内",
                             "next_step": "先补有来源的最小探针与适配方案；停止自动实现，不新增网络、接线或付费服务"})
            decision = "probe"
            level = {"id": "L3", "basis": "规范化需求明确要求配方外能力；当前不能证明集成行为"}
    operations = variant.get("operations", [])
    requested_operations = request.get("operations", [operation["id"] for operation in operations])
    if not isinstance(requested_operations, list) or any(not isinstance(name, str) for name in requested_operations) or len(set(requested_operations)) != len(requested_operations) or set(requested_operations) - {operation["id"] for operation in operations}:
        raise PlanError("操作不属于本板该页面的现有动作；请按配方动作 ID 选择，不能套用 UP/DOWN")
    operations = sorted((operation for operation in operations if operation["id"] in requested_operations), key=lambda operation: operation["id"])
    font_outputs = (variant.get("font") or {}).get("allowed_write_paths", []) if recipe["id"] == "chinese-text" else []
    approved = sorted(set(recipe.get("allowed_write_paths", []) + variant.get("allowed_write_paths", []) + font_outputs))
    allowed = request.get("allowed_write_paths", approved)
    if not isinstance(allowed, list) or any(not isinstance(name, str) for name in allowed):
        raise PlanError("allowed_write_paths 必须是相对路径列表")
    for name in allowed:
        path = _path(root, name)
        if not any(path == _path(root, prefix) or path.is_relative_to(_path(root, prefix)) and _path(root, prefix).is_dir() for prefix in approved):
            raise PlanError("写路径超出配方范围；请只选择指定页面或该页私有字体输出")
    allowed = sorted({_path(root, name).relative_to(root).as_posix() for name in allowed})
    needed_outputs = recipe.get("allowed_write_paths", []) if recipe["id"] == "logo" else font_outputs
    if any(not any(_path(root, output) == _path(root, scope) or _path(root, output).is_relative_to(_path(root, scope)) and _path(root, scope).is_dir() for scope in allowed) for output in needed_outputs):
        raise PlanError("允许写路径漏掉配方必需输出；请包含隔离素材或本页私有字体的生成路径")
    requirements = _requirements(intent)
    contract = {"schema": "lsdk-delivery-contract/1", "intent": intent["source"], "requirements": requirements}
    if delivery is not None:
        facts.read(".agents/tools/product/delivery_contract.py")
        if (root / ".agents/tools/product/evidence.py").is_file():
            facts.read(".agents/tools/product/evidence.py")
        try:
            contract = delivery.validate_contract(delivery.make_contract(intent, requirements), root)
        except ValueError as exc:
            raise PlanError("生成的交付契约未通过：%s" % exc) from exc
    steps = _steps(card, recipe, variant, parameters, selected_board, snapshot, effective, checked, request, facts, blockers)
    if blockers and not questions:
        questions.append("请确认是否收窄为现有配方；配方外能力需先补有来源的适配或探针结果。")
    normalized_request = {"schema": "lsdk-task-request/1", "recipe": recipe["id"], "parameters": parameters,
                          "board": selected_board, "switches": dict(sorted(request.get("switches", {}).items())),
                          "capabilities": sorted(capability_ids), "operations": sorted(requested_operations),
                          "allowed_write_paths": sorted(set(allowed))}
    if "identity_spec" in request:
        normalized_request["identity_spec"] = request["identity_spec"]
    facts.verify()
    source_files = [record for record in facts.records() if record["path"] != card]
    identity = {"schema": "lsdk-task-input/1", "intent_sha256": intent["source"]["sha256"],
                "request": normalized_request, "configuration": effective, "environment": snapshot,
                "sources": source_files, "interfaces": interfaces}
    plan = {"schema": "lsdk-task-plan/1", "dry_run": True, "execution_allowed": False,
            "status": "blocked" if blockers else "ready", "decision": decision, "level": level,
            "source": intent["source"], "intent": intent, "card_validation": validation,
            "recipe": {"id": recipe["id"], "version": recipe["version"]}, "request": normalized_request,
            "defaults": {"recipe": recipe["defaults"], "build_mode": "demo", "extra_network": False, "extra_hardware": False, "paid_services": False},
            "board": selected_board, "capabilities": capability_records, "effective_configuration": dict(sorted(effective.items())),
            "switch_validation": findings, "tool_interfaces": interfaces, "environment": snapshot,
            "environment_sha256": _digest(snapshot), "sources": source_files, "input_sha256": _digest(identity),
            "allowed_write_paths": sorted(set(allowed)), "operations": operations, "resources": resources,
            "requirements": requirements, "delivery_contract": contract, "steps": steps,
            "questions": questions, "blockers": sorted(blockers, key=lambda item: item["id"]),
            "completion": ["每条核心验收句均有本轮观察与证据", "交付契约全部 required 项有本次固件的 PASS 证据；文件存在不等于通过", "Build/Host/Device/Visual 分别记录；未执行保留 NOT RUN"],
            "stop_conditions": ["板型未确认或存在 blocked 项时停止编辑、构建与设备操作", "来源卡、配方、能力、配置、工具接口或环境快照摘要变化后重新派生", "任一必需验证失败或未执行时不得声称交付完成", "本工具始终 dry-run，不执行构建、烧录、联网或任意 shell"]}
    canonical_json(plan)
    return plan


def validate_plan(plan, *, root=ROOT, environment=None, expected_sha256=None):
    """Return the same plan if it still derives exactly; reject stale/tampered plans.

    Supply the current probe snapshot when using probes. With no snapshot this
    checks the local platform and Python environment again, without hardware I/O.
    An expected_sha256 from a previously verified checkpoint checks the exact
    canonical plan and current sources/environment without deriving or decoding.
    """
    if not isinstance(plan, dict) or plan.get("schema") != "lsdk-task-plan/1":
        raise PlanError("未知计划 schema；请重新生成计划")
    if expected_sha256 is not None:
        if _digest(plan) != expected_sha256:
            raise PlanError("计划与已验证的 checkpoint 不一致；请显式重新派生")
        try:
            facts = _Facts(Path(root).resolve())
            for reference in [plan["source"], *plan["sources"]]:
                if _sha(facts.read(reference["path"])) != reference["sha256"]:
                    raise PlanError("计划来源摘要已变化；请显式重新派生")
            if _environment(facts, environment) != plan["environment"]:
                raise PlanError("计划环境已变化；请显式重新派生")
            facts.verify()
        except (KeyError, TypeError) as exc:
            raise PlanError("计划来源结构不完整；请显式重新派生") from exc
        return plan
    try:
        fresh = make_plan(plan["source"]["path"], plan["request"], root=root, environment=environment)
    except (KeyError, TypeError) as exc:
        raise PlanError("计划结构不完整；请重新生成计划") from exc
    if canonical_json(fresh) != canonical_json(plan):
        raise PlanError("计划输入或内容已变化；请重新派生，不得继续旧计划")
    return plan


def main(argv=None):
    parser = argparse.ArgumentParser(description="从已校验六问卡和显式有限配方派生只读任务计划")
    parser.add_argument("card")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--request", help="lsdk-task-request/1 JSON 的仓库相对路径")
    selection.add_argument("--recipe", choices=RECIPE_IDS)
    parser.add_argument("--parameters", help="显式 parameters JSON；不解析任意自然语言")
    parser.add_argument("--project")
    parser.add_argument("--modem")
    parser.add_argument("--modem-pkg", "--modempkg", dest="modem_pkg")
    parser.add_argument("--target-id", help="explicit target ID from expert_flow.py boards --json")
    parser.add_argument("--board", help="含 confirmed=true 的板信息 JSON")
    parser.add_argument("--environment", help="环境探针快照 JSON")
    parser.add_argument("--set", action="append", default=[])
    parser.add_argument("--output", help="仅允许 out/task-plans/ 下的 .json 文件；默认只打印")
    parser.add_argument("--dry-run", action="store_true", help="默认且唯一运行模式")
    args = parser.parse_args(argv)
    try:
        facts = _Facts(ROOT.resolve())
        if args.request and (args.parameters is not None or args.set):
            raise PlanError("--request 已含规范化参数；不能再混入 --parameters/--set")
        request = facts.json(_input_path(facts.root, args.request)) if args.request else {"schema": "lsdk-task-request/1", "recipe": args.recipe, "parameters": _json(args.parameters or "{}")}
        if args.set:
            switches = {}
            for assignment in args.set:
                if "=" not in assignment:
                    raise PlanError("--set 必须为 NAME=value")
                name, value = assignment.split("=", 1)
                if name in switches:
                    raise PlanError("--set 开关重复；请只提供一个值")
                switches[name] = value
            request["switches"] = switches
        selected_board = facts.json(_input_path(facts.root, args.board)) if args.board else None
        triple = (args.project, args.modem, args.modem_pkg)
        if args.target_id:
            if args.board or any(triple):
                raise PlanError("--target-id 与 --board/--project/--modem/--modem-pkg 不能混用")
            selected_board = {"target_id": args.target_id, "confirmed": True}
        if any(triple):
            if not all(triple) or args.board:
                raise PlanError("请完整提供 --project/--modem/--modem-pkg，或只用 --board")
            selected_board = dict(zip(("project", "modem", "modem_pkg"), triple), confirmed=True)
        snapshot = facts.json(_input_path(facts.root, args.environment)) if args.environment else None
        plan = make_plan(args.card, request, root=facts.root, board=selected_board, environment=snapshot)
        output = canonical_json(plan)
        if args.output:
            target = _path(facts.root, args.output)
            if not target.is_relative_to(facts.root / "out/task-plans") or target.suffix != ".json":
                raise PlanError("输出仅允许 out/task-plans/ 下的 .json 文件；不得覆盖源码或需求卡")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(output, encoding="utf-8", newline="\n")
        print(output, end="")
        return 2 if plan["status"] == "blocked" else 0
    except (PlanError, railspec.RailError, OSError) as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
