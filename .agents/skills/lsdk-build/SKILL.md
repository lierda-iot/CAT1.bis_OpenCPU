---
name: lsdk-build
display_name_zh: 编译构建
display_name_en: Build
description: Lierda OpenCPU SDK 编译构建：平台分治入口（Windows 用 build.bat、Linux 用 make，裸 shell 里没有 make 属正常）、PROJECT/MODEM/MODEMPKG/BUILD_COMP_* 编译参数、BUILD_MODE 二选一（demo 跑演示代码 / app 跑产品应用，默认 demo）、音频演示二选一开关（ES8375/XIAOZHI，仅 demo 生效，形态由 `HWDEMO_AUDIO_MODE` 选）、独立的 MP3 父开关（HWDEMO_MP3_EN / HWDEMO_MP3_HEADLESS_EN）、APP_*_EN 应用开关（仅 app 生效）、产物说明（binpkg/bin）、增量与全清、clean/cleanall、Windows 下 build.bat 的正确调用姿势与构建日志编码（避免 /bin/sh 噪音、UTF-16 日志与退出码误判）。当用户要求编译、构建、全清重编、切换工程/模组/底包/构建模式、保存构建日志、或排查编译错误时使用。不包含烧录与测试。
description_en: "Build firmware for the Lierda OpenCPU SDK: the platform-specific entry (build.bat on Windows, make on Linux - a missing make on a Windows PATH is normal), PROJECT/MODEM/MODEMPKG/BUILD_COMP_* parameters, the two-way ES8375 audio demo switch (XIAOZHI/tone) with HWDEMO_AUDIO_MODE (tone/record), the independent MP3 parent switch (HWDEMO_MP3_EN) with its headless variant, build artifacts (binpkg/bin), incremental vs full rebuild, clean/cleanall, and the correct Windows build.bat invocation plus build-log encoding (avoiding /bin/sh noise, UTF-16 logs and bogus exit codes). Use for compiling, rebuilding after project/modem/base-package switches, saving a build log, or diagnosing build errors. Does not cover flashing or testing."
version: v2.4
license: Apache-2.0
compatibility: "Windows（build.bat；烧录）/ Linux（make；仅编译）；BUILD_MODE 仅 demo/app 二值，app 模式至少一个 APP_*_EN=y；工程 config 与 rules/Makefile.modem 的模组/底包组合一致；仓库路径宜短（实测 85 字符致 gcc 依赖路径畸形）"
---

# LSDK 编译构建

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `references/BUILD_ENTRY.md`
4. `examples/L_CT4IT02_1698W/config`

> 禁止先读：`docs/internal/**`。

## 首编确认

`L_CT4IT02_1698W` 默认 V02=`NT26F8D0`/`F8D_A`，也是唯一对外发布变体；
V01=`NT26F9D0`/`F9D_A` 仅供内部验证且必须显式 `HW_V02=0`，不对外发布。仓库路径要短、
gcc 已解压。判据与命令见 [`references/BUILD_ENTRY.md`](references/BUILD_ENTRY.md)「首编三查」。

## 入口：先分清 Linux 与 Windows

| 平台 | 入口 | make / ARM gcc 从哪来 |
| --- | --- | --- |
| **Windows** | `.\build.bat <目标> KEY=VAL` | 只有 `build.bat`——它把 `tools/msys64/usr/bin` 加进 PATH |
| **Linux** | `make <目标> KEY=VAL` | 系统 `make`；ARM gcc 首次编译自动解压 |

**Windows 裸 shell 里 `make`/`gcc`/`arm-none-eabi-gcc` 都不在 PATH，这是正常状态**，
不代表"出不了固件"。没有"先激活工具链环境再 make"这一步，也不要覆盖 `SHELL`：

```powershell
.\build.bat help                     # exit 0 = 入口可用（此刻 make 仍可不在 PATH）
.\build.bat all PROJECT=app MODEM=NT26F6D0 MODEMPKG=F6D_A
.\build.bat -C examples\<工程>\tests host-test CC=<仓库内 gcc 正斜杠路径>
```

```bash
# Linux：本工程两种构建模式（二选一）；不传模组/硬件版本即默认 V02/F8D_A
make all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo HWDEMO_AUDIO_ES8375_EN=y
make all PROJECT=L_CT4IT02_1698W BUILD_MODE=app
```

**目标名以当前 Makefile 为准**：根 `Makefile` 只有 `all` / `build` / `burn` /
`check` / `clean` / `cleanall` / `help` / `showParams` / `showtime`。`atcheck`、
`log`、`loop`、`verify`、`smoke`、`burnseq`、`logcfg`、`flashlog`、`gui`
**不在当前树**（会 `No rule to make target`），这些能力用
`tools/flashtools/flash_cli/*.py`。两平台辅助程序对照与 `PATH ?=` 失效见
[`references/BUILD_ENTRY.md`](references/BUILD_ENTRY.md)。

