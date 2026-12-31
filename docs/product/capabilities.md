# 能力参考：这块板已经会做什么

> 状态：能力清单（`check_capabilities.py` 已通过；规模与统计以 `python .agents/tools/build/check_capabilities.py --json` 为准）
> 范围：`examples/L_CT4IT02_1698W/demo/src/demo_*` 与 `app/` 产品壳。
> 每条都能被 `python .agents/tools/build/check_capabilities.py` 核对：开关存在、默认值对得上、
> 落点目录在、文档在、证据用例在。表里写错的，门禁会红。
> 怎么加新能力见 `lsdk-new-feature` 技能；不能做什么见 [`board-contract.md`](board-contract.md)。

## 1. 怎么用这张表

- **要许愿**（"能不能显示……"）：先在"能力"列找最接近的一行，那就是成本最低的起点；
  没有接近的，说明要新建页面，走 [`../guides/first-page-guide.md`](../guides/first-page-guide.md)。
- **要改代码**：只开一行里的开关不够——`demo` 目录、`config` 默认值、工程 `Makefile`
  挂载块、宿主测试、L0 用例，五处要同时到位，`check_feature_wiring.py` 会逐项告诉你缺哪处。
- **"默认"列全是 `n` 的原因**：一块板的固件只能有一个屏主人、一套音频主人，
  默认全关才能任意组合；`y` 的是不占外设的基础项（AT 命令表）。
- **要"照着抄"**：看 `docs/product/capabilities/` 下的能力卡——一张卡把"硬件事实 + 最小代码 +
  实测数字 + 日志判据 + 踩过的坑"讲完，比在这张表里拼线索快得多。现有：
  [语音播放](capabilities/audio-playback.md)（ES8375 + Opus 流式）、
  [中文字体](capabilities/chinese-font.md)（子集生成 + 缺字门禁）、
      [断电保存](capabilities/power-loss-storage.md)（NVRAM 512 B + 定长槽 KV）、
      [抓帧回传](capabilities/screen-capture.md)（页面自己证明屏幕长什么样）、
      [写屏对齐](capabilities/lcd-flush-alignment.md)（奇数起始列的彩条与整屏重绘）、
      [截帧协议](capabilities/screenshot-protocol.md)（`AT+SCRSHOT` 文本帧与校验）。
- **"产品化程度"列怎么判**（三档，`check_capabilities.py` 会核对）：
  - `积木`：没有自己屏上产物的基础能力（驱动、服务、命令表、模板），可被很多页复用；
  - `单页`：屏上真有一页、用户看得见，但**缺验收单或缺屏图**；
  - `完整产品`：内部交付档案有验收单与屏图，且能追溯到对应记录（档案不随对外文档发布）。
  **目前 0 个"完整产品"**。写 `完整产品` 就必须链到那份档案页，否则门禁红。

