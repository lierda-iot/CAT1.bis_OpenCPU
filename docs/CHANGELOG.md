# Changelog

All notable changes to this project will be documented in this file.

---

## Versioning Convention

Uses **extended semantic versioning** format: `MAJOR.MINOR.PATCH`

- **MAJOR**: Major updates with significant structural and API changes. Release cycle: yearly
  - Example: v1.0 → v2.0

- **MINOR**: Backward-compatible feature additions (new modules, drivers, demos). Release cycle: monthly
  - Example: v1.0 → v1.1

- **PATCH**: Bug fixes and performance optimizations. Released as needed (weekly or faster)
  - Extended format: v1.1 → v1.1.patch01 → v1.1.patch02

**Pre-release versions**: Use `-beta` suffix

- Example: `v1.2-beta`, `v1.3-beta`

---

## Change Types

Each version entry should include the following categories (as applicable):

| Type           | Description                    | Usage                                                          |
| -------------- | ------------------------------ | -------------------------------------------------------------- |
| **Added**      | New features                   | New module support, drivers, APIs, example code                |
| **Changed**    | Changes to existing features   | API optimization, performance improvements, config adjustments |
| **Deprecated** | Soon-to-be removed features    | APIs or features marked as deprecated but still functional     |
| **Removed**    | Removed features               | Completely removed APIs, drivers, or modules                   |
| **Fixed**      | Bug fixes                      | Functional defects, stability issues, memory leaks             |
| **Security**   | Security-related               | Vulnerability fixes, security library upgrades                 |

---

<!-- CHANGELOG_PLACEHOLDER -->
## [v1.8] - 2026-12-08

### Added

- Add multi-APP loading support: compile and flash APP0/APP1 into one image, with independent FLASH/RAM regions and the `Liot_MultiAppLoad` API; disabled by default, enable with `BUILD_COMP_MULTIAPP_EN`
- Add `NT26FxDx_OpenKit_TiRTC` example with the latest TangGe SDK for audio/video calls, including AI voice chat, AI call, WeChat/device audio-video calls, live view and remote talk, multi-party intercom, and touchscreen UI; supports lite and pro variants
- Add TCP demo (`demo_tcp`) for OpenKit
- Add I2C sensor sleep/wake demo (`demo_sleep_i2c`) and float/64-bit integer printf demo (`demo_float`)
- Add `Liot_AudioRecordStreamRaw` API to receive raw microphone PCM before 3A processing
- Add `alpn_protocols` to the MQTT SSL configuration and enable mbedTLS ALPN support

### Changed

- Optimize the OpenKit key demo by processing key events through a message queue
- Optimize the default demo configuration of OpenKit
- Update the FlashToolCLI flashing tool
- Optimize the RTC
- Optimize audio 3A
- Optimize MQTT reconnect event handling
- Optimize GNSS
- Optimize HTTP cache

### Fixed

- Fix roaming SIM always failing during network registration
- Fix no return during FOTA exceptions
- Fix the log check command
- Fix the ZI data region clearing length in `setZiDataToZero`

## [v1.7] - 2026-09-22

Special note: 718_M series chip modules must be upgraded to this version, otherwise subsequent new batches of modules will fail to boot properly. Related tools have been upgraded accordingly; please use the latest version of the tools.

Tools: Cellular firmware flash tool has been upgraded to V1.0.2.

### Added

- Add hardware timer liot_timer interface
- Add VSIM feature support
- Add liot_telldir, liot_seekdir, and liot_rewinddir interfaces to the filesystem
- Add TTS with directly available 8k/16k Chinese-English libraries
- Add base packages F6D_D/F9D_D with 3A algorithm support
- Add F7D_A, supporting NT26F7D0 base package with VoLTE
- Add liot_jpeg interface and example demo
- Optimize router project network speed and stability; add IPv6 and CLAT support
- Add UART upgrade example to the fota demo
- Add support for embedding the filesystem during flashing
- Add support new models NT26F7D0, NT26F8D0, NT26F8D0-0K, and NT26F8D0-0TK

### Changed

- Optimize liot_audio interface and add spicodec feature
- MQTT connection supports configuring send/receive buffer size, send/receive timeout, and reconnect count
- Rename the L_CT4IT00_YP00W_01_V04 example to NT26FxDx_OpenKit and add demo_watch

### Fixed

- Fix third-party library lvgl compilation issue
- Fix crash in third-party MQTT exception handling
- Fix SIM2 detection exception on F6D series
- Fix various compilation issues and comments

