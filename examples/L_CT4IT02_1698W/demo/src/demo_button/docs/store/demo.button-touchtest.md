---
id: demo.button-touchtest
name: 触摸自检（Touch Test）
summary: 五环触摸自检与校准网格；只读触摸芯片固件版本检测
category: 传感器与输入
tags: 触摸, 自检, 校准, 五环, 固件检测
publisher: Lierda
---

# 触摸自检（Touch Test）

## 玩法
1. 启用 `HWDEMO_BUTTON_TOUCHTEST_EN=y` 编译并烧录 demo，上电后进入五环触摸自检页。
2. 点击中心与四角的五个圆环，观察白点跟随、顶部 `x=<x> y=<y> r=<dist>` 坐标与底部 `p=<按压次数> hit=<命中数>/5`。
3. 在经典模式下向左滑进入校准网格，按提示逐点点击（每个目标 3 次），再向右滑返回经典模式。
4. 查看串口 `[touchtest]` 日志中的触摸芯片固件只读版本结果（`tp fw_main=..` / `tp latest=..`）。
5. 台架验证时，用 `HWDEMO_ATCMD_UI_EN=y` 构建后执行 `AT+UI=down/move/up` 或 `AT+UI=slide` 注入触摸，并用 `AT+SCRSHOT=2` 抓屏。

## 预期
未实测（本轮未上板）：按源码与现有说明，上电后屏上可看到五个 45 px 触摸圆环与参考圆，白点跟随手指，顶部显示映射后的 `x=<x> y=<y> r=<dist>`，底部显示按压次数、`hit=<命中数>/5` 与状态；按中圆环后该环变绿并只计一次。左滑进入校准网格后逐点显示黄色目标环，每个目标需要按 3 次，松手后按 `centered/hit/miss` 判定，完成后输出 `grid done` 汇总；右滑返回经典模式。串口可看到 `[touchtest]` 启动与触摸日志，以及只读固件版本结果（`tp fw_main=..`、`tp latest=..`；读取失败时为 `tp chip_info=unavailable`）。具体坐标、命中与版本值需上板确认。

## 依赖
编译开关 `HWDEMO_BUTTON_TOUCHTEST_EN=y`；依赖 LCD/LVGL 与 BL6178 触摸芯片。台架注入/抓屏另需 `HWDEMO_ATCMD_UI_EN=y`；该页独占屏幕与触摸，不能与 `HWDEMO_LCD_EN=y`、`HWDEMO_BUTTON_TOUCHKEY_EN=y`、`HWDEMO_AUDIO_METER_EN=y` 等其它屏幕/触摸 demo 同时开启。

## 适合
验证触摸坐标映射、五环命中、校准网格误差统计与 BL6178 固件版本的只读检测；适合作为触摸屏点检、装配校准或触摸驱动调试的起点。

## 备注
页面内容、手势、日志与校验说明见 [技术说明](../demo_button_touchtest.md)。该页不接管 PWRKEY，固件版本检测只读，不触发升级；与 `demo.keymon` 的按键事件显示页不同。
