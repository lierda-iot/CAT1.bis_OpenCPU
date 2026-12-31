# L_CT4IT02_1698W autotest（自动测试线）

`examples/L_CT4IT02_1698W/tests/autotest/` 是工程级自动测试线的编排入口；分层定义、
参数与报告格式以 `run_autotest.py --help` 与本文件为准。
设计上采用 host 测试 + 契约测试 + 失败分类三件套的组织方式。

**当前进度（路线图 P1+P2+P3，2026-10-15）**：无硬件三层（L0/L1/L2）+ L3 硬件在环均已落地；
`--level full --with-burn` 对在线模组实测全绿（退出码 0），三类失败（端口被占用 / 模组拔出 /
错固件）经 `verify_failure_class.py` 验证分别归到 `env_error` / `test_fail`。本目录全部为新增
文件，未改动任何已跟踪的仓库内容。

## 交付前门禁（Definition of Done）

改动代码后，按改动类型跑对应的门禁（交付前自检清单）：

| 改动类型 | 必须跑 | 通过标准 |
| --- | --- | --- |
| 任意 demo/config/Makefile 改动 | `--level smoke`（无硬件） | 退出码 0 |
| 改动 `demo_audio_es8375` 或 AT 命令 | `--level full`（接模组，burn 除外） | 退出码 0 |
| 改动 `demo_battery` / 新增端口模型项 | `--level full`（接模组，burn 除外）；无硬件时至少 `--level host` + `--level artifact --build-log <log>` | 退出码 0，且 `hil_battery_adc` 为 pass（非 skip：skip 说明烧的是未开该开关的固件） |
| 新增 AT 命令 / 编译开关 / 端口模型项 | 同步新增对应 L0 契约用例 | 新用例 pass 且无推演断言 |

- 任何断言都必须能溯源到闭环文档的实测黄金样本；新增用例不接受推演断言。
- 交付前 `git status` 自查：除新增 untracked 外不应出现新的 `M` 条目。

## 快速开始

```bash
# 提交前冒烟门（无硬件；本机无宿主 gcc 时 L1 报环境错误，退出码 2）
python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level smoke

# 分层执行
python .../run_autotest.py --level static     # 仅 L0 契约断言（秒级）
python .../run_autotest.py --level host       # L0 + L1：Unity 宿主持久单测 + PC 模拟器闭环（需宿主 gcc）
python .../run_autotest.py --level artifact   # L0 + L2 产物自检（需 gccout 产物）

# 硬件在环全量门（需模组在线；L0 + L2 + L3，约 90s）
python .../run_autotest.py --level full
# 追加烧录用例（写 Flash，全量、不带 --erase；burn 后自动验证模组重新枚举）
# --ack-burn 显式确认本次烧录（硬件授权门）；缺省仍可跑但记录 warn
python .../run_autotest.py --level full --with-burn --ack-burn [--pkg f.binpkg] [--port COMx]

# L1 sanitizer 可选模式（ASan/UBSan，需宿主编译器支持）
python .../run_autotest.py --level host --sanitize

# 归档时脱敏（COM 号/绝对路径/hostname → 描述/相对路径/<scrubbed>）
python .../run_autotest.py --level full --scrub

# 失败分类自检（需模组在线；验证 拔线/占用/错固件 三场景的归类）
python .../verify_failure_class.py

# 带构建日志时启用 L2 的尺寸增长与 Build end 检查
python .../run_autotest.py --level artifact --build-log build.log
```

## 层级与用例

