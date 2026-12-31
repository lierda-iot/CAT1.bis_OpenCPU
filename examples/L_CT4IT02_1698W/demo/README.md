# L_CT4IT02_1698W Demo 使用说明

更新时间：2026-12-24

本目录包含板级外设/功能 demo。demo 目录与开关的清单只维护在
[能力参考](../../../docs/product/capabilities.md)，这里只说明怎么选、怎么编。各 demo 的详细
操作和日志判据在对应源码目录的 `docs/`，宿主机单元测试说明在 `test/README.md`。

## 1. 标准构建命令

默认硬件版本是 **V02**（`NT26F8D0` / `F8D_A`）：

```powershell
# Windows
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo
```

```bash
# Linux
make all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo
```

V02 使用默认值，不需要再写硬件变量；**V01 必须显式配置** `MODEM=NT26F9D0 MODEMPKG=F9D_A` 和
`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`。demo 模式使用 `HWDEMO_*` 开关；各能力默认值以
[能力参考](../../../docs/product/capabilities.md) 和工程 `config` 为准，只开需要的板级能力即可。
切换开关后使用 `all` 完整重编，不能依赖增量 `build`。

## 2. 声音与界面 demo 的选择

- 板载音频示例：`HWDEMO_AUDIO_ES8375_EN=y`，用 `HWDEMO_AUDIO_MODE=tone|record|speaker`
  选择正弦音频、录音回放或扬声器测试；说明见
  [demo_audio_es8375.md](src/demo_audio_es8375/docs/demo_audio_es8375.md)。
- 音量计与取帧：`HWDEMO_AUDIO_METER_EN=y`，它独占面板和 ES8375，说明见
  [demo_audio_meter.md](src/demo_audio_es8375/docs/demo_audio_meter.md)。
- 小智和 MP3 现在是 **app 模式的应用能力**，不是 demo 模式开关：分别使用
  `APP_XIAOZHI_EN`、`APP_MP3_EN` 或台架形态 `APP_MP3_HEADLESS_EN`，说明见
  [小智](../app/src/app_xiaozhi/docs/xiaozhi.md) 和
  [MP3](../app/src/app_mp3/docs/demo_mp3.md)。它们不再从 `HWDEMO_AUDIO_ES8375_EN` 派生。
- 面板、触摸、音频、ES8375、外Flash等只能有一个主人；具体互斥关系和启动判据以各 demo 文档为准。

## 3. 单元测试

各 demo 目录下的 `test/` 提供纯逻辑宿主测试，触发与运行方式见各 `test/README.md`。
