# 模拟器使用说明：在 PC 上把 360×360 手表界面跑起来

> 适用：本机 Windows（命令按 `cmd`/PowerShell 写；Linux 把 `\` 换成 `/` 即可）。
> 目标：改完一行代码，**几秒内**在 PC 上看见同一块 360×360 圆屏画出来的样子。
> 最后核对：2026-11-30（此时模拟器默认开窗、窗口是圆玻璃、demo 门禁 27 项）。
> 本文只讲"怎么用"；选项全表、每个门禁守什么、设备抓帧链路都在 `../README.md`。

## 0. 一句话版本

```bat
cd examples\L_CT4IT02_1698W\sim
python tools\run.py          :: 编译 + 开窗，看产品自己的启动页；关窗（或 ESC / q）才退出
```

没有显示器的机器、或者只想让门禁跑一遍：

```bat
python tools\run.py --check  :: 不开窗，跑场景 + 基线 + 尺寸三关
```

## 1. 前置条件

| 需要什么 | 怎么确认 | 说明 |
| --- | --- | --- |
| Python 3.10+ | `python --version` | 所有工具都是 Python 脚本 |
| 一个 C 编译器 | `gcc --version` | `gcc` 要在 PATH 里，或设环境变量 `CC` 指向它；两样都没有时 `build.py` 报 `no gcc on PATH and CC is not set`。本机实测是 MSYS2 的 gcc 14.2.0 |
| SDL2（只有开窗需要） | 首次 `python tools\run.py` 自动准备 | 压缩包随仓库：`tools\sdl2\sdl2-2.32.10-1-win64.zip`（2.67 MiB）；`run.py` 发现 `third_party\sdl2` 不在就解出来，不联网、不用手工步骤 |
| 显示器 | —— | 纯 CI 没有显示器也能跑，见 §7 |

没有 SDL2 也能编：`build.py` 会退化成无窗后端（摘要行 `backend=headless-only`，并提示
`[sim] SDL2 not found: tools/run.py prepares it (tools/sdl2/*.zip, then the network); or run tools/fetch_sdl2.py / build.py --fetch-sdl`），
但那样**看不到窗口**，只能跑 `--headless`。`--feature demo` 的构建更硬：它直接报错要求先有 SDL2。

**首次要做什么：什么都不用做。** clone 后第一次开窗（或跑 demo）：

```bat
cd examples\L_CT4IT02_1698W\sim
python tools\run.py            :: 第一次会自动解 SDL2（仓库自带 zip）→ 编 → 开窗
```

`run.py` 在要开窗（或要编 demo 页）时调 `fetch_sdl2.ensure_sdl2()`：

1. `third_party\sdl2` 已经有那三样（`include\SDL2\SDL.h`、`lib\`、`bin\SDL2.dll`）→ 什么都不做；
2. 否则从仓库的 `tools\sdl2\sdl2-2.32.10-1-win64.zip` 解到 `third_party\sdl2`（Python 自带
   `zipfile`，**不联网**）：`[sdl2] unpacked tools/sdl2/sdl2-2.32.10-1-win64.zip -> third_party/sdl2 (99 files, no network)`；
3. zip 也不在（例如只拷了 sim 目录）→ 联网：MSYS2 包优先，失败退 libsdl.org 的开发包；
4. 都不行 → 开窗这一步给出提示并退出 2；`--headless` 仍能跑。

取到之后不用改任何配置：`build.py` 看到 `third_party\sdl2` 就把窗口后端链上，并把
`SDL2.dll` 复制到 exe 旁边（`build\SDL2.dll`），不需要自己装进系统、也不需要改 PATH。
**删掉 `third_party\sdl2` 就回到无头构建；再跑一次 `run.py` 它会从 zip 再解出来。**
只是跑门禁/CI（`--check`、`--headless`、直接 `build.py`）不触发准备、不联网；
`build.py --fetch-sdl` 可以显式打开。


## 2. 日常命令

| 想干什么 | 命令 | 花多久 |
| --- | --- | --- |
| 看产品界面 | `python tools\run.py` | 增量编译 2–6 s + 开窗 |
| 看某一块屏 | `python tools\run.py --screen salary` | 同上 |
| 看某个 demo 页 | `python tools\run.py --demo ui_kit` | 首次要编 demo 版（约 90 s），之后 2–6 s |
| 放大看细节 | `python tools\run.py --scale 2` | —— |
| 固定时长（演示/长跑） | `python tools\run.py --duration 600` | 十分钟或关窗，先到者为准 |
| 不开窗自检 | `python tools\run.py --check` | 20–30 s |

`--screen` 可选 `time`、`baji`、`attuition`、`salary`、`positioning`、`mp3`；
`--demo` 可选 `progress_bar`、`ui_kit`、`pomodoro`。随时用 `python tools\run.py --list` 查。

## 3. 窗口里能做什么

- **鼠标是手指，但只有绑定触摸的页面响应它**：demo 页（`--demo`）把点按和拖动都变成真实触摸事件（`ui_touch.c` 的队列 → 滑动判据 → 页面回调），表盘那几个屏没有手势处理，鼠标在上面没有效果。
- **demo 页默认不会自己翻页**：开场那趟"巡演"只在 `--headless` 时跑（无人值守抓图要每页留一张）；开窗跑时停在 `1/3`，等你点或甩。想再看巡演加 `--tour`，脚本里要关就 `--no-tour`。
- **← / →**：按菜单环切屏（`app` / `watch` 场景，默认那次运行就是）。
- **ESC / q / 点窗口的 ×**：结束运行。窗口**不会自己关**——这是 2026-11-30 起的默认行为；
  此前它渲染 3 帧就退出，窗口只存在 1.3 秒，"跑起来了但没看见"就是这么来的。
- **三个场景三套操作**（开窗时会打一行提示，说的就是这件事）：产品页 `←/→`；demo 页**快甩**（40 px 要在 600 ms 内）；验证页（`--scene sim`）没有导航。
- **窗口是圆的**：按面板 `shape=round` 用 60 段扇形贴到内切圆，四角留黑，和 360×360 圆屏一致；
  标题栏写着尺寸、形状、倍率，例如 `L_CT4IT02_1698W simulator 360x360 round x1`。

开窗时固定打两行，出问题时先看它们：

```text
[sim] window 360x360 scale 1 - close it to end the run
[sim] window closed after 137 frame(s)
```

如果出现 `[sim] round glass unsupported by this renderer (...)`，说明这台机器的渲染器
不支持几何绘制，窗口退回方框——**这是呈现层的降级，不是页面画错了**。

## 4. 不进窗口，也要"看见"

```bat
:: 最后一帧 = 面板帧缓冲，逐字节可复现（和基线比的就是它）
build\sim.exe --headless --frames 60 --snapshot out\a.ppm

:: 或者走设备 SHOT 日志那条路径（和真机自拍同一套解码）
build\sim.exe --headless --scene ui --frames 60 --emit-shot out\shot.txt
python ..\..\..\tools\flashtools\flash_cli\shot.py --log out\shot.txt --out out\shot.png
```

`out\*.ppm` 是二进制 PPM（P6），一行 Python 就能转 PNG：

```bat
python -c "from PIL import Image; Image.open('out/a.ppm').save('out/a.png')"
```

**圆屏遮罩是 `examples/L_CT4IT02_1698W` 导出图片的默认**：内切圆外（半径 180）的像素写黑，
和窗口的圆玻璃同一条判据。要**原始帧缓冲**（基线与门禁比的就是它）时用下表的关法：

| 导出物 | 默认 | 关掉 / 单独用 |
| --- | --- | --- |
| `--snapshot` 的 PPM | 圆屏遮罩（圆外写黑） | `--snapshot-full` → 完整 360×360 全帧（`--snapshot-round` 仍接受，等同默认） |
| `page_artifacts.py` 的 PNG 副本/缩略图 | 圆屏遮罩 | `--no-round` → PNG 同 PPM 全帧（PPM 源和 `judge.py` 的数字始终是全帧） |
| `preview_sheet.py` 的总览图 | 圆屏遮罩 | `--no-round` → 方形格子 |
| 任意一个 PPM 单独遮罩 | `python tools\round_mask.py --in in.ppm --out out.png` | 纯 Python；`.png` 才要 Pillow |

（基线、门禁和所有比对命令自己带 `--snapshot-full`，不看遮罩。）

想看"结构"而不是"像素"：

```bat
build\sim.exe --headless --scene ui --frames 60 --dump-tree
```

## 5. 门禁：怎么知道"这页没被改坏"

| 命令 | 覆盖什么 | 成本 |
| --- | --- | --- |
| `python tools\run.py --check` | 场景脚本 + 9 张宿主基线 + 面板尺寸 | 20–30 s |
| `python tools\demo_scene.py --check` | 三个 demo 页：控件树、参考帧、滑动翻页、电源键、**窗口不会自己关** | 40 s 起（含 demo 编译） |
| `python tools\baselines.py --check` | 只比 9 张基线 | ~10 s |
| `python ..\..\..\tools\check_all.py --only sim` | 模拟器整条轨（含以上全部） | 2–5 分钟 |
| `python ..\..\..\tools\check_all.py` | 全仓门禁 | 10–15 分钟 |

失败了先要证据，别猜：

```bat
python tools\run.py --check --keep out\why
```

`--keep` 只改"留什么"、不改判定：`scenario.py` 留下它本来渲染的每一步一帧，
`baselines.py` 拿到 `--diff`（只在真有基线不符时才写 expected / actual / 差异图）。

## 6. 直接敲 exe（写脚本、或要 run.py 没包的东西时）

```bat
build\sim.exe                               :: 开窗，默认 ui 场景，关窗才退
build\sim.exe --scene app --screen salary   :: 产品链路里的一块屏
build\sim.exe --headless --frames 5 --snapshot out\a.ppm --stats
build-demo\sim-demo.exe --headless --scene demo --demo pomodoro --frames 90 ^
                        --pwrkey click --dump-tree
```

- `--scene`：`sim`（验证用）、`ui`（ui_core 页面）、`app`（产品 `lvgl.c` 链路）、
  `watch`（= `app --screen time`）、`demo`（固件 demo 页，只在 demo 版里）；
- `--panel` 默认 `gc9b72`（360×360 圆屏）。`--size` 只改帧缓冲与窗口：产品页面按 360×360 排，
  缩小会被裁，`app` 场景直接拒绝；
- `--pwrkey press|long|release|click`：**只有 demo 版有**。它走页面自己注册的回调，等价于
  真机电源键；事件注入在**页面注册好回调的第一帧**（不是死钉在某一帧），一整轮都没送出去时
  stderr 会明说，不会让"页面坏了"背锅。

## 7. 没有显示器 / CI

`--headless` 与"有窗但看不见"是两件事：

| 做法 | 开 SDL 吗 | 走呈现路径吗 | 适合 |
| --- | --- | --- | --- |
| `--headless` | 不开 | 不走 | 门禁、快照、控件树检查（最快） |
| `SDL_VIDEODRIVER=dummy`，不加 `--headless` | 开 | **走**（`renderer=software`） | 想在 CI 里连呈现层一起测 |
| 正常开窗 | 开 | 走（`direct3d` / `opengl`） | 人看 |

```bat
set SDL_VIDEODRIVER=dummy
build\sim.exe --frames 20          :: 打印 renderer=software，不弹窗，present 照跑
set SDL_VIDEODRIVER=
```

## 8. 常见问题

| 现象 | 原因 | 怎么办 |
| --- | --- | --- |
| 窗口一闪就没了 | 手动带了 `--frames`，或用了很旧的二进制 | 去掉 `--frames`；窗口模式默认跑到关窗 |
| 双击 exe 没反应 | 编译时没有 SDL2，`backend=none` | `python tools\fetch_sdl2.py` 后重编 |
| `--scene demo` 报不支持 | 当前是默认构建 | `python tools\build.py --feature demo`，或直接用 `run.py --demo <name>` |
| 画面是方框、有黑边 | 渲染器不支持几何绘制 | 看 stderr 那行 `round glass unsupported`；内容仍然正确，可忽略 |
| 快照和窗口里看到的不是同一张 | `--snapshot` 取帧缓冲，`--emit-shot` 走设备 SHOT 解码 | 按要验的东西选一个，别混用 |
| 页面不动 | 没给输入 | 鼠标点/拖，或脚本化 `--tap`、`--slide`、`--key`、`--pwrkey` |
| 门禁偶发红 | 先看它红在哪一项 | 用 `--keep out\why` 留证据，把红的那行原文贴出来再判断 |

## 9. 边界：这份说明不承诺什么

- **宿主上的绿不等于真机上的绿**：真机还要另跑编译、烧录与硬件在环测试。
- **圆角观感**由人眼确认（2026-11-30，用户本机双击 exe）；自动化只验到"扇形走通、像素不变"。
- **拖动手感**没有自动化；`--slide` 只证明样本路径与翻页结果。
- 其余 demo 页不在这套门禁里，理由写在 `../README.md` 的 demo 章节。
