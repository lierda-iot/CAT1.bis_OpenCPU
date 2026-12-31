# demo_watch（watch_ai_app）功能实现分析

> 分析对象：`examples/NT26FxDx_OpenKit/demo/src/demo_watch/`（含本文共 113 个文件；`.c`/`.h` 108 个、18,950 行，另有 2 个素材文件不计入）
> 分析日期：2026-11-30
> 证据等级：**静态源码阅读**（全部结论附 `文件:行号`）。**未编译、未烧录、未上板**，凡涉及实机行为的内容在 §12 单列，均标记为未验证。
> 路径约定：本文中的路径若无法相对本文件解析，均相对 `demo_watch/` 根目录；工程级路径以仓库根为基准。

---

## 0. 结论速览

`demo_watch` 不是"手表产品"，而是一套**分层 AI 设备框架 + 一块 240×320 屏的本地多媒体演示固件**。名字里的 "AI" 与 "watch" 目前都没有落到可用的 AI 链路上：真正的 AI 语音对话（WebSocket + Opus + 云端）在源码里存在，但被编译开关整体关掉；真正跑在板子上的是**相机预览、二维码扫码、MP3/WAV/TTS 播放、WAV 录音、GIF 播放、绘图动画**六件事。

| 能力 | 状态 | 一句话结论 |
| --- | --- | --- |
| 显示 + 触摸 UI（240×320 ST7789 + FT6336） | ✅ 已实现 | LVGL 8.3.9，状态栏 + 3×3 首页 + 6 个内容页，单缓冲全帧刷屏 |
| 相机预览（GC032A，640×480 YUYV） | ✅ 已实现 | 独立 350 KB 栈采集任务 + 软件裁剪/缩放/色彩转换到 240×240 |
| 扫码（二维码/条码） | ✅ 已实现 | 640×480 GRAY8 逐帧送 `liot_decode` 的 QY 解码器 |
| 音频播放（MP3 / WAV / TTS） | ✅ 已实现 | MP3 走 libmad 流式，WAV 直推 PCM，TTS 用 flash 词库合成中文 |
| 录音（WAV 16k/16bit/mono） | ✅ 已实现 | 落外部 SPI Flash 文件系统，`/rec_0001.wav` 递增命名 |
| GIF 播放 | ✅ 已实现 | 240×240 内置素材，`GifD` 解码 + `lv_timer` 逐帧无限循环 |
| 绘图动画 | ✅ 已实现 | 9 种图形 × 8 色轮播，**非**手指涂鸦 |
| 开机 logo | ✅ 已实现 | 100×60 RGB565 居中白底显示 800 ms |
| 外部 Flash 文件系统（2 MB） | ✅ 已实现 | `liot_flash_init_ext` + `liot_finit_ext`（block 4096），播放器/录音机共用 |
| AI 语音对话（`CHAT` action，首页无按钮） | ⛔ 未接入 | `WATCH_AI_ENABLE_PROTOCOL=0`、`WATCH_AI_WS_ENDPOINT=""`，触发即 "Chat unavailable" |
| 网络（WiFi/蜂窝）/ OTA / 存储 KV / 工具调用 | ⛔ 未接入 | 源文件在，但**不在 Makefile 里**，不参与链接 |
| Tools / OTA / About 三个首页入口（另有 Media action） | 🚫 显式占位 | 触发只弹 1.8 s "X unavailable" 通知（`watch_display.c:19-31`） |
| 电量 / 时间 / 信号图标 | 🚫 未实现 | 状态栏三段是固定标题 + 状态词 + 情绪缩写 |
| 菜单（首页 3×3） | ✅ 点击可用 | 静态九宫格，9 项 6 可用；**不支持左右滑选择/翻页**，只能点 |
| 手势 | 🟡 仅一种 | 横滑 ≥50 px = 返回（左右等价）；无返回按钮、无按键、无长按 |

---

## 1. 工程定位与构建入口

### 1.1 它是什么

`README.md:1-12` 自述为"EC718/LIOT RTOS 上的公司通用 AI 设备框架实验目录"，采用分层结构，协议后端接公司自研 `app_ai_ws`。代码里 `WATCH_AI_PRODUCT_NAME = "ec718-watch-ai"`（`apps/watch_ai_app/app_config.h:12`）。

### 1.2 构建入口

它不是一个独立工程，而是 `NT26FxDx_OpenKit` 工程里用 `DEMO_NAME` 选择的一个 demo 分支：

| 项 | 值 | 出处 |
| --- | --- | --- |
| 选择开关 | `DEMO_NAME=demo_watch` | `examples/NT26FxDx_OpenKit/Makefile:73-75` |
| 前置条件 | `BUILD_MODE=demo` | 同上 `:12` |
| 默认 demo | `demo_zhongyi_ai`（不是 demo_watch） | `examples/NT26FxDx_OpenKit/config:17` |
| 挂载方式 | `include .../demo_watch/Makefile` | `Makefile:75` |
| 未知名字报错 | 明确列出 4 个合法值 | `Makefile:78` |

构建命令（V01 板为例，V02 换 `NT26F8D0`/`F8D_A`）：

```powershell
.\build.bat all PROJECT=NT26FxDx_OpenKit MODEM=NT26F9D0 MODEMPKG=F9D_A BUILD_MODE=demo DEMO_NAME=demo_watch
```

> `config:12` 也把 `demo_watch` 写进了注释里的可选清单，属于文档与实现的同步项。

### 1.3 构建范围：11 个 `.c` 没进固件（最关键的一条事实）

`demo_watch/Makefile:21-64` 的 `DEMO_WATCH_CFILES` 只列了 45 个 `.c`。目录里实际有 56 个 `.c`，**下列 11 个不参与编译**（已用脚本对 Makefile 清单与磁盘文件做差集）：

| 未编译文件 | 被谁引用 | 后果 |
| --- | --- | --- |
| `framework/platform/audio/app_audio_port_liot.c` | `watch_audio.c`（`WATCH_AI_ENABLE_MEDIA=0` 包住） | 音频"端口层"整层不存在 |
| `framework/platform/net/app_ai_ws_transport_lws.c` | `watch_protocol.c`（`WATCH_AI_ENABLE_LWS_TRANSPORT=0` 包住） | 无 WebSocket 传输 |
| `framework/protocols/app_protocol.c` | `watch_protocol.c` | 通用协议 ops 未链接 |
| `framework/protocols/app_ai_ws/app_ai_ws_protocol.c` | `watch_protocol.c` | app_ai_ws 协议编解码未链接 |
| `framework/services/media/app_media_service.c` | `watch_audio.c` / `watch_protocol.c` | 录音→上传音频链路不存在 |
| `framework/services/network/app_network_service.c` | `watch_network.c` | 无网络初始化 |
| `framework/services/ota/app_ota_service.c` | 无人调用 | OTA 未接入 |
| `framework/services/storage/app_storage.c` | 无人调用 | KV 存储未接入 |
| `framework/services/tool/app_tool_registry.c` | `app_main.c`（`WATCH_AI_ENABLE_TOOL=0` 包住） | 工具注册表未链接 |
| `framework/ui/ui_headless.c` | `watch_display.c`（仅 `WATCH_AI_ENABLE_DISPLAY=0` 时） | 无头 UI 未链接 |
| `framework/platform/osal/osal_stub.c` | 无 | 宿主测试桩，本不该编入 |

**结论**：判断"实现了什么"，不能只看源码存在，必须以上表为准。README 里"App 框架四件套（network/storage/ota/tool）已包含骨架"的描述，在固件层面是**不成立**的。

### 1.4 Makefile 关键开关

`demo_watch/Makefile` 除了列文件，还改写了不少平台开关：

| 开关 | 值 | 作用 | 行 |
| --- | --- | --- | --- |
| `APP_DISPLAY_LVGL_ENABLE_LIOT_LCD` | 1 | 真实 LCD 后端（关掉则整层退化为 noop） | :67 |
| `APP_CAMERA_LIOT_ENABLE_GC032A` | 1 | GC032A 传感器 | :68 |
| `APP_DISPLAY_LVGL_ENABLE_GIF` / `WATCH_AI_ENABLE_GIF` | 1 / 1 | GIF 页 + 播放器 + 素材 | :70-74 |
| `BUILD_THPART_LVGL_ENABLE` / `EXDEMO_LVGL_USE_SOURCE_LIB` | y / y | LVGL 从源码编译 | :82,84 |
| `LV_CONF_PATH` | `.../display/lvgl/lv_conf.h` | 专用 LVGL 配置 | :87 |
| `BUILD_THPART_CJSON/LWIP/MBEDTLS/WEBSOCKET/OPUS` | 全部 n | **主动关闭** cJSON、lwIP、mbedTLS、websocket、Opus | :77-81 |
| `BUILD_DRIVER_LCD_EN` / `CAMERA_EN` / `TP_EN` | y | LCD / Camera / Touch 驱动 | :89-92 |
| `BUILD_DRIVER_GX8006_EN` / `WS2812B_EN` | n | 语音模组与灯带关闭 | :93-94 |
| `BUILD_COMP_TTS_EN` / `TTS_RESOURCE_TYPE` | y / `8k_zh` | 中文 TTS 合成 | :95-96 |
| `CODE_REGION_ADJUST` | `0x9B000` | 代码区上移（给素材腾空间） | :97 |
| `BUILD_PRESET_FILE_EXTFLASHLFS_EN` / `EXT_LFS_BIN` | y / `ext_lfs.bin` | 外部 Flash 预置文件系统镜像 | :98-99 |

