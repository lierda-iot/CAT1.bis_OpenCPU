---
name: lsdk-at-check
display_name_zh: AT 验证
display_name_en: AT Check
description: Lierda OpenCPU SDK AT 命令验证：at_check.py spec 驱动验证（specs/ JSON）、verify.py 全量断言电池、smoke.py 只读快速检查、ATI/AT+CGMR/AT+TONEVOL 黄金样本与适用边界、spec 编写规范。当用户要求验证模组身份/版本/音量功能、跑 AT 回归、新增 AT 命令验证、或排查 AT 回显不符时使用。不包含抓取连续日志与自动测试编排。
description_en: "AT command verification for the Lierda OpenCPU SDK: spec-driven at_check.py (specs/ JSON), verify.py assertion battery, smoke.py read-only fast check, golden samples for ATI/AT+CGMR/AT+TONEVOL with their applicability limits, and spec authoring rules. Use for verifying module identity/version/volume functions, running AT regressions, or adding new AT command checks. Does not cover continuous log capture or autotest orchestration."
version: v1.4
license: Apache-2.0
compatibility: "Windows（Linux 可运行同一脚本，但需模组串口可达）；Python 3.10+ + pyserial；模组在线，AT 口按描述字符串识别（Lierda At Port）；固件已烧录且含待验功能对应开关（identity 类 spec 任何固件可跑）"
---

# LSDK AT 验证

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `references/AT_GOLDEN.md`
4. `tools/flashtools/flash_cli/at_check.py`（加 --help 看当次开关）

> 禁止先读：`docs/internal/**`。

## 三个入口

| 脚本 | 性质 | 用途 |
| --- | --- | --- |
| `tools/flashtools/flash_cli/at_check.py` | spec 驱动 | 按 JSON spec 执行任意 AT 序列并断言；新模块加 spec 不加脚本 |
| `tools/flashtools/flash_cli/verify.py` | 断言电池 | 全量 AT 回归，任一回显不符即非零退出 |
| `tools/flashtools/flash_cli/smoke.py` | 只读快检 | 不改变状态的快速启动检查；`vibe.py` 收尾时调用同一脚本 |

```bash
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/tone_smoke.json --port COMx
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/tone_full.json --port COMx
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/tone_full.json --list   # 只看 spec 不碰模组
python tools/flashtools/flash_cli/verify.py --port COMx        # 全量断言电池
python tools/flashtools/flash_cli/smoke.py --port COMx         # 只读快检
```

**没有 `make atcheck` / `make verify` / `make smoke`**：现行根 `Makefile` 无这些
目标（`No rule to make target`）。AT 验证一律走上面的 python 脚本，`--spec`
接受绝对/相对路径与裸文件名。

端口缺省自动识别 "Lierda At Port"；`at_check.py` 的 `--spec` 支持绝对/相对路径。

## 黄金样本（L_CT4IT02_1698W + NT26F9D0/F9D_A，闭环实测）

| 命令 | 期望回显 |
| --- | --- |
| `ATI` | `Lierda` / `NT26F9D0` / `Revision: V1.7.5.0` / `CustRevision: appV01` |
| `AT+CGMR` | `F9D_A_V0101-1.7.5.0_appV01` |
| `AT+TONEVOL?` | 仅 tone 专用包注册（返回当前音量，开机默认 `50`，2026-10-21 起） |

**TONEVOL 适用边界（重要）**：`AT+TONEVOL` 只在"仅开
`HWDEMO_AUDIO_ES8375_EN=y`"的包中注册；对 xiaozhi 等非 tone 构建返回 `ERROR`
是预期行为。断言/门禁设计时不要把 TONEVOL 当通用判据。八步矩阵
（`?`/`=?`/`=30`/`?`/`=101`/`?`/`=50`/`?`，越界返回 `ERROR` 且原值保持，
结束恢复默认 50；量程 `(0-100)` 未变）
见 [`references/AT_GOLDEN.md`](references/AT_GOLDEN.md)。

## spec 编写规范（at_check.py）

- spec 是 JSON，放在 `tools/flashtools/flash_cli/specs/`，schema 见
  `specs/at_check_schema.json` 与 `specs/README.md`。
- 步骤按序执行；每步可设命令、期望包含/排除的串、超时；`--list` 预检不碰模组。
- **新增功能验证 = 新增一个 spec**，不改脚本；新 spec 的断言必须能溯源到实测
  黄金样本（闭环文档章节或新的实测记录），不接受推演断言。
- 现有 spec：`tone_smoke.json`（冒烟）、`tone_full.json`（全量六步矩阵）。

## 失败排查

| 现象 | 原因 | 解决 |
| --- | --- | --- |
| 找不到端口 | 描述不含 Lierda / 驱动 / 充电线 | `list_ports.py --lierda-only` 确认；换线装驱动 |
| `ATI` 不含 `Lierda` | 口错了（抓到 QD 口/CP210x）或固件异常 | 换 AT 口；确认烧录成功 |
| `AT+CGMR` 与基线不符 | 烧的不是预期包 / app-only 装错底包 | 核对包与 `--expect-version` 契约，重烧 |
| `AT+TONEVOL?` 返回 ERROR | 当前包非 tone 构建 | 预期行为；换 tone 专用包再验 |
| 回显延迟/丢失 | 应用日志与 AT 回显交织 | 确认脚本带优雅期；适当加超时 |

## Agent 契约（跨客户端通用）

- **缺参先问**：未指定 spec → 用 `tools/flashtools/flash_cli/specs/identity.json`
  （任何固件都适用）；端口未识别到 → 用
  `python tools/flashtools/flash_cli/list_ports.py --lierda-only` 确认，不要猜 COM 号。
- **机器出口**：`at_check.py` 逐步骤输出 PASS/FAIL 并以退出码收敛；
  `--list` 可只看 spec 不碰模组（写 spec 时先跑它）。
- **假信号**：`AT+TONEVOL?` 返回 `ERROR` 只在 tone 专用包里才是失败，
  非 tone 构建下是**预期**；不要把 TONEVOL 当通用判据。
- **身份门禁的边界**：`ATI`/`AT+CGMR` 只能证明"模组在线且版本对"，
  **不能**证明"镜像里编进了你的功能"。
- **卡住上报**：给「已排除项 + 下一步命令 + 需用户提供的唯一信息」。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。

> 端口模型与日志出口：`config/default.ini` 的 `[AT]` 段；
> 硬件在环断言集：`examples/<工程>/tests/autotest/run_autotest.py --level full`。
