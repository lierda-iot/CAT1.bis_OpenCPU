---
name: lsdk-ui-bench
display_name_zh: 真机 UI 台架
display_name_en: Device UI Bench
description: Lierda OpenCPU SDK 真机 UI 台架的统一入口：通过 ui_bench.py 完成健康检查、模拟点击/长按/滑动和经过校验的截图，按显式指定 lvgl 或 ui-core 输入路径，并核验设备日志和像素证据。当用户要求真机点击、长按、滑动、模拟触摸、截图/截屏、前后帧比较或 UI 台架验收时使用。不包含 PC 模拟器、编译、烧录、普通 AT 回归或产品功能实现。
description_en: "Unified device UI bench for the Lierda OpenCPU SDK: use ui_bench.py for health checks, synthetic tap/hold/swipe and verified screenshots on the explicit lvgl or ui-core input path, with device-log and pixel evidence. Use for real-board touch, screenshot or UI bench verification. Does not cover the PC simulator, build, flashing, ordinary AT regression or product implementation."
version: v1.3
license: Apache-2.0
compatibility: "Windows or Linux host with Python 3.10+ and pyserial; a bench firmware on a connected L_CT4IT02_1698W board; LVGL_SCRSHOT_EN=y for screenshot/LVGL input, and HWDEMO_ATCMD_UI_EN=y for the demo ui-core input path. COMx is discovered by description; a confirmed target board is required."
---

# LSDK 真机 UI 台架

## 工具选择（先看这里）

统一入口是本仓库的：

```bash
python examples/L_CT4IT02_1698W/tools/ui_bench.py
```

只通过这一个入口做真机 UI 动作，不再手拼 `capture_log.py --at ...` 和 `shot.py` 的整条链路。

| 需求 | 命令 |
| --- | --- |
| 确认 AT 口和设备在线 | `ui_bench.py health` |
| app/产品页点击、长按 | `ui_bench.py tap <x> <y> --stack lvgl` |
| app/产品页滑动 | `ui_bench.py swipe <x1> <y1> <x2> <y2> --stack lvgl` |
| demo ui-core 页面点击 | `ui_bench.py tap <x> <y> --stack ui-core` |
| demo ui-core 页面滑动 | `ui_bench.py swipe <x1> <y1> <x2> <y2> --stack ui-core` |
| 抓一帧并校验 | `ui_bench.py shot --out <png>` |
| 多步操作与证据归档 | `ui_bench.py run --file <scenario.json>` |

`--stack` 必须显式传。app/产品页统一走 LVGL indev（`AT+TOUCH`、`AT+SWIPE`）；`ui-core` 只用于确认为 demo 的 `ui_touch` 路径（`AT+UI`）。两者不能自动回退或混用。

demo 的 LVGL 台架当前只注册 `AT+TOUCH`，未注册 `AT+SWIPE`；因此 `swipe --stack lvgl` 只用于已确认支持该命令的 app 构建，demo 的滑动使用 `--stack ui-core` 且必须确认 `HWDEMO_ATCMD_UI_EN=y`。

## 前置条件

- 目标板已确认是 `L_CT4IT02_1698W` 的正确硬件版本，当前固件是台架构建。
- 台架构建启用 `LVGL_SCRSHOT_EN=y`；它同时提供截图、`AT+TOUCH` 和 `AT+SWIPE`。
- 只有 demo 且启用 `HWDEMO_ATCMD_UI_EN=y` 时才使用 `--stack ui-core`；当前产品 app 页不使用这条路径。
- 台架命令默认关闭，不要把它当成产品功能，也不要在发布镜像上验证。
- 端口按描述字符串识别（`Lierda At Port`），不要写死 COM 号。

## 最短流程

```powershell
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json health
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json tap 180 294 --stack lvgl --expect "[pomodoro]"
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json swipe 180 300 180 60 --stack lvgl
python examples/L_CT4IT02_1698W/tools/ui_bench.py --json shot --out out/before.png --scale 2
```