注意它覆盖了工程 `config` 里的 `BUILD_THPART_WEBSOCKET_ENABLE=y` / `OPUS=y`（`config:20-21`），因为 `include` 顺序在 `config` 之后（工程 `Makefile:6` 先 include config，`:75` 再 include demo Makefile）。这是"关掉 AI 链路"的机械原因。

### 1.5 app 层开关（`apps/watch_ai_app/app_config.h`）

| 宏 | 值 | 说明 |
| --- | --- | --- |
| `WATCH_AI_ENABLE_DISPLAY` | 1 | 显示与 UI |
| `WATCH_AI_ENABLE_CAMERA` | 1 | 相机 |
| `WATCH_AI_ENABLE_SCAN` | 1 | 扫码 |
| `WATCH_AI_ENABLE_TTS` | 1 | **未被任何 `.c` 引用**（死开关） |
| `WATCH_AI_ENABLE_GIF` | Makefile 覆盖为 1 | 头文件默认 0 |
| `WATCH_AI_ENABLE_MEDIA` | 0 | 麦克风/媒体链路 |
| `WATCH_AI_ENABLE_NETWORK` | 0 | 网络 |
| `WATCH_AI_ENABLE_PROTOCOL` | 0 | AI 协议 |
| `WATCH_AI_ENABLE_TOOL` | 0 | 工具注册表 |
| `WATCH_AI_ENABLE_LWS_TRANSPORT` | 0 | WebSocket 传输 |
| `WATCH_AI_ENABLE_LIOT_AUDIO_PORT` | 0 | 音频端口 |
| `WATCH_AI_ENABLE_LIOT_CAMERA_PORT` | 1 | 相机端口 |
| `WATCH_AI_ENABLE_LIOT_SCAN_PORT` | 1 | 扫码端口 |
| `WATCH_AI_ENABLE_LVGL_DISPLAY_PORT` | 1 | LVGL 显示端口 |
| `WATCH_AI_WS_ENDPOINT` / `_TOKEN` | `""` / `""` | **空字符串**，即使打开协议也会在 `watch_protocol_init()` 直接返回 `APP_ERR_NOT_SUPPORTED`（`watch_protocol.c:89-92`） |

---

## 2. 代码规模与目录职责

统计口径：`Get-ChildItem -Include *.c,*.h` + 逐文件 `Get-Content().Count`（精确行数，非 COM 统计），排除 `assets/watch_gif_demo.c`、`assets/watch_boot_logo.h` 两个纯像素数组素材（单独列在表后）。2026-11-30 实测。

| 目录 | 文件 | 行数 | 职责 |
| --- | --- | ---: | --- |
| `apps/watch_ai_app/` | 4 | 262 | 装配入口：`user_main` / `app_main` / 配置 |
| `apps/watch_ai_app/modules/` | 32 | 4,144 | **16 个业务模块**（action/audio/camera/camera_profile/camera_session/display/drawing/feature/gif/network/page/player/protocol/recorder/scan/session） |
| `framework/core/` | 8 | 698 | 错误码、公共类型、事件队列、状态机、事件循环 |
| `framework/services/` | 20 | 2,437 | 10 个服务：display/camera/player/recorder/scan/media/network/ota/storage/tool |
| `framework/protocols/` | 4 | 777 | 协议抽象 + app_ai_ws 骨架（**未编译**） |
| `framework/ui/` | 4 | 229 | `ui_ai_basic`（状态→屏幕/情绪映射）、`ui_headless`（未编译） |
| `framework/platform/display/` | 16 | 5,293（含 `lv_conf.h` 770） | LVGL 端口、6 个页面、开机 logo |
| `framework/platform/camera/` | 2 | 627 | GC032A 端口 |
| `framework/platform/audio/` | 3 | 897 | GX8006 音频端口（**未编译**） |
| `framework/platform/player/` | 2 | 1,015 | MP3/WAV/TTS 端口 |
| `framework/platform/recorder/` | 2 | 808 | WAV 录音端口 |
| `framework/platform/scan/` | 2 | 285 | QY 解码端口 |
| `framework/platform/net/` | 2 | 715 | lws WebSocket 传输（**未编译**） |
| `framework/platform/board/` | 4 | 202 | 板级初始化（外部 Flash） |
| `framework/platform/osal/` | 3 | 561 | LIOT RTOS 封装（含未编译的 `osal_stub.c`） |
| **合计** | **108** | **18,950** | 其中 `.c` 55 个 / 15,842 行，`.h` 53 个 / 3,108 行 |

素材文件（不计入上表）：`assets/watch_gif_demo.c` 16,192 行 / 1,197,116 B；`assets/watch_boot_logo.h` 763 行 / 61,134 B。

体量最大的三个可执行文件：`app_display_port_lvgl.c`（1,564 行，**超仓库 1,500 行约定**）、`app_player_port_liot.c`（989 行）、`app_recorder_port_liot.c`（783 行）。GIF 素材是整个 demo 最大的静态资产（在 rodata/Flash，不占 RAM）。

---

## 3. 分层架构

### 3.1 四层 + 一条反向控制流

```
┌─ apps/watch_ai_app ──────────────────────────────────────────┐
│ user_main → watch_ai_app_init() → 装配顺序：                  │
│   core(事件+状态) → board → display(+UI) → network(关) →      │
│   audio(关) → player → recorder → camera → scan → gif →       │
│   drawing → protocol(关) → post BOOT_DONE                     │
│ 事件回调 watch_ai_app_handle_event（boot_tts / action / scan） │
└───────────────────────────┬──────────────────────────────────┘
                            │ 只调用 service 层，不碰硬件头文件
┌─ framework/services ──────▼──────────────────────────────────┐
│ display / camera / player / recorder / scan / media /         │
│ network / ota / storage / tool                                │
│ 统一模式：持有 driver 或 port 的 ops 指针 + 参数校验 + 转发     │
└───────────────────────────┬──────────────────────────────────┘
                            │
┌─ framework/platform ──────▼──────────────────────────────────┐
│ display_lvgl(1564) / camera_liot / player_liot /             │
│ recorder_liot / scan_liot / audio_liot(未编) / lws(未编) /    │
│ board_lierda_watch / osal_liot                                │
│ 直接 include liot_*.h，是唯一接触硬件的一层                    │
└───────────────────────────────────────────────────────────────┘
                            │ 反向：UI 事件
   页面按钮/返回手势 → app_display_emit_action()
   → watch_action_display_cb() → APP_EV_DISPLAY_ACTION
   → watch_action_handle() → watch_feature_start()/watch_page_*
   → app_display_show_screen() → 命令队列 → LVGL 线程切页
```

### 3.2 三种"注册"机制（框架的核心抽象）

| 类型 | 被注册的对象 | 注册函数 | 实现者 |
| --- | --- | --- | --- |
| 显示驱动 | `app_display_driver_t`（12 个回调） | `app_display_register_driver()` | `s_display_lvgl_driver`（`app_display_port_lvgl.c:67-80`） |
| 端口（port） | `ops` 函数表 + `caps` | `app_camera/player/recorder/scan/media_register_port()` | `*_port_liot.c` |
| 协议 | `app_protocol_ops_t` | `app_protocol_bind()` | `app_ai_ws`（未编） |

服务层统一用 `require_ready(&ops)` 三元判断：`!initialized → APP_ERR_NOT_READY`、`ops==NULL → APP_ERR_NOT_SUPPORTED`、否则转发。这套写法的好处是"端口没接上时行为可预测"，代价是**错误码语义被稀释**（见 §11.4）。

### 3.3 启动时序（`app_main.c:57-152`）

1. `app_core_init()`：建 16 深事件队列（`app_event.c:7`）+ 状态机置 `BOOTING`。
2. `app_core_set_event_cb(watch_ai_app_handle_event)`。
3. `app_board_lierda_watch_register()` → `app_board_init()`：**上电共享 3V3、初始化外部 Flash 与文件系统**。
4. `watch_display_init()`：取 LVGL 默认配置 → `setup` → `register` → `app_display_init` → 注册 action 回调。**显示失败即整体失败并返回**（`app_main.c:98-107`）。
5. `watch_display_init_ui()`：`ui_ai_basic_init()` + 把 UI 挂到状态机监听器。
6. 其余模块（network/audio/player/recorder/camera/scan/gif/drawing/protocol）**失败只记日志不中断**（`app_main.c:109-144`）——这是刻意的"降级启动"设计。
7. `app_core_post_boot_done()` → 事件循环。

`user_main()`（`user_main.c:7-29`）初始化失败时进入 `while(1) delay(1000)` 死等，而不是重启，现场表现为"日志停在 watch_ai_app_init failed"。

---

## 4. 功能矩阵（逐项状态）

状态定义：✅ 进构建且有实现 / 🟡 进构建但功能受限 / ⛔ 源码在但不进构建或开关为 0 / 🚫 显式占位或未实现。

