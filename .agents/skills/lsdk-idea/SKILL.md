---
name: lsdk-idea
display_name_zh: 想法到产品
display_name_en: Idea to Product
description: 把不写代码用户的一句话想法（vibe coding 的 LCD 产品需求）变成可执行任务：先判级（免代码杠杆 / 页面级 / 能力级），只问六个产品问题，拿到屏上看得见的证据，用四问验收单收口，再写状态卡交接。有屏的页面先在 PC 模拟器出图（无硬件），再谈烧录。当用户说"我想做个…""能不能显示…""帮我加个页面""我不懂代码/我不会编程"或只给产品描述、不给任何技术参数时使用。不包含编译与烧录的执行细节、不包含 UI 框架改造、不包含对外发布与上架。
description_en: "Turn a non-programmer's plain-language idea into a levelled task: judge the level (no-code lever / page-level / capability-level), ask six product questions only, get on-screen evidence, close with a four-question acceptance sheet and hand over with a status card. A screen page is first drawn in the PC simulator (no hardware) before any board work. Does not cover build/flash execution details, UI framework rework, or publishing."
version: v1.14
license: Apache-2.0
compatibility: "Windows or Linux host; Python 3.10+; the intent card, the acceptance sheet and the first on-screen frame need no hardware (PC simulator; its first run prepares SDL2 by itself); confirming on the real panel needs an L_CT4IT02_1698W board with confirmed MODEM/MODEMPKG and ports identified by description"
---

# 想法到产品

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `docs/product/README.md`
4. `docs/guides/first-page-guide.md`

> 禁止先读：`docs/internal/**`。

**先判级，再动手。** 用户不写代码时，最大的浪费不是写错代码，而是把"改一个开关"当成"开发一个功能"。
本技能只干三件事：判级、问六问、拿看得见的证据；编译与烧录用仓库现成命令，不在这里重述。

## 第 0 步 判级（决定后面全部动作）

先看 `docs/product/board-contract.md`（不能做什么）与
`docs/product/capabilities.md`（已经会什么：一条能力一行，开关/默认/冲突/证据都在里面，
且每行都被 `check_capabilities.py` 对着树核对过）。能做的直接答应，不能做的当场给替代方案
（例如「中文界面要图不要字」），别等烧录才发现。

判断"是不是免代码杠杆"就看后者：用户想要的东西如果已经有一行覆盖，这条就是开开关的量级，
不必走 L2 的脚手架。

| 级 | 用户原话长什么样 | 判定依据 | 你接下来做什么（详见第 2 步） |
| --- | --- | --- | --- |
| L1 免代码 | "开机显示我们的图""换成地球表盘""我只要吧唧和 MP3" | 仓库已有开关 / 素材 / 现成实现 | 一条命令 + 一张屏上图，当天交付 |
| L2 页面级 | "加一个记账页面""首页改成三栏" | 要新页面或布局，但复用现有框架与驱动 | 需求卡 → 五表契约 → 脚手架 → 屏上图 |
| L3 能力级 | "能不能连手机看照片""要能听懂我说话" | 要新驱动 / 新协议 / 新外设 | 先做可行性探针，结论可以是"做不到" |

判不了就问一句人话："这事是改现成的东西，还是新做一个？"——不要靠猜，也不要先说"我需要看看代码"。

## 第 1 步 六问（只问产品语言）

| # | 问什么 | 用户不答时的默认 | 猜错的代价 |
| --- | --- | --- | --- |
| Q1 | 一开机**看到**什么 | 沿用当前首页 | 自选画面多半不是他要的 |
| Q2 | **怎么操作**：哪个键、按多久、屏幕怎么变 | 单击翻页、长按返回 | "按键没反应" |
| Q3 | 关电再开**记住**什么 | 什么都不记 | 断电丢数据不算 bug |
| Q4 | **出错**时看到什么 | 保持黑屏 | 分不清坏了还是就这样 |
| Q5 | 用**什么素材**（图/字/声音，可后补） | 仓库自带默认素材 | "品牌名≠素材" |
| Q6 | 你**怎么判断做对了**（1–3 条，必须看得见） | 无默认，必须他自己写 | 没验收句就没人说"不对" |

