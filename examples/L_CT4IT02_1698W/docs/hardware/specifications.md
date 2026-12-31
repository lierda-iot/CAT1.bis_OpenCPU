# 产品规格（specifications.md）

> 适用：`L_CT4IT02_1698W`（V01 / V02）对外可讲的规格。
> 最后核对：2026-12-02（补 §4 的内存与内部 Flash；其余 2026-11-24）。
> 本文只写**有出处**的规格；仓库里没有的维度集中列在"没有依据的规格"，不要替它编数字。
> 引脚、总线与运行约束见 [board-guide.md](board-guide.md)。

## 1. 整机

| 项目 | 规格 | 依据 |
| --- | --- | --- |
| 形态 | **圆形** 360×360 触摸屏开发板（手表形态；同板也用于"吧唧"相册页），四角不在可视区 | `docs/product/board-contract.md`、`demo/src/demo_battery/docs/demo_battery.md`；圆形由用户 2026-11-24 确认 |
| 平台 | EC718 系列 OpenCPU（QSPI 屏仅 EC718M 支持） | `demo/src/demo_lcd/demo_lcd.c:784-789` 注释 |
| 模组（V01） | `NT26F9D0` + 底包 `F9D_A` | `examples/L_CT4IT02_1698W/AGENTS.md` |
| 模组（V02） | `NT26F8D0` + 底包 `F8D_A` | 同上 |
| 网络 | 仅 Cat.1 bis 蜂窝，AT 能力由底包提供；频段与制式以模组手册为准。**无 Wi-Fi、无 BLE** | 仓库名、`docs/AI_CONTEXT.json` 模组表；无线制式由用户 2026-11-24 确认 |
| SIM | 贴片 MFF2 USIM（板上无卡座） | 外部 V01 原理图解析：U100 `MFF2-XD` |
| 尺寸 / 重量 | **未提供** | — |

## 2. 人机

| 项目 | 规格 | 依据 |
| --- | --- | --- |
| 显示 | **圆形**面板 360×360（直径 360 px，四角不可见），GC9B72，QSPI（LSPI2 / CS0 / 51 MHz） | `demo/src/demo_lcd/demo_lcd.c:907-927`；圆形由用户 2026-11-24 确认 |
| 背光 | PWM0 调光，控制脚模组脚 100；**PWM 反相**（占空比越大越暗） | 同上；反相由用户 2026-11-24 确认 |
| 触摸 | BL6178 电容触摸，**圆形触摸面板**（有效区与外屏可视圆一致），I2C1，地址 0x2C | `demo/src/demo_lcd/demo_lcd.c:823-847`；圆形由用户 2026-11-24 确认 |
| 按键 | 1 个用户可见键：PWRKEY（短按/长按；长按阈值默认 2000 ms） | `demo/src/demo_button/docs/demo_button_pwrkey.md` |
| 指示灯 | **无（LED300 未装配，2026-11-24 确认）**；图纸上本由充电 IC 状态脚驱动，不可编程 | 用户确认；外部 V01 原理图解析：U102 STAT/STDBY → LED300 |
| 音频输出 | 单扬声器（差分 SPK_P/SPK_N），ES8375 内置功放，无外置 PA 控制脚 | 外部 V01 原理图解析：U200/CON200；`demo_audio_es8375.c:107-119` |
| 麦克风 | 单模拟麦（差分 MIC_P/MIC_N） | 外部 V01 原理图解析：U201 |

## 3. 传感与定位

| 项目 | 规格 | 依据 |
| --- | --- | --- |
| 加速度 | SC7A20HTR 三轴，I2C 地址 0x19，双中断（INT1 敲击 / INT2 摇晃） | `driver/src/sc7a20h/PAL/sc7a20h_def.h:19-33`、`pinmap.h:12-13` |
| 定位 | C1161W GNSS（型号已确认 2026-11-24），UART2 115200，板载 SAW 滤波 + LNA，天线为板载 IPEX 座（外接） | 外部 V01 原理图解析：U400/U401/U402；用户确认；`demo/src/demo_gnss/demo_gnss.c` |
| 定位可用性 | 链路与 NMEA 解析已验证；**有效定位（fix=1）尚未记录** | `demo/src/demo_gnss/docs/demo_gnss.md:72-86` |

