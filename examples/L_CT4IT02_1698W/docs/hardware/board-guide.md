# L_CT4IT02_1698W 硬件设计说明（AI 入口）

> 适用：`examples/L_CT4IT02_1698W`（V01 / V02 板）的板级硬件事实、驱动边界与上板验证口径。
> 最后核对：2026-12-22（按用户更正 §4/§5/§16 的 L_GPIO_25/27 控制映射；其余仍是 2026-11-24 的源码与实测核对）。
> 什么时候读我：动引脚/电源/总线、加外设驱动、判断"这块板到底支持什么"之前。
> 碰到缺一手证据的点先看 §21「待确认清单」：那里写了现状口径与影响面，不要自己拍板。
> 怎么读、证据等级怎么标，见 [README.md](README.md)。机读版是
> [AI_CONTEXT.json](../../../../docs/AI_CONTEXT.json)（用 `ctx.py board` 按块读）。

本文是"拿来写代码的板子说明书"，不是原理图替代品。它回答四件事：
**这块板有什么、每个资源归谁、哪些数不能改、改完怎么验。**

**本文的证据边界**：原理图相关事实转述自外部《L-CT4IT02-1698W 硬件设计详细手册
（V01 原理图解析）》（源 PDF 6 页，P2 缺原图，源码对照修订 2026-10-12，
2026-11-18 补外部 Flash 实物确认）；该文档不在本仓库内，无法用链接复核。
仓库内能复核的事实一律给仓库路径与行号；两者不一致时按 §16 并列记录。

## 1. 开始任何任务前

1. 读 `AGENTS.md`（仓库规则）与 `examples/L_CT4IT02_1698W/AGENTS.md`（工程规则），
   再看本文对应章节。产品背景不清楚时读
   [product/board-contract.md](../../../../docs/product/board-contract.md)。
2. `git status --short`，保留用户已有改动，不覆盖、不清理无关文件。
3. 判断落在哪一层：
   - 板级常量/引脚 → `driver/inc/pinmap.h` 与工程 `config`；
   - 可复用的硬件能力/驱动 → `driver/src/<device>/`；
   - 页面与产品交互 → `app/` 或 `demo/src/<demo>/`；
   - 编译开关 → 工程 `config` + 工程 `Makefile`（成对改，`$(error)` 会兜底）。
4. **不要凭原理图脚号写 `L_GPIO_x`**：本板有三套编号（模组脚号 / pad / GPIO），
   见 §5.2。仓库里已有同脚号用法就是当前口径。
5. 硬件相关改动必须落在本文与 [specifications.md](specifications.md) 明确定义的范围内。

## 2. 板卡身份

板卡有两个硬件版本，**模组与底包必须按版本配对**，配错的表现是编译能过、烧上去不匹配
（2026-11-19 实测：按 F9D 编的包烧到 V02 板不匹配，需按 F8D 重编重烧）：

| 板版本 | `MODEM` | `MODEMPKG` | 依据 |
| --- | --- | --- | --- |
| V01 | `NT26F9D0` | `F9D_A` | 用户 2026-11-24 确认 + `ATI` 回读；`examples/L_CT4IT02_1698W/AGENTS.md` |
| V02 | `NT26F8D0` | `F8D_A` | 同上（2026-11-19 实测：F9D 包烧到 V02 板不匹配） |

**事实（2026-11-23 实测，V01 板）**：`ATI` → `Lierda` / `NT26F9D0`；
`AT+CGMR` → `F9D_A_V0101-1.7.5.0_appV01`。样本固化在
`tools/flashtools/flash_cli/specs/identity.json`，`vibe.py --post-check` 用它裁决身份。

板版本看丝印或问用户，**确认不了先问**，不要照抄示例默认值。

> **模块型号（已确认 2026-11-24）**：V01 实物为 `NT26F9D0`（用户确认 + `ATI` 一致）。
> 外部《V01 原理图解析》里 U101 写 `NT26F6D0`，判为**旧版图纸**；因此图纸上的
> 模组脚号只能当"连线参考"，不能当本板模组事实。V02 为 `NT26F8D0`。

## 3. 硬件总览

| 子系统 | 器件/方式 | 总线或资源 | 固件支持 |
| --- | --- | --- | --- |
| 主控 | EC718 系列 OpenCPU（QSPI 屏需 EC718M） | — | 平台 |
| 蜂窝 | NT26F9D0（V01）/ NT26F8D0（V02），Cat.1 bis | 模组 AT + USIM | 底包 |
| 无线（Wi-Fi/BLE） | **不支持**（V01 / V02 都没有） | — | — |
| 显示 | GC9B72，360×360 **圆形**，RGB565；四角不在可视区 | QSPI（LSPI2 / CS0 / 51 MHz） | `demo_lcd`、`driver/src/lvgl` |
| 背光 | PWM0 调光，**反相**（占空比越大越暗） | 模组脚 100 | `liot_lcd` |
| 背光使能（仅 V02） | 高有效电源使能，保留脚 100 的 PWM 调光 | 模组脚 101（pad 49 = `L_GPIO_24` / AGPIO4） | `board_display_lcd_init`（`HW_V02=1`） |
| 触摸 | BL6178，**圆形触摸面板**（有效区与外屏可视圆一致） | I2C1（模组脚 66/57），中断脚 19 | `demo_lcd`、`driver/src/lvgl` |
| 音频 | ES8375 codec + 单麦 + 单扬声器 | I2C0 + I2S0（从机，16 kHz/16 bit/单声道） | `demo_audio_es8375`、`demo_mp3`、`demo_xiaozhi` |
| 外部 Flash | P25Q64，8 MiB | SPI1（pad 63/62/49/64） | `demo_extflash`、照片库 |
| 加速度 | SC7A20HTR，0x19 | I2C0（模组脚 38/39），INT1/INT2 | `demo_sc7a20h` |
| 定位 | C1161W GNSS | UART2（模组脚 55/56，115200） | `demo_gnss`、`demo_location` |
| 电池/充电 | 单节锂电；ETA40543 充电；按需分压采样 | ADC1（模组脚 96）+ 开关脚 25；STAT 54 / STDBY 80 | `demo_battery`、`demo_sleep` |
| 按键 | PWRKEY（模组脚 7） | 底包 pwrkey 服务 | `demo_button` |
| 状态灯 | **无**：LED300 未装配（2026-11-24 确认） | 图纸上由充电 IC 状态脚驱动，实物没装 | 不可编程，也不可用作运行指示 |
| USB | Type-C，USB 2.0 Device | 模组脚 59/60/61 | 烧录 + 日志 + AT |
| 存储 | NVRAM 保留分区 2 KB（单次 ≤512 B） | 内部 flash | `demo_kv` |
| 低功耗 | NORMAL / low / deep_low | AT 驱动 | `demo_sleep` |

## 4. 电源树与上电时序

### 4.1 四张电源网

