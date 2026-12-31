# 在模拟器里跑 UI：六块产品屏、三个 demo 页、验证页与表盘

> 状态：当前（2026-12-01 实测；每条命令都跑过，期望输出是原文）
> 范围：`examples/L_CT4IT02_1698W/sim`。只讲"怎么看效果"，不讲怎么改代码
> 读者：想在不烧板的前提下把某个页面调出来看一眼的人

模拟器有**三类入口**，先认准你要看的是哪一类，再抄命令：

| 想看的 | 入口 | 命令长相 | 二进制 |
| --- | --- | --- | --- |
| 产品的六块屏（表盘/相册/姿态/薪资/定位/播放器） | `--scene app` | `run.py --screen <名字>` | `build/sim.exe` |
| 固件里的三个 demo 页 | `--scene demo --demo <名字>` | `run.py --demo <名字>` | `build-demo/sim-demo.exe` |
| 验证页（最小场景）与表盘 | 默认 / `--scene watch` | `build/sim.exe --frames 3` | `build/sim.exe` |

## 0. 先编出两种二进制

```bat
cd examples\L_CT4IT02_1698W\sim
python tools\build.py                     :: 产品二进制 build\sim.exe（245 个源文件）
python tools\build.py --feature demo      :: demo 二进制 build-demo\sim-demo.exe（248 个源文件）
```

只跑产品屏只要第一条；要看 demo 页才有第二条（`run.py --demo` 会自动补编）。

## 1. 产品六块屏（`--scene app`）

`run.py` 是给人用的入口：不带参数就编（增量）+ 开窗，打开的是产品自己的启动页。

```bat
python tools\run.py                       :: 开窗，产品自己的入口
python tools\run.py --screen mp3          :: 直接开在播放器
python tools\run.py --list                :: 看有哪些屏、哪些 demo
```

`--list` 的原文：

```
screens: time, baji, attuition, salary, positioning, mp3
demos:   progress_bar, ui_kit, pomodoro   (run.py --demo <name>)
```

已经编好时，直接调 exe 更快（不重编、可脚本化）：

```bat
build\sim.exe --scene app --screen baji --frames 20 --dump-tree
```

期望输出里必有这一行，它证明屏幕真的换过去了：

```
TREE-SCREEN baji
```

六块屏的名字：`time`、`baji`、`attuition`、`salary`、`positioning`、`mp3`。
（`--help` 里 `--screen` 只写了两个名字是旧文案；实测六个都收。）

窗口里的操作：

* `←` / `→` 按环形顺序换屏（菜单顺序就是 `time → baji → attitude → salary → positioning → mp3`）。
* 鼠标在**绑了触摸**的页面（相册、姿态、薪资、定位、播放器）上就是手指：点一下、拖一下都进产品的触摸链路；
  表盘没绑手势，拖它不会翻屏——**这是产品行为，不是模拟器丢事件**。

不用键盘也能脚本化走一遍（右侧是实测的 `TREE-SCREEN`）：

```bat
build\sim.exe --scene app --frames 30 --key next --key next --dump-tree   :: TREE-SCREEN attuition
build\sim.exe --scene app --frames 40 --goto mp3 --dump-tree              :: TREE-SCREEN mp3
build\sim.exe --scene app --frames 30 --slide 300,180,60,180 --dump-tree  :: TREE-SCREEN time
```

最后一条不变屏是对的：`time` 表盘没绑手势，滑动事件没人接。想看滑动换屏要在绑了手势的页面上滑。

`--goto` 走 `ui_load_scr_animation`，所以要留够 `--frames`（切换动画要时间）。

## 2. 固件里的三个 demo 页（`--scene demo --demo <名字>`）

```bat
build-demo\sim-demo.exe --demo-list
```

```
demo scene: 3 page(s)
  progress_bar   demo/src/demo_progress_bar/demo_progress_bar_ui.c
  ui_kit         demo/src/demo_ui_kit/demo_ui_kit_ui.c
  pomodoro       demo/src/demo_pomodoro/demo_pomodoro_ui.c
```

开窗看：

```bat
python tools\run.py --demo progress_bar     :: 自动编 feature demo 再开窗
```

`run.py` 会把真正执行的命令打出来，出事时先看这一行：

```
[run] build-demo/sim-demo.exe --scene demo --demo progress_bar --headless --frames 30
```

### 三个页面各自怎么玩

| 页面 | 屏上是什么 | 怎么操作 | 期望日志（要 `--verbose`） |
| --- | --- | --- | --- |
| `progress_bar` | 一根进度条 + 百分比 | **短按** +5%；**长按**归零 | `[progress] ev=1` → `[progress] percent=5 fill=50`；长按 `[progress] long press -> reset` |
| `pomodoro` | 阶段 + 倒计时 + 状态 + 组内进度点 + 一行提示；顶部三点菜单 | **点一下**开始/暂停；**左右滑**换相；**点三点或下滑**打开设置；设置页里左右选/改、点按编辑/确认 | `[pomodoro] toggle run=RUNNING`（屏上出现 `Running`）；`[pomodoro] settings enter` |
| `ui_kit` | 三页 UI KIT，右下 `1/3` | **左右滑**翻页；**点一下**只记坐标并要一张截图；**长按**回第一页 | `[ui_kit] tap x=180 y=180`、`[ui_kit] show page=2/3` |

对应的脚本写法（不用手）：

