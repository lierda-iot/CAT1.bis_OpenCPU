---
id: demo.keymon
name: 按键监视（touchkey）
summary: 把 PWRKEY 事件环画到屏上的 touchkey 页面。
category: 显示与 UI
tags: 按键, 监视, 屏显, 事件记录
publisher: Lierda
---

# 按键监视（touchkey）

## 玩法
1. 同时启用 `HWDEMO_BUTTON_PWRKEY_EN=y` 与 `HWDEMO_BUTTON_TOUCHKEY_EN=y` 编译并烧录，上电后查看屏上的 `KEY LOG` 页面。
2. 短按或长按 PWRKEY，观察 `ring n/32 total n` 计数、`long >= <ms> ms` 阈值与最近三条事件记录。
3. 执行 `AT+PWRKEYSET=<ms>` 调整长按阈值，观察屏上 `long >= <ms> ms` 是否同步变化。
4. 用 `AT+PWRKEYLOG=<n>` 与屏上记录对照，必要时按技术说明用 `AT+SCRSHOT` 抓屏核对。
5. 需要无手指验证时，在 `DEMO_BUTTON_PWRKEY_INJECT_EN=y` 构建下用 `AT+PWRKEY=press` / `AT+PWRKEY=release` 注入事件，观察屏上是否新增记录。

## 预期
未实测（本轮未上板）：按源码与现有说明，上电后屏上可看到 `KEY LOG` 标题、`ring n/32 total n` 计数、`long >= <ms> ms` 阈值和最近三条事件（序号、事件、动作、时间）。按 PWRKEY 或注入事件后，屏上记录与串口 `[touchkey]` 镜像日志应随之更新；用 `AT+PWRKEYSET` 改阈值后，屏上阈值也应变化。若按键线程未启动或屏/背光异常，可能只显示空计数或黑屏，需上板排查。

## 依赖
编译开关 `HWDEMO_BUTTON_PWRKEY_EN=y` 与 `HWDEMO_BUTTON_TOUCHKEY_EN=y`；依赖板载 PWRKEY、LCD/LVGL 与 360×360 圆屏。该页读取按键 demo 的事件环，仅开 `HWDEMO_BUTTON_TOUCHKEY_EN=y` 会在 make 阶段报错。

## 适合
观察 PWRKEY 判定与事件环在屏上的实时呈现；适合作为按键状态监视、脱离电脑调试或小屏事件列表页的二次开发参考。

## 备注
屏上布局、串口镜像与抓屏说明见 [技术说明](../demo_button_touchkey.md)。该条目是按键事件显示页，与 `demo.button` 的 PWRKEY 事件源/黑匣子、`demo.button-touchtest` 的触摸自检各不相同。
