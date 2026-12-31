# LSDK 编译开关矩阵

> `lsdk-build` 的深度资料。随仓库演进更新；未实测项标注"未实测"。

## 全局编译变量（Makefile）

| 变量 | 默认 | 取值/说明 |
| --- | --- | --- |
| `PROJECT` | `app` | `examples/` 下目录名 |
| `MODEM` | `NT26FCNB60WNA` | 模组丝印型号 |
| `MODEMPKG` | 空 | 底包版本，须与模组匹配 |
| `BUILD_COMP_SECBOOT_EN` | 空 | 非空 = 启用安全启动 |
| `BUILD_COMP_OTA_EN` | `n` | `y`/`n` |
| `BUILD_MODE` | `demo` | 构建模式，**仅 `demo` / `app` 二值**，详见下节 |
| `BUILD_ENV` | 自动 | `windows` / `linux`，按 OS 自动判定 |
| `TOOLCHAIN` | `GCC` | 工具链名 |

产物命名：`BINNAME = <PROJECT>_<MODEM>`，输出到 `gccout/<PROJECT>/`。

## 构建模式：`BUILD_MODE=demo` 或 `app`（二值）

```bash
make all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A BUILD_MODE=demo [HWDEMO_*_EN=y]
make all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A BUILD_MODE=app  [APP_*_EN=y]
```

**这是二选一开关，不是连续参数。** 只有 `demo` 和 `app` 两个取值，没有
`release` 等其它值；留空或写其它值时两段分支都不进入（无用户层源码目录
参与编译），且编译期宏 `APP_BUILD_MODE` 回落为 `"unknown"`。

| 维度 | `BUILD_MODE=demo` | `BUILD_MODE=app` |
| --- | --- | --- |
| 作用 | 跑硬件/功能演示代码 | 跑产品应用代码 |
| 默认值 | **是**（`examples/<工程>/config` 里 `BUILD_MODE ?= demo`） | 须显式指定 |
| 源码目录 | `demo/src/<各 demo>/`，逐个显式加 `.o` | `app/src/` **通配编译**（`wildcard`）+ LVGL + GSENSOR |
| 生效的开关族 | `HWDEMO_*_EN`（含 ES8375 / 小智二选一；MP3 独立父开关） | `APP_*_EN`（`APP_BAJI_EN` 默认 `y`） |
| 硬约束 | 无 | **至少一个 `APP_*_EN=y`**，否则 `$(error BUILD_MODE=app requires at least one APP_*_EN=y)`；默认靠 `APP_BAJI_EN=y` 满足 |
| 顺带联动 | `APP_MENU_NEEDED=y` 会带入 `app_menu.o` / `app_time.o` | `APP_LOCATION_EN` → 自动打开 cJSON；`APP_SALARY_EN` → MP3 引擎；`APP_MP3_EN` → MP3 引擎 |
| LVGL | `BUILD_THPART_LVGL_ENABLE := y` | 同 |

关键差异（易踩坑）：

- `HWDEMO_AUDIO_ES8375_EN` / `HWDEMO_XIAOZHI_EN` / `HWDEMO_MP3_EN` /
  `HWDEMO_MP3_HEADLESS_EN` 这些音频开关**只在 `demo` 段处理**，
  `BUILD_MODE=app` 时写它们不生效（app 段只在 `HWDEMO_GNSS_EN` /
  `HWDEMO_LOCATION_EN` / `HWDEMO_SALARY_CALCULATOR_EN` / `HWDEMO_MP3_EN` 上分支）。
- 想往 `app/src/` 丢文件即编译，必须 `BUILD_MODE=app`；`demo` 模式要显式加
  `.o` 到 Makefile（改存量，需评审）。
- 两种模式的产物体积差异大：`BUILD_MODE=app` 约 2.24 MB、
  `BUILD_MODE=demo` 约 2.56 MB（实测，见 `tests/docs/SUMMARY.md` §3）。
- 编译期宏 `APP_BUILD_GIT_SHORT` / `APP_BUILD_PROJECT` / `APP_BUILD_MODE`
  由 Makefile 注入，可用于日志里区分固件是哪一模式、哪个提交编出来的。

## 音频演示开关（仅 `BUILD_MODE=demo` 生效）

### ES8375 板载示例：二选一

| 开关 | 生成的 demo | 日志前缀 | AT+TONEVOL |
| --- | --- | --- | --- |
| `HWDEMO_XIAOZHI_EN=y` | 小智语音（高优先级） | `[xiaozhi]` | 不注册 |
| `HWDEMO_AUDIO_ES8375_EN=y` | `demo_audio_es8375`（低优先级） | `[tone-1khz]` | **注册** |

### 声音 demo 形态：`HWDEMO_AUDIO_MODE`

| 取值 | 行为 | 日志 | 状态 |
| --- | --- | --- | --- |
| `tone`（默认） | 循环播放内嵌 1 kHz 正弦 PCM | `mode=tone asset=1khz len=32000` | 已真机验证 |
| `record` | 麦克风录一段 → 扬声器放一遍 → 再录 | `mode=record buf=1280` | 实验性，未验收 |

