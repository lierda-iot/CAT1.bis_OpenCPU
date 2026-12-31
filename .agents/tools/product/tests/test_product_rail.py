#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Behavior tests for the product rail: intent card, acceptance sheet, status card.

The rail's promise is narrow and testable: an artifact a non-programmer wrote is
either complete and self-consistent, or the checker says exactly what to fix.
Every test here is a negative sample first - a card that *looks* filled and must
still fail - because the failure mode this rail guards against is the false
green, not the missing file.

Run with: python .agents/tools/product/tests/test_product_rail.py
"""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import acceptance
import archive
import check_claims
import evidence
import intent_card
import railspec
import statuscard

ROOT = railspec.ROOT
EXISTING_ASSET = "examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/lierda_boot_360x360_30f.gif"

GOOD_CARD = """# 产品需求卡：开机显示公司 logo

## Q1 用户一开机看到什么

屏幕中间出现我们公司的 logo，白底，2 秒后进入首页。

## Q2 用户怎么操作

按 UP/DOWN 翻页；短按 OK 进入；长按 OK 返回首页。

## Q3 关电再开要记住什么

记住当前页面。

## Q4 出错时用户看到什么

显示「设备未连接」，自动重试。

## Q5 用什么素材

{asset}

## Q6 我怎么判断这次做对了

- 看到：开机 2 秒内出现我给的图，没有 Lierda 字样
- 听到：按键时有「滴」一声

## 明确不做

不做触摸，不做联网，不改其他页面。
"""


def write(tmp, name, text):
    path = Path(tmp) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path)


def run(main, argv):
    """Run a tool's main() capturing stdout, return (code, text)."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(argv)
    return code, buffer.getvalue()


class IntentCardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def card(self, text):
        return write(self.tmp.name, "card.md", text)

    def test_blank_template_is_refused(self):
        code, _ = run(intent_card.main, ["--new", str(Path(self.tmp.name) / "new.md")])
        self.assertEqual(code, 0)
        code, out = run(intent_card.main, [str(Path(self.tmp.name) / "new.md")])
        self.assertEqual(code, 1, out)
        self.assertIn("还没回答", out)

    def test_complete_card_passes(self):
        path = self.card(GOOD_CARD.replace("{asset}", EXISTING_ASSET))
        code, out = run(intent_card.main, [path])
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_missing_question_fails(self):
        broken = GOOD_CARD.split("## Q3")[0] + "## Q4" + GOOD_CARD.split("## Q4")[1]
        code, out = run(intent_card.main, [self.card(broken.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 1)
        self.assertIn("Q3", out)

    def test_unobservable_acceptance_fails(self):
        vague = GOOD_CARD.replace(
            "- 看到：开机 2 秒内出现我给的图，没有 Lierda 字样\n- 听到：按键时有「滴」一声",
            "- 运行正常，感觉很流畅")
        code, out = run(intent_card.main, [self.card(vague.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 1)
        self.assertIn("可观察", out)

    def test_empty_not_doing_fails(self):
        text = GOOD_CARD.replace("不做触摸，不做联网，不改其他页面。", "暂无")
        code, out = run(intent_card.main, [self.card(text.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 1)
        self.assertIn("明确不做", out)

    def test_missing_asset_fails_unless_declared(self):
        text = GOOD_CARD.replace("{asset}", "images/company-logo.png")
        code, out = run(intent_card.main, [self.card(text)])
        self.assertEqual(code, 1)
        self.assertIn("素材不存在", out)
        declared = GOOD_CARD.replace("{asset}", "images/company-logo.png（后补）")
        code, out = run(intent_card.main, [self.card(declared)])
        self.assertEqual(code, 0, out)

    def test_no_asset_is_a_decision_not_a_gap(self):
        # "这一版不需要素材" is a complete answer: a progress bar drawn from
        # colour blocks must pass strictly, without inventing a file name.
        text = GOOD_CARD.replace("{asset}", "不需要素材，用色块画横条，字用现有字库。")
        code, out = run(intent_card.main, ["--strict", self.card(text)])
        self.assertEqual(code, 0, out)
        self.assertIn("不需要素材", out)

    def test_silent_asset_answer_still_warns(self):
        text = GOOD_CARD.replace("{asset}", "到时候再说。")
        code, out = run(intent_card.main, [self.card(text)])
        self.assertEqual(code, 0, out)
        self.assertIn("WARN", out)

    def test_unknown_switch_fails(self):
        text = GOOD_CARD.replace("记住当前页面。", "记住当前页面，打开 APP_NOT_REAL_EN。")
        code, out = run(intent_card.main, [self.card(text.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 1)
        self.assertIn("不存在", out)

    def test_technical_terms_warn_but_pass(self):
        text = GOOD_CARD.replace("记住当前页面。", "记住当前页面；MODEM 用 NT26F9D0，端口 COM" + "4。")
        code, out = run(intent_card.main, [self.card(text.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 1, out)  # a fixed port number is a red line, so it must fail
        self.assertIn("固定串口号", out)
        text = GOOD_CARD.replace("记住当前页面。", "记住当前页面；MODEM 用 NT26F9D0。")
        code, out = run(intent_card.main, [self.card(text.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 0, out)
        self.assertIn("WARN", out)
        code, _ = run(intent_card.main, ["--strict", self.card(
            GOOD_CARD.replace("记住当前页面。", "记住当前页面；MODEM 用 NT26F9D0。").replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 1)

    def test_absolute_path_fails(self):
        text = GOOD_CARD.replace("记住当前页面。", "记住当前页面，素材在 D:" + "\\shots\\logo.png。")
        code, out = run(intent_card.main, [self.card(text.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 1)
        self.assertIn("绝对路径", out)

    def test_json_envelope(self):
        code, out = run(intent_card.main, ["--json", self.card(GOOD_CARD.replace("{asset}", EXISTING_ASSET))])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertTrue(data["ok"])
        self.assertEqual(data["output"]["artifact"], "intent-card")
        self.assertEqual(data["output"]["verdict"], "PASS")


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def sheet(self, **states):
        body = acceptance.TEMPLATE.format(
            title="开机显示 logo", build="20261124", stamp="2026-11-24 10:15",
            actions=acceptance._render_actions(("UP 键：翻页", "DOWN 键：翻页", "OK 键：进入")))
        for section, replacement in states.items():
            body = body.replace(section, replacement)
        return write(self.tmp.name, "sheet.md", body)

    def test_fresh_sheet_is_not_verified(self):
        code, _ = run(acceptance.main, ["--new", "--out", str(Path(self.tmp.name) / "acc"),
                                        "--title", "开机显示 logo"])
        self.assertEqual(code, 0)
        generated = next((Path(self.tmp.name) / "acc").glob("*.md"))
        code, out = run(acceptance.main, [str(generated), "--summary"])
        self.assertEqual(code, 1)
        self.assertIn("NOT VERIFIED", out)

    def test_filled_sheet_passes(self):
        body = acceptance.TEMPLATE.format(
            title="开机显示 logo", build="20261124", stamp="2026-11-24 10:15",
            actions=acceptance._render_actions(("UP 键：翻页", "DOWN 键：翻页", "OK 键：进入")))
        body = body.replace("- [ ] 屏幕上出现了我描述的画面\n- 证据：",
                            "- [x] 屏幕上出现了我描述的画面\n- 证据：docs/README.md")
        body = body.replace("- [ ] UP 键：翻页", "- [x] UP 键：翻页")
        body = body.replace("- [ ] DOWN 键：翻页", "- [x] DOWN 键：翻页")
        body = body.replace("- [ ] OK 键：进入\n- 证据：",
                            "- [x] OK 键：进入\n- 证据：三个键都有反应，屏幕跟着翻页")
        body = body.replace("- [ ] 拔电 5 秒再上电，要保留的东西还在\n- 证据：",
                            "- [x] 拔电 5 秒再上电，要保留的东西还在\n- 证据：docs/README.md")
        body = body.replace("- [ ] 换一块同型板仍然成立\n- 证据：",
                            "- [—] 换一块同型板仍然成立\n- 证据：只有一块板")
        body = body.replace("- [ ] 我认为这次做对了\n- 说明：",
                            "- [x] 我认为这次做对了\n- 说明：就是我要的效果")
        code, out = run(acceptance.main, [write(self.tmp.name, "ok.md", body)])
        self.assertEqual(code, 0, out)
        self.assertIn("PASS", out)

    def test_tick_without_evidence_fails(self):
        body = acceptance.TEMPLATE.format(
            title="x", build="y", stamp="z", actions=acceptance._render_actions(("a", "b", "c")))
        body = body.replace("- [ ] 屏幕上出现了我描述的画面", "- [x] 屏幕上出现了我描述的画面")
        code, out = run(acceptance.main, [write(self.tmp.name, "bad.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("勾了但", out)

    def test_tick_with_missing_file_fails(self):
        body = acceptance.TEMPLATE.format(
            title="x", build="y", stamp="z", actions=acceptance._render_actions(("a", "b", "c")))
        body = body.replace("- [ ] 屏幕上出现了我描述的画面\n- 证据：",
                            "- [x] 屏幕上出现了我描述的画面\n- 证据：out/shots/not-there.jpg")
        code, out = run(acceptance.main, [write(self.tmp.name, "bad2.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("不存在", out)

    def test_na_without_reason_fails(self):
        body = acceptance.TEMPLATE.format(
            title="x", build="y", stamp="z", actions=acceptance._render_actions(("a", "b", "c")))
        body = body.replace("- [ ] 换一块同型板仍然成立", "- [—] 换一块同型板仍然成立")
        code, out = run(acceptance.main, [write(self.tmp.name, "bad3.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("理由", out)

    CARD = """# 产品需求卡：实验进度

## Q1 用户一开机看到什么

屏幕上有一根横条。

## Q2 用户怎么操作

- 短按 OK：加 5%
- 长按 OK 2 秒：清零

### 硬件事实校正

| 卡片原话 | 落到本机 |
| --- | --- |
| 短按 OK：+5% | **短按 PWRKEY**：+5% |
| 长按 OK 2 秒：清零 | **长按 PWRKEY 2 秒**：清零 |
| 按 UP 翻页 | **不需要翻页**：这一页就是屏幕 |

## Q3 关电再开要记住什么

什么都不记。
"""

    def test_actions_come_from_the_card_hardware_column(self):
        actions = acceptance.actions_from_card(self.CARD)
        self.assertEqual(actions, ["短按 PWRKEY：+5%", "长按 PWRKEY 2 秒：清零"])

    def test_actions_skip_rows_that_are_not_presses(self):
        actions = acceptance.actions_from_card(self.CARD)
        self.assertFalse([a for a in actions if "不需要" in a])

    def test_actions_fall_back_to_the_generic_trio(self):
        self.assertEqual(acceptance.actions_from_card("# 空卡"),
                         list(acceptance.DEFAULT_ACTIONS))

    def test_sheet_from_card_asks_no_arrow_keys(self):
        card = write(self.tmp.name, "card.md", self.CARD)
        code, _ = run(acceptance.main, ["--new", "--out", str(Path(self.tmp.name) / "acc2"),
                                        "--from-card", card])
        self.assertEqual(code, 0)
        body = next((Path(self.tmp.name) / "acc2").glob("*.md")).read_text(encoding="utf-8")
        self.assertIn("短按 PWRKEY", body)
        self.assertNotIn("UP 键", body)


class StatusCardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    GOOD = """# 状态卡：开机 logo

## 这次做完了什么

开机 2 秒内出现你给的图，你已经看到并确认。

## 证据在哪

- 画面：out/evidence/20261124/screen.jpg

## 下一步要你做什么

1. 按一下 UP 键，告诉我画面有没有变化。

## 风险与未验证

- 只在一块板（V01）上验过，V02 未验。
"""

    def test_blank_card_fails(self):
        code, _ = run(statuscard.main, ["--new", "--out", str(Path(self.tmp.name) / "sc")])
        self.assertEqual(code, 0)
        generated = next((Path(self.tmp.name) / "sc").glob("*.md"))
        code, out = run(statuscard.main, [str(generated)])
        self.assertEqual(code, 1)
        self.assertIn("空的", out)

    def test_good_card_passes(self):
        path = write(self.tmp.name, "good.md", self.GOOD)
        code, out = run(statuscard.main, [path])
        self.assertEqual(code, 0, out)

    def test_three_next_steps_fail(self):
        body = self.GOOD.replace(
            "1. 按一下 UP 键，告诉我画面有没有变化。",
            "1. 按一下 UP 键。\n2. 看一下屏幕。\n3. 拔电再上电。")
        code, out = run(statuscard.main, [write(self.tmp.name, "three.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("最多两件", out)

    def test_too_long_fails(self):
        body = self.GOOD.replace("## 风险与未验证\n\n- 只在一块板（V01）上验过，V02 未验。",
                                 "## 风险与未验证\n\n- " + "很长的一段说明" * 80)
        code, out = run(statuscard.main, [write(self.tmp.name, "long.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("篇幅", out)

    def test_health_block_complete_passes(self):
        body = self.GOOD + ("\n## 四行体检\n\n- Build: PASS\n- Host tests: PASS\n"
                            "- Device tests: PASS\n- Unverified: 没拍照，只有口述\n")
        code, out = run(statuscard.main, [write(self.tmp.name, "health-ok.md", body)])
        self.assertEqual(code, 0, out)
        self.assertIn("四行体检", out)

    def test_health_block_bad_value_fails(self):
        body = self.GOOD + ("\n## 四行体检\n\n- Build: OK\n- Host tests: PASS\n"
                            "- Device tests: NOT RUN\n- Unverified: 无\n")
        code, out = run(statuscard.main, [write(self.tmp.name, "health-bad.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("只认 PASS", out)

    def test_health_block_missing_device_line_fails(self):
        body = self.GOOD + ("\n## 四行体检\n\n- Build: PASS\n- Host tests: PASS\n"
                            "- Unverified: 无\n")
        code, out = run(statuscard.main, [write(self.tmp.name, "health-miss.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("Device tests", out)

    def test_card_without_health_block_still_passes_with_warning(self):
        code, out = run(statuscard.main, [write(self.tmp.name, "no-health.md", self.GOOD)])
        self.assertEqual(code, 0, out)
        self.assertIn("没有四行体检", out)

    def test_new_card_template_has_the_four_lines(self):
        code, _ = run(statuscard.main, ["--new", "--out", str(Path(self.tmp.name) / "sc2")])
        self.assertEqual(code, 0)
        body = next((Path(self.tmp.name) / "sc2").glob("*.md")).read_text(encoding="utf-8")
        for name in ("Build", "Host tests", "Device tests", "Unverified"):
            self.assertIn(name + ":", body)

    def test_merge_into_verdict(self):
        path = write(self.tmp.name, "good.md", self.GOOD)
        verdict = Path(self.tmp.name) / "verdict.json"
        verdict.write_text(json.dumps({"verdict": "PASS", "keep": 1}), encoding="utf-8")
        code, out = run(statuscard.main, [path, "--merge", str(verdict)])
        self.assertEqual(code, 0, out)
        data = json.loads(verdict.read_text(encoding="utf-8"))
        self.assertEqual(data["keep"], 1)
        self.assertIn("handoff", data)
        self.assertTrue(data["handoff"]["sections"]["风险与未验证"])
        self.assertEqual(len(data["handoff"]["next"]), 1)


class RailspecTests(unittest.TestCase):
    def test_hints_are_not_answers(self):
        body = "> 例：屏幕中间出现 logo\n\n"
        self.assertFalse(railspec.is_filled(body))
        self.assertTrue(railspec.is_filled("屏幕中间出现 logo，白底。"))

    def test_sections_ignore_blockquote_headers(self):
        text = "> ## Q1 这是提示不是标题\n\n## Q1 真标题\n\n内容\n"
        sections = railspec.split_sections(text, {"Q1": "Q1"})
        self.assertEqual(sections["Q1"], "内容")

    def test_switches_come_from_board_config(self):
        known = railspec.known_switches()
        self.assertIn("APP_BAJI_EN", known)
        self.assertNotIn("APP_NOT_REAL_EN", known)

    def test_red_line_patterns(self):
        self.assertTrue(railspec.ABS_PATH_RE.search("见 D:" + "\\shots\\a.png"))
        self.assertFalse(railspec.ABS_PATH_RE.search("端口 COMx 或 /dev/ttyUSB0"))
        self.assertTrue(railspec.FIXED_COM_RE.search("用 COM" + "7"))
        self.assertFalse(railspec.FIXED_COM_RE.search("用 COMx"))

    def test_vague_detection(self):
        self.assertTrue(railspec.vague_only("运行正常，很流畅"))
        self.assertFalse(railspec.vague_only("看到开机 2 秒内出现我给的图"))


class ArchiveTests(unittest.TestCase):
    """The archive page is the only thing that outlives a session."""

    PAGE = """# 演示档案

<!-- meta
slug: demo-app
title: 演示档案
date: 2026-11-24
branch: -
tag: -
acceptance: -
shot: -
-->

## 一句话需求

用户要一个能看的东西。

## 怎么做的

一个页面。

## 怎么证明它是对的

验收单 PASS。

## 分支与版本

分支 demo；无 tag。

## 已知限制

没拍照。

## 下一步

1. 拍一张。
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.apps = Path(self.tmp.name) / "apps"
        self.apps.mkdir()
        self._old_apps, self._old_index = archive.APPS, archive.INDEX
        archive.APPS = self.apps
        archive.INDEX = self.apps / "README.md"

    def tearDown(self):
        archive.APPS, archive.INDEX = self._old_apps, self._old_index
        self.tmp.cleanup()

    def _write_app(self, slug, body):
        target = self.apps / slug
        target.mkdir(parents=True, exist_ok=True)
        (target / "README.md").write_text(body, encoding="utf-8")
        return target

    def test_meta_roundtrip(self):
        meta = archive.parse_meta(self.PAGE)
        self.assertEqual(meta["slug"], "demo-app")
        self.assertEqual(meta["acceptance"], "-")

    def test_new_then_check_passes(self):
        code, _ = run(archive.main, ["--new", "--slug", "demo-app", "--title", "演示档案"])
        self.assertEqual(code, 0)
        self.assertTrue((self.apps / "demo-app" / "README.md").is_file())
        code, out = run(archive.main, ["--new", "--slug", "demo-app", "--title", "又一个"])
        self.assertEqual(code, 3, out)

    def test_slug_must_be_simple(self):
        code, _ = run(archive.main, ["--new", "--slug", "演示 应用", "--title", "x"])
        self.assertEqual(code, 2)
        self.assertFalse((self.apps / "演示 应用").exists())

    def test_index_drift_is_caught(self):
        self._write_app("demo-app", self.PAGE)
        self.assertEqual(run(archive.main, ["--index"])[0], 0)
        self.assertEqual(run(archive.main, ["--check"])[0], 0)
        # a hand-edited row must not survive
        index = self.apps / "README.md"
        index.write_text(index.read_text(encoding="utf-8").replace("[演示档案]", "[手改的名字]"),
                         encoding="utf-8")
        code, out = run(archive.main, ["--check"])
        self.assertEqual(code, 1)
        self.assertIn("索引与档案不一致", out)

    def test_missing_acceptance_fails(self):
        body = self.PAGE.replace("acceptance: -", "acceptance: out/acceptance/nope.md")
        self._write_app("demo-app", body)
        run(archive.main, ["--index"])
        code, out = run(archive.main, ["--check"])
        self.assertEqual(code, 1)
        self.assertIn("验收单不在了", out)

    def test_missing_section_fails(self):
        body = self.PAGE.replace("## 已知限制", "## 别的")
        self._write_app("demo-app", body)
        run(archive.main, ["--index"])
        code, out = run(archive.main, ["--check"])
        self.assertEqual(code, 1)
        self.assertIn("缺小节", out)

    def test_missing_readme_fails(self):
        (self.apps / "empty-app").mkdir()
        code, out = run(archive.main, ["--check"])
        self.assertEqual(code, 1)
        self.assertIn("没有 README.md", out)


class ClaimsLedgerTests(unittest.TestCase):
    """A PASS is only a claim; the ledger decides whether it is backed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _card(self, evidence, state="PASS"):
        return ("# 状态卡：自检\n\n## 这次做完了什么\n\n做完了。\n\n"
                "## 证据在哪\n\n" + evidence + "\n"
                "## 下一步要你做什么\n\n1. 按一下 UP 键。\n\n"
                "## 风险与未验证\n\n- 无。\n\n"
                "## 四行体检\n\n- Build: %s\n- Host tests: %s\n"
                "- Device tests: %s\n- Unverified: 无\n" % (state, state, state))

    def test_pass_with_existing_unrelated_file_fails(self):
        body = self._card("- 文件：docs/README.md\n")
        code, out = run(check_claims.main, [write(self.tmp.name, "c.md", body)])
        self.assertEqual(code, 1, out)

    def test_pass_without_evidence_fails(self):
        body = self._card("")
        code, out = run(check_claims.main, [write(self.tmp.name, "c.md", body)])
        self.assertEqual(code, 1)
        self.assertIn("没有一条可用证据", out)

    def test_missing_path_fails(self):
        body = self._card("- 文件：out/not-there.jpg\n")
        code, out = run(check_claims.main, [write(self.tmp.name, "c.md", body)])
        self.assertEqual(code, 1)

    def test_command_without_output_fails(self):
        body = self._card("- 命令：python .agents/tools/gates/check_all.py\n")
        code, out = run(check_claims.main, [write(self.tmp.name, "c.md", body)])
        self.assertEqual(code, 1)

    def test_whitelisted_unexecuted_command_with_output_fails(self):
        body = self._card("- 命令：python .agents/tools/gates/check_all.py -> ALL_GATES_PASS\n")
        code, out = run(check_claims.main, [write(self.tmp.name, "c.md", body)])
        self.assertEqual(code, 1, out)

    def test_not_run_needs_no_evidence(self):
        body = self._card("", state="NOT RUN")
        code, out = run(check_claims.main, [write(self.tmp.name, "c.md", body)])
        self.assertEqual(code, 0, out)

    def test_self_check_passes(self):
        code, out = run(check_claims.main, ["--self-check"])
        self.assertEqual(code, 0, out)


class SimRecordTests(unittest.TestCase):
    """The simulator writes execution records now, so the schema has to police them.

    A simulator PASS is a claim about pixels. What makes it checkable is the frame it
    compared; what makes it *not* a device claim is the kind. These three tests are the
    difference between "the simulator proved it" and "someone ran something".
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.capture = self._ppm("frames/pomodoro.ppm")
        self.reference = self._ppm("snapshots/pomodoro.ppm")

    def _ppm(self, name):
        return Path(write(self.tmp.name, name, "P6\n1 1\n255\n\x01\x02\x03"))

    def record(self, **overrides):
        record = {
            "schema": "lsdk-execution-record/1",
            "id": "demo-frame-pomodoro-0123456789ab",
            "executor": "run.py",
            "run_id": "sim-check-20261130",
            "kind": "sim",
            "check": "demo-frame",
            "subject": "demo:pomodoro",
            "acceptance_ids": [],
            "intent_sha256": "0" * 64,
            "started_at": "2026-11-30T14:00:00+00:00",
            "finished_at": "2026-11-30T14:00:01+00:00",
            "elapsed_s": 1.0,
            "status": "PASS",
            "exit_code": 0,
            "argv": ["sim-demo.exe", "--demo", "pomodoro"],
            "frame": {"w": 1, "h": 1, "sha256": "a" * 64, "id": "frame:aaaaaaaaaaaa",
                      "frames": 240},
            "artifacts": [evidence.artifact(self.reference, root=self.tmp.name),
                          evidence.artifact(self.capture, root=self.tmp.name)],
        }
        record.update(overrides)
        return record

    def test_a_sim_record_with_a_frame_is_accepted(self):
        evidence.validate_record(self.record(), root=self.tmp.name)

    def test_a_sim_pass_without_a_frame_is_refused(self):
        record = self.record(frame=None)
        with self.assertRaises(evidence.EvidenceError):
            evidence.validate_record(record, root=self.tmp.name)
        # and the writer refuses it before it can reach out/:
        target = Path(self.tmp.name) / "out" / "receipt.json"
        with self.assertRaises(evidence.EvidenceError):
            evidence.write_record(record, target, root=self.tmp.name)
        self.assertFalse(target.exists())

    def test_unknown_is_its_own_state_and_sim_is_its_own_kind(self):
        # "ran, but the conclusion is unreadable" must be recordable without a frame.
        evidence.validate_record(self.record(status="UNKNOWN", frame=None, exit_code=None),
                                 root=self.tmp.name)
        self.assertIn("sim", evidence.KINDS)
        self.assertIn("run.py", evidence.EXECUTORS)
        self.assertEqual(evidence.STATUSES - {"PASS", "FAIL", "NOT RUN", "BLOCKED",
                                              "NOT APPLICABLE"}, {"UNKNOWN"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
