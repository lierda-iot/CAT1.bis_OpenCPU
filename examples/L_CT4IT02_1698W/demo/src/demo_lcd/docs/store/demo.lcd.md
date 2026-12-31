---
id: demo.lcd
name: LCD 显示
summary: 原生屏驱与触摸演示：图元、背光与坐标日志。
category: 显示与 UI
tags: 屏幕, 触摸, 显示, 驱动
publisher: Lierda
---

# LCD 显示

## 玩法
1. 以 `BUILD_MODE=demo`、`HWDEMO_LCD_EN=y` 编译并烧录，复位后等待约 5 秒启动延时（本轮不烧录）。
2. 上电后观察屏幕：等待十字线、Lierda logo、圆/矩形测试图和白屏依次出现，并留意背光亮度变化。
3. 用手指触摸屏幕，查看串口 `[TP] touch0: ...` 日志和屏幕上红蓝触摸点是否跟随移动。

## 预期
未实测（本轮未上板）：复位约 5 秒后预期输出 `==== lcd demo start ====`、`[TP] init ok` 与 `[TP] INT enabled, waiting for touch...`；屏幕预期依次显示十字线、Lierda logo、圆/矩形图形和白屏，触摸时预期出现红色当前点与蓝色上一点，并持续打印触摸坐标；若触摸初始化失败，预期打印 `[TP] init failed!` 后重试。显示与触摸是否正常仍需上板确认。

## 依赖
`HWDEMO_LCD_EN=y`（`BUILD_MODE=demo`）；依赖板载 GC9B72 圆屏（QSPI，LSPI PORT2/CS0，51 MHz）、PWM 背光（pin100）与 BL6178 触摸（I2C1，pin66/pin57，INT GPIO21/pin6）；无网络依赖，占用屏幕和触摸时不能与其他屏幕/触摸 demo 同开。

## 适合
屏幕、背光与触摸链路的 bring-up 和引脚核对；二次开发可替换为自定义图元或改造成 LVGL 页面。

## 备注
详细技术说明见 [技术说明](../demo_lcd.md)。当前源码用 `liot_lcd_*` 原生图元演示屏驱与触摸，不是 LVGL 页面。
