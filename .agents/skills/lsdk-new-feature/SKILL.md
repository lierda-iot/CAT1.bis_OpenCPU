---
name: lsdk-new-feature
display_name_zh: 新功能开发
display_name_en: New Feature Development
description: Lierda OpenCPU SDK 新功能（demo/app 模块）从 0 到过门禁的完整路径：目录骨架与 core seam 规范、工程 Makefile 挂载块（逐个 .o + -I + -D）、config 开关默认值、宿主测试登记、AT 命令注册、编译/烧录/日志/AT 验证/分层测试七步黄金路径、接入完整性校验器 check_feature_wiring.py、AI 高频漏点表与验收清单。带屏页面先在 PC 模拟器出图（默认，无硬件）。当用户要求"加个新功能/新 demo/新 AT 命令/新编译开关"、或新功能写完要验证测试时使用。不包含既有功能的日常迭代调试。
description_en: "End-to-end path for adding a new demo/app feature to the Lierda OpenCPU SDK: directory skeleton with a testable core seam, project Makefile wiring (per-file .o + -I + -D), config switch defaults, host-test registration, AT command registration, the seven-step golden path (build -> flash -> log -> AT verify -> tiered tests), the wiring checker check_feature_wiring.py, an AI miss-list, and an acceptance checklist. A screen page is drawn in the PC simulator first (the default, no hardware). Use when the user wants to add a new feature, demo, AT command or build switch, or needs to verify and test a freshly written feature. Does not cover routine iteration on existing code."
version: v1.18
license: Apache-2.0
compatibility: "build/flash/at_check/autotest 四类工具均可用；新功能编译开关默认 n（HWDEMO_*_EN / APP_*_EN），验证时显式打开；core seam 与胶水层分离，宿主可测（.workbuddy/cctest MinGW gcc）"
---

# LSDK 新功能开发（vibecoding 黄金路径）

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `docs/development/ai-guide.md`
4. `examples/L_CT4IT02_1698W/config`

> 禁止先读：`docs/internal/**`。

## 适用范围与最大风险

适用于 `examples/L_CT4IT02_1698W/app/src/app_<slug>/`（上层应用，默认落点）与 `examples/L_CT4IT02_1698W/demo/src/demo_<name>/`（纯硬件/外设自检 demo）。

**最大风险不是编译错误，而是"编译通过但功能不存在"**：demo 模式在工程 Makefile
里逐个显式加 `.o`，漏加一个文件不报错（或只在链接期暴露），而"烧录后没反应"的
排查成本远高于事前检查。因此本技能把"接入完整性"提到和"写代码"同等地位。

## 第一步：建目录骨架

动手前先查做不到清单：`python .agents/tools/contextpack/ctx.py capabilities --brief --unsupported`
（命中就改需求或声明降级，别先写代码）。

**新页面先跑生成器**，别手抄 10 处接线：

```bash
python .agents/tools/product/new_page.py --name <slug> --title "<页面标题>"            # demo 页
python .agents/tools/product/new_page.py --name <slug> --kind app --title "<页面标题>" # app 页
```

它会写骨架 + core seam + 宿主测试 + config/Makefile/tests/autotest/L0/能力表/睡眠守卫
（app 另含 `app_features.h`、`app_menu.c` 菜单行），并在落盘后自跑
`check_feature_wiring` 与上下文包重生成；目录已存在会拒绝覆盖。

```text
app/src/app_<slug>/            _core.h/.c（纯逻辑，不碰 liot_*，可宿主单测）
                                app_<slug>.c/.h（描述符 + 页面入口，菜单一格）
demo/src/demo_<name>/          仅硬件自检 demo（无菜单入口、无产品页）
                              demo_<name>.c（胶水层，日志前缀 [demo-<name>]）
                              demo_<name>_at.c（可选 AT 注册）
                              test/（Makefile + test_<name>_core.c + README）
```

纯逻辑（状态机、解析、计算、校验）全进 `_core.h/.c`，固件侧只留"搬运"。
仓库已验证（`demo_kv` / `demo_audio_es8375`）：核心逻辑可在宿主机秒级跑 Unity 单测。
注释风格参考 `app/inc/kv_core.h`（原 `demo_kv_core.h`，已上提为共享头）。

## 第二步：挂进工程 Makefile（最易漏）

