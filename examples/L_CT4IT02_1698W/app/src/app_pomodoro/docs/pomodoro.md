# pomodoro — 番茄钟（L2 页面级）

![番茄钟主屏 360×360](pomodoro-360x360.png)

状态（2026-12-16）：**v3 界面、v4 入口修复、v5 运行安静模式均已完成并真机验证**。
离线证据：宿主 **59 Tests 0 Failures**、L0 静态
**123 pass，exit 0**、模拟器 5 个状态（ready/running/paused/menu/settings-edit）全部生成、
参考帧 `sim/snapshots/demo/pomodoro.ppm` 已重录并 `pomodoro matches pomodoro.ppm`；另手动
验证运行 4 s 后 Focus 徽标/提示收起、READY/PAUSED 保持显示。
真机：v4 入口修复用验证镜像（带 `AT+SCRSHOT`/`AT+TOUCH`/`AT+SWIPE`）烧到 V01 板 COM10，
入口/设置/Baji 回归通过；v5 已烧录并验证 Focus 4 s 隐藏、暂停/继续窗口重置、短休徽标保留。

板卡 V01（`NT26F9D0` / `F9D_A`）。

## 这一版改了什么（v2 → v3）

| 项 | v2（2026-12-02） | v3（2026-12-15） | 为什么 |
| --- | --- | --- | --- |
| 主屏信息 | 标题 `POMODORO`、阶段、状态、`ROUND r/C   DONE n`、下一段预告 | **只留**时间、阶段、状态、组内进度点、一行操作提示；标题/轮次文本/预告删除 | 小屏只留最重要的信息；标题、轮次与预告不增加首屏负担 |
| 设置入口 | 无 | **顶部三点菜单**（命中 100×40）+ 下滑快捷入口 | 本仓字库无可用齿轮字形，三点不需要新素材 |
| 设备上改配置 | 没有（只能改编译期默认） | **设置页**：Focus / Short break / Long break / Cycles / Brightness / Back | 5 项与 Back 构成固定设置结构；范围 1..60、1..10 |
| 亮度 | 固定 85 / 30 | **6 档 35..85**，默认 6（=85）；降亮 `max(10, full*30/85)` | 6 档即时；默认不变观感 |
| 文案 | 全大写 | **句首大写**（`Focus`/`Ready`/`Tap to start`） | 句首式；本仓 `record_card`/`mp3` 已是句首式 |
| 取值 | 1..99 分钟、1..8 轮 | **1..60 分钟、1..10 轮** | 与既有页面边界、设置范围一致 |
| 持久化 | byte 9 保留 0 | byte 9 = **亮度档**（旧记录 0 → 默认 6），version 仍 1 | 不换记录格式、不改 CRC 范围 |
| app 生命周期 | 进入后不还 PWRKEY、不挂上滑退出；后台会降亮/闪灯 | 进入注册、离开归还；两屏都挂 `page_shown`；**仅在当前屏**重绘/闪灯/降亮 | 设置页的按键、背光与退出都依赖这一层 |
| 输入桥 | `ui_input.c` 4 个槽已满 | 扩到 **8 个槽**（设置屏是第 5 个） | 每屏一个 bridge，现有应用不互相影响 |

## 现在有什么

**主屏**

- 阶段徽标：`Focus` / `Short break` / `Long break`，颜色青/绿/黄；圆环同色。
- 时间：48 px `mm:ss`；圆环按千分比走（0..1000）。
- 状态：`Ready` / `Running` / `Paused` / `Finished`；ARMED（复位确认）时显示 `Reset?`。
- 组内进度：`cycles` 个 8 px 圆点；实心 = 本组已完成的专注数，实心颜色随阶段；
  `cycles=1` 只有一个点，超过 10 不会画出更多点。
- 提示：一行主操作（见下表）；换相、设置手势不写进提示。
- 安静模式（v5）：进入/恢复 RUNNING 时，Focus 徽标与底部提示先显示 4 s；之后 Focus 隐藏、
  提示隐藏（Short/Long break 徽标保留）；READY/PAUSED/FINISHED/ARMED 全部显示；
  `Running`、时间、圆环、进度点、三点菜单始终显示。
- 三点菜单：顶部 3 个 8 px 圆点；命中区 `x 130..229, y 18..57`（100×40）。
- 时间条：默认值保持 25 / 5 / 15 / 4，可配范围 1..60 分钟 / 1..10 轮 / 1..6 档。