| # | 功能 | 状态 | 代码入口 | 输出/证据面 |
| --- | --- | --- | --- | --- |
| 1 | 开机 logo | ✅ | `app_boot_logo_liot.c:27` | 屏：白底 + 100×60 图，800 ms |
| 2 | 状态机 / 事件循环 | ✅ | `framework/core/app_core.c:69`、`app_state.c:152` | 13 状态 / 23 事件 |
| 3 | 页面栈（8 层） | ✅ | `watch_page.c:134-240` | 8 个页面枚举 |
| 4 | 会话互斥（单实例） | ✅ | `watch_session.c:40-92` | 6 种会话 |
| 5 | 首页 3×3 九宫格 | ✅ | `app_display_port_lvgl_home.c:20-30` | 9 个按钮 |
| 6 | 状态栏（标题/状态/情绪） | ✅ | `app_display_port_lvgl_ui.c:172-210` | 三段文本 |
| 7 | 相机预览 | ✅ | `watch_camera.c:234`、`watch_camera_session.c:188` | 240×240 实时画面 |
| 8 | 扫码解码 | ✅ | `watch_scan.c:120,171`、`app_scan_port_liot.c:156` | 文本结果 → chat/notify |
| 9 | MP3 播放 | ✅ | `app_player_port_liot.c:399-481` | 列表 + Now Playing |
| 10 | WAV 播放 | ✅ | `app_player_port_liot.c:498-598` | 同上 |
| 11 | TTS 播报 | ✅ | `app_player_port_liot.c:646-739` | 开机自动播一句中文 |
| 12 | WAV 录音 | ✅ | `watch_recorder.c:508`、`app_recorder_port_liot.c:383` | 电平条 + 时长/字节 |
| 13 | GIF 播放 | ✅ | `app_display_port_lvgl_gif_player.c` | 240×240 无限循环 |
| 14 | 绘图动画 | ✅ | `app_display_port_lvgl_drawing.c` | 9 图形 × 8 色 |
| 15 | 外部 Flash 文件系统 | ✅ | `board_lierda_watch.c:32-115` | 2 MB，播放/录音共用 |
| 16 | 触摸 + 右滑返回 | ✅ | `app_display_port_lvgl.c:576-582` | ≥50 px 水平滑 |
| 17 | 亮度省电（背光 0） | ✅ | `app_display_port_lvgl.c:885-893` | 无调用者（预留） |
| 18 | AI 语音对话 | ⛔ | `watch_protocol.c` | 端点为空 + 开关 0 |
| 19 | 麦克风采集 / Opus 编解码 | ⛔ | `app_audio_port_liot.c`（未编） | 无 |
| 20 | WebSocket / 网络 | ⛔ | `app_ai_ws_transport_lws.c`（未编） | 无 |
| 21 | OTA | ⛔🚫 | `app_ota_service.c`（未编）+ 首页按钮占位 | "OTA unavailable" |
| 22 | KV 存储 | ⛔ | `app_storage.c`（未编） | 无 |
| 23 | 工具调用（MCP 类） | ⛔🚫 | `app_tool_registry.c`（未编）+ 按钮占位 | "Tools unavailable" |
| 24 | 媒体页 | 🚫 | `watch_action.c:105-107` | "Media unavailable" |
| 25 | 关于页 | 🚫 | `watch_action.c:120-122` | "About unavailable" |
| 26 | 电量 / 时间 / 信号 | 🚫 | 全目录 grep 无命中 | 状态栏无此类元素 |
| 27 | 中文显示 | 🚫 | `lv_conf.h:390` `LV_FONT_SIMSUN_16_CJK 0` | 中文会渲染成占位符 |
| 28 | 手势：横滑返回（左右等价） | ✅ | `app_display_port_lvgl.c:576-582` | 阈值 50 px，`dx > dy` |
| 29 | 手势：左右滑选择 / 菜单翻页 | 🚫 | `home.c:148,176`（容器不可滚动、无分页无选中态） | 菜单只能点击 |
| 30 | 可见返回键 / 按键导航 | 🚫 | 全目录无 Back 按钮；无按键、无 `lv_group` | 返回只能靠横滑 |

---

## 5. 逐项功能详析

### 5.1 启动与开机画面

`app_display_port_lvgl.c:1046` 的 `display_lvgl` 任务是唯一运行 LVGL 的线程，任务内顺序：建 1 ms tick 定时器 → `lv_init()` → 上电（AON + 3.3 V 全域 + NORMAL 睡眠模式）→ LCD 初始化 → `app_boot_logo_show()` → 分配缓冲 → 注册显示驱动 → 初始化触摸 → 建 UI。

开机 logo 是**裸写屏**，发生在 LVGL 接管之前（`app_display_port_lvgl.c:353`）：

```c
(void)liot_lcd_clear_screen(lcd, WHITE);
x = (screen_width  - WATCH_BOOT_LOGO_WIDTH)  / 2U;   /* 100×60 */
y = (screen_height - WATCH_BOOT_LOGO_HEIGHT) / 2U;
lcd_ret = liot_lcd_write(lcd, x, y, x+W-1, y+H-1, (uint8_t *)g_watch_boot_logo_rgb565);
...
app_os_task_delay_ms(APP_BOOT_LOGO_HOLD_MS);   /* 800 ms，:10 */
```

素材 `assets/watch_boot_logo.h` 是 100×60 的 RGB565 常量数组（12,000 B）。宽高会按面板 `direction` 决定是否交换（`:12-25`）。

紧接着 `BOOT_DONE` 事件会触发**开机语音**：`watch_player_start_boot_tts()`（`watch_player.c:415`）在独立任务里合成 `"利尔达公司欢迎您"`（`watch_player.c:24`）。这是本 demo 唯一的"开机自动动作"。

### 5.2 事件循环与状态机

- 事件队列：深度 16、元素 `sizeof(app_event_t)`，`APP_OS_NO_WAIT` 投递（`app_event.c:7,19,41`）。队列满即丢事件并打日志——对 UI 动作是**静默丢失**风险。
- 主循环：`watch_ai_app_run_once(APP_OS_WAIT_FOREVER)` → `app_event_wait` → `app_state_handle_event` → 用户回调（`app_core.c:69-94`）。
- 状态机 13 态（`app_types.h:46-61`），转移表在 `app_state.c:57-103`，事件映射在 `:152-235`。要点：
  - `BOOT_DONE → IDLE`；
  - **只有相机和扫码会改变 app 状态**（`CAMERA_START/STOP`、`SCAN_START/STOP`）；播放器、录音机、GIF、绘图**不进入状态机**，只靠页面栈与会话锁表达；
  - `ERROR`、`SHUTDOWN` 可从任意状态进入；
  - 监听器上限 6 个（`app_state.c:8`），UI 占 1 个。

### 5.3 页面栈与会话锁

`watch_page.c` 是**纯软件栈**（深度 8，`watch_page.c:11`），与屏幕解耦：

| 页面 | 映射到的 `app_display_screen_t` |
| --- | --- |
| `HOME` | `HOME` |
| `CAMERA_PREVIEW` / `SCAN_PREVIEW` | 都映射到 `CAMERA` |
| `PLAYER_LIST` / `PLAYER_NOW_PLAYING` | 各自 |
| `RECORDER` / `GIF` / `DRAWING` | 各自 |

`watch_page_go_back()` 对"功能根页"直接返回 `APP_ERR_NOT_SUPPORTED`（`:231-235`），由上层继续交给会话锁 `watch_session_go_back()`；会话锁再交给各模块的 `*_stop()`。三层返回机制（页面 → 会话 → 模块）是返回键的核心逻辑，也是最容易出"返回没反应"的地方：

- 会话是**单实例互斥**的（`watch_session.c:50-55`）：相机运行时点扫码会被拒为 `APP_ERR_BUSY`，但 UI 仍会切到扫码页 → 实际表现是页面动了、功能没起。

### 5.4 显示端口：240×320 / ST7789 / FT6336 / LVGL 8.3.9

| 项 | 值 | 出处 |
| --- | --- | --- |
| 分辨率 | **240×320**（不是 240×280，也不是 360×360） | `app_display_port_lvgl_internal.h:22-23` |
| 面板 | ST7789（`LIOT_ADD_DISPLAY(liot_st7789_dev)`） | `app_display_port_lvgl.c:16` |
| 面板方向 | `LIOT_LCD_DIR_180_ANGLE` | ST7789 驱动 `components/driver/lcd/src/liot_lcdDev_ST7789.c` |
| 接口 | LSPI2、CS 52、51 MHz、`lspi_sync=true`（同步阻塞） | internal.h:30-32、`:219` |
| 背光 / 复位 | GPIO 103 / GPIO 78（复位延时 100 ms） | internal.h:33-35 |
| 触摸 | FT6336，I2C1 addr 0x38、SDA66/SCL57、RST28、INT6 | `app_display_port_lvgl.c:824-838` |
| 颜色 | `LV_COLOR_DEPTH 16`、`LV_COLOR_16_SWAP 0`（原生 RGB565） | `lv_conf.h:27,30` |
| LVGL 版本 | 8.3.9 | `lv_conf.h` |
| LVGL 堆 | 96 KB（独立内部池，`LV_MEM_CUSTOM 0`） | `lv_conf.h:49-52` |
| 字号 | Montserrat 12/14/16，默认 14 | `lv_conf.h:366-368,402` |
| 中文 | `LV_FONT_SIMSUN_16_CJK 0` → **无 CJK 字形** | `lv_conf.h:390` |
| 状态栏高 | 30 px | internal.h:47 |

**刷屏策略（重要）**：`draw_buf_rows` 名义上 20 行，运行期被强制提升为整屏高度：

```c
if (s_display_lvgl.config.draw_buf_rows != row_count) {
    app_log("display lvgl draw buffer promoted: rows=%u -> %lu", ...);
    s_display_lvgl.config.draw_buf_rows = (uint16_t)row_count;
}   /* app_display_port_lvgl.c:966-971 */
```

于是单缓冲一次分配 `240×320×2 = 153,600 B`，`lv_disp_draw_buf_init(..., NULL, pixel_count)` 无第二缓冲。`flush` 对完整 dirty 矩形做一次 `liot_lcd_write()` 整块写；越界才逐行裁剪（`:388-442`）。代码注释明确写了理由：*"Writing a complete dirty rectangle in one transfer avoids visible seams between the old 20-line draw-buffer chunks on this panel."*（`:383-387`）——即**全帧缓冲是为修 20 行分带刷屏的接缝**，不是随意设计。

