# PC 模拟器（SDL2）

> 历史说明：`ui_kit` 模板页已从工程移除，文中关于它的示例和参考帧仅保留作历史记录；当前页面列表以 `sim-demo.exe --demo-list` 为准。

本目录是 `L_CT4IT02_1698W` 的**宿主机模拟器**：把产品自己的 `driver/src/lvgl/lvgl.c`、
`ui/*` 和 LVGL 8.3.10 用宿主 gcc 编成 `build/sim.exe`，在 PC 上先看效果、
先跑断言，绿了再烧板。

## 快速开始

> 只要一份五分钟上手的说明，看 `docs/usage.md`；想逐条确认"默认页/触摸/点击到底成没成"，看 `docs/verify-input.md`（每步都带期望输出）；想知道"模拟器的图为什么会和真机不一样"，看 `docs/flush-area-fix.md`（一次 flush 搬错像素的复盘）；想知道"其他页面（六块产品屏、三个 demo、表盘）怎么跑起来"，看 `docs/run-ui-pages.md`；本节之后是完整手册。

```bat
python tools\run.py                 :: 编（增量）+ 开窗，看产品自己的启动页
python tools\run.py --screen salary :: 直接看某一块屏
python tools\run.py --check         :: 不开窗，跑场景 + 基线 + 尺寸三关
python tools\run.py --check --keep out\why  :: 同上，并把"为什么红"的图留下
```

`--keep <dir>` 只改**留证据**、不改判定：`scenario.py` 把它本来渲染的每步一帧留下（实测 2026-11-28：25 帧、9.5 MB，绿跑也留），`baselines.py` 拿到 `--diff`（只在真有基线不符时才写 expected/actual/差异图）。失败时它把留下的文件名列出来，成功时只报帧数与目录。`sizes.py` 故意不给 `--snapshots`——那个会按尺寸重渲染，正是这个开关承诺不增加的开销。

窗口里：**默认就开在产品页**（`--scene app`）；`←/→` 按菜单环切屏；
鼠标是手指，但只有绑定触摸的页面（demo 页、菜单屏）会响应——表盘不吃鼠标；
ESC 或 q 退出。`run.py` 只是把这些参数收成一条命令，底层还是下面这个 exe：
```bat
sim\build\sim.exe                   :: 开窗口跑；关窗（或 ESC / q）才结束
sim\build\sim.exe --headless --frames 5 --snapshot out\a.ppm --stats
```

`out\*.ppm` 是二进制 PPM（P6），可直接用 Python 的 Pillow 打开或转 PNG；
后续与设备帧比对的就是它。

**想知道现在闭环绿不绿，先跑这一条**（四层判定各有门禁，它只是把四者跑一遍并汇总，
判定全部来自门禁本身）：

```bat
python tools\loop_report.py                          :: 打印矩阵
python tools\loop_report.py --out out\loop.md        :: 顺便存档
```

输出四行——pixels（18 条基线 + 一览图）、structure（6 个 app 屏 + 菜单）、
navigation（导航帧 == 直接构造帧）、behaviour（demo 页的检查与握手）——再加一张
"界面 × 层"表，说明每类界面被哪几层覆盖。它自己不做判断，所以不会与门禁说出不同的话。

**窗口默认不会自己关。** 不给 `--frames` 时窗口一直跑，关掉它（或 ESC / q）才结束——
2026-11-30 起这是默认行为；在此之前它只渲染 3 帧，窗口存在 1.3 秒，因此"跑起来了但没看见"
是当时的常态。要看固定时长就 `--duration 600`（跑十分钟或关窗），要大一点就 `--scale 2`。
开窗时会打一行 `[sim] window 360x360 scale 1 - close it to end the run`，关窗后打一行帧数。

`--headless` 与门禁一字不差（不建窗、不开 SDL）；CI 里想走**同一条呈现路径**又不想弹窗，
用 SDL 的 dummy 驱动，它给出软件渲染器、`sim_port_present` 照跑：

```bat
set SDL_VIDEODRIVER=dummy
sim\build\sim.exe --frames 20       :: renderer=software，无窗口，present 照跑
set SDL_VIDEODRIVER=
```

窗口画的是**面板的圆玻璃**：整页用 60 段扇形（`SDL_RenderGeometry`）贴到内切圆上，
四个角留黑，和 360×360 圆屏一致；标题栏带尺寸与倍率（`… 360x360 round x2`），
开两个窗口时不会认错。渲染器不支持几何绘制会退回方框，并在 stderr 打一行
`[sim] round glass unsupported by this renderer (...)`——所以"方框"永远是看得见的原因，
不是页面的锅。遮罩只在呈现层，**帧缓冲与快照一个字节不动**（11 张基线逐字节相同）。

这条默认行为有门禁：`python tools/demo_scene.py --check` 里有一项就绪检查
（"a windowed run waits for its window to be closed"），它用同一个 dummy 驱动跑
3 秒确认进程还活着，窗口秒退会直接把它判红。

## 红了怎么办：从失败到看见

判定会红在三处，每一处都有"拿图"的开关。先认出是哪一处红，再照表伸手。

| 红在哪 | 命令 | 你拿到什么 |
| --- | --- | --- |
| 场景 / 基线 / 尺寸（一条命令三关） | `python tools/run.py --check --keep out/why` | 每步一帧（25 张）；基线不符时再加 expected / actual / 差异图 |
| 单张基线 | `python tools/baselines.py --check --diff out/diff` | 只有不符的那几张：expected、actual、差异图 |
| 页面"到底是不是这页" | `python tools/screens.py --check --save out/shots` | 7 个页面各一帧（6 个 app 屏 + 菜单），外加同一行渲染出来的控件树；菜单还会被滑一下，确认抽屉从 Watch 变成 Photos |

看图的判读顺序（三句话）：

1. **先看差异图**：黑=没变，越亮=差得越多。它在 360×360 的画布上，亮的地方就是坐标，可直接对回控件盒子。
2. **再对 actual 与 expected**：整块位置挪了是布局；每个字边缘都亮是字体或渲染路径；整屏均匀偏色是像素格式/色序而不是布局。
3. **图和树一起看**：`--save` 的帧与 `--dump-tree` 的行来自**同一次渲染**。树里盒子在面板内、图上却看不见，那是被裁掉或被压住，不是没创建——这两种原因的修法完全不同。

图对了、判定还红，那多半是**期望值该更新**，不是渲染错：`scenarios/screens.json` 是页面身份，
`snapshots/` 是宿主自洽基线。后者只能用 `baselines.py --update` 改，而且按 §0.2 的纪律，
写回前必须"真机抓帧 + 人眼确认"。

### 改一行代码要等多久

`tools\build.py` 是增量的：按 GCC 的 `.d` 依赖文件比对对象文件与**所有前置头文件**
的 mtime，没变就跳过，链接也只在有对象比 exe 新时发生（2026-11-28 实测同一台机器；
挂钟是那次的实测值，"重编"两列的分母按当前树的 263 个源文件记 —— 测的时候树里是 241 个，
后来加入了 salary 拆分与后续源文件；文件数变了但秒数没重测，差值在噪声内）：

| 情况 | 重编 | 挂钟 |
| --- | --- | --- |
| 什么都没改 | 0 / 263 | 1.3 s |
| 改一个 .c | 1 / 263 | 3.4 s（含重新链接） |
| 改一个被 4 个文件包含的 shim 头 | 4 / 263 | 7.0 s |
| 全清重编（`--clean` 后） | 245 / 263 | 67 s |

早先每次都是 67 s：`is_stale()` 找的是 `foo.o.d`，而 `gcc -MMD -o foo.o` 写的是
`foo.d`，于是永远"过期"。修好后编辑-查看的循环从一分钟降到一两秒。

**编译选项变了，对象就不许复用**（2026-11-28 加）：每个对象树里有一枚 `flags.txt`，
存的是当前全部编译参数的摘要。`--opt`、`--define` 或任何影响 `flags_for()` 的改动一旦
让摘要对不上，整棵树直接丢掉重编，并打印原因——否则会像固件构建那样，把旧 `.o` 链进去、
**exit 0 却还是旧行为**。实测：

```
python tools\build.py --define SIM_TEETH=1   → compiled=238（先丢树）  89.9 s
python tools\build.py                        → compiled=238（摘要又变了） 97.0 s
python tools\build.py                        → compiled=0（无改动）        1.4 s
```

