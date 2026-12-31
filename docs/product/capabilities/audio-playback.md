# 能力卡：语音播放（ES8375 + Opus 流式解码）

> 状态：已验证（2026-11-26，真机日志 + **人耳确认**）
> 适用：提示音、叫声、语音播报、闹钟——任何"点一下响一声 / 播一段 PCM"的页面。
> 不适用：多路同时播放、录音、需要精确到毫秒的对齐（本卡只覆盖单路单向播放）。

## 1. 一句话

在这块板上放声音只有三步：**给整板上电 → `Liot_AudioInit()` → 把 16 kHz 单声道 16-bit PCM
交给 `Liot_AudioPlay()`**。能放多久只取决于素材放哪：RAM 里放不下几秒，
内部 fs 放得下约 700 只 1 秒的叫声。

## 2. 硬件事实（别重新猜）

| 项 | 值 | 出处 |
| --- | --- | --- |
| 编解码器 | ES8375，I2C0 控制 + I2S0 数据 | `demo_sample_audio.c` |
| 声道 | 单声道，**右声道**（`L_AUD_MONO_RIGHT`） | 同上 |
| 采样/格式 | 16 kHz、`L_AUD_FRAMESIZE_16_16`、I2S、slave | 同上 |
| 功放使能脚 | 没有（`paGpioNum = -1`） | 同上 |
| 整板电源 | `L_GPIO_25` = 主 3V3、`L_GPIO_27` = AON 3V3；**这是整板两条电源轨，不是 codec 私有使能脚** | [board-guide.md](../../../examples/L_CT4IT02_1698W/docs/hardware/board-guide.md)；2026-11-26 更正 |
| 上电到可用 | 约 2 s（`SETTLE 2000 ms`，早于这个时间 ES8375 在 I2C 上不应答） | 实测 |

## 3. 最小可用序列

```c
/* 1. 整板上电（幂等：屏和模组也吃这两条轨，重复调用无害） */
(void)Liot_AonPowerCtl(true);
(void)Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
(void)Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
(void)Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);
liot_rtos_task_sleep_ms(2000u);              /* ES8375 需要这段上电时间 */

/* 2. 初始化（字段一个都别漏，默认值不等于这块板） */
memset(&cfg, 0, sizeof(cfg));
cfg.i2cNum   = 0;
cfg.i2sNum   = 0;
cfg.paGpioNum = -1;
cfg.codecType = L_AUD_ES8375;
cfg.channel   = L_AUD_MONO_RIGHT;
cfg.role      = L_AUD_ROLE_SLAVE;
cfg.mode      = L_AUD_MODE_I2S;
cfg.frameSize = L_AUD_FRAMESIZE_16_16;
cfg.samples   = L_AUD_16K_SAMPLES;
cfg.callback  = on_codec_event;              /* 可空，但留着好排障 */
if (Liot_AudioInit(&cfg) != L_AUD_ERR_SUCCESS) { return false; }
(void)Liot_AudioSetVolume(60);               /* 两个都要设，缺一个会很小声 */
(void)Liot_AudioSetCodecVolume(60);

/* 3. 播一段（阻塞！见 §7.2） */
(void)Liot_AudioPlay(pcm, bytes);
(void)Liot_AudioWaitPlayFinish(LIOT_WAIT_FOREVER);
```

## 4. 流式播放怎么组织（示例页的做法）

一次 `Liot_AudioPlay()` 的缓冲是有限的，长音频要**边解边放**：

```
CRY1 包 → 每 20 ms 一帧 Opus → 解码到 [960] int16 → 攒满 50 帧（32,000 B，堆分配）
        → Liot_AudioPlay(32000 B = 1.0 s) → WaitPlayFinish → 下一块
```

- 一块 1 s 是权衡：块太小，调用开销和断音风险上升；块太大，堆压力上升。
- 解码 0.55 ms/帧，而帧长 20 ms → **占 2.7% 预算**，可以在播放任务里同步解。
- **播放与解码都在自己的任务里**（`sample_cry`，栈 6144、优先级 5），
  LVGL 任务只负责"请求"，刷屏 `refresh ms=98` 不受影响。
