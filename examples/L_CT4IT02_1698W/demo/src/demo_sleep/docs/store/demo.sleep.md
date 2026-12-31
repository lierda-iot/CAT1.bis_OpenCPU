---
id: demo.sleep
name: 低功耗休眠
summary: 休眠/唤醒与引脚静默控制。
category: 电池与电源
tags: 休眠, 唤醒, 低功耗
publisher: Lierda
---

# 低功耗休眠

## 玩法
1. 以 `HWDEMO_SLEEP_EN=y APP_RECORD_CARD_EN=n` 编译并烧录 demo 固件；该开关独占外设，不能与其他外设 demo 同时编译。
2. 通过串口 AT 查看状态与投票：`AT+SLP?`、`AT+SLPVOTE?`。
3. 按需配置：`AT+SLPPWR=<0-63>` 选择睡前静默（每一位 1=关断、0=跳过：bit0 音频=1、bit1 G-sensor=2、bit2 外部 Flash=4、bit3 LCD=8、bit4 电池 ADC=16、bit5 3V3 电轨=32，回显名 `rail`）；`AT+SLPPWR=63` 为六项全关。如需只在 SLEEP1 保留 AON_3V3、关闭主 3V3，先发 `AT+SLPKEEPAON=1` 和 `AT+SLPAON=1`（SLEEP2 会忽略 `AT+SLPKEEPAON`）。`AT+SLPTMR=600` 设定 10 分钟唤醒定时器，并用 `AT+CFUN=0` 关射频。
4. 确认定时器已设置后发送 `AT+SLPTEST=2` 进入 deep_low（也可 `AT+SLPTEST=1` 进入 low），拔掉 USB 后在整板电池入口测电流。
5. 定时器到点自动唤醒并重新枚举串口；之后可按需复位或重发命令。

## 预期
未实测（本轮未上板）：按源码与现有说明，发送 `AT+SLPTEST=<1|2>` 并拔掉 USB 后应进入睡眠，串口暂时消失，定时器到点后自动唤醒并重新枚举；日志中可能看到 `pwr quiesce done steps=6 fail=0`、`rail en after: ...` 与 `entering sleep ...`。具体电流读数需在 `AT+CFUN=0`、拔 USB、整板电池入口等文档条件下自行测量；联网待机电流不在现有结论范围。

## 依赖
编译开关 `HWDEMO_SLEEP_EN=y`，该开关独占外设；AT 命令依赖 `HWDEMO_ATCMD_EN=y` 与 `HWDEMO_ATCMD_SLEEP_EN=y`（默认均为 y）。测电流需在整板电池入口测量并拔掉 USB。

## 适合
用于验证休眠/唤醒、外设静默与低功耗测量流程；二次开发可复用睡眠投票、外设关断与唤醒恢复逻辑。

## 备注
`AT+SLPPWR=31` 只是跳过 rail 步，active phase 后仍会补 rail undo，不保证 3V3 不断；保留主 3V3 需 `AT+SLPAON=0`（默认构建回显 `cut=1`；SLEEP2 下主 3V3 固定保持高，AON_3V3 仍会按 rail 步关断）；两路 3V3 都不动用 `AT+SLPPWR=0`（外设也不关，不能用于 55/13 µA 验收）。`AT+SLPKEEPAON=1` 仅 SLEEP1 生效（默认 0，SLEEP2 忽略），搭配 `AT+SLPAON=1` 与 `AT+SLPPWR=63` 可保持 AON_3V3 并关主 3V3；新组合电流未实测，详见用户使用说明 §4.2。

技术说明见 [demo_sleep 用户使用说明](../demo_sleep_%E7%94%A8%E6%88%B7%E4%BD%BF%E7%94%A8%E8%AF%B4%E6%98%8E.md)。