| 网络 | 来源 | 谁在用（可见图纸） | 控制 |
| --- | --- | --- | --- |
| `VBAT` / `VBAT_Li` | USB VBUS → ETA40543 → `VBAT_Li`；Q100 电源路径 → `VBAT` | 模组 42/43、两路 LDO 输入 | 不可软件关断 |
| `3V3` | U103 ETA5060（EN = 模组脚 16 `LDO33_EN`） | Codec 数字/模拟功放、外部 Flash、LCD/背光、GNSS 主域 | 模组脚 16 ← pad 16 = `L_GPIO_27`（2026-12-22 更正） |
| `AON_3V3` | U104 SGM2036（EN = 模组脚 20 `LDOAON33_EN`） | 传感器、触摸、GNSS 备份域 | 模组脚 20 ← pad 106 = `L_GPIO_25`（2026-12-22 更正） |
| `VDD_EXT` | 模组对外供电（模组脚 24），**1.8 V**（2026-11-24 确认） | Codec PVDD、I2C 上拉、CON300 的 `IOVCC1.8V` 引脚 | 模组内部；带载能力未测 |

**事实（2026-12-22 用户更正，取代 2026-11-24 的相反记录）**：`LDO33_EN`（模组脚 16）
由 `L_GPIO_27` 驱动，`LDOAON33_EN`（模组脚 20）由 `L_GPIO_25` 驱动 —— 即
`L_GPIO_27` 管**主 3V3**，`L_GPIO_25` 管 **AON_3V3**。`demo_sleep` 的映射、注释、
L0 断言与说明文档已按本轮更正同步（见 §16 C4）。`AT+SLPAON` 是历史名字，仍控制
主 3V3（`L_GPIO_27`）。

**事实**：连接与位号来自外部《V01 原理图解析》P4/P5/P1，PDF 6 页、缺 P2 原图。
**事实（2026-11-24 用户确认）**：`VDD_EXT` = **1.8 V**，与连接器上 `IOVCC1.8V` 的
引脚文字一致 —— 所以 I2C 上拉、codec PVDD、GPIO 都是 1.8 V 域，接 3.3 V 器件要自己
做电平转换，不要假设"IO 是 3.3 V"。**推导**：`AON` 字样不代表永远上电，两路 LDO 都受
模组脚控制。**待核验**：`VDD_EXT` 的带载能力、两路 LDO 的 EN 默认态与时序。

### 4.2 固件里唯一的上电模板

所有外设 demo 用的是同一段顺序，改外设照抄，不要自己发明：

```c
Liot_AonPowerCtl(true);                             /* AON 域先上电 */
Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);        /* IO 电压域 3.3 V */
Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);   /* AON_3V3 使能（LDOAON33_EN，模组脚 20） */
Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);   /* 主 3V3 使能（LDO33_EN，模组脚 16） */
/* 然后等稳定，再初始化器件 */
```

**源码实现**：`demo/src/demo_audio_es8375/demo_audio_es8375.c:96-103`、
`driver/src/lvgl/lvgl.c:97-102`、`demo/src/demo_extflash/demo_extflash_mgr.c:91-126`。
等待时间各外设不同，且都是**经验常量不是器件时序保证**：

| 外设 | 稳固等待 | 出处 |
| --- | ---: | --- |
| 音频 ES8375 | 上电后 2000 ms | `demo_audio_es8375.md:91-92`（"上电稳定窗口，不要删"） |
| LCD 面板 | 初始化前 5000 ms（demo 开场延时，在拉电源之前） | `demo/src/demo_lcd/demo_lcd.c:929` |
| GNSS | 上电后 500 ms | `demo/src/demo_gnss/demo_gnss.md:26` |
| 外部 Flash | 先拉 `L_GPIO_25` 等 10 ms，再拉 `L_GPIO_27` 等 20 ms（2026-12-22 映射更正后：前者 AON_3V3，后者主 3V3） | `demo_extflash_mgr.c:17-27,110-126` |

### 4.3 关电源的顺序

**推导（依据上表与 `demo_sleep` 实现）**：先停总线事务、再关器件、最后断电轨；
反过来会在总线忙时掉电。`demo_sleep` 的顺序是
音频 → G-sensor → 外部 Flash → LCD → 电池 ADC → 3V3 电轨，见
`demo/src/demo_sleep/demo_sleep_periph.c:1-28`。

**实测电流（2026-11-18，V01，`AT+CFUN=0` + 拔 USB，电池入口测）**：

| 读数 | 含义 | 出处 |
| --- | --- | --- |
| 12–13 µA | 真进了 deep_low | `demo_sleep_用户使用说明.md:103` |
| 55–60 µA | SLEEP1（RAM 保持） | 同上 |
| ~230 µA | 漏调 `Liot_AonPowerCtl(false)`，被降级成 SLEEP1 | `demo/src/demo_sleep/demo_sleep_periph.c:710-717` |
| ~207 µA | 拉低 `L_GPIO_25` 可省的电轨漏电（原归因“主 3V3 常开”已随 2026-12-22 映射更正撤回，待复测） | `demo_sleep_periph.c:97-99` |
| ~7 mA | 根本没睡 | `demo_sleep_用户使用说明.md:107` |

**注意（2026-12-22 映射更正）**：把 `L_GPIO_25` 拉低，实测省 207 µA（安静时）/
844 µA（活动相之后）。按最新用户更正，`L_GPIO_25` 是 **AON_3V3**，所以这组旧读数
不能再归因为“主 3V3 常开”；主 3V3（`L_GPIO_27`）的常开代价需要按新映射重测。

## 5. 引脚、总线与资源所有权

### 5.1 已确认用法（照抄即可）