- 素材不在包里时打一行 `[cry] no clip id=N` 然后静默返回——不阻塞、不报错。

## 5. 实测数字

| 指标 | 值 | 怎么测的 |
| --- | --- | --- |
| 上电到就绪 | ≈ 2 s（含 2 s settle） | `[audio] ready` 出现时刻 |
| 单帧解码 | **0.55 ms / 20 ms 帧** | 12 只样例轮流解，累计计时 |
| 一只叫声 | 19–84 帧、6,080–26,880 采样 = 0.38–1.68 s | 12 只全解 |
| 一次播放 | 47 帧 / 30,080 B PCM | `[cry] play id=25 ...` |
| 首块前预热 | 100 ms 静音（3,200 B）冲一次 codec | `WARMUP` |
| 镜像成本 | +91 KB（含 Opus 解码器与 12 只样例包） | 开/关对比 |
| **可闻性** | **12 只全部可闻** | 人耳确认（2026-11-26） |

## 6. 日志判据（排障先看这三行）

| 日志 | 含义 |
| --- | --- |
| `[audio] ready vol=60 warmup=0` | codec 起来了、音量设了、预热静音播完了。**这行没出现就别往下查素材** |
| `[cry] play id=25 frames=47 pcm=30080 ms=…` | 解码+播放完成，字节数是"确实交给硬件的数据量" |
| `[cry] no clip id=950` | 这只没有素材，静默是预期行为 |

**诚实边界**：日志只能证明"数据交给了硬件"，**不能证明人耳听见**。
可闻性必须人耳确认（本卡的那条结论就是这么来的）。

## 7. 坑（每条都踩过）

1. **`L_GPIO_25/27` 不是 codec 使能**。它们是整板 3V3 与 AON 3V3，屏和模组同吃；
   当 codec 私有开关反复拉低会连带屏闪/模组复位。只需要在第一次上电时置高，之后幂等。
2. **`Liot_AudioWaitPlayFinish()` 会阻塞整个调用者**。放进 LVGL 回调里 = 界面卡死 1 s。
   必须在自己任务里等。
3. **两个音量接口都要调**（`SetVolume` 与 `SetCodecVolume`），只调一个会得出"很小声"的误判。
4. **别在开机时自动播**。2026-11-26 的复位循环事故里，正是"开机幽灵触摸 → 播一声"
   把一次硬件探针失败放大成"一直在输出声音"（见
   内部 limitations_plan §7.6）。
   任何"开机就出声"的设计都要单独审。
5. **容量不是无限的**：内部 fs 实测可写 761,856 B、写 32.6 KB/s，
   一只 1 KB 的叫声 → 约 700 只；全量 1025 只装不下，**无声是容量结论不是 bug**。

## 8. 搬到新页面要改什么

1. 素材打包：`examples/L_CT4IT02_1698W/demo/src/demo_sample/tools/gen_sample_cries.py`
   是现成的 CRY1 打包器（ffmpeg + libopus，8 kbps/16 kHz/20 ms）；
2. 解析与播放：`demo_sample_cry.c`（纯解析，宿主可测）+ `demo_sample_cry_play.c`（任务与解码）；
3. 上电与播放入口：`demo_sample_audio.c`（本卡 §3 的落地）；
4. 工程 `Makefile` 要有 `BUILD_THPART_OPUS_ENABLE := y`，并把上面三个 `.o` 逐个挂上；
5. 宿主测试照 `demo_sample_cry.c` 的 13 条 CRY1 用例抄一份。

## 9. 证据与日期

- 真机日志：`[audio] ready vol=60 warmup=0`、`[cry] play id=1 frames=48 pcm=30720`；
- 人耳确认：2026-11-26，用户确认 12 只样例可闻；
- 解码：12/12 成功、0.55 ms/帧（`limitations_plan.md` §7.5）；
- 镜像：加入 opus + 素材 + 播放任务后 +91 KB，1,721,768 B。
