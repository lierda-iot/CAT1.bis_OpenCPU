---
name: lsdk-flash
display_name_zh: 固件烧录
display_name_en: Firmware Flash
description: Lierda OpenCPU SDK 烧录由 flash.py 单一入口执行，vibe.py --json 提供硬件闭环裁决；包含 make burn/download.py 旧 USB/UART 路径边界、端口模型（At/QDLoade/CP210x，VID/PID）、显式 QDL 恢复、校验、--erase 语义、退出码与排障。当用户要求烧录、刷机、下载固件、更新应用、一键验证或排查烧录失败时使用。不包含编译和自动测试。
description_en: "Firmware flashing uses the single flash.py entry; vibe.py --json provides the hardware-loop verdict. Covers the legacy make burn/download.py USB/UART boundary, port model, explicit QDL recovery, verification, erase semantics, exit codes, and troubleshooting. Windows-only because the vendor CLI is an .exe. Does not cover building or automated testing."
version: v1.8
license: Apache-2.0
compatibility: "Windows（仅 Windows 可烧录）；Python 3.10+ + pyserial/py7zr；完整 .binpkg（勿手动拆分），下载模式可经 AT 口 AT+ECRST=delay,599 进入；端口按描述字符串识别（Lierda At Port / Lierda QDLoad 前缀，QDLoade 与 QDLoader 拼写都认），不写死 COM 号；AT 口 VID/PID 随批次变（3505:0003 或 3505:0000）"
---

# LSDK 固件烧录

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `references/FLASH_TOOLS.md`
4. `tools/flashtools/flash_cli/flash.py`（加 --help 看当次开关）

> 禁止先读：`docs/internal/**`。

## 工具选择（先看这个）

| 工具 | 地位 | 何时用 |
| --- | --- | --- |
| `tools/flashtools/flash_cli/flash.py` | **唯一烧录入口** | 单步烧录、显式 QDL 恢复、probe 重试、校验、post-check、版本契约和细分退出码 |
| `tools/flashtools/download.py` | 旧 USB/UART 路径 | `make burn` 仍调用它；新 Agent 工作流使用 flash.py 或 vibe.py |

入口边界与 ini 模式细节见 [`references/FLASH_TOOLS.md`](references/FLASH_TOOLS.md)。

## 入口纪律（设备安装/更新任务）

- **烧录词映射**：用户说"烧录 / 刷机 / 下载固件 / 更新应用 / 固化到设备"时，
  一律按设备安装/更新任务处理，走 `flash.py`（单步）或 `vibe.py`（闭环）。
- **编译输出或旧文档提示的 `make burn` / `download.py` 不改变此工作流**；
  不直接调用 ROM 层下载命令，不猜测烧录偏移，不绕过兼容性检查。
- 完整 `.binpkg` 是唯一受支持的烧录输入；勿手动拆分让工具"猜"镜像。
- 活证据原则：烧录成功与否以**当次**退出码 + post-check + AT 身份输出为准，
  历史日志、端口枚举、截图不构成证据。
- 破坏性操作须授权：`--erase` 全擦会清空整分区，执行前明确告知用户并取得
  确认（原则：绝不为了"恢复连通"而擦除）。

## 一键闭环（vibe coding 入口）

`vibe.py` 把「烧录 → 重启抓日志 → AT 校验」编排成一条命令 + 机器裁决：

```bash
python tools/flashtools/flash_cli/vibe.py                       # 自动选最新产物 + 默认 spec
python tools/flashtools/flash_cli/vibe.py <pkg> --spec .../specs/identity.json
python tools/flashtools/flash_cli/vibe.py --no-flash --json     # 只复验，机器可读
```

- 退出码 0=PASS / 1=FAIL（分类见 `verdict.json`）/ 2=环境或前提问题；失败分类
  `flash_*` / `boot_panic` / `feature_at` / `spec_not_applicable`（spec 与固件不匹配默认警告，
  `--strict-spec` 升 FAIL）；证据落 `out/vibe-<时间戳>/`（flash/boot/spec/verdict）。
- **boot 扫描只认 8 个崩溃短语**：`assert failed` / `reboot reason` /
  `fault handler` / `exception handler` / `stack overflow` / `watchdog reset` /
  `hardfault` / `core dumped`；**裸串 `panic` 不算崩溃**——
  `[boot-late] powerup reason=2 ret=0 (wdg=5 panic=7)` 是每个链接 LVGL 的固件
  健康启动都打印的启动原因行，其中的 `panic=7` 是枚举值。扫描前该行被正则剔除
  （2026-10-31 修：此前用 `demo/app` 固件跑闭环会 100% 误报 `boot_panic`）。

## 快速开始

```bash
# 统一入口（推荐）：全量烧录 + 校验 + 烧录后检查
python tools/flashtools/flash_cli/flash.py gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F8D0_01.binpkg --verify --post-check

# 先看计划不动作
python tools/flashtools/flash_cli/flash.py <pkg.binpkg> --dry-run

# 仅烧应用（底包未变时）
python tools/flashtools/flash_cli/flash.py <pkg.binpkg> --type app --expect-version F8D_A_V0101

# 模组已停在下载模式且只有 QDL 口时，显式指定端口恢复
python tools/flashtools/flash_cli/flash.py <pkg.binpkg> --port COMx --resume-qdl --retry 0

# make burn 是唯一存在的 make 烧录目标
#   Windows: .\build.bat burn pkg=<file.binpkg> type=full mode=usb [port=COMx]
#   Linux:   不支持烧录（vendor FlashToolCLI 只有 .exe）
```

## 端口、参数、校验与排障（按需读）

端口模型（按描述识别、VID/PID 批次差异、下载模式）、`flash.py` 参数全表、`--verify`
三层校验、`--post-check` 顺序、退出码 0/2/3/4/5/6/7 与 10 条排障表——全部原样搬到
[`references/FLASH_OPERATIONS.md`](references/FLASH_OPERATIONS.md)。
工具对比与 ini 模式见 [`references/FLASH_TOOLS.md`](references/FLASH_TOOLS.md)；
机器出口见下方 Agent 契约。

## Agent 契约（跨客户端通用）

- **缺参先问**：`.binpkg` 未给先问（`pkgpath.py` 可选默认包）；端口不猜，先
  `list_ports.py --lierda-only`。
- **机器出口**：退出码 0/2/3/4/5/6/7（见上表）；证据落 `out/vibe-<时间戳>/`。
- **假信号**：烧录 exit 0 + `ATI`/`AT+CGMR` 一致 **≠** 设备跑的是你的镜像。
- **破坏性操作须授权**（`--erase`、整分区写入）；其余通用约定见 `AGENT_CONTRACT.md`。

> SOP、参数全表与下载模式：`tools/flashtools/FLASH_USAGE.md`；
> AT 身份门禁的 spec 格式：`tools/flashtools/flash_cli/specs/README.md`。

## 三专家阶段

固件 build 记录用 `record --phase build --build-kind product --build-id <bundle-run-id> --artifact-bundle <bundle>`，
由 expert_flow 重新认证当前 artifact bundle。烧录后的真机检查用 `record-check ... --evidence ...` 与
`record --phase device --vibe-receipt <out/vibe-.../verdict.json>` 绑定当前包 SHA256 和稳定 USB 身份；
只有成功且 coverage complete 的 strict `vibe.py` 收据可支持 device PASS。破坏性授权规则不变。没有 live 证据时保持 NOT RUN，不拿旧日志/模拟帧充当 Device tests。
