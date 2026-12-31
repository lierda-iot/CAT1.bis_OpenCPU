---
id: demo.kv
name: KV 存储
summary: KV 键值存储演示。
category: 存储与升级
tags: 键值存储, 配置, 自检
publisher: Lierda
---

# KV 存储

## 玩法
1. 以 `HWDEMO_KV_EN=y` 编译并烧录 demo 固件。
2. 上电约 2 s 后观察 `[demo-kv]` 日志，查看默认 NVRAM 后端与 512 B arena 的初始化信息。
3. 查看自动自检输出：同值写入抑制、字符串/blob 往返、删除与槽位复用、非法输入拒收、compact 与一次 flush。
4. 复位后对照 `boot_cnt` 与 `selftest PASS (fails=0)`、`demo done`，观察键值是否跨重启保留。

## 预期
未实测（本轮未上板）：按源码与现有说明，上电约 2 s 后自动运行自检并打印 `[demo-kv]` 日志；正常时可见 `selftest PASS (fails=0)` 与 `demo done`，dump 会列出 arena 用量与键列表，`boot_cnt` 预计随重启递增。

## 依赖
编译开关 `HWDEMO_KV_EN=y`。默认使用内部 NVRAM 保留分区（512 B arena）；无额外外设。可选 `-DDEMO_KV_BACKEND_FS` 切换为内部 LittleFS 文件后端。

## 适合
用于了解 NVRAM 上定长槽位 KV 的读写、自检与跨重启持久化；二次开发可存放小配置或低频写入的键值数据。

## 备注
技术说明见 [KV 存储示例说明](../demo_kv.md)，含存储布局、容量与磨损保护说明。