**线程模型**：11 种命令（STATUS/NOTIFY/EMOTION/CHAT/SCREEN/STATUS_BAR/POWER_SAVE/CAMERA_FRAME/PLAYER_FILES/PLAYER_STATUS/RECORDER_STATUS）经队列投递给显示任务，队列深 10、单条约 1.5 KB（含 16 个文件项 + 96 B 文本），投递一律 `APP_OS_NO_WAIT`。任务每轮最多 drain 8 条，再 `lv_task_handler()` + `delay(10)`。

**相机帧是唯一同步点**：`present_camera_frame` 入队后 `app_os_sem_wait(..., APP_OS_WAIT_FOREVER)`（`:1435`），等显示任务画完才返回——这是"采集与显示的背压"，但也意味着显示任务一旦卡死，采集任务永久阻塞。

**触摸与返回手势**：FT6336 中断回调写入坐标；`LV_INDEV_TYPE_POINTER` 单点（多点最多 5 个但只取最后一点）。返回手势判定 `dx >= 50 && dx > dy`（`:576-582`），**左右滑都发 BACK**，没有方向语义。

### 5.5 首页与状态栏

首页是 3×3 九宫格（单元格 66 px），9 个入口（`app_display_port_lvgl_home.c:20-30`）：

```c
{"Camera", CAMERA_START}, {"Scan", SCAN},       {"Player", PLAY_MP3},
{"Recorder", RECORD},     {"GIF", GIF},         {"Drawing", DRAWING},
{"Tools", TOOLS},         {"OTA", OTA},         {"About", ABOUT},
```

其中 **Tools / OTA / About 三个按钮点了只会弹 "X unavailable"**（`watch_action.c:114-122`），外加 `MEDIA`（不在首页，但 action 存在）同样占位。也就是 9 个格子里有 3 个是"看得见点不动"。

状态栏（`ui.c:172-210`）：左固定 `"Watch AI"`，中间 118 px 状态文本（LONG_DOT），右侧 44 px 情绪指示 `ON / AI / REC / ERR / ZZ`（`ui.c:33-49`），底部 1 px 分隔线。**没有电量、没有时钟、没有信号图标**——全目录 grep `battery/clock/strftime/LV_SYMBOL_WIFI` 零命中，`update_status_bar()` 只是把同一段 status 文本再刷一遍（`:930-932`）。

`ui_ai_basic.c` 会把 `LISTENING/THINKING/SPEAKING` 映射到 `APP_DISPLAY_SCREEN_CHAT`、`ERROR` 映射到 `ERROR` 屏（`:64-79`），**但端口层没有这两个屏**，它们都回落到首页（`ui.c:51-67`）。所以"AI 对话页"在视觉上是不存在的，只有状态栏文字 + 情绪指示灯。

### 5.6 相机预览（GC032A）

| 项 | 值 | 出处 |
| --- | --- | --- |
| 传感器 | GC032A-2DDR（DDR 双沿、2 线） | `app_camera_port_liot.c:11,36` |
| 分辨率 / 格式 | 640×480 / YUYV（预览）、GRAY8（扫码） | `watch_camera_profile.h:13-22` |
| 帧缓冲 | `640×480×bpp`，另加 4 KB padding | `app_camera_port_liot.c:25,214-222` |
| 采集周期 | `capture_period_ms = 0`（成功即立刻下一帧） | `watch_camera_profile.h:16` |
| 采集任务 | 独立任务，栈 **350 KB**、优先级 12 | `watch_camera_session.c:9,11` |
| 电源 | GPIO 27 高 + 10 ms 稳定 | `app_camera_port_liot.c:12-13` |
| 数据总线 | CSPI 1，速率枚举 2 = **25.5 MHz** | `app_camera_port_liot.c:18-19`、`liot_camera.h:187-193` |
| 控制总线 | I2C 通道 0（SDK 里 `liot_i2c_1 = 0`），从地址 **0x21** | `app_camera_port_liot.c:20`、`liot_camdev_gc032a.c:15` |
| 帧率 | 无 fps 配置项；由 sensor 寄存器时序决定（表内理论档位 ≈16.6 fps 起），实际被串行化压低 | `liot_gc032a.h:343-355` |
| 图像控制 | **无**曝光/白平衡/镜像 API，只能改 sensor 寄存器表 | `app_camera_port_ops_t`（`app_camera_service.h:47-52`） |
| 硬件预览 | SDK 有 `liot_CamPreview()`，本 demo **未使用**，走软件抓帧 | 全树 grep 无调用 |

采集循环：`Liot_CameraCaptureImage` → 组 `app_camera_frame_t` → 按模式分发：
- `PREVIEW` → `watch_camera_present_frame()` → 显示层；
- `SCAN_PREVIEW` → `watch_scan_process_camera_frame()`，**同时**刷预览并送解码。

显示侧做的是**软件图像流水线**（`app_display_port_lvgl_camera.c`）：校验 bpp/长度 → 居中裁剪成正方形 → 最近邻缩放 → YUYV/RGB565/GRAY 转 RGB565 → `lv_img` 刷帧。目标尺寸 `min(width, height-30)` = 240×240，预览缓冲 115,200 B。

三个色彩编译宏默认都开：`APP_DISPLAY_LVGL_CAMERA_RGB565_MSB_FIRST=1`、`..._RGB565_BGR=1`、`..._YUYV_BGR=1`（`:11-21`），即做了 R/B 交换——这是接 GC032A 的偏色修正，**换传感器需要重新标定**。

### 5.7 扫码（二维码/条码）

"Scan" 不是 WiFi 扫描，而是**摄像头二维码解码**：

1. 申请相机缓冲容量（`watch_scan.c:313`），要求 ≥ `640×480×2 = 614,400 B`（2 倍像素，解码器内部需要）。
2. 相机切 GRAY8 / 1 bpp，帧长 307,200 B（`watch_camera_profile.c:26-41`）。
3. 每帧：先刷预览，再 `app_scan_process_frame()` → `liot_decoder_init(LIOT_DECODER_TYPE_QY)`（惰性一次）→ `liot_image_decoder(img,w,h)` → `liot_get_decoder_result()`（`app_scan_port_liot.c:175-217`）。
4. 未命中返回 `APP_OK`（不是错误），每 60 次打一条 miss 日志。
5. 命中后服务层 `strcmp` 去重 → `APP_SCAN_EVENT_RESULT` → app 层存文本（上限 256 B）→ 投 `APP_EV_SCAN_RESULT` → 显示 `"SCAN OK"` + chat 文本 + 通知（`watch_scan.c:66-94,171-203`）。

### 5.8 音频播放（MP3 / WAV / TTS）

**先纠正一个容易误判的点**：真正的音频硬件不是 GX8006，而是 **ES8311 codec + I2S0 + I2C0 + PA GPIO 11**，由 player/recorder 直接调 `liot_audio2` 驱动：

```c
audio_config.paGpioNum = PLAYER_LIOT_AUDIO_PA_GPIO;   /* 11 */
audio_config.codecType = L_AUD_ES8311;
audio_config.channel   = L_AUD_MONO_RIGHT;
audio_config.role      = L_AUD_ROLE_SLAVE;
audio_config.mode      = L_AUD_MODE_I2S;
audio_config.frameSize = L_AUD_FRAMESIZE_16_16;
```

（`app_player_port_liot.c:351-361`；录音侧同构 `app_recorder_port_liot.c:320-328`。）GX8006 那套 UART 语音模组只存在于**未编译**的 `app_audio_port_liot.c` 里，全仓库也没有任何 `-D` 打开它。

| 格式 | 路径 | 实现要点 |
| --- | --- | --- |
| MP3 | libmad 流式 | `Liot_AudioMp3StreamStart()` → 4 KB 读 → `Mp3StreamPlay()` 循环 → `AudioWaitPlayFinish()` → `StreamStop()`（`:420-481`） |
| WAV | 直推 PCM | 校验 44 B 头（`RIFF`/`WAVE`/`fmt`/`data`，`audio_format==1`）→ 跳过头部 → `Liot_AudioPlay()` 循环（`:498-598`） |
| TTS | flash 词库合成 | `liot_tts_set_resource(PKGFLXTTS_RES_ADDR, read_cb)` → `engine_init` → **800 ms 静音预滚** → `liot_tts_start(text)` → 回调里 `Liot_AudioPlay()`（`:646-739`） |

参数：16 kHz / 16 bit / mono / 20 ms / 320 样本 / 4 KB chunk / 音量 50、codec 音量 60（`:25-37`）。

文件来源：外部 Flash 文件系统的根目录 `/`，最多 16 项（`watch_player.c:526-529`）。TTS 是**虚拟文件**：路径 `tts:利尔达公司欢迎您`，插在列表第 0 位（`watch_player.c:229-269`）。

进度上报：`percent = done*100/total`，未播完强制 99 防止提前显示 100（`:276-278`）；TTS 只报 `0/1/100`。

**停止是协作式的**：全文件 8 处 `Liot_AudioPlayStop()` 被注释（`:304,393,473,593,707,719,763,930`），`stop` 只置标志位，必须等当前 chunk 播完（4 KB @ 16 kHz ≈ 128 ms）才退出。这是"点了停止还会响一下"的根因。

### 5.9 录音（WAV）

