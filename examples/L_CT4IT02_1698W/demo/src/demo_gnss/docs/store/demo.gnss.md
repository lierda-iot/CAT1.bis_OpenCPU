---
id: demo.gnss
name: GNSS 定位
summary: GNSS 搜星与定位信息打印。
category: 网络与定位
tags: 定位, 搜星, 串口日志
publisher: Lierda
---

# GNSS 定位

## 玩法
1. 以 `HWDEMO_GNSS_EN=y` 编译并烧录 demo 固件。
2. 将 GNSS 天线朝上放置在室外或窗边，上电后自动启动 GNSS 服务。
3. 串口观察 `[gnss-cc1161w]` 日志：启动信息、约每 10 s 一次的 NMEA 行数统计，以及 `GGA`/`RMC`/`GSV`/`GSA` 解析输出。
4. 收到有效定位时查看 `GGA` 中的 `fix`、卫星数与经纬度；静默时可看源码输出的原始字节采样和 RX 引脚电平。

## 预期
未实测（本轮未上板）：按源码与现有说明，上电后应看到 `[gnss-cc1161w]` 启动与 UART2/NMEA 统计日志，周期打印回调数、字节数和 NMEA 行数；收到有效定位时 `GGA` 可能显示 `fix=1` 与卫星数，室内或信号不佳时可能只有 `fix=0` 的解析输出。

## 依赖
编译开关 `HWDEMO_GNSS_EN=y`。外设依赖：CC1161W GNSS 模组、UART2（115200 8N1）与天线，模组电源由 GPIO25/27 控制；有效定位需要室外或窗边环境。

## 适合
用于验证 CC1161W 的 UART/NMEA 链路与定位日志输出；二次开发可复用 GNSS 服务的定位/卫星查询和 AGNSS 辅助数据接口。

## 备注
技术说明见 [GNSS 示例说明](../demo_gnss.md)。
