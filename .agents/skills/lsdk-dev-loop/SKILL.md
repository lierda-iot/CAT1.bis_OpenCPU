---
name: lsdk-dev-loop
display_name_zh: 开发闭环
display_name_en: Development Loop
description: Lierda OpenCPU SDK 开发闭环：build→flash→log→verify→analyze→fix 迭代策略，vibe.py 一键硬件在环闭环（烧录→boot→AT 裁决），编译失败/烧录失败/运行时错误/无输出四类场景的处置流程，日志分析模式表，交付前检查单。UI/页面改动可先走 PC 模拟器闭环（无需硬件）再烧录。当用户要求改代码后验证、迭代调试、跑闭环、或询问"改完怎么确认生效"时使用。单步操作细节分散在各单点技能，本技能给出编排与判断。不包含单点命令的完整参数列表与底层实现细节。
description_en: "Development loop for the Lierda OpenCPU SDK: the build->flash->log->verify->analyze->fix iteration strategy, one-command `vibe.py`, handling of build/flash/runtime/no-output failures, log analysis patterns, and the pre-delivery checklist. A UI change can be closed on the PC simulator first, without a board. Use when verifying code changes, iterating on debugging, or asking how to confirm a change took effect. Single-step details live in the focused skills; this skill provides orchestration and judgement. Does not cover the full argument list or internals of individual commands."
version: v1.13
license: Apache-2.0
compatibility: "编译（Windows build.bat / Linux make）+ 烧录（flash.py，仅 Windows）+ 日志（capture_log.py）齐备；跑 vibe.py 闭环需模组在线；spec 与固件功能不匹配时会判 spec_not_applicable"
---

# LSDK 开发闭环

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `tools/flashtools/flash_cli/vibe.py`（加 --help 看当次开关）
4. `.agents/tools/lsdk/cli.py`（`why` 读上一批结论）

> 禁止先读：`docs/internal/**`。

## 闭环总览

```text
┌─────────┐   ┌─────────┐   ┌─────────┐   ┌─────────┐   ┌─────────┐
│  Build  │──>│  Flash  │──>│   Log   │──>│ Verify  │──>│ Analyze │
└─────────┘   └─────────┘   └─────────┘   └─────────┘   └────┬────┘
     ^                                                       │
     └──────────────────── Fix Code ◀-------------------------┘
```

## 一键闭环

```bash
# 硬件在环一键闭环（推荐给 AI Agent / 快速迭代）：
# 自动选最新产物 -> flash(+verify+post-check) -> 重启抓 boot -> AT 电池 -> 机器裁决
python tools/flashtools/flash_cli/vibe.py                      # 默认 tone_full.json spec
python tools/flashtools/flash_cli/vibe.py --spec tools/flashtools/flash_cli/specs/identity.json --json

# build -> burn(app-only) -> smoke 的等价写法：先编译，再交给 vibe.py 裁决
.\build.bat all PROJECT=<工程> MODEM=<模组> MODEMPKG=<底包> BUILD_MODE=demo   # Linux: make all ...
python tools/flashtools/flash_cli/vibe.py --spec tools/flashtools/flash_cli/specs/tone_full.json
```

**没有 `make loop`**：现行根 `Makefile` 无该目标。`vibe.py` 不含编译，编译必须
先单独做（Windows 用 `build.bat`，Linux 用 `make`）。

`vibe.py` 的分工：**不含编译**，管「烧录后的一切」并给出
PASS/FAIL 裁决与证据目录（`out/vibe-<时间戳>/`），适合"改完代码怎么确认生效"；
后者从编译起头。两者都不替代分层测试门禁——交付前另跑
`python examples/<工程>/tests/autotest/run_autotest.py --level smoke`（无硬件）
或 `--level full`（接模组）。

## PC-first（UI 改动先走模拟器，不需要板）

改的是**屏上的东西**（页面、控件、图片、字体、配色、布局）时，先在本机把闭环走完再谈烧录：
模拟器编的是产品自己的 `lv_conf.h` 与 `lvgl.c` flush 路径，出的是同一个帧缓冲，
所以这里绿的基线可以直接与设备帧比。

```bash
python examples/L_CT4IT02_1698W/sim/tools/build.py            # 宿主 gcc 编 sim/build/sim.exe
python examples/L_CT4IT02_1698W/sim/tools/screens.py --check   # 六屏：屏名/控件数/label/盒子
python examples/L_CT4IT02_1698W/sim/tools/baselines.py --check # 八张基线还对不对
python .agents/tools/gates/check_all.py --only sim                           # 该轨全部门禁，约 120 s
```

看效果：`build/sim.exe --scene app`（开窗、鼠标可点/可划）、`--screen <名>`、`--snapshot out/x.ppm`。
一次改动的判据：**`--only sim` 全绿**再进下面的烧录步骤；红了先修，不要把红带进烧录。

### 页面过程产物（评审/交接）

页面注册进 `sim/src/sim_demo.c` 并在 `sim/tools/page_shots.json` 加一条多态记录后，产出
与 `demo_tetris/artifacts/` 同构的过程产物：

```bash
python examples/L_CT4IT02_1698W/sim/tools/page_artifacts.py --page <page> --no-build
python examples/L_CT4IT02_1698W/sim/tools/judge.py --page <page>
```

- `<demo>/artifacts/sim/`：每态一个 `.ppm`（源产物）、`.png`（人看的副本）、`.tree.txt`（对象树）；
  另有 `report.json`、`judge.json`。
- `judge.py` 同时写 `out/records/sim/<page>/judge-receipt.json`（`kind=sim`，带 frame 摘要）：
  可作 Host tests 与 golden/visual 的账本证据，**永不等于 Device tests**（设备行仍写 `NOT RUN`）。
