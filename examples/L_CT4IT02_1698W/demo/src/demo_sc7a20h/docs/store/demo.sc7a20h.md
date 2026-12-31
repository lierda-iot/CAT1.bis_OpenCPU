---
id: demo.sc7a20h
name: SC7A20H 加速度
summary: SC7A20H 加速度、摇晃与双击演示页面。
category: 传感器与输入
tags: 加速度, 姿态, 摇晃, 双击, 传感器
publisher: Lierda
---

# SC7A20H 加速度

## 玩法
1. 启用 `HWDEMO_SC7A20H_EN=y` 编译并烧录 demo，上电后等待约 5 秒启动延时与页面初始化。
2. 观察屏幕中央红点、白色十字参考线和底部 `X:.. Y:.. Z:..` 数值。
3. 左右翻动或倾斜开发板，观察红点位置与 X/Y/Z 数值的变化。
4. 摇晃开发板或双击，查看串口是否出现 `shake detected` / `click detected` 事件日志。

## 预期
未实测（本轮未上板）：按源码与现有说明，启动后可看到 `[SC7A20H] init complete`，随后约每 10 ms 输出一条 `X=.. Y=.. Z=..` 日志；屏上红点随姿态移动，底部数值随姿态变化。摇晃或双击时可能打印 `shake detected` / `click detected`；I2C、GPIO 或配置失败时会打印相应失败日志且不出现持续的加速度数据。静止基线与具体数值以实际板卡为准。

## 依赖
编译开关 `HWDEMO_SC7A20H_EN=y`；依赖板载 SC7A20H 加速度传感器（I2C 0 号口：SDA pin38 / SCL pin39）以及 LCD/LVGL 显示通路。

## 适合
验证 SC7A20H 加速度采集、摇晃/双击中断与 LVGL 点位展示；可作为姿态或运动检测页面的二次开发起点。

## 备注
配置、引脚与日志说明见 [技术说明](../demo_sc7a20h.md)。
