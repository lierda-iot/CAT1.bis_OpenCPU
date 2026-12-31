# 能力卡：屏幕取帧（SCRSHOT_V1）

> 一句话：上位机发一条 AT 命令，设备回一帧**自校验的整屏画面**，上位机解码成 PNG。
> 状态：**已实现，真机端到端已验证**（2026-11-26，AT 通道，scale 1/2 各验证）。
> 适用：`L_CT4IT02_1698W`（360×360、RGB565）。

## 0 命名

- `SCRSHOT` = **screen shot**（本仓自定义缩写）：一次整屏取帧。AT 命令 `AT+SCRSHOT`，
  线上标签 `SCRSHOT_V1`，设备模块 `demo_audio_meter_screen*.c`，上位机 `screen_shot.py`。
- 载荷块 `SHOT v1` 不属本能力，它是 `ui_scrshot` 的文本编码（多个页面共用），
  这里只负责封边与校验。
- 参考需求把这条协议叫 `FAP_SCREENSHOT_V1`，其中 `FAP` 在原文里**没有展开**。本仓不使用
  这个未知缩写（改名记录见 内部复盘 P16），因为协议
  标签是给后来者读的，缩写是约定而不是规格。

## 1 能做什么 / 不能做什么

| 能 | 不能 |
| --- | --- |
| 一条 AT 命令拿一帧整屏画面，默认半分辨率（180×180，约 13.5 KiB 文本） | **拿不到"原始二进制流"**：本产品不向应用层开放 `L_USBCOM`，帧只能走 AT/日志通道，必须是文本编码 |
| 尾部带整帧校验和，丢行/截断可检测，上位机报错而不是给你一张错图 | 不能保证"取帧期间 UI 静止"：取帧会先整屏重绘一次 |
| `scale=1` 全分辨率（360×360，约 36 KiB 文本，实测 2.3 s） | 不替代 `ui_scrshot` 文本通道：它仍是黄金样本门禁的证据源（本能力复用了它的编码） |
| 只用一个口：**`Lierda At Port`**，触发与帧都在这里 | 触发与帧同流，所以帧期间不要有其他高频日志（靠校验和兜底，不靠静默） |

## 2 协议

**一个口**：`Lierda At Port`（AT 应答 + `liot_trace`）。这是本产品允许应用层使用的口。

```text
host -> AT       AT+SCRSHOT            （默认 scale=2）
                 AT+SCRSHOT=<1..4>     （指定缩放）
AT   -> host     +SCRSHOT: 1 / OK
AT   -> host     SCRSHOT_V1 <w> <h> RLE6 <scale>
AT   -> host     SHOT v1 <scale> <rows> <cols>
AT   -> host     SHOT <row> <chunk> <sum4> <runs...>      （每行一条，≤80 段）
AT   -> host     SHOT END <rows>
AT   -> host     SCRSHOT_V1 END <sum32>
```

- 载荷是 `ui_scrshot` 的 RLE 文本块：每段 `2 位十六进制游程 + 4 位十六进制 RGB565`。
- `<rows> = <h> / scale`，`<cols> = <w> / scale`；上位机按 `SHOT END` 定帧，不按静默定帧。
- `<sum32>` = 所有载荷行（`SHOT ...`，**不含换行**）逐字符求和 `mod 2^32`，跨行累加。
- 行级 `sum4` 校验单行完整性，帧级 `<sum32>` 校验"有没有丢行"——两层都要过。

**为什么不是原始二进制**：参考需求假设帧走一条独立的数据通道、发裸字节。本产品
（2026-11-26 确认）不向应用层开放 `L_USBCOM`，而 `liot_usb.h` 也只暴露
`liot_usb_drv_is_enabled()`，没有任何"用户态写 USB 数据口"的 API。因此裸字节方案
在本产品上**不可交付**；保留的是协议**目的**（一次触发、可定界、可校验）和**名字**，
换掉的是载体与编码。

## 3 怎么用

```powershell
# 取一帧并解码成 PNG（端口按描述识别，不写死 COM 号）
python tools/flashtools/flash_cli/screen_shot.py --out out/meter.png

# 全分辨率
python tools/flashtools/flash_cli/screen_shot.py --scale 1 --out out/meter-full.png

# 保留原始行文本（排查协议问题）
python tools/flashtools/flash_cli/screen_shot.py --keep-text out/frame.txt --out out/meter.png
```