代价是"改选项等 90 秒"，换的是"不可能拿到一份参数与产物不一致的构建"。

**头文件集合变了也一样**（2026-11-28 加）：戳里还存着各 include 根目录下 `*.h` 的名字、
mtime、大小。`.d` 只记录**已用过**的头文件，看不见"后来才出现的同名头文件"——它悄悄赢在
include 顺序更前面，旧对象继续用旧头回答。实测（往 `sim/include/` 里加一个头文件再删掉）：

```
加之前             compiled=0      2.2 s
加一个 .h          include headers changed → compiled=238   197 s
删掉它             include headers changed → compiled=238   143 s
再跑一次           compiled=0      1.8 s
```

全量重编在这台机器上测到 90–197 s（当时还有别的任务在跑，只看量级）。

## SDL2 从哪来

压缩包**随仓库**：`tools/sdl2/sdl2-2.32.10-1-win64.zip`（2.67 MiB，来自 MSYS2 的
`mingw-w64-x86_64-SDL2` 2.32.10-1；来源 URL、sha256 与内容清单记在 `tools/sdl2/PROVENANCE.md`）。
解包后的树不入库（计划 D7：入库的是 vendor 压缩包，不是解压后的二进制树）。

第一次要开窗（或跑 demo）时**不用做任何准备**：

```bat
cd examples\L_CT4IT02_1698W\sim
python tools\run.py
```

`run.py` 发现 `sim/third_party/sdl2` 不在，就调 `fetch_sdl2.ensure_sdl2()`：

1. 已就绪 → 什么都不做；
2. 否则从 `tools/sdl2/*.zip` 解到 `sim/third_party/sdl2`（`zipfile`，**不联网**，打印
   `[sdl2] unpacked tools/sdl2/sdl2-2.32.10-1-win64.zip -> third_party/sdl2 (99 files, no network)`）；
3. zip 也不在（例如只拷了 sim 目录）→ 联网：MSYS2 包优先，失败退 libsdl.org 的开发包；
4. 都不行 → 开窗路径给一句提示并退出 2，无头路径照旧。

删掉 `third_party/sdl2` 即回到无头构建（`build.py` 自动感知）；再跑一次 `run.py` 会从 zip 再解出来。
`build.py` 自己不准备、不联网：要它准备加 `--fetch-sdl`；`--headless` / `--check` 不触发准备。

## 常用参数

| 参数 | 作用 |
| --- | --- |
| `--panel <name>` | 从面板表里选屏（v1 只有 `gc9b72`，360×360 圆屏） |
| `--size <WxH>` | 覆盖面板几何，验证参数化（如 `240x240`） |
| `--scene <sim\|ui\|app\|watch\|demo>` | `sim` = 模拟器自带验证场景；`ui` = 产品 `ui_core` 页面；`app` = 产品 `lvgl.c` 驱动链（可配 `--screen`）；`watch` = `app --screen time` 的别名。后两者固定 360×360。`demo` = 一个固件 demo 页面，**只在 `--feature demo` 的构建里存在**（默认构建会拒绝并提示重新编译） |
| `--demo <name>` | `demo` 场景要跑的页面：`ui_kit`、`ui_kit` 或 `pomodoro`（见 `--demo-list`）。默认构建里没有这个开关的用途，`run.py --demo <name>` 会自动帮你编 `--feature demo` |
| `--demo-list` | 打印注册表里的每个页面及其源文件并退出（不建窗口、不渲染）；只在 `--feature demo` 构建里可用 |
| `--pwrkey <press\|long\|release\|click>` | 第 2 帧向 `demo` 场景注入一次电源键事件（走 `liot_pwrkey_callback_register` 注册的回调）。按下一次进度 +5%，长按走复位路径；`click` 是 PRESS+RELEASE 一次完整点击，给"按下不动作、松开才动作"的页面（番茄钟）用 |
| `--tour` | demo 页开场自走一遍（每页停一下再回来），原本是给"无人值守抓图"用的。默认：`--headless` 开、开窗关——窗口里有人看着时页面不该自己动 |
| `--no-tour` | 显式关掉那趟自走，不管当前是开窗还是 `--headless` |
| `--shim-selftest` | 只跑队列与电源键两个替身的自检并退出（0 通过、1 失败），不建窗口、不渲染；只在 `--feature demo` 构建里可用 |
| `--screen <time\|attuition>` | `app` 场景要显示的产品屏幕；**省略则跑产品自己的入口** `setup_ui()` → `app_menu_setup()`（选第一个启用的 app 建屏并载入） |
| `--time <HH:MM:SS>` | `time` 屏的指针位置，默认 `10:08:30`（宿主无 RTC，时间显式给定） |
| `--goto <name>` | 第 2 帧通过 `ui_load_scr_animation` 切到该屏（产品自己的切屏函数）；名字不存在在渲染前就退出 2 |
| `--tap-first` | 让 `--tap` 在 `--slide` 之前执行（默认在最后一下 slide 释放后），一次运行可“点进页面再上滑退出”；点击与滑动之间停 8 帧等页面加载 |
| `--slide X1,Y1,X2,Y2` | 按下、8 次移动、释放，跨帧发送；LVGL 的手势检测需要中间位置（只发按下+释放是"坐标错的点击"）。可重复给，最多 4 次，每次间隔 24 帧——一次手势走一格菜单环 |
| `--timing` | 打印建场景、首帧、稳态帧的耗时（微秒）；稳态不含首帧 |
| `--invalidate` | 每帧把当前屏标脏，配合 `--timing` 得到"整屏重绘"的耗时 |
| `--key next\|prev` | 按菜单环切屏（左/右键的那条路径），可重复给，最多 4 次；位置与 `--slide` 同节奏 |
| `--frames <n>` | 渲染帧数，默认 3 |
| `--duration <s>` | 按墙上时间跑 s 秒（长跑用），此时 `--frames` 退化成安全上限；结账看 `--stats` 的 `elapsed_ms` |
| `--emit-shot <file>` | 走 `ui_scrshot.c` 与 flush 钩子，把这帧写成设备的 SHOT 日志行（`--shot-scale 1\|2`）；解码用 `tools/flashtools/flash_cli/shot.py` |
| `--shot-scale <1\|2>` | `--emit-shot` 的采样精度：`1` 全分辨率（日志大），`2` 两像素取一（默认，约 1/4 字节数） |
| `--tap <X,Y>` | 第 1 帧按下、第 2 帧抬起，注入一次点击（`ui` 场景的自动化点击证据） |
| `--snapshot <path>` | 把最后一帧写成 PPM；圆屏面板默认已做圆屏遮罩（内切圆外写黑） |
| `--snapshot-round` | 圆屏遮罩（**默认已开**）：`--snapshot` 的 PPM 把内切圆外写黑；显式写等同默认 |
| `--snapshot-full` | 关掉圆屏遮罩：`--snapshot` 写完整 360×360 帧缓冲（基线与门禁比的就是它） |
| `--headless` | 不建窗口（CI/远程会话） |
| `--scale <n>` | 窗口放大倍数 1..8，像素仍是面板尺寸 |
| `--stats` | 打印帧数、flush 次数、定时器触发数、`lcd_writes`、`lcd_overflow`（被面板拒收的越界写）、耗时 |
| `--probe-overflow` | 用生产写路径验证越界 flush 会被拒（前两笔越界、第三笔合法），打 `overflow_probe=rejected\|ACCEPTED` 后退出 |
| `--dump-tree` | 渲染后打印控件树：`TREE <深度> <类> <x> <y> <w> <h> "文本"`，由 `tools/screens.py` 逐屏核对 |
| `--verbose` | 每步都打印（含 `liot_trace` 输出） |
| `--help` | 打印全部开关（与本文这张表由 `tools/flagdocs.py` 互相核对） |

退出码：`0` 正常；`1` 自检失败（`--probe-overflow` 说明帧缓冲边界检查已经不成立，`--shim-selftest` 说明替身的状态机坏了）；
`2` 环境/参数/写文件失败。

## 场景脚本

```powershell
python tools/scenario.py scenarios/smoke.json --keep out/scenario
```

