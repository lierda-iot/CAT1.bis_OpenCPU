---
id: demo.audio_tone
name: 1kHz 音频
summary: ES8375 音频通路：1 kHz 正弦循环。
category: 音频
tags: 音频, 正弦波, 声音输出, 调试
publisher: Lierda
---

# 1kHz 音频

## 玩法
1. 以 `BUILD_MODE=demo`、`HWDEMO_AUDIO_ES8375_EN=y` 编译并烧录，复位后无需操作（本轮不烧录）。
2. 观察启动日志出现 `[tone-1khz] standalone demo start` 与 `mode=tone`。
3. 在 AT 口用 `AT+TONEVOL?` 查询音量，或用 `AT+TONEVOL=30` 将音量设为 30（范围 0–100）。
4. 对照日志中的 `AudioInit ret=`、`loop=N play ret=` 与喇叭实际出声情况。

## 预期
未实测（本轮未上板）：若 ES8375 初始化成功，日志预期出现 `AudioInit ret=0 len=32000`、`volume=50 ...` 和持续递增的 `loop=N play ret=0`，并从板载音频通路循环播放 1 kHz 正弦波；能否听到声音以喇叭实听为准。`AT+TONEVOL?` 预期回 `+TONEVOL: 50`，非法参数预期回 `ERROR` 且保持原值。

## 依赖
`HWDEMO_AUDIO_ES8375_EN=y`（`BUILD_MODE=demo`）；依赖板载 ES8375 Codec（I2C0 + I2S0）与扬声器通路，无外置 PA，无网络依赖。音量 AT 命令还受 `HWDEMO_ATCMD_EN` / `HWDEMO_ATCMD_TONE_EN` 控制（默认开启）。

## 适合
验证 ES8375 供电时序与 1 kHz 音频输出通路，或作为调音量和换音源的起点；二次开发可替换 `.incbin` 的 PCM 素材或调整音量逻辑。

## 备注
详细技术说明见 [技术说明](../demo_audio_es8375.md)。同目录源码还含 `HWDEMO_AUDIO_MODE=record` 录放回环形态（实验性），本条目只对应默认 `tone` 形态；AT 命令表在 `demo_atcmd` 统一注册。
