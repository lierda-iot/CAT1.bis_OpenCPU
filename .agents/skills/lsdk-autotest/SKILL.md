---
name: lsdk-autotest
display_name_zh: 自动测试
display_name_en: Automated Testing
description: Lierda OpenCPU SDK 工程级自动测试线：run_autotest.py 分层执行（L0 契约/L1 宿主持测/L2 产物自检/L3 硬件在环）、--level/--with-burn/--ack-burn/--scrub 等参数、退出码 0/2/3、失败分类（env_error/test_fail/infra_error）、报告四件套、--build-log 的编码要求（UTF-16 日志会造成 L2 假失败）、交付前门禁（DoD）、新增用例规范。当用户要求跑测试、提交前门禁、排查测试失败归类、或新增测试用例时使用。不包含编译/烧录的执行细节，也不替代各方专项验证。
description_en: "Project-level automated testing for the Lierda OpenCPU SDK: run_autotest.py layered execution (L0 contract / L1 host unit / L2 artifact / L3 hardware-in-loop), parameters (--level/--with-burn/--ack-burn/--scrub), exit codes 0/2/3, failure classes (env_error/test_fail/infra_error), --build-log encoding requirements (UTF-16 logs cause false L2 failures), the report bundle, definition-of-done gates, and how to add cases. Use for running tests, pre-delivery gates, classifying failures, or adding cases. Does not cover how to build or flash firmware, nor does it replace any focused single-purpose verification."
version: v1.8
license: Apache-2.0
compatibility: "Python 3.10+（stdlib only，无需第三方包）；L1 宿主持测需 MinGW gcc（.workbuddy/cctest/）+ PATH 前置 tools/msys64/usr/bin + --cc 用正斜杠路径 + 临时目录在仓库内可写；L2 需已编译产物；L3 需模组在线（--with-burn 须 --ack-burn 确认）"
---

# LSDK 自动测试线

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `references/BUILD_LOG_ENCODING.md`
4. `examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py`（加 --help 看当次开关）

> 禁止先读：`docs/internal/**`。

入口：`examples/<工程名>/tests/autotest/run_autotest.py`（当前主力工程
`L_CT4IT02_1698W`）。分层设计见
`examples/L_CT4IT02_1698W/tests/autotest/README.md`，跑法以 `--help` 为准。
只看门表/上一批结论：`python .agents/tools/lsdk/cli.py gates --audit` 或 `why`（任何终端可用）。

## 分层与入口

| 层 | 内容 | 硬件/环境需求 |
| --- | --- | --- |
| L0 契约/静态 | AT 命令注册、开关优先级、端口模型前提、文档字符串 | 纯 Python 标准库 |
| L1 宿主持久单测 | Unity 模块单测（16 模块 97 用例） | 宿主 `gcc` + `make` + msys `usr/bin` 在 PATH（跑法见下；Windows 由 `build.bat` 提供） |
| L2 产物自检 | bin 字符串、map 符号、包尺寸/资源预算、Build end 标记 | `gccout/` 产物 |
| L3 硬件在环 | 端口模型、AT 身份、启动日志、TONEVOL 矩阵、（可选）烧录 | pyserial + 在线模组 |

```bash
# 提交前冒烟门（无硬件；秒级~分钟级）
python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level smoke

# 分层执行
python .../run_autotest.py --level static      # 仅 L0（秒级）
python .../run_autotest.py --level host        # L0 + L1（需宿主 gcc，--cc 可指定）
python .../run_autotest.py --level artifact    # L0 + L2（需 gccout 产物）

# 硬件在环全量门（需模组在线，约 90s；L0 + L2 + L3）
python .../run_autotest.py --level full [--port COMx] [--pkg f.binpkg]

# 追加烧录用例（写 Flash；全量、不带 --erase；--ack-burn 显式授权）
python .../run_autotest.py --level full --with-burn --ack-burn

# 其他：sanitizer / 归档脱敏 / 指定报告目录 / 构建日志
python .../run_autotest.py --level host --sanitize
python .../run_autotest.py --level full --scrub
python .../run_autotest.py --level artifact --build-log build.log --report out/myrun
```

`--level smoke` = L0 + 无硬件快检组合（提交前默认门）。

## 退出码、失败分类与报告（按需读）

退出码 0/2/3、`failure_class` 三档、报告四件套与 `--scrub` 规则见
[`references/AUTOTEST_DETAILS.md`](references/AUTOTEST_DETAILS.md)；
机器出口仍见下方 Agent 契约，失败时按表定位。

## 交付前门禁（Definition of Done）

| 改动类型 | 必须跑 | 通过标准 |
| --- | --- | --- |
| 任意 demo/config/Makefile 改动 | `--level smoke` | 退出码 0 |
| 改动 `demo_audio_es8375` 或 AT 命令 | `--level full`（接模组，burn 除外） | 退出码 0 |
| 新增 AT 命令 / 编译开关 / 端口模型项 | 同步新增 L0 契约用例 | 新用例 pass 且无推演断言 |

任何断言必须能溯源到闭环文档的实测黄金样本。交付前 `git status` 自查：
除新增 untracked 外不应出现新的 `M` 条目。

## SKIP、人工项、L1、编码与工具单测（按需读）

SKIP 三档语义、人工确认项、新增用例规范、L1 宿主持测三前提与跑法、
`--build-log` 编码要求、vibe.py 工具逻辑单测、环境备注——全部原样搬到
[`references/AUTOTEST_DETAILS.md`](references/AUTOTEST_DETAILS.md)。
编码专论仍在 [`references/BUILD_LOG_ENCODING.md`](references/BUILD_LOG_ENCODING.md)；
"退出码 0" 必须配 `report.json` 的 pass/skip 计数一起读。

## Agent 契约（跨客户端通用）

- **缺参先问**：`--level` 未指定 → 提交前默认 `smoke`；`--with-burn` 会写 Flash，
  必须同时拿到 `--ack-burn`（未确认不许烧）。
- **机器出口**：退出码 0/2/3 + `report.json` 的 `failure_class`
  （`test_fail`=3 / `env_error`=2 / `infra_error`=3）；`junit.xml` 供 CI 消费。
- **假信号**：退出码 0 不等于全过——必须读 `report.json` 的 pass/skip 计数；
  `--level artifact` 不带 `--build-log` 会有两条 L2 静默 SKIP；`--build-log`
  指到 UTF-16LE 日志会造出 `fail`+`skip` 的假失败。
- **计数带基线**：用例/模块计数写成 `<值>@<git short>`，避免同一字段多个历史值。
- **卡住上报**：给「已排除项 + 下一步命令 + 需用户提供的唯一信息」。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。

## 测试专家的构建绑定

真机检查项用 `expert_flow.py set-checklist --file ...` 与 `record-check --id ... --status PASS --evidence ...`
记录；只有当前 build 的 blocking 项全部 PASS 才能 device PASS。device PASS 还需 strict `vibe.py` 收据：
`expert_flow.py record --phase device --vibe-receipt <out/vibe-.../verdict.json>`；状态机会重验收据中
当前 package SHA256 与稳定 USB ID。换 build 后旧清单 STALE；
`--level l3` 仍是执行器，不替代清单与证据。
虚拟测试 PASS 同样必须通过 `expert_flow.py record --phase sim --sim-receipt <out/records/sim/.../receipt.json>`
消费 `run.py`/`judge.py` 的成功帧比较记录；记录过期或失效时依赖它的 device PASS 也会撤销。
