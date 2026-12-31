---
name: lsdk-dsh-vibe
display_name_zh: DSH 插件真机闭环
display_name_en: DSH Plugin Real-Device Loop
description: 用 DeepSeek Harness 的 LSDK 应用中心插件把"改一个参数 → 编译 → 打包 → 烧录 → 拿启动证据"串成一条可核对闭环。给出工具边界（lsdk_device/lsdk_install/lsdk_status/lsdk_configure）、审批与租约语义、boot 证据格式、四类失败分类的处置表，以及一个真实例子（DEMO_BOOT_SPLASH_FADE_MS 300→150 并用 boot 日志里的 fade= 值回证）。当用户要求"改个参数烧进去看看""验证改动有没有生效""用 DSH 插件烧板子"时使用。不包含编译/烧录脚本本身的最小参数表——那属于 编译、烧录、闭环编排三个单点技能。
description_en: "Close the loop from a one-parameter code change to build, package, flash, and boot evidence using the DeepSeek Harness LSDK App Center plugin: tool boundaries (lsdk_device/lsdk_install/lsdk_status/lsdk_configure), approval and device-lease semantics, the boot-evidence format, a disposition table for the four failure classes, and a real example (DEMO_BOOT_SPLASH_FADE_MS 300→150 verified back from the fade= value in the boot log). Use when asked to change a parameter and flash it, confirm a change took effect, or flash a board through the DSH plugin. Does not cover the minimal argument tables of the build/flash scripts themselves — those belong to the build, flash and loop skills."
version: v0.3
license: MIT
compatibility: "Windows；DSH ≥ 0.2.1 且已装 @lsdk/dsh-app-center ≥ 0.0.0-poc.33；Python 3.10+ 与 pyserial（插件已随包 pyserial 3.5）；板子 L_CT4IT02_1698W + NT26F9D0 在 AT 口（按描述 `Lierda At Port` 识别，不写死 COM 号）；烧录需要 SDK 仓库里有 tools/flashtools/flash_cli/flash.py"
---

# DSH 插件真机闭环

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. DSH 侧工具清单（见 §2；等价于调用 `lsdk_status action=ready` 看一眼就绪）
4. 单点技能：`构建技能`（编译）、`烧录技能`（烧录）、`闭环技能`（闭环策略）

> 禁止先读：`docs/internal/**`。

## 0. 本技能的定位：只做"串起来 + 给证据"

这个仓库已经有单点技能，**不要重复造**：

| 需求 | 单一事实源 |
| --- | --- |
| 编译参数、目标、失败码 | `构建技能` + `tools/flash.agents/tools/build_*` / `build.bat` |
| 烧录工具选择、端口模型、`--post-check` | `烧录技能` + `flash.py --help` |
| 整体迭代策略、四类失败场景处置 | `闭环技能` |
| AT 断言与黄金样本 | AT 验证技能 |

本技能只回答一件事：**用 DSH 插件的工具做"改参数 → 编译 → 打包 → 烧录 → 回证"时，每一步该调什么、看什么、什么情况下停。**

## 1. 闭环形状

```text
定位参数(grep) → 改一个值 → 编译(build.bat) → 打包(pack-firmware.mjs)
      → 烧录(lsdk_install, 需审批) → 回证(boot 日志里的参数值 / 截图) → 汇报
```

四道闸门（缺一不可）：

1. **改前记录**：`grep` 出参数当前值与所在文件行号（汇报里要写 before/after）；
2. **烧前断言**：插件会自动跑七项（固件存在/字节/sha、设备受支持、板型、模组），失败时**一次都不调用烧录**；
3. **人确认**：真实写入必须过一次审批（`lsdk_install` 的 `dryRun=false`），面板路径还要手输应用 id；
4. **回证**：没有 boot 证据就是 `unknown`，**不许当成功**。

## 2. DSH 侧工具（本技能主要用的四个）

| 工具 | 用途 | 要不要审批 |
| --- | --- | --- |
| `lsdk_device` | 列串口（带 `kind`/`atPort`）、探测板型/模组/版本 | 否 |
| `lsdk_install` | 安装/回滚；`dryRun=false` 才写设备 | **是**（真实写入） |
| `lsdk_status` | `tasks` / `installed` / `blocks` / `cancel` / `ready` | 否 |
| `lsdk_configure` | 目录源、SDK 根、允许写入、强制同步目录 | 否（不写设备） |

调用前先看就绪（`lsdk_status action=ready`）：`catalog/python/device/sdk/lease/panelWrite` 六项里，真机安装要求全绿；只预检只要求 `catalog`。

## 3. 六步操作

### 第 1 步：定位参数（不要猜）

```bash
# 例：开机动画淡出时长
grep -rn "DEMO_BOOT_SPLASH_FADE" examples/L_CT4IT02_1698W/app/src/app_boot_splash/
```

已知的真实参数（`demo_boot_splash_core.h`）：

