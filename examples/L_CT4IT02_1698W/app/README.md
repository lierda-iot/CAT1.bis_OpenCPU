# L_CT4IT02_1698W App 使用说明

更新时间：2026-12-31

本文是 `BUILD_MODE=app` 的对外使用入口。能力与证据总览见
[能力参考](../../../docs/product/capabilities.md)，各应用的使用细节见对应目录内的说明。
应用开关和默认值以工程 `config` 为准。切换 `-D` 开关默认仍用 `all` 完整重编；构建守卫仅对已审阅的
Board map 本地开关（`APP_BOARD_MAP_SETTINGS_ICON_EN`、`BOARD_MAP_MOTION`）和开机动画本地开关
（`BOOT_ASSET_TAG`、`BOOT_SPLASH_ASSET`、`BOOT_SPLASH_MODE_STATIC`）支持定向失效后增量构建。
其余开关、编译器/全局输入变化，或旧构建索引尚无逐宏索引时，守卫会 fail closed，请按提示使用 `all`。
头文件改动由生成的 `.d` 依赖触发，仅重编受影响对象。

## 1. 标准构建命令

默认硬件版本是 **V02**，匹配模组 `NT26F8D0`、底包 `F8D_A`：

```powershell
# Windows
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app
```

```bash
# Linux
make all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app
```

V02 使用默认值，**不需要再写** `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1`。
**V01 必须显式配置** `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，同时换模组和底包：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0 BUILD_MODE=app
```

Linux 把 `.\build.bat` 换成 `make`。标准命令只需四个短标识和硬件开关；更多应用开关建议用
环境变量设置，避免把很长的 `KEY=VALUE` 串拼到命令行里。

## 2. 应用开关

应用以 `y` 启用、`n` 关闭；下表是公开应用及系统入口，内部验证用应用不列入对外清单。

| 开关 | 应用 | 默认 |
| --- | --- | --- |
| `APP_WATCHFACE_EN` | 表盘 | `n` |
| `APP_BAJI_EN` | 吧唧 / 相册同步 | `y` |
| `APP_ATTITUDE_EN` | 体感 | `n` |
| `APP_SALARY_EN` | 计算器 | `n` |
| `APP_LOCATION_EN` | 定位页（一个开关同时挂载页面、服务和 GNSS 消费端） | `n` |
| `APP_MP3_EN` | MP3 音乐页 | `n` |
| `APP_POMODORO_EN` | 番茄钟 | `n` |
| `APP_QUIZ_EN` | 每日一问 | `n` |
| `APP_TETRIS_EN` | 俄罗斯方块 | `n` |
| `APP_MISS_EN` | Miss 消息（需同时 `LIOT_COMPONENT_EX_EN=y`；默认使用可编辑 UI overlay） | `n` |
| `APP_RECORD_CARD_EN` | 录音卡 | `y` |
| `APP_BOOT_SPLASH_EN` | 开机第一屏；模式由 `APP_BOOT_SPLASH_MODE=gif\|static` 选择 | `n` / `gif` |
| `APP_XIAOZHI_EN` | 小智 AI 语音对话 | `n` |
| `APP_SETTINGS_EN` | Settings 系统页（亮度、音量、电量、About；不计入应用数） | `y` |
| `APP_EXPLORE_EN` | Explore 抽屉入口（仅抽屉形态；地图形态自动关闭） | `y` |

默认 app 构建会编译吧唧、录音卡、Settings 和 Explore；上电先进入菜单，不因“只启用一个应用”
而跳过菜单。单应用和多应用使用同一条启动与菜单路径。

`APP_BOARD_MAP_SETTINGS_ICON_EN`（默认 `n`）只控制 Board map 右下角额外的 Settings 齿轮按钮；
默认不显示该图标，Board map 的 Settings 入口为 PWR KEY 区块。One-cell 抽屉中的 Settings 图标保持不变。

`factory-v02` 预设在此基础上默认启用 Board map 首页、30 帧 / 3 秒 Lierda 开机动画和 Opus 16 kHz 录音；
通用 app 默认仍是 One-cell 首页且 boot splash 默认关闭。发布配置见
`docs/store/app.factory.md` 与 `docs/factory-firmware-acceptance.md`，版本变更见 `changelog.md`。

