# Miss UI 自定义源码

本目录是 `L_CT4IT02_1698W` 的 Miss UI 源码，**默认参与构建**。
它用于修改页面布局、样式、文字、图标和交互展示，适用于本工程的
target-LVGL 界面；GIF 表情播放默认开启。

## 启用与关闭

在正常可用的构建参数上使用：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A `
  LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1 BUILD_MODE=app `
  APP_MISS_EN=y LIOT_COMPONENT_EX_EN=y `
  LVGL_SCRSHOT_EN=y APP_BAJI_EN=n APP_SETTINGS_EN=n APP_EXPLORE_EN=n APP_RECORD_CARD_EN=n
```

V01 使用 `MODEM=NT26F9D0 MODEMPKG=F9D_A` 和
`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，其余参数不变。

- 源码 overlay 开关 `LIOT_COMPONENT_UI_OVERLAY_EN` 默认为 `y`，无需额外指定
  SDK 路径。不需要本目录参与编译时，显式传
  `LIOT_COMPONENT_UI_OVERLAY_EN=n`，会使用预编译 UI，应用行为不变。
- 首次开启或关闭时使用 `all`；开启后修改 UI 源，使用增量 `build`。
- 本目录由 `app_miss` 使用，不要覆盖 SDK 目录或公共 include 根。

## 可修改内容

- 入口和页面逻辑：`liot_sms_mqtt_bond_ui.c`。
- GIF 表情播放：`bond_gif_player.c` 及其头/资源。
- 文案、主题和资源：同目录下 `bond_strings.h`、`bond_ui_theme.h` 及其引用的
  字体、图标、背景等资源头。
- 当前支持的界面特性下，会编译 `liot_sms_mqtt_bond_ui.c` 和
  `bond_gif_player.c`。修改 `bond_app_icon.c` 或
  `liot_sms_mqtt_bond_ui_stubs.c` 不会生效。

## 范围边界

- 本目录只用于 UI 定制。Bond 的配对、发送、接收、profile、存储、网络和
  后台状态仍使用原有预编译实现，无需修改 Bond 源码。
- GIF 表情播放已包含在当前支持范围；语音不在当前支持范围，也不要在此修改
  Bond 协议或存储行为。

## 使用注意

- 显式设置为 `n` 时，修改本目录不会影响构建结果；重新启用后才能看到
  自定义界面。
- 自定义界面仍需保留现有的进入、退出和页面生命周期行为。
- 修改后请至少验证：菜单进入 Miss、返回菜单、Profile 和 More 页面能正常
  打开/关闭，GIF 表情可播放，且现有功能没有变化。
