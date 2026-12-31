# LSDK Vibe Coding 用户使用说明（AI 编程工具接入指南）

> 适用：已获取 `L_CT4IT02_1698W-vibe` 分支（含完整 SDK + 氛围编程增量）的用户。
> 目标：让你手上的 AI 编程工具（Codex / Claude Code / Cursor / Copilot / Trae / Gemini 等）
> 能直接驱动 **编译 → 烧录 → 日志 → AT 验证 → 分层自测** 的硬件在环闭环。
> 前置阅读：仓库根 `AGENTS.md`（仓库级规则，AI 会自动读）。

---

## 1. 前置条件

**硬件**
- L_CT4IT02_1698W 板卡 + USB 线（AT 口与下载口共用 USB，通过**端口描述字符串**识别：
  `Lierda At Port` / `Lierda QDLoade Port`，**不要写死 COM 号**）。
- 完整 `.binpkg` 固件包（构建产物，位于 `gccout/`）。

**软件（仅 Windows）**
- Python **3.10+**，`pip install pyserial py7zr`。
- MSYS2 构建环境（随 SDK 提供的 `tools/msys64`）与 `make`。
- 烧录工具 `FlashToolCLI`（随 SDK 提供，位于 `tools/flashtools/FlashToolCLI_V*`；
  **专有组件，不随本增量分发**）。

---

## 2. 三步接入：让 AI 读懂这个仓库

### 步骤 1：确认 AI 已读到规则文件
仓库根的 `AGENTS.md` 是**唯一规则真源**。绝大多数客户端会自动读取它；
`CLAUDE.md` 与 `GEMINI.md` 只是 `@AGENTS.md` 指针，无需关心。
若你的客户端不读，请在对话开头手动 `@AGENTS.md` 或粘贴其内容。

### 步骤 2：让 AI 发现技能包
技能**真源**在 `.agents/skills/`（随 git 版本化，共 10 个 `lsdk-*` 技能）。
多数客户端（Codex / Cursor / Trae / Gemini CLI / Cline / Roo / Copilot / DSH）会直接扫描它，
**无需额外操作**；只有 Claude Code 不读 `.agents/`，需要生成投影：

```bash
python .agents/tools/contextpack/sync_skill_roots.py --check    # 门禁：检查投影是否缺失/漂移
python .agents/tools/contextpack/sync_skill_roots.py --apply    # 生成 .claude/skills（Claude Code 用）
```

`.claude/skills/` 是生成物，由 `.git/info/exclude` 忽略、**不进 git**；
换机/重新克隆后重跑 `--apply` 即可。真源 `.agents/skills/` 请始终通过 git 获取，不要手改投影。

### 步骤 3：生成机读硬件上下文
```bash
python .agents/tools/contextpack/gen_context.py --board L_CT4IT02_1698W
python .agents/tools/contextpack/gen_context.py --check          # 校验上下文未漂移
```
产出 `docs/AI_CONTEXT.json`。**任何硬件/配置变更后都要重新生成**，否则 AI 会凭记忆编造硬件事实。

---

## 3. Vibe Coding 闭环工作流

