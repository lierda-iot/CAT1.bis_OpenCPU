---
id: demo.audio_meter
name: 音量条
summary: 麦克风电平条演示。
category: 音频
tags: 麦克风, 电平, 音量条, 页面
publisher: Lierda
---

# 音量条

## 玩法
1. 以 `BUILD_MODE=demo`、`HWDEMO_AUDIO_METER_EN=y` 编译并烧录，复位后进入 `SOUND` 页面（本轮不烧录）。
2. 对着麦克风说话，观察环形电平、dB 读数和 `QUIET` / `OK` / `LOUD` 徽标随音量变化。
3. 等待约每 20 秒一次的自动弹窗：`SESSION` 卡片显示本次采样的峰值、均值与样本数，随后自动关闭。
4. 在 AT 口发送 `AT+SCRSHOT`（默认缩放 2）或 `AT+SCRSHOT=1`（全分辨率）获取一帧 `SCRSHOT_V1` RLE 文本截图。

## 预期
未实测（本轮未上板）：启动后页面预期显示 `SOUND` 标题、环形电平、`dB` 读数与状态徽标；读数来自 ES8375 麦克风 RMS → dBFS 的相对电平，不是校准后的声压级。日志预期出现 `[meter] source=audio`；若 Codec 打不开或连续 4 次录音失败，则预期记录 `source=sweep` 并切换为扫描演示值。`AT+SCRSHOT` 预期先回 `+SCRSHOT: 1` 与 `OK`，再逐行输出带 announce/trailer 的截图文本。

## 依赖
`HWDEMO_AUDIO_METER_EN=y`（`BUILD_MODE=demo`）；依赖板载 ES8375 麦克风（I2C0 + I2S0）和 GC9B72 圆屏，无网络依赖。页面占用屏幕与 Codec，须与其它音频、屏幕 demo 互斥。

## 适合
验证麦克风采集与实时电平可视化，或作为 LVGL 仪表页、滤波和 AT 取帧的二次开发样例。

## 备注
详细技术说明见 [技术说明](../demo_audio_meter.md)。页面没有触摸输入，弹窗由定时器自动开关；读数为相对 dBFS 映射。
