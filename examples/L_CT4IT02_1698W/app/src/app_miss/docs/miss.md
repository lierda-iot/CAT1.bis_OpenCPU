# app_miss

`app_miss` 是目标仓的普通 `app_desc_t` 应用，提供 Miss 消息的页面入口：消息预览、配对、发送和个人资料。它复用目标仓的 LVGL 生命周期与显示所有者，不另起 UI 任务。

## 启用

- `APP_MISS_EN=y`：编译 `app_miss` 并加入应用菜单，默认 `n`。纯 board-map 构建会被 Makefile 拒绝；双 home 构建通过抽屉进入。
- `LIOT_COMPONENT_EX_EN=y`：使用预编译的 Miss 组件 SDK。
- `LIOT_BOND_UI_BACKEND=target_lvgl`：Miss UI 使用目标仓的 LVGL 生命周期。
- `LIOT_BOND_UI_EXPLICIT_ENTRIES=1`：在目标 LVGL 上显示页内入口。

## 交互

- 菜单点击 Miss 进入页面；目标仓的 swipe-up 退出，回到菜单。
- Send 页显示 More 按钮，点击打开 More 抽屉。
- Pair 页在顶部显示 My Profile 按钮，点击打开资料编辑；进入输入码、确认等后续步骤时按钮隐藏。
- Miss 右滑只关闭页面内的 overlay/drawer 或取消配对，不退出目标仓页面。`home_request_close` 在目标适配器中为空操作。
- 不使用 PWRKEY，不注册物理按键。

## 配置

- 默认使用测试 broker 与 `AUTO` device id，进入真实 Pair/broker 流程；可用 `APP_MISS_BROKER_HOST`、`APP_MISS_BROKER_PORT`、`APP_MISS_DEVICE_ID` 覆盖；host 留空时回到离线预览。其它可选覆盖见 `app_miss_options.mk`。
- 默认开启浅色照片背景（`LIOT_BOND_BG_PHOTO=1`、`LIOT_BOND_BG_PHOTO_DARK=0`）。
- 当前不支持系统通知、语音和 Album 共享会话；GIF 表情播放默认开启；不支持的能力返回 `LIOT_ERR_NOT_SUPPORTED`。
- 目标首版保持既有 profile 约束；GIF 属于默认支持范围，不作为开启 voice 或修改 Bond 协议/存储的入口。

## 构建

- 需要 `LIOT_COMPONENT_EX_EN=y` 和 `APP_MISS_EN=y`。
- 默认组件 SDK 位于 `components/thirdparty/liot_component_ex`，无需传 `LIOT_COMPONENT_SDK_DIR`；安装到其他位置时再显式覆盖。
- 同一 SDK 支持 `L_CT4IT02_1698W` 的 V01（`F9D_A`）与 V02（`F8D_A`），使用 gcc 10.2.1 与 target LVGL 8.3.10 ABI；`sdk.mk` 会校验 PROJECT/MODEMPKG，其他板型需另建兼容 profile。
- 目标仓常规构建只编译 `app_miss.c` 和 `miss_platform.c`，Miss/Bond 的运行库来自二进制 SDK；安装目录只包含公开头与静态库，无 `.c/.o`。

### UI 源码 overlay（可选）

`LIOT_COMPONENT_UI_OVERLAY_EN` 默认 `y`，使用本目录的可编辑 Miss UI 源码：

- 默认源码目录为 `examples/L_CT4IT02_1698W/app/src/app_miss/ui`；也可通过 `LIOT_COMPONENT_UI_OVERLAY_DIR` 指定。
- 显式设为 `n` 时使用预编译 UI；切换开关时用 `all` 重新构建，启用后改 UI 源用增量 `build`。
- 只替换 UI 编译单元（含默认开启的 `bond_gif_player.c`），不修改安装的 SDK 库，也不编译/开放 Bond runtime 源码。
- 详细启用命令、可编辑文件和固定 profile 范围见 `examples/L_CT4IT02_1698W/app/src/app_miss/ui/README_UI_OVERLAY.md`。