**设置页**（第二屏，一次建好长期复用）

- 标题 `Settings`；6 行 220×36（y=64..280）：`Focus`、`Short break`、`Long break`、
  `Cycles`、`Brightness`、`Back`；右侧值 `25 min`、`4`、`6/6` 等。
- 正常态：左右滑选行（6 行环绕），点按进入编辑；`Back` 选中的提示是 `Tap to go back`。
- 编辑态：底色变 `UI_COLOR_SURFACE_RAISED`、2 px accent 边框、值文字 accent；
  左右滑改值（夹在边界），点按确认；长按 PWRKEY / 下滑取消。
- 确认才写 16 B 记录（设置项的普通滑选/点按不写）；亮度在编辑时即时预览，
  取消/离开恢复当前配置的亮度。
- 设置页**不暂停、不重置**计时；新值只影响之后开始的阶段；READY 时当前阶段立即重算总长。
- 上滑离开 app；从设置页上滑离开后，下次进入仍从主屏开始。

## 输入

### 主屏

| 输入 | READY | RUNNING | PAUSED | FINISHED | ARMED（3 s 窗口） |
| --- | --- | --- | --- | --- | --- |
| PWRKEY 短按 / 点按 | 开始 | 暂停 | 继续 | 开始下一段 | **确认复位** |
| 点三点菜单 | 打开设置 | 打开设置 | 打开设置 | 打开设置 | 打开设置（清 ARMED） |
| 下滑 | 打开设置 | 打开设置 | 打开设置 | 打开设置 | 打开设置（清 ARMED） |
| PWRKEY 按住 2 s | 进入 ARMED | 进入 ARMED | 进入 ARMED | 进入 ARMED | 取消 |
| 向左滑 | 下一相 | 忽略（打日志） | 忽略（打日志） | 下一相 | 取消 |
| 向右滑 | 上一相 | 忽略（打日志） | 忽略（打日志） | 上一相 | 取消 |
| 上滑 | 交给 app 壳：离开应用 | 同左 | 同左 | 同左 | 同左 |
| 30 s 无输入 | 降亮 | 不降亮 | 降亮 | 降亮 | 不降亮 |
| 到点 | — | → FINISHED + 闪 3 次 | — | — | — |

### 设置页

| 输入 | 正常态 | 编辑态 |
| --- | --- | --- |
| 左滑 / 右滑 | 选中行 ±1（6 行环绕） | 值 +1 / −1（夹在范围边界） |
| 点按 / PWRKEY 短按 | 进入编辑（`Back`：退出） | **确认**：写回并退出编辑 |
| PWRKEY 按住 2 s | 退出设置页 | 取消本次编辑 |
| 下滑 | 退出设置页 | 取消本次编辑（留在本页） |
| 上滑 | 交给 app 壳：离开应用 | 同左 |

**按键归属（app 构建）**：进入番茄钟时注册 PWRKEY（长按 2 s 进入 ARMED），
`app_desc_t.leave` 里 `liot_pwrkey_callback_register(NULL)` 归还 shell 的原生长按关机；
demo/模拟器构建在启动时注册一次、不离开。页面不在当前屏时，计时继续（每 60 s 仍补写记录），
但不重绘、不闪灯、不降亮别人家的屏幕。

**ARMED** 是页面层叠加状态：只清一个布尔量，底下的 READY/RUNNING/PAUSED/FINISHED 照常存在。
ARMED 在到点、换相、3 s 超时、进入设置页时自动撤销。

## 文案（英文，句首大写）

| 条件 | 状态行 | 提示行 |
| --- | --- | --- |
| READY | `Ready` | `Tap to start` |
| RUNNING | `Running` | `Tap to pause  Hold to reset` |
| PAUSED | `Paused` | `Tap to resume  Hold to reset` |
| FINISHED（→ 短休） | `Finished` | `Tap to start short break` |
| FINISHED（→ 长休） | `Finished` | `Tap to start long break` |
| FINISHED（→ 专注） | `Finished` | `Tap to start focus` |
| ARMED | `Reset?` | `Tap to confirm` |

设置页提示：正常态两行 `Swipe to select` / `Tap to edit`（`Back` 时第一行 `Tap to go back`）；
编辑态 `Swipe to change` / `Tap to save`。同一概念固定一个说法（`Focus`、`Short break`、
`Long break`），单位小写（`25 min`）。

## 时间与刷新