| 功能 | 模组脚/pad | 总线/常量 | 证据 |
| --- | --- | --- | --- |
| LCD 数据 | LSPI2 / CS0 | `LIOT_LCD_INTERFACE_QSPI`，cmd 1 line / data 4 line，instruction `0x32`，51 MHz | `demo_lcd.c:907-919` |
| LCD 复位 | 78 | `.rst.pin = 78`，延时 100 ms | `demo_lcd.c:923-924` |
| 背光 | 100 | `.blk.pin = 100`，`LIOT_PWM_0` | `demo_lcd.c:920-922` |
| 背光使能（仅 V02） | 101 | 高有效；`Liot_GpioInitDirect(101, L_IO_OUTPUT, L_IO_HIGH)` 后等 10 ms 再做 `liot_lcd_init`；pad 49 = `L_GPIO_24` / AGPIO4 | 时序以本板确认结果为准（内部归档记录）；本工程编译开关 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1` |
| 触摸 I2C | 66 / 57 | I2C1，SDA func 2、SCL func 3，地址 `0x2C` | `demo_lcd.c:826-834` |
| 触摸复位 | 28 | 低有效，100 ms | `demo_lcd.c:835-839` |
| 触摸中断 | 19 | 下降沿 + 上拉 | `demo_lcd.c:840-844` |
| I2C0 | 38 / 39 | `i2c0_pin_sda=38,2`、`i2c0_pin_scl=39,2` | `iodriver.ini:8-12` |
| UART2（GNSS） | 55 RX / 56 TX | func 2，115200 8N1 | `iodriver.ini:1-6` |
| 外部 Flash | MOSI 63 / MISO 62 / SCLK 49 / CS 64 | `LIOT_SPI_PORT1`，`L_PIN_FUNC_1`，CS = `L_GPIO_12` | `demo_extflash_mgr.c:25-30` |
| 电池分压开关 | 25 | pad 51 = `L_GPIO_26`，`L_PIN_FUNC_0`，高=闭合采样 | `pinmap.h:15-29` |
| 电池 ADC 输入 | 96 | `LIOT_ADC1_CHANNEL`（模拟脚，无数字 pad） | `pinmap.h:31-32` |
| 充电 STAT | 54 | pad 18，开漏低有效 + 内部上拉 | `demo_battery.md:140`、`demo_battery.md:42` |
| 充电 STDBY | 80 | pad 19，开漏低有效 + 内部上拉 | `demo_battery.md:141` |
| 主 3V3 使能（`LDO33_EN`，模组脚 16） | 16 | pad 16 = `L_GPIO_27` | 用户 2026-12-22 更正 |
| AON_3V3 使能（`LDOAON33_EN`，模组脚 20） | 20 | pad 106 = `L_GPIO_25` | 用户 2026-12-22 更正 |
| PWRKEY | 7 | 底包 pwrkey 服务，`liot_pwrkey_callback_register()` | 外部图纸 + `demo_button.md` |
| 加速度 INT1/INT2 | 5 / 6 | `L_WAKEUPAD_3` / `L_WAKEUPAD_4` | `pinmap.h:12-13` |

### 5.2 三套编号：模组脚号 / pad / GPIO

同一根引脚在不同层有三个号，**混用是本项目最容易出的错**：

| 层 | 谁在用 | 例子 |
| --- | --- | --- |
| 模组脚号（U101 第 N 脚） | 原理图、`liot_lcd_config_t` / `liot_tp_config_t` 的 `.pin` 字段、`iodriver.ini` | 背光 100、LCD 复位 78、触摸 66/57 |
| pad 号 | `Liot_SetPinFunc(pad, func)`、SPI pinmux | MOSI 63、MISO 62、SCLK 49、CS 64 |
| `L_GPIO_x` 枚举 | `Liot_GpioInit()` | `L_GPIO_25`、`L_GPIO_26`、`L_GPIO_27`、`L_GPIO_12` |

**源码实现/事实**：底包负责"脚号 → pad → GPIO"换算，所以业务代码一律写模组脚号
（`demo_battery.md:63`）。但换算表**只在少数脚上被仓库写明**，其余是底包内部行为：

| 模组脚 | pad | GPIO | 用途 | 出处 |
| ---: | ---: | --- | --- | --- |
| 25 | 51 | `L_GPIO_26` | 电池分压开关 | `pinmap.h:23-29`（明确指出"25 脚不是 L_GPIO_25"） |
| 96 | — | — | 电池 ADC（模拟） | `pinmap.h:31-32` |
| 54 | 18 | —（输入） | 充电 STAT | `demo_battery.md:140` 启动日志字面量 |
| 80 | 19 | —（输入） | 充电 STDBY | `demo_battery.md:141` |
| 16 | 16 | `L_GPIO_27` | 主 3V3 使能 `LDO33_EN`（**已确认**） | 用户 2026-12-22 更正 |
| 20 | 106 | `L_GPIO_25` | AON_3V3 使能 `LDOAON33_EN`（**已确认**） | 用户 2026-12-22 更正 |
| 64 | 64 | `L_GPIO_12` | 外部 Flash CS | `demo_extflash_mgr.c:28-29` |

表内"模组脚与 pad 同号"的行来自图纸脚号与源码数值的同名对照，**未逐脚验证底包换算**；
只有 `pinmap.h` 明确写出换算、或用户确认过的行才算已确认。

**已确认（2026-12-22 用户更正）**：`LDO33_EN`（模组脚 16）= `L_GPIO_27`（pad 16），
`LDOAON33_EN`（模组脚 20）= `L_GPIO_25`（pad 106）。2026-11-24 的相反记录作废；
`demo_sleep` 的代码、L0 断言与说明文档已同步，见 §16 C4。

### 5.3 资源所有权

| 资源 | 所有者 | 共享规则 |
| --- | --- | --- |
| QSPI（LSPI2）+ PWM0 背光 + 屏复位 | LCD 使用者（`demo_lcd` / `demo_boot_splash` / `demo_battery` 屏 / `driver/src/lvgl`） | 同一固件**只允许一个**屏使用者；LVGL 是单一 UI 上下文 |
| I2C0（38/39） | `iodriver.ini` 定义的 0 号口 | ES8375 与 SC7A20H 共用；不得为其二另建第二条同口总线或改 pinmux |
| I2C1（66/57） | 触摸 | 触摸专用；不要拿来挂别的 I2C 器件（两条 pinmux 功能不同：2/3） |
| I2S0 + codec | 音频使用者 | `demo_audio_es8375` / `demo_mp3` / `demo_xiaozhi` / `demo_salary_calculator` 互斥 |
| SPI1 + 外部 Flash | `demo_extflash_mgr`（引用计数 + 访问锁） | 照片库、睡眠、extflash 都走它；**禁止**各自直接 `liot_flash_init_ext()` |
| ADC1（通道 2） | `demo_battery` | 电池采集与电压显示共用一个通道，不要另建 ADC 实例 |
| PWRKEY | 底包 pwrkey 服务 | 接管是**单槽覆盖式**，注册早了会被底包覆盖；默认长按是硬关机 |
| NVRAM 保留分区 | `demo_kv` | 2 KB 分区，单次写 ≤512 B；`demo_nvm.c` 也写 offset 0..44，不能同开 |
| 模组 AT 表 | `demo/src/demo_atcmd/` | 一个固件只有一张 AT 表，第二次注册会整表替换 |
| 电源轨使能（`L_GPIO_25/27`） | 各外设 demo 各自拉高 | 没有统一电源管理器；同一固件里重复拉高是幂等的，**拉低要确认没人还在用** |

## 6. 显示与触摸

**圆形可视区（排布局前必读）**：面板是直径 360 的圆，`(180,180)` 为圆心。某一行
`y`（相对圆心的距离 `dy`）能用的宽度只有 `2 * sqrt(180² - dy²)`：

| 距圆心 `|dy|` | 可见半宽 | 总宽 |
| --- | --- | --- |
| 0（中线） | 180 | 360 |
| 100 | 149 | 298 |
| 140 | 113 | 226 |
| 170 | 59 | 118 |

所以**贴角的控件必然被裁**：`LV_ALIGN_BOTTOM_LEFT/RIGHT`、`TOP_RIGHT` 这类对齐在圆屏上
等于把内容放到看不见的地方。可行做法（`demo_mp3` 与本仓 `demo_sample` 都这么做）：
所有元素走 `LV_ALIGN_TOP_MID` + 一个纵向节拍表，宽度按上表收窄。
`demo_sample` 把这张表放进 core seam 并用宿主测试证明每个"带"都在圆内
（`demo_sample_round_fits()`，30 项宿主测试里 5 项就是查这个）。

**保守边界**：内切正方形是 **254×254**（360/√2，居中在 (180,180)）。可点控件优先放在
这个方块里；更外侧的环形只能放装饰、或沿弧线排的元素。触摸面板同为圆形，
四角既看不见也点不到。

| 项 | 值 | 来源 |
| --- | --- | --- |
| 面板 | GC9B72，360×360 | **源码实现**：`demo_lcd.c:781`、`lvgl.c:50`；**实测**：2026-10-09 真机点亮 |
| 面板形状 | **圆形**，直径 360 px；四角不在可视区 | 2026-11-24 用户口述确认；`demo_mp3` 的既有布局也是按圆形排（内容走顶部中心列，不贴角） |
| 接口 | QSPI，`LIOT_LSPI_PORT2`，CS0，51 MHz，cmd 1 line / data 4 line | `demo_lcd.c:909-919` |
| 复位 | 模组脚 78，`.rst.delay = 100` ms | `demo_lcd.c:923-924` |
| 背光 | PWM0，模组脚 100，`liot_lcd_set_brightness(lcd, 0-100)`；**PWM 反相**（占空比越大越暗） | `demo_lcd.c:920-922,946-955`；反相由用户 2026-11-24 确认 |
| 触摸 | BL6178，I2C1，0x2C，复位脚 28，中断脚 19；**触摸面板同为圆形**，有效区与外屏可视圆一致 | `demo_lcd.c:823-847`；chipID 0x23 见 `demo_lcd.md:59`；圆形由用户 2026-11-24 确认 |
| 写屏对齐约束 | **局部刷新的起始列必须为偶**：奇数起始列会让按 32 位字搬运的写引擎错位，屏上表现为竖直彩条 + 文字被横向挤压（其余画面正常）。修法是让每次重绘从第 0 列开始（整屏重绘 360×360 实测 107 ms） | 2026-11-26 真机实测：示例页 SEEN 行处两条红竖条，改整屏重绘后用户确认消失；机制与判据见 [能力卡：写屏对齐](../../../../docs/product/capabilities/lcd-flush-alignment.md) |

**背光反相（2026-11-24 确认，必读）**：背光驱动是**反相**的——占空比越大越暗。后果有两条：

1. `liot_lcd_set_brightness(lcd, n)` 的 0–100 到实际亮度的映射目前只目视测过两点（见下），
   底包可能补了反相、也可能没补。**换面板或换底包后要重新标定** 0 / 1 / 25 / 50 / 100 五档
   并把结论写回本节；不要凭 API 名字假设"100 = 最亮"。
2. 自己用裸 PWM 调光时按反相算：`duty = 100 - brightness`；只拉引脚不改占空比可能反而点亮。

**已测点（2026-11-24，`demo_sample` 上板，用户目视）**：`level = 85` 明显偏暗；
`level = 10` 明显变亮且"室内够读不刺眼"（即 `duty 10` ⇒ 约 90% 光，反相成立）。
0 / 1 / 25 / 50 / 100 五档仍未逐一标定，换面板或换底包后要补测。

**关屏**：`demo_sleep` 走的是 PWM 停 + 引脚拉低（`demo_sleep_periph.c:334`），实测能进
55 µA —— 说明这套组合确实关得掉；换成只拉引脚或只改占空比的写法，在反相硬件上要重测。

**LVGL 内存（最容易踩的账）**：`driver/src/lvgl/lvgl.c:132-138` 为 360×360
**双全帧缓冲**，每帧 259,200 B，合计约 506 KB。加图片、字体、动画缓冲前先算这笔账，
并确认 `malloc` 失败路径已被处理（该处失败只打日志）。

**冲突（C9）**：`demo_lcd` 在 `liot_tp_init()` 之后**额外**把模组脚 6 配成
`L_GPIO_21` 下降沿中断（`demo_lcd.c:887-895`），而 `driver/src/lvgl/lvgl.c` 的触摸
配置里没有这一段。不要把它当成"所有触摸初始化都要加的第二步"。

**怎么验**：点亮看方向/颜色/边缘；触摸看 `[TP] touch0: evt=.. x=.. y=..`；
亮度按上面五档目视标定（反相硬件，别信 API 名字）；圆屏要专门看四角有没有内容被裁。
改面板参数后必须重做，编译通过不算。

**待核验**：原理图未给面板型号、分辨率、复位极性与背光电流；GC9B72 参数来自源码；
`set_brightness()` 的实际亮度映射（按上面五档标定一次即可闭环）。

## 7. 音频

| 项 | 值 | 来源 |
| --- | --- | --- |
| Codec | ES8375，`L_AUD_ES8375` | `demo_audio_es8375.c:107-119` |
| 总线 | I2C0 控制 + I2S0 数据；从机；I2S 模式；frame 16/16 | 同上 |
| 格式 | 16 kHz / 16 bit / 单声道右声道（`L_AUD_MONO_RIGHT`） | 同上 |
| 功放 | 无外置 PA，`paGpioNum = -1`（codec 内置功放） | 同上 |
| 供电 | `L_GPIO_25` + `L_GPIO_27` 拉高后等 2 s | `demo_audio_es8375.c:96-103` |
| 音量 | 0–100，默认 50，`AT+TONEVOL` | `demo_audio_es8375.md:104-114` |

**硬件边界（事实）**：单麦 + 单差分扬声器（原理图 U200/U201/CON200）。
**推导**：做不到双麦阵列或硬件 AEC 回采；代码里出现采集/Opus 不等于硬件支持回声消除。

**互斥（构造期 `$(error)`）**：`demo_sleep` 独占外设；MP3 与 ES8375/计算器/睡眠
不能同开（都占音频硬件）。小智现在是 app 模式的 `APP_XIAOZHI_EN=y`，不再由 demo 的
`HWDEMO_AUDIO_ES8375_EN` 派生或抢占其形态；看到 `[xiaozhi]` 日志说明运行的是 app 小智入口。

**怎么验**：`loop=N play ret=0` 递增 + 实听音调；`AT+TONEVOL?` 回读；
改格式必须重跑（日志只证明调用返回 0，不证明能听见）。

**待核验**：codec I2C 地址、主从时钟细节由 SDK 封装，仓库内未给出寄存器级证据；
`record` 形态（录放回环）**未做真机验收**（`demo_audio_es8375.md:190`）。

## 8. 外部 Flash（P25Q64，8 MiB）

| 项 | 值 | 来源 |
| --- | --- | --- |
| 器件 | P25Q64，8 MiB（`0x00800000`） | `demo_extflash.md:8`；实测 `flash ready total=0x00800000` |
| 总线 | SPI1，MOSI 63 / MISO 62 / SCLK 49 / CS 64（`L_GPIO_12`），func 1 | `demo_extflash_mgr.c:25-30` |
| 生命周期 | 引用计数 + 访问锁，统一在 `demo_extflash_mgr` | `demo_extflash.md:89-99` |
| 使用窗口 | raw 形态 `0x000000`、`0x001000`；LittleFS 窗口 `0x010000` 起 2 MiB | `demo_extflash.md:54-70,98-99` |

**事实**：`liot_flash_init_ext()` **不是幂等的**，两个任务同时初始化会创建 SPI 互斥量
失败并触发看门狗复位（`demo_extflash.md:91-92`）。所以任何新使用者都必须经过
`demo_extflash_mgr`，不要自己调底层 init/deinit。

**破坏性操作纪律**：擦除、格式化、整片写入前必须确认窗口无数据并取得用户授权；
`MODE=fs` 会碰照片库窗口，属于破坏性操作。容量与地址上界未核验前**禁止**擦写。

## 9. 加速度计（SC7A20HTR）

| 项 | 值 | 来源 |
| --- | --- | --- |
| 总线/地址 | I2C0（38/39），7 bit `0x19` | `sc7a20h_def.h:19-33`（源码按"SDO 接 VDD"分支取 0x19）、`sc7a20h_hal_cfg.c:9-10` |
| 量程/速率 | ±4 g，400 Hz，高性能，FIFO 水位 16 | `demo_sc7a20h.md:24-28` |
| 中断 | INT1=敲击（`L_WAKEUPAD_3`）、INT2=摇晃（`L_WAKEUPAD_4`） | `pinmap.h:12-13` |
| 实测基线 | 静止 Z≈510 mg，X≈±8 mg；`demo_SC7A20H` 在 I2C0 上**真机工作正常**（2026-11-24 用户确认） | `demo_sc7a20h.md:54-56`（2026-10-09） |

**代码路径（C6）**：demo 与 PAL 走 0 号口，已验证可用；SAL 服务另显式
`liot_I2cInit(liot_i2c_2, ...)`（`driver/src/sc7a20h/SAL/sc7a20h_service.c:108`），
这条路径**没有真机证据**，不要当可用实现。写新代码只走 demo/PAL 那条，且不要与 SAL 同时初始化。

**宏名与端口号（事实）**：`pinmap.h:5-8` 的宏叫 `SC7A20H_I2C1_*`，实际配的是 0 号口
（`sc7a20h_hal_cfg.c:9`）。读宏名不要当端口号，端口以 `liot_I2cInit()` 的第一个实参为准。

**推导**：本板只有三轴加速度，没有陀螺仪链路，不能叫六轴 IMU。

## 10. GNSS（C1161W）

| 项 | 值 | 来源 |
| --- | --- | --- |
| 型号 | `C1161W`（`CC1161W` 是笔误） | 用户 2026-11-24 确认 + 图纸 |
| 总线 | UART2，RX 模组脚 55 / TX 56，func 2 | `iodriver.ini:1-6`、`demo_gnss.c:335-363` |
| 参数 | 115200 8N1，上电后等 500 ms | `demo_gnss.md:22-28` |
| 电源 | 与其它外设同一套 `L_GPIO_25/27` + 3.3 V | 同上 |
| 天线 | **板载 IPEX 座**（复用同一 IPEX 天线口），不是板载陶瓷 | 用户 2026-11-24 |
| 前端 | IPEX → ESD → 0 Ω → SAW（U401）→ 匹配 → LNA（U402）→ 模组 GNSS 输入（U101A:88） | 图纸 P5 |
| 数据 | NMEA 解析 + AGNSS 辅助数据查询/注入 | `demo_gnss.md:17-19` |

**定位能力（C8）**：**有效定位（fix=1）尚无真机记录**，只有 `fix=0` 的链路级日志
（`demo_gnss.md:72-86`）。天线是 IPEX 外接，**必须插天线再测**，否则 `fix=0` 属正常。

**推导**：GNSS 串口经 Q400 + D401 做电平转换（图纸），不是普通 CMOS 直连；
改波特率/极性前先量两侧波形。

## 11. 电池与充电

### 11.1 电流通路

```
VBUS(USB) ──> ETA40543 ──> VBAT_Li ──> 电池
                                └─Q100 电源路径─> VBAT ──> 模组 42/43 / U103(3V3) / U104(AON_3V3)