## [v1.6] - 2026-07-20

### Added

- Add models NT26K2E0, NT26F6C0, and NT26F6D1
- Add router example demo with WebUI support (L-CS4IF01-1757W)
- Add CH390 SPI Ethernet driver
- Add VSIM feature and VSIM + SPI ETH support in base package (L-CS4BF01-YW-0950)
- Add Zhongyi AI demo for L_CT4IT00_YP00W_01_V04
- Add camera support for L_CT4IT00_YP00W_01_V04
- Add LVGL dual-eye VPU acceleration demo
- Add hardware timer demo
- Add flashing/burn feature to xiaodacall (xdcall)
- Add reset key feature
- Add dedicated IO configuration for openkit

### Changed

- Update F9D0 base package and compilation toolchain
- Optimize router project-to-hardware model matching and network registration light effect
- Optimize F6D_LGU base package
- Optimize CT4IT00YP00W_03 demo: call interrupt handling, single positioning at boot, light status behavior
- Optimize CH390 driver
- Optimize GX8006 VAD timing
- Optimize xiaodacall audio playback stuttering
- Increase 718hm memory space: FLASH and filesystem expanded to 2.7MB
- Update guide documentation (L-CS4IF01-1757W)

### Fixed

- Fix AI light state detection timeout exception

## [v1.5.patch03] - 2026-06-26

### Added

- Add models NT26F9D0 and F9D_A
- Add ft6336 support for touch panel driver
- add apnv_recv_part api
- support float add double

### Changed

- Optimize sound sample code
- Optimize demo for L_CT4IT00_YP00W_01_V04
- Optimize sound sample code
- Enable WebSocket compilation for CT4IT00YP00W_03
- Optimize app Makefile for more general use

### Fixed

- Fix tts Makefile parameter passing

## [v1.5] - 2026-06-17

### Added

- add xiaodacall with CT4IT00YP00W_03
- Add exflash, exflashfs, and lvgl interfaces
- add apnv_recv_part api
- support float add double

### Changed

- repet sound api as audio api
- open source websocketlvgl/opus/amr/mp3

### Fixed

- update gx8006 driver

## [v1.4] - 2026-06-05

### Added

- Add SDK_VERSION management to independently track SDK and APP versions
- Add PhonePe API and demo
- Add audio volume control API, MP3 streaming playback API, WAV playback API
- Add AXS5106 and CST816D touch panel drivers
- Add ST77916 QSPI display driver
- Add external flash interface
- Add external flash filesystem interface
- Add external flash direct access demo
- Add GX8006 driver interface
- Add battery management driver, WS2812B driver framework

### Changed

- Optimize liot_i2c.h declarations
- Optimize liot_lcd interface
- Optimize README
- Docs directory maintained in separate documentation repository

### Fixed

- Fix filesystem end address calculation

---

## [v1.3] - 2026-05-25

### Added

- Add build support for NT26F6D0_GL module
- Add commit convention documentation

### Changed

- Optimize MODEM model matching logic, replace findstring with filter

### Fixed

- Remove debug log in key interrupt handler (L-CS4BF01-YW-0950)
- Fix missing NT26FCNB60WNA IO pin configuration for F6B_A model

---

## [v1.2] - 2026-05-14

### Added

- Add LVGL support and example code

### Changed

- Update documentation and README
- Optimize GPIO `Liot_WakeupIntInit` interface parameters

---

## [v1.1] - 2026-05-11

### Added

- **Initial release**: Lierda LTE-EC71X OpenCPU SDK v1.1
- **Supported modules**: F6B_A, F6D_A, F7B_A, K2B_A, K2F_A series
- **Peripheral drivers**: UART, GPIO, I2C, SPI, ADC, PWM, Timer, USB, Camera, LCD
- **Middleware**: FOTA OTA upgrade, filesystem management, TTS, AT command framework, network stack (Socket, HTTP, FTP, MQTT)
- **Third-party libraries**: cJSON, FreeRTOS, mbedTLS, lwIP, libwebsockets
- **Examples**: `examples/app` (empty template), `examples/demo` (API usage demos)
- **Documentation**: Getting Started Guide, Data Dial Guide, Device Management Guide, Low Power Mode Guide, Full OTA Upgrade Guide, Firmware Flash Tool Guide

### Changed

- **Toolchain**: ARM GCC 10-2020-q4-major

---
