# 文档规范（docs/doc-conventions.md）

> 状态：生效。
> 适用：`docs/` 下全部文档；根目录 `AGENTS.md` 的落点规则。
> 本文件只回答四件事：**放哪、写什么、怎么标、怎么被检查**。
> 机器检查：`.agents/tools/check_docs.py`（规则 D1–D10，对照表见 §13）。

---

## 0. 语种

| 对象 | 规则 |
| --- | --- |
| 正文 | **中文**（内部 SDK，读者以中文为主） |
| 命令、路径、标识符、日志、代码 | 保持**英文**原样，便于复制粘贴 |
| `.c` / `.h` 注释 | **英文**（板级规则，见根 `AGENTS.md`） |
| 根 `README.md` / `README_ZH.md` | 公开门面对，已成对存在；本节不约束，也**不**推广到 `docs/` |
| `docs/**` | **不设** `*.zh_CN.md` 双语对：内部文档双语会引入翻译漂移债务。若将来开源，单独立项（代价：放弃国际贡献者路径） |

## 1. 五层落点（R1）

新增一篇文档时，除了在本索引登记，还要能被 `python .agents/tools/contextpack/doc_map.py`
归类（`must` / `on-demand` / `skip` × `meta`/`facts`/`rules`/`experience`/`process`/`human`）：
没被规则匹配到的页会让门禁直接红。判断依据是**要不要付字节**，不是"重不重要"这种感受。

文档按**寿命**分层，不按部门分。放错层的后果是：计划过期时把事实一起带走。

| 层 | 目录 | 放什么 | 不放什么 | 寿命 |
| --- | --- | --- | --- | --- |
| 元 | `docs/doc-conventions.md` | 规范本身 | 具体技术内容 | 年 |
| 原理 | `docs/development/vibe-coding-architecture.md`（原 `docs/analysis/` 已收进内部） | **为什么这样设计**（流水线、证据模型、取舍） | 操作步骤、参数 | 年 |
| 事实 | `docs/AI_CONTEXT.json`（生成物）、`docs/OpenCPU接口文档.md`、`examples/<board>/docs/`（板级硬件指南随板走） | 板子/平台**是什么** | 计划、过程 | 年 |
| 规范 | `docs/development/`（已有 `ai-guide.md`，`engineering/` 待建）、`.agents/skills/` | **怎么做**（命令、参数、口径） | 为什么这样设计 | 半年 |
| 内部过程 | `docs/internal/`（不入库、不出现在对外发布） | 计划、复盘、抽测、内部方案 | 对外正文、操作步骤 | 90 天 |
| 经验 | `docs/internal/reference/`、`docs/internal/samples/`、`examples/**/docs/`（公开面只留使用说明） | 踩过的坑、真实样本、现场证据 | 规划与承诺 | 月–年 |
| 人话 | `docs/product/`、`docs/guides/`（已有 `first-page-guide.md`） | 不写代码的人怎么开始 | 技术参数 | 年 |
| 过程 | `docs/internal/` | 计划、升级总纲、复盘 | 结论性事实 | 90 天（R8） |

根目录 Markdown 只允许：`AGENTS.md`（唯一规则入口）、由命令生成的桥接文件
（`CLAUDE.md` / `GEMINI.md` / `.github/copilot-instructions.md` /
`.cursor/rules/lsdk-agent.mdc`）、公开 `README.md` / `README_ZH.md`。
其他 Markdown 一律进 `docs/` 对应层（门禁 D9）。

## 2. 索引登记（R2）

- `docs/**`（**除** `docs/internal/**`）下的每个 `.md` 必须在
  `docs/README.md` 的「完整索引」里出现（门禁 D1）。
- `docs/README.md` 里登记的文件必须真实存在（门禁 D2）——**索引不许说谎**。
- 移动、改名、删除必须同步索引（与引用）。
- `docs/internal/**` 不登记：过程文档不进人读导航。

## 3. 链接（R3）

