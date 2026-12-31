# 工资计算器（app 模式）

更新时间：2026-12-24

工资计算器现在是 `BUILD_MODE=app` 下的应用，使用开关 `APP_SALARY_EN=y`。页面玩法、预期和
依赖以 [应用说明](docs/store/app.salary.md) 为准；本文只保留构建入口。

`APP_SALARY_EN=y` 会挂载共享 MP3 引擎并打开必要的第三方库，用于金币音效；它不会启用 MP3
播放器页面。需要播放器页面时另行开启 `APP_MP3_EN=y`。标准 app 构建（默认 V02）：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_SALARY_EN=y
```

Linux 把 `.\build.bat` 换成 `make`；V01 必须显式传
`MODEM=NT26F9D0 MODEMPKG=F9D_A LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`。
切换开关后使用 `all` 完整重编。详细行为变化以当前源码和[应用说明](docs/store/app.salary.md)
为准，旧 demo 入口不再适用。
