# MP3 播放器（app 模式）

更新时间：2026-12-24

当前代码把 MP3 播放器作为 **app 模式应用**挂载，不再通过 demo 模式的旧开关编译。
流式解码引擎、内嵌音源和封面资源仍与历史 demo 共用；下文只描述当前有效入口。

## 1. 编译开关

- `APP_MP3_EN=y`：在产品菜单中编译播放器页并挂载 MP3 引擎。
- `APP_MP3_HEADLESS_EN=y`：只挂载引擎与音频预初始化，不创建页面、不增加菜单入口；
  当前源码不会自动调用起播，适合台架测量或二次开发。
- 两个开关都只在 `BUILD_MODE=app` 生效。`APP_SALARY_EN=y` 也会挂载共享 MP3 引擎，
  但不会启用播放器页面。
- `APP_MP3_EN=y` 或 `APP_MP3_HEADLESS_EN=y` 会打开 `BUILD_THPART_MP3_ENABLE` 等所需依赖，
  不需要再手写内部引擎开关。

## 2. 构建

标准 app 构建（默认 V02）再加需要的开关：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_MP3_EN=y
```

无屏引擎：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_MP3_HEADLESS_EN=y
```

Linux 把 `.\build.bat` 换成 `make`。V02 使用默认值，不写硬件变量；V01 必须显式传
`MODEM=NT26F9D0 MODEMPKG=F9D_A LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`。
切换 `APP_*` 开关后使用 `all` 完整重编。

## 3. 行为与证据

- 页面形态提供封面、曲名、播放/暂停和进度；页面加载后播放内嵌曲目。
  详细玩法和预期见 [app.mp3](store/app.mp3.md)。
- 无屏形态只挂载引擎；是否出声需要上板或二次开发确认，见
  [app.mp3_headless](store/app.mp3_headless.md)。
- 共享引擎做流式解码、4 KB chunk 缓冲和 0–100 → 0–70 音量映射；
  `AT+MP3VOL=<0-100>` / `AT+MP3VOL?` 读写音量（默认 20）。
- 音频输出依赖 ES8375 与扬声器；同一时间只能有一个应用占用音频。页面形态需要 360×360
  圆屏与触摸。无网络依赖。

## 4. 资源与测试

- 内嵌音源、封面和转换后的 RGB565 位于本目录；`demo_mp3_resources.c` 通过 `.incbin`
  引用资源，替换音源后需删除旧的资源对象文件再编译。
- 宿主机测试入口见 [test/README.md](../test/README.md)；`make -C examples/L_CT4IT02_1698W/tests host-test MODULE=mp3`。
- 历史 demo 日志只用于追溯解码链路，不能当作当前 app 构建的开关说明。
