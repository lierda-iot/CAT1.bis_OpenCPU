# LSDK 文档索引

> 本页只登记 `docs/` 下**对外公开**的文档；计划、复盘、内部参考、测试报告与过程日志统一归入 `docs/internal/`，不随对外发布物提供。
> 本页只登记真实存在的文件，`docs/` 下每个公开 Markdown 都必须在本页出现——由 `python .agents/tools/check_docs.py` 双向检查。

## 1. 入口

| 我是谁 | 从这里开始 |
| --- | --- |
| **不写代码**，想做个东西 | [这块板能给你什么](product/board-contract.md) → [从一句话到屏幕](guides/first-page-guide.md) → [产品轨总览](product/README.md) |
| **接入 AI 工具 / Vibe Coding** | [Vibe Coding 用户使用说明](LSDK_VibeCoding用户使用说明.md) |
| **SDK 工程师**，要改代码 | [OpenCPU 接口文档](OpenCPU接口文档.md) → [开发与工程指南](development/README.md) → [板级硬件说明](../examples/L_CT4IT02_1698W/docs/hardware/board-guide.md) |
| **查故障 / 找一个坑** | [TROUBLESHOOTING](TROUBLESHOOTING.md) → 各模块的 `docs/` |
| **查这块板能做什么** | [产品能力总表](product/capabilities.md) → [板卡能力边界](product/board-contract.md) |
| **写 / 改文档** | [文档规范](doc-conventions.md) |
| **想查隐藏词** | [术语表](guides/glossary.md) |

## 2. SDK 接口与用户指南

| 文档 | 作用 |
| --- | --- |
| [OpenCPU接口文档.md](OpenCPU接口文档.md) | SDK 对外接口与 demo 开关表 |
| [LSDK_VibeCoding用户使用说明.md](LSDK_VibeCoding用户使用说明.md) | AI 工具接入、闭环工作流、提示词模板与排障速查 |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | 常见症状、原因、证据与可复核命令 |
| [guides/first-page-guide.md](guides/first-page-guide.md) | 从一句话到屏幕的完整流程与示例 |
| [guides/glossary.md](guides/glossary.md) | 术语表与常见误解 |
| [guides/practice-projects.md](guides/practice-projects.md) | 从倒计时到位置牌的三个练手项目 |

## 3. 开发与工程指南

| 文档 | 回答什么 |
| --- | --- |
| [development/README.md](development/README.md) | 开发文档地图与阅读顺序 |
| [development/ai-guide.md](development/ai-guide.md) | AI Agent 工作手册：入口路由、上下文预算、决策权与交付 |
| [development/ai-guide-reference.md](development/ai-guide-reference.md) | 工作手册操作参考：烧录词、验开关、`cli.py`、专家流程、块目录（按需读） |
| [development/output-quality.md](development/output-quality.md) | 交付输出质量契约：六维、自检与证据 |
| [development/vibe-coding-architecture.md](development/vibe-coding-architecture.md) | VibeCoding 的工作流底座与设计原则 |
| [development/wish-runtime.md](development/wish-runtime.md) | 许愿任务执行、覆盖检查与证据归档 |
| [development/golden-tasks.md](development/golden-tasks.md) | 黄金任务回归集 |
| [development/golden-results.md](development/golden-results.md) | 黄金任务结果台账 |
| [development/skill-routing-scenarios.md](development/skill-routing-scenarios.md) | 技能路由场景与边界 |
| [development/release-and-archive.md](development/release-and-archive.md) | 收尾、归档、验收与交接 |
| [development/app-center-metadata.md](development/app-center-metadata.md) | 应用中心卡片与详情元数据的修改方式 |
| [development/engineering/build-and-test.md](development/engineering/build-and-test.md) | 编译、测试入口与退出码 |
| [development/engineering/environment-setup.md](development/engineering/environment-setup.md) | 环境准备与常见环境问题 |
| [development/engineering/coding-conventions.md](development/engineering/coding-conventions.md) | C 代码约定与背后的硬件事实 |
| [development/engineering/display-and-fonts.md](development/engineering/display-and-fonts.md) | 显示与字库基础 |
| [development/engineering/lvgl-chinese-fonts.md](development/engineering/lvgl-chinese-fonts.md) | 中文字体生成、接入与验证 |
| [development/engineering/asset-pipeline.md](development/engineering/asset-pipeline.md) | 素材分类、转换与资产清单 |

## 4. 产品与能力

| 文档 | 作用 |
| --- | --- |
| [product/README.md](product/README.md) | 产品轨总览：从需求到验收 |
| [product/board-contract.md](product/board-contract.md) | 这块板能做什么、不能做什么 |
| [product/apps/README.md](product/apps/README.md) | 应用交付档案清单 |
| [product/apps/baji-photo/README.md](product/apps/baji-photo/README.md) | 吧唧相册交付档案 |
| [product/apps/_TEMPLATE/README.md](product/apps/_TEMPLATE/README.md) | 应用交付档案模板 |
| [product/capabilities.md](product/capabilities.md) | 已支持能力、开关、默认值与证据入口 |
| [product/PRODUCT_INTENT_CARD.md](product/PRODUCT_INTENT_CARD.md) | 产品需求卡模板（六问） |
| [product/USER_ACCEPTANCE.md](product/USER_ACCEPTANCE.md) | 用户验收单与状态卡模板 |
| [product/examples/boot-logo-card.md](product/examples/boot-logo-card.md) | 填好的需求卡示例 |
| [product/intent/audio-meter.md](product/intent/audio-meter.md) | 需求卡示例：音量计 |
| [product/intent/progress-bar.md](product/intent/progress-bar.md) | 需求卡示例：进度条 |
| [product/capabilities/audio-playback.md](product/capabilities/audio-playback.md) | 语音播放能力卡 |
| [product/capabilities/chinese-font.md](product/capabilities/chinese-font.md) | 中文字体能力卡 |
| [product/capabilities/lcd-flush-alignment.md](product/capabilities/lcd-flush-alignment.md) | 写屏对齐能力卡 |
| [product/capabilities/power-loss-storage.md](product/capabilities/power-loss-storage.md) | 断电保存能力卡 |
| [product/capabilities/screen-capture.md](product/capabilities/screen-capture.md) | 抓帧回传能力卡 |
| [product/capabilities/screenshot-protocol.md](product/capabilities/screenshot-protocol.md) | 屏幕取帧协议能力卡 |

## 5. 文档维护

| 文档 | 作用 |
| --- | --- |
| [doc-conventions.md](doc-conventions.md) | 文档落点、索引登记、链接与写作规范 |

> 机读上下文见 `docs/AI_CONTEXT.json`（由生成器维护）。