| 宏 | 默认 | 含义 |
| --- | --- | --- |
| `DEMO_BOOT_SPLASH_FADE_MS` | `300u` | 淡出时长（毫秒） |
| `DEMO_BOOT_SPLASH_FADE_STEPS` | `10u` | 淡出游标步数 |
| `DEMO_BOOT_SPLASH_STATIC_BOOT_DELAY_MS` | `200u` | 静态帧前的启动等待 |
| `DEMO_BOOT_SPLASH_GIF_BOOT_DELAY_MS` | `0u` | GIF 模式启动等待 |

### 第 2 步：只改一个值

- 一次只改一个参数（否则回证说不清是谁生效）；
- 记下 `文件:行号` 与 before/after；
- 不动生成物（`gccout*`、`dist/`、`*.binpkg`）。

### 第 3 步：编译

按 `构建技能` 的入口。Windows 唯一入口：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A BUILD_MODE=demo
```

编译失败就停——**不要在编译失败时去烧上一次的旧产物**。

### 第 4 步：打包成 `.lsdkapp`

```powershell
node scripts/pack-firmware.mjs `
  --firmware "<仓库>\gccout\L_CT4IT02_1698W_NT26F9D0_01.binpkg" `
  --id demo.cat1.splash --name "开机动画示例" --version 1.0.1 `
  --out "<仓库>\dist\catalog" --capability flash `
  --changelog "fade 300→150ms"
```

打包器会用**运行时同一套校验器**回头验一遍，并把整包 sha256 写进索引。

### 第 5 步：烧录（必须审批）

```
lsdk_install { appId: "demo.cat1.splash", version: "1.0.1", port: "COMx", dryRun: false }
```

- `port` 用 `lsdk_device` 返回的 `atPort`（按描述识别，别写死）；
- 审批弹窗由**用户**点，助手不能代批；
- 同一块板子被别的进程占着会拿到 `BOARD_BUSY`（跨进程租约，TTL 180 s）。

### 第 6 步：回证（这一步决定"算不算完成"）

烧录成功的判据是 **boot 证据**，不是命令退出码：

```
新 boot 已确认：F9D_A_V0101-1.7.5.0_appV01 · [boot-splash] painted=1 bytes=259200 err=0
```

对"改参数"这类需求，还要**参数值原样被打回来**：

```
[boot-splash] timing boot=200ms lcd=261ms paint=88ms fade=150ms
```

`fade=` 从 301 → 150 才算这次改动生效。可选再补一张屏幕截图（SDK 有 `shot.py` / `screen_shot.py`）。

## 4. 失败处置（四类，来自插件的 `errorCode`）

| errorCode | 含义 | 助手该做什么 |
| --- | --- | --- |
| `NO_BYTES` | 串口打不开/被占用/已断开，一个字节都没发 | 查线缆与占用工具；换口；导出诊断包。**不要重试烧录** |
| `ECHO_ONLY` | 只看到命令回显 | 查波特率/流控/选错口；换口再试一次 |
| `OUTPUT_NO_PROMPT` | 有输出但没有 OK/ERROR/提示符 | 断电重插；确认板子不在下载模式 |
| `UPSTREAM_OK_NO_EFFECT` | 上游说写完了，但没有启动证据 | 任务记 `unknown`：人工核对屏幕；必要时回滚 |

通用规则：**任何失败都不自动重试写设备**；把 `errorCode` 与"下一步动作"一起汇报。

## 5. 纪律（这个仓库的硬规则）

- `git add` 只给**显式路径**，禁 `-A`；提交前 `git status` 自查；
- 不改生成物；不手改 `docs/AI_CONTEXT.json` 这类自动生成文件；
- 不把 `COMx` 号写进代码/文档；
- 破坏性操作（`--erase` 全擦、整分区写入）必须先取得用户授权；
- 烧录前确认板子就是 `L_CT4IT02_1698W`（插件断言会挡，但汇报里要写明）。

## 6. 汇报模板

```text
改动：demo_boot_splash_core.h:46  DEMO_BOOT_SPLASH_FADE_MS 300u → 150u
编译：build.bat 退出码 0（BUILD_MODE=demo）
打包：demo.cat1.splash v1.0.1  sha256 626e…3f  2,703,232 B
烧录：COMx · 七项断言通过 · 六步 success
证据：boot log:80d88a1c… · [boot-splash] timing … fade=150ms
结论：淡出已缩短（300→150ms）；如需继续调，下一次只改 FADE_MS
```

失败时把最后一行换成：`失败：NO_BYTES（串口打不开）；建议查线缆/占用，未重试`。

## 7. 例子：把淡出从 300ms 改到 150ms

```text
1. grep DEMO_BOOT_SPLASH_FADE  → core.h:46  300u
2. 改 core.h:46 → 150u（只改这一行）
3. .\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A BUILD_MODE=demo
4. node scripts/pack-firmware.mjs --firmware gccout\...binpkg --id demo.cat1.splash --version 1.0.1 --out dist\catalog --capability flash
5. lsdk_install { appId: demo.cat1.splash, port: COMx, dryRun: false }   ← 等审批
6. 读 boot 日志：fade=150ms → 生效
```

若第 6 步读到 `fade=301ms`，说明**改动没进包**（多半是没重新编译或打包了旧 binpkg）——回到第 3 步，不要靠重烧碰运气。
