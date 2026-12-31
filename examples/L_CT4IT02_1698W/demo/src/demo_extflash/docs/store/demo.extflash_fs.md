---
id: demo.extflash_fs
name: 外挂 flash 文件系统
summary: P25Q64 上的 LittleFS 挂载、文件与目录操作。
category: 存储与升级
tags: 外挂闪存, 文件系统, 挂载
publisher: Lierda
---

# 外挂 flash 文件系统

## 玩法
1. 以 `HWDEMO_EXTFLASH_EN=y HWDEMO_EXTFLASH_MODE=fs` 编译并烧录 demo 固件。
2. 上电约 2 s 后查看 `[demo_extflash]` 日志，确认 `mode=fs` 以及 `0x010000` 起、`0x200000` 大小窗口的挂载结果。
3. 查看向 `/flash/p25q64_basic.bin` 写入 640 B 并读回比对的 `file_basic pass` 结果，以及 `/flash` 目录的条目列表。
4. 查看清理日志与 `SUMMARY mode=fs result=pass`、`demo done`。

## 预期
未实测（本轮未上板）：按源码与现有说明，启动后应在 `0x010000` 起的 `0x200000` 窗口挂载 LittleFS，向 `/flash/p25q64_basic.bin` 写入 640 B 并读回比对，随后列出 `/flash` 目录项并清理。若挂载检查失败，源码会打印告警并格式化该窗口一次；该窗口与照片库重叠，原有 LittleFS 数据可能丢失。

## 依赖
编译开关 `HWDEMO_EXTFLASH_EN=y`、`HWDEMO_EXTFLASH_MODE=fs`。外设依赖：板载 P25Q64 外挂 Flash（8 MB，SPI1）。该模式与照片图库（`HWDEMO_LVGL_PHOTO_LFS_EN=y`）共用 `0x010000` 窗口，不能同时开启。

## 适合
用于验证外挂 Flash 上的 LittleFS 挂载、文件读写与目录操作；二次开发可参考其窗口配置和挂载失败后的单次格式化流程。

## 备注
技术说明见 [外挂 Flash 示例说明](../demo_extflash.md)（`fs` 形态见第 3.2 节）。
