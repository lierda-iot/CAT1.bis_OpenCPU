# demo_button_touchkey：按键监视页：把黑匣子画到屏上

> 一句话：串口里 `AT+PWRKEYLOG` 能查的东西，这一页直接显示在 360×360 圆屏上，
> 按一下键就能看见判定结果，不用接电脑。
>
> 开关：`HWDEMO_BUTTON_TOUCHKEY_EN=y`（默认 `n`），**并且**需要 `HWDEMO_BUTTON_PWRKEY_EN=y`；
> 构建：`build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_BUTTON_PWRKEY_EN=y HWDEMO_BUTTON_TOUCHKEY_EN=y`

## 1. 屏上有什么

```text
             KEY LOG              ← 标题（绿色，16 px）
      ring 8/32  total 8           ← 窗口里 8 条、历史上共 8 条
        long >= 2000 ms            ← 当前长按阈值（可被 AT+PWRKEYSET 改）
   #7 release short 00:00:04.181   ← 最近一条（白）
   #6 press   none  00:00:03.384   ← 上一条（灰）
   #5 release short 00:00:01.001   ← 再上一条（灰）
```

四条信息回答四个问题：

| 屏上的东西 | 回答的问题 |
| --- | --- |
| `ring 8/32  total 8` | 黑匣子还剩多少空间？开机以来一共判了多少次？ |
| `long >= 2000 ms` | 长按阈值现在是多少（`AT+PWRKEYSET=300` 之后这里会变） |
| `#7 release short …` | 最近这一次按下去，系统判成了什么？ |
| 时间列 `00:00:04.181` | 这次按键发生在开机后第几秒（毫秒精度） |

**判定在前、显示在后**：屏幕读的是与 `AT+PWRKEYLOG` 同一个环形缓冲，
所以屏上和串口不可能各说一套。注入（`AT+PWRKEY=press` / `=release`）也进入同一个队列，
因此**没有手指也能验证这一页**。

## 2. 为什么单独一页，而不是塞进 `demo_button_pwrkey`

`demo_button` 是"怎么接管那颗键"的参考实现，它刻意**不链接 LVGL、不持有屏**：
一颗键的逻辑不该要求产品里先有屏。这个工程已经有 16 处 `lv_init`/`liot_lcd_init` 调用点，
再多一处"顺手画个界面"就是往那个坑里加石头（屏幕只有一份主人）。

所以职责这么切：

| 模块 | 负责 | 不负责 |
| --- | --- | --- |
| `demo_button_pwrkey` | 回调接管、判定表、环形缓冲、AT 回看/注入/阈值 | 任何绘制 |
| `demo_button_touchkey` | 持有屏、排版、把环读成四行文字 | 不碰 PWRKEY、不判定、不写环 |

两者之间只有 `demo_button_pwrkey.h` 的四个读接口（`log_count` / `log_total` / `log_peek` /
`longpress_ms_get`）。

## 3. 串口镜像：屏上改了什么，日志里也有

每条文字**只在变化时**打印一次：

```text
[touchkey] ring 8/32  total 8
[touchkey] #7 release short 00:00:04.181
```

这条设计是为了"屏和日志互相对照"：如果屏上是 `#7`，日志里也必须是 `#7`；
对不上就是刷新或读取出了问题。**不要**改成每 200 ms 打一次——那样日志会被淹掉。

## 4. 抓一张屏图（可选）

这一页把 `+SCRSHOT` 注册进 AT 表，所以可以用工程自带的工具把屏还原成 PNG：

```text
python tools/flashtools/flash_cli/screen_shot.py --out out/touchkey.png
```

`--scale 1` 抓整屏（360×360，文本量大、慢），默认 `--scale 2` 抓半屏（足够读字）。
抓帧时这一页会强制整屏重绘一次，若没有覆盖满整屏会打印
`[touchkey] shot cover=<n> incomplete` 并**放弃发帧**——半张图比没有图更危险。

命令名归属：`+SCRSHOT` 在本工程同时被声音计的页面注册；两页都需要独占面板，
所以同时开启时这一页让位（`demo_atcmd.c` 里 `!defined(HWDEMO_AUDIO_METER_EN)`）。

## 5. 排障

| 现象 | 先查什么 |
| --- | --- |
| 屏黑、日志有 `[touchkey] ready ring=32` | 背光/亮度：`liot_lcd_set_brightness(85)`；确认没有第二个页面同时 `liot_lcd_init` |
| 屏上一直是 `ring 0/32  total 0` | 按键线程没起来：`HWDEMO_BUTTON_PWRKEY_EN` 是否也为 `y` |
| 屏上不刷新，但 `AT+PWRKEYLOG?` 在涨 | 页任务是否卡死：日志里 `[touchkey]` 行还会不会出现 |
| `AT+SCRSHOT` 返回 `ERROR` | 本页没编进去，或 `HWDEMO_AUDIO_METER_EN=y` 抢了命令名 |
| 抓帧 `cover=<n> incomplete` | 抓帧期间有别的任务在改屏，或重绘没跑满；重抓一次，仍失败就把 `DEMO_BUTTON_TOUCHKEY_SHOT_PASSES` 调大 |

## 6. 真机记录（2026-11-27）

![按键监视页实测屏图](shot-touchkey-page.png)

上图是设备自抓的一整帧（`AT+SCRSHOT`，360×360，`sum=2471939`），
当时注入了两组 press/release、阈值被 `AT+PWRKEYSET=300` 改过：

```text
              KEY LOG
       ring 6/32  total 6
         long >= 300 ms
   #5 release short 00:02:16.212     <- 最新
   #4 press   none  00:02:15.819
   #3 release short 00:02:14.715
```

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 页面起来、三行静态内容齐全 | PASS | 串口 `[touchkey] ring 0/32  total 0` / `long >= 2000 ms` / `ready ring=32` |
| 改阈值，屏上跟着变 | PASS | `AT+PWRKEYSET=300` 后 `[touchkey] long >= 300 ms` |
| 注入按键，屏上跟着变 | PASS | 两组注入后 `ring 6/32  total 6`，三行尾随记录逐条出现 |
| 屏上时间与 AT 同源 | PASS | `AT+PWRKEYLOG=0` 为 `98405` ms，屏上 `00:01:38.405` |
| 抓帧确实是这一页 | PASS | 360 行 RLE、六条文字带（标题 / 计数 / 阈值 / 三条尾随），底色与三种字色都在 |
| 真实手指按压 | `NOT RUN` | 本轮全部来自 `AT+PWRKEY` 注入；复位后出现过的短按来源未确认（见 testlog） |

验证日志已归档。

## 7. 不做什么

- 不做滚动/翻页浏览全部 32 条：屏上只留最近 3 条，全量走 `AT+PWRKEYLOG=<n>`；
- 不写 NVRAM：重启即清空，跨重启留存是另一个（512 B 写入上限）的题目；
- 不接管按键：这一页没有 `liot_pwrkey_callback_register`，长按关机仍由 `demo_button_pwrkey` 决定。