- 用**相对链接**；`#L12` 这类行锚点不算路径，检查器会先剥离片段再判断存在性。
- 指向生成物与产物目录（`out/`、`gccout/`、`dist/`）的路径**用反引号**，不要写成链接。
- 跨目录链接写完整相对路径（`../examples/<board>/...`），不要依赖当前工作目录。
- 门禁分档（避免一次改造把门禁憋红）：
  - `docs/`（除 `internal/`）→ **FAIL**
  - `examples/`、`tools/`、`rules/`、根 Markdown → 先 **WARN**，
    存量债记录在 `docs/internal/samples/check-docs-baseline.txt`，清完再升 FAIL。
  - `.agents/` 由现有的「引用完整性」门（`check_links.py`）负责，本规则不重复。

## 4. 三条红线（R4）

1. **零绝对路径**（不写盘符路径）。
2. **零固定 COM 号**：端口一律 `COMx` 占位，按**描述字符串**识别。
3. 解释器写 `python`，不写本机专用路径。

## 5. 事实与出处（R5）

- 每条硬件/行为事实必须给**出处**（文件路径 + 行号，或一条命令）与**日期**。
- 没在硬件或真机上验证过的，写 **未验证**，并说明"怎么才能验"。
- 不复述源码。讲**理由、边界、失败形态、验证方式**。
- 宁缺毋假：不确定就先不写，或写"待验证 + 探针方法"。

## 6. 长度（R6）

| 对象 | 上限 | 超了怎么办 |
| --- | --- | --- |
| `docs/**`（除 `internal/`）单文档 | **64 KB** | 拆成"概念 + 专题"两篇 |
| `docs/README.md`（门户/索引） | **16 KB** | 索引只留一行，细节进专题 |
| `docs/internal/**` | 不设上限 | 必须标状态与保质期（R8） |

64 KB 不是排版偏好，是上下文预算：单文档超过它，agent 就没法整篇读。

## 7. 抬头字段（R7）

按目录判，缺字段即视为未完成的文档：

| 类型 | 目录 | 必备抬头 |
| --- | --- | --- |
| 计划 | `docs/internal/plans/` | `> 状态：` `> 范围：` `> 起草：` `> 保质期至：` |
| 纪实 | `docs/internal/reference/` | `> 来源：` `> 日期：` `> 状态：已验证｜未验证` |
| 板级事实 | `examples/<board>/docs/` | `> 适用：` `> 最后核对：` |
| 操作规范 | `docs/development/` | `> 适用：` |
| 人话 | `docs/product/`、`docs/guides/` | `> 给谁看：` `> 下一步：` |

待建目录不强制（门禁只检查已存在的目录），但**新建第一篇时就要带头**。

## 8. 计划保质期（R8）

- `docs/internal/plans/*.md` 从 `> 起草：` 日期起 **90 天**。
- 到期必须三选一：
  1. **沉淀**：把结论搬进 `docs/internal/reference/` 或 `examples/<board>/docs/`，计划改成指针；
  2. **归档**：状态改「已作废」，保留原因（R11）；
  3. **续期**：写明为什么还要活着、下一个里程碑是什么。
- 门禁 D8 只对超期且状态仍为「待评审/执行中」的计划报 WARN。

## 9. 空脚手架禁令（R9）

只有标题、占位符、`TODO` 的目录不算文档。**宁可不建，也不建空的**——
空文件会让人以为"这里已经有人写过了"。门禁 D7 报 WARN。

## 10. 生成物（R10）

`docs/AI_CONTEXT.json`、桥接文件、客户端技能投影**不手改**：

```text
改源 → python .agents/tools/contextpack/gen_context.py --all      （机读上下文）
     → python .agents/tools/contextpack/sync_skill_roots.py --apply（桥接与投影）
```

`--check` 会检出漂移；生成物与源不一致时，以源为准。

**顺序很重要**：`gen_context.py` 的文档索引来自 `git ls-files docs`（只收**已跟踪**文件），
所以新增 `docs/*.md` 必须 **先 `git add`，再跑 `--all`**，否则新文档进不了索引，
提交后 `context pack drift` 门会红。受限沙箱（`workspace-write`）里这步会
`PermissionError`，需换 `danger-full-access` 会话执行——这是策略限制，不是工具坏。

## 11. 被取代的文档（R11）

**不删除**。做三件事：

