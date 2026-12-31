---
id: app.factory
name: 出厂演示固件
summary: 整机默认固件：电子吧唧、录音、姿态、定位、小智、Explore 与设置。
category: 其它
tags: 整机固件, 默认桌面, 电子吧唧, 录音, 小智, 定位
publisher: Lierda
---

# 出厂演示固件

## 玩法
1. 上电先播放 30 帧 / 3 秒 Lierda 开机动画（字母从左到右依次高亮），随后进入 Board map 首页。点击板卡地图上的 LCD、ES8375+Speaker、GNSS、3-Axis、NANO SIM 和 PWR KEY，可分别进入 Photos（电子吧唧）、Recorder、Location、Attitude、Ai-Robot（小智语音）和 Settings。
2. 在 Settings → Menu 可切换到 One-cell 首页。One-cell 顶部显示时间，入口顺序为 Photos、Recorder、Attitude、Location、Ai-Robot、Explore、Settings。
3. Photos 浏览外挂 Flash 图库，支持左右切换和自动轮播；联网绑定后可接收同步图片。
4. Recorder 支持录音、回放和删除，删除需二次确认；默认模式为 OPUS 16K / 5M。Attitude 显示水平仪与三轴加速度读数。
5. Location 显示定位状态与经纬度；联网后可点 Locate 反查中文地名。Ai-Robot 进入语音助手，首次使用时在屏幕显示激活码并按提示激活。Explore 显示项目 GitHub 二维码。Settings 可调整亮度、音量（默认 70%），查看电量和 About。

## 预期
上电后先播放 Lierda 开机动画，再进入 Board map；上述入口应打开对应页面。真实 GNSS 定位需在室外并接好天线。Settings → Menu 可切换到 One-cell 的七入口首页；Settings 显示 Menu、亮度、音量、电池和 About。

## 依赖
360×360 触摸屏、ES8375 音频与麦克风/扬声器、SC7A20H 加速度计、GNSS 天线、外挂 Flash 图库、SIM 数据网络。电子吧唧同步、定位地名反查和小智语音需要联网；小智与 Recorder 共用音频，需先后使用。

## 适合
需要开机即用的整机演示固件，或在此基础上进行二次开发。

## 备注
Explore 只在 One-cell 首页抽屉提供，Settings 可从 Board map 的 PWR KEY 区块进入；额外的 Settings 齿轮图标默认关闭。Board map 与 One-cell 可通过 Settings → Menu 切换。
