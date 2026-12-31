# 这块板能给你什么（硬能力契约）

> **给谁看**：想做东西但不写代码的人。许愿之前先看这一页——**能做的**直接说，
> **不能做的**这一页会告诉你替代方案，省得白等一轮。
> **怎么维护**：下面的「四个数字」由 `python .agents/tools/product/boardcontract.py --check`
> 对着代码校验，值过时了会报红（已进 `check_all.py`）；其余是判断，不是数字。

## 一句话

一块 360×360 的彩色屏 + 一颗按键 + 2G/4G 模组能力的开发板。
**"显示"最便宜，"联网/音频/存储"中等，"要新传感器或新协议"最贵。**

## 能做什么

| 你想要 | 这块板给什么 | 代价 |
| --- | --- | --- |
| 屏幕上显示文字、数字、进度条、图表 | LVGL 页面，改外观约 22 秒出一版 | 低 |
| 开机显示一张图 / 一段 GIF | 开机快显（有素材即可） | 低 |
| 按一下有反应 | 一颗用户可见按键（长按可用于清零/复位） | 低 |
| 连网收发数据、看信号 | 模组自带 AT 能力 | 中 |
| 放声音 / 提示音 | 音频演示（二选一开关，不能同时开两套） | 中 |
| 断电后还记得设置 | 模组 NVRAM（单次写入 ≤512 B） | 中 |
| 存图片、存文件 | 外部 Flash + 文件系统（与其它用途抢窗口） | 中高 |

## 不能做什么（现在）

| 想要 | 现状 | 替代 |
| --- | --- | --- |
| 中文界面 | 已有公共生成器与全字库，页面拥有自己的子集并绑定控件；动态文本不自动获得全字库覆盖（2026-11-26，见 [中文字体能力卡](capabilities/chinese-font.md)） | 生成本页字表并检查绑定；新文字、换行和实际上屏仍需验收 |
| 上/下/确认三个键翻页 | **只有一颗键** | 长按/短按组合；或用触摸屏 |
| 手指点按操作 | 已有 `ui_touch` / `ui_swipe`；具体页面需接入事件与命中区域 | 先确认页面已接入，再验真实点按，不能由截图推断交互通过 |
| 大图/多张照片缓存 | 内存够用但要算账：**2 MiB 固定区 + 约 5 MiB 动态区**；单张整帧 259 KB 没问题，多张大图会跟联网/音频抢动态区 | 降分辨率、JPEG 分块，或把素材放外挂 Flash |
| 同时开两套音频方案 | 两个开关互相排斥，`Makefile` 会直接报错 | 选一套 |
| 硬件计步 / 手环式"今天走了多少步" | **板上没有计步器**，只有 SC7A20H 三轴加速度计（`demo_sc7a20h/docs/demo_sc7a20h.md:103` 明确"未包含计步"） | 自己写峰值检测算法，精度**未验证**；界面先按"可能算不准"设计 |
| 页面显示"当前音量" | **没有统一的音量服务**：tone / MP3 / VoLTE / TTS / PWM 各一套语义与量纲；`Liot_AudioGetVolume()` 只有声明、实现在闭源底包，读的是软音量还是寄存器**仓库未记载**（2026-11-25） | 页面先声明显示哪一路，走该 demo 的 getter（tone 那一路是 `demo_audio_tone_get_volume()`，默认 50，需要 `HWDEMO_AUDIO_ES8375_EN=y`） |
| 显示准确的"当前时间" | 有 RTC API（`app/src/app_time.c:40-45`，读出来手动 +8h），但**谁给它对时、掉电后是否继续走，仓库未记载** | 先按"时间可能无效"做：无效显示 `--:--`，不要让它阻塞其它功能 |

## 四个数字（机器校验）

<!-- facts:begin -->
| 项目 | 值 | 依据文件 | 必须含有的字面量 |
| --- | --- | --- | --- |
| 屏幕分辨率与面板 | 360×360，GC9B72（QSPI） | examples/L_CT4IT02_1698W/demo/src/demo_battery/demo_battery_ui.c | 360x360 GC9B72 |
| 用户可见按键 | 只有一颗（SDK 名 PWRKEY，板子丝印 OK） | examples/L_CT4IT02_1698W/demo/src/demo_button/demo_button_pwrkey.c | liot_pwrkey_callback_register |
| 屏上字体 | 全字库一份（公共）+ 每页自切子集（私有）；页面显式绑定，字表由工具从该页源码收集 | examples/L_CT4IT02_1698W/app/src/app_quiz/quiz_font.h | quiz_font_apply |
| AT 口波特率 | 115200（日志口不是这个速率） | tools/flashtools/flash_cli/specs/identity.json | 115200 |
<!-- facts:end -->

## 三件必须先知道的事（不是数字，是规矩）

1. **只有一块板**：编译和写代码可以并行，**烧录必须排队**——别人正在验的时候刷进去，
   两边都白等。排队机制见计划 §11/§4 N1。
2. **接管按键会改长按行为**：demo 接管 PWRKEY 后长按不再关机；注册失败会退回出厂行为
   （2026-11-24 实测）。
3. **"编好了"不等于"板上对了"**：交付必须分四行报 `Build` / `Host tests` /
   `Device tests` / `Unverified`，最后一行没写清楚就等于没验。

## 依据

- 机读上下文：`docs/AI_CONTEXT.json`（board 块：pinmap / golden_samples / board_constraints）
- 板级规则：`examples/L_CT4IT02_1698W/AGENTS.md`
- 实测记录：`examples/L_CT4IT02_1698W/demo/src/demo_progress_bar/docs/demo_progress_bar.md`
- 校验：`python .agents/tools/product/boardcontract.py --check`（`check_all.py` 已包含）