每个 run **跑两次**再比字节：一次成功只证明代码跑得通，两次相同才证明可复现
（D6 把虚拟时钟定为唯一时间源，这里就是那条声明被检验的地方）。`smoke.json` 现在有
29 个 run、25 条场景断言——这两个数字由 `tools/doc_facts.py` 对着文件实测核对，不是手抄的。
`expect` 里写
运行之间的关系——`"different": ["watch-10", "watch-3"]` 证明改时间真的动了指针，
`"different": ["ui", "attitude"]` 证明两块屏不是同一张图。

JSON 里写错一个键名会直接报错退出 2，不会被静默忽略——否则打字错误就变成一次绿灯。

`same` 关系可以跨 run 使用：`{"same": ["goto-attitude", "attitude"]}` 断言「从表盘切到姿态屏」
和「直接构造姿态屏」出的是**同一张图**（实测字节相同），这比任何截图都更能说明切屏真的到位。
滑动也是同样的断言：`{"same": ["slide-left-salary", "salary"]}` 验左滑、
`{"same": ["slide-right-attitude", "attitude"]}` 验右滑，两条合起来说明手势、`app_menu` 的
环形取邻和 `ui_load_scr_animation` 都与设备走同一条路。

## 面板尺寸

```powershell
python tools/sizes.py                       # 六屏 × 240/360/454
python tools/sizes.py --scene ui            # ui 场景按尺寸扫
python tools/sizes.py --snapshots out/sizes # 每格留一张 PPM
python tools/sizes.py --selftest            # 只测分类逻辑，不需要 exe
```

`--size` 换的是**帧缓冲与窗口**，不是布局。实测（2026-11-28）：

| 尺寸 | app 场景（六屏） | ui 场景 |
| --- | --- | --- |
| 240x240 | exit 2，明确拒绝：`lvgl.c` 固定 360×360 | exit 0 但 `lcd_writes=0`，整帧只有 1 种颜色（全空白） |
| 360x360 | 六屏全部 `drew` | 9 次写，290 种颜色 |
| 454x454 | exit 2，同样拒绝 | 9 次写，276 种颜色（内容在左上 360×360） |

两条结论，都是修正而不是吹牛：

- 产品页按 360×360 布局，缩到 240 时**什么也画不出来**，而进程退出码仍是 0。
  所以"`--size 240x240` 冒烟通过"这句话只能理解为"进程不崩"，不能理解为"能显示"。
- app 场景直接拒绝非 360 尺寸是**有意的**：那几个 360×360 的绘图缓冲在产品的 `lvgl.c` 里，
  改它就得动产品源码，而计划要求产品源码逐字节不变。工具把这种拒绝单独标成
  `refused (product is 360x360)`，不和真正的失败混在一起。

`tools/sizes.py` 的判定：`exit!=0` 或 `lcd_writes==0` 都是 FAIL；只有带
`fixed at 360x360` 字样的拒绝才算"设计内拒绝"。

**`--size` 会把两条输出通道拆开**（2026-11-28 实测）：`--snapshot` 写的是**帧缓冲**几何，
`--emit-shot` 走的是产品自己的 `ui_scrshot`、量的是 **LVGL 显示**几何——而 `--size` 只动前者。
于是 `--size 200x200 --snapshot a.ppm --emit-shot a.log` 曾经写出一个 200×200 的 PPM 和一个
360×360 的 SHOT 日志，两张不同的图并排放着，看上去都"成功"。现在这种组合直接 exit 2，
一个文件都不写：

```
--snapshot is the 200x200 framebuffer but --emit-shot captures the 360x360 display;
--size moved them apart, so pick one
```

`device_path.py` 每次跑批都会重演这条拒绝（exit 2 + 不落文件 + 消息里说明原因），
因为"两张图尺寸不同却都成功"正是这个 rehearsal 想要防住的那类静默错误。

**边界检查先跑，再量尺寸**（2026-11-28 加）：帧缓冲唯一的守卫是 `liot_lcd_write` 里的
越界判断，而调用方**通常不看返回值**——一次被丢掉的 flush 表现就是"那块是黑的"，没有别的线索。
所以 `--probe-overflow` 用生产路径写三笔（越右边界、越下边界、一笔合法），要求前两笔被拒、
第三笔通过；`sizes.py` 在扫尺寸前先跑它，`ACCEPTED` 直接 exit 1。`--stats` 也多了
`lcd_overflow=` 计数，真跑时被丢的 flush 会现形。

把那条 `if` 改成 `if (0)` 重编再跑，验证过它会红：

```
--probe-overflow   → exit 1   overflow_probe=ACCEPTED rejected=0
sizes.py           → exit 1   [sizes] the panel accepted an out-of-bounds flush: ACCEPTED
恢复后             → exit 0   overflow_probe=rejected rejected=2
```

（UBSan 在这套 MinGW 上不可用：`cannot find -lubsan`，所以用生产路径上的显式探针代替。）

## demo 页面能不能跑：问链接器

`demo/` 下 21 个模块在本模拟器里**一个都跑不起来**（`liot_rtos_task_create` 在 shim 里丢掉入口）。
"能不能跑"不靠读代码猜：把模块自己的源按模拟器同一套 flag 编出来，接到 `build/sim.exe` 的
对象池上链接，让链接器回答：

```powershell
python tools/demo_probe.py --check      # 真值表与 demo_probe.json 比对（未变约 1 s）
python tools/demo_probe.py --write      # 重新记录（改过 demo 源之后）
python tools/demo_probe.py --selftest   # 只测解析与缓存
```

五种结论，含义写在输出里，别混读：`links` 能链上（可以试着跑）、`missing N` 缺 N 个符号
（补桩即可）、`collides N vs X.o` 与模拟器已有的定义撞名（先拆占位）、`too-big` 超过 512 KB
采纳上限（未编译）、`no-compile` 宿主本来就编不过。实测 2026-11-29：1 个 links、13 个 missing、
1 个 collides、2 个 too-big、3 个 no-compile；`ui_kit` 缺 6，`ui_kit` 缺 4。

这张表问的是**默认构建的对象池**，所以 `ui_kit` 永远显示缺 6、`ui_kit` 显示缺 4——
那 4 个（3 个队列 + 电源键注册）正是 `--feature demo` 才编进去的替身。表里"缺"不等于"跑不起来"，
只是"要那个构建才齐"；两个页面都跑起来之后，这张表的用处变成盯住剩下 18 个模块还缺什么。

探针只做**路径类**照顾（编译 cwd、`-Wa,-I`、`-include stdbool.h`、跳过 `test/` 与模拟器已编的源），
它们只影响"文件找不找得到"，不会让缺符号凭空消失。

## 看一个 demo 页面（`--scene demo`）

探针回答"能不能链上"，这一节回答"画出来对不对"。目前三个页面能跑到窗口：

- `demo_ui_kit`：一条 0%→100% 的进度条，按一次电源键 +5%，长按走复位路径；
- `demo_ui_kit`：一个三页的页面栈（模板页 + 列表页），值自己会随时间往上走（240 帧 10%、
  700 帧 65%），按键翻页。它是第一个同时用到页面栈、滑动规则与堆查询的页面。
- `demo_pomodoro`：一个 25:00 的番茄钟，点按/短按开始暂停、长按复位当前阶段、左滑跳过；
  它把"第 4 次专注后长休"放在纯 core 里，页面只负责画和收输入。

```powershell
python tools/run.py --demo ui_kit             # 编 feature 构建 + 开窗，一条命令
python tools/run.py --demo ui_kit                   # 第二个页面，同一条命令
python tools/run.py --demo pomodoro                 # 第三个页面，同一条命令
python tools/run.py --list                          # screens: 与 demos: 两行
python tools/build.py --feature demo                # 只要构建：-> build-demo/sim-demo.exe
.\build-demo\sim-demo.exe --demo-list              # 注册表：每个页面 + 它的源文件
..\build-demo\sim-demo.exe --headless --scene demo --demo ui_kit --frames 60 --dump-tree
..\build-demo\sim-demo.exe --headless --scene demo --demo ui_kit --frames 90 --pwrkey press --snapshot out\p.ppm
..\build-demo\sim-demo.exe --headless --scene demo --demo ui_kit --frames 60 --slide 300,150,60,150 --dump-tree
..\build-demo\sim-demo.exe --headless --scene demo --demo pomodoro --frames 90 --pwrkey click --dump-tree
.\build-demo\sim-demo.exe --shim-selftest           # 队列与电源键替身自检：shim_selftest=ok
python tools/run.py --check --demo ui_kit           # 页面身份：与参考帧逐字节比，一行结论
python tools/demo_scene.py --check                  # 门禁：31 项，含"默认构建必须拒绝"、"窗口不会自己关"
```