电池采样：VBAT_Li ──Q102(PMOS)── R128 2×47K = 94K ─┬─ ADC1(模组脚 96)
                                                   R129 47K ─ GND
控制：模组脚 25 (STATUS/ADC_CTRL) ── Q101(NPN) ── Q102 栅极
```

分压比 **3:1**（`R128`=2×47K、`R129`=47K，2026-11-24 确认；早期板是 47K/47K = 2:1）。

**事实**：器件与位号来自外部图纸 P4 与仓库内的
[电池 ADC 电路说明](L_CT4IT02_1698W_SCH_Battery_ADC.md)；
`ADC_CTRL` 高电平闭合分压支路，低电平断开消除漏电。

### 11.2 两套采样通路（别混）

| 通路 | 走哪里 | 分压 | 状态 |
| --- | --- | --- | --- |
| `vbat`（默认） | 片内 VBAT 通道，固定 6/32，量程 2.2–4.8 V | 内部，不受板级分压影响 | **已验证**：2026-11-13 带电池，与万用表差 −78 mV（−1.8%） |
| `aio` | 外部 PIN25/PIN96 按需分压支路 | 当前板 **3:1**（`R128`=2×47K=94K / `R129`=47K） | 旧 2:1 板上偏低约 41%（4202 vs 2532 mV）；**3:1 板未标定**，用前先与万用表对一次 |
| `bypass` | 外部支路直采 | 同上 | 旧 2:1 板上削顶（2.16 V 超 1.6 V 满量程）；3:1 板**未验证** |

出处：`demo_battery.md:159-173`、`demo_battery.md:213-217`。**结论**：默认只用 `vbat`；
外部支路在 3:1 板上理论可用但没标定，动之前先量 `R128`/`R129` 并与万用表比对。

### 11.3 充电路径

| 项 | 值 | 来源 |
| --- | --- | --- |
| 充电 IC | ETA40543（线性，ISET 电阻决定电流） | 外部图纸 P4 U102 |
| STAT | 模组脚 54 / pad 18，开漏低有效 | `demo_battery.md:140` |
| STDBY | 模组脚 80 / pad 19，开漏低有效 | `demo_battery.md:141` |
| 四态解码 | STAT 低→charging；STDBY 低→full；都高→idle；都低→fault | `demo_battery.md:43` |
| 采样策略 | 500 ms 轮询 + 两拍消抖 | 同上:44 |

**分压比（2026-11-24 已确认）**：当前板 `R128` 最终改为 **2×47K = 94K**、`R129` = 47K，
即 **3:1** —— 与工程 `config:64-65` 的 `DIV_NUM=3`/`DIV_DEN=1` 一致。外部图纸与
`pinmap.h:34-36` 写的 47K/47K（2:1）是**早期板**，`demo_battery.md` 里两种说法并存就是
新旧板混写。受影响的是 `aio`/`bypass` 换算，**不影响默认的 `vbat`**。

**待核验**：真实 `full`（STDBY 拉低）未闭环，也**没有可看的转灯**（LED300 未装配），
只能靠软件读脚；未接电池时 VBAT 通道读到 4196–4233 mV 的浮空电平（2026-11-23 实测），
因此窗口放宽到 2800–4300 mV（`config:67-73`）。

**摄像头复用**：模组脚 54/80 在 `L_GPIO` 命名里属于摄像头复用脚，本 demo 不与 camera
demo 同开（`demo_battery.md:64`）。

## 12. 按键与状态指示

**事实**：PWRKEY 在模组脚 7，侧键对地，`C100` 1 µF 去抖、`D100` TVS（外部图纸）。
底包提供 pwrkey 服务；默认长按执行硬关机。

**源码实现（`demo_button.md:63-80`，2026-11-23 对底包 `ap_lierda_app.elf` 的反汇编结论）**：

| 事实 | 影响 |
| --- | --- |
| `liot_pwrkey_callback_register()` 是单槽覆盖式，传 `NULL` 恢复底包回调 | 回滚只需一行；注册晚了会被底包覆盖 |
| 回调跑在 512 B 栈的 `pwrKeyTask` | 回调里不能打日志、分配、阻塞，只能投递队列 |
| 长按阈值是**有符号 16 位** | 合法 1..32767 ms；越界会变成负 tick，代码用 `#error` 挡 |
| 事件顺序 PRESS → LONGPRESS → REPEAT(500 ms) → RELEASE | 状态机不必自己计时 |
| `liot_power_down()` 请求后立即返回 0 | 返回值不代表关机成败，要闩锁防重入 |