## 2. 屏与交互

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| 屏亮起来、背光可调（PWM 反相：值越小越亮） | `HWDEMO_LCD_EN` | n | `demo_lcd` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_lcd/docs/demo_lcd.md) | 睡眠 | 无 L0（屏是共用基础设施，契约在 `l0/pages.py`） | 积木 |
| 番茄钟：主屏极简（时间/阶段/状态/组内进度点/一行提示/三点菜单；运行 4 s 后 Focus 徽标/提示收起，短/长休徽标保留）；点按或 PWRKEY 短按开始/暂停/继续；到点停在 `Finished` 并提示下一段；长按进入 3 s 复位确认；左右滑前后换相；下滑或三点进设置页（Focus / Short break / Long break / Cycles / Brightness / Back；1..60 分钟、1..10 轮、6 档亮度；确认才写记录，不暂停计时）；上滑离开 app；30 s 空闲降亮（用配置亮度）；完成闪背光 3 次；可选把 16 B 记录写 `pomodoro.cfg`（含亮度字节，默认关，恢复后绝不 Running） | `APP_POMODORO_EN`（可选 `APP_POMODORO_PERSIST`、`APP_POMODORO_BENCH`） | n | `app/src/app_pomodoro` · [doc](../../examples/L_CT4IT02_1698W/app/src/app_pomodoro/docs/pomodoro.md) | 睡眠；独占面板；app 内接管 PWRKEY（离开归还 shell） | `l0_pomodoro_switch_and_mount`、`MODULE=pomodoro` **59 例**宿主测试；L0 静态 **123 pass**；模拟器 5 状态与 `snapshots/demo/pomodoro.ppm` 重录 388,815 B，另验证 4 s 安静模式；v4 入口修复、v5 安静模式均已在验证镜像真机确认（Focus 4 s 隐藏、暂停/继续窗口重置、短休徽标保留、Baji 回归）；v2 历史 bench 日志见 doc | 单页 |
| 每日一问：10 道中文科学题，点选项即作答，揭晓正确答案 + 一行解释；连对/最佳/答题数存 `quiz.cfg`，重启续玩；198 字页面自有中文字体 | `APP_QUIZ_EN` | n | `app/src/app_quiz` · [doc](../../examples/L_CT4IT02_1698W/app/src/app_quiz/docs/quiz.md) | 睡眠；独占面板与 PWRKEY（长按 = 确认） | `l0_quiz_switch_and_mount`、`MODULE=quiz` 16 例宿主测试；模拟器帧 60 树含 `1/10`、点 `180,168` 后含解释文本、参考帧 `snapshots/demo/quiz.ppm`；单页固件实测 FLASH 269,088 B / 5.51%；真机 **NOT RUN** | 单页 |
| 俄罗斯方块：READY/PLAYING/DEAD；10×20 井、7-bag、`y=-1` 出生 + 悬空顶死、5 个水平踢墙、重力 800→120 ms、消行 100/300/500/800×旧等级、每 10 行升级；左右滑移动、下滑软降 4 行、点/短按旋转、长按硬降；最高分存 `tetris.cfg`；圆内对称布局（棋盘 100,64 160×240，格子 16×12；统计顶行；NEXT 58,234）+ 单对象差分自绘 + 共享偶对齐 rounder（LVGL 堆 96 KiB） | `APP_TETRIS_EN` | n | `app/src/app_tetris` · [doc](../../examples/L_CT4IT02_1698W/app/src/app_tetris/docs/tetris.md) | 睡眠；独占面板与 PWRKEY（长按 = 硬降） | `l0_tetris_switch_and_mount`、`MODULE=tetris` **26 例**宿主测试（含 200 seed 扫描、软降）；模拟器帧 60 树含 `TAP TO START` / `100 64 160 240` / `100 314 160 16`、轻点/按键日志 `start type=`、下滑日志 `soft rows=`、参考帧 `snapshots/demo/tetris.ppm`；固件 `all` exit 0；真机 **NOT RUN** | 单页 |
| 按键输入（短按/长按/开机保持）+ 事件黑匣子：32 条环形缓冲记下每条事件的判定与运行秒数，`AT+PWRKEYLOG` 回看、`AT+PWRKEY` 注入（默认可关）、`AT+PWRKEYSET` 运行时改阈值 | `HWDEMO_BUTTON_PWRKEY_EN` | n | `demo_button` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_button/docs/demo_button_pwrkey.md) | — | `l0_button_pwrkey_switch_default`、`l0_button_pwrkey_callback_and_guard`、`l0_button_pwrkey_blackbox` | 积木 |
| 开机第一屏：静态整帧或轻量 GIF；不占菜单，有应用时播一次、只有开机素材时常显/循环 | `APP_BOOT_SPLASH_EN` + `APP_BOOT_SPLASH_MODE=gif\|static` | n / gif | `app/src/app_boot_splash` · [doc](../../examples/L_CT4IT02_1698W/app/src/app_boot_splash/docs/boot_splash.md) | 睡眠 | `l0_boot_splash_switch_default`、`l0_boot_splash_makefile_wiring`、`l0_boot_splash_standalone_contract` | 积木 |
| 照片放外部 flash 的文件系统里显示 | `HWDEMO_LVGL_PHOTO_LFS_EN` | n | `demo_extflash` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_extflash/docs/demo_lvgl_photo_lfs.md) | 睡眠、`EXTFLASH_MODE=fs` 互斥 | — | 单页 |
| 屏幕快照 + 基线比对：设备把整屏编码成文本行，宿主还原 PNG 并与基线比对；`ui_bench.py shot` 是统一的主机入口 | `LVGL_SCRSHOT_EN` | n | `ui_core` · [doc](../../examples/L_CT4IT02_1698W/ui/docs/screen_capture.md) | 台架开关，产品构建不启用 | `l0_atcmd_app_scrshot`、`l0_ui_scrshot_golden`、`ui_bench.py --selftest` | 积木 |