三件事值得记住：

1. **默认构建里根本没有这个场景**。`--scene demo` 只在 `--feature demo` 的构建（独立对象树
   `build-demo/`、独立可执行文件）里存在；默认的 `build/sim.exe` 会 exit 2 并提示重新编译。
   这是"加场景不回退"的结构保证——不是靠自觉，是靠两个可执行文件。
2. **demo 页面自己拥有 LVGL**。固件的 demo 线程体里就调 `lv_init()`、建页、`lv_task_handler()`；
   模拟器不替它接管。两条线程用"停一次、走一次"交握：主线程推进虚拟时钟 → 放行一个切片 →
   等它停在 `task_sleep_ms` 里 → present/快照。所以同一输入下帧是逐字节可复现的。
3. **输入走页面自己的触摸驱动**。`--tap` / `--slide`（窗口模式下还有鼠标）变成触摸样本，
   经 `liot_tp` 替身回调到 `ui_touch.c` 注册的那一个，再由滑动规则变成 `SWIPE_LEFT`：
   `--slide 300,150,60,150 --frames 60` 把 `ui_kit` 从 `1/3` 翻到 `2/3`（第 60 帧时页面
   自己的无人巡览还没开始，所以那一次翻页只能是脚本这一下；这一条就在门禁里）。
   电源键仍然可用（`--pwrkey press|long|release|click`），它是第二条输入，不依赖触摸是否起来。
   脚本时钟从"页面的触摸回调注册那一刻"起算，因为 demo 页要先跑完自己的 boot——页面的
   第一次 flush 早于回调注册，那个时刻送样本会被静默丢掉（这一轮踩过这个坑）。
4. **`run.py --check --demo <name>` 是页面级的裁决**：按该页参考帧的帧号渲染一次、
   逐字节比一次，输出一行 `ui_kit: same as snapshots/demo/ui_kit.ppm (240 frames)`；
   不一致时给出像素数与首个差异点，并把这次渲染的那张帧留在 `out/run-check/`（或 `--keep` 指定处）。
5. **板子上的那一帧已经对上过一次（2026-11-30）**。早期 V01 板刷旧 demo 构建
   （该 demo 及其开关现已移除），页面开机后自己拍四张（每页一张，`ui_scrshot.c` 走日志口），
   解码出来的四张与模拟器同一次渲染**逐字节相同**，`chars=` 也一一相同
   （9117 / 9003 / 12486 / 9556）。这四张存在 `snapshots/demo/device/`，**每次跑门禁
   都会重新解一遍再比**——页面在 PC 侧一改，这里立刻红，提醒去板子上重拍。
   重拍步骤：`capture_log.py --port COMx --seconds 40` 抓启动日志 →
   `shot.py --log <日志> --out <png> --index <N>` 解码 → 替换那四个文件。
6. **每个页面都有一张参考帧，并记住自己的帧号**：`snapshots/demo/pomodoro.ppm`（60 帧）、
   `snapshots/demo/quiz.ppm`（60 帧）、`snapshots/demo/record_card.ppm`（60 帧）。这些页面会动，
  所以"同一帧号"是可复现的前提；同一帧号再跑一次逐字节相同，这才是它们能当参考帧的原因。
  它们与那 11张基线并列但
   **不归 `baselines.py` 管**——那个脚本驱动 `build/sim.exe`，demo 场景不在那个可执行文件里。
   刷新用 `demo_scene.py --write`（`--demo pomodoro` 只刷一张），两张渲染逐字节一致才允许写。

## 快照回归

```powershell
python tools/baselines.py --check                     # 11张基线全比一遍
python tools/baselines.py --update                    # 重新生成（宿主来源）
python tools/baselines.py --selftest                  # 只测表格，不需要 exe
python tools/baselines.py --check --diff out/diff     # 变了的那几张：存 expected/actual/diff
python tools/snapshot.py --scene ui                   # 单张，跟 snapshots/ui.ppm 逐像素比
python tools/snapshot.py --scene ui --update --source host
python tools/snapshot.py --selftest                   # 只测比较逻辑，不需要 exe
```

`--diff <dir>` 只在 `--check` 报 DIFFERS 时动手：把这张屏**这次渲染的帧**、**记录的基线**、以及两者的**差异图**各存一张 PPM 到该目录（差异图黑=相同、越亮=差得越多，由 `compare_device.py --save-diff` 生成，缺 Pillow 时只存前两张并说明）。回答"这处改动是不是我要改的"用看的，不用再手搓一遍模拟器命令。

`baselines.py` 是"哪些 run 值得留基线"的唯一真源：`sim`、`ui`、`watch`、`menu`、`menu-photos`，
以及六块 app 屏各一张（`sim` 场景原本没有基线，它是加 demo 源之后最可能悄悄变的一页，
2026-11-29 补上；`menu-photos` 钉住 128×128 图标格的渲染）。
没有 exe 时（干净检出，`build/` 是 gitignore 的）它会退化成只校验基线文件自身
（图在、`sha256` 与图一致），并**明确说**降级了——不是静默通过。

这些是**宿主自洽**基线：它们钉住"渲染器还在画它当初画的东西"，并绑定本机工具链。
换编译器或 SDL 版本可能让每个字节都变，那时用 `--update` 重生成，提交信息里写清原因。
设备侧像素基线是另一回事，见下面的边界。

**从干净构建复现过（2026-11-28 实测）**：`build.py --clean` 删掉 `build/`、238 个对象全部重编（70.9 s）之后，11张基线仍然逐字节一致、当时 smoke 的整套断言全 held。这条值得记下来，
因为它排除了"基线只是增量构建残留状态"这种可能。

**换优化等级也一样（2026-11-28 实测）**：`-O0` 与 `-O2` 各编一份（各自的
object 树与可执行名，`build.py --opt 0` → `build/sim-o0.exe`），八帧**逐字节相同**：

```
python tools/optcheck.py --levels 0 2 --build
frame            sha256 (first 12) left           right
ui               same           d3b72b0de86f   d3b72b0de86f
app-baji         same           7290740f824b   7290740f824b
... 八帧全 same
[optcheck] all 8 frame(s) byte-identical across -O0 and -O2
```

这条的价值在排查：将来设备帧与宿主帧不一致时，**可以先排除"宿主编译器换了答案"**
这个嫌疑，直接去看平台层与设备差异。

一条命令跑完全部三关（不开窗）：

```powershell
python tools/run.py --check
[run] tools/scenario.py scenarios/smoke.json
[run] tools/baselines.py --check
[run] tools/sizes.py
[run] all checks passed
```

差异会给出第一个不同像素、差异像素质心范围（bbox）、最大通道差和计数，退出码
`0` 相同 / `1` 不同 / `2` 用法或环境问题。

基线带来源：`--source host` 是宿主自比（防渲染漂移），`--source device` 才是计划里的
像素基线，工具会要求 `--ack-device` 与 `--note`——**宿主像素不能冒充设备基线**，
这条写在代码里而不是文档里。基线旁边的 `.json` 记录来源、参数、提交号与 sha256。

## 帧时间

```powershell
python tools/bench.py                 # 六屏各跑两遍，写 out/p2-frametime.txt
python tools/bench.py --frames 300    # 采样更长
python tools/bench.py --selftest      # 只测解析，不需要 exe
```

每屏两个数：`idle` 是什么都不脏时循环本身的耗时，`full` 是用 `--invalidate`
强制每帧整屏重绘的耗时——后者才是脏矩形优化（计划 O1/O2）要对齐的数字。
同一屏跑两遍，两遍差异（`spread`）超过 ~20% 说明机器当时在忙，那一行不可信。

这些是**宿主的微秒**，不是设备的毫秒：它们用来在同一台机器上比屏、比版本，
不能当设备的预算。设备刷新是 16 ms（`lv_conf.h`），所以宿主上任何整帧数字都
远小于面板周期，宿主的瓶颈仍然是"等面板"。

## DoD 由谁验

四条 DoD 不是"我记得跑过"，每条都有名字可查（`.agents/tools/gates/check_all.py` 的 GATES 表是唯一真源）：