| 层 | 用例 | 判定依据 |
| --- | --- | --- |
| L0 契约/静态 | `l0_build_mode_two_values`、`l0_build_mode_app_guard`、`l0_build_mode_source_dirs` | `BUILD_MODE` 二值契约（`demo` 默认 / `app`）、`app` 模式 `APP_*_EN=y` 硬闸、`app/src` 通配与音频开关各自归属的分支 |
| L0 契约/静态 | `l0_atcmd_tonevol_registered`、`l0_atcmd_name_consistent`、`l0_atcmd_rejects_out_of_range`、`l0_atcmd_init_called`、`l0_atcmd_switch_guard`、`l0_es8375_switch_default`、`l0_es8375_three_way_priority`、`l0_port_model_preconditions`、`l0_doc_strings_in_source`、`l0_atcmd_read_branch`、`l0_atcmd_test_branch`、`l0_atcmd_set_rejects_nonnumeric`、`l0_atcmd_default_branch_errors`、`l0_tone_core_seam_shared`、`l0_atcmd_range_bound_matches_core` | 闭环文档 §3.1/§3.2/§5.1/§6.2/§6.3 实测黄金样本 |
| L0 契约/静态 | `l0_battery_adc_switch_default`、`l0_battery_adc_makefile_wiring`、`l0_battery_adc_core_seam_and_task`、`l0_battery_adc_host_test_registered`、`l0_battery_adc_log_arg_budget`、`l0_battery_adc_src_switch`、`l0_battery_adc_atcmd_switch`、`l0_battery_adc_div_switch` | `HWDEMO_BATTERY_ADC_EN` 默认值与 demo 段挂载（`.o`/`-I`/`-D`，且不泄漏到 app 段）、core seam 存在且被胶水层 include、任务恰好注册一次、L1 宿主测试已登记、`liot_trace` ≤4 动态参数（含 AT 模块）、采样源选择器 `HWDEMO_BATTERY_ADC_SRC` 默认 `vbat` 且两个 `-D` 都在 demo 段、`AT+BATSRC` 的 read/test/set 分支（`vbat`/`aio`/`bypass`）+ 走 core 解析 + 只注册一次且不与 tone/MP3 抢 AT 表、分压比开关 `HWDEMO_BATTERY_ADC_DIV_NUM/DEN` 从 config 经 `-D` 进 core 默认配置、且满电引脚电压仍在 BYPASS 1.6 V 内 |
| L0 契约/静态 | `l0_boot_splash_switch_default`、`l0_boot_splash_makefile_wiring`、`l0_boot_splash_core_seam_and_task`、`l0_boot_splash_asset_incbin`、`l0_boot_splash_no_lvgl_dependency`、`l0_boot_splash_log_arg_budget`、`l0_boot_splash_host_test_registered`、`l0_boot_splash_no_legacy_switches`、`l0_boot_asset_overrides` | 合并后的开机显示单一开关 `HWDEMO_BOOT_SPLASH_EN` + `MODE=gif|static`：config 默认值、demo 段唯一挂载块（3 个基础 `.o` + 仅 gif 的 `_gif.o` + `-I`/`-D`/`-Wa,-I$(TOP)`/非法 MODE `$(error)`）、core seam 与 16 KB 任务注册、GIF 与 259200 B 整帧两条 `.incbin` 默认路径及双边界符号、零 LVGL（去注释扫描）、`[boot-splash]` 前缀与 `liot_trace` ≤4 动态参数、L1 `splash` 模块登记（三件套）、旧开关 `HWDEMO_BOOT_GIF_EN`/`HWDEMO_LCD_LOGO_EN` 在 config/Makefile/`0demo_main.c` 零残留 |
| L0 契约/静态 | `l0_extflash_switch_default`、`l0_extflash_makefile_wiring`、`l0_extflash_single_entry`、`l0_extflash_core_seam_and_host_test`、`l0_extflash_log_arg_budget`、`l0_extflash_flash_region_exclusive` | 合并后的单一开关 `HWDEMO_EXTFLASH_EN` + `MODE=raw\|fs`：config 默认值（`EN=n` / `MODE=raw` / 两个旧开关 `n`）与睡眠互斥检查只认新名、demo 段唯一挂载块（管理器的 `.o`/`-I` 无条件 + demo `.o` 一处 + `-DDEMO_EXTFLASH_MODE_FS` 仅 fs 分支 + 4 条无逗号 `$(error)` + 旧开关归一化块必须排在睡眠检查之前）、`0demo_main.c` 恰好一次注册 10240 B 任务且模块内两种形态各自一段 `#ifdef`、core seam 无厂商头且 L1 `extflash` 三件套齐备、`[demo_extflash]` 前缀与 `liot_trace` ≤4 参数（含禁用 `%02X` 批量）、fs 窗口等于照片库 `BAJI_FLASH_LFS_BASE` 且 raw 窗口止于 fs 基址之下并有构造期互斥与格式化前 WARN |
| L0 契约/静态 | `l0_pomodoro_switch_and_mount` | `HWDEMO_POMODORO_EN` 默认 n；demo 段挂载 `demo_pomodoro_core.o` + `demo_pomodoro_ui.o` + `ui_touch.o` + `ui_swipe.o`、共享 UI 过滤与睡眠互斥、`MODULE_MAP` 登记、`list-tests` 与 `RUN_TEST` 一致、`0demo_main.c` 16 KiB 任务恰好下发一次 |
| L1 PC 闭环 | `l1_host_sim` | 编 `sim/build/sim.exe`，再跑 `screens.py --check`（六屏的屏名/控件数/label/盒子）与 `baselines.py --check`（八张基线）。无 gcc 是环境错误（exit 2），检查失败是测试失败（exit 3）；无 SDL2 **不 skip**，`build.py` 会落 headless 后端。2026-11-28 实测 `--level host`：`pass (9437 ms)` |
| L1 宿主持久单测 | `l1_host_unity` | 转调 `make -C examples/L_CT4IT02_1698W/tests host-test[-smoke]`（15 模块 71 用例；audio_es8375（原 tone_1khz）由 2 增至 8） |
| L2 产物自检 | `l2_bin_strings`、`l2_map_symbols`、`l2_pkg_size_budget`、`l2_resource_budget`、`l2_build_end_marker`、`l2_bin_at_ready_banner`、`l2_boot_splash_payload` | 闭环文档 §3.3/§3.5/§6.2/§8；`bin_strings`/`map_symbols`/`at_ready_banner` 先按 `.map` 判断本镜像链入了哪些 demo，只断言其黄金串（battery-only 构建不再误判 tone 串缺失）；demo 组现含 `pomodoro`（`[pomodoro]`、`phase=%s total=%u cycles=%u`、两条 UI 串、`demo_pomodoro_ui.o`/`demo_pomodoro_core.o`）；`l2_boot_splash_payload` 按 `.map` 判定 gif/static，分别校验默认 GIF 完整载荷或 259200 B 整帧（sha256 锁定）以及 `tag=` 与覆盖钩子 |
| L3 硬件在环 | `hil_port_model`、`hil_at_identity`、`hil_boot_log`、`hil_battery_adc`、`hil_battery_atcmd`、`hil_boot_splash`、`hil_tonevol_matrix`、`hil_burn_full`（默认 skip，`--with-burn` 启用） | 闭环文档 §6，需模组在线；`hil_boot_splash` 按 `mode=` 分支：static 断 `frame=360x360 bytes=259200` / `painted=1 bytes=259200 err=0` / `tag=`，gif 断 ≥2 轮递增 `loop=`、`write_err=0` 与 `tag=` |