## 3. 声音

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| 音频播放/录音：1 kHz 正弦循环或麦克风录音回放，提示音音量 0-100（`AT+TONEVOL`） | `HWDEMO_AUDIO_ES8375_EN` + `HWDEMO_AUDIO_MODE=tone\|record` | n / tone | `demo_audio_es8375` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/docs/demo_audio_es8375.md) | 睡眠、`MP3_HEADLESS` | `l0_es8375_switch_default`、`l0_atcmd_tonevol_registered` | 单页 |
| 音量计 + 二进制取帧通道：麦克风录音 → 非对称平滑 → 环/数字/徽标（定宽读数、成对图层弹窗）；`AT+SCRSHOT` 经独立数据口回 360×360 RGB565 原图 | `HWDEMO_AUDIO_METER_EN` | n | `demo_audio_es8375` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/docs/demo_audio_meter.md) | 睡眠；ES8375 与 tone/xiaozhi/MP3/工资计算器争用（暂无 `$(error)`，靠默认全 n）；数据口独占 | `l0_audio_meter_switch_and_mount`、`l0_audio_meter_fixed_width`、`MODULE=audio_meter` 24 例宿主测试；真机：`AT+SCRSHOT` 连拍 3 次、每次 259,200 B 且校验和一致，转 PNG 有 99 种颜色 | 单页 |
| 放 MP3 文件，音量 0-100（映射到硬件 0-70，`AT+MP3VOL`） | `APP_MP3_EN`（无头变体 `APP_MP3_HEADLESS_EN`） | n | `app/src/app_mp3` · [doc](../../examples/L_CT4IT02_1698W/app/src/app_mp3/docs/demo_mp3.md) | 睡眠；`APP_MP3_HEADLESS_EN` × ES8375/工资计算器/睡眠 | `l0_mp3_unified` | 单页 |
| 小智 AI 语音对话 | `APP_XIAOZHI_EN` | n | `app/src/app_xiaozhi` · [doc](../../examples/L_CT4IT02_1698W/app/src/app_xiaozhi/docs/xiaozhi.md) | 运行期独占 ES8375（`app_owner` CODEC） | — | 单页 |

**已经被内部页面验证过的另一种放音路线**（不在上面的开关表里，因为它不是一个独立 demo）：
**离线 Opus 包 + 边解边放**——CRY1 包解析（宿主可测）→ 每 20 ms
一帧解码（0.55 ms/帧）→ 攒 1 s 一块交给 `Liot_AudioPlay()`，播放跑在自己的任务里，
LVGL 不阻塞。12 只样例可闻（人耳确认）。硬件序列、实测数字、日志判据与 5 个坑见
[能力卡：语音播放](capabilities/audio-playback.md)。

> **"当前音量"不是一个事实**：本板 demo 链路上至少五套——tone 50（默认，有 getter，与
> `AT+TONEVOL` 同源）、MP3 20（映射后硬件 14，另一份状态）、codec 寄存器值、VoLTE 通话
> 0-100、TTS ±32767；此外 PWM 音频是 0-5 的另一套量纲。页面写"当前音量"之前必须先说清
> 显示谁的、以及那一套在默认构建里存不存在（tone 默认 `HWDEMO_AUDIO_ES8375_EN=n`，
> 没开时链接期就没有 `demo_audio_tone_get_volume`）。
>
> **想直接读音量没有可用 API**：`liot_audio2.h` 声明了 `Liot_AudioGetVolume(int *)`，
> 但全仓只有声明、没有实现（实现在闭源底包 `libliot_audio2.a` 里），读的是软音量还是
> 寄存器**仓库未记载**（实测）。要读数请走各 demo 的 getter。
> 为什么这是"不能做什么"：见 [`board-contract.md`](board-contract.md) §2。

