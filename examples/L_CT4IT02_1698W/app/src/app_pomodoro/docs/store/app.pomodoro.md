---
id: app.pomodoro
name: 番茄钟
summary: 25 分钟专注 / 5 分钟短休计时。
category: 应用
tags: 计时, 专注, 番茄钟, 长按
publisher: Lierda
---

# 番茄钟

## 玩法
1. 在应用菜单打开“番茄钟”，主屏显示阶段、状态、25:00 倒计时和轮次进度点。
2. 点按主屏或短按 PWRKEY 开始专注；运行中点按可暂停，暂停时点按继续。
3. 专注到点后进入 Finished，按提示点按开始短休；默认完成 4 个专注后进入长休。
4. 长按 PWRKEY 2 秒进入 Reset?，再点按确认可复位；点顶部三点菜单或下滑打开设置页，可改 Focus / Short break / Long break / Cycles / Brightness。
5. 在设置页左右滑选择、点按编辑，左右滑改值、点按确认；上滑可离开应用。

## 预期
未实测（本轮未上板）：主屏应显示 25:00 倒计时、阶段与状态；点按或短按 PWRKEY 应能开始、暂停、继续，到点后显示 Finished 并提示下一阶段；设置页可改专注/短休/长休时长、轮数与亮度。打开 APP_POMODORO_PERSIST=y 时应能跨重启恢复阶段与设置，该行为需上板确认。

## 依赖
编译开关 APP_POMODORO_EN=y（matrix 同时启用 APP_BAJI_EN=y）；需要 360×360 圆屏与触摸，PWRKEY 用于开始/暂停/复位；跨重启保存需另开 APP_POMODORO_PERSIST=y（默认 n）。无网络依赖。

## 适合
演示计时状态机、长按确认与设置页交互；二次开发可调整默认时长、轮数、提示文案或界面。

## 备注
完整交互、设置与持久化说明见 [pomodoro.md](../pomodoro.md)。
