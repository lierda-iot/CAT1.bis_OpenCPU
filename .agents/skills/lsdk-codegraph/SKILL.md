---
name: lsdk-codegraph
display_name_zh: 代码图谱
display_name_en: CodeGraph Setup
description: Lierda OpenCPU SDK 工作站的环境准备：一条命令（setup_env.py）幂等地装齐并检测 CodeGraph 及其前置（Python/pyserial/Node/npm），再识别 CLI 版本是否达标、索引是否存在与健康，按需建索引与增量同步。当新机器接入、或遇到 "codegraph 未安装 / 命令找不到 / 索引过期 / 需要给 AI 提供代码图谱" 时使用。不包含编译、烧录、串口与 AT 验证等硬件操作。
description_en: "Workstation preparation for the Lierda OpenCPU SDK: one idempotent command (setup_env.py) installs and detects CodeGraph plus its prerequisites (Python/pyserial/Node/npm), then reports whether the CLI meets the version baseline and whether the repo index is healthy, optionally building or syncing it. Use when onboarding a new machine, or when hitting 'codegraph not found', 'stale index', or a request to give an agent a code graph. Does not cover build, flash, serial-log or AT verification."
version: v1.3
license: Apache-2.0
compatibility: "Windows（编译/烧录平台）优先，Linux/macOS 亦可；Node.js 18+ 与 npm（仅安装/升级 CLI 时必需）；磁盘剩余 ≥3 GB（本仓库索引约 1 GiB，建索引时还需临时空间）；首次建索引耗时数分钟"
---

# LSDK CodeGraph 环境准备

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `scripts/setup_env.py --help`
4. `scripts/check_codegraph.py --status`

> 禁止先读：`docs/internal/**`。

CodeGraph 是本地、离线、单机自足的**代码图谱索引器**（npm 包
`@colbymchenry/codegraph`）：把仓库解析成「文件 / 符号 / 调用边」的图存进项目根的
`.codegraph/`，供 agent 以 CLI 或 MCP 做「谁调用谁、影响面、符号在哪」的查询。
本技能负责把它**装好、验好、跑对**。

## 工具选择（先看这个）

| 目的 | 入口 | 是否改动本机 |
| --- | --- | --- |
| 新机器一次配好 | `python .agents/skills/lsdk-codegraph/scripts/setup_env.py` | **装缺的东西** |
| 只判断"能不能用" | `python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py` | 只读 |
| 顺便看索引状态 | 同上 + `--status`（慢：本仓库实测 17–64 s） | 只读 |
| 缺 CLI 就地安装 | 同上 + `--install` | `npm install -g`，改全局环境 |
| 首次建索引 | 同上 + `--index` | 写 `.codegraph/`，**重** |
| 更新索引 | 同上 + `--sync` | 写 `.codegraph/`，增量 |
| 查代码本身 | `codegraph query` / `callers` / `callees` / `impact` | 只读 |

一条铁律：**默认只读**。`check_codegraph.py` 的 `--install` / `--index` / `--sync`
都必须由用户显式要求才执行；配环境统一走 `setup_env.py`，不让人记两套开关。

## 快速开始

新机器一条命令配齐（幂等，可反复跑）：

```bash
python .agents/skills/lsdk-codegraph/scripts/setup_env.py --dry-run   # 先看它想装什么
python .agents/skills/lsdk-codegraph/scripts/setup_env.py             # 缺什么装什么
```

细粒度操作（只读体检 / 建索引 / 同步）走 `check_codegraph.py`：

```bash
python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py            # 只读体检
python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --status   # 加读索引状态
python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --index    # 首次建索引（重）
python .agents/skills/lsdk-codegraph/scripts/check_codegraph.py --sync     # 增量同步
```

排障用的等价外部命令：`npm install -g @colbymchenry/codegraph`（装/升级）、
`codegraph --version`（应 ≥ 1.6.2）、`codegraph upgrade --check`（查最新版）。
装完若仍"找不到"，是**新进程才读到新 PATH**：重开终端，或用 `npm prefix -g`
目录下的 shim 绝对路径。

## 一键环境安装（setup_env.py）

`setup_env.py` 是"帮我配环境"的**唯一入口**：一条命令把 CodeGraph 及前置条件备齐。
5 项：Python ≥ 3.10（只查）、`pyserial`（缺则装）、`py7zr`（可选）、Node.js + npm
（只查）、`codegraph` CLI（缺或过旧则装）。

**轻量**：纯标准库、单进程、无配置、装完不用重启；已配好的机器约 8 s 结束、零网络
请求；安装走 `--no-audit --no-fund`、输出进 `out/setup-logs/`；不装 Node.js / Python
（大下载 + 提权），不动 PATH，不碰 `.codegraph/`。

**可靠**：幂等，重跑永远安全；安装后用**同一套 probe 重新探测**——安装器 exit 0
不构成结论；装完**重新生成整个报告**，不手改旧行（旧做法把失败的项仍标成"已安装"）；
任一 FAIL 即 exit 1；版本注定不可满足时先查 registry，不为白跑升级等几分钟。

```bash
--dry-run | --check   只看计划，一步不改（推荐先跑）
--with-optional       顺带装可选依赖 py7zr
--min-cli 1.6.2       接受的 CLI 最低版本      --timeout 900  单次安装超时
--json                ok/output/error/hint 四键
```

