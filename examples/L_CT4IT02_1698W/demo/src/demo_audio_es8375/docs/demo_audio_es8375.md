# demo_audio_es8375：ES8375 声音 demo（tone / record / speaker 三形态）

更新时间：2026-12-21（新增 `speaker` 30 s 扬声器性能测试形态；`tone` / `record` 语义不变）

## 1. 一句话

本工程**唯一**的 ES8375 声音 demo：三种形态共用同一套供电时序、同一次 codec
初始化与同一个音量 API。

- `tone`（默认）：循环播放 1 kHz 正弦 PCM，验证整条音频链路；
- `record`（实验性）：麦克风录一段 → 扬声器放一遍 → 再录。
- `speaker`（性能测试）：循环播放 30 s 的 1 kHz 左声道 0 dBFS 素材；输入 WAV
  先离线转成板端已验证的 16 kHz / 16-bit / 单声道 PCM，便于做扬声器连续
  输出、温升、功耗和声学台架测试。

`demo/src/demo_1khz_tone/` 已并入本目录，`git log --follow` 可追历史。

## 2. 最快上手

```powershell
# 默认形态：1 kHz 循环 + AT+TONEVOL
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_AUDIO_ES8375_EN=y

# 麦克风录放回环（实验性，未做真机验收）
... BUILD_MODE=demo HWDEMO_AUDIO_ES8375_EN=y HWDEMO_AUDIO_MODE=record

# 30 s 扬声器性能测试循环（默认音量仍是 50，可用 AT+TONEVOL 调整）
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_AUDIO_ES8375_EN=y HWDEMO_AUDIO_MODE=speaker

# 只想听声、不要 demo AT 命令
... BUILD_MODE=demo HWDEMO_AUDIO_ES8375_EN=y HWDEMO_ATCMD_EN=n

# 宿测（音量 8 条 + speaker core 4 条）
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=audio_tone
```

以上是默认 V02 命令，不需要写 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1`；V01 必须显式传
`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，并使用 `MODEM=NT26F9D0 MODEMPKG=F9D_A`。

## 3. 编译开关

| 开关 | 默认 | 作用 |
| --- | --- | --- |
| `HWDEMO_AUDIO_ES8375_EN` | `n` | 声音 demo 总闸；同时决定 `0demo_main.c` 是否创建 `liot_audio_es8375_demo_thread`（10 KB 栈） |
| `HWDEMO_AUDIO_MODE` | `tone` | `tone` \| `record` \| `speaker`；非法值 `make` 直接 `$(error)`，不产出固件 |
| `HWDEMO_ATCMD_EN` | `y` | 全固件 demo AT 表总闸（见 `demo_atcmd.md`） |
| `HWDEMO_ATCMD_TONE_EN` | `y` | 本 demo 的 `+TONEVOL` 子闸 |

四点必须知道：

1. **形态与 AT 是两层闸门**：`HWDEMO_ATCMD_EN=n` 或 `HWDEMO_ATCMD_TONE_EN=n`
   只让 `AT+TONEVOL` 消失（连同 `_at.o`、表项、横幅），**单音照播**。
2. **不再由小智抢占**：小智现在是 app 模式的 `APP_XIAOZHI_EN=y` 能力，不再从
   `HWDEMO_AUDIO_ES8375_EN` 派生；本 demo 的音频形态不会被它静默改写。
3. `MODE=record` 是**实验性**能力，默认路径永远是 `tone`。
4. `MODE=speaker` 只改变播放素材与循环时长，沿用 `tone` 的上电、codec、音量和
   AT 路径；不新增数据类型、任务或协议。默认 `tone` 路径不含 960,000 B 素材。

## 4. 硬件与引脚

| 项 | 值 |
| --- | --- |
| Codec | ES8375（`L_AUD_ES8375`），I2C0 + I2S0 |
| I2C | `i2c0`，SDA = GPIO38，SCL = GPIO39 |
| I2S | `i2s0`，slave，16 kHz / 16 bit / 单声道（`L_AUD_MONO_RIGHT`） |
| 外置 PA | 无，`paGpioNum = -1` |
| 供电使能 | `L_GPIO_25`、`L_GPIO_27` 输出高 |

前置条件：`config/iodriver.ini` 必须保留 `i2c0` 映射，否则 codec 初始化失败。

