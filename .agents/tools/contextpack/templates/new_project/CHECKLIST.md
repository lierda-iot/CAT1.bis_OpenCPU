# 新硬件平台接入清单（CHECKLIST）

> 一个命令 + 一套模板 + 一份清单，把新硬件的接入变成填空。本仓库工具链闭源
> 且仅 Windows，无法内置交互式脚手架命令，因此把"生成物"固化为模板 + 把
> "流程"固化为本清单，效果等价且随 git 分发。

适用场景：新模组 / 新工程目录接入本 SDK（`examples/<PROJECT>/`），
使 AI 编码 agent 通过上下文包（`AI_CONTEXT.json`）自动获得新平台的准确事实。

术语对齐（platform/board 两级抽象，注册表 schema `lsdk-platform-registry/2`）：

| 本仓库 | 对应概念 | 注册表位置 | 事实源 |
|--------|----------|-----------|--------|
| 芯片系列（如 EC718） | platform | `platforms.<名字>` | `rules/Makefile.modem`（modem↔pkg 映射）、`config/default.ini`（端口模型）、`.agents/tools/contextpack/platforms/<名字>.md`（平台级约束） |
| `examples/<PROJECT>/` | board | `boards.<名字>` | 板自己的 AGENTS.md / config / Makefile / iodriver.ini |

**两级的意义**：换板不换系列时，platform 块（系列共享）原样复用，
只有 board 块变；agent 读包即知"哪些规则换板不变、哪些随板变"。
board 的 (modem, modem_pkg) 声明会与平台能力表**交叉校验**，
对不上进包 `board.identity.compatibility` 并打 WARNING。

## 接入步骤

### 0. 确认芯片系列已注册（platform 层）

`python .agents/tools/contextpack/gen_context.py --list` 看 `platforms` 段：

- 系列已注册（如 EC718）→ 跳到步骤 1，只需接 board；
- **全新芯片系列** → 先注册 platform（少见，需 SDK 侧已支持该系列工具链）：
  1. 建 `.agents/tools/contextpack/platforms/<系列名>.md`（照 `EC718.md` 的体裁：
     适用范围、SDK 级约束、工程纪律、溯源）；
  2. 确认该系列的 `modem_registry`（modem↔pkg 映射 makefile）与
     `port_model`（端口模型 ini）路径；
  3. 在 `platforms.json` 的 `platforms` 下加条目。

### 1. 建工程目录并套模板

```
examples/<PROJECT>/
├── AGENTS.md        ← 从 templates/new_project/AGENTS.md.template 复制
├── config           ← 从 templates/new_project/config.template 复制
├── iodriver.ini     ← 从 templates/new_project/iodriver.ini.template 复制
├── demo/            ← 按需创建（BUILD_MODE=demo 的载体）
└── app/             ← 按需创建（BUILD_MODE=app 的载体，至少一个 APP_*_EN=y）
```

工程命名建议沿用既有风格（`L_<客户>_<板型>`），目录名即 `PROJECT=` 的值。

### 2. 填写 AGENTS.md 的机读锚点（最关键一步）

`AGENTS.md` 第 1 节必须包含且**格式不得改动**下面这行（上下文包生成器
`scan_board_identity` 的正则锚点，缺了或改格式生成器 exit 2）：

```markdown
当前模组 `<MODEM>` + `MODEMPKG=<MODEM_PKG>`，`BUILD_MODE` 二选一：
```

把 `<MODEM>`（如 `NT26F9D0`）和 `<MODEM_PKG>`（如 `F9D_A`）换成真实值。
**这两个值必须与平台能力表对得上**：`<MODEM_PKG>` 要在
`rules/Makefile.modem` 的 `MODEMPKG_LIST` 里，且 `<MODEM>` 要在该包的
`<MODEM_PKG>_SUPPORT_MODEMS` 列表里——对不上生成器会打
`compatibility WARNING`（仍生成，但 agent 会看到 `supported: false`，
等于向 AI 宣告"这块板的声明没有平台依据"）。其余章节照实补充该板的约束。

### 3. 填写 config 编译开关

