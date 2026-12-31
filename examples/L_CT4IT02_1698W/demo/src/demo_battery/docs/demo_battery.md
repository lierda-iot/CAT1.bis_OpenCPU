# L_CT4IT02_1698W 电池/充电示例使用说明

更新时间：2026-11-20

## 1. 示例文件

| 文件 | 说明 |
| --- | --- |
| `services/battery/battery_service.c` | 跨模式 ADC/充电服务、纯逻辑适配与对外快照；demo 保留旧线程入口作兼容 |
| `app/inc/battery_service.h` | 兼容 API 契约：`demo_battery_get_status()`、台架 `demo_battery_override_chg()` |
| `demo_battery_core.h` | 纯逻辑（header-only）：分压换算、OCV 插值、分档、EMA、窗口/漏电判定、充电四态解码与两拍消抖 |
| `demo_battery_at.c` / `.h` | 唯一 AT 表：`+BATSRC` / `+BAT` / `+CHG` |
| `demo_battery_ui.c` | 可选 LVGL 电池屏（独占 GC9B72，50 ms 刷新，只读服务快照） |
| `demo_battery_ui_core.h` | 屏幕纯逻辑：百分比夹紧、填充缓动、闪电脉冲、`100% + charging → FULL` 显示映射 |
| `test/` | 宿主 Unity 单测 37 例（core 29 + UI core 8） |

- 服务任务：`liot_battery_adc_demo_thread()`，4 KB 栈
- 屏任务：`liot_battery_ui_demo_thread()`，16 KB 栈（仅 `HWDEMO_BATTERY_UI_LVGL_EN=y` 时创建）

## 2. 示例用途

按已验证顺序：

1. 用片内 **VBAT 通道**（固定 6/32 分压，量程 2.2–4.8 V）测电池电压，不依赖板上采样器件；
2. 电压 → OCV 15 点分段线性 → 百分比/等级，再经 EMA（新值 40%）平滑，每 3 s 一组日志；
3. `AT+BATSRC` 在同一份固件内切换三条采样通路（`vbat` / `aio` / `bypass`），不重烧；
4. ETA40543 `STAT`/`STDBY` 两脚解码四态（`charging` / `full` / `idle` / `fault`，
   500 ms 轮询、两拍消抖），并支持 `AT+CHG=` 台架强制 / `AT+CHG=real` 恢复；
5. 可选 LVGL 屏：闪电、百分比、状态文案（任务启动已验证，画面待目视）。

一条服务、一份快照、一张 AT 表：屏幕与 AT 读的是同一个 `demo_bat_status_t`，不会出现
“AT 87% / 屏上 85%”。

## 3. 当前固定配置

| 项 | 值 |
| --- | --- |
| 上电默认采样源 | `HWDEMO_BATTERY_ADC_SRC`，默认 `vbat`（片内通道） |
| 测量周期 | 3000 ms：主档 8 次均值（间隔 2 ms）+ EMA 40% |
| 测量窗口 | 默认 3000–4200 mV（越界告警）；板级由 `HWDEMO_BATTERY_ADC_WINDOW_MAX_MV/_MIN_MV` 覆盖，本板 2800–4300 mV |
| 电量曲线 | 15 点单节锂电 OCV（4200 mV/100% … 3000 mV/0%） |
| 等级分档 | ≥80 FULL、≥60 HIGH、≥40 MID、≥20 LOW，其余 EMPTY |
| 充电输入 | ETA40543 `STAT` → PIN54，`STDBY` → PIN80；开漏低有效，内部上拉 |
| 充电判定 | STAT 低 → `charging`；STDBY 低 → `full`；都高 → `idle`；都低 → `fault` |
| 状态采样 | 500 ms 轮询，连续两拍一致才生效 |
| 台架强制 | 默认 10 min 自动失效，只改视图不改采样 |
| 外部支路分压 | `HWDEMO_BATTERY_ADC_DIV_NUM/DEN`，默认 `3/1`（改板后 94K/47K）；旧板 47K/47K 需设 `2/1` |
| 采样开关 | 仅外部源：PIN25（`L_GPIO_26`，pad 51），idle 低 |
| 采样输入 | PIN96 → `LIOT_ADC1_CHANNEL`（底包通道 2） |
| 屏幕刷新 | 50 ms，填充缓动 25‰/帧，闪电只在 `charging`/`full` 显示 |