在工程 Makefile 的 `BUILD_MODE=demo` 段加开关块（照抄任一现有块改）：

```makefile
ifeq ($(HWDEMO_<NAME>_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_<name>/demo_<name>.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_<name>/demo_<name>_at.o   # 有几个 .c 写几行
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_<name>
CFLAGS_DEFS += -DHWDEMO_<NAME>_EN
endif
```

- demo 模式**没有通配**：每个 `.c` 一条 `.o`（整目录通配只有 `CUSTOM_SRC_DIRS`，要评审）；
- 跨模式：`HWDEMO_*` 只在 demo 段生效，`app/src/` 只在 app 模式编译；
- 音频互斥 `XIAOZHI > AUDIO_ES8375`；MP3 是独立父开关（`HWDEMO_MP3_EN` + `_HEADLESS_EN`），
  不参与二选一，可与其它 `HWDEMO_*` 同开。

## 第三步：声明开关默认值 + 登记宿主测试

```text
config 文件里加：  HWDEMO_<NAME>_EN ?= n     # 默认关，不影响既有固件体积
tests/Makefile 里加：MODULE_MAP += <key>:app/src/app_<slug>/test
```

## 第四步：跑接入校验器（代替人眼看 Makefile）

```bash
# 单功能深查：10 项逐条 PASS/FAIL + 修复建议（写完代码立刻跑）
python .agents/skills/lsdk-new-feature/scripts/check_feature_wiring.py --feature demo_<name>

# 全工程审计：列出所有功能接入状态、孤儿功能、缺 .o
python .agents/skills/lsdk-new-feature/scripts/check_feature_wiring.py
```

退出码 0/1/2。10 项：源码存在、core seam、Makefile 挂载、`.o` 全覆盖、`-I`、`-D`、
config 默认值、宿主测试登记、`test/` 三件套、autotest 引用。**不全 PASS 不进入编译。**

## 第五步：加契约用例（新功能必须）

在 `examples/L_CT4IT02_1698W/tests/autotest/l0/` 里追加用例——L0 已按子系统拆包
（`atcmd` / `sleep` / `storage` / `battery` / `pages` / `assets` / `infra`），挑与改动失败面最近的
那个模块，别新建文件；模块顶部 docstring 写明"这块红了说明哪类东西坏了"，
断言必须可溯源（开关块存在、`.o` 覆盖、AT 命令注册、默认值），不接受推演断言；
新增用例流程见 `tests/autotest/README.md`「新增一个用例」。AT 命令同时给
`tools/flashtools/flash_cli/specs/` 写 spec，供 `at_check.py` 驱动。

## 第五步之二：有屏页面先过模拟器（无硬件闭环，2026-12-08 起为默认）

**有 UI 的 demo/app 不许只靠烧板子验收。** 顺序固定为"模拟器一帧 → 判定 → 真机一帧 → 入库"：

```bash
# 1. 页面写好后，先让模拟器认识它（demo 走 sim/src/sim_demo.c 登记，app 走 sim/src/sim_main.c 屏表）
# 2. 出宿主基线并提交
python examples/L_CT4IT02_1698W/sim/tools/demo_scene.py --write --demo <name>
# 3. 离线回归（无需硬件，秒级）
python examples/L_CT4IT02_1698W/sim/tools/demo_scene.py --check
# 3b. 过程产物（与 demo_tetris/artifacts 同构，评审/交接用）
python examples/L_CT4IT02_1698W/sim/tools/page_artifacts.py --page <page> --no-build
python examples/L_CT4IT02_1698W/sim/tools/judge.py --page <page>
# 4. 只在这之后才烧板子，抓真机帧 + 日志
python examples/L_CT4IT02_1698W/sim/tools/device_capture.py --screen <name>
# 5. 入库（出处表 + 资产清单一起更新）
python examples/L_CT4IT02_1698W/sim/tools/ingest_device_frames.py --work <dir> --kind demo
```

`page_artifacts` 的输入是 `sim/tools/page_shots.json`：多态页每态一条，`frames` 要用
`--dump-tree` 核对真实状态后再写；页面名与 demo 目录不一致时在 `page_artifacts.py` 的
`PAGE_DIRS` 补映射，别让工具新建空目录。真机抓帧还要把页面登记进 `device_capture.py`
的 `DEMO_PAGES` 和 `sim/scenarios/device_expect.json`，否则 L0 `device_expect_policy` 会红。