| 项 | 值 | 出处 |
| --- | --- | --- |
| 格式 | WAV / PCM16 / mono / 16 kHz | `watch_recorder.c:24-26` |
| 只接受 | 8k 或 16k、mono、16 bit | `app_recorder_port_liot.c:348-359` |
| chunk | 1280 B（奇数自动 +1） | `:14,413-419` |
| 落盘 | 外部 Flash，`/rec_0001.wav` … `/rec_9999.wav` | `watch_recorder.c:318-334` |
| 空间保护 | 预留 128 KB，每 32 KB 复查 | `app_recorder_port_liot.c:24-25,188-196` |
| 电平 | 由 PCM 峰值算 0–100 | `:89-112` |
| 任务 | 独立栈 24 KB、优先级 10、停止超时 10 s | `watch_recorder.c:17-20` |

写盘序列：白名单校验 → 空间预检 → `fopen("w+")` → 先写 `data_size=0` 的头 → 循环「`Liot_AudioRecord` → `fwrite` → 算电平 → 上报进度」→ 结束时 `ftruncate` 精确长度 → 重写头 → `fclose`。录制中 `bytes_done==0` 会删掉空文件（`:600-602`）；写失败会二次查空间以区分"满"和"错"（`:516-535`）。

无时长上限，靠空间耗尽收尾：2 MB Flash / (16000×2 B/s) ≈ **61 s** 上限（含 128 KB 预留会更少）。

### 5.10 GIF 播放

- 素材：`assets/watch_gif_demo.c` 的 `dual_eye_gif_left`，GIF89a 240×240，`LV_IMG_CF_RAW`，1.197 MB（`:watch_gif_demo.c` 末尾 dsc）。
- 解码器：**不是 LVGL 自带 GIF**（`lv_conf.h:653` `LV_USE_GIF 0`），而是预编译多媒体库的 `GifD_Create/DecodeInfo/SetCanvas/DecodeImage`（`app_display_port_lvgl_gif_mm.h:24-28`）。
- 播放：RGB565 画布 `w*h*2`，`lv_timer` 逐帧，帧间隔取 GIF 帧 duration，下限 10 ms、缺省 40 ms（`:12-13,29-38`）。
- 循环：EOS 后关解码器 → 清画布 → 重开 → 继续，**无限循环**（`:129-145`）。离开页面即销毁全部资源。
- 局限：不能播放文件系统里的 GIF（`LV_USE_FS_*` 全 0），只有这一份内置素材。

### 5.11 绘图动画

这是一个**自动演示动画**，不是手指涂鸦（`app_display_port_lvgl_drawing.c`）：9 种图形（线/十字/三角/方/五~八边形/圆）按序播放，8 色轮换，45 ms 定时器、每次 `progress += 8`（约 585 ms/图形），画完 9 个开新一轮。画布 240×290×2 = 139,200 B，退出即释放。

### 5.12 外部 Flash 与板级初始化

`board_lierda_watch.c` 是唯一"接地"的板级代码：

1. 抬起共享 3V3（`L_GPIO_25` / pad 16）并等 500 ms；
2. 配 SPI1 引脚：MOSI pad63、MISO pad62、SCLK pad49、SSN0 pad64 → CS 用 `L_GPIO_12`；
3. `liot_flash_init_ext()`：2 MB（`0x200000`）；
4. `liot_finit_ext()`：block 4096 / read 256 / prog 256。

播放器、录音机共用这套文件系统；`build` 时还会烧入 `ext_lfs.bin` 预置镜像（`Makefile:98-99`），所以"为什么设备里本来就有文件"的答案是**预置镜像**，不是运行时生成。

板级抽象的覆盖面很窄，只有"电源轨 + 外部 Flash"；`board_stub.c:5-13` 的默认板是 `"generic-stub"` 且 `init` 恒返回 `APP_OK`——即**没人注册板子时也会"成功"但什么都不做**，这是个静默陷阱。板上其余外设情况：

| 外设 | 状态 | 证据 |
| --- | --- | --- |
| 屏幕 / 触摸 | 在显示端口，不在 board | `app_display_port_lvgl_internal.h:30-43` |
| WS2812B 灯带 | 关闭 | `Makefile:94` |
| 振动马达 | 无任何代码 | 全树 grep `vibrat`/`motor` 零命中 |
| 物理按键 | 无 | `app_event.c:94` 只有一个 `"button_press"` 事件名常量，无人投递 |
| 电池 ADC / 充电 / PMIC | 无 | 全树 grep `adc`/`battery` 零命中 |

也就是说，"手表"这个形态在板级层面目前只有**屏 + 触摸 + 相机 + 音频 + 摄像头 + 2 MB Flash**，没有电源管理、没有震动、没有按键、没有电量计。

### 5.13 OSAL

`osal_liot.c` 把 `liot_rtos_*` 包成 20 个原语：task（含静态创建）、queue、mutex、semaphore、timer、delay、malloc/free、log。要点：

- `app_log()` 固定 192 B 栈缓冲 + `vsnprintf` + `liot_trace("%s")`（`:239-253`），**超长日志静默截断**，单条上限 192 B。
- `app_os_malloc/free` 直接映射 `liot_rtos_malloc/free`（`:229,235`），**与 LVGL 的 96 KB 内部池是两套堆**。
- 超时单位是 **ms**，但 LIOT 头文件把同类参数的注释写成 ticks（`liot_os.h:491,664`）。仓库既有代码（`examples/demo/src/demo_os.c:193` 的 `10000` 配注释"10 秒"）证明实际是 ms——**这是头文件文档与实现不一致，不是 OSAL 的 bug**，但容易误导后来者。
- 未封装的能力（因此上层做不了）：tick/uptime 查询、事件标志组、任务挂起/改优先级、队列删除/查计数、定时器删除、堆水位统计。`app_os_log_current_task()` 是唯一的栈水位观测手段（`:260-271`）。
- 失败统一折成 `APP_ERR_FAIL`（`:20-23`），丢失原始 LIOT 错误码——排障只能靠前置 `app_log`。

### 5.14 AI 链路为什么不可达（源码级剖析）

这是理解"为什么 demo 名字叫 AI 却没有 AI"的关键。四段链路逐段看：

| 段 | 源码 | 状态 | 卡在哪 |
| --- | --- | --- | --- |
| 采集/编解码 | `app_audio_port_liot.c`（795 行） | ⛔ | 文件不在 Makefile；`WATCH_AI_ENABLE_LIOT_AUDIO_PORT=0`；默认后端 GX8006 又被 `BUILD_DRIVER_GX8006_EN:=n` 关一层 |
| 传输 | `app_ai_ws_transport_lws.c`（649 行） | ⛔ | 文件不在 Makefile；`BUILD_THPART_WEBSOCKET_ENABLE:=n` → 连 `libwebsockets.h` 头路径都不存在 |
| 协议 | `app_ai_ws_protocol.c`（444 行） | ⛔ | 文件不在 Makefile；`WATCH_AI_ENABLE_PROTOCOL=0` |
| 业务入口 | `watch_protocol.c` | ⛔ | `WATCH_AI_WS_ENDPOINT=""` → `watch_protocol_init()` 第一行就 `return APP_ERR_NOT_SUPPORTED`（`:89-92`） |

即便把开关全打开，这套传输本身也有明显缺口（按设计意图逐行读出来的）：

- **无重连**：`CLIENT_CONNECTION_ERROR` / `CLIENT_CLOSED` 只置标志位，没有退避定时器；`connect()` 开头 `if (ctx->running) return APP_OK` ——只要服务任务还活着，就**永远不会重建连接**。
- **无心跳**：没有 ping/pong，没有应用层 keepalive。
- **不支持分片**：`lws_remaining_packet_payload(wsi) != 0 || !lws_is_final_fragment(wsi)` → 直接 `APP_ERR_NOT_SUPPORTED`，日志写着 "fragmented frame is not supported yet"，大帧被静默丢弃。
- **上行背压缺失**：TX 队列深度 8、`APP_OS_NO_WAIT` 入队，满即 `APP_ERR_BUSY` → **拥塞时音频帧直接丢**，没有统计。
- **TLS 不校验证书**：`watch_protocol.c:114` 把 `skip_cert_verify` 硬编码为 true，对应 `LCCSCF_ALLOW_SELFSIGNED | LCCSCF_SKIP_SERVER_CERT_HOSTNAME_CHECK`（`app_ai_ws_transport_lws.c:460-465`）。
- **协议自相矛盾**：`hello` 声明 `"codec":"opus"`（`app_ai_ws_protocol.c:308-318`），但录音侧 `enable_opus_encode=false`（`watch_audio.c:85`），实际发出的是 PCM；对端若按 Opus 解会得到噪声。

要真正打通，最少要改四处：`demo_watch/Makefile`（挂 3 个 `.c` + 开 `BUILD_THPART_WEBSOCKET_ENABLE`/`MBEDTLS`/`OPUS`）、`app_config.h`（`PROTOCOL/LWS_TRANSPORT/MEDIA` 置 1 + 填 endpoint/token），以及音频端口必须换到 ES8311 直采或补 GX8006 实现——`app_audio_port_liot.c` 里的 `read_pcm/play_pcm/encode_opus/decode_opus` 目前**全部是 `APP_ERR_NOT_SUPPORTED` 桩**，且 caps 却宣称 `has_opus_decode=1`，这本身是自相矛盾。

### 5.15 菜单实现方式与手势能力

#### 5.15.1 菜单是"静态九宫格贴图板"，不是列表/轮播