## Windows 日志与判定

留日志一律 `cmd /c ".\build.bat all ... > gccout\build.log 2>&1"`（单字节）；
PowerShell 的 `>`/`Out-File`/`Tee-Object` 写 UTF-16LE 会让 L2 假失败，
`| Select-Object -First N` 会把 `$LASTEXITCODE` 变成 -1。
`make[1]: /bin/sh: Command not found` 一行是噪音，十几行是命令行赋值总长越线的致命故障。
完整实测、判定顺序与调用模板见 [`references/BUILD_ENTRY.md`](references/BUILD_ENTRY.md)；
写进文档/脚本的 `build.bat` 命令行由 `python .agents/tools/gates/build_guard.py --check` 扫描，超预算即 FAIL。

## 编译参数

`BUILD_MODE` 只有 `demo` / `app`（二值）；改开关必须 `all`（开关是 `-D`，`build` 的增量不跟踪）。
demo 段认 `HWDEMO_*_EN`，app 段要求至少一个 `APP_*_EN=y`；音频、MP3、模组↔底包、默认值与
`1/0` 特例等完整矩阵见 [`references/BUILD_SWITCHES.md`](references/BUILD_SWITCHES.md)。

## 产物（gccout/<工程名>/）

| 文件 | 说明 |
| --- | --- |
| `<工程>_<MODEM>_01.binpkg` | 底包 + 应用合包（整包烧录 `--type full`） |
| `<工程>_<MODEM>.bin` | 仅应用层包 |
| `<MODEMPKG>_base.binpkg` | 仅底包合包 |

日常迭代烧 `_01.binpkg`；底包未变时可 `flash.py <pkg> --type app`。

## 清理

```bash
make clean      # 清当前工程 gccout/<PROJECT>/
make cleanall   # 清空整个 gccout/
```

**迭代 `build`、改开关 `all`**：`all: clean build` 先清再全编（215 个 CC / 506 s），`build` 走
`-MMD` 增量（1 个 CC / 21.7 s）。开关是 `-D`，make 不跟踪它——改开关必须 `all`。

## 并发构建（强约束）

**同一个 checkout 不能同时跑两个 `all`**：`all` 会先 `clean` 掉 `gccout/<PROJECT>/`，
另一个构建正在写的对象/库/ELF 会被删，典型症状是：

- `defaultini.h` / `CONFIG_APP_BURN_*` 看起来没生成；
- `ar: unable to rename ... File exists`；
- `.pp`/`.o` 输出目录突然不存在；
- 链接打印了 `FLASH`/`RAM`，随后 `objcopy: input file ... is empty`。

构建前先确认没有别的 make：

```powershell
Get-CimInstance Win32_Process -Filter "Name='make.exe'" |
  Select-Object ProcessId,CreationDate,CommandLine
```

有就先等它结束（或换独立 `gccout`），再串行跑本工程。不要用“再跑一次”掩盖并发冲突；
先定位是谁在写同一个 `PROJECT`。

## 成功判据

退出码 0；日志开头 `Project is: <工程名>` 与参数一致，结尾
`Build end : Time-used <秒>.<毫秒>s`。耗时与体积随配置变化，不作为固定判据。
长构建：阶段变化即说明，长等待每 30–60 秒报进度；细节见 `references/BUILD_ENTRY.md`。

## 编译问题排查

逐现象对照表（18 项，含日志编码、目标名、开关优先级、路径/工具链等）见
[`references/BUILD_TROUBLESHOOT.md`](references/BUILD_TROUBLESHOOT.md)；
日志口令与长命令行根因见 [`references/BUILD_ENTRY.md`](references/BUILD_ENTRY.md)。

## Agent 契约（跨客户端通用）

- **沿用已确认参数**：先读取会话中的 `PROJECT` / `MODEM` / `MODEMPKG`；
  仅缺失且无法从权威配置推导时再问，不套默认 `app`，不让用户重复确认。
- **机器出口**：退出码 0；日志开头 `Project is: <工程名>`、结尾
  `Build end : Time-used N.NNNs`；产物落 `gccout/<工程>/`。
- **假信号**：修改了影响编译的头文件/配置却未重编对应对象时，exit 0 不足以证明生效；
  核对依赖与产物，确认依赖失效后再全清。无改动的增量构建不能仅因 `CC=0` 判失败。
- **卡住上报**：给「已排除项 + 下一步命令 + 需用户提供的唯一信息」。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。
> 产物自检走 `run_autotest.py --level artifact --build-log <log>`（缺 `--build-log` 静默 SKIP 两条 L2）。
