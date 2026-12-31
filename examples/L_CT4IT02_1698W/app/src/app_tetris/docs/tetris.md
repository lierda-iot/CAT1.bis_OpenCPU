# 俄罗斯方块（tetris）

> 页面：`examples/L_CT4IT02_1698W/app/src/app_tetris/`
> 开关：`APP_TETRIS_EN`（默认 `n`，仅在 `BUILD_MODE=app` 生效）
> 玩法：方块下落、左右移动、旋转、消行计分；READY / PLAYING / DEAD 三态，最高分跨重启保留
> 状态：宿主机与模拟器已验证；真机 **NOT RUN**（本轮无板、未烧录）

## 1. 用户看到什么

启动直接是 READY：

```
        TETRIS
  ┌──────────┐   NEXT
  │          │   [ ][ ]
  │  TAP TO  │   [ ][ ]
  │  START   │
  │          │   SCORE
  │          │   0
  │          │   LINES
  └──────────┘   0

           TAP TO START
```

轻点/短按/长按任意一下开始。进入 PLAYING 后：

- 10×20 的井、4×4 下一块预览、分数/行数/等级三列；
- 棋盘在圆屏内居中（`100,64`，160×240，格子 16×12），分数/行数/等级在顶部一行，NEXT 在左下 `58,234`，底部提示固定 `100,314,160×16`；所有盒子四角都在圆内（实施前棋盘左下角在圆外 211.5 px）；
- 方块按当前等级的重力间隔自动下落（1 级 800 ms，每级 −70 ms，最低 120 ms）；
- 满行消除，得分按 100/300/500/800 × **消行前的等级**；每 10 行升一级；
- 堆到入口行（含“锁定时有格悬在板外”）时进入 DEAD：

```
        GAME OVER
        SCORE 1200
   LINES 12  BEST 2400

           TAP TO RESTART
```

DEAD 的第一次输入只回 READY（棋盘清空、显示开始提示），再按一次才开始新局，避免误触直接开新局。

## 2. 怎么操作

| 阶段 | 触摸 | PWRKEY | 结果 |
| --- | --- | --- | --- |
| READY | 轻点/左右滑 | 短按/长按 | 开始一局 |
| PLAYING | 左/右滑 | — | 左/右移 |
| PLAYING | 下滑 | — | 软降最多 4 行；落底时锁定 |
| PLAYING | 轻点 | 短按 | 顺时针旋转（带简化踢墙） |
| PLAYING | — | 长按 2 s | 硬降并锁定 |
| DEAD | 任意 | 任意 | 回 READY |

本页接管 PWRKEY（长按 = 硬降，不再关机），与其它占屏 demo 互斥。

## 3. 为什么棋盘是一个对象

`lv_conf.h` 的 `LV_MEM_SIZE` 是 **96 KiB**。用 200 个 `lv_obj` 画格子，光对象与样式
就会吃掉大半堆，第一帧之前就可能分配失败。本页只创建 4 个对象（棋盘、预览、叠层卡片，
标题/分数等走共享 `ui_title`/`ui_hint`），棋盘用 `LV_EVENT_DRAW_MAIN` 自己画矩形，
不额外占堆；`l0_tetris_switch_and_mount` 用"`lv_obj_create()` ≤ 4 且存在
`LV_EVENT_DRAW_MAIN`"把这条规则钉住。

渲染分两步省工作：

1. **差分失效**：页面维护 `shown[20][10]`，每次只对“颜色索引变了”的格子
   `lv_obj_invalidate_area()`；一次移动/旋转/下落通常只碰 2–8 格。
2. **按条带绘制**：绘制回调读 `lv_draw_ctx_t::clip_area`，跳过与本次刷新条带不相交的
   行/列，整板重绘时最多仍是 200 个矩形，但局部刷新不会再遍历全部。

真机 flush 耗时与帧率 **NOT RUN**；本轮只证明宿主/模拟器路径正确。

## 4. 规则与可复现性

