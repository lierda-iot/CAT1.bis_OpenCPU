---
id: demo.photo_lfs
name: 照片图库
summary: 外挂 flash LittleFS 图库演示。
category: 显示与 UI
tags: 图库, 照片, 浏览
publisher: Lierda
---

# 照片图库

## 玩法
1. 以 `HWDEMO_LVGL_PHOTO_LFS_EN=y` 编译并烧录 demo 固件，上电后自动初始化外挂 Flash、挂载 LittleFS，并校验或写入内置图片。
2. 页面打开首张图片后，单击切换到下一张，左右滑动前后切换。
3. 切到 GIF 条目查看播放；如启用 JPEG，可切到 JPG 条目查看显示。
4. 长按约 1 秒重新执行 seed，写入内置资源；reseed 期间页面会暂时阻止切图。

## 预期
未实测（本轮未上板）：按源码与现有说明，上电后应自动完成 extflash 初始化、LittleFS 挂载与 seed 校验/写入，`/flash/baji` 下生成 `index.json`、`photos/`、`gifs/` 等文件或目录；页面应能显示并切换图片，GIF 条目可播放。JPEG 需先显式开启对应编译开关，且现有说明要求 baseline JPEG；PNG 仅有预留，解码链路尚未启用。

## 依赖
编译开关 `HWDEMO_LVGL_PHOTO_LFS_EN=y`。外设依赖：板载 P25Q64 外挂 Flash（SPI1）与用于页面交互的 LCD、触摸。显示 JPEG 需额外开启 `DEMO_LVGL_PHOTO_LFS_ENABLE_JPEG=1`（默认 0）。

## 适合
用于在无服务器时验证外挂 Flash 图库的挂载、seed、图片切换与 GIF 播放；二次开发可参考其与产品兼容的 `/flash/baji` 目录和索引格式。

## 备注
技术说明见 [Photo LittleFS 示例说明](../demo_lvgl_photo_lfs.md) 与 [简要使用说明](../demo_lvgl_photo_lfs_quickstart.md)。