退出码：0 全就绪（允许 WARN：可选依赖缺、CLI 已装但当前 shell 的 PATH 未刷新）、
1 仍有缺失、2 用法错误。

## 工作流

1. **体检**：跑默认命令，它核 CLI 是否可解析、版本是否 ≥ 基线；任何 FAIL 都让
   退出码变 1（"打印 FAIL 就一定非 0"，不会日志说失败、退出码说成功）。
2. **补装**：只有报 `codegraph CLI` FAIL 时才申请 `--install`；装完会重新探测，
   "装上了但解析不到"按 hint 重开终端，不重复安装。
3. **建索引**：`--status` 报 `no .codegraph/` 时跑 `--index`。本仓库实测 1 GiB 级、
   数分钟，**作为后台任务**跑，别卡在交互命令里。
4. **日常同步**：`--status` 报 `N pending change(s)` 才需 `--sync`；`index.state`
   不是 `complete` 或 `reindexRecommended` 为真时，用 `--index` 重建。
5. **给 agent 用**：优先直接调 CLI（`explore` / `query` / `callers` / `callees` /
   `impact` / `affected`）。接 MCP 先用 `codegraph install --print-config <target>`
   看片段再落地。
6. **收尾**：`.codegraph/` 自带 `.gitignore`（`*` + `!.gitignore`），只有该忽略文件
   入 git；**不要把索引体提交**。

## 退出码与机器出口

| 退出码 | 含义 | 处置 |
| --- | --- | --- |
| 0 | CLI 在、版本达标、无 FAIL 行（允许 WARN） | 可用 |
| 1 | CLI 缺失 / 版本过旧 / 存在 FAIL 行（如要求 `--status` 却无索引） | 按 FAIL 行修复 |
| 2 | 用法或环境错误（参数非法、`--path` 不是目录） | 修正调用 |

`--json` 输出固定四键：`ok`（布尔）、`output`（探测详情：`repo_root` / `project` /
`cli_path` / `installed_version` / `targets` / `index` / `failed` / `warnings`）、
`error`（失败原因）、`hint`（**可直接粘贴的下一步命令**）。

## 排障

| 现象 | 原因 | 处置 |
| --- | --- | --- |
| `codegraph: command not found` | 未装，或装完没重开终端 | 跑 `setup_env.py`；必要时重开终端 |
| `npm install` 报 `EPERM` / `EACCES` | npm 缓存或无权限目录不可写 | 把 npm 缓存指到可写目录（设 `npm_config_cache` 到工作区内的临时目录）后重试 |
| `npm install -g` 退出码 `3221225477`（0xC0000005） | Windows 上用**管道**抓 npm 输出会触发访问违例 | 重定向到**文件**再读回，别用 `capture_output=True`（`setup_env.py` 已如此） |
| `pip install` 卡在 `Installing build dependencies` | 走了源码构建（要 C 工具链） | 加 `--only-binary :all:` 走 wheel：实测源码 900 s 超时，wheel 216 s 成功 |
| 装完仍"找不到"，文件却存在 | 进程沿用启动时的 PATH，缺 npm prefix | 脚本会连 npm prefix 下的 shim 一起找并标 `CLI location`，不算失败；重开终端即上 PATH |
| `--status` 很久不返回 | 索引 ~1 GiB，实测 17–64 s，曾记录 >120 s | 属正常；**不要**把它放进自动门禁；超时上限 300 s |
| `no .codegraph/ in this project` | 本仓库从未建过索引 | `--index`（重，后台跑） |
| `index.state` 不是 `complete` | 上次建索引被中断 | `--index` 重建 |
| `the index is locked` | 有另一个 codegraph 进程在写 | 关掉它，或 `codegraph unlock` 后重试 |
| 装了 CLI 但 `dsh`/Trae 目标不存在 | 该版本 `install` 只支持 claude/cursor/codex/opencode/hermes/gemini/antigravity/kiro/copilot-* 共 11 个目标 | 用 `--targets` 核对；接不上的客户端直接调 CLI，不要臆造 target |

## Agent 契约（跨客户端通用）

- **缺参先问**：是否允许 `--install`（改全局环境）、是否允许 `--index`（写 1 GiB 级
  索引）必须先问；用户只说"看看环境"时一律按只读跑。
- **装环境只走一个入口**：用户说"帮我配环境"时跑 `setup_env.py`（先 `--dry-run`
  给用户看计划，再执行）；不要自己拼 `npm install` / `pip install` 命令，那条路径
  已经踩过管道崩溃与源码构建超时两个坑。
- **机器出口**：退出码 0/1/2 + `--json` 的 `ok`/`output`/`error`/`hint`，Agent 据此裁决，
  不靠读日志猜。
- **假信号**：`codegraph` 在 PATH ≠ 能跑（Windows 上是 `.CMD` shim，裸名调 subprocess 会
  `FileNotFoundError`，必须用 `shutil.which` 解析成绝对路径）；`status` 不报错 ≠ 索引新
  （看 `pendingChanges`）；查询有输出 ≠ 符号存在（不存在的符号只打印一行提示、退出码仍为 0）。
- **卡住上报**：给「已排除项 + 下一步命令 + 需用户提供的唯一信息」。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。

以当前 CLI 与索引状态输出为准；历史版本、规模和耗时不作为当前环境结论。

## 相关

- 机器可读上下文与按需索引：`docs/AI_CONTEXT.json`（由
  `.agents/tools/contextpack/gen_context.py` 生成，不手改）。
