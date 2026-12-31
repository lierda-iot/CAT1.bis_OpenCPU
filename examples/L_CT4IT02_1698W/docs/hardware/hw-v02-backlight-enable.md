# L_CT4IT02_1698W 硬件 V02 背光使能支持

- 日期：2026-12-17
- 范围：`examples/L_CT4IT02_1698W` 的 V02 背光使能脚 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1`
- 依据：已确认 V02 仅比 V01 多一路背光电源使能，pin 100 PWM 调光保留。

## 1. 硬件差异

V02 = V01 + 背光电源使能脚：

| 项 | V01 | V02 |
| --- | --- | --- |
| 背光调光 | PWM0 / 模组脚 100 / 反相 | **不变**：PWM0 / 模组脚 100 / 反相 |
| 背光使能 | 无 | 模组脚 101 → pad 49 = `L_GPIO_24` / AGPIO4，**高有效**，上电后等 10 ms |
| 其余（屏、触摸、音频、GNSS、电源树） | — | 与 V01 相同 |

背光使能必须在 `liot_lcd_init()` 之前拉高，让面板复位和初始化时背光电源已稳定；脚 100 仍由
`liot_lcd_set_brightness()` 做调光，二者的职责不能混用。

## 2. 编译开关

工程 `config` 默认启用 V02（2026-12-24 起）：

```make
LIOT_BOARD_EC718_L_CT4IT02_HW_V02 ?= 1
```

工程 `Makefile` 将开关转成同名 `-D`，并拒绝 0/1 以外的值。默认 1 是 V02；改这个开关后必须用
`all`（会 clean 后全编，make 不跟踪 `-D` 变化）。

V01（必须显式写 `=0`）：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0 BUILD_MODE=app
```

V02（默认，不需要写硬件变量）：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app
```

V02 必须同时换 `MODEM`/`MODEMPKG`，否则模组/底包不匹配；只加
`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1` 而继续用 F9D_A 是错误组合。

## 3. 实现

- `driver/src/display/board_display_core.h`：声明开关默认值、0/1 校验、pin 101 与 10 ms 常量；
  提供纯查询 helper，供 host 测试覆盖。
- `driver/src/display/board_display.c`：`board_display_lcd_init()` 在调用 `liot_lcd_init()` 前，
  `#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02` 为 1 时执行
  `Liot_GpioInitDirect(101, L_IO_OUTPUT, L_IO_HIGH, NULL)`，等待 10 ms；初始化失败返回 NULL。
- V01 分支被预编译条件完全裁掉，不产生 pin 101 / `L_GPIO_24` 操作；V01 的 pin 100 PWM 参数
  与亮度语义不变。
- 所有 LCD 用户继续走 `board_display_lcd_init()`，因此 app、demo、boot splash、UI 组件、
  其它应用路径自动获得 V02 使能，不需要各自复制时序。
- 本工程当前没有统一的 display power-off/on API；正常产品路径也不做整屏掉电。因此本次只把
  V02 使能接入初始化路径，没有把 `demo_sleep` / 其它应用的息屏路径改成 V02 EN 时序。
  如果后续需要息屏省电或重新上电，应在对应路径按“PWM=0 → panel off → EN low / EN high →
  panel on → 恢复亮度”的顺序补全，并单独验证。

## 4. 验证

| 项 | 结果 |
| --- | --- |
| Host core 测试（旧默认 V01，2026-12-17） | `driver/src/display/test`：8 Tests 0 Failures |
| Host core 测试（`HW_V02=1`） | 同一用例加 `-DLIOT_BOARD_EC718_L_CT4IT02_HW_V02=1`：8 Tests 0 Failures |
| L0 静态契约 | V02 相关的 `l0_display_rotation_contract` pass（含 V02 开关默认、校验、接线、helper 测试检查）。最终全量 static 为 **127 pass / 1 fail**：`l0_menu_home_dual_mode` 是并行会话的菜单双首页改动仍在编辑导致的失败，与显示/背光改动无关；早先本改动单独跑时为 128 pass / exit 0 |
| V01 固件构建 | 成功：独立输出目录 `all` exit 0（2026-12-17 16:18:53，Time-used 782.432s，日志 `gccout/build_hw_v01_20261217.log`），产物 `gccout/L_CT4IT02_1698W_hw_v01_build/L_CT4IT02_1698W_NT26F9D0_01.binpkg`（3,499,008 B，SHA256 `CA4D65577AD8534CA73183106D68B662617B352789C816CFD75ED13B95C3704F`）；反汇编 `board_display_lcd_init` 直接进入 `liot_lcd_init`，无 pin 101 操作 |
| V02 固件构建 | 成功：独立输出目录 `all` exit 0（2026-12-17 16:04:54，Time-used 985.171s，日志 `gccout/build_hw_v02_20261217.log`），产物 `gccout/L_CT4IT02_1698W_hw_v02_build/L_CT4IT02_1698W_NT26F8D0_01.binpkg`（3,499,952 B，SHA256 `D3D08E9D4148347A056B7505F3729B776CE830C05404E4A9B50456D46F3FD287`）；反汇编 `board_display_lcd_init`：`Liot_GpioInitDirect(101, L_IO_OUTPUT, L_IO_HIGH)` → `liot_rtos_task_sleep_ms(10)` → `liot_lcd_init` |
| V02 真机背光 | `NOT RUN`：需要 V02 实物（`NT26F8D0` + `F8D_A`）烧录确认；当前板为 V01 |

## 5. 回退

切回 V01 时显式传 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0` 并 `all` 重编；V01 路径不依赖
pin 101。若彻底移除该能力，删除 `config`/`Makefile` 中的开关、`board_display_core.h` 的常量与
`board_display.c` 的 `#if` 块、L0 契约和 host 测试中的 V02 断言。
