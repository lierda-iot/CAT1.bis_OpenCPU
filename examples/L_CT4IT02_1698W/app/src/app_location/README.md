# 定位与地名（app 模式）

更新时间：2026-12-24

定位页现在是 `BUILD_MODE=app` 下的应用，`APP_LOCATION_EN=y` 是单一产品开关：它同时挂载页面、
定位服务和 GNSS 消费端。`APP_LOCATION_EN` 不再联动旧 demo 入口。真实 GNSS 定位仍需要
`HWDEMO_GNSS_EN=y`；未开启时页面沿用源码中的 mock 坐标。页面玩法、依赖和预期以
[应用说明](docs/store/app.map.md) 为准。

标准 app 构建（默认 V02）：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_LOCATION_EN=y HWDEMO_GNSS_EN=y
```

Linux 把 `.\build.bat` 换成 `make`；V01 必须显式传
`MODEM=NT26F9D0 MODEMPKG=F9D_A LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`。
切换开关后使用 `all` 完整重编。旧 demo 的定位入口、headless 开关和 AGNSS 细节不属于当前
app 使用说明，若要核实原始定位链路请以当前源码与测试为准。
