---
id: demo.battery_ui
name: 电池界面
summary: 电池界面：电池轮廓、渐变填充、状态与电压。
category: 电池与电源
tags: 电池, 电量, 充电, 界面
publisher: Lierda
---

# 电池界面

## 玩法
1. 以 `BUILD_MODE=demo` 同时打开 `HWDEMO_BATTERY_ADC_EN=y` 与 `HWDEMO_BATTERY_UI_LVGL_EN=y` 编译并烧录，复位进入电池页（本轮不烧录）。
2. 观察屏幕上的 `BATTERY` 标题、电池轮廓与渐变填充、百分比、状态文字和电压读数。
3. 插拔充电器，观察状态文字与闪电图标是否在 `CHARGING`、`FULL`、`NOT CHARGING`、`CHARGE FAULT` 等状态间变化。
4. 也可在 AT 口用 `AT+CHG=charging` / `AT+CHG=full,100` 强制状态、用 `AT+CHG=real` 恢复，并与 `AT+BAT?`、`AT+CHG?` 对照屏幕读数。

## 预期
未实测（本轮未上板）：启动后预期出现 `[bat_ui] ready`，屏幕显示 `BATTERY`、电池轮廓与渐变填充、百分比、状态文字和 `x.xx V` 电压；`charging` 时闪电脉冲，`full` 时闪电常亮，未收到快照时显示 `SYNCING` 和 `--`。界面只读电池服务的同一份快照，100% 且仍在充电时仅在显示层映射为 `FULL`，`AT+CHG?` 仍回原始引脚状态。

## 依赖
需同时打开 `HWDEMO_BATTERY_ADC_EN=y` 与 `HWDEMO_BATTERY_UI_LVGL_EN=y`（`BUILD_MODE=demo`；仅开 UI 会编译报错）；依赖 GC9B72 360×360 圆屏与电池/充电状态引脚（ETA40543 `STAT`=PIN54、`STDBY`=PIN80），占用屏幕，不能与其他屏幕/触摸 demo 同开，也无网络依赖；PIN54/80 与摄像头复用，不能和 camera demo 同开。

## 适合
验证电池采样到界面显示的完整链路，或二次开发电量视图、充电状态动效与仪表样式。

## 备注
详细技术说明见 [技术说明](../demo_battery.md)。界面与 `AT+BAT?` / `AT+CHG?` 共用电池服务快照；`full`、`fault` 等状态可用 AT 台架强制查看。