## 4. 传感与位置

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| 加速度：倾斜/敲击/翻页手势 | `HWDEMO_SC7A20H_EN` | n | `demo_sc7a20h` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_sc7a20h/docs/demo_sc7a20h.md) | 睡眠 | — | 积木 |
| GNSS 定位（原始 NMEA / 解析后坐标） | `HWDEMO_GNSS_EN` | n | `demo_gnss` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_gnss/docs/demo_gnss.md) | 睡眠 | — | 积木 |
| 定位页（把坐标显示在屏上） | `APP_LOCATION_EN` | n | `app/src/app_location` · 无独立文档，见 [README](../../examples/L_CT4IT02_1698W/app/src/app_location/README.md) | 睡眠 | — | 单页 |

## 5. 电源与时间

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| 电池电量与充电状态（分压换算、OCV 曲线、充电四态） | `HWDEMO_BATTERY_ADC_EN` | n | shared `services/battery/battery_service.c` + demo entry · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_battery/docs/demo_battery.md) | 睡眠 | `l0_battery_adc_switch_default`、`l0_battery_charge_core_contract` | 积木 |
| 电池页面（LVGL 电量界面，50 ms 刷新） | `HWDEMO_BATTERY_UI_LVGL_EN` | n | `demo_battery/demo_battery_ui.c` | 必须同时开 `HWDEMO_BATTERY_ADC_EN` | — | 单页 |
| 低功耗：唤醒源、外设断电、深睡前状态 | `HWDEMO_SLEEP_EN` | n | `demo_sleep` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_sleep/docs/demo_sleep_用户使用说明.md) | **独占**：12 个外设开关都不能同开 | `l0_sleep_switch_default`、`l0_sleep_quiesce_plan` | 积木 |
| 产品壳：开机诊断、菜单、时间 | `BUILD_MODE=app`（`app/src/app_menu.c`） | demo 模式 | `app/` · [README](../../examples/L_CT4IT02_1698W/app/README.md) | app 模式下 `APP_*_EN` 至少要有一个，否则固件里没东西 | — | 积木 |

## 6. 存储与更新

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| 外部 flash（P25Q64 8 MiB）：读 ID、读写、擦除 | `HWDEMO_EXTFLASH_EN`（`HWDEMO_EXTFLASH_MODE=raw\|fs`） | n / raw | `demo_extflash` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_extflash/docs/demo_extflash.md) | 睡眠；`fs` × `LVGL_PHOTO_LFS` | `l0_extflash_switch_default`、`l0_extflash_single_entry` | 积木 |
| 键值存储（掉电保留的小数据） | `HWDEMO_KV_EN` | n | `demo_kv` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_kv/docs/demo_kv.md) | — | — | 积木 |
| 差分升级（FOTA） | `HWDEMO_FOTA_EN` | n | `demo_fota` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_fota/docs/demo_fota.md) | — | — | 积木 |

## 7. 系统与命令

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| AT 命令总表（全固件唯一注册点） | `HWDEMO_ATCMD_EN` | **y** | `demo_atcmd` · [doc](../../examples/L_CT4IT02_1698W/demo/src/demo_atcmd/docs/demo_atcmd.md) | — | `l0_atcmd_name_consistent`、`l0_atcmd_single_registration` | 积木 |
| 声音相关的 AT 子表（`+TONEVOL` 等） | `HWDEMO_ATCMD_TONE_EN` | y | 同上 | 需要 `HWDEMO_AUDIO_ES8375_EN` 才有东西可调 | `l0_atcmd_tonevol_registered` | 积木 |
| MP3 相关 AT 子表（`+MP3VOL` 等） | `HWDEMO_ATCMD_MP3_EN` | y | 同上 | 需要 `APP_MP3_EN` | `l0_mp3_unified` | 积木 |
| 电池相关 AT 子表（`+BATSRC`/`+BAT`/`+CHG`） | `HWDEMO_ATCMD_BAT_EN` | y | 同上 | 需要 `HWDEMO_BATTERY_ADC_EN` | `l0_battery_adc_atcmd_switch` | 积木 |
| 睡眠相关 AT 子表 | `HWDEMO_ATCMD_SLEEP_EN` | y | 同上 | 需要 `HWDEMO_SLEEP_EN` | `l0_sleep_atcmd_registered` | 积木 |

