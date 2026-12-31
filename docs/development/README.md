# 规范层（docs/development/）

> 适用：在本仓库执行任务的人与 agent。**先读 `ai-guide.md`，再按任务读工程篇。**

## 文档地图

| 文档 | 回答什么 | 什么时候读 |
| --- | --- | --- |
| [vibe-coding-architecture.md](vibe-coding-architecture.md) | **许愿式编程的底座**：失败模式、四层知识、六段流水线、三级证据链、上下文预算、决策权矩阵、门板分档 | 想理解这套底座为什么这样设计 |
| [ai-guide.md](ai-guide.md) | **agent 怎么干活**：入口路由、上下文预算、决策权、五字段交付、七种假绿、收尾清单 | 每次任务开头 |
| [ai-guide-reference.md](ai-guide-reference.md) | 操作参考：烧录词、验开关、`cli.py` 问/看/跑、跑批独占、专家流程与块目录 | 需要具体操作入口时 |
| [output-quality.md](output-quality.md) | **交付输出质量契约**：六维定义、十条自检、证据两种合法写法、谁核对、假绿对照 | 写交付物 / 填状态卡 / 写结论 |
| [golden-tasks.md](golden-tasks.md) | 6 个黄金任务：BSP 小修 / 文档修订 / 加页面 / 日志诊断 / 烧录交付 / 只读问答，各写必现事实与禁止动作 | 改规则 / 改技能 / 换模型后回归 |
| [golden-results.md](golden-results.md) | 黄金任务结果台账：日期 / 任务 / 结论 / 失败模式 / 证据 | 每次回归后记录 |
| [engineering/build-and-test.md](engineering/build-and-test.md) | 为什么 `all` 要 8 分钟而 `build` 只要 22 秒；五档测试与三种退出码；五种假绿 | 要改开关、跑测试、判断"这次该跑哪档" |
| [engineering/coding-conventions.md](engineering/coding-conventions.md) | C 代码每条规矩背后的硬件事实（512 B 栈、4 参数日志、core seam、资源所有者） | 写或改 `.c` / `.h` |
| [engineering/environment-setup.md](engineering/environment-setup.md) | 三个"缺件"错觉、85 字符路径硬约束、端口按描述识别 | 新机器首编 / 找不到工具 |
| [engineering/display-and-fonts.md](engineering/display-and-fonts.md) | 屏参、518,400 B 双帧缓冲、默认界面字体无中文字形、CJK 字库的真实体积 | 改界面 / 加图片 / 用户要中文 |
| [engineering/lvgl-chinese-fonts.md](engineering/lvgl-chinese-fonts.md) | 中文显示全流程：`lv_font_conv` 实跑、体积实测、接入、字形覆盖验证、故障顺序 | 用户要中文 / 中文显示空白 |
| [engineering/asset-pipeline.md](engineering/asset-pipeline.md) | 素材与字库的账：四类资产四条路径、6.64 MB 实测分类、`.agents/tools/assets` 三个命令、门禁守什么 | 加图片 / 换开机图 / 算 flash 预算 |
| [skill-routing-scenarios.md](skill-routing-scenarios.md) | 8 条正向 + 5 条边界场景：什么请求该选哪个技能、第一步做什么、不许做什么 | 改技能 / 新增技能 / 怀疑选错了技能 |
| [release-and-archive.md](release-and-archive.md) | 收尾五件事与完成判据：档案、纪实、门户登记、提交、交接卡；L1-L3 分级 | 屏幕对了之后 / 要交接 |

**操作细节不在这一层**：具体命令、参数、排障分支在 `.agents/skills/lsdk-*/`。
这里只放"为什么这么规定"与"判断标准"。

## 这一层与其他层的边界

| 层 | 放什么 | 例子 |
| --- | --- | --- |
| 原理 `docs/development/vibe-coding-architecture.md` | 整套底座为什么这样设计 | 四层知识、六段流水线、证据链 |
| **规范 `docs/development/`** | **单个工种怎么做才对** | 构建与测试矩阵、编码约定 |
| 操作 `.agents/skills/` | 一条条可执行命令 | `build.bat`、`flash.py`、`run_autotest.py` |
| 经验 `docs/reference/` | 踩过的坑与根因 | 屏幕所有权、NVRAM 512 B、PWRKEY 接管 |

判断口径：一段话如果**换个项目还能用**，放 `analysis/`；**只说本仓工种**，放这里；
**只有命令**，放技能；**只有踩坑现场**，放 `reference/`。
