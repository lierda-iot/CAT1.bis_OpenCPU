# 技能包维护约定（作者向）

> 本文件是 `AGENT_CONTRACT.md` 的**作者向**部分：写给"要改技能 / 加技能 / 分发投影"的人
> （也就是维护 AI 资产的 agent），**不写给跑任务的 agent**。
> 跑任务时只需要 `AGENT_CONTRACT.md`（缺参必问、假信号、上报格式、机器出口）。
>
> 分开的理由是上下文预算：这三节共 3.3 KB，每个任务都要读它，却没有一条能在
> "加个 demo / 烧个固件"时用上。预算见 `python .agents/tools/contextpack/context_cost.py`。

---

## 1. 技能层的可行交集（12 个技能已 12/12 满足）

要让同一份技能被全部客户端加载，`SKILL.md` 只需满足这 6 条——
多写、多嵌套、多字段都可能让某个客户端静默丢弃：

1. 路径必须是 `<技能根>/<name>/SKILL.md`，文件名精确为 `SKILL.md`（大写）；
2. 首行必须是 `---`，front-matter 以 `---` 单独一行闭合；
3. `name` **必须等于父目录名**，≤64，只含小写字母/数字/连字符
   （Copilot / Cline / Roo 对不匹配者是**静默不加载**，不报错）；
4. `description` 非空、≤1024，**同时含中英触发词**（客户端靠它做任务匹配）；
5. 顶层键只用 `name` / `description` / `compatibility` / `metadata`
   （`compatibility` 必须是**字符串** ≤500；扩展字段进 `metadata:`）；
6. 未知顶层键虽被忽略，但**不要依赖**它承载语义——老客户端读不到。

**刻意不做的事**：规则层的 `alwaysApply`(Trae/Cursor) / `applyTo`(Copilot) /
`paths`(Claude) / `trigger`(Antigravity/Windsurf) 四套关键字互不认，投影成本
远高于收益。**只投技能层，不投规则层**；规则层由根 `AGENTS.md` 独家承担。

## 2. 各客户端的发现根（照此分发，不要手抄目录）

| 客户端 | 仓库内技能发现根 | 规则层文件 |
| --- | --- | --- |
| Codex | `.agents/skills/`（另认 `$CODEX_HOME/skills/`） | `AGENTS.md` |
| Cursor | `.cursor/skills/`、`.agents/skills/`（另兼容 `.claude/skills/`） | `AGENTS.md` / `CLAUDE.md` |
| Claude Code | `.agents/skills`（旧客户端可按需 `--extra-root .claude/skills`） | `AGENTS.md`（仅当 cwd 及以上无 `CLAUDE.md`） |
| Copilot(VS Code) | `.github/skills/`；本地会话另读 `.claude/skills/`、`.agents/skills/` | `AGENTS.md` |
| Gemini CLI | `.gemini/skills/` 或 `.agents/skills/` | `GEMINI.md` |
| Trae | `.trae/skills/`（`.agents/skills/` 需开关） | `AGENTS.md`（需在设置启用） |
| Cline / Roo | `.cline/skills/`、`.roo/skills/`、`.agents/skills/` | `AGENTS.md` |
| DeepSeek Harness | `.dsh/skills/`、`.agents/skills/` | `AGENTS.md` 与 `CLAUDE.md` |

**默认只维护一个根**：`.agents/skills`。需要客户端专用发现根时，用预设或显式
路径生成，不手抄、不纳入仓库门禁或版本控制：

```bash
python .agents/tools/contextpack/sync_skill_roots.py --list-clients           # 谁读哪个根、状态
python .agents/tools/contextpack/sync_skill_roots.py --apply --client cursor   # 按预设投影
python .agents/tools/contextpack/sync_skill_roots.py --onboard --client cursor # 只读首次接入步骤
```

预设状态只有两种：`documented`（路径来自上表，还没在真实会话确认）与
`measured`（经当次客户端会话确认；没有记录不得升级）。`--extra-root` 仍可用于表外路径。
首次接入的只读步骤也可以直接跑 `--onboard`（不写盘）。

## 3. 分发：单一真源 + 一条命令

真源只有 `.agents/skills/`（入 git），客户端根目录是**投影**，不手改、不入 git：

```bash
python .agents/tools/contextpack/sync_skill_roots.py --check          # 门禁（只读），缺/漂移 → exit 1
python .agents/tools/contextpack/sync_skill_roots.py --apply          # 校验源技能与规则桥接
python .agents/tools/contextpack/sync_skill_roots.py --apply --extra-root .codex/skills
python .agents/tools/contextpack/sync_skill_roots.py --apply --mode junction   # 无第二份拷贝（Windows）
```

- 指定 `--extra-root` 时默认 `copy`；`junction`/`symlink` 省一份拷贝，但依赖
  客户端 glob 时是否跟随重解析点，若某客户端"技能没出现"就退回 `copy`。
- 显式 `--extra-root` 时会把投影根写进 `.git/info/exclude`，`git status` 保持干净。
- 单测（不需要硬件）：`python .agents/tools/contextpack/tests/test_sync_skill_roots.py`。

## 4. 改技能时的三道自检

```bash
python .agents/tools/validate_toolkit.py        # 结构/命名/版本/跨引用/体积
python .agents/tools/check_links.py             # 引用完整性
python .agents/tools/contextpack/sync_skill_roots.py --check   # 投影未漂移
```

 版本变了还要 `python .agents/tools/release/make_release.py --build`（重建 `release.json` 与 `dist/`）。

## 5. 技能互不依赖，密钥只有一份

每个技能自带 `prerequisites` / `workflow` / `outputs`，**不引用其它技能**——引用即意味着
单独加载一个技能会缺步骤。跨技能共享的口径只有三处，且都已固化：

| 共享口径 | 唯一实现 | 谁在验 |
| --- | --- | --- |
| 缺参必问 / 假信号 / 阻塞上报 | `AGENT_CONTRACT.md` | 各技能正文引用节号 |
| 路径与端口纪律（零绝对路径、`COMx` 占位） | `.agents/tools/product/railspec.py` | 各产物的单测 |
| 机读硬件事实 | `docs/AI_CONTEXT.json` | `gen_context.py --check` |

## 6. 接新板 / 新平台

`.agents/tools/contextpack/platforms.json` 是注册表（platforms + boards 两级，**只指路不存事实**）：

1. 注册表加条目：board 级指向 `examples/<PROJECT>/`（config / Makefile / iodriver.ini / AGENTS.md 机读），
   platform 级事实写成 `.agents/tools/contextpack/platforms/<name>.md`；
2. 跑 `python .agents/tools/contextpack/gen_context.py --all` 重生成 `docs/AI_CONTEXT.json`；
3. 跑 `python .agents/tools/contextpack/context_cost.py` 看新板有没有把某条任务轨挤过线；
4. 新增必读之前先删一条——预算门不看理由，只看字节。

`.agents/` 目录里只有六样：`README.md`（技能清单含版本列）、`AGENT_CONTRACT.md`（共同约定）、
本文件（作者向）、`SKILL_TEMPLATE.md`、`tools/`（`validate_toolkit.py` 结构/互引/版本，
`check_links.py` 引用完整性）、`skills/lsdk-*/`（各带 `references/` `scripts/` `agents/openai.yaml`）。