```bat
build-demo\sim-demo.exe --headless --scene demo --demo progress_bar --frames 90 --pwrkey click
build-demo\sim-demo.exe --headless --scene demo --demo progress_bar --frames 120 --pwrkey long
build-demo\sim-demo.exe --headless --scene demo --demo pomodoro --frames 90 --pwrkey click
build-demo\sim-demo.exe --headless --scene demo --demo ui_kit --frames 40 --tap 180,180
build-demo\sim-demo.exe --headless --scene demo --demo ui_kit --frames 60 --slide 300,180,60,180 --dump-tree
```

两个容易踩的点：

* **页面自己的日志默认不打印**，加 `--verbose` 才有；不加时只有 `panel=…` / `TREE…` 这些行。
* `ui_kit` 的**点按会顺手要一张截图**（"就看看这个"手势），控制台会刷出一大段 `SHOT` 行，
  这是正常的，不是报错。
* demo 页默认会**自己走三页**（`--headless` 时开，方便无人值守抓图）；开窗时默认不走。
  想强制：`--tour` / `--no-tour`。

## 3. 验证页与表盘

验证页是"flush 通不通"的最小场景，**不是产品页**（没有导航）：

```bat
build\sim.exe --frames 3
```

屏上是深底 + 中间一个圆角块 + 底部一条。

表盘（真 `setup_scr_time()` + 4 张表盘图，时间由 `--time` 给）：

```bat
build\sim.exe --scene watch --time 03:00:00 --frames 3
build\sim.exe --scene watch --time 10:08:30 --frames 3 --snapshot out\watch.ppm
```

## 4. 常用参数速查

| 参数 | 作用 | 备注 |
| --- | --- | --- |
| `--scene app\|demo\|watch\|ui\|sim` | 选场景 | 不给 = 验证页 |
| `--demo <名字>` | demo 场景里选页 | 只有 3 个，见 `--demo-list` |
| `--screen <名字>` / `--goto <名字>` | app 场景开屏 / 第 2 帧切换 | 六个名字见上 |
| `--frames <n>` | 渲染多少帧 | 默认 3；开窗不给就一直开着 |
| `--duration <秒>` | 按墙钟跑（浸泡） | `--frames` 变安全上限 |
| `--snapshot <文件>` | 最后一帧存 PPM | demo / app / watch 都能用 |
| `--emit-shot <文件>` | 按设备的 SHOT 行抓帧 | **只限产品场景**（app/watch） |
| `--dump-tree` | 打印控件树 + `TREE-SCREEN` | 判断"到底哪块屏"最省事 |
| `--verbose` | 打印每一步 + 页面自己的日志 | 页面日志靠它 |
| `--stats` / `--timing` | 帧/flush 计数 / 耗时 | 看性能 |
| `--scale <n>` | 窗口放大 1..8 | 开窗用 |
| `--pwrkey press\|long\|release\|click` | 注入一次按键 | demo 页 |
| `--tap X,Y` / `--slide X1,Y1,X2,Y2` | 注入点击 / 滑动 | 走产品触摸链路 |
| `--key next\|prev` | 脚本化走环形菜单 | 最多 4 次 |
| `--tour` / `--no-tour` | demo 页自己走三页 | headless 默认开，窗口默认关 |

`--invalidate`（每帧整屏重绘，配 `--timing` 量全帧渲染）在 demo 场景会崩（访问冲突），
产品场景可用——用之前先心里有数。

## 5. 抓一张图看

| 想拿到 | 命令 | 产物 |
| --- | --- | --- |
| demo 页当前帧 | `… --snapshot out\x.ppm` | `out\x.ppm`（360×360，约 389 KB） |
| 产品场景（app/watch） | `… --emit-shot out\x.shot` 再 `python tools\flashtools\flash_cli\shot.py --log out\x.shot --out out\x.png --index 0` | `out\x.png` |
| `ui_kit` 里点一下 | 自动打 `SHOT …` 行 | 控制台 / 重定向的文件 |

产品场景那条的原文（两次输出）：

```
shot chars=19032 scale=1 odd_blocks=0 -> ..\..\..\out\app.shot
block=1/1 scale=1 capture=360x360 zoom=1 out=out\app_shot.png rows=360/360
```

demo 场景用 `--emit-shot` 会直接被拒（原文）：
`--emit-shot needs a product scene; the demo scene uses --snapshot`。

## 6. 常见问题

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 屏上有页面，但控制台没有页面自己的日志 | 日志靠 `--verbose` | 加 `--verbose` |
| `--demo xxx` 报 `unknown demo` | 模拟器只注册了 3 页 | `--demo-list` 看全表 |
| 开了 demo 页，它自己翻到下一页 | headless 默认 `--tour` | `--no-tour` |
| 窗口一闪就没了 | 给了 `--frames`，渲染完就退出 | 去掉 `--frames` 再开窗 |
| `--emit-shot` 报 `needs a product scene` | demo 场景只能用 `--snapshot` | 换 `--snapshot` |
| 图里少控件 / 只画了一半 | 帧数太少：相册页前 10 帧还在陆续建子控件 | 相册类用 `--frames 20` |
| `--size 320x320` 报错 | app 场景的缓冲写死 360 | 只用 360×360 |

## 7. 边界（没做的会写在这里）

* **模拟器只有 3 个 demo 页**。`demo/src` 下的 `demo_mp3`、`demo_sample`、`demo_audio_meter`、
  `demo_button_touchkey`、`demo_boot_splash` 等模块在固件里能跑，但模拟器的 demo 注册表
  （`src/sim_demo.c` 的 `g_demos`）没有它们——想在模拟器看，需要新增一条注册，**本轮没做**。
  播放器等产品形态在 app 场景里有（`--screen mp3`）。
* 真机与本机逐像素对照：`NOT RUN`（本轮只做模拟器侧）。
* Linux 下这套命令未跑（脚本本身是平台无关的 Python + gcc，但未实测）。
