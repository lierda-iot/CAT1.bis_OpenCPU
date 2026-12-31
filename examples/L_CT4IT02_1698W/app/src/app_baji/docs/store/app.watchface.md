---
id: app.watchface
name: 地球表盘
summary: Earth 2015 表盘应用：时间与地球皮肤同屏。
category: 显示与 UI
tags: 表盘, 时钟, 地球皮肤, 指针
publisher: Lierda
---

# 地球表盘

## 玩法
1. 启用表盘应用后进入 TIME 表盘页（仅启用表盘时上电直接进入）。
2. 页面每秒读取设备 RTC 时间并刷新表盘。
3. 默认 Earth 2015 皮肤以地球表盘图和时、分、秒三根指针显示时间。
4. 将 `APP_WATCHFACE_EARTH_2015_EN` 设为 `n` 后改为显示数字时钟 `HH:MM:SS`。

## 预期
未实测（本轮未上板）：应在 360×360 屏上看到 Earth 2015 皮肤和随时钟转动的时、分、秒指针；读取 RTC 失败时按内部计时继续走；关闭 Earth 2015 皮肤后应显示数字时钟。

## 依赖
编译开关 `APP_WATCHFACE_EN=y`（Earth 2015 皮肤开关 `APP_WATCHFACE_EARTH_2015_EN` 默认 `y`）；使用 360×360 屏与设备 RTC；无额外外设，无网络依赖。

## 适合
常驻桌面表盘；二次开发可替换地球皮肤、指针素材或数字时钟样式。

## 备注
Earth 2015 皮肤与指针逻辑位于共享 UI 的 `ui/watch_earth_2015`，时间页由 GUI Guider 生成的 `setup_scr_time` 提供。
