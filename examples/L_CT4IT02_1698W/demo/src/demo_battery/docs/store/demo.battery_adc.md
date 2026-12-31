---
id: demo.battery_adc
name: 电池电压
summary: 电池电压采样、滤波与电量百分比。
category: 电池与电源
tags: 电池, 电压, 采样, 电量
publisher: Lierda
---

# 电池电压

## 玩法
1. 以 `BUILD_MODE=demo`、`HWDEMO_BATTERY_ADC_EN=y` 编译并烧录，复位后等待约 3 秒（本轮不烧录）。
2. 观察串口每 3 秒输出一组 `[bat_adc]` 日志，包括滤波电压、电量百分比与等级。
3. 在 AT 口用 `AT+BAT?` 读取电压/百分比/充电状态，用 `AT+BATSRC?` 查看采样源，用 `AT+BATSRC=aio` 等切换采样源。
4. 用 `AT+CHG?` 查看充电状态与引脚原始电平，必要时用 `AT+CHG=full,100`、`AT+CHG=fault` 做台架强制，用 `AT+CHG=real` 恢复真实状态。

## 预期
未实测（本轮未上板）：复位约 3 秒后预期出现 `[bat_adc] demo start board=L_CT4IT02_1698W source=vbat`，随后每 3 秒输出 `vbat=...mV filtered=...mV pct=...%`、`level=...` 等日志；`AT+BAT?` 预期回 `+BAT: <mv>,<percent>,<state>`，`AT+BATSRC?` 回当前采样源，`AT+CHG?` 回充电状态与 `chrg=/stdby=` 原始电平。未接电池或分压配置不匹配时读数可能无效并带告警；`aio` / `bypass` 是否适用于本板取决于分压比设置。

## 依赖
`HWDEMO_BATTERY_ADC_EN=y`（`BUILD_MODE=demo`）；默认 `vbat` 源使用片内 VBAT 通道，充电状态读取 ETA40543 的 `STAT`（PIN54）/ `STDBY`（PIN80）；`aio` / `bypass` 源需要 PIN25（`L_GPIO_26`）与 PIN96 外部分压支路，且 54/80 与摄像头复用、不能和 camera demo 同开；无网络依赖。

## 适合
验证电池电压采样、OCV 换算、EMA 滤波与充电状态解码，或通过 AT 命令做电池相关调试；二次开发可调整分压比、电量曲线与采样窗口。

## 备注
详细技术说明见 [技术说明](../demo_battery.md)。本条目是无屏的 ADC/充电服务与 AT 探针，不带页面；带屏形态见 `demo.battery_ui`。AT 命令还受 `HWDEMO_ATCMD_EN` / `HWDEMO_ATCMD_BAT_EN` 控制（默认开启），与占用 AT 表的 tone/MP3 demo 同开时可能不可用。
