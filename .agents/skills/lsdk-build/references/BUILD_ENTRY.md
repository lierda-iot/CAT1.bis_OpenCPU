# 构建入口：Linux 与 Windows 的差异

本 SDK 两平台都能编译，但**入口不同、工具链来源不同**。把两者混用是本仓库
"编译不了"误判的头号来源：Windows 裸 shell 里没有 `make`，而 `make` 只由
`build.bat` 注入。

## 一张表

| 维度 | Windows | Linux |
| --- | --- | --- |
| 编译入口 | 仓库根 `build.bat`（或 `build.bat -C <子目录> <目标>`） | `make` |
| make 从哪来 | 仓库自带 `tools/msys64/usr/bin/make.exe`，**只有 `build.bat` 会把它加进 PATH** | 系统 `make`（`apt install make`） |
| 裸 shell 里的 `make` | **通常不在 PATH**，属正常状态 | 在 PATH |
| ARM gcc | `tools/toolchain/gcc-arm-none-eabi-windows.7z`，首次编译用自带 `tools/7z/7z.exe` 解压 | `gcc-arm-none-eabi-linux.tar.bz2.part*`，首次编译 `cat` 拼接后 `tar -xj` 解压 |
| 构建辅助程序 | `fcelf.exe`、`ecsecure.exe`、`defaultCfg.exe`、`ioResource.exe`、`create_ota_package.exe`、`lfsutil.exe` | 同名无后缀 ELF，仓库已带 |
| 7z | 仓库自带 `tools/7z/7z.exe` | 系统 `7z` |
| PATH 分隔符 | `;` | `:`（`rules/Makefile`（第 13 行） 写的是 `;`，只对 Windows 成立） |
| 烧录 | 支持 | **不支持**，只能编译 |
| 平台判定 | `ifeq ($(OS),Windows_NT)` → `BUILD_ENV := windows` | 否则 `BUILD_ENV := linux` |

`rules/Makefile.tools` 按 `BUILD_ENV` 在 `.exe` 与无后缀程序之间切换；
`CROSS_COMPILE` 是绝对路径 `$(GCC_PATH)/bin/arm-none-eabi-`，与 PATH 无关——
所以"编译器不在 PATH"从来不是阻塞理由。

## `rules/Makefile`（第 13 行） 为什么救不了裸 shell

```make
PATH ?= $(TOP)/tools/msys64/usr/bin;$(PATH)
```

两个独立原因：

1. `?=` 只在变量**未定义**时生效，而 `PATH` 由环境提供（`$(origin PATH)` 实测为
   `environment`），这行永远不生效；
2. 没有 `export`，即便生效也只影响 make 自身展开，不进子进程环境。

结论：**Windows 上必须由 `build.bat` 启动**，没有"先激活环境、再直接 make"这条路。

## 实测（2026-11-02，Windows 10 + PowerShell 5.1）

| 命令 | 结果 |
| --- | --- |
| `Get-Command make` / `gcc` / `arm-none-eabi-gcc` / `sh` | 全部 not found（`bash` 只命中 WSL 的 `system32\bash.exe`，且不可用） |
| `make all PROJECT=…` | exit 1，`'make' is not recognized …` |
| `.\build.bat help` | exit 0 |
| `cmd /c ".\build.bat help > log 2>&1"` | exit 0，日志单字节 |
| `.\build.bat -C examples\<工程>\tests host-test` | 进入真实配方，`-C` 转交可用 |
| `.\build.bat -n atcheck`（同样试过 log / loop / verify / smoke / burnseq / logcfg / flashlog / gui） | exit 2，`No rule to make target` |

绝对路径的二进制能直接跑：`tools/msys64/usr/bin/make.exe`（GNU Make 4.2.1）、
`tools/toolchain/gcc/bin/arm-none-eabi-gcc.exe`（10.2.1 20201103）。**"PATH 里
没有"不等于"机器上没有"**，更不等于"出不了固件"。

## 目标名以当前 Makefile 为准

根 `Makefile` 现有目标：`all`、`build`、`burn`、`check`、`clean`、`cleanall`、
`help`、`showParams`、`showtime`（内部另有 `_build_core`、`_checkGcc_`、
`_packPythonTools_`）。

`atcheck` / `log` / `loop` / `verify` / `smoke` / `burnseq` / `logcfg` /
`flashlog` / `gui` **不属于当前树**（旧提交里曾有过，现行 Makefile 已无），
写出来只会得到 `No rule to make target`。这些能力一律用
`tools/flashtools/flash_cli/*.py` 直接调。