1. 先看当前页面和输入路径：app 页面用 `lvgl`；不确定时先查构建/页面归属，不能猜。
2. 用 `health` 确认端口可响应。
3. 执行一次动作，必要时加 `--expect "<日志片段>"` 等页面自己的状态迁移。
4. 需要视觉证据时前后各执行一次 `shot`，确认差异落在目标控件上。
5. 查询详细参数用 `ui_bench.py <动作> --help`；不要靠记忆写超时。

需要“抓前帧 → 点击 → 等日志 → 抓后帧”时，用 `run --file <json>` 把这些已有动作按顺序写进场景文件；场景级 `stack` 必填、全文件先校验，第一步失败就停止，输出一个汇总报告（默认 `out/ui-bench/run-<时间戳>.json`，也可 `--report`）。`--dry-run` 不打开端口。详见 `examples/L_CT4IT02_1698W/docs/ui-bench.md`。

## 判据与机器输出

- 退出码：`0` 动作和明确断言通过；`1` 设备未确认动作或 `--expect` 没出现；`2` 参数、端口、传输或截图环境问题。
- `--json` 输出包含 `ok`、`action`、`command`、`log`/`out` 和退出码；用退出码和 JSON 裁决，不靠 grep 终端文案。
- 触摸成功应答只表示命令被设备接收，**不证明页面响应**。页面行为仍需 `--expect` 命中，或前后帧差异覆盖目标控件。
- `shot` 走严格校验：完整 `SCRSHOT_V1` 信封、行数、行校验和及 `sum32`；截断或校验失败不是成功截图。默认半分辨率，`--scale 1` 全分辨率要显式请求并预留更长超时。
- `--dry-run` 只打印计划，不打开端口；`--log` 写入本次原始触摸日志；`--verbose` 把子进程输出放 stderr。

## 失败处置与停止规则

| 现象 | 处置 |
| --- | --- |
| `stack` 缺失或参数不被支持 | 在发送前修正；`ui-core` 不支持 `--hold-ms`、`--duration-ms` |
| 没有 `Lierda At Port` / `health` 无 `OK` | 检查线缆、端口占用和供电；不要反复发送触摸或截图命令 |
| 设备返回 `busy`、`no indev`、`no slot` | 报告原始失败；不要换另一条 stack 重试 |
| 日志没出现 `--expect` | 判 `1`；确认页面、控件坐标和状态确实对应，不要只看动作 `OK` |
| 截图超时、截断或校验失败 | 判失败；先让页面安静、确认台架开关，再重试一次；不要解半帧冒充通过 |
| 端口不再应答 | 停止并人工检查/重插板；不要自动复位、自动烧录或连续重试 |

## Agent 契约（跨客户端通用）

- **缺参先问**：坐标、页面或输入路径不明确时先确认；不要按示例坐标猜控件。
- **机器出口**：用 `ui_bench.py --json` 的退出码和字段裁决，失败保留日志/图片路径。
- **假信号**：触摸应答不是 UI 响应；旧截图不是当次证据；PC 模拟器通过不是真机验收。
- **卡住上报**：给「已排除项 + 下一步命令 + 需要用户提供的唯一信息」，不要静默切换输入栈或无限重试。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。

## 相关

- 主机工具详细说明：`examples/L_CT4IT02_1698W/docs/ui-bench.md`
- 当前 AT 命令能力与边界：`examples/L_CT4IT02_1698W/docs/at-command-map.md`
- PC-first 与完整开发闭环：`docs/development/ai-guide.md`

## 与测试专家清单对接

把 `ui_bench.py --json ...` 的日志/PNG 路径作为 `expert_flow.py record-check --id <item> --status PASS --evidence <file>`
的证据；清单项 `evidence_kind=ui_bench`。`--stack lvgl|ui-core` 仍必须显式；台架构建证据不能冒充产品镜像。