| 维度 | 实现 | 证据 |
| --- | --- | --- |
| 数据 | 编译期常量数组 9 项 `{label, action}`，无配置、无动态注册 | `app_display_port_lvgl_home.c:20-30` |
| 布局 | **绝对定位**，按索引算坐标，不是 flex/grid 容器 | `:161-166`（`x = 12 + (i%3)*(cell+8)`，`y = 44 + (i/3)*(cell+8)`） |
| 单元尺寸 | `min((W-24-16)/3, (H-44-52-16)/3)` = **66 px**（240×320 下） | `:45-66` |
| 控件 | 每格一个 `lv_btn` + 居中 `lv_label`（`LONG_WRAP`），圆角 6、1px 边框、按下变蓝 | `:168-206` |
| 容器 | 铺满屏，**显式清除 `LV_OBJ_FLAG_SCROLLABLE`**（按钮也清） | `:148`、`:176` |
| 事件 | 只挂 `LV_EVENT_CLICKED` 一个回调 | `:186-189` |
| 出口 | 回调里 `app_display_emit_action(item->action)` | `:81-82` |
| 附加 | 底部两行标签：chat 详情（灰色）+ 通知（蓝色），`LONG_DOT` | `:209-227` |

**没有的东西**（都是 grep 可证）：无选中/高亮态、无焦点环、无 `lv_group`（全目录 0 命中）、无编码器或按键输入（indev 只有 `LV_INDEV_TYPE_POINTER`，`app_display_port_lvgl.c:872`）、无分页、无滚动、无切页动画。菜单只能**点**，不存在"当前选中项"这个概念。

#### 5.15.2 九个入口各自支持什么

| 入口 | action | 落地模块 | 实际结果 | 返回 |
| --- | --- | --- | --- | --- |
| Camera | `CAMERA_START` | `watch_camera_start_preview()` | 开会话 → CAMERA 屏 → 实时预览 | 横滑 |
| Scan | `SCAN` | `watch_scan_start()` | 相机切 GRAY8 → 预览 + 解码 | 横滑 |
| Player | `PLAY_MP3` | `watch_player_start()` | 列表页（≤16 项，**仅竖向滚动**）→ 点条目进 Now Playing | 横滑 |
| Recorder | `RECORD` | `watch_recorder_start()` | 录音页 + Start/Stop 按钮 | 横滑 |
| GIF | `GIF` | `watch_gif_start()` | 内置 GIF 无限循环 | 横滑 |
| Drawing | `DRAWING` | `watch_drawing_start()` | 9 图形 × 8 色轮播 | 横滑 |
| Tools | `TOOLS` | `watch_display_show_unavailable()` | 弹 1.8 s "Tools unavailable"，**不切页** | — |
| OTA | `OTA` | 同上 | 同上 | — |
| About | `ABOUT` | 同上 | 同上 | — |

即 **9 项里 6 项可用、3 项死链**；没有一个是"进入设置/子菜单"的层级结构，全部是平铺的功能入口。

UI 与业务的唯一接口是 `app_display_action_t`，全部 16 个值是：`NONE / CAMERA_START / CAMERA_STOP / CHAT / SCAN / PLAY_MP3 / RECORD / RECORDER_TOGGLE / TTS / MEDIA / GIF / DRAWING / TOOLS / OTA / ABOUT / PLAYER_SELECT / BACK`（`app_display_service.h:27-43`）——**没有任何导航类动作**（无 `MOVE_LEFT/RIGHT/UP/DOWN`、无 `SELECT/NEXT/PREV`），这也从接口层面说明"滑动选择"不是没做，而是从来没有被设计进去。

#### 5.15.3 手势：只有"横滑返回"，不支持左右滑选择

**判定逻辑**（全局唯一手势，与页面无关）：

```c
/* app_display_port_lvgl.c:576-582，在 indev read 回调里每 10 ms 跑一次 */
dx = abs(start_x - x);
dy = abs(start_y - y);
if (!sent && dx >= APP_DISPLAY_LVGL_BACK_SWIPE_MIN_DELTA && dx > dy) {
    dir = (x >= start_x) ? "right" : "left";   /* 只用于日志 */
    display_lvgl_back_swipe_emit("touch", dir, x, y, dx, dy);   /* 发 BACK */
}
```

- 按下记起点、抬起算位移；阈值 `APP_DISPLAY_LVGL_BACK_SWIPE_MIN_DELTA = 50`（`app_display_port_lvgl_internal.h:58`）。
- **左右方向完全等价**，`dir` 只进日志；`dx <= dy` 的竖滑/斜滑只打一条 "ignored" 日志，不产生动作（`:583-596`）。
- 相机页另外挂了 `LV_EVENT_GESTURE`（`app_display_port_lvgl_camera.c:450,461`），取 `lv_indev_get_gesture_dir()` 后同样只认 `LV_DIR_LEFT/RIGHT` → 发 BACK（`camera.c:37-48` + `app_display_port_lvgl.c:526-542`）；与全局判据重叠，靠 `s_back_swipe_action_sent` 去重（`:536-538`）。
- 播放器列表把滚动方向限制为**仅竖向**（`app_display_port_lvgl_player.c:101`），所以左滑不会被列表吞掉，仍会触发返回。

**手势能力矩阵**：

| 手势 | 支持 | 实际行为 | 证据 |
| --- | --- | --- | --- |
| 单击九宫格 | ✅ | 进入对应功能 / 弹 unavailable | `home.c:186-189` |
| 单击列表项 | ✅ | 播放该项（`PLAYER_SELECT` + index） | `player.c:125-128` |
| 单击录音按钮 | ✅ | 开始/停止（`RECORDER_TOGGLE`） | `recorder.c:96-112` |
| 横向滑动 ≥50 px | ✅ | 返回上一层 | `app_display_port_lvgl.c:576-582` |
| 左滑 / 右滑 | 行为相同 | 都返回，无方向语义 | `:581` |
| **左右滑切换菜单项 / 翻页** | ❌ | **无此实现**（菜单不可滚动、无分页、无选中态） | `home.c:148,176` |
| 竖向滑动 | ❌ | 被忽略；列表页内是滚动而非切页 | `:583-596` |
| 长按 / 双击 | ❌ | 未注册 `LV_EVENT_LONG_PRESSED` / 双击 | 全目录无此事件 |
| 捏合 / 旋转 | ❌ | 无 | — |
| 按键 / 编码器导航 | ❌ | 无按键硬件；无 `lv_group`；indev 仅 POINTER | `board_lierda_watch.c`、`:872` |
| 语音唤醒选择 | ❌ | VAD/唤醒链路未编译 | §5.14 |

#### 5.15.4 一次返回要过三级 fallback

```
横滑 → APP_DISPLAY_ACTION_BACK
     → watch_action_handle()            watch_action.c:48-49
     → watch_action_go_back()           :34-37
     → watch_feature_go_back()          watch_feature.c:39-67
          ① watch_page_go_back()        页面栈 pop（功能根页返回 NOT_SUPPORTED，watch_page.c:231-235）
          ② watch_session_go_back()     调该会话的 stop 回调（相机/扫码/播放器/录音/GIF/绘图）
          ③ 状态机不在 IDLE → watch_page_replace(HOME) + transition(IDLE)
```

在首页横滑时三级都不成立，只留一条 `watch feature back: ...` 日志，屏幕无变化——**首页没有"退出/休眠"手势**。

#### 5.15.5 由此产生的三个 UX 风险与改造点

1. **没有可见返回键**：全目录 grep 不到 `"Back"` 按钮或 `LV_SYMBOL_LEFT`，返回**只能靠 50 px 横滑**。手指滑动不足 50 px、或斜滑导致 `dx <= dy`，用户会被困在功能页。
2. **手势语义被占满且无方向**：所有页面横滑都等于返回，"左右滑"这个唯一可用手势已经被消耗掉。要做"滑动切换菜单"，必须先拆分方向或加区域判定（例如底部 30 px 内横滑才返回）。
3. **菜单没有"选中"抽象**：要做滑动选择，得先引入 `s_selected_index` + 高亮样式 + 新的 action（当前 `app_display_action_t` 只有 `BACK`，`app_display_service.h` 里没有 `MOVE_LEFT/MOVE_RIGHT`），改动面横跨 4 个文件：`app_display_port_lvgl_home.c`（选中态 + move 接口）、`app_display_port_lvgl.c:544-598`（手势方向/区域分支）、`app_display_service.h`（新增 action）、`watch_action.c`（分发）；若要分页，还要把 9 项数组改成 `页数 × 9` 并加页索引。

---

## 6. 未实现/未接入的四种形态

本 demo 没有任何 `TODO`/`FIXME`/`XXX`/`HACK` 注释（全目录 grep 0 命中）。"没做"表现为四种形态，识别方式不同：

| 形态 | 表现 | 例子 |
| --- | --- | --- |
| **A. 编译排除** | 文件不在 `DEMO_WATCH_CFILES`；`#if` 恒假 | `app_audio_port_liot.c` 等 11 个文件；`WATCH_AI_ENABLE_PROTOCOL=0` |
| **B. 显式占位** | `show_unavailable()` + `APP_ERR_NOT_SUPPORTED` | `watch_action.c:105-122` 的 Media/Tools/OTA/About |
| **C. 空实现** | 函数体只有日志或直接返回成功 | `update_status_bar` 只重刷文本；`display_lvgl_gesture_cb` 只打日志；`player_liot_init` 空 |
| **D. 注释掉的调用** | 关键库调用被 `//` 掉，接口仍在 | `Liot_AudioPlayStop()` ×8（播放器）、`Liot_AudioRecordStop()` ×5（录音机）、`liot_fsync_ext()` ×2 |

形态 D 最危险：接口"看起来实现了"，但停止/落盘语义已经退化。`fsync` 被注释意味着**录音期间掉电可能丢最后一段数据**（头仍会被重写，但数据可能未落盘）。