- 状态机在 core：RUNNING 时存**绝对截止时刻** `deadline_ms`，剩余时间永远是 `deadline - now`
  的派生量；PAUSED/READY/FINISHED 存快照 `remain_ms`。
- 32 位毫秒 tick 会 49.7 天回绕，比较用签名差值；单相最长 60 分钟。
- 页面 100 ms 的 LVGL timer：`poll` 结算、排空按键/触摸队列、驱动闪灯与降亮、按需重绘。
  不新建任务/定时器；设置页只在输入时重绘。
- 完成只结算一次；只有「秒数 / 阶段 / 运行态 / 进度 / cycles / ARMED」变化时才碰 LVGL。
- 完成闪灯：配置亮度的 full 与 dim 之间 5 次翻转（200 ms 一次）；结束时回到 full。
  设置页和其他 app 期间不闪。
- 空闲降亮：30 s 无输入降亮，但 RUNNING / ARMED / 闪灯期间不降；第一次输入只提亮并消耗掉。
- 开机自动抓帧默认关；需要真机截图时加 `-DPOMODORO_SHOT_ON_BOOT=1`。

## 代码结构

| 文件 | 职责 |
| --- | --- |
| `pomodoro_core.h/.c` | 纯状态机：默认值/夹取、截止时刻、开始暂停、`poll` 结算、阶段推进、长休判定、换相、复位、**进度点**、**配置设置/步进**、**亮度阶梯**、`mm:ss`、16 B 记录的打包/校验。不包含 SDK/LVGL 头 |
| `pomodoro_ui_model.h/.c` | 纯文案：句首大写的阶段/状态/提示（不依赖 LVGL；日志仍用 core 的大写标签） |
| `pomodoro_settings.h/.c` | 设置屏：6 行布局、选择/编辑/确认/取消、亮度预览；确认后经 host 回调保存并刷新主屏 |
| `pomodoro_ui.c/.h` | 主屏：圆环/徽标/时间/状态/进度点/三点菜单、PWRKEY 与触摸队列、100 ms 时钟、闪灯、降亮、重绘判定、生命周期 |
| `pomodoro_store.h/.c` | 16 B 记录读/写命名 NVM 文件 `pomodoro.cfg`；开关关闭时编译成两个空函数 |
| `test/` | 59 个 Unity 用例（core + UI 文案 + 安静模式）+ 独立 Makefile；`tests/Makefile` 的 `MODULE_MAP` 已登记 `pomodoro` |

## 布局（2026-12-15 模拟器 `--dump-tree` 实测）

**主屏**（ready 状态）

| 元素 | 盒子（x,y,w,h） | 字体/颜色 |
| --- | --- | --- |
| 圆环 | 60,60,240,240，线宽 10，量程 0..1000 | 轨道 `UI_COLOR_RING_TRACK`，指示色随阶段 |
| 阶段徽标 | 105,81,150,26；标签 `Focus` 57,6,36,15（相对父） | Montserrat 12，深色字压在阶段色上 |
| `mm:ss` | 115,148,131,52 | Montserrat 48，`UI_COLOR_TEXT` |
| 状态 | `Ready` 158,216,44,16 | Montserrat 14；Running 青 / Paused 黄 / Ready 灰 / Finished 绿 / ARMED 红（`Reset?`） |
| 三点菜单 | 三个 8×8 圆点 162,34 / 176,34 / 190,34；命中区 130,18,100,40 | `UI_COLOR_MUTED` |
| 进度点 | 4 个点 155,254 / 169,254 / 183,254 / 197,254（`cycles=4`；隐藏 6 个） | 实心=阶段色，空心=`UI_COLOR_SURFACE_RAISED` |
| 提示 | `Tap to start` 139,310,82,16 | Montserrat 14，`UI_COLOR_MUTED`，`UI_LAYOUT_HINT_Y` |

**设置页**

| 元素 | 盒子（x,y,w,h） | 说明 |
| --- | --- | --- |
| 标题 | `Settings` 147,30,67,18 | Montserrat 16，`UI_COLOR_MUTED` |
| 6 行 | 70,64 / 100 / 136 / 172 / 208 / 244，各 220×36 | 选中行 accent 底；编辑态 raised 底 + 2 px accent 边框 |
| 行值 | 行内右对齐（如 `25 min` 159,10,49,16） | Montserrat 14；非选中 `UI_COLOR_MUTED_STRONG` |
| 两行提示 | 125,292,111,16 / 141,314,78,16 | Montserrat 14；随选择/编辑态切换 |

