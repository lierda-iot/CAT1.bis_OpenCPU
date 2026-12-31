# 复盘：模拟器的图为什么会和真机不一样（一次 flush 搬错像素）

> 状态：已修复（2026-12-01 实测）
> 范围：`examples/L_CT4IT02_1698W/sim` 的帧缓冲搬运层；**产品代码、LVGL、`lv_conf.h` 一行没改**
> 读者：再遇到「模拟器上某块图位置不对、真机却正常」的人

这份文档只讲一件事：demo 页进度条的填充**画在轨道右端**、大号「10%」偏右 20 px，真机却
正常——它是怎么被查出来的、改了什么、以及你怎么亲手把它验回去。期望输出都是本机
2026-12-01 跑出来的原文；没做过的会写 `NOT RUN`。

## 0. 一句话

模拟器在把「这一块像素」写进帧缓冲时，**从错的一列开始取源**（多算了一次区域自己的
`x1`），于是所有**比整屏小**的刷新都按自己的左边界横移。真机不走这段代码，所以只有模拟器错。
已修，并补了一项**不依赖参考帧**的检查，这类 bug 以后会红。

## 1. 现象

| 页面 / 时刻 | 修复前 | 真机 |
| --- | --- | --- |
| `ui_kit`，值 10% | 填充 x **295..323**（轨道 40..319），左右两端各露一截 | 正常，填充贴左端 |
| `progress_bar`，5% | 轨道 35..324、填充 **295..309** | 正常 |
| 大号「10%」标签 | 中心 x **200**（屏幕中心 180） | 居中 |

用户的原话是「进度涨没有问题，但是位置有些不对，左右都有显示一部分」——**涨**是对的
（宽度 29 px ≈ 10%），**位置**是错的。

## 2. 为什么一开始会怀疑错对象

按"最可能"的顺序排除，每一条都留了证据：

| 怀疑对象 | 怎么验的 | 结论 |
| --- | --- | --- |
| 页面布局（居中/左右留白） | 打印控件本身：`coords=40,236..319,263`、`pad_l=0`、`pad_r=0`、`base_dir=0`(LTR)、`range=0..100`、`value=10`、`transform=0`、`radius=LV_RADIUS_CIRCLE` | 全部正常 |
| LVGL 这里被改坏了 | 取上游 `lvgl/v8.3.10/src/widgets/lv_bar.c` 与仓库里的做 diff | **0 行差异**，逐字节相同 |
| 是我这几轮改动引入的 | 拿已提交的参考帧 `snapshots/demo/ui_kit.ppm` 与当前帧比 | 该行像素完全相同 → 早就存在 |
| 是这一页特有的 | 换 `progress_bar` 页（它自己 `lv_bar_create`，不走 `ui_bar`） | 同样错 → 是共用路径 |
| 控件算错位置 | 临时把进度条改成左对齐再渲染 | 填充跟着跑到左端 → 位置**依赖对象位置**，不是常量偏移 |
| 真机是不是也这样 | 设备抓帧 `snapshots/demo/device/ui_kit-page1-180x180.png`（半分辨率） | 青色在 x 20..27 = 全分辨率 **40..54**，贴左端 → 真机对 |

到这一步才把范围收到「模拟器自己搬像素的那一段」。

## 3. 根因

`sim_fb_write()` 在算源指针时**多加了一次区域自己的 `x1`**：

```c
/* 修复前 */
const uint16_t *s = src + (size_t)(y - y1) * (size_t)src_stride + (size_t)x1;
```

两个调用方给的指针**本来就指向区域首像素**：

* 产品 flush 交来的是 LVGL 的**区域缓冲**（`stride = 区域宽度`，首像素就是区域左上角）；
* `--scene sim/ui/watch` 走 direct 模式，由 `sim_flush_cb` 自己把整帧指针挪到区域原点。

于是：`x1 == 0` 的整屏宽刷新（绝大多数）安然无恙，只有**小于整屏**的刷新按自己的左边界横移
——正好是进度条填充和大号标签这两块小区域。

```c
/* 修复后：源指针不再加 x1 */
const uint16_t *s = src + (size_t)(y - y1) * (size_t)src_stride;
```

```c
/* direct 模式由 flush 回调负责挪指针，两种源布局各自在自己的调用点处理 */
if (drv->direct_mode || drv->full_refresh) {
    stride = g_fb.width;
    px += (size_t)area->y1 * (size_t)stride + (size_t)area->x1;
}
else {
    stride = lv_area_get_width(area);
}
```

## 4. 证据（同一页、同一个值）

| 观察点 | 修复前 | 修复后 |
| --- | --- | --- |
| `ui_kit` 10% 填充 | x 295..323 | **x 40..68**（轨道左端 40） |
| `ui_kit` 大号标签中心 | x 200 | **x 179**（屏幕中心 180） |
| `ui_kit` 65% 填充 | 两端各一段 | **x 40..222**（从左边长出来） |
| `progress_bar` 5% 填充 | x 295..309、轨道 35..324 | **x 40..54**、轨道 40..319 |
| 设备抓帧 page1（半分辨率） | — | 青色 x 20..27 = 全分辨率 **40..54** |