退出码：`0` 取到并通过校验；`1` 没取到/校验失败；`2` 环境问题（缺 pyserial、找不到端口）。

## 4 实现位置

| 层 | 文件 |
| --- | --- |
| 帧封装（announce / trailer / 校验和，纯函数，宿主可测） | `demo/src/demo_audio_es8375/audio_meter/demo_audio_meter_screen_core.c` |
| 传输（`liot_trace` 逐行输出 + 帧校验累加） | `demo/src/demo_audio_es8375/audio_meter/demo_audio_meter_screen.c` |
| AT 入口（只解析 scale、置请求标志，不取帧） | `demo/src/demo_audio_es8375/audio_meter/demo_audio_meter_at.c` |
| 取帧时机（页面线程、LVGL 拥有者） | `demo/src/demo_audio_es8375/audio_meter/demo_audio_meter_ui.c` |
| 编码器（RLE 文本块） | `ui/ui_scrshot.c`（`ui_scrshot_emit()`） |
| 缓冲归还（中途放弃时复位状态机） | `ui/ui_scrshot.h`（`ui_scrshot_release_frame()`） |
| 上位机（触发 + 校验 + 解码 + PNG） | `tools/flashtools/flash_cli/screen_shot.py`（解码复用 `shot.py`） |

为什么 AT 处理函数不直接取帧：LVGL 不是线程安全的，AT 任务上下文在本仓没有文档；
处理函数只抬标志，由页面 50 ms 定时器在 UI 线程里取帧并输出。

## 5 验证

| 断言 | 证据 |
| --- | --- |
| announce/trailer/校验和格式与文档一致 | `demo/src/demo_audio_es8375/test/meter/test_demo_audio_meter_screen_core.c`（6 例） |
| AT 命令注册进唯一 AT 表，且不再使用 `L_USBCOM` | L0 `l0_audio_meter_switch_and_mount`（含"不得写关闭口"的静态断言） |
| 半分辨率取帧成功 | `screen_shot.py --scale 2` → `frame 360x360 scale=2 capture=180x180 zoom=2 rows=180 sum=754922`（2026-11-26） |
| 全分辨率取帧成功 | `screen_shot.py --scale 1` → `capture=360x360 rows=360 sum=2028209`，实测 2.3 s |
| 帧校验和一致 | 两次取帧 `sum` 与设备 trailer 相同（丢行会直接报 `checksum mismatch`） |
| 画面有真实内容 | 半分辨率帧像素统计：77 种颜色；主色 `0x0021`=22520、`0x0000`=6955、`0x0884`=1021、`0x269D`=717；亮色文字包围盒 (66,64)-(115,80)，换算全分辨率 ≈ (132,128)-(230,160)，与二进制帧时代的 (147,128)-(226,161) 一致 |

## 6 未验证 / 边界

1. **吞吐是"实测一次"**：半分辨率约 1 s 级，全分辨率 2.3 s（含握手与一次整屏重绘），
   没有做压力测试；`capture_log.py` 逐字节读会慢到十几秒，**别用它测吞吐**（工具瓶颈）。
2. **同流干扰**：触发与帧都在 AT 口。取帧期间若其他任务高频打印，帧变慢但不会错
   （只有 `SHOT ` 开头的行计入校验和）；本仓无日志静音 API。
3. **文本体积随画面复杂度变**：本页（大面积纯色）scale 2 ≈ 13.5 KiB；照片类画面 RLE
   会退化，最坏每像素一段（约 3 倍于裸像素）。
4. **`AT+SCRSHOT=` 的 scale 越界会被静默回落到 2**（回复仍是 `+SCRSHOT: 1`），实际
   scale 以 announce 行为准。
5. 若 `L_USBCOM` 将来对应用层开放，可加 `--transport usb` 走回裸字节路径；本次刻意
   不实现，避免依赖非公开口。

## 7 不覆盖

- 不覆盖其他分辨率/色深；协议字段能表达，设备端固定按当前面板尺寸取帧。
- 不覆盖"取到一半断电"的恢复语义（上位机只会看到帧不完整并报错）。
- 不覆盖安全影响：取帧不需要鉴权，任何能打开 AT 口的人都能取屏。