- `<project>/artifacts/sheets/<page>.png`：整页缩略图；`artifacts/index.html`：可点开的索引。
- 无真机时 `<demo>/artifacts/device/NOT-CAPTURED.md` 会明确写出“未采集”及原因，**不要把它当成已上板**。
- `page_shots.json` 的 `frames` 必须按实际状态对齐；多态页用 `--dump-tree` 核对文案后再生成。
- 页面名与 demo 目录不一致时（如 `ui_kit`→`demo_lcd`、`audio_meter`→`demo_audio_es8375`），
  在 `page_artifacts.py` 的 `PAGE_DIRS` 补映射，否则工具会新建空目录后报错。
- 真机抓帧前，页面还要同时登记进 `device_capture.py` 的 `DEMO_PAGES` 与
  `sim/scenarios/device_expect.json`；只加前者会被 L0 `device_expect_policy` 判红。


- 这条 lane 已经接进分层测试：`run_autotest.py --level host` 的 `l1_host_sim`
  （编模拟器 + 上面两个检查），无 gcc 报 `error`（退出码 2）、检查失败报 `fail`（退出码 3）。
- **模拟器不是设备**：它证明页面/布局/像素没坏，不证明触摸驱动、QSPI 对齐、帧率、
  真机色温。真机四项（§0.2）仍然要做，别拿 PC 绿当验收。
- 只改**设备侧**东西（AT 命令、电源、外设、NVRAM、烧录参数）时，模拟器帮不上，
  直接走下面的烧录闭环。

## 真机 UI 台架（按需）

PC-first 通过后，需要真机点击、长按、滑动或截图时，走统一入口
`python examples/L_CT4IT02_1698W/tools/ui_bench.py`。输入路径选择、动作参数和证据判据见
`examples/L_CT4IT02_1698W/docs/ui-bench.md`；不要手拼 `capture_log.py --at ...` 与
`shot.py`。台架能力默认关闭，产品构建不启用；无响应就停止，不自动复位或烧录。

## 标准迭代（手动编排）

```bash
# 1. 全清编译（切换工程/模组/底包/构建模式/音频开关后必须）
#    BUILD_MODE 二选一：demo 跑演示代码（默认，配 HWDEMO_*），app 跑产品应用（配 APP_*）
make all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo HWDEMO_AUDIO_ES8375_EN=y
# make all PROJECT=L_CT4IT02_1698W BUILD_MODE=app

# 2. 烧录 + 三层校验 + 烧录后检查（推荐日常用这个）
python tools/flashtools/flash_cli/flash.py gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F8D0_01.binpkg --verify --post-check

# 3. 抓启动日志（先复位再抓，自动重开口）
python tools/flashtools/flash_cli/capture_log.py --port COMx --reset --seconds 25 --out boot.log

# 4. AT 验证（spec 驱动 + 只读快检）
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/tone_full.json --port COMx
python tools/flashtools/flash_cli/smoke.py --port COMx

# 5. 分析 -> 改代码 -> 回到 1
```

快速迭代（底包未变）：第 2 步改 `--type app --expect-version F8D_A_V0101`，
约 21–25s 完成烧录+校验。

## 失败处置与交付检查单（按需读）

编译/烧录/运行时/无输出四类失败、退出码分治表、日志模式表、交付前 10 条检查单，
全部原样搬到 [`references/LOOP_PLAYBOOK.md`](references/LOOP_PLAYBOOK.md)。
遇到失败先按表定位，交付前逐条勾完再报结论；机器出口规则仍在下方 Agent 契约。

## Agent 契约（跨客户端通用）

- **缺参先问**：`PROJECT`/`MODEM`/`MODEMPKG` 未指定先问（底包按
  `rules/Makefile.modem` 由丝印推导）；端口未识别到先 `list_ports.py --lierda-only`。
- **机器出口**：`vibe.py` 退出码 0=PASS / 1=FAIL / 2=环境问题，裁决落
  `out/vibe-<时间戳>/verdict.json`（含失败分类）；`--json` 输出机器可读。
- **假信号**：一轮闭环 PASS ≠ 功能正确——机器判据只覆盖**自洽性**，
  物理量/人工确认项另计；烧录成功 + 身份对 ≠ 镜像归属对。
- **卡住上报**：给「已排除项 + 下一步命令 + 需用户提供的唯一信息」。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。

## 三专家状态

一轮闭环后用 `expert_flow.py record --phase build|sim|device` 与 `record-publish` 绑定构建；sim PASS 必须带
`--sim-receipt` 消费 `run.py`/`judge.py` 的帧比较收据，回执漂移会使 sim 与依赖它的 device 结论失效；product build 必须带
`--artifact-bundle` 且 build ID 等于 bundle run ID，device PASS 必须带本轮 strict `vibe.py` `--vibe-receipt`，
让当前包 SHA256 与稳定 USB 身份随回执核验；
状态卡对照 `check_claims.py <card> --expert <slug>`。源码改动要 `set-inputs --kind code --path ...` 才会
让旧 build/审查/测试 STALE；审查/测试失败用 `handoff` 回传，必须新 build 才能 resolve/重测。
`dispatch --to-role <role> --out <packet.json>` 可生成输入摘要绑定的一次性交接；回传阶段结果时带 `--dispatch-packet`、
`--session-id` 与 `--executor`，过期或已消费 packet 不得用于记 PASS；失败后重新派发获取新 packet。
reviewer 可用 `expert_dispatch.py --packet <packet.json>` 预检；只有显式 `--execute` 才运行 Codex CLI，且为 read-only sandbox。
adapter 的零退出码不等于审查 PASS，必须人工核实 findings 并用 `record-review` 记结论。
