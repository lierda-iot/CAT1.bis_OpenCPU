# demo_audio_es8375 核心逻辑单元测试

## 作用

`demo_audio_es8375`（ES8375 音频 demo，默认 `tone` 形态，也支持 `record` 与
`speaker`）的纯逻辑分为两块：音量管理（0–100 范围校验、set/get 语义、拒绝
非法值时保持原值，位于 [`demo_audio_tone_core.h`](../demo_audio_tone_core.h)）
与 30 s 扬声器测试素材契约（格式常量、精确长度校验、回绕安全的耗时计算，位于
[`demo_audio_speaker_core.h`](../demo_audio_speaker_core.h)）。生产
`demo_audio_es8375.c` 调用这两份 header-only seam，音频设备调用仍在生产侧保留。
测试在主机端直接验证，不需要 RTOS、I2S 或音频硬件。

## 如何触发

单独运行：

```sh
make -C examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/test test
```

通过总入口运行（模块名 `audio_tone`）：

```sh
make -C examples/L_CT4IT02_1698W/tests host-test MODULE=audio_tone
```

冒烟门（模块内单用例快捷校验）：

```sh
make -C examples/L_CT4IT02_1698W/tests host-test-smoke MODULE=audio_tone
```

> 注：Unity 当前 `-n` 参数可解析但不跳过执行；只看单个用例请配合
> `grep '<用例名>.*PASS'` 使用。

查看用例清单 / 清理产物：

```sh
make -C examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/test list-tests
make -C examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/test clean
```

## 音量用例与断言（8 条）

### test_volume_boundaries_and_set_get_roundtrip

音量边界 0 与 100 均可设置，且 set 后 get 返回同一值（生产默认初始值见
`DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT`，当前 50，见 test_volume_default_contract）。

### test_volume_out_of_range_and_updates

`-1`、`101`、`1000` 均返回 -1，且拒绝后上一有效值（100）保持不变；连续 set
30 → 55 → 0 均成功，get 依次返回最新值，验证覆盖语义。

### test_volume_null_state_rejected

`NULL` 状态指针下 set/get 均返回 -1 且不崩溃（core 新增的保护路径；
本条为此路径补上独立用例，原 README 曾把它记在上一用例内）。

### test_volume_int_extremes_rejected

`INT_MIN` / `INT_MAX` 均被范围校验拒绝（返回 -1，不回绕），且拒绝后
上一有效值保持不变。

### test_volume_full_range_sweep

遍历 `0..DEMO_AUDIO_TONE_USER_VOLUME_MAX`（即对外广告的 0–100）全部取值：
每个值 set 成功且 get 原样读回；`MAX+1..MAX+5` 全部拒绝；结束后值保持
在 MAX。与 AT `TEST` 分支广告的范围 `+TONEVOL: (0-100)` 对应
（闭环文档 §6.3）。

### test_volume_rejected_set_preserves_previous

先 set 42，再连续拒绝 -1 / 101 / 1000 / INT_MIN / INT_MAX，值保持 42
不变——把"拒绝不影响原值"从上一用例中独立出来单独门禁。

### test_volume_max_constant_contract

`DEMO_AUDIO_TONE_USER_VOLUME_MAX == 100`，set(MAX) 成功、set(MAX+1) 拒绝：
该常量是 core 与 AT 广告范围共用的唯一真源，L0 契约用例
`l0_atcmd_range_bound_matches_core` 在源码层交叉校验字面量。

### test_volume_default_contract

`DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT == 50`，落在 `0..MAX` 内且严格小于 MAX：
1 kHz 音默认要"轻"，所以开机值不取满量程。真机实测（2026-10-21）
开机日志为 `[tone-1khz] volume=50 sw ret=0 codec ret=0`，
L3 用例 `hil_tonevol_matrix` 的 "read default volume" 步骤断言同一条事实。

## 扬声器素材用例与断言（4 条）

### test_speaker_pcm_contract_constants

锁定源 WAV 的 44.1 kHz / 24-bit / 双声道 / 1,323,000 帧与输出 PCM 的
16 kHz / 16-bit / 单声道 / 30 s / 480,000 帧 / 960,000 B；帧数与 PCM 字节数
必须相等，且换算回时长恰好是 30,000 ms。

### test_speaker_source_has_exact_output_frame_count

用整数等式锁定 44.1 kHz 源帧数到 16 kHz 输出帧数的有理数换算无舍入误差，
避免转换脚本与生产常量各自漂移。

### test_speaker_pcm_len_accepts_exact_size_only

生产开机校验只接受 960,000 B；0、负数、相差 1/2 B、`INT_MAX` 与 `INT_MIN`
全部拒绝。转换脚本生成结果若截断或多出字节，会在这里被锁定。

### test_speaker_elapsed_ms_is_wrap_safe

普通时长与 32 位 tick 回绕均返回正确毫秒数，对应 `speaker cycle=... elapsed_ms=...`
日志的耗时计算；不改变默认 `tone` 路径。

## 素材转换自检

```sh
python examples/L_CT4IT02_1698W/demo/src/demo_audio_es8375/tools/convert_speaker_wav.py --check
```

脚本重新从源 WAV 计算 960,000 B PCM，并与已入库 PCM 逐字节比较；输出
`OK bytes=960000 sha256=...` 才算通过。它只使用 Python 标准库。