2026-11-30 扩充（`demo_pomodoro` 接入 + V01 真机验证）：

- L0 新增 `l0_pomodoro_switch_and_mount`：默认 n、`core`/页面/`ui_touch`/`ui_swipe`
  挂载、共享 UI 过滤、睡眠互斥、`MODULE_MAP`、`list-tests`==`RUN_TEST`、16 KiB 任务；
- L2 `l2_bin_strings` / `l2_map_symbols` / `l2_bin_at_ready_banner` 的 demo 组增加
  `pomodoro`，按 `.map` 判定后只断言 `[pomodoro]`、格式串与两个对象；
- V01 真机：`all` 编译 508.3 s、整包 `--verify --post-check` 退出 0、启动日志
  `ready phase=FOCUS total=1500 cycles=4`；短按 RUNNING/PAUSED、长按回 READY 25:00、
  点按、左滑到 SHORT BREAK 05:00 均目视确认；25 分钟完整阶段与长休仍 **NOT RUN**。

2026-11-23 扩充（开机显示合并为 `demo_boot_splash`，替代 `demo_lcd_logo` + `demo_boot_gif`）：

- 旧 11 个 L0 用例（5 个 `l0_lcd_logo_*` + 6 个 `l0_boot_gif_*`）合并为 8 个
  `l0_boot_splash_*`：开关默认值、Makefile 唯一挂载块、core seam 与 16 KB 任务、
  GIF/整帧 `.incbin` 两条默认路径与双边界符号、零 LVGL、`[boot-splash]` 日志预算、
  L1 `splash` 模块登记、旧开关零残留；`WIRING_GOLDEN_FEATURE` 改为
  `demo_boot_splash`；