**状态灯（2026-11-24 已确认）**：LED300 **未装配**，板上没有任何可编程指示灯；
图纸上它本由充电 IC 的 `STDBY_STATE` / `CHG_STATE` 驱动（电源指示，非 RGB/WS2812），
`R300/R301/R310/R311` 位号在 P5 上重复出现也说明这一块改过版。
**影响**：充电/满电/故障只能从软件读 STAT/STDBY（模组脚 54/80）判断，
"看灯判断"类需求直接回绝；需要可见反馈就用屏幕。

## 13. USB、USIM 与天线

| 接口 | 连接 | 状态 |
| --- | --- | --- |
| USB | Type-C：VBUS / D+ / D- 到模组 59/60/61；CC 各 5.1 kΩ 下拉（Sink） | USB 2.0 Device；无 Host/OTG 供电路径 |
| 烧录 | 下载口描述串 `Lierda QDLoade Port`（厂商拼写，照抄） | 仅 Windows 可烧录 |
| AT / 日志 | AT 口描述串 `Lierda At Port`，115200，AT 与应用日志同口 | `docs/AI_CONTEXT.json` port_model |
| USIM | 贴片 MFF2，模组脚 11–14 | 无卡检测脚；热插拔流程**待核验** |
| 蜂窝天线 | `ANT100`，模组脚 35 经 C110 100 pF 串联 | 50 Ω，靠近天线布局 |
| GNSS 天线 | 板载 **IPEX 座**（复用同一 IPEX 天线口）→ ESD → 0 Ω → SAW（U401）→ 匹配 → LNA（U402）→ 模组 GNSS 输入脚（图纸 U101A:88） | 50 Ω；SAW/LNA 地单独下主地；**必须外接天线** |