- 纯逻辑在 `tetris_core.c`：4×4 位掩码 + 运行时旋转，7 种方块、7-bag 随机。
- 出生在 `y=-1`；若入口行被埋则退到 `y=0`，两者都不行 → DEAD。
- 锁定时任一格 `cy<0` → DEAD（第二种顶死条件）。
- 旋转带 5 个水平踢墙偏移 `0,-1,+1,-2,+2`；不是完整 SRS（参考实现也只是这 5 个）。
- 消行计分使用**消行前的等级**；跨 10 行的那一消仍按旧等级计分（`test_level_boundary_uses_old_level`）。
- O 形四方块的四向旋转结果相同（否则 4×4 掩码会让它在网格里"平移"）。
- 种子固定为 `0x5EED`，所以每次开机的第一块与整局序列一致，模拟器参考帧才可复现。
  想每次不同，只要把种子换成 `liot_rtos_get_system_tick()`，代价是参考帧失效。
- 溢出保护：一次 `tick` 最多消化 1000 次重力步，页线程不会被异常 elapsed 拖死。

## 5. 最高分

12 B 记录写在具名 NVM 文件 `tetris.cfg`：

```text
[0..1] 'T','X'   [2] ver=1   [3..6] best u32 LE   [7..10] reserved=0   [11] CRC8
```

- 启动读一次；坏长度/坏 magic/坏版本/坏 CRC 一律回 0，不阻断游戏；
- 只有本局结束且分数超过历史最高时才写一次；
- 不占用 `demo_kv`/`demo_sample` 的 512 B NVRAM 窗口；
- 真机掉电一致性与写寿命 **NOT RUN**。

## 6. 启动日志与证据

```text
[tetris] best fresh              # 或 best load=2400
[tetris] keyret shut=0 reg=0
[tetris] ready phase=ready best=0
[tetris] start type=2 next=7
[tetris] move dir=-1 x=2
[tetris] rotate rot=1
[tetris] drop rows=18 lines=0
[tetris] over score=1200 lines=12 best=2400
```

| 层 | 证据 |
| --- | --- |
| 宿主 | **26 例 Unity**：`MODULE=tetris`（0 Failures），含 READY/PLAYING/DEAD、出生 `-1`、退 `0`、悬空锁定、踢墙、9→10 边界、软降、最高分坏记录、200 seed × 30 回合扫描 |
| 静态 | `l0_tetris_switch_and_mount`（默认 n、挂载、共享过滤、睡眠互斥、单对象棋盘、派发） |
| 模拟器 | `--demo tetris` 帧 60 树含 `TAP TO START` / `100 64 160 240` / `100 314 160 16`；轻点/短按日志 `start type=`；下滑日志 `soft rows=`；参考帧 `snapshots/demo/tetris.ppm`；截图见 §6.1 |
| 固件 | `all` + `-j1`：exit 0，686.2 s；FLASH **271,736 B / 4,768 KB（5.57%）**，RAM **4,384 B**；`_01.binpkg` 已生成（**未烧录**） |
| 真机 | **NOT RUN** |

### 6.1 当前模拟器 UI 产物

360×360，2026-12-07 由 `sim/build-demo/sim-demo.exe` 渲染；**这是模拟器帧，不是真机屏图**。

默认工作产物目录是 `artifacts/sim/`（由 `python sim/tools/page_artifacts.py --page tetris` 生成：`idle.ppm/png/tree.txt`、`started.ppm/png/tree.txt`、`report.json`）；本文下面的 PNG 是纳入文档的副本。

| READY | PLAYING |
| --- | --- |
| ![READY](shot-ready.png) | ![PLAYING](shot-playing.png) |

- 布局：标题 `120,16`，棋盘 `100,64`（160×240，16×12），统计顶行 `y=44`，NEXT `58,234`（32×32），提示 `100,314`（160×16）；
- 实测内容重心 `x=176.1`，所有盒子四角都在圆内；提示与棋盘底（303）不重叠；
- 产物文件：[shot-ready.png](shot-ready.png)、[shot-playing.png](shot-playing.png)。

## 7. 已知限制

1. 没有软降按键（单键 + 触摸的取舍）；下落只靠重力与硬降。
2. 没有 hold 暂存、没有暂停、没有下一块队列（只预览一块）、没有幽灵落点。
3. 没有音效：本板音频三套主人互斥，且页面没有音频依赖。
4. 文案是英文：为几行字再切一份中文字体不划算；中文界面需要一个共享文案子集方案。
5. 最高分已持久化，但真机掉电一致性未验。
6. 差分渲染只证明失效范围变小；真机 SPI 刷新耗时与帧率 **未测**。
7. 难度曲线只有重力，没有随等级调整出块分布。