```ini
i2c0_default=0
i2c0_pin_scl=39,2
i2c0_pin_sda=38,2
```

## 5. 启动顺序与预期日志

`tone` 形态 + AT 开启（默认构建）的 boot 顺序：

```text
L_CT4IT02_1698W demo start
[demo-atcmd] table=2
[tone-1khz] AT ready: AT+TONEVOL=<0-100>, AT+TONEVOL?
[tone-1khz] standalone demo start
[tone-1khz] mode=tone asset=1khz len=32000
[tone-1khz] AudioInit ret=0 len=32000
[tone-1khz] volume=50 sw ret=0 codec ret=0
[tone-1khz] loop=0 play ret=0
```

要点：

- `[demo-atcmd] table=2` 与 `AT ready` 出现在任务之前：AT 表由 `user_main()`
  统一注册，`+DEMOAT` + `+TONEVOL` 共 2 条（本 demo 独占构建时）。
- `mode=` 用于区分形态；`tone` / `record` 的 `standalone demo start`、
  `AudioInit ret=… len=…`、`volume=…`、`loop=… play ret=…` 逐字保留，
  宿主金样本与 `L3` 断言依赖它们；`speaker` 只追加 `speaker cycle=`。
- 上电时序固定为：`AonPowerCtl` → `SetVoltage(3.3 V)` → `GPIO25/27` 高 →
  **等 2 s** → `Liot_AudioInit`。这 2 s 是 ES8375 上电稳定窗口，不要删。
- 音频事件按 `[tone-1khz] audio event=<n> name=<start|pause|finish|close|resume>`
  打印；`USB` 重枚举期最早两行 boot 日志本来就会丢，不必当成故障。
- `AudioInit` 失败时线程不退出，只打日志后进入保活循环（1 s 一次）。

`speaker` 形态额外打印：

```text
[tone-1khz] mode=speaker asset=1khz_l_0db_30s len=960000 duration_ms=30000
[tone-1khz] AudioInit ret=0 len=960000
[tone-1khz] loop=0 play ret=0
[tone-1khz] speaker cycle=1 elapsed_ms=30000
```

`loop=` 每轮一次，`speaker cycle=` 在 `play_once` 返回并等待结束后打印；`elapsed_ms`
由 32 位系统 tick 的差值计算，包含一次 `Liot_AudioPlay` 送入与
`Liot_AudioWaitPlayFinish` 等待的整轮时间。日志只证明调用返回和耗时，不证明
人耳可闻、声压级或总谐波失真。

## 6. AT 命令

`AT+TONEVOL` 的**表项与横幅不在本目录**：它们由 `demo/src/demo_atcmd/` 统一
注册（SDK 每固件只有一张 AT 表，第二次注册会整表替换）。本目录只提供 handler
`tone_volume_atcmd`。机制说明见 [demo_atcmd.md](../../demo_atcmd/docs/demo_atcmd.md)。

| 命令 | 回复 |
| --- | --- |
| `AT+TONEVOL?` | `+TONEVOL: <0-100>` + `OK` |
| `AT+TONEVOL=?` | `+TONEVOL: (0-100)` + `OK` |
| `AT+TONEVOL=<0-100>` | `+TONEVOL: <vol>` + `OK`，并打 `[tone-1khz] AT volume set=<vol>` |
| 越界 / 非数字 / 多余参数 | `ERROR`（原值保持） |

- 默认音量 50、上限 100，定义在 `demo_audio_tone_core.h`
  （`DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT` / `DEMO_AUDIO_TONE_USER_VOLUME_MAX`）。
- 音量只在 `AudioInit` 成功后真正下发；之后每次 SET 都走同一条
  `apply_volume()`（软音量 + Codec 音量一起改，并打印返回值）。
- `record` / `speaker` 形态下命令同样可用，作用于回放音量；`speaker` 默认仍为 50，
  满音量测试需显式设置 `AT+TONEVOL=100`。

## 7. 素材与换素材