> `vbat` 源不经过外部支路，分压比开关对它无影响；分压比只影响 `aio`/`bypass` 的换算与启动自检行。

## 4. 电源与引脚

```
VBAT_Li ── Q102(PMOS) ── R128 47K ─┬── ADC1 (PIN96)
                                  R129 47K
                                  GND
ADC_CTRL (PIN25 / STATUS) ── Q101 数字NPN ── Q102 栅极
```

- 高电平闭合分压支路，低电平断开以消除静态漏电；`vbat` 源全程不发这个开关。
- **PIN25 对应 `L_GPIO_26`，不是 `L_GPIO_25`**（后者是 PIN106，用作 LDO3V3 使能）。代码统一写模组脚号，底包完成脚号 → pad → GPIO 换算。
- 54/80 在 `L_GPIO` 命名里属于摄像头复用脚，**本 demo 不与 camera demo 同开**。

## 5. 编译开关

`examples/L_CT4IT02_1698W/config`：

```make
HWDEMO_BATTERY_ADC_EN      ?= n     # 采样 + 充电状态 + AT
HWDEMO_BATTERY_ADC_SRC     ?= vbat  # 仅 vbat / aio 两个上电默认值，写错回退 vbat
HWDEMO_BATTERY_ADC_DIV_NUM ?= 3     # 外部支路分压比（aio/bypass 共用）
HWDEMO_BATTERY_ADC_DIV_DEN ?= 1
HWDEMO_BATTERY_UI_LVGL_EN  ?= n     # 屏幕；只开 UI 会在 Makefile 解析期报错
```

`bypass` 只作为运行期档位（`AT+BATSRC=bypass`），不需要编译期选择。三个源都会编入固件。

本 demo 只在 `BUILD_MODE=demo` 下注册任务（`demo/src/0demo_main.c` 仅该模式编译）；
`BUILD_MODE=app` 下该开关不生效。

## 6. 建议编译方式

```bash
# Windows（唯一入口）
build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A \
  BUILD_MODE=demo HWDEMO_BATTERY_ADC_EN=y

# Linux
make all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A \
  BUILD_MODE=demo HWDEMO_BATTERY_ADC_EN=y
```

带屏再加 `HWDEMO_BATTERY_UI_LVGL_EN=y`。通过判据：`CC .../battery_service.c`、`LINK ...elf`、
`OBJCOPY ...bin`，且无 `fatal error:` / `undefined reference` / `collect2: error`。

## 7. 运行方式

上电后服务任务延迟 3 s 启动，此后每 3 s 输出一组测量；充电脚在两拍之间继续按 500 ms 轮询，
状态变化才打印。串口 115200，日志统一走 `Lierda Log Port` / `Lierda At Port`（按描述字符串识别）。

AT 命令（`Lierda At Port`）：

| 命令 | 回显 | 说明 |
| --- | --- | --- |
| `AT+BATSRC?` | `+BATSRC: vbat` | 当前采样源 |
| `AT+BATSRC=?` | `+BATSRC: (vbat,aio,bypass)` | 可选值 |
| `AT+BATSRC=aio` | `+BATSRC: aio` + `OK` | 下一周期生效，接受 `0/1/2` 数字写法 |
| `AT+BAT?` | `+BAT: 4119,93,charging` | 滤波电压 / 百分比 / 充电状态 |
| `AT+BAT=?` | `+BAT: <mv>,<percent>,<idle\|charging\|full>` | 读格式（异常态另见 `fault`） |
| `AT+CHG?` | `+CHG: charging,93,pin,chrg=1,stdby=0` | 状态 / 百分比 / 来源 / 原始电平 |
| `AT+CHG=?` | `+CHG: (real,idle,charging,full,fault)[,0-100]` | 可选值 |
| `AT+CHG=full,100` | `+CHG: full,100` | 台架强制（百分比可省） |
| `AT+CHG=real` | `+CHG: real` | 恢复真实脚状态（旧写法 `auto` 等价） |