全部行都在 220×36 内；行区 y=64..280，距圆心最多 116 px，弦宽 ≥275 px；
两行提示在 y=330 处弦宽约 199 px，最长提示约 123 px。

## 编译、运行与测试

PC 模拟器：

```powershell
python sim\tools\build.py --feature demo
sim\build-demo\sim-demo.exe --headless --scene demo --demo pomodoro --frames 60 --dump-tree
sim\build-demo\sim-demo.exe --headless --scene demo --demo pomodoro --frames 90 --tap 180,38 --dump-tree
sim\build-demo\sim-demo.exe --headless --scene demo --demo pomodoro --frames 90 --pwrkey click --dump-tree
python sim\tools\demo_scene.py --check --demo pomodoro
```

宿主测试与静态门禁：

```powershell
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=pomodoro
python examples\L_CT4IT02_1698W\tests\autotest\run_autotest.py --level static
python .agents\skills\lsdk-new-feature\scripts\check_feature_wiring.py --feature pomodoro
```

固件（app 模式；2026-12-16 已按用户授权用 `flash.py` 烧录）：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app APP_POMODORO_EN=y
# 跨重启记忆再加 APP_POMODORO_PERSIST=y；无人值守 bench 再加 APP_POMODORO_BENCH=y
# V02 板：MODEM=NT26F8D0 MODEMPKG=F8D_A
```

`APP_POMODORO_EN` 是 app 模式开关（默认 n）；旧版 demo 的 `HWPOMODORO_*` 名字已不适用。
改 `-D` 开关必须用 `all`；只改 `.c` 时可用 `build` 增量。`APP_POMODORO_BENCH=y` 会打印
`bench only` 警告，且每相 2 分钟、开机按一次“点按”的语义自启，只用于无人值守日志验收。

## 持久化（可选，默认关）

- 开关：`APP_POMODORO_PERSIST ?= n`（`config`），编译成 `-DPOMODORO_PERSIST=0|1`。
- 介质：命名客户 NVM 文件 `pomodoro.cfg`（`liot_nvm_fwrite/fread`），不碰保留分区 0..512。
- 记录 16 B：`magic/version/phase/run_hint/cycles/focus_min/short_min/long_min/brightness/
  completed(u16)/remain_sec(u16)/crc16`。version 仍为 1；旧记录的 brightness=0 读成默认 6。
- 恢复语义：READY / PAUSED / FINISHED，绝不 RUNNING；运行中掉电回来是暂停在该处。
- 写入时机：换相、暂停、复位、跳过、到点、**设置确认**，以及运行中每 60 s 一次补写。
  设置页的选行/改值不写；只有确认才写一条 16 B。
- 关闭时：页面不调用 store（`#if` 编译掉），模拟器也不需要 NVM 桩。

## 证据（2026-12-15 代码/离线；2026-12-16 真机烧录补充）

| 项 | 结果 |
| --- | --- |
| 宿主测试 | **59 Tests 0 Failures 0 Ignored**，`host-test MODULE=pomodoro` |
| L0 静态门禁 | **123 pass，exit 0**（`run_autotest.py --level static`；含 `l0_pomodoro_switch_and_mount`、`list-tests`==`RUN_TEST`、`README` 存在） |
| 接线检查 | `check_feature_wiring --feature pomodoro`：**10 项，失败 0** |
| 模拟器构建 | `build.py --feature demo` 退出 0，310 个源文件编入 |
| 模拟器页面树 | ready：`25:00` / `Ready` / `Tap to start` / 4 个进度点 / 三点菜单；pwrkey click：`Running`；tap 菜单：`Settings`；下滑 + 点按：`Tap to save` |
| 页面产物 | `page_artifacts.py --page pomodoro --no-build`：ready/running/paused/menu/settings-edit 5 个状态全部 `ok`，failed_shots=0 |
| 参考帧 | `sim/snapshots/demo/pomodoro.ppm` 已重录：388,815 B，frame 60，两次渲染逐字节一致；`demo_scene.py --check` 中 `pomodoro matches pomodoro.ppm` 通过 |
| 固件构建 | app 模式 `APP_POMODORO_EN=y`：最终代码全量 `all` 退出 0（820.6 s）；FLASH 718,584 B / 4,768 KB（14.72%），RAM 31 KB / 2 MB（1.51%）；`_01.binpkg` 3,128,960 B |
| 真机烧录 | 2026-12-16 `flash.py ... --at-port COM10 --verify --post-check` exit 0（61.0 s）；verify 层 1/2/3、ATI/AT+CGMR、post-check PASS；模块重启后 COM10 AT 正常；未用 `--erase`；boot 日志 0 B（`logLevel=0`）；交互 **NOT RUN** |

