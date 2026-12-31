---
id: app.boot_splash
name: 开机动画
summary: 开机 GIF/静态图快显。
category: 显示与 UI
tags: 开机, 动画, 启动画面, 静态图
publisher: Lierda
---

# 开机动画

## 玩法
1. 启用 `APP_BOOT_SPLASH_EN=y` 后编译烧录，默认 `APP_BOOT_SPLASH_MODE=gif` 播放内置 GIF。
2. 将 `APP_BOOT_SPLASH_MODE` 设为 `static`，或通过 `BOOT_SPLASH_ASSET` 指定素材，可改为静态整帧或自定义 GIF。
3. 上电后在 LVGL 取得面板前播放开机素材。
4. 启动完成后在应用菜单进入“BOOT SPLASH”页，查看本次播放的模式、tag、是否播放与耗时记录。

## 预期
未实测（本轮未上板）：上电后应先在 360×360 面板上看到 GIF 或静态整帧，再进入 LVGL 菜单；串口应出现 `[boot-splash]` 日志，应用内页面应显示本次播放记录。

## 依赖
编译开关 `APP_BOOT_SPLASH_EN=y`（matrix 行同时带 `APP_BAJI_EN=y`；`APP_BOOT_SPLASH_MODE=gif|static` 默认 `gif`）；依赖 360×360 GC9B72 面板与内置素材，播放阶段不依赖 LVGL/AT/触摸，无额外外设；与 `HWDEMO_SLEEP_EN=y` 互斥。

## 适合
自定义开机画面或开机动画；二次开发可替换 GIF 或 360×360 RGB565 静态整帧素材。

## 备注
技术说明见 [boot_splash.md](../boot_splash.md)。静态整帧须为 259200 B。
