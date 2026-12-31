---
name: lsdk-showcase-gif
display_name_zh: 宣传 GIF 生成
display_name_en: SDK Showcase GIF Generator
description: 生成或更新 LSDK 展示 GIF：核对来源，改文案、节奏、布局与色差，验收成片并登记资产。不包含产品开发、烧录或驱动改造。
description_en: Build or revise an LSDK showcase GIF, covering sources, copy, pacing, layout, color accuracy and final verification. Does not cover product development, flashing or driver work.
version: v3.1
license: Apache-2.0
compatibility: "LSDK workspace; Python 3.10+ with Pillow and Windows fonts."
---

# LSDK 展示 GIF

工程公开成片在 `examples/L_CT4IT02_1698W/docs/showcase/`，生成器只有
`examples/L_CT4IT02_1698W/tools/showcase/build_sdk_showcase.py` 一个文件；说明、源清单和
evidence 在 `docs/internal/examples/L_CT4IT02_1698W/docs/showcase/`。不要凭记忆假设版本、
路径或来源。

| 需要 | 先看 |
| --- | --- |
| 改版、取证、复跑 | [操作手册](references/OPERATIONS.md) |
| 故障与避坑 | [常见问题](references/SHOWCASE_GOTCHAS.md) |
| 输出校验 / 资产登记 | `scripts/check_showcase_output.py` · `scripts/register_showcase_assets.py` |

## 四步

1. **核对**：读当前 README、源清单、生成器；用 `config` 和页面源码确认事实。区分默认构建、
   展示构建、当前模拟器、归档真机、上游素材。
2. **只改展示层**：不写产品代码。只改同一个 `build_sdk_showcase.py`（没有 `_vN.py`
   副本）；历史快照与 evidence 放内部归档；每张证据保留来源、日期和 SHA-256；
   一个场景只放该场景的画面。
3. **画面优先**：一页一个标题、一句功能说明、一个来源标。圆屏 1:1、矩形图等比；
   相册保留 30 帧 × 100 ms；逐帧局部调色板、不抖动。
4. **验收**：实际解码 GIF 帧核对标题、Settings 标签、封面 Logo 和页脚；输出校验、资产
   登记、文档检查按实际结果记录。

## 当前内容约定

- 输出 GIF：`Lierda CAT.1bit.opensdk-app-showcase.gif`；联络表、封面、流程图、能力卡沿用 `sdk-app-showcase-*.png` / `vibe-*.png`。
- 全片页眉：`Lierda CAT.1bit OpenCPU SDK`（只在 `canvas()` 改一处）。
- 封面首张缩略图：`boot-05.png`（完整 Lierda Logo）；封面标题两级 `Lierda CAT.1bit` / `OPENSDK SHOWCASE`。
- 页脚：封面/收尾 `SDK SHOWCASE`；流程“从需求到验收”；能力“Vibecoding 能力”。画面不写“内部评审版”或过程版本/叙事字样。
- 薪资章展示名：`Pay Day / PAY DAY`，只改展示文案，不改产品代码。
- Settings 首图 `settings-icon.png` 是当前代码模拟器直出（下拉显示 `Icon`，Volume/Battery 为无硬件占位）；`settings-boardmap.png` 保留真机归档。不要写成当次真机采集。
- 其余保持：Tank 本板三态；相册太阳系 30 帧 × 100 ms；录音卡/番茄钟每张 6 帧；Earth 2015 表盘；无 Miss 消息/对讲机章节；GIF 不写版本号或应用数。

## 关键约束

- **版本继承**：唯一生成器会校验 `BASE` 指向的上一版清单/证据哈希；改某张继承图时在
  生成器中显式覆盖并注明，不修改历史归档。
- **输出边界**：脚本默认只把最终 GIF 写到公开树；封面、联络表、流程图、能力卡与源清单
  只写内部归档。公开 clone 没有 `docs/internal` 时不能重跑生成，只可报告 NOT RUN。
- **只改展示文案**：标题、品牌、页脚、Pay Day 等都改生成器中的单一入口/场景覆盖，不改 C 源码。
- **临时构建**：取帧前备份 `sim/tools/build.py`、shim 与页面源；取完恢复并重建默认模拟器。
- 改技能版本：同步 `.agents/skills/README.md` 与 `.agents/README.md`，跑 `validate_toolkit.py`、`make_release.py --build`、`--check`。