已知评测项：`judge.py --page pomodoro` 报 5 个 `track_contrast` 失败（圆环轨道色与背景约 1.07–1.08，阈值 1.5）；
轨道色与阈值本轮未改。全量 `demo_scene.py --check` 还因 `audio_meter`/`ui_kit` 的既有像素差异退出 1，
`pomodoro matches pomodoro.ppm` 本身通过。

**没有做的验证**：真机触摸与长按手感、设置页三点命中、亮度实际观感、应用运行日志、堆占用、
25 分钟真实等待、中文界面（NOT DONE）。模拟器只证明布局与输入映射，不证明硬件时序或显示效果。

## 历史真机记录（v1/v2，不是本轮结果）

v1（2026-11-30）曾烧录并目视确认短按/长按/左滑/点按；v2（2026-12-02）用 bench 档
（2 分钟相 + 开机自启）与串口日志确认倒计时准点、完成只记一次、FINISHED 与下一段推导、
背光 3 闪、空闲降亮、掉电恢复（绝不 RUNNING、60 s 补写）。当时的代码在 demo 树、开关名是
`HWPOMODORO_EN/PERSIST/BENCH`；2026-12-11 迁到 `app/src/app_pomodoro`（commit `6fbab5c7`），
现在是 `APP_POMODORO_*` + `BUILD_MODE=app`。当时未验证的触摸/长按观感、25 分钟真实路径
现在仍未验证。板上 NVM 里可能仍有 2026-12-02 的 bench 记录（2 分钟配置、`completed=3`）；
默认 `PERSIST=n` 会忽略它，若开 `PERSIST=y` 需先烧一次 bench 镜像或让下一次正常写入覆盖。

## 设计取舍

- **FINISHED 停在原地**：自动开始会让离开座位的人“休息时间被偷走”；Pomatez 的自动开始也是
  默认关的选项。
- **设置页不暂停/不重置计时**：不打断正在专注的人；新值只影响下一段。
- **跳过/换相不计分**：否则连滑 4 次就能拿长休；点阵从完成计数派生，不另设计数器。
- **复位要两步**：长按进入 3 s 窗口，点按确认、长按取消；到点、换相、进设置页自动撤销。
- **降亮只在非运行态**：RUNNING 时用户在看剩余时间；降亮后第一次输入只提亮。
- **提醒只用背光**：板无蜂鸣器；声音要走 ES8375，与音频 demo/MP3/睡眠互斥。
- **智能休息（1/5 规则）本轮不做**（用户 2026-12-15 决定）。
- **设置入口用三点而不是齿轮**：字库没有可用齿轮字形（`ui/ui_widgets.h:95-96`）。
- **不采用整屏状态底色**：保留深色底 + 阶段色环/徽标/点阵，和其他 app 一致。

## 边界（NOT RUN / 未验证，别当成已验证）

- **真机烧录**：**PASS**（2026-12-16，flash.py）。
- **已知入口故障（2026-12-16）**：用户点击抽屉里的 Pomodoro 图标无法进入；模拟器已复现
  drawer overlay 延迟删除与 `lv_scr_load_anim(..., auto_del=true)` 同步删屏的 use-after-free。
  **已修复**：入口改为 `auto_del=false`（只改 pomodoro 入口一行，未改共享抽屉）；验证镜像
  已烧录，真机 AT+TOUCH 进入主屏/打开设置通过。当前板运行的是
  带 AT 抓屏/触摸的验证镜像。
- **真机交互与日志**：触摸/长按、设置三点命中、亮度观感、离开 app 后长按关机归还、`[pomodoro]`
运行日志：**NOT RUN**（当前镜像无 AT+TOUCH，`logLevel=0`，需要板前操作或带日志的验证镜像）。
- **25 分钟真实路径**：**NOT RUN**（v2 bench 用 2 分钟跑同一份状态机）。
- **堆/栈/帧率/功耗/面板色差**：**未测**；本轮没有新增堆采样，只做了静态对象预算。
- NVM 写寿命、FOTA 后 `pomodoro.cfg` 是否保留：**未测 / 未查**。
- 中文界面：**NOT DONE**。
- 触摸控制器 `chip_id=0x0` 的告警长期可靠性：**未测**。