| 文件 | 大小 | 用途 |
| --- | --- | --- |
| `assets/sine_1khz_16k_mono_s16le.pcm` | 32,000 B | 默认 `tone` 形态音源（16 kHz / 16 bit / 单声道 / s16le，1 秒） |
| `assets/voice_sample_16k_mono_s16le.pcm` | 100,316 B | 原参考实现内嵌的语音样本，**未编入固件**，仅作对比/替换素材 |
| `assets/21. 1KHzL-0dB-30s.wav` | 7,938,044 B | `speaker` 原始参考素材（44.1 kHz / 24-bit / 双声道 / 30 s）；**不直接编入固件** |
| `assets/speaker_1khz_16k_mono_s16le_30s.pcm` | 960,000 B | `speaker` 形态实际链接的板端 PCM（16 kHz / 16-bit / 单声道 / s16le，30 s，左声道） |

`speaker` 的 WAV 不能直接交给 `Liot_AudioPlay`：本板 ES8375 验证路径是 16 kHz /
16-bit / 单声道，而 `Liot_AudioPlayWav()` 只检查 RIFF/WAVE/PCM 头并转发头部后的
原始字节，不做采样率转换、位深转换或声道混合。转换由脚本完成并固定校验和：

```sh
python examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/tools/convert_speaker_wav.py --check
```

脚本只使用 Python 标准库：取 WAV 左声道（源名中的 `L`），按 16,000 / 44,100
有理数线性插值，24-bit 样本四舍五入到 16-bit 并限幅，输出 480,000 帧 /
960,000 B。`--check` 重算并与入库 PCM 逐字节比较，当前输出的 SHA-256 为
`b82c80fcdeaa3255b74fdffb531b2a3db531d53acf5a44bedcfd1173a7efd776`。

### 7.1 音频 0 dBm / 0 dBFS 的作用

- **0 dBm 是功率参考，不是音量档位或声压级**：`0 dBm = 1 mW`。负载为 `R` 时
  `Vrms = sqrt(0.001 × R)`：600 Ω 线路约定约为 0.775 Vrms，8 Ω 约 89.4 mVrms
  （峰值约 126 mV），4 Ω 约 63.2 mVrms。它提供一个可由仪表复现的小信号参考，
  用于比较增益、频响、灵敏度或失真；是否把 0 dBm 作为扬声器测试条件取决于
  测试规范、负载阻抗和声学条件。
- **本素材的 `0dB` 实测是数字满幅 0 dBFS**：左声道 1 kHz 峰值约 −0.0003 dBFS、
  RMS 约 −3.01 dBFS；不是 1 mW，也不是扬声器端的声压。脚本把峰值保留在
  16-bit 满幅附近，所以它是**固定满幅激励**，适合做可重复的扬声器压力/性能
  测试，不等价于 0 dBm 的功率输入。
- **在 speaker 测试里的作用**：① 统一 1 kHz / 左声道 / 30 s / 固定哈希的激励，
  让不同音量、温度、固件轮次可比；② 配合 `AT+TONEVOL=100` 看 codec/DAC/功放/
  扬声器的最大余量，观察 SPL 不再增长、THD 上升、削波或压缩；③ 30 s 连续
  循环用于温升、电流、SPL 漂移与长稳观察；④ 默认音量 50 仅作低档基线，
  `AT+TONEVOL=100` 也不能被声称为 0 dBm。
- **若测试要求真的 0 dBm**：需要在已知负载（如 4 Ω/8 Ω 假负载或已确认的扬声器）
  上用真 RMS 表/音频分析仪测量，调音量或增益使 `P = Vrms² / R = 1 mW`，并记录
  负载、带宽和实测 Vrms。`AT+TONEVOL` 的 0–100 是软件/Codec 档位，没有经过
  dBm 校准；当前固件不保证扬声器端为 0 dBm，也不据此声称达到某个 SPL/THD 指标。

换音源 = 改 `demo_audio_es8375.c` 顶部 `.incbin` 的一行路径，然后删
`demo_audio_es8375.o` 或 `clean`（`.incbin` 不被 make 依赖跟踪，不删会沿用旧素材）。

格式必须一致（16 kHz / 16 bit / 单声道 / little-endian），长度任意但建议整秒；
段首尾各有 `.balign 16`，别删。

## 8. 模块地图（要改什么改哪里）