宿主持测目标在子目录 `examples/<工程>/tests/Makefile`：`host-test`、
`host-test-smoke`、`list-tests`，用 `-C` 转交（Windows 上仍走 `build.bat`）。

## Windows 构建日志与退出码（原 SKILL.md 正文，实测记录）

`build.bat` 只做两件事：`set PATH=%~dp0tools/msys64/usr/bin;%PATH%` 与
`make.exe %*`。所以**经由 `build.bat` 启动**（msys 的 bin 由它放进 PATH），
不要覆盖 `SHELL`：改 `SHELL=` 只会把噪音里的 `/bin/sh` 换成你写的路径，
现象不动。

| 写法 | 判定 |
| --- | --- |
| `.\build.bat all PROJECT=... MODEM=... MODEMPKG=... BUILD_MODE=demo` | 正确，退出码可信 |
| `cmd /c ".\build.bat all ... > gccout\build.log 2>&1"` | 正确，日志为**单字节**，可直接喂自动测试 |
| `.\build.bat all ... > build.log`（PowerShell 重定向） | 日志变 **UTF-16LE（`FF FE` BOM）**，L2 用例会假失败 |
| `... 2>&1 \| Tee-Object -FilePath x.log` | 同上，UTF-16LE |
| `... 2>&1 \| Select-Object -First 3` | **`$LASTEXITCODE` 变 -1**，退出码不可信 |

- 要留构建日志一律 `cmd /c "... > 文件 2>&1"`，不要用 PowerShell 的 `>`、
  `Out-File`、`Tee-Object`；已存成 UTF-16 的日志转码后复用即可，不必重编。
- 截取日志要先整段落盘再 `Select-String`；管道接 `-First` 会提前掐断进程、
  污染退出码（`-Last` / `Tee-Object` / `Out-Null` 不污染）。

### `/bin/sh: Command not found` 怎么读

精简 msys 树里 `/bin` 未真实挂载（`SHELL=/bin/sh` 靠隐式别名），子 make 里
出现一行 **`make[1]: /bin/sh: Command not found`** 属常见现象，配方本身照常执行。
这是**噪音**（配方照常执行），但它说明某次 `$(shell ...)` 没跑成：实测它与
`APP_BUILD_GIT_SHORT` 回落成 `unknown` 成对出现（3/3 一致；工程 Makefile 用
`$(shell git rev-parse --short HEAD 2>/dev/null)` 取提交号，取不到就给
`unknown`）。也就是说构建能成，只是固件里的提交号不可追溯：

```powershell
# 需要可追溯的提交号就显式传入（覆盖 Makefile 的 ?=，同时消除那行噪音）
.\build.bat all PROJECT=L_CT4IT02_1698W `
    BUILD_MODE=demo HWDEMO_BOOT_GIF_EN=y APP_BUILD_GIT_SHORT=<git short>
