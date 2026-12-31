# 模拟器输入验证单：默认页、触摸、点击

> 状态：当前（2026-12-01 实测）
> 范围：`examples/L_CT4IT02_1698W/sim` 的入口与输入层；不含产品手势语义的改动
> 读者：要在自己机器上确认"这几条到底成没成"的开发者

这份单子只回答两件事：**这一轮改了什么**，以及**你怎么亲手验证它**。所有期望输出都是本机
2026-12-01 跑出来的原文；没跑过的会写 `NOT RUN`。

## 0. 一句话

模拟器默认打开**产品页**（不再是验证页），`←/→` 翻屏；鼠标被当成手指：**点一下会产生 TAP**、
**一帧之内完成的快速点击也不会丢**、拖动仍然是滑动。

## 1. 改了什么

| # | 改动 | 位置 | 为什么 |
| --- | --- | --- | --- |
| 1 | 默认入口改产品页 | `tools/run.py`（`sim_command`） | 之前默认开的是验证页，它没有任何导航，所以"怎么操作才进下一屏"在默认那次运行里无解 |
| 2 | 开窗提示按场景分三句 | `src/sim_main.c`、`tools/run.py`（`window_hint`） | 一句话覆盖三种场景会错两次：验证页没导航、demo 页根本不听 `←/→` |
| 3 | 松开事件带坐标 | `shim/sim_shim_touch.c` | 原来抬头发 `touch_cnt = 0`，产品侧直接丢弃 → 滑动判据看不到抬手 → TAP 分支永不触发 |
| 4 | 指针事件进队列 | `platform/sim_tft_port.c` / `.h`、`src/sim_main.c` | 原来每帧比较一次按钮状态，按下与松开落在同一帧就互相抵消，快速点击蒸发 |
| 5 | 两条门禁 | `tools/demo_scene.py`（新增 `ui_kit takes a tap`）、`run.py --selftest`（断言默认含 `--scene app`）、`--shim-selftest`（队列自测） | 让上面四条里能自动化的部分不再靠肉眼 |

## 2. 我如何验证

分三档，按你愿意花的时间挑一档。**第 0 档 30 秒**，**第 1 档 5 分钟**，**第 2 档 15 分钟**。

### 第 0 档：开窗点两下（30 秒）

```bat
cd examples\L_CT4IT02_1698W\sim
python tools\build.py --feature demo
build-demo\sim-demo.exe --scene demo --demo ui_kit --verbose
```

（`run.py` 不转发 `--verbose`，所以这一档直接调 exe；窗口仍然照常开。）

窗口起来后：

1. 控制台应出现两行提示，第二行是 demo 场景的：
   `[sim] demo page: flick to swipe (40 px inside 600 ms), a click only asks for a screenshot`
2. **页面停在 `1/3` 不动**——开场那趟自己走的"巡演"只在 `--headless` 时跑（无人值守抓图要
   每页留一张），开窗时关掉。如果它会自己翻页，要么跑的是旧二进制，要么给了 `--tour`。
3. 在页面中间**点一下**，控制台出现 `[ui_kit] tap x=<数字> y=<数字>`。
4. 鼠标按住**快速向左甩**（40 px 以上、600 ms 内完成），页面从 `UI KIT` 翻到下一屏。

再验产品场景：

```bat
python tools\run.py
```

1. 第二行提示变成 `[sim] product screens: LEFT/RIGHT step the ring; a page that binds touch also takes the mouse`
2. 按 `→`，表盘翻到下一屏；按 `←` 回来。
3. 在表盘上拖一下——**不会翻屏**，这是产品行为（表盘没绑手势），不是模拟器丢了事件。

### 第 1 档：命令 + 期望输出（5 分钟）

全部在 `examples\L_CT4IT02_1698W\sim` 下执行。