## 4. 存储

| 项目 | 规格 | 依据 |
| --- | --- | --- |
| 内存（PSRAM） | 8 MiB 总量；应用静态区 **2 MiB**（`appsdkRam` @`0x0C600000`）+ 系统堆 **约 5.08 MiB**（`liot_rtos_malloc`） | `components/basePkg/F9D_A/partition_info.txt:39`、底包 ELF `heap_endAddr_psram`/`cust_heap_size` |
| 内部 Flash | 8 MiB：应用分区 `appsdk` 约 2.70 MiB、文件系统 `fs` 约 2.70 MiB；链接上限 4.66 MiB 是工程配置，**超过 2.70 MiB 会压 `fs`** | `partition_info.txt:23,37`、工程 `config:8` |
| 外部 Flash | P25Q64，8 MiB（`0x00800000`），SPI1（2026-11-24 用户复核） | `demo/src/demo_extflash/docs/demo_extflash.md:8`、实测日志 `flash ready total=0x00800000` |
| 键值存储 | NVRAM 保留分区 2 KB，**单次写入 ≤512 B** | `demo/src/demo_kv/docs/demo_kv.md:55-59` |
| 屏幕素材 | 整帧 360×360 RGB565 = 259,200 B；LVGL 双全帧缓冲约 506 KB（`malloc` 走堆，不占 2 MiB 静态区） | `driver/src/lvgl/lvgl.c:157-158` |

## 5. 供电

| 项目 | 规格 | 依据 |
| --- | --- | --- |
| 电池 | 单节锂电（1S），接插件 3 pin（VBAT / NTC / GND） | 外部 V01 原理图解析：CON101；容量**未提供** |
| 充电 | ETA40543 线性充电，USB 5 V 输入，状态脚 STAT / STDBY 可读 | 外部 V01 原理图解析：U102；`demo_battery.md:42-45` |
| 电源域 | `VBAT` / `3V3` / `AON_3V3` / `VDD_EXT`（1.8 V）；后两者受模组脚控制 | 外部 V01 原理图解析；用户 2026-11-24 确认 `VDD_EXT`=1.8 V；`board-guide.md` §4 |
| USB | Type-C，USB 2.0 Device（烧录 + 日志 + AT），无 Host/OTG 供电路径 | 外部 V01 原理图解析：CON100 |
| 电流（关射频） | SLEEP1 55 µA（RAM 保持）/ SLEEP2 13 µA（RAM 掉电） | `demo/src/demo_sleep/docs/demo_sleep_用户使用说明.md:12-19` |
| 电流（联网待机） | **未测** | 同上 §8 |

## 6. 没有依据的规格

下面这些经常被问到，但仓库与原理图都不能给数，**不要编**：

- 整机尺寸、重量、外壳材质、防水等级。
- 电池容量（mAh）、充电电流实测值（原理图只标注了设计计算值 302.1 mA）。
- 续航时间、联网待机电流、eDRX / PSM 能力（当前底包未编译 `AT+CPSMS` / `AT+CEDRXS`）。
- 屏幕亮度（nit）、色域、对比度；喇叭功率、灵敏度。
- GNSS 定位精度、TTFF（尚无有效定位记录）。
- 摄像头、陀螺仪、TF 卡、电机、WS2812 —— 本板上**没有**这些链路（可见页范围内）；
  引用时按"可见图纸未画"表述，不要升级成"绝对不支持"。

## 7. 明确不支持（不要再找）

| 项 | 结论 | 依据 |
| --- | --- | --- |
| Wi-Fi | **不支持**（V01 / V02 均无） | 用户 2026-11-24 确认 |
| BLE / 蓝牙 | **不支持**（V01 / V02 均无） | 用户 2026-11-24 确认 |
| 指示灯 / 状态灯 | **没有**（LED300 未装配） | 用户 2026-11-24 确认 |

无线只有 Cat.1 bis 蜂窝一条链路。看到"配网/蓝牙音箱/局域网"这类需求，先告诉用户
本板做不到，再讨论蜂窝侧替代方案；不要去翻 SDK 里的 Wi-Fi/BLE 驱动或 AT 命令。
要看充电/网络状态的可见反馈，用屏幕，不要答应"加个指示灯"。