## 8. app 模式：产品应用

`BUILD_MODE=app` 才编进去的产品页（开关是 `APP_*_EN`，不是 `HWDEMO_*`）。

| 能力（用户看到的） | 开关 | 默认 | 落点 / 文档 | 冲突 | 证据 | 产品化程度 |
| --- | --- | --- | --- | --- | --- | --- |
| 吧唧相册：手机端推照片、翻页看/删/扫码绑定 | `APP_BAJI_EN` | **y**（仅 app 模式） | `baji_photo` · [档案](apps/baji-photo/README.md) | app 模式下 `APP_*_EN` 至少要有一个；与 `demo` 模式互不影响 | — | 单页 |

> 吧唧相册是**厂商成品**：23 个文件、19,951 行，含 MQTT 推送、HTTP 拉图、本地索引、GIF 播放、
> 扫码绑定。它比我们自己的 demo 复杂得多，但**没有验收单也没有屏图**，所以按本页的口径只是"单页"，
> 不是"完整产品"——判定标准见 §1。

## 9. 做不到 / 只能降级（先查这里）

被需求撞到这类边界时，先告诉用户"做不到"或"只能降级"，不要先写一版再发现。
每条都必须能追到来源；`.agents/tools/build/check_capabilities.py` 会核对表格与来源。

<!-- limits:begin -->
| 想要 | 现状 / 替代 | 依据 |
| --- | --- | --- |
| 读取已测量的音量（RMS/峰值） | 无测量 API，只有设定值与回读；自算 RMS 属降级 | [播放能力卡](capabilities/audio-playback.md) |
| 裸 ASCII 行触发 / data-mode | 无 data-mode；上位机口是 AT 口，只能走 AT 命令 | [抓帧协议](capabilities/screenshot-protocol.md) |
| 日志静音窗口 | trace 与 AT 同口，无锁、无静音 API | [抓帧协议](capabilities/screenshot-protocol.md) |
| `L_USBCOM` 作为应用串口 | 不向用户应用开放，不能据此另开一个口 | [抓帧协议](capabilities/screenshot-protocol.md) |
| UI kit 自带触摸原语 | `ui_panel_begin()` 不注册触摸，页面要自接 | [`ui_touch.h`](../../examples/L_CT4IT02_1698W/ui/ui_touch.h) |
| LVGL 内存池统计 / 固定池 | 本工程 `LV_MEM_CUSTOM=1`，没有 LVGL 池 | [lv_conf.h](../../examples/L_CT4IT02_1698W/driver/src/lvgl/lv_conf.h) |
| 硬件计步 | 只有 SC7A20H 三轴加速度计，没有计步器 | [硬能力契约](board-contract.md) |
| 准确的"当前时间" | 有 RTC API，对时与掉电走时未记载 | [硬能力契约](board-contract.md) |
<!-- limits:end -->

## 10. 明确不在能力清单里的

`demo_salary_calculator`（工资计算器，依赖 MP3 做语音报数）是**分支里的样例**，
没有独立文档也没有 L0 用例，不算可交付能力。同理，任何"只有 `.c` 没有文档、
没有 L0、没有 `MODULE_MAP` 登记"的目录，都还只是草稿。

## 11. 维护

- 加一行 = 加一个能力，同时要：`config` 默认 `n`、工程 `Makefile` 挂载块、
  `config/<demo>/test/Makefile` + 用例、`tests/Makefile` 的 `MODULE_MAP`、至少一条 L0。
- 本表由 `python .agents/tools/build/check_capabilities.py` 双向核对（表里写的必须存在，
  树里存在的 demo 必须在表里出现，每个应用档案页必须在这里被链到），漏一行会红。
- `产品化程度` 同样是核对项：`完整产品` 要能指向一份"验收单 + 屏图"齐全的档案页，`积木`
  不许指向档案页——不然"完整"就成了形容词。
