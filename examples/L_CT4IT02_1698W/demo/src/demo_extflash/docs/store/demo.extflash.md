---
id: demo.extflash
name: 外挂 flash
summary: 外挂 flash 读写演示。
category: 存储与升级
tags: 外挂闪存, 读写, 扇区擦除
publisher: Lierda
---

# 外挂 flash

## 玩法
1. 以 `HWDEMO_EXTFLASH_EN=y` 编译并烧录 demo 固件（`HWDEMO_EXTFLASH_MODE` 默认 `raw`）。
2. 上电约 2 s 后观察串口 `[demo_extflash]` 日志，确认 `mode=raw` 与 `flash ready`。
3. 查看 `0x000000` 扇区的擦除、256 B 写入、读回与逐字节比对结果。
4. 查看 `0x001000` 起 4 KB 整扇区读-改-写及 4 字节补丁的比对，最后关注 `SUMMARY mode=raw result=pass` 与 `demo done`。

## 预期
未实测（本轮未上板）：按源码与现有说明，上电约 2 s 后应打印 `mode=raw` 启动日志，并依次完成 `0x000000` 的擦除/256 B 写读比对和 `0x001000` 的 4 KB 整扇区读-改-写比对；正常时以 `SUMMARY mode=raw result=pass` 和 `demo done` 收尾。该形态会擦写外挂 Flash 的 `0x000000`、`0x001000` 区域。

## 依赖
编译开关 `HWDEMO_EXTFLASH_EN=y`（`HWDEMO_EXTFLASH_MODE` 默认 `raw`）。外设依赖：板载 P25Q64 外挂 Flash（8 MB，SPI1）。

## 适合
用于验证外挂 Flash 的 SPI 接线、扇区擦除与读写一致性；二次开发可复用共享的 extflash 生命周期管理器。

## 备注
技术说明见 [外挂 Flash 示例说明](../demo_extflash.md)，`raw` 为默认形态。