| DoD | 谁在验 | 怎么算过 |
| --- | --- | --- |
| 1 构建，且 `-Wl,--no-undefined` | `sim host baselines`、`sim scenario`、`sim sizes` 等（都要一个可用的 `build/sim.exe`）；链接选项固定在 `tools/build.py:369` | 门禁全绿；`--clean` 全清重编后仍全绿 |
| 2 场景脚本全 PASS | `sim scenario`（跑 `scenarios/smoke.json`） | 每条 `held`，退出 0 |
| 3 基线比对 | 宿主 `sim host baselines`；设备格式 `sim device path` + `sim device capture all`；真机 `device_capture.py --all` | 全 `same`；真机那半 **NOT RUN** |
| 4 长跑十分钟 | `sim soak short`（12 s 版，每次门禁都跑）；十分钟是手工一次，结果记在本文 | `frames>0`，且实际时长 ≥ 请求的 95% |

另外两道覆盖"改了什么会悄悄变"的：`sim opt levels`（`-O0` 与 `-O2` 出同一批像素）、
`sim doc facts`（本文的数字对着文件树核，包括路径是否存在）。

### 只跑一条轨：`--only`

改 sim 的时候不需要等整批。`python .agents/tools/gates/check_all.py --only sim` 只跑名字含 `sim` 的
那一段（自动带上 `sim build`）；实测（2026-11-30）**整批 101 道 832.7 s → 这一轨 43 道 125.2 s**。
两个数都会随树变，所以本文只留这一次实测的日期；要现在的数，`--list` 数一遍。
`--list` 列出门禁名，`--selftest` 验选择器本身（选错的批次会"通过"，因为它测的是别的东西）。

它按**名字**选，所以有两类门禁它抓不到，改到相关文件时要另外跑：

| 你动了 | 还要跑 |
| --- | --- |
| `tools/flashtools/flash_cli/shot.py`、`pathwise tests` | `python .agents/tools/gates/check_all.py --only "shot golden"` |
| `tools/flashtools/flash_cli/capture_log.py`、`line_until.py` | `python .agents/tools/gates/check_all.py --only "capture until"` |

`python .agents/tools/gates/check_all.py --audit-rail` 把这件事的一半变成了机器检查：**凡是命令里跑了
sim 目录下脚本的门禁，名字里必须有 `sim`**，否则它永远进不了快轨。2026-11-28 实测 87 道
里 0 条违规——这条闸守的是"下一个人加门禁时不会想到轨"。

顺带把"重复编译"这个猜测证伪了：sim 那段只有 78 s（14%），`sim build` 在热树上 2.3 s，
`-O0` 有独立的 `build/obj/.../o0` 对象树、不互相踩。**账单的大头不在编译器，在别处**。

还有一道验的是**门禁本身**：`sim gate teeth` 把这些工具对着**故意做坏的副本**跑一遍——
基线改一个像素（并把旁证的 sha 一起改掉，否则先被完整性检查拦住）、场景里加一条不可能成立的
断言、README 写错源文件数、拿一段非 SHOT 文本当日志、README 里写一个解析器根本不接受的开关、
`ui_scrshot.c` 把校验和字段从 6 位改宽（C 照样编译，只有比对的人会发现）、跳过账本删掉一条目、
`capture_log.py` 让 `--until` 变成空操作、`line_until.py` 不再要求标记在行首、
某个工具多出一条没写进文档的退出码、门禁表里指向一个不存在的脚本、`--only` 的选择器变成
"永远返回全部门禁"——每条都必须红，且红在指定原因上；同时要求没坏的副本保持绿，防止
"永远红"的检查器蒙混过关。副本全在临时目录，不碰工作树。**场景数与门禁数写在
`gate_teeth.py --list` 里**（2026-11-30：14 个场景 / 13 道门禁；批里的 `sim plan facts`
核这两个数，所以它们红就说明本文或计划页过期了）。

### 屏幕里到底有什么：`--dump-tree` 与 `screens.py`

基线证明"这张图非空且各不相同"，但说不出**是谁的图**。模拟器能说：`--dump-tree` 在渲染后
按深度优先打印活的 LVGL 控件树（类、盒子、label 文本），不需要窗口、不需要设备、不需要截图。

顺着它看到的事实（2026-11-28 实测）：`baji` 页在 (136,24) 有个 88×38 的 `btn`，label 写着
`Unbind`；`time` 页是四张 `img`（表盘+指针，没有文本）；其余四页**零控件**——SquareLine 把
整页导成一张 360×360 背景图，页面结构在运行时只剩一个背景图指针。这不是缺陷，是导出方式，
但它决定了"内容断言"能断言什么。

`python sim/tools/screens.py --check` 逐屏核对 `scenarios/screens.json` 里的期望（加 `--save out/shots` 时**同一次渲染**顺手存 `<屏名>.ppm`，见下面第 6 条的说明）：

1. 模拟器报告的**活动屏名**就是要求的那个（静默回退到别的页面，看起来和成功一模一样）
2. 控件数不少于期望值（另设 64 个的兜底上限）
3. 期望的 label 文本在树里（`baji` 的 `Unbind` 就是那条会说话的断言：页面静默失败会留下背景图、丢掉按钮）
4. **每个控件盒子都在 360 面板内**——`x+w > 360` 是跑到屏外，圆屏比方屏更不容忍
5. 期望的控件处于期望的状态（`disabled_labels`），以及**点击的后果**

`--save <dir>` 让判定为"这页不对"时能直接看图，而且**图和树来自同一次渲染**（`--snapshot` 就加在那条 argv 上）——不会出现"树说按钮挪了、图是上一版"的分叉。实测（2026-11-28）：六屏存出的帧与 `snapshots/` 里同名基线**逐字节相同**，顺带证明 `--stats`/`--dump-tree` 不扰动像素；六张图两两不同，即六个不同画面。

树行现在带状态字：`TREE <深度> <类> <x> <y> <w> <h> <flags> "<文本>"`，flags 是
`d`=disabled、`h`=hidden、`c`=clickable 的任意组合，没有就是 `-`。另外 `TREE-LAYER top`
之后是顶层：`lv_msgbox_create(NULL, ...)` 把对话框放在顶层，**只看屏幕会看不见它**——
那看起来和"点了没反应"一模一样。

### 到达的帧是不是造出来的那一帧：`goto_same.py`

产品靠动画切页（`ui_load_scr_animation`，菜单点击走的同一个调用），模拟器也能直接构造一屏
（`--screen X`）。两者不一致时，**基线描述的是"怎么走过去的"，不是"那一页"**。

`python sim/tools/goto_same.py --check` 把每屏各拍两次——直接构造一次、从 `time` 页导航过去
一次——要求两个 PPM **逐字节相同**；时钟用 `--time` 在两次运行里都钉死，否则时间页自己就会
因为指针走了而不同，真漂移会被噪声埋掉。

第一次跑就抓到一屏：`time` **DIFF**。原因是 `watch_earth_2015_update_time()` 只在两条初始化
路径里被调用，`--goto` 没有——**导航到时间页时重建出来的表盘画的是另一个时刻**。现在三条路径
共用一个 `sim_apply_clock()`，六屏全 SAME：

```
[goto-same] 6 screen(s): the navigated frame is byte-identical to the directly built one
```

这条检查的价值就在那个 DIFF 上：它是一条**产品级的"同一页"主张**，而不是又一张截图。

**菜单不在这条检查里，而且不该在**：它是根屏——`--scene app` 不带 `--screen` 时由 `setup_ui()`
直接建出来的那一个，没有"从别处导航过来"的第二条路径可比。`--goto menu` 会被直接拒绝：

```
[sim] --goto menu: unknown screen; compiled screens: time baji attuition salary positioning mp3
```

菜单自己那半由 `screens.py` 管（身份 + 控件数 + 文案 + 越界 + **滑一下抽屉从 Watch 变 Photos**），
两边合起来才是完整的：**能导航的比两面，根屏比一次**。

### 点击的后果：`Unbind` 为什么点不动

`baji` 页那个 `Unbind` 按钮是**禁用**的（`dc`），因为 `app_menu.c:284` 在
`baji_photo_mqtt_get_bind_status() != BOUND` 时给它加了 `LV_STATE_DISABLED`；模拟器里没有
绑定的设备，所以它就该是禁用的。