---

## 7. 交互路径全表（点一下会发生什么）

| 入口 | action | app 层处理 | 结果 |
| --- | --- | --- | --- |
| Camera | `CAMERA_START` | `watch_camera_start_preview()` | 开会话 → 切 CAMERA 屏 → 起采集任务 → 实时 240×240 |
| Scan | `SCAN` | `watch_scan_start()` | 相机切 GRAY8 → 解码器惰性初始化 → 画面 + 结果文本 |
| Player | `PLAY_MP3` | `watch_player_start()` → 列 `/` 下 mp3/wav | 切 PLAYER_LIST；选行 → `PLAYER_SELECT` → Now Playing |
| Recorder | `RECORD` | `watch_recorder_start()` | 切 RECORDER 屏 → 自动分配下一个文件名 → 起任务；按钮发 `RECORDER_TOGGLE` |
| GIF | `GIF` | `watch_gif_start()` | 切 GIF 屏，播放内置 240×240 素材 |
| Drawing | `DRAWING` | `watch_drawing_start()` | 切 DRAWING 屏，开始图形轮播 |
| Tools / OTA / About | 各自 | `show_unavailable()` | 弹 1.8 s "X unavailable"，不切页 |
| Chat（无按钮） | `CHAT` | `watch_protocol_start()` | 必失败（端点空/开关 0）→ "Chat unavailable" |
| TTS（无按钮） | `TTS` | `watch_player_start_tts()` | 合成并播放"利尔达公司欢迎您" |
| 横滑（左/右皆可，≥50 px 且 `dx>dy`） | `BACK` | 页面 pop → 会话 stop → 状态回 IDLE | 逐层退出（细节见 §5.15.4）；首页横滑无可见反馈 |
| 竖滑 / 斜滑 | 无 | 只打 "back swipe ignored" 日志 | 无动作 |
| 左右滑切换菜单 / 翻页 | 无 | **未实现**（菜单不可滚动、无选中态、无分页） | 见 §5.15.3 |

补充两条**隐式**行为：

1. 开机后自动播一句 TTS（`APP_EV_BOOT_DONE`），失败只记日志。
2. 扫码命中后自动把文本塞进"chat 详情行"并弹通知，不需要用户确认。

---

## 8. 运行时资源（按代码常量静态推算）

| 资源 | 大小 | 出处 |
| --- | --- | --- |
| 显示任务栈 | 10 KB | internal.h:24 |
| 相机采集任务栈 | **350 KB** | `watch_camera_session.c:9` |
| 播放器任务栈 | 32 KB | `watch_player.c:17` |
| 录音任务栈 | 24 KB | `watch_recorder.c:17` |
| LVGL 内部堆 | 96 KB | `lv_conf.h:52` |
| 全帧 draw buffer | 153,600 B | `app_display_port_lvgl.c:973` |
| flush 行缓冲 | 480 B | `:980` |
| 相机帧缓冲（预览） | 614,400 B + 4 KB | `app_camera_port_liot.c:214-222` |
| 相机帧缓冲（扫码） | 614,400 B + 4 KB | `watch_camera_profile.h:19-20` |
| 相机预览显示缓冲 | 115,200 B | `app_display_port_lvgl_camera.c` |
| 绘图 canvas | 139,200 B | `app_display_port_lvgl_drawing.c:436-460` |
| GIF 画布 | 115,200 B | `app_display_port_lvgl_gif_player.c` |
| 显示命令队列 | ≈15 KB（10 × ≈1.5 KB） | `app_display_port_lvgl.c:36-50` |
| 事件队列 | 16 × ≈40 B | `app_event.c:7` |

峰值说明：相机、绘图、GIF 的缓冲并非同时驻留（退出即释放），但**相机路径单独就吃掉约 730 KB**（350 KB 栈 + 614 KB 帧 + 115 KB 预览），再加 LVGL 的 96 KB 独立池。这是本项目最需要上板实测的一项指标（堆剩余量）。

---

## 9. 已确认的缺陷与风险

按"会不会被用户看见"排序，全部为静态推演，实机影响需 §12 的方法确认。

| # | 级别 | 问题 | 证据 |
| --- | --- | --- | --- |
| 1 | 高 | **WAV 采样率被忽略**：只打印头里的 `sample_rate`，播放通道固定按 16 kHz 打开 → 8 kHz / 44.1 kHz 的 WAV 会变速 | `app_player_port_liot.c:535-539` vs `:892` |
| 2 | 高 | **停止延迟**：`Liot_AudioPlayStop()` 全部注释，最长等一个 4 KB chunk（≈128 ms） | `:304,393,473,593,707,719,763,930` |
| 3 | 高 | **录音不 fsync**：`liot_fsync_ext()` 被注释，掉电可能丢尾部数据 | `app_recorder_port_liot.c:250-253,587` |
| 3b | 高 | **没有可见返回键**：功能页退出**只能靠 ≥50 px 横滑**且必须 `dx>dy`，滑不到位就出不去 | 全目录无 Back 按钮；`app_display_port_lvgl.c:576-582` |
| 4 | 中 | **扫码结果被截断**：服务层支持 3072 B，app 层缓冲只有 256 B | `app_scan_service.h:43` vs `watch_scan.c:24` |
| 5 | 中 | **相机帧同步无超时**：`APP_OS_WAIT_FOREVER`，显示任务异常即采集端永久阻塞 | `app_display_port_lvgl.c:1435` |
| 6 | 中 | **会话互斥与页面切换不同步**：会话忙时仍会切页，出现"进了页面但功能没起" | `watch_session.c:50-55` + `watch_camera.c:246-250` |
| 7 | 中 | **三个首页按钮是死链**：Tools/OTA/About 只有 unavailable 提示 | `watch_action.c:114-122` |
| 8 | 中 | **无 CJK 字形**：任何中文文案渲染为占位符（当前全部 UI 是 ASCII 才没暴露） | `lv_conf.h:390` |
| 9 | 中 | **CHAT/ERROR 屏不存在**：状态机映射到这两屏，端口回落到首页 | `ui_ai_basic.c:64-79` vs `app_display_port_lvgl_ui.c:51-67` |
| 10 | 低 | **返回手势无方向语义**：左右滑都发 BACK | `app_display_port_lvgl.c:533-541,576-582` |
| 11 | 低 | **`update_status_bar` 名不副实**：不采集任何数据 | `:930-932` |
| 12 | 低 | **`_player.c` / `_gif.c` 缺 `#else` 桩**：关掉 LCD 宏会缺符号（其余 5 个页面文件都有桩） | 两文件只有正分支 |
| 13 | 低 | **引脚定义冲突**：音频端口里 GX8006 的 3V3 用 gpio25/pad106，板级共享 3V3 用 `L_GPIO_25`/pad16；PA 一处 gpio17、一处 gpio11 | `app_audio_port_liot.c:18-30` vs `board_lierda_watch.c:14-15`、`app_player_port_liot.c:35` |
| 14 | 低 | **`setup()` 会 memset 整个上下文**，重复调用等于硬复位端口 | `app_display_port_lvgl.c:1531-1533` |
| 15 | 低 | **lv_conf 遗留项**：`LV_BUILD_EXAMPLES 1`、`LV_USE_DEMO_BENCHMARK 1` | `lv_conf.h:731,747` |
| 16 | 低 | **`WATCH_AI_ENABLE_TTS` 是死开关**，无任何 `.c` 引用 | `app_config.h:33` |
| 17 | 中 | **相机 setup 会丢旧帧缓冲**：`memset` 覆盖上下文，若上次 `deinit` 因 close 失败提前返回（未 free），帧缓冲永久泄漏 | `app_camera_port_liot.c:474-478,544-546` |
| 18 | 低 | **`frame_id` 在采集失败时也自增**，日志里的帧号不再代表成功帧数 | `app_camera_port_liot.c:503-505` |
| 19 | 低 | **采集任务用 `app_os_task_delete(NULL)` + `while(1) delay` 收尾**，NULL 不是"当前任务"的正式约定 | `watch_camera_session.c:164-167` |
| 20 | 低 | **默认板是恒成功的空实现**：没人注册板子时 `app_board_init()` 也"成功"，问题被推迟到 Flash 打开时才暴露 | `board_stub.c:5-26` |
| 21 | 高（启用 AI 后才暴露） | **传输层缺重连/心跳/分片、TLS 不校验证书、hello 声明 opus 而实发 PCM** | 见 §5.14 |

---

## 10. 与 README 的偏差（文档漂移）

`README.md` 与当前代码已经不同步，按它理解会得出错误结论：

| README 说法 | 实际情况 |
| --- | --- |
| "阶段性实现，**不在本轮编译**"（`:12`） | 已经进构建（`Makefile:73-75`），有完整 `DEMO_WATCH_CFILES` |
| "后续落地顺序：osal → WebSocket → I2S/GX8006/Opus → LVGL → 相机 → storage/FOTA"（`:27-35`） | osal、LVGL、相机**已完成**；WebSocket/Opus/GX8006 是**主动关闭**而非待做；真实音频走 ES8311 |
| "详细状态见 `docs/PORTING_STATUS.md`"（`:36`） | **该文件不存在**（`demo_watch/` 下无 `docs/` 目录，本次才新建） |
| "framework/services 含 display/network/storage/OTA/tool/media/camera"（`:19`） | 除 display/camera 外，其余服务层文件**不在链接列表** |
| "718 暂缺能力用 `APP_ERR_NOT_SUPPORTED` 占位"（`:11`） | 属实，但真正的"占位"更多是编译排除与注释掉的库调用（见 §6） |