- **Q2 要对齐硬件词表**：用户说"UP 键 / OK 键"是他那台设备的词，不一定是这块板的词。
  落笔前核一遍输入（`ctx.py board`；`lv_indev` = 触摸，`liot_pwrkey_callback_register` = 实体键）。
  板上没有的键当场改词并申报代价——照着他的键名写，写出来的是一页没人能操作的界面
  （2026-11-24：卡片写 UP/OK，实测只有 PWRKEY 一颗键；改成"短按 +5%、长按清零"，
  代价是长按不再关机）。
- **别把技术词问给不写代码的人**（`PROJECT`/`MODEM`/`MODEMPKG`/串口号/`BUILD_MODE`/分区地址）。
  能推导就推导（`AI_CONTEXT.json`、`examples/<工程>/config`、`rules/Makefile.modem`、端口描述），
  必须确认时换成他能答的问法（"板子丝印上是 V01 还是 V02"）。
- **不可代决**：板卡版本（V01/V02）、要不要清数据、出问题怎么退回上一版。
- **先查做不到的**：`python .agents/tools/contextpack/ctx.py capabilities --brief --unsupported`；
  需求落到其中一项，当场说"做不到/只能降级"并给替代，不要等写完代码才发现。

```bash
python .agents/tools/product/intent_card.py --new docs/product/intent/my-idea.md --title "开机显示我们组的图"
python .agents/tools/product/intent_card.py docs/product/intent/my-idea.md     # 六项校验，FAIL 会指名改哪一句
```

## 第 2 步 按级落地

### L1：先查现成杠杆，别写代码

| 用户说 | 现状 | 怎么做 |
| --- | --- | --- |
| 开机图 / GIF | **已达标** | `python tools/flashtools/flash_cli/logo_show.py <图或gif> --stage flash` |
| 表盘 / 皮肤 | 半成品 | 改 `APP_WATCHFACE_EN` + `APP_WATCHFACE_EARTH_2015_EN` 两个开关 |
| 应用组合 | 半成品 | 改 `APP_*_EN`；先看 `examples/L_CT4IT02_1698W/app/README.md` 的体积表 |
| 照片 / 素材库 | 半成品 | 相册实现已有，缺"用户放照片"的投放入口 |
| 声音 / 提示音 | 半成品 | mp3 / tone 链路已实测，注意格式与体积 |
| 文案 / 字号 | 已有字体管线；页面需适配 | 复用 `build_ui_font.py --app <页面目录>`；每页子集、控件绑定与动态字符范围分别验证，超范围先探针 |
| 配色 / 页面顺序 | 已有配色与导航；页面需适配 | 核对 `ui_core/ui_tokens.h`、`ui_page` 与实际页面引用；适配属 L2，不承诺配置即可覆盖所有页面 |

能力未覆盖时先说明已知与缺口，给有来源的最小探针或可实现的近似效果。

### L2：页面级

1. 需求卡过 G-P0（六问齐、验收句可观察）；
2. 五表契约：页面清单、控件与按键映射、数据存哪、异常表现、验收句；
3. 按既有骨架搭页面（目录骨架与挂载照 `examples/L_CT4IT02_1698W/` 现有 demo 抄）；
4. 先在 PC 模拟器出图（`examples/L_CT4IT02_1698W/sim/tools/run.py --demo <页>`；首次运行自动备 SDL2），再补宿主测试；`--only sim` 全绿后才烧板。

已校验需求可交 `.agents/tools/product/task_plan.py` 的有限配方生成只读计划；`wish.py` 执行预检与恢复，
不猜板型、不自动补配方外能力。严格覆盖、受控归档和回执见 `docs/development/wish-runtime.md`，按需读。

**歧义回到设计，不要进固件实现**：控件说不清就先画三行字确认，别写代码猜。

### L3：能力级

先写探针脚本或探针用例，产出一句结论（能做 / 不能做 / 有前提）。**允许结论是"做不到"**，
这比硬做两周再失败便宜。不承诺工期，不承诺"下周就能用"。

## 第 3 步 看得见的证据