端口一律按**描述字符串**识别，不写死 `COMx` 的具体号；抓日志与烧录命令见
[FLASH_USAGE.md](../../../../tools/flashtools/FLASH_USAGE.md)。

## 14. 存储与内存预算

**先记住一条（2026-12-02 核对）**：这颗模组说的"8 MiB RAM"是 **PSRAM 总量**，应用能用的
静态 RAM 只有 **2 MiB**（底包切好的 `appsdkRam`），另约 **5.08 MiB** 是走
`liot_rtos_malloc()` 的 PSRAM 堆。两块互不回流，2 MiB 应用侧改不了。

### 14.1 Flash

| 项 | 值 | 来源 |
| --- | --- | --- |
| 内部 Flash | 8 MiB：底包 `ap img` `0x1C8000`；应用分区 `appsdk` `0x2B4000`（约 2.70 MiB）；文件系统 `fs` `0x2B2000`（约 2.70 MiB） | `components/basePkg/F9D_A/partition_info.txt:19,23,37` |
| 应用链接上限 | `0x4A8000`（约 4.66 MiB）：`CODE_REGION_ADJUST=0x1F4000` **只抬链接器上限**；镜像超过 2.70 MiB 会写进 `fs` 分区（`0x525000` 起），工具链是否拦截**未验证** | 工程 `config:8`、`kernel/include/mem_map.h:64-68` |
| 外部 Flash | 8 MiB（P25Q64），共享管理器 + 引用计数 | §8 |
| NVRAM 保留分区 | 2 KB；**单次写 ≤512 B**，写 2048 B 会让模组硬复位 | `demo_kv.md:55-59`（2026-10-18 实测） |

### 14.2 RAM（最容易误判的一笔账）

| 项 | 值 | 来源 |
| --- | --- | --- |
| PSRAM 总量 | 8 MiB（"8 MiB RAM" 指的就是它） | `components/basePkg/F9D_A/mem_map.txt:751-754` |
| 应用静态区 | **2 MiB**（`appsdkRam` @`0x0C600000`）：`.data/.bss/stack` 的上限 | `partition_info.txt:39`、`kernel/app.ld:5-6` |
| 系统堆（动态） | **5,324,540 B ≈ 5.08 MiB**（底包 `cust_heap_size`；上板实测 `total=5324540`，2026-11-25 `demo_ui_kit`）；`liot_rtos_malloc()` 全部落在这里 | 底包 ELF 符号 `heap_endAddr_psram` / `end_ap_data_psram`、`demo_ui_kit.md` §内存 |
| 协议栈 + 平台 | 其余约 0.9 MiB（CP P0 + AP 平台 P0/P1/P2） | `mem_map.txt` + 底包 ELF |
| LVGL 双全帧缓冲 | 506 KB，**由 `malloc` 从堆里拿**，不占 2 MiB 静态区 | `driver/src/lvgl/lvgl.c:157-158` |
| 截图整帧缓冲 | 259,200 B，同样走堆（`malloc`） | `ui/docs/screen_capture.md:56` |
| 屏幕整帧素材 | 259,200 B/帧（RGB565） | 由分辨率推算 |
| 音频素材 | 1 kHz 单声道 16 bit 32,000 B/秒 | `demo_audio_es8375.md:118-121` |

**三条硬事实**：

1. 2 MiB 是底包编译期常量（`RAM_UAERS_APP_REGION_SIZE`），应用工程改不了；只改本仓
   `partition_info.txt` 或加 `-D` 会让 `.bss` 长进堆，运行时随机踩内存。