| 文件 | 职责 |
| --- | --- |
| `demo_audio_es8375.c` | 入口线程：`.incbin` 素材、上电时序、codec 初始化、播放/录音循环、事件回调 |
| `demo_audio_es8375.h` | 对外只有 `demo_audio_tone_set_volume()` / `demo_audio_tone_get_volume()` |
| `demo_audio_es8375_at.c` | `AT+TONEVOL` 的 handler（不含表、不含注册、不含横幅） |
| `demo_audio_tone_core.h` | 纯逻辑 seam：音量范围校验与默认值（header-only，宿主可测） |
| `demo_audio_speaker_core.h` | 纯逻辑 seam：speaker 格式常量、精确字节数校验、回绕安全耗时（header-only） |
| `tools/convert_speaker_wav.py` | 源 WAV → 板端 30 s PCM 的确定性转换与 `--check` |
| `test/` | Unity 宿测：音量 8 条 + speaker core 4 条，跑的是上面的两个 seam |

| 需求 | 改哪里 |
| --- | --- |
| 改默认/上限音量 | `demo_audio_tone_core.h` 两个宏 + 同步 `flash_cli` 的 spec/断言 |
| 换上电时序、延时 | `demo_audio_es8375.c` 的 `audio_power_on()` |
| 改 AT 命令行为 | `demo_audio_es8375_at.c`（handler） |
| 改命令表项 / 启动横幅 | `demo/src/demo_atcmd/demo_atcmd.c`（另一个模块） |
| 加第四种形态 | `config` + Makefile 的 `filter` 白名单 + `#ifdef` 分支 |

不变量：ES8375 只初始化一次（`audio_init_once()`）；播放只有 `play_once()`、
音量只有 `apply_volume()`；一个固件只有一个声音入口符号
`liot_audio_es8375_demo_thread`。

## 9. 测试与验证

```powershell
# 宿测 12 用例：音量 8 条 + speaker core 4 条
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=audio_tone

# 静态契约（L0）+ 产物自检（L2）
python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level static

# 全量（L0+L2+L3 真机；不加 --with-burn 就不写 flash），--build-log 传当次构建日志
python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level full --build-log gccout/sound-tone-build.log
```

L0 里与本 demo 相关的守卫：`l0_atcmd_tonevol_registered`（表项在 hub、本目录无
register）、`l0_atcmd_switch_guard`（对象在 ES8375 的 else 分支 + AT 双层闸门）、
`l0_sound_mode_switch`、`l0_sound_dedup_single_impl`、`l0_sound_asset_incbin`、
`l0_sound_speaker_asset`、`l0_sound_feature_wiring`、`l0_tone_core_seam_shared`。

### 验证状态（2026-11-23 实测）

- **编译**：`demo` + `HWDEMO_AUDIO_ES8375_EN=y` 通过（`Build end : Time-used 618.436s`）。
  `demo_audio_es8375.o` 36,116 B（含 32,000 B `.incbin` 素材）、`_at.o` 1,588 B；
  产物 `_01.binpkg` 2,473,592 B（较基线 2,471,080 B 仅 +0.10%）。
- **宿测**：8/8 PASS；旧模块名 `MODULE=tone_1khz` 也落到 `audio_es8375`（同样 8/8）。
- **门禁**：`run_autotest --level static` → L0 73/73；`--level artifact` → L2 6 pass
  （`bin_strings` 命中 `tone-1khz` ×8 / `standalone demo start` ×1 / `TONEVOL` ×5）；
  `--level full`（真机）→ 89 用例 84 pass / 5 skip / 0 fail，退出码 0，其中
  `hil_tonevol_matrix` 6 步断言全中、`hil_boot_log` 命中黄金行 + 20 条 `loop`、
  `hil_demo_atcmd_combo` 核对 `+DEMOAT` 报 2 条命令。
- **真机 tone 形态**（烧录 `--verify --post-check --tonevol-gate` 全 PASS）：
  `ATI` = `NT26F9D0` / `V1.7.5.0` / `appV01`，`AT+CGMR` = `F9D_A_V0101-1.7.5.0_appV01`；
  开机 `AudioInit ret=0 len=32000` → `volume=50 sw ret=0 codec ret=0` →
  `loop=0..33 play ret=0` 持续递增，`audio event=0/2` 交替。