修复后 `progress_bar` 5% 的青色跨度 40..54（15 px ≈ 280×5%）与设备抓帧换算出来的 40..54 一致。

## 5. 新检查：不依赖参考帧的那一问

参考帧抓不出这个 bug——它当年就是**同一条错路径**写出来的，所以「和参考帧一致」永远成立。
新增的 `check_fill_anchor`（`tools/demo_scene.py`）直接读帧，问两个用户会问的问题：

1. 填充是不是从轨道**左端**长出来的；
2. 大号标签是不是**居中**。

把旧代码改回去实测（红）：

```
[demo] FAIL ui_kit: the fill starts at x=295, the track at x=35 (the fill must grow from the left)
[demo] FAIL ui_kit: the big label is centred on x=200, the screen on x=180
```

修复后（绿）：

```
[demo] ok   ui_kit: the fill starts at x=40 (track x=40) and the label is centred on x=179
[demo] the demo scene is intact
```

demo 门禁因此从 30 项变成 **31 项**（`README.md`、`docs/verify-input.md` 已同步计数）。

## 6. 我如何验证

分三档，按愿意花的时间挑一档：**30 秒 / 5 分钟 / 15 分钟**。全部在
`examples\L_CT4IT02_1698W\sim` 下执行。

### 第 0 档：开窗看一眼（30 秒）

```bat
cd examples\L_CT4IT02_1698W\sim
python tools\build.py --feature demo
build-demo\sim-demo.exe --scene demo --demo ui_kit
```

期望：进度条从**左端**开始一点点长（每 500 ms +5%），大号百分比数字**居中**；轨道两端不
再有「各露一截」的怪相。页面停在 `1/3` 不动（开窗时不会自己巡演）。

### 第 1 档：命令 + 期望输出（5 分钟）

| # | 命令 | 期望输出 | 不对时的长相 |
| --- | --- | --- | --- |
| A | `python tools\demo_scene.py --check` | `[demo] ok   ui_kit: the fill starts at x=40 (track x=40) and the label is centred on x=179`，最后一行 `the demo scene is intact`（31 项） | 报 `the fill starts at x=295…` → 跑的是旧二进制（没重编） |
| B | `build-demo\sim-demo.exe --headless --scene demo --demo ui_kit --frames 240 --snapshot out\ui_kit.ppm` | 生成 388815 字节的 PPM | 尺寸/字节数不对 → 帧数或构建不对 |
| C | `python tools\run.py --check --demo ui_kit` | 一行 `ui_kit: same as …` | `DIFFERS …` → 参考帧或构建不是当前这版 |
| D | `python tools\plan_facts.py --check` | `10 count(s) match the tree` | 报计数与树不符 → 计划里的数字过期 |

想亲眼看「填充宽度确实跟着值走」：把 B 的 `--frames` 换成 `240` 与 `700` 各跑一次，
用任意看图工具比较 `out\ui_kit.ppm`（或用 `PIL`/numpy 量青色列范围：10% 约 40..68、
65% 约 40..222）。

### 第 2 档：全量门禁 + 红/绿自证（15 分钟）

```bat
python tools\check_all.py
```

期望结尾：

```
gates: 102  pass: 102  fail: 0
ALL_GATES_PASS
```

想亲手确认这道新门禁有牙：把 `src/sim_fb.c` 里那行改回 `… * (size_t)src_stride + (size_t)x1;`，
`python tools\build.py --feature demo`，再跑 `python tools\demo_scene.py --check`——应当看到
上面那两行 `FAIL … x=295 / x=200`；改回来重编即恢复绿。

## 7. 这类 bug 的通用判据（速查）

* **只有"小块"错、整屏背景对** → 先怀疑区域搬运，而不是布局；整屏宽的刷新 `x1 == 0`，
  天然把这类 bug 藏起来。
* **参考帧一直是绿的** → 参考帧可能是同一条错路径写的；要么找设备抓帧当基准，要么加
  「读帧提问」式的语义检查。
* **真机对、模拟器错** → 分叉点就在模拟器独有的那一段代码（这里是 shim + 帧缓冲搬运），
  LVGL 与产品代码往往是无辜的。
* **定位手法**：把出问题的控件挪个位置（如居中改左对齐）再看错位跟不跟着走——跟着走说明
  是相对的、和对象位置绑定的偏移。

## 8. 边界与未做

* 真机**整页逐像素**对照：`NOT RUN`（只做了 page1 半分辨率抓帧的目测级对照）。
* 其他**小于整屏刷新**的页面（mp3 进度条、pomodoro 弧等）随本次修复一起变，未逐页人工复核；
  自动覆盖靠 demo 门禁的 31 项 + 各页参考帧。
* 桌面窗口缩放 / DPR 路径未覆盖（同一段搬运，缩放只影响上屏，不影响帧缓冲）。
* 相关代码：`src/sim_fb.c`（搬运）、`src/sim_main.c`（direct 模式调用点）、
  `tools/demo_scene.py`（新检查）、`snapshots/demo/ui_kit.ppm`（重生成的参考帧）。