2. 静态区用不满**不会**回流给堆，堆不够也借不到静态区。
3. 大缓冲（LVGL 帧、抓图、模型/资源缓存）一律走 `liot_rtos_malloc()`；常驻超过 2 MiB 的
   数据放外挂 Flash 流式读，不要写成静态数组。

**NVRAM 三条纪律**：批量合并后一次 `flush()`；同值写入不落盘；整分区写入会复位。
分区是共享资源，`demo_nvm.c` 也写 offset 0..44。

## 15. 构造期互斥（改开关前先看）

工程 `Makefile` 用 `$(error)` 把硬件冲突挡在编译前，**不要绕过它们**：

| 冲突 | 表现 | 处理 |
| --- | --- | --- |
| 睡眠独占外设 | `HWDEMO_SLEEP_EN=y` 时不能与其它外设 demo 同编 | 单独编一次验证 |
| 两套音频 | MP3 / ES8375 / 计算器 / 睡眠争同一音频硬件 | 选一套 |
| 同一 LittleFS 窗口 | `HWDEMO_EXTFLASH_MODE=fs` 与照片库同开 | 改 `raw` 或关照片库 |
| 旧开关混用 | 新旧 extflash 开关同时出现 | 只留新开关 |
| 屏使用者重复 | 多个页面各自初始化屏 | 一个固件一个屏使用者 |

写命令前先静态验一遍：`python .agents/tools/build/check_app_combo.py --command "<整条编译命令>"`
把 11 条 `$(error)` 约束静态化（0.1 秒出结论，不用工具链）；
新增模块的挂载完整性用 `python .agents/skills/lsdk-new-feature/scripts/check_feature_wiring.py`。

## 16. 冲突与已确认项

C1–C7 已给出结论（C2/C3/C4/C7 由用户 2026-11-24 确认），保留记录是为了让后来者知道
"图纸/注释与实物不一致"这件事发生过；C8–C10 仍待闭环，**不要顺手修好**，先并列记录。

| # | 事项 | 两边证据 | 结论与处理 |
| --- | --- | --- | --- |
| C1 | 模组型号 | 原理图 U101=`NT26F6D0`；工程与实物 V01=`NT26F9D0` | **已确认（2026-11-24）**：V01 为 `NT26F9D0`，图纸是旧版；脚号只作连线参考 |
| C2 | 外部 Flash 容量 | 图纸标 `P25Q32SH`（按型号 4 MiB）；实物 `P25Q64` 8 MiB；源码按 8 MiB | **已确认（2026-11-18 实物 + 2026-11-24 用户复核）**：8 MiB；**不要**照图纸改成 4 MiB |
| C3 | 电池分压比 | 图纸/`pinmap.h` 2:1；`config` 3:1；`demo_battery.md` 新旧板混写 | **已确认（2026-11-24）**：`R128`=2×47K=94K、`R129`=47K，即 **3:1**；图纸/旧文档是 2:1 早期板 |
| C4 | `L_GPIO_25/27` 对应哪路 LDO | `pinmap.h` 称 25=脚 106=LDO3V3；`demo_sleep` 最初称 25=AON_3V3、27=VCC3V3；2026-11-24 曾反转为 25=主 3V3 | **2026-12-22 用户更正**：25=`LDOAON33_EN`（脚 20，AON_3V3），27=`LDO33_EN`（脚 16，主 3V3）；`demo_sleep` 代码、L0 断言与文档已按此同步 |
| C5 | UART0 与 I2C0 共线 | 原理图模组脚 38/39 同时是 `U0_RX/TX` 与 `I2C0_SDA/SCL` | 调试走 AT 口（USB），不要把 UART0 当普通串口与 I2C0 同时用 |
| C6 | SC7A20H 用哪个 I2C 口 | demo/`demo_SC7A20H` 走口 0 且**真机工作正常**（2026-11-24）；SAL 服务用 `liot_i2c_2` | demo 路径为准；SAL 那条路径不可信，除非另行验证 |
| C7 | GNSS 型号与天线 | 图纸 `C1161W`；注释/日志 `CC1161W`；天线是板载 IPEX 座 | **已确认（2026-11-24）**：型号 C1161W，`CC1161W` 是笔误；天线经 IPEX 外接 |
| C8 | GNSS 定位 | 只有 `fix=0` 的链路日志 | 不得声称"定位可用" |
| C9 | 触摸中断 | `demo_lcd` 多配一个模组脚 6/`L_GPIO_21` 中断；`lvgl.c` 没有 | 不要复制第二段中断配置 |
| C10 | 满电状态 | 只在 ~93% 测过，STDBY 未真实拉低 | `full` 解码与 UI 文案仍属未闭环 |

## 17. 新功能的落点与接线

### 17.1 加一个硬件页面/demo

1. 建目录 `demo/src/demo_<name>/`，含 `<name>.c`、`<name>_core.h`（纯逻辑，可宿测）、
   `docs/`、`test/`。
2. 在 `demo/src/0demo_main.c` 加 `#ifdef HWDEMO_<NAME>_EN` 声明与线程创建。
3. 在工程 `config` 加默认值（`?= n`），在工程 `Makefile` 的 demo 分支加挂载块
   （逐个 `.o` + `-I` + `-D`），冲突项用 `$(error)` 挡住。
4. 上电顺序照 §4.2，等待时间按 §4.2 表；引脚常量优先放 `pinmap.h`。
5. 屏幕是**圆形 360×360 触摸屏**：布局按 §6 的宽度表收窄、可点控件放在 254×254 内切方块里，
   调光记住 PWM **反相**（裸 PWM 用 `100 - brightness`）。
6. AT 命令不要自己建表，交给 `demo/src/demo_atcmd/`（一张固件一张表）。
7. 宿主测试登记到 `examples/L_CT4IT02_1698W/tests/Makefile`；
   L0 契约用例同步加（`tests/autotest/README.md`）。

### 17.2 加可复用器件驱动

放 `driver/src/<device>/`，分 HAL（`liot_*` 调用）与 PAL/纯逻辑两层；
引脚、地址、量程等常量进 `pinmap.h` 或驱动配置头，**不要散落在 `.c` 里**。
阻塞式总线操作不得放进按键回调。

### 17.3 加完必须自问

- 这个资源§5.3 里归谁？我会不会变成第二个所有者？
- 电源域对不对（3V3 还是 AON_3V3）？关的时候有没有人还在用？
- 引脚号写的是哪一层（模组脚/pad/GPIO）？
- 有没有引入第二条同口总线、第二个 ADC 实例、第二张 AT 表？

## 18. 验证入口与优先级

| 入口 | 能证明什么 | 命令 |
| --- | --- | --- |
| 构建 | 只证明能编译 | `.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo`（Windows）；Linux 用 `make` |
| 烧录 + 身份 | 固件真上了板、模组身份对 | `python tools/flashtools/flash_cli/flash.py <pkg> --verify --post-check` |
| 一键闭环 | 烧录→boot→AT 裁决 | `python tools/flashtools/flash_cli/vibe.py` |
| 抓日志 | 启动顺序、失败点 | `python tools/flashtools/flash_cli/capture_log.py --reset --seconds N` |
| 分层测试 | L0 契约 / L1 宿测 / L2 产物 / L3 真机 | `python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level ...` |

