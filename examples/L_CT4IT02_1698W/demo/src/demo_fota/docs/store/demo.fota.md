---
id: demo.fota
name: FOTA 升级
summary: FOTA 差分升级演示。
category: 存储与升级
tags: 差分升级, 固件升级, 自动复位
publisher: Lierda
---

# FOTA 升级

## 玩法
1. 以 `HWDEMO_FOTA_EN=y` 编译并烧录 demo 固件。
2. 准备与当前固件基线匹配的 `.par` 差分包：放到内部文件系统 `/fota.par`（默认 `FILE:` 通道），或在 `/fota.cfg` 写入一行 HTTP/FTP URL。
3. 上电后无需 AT 触发，等待自动升级；应用侧校验通过后自动复位，由 bootloader 打补丁并再次复位。
4. 复位后用 `AT+CGMR` 查看版本串是否变为新版，再复位一次确认仍是新版；可同时核对 `ATI` 底包身份。

## 预期
未实测（本轮未上板）：按源码与现有说明，`FILE:` 通道在校验通过后应打印 `fota: verified, rebooting...` 并自动复位，版本串随之变为新版；成功后再次上电应清理旧包与 `/fota.cfg`。HTTP/FTP 通道没有进度回调，现有说明以复位后的版本串是否变化判断结果；包缺失、空间不足或基线不匹配时升级不会完成。

## 依赖
编译开关 `HWDEMO_FOTA_EN=y`。默认 `FILE:` 通道读取内部文件系统中的 `/fota.par`，无额外外设；HTTP/FTP 通道需要网络连通与可访问的包 URL（`https://` 会被拒绝）。差分包必须匹配设备当前固件。

## 适合
用于验证差分升级的投包、校验、自动复位与版本确认流程；二次开发可参考 `/fota.cfg` 运行时配置与升级后的清包自愈逻辑。

## 备注
技术说明见 [FOTA 差分升级示例说明](../demo_fota.md)。
