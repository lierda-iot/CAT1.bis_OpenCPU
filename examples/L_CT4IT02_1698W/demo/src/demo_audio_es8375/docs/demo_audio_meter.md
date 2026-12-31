# demo_audio_meter - the meter page

> 一句话：一个音量计页面，读数是**真测出来的**（ES8375 录音 → RMS → dBFS），
> 画法依据本板实测的四条绘制规则，
> 并顺手提供了 `SCRSHOT_V1` 屏幕取帧（AT 单口、RLE 文本载荷 + 整帧校验）。
> 状态：宿主单测 + L0 + 真机取帧已验证；真机 `source=audio` 未验证（见 §5）。

## 1 打开它

```powershell
# 开关默认 n；打开要全编（新增 -D 必须 all，否则旧的 0demo_main.o 会照旧链接）
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_AUDIO_METER_EN=y
```

改文案/颜色/阈值只动 `.c`，用 `build`（增量 ~22 s）即可。

## 2 文件

源码统一放在 `demo/src/demo_audio_es8375/audio_meter/`。

| 文件 | 职责 |
| --- | --- |
| `audio_meter/demo_audio_meter_core.h/.c` | 纯算术：非对称 EMA（Q8）、统计读原始值、定宽格式化、锚定 bob、弹窗层掩码、RMS/dBFS。**不碰任何 SDK 符号**，宿主可测 |
| `audio_meter/demo_audio_meter.h/.c` | 采样任务：开 codec、录音、算读数、发布快照；失败退化为扫描 |
| `audio_meter/demo_audio_meter_ui.h/.c` | 页面：`ui_panel_begin` + 环 + 定宽读数 + 徽标 + 统计行 + 定时弹窗 + 50 ms 刷新 |
| `audio_meter/demo_audio_meter_screen_core.h/.c` | 帧封装：announce、trailer、帧校验和、scale 回落（纯函数） |
| `audio_meter/demo_audio_meter_screen.h/.c` | 帧传输：`ui_scrshot_capture()` + `ui_scrshot_emit()`，逐行进 `liot_trace` |
| `audio_meter/demo_audio_meter_at.h/.c` | `AT+SCRSHOT[=<scale>]`：只解析 scale、抬请求标志，不取帧 |
| `test/meter/` | 两个 Unity 二进制：core 18 例、screen 6 例 |

## 3 三条设计决定

1. **测量与显示分离**：采样任务拥有 codec 与平滑器，页面只读快照。
   好处是算术能在宿主机上跑；代价是多一个任务（8 KB 栈、80 ms 一次）。
2. **失败要说出来，不能假装在测**：codec 打不开或连续 4 次录音失败 → 切 `sweep`，
   日志 `source=sweep`。页面上数字继续动，但日志能分辨"测到的"和"演示的"。
3. **阴影必须是能看见的颜色**：弹窗阴影不画成页面背景色，而是
   `ui_tokens.h` 里背景与卡片色的中点（`ui_meter_pop_shadow_rgb()`）。背景色的"阴影"
   等于没有阴影，也让"有没有残留块"变得不可检测（第一版就是这个错，真机取帧才发现）。
4. **帧走唯一允许应用层使用的口**：`Lierda At Port`。`L_USBCOM` 在本产品上
   不向应用层开放，所以帧用 `ui_scrshot` 的 RLE 文本块逐行输出，配 announce + trailer
   两行封边；trailer 里是**跨行累加**的帧校验和，丢行会报错而不是解出一张错图。
   代价：文本编码、和日志同流；收益：不依赖任何非公开接口。

## 4 与外来需求的差异（必读）

| 需求原话 | 本页做法 | 原因 |
| --- | --- | --- |
| 事件触发弹窗（触摸） | 定时器 8 s 开 / 12 s 关 | 本仓 UI 工具包没有触摸原语，不值得为演示再抄 60 行触摸初始化 |
| 上位机发裸行触发 | `AT+SCRSHOT` | 唯一上位机口是 AT 口，裸行收不到（见能力卡 §6） |
| 单口传输 | 单口（`Lierda At Port`） | 满足原需求；帧用 RLE 文本编码 + 帧校验和替代裸字节 |
| 原始 RGB565 载荷 | RLE 文本载荷（`SHOT v1` 块） | `L_USBCOM` 不向应用层开放，裸字节无从发送；RLE 在本页反而更小（13.5 KiB vs 253 KiB） |
| 池耗尽→白屏 | 不适用 | 本工程 `LV_MEM_CUSTOM=1`，对象走系统 `malloc`，没有 LVGL 池 |

## 5 验证记录

| 断言 | 命令 / 证据 |
| --- | --- |
| 24 个宿主用例全过 | `.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=audio_meter` → `18 Tests 0 Failures` / `6 Tests 0 Failures` |
| 挂载/开关/AT/派发一致 | L0 `l0_audio_meter_switch_and_mount`（`run_autotest.py --level static`） |
| 定宽读数 + 单掩码弹窗 | L0 `l0_audio_meter_fixed_width` |
| 接入完整性 10/10 | `python .agents/skills/lsdk-new-feature/scripts/check_feature_wiring.py --feature demo_audio_meter` |
| 真机取帧（半分辨率） | `python tools/flashtools/flash_cli/screen_shot.py --out out/shot-half.png` → `frame 360x360 scale=2 capture=180x180 zoom=2 rows=180 sum=754922` |
| 真机取帧（全分辨率） | `screen_shot.py --scale 1 --out out/shot-full.png` → `capture=360x360 rows=360 sum=2028209`，实测 2.3 s、36 558 B 文本 |
| 画面是真实内容 | 半分辨率帧像素统计：77 种颜色；`0x0021`=22520、`0x0000`=6955、`0x0884`=1021、`0x269D`=717；亮色文字包围盒 (66,64)-(115,80)，换算全分辨率 ≈(132,128)-(230,160)，与二进制帧时代的 (147,128)-(226,161) 一致 |
| 弹窗两层同进同出（玻璃上） | 6 帧序列：`p1` 实体可见（卡片色 940 px）且阴影可见（派生色 0x0862，2151 px），`p2`–`p6` 两者都不在 |
| 阴影与背景可区分 | L0 `l0_audio_meter_fixed_width` 断言 `ui_meter_pop_shadow_rgb()` 存在且 `s_popup_shadow` 不用 `UI_COLOR_BG` |
| 真机 `source=audio` | **NOT RUN**（启动日志在 USB 重枚举期丢了，见 §6） |

## 6 已知边界

- dB 是相对值：满量程 `100.0`、`-60 dBFS` 地板 `40.0`，**不是声压级**，没有校准。
- 与 `HWDEMO_AUDIO_ES8375_EN` / `XIAOZHI` / `MP3_HEADLESS` / `SALARY_CALCULATOR` 争用同一个
  codec；本页没有写 `$(error)` 拦截（默认全 `n`，L0 目前只管本页自己的开关注册）。
- 启动日志（`[meter] demo start` / `source=`）在烧录后的 15 s 抓取窗口里为空：
  这是本仓已知的"USB 重枚举期最早两行必丢"，不是没打印；要抓得靠串口保持连接后复位。
- 录音路径本仓自评"未做真机验收"（`demo_audio_es8375/docs/demo_audio_es8375.md`），
  本页只是第一个把它当读数源用的地方。