- `l0_boot_asset_overrides` 改为新模块路径：默认 GIF（Lierda/Nordic）与
  259200 B 整帧（sha256 `dc5295dc…be18af`）、`BOOT_SPLASH_ASSET`/`BOOT_ASSET_TAG`
  覆盖钩子、`HWDEMO_BOOT_SPLASH_EN` 数字别名、`FORCE_BOOT_ASSET` 强制重建；
- L2 `l2_boot_gif_payload` → `l2_boot_splash_payload`：按 `.map` 判定 gif/static，
  gif 校验默认 GIF 完整载荷，static 校验 259200 B 整帧与 sha256；同时断言
  `tag=` 与 Makefile 覆盖 `-D`；
- L3 `hil_lcd_logo` → `hil_boot_splash`：按 `mode=` 分支；static 断言
  `frame=360x360 bytes=259200`、`painted=1 bytes=259200 err=0`、`tag=`；
  gif 断言 ≥2 轮递增 `loop=`、`write_err=0`、`tag=`；删除旧的 `[boot-logo]`
  `object=(29,89)-(333,273)` 死断言；`hil_boot_log` 改为识别 `[boot-splash]`；
- `golden.json` 只保留测试实际读取的键：`boot.splash_*`、
  `artifact.bin_strings_splash_*`、`artifact.map_symbols_splash*`、
  `artifact.boot_splash_assets`；删除失效的 `lcd_logo_build` / `boot_gif_build`。

2026-11-23 扩充（两个 extflash demo 合并为 `demo_extflash`）：

- 新增 6 个 `l0_extflash_*` 用例，覆盖 `HWDEMO_EXTFLASH_EN` / `HWDEMO_EXTFLASH_MODE`
  的默认值、demo 段唯一挂载块、单入口线程与两种形态的 `#ifdef` 结构、core seam 与
  L1 模块登记、`[demo_extflash]` 日志预算，以及 fs 窗口与照片库窗口的互斥；
- 旧开关 `HWDEMO_EXTFLASH_P25Q64_EN` / `_LFS_EN` 保留一版映射，同时出现或与新开关
  混用都在构造期 `$(error)` 拦住（有专门用例盯住归一化块必须在睡眠检查之前）；
- L1 模块名 `extflash_p25q64` → `extflash`。

2026-10-21 扩充（battery-only 固件真机验证 + 两种 demo 共存）：

- 新增 L3 `hil_battery_adc`：`--reset` 抓 25s，断言 `[bat_adc] demo start …` 横幅、
  `en_pad=/divider=/adc_pin=` 三行配置、`switch ready …` 初始化行、≥2 个
  `vbat=…mV filtered=…mV pct=…%` 采样周期（实测 7 个）、每个周期都有 `level=… vadc=…mV`、
  百分比落在 0..100、无 `sample failed` / `hardware init failed`、无 panic；
  `HWDEMO_BATTERY_ADC_EN=n` 的固件里没有 `[bat_adc]` 行时判 **skip**（构建配置事实，非缺陷）；
- `hil_boot_log` 改为"按抓到的 demo 断言"：有 `[bat_adc]` 就断电池横幅/配置/开关行，
  有 `[tone-1khz]` 才断 `AudioInit`/`volume`/`loop` 行；两者都没有才判 fail；
- panic 负向断言排除 `[baji_mark] PREV_BOOT_REASON … name=panic class=panic`
  （app 固件开机必打的历史重启原因，描述的是上一次启动，不构成本次崩溃证据）；
- `hil_tonevol_matrix` 先探测 `AT+TONEVOL?`：固件未注册该命令（tone demo 未编入）时判 **skip**，
  注册时才跑六步矩阵；结束时恢复到开机默认值（现为 50，取自 `golden.json`）；
- L1 增加 `l1_host_unity` 的兜底重试：部分受管 Windows 主机（终端 DLP 代理）上
  MinGW 链接器无法在源码树内创建 `.exe`（同目录用 python 写入却成功），且 gcc 连
  用户 `Temp` 下建临时文件也被拒 —— 两者都是环境限制而非固件回归。
  命中任一时，以 `MAKEFLAGS=OUT_DIR=<scratch>` 且 `TMP/TEMP/TMPDIR=<scratch>`
  （`gccout/host-test-out/` 下，git 忽略目录）重试一次并记录该步骤
  （2026-10-21 实测：`/tmp` 与仓库外的 `%LOCALAPPDATA%\Temp` 均被拒，
  仓库根下 `gccout/` 两者皆可写）。

