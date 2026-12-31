# -*- coding: utf-8 -*-
"""app-center-meta 契约与门禁自测（纯宿主，不需要设备）。"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("app_center_meta_scan", HERE / "scan.py")
scan = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(scan)


def valid_doc(identifier: str, name: str, summary: str, *, category: str = "游戏与演示",
              tags: str = "演示, 交互", expected: str | None = None) -> str:
    expected = expected or "未实测：应显示页面，详见[技术说明](../demo_alpha.md)。"
    return "\n".join([
        "---",
        "id: " + identifier,
        "name: " + name,
        "summary: " + summary,
        "category: " + category,
        "tags: " + tags,
        "publisher: Lierda",
        "---",
        "",
        "# " + name,
        "",
        "## 玩法",
        "1. 进入应用，观察首屏。",
        "2. 按提示完成一次操作。",
        "",
        "## 预期",
        expected,
        "",
        "## 依赖",
        "仅使用当前工程源码；不声明额外能力。",
        "",
        "## 适合",
        "验证页面与交互；二次开发参考。",
        "",
    ])


class Fixture:
    def __init__(self, root: Path):
        self.root = root
        self.project = root / "examples" / "L_CT4IT02_1698W"
        self.matrix = self.project / "tools" / "pack" / "matrix.json"
        self.policy = self.project / "tools" / "pack" / "app-center-meta" / "policy.json"
        self.alpha_dir = self.project / "demo" / "src" / "demo_alpha" / "docs" / "store"
        self.alpha_dir.mkdir(parents=True)
        (self.alpha_dir / ".." / "demo_alpha.md").resolve().write_text("# 技术说明\n", encoding="utf-8")
        self.write_matrix([{"id": "demo.alpha", "title": "演示甲", "summary": "一句话摘要甲。"}])
        self.write_policy({
            "schema": "lsdk-app-center-meta-policy/1",
            "manualIds": ["demo.beta"],
            "matrixCopyMode": "warn",
            "historical": {
                "demo.old-alpha": {"disposition": "alias", "target": "demo.alpha"},
                "demo.gone": {"disposition": "retired", "reason": "无源码与 matrix 行"},
            },
        })
        self.write("demo.alpha", valid_doc("demo.alpha", "演示甲", "一句话摘要甲。"))
        self.write("demo.beta", valid_doc("demo.beta", "演示乙", "一句话摘要乙。", category="应用"))

    def write_matrix(self, rows: list[dict]) -> None:
        self.matrix.parent.mkdir(parents=True, exist_ok=True)
        self.matrix.write_text(json.dumps({
            "schema": "lsdk-pack-matrix/1",
            "artifacts": rows,
        }, ensure_ascii=False), encoding="utf-8")

    def write_policy(self, policy: dict) -> None:
        self.policy.parent.mkdir(parents=True, exist_ok=True)
        self.policy.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")

    def write(self, identifier: str, text: str, *, subdir: str = "demo_alpha") -> Path:
        directory = self.project / "demo" / "src" / subdir / "docs" / "store"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (identifier + ".md")
        path.write_text(text, encoding="utf-8")
        return path

    def check(self, **kwargs):
        return scan.scan_project(self.project, **kwargs)


class AppCenterMetaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="app-center-meta-")
        self.fixture = Fixture(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def assert_has(self, result, fragment: str):
        self.assertTrue(any(fragment in item for item in result["errors"]),
                        "errors=%r" % result["errors"])

    def test_valid_shared_source_round_trip(self):
        result = self.fixture.check()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["activeIds"], ["demo.alpha", "demo.beta"])
        self.assertEqual(len(result["docs"]), 2)
        parsed = scan.parse_document((self.fixture.alpha_dir / "demo.alpha.md").read_text(encoding="utf-8"),
                                     file_path=self.fixture.alpha_dir / "demo.alpha.md")
        self.assertEqual(parsed["meta"]["publisher"], "Lierda")
        self.assertEqual(parsed["meta"]["copy"]["howTo"],
                         ["进入应用，观察首屏。", "按提示完成一次操作。"])
        self.assertIn("技术说明", parsed["meta"]["copy"]["expect"])
        self.assertNotIn("verified", parsed["meta"])

    def test_m1_missing_doc_lists_expected_path(self):
        (self.fixture.alpha_dir / "demo.beta.md").unlink()
        result = self.fixture.check()
        self.assert_has(result, "[M1] 缺少说明 demo.beta")
        self.assert_has(result, "demo.beta.md")

    def test_m2_nested_out_of_bounds_file(self):
        nested = self.fixture.alpha_dir / "nested" / "demo.extra.md"
        nested.parent.mkdir()
        nested.write_text("---\nid: demo.extra\n---\n", encoding="utf-8")
        result = self.fixture.check()
        self.assert_has(result, "[M2] 越界路径")

    def test_m2_legacy_app_center_directory_is_rejected_with_new_path(self):
        legacy = self.fixture.alpha_dir.parent / "app-center"
        legacy.mkdir()
        (legacy / "demo.alpha.md").write_text(
            valid_doc("demo.alpha", "演示甲", "一句话摘要甲。"), encoding="utf-8")
        result = self.fixture.check()
        self.assert_has(result, "[M2] 旧目录 docs/app-center/")
        self.assert_has(result, "docs/store")
        self.assert_has(result, "docs/app-center/demo.alpha.md")

    def test_m3_filename_and_id_mismatch(self):
        self.fixture.write("demo.beta", valid_doc("demo.wrong", "演示乙", "一句话摘要乙。"))
        result = self.fixture.check()
        self.assert_has(result, "[M3]")
        self.assert_has(result, "demo.wrong")

    def test_m4_duplicate_id_lists_both_paths(self):
        self.fixture.write("demo.alpha", valid_doc("demo.alpha", "演示甲", "一句话摘要甲。"),
                           subdir="demo_copy")
        result = self.fixture.check()
        self.assert_has(result, "[M4] 重复 ID demo.alpha")
        dup = next(item for item in result["errors"] if "[M4]" in item)
        self.assertIn("demo_alpha", dup)
        self.assertIn("demo_copy", dup)

    def test_m5_m6_fields_category_length_tags(self):
        path = self.fixture.alpha_dir / "demo.alpha.md"
        text = valid_doc("demo.alpha", "名" * 25, "摘" * 41, category="不存在", tags="1,2,3,4,5,6,7")
        text = text.replace("publisher: Lierda", "publisher: Lierda\nunknown: x")
        path.write_text(text, encoding="utf-8")
        result = self.fixture.check()
        self.assert_has(result, "[M5] category 非法")
        self.assert_has(result, "[M5] 未知字段 unknown")
        self.assert_has(result, "[M6] name 超长：实际 25")
        self.assert_has(result, "[M6] summary 超长：实际 41")
        self.assert_has(result, "[M6] tags 超量：实际 7")

    def test_m7_missing_unknown_section_and_step_count(self):
        path = self.fixture.alpha_dir / "demo.alpha.md"
        text = valid_doc("demo.alpha", "演示甲", "一句话摘要甲。")
        text = text.replace("## 依赖", "## 没写过的小节")
        text = text.replace("1. 进入应用，观察首屏。", "一、进入应用。")
        path.write_text(text, encoding="utf-8")
        result = self.fixture.check()
        self.assert_has(result, "[M7] 缺少必填小节 ## 依赖")
        self.assert_has(result, "[M7] 未知小节 ## 没写过的小节")
        self.assert_has(result, "[M7] ## 玩法 第")
        steps = "\n".join("%d. 第 %d 步。" % (index, index) for index in range(1, 7))
        text = valid_doc("demo.alpha", "演示甲", "一句话摘要甲。")
        text = text.replace("1. 进入应用，观察首屏。\n2. 按提示完成一次操作。", steps)
        path.write_text(text, encoding="utf-8")
        self.assert_has(self.fixture.check(), "[M7] ## 玩法 最多 5 步，实际 6 步")

    def test_m8_forbidden_machine_fields(self):
        path = self.fixture.alpha_dir / "demo.alpha.md"
        text = valid_doc("demo.alpha", "演示甲", "一句话摘要甲。")
        for field in ("verified", "trust", "capabilities", "sha256", "version"):
            text = text.replace("publisher: Lierda", "publisher: Lierda\n%s: hand-filled" % field)
        path.write_text(text, encoding="utf-8")
        result = self.fixture.check()
        for field in ("verified", "trust", "capabilities", "sha256", "version"):
            self.assert_has(result, "[M8] 禁止字段 %s" % field)

    def test_m9_m10_claims_need_resolving_relative_evidence(self):
        path = self.fixture.alpha_dir / "demo.alpha.md"
        path.write_text(valid_doc("demo.alpha", "演示甲", "一句话摘要甲。",
                                  expected="已实测：显示正常。"), encoding="utf-8")
        result = self.fixture.check()
        self.assertEqual(result["errors"], [])
        self.assertTrue(any("[M9]" in item and "没有可解析的相对证据链接" in item
                            for item in result["warnings"]))
        path.write_text(valid_doc("demo.alpha", "演示甲", "一句话摘要甲。",
                                  expected="已实测：显示正常，见[记录](../demo_alpha.md)。"), encoding="utf-8")
        result = self.fixture.check()
        self.assertFalse(any("[M9]" in item for item in result["warnings"]))
        path.write_text(valid_doc("demo.alpha", "演示甲", "一句话摘要甲。",
                                  expected="未实测：见[不存在](../no-such.md)。"), encoding="utf-8")
        result = self.fixture.check()
        self.assert_has(result, "[M10] 断链")
        self.assert_has(result, "no-such.md")

    def test_m11_matrix_copy_drift_warns_then_fails(self):
        self.fixture.write_matrix([{"id": "demo.alpha", "title": "旧标题", "summary": "旧摘要"}])
        result = self.fixture.check()
        self.assertTrue(result["ok"])
        self.assertTrue(any("[M11]" in item and "旧标题" in item for item in result["warnings"]))
        policy = json.loads(self.fixture.policy.read_text(encoding="utf-8"))
        policy["matrixCopyMode"] = "fail"
        self.fixture.write_policy(policy)
        result = self.fixture.check()
        self.assertFalse(result["ok"])
        self.assert_has(result, "[M11]")

    def test_m12_historical_dispositions_and_ghost_docs(self):
        policy = json.loads(self.fixture.policy.read_text(encoding="utf-8"))
        policy["historical"]["demo.old-alpha"]["target"] = "demo.missing"
        policy["historical"]["demo.no-reason"] = {"disposition": "retired", "reason": ""}
        self.fixture.write_policy(policy)
        self.fixture.write("demo.ghost", valid_doc("demo.ghost", "幽灵", "没有源的说明。"))
        result = self.fixture.check()
        self.assert_has(result, "历史别名 demo.old-alpha")
        self.assert_has(result, "demo.no-reason 缺少 reason")
        self.assert_has(result, "不在活动上架清单")

    def test_m12_catalog_rejects_old_alias_retired_and_unknown(self):
        catalog = Path(self.tmp.name) / "catalog.json"
        catalog.write_text(json.dumps({"schema": "lsdk-catalog/1", "apps": [
            {"id": "demo.alpha"}, {"id": "demo.old-alpha"}, {"id": "demo.gone"}, {"id": "demo.unmapped"},
        ]}), encoding="utf-8")
        result = self.fixture.check(catalog_path=catalog)
        self.assert_has(result, "目录仍上架历史别名 demo.old-alpha -> demo.alpha")
        self.assert_has(result, "目录仍上架已退役 ID：demo.gone")
        self.assert_has(result, "目录项无历史归属：demo.unmapped")

    # ── manual app：工程根 docs/store 仅对 policy.manualIds 开放 ──────────────
    def _project_store(self) -> Path:
        directory = self.fixture.project / "docs" / "store"
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def test_manual_id_docs_can_live_in_project_docs_store(self):
        source = self.fixture.project / "demo" / "src" / "demo_alpha" / "docs" / "store" / "demo.beta.md"
        target = self._project_store() / "demo.beta.md"
        target.write_text(valid_doc(
            "demo.beta", "演示乙", "一句话摘要乙。", category="应用",
            expected="未实测：顶层说明不引用相对文件。"), encoding="utf-8")
        source.unlink()
        result = self.fixture.check()
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        self.assertIn("docs/store/demo.beta.md", result["docs"])

    def test_manual_id_duplicate_between_source_and_project_store_fails(self):
        source = self.fixture.project / "demo" / "src" / "demo_alpha" / "docs" / "store" / "demo.beta.md"
        target = self._project_store() / "demo.beta.md"
        target.write_text(valid_doc(
            "demo.beta", "演示乙", "一句话摘要乙。", category="应用",
            expected="未实测：顶层说明不引用相对文件。"), encoding="utf-8")
        result = self.fixture.check()
        self.assertFalse(result["ok"])
        self.assert_has(result, "[M4] 重复 ID demo.beta")
        self.assert_has(result, "docs/store/demo.beta.md")

    def test_non_manual_id_cannot_use_project_docs_store(self):
        source = self.fixture.project / "demo" / "src" / "demo_alpha" / "docs" / "store" / "demo.alpha.md"
        target = self._project_store() / "demo.alpha.md"
        target.write_text(valid_doc(
            "demo.alpha", "演示甲", "一句话摘要甲。",
            expected="未实测：顶层说明不引用相对文件。"), encoding="utf-8")
        source.unlink()
        result = self.fixture.check()
        self.assertFalse(result["ok"])
        self.assert_has(result, "[M2] 越界路径：docs/store/demo.alpha.md")
        self.assert_has(result, "[M1] 缺少说明 demo.alpha：期望 demo/src/<source>/docs/store/demo.alpha.md")

    def test_manual_id_missing_doc_reports_project_store_path(self):
        source = self.fixture.project / "demo" / "src" / "demo_alpha" / "docs" / "store" / "demo.beta.md"
        source.unlink()
        result = self.fixture.check()
        self.assertFalse(result["ok"])
        self.assert_has(result, "[M1] 缺少说明 demo.beta：期望 docs/store/demo.beta.md")


if __name__ == "__main__":
    unittest.main(verbosity=2)