非法参数一律 `ERROR` 且不改变当前状态；`real`/`auto` 不接受百分比。

注册点在 `demo/src/demo_atcmd/demo_atcmd.c`：`HWDEMO_ATCMD_EN=n` 或
`HWDEMO_ATCMD_BAT_EN=n` 时这三条命令不出现，电池采样/充电状态本身不变。
`[bat_adc] AT ready: ...` 横幅在 `user_main` 注册时打印，早于电池任务的
`demo start`，因此启动日志里它会排在前部。

## 8. 预期结果

### 8.1 日志前缀

```text
[bat_adc]   # 服务 / AT
[bat_ui]    # 屏幕（可选）
```

### 8.2 启动日志（2026-11-18 实测，`vbat` 源 + 充电器已插）

```text
[bat_adc] demo start board=L_CT4IT02_1698W source=vbat
[bat_adc] channel=VBAT divider=6/32 window=2800-4300mV
[bat_adc] curve=15 period=3000ms
[bat_adc] vbat channel ready (internal 6/32, no switch)
[bat_adc] chg pins ready chrg=54/pad=18
[bat_adc] chg pins ready stdby=80/pad=19 pullup=1
[bat_adc] usb skipped (chg pins ready)
[bat_adc] AT ready: AT+BATSRC, AT+BAT?, AT+CHG?
[bat_adc] chg=charging src=pin
[bat_adc] chrg=1 stdby=0
```

周期测量块顺序固定（下例为 2026-11-13 实测的第 7 个周期）：

```text
[bat_adc] vbat=4256mV filtered=4251mV pct=100%
[bat_adc] level=FULL vadc=4256mV
[bat_adc] spread=[4254,4261]mV source=vbat_ch
[bat_adc] ret=0 window=2800-4300mV
```

注意 `vbat` 源下 `vadc` 与 `vbat` 相同（驱动已还原 6/32）；`source=vbat_ch` 是该行固定字面量。

### 8.3 电压实测（2026-11-13，带电池，万用表 4320 mV）

7 个周期 `vbat=4209…4260 mV`、`level=FULL`、`pct=100`，均值 4242 mV，偏差 **−78 mV（−1.8%）**；
EMA 单调收敛，`ret=0` 无失败周期。未接电池时读数为 0 时会打印
`warning: vbat=0mV below 3000mV, battery likely empty or disconnected`（2026-10-21 实测）。

### 8.3.1 未接电池的读数与窗口放宽（2026-11-23 实测）

本板 3:1 改板后、电池未接，`vbat` 源读到的是充电轨/分压网络的浮空电平，实测
12 个采样 **4196–4233 mV**，贴着 4200 mV 上限，于是每轮都打
`warning: vbat=4233mV above 4200mV`（只有告警，`ret=0`、`level=FULL`、`pct=100`
都正常）。窗口因此改为板级配置：默认仍是 3000–4200 mV，本工程
`config` 设 `HWDEMO_BATTERY_ADC_WINDOW_MAX_MV=4300` /
`HWDEMO_BATTERY_ADC_WINDOW_MIN_MV=2800`，上限留出电池与充电轨裕量，下限仍高于
锂电截止电压附近的读数。接真电池测容量时把这两项改回 3000/4200 即可，不必改代码。

### 8.4 AT 回显实测（2026-11-18）