2026-10-20 扩充（demo_battery 接入）：

- L0 新增 5 个 `l0_battery_adc_*`：开关默认值、demo 段挂载完整性、core seam 与任务
  注册唯一性、L1 宿主测试登记、日志参数预算；断言全部来自仓库内可见事实
  （config/Makefile/0demo_main.c/tests/Makefile/源码文本），不含推演；
- L1 新增 `battery_adc` 模块（12 个用例，见
  `demo/src/demo_battery/test/README.md`），登记在 `tests/Makefile` 的 `MODULE_MAP`。

2026-10-17 扩充：

- L0 新增 6 个：AT 处理器 READ/TEST/default 三分支行为、SET 分支非数字/尾缀
  垃圾参数拒绝、生产与宿主单测共享 seam（`demo_audio_tone_core.h`）、TEST 分支
  广告范围与 core 常量一致；
- L1 audio_es8375（原 tone_1khz）新增 5 个 Unity 用例：NULL 状态拒绝、INT 极值拒绝、
  0–100 全区间遍历、拒绝后原值保持、`DEMO_AUDIO_TONE_USER_VOLUME_MAX` 契约值；
- L2 新增 1 个：`AT ready: AT+TONEVOL` 横幅进入应用 `.bin`。

L3 用例要点：

- `hil_port_model`：按端口描述识别 `Lierda At Port`，COM 号仅记录不写死；
- `hil_at_identity`：`ATI` → `Revision: V1.7.5.0`（另含 `Lierda` / `NT26F9D0`），`AT+CGMR` → `F9D_A_V0101-1.7.5.0_appV01`；
- `hil_boot_log`：`--reset` 抓 25s；本镜像含电池 demo，断言 `[bat_adc]` 横幅、
  `en_pad=51 en_gpio=26` / `divider=2/1` / `adc_pin=PIN96 channel=1 curve=15`、
  `switch ready …`；若该构建也含 tone demo，则同时断言 `AudioInit ret=0 len=32000`、
  `volume=50 sw ret=0 codec ret=0`、`loop=N play ret=0` ≥3 次且递增；
  含开机显示 demo 时识别 `[boot-splash]`（static 断 2 s 重印的 paint 行，gif 断 loop 行），
  细节由 `hil_boot_splash` 断言；前两条 boot 日志必然丢失，不断言；
- `hil_boot_splash`：按 `mode=` 分支验证合并后的开机显示。static 断言
  `mode=static frame=360x360 bytes=259200`、`painted=1 bytes=259200 err=0`、
  `tag=` 非空；gif 断言 ≥2 轮 `loop=` 严格递增、每轮 `write_err=0`、`tag=` 非空，
  并要求无 `GifD_*`/`decode`/`restart`/`paint` 失败行与 panic；`[boot-splash]` 缺失
  （开关未开）时判 skip；两条 `demo start mode=…` 行在 t=0 打印，抓不到属正常；
- `hil_battery_adc`：电池 demo 真机验证（横幅 + 3 行配置 + 开关初始化 + ≥2 个采样周期，
  实测 7 个周期、`level=EMPTY`、pct 全在 0..100）；`HWDEMO_BATTERY_ADC_EN=n` 时判 skip；
- `hil_tonevol_matrix`：六步 `?`/`=?`/`=30`/`?`/`=101`/`?`，越界返回 `ERROR` 且原值保持，
  应用日志 `[tone-1khz] AT volume set=30` 佐证，结束恢复开机默认音量 50；
  固件未注册 `AT+TONEVOL` 时判 skip；
- `hil_burn_full`：调用 `flash.py <pkg> --retry 0 --ini-mode shared --no-vidpid` 全量烧录（**不带 `--erase`**），
  核对 `Burnbatch OK:`、`sysreset` 和 AT 口重新枚举。只有 probe 失败、AT 口消失且当次仅有一个
  QDL 口时，才加 `--port <QDL> --resume-qdl` 重试一次。写入失败或状态未知时不自动重烧。