于是 `screens.json` 给 `baji` 写的是 `"tap": {"x": 180, "y": 43, "expect": "no-change"}`：
点按钮中心 (180,43)，**控件树必须一个字节都不变**。这条负向断言同时证明了三件事——
点击被投递了（`--stats` 的 `input=2`：按下+抬起）、被投递到了一个禁用的控件上、没被背景图接走。

"投递"是断言的一部分：一个从未到达的点击同样什么都不改变，看起来完全一样。所以期望里写
`no-change` 时还会核对 `input >= 2`，否则报"tap was not delivered"。

`--list` 里的 `reachable=` 列的就是这些条件下的可点 label（当前六个屏全是空：四个页面没控件、
`time` 只有 `img`、`baji` 的按钮禁用）。要走到"点一下页面真的变"这一步，需要一台绑定了设备的
真机——**NOT RUN**。

```
[screens] 6 screen(s) match, 6 widget(s) seen, all inside the 360 panel
```

### 基线是不是"对的"那张：`plausible.py`

`baselines.py --check` 只回答"这张图变了没有"。它答不了"昨天那张是不是这个界面"——
**把 mp3 基线在时间页开着的时候抓下来，之后每一次比对都会同意它**，而且永远同意。

`python sim/tools/plausible.py --check` 问的是比对问不出来的三件事：P6 头与 `w*h*3` 字节、
画面非空（≥8 种颜色、圆盘内 ≥5% 与角点不同）、**11张基线两两不重复**（唯一的例外是
`watch.ppm == app-time.ppm`，`sim_main.c:740` 写明"watch 场景就是时间页，保留为别名"）。

```
[plausible] 8 baseline(s): 7 distinct pictures, 1 documented alias pair(s), none empty
```

实测（2026-11-28）六张 app 基线是**满幅**的：白色页面背景一直铺到四个角，圆盘外还有
4–11 种颜色，因为产品画的是整方块页面、真机面板是圆的把角遮掉；`ui.ppm` 与 `watch.ppm`
只在盘外边缘有 ~380 px 的光晕。两种形态都合理，所以这里**不检查角点该是什么颜色**——
那只会把今天的截图固化成规则。

最后那条是最贵的沉默失败：选择器坏了不会失败，它会**把整批全跑一遍、十分钟，然后报你要
跳过的那个全绿**。

要扫整个目录的两道（`sim exit codes` 扫 `sim/tools`、`gate inputs` 扫门禁表）没法用单个文件注入，
所以那两条的"坏副本"是**把整棵树/整个目录复制过去**——工具都从 `__file__` 推自己的邻居，
副本因此自洽，这恰好也证明了它们不是靠工作树里的偶然而通过。

这个数字值得说清楚：**有牙的只有 `gate_teeth.py --list` 列出来的那些**，别的都是主张。
两个数都不写在这里——门禁表在 `.agents/tools/gates/check_all.py` 的 `GATES`（`--list` 直接数），
牙的清单在 `gate_teeth.py --list`（2026-11-30 那天是 14 个场景 / 13 道门禁，这两个数由
批里的 `sim plan facts` 守着，改了树就红）。别把"门禁数"当成"保证数"——
`--list` 列出来的才是证据，没列出来的是待办。`capture until` 那两条尤其值得看：它们证明的是
**"选项退化成空操作"**这种最安静的腐烂——`--until` 不生效不会让任何东西失败，只会让抓帧
悄悄变慢，而它的测试仍然报绿。

### 到这儿停手：加牙也有边际收益

teeth 自己从 17 s 涨到 36 s（约占跑批 6%），而且**每颗牙的成本至少是它守护的那道门禁的
运行时间**。剩下那些没牙的绝大多数是集成门禁：给 `sim soak short`（12.5 s）加一颗牙要跑两遍、
`artifact bundle unit`（96 s）和 `task plan unit`（129 s）更不用说——**为了证明一个已经很贵的
检查会失败，再付一次同样的钱**，不值。

所以往后的判据是两条同时成立才加牙：

1. 门禁本身是**亚秒级**的（加牙的代价可忽略）；
2. 它的失败模式是**沉默的**（坏了不会报错，只会悄悄少验一点）。

不满足这两条就靠 selftest 和 code review，并且**像上面这样把"没有实证"写出来**——
诚实地说"其余那些是主张"，比假装"全都有牙"有用得多。

**开关名在三处一致**（2026-11-28 加）：`sim flag docs`（`tools/flagdocs.py`）从 `sim_main.c`
里分别抽出**解析器接受的**（`strcmp(argv[i], "--x")`）、**`--help` 印出的**、
**README 表格里列的**三组 `--name`，做集合比对。加这道门时抓到的两条：`--shot-scale`
与 `--help` 能被解析、也印在帮助里，但 README 表格里没有——**照表格找开关的人会以为它们不存在**。
现在三处完全一致（数由这道门禁自己数，本文不手写——写死过一次，就是它抓到的）。

**退出码也是契约**（2026-11-28 加）：`sim exit codes`（`tools/exitcodes.py`）静态解析每个工具的
`main()`/`selftest()` 能 `return` 的数字，和它 docstring 里 `Exit codes:` 那一行比对——**能产出
却没写进文档**算失败（调用方会被意外码打中），文档写了但静态看不到只提示（`main()` 委托给
子函数时属正常）。加这道门之前，15 个工具里只有 4 个写了退出码说明；现在 15 个全对上，
`sim.exe` 自己的 `1`（自检失败）也补进了上面那张参数表。

**门禁不靠“跳过”变绿**（2026-11-28 加）：`.agents/tools/gates/check_all.py` 现在先跑一道 `sim build`（真把
`sim.exe` 编出来）、再跑一道 `sim opt build`（编 `-O0` 版本），然后才轮到需要它们的门禁；
原来带 `--skip-missing-sim` 的五道门禁都不再带这个参数——**缺 exe 现在是失败，不是“跳过”**。

加这道门时立刻抓到一件旧事：`sim opt levels` 在缺 `-O0` 版本时打印
`[optcheck] no executable for -O0 …: SKIPPED, no level compared` 并**退出 0**。
也就是说“改优化级别不改像素”这条结论，有段时间是没人真验过的——门禁列里它是绿的。
现在它每次都比（3.1 s）。全新检出实测：删掉整个 `build/` 后跑一轮，`sim build` 74.7 s、
`sim opt build` 70.8 s，其余照旧，**74/74 且没有一行 skipped 汇总**。

跑批器还会在末尾点名“哪些门禁什么都没验”（`skipped: N gate(s) checked nothing: …`），
所以将来谁再加一个会跳过的门禁，会在这里露出来。

## 设备基线的整条链路（宿主上已跑通）

设备侧只剩"固件里那个钩子"没有，其余四段**都是真的**，而且今天就能端到端跑：

```
产品 flush → ui_scrshot.c（固件的编码器）→ SHOT 文本行
           → flash_cli/shot.py（固件的解码器）→ PNG
           → compare_device.py → 宿主基线
```

```powershell
python tools/device_path.py                 # 六屏，scale 1
python tools/device_path.py --shot-scale 2  # 半分辨率也走一遍
python tools/device_path.py --selftest      # 只测命令编排，不需要 exe
```

### 一条命令做完设备那半（板子插上就跑）

```powershell
python tools/device_capture.py --screen time      # 自动找 "Lierda At Port"，抓一次、解码、比对
python tools/device_capture.py --all              # 六个屏各抓一次，最后一张总表（板子插上就跑）
python tools/device_capture.py --screen mp3 --full # scale 1（日志约 420 KB）
python tools/device_capture.py --screen time --rehearse   # 没板子：用模拟器的编码器产出日志，跑通后三段
python tools/device_capture.py --screen time --wait-marker "UI READY"   # 先等页面就绪，再要帧
```

`--wait-marker <文本>` 解决的是"抓取和启动赛跑"：先被动抓到这句话出现，再发 `AT+SCRSHOT`。
没看到那句话就 **exit 2 并说明"页面没起来，所以没要帧"**——不抓一张半截的帧去比对，
那样只会报成"设备不一致"。`--log` 回放与 `--rehearse` 没有端口可等，两者同用直接 exit 2。
不加这个开关时，命令序列和以前一字不差。

