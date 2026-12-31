# LSDK 技能包 · 跨 Agent 通用契约

> 本文件是 `.agents/skills/` 下全部 `lsdk-*` 技能共同遵守的**一份契约**，
> 面向所有 AI 编码客户端（Codex / Claude Code / Cursor / Copilot / Gemini CLI /
> Trae / Windsurf / Cline / Roo / DeepSeek Harness …）。
> 技能正文与 `SKILL_TEMPLATE.md` 只写"本技能专用"的内容，通用约定一律引用本文件。
>
> 事实口径：客户端发现路径以仓库根 `AGENTS.md` 与 `.agents/skills/README.md` 的
> 实测/文档来源标注为准；**未实测**项显式标注，不推演。

---

> **§1–§3 已移至 [`AGENT_CONTRACT_AUTHORING.md`](AGENT_CONTRACT_AUTHORING.md)**：
> 客户端可行交集、各客户端发现根、分发与投影命令。这三节只有"改技能/加技能"时才用得上，
> 跑任务的任务里没有一条能用上，所以不再计入每个任务的必读量。
> 本节编号保持不变（§4 起），技能与模板里"§5"之类的引用继续有效。

## 4. 缺参必问（vibe coding 第一条纪律）

先复用会话已确认的参数、从权威配置推导；只有下表这些**无法推导或有歧义**时才问，不套示例默认值，也不重复索要已给过的信息：

| 参数 | 取值的权威来源 | 典型问法 |
| --- | --- | --- |
| board / `PROJECT` | `examples/` 目录名；当前主力 `L_CT4IT02_1698W` | "编哪个工程？" |
| `MODEM` | 模组**丝印** | "模组丝印是什么？" |
| `MODEMPKG` | `rules/Makefile.modem`（丝印↔底包表） | 由丝印推导，不确定就问 |
| 端口 | 按描述字符串识别（`Lierda At Port` / `Lierda QDLoade Port`），**不写死 COM 号** | 自动探测失败才问 |
| 目标产物 | `gccout/<工程>/` 下 `.binpkg`（整包）/ `.bin`（仅应用） | "烧整包还是仅应用？" |

问的时候**选项要带可校验的约束**（如"`NT26F9D0` → `F9D_A`"），不要裸枚举型号。

## 4.5 平台判定

两平台都能编、入口不同（Windows `build.bat` / Linux `make`，烧录仅 Windows）——完整表与
"裸 shell 没 `make` 属正常"见根 `AGENTS.md`「环境事实」与 `board.build.entry`。
`rules/Makefile` 的 `PATH ?=` 不救场：不覆盖 environment 来源、无 `export`，Windows 必须经 `build.bat`。

## 5. 假信号反例（"看着成功其实没验"）

| 反例 | 为什么是假的 | 该看什么 |
| --- | --- | --- |
| `make`/`gcc` not found 就断言"这里出不了固件" | 裸 shell 没工具链是常态 | 先跑 `build.bat`；退出码 0 即入口可用 |
| `No rule to make target 'atcheck'` | 该目标不在当前 Makefile（旧文档残留） | 走 `flash_cli/*.py` 或 `build.bat -C <子目录> <目标>` |
| 改了头文件/配置但对象未重编 | exit 0 不证明改动生效；`CC=0` 可能正常，也可能是开关变了没全量 | 核对产物；开关类改动走 `all` |
| 烧录 exit 0 + `ATI`/`AT+CGMR` 全对 | 身份串对 `BUILD_MODE` 与"链了哪些 demo"零分辨力 | boot 日志的 demo 前缀与 `mode=` 行 |
| L2 判"没有 Build end 标记" / 中文变 `锛?` | PowerShell 写出的日志是 UTF-16LE，或它重写了 UTF-8 源文件 | 日志用 `cmd /c "... > log 2>&1"`；文件用 Python 按 UTF-8 字节读写 |
| `$LASTEXITCODE` 为 -1 但产物正常 | 管道被 `Select-Object -First N` 掐断 | 整段落盘再 `Select-String`，判定不用 `-First` |
| `HWDEMO_XXX_EN=1` 没报错也没生效 | 仅 LCD_LOGO / BOOT_GIF 归一化 `1/0`，其余只认 `y` | 非这两个一律写 `=y`；dry-run 数 `.o` 数 |

## 5.5 交付固定报四行（"编译成功"不等于"设备验证成功"）

```text
Build: PASS / FAIL / NOT RUN
Host tests: PASS / FAIL / NOT RUN
Device tests: PASS / FAIL / NOT RUN
Unverified: 仍需板卡/仪器/用户确认的事项（都验了就写「无」）
```

- 前三行只认这三个值；同时写进状态卡「四行体检」，`statuscard.py` 校验（缺行/值非法 → FAIL，
  整节缺失 → WARN 以兼容旧卡）。**固件一编完就问要不要刷**，不等收口；没检测到设备时
  提示先上电、用能传数据的 USB 线。

## 6. 卡住时的上报格式（不说"无法解决"）

被阻塞时必须同时给出三件事，缺一不可：

1. **已排除项 N 条**（逐条写"排除了什么 + 依据命令"）；
2. **下一步可执行命令**（能直接粘贴跑的）；
3. **需要用户提供的唯一信息**（只问一项，不要一次抛五个问题）。

## 7. 机器可读出口（Agent 靠它裁决，不靠读日志猜）

| 出口 | 语义 |
| --- | --- |
| 进程退出码 | 各脚本的退出码表在它自己的 `SKILL.md`「退出码」段 |
| `verdict.json` | `vibe.py`：`PASS`/`FAIL` + 失败分类 |
| `report.json` | `run_autotest.py`：每用例 `failure_class` |
| 脚本 `--json` | 统一键 `ok`/`output`/`error`/`hint`（`hint` 是可粘贴的修复命令） |

**活证据原则**：历史日志、端口枚举、缓存、截图都不是设备状态证据——
设备身份与健康以**当次** live AT 输出为准。

## 8. 交付前三关

`python .agents/tools/gates/check_all.py` 已包含这三关与其余硬门（见根 `AGENTS.md` 红线 6）；
要单独跑：`validate_toolkit.py` / `check_links.py` / `sync_skill_roots.py --check` /
`gen_context.py --check`。

## 9. 实测档案

带日期的跨技能实测、机器版本、耗时与历史门禁记录保存在内部维护档案；
它们不是运行时内容，也不是当前设备状态的证据。

## 10. 有效过程日志与等待反馈

适用于编译、下载、日志抓取等长任务；短任务不加仪式性输出。

- 开工一句话讲目标与阶段，沿用已确认的参数与授权；持续等待每 30–60 秒报
  `阶段｜已用时｜最近变化｜下一步`。没变化就说"暂无新输出，进程仍在跑"——**不虚构进度**。
- 完整输出落盘，只给摘要：首个有效原因、文件行号、失败阶段、日志位置；不因降噪把失败
  说成成功；CC/AR 文件名与串口轮询不逐行转述。
- 返回 session ID = 仍在执行：继续轮询同一会话，别因暂无输出或用户说"继续"就重启；
  恢复会话先核对原任务是否还在跑。
- 完成后给结果、校验与证据入口；画面装好立刻请用户看屏，未确认就标"画面待确认"。

## 11. 运行时事实

平台入口、日志编码与开关边界以对应工具和当前命令输出为准；历史机器记录不进技能上下文。