- **第一张屏上图来自 PC 模拟器，不是板子**：`examples/L_CT4IT02_1698W/sim/tools/run.py` 开窗（首次自动备 SDL2；`--snapshot` 抓帧），或 `page_artifacts.py --page <页>` + `judge.py` 留 `kind=sim` 回执；`--only sim` 全绿再烧板。模拟器绿只算 Host tests，不顶设备绿。
- 屏上图只证明"**出现了**"，不证明"流畅、好看"。`painted=1` 是"程序说画了"，顶不了"用户看到了"。
- 复用现有 `vibe.py` 的 SHOT 解码与 golden；本轮未捕获时可拍照，旧截图不能冒充当次画面。
- 照片放 `out/evidence/<时间戳>/screen.jpg`，内联到报告并标注是人工拍摄。
- 编译后按会话已有设备安装授权推进；缺授权才确认。设备不在线时保留待验，不把宿主通过上推为设备通过。

## 第 4 步 收口：验收单 + 状态卡

```bash
python .agents/tools/product/acceptance.py --new --from-card docs/product/intent/<名字>.md --build <这次装的包>
python .agents/tools/product/acceptance.py out/acceptance/<时间戳>.md --summary
python .agents/tools/product/statuscard.py --new --out out/statuscard
python .agents/tools/product/statuscard.py out/statuscard/<时间戳>.md --merge out/vibe-<时间戳>/verdict.json
python .agents/tools/product/archive.py --new --slug <英文短名> --title "中文名"
python .agents/tools/product/archive.py --check
```

- **验收单必须从卡片生成**：`--from-card` 读 Q2「落到本机」列，第 2 栏就是这块板真有的键；
  未提供卡片时只生成待补操作，不猜方向键。
- 四问：看得见 / 按得动 / 断电还记得 / 换板成立。勾 `[x]` 必须给证据，`[—]` 必须写理由。
- 状态卡四段、全文建议 200 字以内，「下一步要你做什么」最多两件且动词开头。
- **交付报四行**（`Build`/`Host tests`/`Device tests`/`Unverified`，前三行只认
  `PASS`/`FAIL`/`NOT RUN`），写进状态卡「四行体检」，`statuscard.py` 会检查；见
  `AGENT_CONTRACT.md` §5.5。**不许把"编译成功"写成"设备验证成功"**。
- 机器 PASS 由 `check_claims.py` 按本轮需求摘要、声明类型和执行记录逐项核对；复跑命令不证明执行。
- **没勾就是没验证**：交付时说"画面未验证"，不要把"应该没问题"写成结论。
- 你替用户定的默认值，当场写进状态卡的"风险与未验证"，不要只留在对话里。
- **再留一页档案** `docs/product/apps/<slug>/`（需求/做法/证据/分支版本/限制/下一步）。
  状态卡给下一次，档案给三个月后；索引由档案 meta 派生，手改会被 `--check` 判红。

## 拒绝清单

| 用户说 | 你怎么答 |
| --- | --- |
| "直接帮我发布 / 上架" | 本仓库没有发布面；给导出包与说明，不承诺上架 |
| "这个功能明天就要"（L3） | 先探针，结论可能是否；工期由探针结论决定 |
| "运行正常就行" | 换成可观察的句子，否则验收单无法判 |
| "你随便定" | 用默认值，并当场申报选了什么、猜错的代价 |
| "帮我改成触摸屏版"（无驱动） | 归 L3，先确认硬件是否存在 |

## 交付前自检（五条，全过才算完）

1. 需求卡六项 PASS；
2. 有屏上图，或明确写"画面未验证"；
3. 验收单四问有结论（`PASS` 或 `NOT VERIFIED`，不允许空白）；
4. 状态卡四段齐全、下一步 ≤2 件；
5. 全程没有把技术参数问回给不写代码的用户；
6. 每个 `PASS` 都有证据（`文件：` 或 `命令：… -> …`），按
   `docs/development/output-quality.md` 写；`python .agents/tools/product/check_claims.py <卡>` 过。

## 与三专家状态机衔接（可选）

需要逐阶段可核证据时，在六问卡/验收单之外用 `python .agents/tools/product/expert_flow.py`：
`start` 起步，`question`/`answer` 管阻塞问题，`confirm-spec --confirm` 由用户确认规格；
确认前不得构建。`dispatch --to-role ...` 输出最小交接包，`status --json`/`final-read` 看当前状态。
规则、角色与 stale 见 `docs/development/ai-guide.md` 的“三专家阶段状态”条。