| 阶段 | 命令 | 对应技能 |
| --- | --- | --- |
| ① 定位仓库结构 | 直接问 AI | `lsdk-repo-map` |
| ② 环境自检 | 直接问 AI | `lsdk-env-setup` |
| ③ 编译 | `.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo`（默认 V02，Linux 改用 `make`；V01 显式加 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0` 并换 `NT26F9D0`/`F9D_A`） | `lsdk-build` |
| ③b 带屏 UI 先看效果 | `python examples/L_CT4IT02_1698W/sim/tools/run.py`（首次自动备 SDL2，不需要板；`--screen <屏>` / `--demo <页>`） | `lsdk-dev-loop` |
| ④ 烧录 | `python tools/flashtools/flash_cli/flash.py <pkg>.binpkg --verify --post-check` | `lsdk-flash` |
| ⑤ 抓串口日志 | `capture_log.py`（`tools/flashtools/flash_cli/`） | `lsdk-serial-log` |
| ⑥ AT 能力验证 | `at_check.py --spec <spec>`（同上目录） | `lsdk-at-check` |
| ⑦ 一键闭环 | `python tools/flashtools/flash_cli/vibe.py [--spec specs/tone_full.json]` | `lsdk-dev-loop` |
| ⑧ 分层自测 | `python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level smoke` | `lsdk-autotest` |
| ⑨ 新功能开发 | 直接描述需求 | `lsdk-new-feature` |

> ⚠️ **带屏的改动先在 PC 模拟器看**：不需要板子。`sim/tools/run.py` 一条命令开窗（仓库自带 SDL2 压缩包，
> 首次运行自动解，不联网）；`check_all.py --only sim` 全绿再烧录——模拟器绿只算 Host，不等于设备过。
> 详见 `examples/L_CT4IT02_1698W/sim/docs/usage.md`。

> ⚠️ **路径注意**：烧录与闭环工具实际位于 `tools/flashtools/flash_cli/`（`flash.py`、`vibe.py`、
> `capture_log.py`、`at_check.py`、`list_ports.py`、`verify.py`）。固件烧录统一用
> `flash.py`，完整 boot/AT 闭环用 `vibe.py --json`。
> 不要写成 `tools/flashtools/flash.py`——该路径不存在。

> ⚠️ **新机首编**：仓库放短路径（长路径会让 gcc 依赖文件路径畸形）；工具链与
> FlashToolCLI 是懒解压，缺 `.exe` 时按 `lsdk-env-setup` 手动 7z 解压；AT 口新批次
> 枚举为 `3505:0000` 时烧录加 `--no-vidpid`；`L_CT4IT02_1698W` 先确认 V01/V02。

### 一键闭环 `vibe.py`（推荐给 AI 使用）
```
python tools/flashtools/flash_cli/vibe.py [pkg.binpkg] [选项]
```
| 选项 | 说明 |
| --- | --- |
| `pkg.binpkg` | 可省略，自动取 `gccout/` 下最新的 `.binpkg` |
| `--spec PATH` | 步骤 4 的 AT 规格（默认 `specs/tone_full.json`） |
| `--no-spec` | 跳过 AT，仅做身份闭环 |
| `--strict-spec` | 把"规格不适用于本固件"判为 FAIL |
| `--no-flash` | 跳过烧录，只复验模组现有固件 |
| `--seconds N` | boot 抓取窗口（默认 25） |
| `--at-port X` | 覆盖自动识别的 `Lierda At Port` |
| `--out DIR` | 证据目录（默认 `out/vibe-<时间戳>`） |
| `--json` | 额外打印裁决 JSON |

**退出码**：`0` PASS ｜ `1` FAIL（固件/功能问题，类别见 `verdict.json`）｜ `2` ENV（前置条件问题）。
AI 只需读 `RESULT` 行或 `--json` 输出即可决策，无需理解内部实现。

### 分层自测 `run_autotest.py`
| 选项 | 说明 |
| --- | --- |
| `--level {static,host,artifact,smoke,full}` | 测试层级（默认 `smoke`；L0 静态→L1 宿主→L2 产物→L3 硬件在环） |
| `--report DIR` | 报告目录 |
| `--with-burn` | L3 一并跑烧录用例（**永不带 `--erase`**） |
| `--ack-burn` | L3 烧录的显式授权（不授权则记为 warn） |
| `--sanitize` | L1 宿主编译器加 ASan/UBSan |
| `--scrub` | 报告中擦除 COM 号/绝对路径/主机名 |
| `--port` / `--pkg` | L3 的 AT 端口 / 固件包覆盖 |

---

## 3.5 同时做两个应用？（一条命令开一个工作树）

一次只做一件事时，**不用管下面这些**——就在当前目录改。只有"板子正在验 A，我又想改 B"
或者"全量构建 8 分钟太慢、别挡着我改代码"时，才需要另一个目录：

```text
python .agents/tools/product/workspace.py new 番茄钟     # 建分支 + 建工作树 + 接工具链
python .agents/tools/product/workspace.py list           # 我在哪、各占多少盘、工具链在不在
python .agents/tools/product/workspace.py switch <分支>  # 切分支并强制全量重编
python .agents/tools/product/workspace.py sync           # 基线更新了？把本分支的提交接上去
python .agents/tools/product/workspace.py done 番茄钟    # 收工：删目录，保留分支
```

三条规矩（都是踩过的坑）：

1. **不用记 git**：这四条命令替你做完，分支名自动是 `feature/<名字>`；
2. **切分支一定重编**：`switch` 自动走全量（约 8 分钟），因为改过编译开关时增量
   会 **0 个 CC 却"成功"**，装上去还是旧固件；
3. **别手工删目录**：收工用 `done`，它先摘工具链联接再删；`Remove-Item -Recurse`
   会顺着联接把主检出的编译器删空（真发生过，恢复要 57.5 秒重新解压）。

---

## 4. 各 AI 客户端怎么接

| 客户端 | 规则文件 | 技能发现根 | 需要 `--apply` |
| --- | --- | --- | --- |
| Codex / Cursor / Trae / Gemini CLI / Cline / Roo / Copilot / DSH | `AGENTS.md` | `.agents/skills/` | 否（真源直读） |
| Claude Code | `CLAUDE.md`（→`AGENTS.md`） | `.claude/skills/` | **是** |

> 注意：**Claude Code 不读 `.agents/`**，必须对它单独跑一次 `--apply`。
> 若新建了 `CLAUDE.md` 且内容是完整规则副本，会导致 Claude 忽略 `AGENTS.md`——
> 本仓库的 `CLAUDE.md` 仅是指针，安全，请勿改写。

---

## 5. 提示词模板（可直接复制）

- **编译**：`按 lsdk-build 技能编译 L_CT4IT02_1698W（demo 模式），只看 make 退出码和产物，不要用缓存判定成功。`
- **烧录验证**：`用 tools/flashtools/flash_cli/flash.py 烧录 <pkg>，带 --verify --post-check --expect-version <版本>，确认镜像归属正确后再报成功。`
- **一键闭环**：`跑 tools/flashtools/flash_cli/vibe.py --json，读 RESULT 行；失败时给出类别和证据路径，不要凭日志片段猜。`
- **抓日志**：`用 capture_log.py 抓 boot 日志，注意 USB 重枚举期最早两行必丢，不要据此判定启动失败。`
- **加新功能**：`按 lsdk-new-feature 的七步黄金路径做，先给门禁基线再改代码，每步给我可复现命令。`
- **自测**：`跑 run_autotest.py --level smoke --scrub，报告里区分 PASS/FAIL/SKIP，SKIP 不能记成 PASS。`

---

## 6. 排障速查

| 现象 | 处理 |
| --- | --- |
| 找不到 AT 口 | 端口按**描述字符串**识别（`Lierda At Port`），不写死 COM；用 `list_ports.py` 枚举 |
| `vibe.py --help` 报 unknown option | 该脚本用自定义解析，不支持 `--help`，用法见文件头 docstring |
| 烧录"成功"但功能不对 | 检查**镜像归属**（烧的是不是你刚编的那个包），用 `--expect-version` 卡住 |
| 退出码 0 但没真跑 | 警惕静默 SKIP；自测报告必须区分 SKIP 与 PASS |
| `make` 显示 `CC count:0` 却 exit 0 | 假成功（改头文件未触发重编）；以退出码+产物时间戳为准 |
| 需要整片擦除 | `--erase` / 整分区写入属**破坏性操作**，AI 必须先告知风险并取得你的授权 |
| 设备身份存疑 | 以**当次 live AT 输出**为准，缓存/截图/历史日志不算证据 |
| 屏上只有**局部**竖直彩条、条内文字被挤歪，其余正常 | 该次刷新块的起始列是奇数（4 线 QSPI 源未对齐）。让重绘从第 0 列开始，并用 `ui_scrshot_watch_block()` + `check_shot_golden.py` 的 `odd=` 判据钉住；[能力卡](product/capabilities/lcd-flush-alignment.md) |
| 抓帧 `GOLDEN PASS` 但你觉得屏上不对 | 抓帧证明的是"合成正确"，不是"显示正确"：它自己会整屏重绘。要判"屏对不对"，得靠能读屏的判据（如 `odd=`）或你的一句现场描述 |

---

## 7. 纪律红线（AI 与你都要遵守）

1. 破坏性操作（`--erase` 全擦、删除文件、`git reset --hard`、NVRAM 整分区写入）
   执行前必须告知风险并取得授权。
2. 设备状态以**当次实测**为准，不用缓存/记忆冒充证据。
3. 文档与脚本中一律 `COMx` 占位、无绝对路径。
4. 交付前跑四关：`.agents/tools/validate_toolkit.py`、
   `.agents/tools/contextpack/sync_skill_roots.py --check`、`.agents/tools/check_links.py`、
   `.agents/tools/contextpack/gen_context.py --check`。