---

## 11. 代码质量观察

**做得好的地方**

- 分层边界干净：`framework/` 下没有直接 `#include "liot_*.h"` 的服务层文件，硬件只在 `platform/` 出现。
- 端口装配统一（`setup` → `register` → 服务层持有 `ops`），加新传感器只需实现 ops 表。
- 事件/页面/会话三套机制各司其职：事件管跨线程，页面管视觉，会话管"同一时刻只能有一个外设占用"。
- 降级启动：非关键模块失败不阻塞开机（`app_main.c:109-144`），日志能指出是哪一层没起来。
- 日志命名有前缀（`watch init:`、`display lvgl`、`player liot`、`scan liot`），现场 grep 友好。

**需要改进的地方**

1. **错误码语义被稀释**：服务层把"未初始化/端口不存在/未实现"都折成 `APP_ERR_NOT_SUPPORTED` 或 `APP_ERR_NOT_READY`，调用方大量使用 `ret_ok()` 把 `NOT_SUPPORTED` 当成功（`watch_camera.c:23-28`、`watch_audio.c:20-25`），导致真实失败被吞。
2. **注释掉的库调用没有 TODO 标记**：8 处 `AudioPlayStop`、5 处 `AudioRecordStop`、2 处 `fsync` 只有 `//`，没有任何说明，后人很难判断是"临时规避"还是"永久不需要"。
3. **`app_log` 192 B 截断**：长日志（如相机 debug 行）会被截断，且没有"已截断"提示。
4. **魔法数集中在头文件是好事，但分散在 6 个文件**：布局坐标（录音页 10~266）、网格常量、摄像头裁剪比例各写一处，改屏幕尺寸要动多处。
5. **`app_display_port_lvgl.c` 1,564 行**，超出仓库"单文件 1,500 行以内"的工程约定，且它同时承担配置、初始化、flush、输入、命令队列、12 个回调六件事，是全项目最该拆的文件。

---

## 12. 未验证项与验证方法

本文所有结论来自源码静态阅读。以下内容**必须上板确认**，本文标记为未验证：

| 待验证项 | 为什么不确定 | 怎么验（建议命令/操作） |
| --- | --- | --- |
| 能否编译通过 | 未执行构建 | `.\build.bat all PROJECT=NT26FxDx_OpenKit MODEM=<按板选> MODEMPKG=<按板选> BUILD_MODE=demo DEMO_NAME=demo_watch`，看退出码与 `binpkg` 产物 |
| 堆是否够用（§8 峰值 ≈730 KB + 96 KB） | 静态估算，未看运行时水位 | 串口日志搜 `alloc failed` / `display lvgl buffer alloc failed`；用 `app_os_log_current_task()` 打印各任务 HWM |
| 相机实际帧率与画面方向 | 取决于面板 180° + 传感器方向组合 | 进 Camera 页，看日志 `watch camera session` 帧计数增速（每 30 帧一条）+ 目视 |
| 预览偏色（BGR 宏是否正确） | GC032A 批次差异 | 目视：人脸颜色是否正常；异常则依次关 `APP_DISPLAY_LVGL_CAMERA_RGB565_BGR` / `_YUYV_BGR` |
| QY 解码器是否需要授权 | `liot_decoder_set_auth_key` 从未调用 | 扫码页看日志 `scan liot decoder init ret`；若一直 `INIT_ERR` 则需补授权 |
| TTS 是否真的出声 | 依赖 `BUILD_COMP_TTS_EN` + `PKGFLXTTS_RES_ADDR` | 开机听是否有"利尔达公司欢迎您"；看 `player liot tts play done: chunks=.. bytes=..` |
| 录音能否落盘并被播放器列出 | 依赖预置镜像与文件系统状态 | 录 5 s → 返回首页 → 进 Player，看列表是否出现 `rec_0001.wav` |
| 触摸坐标是否镜像正确 | 依赖面板 `direction` | 点首页左上角按钮，看日志 `display launcher action: camera_start` 是否对应 |
| 返回手势阈值 50 px 是否合适 | 手感问题 | 手指轻滑多次，看 `display back swipe` 日志与页面是否响应 |

---

## 13. 结论

1. **这是一个"UI + 本地多媒体"固件，不是 AI 语音产品**。AI 链路的四段（麦克风/Opus、WebSocket、协议、云端）全部处于关闭或未链接状态；打开它需要的改动不止一个开关——`WATCH_AI_WS_ENDPOINT` 是空串，且 cJSON/lwIP/mbedTLS/websocket/Opus 五个第三方组件在 `demo_watch/Makefile:77-81` 被显式关掉。
2. **真正可交付的六件事**：相机预览、扫码、MP3/WAV/TTS 播放、WAV 录音、GIF、绘图动画；外围是开机 logo、3×3 首页、状态栏、页面栈与会话锁。
3. **实现质量分层明显**：端口层与页面层写得细（相机裁剪/色彩、录音空间保护、播放器三格式、GIF 循环），框架层偏骨架（network/ota/storage/tool 只有转发），app 层有不少"降级吞错"。
4. **上线前必须处理的三件事**：WAV 采样率不匹配（§9.1）、停止/落盘语义退化（§9.2/9.3）、无 CJK 字体（§9.8，任何中文界面需求都会撞上）。
5. **README 已失效**，建议把它替换为本文或按本文校正，否则新人会以为"这轮没编译、GX8006 是主音频"。

---

## 附录 A：页面与屏幕对照

| `watch_page_t` | `app_display_screen_t` | 端口是否有专属 UI | 内容 |
| --- | --- | --- | --- |
| `HOME` | `HOME` | 是（home 容器） | 3×3 九宫格 + 详情行 + 通知 |
| `CAMERA_PREVIEW` | `CAMERA` | 是 | 240×240 预览 + 底部浮层 |
| `SCAN_PREVIEW` | `CAMERA` | 复用相机 | 预览 + 解码 |
| `PLAYER_LIST` | `PLAYER_LIST` | 是 | 列表（≤16 项） |
| `PLAYER_NOW_PLAYING` | `PLAYER_NOW_PLAYING` | 是 | 进度条/百分比/KB |
| `RECORDER` | `RECORDER` | 是 | 时间/电平/文件名/按钮 |
| `GIF` | `GIF` | 是 | GIF 画面 |
| `DRAWING` | `DRAWING` | 是 | 图形轮播 canvas |
| （无） | `CHAT` | **否**，回落首页 | 状态栏文字 + 情绪灯 |
| （无） | `ERROR` | **否**，回落首页 | 同上 |

## 附录 B：启动日志关键标记（用于现场判定）

按 `app_main.c` 的顺序，正常的启动日志应依次出现：

```
==== WATCH_AI demo ====
watch boot start, initializing application
watch init begin
watch init: core
watch init: core complete
watch init: board register
board register: lierda-watch
watch init: board init
board init dispatch: lierda-watch
board init: shared 3V3 rail
board shared 3V3 settling: 500 ms
board init: ext flash io
board ext flash ready: port=1 size=2097152
board init: ext flash fs
board ext flash fs ready: base=0x0 size=2097152 block=4096
board init done: lierda-watch
watch init: board complete
watch init display: 240x320 touch=1 camera=1
watch init display: LVGL port setup
watch init display: LVGL port registered
watch init display: service init
display lvgl task started
boot logo shown: 100x60 at 70,130
watch init display complete
watch init UI complete
watch init player
watch init player complete
watch init recorder
watch init recorder complete
watch init camera: default profile 640x480 yuyv timeout=1000 period=0
watch init camera complete: service init deferred
watch init scan complete: service init deferred
watch init gif complete
watch init drawing complete
watch init complete
watch application ready, entering event loop
watch boot tts start
watch boot tts task play: text=利尔达公司欢迎您
watch boot tts done
```

（日志文本与顺序取自 `user_main.c:11-21`、`app_main.c:62-150`、`board_stub.c:20-38`、`board_lierda_watch.c:41-113`、`watch_display.c:56-94`、`watch_camera.c:212-226`、`watch_scan.c:269`、`watch_gif.c:17`、`watch_drawing.c:12`、`app_boot_logo_liot.c:55`、`watch_player.c:302-419`。`boot logo` 的坐标按 `(240-100)/2=70`、`(320-60)/2=130` 推算，属**推断值**，实测可能因面板 `direction` 不同而交换宽高。）

判据：出现 `entering event loop` 即应用层初始化完成；缺 `board ext flash fs ready` 说明外部 Flash 没起来，播放器/录音机随后都会报 `unavailable`；缺 `boot logo shown` 但后续正常，说明 LCD 初始化与 LVGL 注册之间出了问题（logo 是裸写屏，早于 LVGL）。

## 附录 C：本文证据的复核方式

所有 `文件:行号` 均可用编辑器直接跳转核对。对"哪些文件进构建"这类结论，复核命令（PowerShell）：

```powershell
$mk = Get-Content examples\NT26FxDx_OpenKit\demo\src\demo_watch\Makefile -Raw
$listed = [regex]::Matches($mk,'apps/watch_ai_app[^\s\\]*\.c|framework/[^\s\\]*\.c') |
          ForEach-Object { $_.Value.Replace('/','\') } | Sort-Object -Unique
Get-ChildItem -Recurse -File examples\NT26FxDx_OpenKit\demo\src\demo_watch -Filter *.c |
  ForEach-Object { $_.FullName.Replace((Get-Location).Path+'\examples\NT26FxDx_OpenKit\demo\src\demo_watch\','') } |
  Where-Object { $listed -notcontains $_ }     # 输出 11 个未编译文件
```
