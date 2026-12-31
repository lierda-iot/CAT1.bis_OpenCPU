# boot_splash

开机显示的唯一入口：在 360×360 GC9B72 面板上播放 GIF，或显示一张静态整帧。
GIF 与静态共用同一块面板初始化、同一套矩形/分带逻辑、同一个日志前缀。

启动素材不注册菜单项、不占用 `APP_ENABLED_COUNT`。如果同时编译了其他应用或
Settings，GIF 只播一轮（并有 3.5 s 硬上限），随后交给现有菜单/首页；如果整个
固件只有开机素材（没有其他应用或 Settings），GIF 会持续循环、静态整帧会保持
在面板上，作为独立开机展示运行。

## 开关与素材

| 变量 | 取值 | 默认 | 说明 |
| --- | --- | --- | --- |
| `APP_BOOT_SPLASH_EN` | `y` / `n`（也接受 `1` / `0`） | `n` | 总开关 |
| `APP_BOOT_SPLASH_MODE` | `gif` / `static` | `gif` | 只在总开关为 `y` 时生效 |
| `BOOT_SPLASH_ASSET` | 文件路径 | 空 | GIF 模式填 `.gif`；静态模式填 360×360 小端 RGB565 整帧（259200 B） |
| `BOOT_ASSET_TAG` | 字符串 | `default` | 证据 tag，建议填素材文件 SHA256 |

旧版 boot / LCD logo 开关已删除；旧的单独 `BOOT_ONLY` 菜单/持续展示开关也已
不再需要——是否单次播放由是否存在其他应用/设置页面决定。

默认 GIF 为 `assets/lierda_boot_360x360_30f.gif`（360×360、30 帧、3.00 s、
394,837 B），由历史 640×360 源动画等比缩放、居中留边并压缩色调板得到；30 帧和
100 ms/帧节奏都保留。源动画与旧版 Lierda GIF 不再保留在发布素材目录。
`assets/nordic_logo_360.gif` 作为厂商备选 GIF 保留，通过 `BOOT_SPLASH_ASSET`
显式指定即可使用；空的 `BOOT_SPLASH_ASSET` 在 GIF 模式下就是上面的 30 帧默认图。
静态模式默认使用 `assets/lierda_logo_360x360.rgb565`（259,200 B 整帧）。

## 快速使用

```powershell
# 默认：播放轻量 Lierda GIF（此工具禁用其他应用，因此会持续循环展示）
python tools/flashtools/flash_cli/logo_show.py --stage flash

# 静态：显示默认整帧
python tools/flashtools/flash_cli/logo_show.py --kind static --stage flash

# 自定义 GIF / PNG / BMP / PPM（自动判断形态）
python tools/flashtools/flash_cli/logo_show.py .\my.gif --stage flash
python tools/flashtools/flash_cli/logo_show.py .\my.png --stage flash
```

只编译不上板时把 `--stage flash` 换成 `--stage build`。

手工构建：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_BOOT_SPLASH_EN=y
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_BOOT_SPLASH_EN=y APP_BOOT_SPLASH_MODE=static
```

以上是默认 V02 命令，不需要再写 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1`。V01 必须显式传
`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，并使用 `MODEM=NT26F9D0 MODEMPKG=F9D_A`。

## 换默认静态图

源图会被转成 100×60 RGB565，再按 3 倍最近邻放大成 300×180，居中贴在白色
360×360 画布上，最终写成 259200 B 的 `.rgb565`：

```powershell
python tools/flashtools/flash_cli/logo_asset.py .\my_logo.png --out examples/L_CT4IT02_1698W/app/src/app_boot_splash/assets/lierda_logo_360x360.rgb565
python tools/flashtools/flash_cli/logo_asset.py --check
```

换完重编即可；固件里没有缩放/居中代码。

## 日志

前缀统一为 `[boot-splash]`。

静态：

```text
[boot-splash] demo start mode=static
[boot-splash] lcd ready 360x360
[boot-splash] mode=static frame=360x360 bytes=259200
[boot-splash] painted=1 bytes=259200 err=0
[boot-splash] timing boot=... lcd=... paint=... fade=...
```

GIF：

```text
[boot-splash] demo start mode=gif
[boot-splash] lcd ready 360x360
[boot-splash] asset=... bytes
[boot-splash] gif=360x360 canvas=259200B
[boot-splash] offset=(0,0) end=(359,359)
[boot-splash] loop=1 frames=30 elapsed=... write_err=0
[boot-splash] stop reason=complete loops=1 elapsed_ms=...
[boot-splash] playback stopped
[boot-splash] handoff modes=gif
```

有其他应用时，GIF 在首轮完成或 3.5 s 到点时停止并打印 `stop reason=complete`
或 `stop reason=deadline`，随后返回应用壳；写屏/解码错误会提前返回并打印对应
原因。只有开机素材时不会停止，因此没有 `stop reason`/`handoff`，日志表现为
持续递增的 `loop=N`。较长播放时，2 秒后会重印一次汇总，绕开 USB 重枚举丢启动
日志的问题。

## 文件

| 文件 | 职责 |
| --- | --- |
| `boot_splash.c` | 选形态、起步等待、静态四步、单次/独立模式与 idle |
| `app_boot_splash.h` | 启动素材与诊断 API 的声明 |
| `boot_splash_core.h` | 矩形/居中/整帧/分带/GIF 节奏/背光，宿主可测 |
| `boot_splash_panel.c/.h` | 唯一面板层：初始化、矩形写、Flash 整帧 bounce、白底、背光、refresh |
| `boot_splash_gif.c/.h` | GIF 解码与播放（仅 gif 模式编译） |
| `boot_splash_asset.c` | 一条 `.incbin`，按模式嵌入默认 GIF 或整帧 |
| `assets/` | 轻量默认 GIF、Nordic GIF、默认静态整帧与源 Logo |
| `test/` | 宿主 Unity 测试 |
| `docs/` | 本文件 |

## 边界

- 不依赖 LVGL、AT、触摸；面板初始化只在这里做一次。
- 不注册 Boot Splash 菜单项；不能通过菜单进入或重播开机动画。
- `HWDEMO_SLEEP_EN=y` 与开机显示互斥（构建期报错），两者都要独占面板。
- 静态整帧必须是 259200 B；尺寸不符时启动日志打印
  `asset size=... expected=259200` 并放弃上屏。
- GIF 画布任一边超过 360 会被拒绝；非全幅 GIF 先铺整屏白。
- 写屏失败静态会中止并打印 `paint failed`；有其他应用时 GIF 会快速退出，独立
  展示模式只计数、不中断循环。

## 测试

```powershell
# 宿主 core 测试（16 例）
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=splash

# L0/L2 等无需硬件的门禁
python examples\L_CT4IT02_1698W\tests\autotest\run_autotest.py --level static
```