抓完真机帧只做一件事：**用 `compare_device.py` 比对，不要自己写逐像素 RGB 比较**。

```bash
python examples/L_CT4IT02_1698W/sim/tools/compare_device.py --device <帧> --baseline <基线>
```

它默认 `--precision 565`，因为面板只存 RGB565：两侧 565→888 的扩展方式差 1 个色阶，用 RGB888
精确相等去比会把**同一帧**报成差几千像素（实测一次 6.2% 的"差异"全是这种 1 色阶差）。
门禁 `sim device frames` 会在每次 `check_all` 时按页面策略核对全部已入库帧，且基线取 **HEAD**——
别人改了但没提交的基线不会把你的绿页判红。

覆盖账在 `sim/tools/ui_loop_coverage.py`：**会画屏却没在模拟器登记、也没在
`sim/scenarios/ui_loop_gaps.json` 里声明缺口的，`--check` 直接红**（门禁 `sim ui loop coverage`）。

无屏功能（kv/fota/sleep/gnss/atcmd 这类）跳过本节，直接进第六步——串口日志与宿主持测就是它的证据。
直接写屏的页面（`liot_lcd_write`）同样能出帧：shim 把它转发到 `sim_fb_write()`。

## 第六步：编译 → 烧录 → 日志 → AT 验证

```bash
.\build.bat all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo HWDEMO_<NAME>_EN=y
# Linux: make all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo HWDEMO_<NAME>_EN=y
python tools/flashtools/flash_cli/flash.py gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F8D0_01.binpkg --verify --post-check
python tools/flashtools/flash_cli/capture_log.py --port COMx --reset --seconds 25 --out boot.log
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/<your_spec>.json --port COMx
```

编译失败读报错行号修后全清重编；烧录退出码按 2 参数/3 端口/4 probe/5 烧录/6 校验/7 看门狗分治；
日志判 `ret=0`、前缀行、`mode=demo|app`。细则不在这里重复。

## 第七步：分层测试门禁

| 层 | 命令 | 关注 |
| --- | --- | --- |
| L0 | `--level static` | 挂载/开关/AT 注册（秒级） |
| L1 | `--level host`（需宿主 gcc） | core 逻辑边界用例 |
| L2 | `--level artifact --build-log <build.log>` | `.bin` 字符串/符号/体积预算 |
| L3 | `--level full` | boot 日志、AT 矩阵、burn |

新功能至少进入 L0 + L1（有 core seam 就必须有 Unity 用例）+ L2 之一。
**L2 必须带 `--build-log`**：不带时两条用例静默 SKIP，"退出码 0"是假通过。

## 易漏点与验收清单（按需读）

门禁基线登记、AI 高频漏点表、交付前逐条验收清单——全部原样搬到
[`references/FEATURE_PITFALLS.md`](references/FEATURE_PITFALLS.md)。
机器出口仍见下方 Agent 契约；**先跑校验器，再编译**。

## Agent 契约（跨客户端通用）

- **缺参先问**：`demo_<name>` / `PROJECT` / `MODEM` / `MODEMPKG` 未给先问（底包由丝印推导）。
- **机器出口**：`check_feature_wiring.py` 0=10 项全过 / 1=有缺失 / 2=用法或环境错误。
- **假信号**：编译通过 ≠ 功能被链入（漏一个 `.o` 要到链接期或"烧录后没反应"才暴露）——
  **先跑校验器，再编译**。卡住上报与通用约定见 `.agents/AGENT_CONTRACT.md`。

## 三专家阶段（可选）

构建/审查/虚拟测试需要留收据时，用 `expert_flow.py`：`assign --role firmware`、
`set-inputs --kind code --path ...`；`record --phase build|review`、
`record --phase sim --sim-receipt <out/records/sim/.../receipt.json>`、`record-review`；
sim PASS 只接受 `run.py`/`judge.py` 成功帧比较收据；
换构建 `--build-id` 后旧报告自动 STALE。`confirm-spec` 前不能 build，`dispatch` 只传规格/构建/
问题与允许写入范围，packet 带 dispatch ID/input SHA 且只消费一次；回传时用 `--dispatch-packet`、`--session-id`、
`--executor` 绑定当前角色结果；失败后生成新 packet，不要重放旧 packet；不要用聊天上下文代替交接包。
