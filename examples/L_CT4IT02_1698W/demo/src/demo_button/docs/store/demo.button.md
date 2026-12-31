---
id: demo.button
name: PWRKEY 按键
summary: PWRKEY 短按/长按、事件黑匣子与 AT 回看/注入。
category: 传感器与输入
tags: 按键, 短按, 长按, 事件记录, 串口回看
publisher: Lierda
---

# PWRKEY 按键

## 玩法
1. 启用 `HWDEMO_BUTTON_PWRKEY_EN=y` 编译并烧录 demo，上电后查看串口 `[pwrkey]` 启动日志。
2. 松开后短按 PWRKEY，查看 `short press n=..` 日志。
3. 按住 PWRKEY 达到阈值（默认 2000 ms），查看长按日志；默认配置会触发软关机。
4. 用 `AT+PWRKEYLOG?` / `AT+PWRKEYLOG=<n>` 回看事件环，或用 `AT+PWRKEYSET=<ms>` 调整长按阈值。
5. 需要台架注入时，启用 `DEMO_BUTTON_PWRKEY_INJECT_EN=y` 后执行 `AT+PWRKEY=press` / `AT+PWRKEY=release`，查看合成事件是否进入同一判定路径。

## 预期
未实测（本轮未上板）：按源码与现有说明，上电后串口可看到 `[pwrkey] demo start long=.. poweroff=.. boot_hold=..`；短按后出现 `short press n=<次数>`，长按达到阈值后出现 `long press`（默认配置随后软关机；关闭长按关机时日志注明 poweroff disabled）。用按键上电并保持时应被识别为开机保持，本次按压不会触发关机。`AT+PWRKEYLOG?` / `AT+PWRKEYLOG=<n>` 可回看事件环；启用注入后 `AT+PWRKEY=<ev>` 可合成 press/release/long/repeat 事件。具体日志与行为需上板确认。

## 依赖
编译开关 `HWDEMO_BUTTON_PWRKEY_EN=y`；台架注入另需 `DEMO_BUTTON_PWRKEY_INJECT_EN=y`。依赖板载 PWRKEY 按键（模组专用引脚），无额外外设。

## 适合
验证 PWRKEY 短按/长按判定、软关机入口与事件黑匣子；适合作为按键事件记录、串口回看或台架注入功能的参考。

## 备注
AT 命令、黑匣子与排障见 [技术说明](../demo_button_pwrkey.md)。该条目只讲 PWRKEY 事件源；屏上按键事件页见 `demo.keymon`，触摸自检见 `demo.button-touchtest`。