- 其它取值在 Makefile 解析期 `$(error)`（不静默退回 `tone`）；
- 只在本 demo 的 else 分支生效，被 `HWDEMO_XIAOZHI_EN` 抢占时静默忽略；
- `HWDEMO_ATCMD_EN=n` 或 `HWDEMO_ATCMD_TONE_EN=n` 只让 `AT+TONEVOL` 与其
  `_at.o` 消失，**单音照播**（表项由 `demo_atcmd` 持有）。

### MP3：独立父开关

| 开关 | 生成的 demo | 日志前缀 | 说明 |
| --- | --- | --- | --- |
| `HWDEMO_MP3_EN=y` | LVGL 播放器 | `[demo_mp3]` | 默认形态 |
| `HWDEMO_MP3_HEADLESS_EN=y` | headless 循环播放 | `[demo_mp3]` | 隐式打开 MP3；无 LVGL 页面 |

规则：

- 两个 ES8375 开关同时存在时取 XIAOZHI，其余被忽略；MP3 不参与这个二选一；
- `HWDEMO_AUDIO_MODE` 只改形态不改开关：`record` 仍是同一个 `_EN` 开关、
  同一个入口线程，日志前缀也仍是 `[tone-1khz]`（看 `mode=` 区分）；
- `HWDEMO_MP3_HEADLESS_EN=y` 与 `HWDEMO_AUDIO_ES8375_EN=y` / salary / sleep
  同时开会在 Makefile 解析期 `$(error)`；
- 旧 `HWDEMO_MP3_STANDALONE_EN` 已移除，传入 `=y` 会 fail-fast；
- `AT+TONEVOL` 命令**仅 tone 专用包注册**——对 xiaozhi 等非 tone 构建
  `AT+TONEVOL?` 返回 `ERROR`，这是预期行为，不是缺陷；
- 切换开关后必须 `make all` 全清重编；
- 验证 tone 包的黄金日志标记（来自闭环实测）：
  `AudioInit ret=0 len=32000`、`volume=50 sw ret=0 codec ret=0`（默认音量 50，
  2026-10-21 由 100 下调）、`loop=N play ret=0`（N 递增）。

## 模组 ↔ 底包速查

| MODEM | MODEMPKG |
| --- | --- |
| NT26FCNB60WNA / NT26FCNB30WNA | F6B_A |
| NT26F6D0 / NT26F7D0 | F6D_A |
| NT26FCNB70WNA | F7B_A |
| NT26K2B1 / NT26K2B3 | K2B_A |
| NT26K2E0 | K2E_A |
| NT26F6C0 | F6C_A |
| NT26F9D0（L_CT4IT02_1698W） | F9D_A |

`components/basePkg/` 下按底包版本分子目录，只读参考。

## 编译期决定的端口/日志行为

`config/default.ini`（`[AT]` 段）在编译期决定日志出口：

- `appLogPort=0`：日志走 USB AT 口（默认，与 AT 响应复用同一口）；
- `uart2At=1` + `appLogPort=1`：日志走 UART2；
- `appLogPort=3`：系统接口输出，需 EPAT 工具查看；
- `logPortSel`：unilog 输出口选择（0=USB，1=UART）。

改这些项需要重新编译并烧录才生效。

## Windows 命令行两件易踩的事

### `=1` / `=0` 只有两个开关认

工程 `Makefile` 在 `include config` 之后做了一次归一化（`1 -> y`、`0 -> n`），
但**只覆盖两个显示开关**：

```make
ifeq ($(HWDEMO_LCD_LOGO_EN),1)
override HWDEMO_LCD_LOGO_EN := y
else ifeq ($(HWDEMO_LCD_LOGO_EN),0)
override HWDEMO_LCD_LOGO_EN := n
endif
ifeq ($(HWDEMO_BOOT_GIF_EN),1)
override HWDEMO_BOOT_GIF_EN := y
else ifeq ($(HWDEMO_BOOT_GIF_EN),0)
override HWDEMO_BOOT_GIF_EN := n
endif
```

其余 `HWDEMO_*_EN` / `APP_*_EN` 都在 `ifeq ($(X),y)` 上分支，写 `=1` 会
**既不报错也不生效**（dry-run 里目标 `.o` 计数为 0）。写 `=1` 前先确认是不是
这两个开关之一。

### `APP_BUILD_GIT_SHORT` 为什么常是 `unknown`

工程 Makefile 用 `APP_BUILD_GIT_SHORT ?= $(strip $(shell git rev-parse --short HEAD 2>/dev/null))`
取提交号，取不到就 `:= unknown`；最终以 `-DAPP_BUILD_GIT_SHORT=\"...\"` 进编译。
精简 msys 环境下 `$(shell ...)` 偶发失败，表现是构建日志里一行
`make[1]: /bin/sh: Command not found` + 固件里提交号 `unknown`。需要可追溯时
显式传：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A `
    BUILD_MODE=demo HWDEMO_BOOT_GIF_EN=y APP_BUILD_GIT_SHORT=<git short>
```

显式传入不仅让提交号可信，实测还能让那行噪音一并消失（见 `SKILL.md`
实测记录）。注意它**不改变**构建结果，只影响可追溯性。