| # | 命令 | 期望输出 | 不对时的长相 |
| --- | --- | --- | --- |
| A | `python tools\run.py --headless --frames 5` | 最后一行 `[run] build/sim.exe --scene app --headless --frames 5` | 出现 `--scene app` 之外的东西（如没有这行、或仍是裸 exe）→ 第 1 项改动没生效 |
| B | `build\sim.exe --headless --scene app --frames 20 --dump-tree` | 含 `TREE-SCREEN time` | `TREE-SCREEN other` → 开的是验证页 |
| C | `build-demo\sim-demo.exe --scene demo --demo ui_kit --tap 180,180 --frames 40 --verbose` | 含 `[ui_kit] tap x=180 y=180` | 完全没有 `tap` 行 → 第 3 项改动没生效（或 demo 没重编） |
| D | `build-demo\sim-demo.exe --shim-selftest` | `shim_selftest=ok`（退出码 0） | `shim_selftest=FAIL` + `[mouse] …` 行 → 队列的合并/顺序坏了 |
| E | `python tools\demo_scene.py --check` | 最后一行 `the demo scene is intact`，共 31 项（含"自己走"与"`--no-tour` 停住"两行） | `FAIL ui_kit takes a tap` → 点按又断了 |
| F | `python tools\plan_facts.py --check` | `… 10 count(s) match the tree …` | 报某条计数与树不符 → 计划里的数字过期 |

三个场景三句提示（可选，一眼看完）：

```bat
set SDL_VIDEODRIVER=dummy
build\sim.exe --scene app --frames 3
build\sim.exe --frames 3
build-demo\sim-demo.exe --scene demo --demo pomodoro --frames 3
set SDL_VIDEODRIVER=
```

期望依次出现 `product screens: …`、`verification page: it has no navigation; --scene app opens the product screens`、`demo page: flick to swipe …`。

### 第 2 档：门禁（15 分钟）

```bat
python tools\check_all.py --only sim    :: 43 道，约 200 s，期望 ALL_GATES_PASS
python tools\check_all.py               :: 102 道，约 12 分钟，期望 ALL_GATES_PASS
```

单轨全绿而全量不绿时，先看是哪道门红——全量里还包含结构、引用、上下文漂移、技能投影等
与输入无关的门。

## 3. 想让门禁"红一次"看它有没有牙（可选）

两道门都做过破坏-恢复实验，你也可以自己复跑，各约 20 秒：

**点按那道门**：把 `sim/shim/sim_shim_touch.c` 里 `sample.touch_cnt = 1;` 临时改成
`sample.touch_cnt = (event == 1) ? 0u : 1u;`（退回改前的形状），重编 demo：

```bat
python tools\build.py --feature demo
python tools\demo_scene.py --check
```

期望看到 `FAIL ui_kit takes a tap: … no 'tap x=180 y=180'`；改回去重编即恢复。

**队列那道自测**：把 `sim/platform/sim_tft_port.c` 里
`if ((event == 2) && (g_mouse_tail != g_mouse_head)) {` 改成
`if (0 && (event == 2) && …) {`（关掉移动合并），重编后：

```bat
build-demo\sim-demo.exe --shim-selftest
```

期望 `shim_selftest=FAIL` 并点名 `[mouse] second event was (30,40,2), expected (50,60,2)`。

## 4. 结果不对时先查这三件事

1. **两个构建目录别混**：`--demo` 走 `build-demo\sim-demo.exe`，其余走 `build\sim.exe`。
   跑错目录会看到旧行为。
2. **先让它自己重编**：`tools\run.py` 会先做增量构建；直接调 exe 则可能是旧二进制。
3. **同一份工作区可能有另一个人在编**：两个进程同时写 `build\` 时偶发
   `PermissionError: … SDL2.dll` 或某道门随机红——单独复跑该用例即可确认，不是代码问题
   （本会话实际遇到过两次）。

## 5. 没做的 / NOT RUN

| 项 | 状态 |
| --- | --- |
| 滚轮 = `←/→` | **未做**（用户要求先不做） |
| `--no-tour`（关掉 demo 开场巡演） | **未做** |
| `--swipe-any-speed`（忽略 600 ms 上限） | **未做** |
| `--show-touch`（在窗口上画触点） | **未做** |
| 按下时锁存坐标、松开用锁存值 | **未做** |
| 菜单屏手势在窗口里是否可用 | `NOT RUN`（没测） |
| 真机触摸回环（烧录后手点） | `NOT RUN`（板子未插） |

## 6. 关联文档

- 构建与命令行全集：[README.md](../README.md)
- 窗口里能做什么、每个参数什么效果：[usage.md](usage.md)
- 三个场景、默认入口以及触摸/点击的行为以当前脚本与输出为准。