```text
AT+BAT?   -> +BAT: 4119,93,charging
AT+CHG?   -> +CHG: charging,93,pin,chrg=1,stdby=0
AT+CHG=fault     -> +CHG: fault,92          （AT+CHG? 回 +CHG: fault,92,override）
AT+CHG=full,100  -> +CHG: full,100          （AT+CHG? 回 +CHG: full,100,override）
AT+CHG=real      -> +CHG: real              （随后回到 +CHG: charging,92,pin,chrg=1,stdby=0）
```

未插充电器时实测 `+BAT: 4192,99,idle`、`+CHG: idle,99,pin,chrg=0,stdby=0`，
说明两脚都高 → `idle` 解码正确。

### 8.5 验证状态

| 项 | 结果 | 依据 |
| --- | --- | --- |
| 固件编译（含屏） | PASS，0 error | 2026-11-18，`.binpkg` 2,720,940 B |
| 烧录 + 三层校验 + post-check | PASS | 2026-11-18，`ATI` / `AT+CGMR` 全绿 |
| 片内 VBAT 读数 | PASS，−1.8% vs 万用表 | 2026-11-13，7 个周期 |
| `AT+BATSRC` 三档切换 | PASS，11/11 步矩阵（`vbat→aio→bypass→vbat`） | 2026-11-13，非法参数 `ERROR` 且不改源 |
| 充电脚 `charging` / `idle` | PASS（真实插入/未插入） | 2026-11-18，`chrg/stdby` 与状态一致 |
| `full` / `fault` 台架路径 | PASS（视图 + 恢复真实输入） | 2026-11-18，AT 强制实测 |
| 屏幕任务启动 | PASS（`[bat_ui] ready`） | 2026-11-18 |
| 宿主单测 | PASS 37/37（29 + 8） | 2026-11-20 复跑 |
| L0 静态契约 | PASS 45/45，退出码 0 | 2026-11-20 复跑 |

> 上表“上板”结论均按报告日期引用；本文成稿当日（2026-11-20）只复跑了宿主单测与 L0，
> 未重新烧录（现场板当时运行的是不含电池 AT 的固件），因此没有 2026-11-20 的实测日志。

## 9. 当前边界

- **真实 `full` 未闭环**：只在电量 ~93% 时测过，STDBY 未真实拉低；`full` 的四态解码、
  两拍消抖与 UI 文案由单测和 `AT+CHG=full,100` 覆盖，满电转灯仍需现场补一次。
- **屏幕未拍照留证**：`[bat_ui] ready` 只证明任务进入渲染循环；闪电/边框样式已
  上板目视确认，红色 `CHARGE FAULT` 与 `100% + charging → FULL` 文案仍需在对应
  状态下拍照留证。相关提交为闪电/边框（`bcdd099f`）与 100% 显示映射（`249f7498`），
  两者均已烧录。
- **`aio` 源读数不可用**：本板 47K/47K，片内低阻通路加载 23.5 kΩ 源，实测偏低约 41%
  （同一电池 `vbat` 4202 mV vs `aio` 2532 mV）。保留该路径只为对比与可编译性。
- **`bypass` 档在本板削顶**：引脚 2.16 V 超过该档 1.6 V 满量程，实测 `spread=[1618,1618]`，
  固件判为无效并打印 `reading invalid`，不会报出一个“偏低的电池”。改板到 3:1（94K/47K）后
  才可用，届时只需把 `HWDEMO_BATTERY_ADC_DIV_NUM/DEN` 改成 `3/1`，代码不用动。
- **USB/百分比 fallback 未上板验证**：正常路径不打开 USB（`usb skipped`），只有状态脚
  初始化失败才走 fallback；该分支目前只有代码与单测覆盖。
- **AT 表冲突**：`HWDEMO_AUDIO_ES8375_EN=y`（tone / MP3 demo）时本模块不注册 AT，
  启动日志打印 `AT disabled: tone/MP3 demo owns the AT table`。
- **`BUILD_MODE=app` 不生效**：需先在 `app/src/app_menu.c` 的 `app_menu_init()` 补任务创建钩子。
- **摄像头复用**：PIN54/PIN80 与 camera 复用，同固件不要同时开 camera demo。