1. 抬头 `> 状态：已作废（YYYY-MM-DD）`；
2. 第一段给出**指针**（新文档路径）与**原因**（为什么换）；
3. 保留原文——历史结论与当时的证据是可追溯资产。

删除只适用于"从未登记、也从未被引用"的草稿。

## 12. 人能读（R12）

- 标题写**结论**，不写主题词（"长按 2 秒和返回撞车"，不是"按键说明"）。
- 表格优先；单段 ≤ 5 行；一屏内能看懂"我该做什么"。
- 术语首次出现给一句人话解释——AI 不需要，但**决定要不要做的人**需要。
- 每篇给"**什么时候读我**"，不只给"我是什么"。

## 13. 机器检查对照表

| 规则 | 检查项 | 实现 | 档 |
| --- | --- | --- | --- |
| R1 落点 | D9 根目录白名单 | `check_docs.py` | FAIL |
| R2 索引 | D1 登记 + D2 反向索引 | `check_docs.py` | FAIL |
| R3 链接 | D3（分档：docs FAIL / 其余 WARN） | `check_docs.py` | FAIL/WARN |
| R4 红线 | D4 绝对路径 + 固定 COM 号 | `check_docs.py` | FAIL |
| R5 出处 | D10「未验证」计数（只报数） | `check_docs.py` | INFO |
| R6 长度 | D6 单文档 64 KB / 门户 16 KB | `check_docs.py` | FAIL |
| R7 抬头 | D5 按目录必备字段 | `check_docs.py` | FAIL |
| R8 保质期 | D8 超期计划 | `check_docs.py` | WARN |
| R9 空脚手架 | D7 | `check_docs.py` | WARN |
| R10 生成物 | `context pack drift` 门 | `check_all.py` | FAIL |
| R11 被取代 | 人工评审 | — | — |
| R12 对人有读性 | 人工评审 | — | — |

门禁登记：`.agents/tools/gates/check_all.py` 的 `GATES` 有一项 `docs conventions`，
`python .agents/tools/gates/check_all.py` 看到 `ALL_GATES_PASS` 即本文件全部机器项通过。

## 14. 模板在哪

模板**不建空文件**，按需从下面取现成样板：

| 模板 | 现成样板 |
| --- | --- |
| 计划（含状态/范围/保质期） | `docs/internal/plans/ai_docs_system_plan.md` §6.1 |
| 经验纪实（症状/诊断/根因/修法/验证/代价/不覆盖） | 同上 §6.2 |
| 板级章节（值 / 来源 / 冲突 / 怎么验） | 同上 §6.3 |
| 人话教学（三件先知道 / 五步法 / 需求模板） | 同上 §6.4 |
| 这份规范自身 | 本文件 |

## 15. 计划抬头（复制即用）

```markdown
# <主题> 计划

> 状态：待评审（YYYY-MM-DD）
> 范围：<只针对什么；参考哪些外部资料>
> 起草：YYYY-MM-DD
> 保质期至：YYYY-MM-DD（到期：沉淀 / 归档 / 续期+原因）
```

## 16. 发布页只写现状，历史进内部

发布页（`docs/**`、`README*`、技能说明）回答"现在是什么、证据在哪"；
"哪天做了什么、哪次被证伪"属于过程记录，放 `docs/internal/history/`（不入库、不发布）。

| 该留 | 该移 |
| --- | --- |
| 当前能力、当前限制、当前数值 | "~~没有 X~~：某日已实现" 这类完成史 |
| 证据时间戳（"真机某日实测：diff=0"） | 阶段流水账（"S4 已做完三步……"） |
| 一次事故的结论与判据链接 | 事故的逐日推进过程 |

判据：**删掉所有日期后，这句话对今天还成立吗？** 成立就留下，只留结论；
不成立就是历史，移入内部。证据时间戳例外——它是"这条结论何时成立"的凭据。

---

## 附：为什么有这份文件

2026-11-24 的实测：`docs/README.md` 有 2 处指向不存在文件的引用，
而仓库唯一的链接检查器只扫 `.agents/`——**门禁是绿的，索引是假的**。
同一时期 `docs/internal/plans/` 累积了 11 份计划约 445 KB，没有一篇
把结论沉淀成可检索的事实。这份规范的作用就是把这两类事故变成会红的检查。