```

判定成功用三件套，不看单独一行噪音：

1. 本次构建进程退出码为 0，日志工程与参数正确；
2. 预期 `.bin` / `.binpkg` 确属本次目标，所改源码/资源确已生效；有改动时核对相关对象重编或完整资源校验；
3. 日志末尾有 `Build end : Time-used N.NNNs`。相同输入的产物哈希可以不变，无改动增量的 `CC=0` 不能单独判失败。

### 噪音 vs 真故障：一行是噪音，十几行是致命

同样是 `/bin/sh: Command not found`，**行数是分水岭**（2026-11-03 实测，
`-n` 干跑即可复现，不必等整轮编译）：

| 噪音行数 | 含义 | 后续现象 |
| --- | --- | --- |
| 1 行 | 个别 `$(shell ...)` 没跑成 | 编译照常完成，`Build end` 出现 |
| 16–17 行 | 子 make **彻底无法 fork 配方 shell** | `components/basePkg/Makefile` 的 `grep/sed/printf` 查询全空 → `CONFIG_APP_BURN_ADDR` / `CONFIG_APP_BURN_SIZE` / `CONFIG_APP_DEFAULT_FS_END_ADDR` 未定义 → `mem_map.h` 报 3 个 `undeclared` → `make: *** [Makefile:96: _build_core] Error 2` |

**根因是命令行赋值太长**，不是 `SHELL`、不是并发、也不是环境块。make 把每个
命令行赋值（`KEY=VAL`）经 `MAKEFLAGS` 原样传给子 make，子 make 再拿去拼配方
命令行；总长越过约 180–190 字符后 msys `fork/exec` 开始失败，而 make 每次失败
只打一行 `Command not found` 就继续。同一台机器、同一棵树、只改长度的实测：

| 除 4 个标识外的额外赋值总长 | 噪音 | 结果 |
| --- | --- | --- |
| 0（即便单条写 154 字符的无关变量） | 1 | 正常出固件 |
| 素材路径 ≤72 字符 | 1 | 正常出固件 |
| `BOOT_ASSET_TAG=<sha256>` + 95 字符 header 路径 | 16 | `CONFIG_APP_*` 缺失，编译失败 |

触发条件是**总长**，与变量名无关：`BOOT_ASSET_TAG=<sha256>`（79 字符）单独
已接近临界，再叠 `LCD_LOGO_ASSET_HEADER=out/logo-assets/<sha256>/asset.h`
必然越线。`PROJECT` / `MODEM` / `MODEMPKG` / `BUILD_MODE` 四个短赋值不受影响。

**正确姿势：开关走环境变量，命令行只留 4 个标识赋值**（与
`docs/OpenCPU接口文档.md` 的结论一致）：

```powershell
$env:BOOT_ASSET_TAG        = '<sha256>'
$env:HWDEMO_LCD_LOGO_EN    = '1'
$env:HWDEMO_BOOT_GIF_EN    = '0'
$env:LCD_LOGO_ASSET_HEADER = 'out/logo-assets/<sha256>/asset.h'
.\build.bat all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo
```

`tools/flashtools/flash_cli/logo_show.py` 的 `windows_build_command()` /
`windows_build_environment()` 已按此实现，并用单测把命令行长度钉在 150 字符
以下；把素材路径塞回命令行就会重现这个失败。

**文档层的防复现**：`python .agents/tools/gates/build_guard.py --check` 扫描全仓（tracked +
新增文件）里出现的每一条 `build.bat` 命令行，把除 4 个标识外的赋值加起来，
超过 176 字节即 FAIL 并列出该搬到环境变量的变量名；已挂进
`python .agents/tools/gates/check_all.py`（关卡名 `build command lines`），也进 L0 静态关卡。
最长的那条命令永远不会被执行——它只会被复制。

### `=1` / `=0` 只对两个开关成立

`HWDEMO_LCD_LOGO_EN` 与 `HWDEMO_BOOT_GIF_EN` 在工程 Makefile 里做了
`1 -> y`、`0 -> n` 归一化，其余 `HWDEMO_*_EN` **只认 `y`**：写 `=1` 既不报错
也不生效（dry-run 里目标 `.o` 计数为 0）。非这两个开关一律写 `=y`。

## Linux 侧注意事项

- 依赖只有系统 `make` 与 `7z`：`sudo apt update && sudo apt install -y make 7z
  lib32z1 lib32stdc++6`。
- 首次编译把 `gcc-arm-none-eabi-linux.tar.bz2.part*` 三段 `cat` 起来再
  `tar -xj` 解压到 `tools/toolchain/gcc/`，磁盘要留够（> 5 GB）。
- 仓库里的无后缀辅助程序是 32 位 x86（`fcelf`、`ecsecure`）与 64 位 x86
  （`lfsutil`、`defaultCfg`、`ioResource`、`create_ota_package`）ELF，
  **不是 ARM 二进制**；在 arm64 主机上需要 x86 兼容层，缺失时编译会在
  这些工具处报 `Exec format error`，不是 C 代码错误。
- 烧录不支持：`flash.py` 依赖 vendor 的 `FlashToolCLI.exe`。Linux 只能编到
  `gccout/<工程>/*.binpkg`，再拿到 Windows 上烧。

## 增量与全量：实测（2026-11-24，本仓）

同一份改动（改 `demo_progress_bar_ui.c` 里一个 UI 常量）用两个目标各编一次：

| 目标 | 实际行为 | 重编的 CC | 挂钟耗时 |
| --- | --- | --- | --- |
| `build.bat all` | `all: clean build` —— 先 `rm -rf gccout/<工程>` 再全编 | **215** | **506 s** |
| `build.bat build` | `check showParams _build_core showtime`，make 按 `-MMD` 依赖增量 | **1** | **21.7 s** |

两者都生成 `binpkg`，产物等价；差别只是要不要先清。**只改 `.c` / `.h` 用 `build`，快 23 倍。**

两条边界，都是实测过的坑：

1. **改开关必须 `all`**：`HWDEMO_*_EN` / `APP_*_EN` / `HWDEMO_PROGRESS_BAR_STEP` 这类值是 `-D`，
   make 不把编译选项记进依赖，`build` 会把旧 `.o` 直接链接——固件里还是旧行为，而 exit 0。
2. **什么都不改时 `all` 照样 215 个 CC / 506 s**：`all` 名字里没有"增量"的意思，别用它做冒烟。

顺带一条给 vibe coding 的推论：**改文案/颜色/尺寸/布局 = 21.7 s 的循环，改开关 = 8.5 分钟。**
许愿式迭代要把"调外观"和"调开关"分开问，否则用户每提一句细节都要等一个全量。

## 过程日志与只读快照

启动时说明增量或全量及选择依据，优先沿用已验证的增量入口；不要因等待、单行 MSYS 噪音或设备重连而全清。构建仍在运行时只轮询同一会话。阶段变化立即反馈，长等待每 30–60 秒简述阶段、已用时和最近可观察变化；没有新输出时明确说明仍在等待，不编造完成率或剩余时间。

完整输出留作排障，用户只看编译、链接、打包等阶段摘要，普通 CC/AR 文件名与重复警告不逐行转述。LVGL 动画/时间线文件是在编译 SDK 既有组件，不称作“安装动画软件”。真实错误报告首个有效原因及日志入口。

手动构建已将日志持续写盘时，可用以下只读快照；统一入口若缓冲到结束才落阶段日志，应读取运行会话或启动时捕获的外层日志，不能因阶段日志尚未出现而判定停滞：

```powershell
python .agents/skills/lsdk-build/scripts/build_progress.py `
  --log gccout/build.log --artifact-dir gccout/L_CT4IT02_1698W --once
```

快照提供日志中的 `stage`、`CC` 计数、链接/打包步骤。它无法取得构建进程退出码，产物筛选也以监测启动时间为准，晚于构建才启动可能看不到已生成的产物。因此 `complete`、退出码 0 或 1 均不能代替实际构建裁决。观察用 `--once`；持续监测设置有界 `--timeout`，发现真实报错后转入诊断，不无限等待。计数不代表总工作量或百分比，不为让快照变绿而重编。

## 首编三查（新机器第一次编译前）

2026-11-19 一台新 Windows 机器从 `git clone` 到编译成功，卡住的都不是 SDK 逻辑，
而是下面三件事；它们各自伪装成"仓库缺件 / 工具链坏"。

### 1. 板卡版本 → MODEM / MODEMPKG

`L_CT4IT02_1698W` 有 V01/V02 两个硬件版本，模组与底包必须成对：

| 板卡版本 | MODEM | MODEMPKG |
| --- | --- | --- |
| V01 | `NT26F9D0` | `F9D_A` |
| V02 | `NT26F8D0` | `F8D_A` |

看板卡/模组丝印或问用户；确认不了先问，不要照抄文档示例里的 V01 参数。
不传 `MODEM`/`MODEMPKG`/`HW_V02` 时默认 V02（`NT26F8D0`/`F8D_A`）；
V01（`NT26F9D0`/`F9D_A`）只做内部验证，必须显式 `HW_V02=0`，F9D_A 不对外发布。
按错版本编出的包烧到另一版板子上不匹配（实测：F9D 包烧 V02 板）。

### 2. 仓库路径要短

- 实测（2026-11-19）：85 字符的检出路径下 gcc 的依赖文件（`.d`）路径畸形，
  编译必失败；同一份代码换到盘符根下的短目录即通过。
- 做法：检出放短目录，别放在多层嵌套的项目目录里。环境自检脚本的
  `checkout path length` 项超过 70 字符会 WARN，提前给出这条。

### 3. gcc 是懒解压

- 仓库只带 `tools/toolchain/gcc-arm-none-eabi-windows.7z`，`build.bat all` 的
  `check` 阶段才解压到 `tools/toolchain/gcc/`。
- 判据：`tools/toolchain/gcc/bin/arm-none-eabi-gcc.exe` 存在。
- 编译仍报 `arm-none-eabi-gcc: not found` 时手动解压：

  ```powershell
  tools\7z\7z.exe x -y tools\toolchain\gcc-arm-none-eabi-windows.7z -o tools\toolchain
  ```

- 不要因为目录空就重解压整套 `tools/msys64`，也不要判定"本机不能编译"。

### 现象 → 处置

| 现象 | 真因 | 处置 |
| --- | --- | --- |
| gcc 报依赖文件/`.d` 路径畸形 | 检出路径过长 | 换短路径重新检出/重编 |
| `arm-none-eabi-gcc: not found` | gcc 未解压 | 跑一次 `build.bat all`，或按 §3 手动解压 |
| 烧到 V02 板异常 / `ATI` 显示另一底包 | `MODEM`/`MODEMPKG` 用了 V01 参数 | 换 `NT26F8D0`/`F8D_A` 全清重编重烧 |