## 退出码与失败分类

| 退出码 | 含义 |
| --- | --- |
| 0 | 无失败、无环境错误（skip/warn 不影响） |
| 2 | 用法或环境错误：缺宿主 gcc、缺 `gccout` 产物、缺 pyserial、端口缺失/被占用等 |
| 3 | 存在测试失败（`fail`）或脚本缺陷（`infra_error`） |

同时出现失败与环境错误时以 3 为准。报告落盘 `out/autotest-<时间戳>/`：

- `report.json`（机器可读，字段稳定，含 `env.at_port` / `env.fw` / `env.with_burn`，
  每条 case 带 `failure_class`，summary 带 `failure_class_counts` 与起止时间）；
  `manual_checks` 只列出**本镜像真的链入了对应 demo** 的人工确认项
  （按 `.map` 判定：`audio_audible` 需 tone，`battery_bench_voltage` 需 battery；
  另见 `manual_checks_omitted` 说明为何略过；无法判定时保留该项并标
  `applicability` 为 unverified）——`HWDEMO_AUDIO_ES8375_EN=n` 的电池包
  不会再要求"听 1 kHz 单音"；
- `summary.md`（一行式摘要表，含 result + class 两列）；
- `process-log.md`（**详细过程日志报告**：环境信息、总览、每个 L3 用例的期望 vs 实际步骤表、
  内嵌原始串口/工具证据）；
- `junit.xml`（供 CI 直接消费：`test_fail`→`<failure>`、`env_error`→`<error>`、`skip`→`<skipped>`）；
- `evidence/`（L3 原始证据文件：boot 日志、TONEVOL 回显、burn 全程输出）。

失败分类（`failure_class` 字段）：

| 类 | 含义 | 退出码 |
| --- | --- | --- |
| `env_error` | 环境/操作问题（端口缺失、被占用、缺 gcc/产物、burn probe 窗口期） | 2 |
| `test_fail` | 固件行为不符断言（AT 回显错、boot 日志缺行、音量值不对） | 3 |
| `infra_error` | 脚本/harness 自身缺陷（用例抛异常、make 编译失败、未知 result） | 3 |

`verify_failure_class.py` 用三种可安全复现的方式验证失败分类：占用 AT 端口 / 模拟无端口 /
注入错误黄金字符串，分别期望退出码 2（env_error）与 3（test_fail）。

环境要求：

- L0/L2 只需 Python 3.6+ 标准库；
- L1 需要宿主 `gcc`（Unity 模块 Makefile 用 `CC=gcc` 编译）与 `make`
  （PATH 上没有时自动回退到仓库自带的 `tools/msys64/usr/bin/make.exe`）；
  本机当前只有 ESP 交叉工具链，L1 会报环境错误——装 MinGW-w64 gcc 或用
  `--cc <路径>` 指定；
- L3 另需 pyserial 与在线的 NT26F9D0 模组；`--port` 可显式指定 AT 口（缺省按描述识别）。

## 新增一个用例

1. 在对应模块里写 `fn(ctx) -> (result, detail)`（L0 是 `l0/<子系统>.py`，
   代码名与失败面最近的模块；L1–L3 仍是 `cases_l1_host.py` 等），result 取
   `common.PASS/FAIL/WARN/SKIP/ERROR`，detail 用 ASCII（运行时输出不依赖控制台代码页）；
2. 把 `Case("<稳定 id>", "Lx", fn)` 加进该模块的 `CASES`；
3. 需要新层级入口时在 `run_autotest.py` 的 `LEVELS` 里登记；
4. 断言必须能溯源到实测黄金样本（闭环文档章节或新的实测记录），不接受推演断言。

## 设计约定

- 端口一律按描述字符串识别（`Lierda At Port` 等），不写死 COM 号（闭环文档 §10）。
- 烧录类用例（L3）默认不启用、不带 `--erase`，校准 NV 区永不被擦（闭环文档 §4.5）。
- 前两条开机日志先于 USB 枚举必然丢失，HIL 断言集不含它们（闭环文档 §6.2）。
- `out/` 为运行产物目录，可随时删除；需要归档时用 `--report` 指定目录。