`APP_WATCHFACE_EARTH_2015_EN` 默认 `y`，只选择表盘皮肤，必须与 `APP_WATCHFACE_EN=y` 同用，
本身不启用表盘。`APP_SALARY_EN=y` 与 `APP_MP3_EN=y` 会挂载共享 MP3 引擎和必要的第三方库，
不需要再手写旧 demo 侧的 MP3 开关。`APP_MP3_HEADLESS_EN` 是台架形态，不增加菜单入口。

## 3. 首页与菜单

`APP_MENU_HOME_DUAL_EN` 默认 `y`，在 app + Settings 构建中同时编入板卡地图与 1 宫格抽屉；
`APP_MENU_HOME_MAP` 选择初始首页（默认 `n` → 1 宫格，`y` → 地图）。双首页下 Settings 根页的
`Menu` 可选择首页，选择在离开 Settings 后生效。`APP_MENU_HOME_PERSIST_EN` 默认 `n`，为 `y`
且双首页有效时，首页选择才写入 NVM 文件 `menu_mode.cfg`。双首页只对 app + Settings 有效，其他构建自动退化为
单首页；地图首页只有 app 模式可用。

菜单成员按应用开关编译，当前公开应用的顺序为：

`表盘 → 吧唧 → 录音卡 → 体感 → 计算器 → 定位 → MP3 → 番茄钟 → 每日一问 → 俄罗斯方块 →
小智 → Explore → Miss`，Settings 作为系统入口单列。`APP_BOOT_SPLASH_EN` 是开机第一屏，不占菜单项；
Miss 还需 `LIOT_COMPONENT_EX_EN=y`，默认不启用。内部验证用入口不列入公开顺序。

`APP_EXPLORE_EN` 仅出现在抽屉形态，`APP_MENU_HOME_MAP=y` 的单地图构建不编译它。
`APP_MENU_ICON_BITMAP_EN`、`APP_MENU_AI_ROBOT_LABEL_EN`、`APP_MENU_DRAWER_CLOCK_EN` 和
`BOARD_MAP_MOTION` 只影响对应首页形态的显示，不增删应用入口。

## 4. 常用组合

```powershell
# 默认应用组合（V02）
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app

# 默认组合再加体感
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_ATTITUDE_EN=y

# 仅 MP3：关闭默认开启的应用，避免同时编译吧唧和录音卡
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_MP3_EN=y APP_BAJI_EN=n APP_RECORD_CARD_EN=n

# 地图初始首页
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_MENU_HOME_MAP=y APP_LOCATION_EN=y APP_ATTITUDE_EN=y APP_XIAOZHI_EN=y
```

Linux 把 `.\build.bat` 换成 `make`。如果至少没有一个有效 `APP_*_EN=y`，app 构建会直接失败；
`APP_WATCHFACE_EARTH_2015_EN` 不算启用应用。切换上述已审阅的本地显示开关可使用增量 `build`；
其他 `-D` 开关使用 `all` 完整重编。

## 5. 分应用说明

- [表盘](../app/src/app_baji/docs/store/app.watchface.md) ·
  [吧唧](../app/src/app_baji/docs/store/app.baji.md) ·
  [录音卡](../app/src/app_record_card/test/README.md)
- [体感](../app/src/app_attitude/docs/store/app.attitude.md) ·
  [计算器](../app/src/app_salary/docs/store/app.salary.md) ·
  [定位](../app/src/app_location/README.md)
- [MP3](../app/src/app_mp3/docs/demo_mp3.md) ·
  [番茄钟](../app/src/app_pomodoro/docs/pomodoro.md) ·
  [每日一问](../app/src/app_quiz/docs/quiz.md) ·
  [俄罗斯方块](../app/src/app_tetris/docs/tetris.md)
- [开机第一屏](../app/src/app_boot_splash/docs/boot_splash.md) ·
  [小智](../app/src/app_xiaozhi/docs/xiaozhi.md) ·

拼装和台架验证命令按各说明中的当前开关执行；历史日志和旧体积数字只用于溯源，不作为当前构建参数。