**纪律**：交付必须分开报 `Build` / `Host tests` / `Device tests` / `Unverified` 四行；
"编译通过"不等于"板上验证通过"，没有真机证据的一律写"未验证"并给出验证方法。

## 19. 症状速查

| 症状 | 先查 |
| --- | --- |
| 屏不亮但背光亮 | 屏复位 78 是否拉过、QSPI 口/51 MHz、GC9B72 型号、亮度是否 0 |
| 屏亮但花屏/偏色 | byte order、RGB565 配置、面板初始化序列；一次只改一个变量 |
| **只有局部**竖直彩条、条内文字被挤歪，其余正常 | 该次刷新的起始列是奇数（写源只有 2 字节对齐）：让重绘从第 0 列开始整屏重绘，见 §6 写屏对齐约束；抓帧看不出这类故障 |
| 圆屏四角的内容看不到 / 按钮点不到 | 四角不在可视区；改 `LV_ALIGN_TOP_MID` + 按 §6 宽度表收窄，别用 `TOP_LEFT/RIGHT`、`BOTTOM_*` |
| 亮度反了（0 最亮 / 越调越暗）或关不黑 | 背光 PWM **反相**：先按 §6 标定 `set_brightness` 实际映射；裸 PWM 用 `100 - brightness` |
| 触摸无反应 | I2C1 66/57 func 2/3、地址 0x2C、复位 28、中断 19 上拉 |
| 触摸有反应但边缘点不动 | 触摸面板是圆形，四角本身不在有效区；把控件移进内切圆（约 254×254 居中方块） |
| 音频没声 | 2 s 上电窗口、`L_GPIO_25/27` 是否拉高、是否被 `xiaozhi` 抢占、`play ret` 值 |
| 录音全零 | 单麦接线、codec 通道选择；本板无硬件 AEC |
| 读不到 Flash | `demo_extflash_mgr` 是否被绕过、SPI1 pad 63/62/49/64 func 1、3V3 是否上电 |
| Flash 初始化偶发复位 | 是否两个任务同时初始化（非幂等）；睡眠唤醒后是否先回 NORMAL |
| 加速度全 0 | I2C0 38/39、地址 0x19、AON_3V3 是否上电 |
| GNSS 无数据 | UART2 55/56 func 2、115200、500 ms 上电等待、天线朝上/室外 |
| 电池读数为 0 或 4.2 V 恒定 | 接没接电池；`vbat` 通道在未接电池时读到浮空 4.2 V 属正常 |
| 电量百分比不动 | EMA 与新值权重、窗口 2800–4300 mV、是否用了 `vbat` 源 |
| 充电状态不翻转 | STAT 54 / STDBY 80 的电平与上拉；`full` 未闭环属已知 |
| 长按 0.5 s 就关机 | 接管没成功（走底包原生路径），看 `register failed`；注册前等 200 ms |
| 深睡还有 ~230 µA | 漏调 `Liot_AonPowerCtl(false)`（会退到 SLEEP1）；或主 3V3（`L_GPIO_27`）没降（旧 ~207 µA 读数归因待复测） |
| 烧录失败/端口不对 | 端口按描述字符串找 `Lierda QDLoade Port`；AT 口是 `Lierda At Port` |
| 按 8 MiB RAM 做预算，结果链接报 RAM 溢出或大块 `malloc` 失败 | 应用静态区只有 2 MiB（`appsdkRam`），动态只有约 5.08 MiB 的 PSRAM 堆：先看 §14.2 的三段账，大缓冲改走堆或外挂 Flash |
| 编译过了但板子没变 | 改的是 `-D` 开关却用了增量 `build`；开关类必须 `all` |
| 需求里出现 Wi-Fi / 蓝牙 / 局域网 | 本板**不支持**（V01 / V02 都没有），只有 Cat.1 bis 蜂窝；先回绝再谈蜂窝侧替代 |
| 需求要"加个指示灯/看灯判断" | 板上**没有指示灯**（LED300 未装配）；可见反馈只能用屏幕 |

## 20. AI 提交前自检

- [ ] 引脚/地址/容量都是抄仓库里已有的写法或本文表格，没有从原理图脚号推 `L_GPIO_x`。
- [ ] 没有创建第二条同口 I2C/SPI 总线、第二个 ADC 实例、第二张 AT 表、第二个屏使用者。
- [ ] 上电/断电顺序与 §4 一致；新增等待时间写清了理由，没有把经验常量说成器件时序。
- [ ] 破坏性操作（擦除、格式化、整片写）已确认窗口并取得用户授权。
- [ ] 新增硬件结论带出处与日期；没实测的写"未验证"并给出验证方法。
- [ ] 内存/Flash 预算按 §14 的三段账算过（静态 2 MiB / 堆约 5.08 MiB / 应用分区 2.70 MiB），
      没有把"8 MiB RAM"当可用 RAM。
- [ ] 编译通过已跑；涉及硬件的改动列出"必须上板验证"的项，没把编译当验收。
- [ ] `git status` 只包含任务范围内改动，用户已有改动保持不动。

## 21. 待确认清单（2026-11-24 已闭环 7 条，余 5 条）

2026-11-24 用户答复闭环了：Q1 模组型号、Q2 分压比、Q3 两路 LDO 映射、Q4 `VDD_EXT` 电压、
Q5 的型号与天线形态、Q6 Flash 容量、Q7 LED300 装配情况；其中 **Q3 的两路 LDO 控制脚
映射已于 2026-12-22 由用户更正为 `L_GPIO_25`=AON_3V3、`L_GPIO_27`=主 3V3（旧记录作废）**。
`demo_sleep` 的文案也按 Q12 一并更正。下面只剩**仍缺一手证据**的项：文档按"现状口径"
处理，**用户答复后先改这一节与对应章节，再改 `specifications.md`**，不要自己拍板。

| # | 待确认 | 现状写法（缺证据时的保守口径） | 影响面 |
| --- | --- | --- | --- |
| Q5 | GNSS 有没有**户外有效定位（fix=1）**的记录 | 只有 `fix=0`，写着"必须插 IPEX 天线再测" | 定位能力表述（C8） |
| Q8 | 图纸外是否有未焊接外设（摄像头/TF/马达/蜂鸣器/电池 NTC） | 只写"可见图纸未画"，不升级成"绝对没有" | 能力边界表述 |
| Q9 | 电池容量/型号、整机尺寸重量、Cat.1 频段 | 全部列在 `specifications.md` §6"没有依据" | 对外规格 |
| Q10 | 是否有硬件复位键（RESET 脚 15 只到测试点） | 写"无复位键，只有测试点" | 变砖恢复流程 |
| Q11 | 3:1 板上 `aio`/`bypass` 要不要标定（现在默认只用 `vbat`） | 标"未标定"，用前先与万用表对一次 | 外部 ADC 支路可用性 |