- **AT 矩阵**：`AT+DEMOAT?` → `+DEMOAT: 2`；`AT+TONEVOL?` → 50；
  `=?` → `(0-100)`；`=30` → `+TONEVOL: 30` + `volume=30 sw ret=0 codec ret=0`；
  `=101` / `=abc` / `=1,2` → `ERROR` 且回读仍 30；恢复 50 后回读 50。
- **AT 关掉**（`HWDEMO_ATCMD_EN=n`）：`.map` 无 `demo_audio_es8375_at.o` /
  `demo_atcmd.o`，`.bin` 无 `AT ready` / `table=` / `TONEVOL`；`AT+TONEVOL?` 与
  `AT+DEMOAT?` 都回 `ERROR`，而 `loop=N play ret=0` 照常递增——**单音照播**。
- **未验收**：`record` 形态（mic 录放回环）；音质/音量变化是否真可闻，最终仍以
  喇叭实听为准，日志只证明调用链返回 0。
- 旧记录：2026-10-10 首次真机（当时模块名 `demo_1khz_tone`）`volume=100`；
  2026-10-21 默认音量由 100 下调为 50，开机改打 `volume=50 …`。

### 验证状态（2026-12-21，本轮 speaker 形态；V01 demo）

- **素材**：`convert_speaker_wav.py --check` → `OK bytes=960000`，SHA-256
  `b82c80fc…f776`。
- **宿测**：音量 8/8 + speaker core 4/4，共 12/12 PASS（`MODULE=audio_tone`）。
- **L0**：静态契约 L0 125 pass / 0 fail；新增 `l0_sound_speaker_asset`。
- **speaker 构建**：`all` 通过（`Build end : Time-used 714.684s`）；`.bin`
  1,023,424 B（FLASH 20.96%）、`_01.binpkg` 3,433,800 B、RAM 896 B（0.04%）；
  L2 7 pass / 1 skip，960,000 B PCM 在 `.bin` 中逐字节命中。
- **默认 tone 回归**：`all` 通过（`Build end : Time-used 529.670s`）；`.bin`
  63,216 B、`_01.binpkg` 2,473,592 B（与原实测相同）；L2 6 pass / 2 skip，
  `.map` 无 speaker 符号，原 tone 金样本计数不变。
- **非法模式**：`HWDEMO_AUDIO_MODE=bad` 构建 exit 2，被 `$(error)` 拒绝。
- **未验收（NOT RUN）**：真机 speaker 启动/30 s/循环、听感、SPL、THD、功耗、
  温升；`record` 真机仍按原声明未验收。本轮没有烧录。

## 10. 已知限制

- 固定 1 kHz 正弦音，无多音源切换、无 UI；要交互用 `demo_xiaozhi` / `demo_mp3`。
- `record` 形态是参考能力的移植，未做真机验收；采样缓冲只有 1280 B。
- `speaker` 形态是**编译期可选**的台架测试形态，默认 `tone` 不链接 30 s 素材；
  它不会自动设定测试音量，默认仍是 50，需要满音量时显式执行 `AT+TONEVOL=100`。
  声压级、功耗、温升、失真等指标没有随固件附带门限，必须由台架实测，不能由
  日志或 0 dBFS 素材名推断。
- `AT+TONEVOL` 只服务本 demo；`AT+MP3VOL` 属于 `demo_mp3`，
  `AT+BAT*` 属于 `demo_battery`，命令表统一在 `demo_atcmd`。
- 日志前缀仍叫 `[tone-1khz]`（三形态共用）：这是历史兼容名，
  宿主工具、spec、L2/L3 金样本与技能文档都依赖它，不要改名。

## 11. 从 demo_1khz_tone 迁移

| 旧 | 新 |
| --- | --- |
| `demo/src/demo_1khz_tone/` | `demo/src/demo_audio_es8375/` |
| `HWDEMO_AUDIO_ES8375_EN=y` | 不变 |
| `demo_audio_tone_atcmd_init()` | 已删除；改由 `user_main()` 的 `demo_atcmd_init()` 注册 |
| 想播别的音频 | 改 `.incbin` 一行 |
| 想跑录放回环 | `HWDEMO_AUDIO_MODE=record`（实验性） |
| `host-test MODULE=tone_1khz` | `MODULE=audio_es8375`（旧名仍可用，保留一版） |
| 日志过滤 `[tone-1khz]` | 不变（看 `mode=` 区分形态） |