失败会分得很清楚：没板子 exit 2（带 `--skip-missing-port` 则显式 SKIP、exit 0），
抓到的日志 0 字节 exit 2（**0 字节是抓取失败，不是证据**），解码不出块 exit 1，
像素不一致 exit 1 并给出首个差异点与最大通道差。端口只按描述字符串匹配，不写死 COM 号。

`--all` 是"板子到了之后的第一条命令"：端口只探测一次，六屏顺次抓、解码、比对，最后一张表；
**环境问题（缺基线、无板、0 字节、截断）立刻停**，不浪费剩下五次抓取；像素不一致只让那一行
变红、其余照跑，最后 exit 1 并列出是哪几屏。宿主上可以整条演练（`--all --rehearse`），
实测六屏全 `same 180x180`：

```
[device-capture] screen       verdict
[device-capture] time         same 180x180 (compared at 180x180, ...)
[device-capture] baji         same 180x180 ...
[device-capture] attuition    same 180x180 ...
[device-capture] salary       same 180x180 ...
[device-capture] positioning  same 180x180 ...
[device-capture] mp3          same 180x180 ...
[device-capture] 6 screen(s): same
```

```
[device-path] time: same at scale 1
[device-path] baji: same at scale 1
... 六屏全 same，8.3 s
```

仿真器这边只加了一个开关：`--emit-shot <file>`（`--shot-scale 1|2`）。采样点放在
**LCD shim 的 `liot_lcd_write`** 里，也就是固件将来放钩子的同一个位置——这样预演的是
真路径，不是并行的另一条。

**这一步当场抓到两个真问题**（都是"只有在两端代码第一次见面时才会暴露"的）：

| 问题 | 现象 | 结论 |
| --- | --- | --- |
| 8 位扩展规则不同 | 同一帧在宿主 PPM 与 `shot.py` PNG 里差 1 个低比特，90,671/129,600 像素"不同" | 比对按 **RGB565 精度**（`--precision 565`，默认），因为面板只有 16 位；`--precision 888` 保留严格模式 |
| 半分辨率抽样规则不同 | `--shot-scale 2` 时两边差 43% 字节 | 设备是 `frame[(row*scale)*w + col*scale]`（**偶数采样**），PIL 的 `NEAREST` 不是；改为显式偶数抽样后逐字节相同 |

第二条尤其值得记：如果当时随手用 `Image.resize(NEAREST)`，将来接板子时会出现一个
**永远修不掉的"设备不一致"**，而原因在比对工具自己身上。

### 两端协议有编译器之外的约定

`ui_scrshot.c` 写、`shot.py` 读，中间没有类型、没有头文件、没有编译器——一端是 C 的
`snprintf`，另一端是 Python 的正则。改任一侧（少一个字段、`%04x` 写成 `%4x`、每个像素
从 6 位十六进制变成 8 位）都会在**插上板子那一刻**才暴露，这是最贵的暴露点。

`tools/shot_contract.py` 把这层契约做成静态比对，共 11 个键：

```
contract key     ui_scrshot.c                    shot.py
header_literal   SHOT v1                      SHOT v1
header_fields    3                            3
row_literal      SHOT                         SHOT
row_fields       4                            4
crc_digits       4                            4
trailer_literal  SHOT END                     SHOT END
trailer_fields   1                            1
stride           6                            6
prefix_digits    2                            2
color_digits     4                            4
checksum_mask    65535                        65535
```

**读不到某个键算失败，不算通过**——"契约没能验证"和"契约成立"是两句不同的话。字段数
按**线上**的字段算：`put_hex` 把像素追加在同一行，所以格式串的 3 个转换 + 1 个载荷 = 4 个字段。

实测（2026-11-28）：两边原样 11/11 一致；对**真实文件**的副本植入 7 处改动，全部点名：

| 植入 | 结果 |
| --- | --- |
| `i * 6u` → `i * 8u` | `stride: ui_scrshot.c says 8, shot.py says 6` |
| `%04x` → `%4x` | `crc digits: ui_scrshot.c says -4, shot.py says 4`（负数 = 空格填充，不是补零） |
| `SHOT v1` → `SHOT v2` | `header literal: …` |
| `SHOT END` → `SHOT DONE` | `trailer literal: …` |
| `{4}` → `{5}` | `crc digits: …` |
| `runs * 6` → `runs * 8` | `stride: …` |
| `r"SHOT END` → `r"SHOT STOP` | `trailer literal: …` |

```powershell
python tools\shot_contract.py            # 两栏对照表
python tools\shot_contract.py --check    # 不一致 → exit 1
```

## 设备基线还差什么（P3 的设备侧）

宿主侧已经闭环；设备侧的**比对工具**已就位，缺的是"从设备拿到一张帧"这一步：

```powershell
python tools/compare_device.py --device out\panel.png --baseline snapshots\app-time.ppm
python tools\compare_device.py --selftest      # 不需要板子，也不需要文件
```

它按整数倍处理尺寸差异：`screen_shot.py --scale 2` 抓到的 180×180 是面板的 2× 抽样，
**不能**和 360×360 全分辨率基线逐像素比（抽样已经丢掉了 3/4 像素），所以基线按同样的
整数抽样降到 180×180 再比，并在输出里说明这是较弱的断言：

```
[compare] same 180x180 (compared at 180x180, the capture's own resolution (2x subsampled))
[compare] DIFFERS 1 pixel(s) of 129600 (same size)
[compare]   first at (100,100), bbox (100,100)-(100,100), max channel delta 117
```

**但设备现在抓不到 watch 的帧。** 这个结论是查代码得出的，不是猜的：

| 事实 | 位置 |
| --- | --- |
| 产品 flush 只写面板，没有采样钩子 | `driver/src/lvgl/lvgl.c:112` `lvgl_lcd_disp_flush` → `liot_lcd_write` |
| 截图编码器存在且是纯逻辑 | `ui/ui_scrshot.c`（无 `lvgl.h`/无平台头，宿主可测） |
| 触发命令只认 demo 页 | `demo/src/demo_atcmd/demo_atcmd.c:97` 按 `HWDEMO_AUDIO_METER_EN` / `HWDEMO_BUTTON_TOUCHKEY_EN` 选 handler |
| 只有 demo 页接了自己的采样 | `demo_audio_meter_screen.c`、`demo_button_touchkey.c`、`demo_sample_ui.c`、`demo_ui_kit_ui.c` |

所以 `APP_*_EN` 的 watch 构建里没有 `ui_scrshot_sample` 调用、也没有 `AT+SCRSHOT` 注册。
要在设备上采到表盘/姿态/薪资/定位/播放器/baji 的帧，需要三处新代码（都属"新增"不改既有行为）：

1. `lvgl.c` 的 flush 里加 `ui_scrshot_sample(x1,y1,x2,y2,buf)`，用编译开关默认关闭；
2. app 构建注册一个触发命令（demo 侧已有 `ui_scrshot_emit` 的适配器可抄）；
3. `ui_scrshot.c` 挂进 app 构建的 Makefile。

这三步没有板子无法验证，所以**标为 NOT RUN**，不写进"已完成"。

**2026-11-28 更新：三处都写好了，默认关闭，只证到"编得过"。**

| 位置 | 内容 |
| --- | --- |
| `driver/src/lvgl/lvgl.c` | flush 里 `#if LVGL_SCRSHOT_EN` 采样，与 sim 的采样点同位 |
| `app/src/app_scrshot_at.c` | `AT+SCRSHOT`（半分辨率）/ `AT+SCRSHOT=1`（全分辨率）：整屏重绘一次并打 SHOT 行；失败码 `-1` 无屏 / `-2` 无帧缓冲 / `-3` 覆盖不全 |
| 工程 `Makefile` | `LVGL_SCRSHOT_EN=y` 才挂 `ui_scrshot.o` 与 `-D`；关闭时该文件编译成空 TU |

```powershell
.\build.bat build PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app LVGL_SCRSHOT_EN=y
.\build.bat all   PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app
```

关闭时宿主 11张基线逐字节不变（`baselines.py --check` 全 same）——这是"改产品源码必须能被证伪"的兑现。
触发走**客户 AT 表**追加（`LIOT_GetCustomer_ATtable_Size`），不替换 SDK 内置命令，写法同
`examples/CT4IT00YP00W_03/src/app_atcmd.c`。

**运行时仍 NOT RUN**：板子未插，`Lierda At Port` 不存在，所以 SHOT 行还没从真机出来过。

