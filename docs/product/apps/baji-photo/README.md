# 吧唧相册（baji-photo）

> 这是交付档案，不是聊天记录：三个月后你自己（或下一个 AI）看这一页就够。
> 校验：`python .agents/tools/product/archive.py --check`

<!-- meta
slug: baji-photo
title: 吧唧相册
date: 2026-11-25
branch: -
tag: baseline/20261219-integration
acceptance: -
shot: -
-->

## 一句话需求

用户（做这块表的团队）想要的是一块**能收到手机端推送照片并显示**的电子吧唧：
手机拍的照片/表情包，通过手表 App 推到表上，翻页看、能删、能绑定。

这一页是**按模板补的形状**，不是一次新交付：代码是厂商随 SDK 给的成品，之前没有任何档案页，
所以它的"需求"只有这一句概括，**没有用户原话**。

## 怎么做的

一个完整的产品页，不是 demo：`examples/L_CT4IT02_1698W/driver/src/lvgl/baji_photo/`，
**23 个文件 / 19,951 行**（`Get-Content` 逐文件量得，2026-11-25）：

| 文件 | 行数 | 干什么 |
| --- | --- | --- |
| `baji_photo_page.c` | 3,855 | 屏上那一页：列表、左右滑切换、控制条、删除确认框、同步状态 |
| `baji_photo_mqtt.c` | 5,003 | 手机端推送通道（显示请求 → 应答） |
| `baji_photo_http.c` | 4,644 | 拉图（厂商云） |
| `baji_photo_store.c` | 3,004 | 本地索引与文件管理 |
| `baji_photo_bind_ui.c` | 731 | 扫码绑定页 |
| `baji_photo_vpu_img.c` | 718 | 硬件解码（VPU） |
| `baji_gif_player.c` | 470 | GIF 播放 |
| `baji_photo_flash_img.c` | 321 | flash 里的内置图 |
| `baji_photo_config.h` | 325 | 容量与格式开关（见下） |
| `baji_photo_core_utils.c` / `diag.c` / `types.h` / `*_http.h` 等 | 880 | 工具、诊断、类型 |

- 入口：`baji_photo_page_enter(void)`（`baji_photo_page.h`）。
- 容量：内置 5 张 + 下载 20 张 = 上限 25 张（`BAJI_PHOTO_BUILTIN_COUNT` / `BAJI_PHOTO_DL_MAX`）。
- 格式：**默认只开 GIF**（`BAJI_PHOTO_ENABLE_GIF_SUPPORT=1`），JPEG / PNG 默认关
  （`..._JPEG_SUPPORT=0`、`..._PNG_SUPPORT=0`，PNG 还要求厂商后端就绪，默认也没有）。
- 挂载：`APP_BAJI_EN ?= y`（`config` 第 138 行），`Makefile:177` 变成 `-DAPP_BAJI_EN=1`；
  app 模式下"至少要有一个应用"的那条检查也把它算在内（`Makefile:199`）。

## 怎么证明它是对的

**没有验收单，没有屏图，也没有跑过 AT/日志的证据链。这一节只能是「未验证」。**

现有的只有三样，都不构成设备状态证据：

1. 上面的代码规模与配置（静态量得）；
2. `examples/L_CT4IT02_1698W/app/README.md` 里它的编译示例（谁和它互斥、怎么关掉它）；
3. `docs/reference/README.md:53` 记着现场日志名 `20260821_*_baji_*`、`2608201*_baji_photo_stuck.log`
   对应"吧唧图片卡住"——**日志名在，分析结论不在**，原因未定位。

要做成"完整产品"，缺的正是三张纸：一份验收单（四问）、一张屏图、一段 live 日志。

## 分支与版本

- 分支：原归档分支 `release/20261218` 已清理，其提交保留在 tag `baseline/20261219-integration`；本档案最初写于已清理的历史内部原型分支。
- 构建：`BUILD_MODE=app` + `APP_BAJI_EN=y`（默认值就是 `y`），其余按
  `app/README.md` 的示例组合；全关掉 `APP_*` 会让 `make` 直接报错。
- 它属于 "app 模式"，和 `demo` 模式的 `HWDEMO_*` 开关互不影响。

## 已知限制

- **没有任何上屏证据**：这一页的"能显示照片"来自代码读出来的结构，不是看到的画面。
- "吧唧图片卡住"这个现场症状**仍未定位**（只有日志名）。
- 默认格式只支持 GIF；JPEG/PNG 要改 `baji_photo_config.h` 的宏，且 PNG 需要厂商后端。
- 上限 25 张（5 内置 + 20 下载），满了之后的行为没有读过代码。
- 依赖厂商云与手机端协议：接口在 `baji_photo_http.c` 里，**仓库里没有协议文档**。
- 19,951 行里没有一行是可宿主测试的 core seam（纯逻辑都在 `store`/`mqtt` 里与硬件耦合），
  所以它不可能进 `host-test`——这是"厂商代码"和"我们自己的 demo"最大的差别。

## 下一步

1. 跑一次 app 模式闭环（`vibe.py`），抓到启动日志与一次翻页/删除，补 `acceptance` 与 `shot`。
2. 先把"卡住"那条现场日志分析掉，再谈加格式支持。