- `HWDEMO_*_EN`：demo 模式硬件模块开关，**只把硬件已接线并验证过的置 `y`**；
- `APP_*_EN`：app 模式功能开关，至少一个 `y`（Makefile `$(error)` 兜底）；
- 保持 `?=` 赋值风格（允许命令行覆盖），与既有工程一致。

### 4. 填写 iodriver.ini 引脚表

按 `pin,pinmux` 二元组填写实际接线；机读生成器会把 `*_pin_(tx|rx|scl|sda)`
键解析为结构化 pin/pinmux，其余键原样保留。

### 5. 编译验证（门禁一）

```bash
make all PROJECT=<PROJECT> MODEM=<MODEM> MODEMPKG=<MODEM_PKG> BUILD_MODE=demo
make all PROJECT=<PROJECT> MODEM=<MODEM> MODEMPKG=<MODEM_PKG> BUILD_MODE=app APP_BAJI_EN=y
```

两种模式都必须通过。

### 6. 登记平台注册表（两级）

编辑 `.agents/tools/contextpack/platforms.json`，在 `boards` 下新增一条：

```json
"<PROJECT>": {
  "platform": "EC718",
  "example_dir": "examples/<PROJECT>",
  "context_pack": "docs/AI_CONTEXT.<PROJECT>.json",
  "status": "active",
  "note": "一句话说明模组/底包"
}
```

`platform` 必须是 `platforms` 里已注册的系列名。默认板保持
`docs/AI_CONTEXT.json` 不动（agent 约定先读它）；新板用带后缀的独立文件，
避免多板互相覆盖。

### 7. 生成上下文包并查漂移

```bash
python .agents/tools/contextpack/gen_context.py --board <PROJECT>
python .agents/tools/contextpack/gen_context.py --check --board <PROJECT>
python .agents/tools/contextpack/gen_context.py --check --all     # 所有板一起查
```

退出码 0 = 无漂移；1 = 有漂移（重跑无 --check 的命令）；2 = 环境/源错误。
若输出带 `compatibility WARNING`：回步骤 2 核对 modem/pkg，或确认该组合
确实不在平台表内（新底包需先更新 `rules/Makefile.modem`——那是平台事实，
改它等于改平台能力，需评审）。

### 8. 硬件黄金样本（门禁二）

若新板的 AT 黄金样本与 `tools/flashtools/flash_cli/specs/identity.json` 不同，
复制一份改为 `<PROJECT>` 的期望值，并在注册表该板条目加
`"identity_spec": "tools/flashtools/flash_cli/specs/<your>.json"`；相同则省略（走默认）。

跑通一键闭环：

```bash
python tools/flashtools/flash_cli/vibe.py <pkg.binpkg> --spec tools/flashtools/flash_cli/specs/identity.json
```

### 9. L0 契约用例（门禁三）

新板涉及的新 AT 命令 / 编译开关 / 端口模型项，必须在
`examples/<PROJECT>/tests/autotest/` 补 L0 契约用例（契约即事实，
与上下文包同源）。

### 10. 交付前自查

- `git status`：除本次新增外无意外 `M`（既有工程文件不改，新工作一律新文件）；
- 上下文包 `--check --all` 全绿；
- 文档零绝对路径、零固定 COM 号（端口按描述字符串识别，文档用 `COMx`）。

## 常见问题

- **生成器报 `module tokens not found`**：AGENTS.md 第 2 步的锚点行缺失或格式被改；
- **生成器报 `missing source file`**：注册表 `example_dir` 下的 config / Makefile /
  iodriver.ini / AGENTS.md 有缺，或平台条目指向的 modem_registry / port_model /
  `platforms/<系列>.md` 有缺，回步骤 0/1 补；
- **`compatibility WARNING`**：板的 (modem, modem_pkg) 与 `rules/Makefile.modem`
  对不上。若是笔误回步骤 2；若是新底包，先更新平台 makefile（平台级变更，
  影响所有板，需评审），再重新生成；
- **生成器报 `registry schema mismatch`**：注册表还是 v1 扁平结构，按本文
  "两级"示例改写为 `platforms` + `boards` 两段；
- **工程下线**：把注册表 `status` 改 `archived` 即可，`--all` 不再检查它，
  上下文包文件保留作历史证据。