### 抓帧窗口与"截断不算证据"

帧是**文本**，走 115200 8N1（10 bit/字节 → 11520 B/s）。算一下就发现原来的默认值不可能对：

| 分辨率 | 帧大小 | 纯传输时间 | 旧默认窗口 | 结果 |
| --- | --- | --- | --- | --- |
| `AT+SCRSHOT`（scale 2） | ~105 KB | **9.3 s** | 30 s | 够 |
| `AT+SCRSHOT=1`（scale 1） | ~420 KB | **37.3 s** | 30 s | **必然截断** |

所以 `--seconds` 现在按分辨率取默认值（半帧 30 s / 全帧 90 s，均 >2× 纯传输时间），
不再是一个数字管两种帧。

更关键的是截断**必须被拒绝**，而不是被当成"设备不一致"。`shot.py` 对缺 `SHOT END` 的日志
只打印 `warning: 80 row(s) missing from the capture (drawn black)` 然后**照常出图**——
对"人想看张图"是对的，对"这条链要给判决"是错的。实测（2026-11-28，把演练日志按行边界
截到 100/180 行，每一行都完整、可解码）：

| 命令 | 结果 |
| --- | --- |
| `shot.py` 单独跑 | exit 0，`warning: 80 row(s) missing from the capture (drawn black)` |
| `compare_device.py` 比这张图 | **exit 1，`DIFFERS 11040 pixel(s) of 32400`**，first at `(1,100)`，bbox `(1,100)-(179,179)`——正好是缺的那 80 行 |
| `device_capture.py --log` | exit 2，`no SHOT END: the capture stopped before row 180: truncated capture, not compared` |

没有这一步，一个关早了的窗口会被记成"设备长得不一样"，然后有人去查一个不存在的 UI bug。
判定用的是 `shot.py` **自己的**正则（`import shot`，不重写一份），两读同一份线格式才是多余的
漂移面——那份契约由 `shot_contract.py` 对着 `ui_scrshot.c` 看着。

窗口现在还是**上限**而不是等待：`capture_log.py --until "SHOT END"` 一看到编码器的最后一行
就收工，全帧从"睡满 90 s"变成"约 40 s 拿到"。匹配器单独成模块（`flash_cli/line_until.py`）
并有两层测试：13 个用例专门盯字节边界（标记跨两次 `read`、逐字节喂、行首判定、tail 有界），
另 3 个用例用一个**假串口**跑真正的读循环，证明"停在标记处"且**标记之后一个字节都不再读**。

## 长跑（DoD 第 4 条）

计划的 PC 侧 DoD 要求"连续跑 10 分钟不崩"。这不是"某一帧长得对"能回答的问题，所以单独一个工具：

```powershell
python tools/soak.py --minutes 10          # 图上的数字就是这一次实测
python tools/soak.py --minutes 0.2         # 门禁跑 12 秒版
```

```
[soak] survived 600.0 s (600.1 s wall), 1268888 frame(s), 2115 frame/s, scene=app/time, repaint every frame
```

两个刻意的选择：

- **按墙上时间收尾**（`sim.exe --duration`），不是帧数：帧预算在每台机器上是不同的时长；
- **默认每帧强制重绘**（`--invalidate`）：空闲的仿真器只烧定时器、一帧都不画，那种长跑很弱。
  每帧整屏重绘才会把产品的 flush 路径反复走到。

## 当前边界

- 已实现：宿主编译、帧缓冲与 PPM 快照、SDL2 窗口（RGB565 纹理、脏矩形上传、
  expose/quit 事件）、面板表、尺寸参数化；**`liot_*` shim 的显示/定时器/GPIO/电源/触摸/
  RTC/NVM/音频**，以及 `ui_core` 的 8 个模块（`ui_disc`/`ui_nav`/`ui_page`/`ui_place`/`ui_scrshot`/
  `ui_swipe`/`ui_touch`/`ui_widgets`）host 编译——`--scene ui` 出来的就是产品 widget 画的页面。
- 输入：`--tap X,Y` 走产品自己的触摸链路（`liot_tp` 回调 → CMSIS 队列 → LVGL indev），
  `--slide X1,Y1,X2,Y2` 走同一条链路发按下/8 次移动/释放；窗口模式还把鼠标按下/抬起/拖动
  按 SDL 逻辑坐标映射成 DOWN/UP/MOVE。`ctp_bl_ts_init` 是桩（宿主没有触摸芯片）。
- 六块屏已上屏并可互相切换：`time`（表盘）、`baji`（拔机/相册）、`attuition`（姿态）、
  `salary`（薪资）、`positioning`（定位）、`mp3`（播放器）。菜单环形顺序即
  `g_app_menu_enabled_order`，也就是 `time → baji → attitude → salary → positioning → mp3`：
  **右滑一格到 baji、两格到姿态；左滑一格到 mp3、两格到定位、三格到薪资**，
  每条路径的落点都与直接构造该屏逐字节相同。
- 外设一律"诚实失败"：I2C 读返回错误（没有传感器，假装成功会把未初始化字节喂给页面）、
  音频全部 `L_AUD_ERR_NO_SUPPORT`、NVM 读回 0 字节（页面回到默认值）、RTC 是固定日期 +
  虚拟毫秒；定位页的联网服务线程直接返回、baji 页的联网/相册存取只保留 4 个链接桩
  （计划规定模拟器不联网），mp3 页的音轨/封面用空数组代替 `.incbin` 载荷。
  这些让帧只取决于输入序列，不取决于宿主环境。
- **帧数不是随手写的**：baji 屏在前 10 帧里陆续建子控件（`lcd_writes` 从 1 涨到 7），
  第 8 帧与第 10 帧的像素不同，第 10 帧之后才稳定。所以它的 run 写 `--frames 20`，
  基线也只能在稳定帧上取——帧数取小了会存下一张画到一半的图。
- 263 个源文件（2026-12-17 复核当前树）、约 67 s 全量重编（`_mp3_360x360.c` 是 9 MB 的像素源，只编其中一个色深分支；
  秒数沿用 2026-11-28 的旧树实测，未重测；分子也是那次旧树的实测值）。
  链接命令已超过 Windows 命令行上限，object 列表走 `build/link.rsp` 响应文件。
- 未实现：设备侧像素基线采样、性能与 CI。
- `--scene watch` 跑的是真 `setup_scr_time()` + `watch_earth_2015.c` + 4 张表盘图：同一时间两次
  运行快照字节相同，`--time 03:00:00` 与 `10:08:30` 有 2,587 个像素不同（指针真的转了）。
  时钟回调用的是桩（`time_digital_clock_1_timer`），时间由 `--time` 给定；
  `events_init.c` 是真文件，手势绑定就是从那里挂上的。
- **一次 flush 只搬"这一块"**：`sim_fb_write` 的源指针就是区域首像素——产品 flush 交来的是
  LVGL 的区域缓冲，`--scene sim/ui/watch` 的 direct 模式由 `sim_flush_cb` 自己把指针挪到区域原点。
  这里曾经多加过一次 `x1`，于是所有**比整屏小**的刷新都按自己的左边界横移：demo 页进度条的
  填充被搬到轨道右端（x 295..323，轨道 40..319），大号"10%"偏右 20 px，而面板（同一份 LVGL、
  同一套布局）画的是对的。参考帧抓不出这个——它也是同一条错路径写的；现在
  `demo_scene.py` 有一项不依赖参考帧的检查：填充必须从轨道左端长出来、大号标签必须居中，
  回归时会红（改回旧代码实测报 `the fill starts at x=295, the track at x=35`）。
- `--scene app` 跑的是 `driver/src/lvgl/lvgl.c` 原文件：`lvgl_disp_init()` 的 flush 走
  `liot_lcd_write`，`lvgl_index_init()` 的 indev 读 `touchMsgid`，与设备同一条路。
  它跳过 `lvgl_init()`（那只是建任务+等信号量），由帧循环直接驱动 `lv_task_handler()`。
  因为该文件的缓冲和 `hor_res` 写死 360，`--scene app` 只接受 360×360，其他尺寸报错退出 2。
- `--verbose` 在 app/watch 场景会打印手势方向和"渲染结束时当前是哪块屏"，用来区分
  "LVGL 没发手势"与"发了但没人接"——上一轮就是靠它定位到 `events_init.c` 还是桩。
