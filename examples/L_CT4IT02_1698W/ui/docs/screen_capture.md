# 屏幕快照：把屏上的像素变成一张 PNG

> 位置：`ui/ui_scrshot.h` / `ui_scrshot.c`（设备侧编码器）+
> `tools/flashtools/flash_cli/shot.py`（宿主解码器）。
> 本文所有数字均为本板实测，注明日期；未测项明确标“未验证”。

## 1. 它解决什么

页面能编译、能启动、日志数字全对，仍然可能**长歪**：标签压住进度条、颜色反了、
本该是环画成了盘。这类问题只有"看一眼"才能发现，而"看一眼"天然不能自动化。

快照把"看一眼"变成一条可脚本化的链路：**设备把屏上像素编码成文本行打进串口 → 宿主把文本行还原成 PNG**。
于是截图可以进 AI 的上下文、进 PR 的证据、进门禁，而不再依赖人手按快门。

它的定位是**底座能力**，不是产品功能：任何页面只要调两行就能拍，拍到的永远是"屏上真实显示的那一帧"。

## 2. 数据流

```text
 页面绘制
    │  LVGL 渲染到 flush 回调
    ▼
 ui_flush_cb（ui_widgets.c）
    ├─ 圆屏遮罩：四角在圆内→整块直通；跨界块按行裁剪，界外置黑
    ├─ 把这一块交给 lv_lcd 刷到面板        ← 屏上显示的就是这份
    └─ ui_scrshot_armed() 为真时：ui_scrshot_feed(x1,y1,x2,y2,pixels,stride)
                   │  按行 memcpy 进 360×360 RGB565 缓冲（遮罩之后的像素）
                   ▼
              ui_scrshot_capture()
                   ├─ ui_scrshot_begin()    malloc 259,200 B，状态 ARMED
                   ├─ lv_obj_invalidate(scr) + lv_refr_now(NULL)   强制整屏重绘
                   └─ ui_scrshot_finish()   覆盖像素 ≥ 129,600 才置 READY，否则 IDLE
                   ▼
              ui_scrshot_emit(scale)
                   ├─ 逐行 RLE（count 2 位 + rgb565 4 位十六进制）
                   ├─ 每行前缀 SHOT <y> <runs> <sum>，逐行 16 位校验和
                   ├─ 头 SHOT v1 <scale> <rows> <cols>，尾 SHOT END <rows>
                   └─ free 掉 259,200 B
                   ▼
              串口（115200 8N1）→ 日志文件
                   ▼
              python tools/flashtools/flash_cli/shot.py --log <日志> --out out/x.png
                   ├─ 按 SHOT v1 切帧（一次开机可能有多帧）
                   ├─ 逐行重算校验和，不符就报错退出（exit 2）
                   └─ RLE 展开 → RGB888 → zlib 写 PNG（--zoom 最近邻放大）
```

关键顺序：**先遮罩、后入缓冲**。所以快照里四角是黑的，和面板上看到的一致；
这也是为什么快照能反过来验证遮罩几何（见 §9）。

## 3. 关键决策与取舍

| 决策 | 选择 | 为什么不是另一种 |
| --- | --- | --- |
| 抓帧机制 | 复用 flush 回调自建缓冲 | `LV_USE_SNAPSHOT` 要打开 LVGL 配置并依赖 lv_canvas 路径，成本和不确定性都高；flush 回调本来就有像素 |
| 缓冲来源 | 堆 `malloc(259,200)` | 不必静态缓冲：`malloc` 本来就落在 PSRAM 堆上（`liot_rtos_malloc` → `pvPortMalloc_CUST`，实测 `total=5324540`），整帧占 5%。**2026-12-02 更正**：早先"本 SDK 无 PSRAM 堆 API、PSRAM 已判死"的说法不成立——缺的只是 `liot_rtos_psram_malloc` 这个符号，堆本身由内部内存实测确认 |
| 整帧 vs 分块流式 | 整帧 | 分块要处理"两帧之间页面变了"的一致性问题；整帧 + 强制重绘只花 259 KB 和一次刷新 |
| 传输格式 | 文本十六进制行 | 串口日志通道只有文本；文本可 grep、可 diff、可贴进 issue，不需要额外协议和波特率协商 |
| 每行校验和 | 有（16 位颜色和） | 串口丢行是常态。没有校验和，丢行会产出"看起来有点怪"的图，而不是一个明确的错误 |
| 采样 | tour `scale=2`、tap `scale=1` | 全分辨率文本量约 2.4 倍（实测 9,590 → 22,670 字符/帧）；`scale=2` 够判断布局与形状，但会掩盖文字相撞，所以量字形要看 tap 那张 |
| 覆盖不足 | 直接失败 | `ui_scrshot_finish()` 要求覆盖像素 ≥ 129,600。部分刷新下产出半张图比失败更糟——它会让人以为是 UI 坏了 |
| 触发 | 页面调用 + 开机自动走一遍 + tap 全分辨率 | 无人值守也要有证据；而"只在 tap 时拍"意味着必须有手指在设备上 |

## 4. 触发与时序

模板页（`demo_ui_kit_ui.c`）的用法：

- **tap**：原本只打日志，现在同时置 `g_kit_shot_pending`，下一 tick 抓一帧。
- **开机 tour**：页面切换（`UI_NAV_SHOW`）后 900 ms 抓一帧；抓完自动走下一页，
  三页走完用 `LONG_BACK` 回根页。上限 4 帧（`DEMO_UI_KIT_SHOT_MAX`），防止页面自我重入刷爆日志。
- 一次开机因此得到 **4 帧**：UI KIT / LIST / SHAPES / 回根页。

时序上必须在 **LVGL 定时器任务**里抓：`ui_scrshot_capture()` 会调 `lv_refr_now()`，
在别的任务里调等于跨任务操作 LVGL。抓帧期间若又来一次抓帧请求，
`ui_scrshot_begin()` 因状态非 IDLE 直接返回 false，不会重入。

## 5. 线格式

```text
SHOT v1 2 180 180
SHOT 0 2 ffff 5a00005affff
SHOT 1 2 ff86 5a00005a8601
...
SHOT END 180
```

| 行 | 字段 | 含义 |
| --- | --- | --- |
| `SHOT v1 <scale> <rows> <cols>` | 3 个整数 | 帧头。`scale` 采样倍数，输出 `rows×cols` |
| `SHOT <y> <runs> <sum> <hex…>` | y、run 数、16 位校验和、载荷 | 一行像素。run = `2 位 count` + `4 位 rgb565`，count ≤ 255 |
| `SHOT END <rows>` | 行数 | 帧尾；缺失时解码器只告警（可能是日志被截断） |

校验和 = 该行所有 run 颜色值之和（`uint16_t` 截断），解码时逐行重算比对。

## 6. 宿主工具

```powershell
# 解最后一帧
python tools/flashtools/flash_cli/shot.py --log out/boot.log --out out/shot.png --zoom 2

# 解第 2 帧（一次开机多帧时）
python tools/flashtools/flash_cli/shot.py --log out/boot.log --index 1 --out out/page2.png --zoom 2
```

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--log` | 必填 | 含 SHOT 行的日志文件 |
| `--out` | 必填 | 写出的 PNG |
| `--index` | `-1` | 第几帧（0 起；负数从末尾数）；越界退出码 2 |
| `--zoom` | `1` | 最近邻放大倍数（`scale=2` 的帧用 `--zoom 2` 恢复屏上尺寸） |

- **只依赖标准库**：`argparse` / `re` / `struct` / `sys` / `zlib` / `pathlib`。不装 PIL。
  （需要装包的工具，一半用户跑不起来。）
- 校验和不符、run 截断 → 报错并以非 0 退出；没有 `SHOT v1` 头 → 退出码 2。
- 图只落 `out/`（gitignore），不入库。

## 7. 所需资源

| 项 | 数值 | 来源 |
| --- | --- | --- |
| 运行时堆峰值 | **261,410 B** = 整帧 259,200 B（360×360×2）+ 行缓冲 2,210 B（`48 + 6×360 + 2`），`ui_scrshot_begin()` 一次申请，`emit`/失败的 `finish` 一次释放 | 设计值；设备 `heap total=5324540 free=5243212`（2026-11-25 15:30） |
| 静态 RAM | **0 B**（行缓冲随帧一起在堆上；此前是 2,210 B 静态数组） | 构建产物 bss 5,184 → 2,992 B |
| Flash | **约 +1.1 KB**（elf 1,262,256 → 1,263,404，P1→P2）；可移植化 +280 B（1,264,944 → 1,265,224） | 构建产物对比，2026-11-25 |
| 串口带宽 | **约 9.0–9.6 KB/帧**；115200 8N1 ≈ **0.8 s/帧** | 4 帧实测字符数 9,007 / 9,047 / 8,509 / 9,446 |
| 主机解码 | **0.275 s**（含写 PNG，360×360，`--zoom 2`） | 本机实测 2026-11-25 |
| 基线比对 | **0.30 s**（4 帧解码 + 2 页逐像素），基线 3,293 B 入库 | 本机实测 2026-11-25 |
| 主机依赖 | Python 3.10+，纯标准库 | `shot.py` 导入清单 |
| 设备侧抓帧耗时 | **未验证** | 未用计时器测量；只知它会触发一次整屏重绘 |

堆的余量说明：整帧 259 KB 只占 free 的 5%，但它是**单次连续分配**——
长期运行后若堆碎片化，`malloc` 可能失败。失败路径是明确的：
`ui_scrshot_capture()` 返回 false，页面日志打 `shot failed written=<已覆盖像素>`，不会静默出图。

## 8. 分辨率：抓到的图能看出什么、看不出什么

采样是最近邻：`scale=2` 每 2 个像素取 1 个，再用 `--zoom 2` 放大回去。它不是"模糊"，
而是**每 2 列/行丢 1 列/行**。所以要点是：布局结论不受影响，字形结论会受影响。

同一页面、同一份代码、两种采样（2026-11-25 17:24 / 17:25 两次烧录）：

| 量 | `scale=1`（360²） | `scale=2`（180²，zoom 2） | 差 |
| --- | --- | --- | --- |
| 标题 "UI KIT" 行带 | y 33–44 | y 34–45 | 1 px |
| 页序号 "1/3" 行带 | y 52–61，宽 13 px，22 px 亮 | y **52–53 与 56–61 两段**，宽 8 px，16 px 亮 | 丢 5 列、2 行，中间一行整行丢失 |
| 页脚 "TEMPLATE" 行带 | y 313–322，宽 **74 px**，91 px 亮 | y 314–323，宽 **64 px**，64 px 亮 | 宽度缩 14%，亮度像素少 30% |
| 大号数字 | y 133–166 | y 134–167 | 1 px |

结论：

- **位置类判断可靠**：行带位置两种采样只差 1 px，中心、间距、上下关系不会因采样翻转。
- **字形类判断不可靠**：12 px 的文字在 `scale=2` 下丢掉约 30% 的笔画像素，10 px 高的页序号被切成两段。
- **最危险的一点：采样会掩盖"文字相撞"**。页序号原本和页脚用同一个锚点（`LV_ALIGN_BOTTOM_MID` +
  `UI_LAYOUT_HINT_Y`），两个标签叠印在同一行；在 `scale=2` 的图里它看起来只是"一堆糊掉的字"，
  而 `scale=1` 一看就是两个词压在一起。**低分辨率不会改变存在的重叠，但会让它看起来像图像质量问题。**

因此规定：**开机 tour 用 `scale=2`（快、够看布局），tap 用 `scale=1`（全分辨率，用来量字形）**。
要判断"字有没有压在一起"，永远看 `scale=1` 那张。

## 9. 已知限制

- **单缓冲、不可重入**：同一时刻只能有一帧在采；抓帧期间的请求被丢弃（返回 false）。
- **串口是唯一出口**：没有重传。丢一行 → 该行缺失，PNG 里画黑并告警；
  丢出校验和不符的整行 → 解码器报错退出（不会静默拼出一张错图）。
- **采样是最近邻**：`scale=2` 丢掉细节（细线、1 px 边框可能消失）。要 1:1 就传 `scale=1`，
  代价是文本量约 4 倍。
- **抓帧会打断动画**：`lv_refr_now()` 强制同步刷新，动画短暂停一帧。
- **无法注入输入**：要拍某页，必须让它真的显示在屏上。这也是模板页加开机 tour 的原因。
- **图标不可用与本文无关**，但同属"看屏"能力：内置字体不含 `LV_SYMBOL_*`（详见
  `demo_ui_kit.md` 的形状一节），所以快照里不会出现字形图标。

## 10. 实测证据

| 时间 | 场景 | 结果 |
| --- | --- | --- |
| 2026-11-25 16:05 | 仅 KIT 页，单帧 | `shot scale=2 chars=9590`，182 行 → 180×180；**四角纯黑 27,820 像素**，与遮罩计数 `clipped=27820` 相同 |
| 2026-11-25 16:36 | 开机 tour，4 帧 | 9,007 / 9,047 / 8,509 / 9,446 字符；LIST 页行带 y=**106–149 / 158–201 / 210–253**，与 `ui_place_row()` 计算值逐值相同 |
| 2026-11-25 17:08 | SHAPES 自检页 | ring 的 accent 落在半径 **59.8–70.1**，半径 55 内 **0 个** accent 像素（是环不是盘）；badge 64×28 与 pill 160×16 的像素范围与请求**完全相同** |

四角像素数这条最值得记：它同时证明了两件事——快照拍到的是**遮罩之后**的画面，
而且遮罩的几何与宿主测试里钉住的 27,820 一致。

## 11. 在自己的页面里用

设备侧（`ui_widgets.h` 已提供）：

```c
if (ui_scrshot_capture())          /* 强制整屏重绘并收像素；失败返回 false */
{
    (void)ui_scrshot_emit(2);      /* 2 = 180×180，一帧约 9 KB 文本 */
}
```

宿主侧：

```powershell
python tools/flashtools/flash_cli/shot.py --log <日志> --out out/shot.png --zoom 2
```

门禁：`python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level static`
里的 `l0_ui_scrshot_pipeline` 会检查编码器是否保持纯（不含 `lvgl.h`/`liot_`）、
flush 是否真的喂帧、`shot.py` 是否仍不依赖第三方包。

## 12. 代码地图

设备侧全部在 `ui/`，宿主侧一个脚本，证据链在测试与门禁里。

### 12.1 设备侧

| 文件 | 责任 | 关键符号（行号为当前版本） |
| --- | --- | --- |
| `ui_core/ui_scrshot.h` | 对外接口 + 线格式契约 | `ui_scrshot_sink_t`（行 40）`ui_scrshot_attach`(43) `ui_scrshot_begin`(47) `ui_scrshot_armed` `ui_scrshot_feed` `ui_scrshot_finish` `ui_scrshot_written` `ui_scrshot_emit` |
| `ui_core/ui_scrshot.c` | 缓冲、采样、RLE、发帧；**不含任何板级常量** | `ui_scrshot_begin(int32_t w, int32_t h)`(75) `ui_scrshot_feed`(100) `ui_scrshot_finish`(135) `ui_scrshot_emit`(182) `ui_scrshot_row`(152) `ui_scrshot_put_hex`(45)；常量 `UI_SCRESHOT_PREFIX_MAX 48`、`UI_SCRESHOT_LINE_MAX 2210`、`UI_SCRESHOT_PIXELS 129600`、`UI_SCRESHOT_BYTES 259200` |
| `ui_core/ui_disc.c` | 圆屏几何：决定"拍到什么" | `ui_disc_span` / `ui_disc_within` / `ui_disc_inset` |
| `ui_core/ui_widgets.c` | 把绘制、遮罩、抓帧接起来 | `ui_flush_cb`(231) 内先 `ui_flush_inside`/`ui_flush_mask`(82) 再 `ui_scrshot_feed`；`ui_scrshot_capture`(296)；`ui_scrshot_line`(121) 是 sink 适配到 `liot_trace` |
| `ui_core/ui_tokens.h` | 面板尺寸与布局 token | `UI_SCREEN_W/H`、`UI_SAFE_DIAMETER`、`UI_LAYOUT_*` |
| `demo_ui_kit/demo_ui_kit_ui.c` | 触发与时序（示例，不是能力本体） | `kit_shot(int scale)`(500) `kit_shot_schedule`(468) `kit_timer_cb`(649) 内的到期判断；tap 分支置 `g_kit_shot_pending`(410) |

调用链：

```text
ui_flush_cb ──遮罩──► lv_lcd 刷屏（屏上真实像素）
          └─ ui_scrshot_armed() ? ui_scrshot_feed(...)
ui_scrshot_capture() = ui_scrshot_begin → lv_obj_invalidate(scr) → lv_refr_now(NULL) → ui_scrshot_finish
ui_scrshot_emit(scale) → ui_scrshot_row × W/scale → sink(ui_scrshot_line) → liot_trace("%s\n")
```

### 12.2 宿主侧

| 文件 | 责任 | 关键符号 |
| --- | --- | --- |
| `tools/flashtools/flash_cli/shot.py` | 切帧、校验、RLE 展开、写 PNG | `split_blocks`(31) `parse_block`(51) `rows_to_rgb`(93) `zoom_rows`(119) `write_png`(133) `main`(155) |

### 12.3 证据链

| 位置 | 内容 |
| --- | --- |
| `ui_core/test/test_ui_nav.c` | 3 条纯宿主测试：覆盖不足拒发、emit 自校验往返、换色处拆分 run（498/514/591） |
| `ui_core/test/Makefile` | `ui_scrshot.o` 与 `ui_disc.o`、`ui_place.o` 一起编译进 `ui_nav_test` |
| `tests/autotest/l0/pages.py` → `case_ui_scrshot_pipeline`(827) | 编码器保持纯（无 `lvgl.h`/`liot_`）、flush 真喂帧、`shot.py` 不引第三方包 |
| 本文 + `demo_ui_kit/docs/demo_ui_kit.md` | 使用方式与实测数字 |

## 13. 怎么把它变成通用能力

"能用"是一次跑通；"通用"是别人在别的页面、别的工程、半年后还能用，而且不会用错。
下面是这件事成立的六个条件，每条都对应本仓已经落地的东西和它缺什么。

### 13.1 判据表

| 条件 | 具体做法 | 本仓状态 |
| --- | --- | --- |
| **1. 可移植的缝** | 编码器不 `#include` 平台头：`ui_scrshot.h/.c` 只依赖 `stdint/stdbool/stdlib/string/stdio` + `ui_tokens.h`；输出走注入的 sink，而不是直接 `liot_trace` | 已落地。宿主测试因此能直接编它 |
| **2. 显式成本** | 堆 259,200 B、静态 2,210 B、flash ≈1.1 KB、串口 ≈9–9.6 KB/帧、解码 0.275 s——全部写在文档里，调用方开之前就知道代价 | 已落地（§7） |
| **3. 版本化格式** | 头行带版本与三个尺寸字段：`SHOT v1 <scale> <rows> <cols>`。改格式就升 v2，旧日志仍可解析 | 已落地；解码器按头行切帧，不猜 |
| **4. 失败可见** | 覆盖不足 → `ui_scrshot_finish()` 返回 false（不产半张图）；`malloc` 失败 → `ui_scrshot_begin()` false + 日志 `shot failed written=N`；丢行 → 逐行校验和 → 解码器 exit 2 | 已落地 |
| **5. 触发不依赖人手** | tap（按需、全分辨率）+ 开机 tour（每页 900 ms、上限 4 帧），无人值守也有图 | 已落地 |
| **6. 证据闭环** | 宿主测试 + L0 门禁 + 模块文档 + 带日期的实测数字，四样都在 CI 里被检查 | 已落地 |

一句话总结这六条：**把"能拍一张图"拆成"纯编码器 + 注入出口 + 显式成本 + 版本化格式 +
可见失败 + 自动触发"，每一步都能被测试或门禁检查**，于是它从某个页面的技巧变成可以复制的能力。

### 13.2 迁移到新板 / 新工程的清单

1. **面板尺寸**：传给 `ui_scrshot_begin(w, h)`（设备侧由 `ui_scrshot_capture()` 传 `UI_SCREEN_W/H`）。
   编码器内部没有任何板级常量，所以换屏不需要改 `ui_scrshot.c`。
2. **圆形还是矩形**：矩形屏把 `ui_flush_mask` 的整段屏蔽掉即可；`ui_scrshot` 不关心形状——
   它只记录"面板最终收到什么"。
3. **接 flush 回调**：在刷屏前按 §2 的顺序加两行：`if (ui_scrshot_armed()) ui_scrshot_feed(...)`。
4. **接 sink**：`ui_scrshot_attach(<你的日志函数适配器>, NULL)`，例如 `liot_trace("%s\n", line)`。
5. **选采样**：先按 §8 的规则定 `scale`——布局证据 2、字形证据 1。
6. **算预算**：`帧数 × 每帧字符数 ÷ 11.52 KB/s` 必须小于你的抓取窗口（本仓 `flash.py` 默认 15 s，
   4 帧 × 9 KB ≈ 3.3 s）。
7. **加门禁**：照 `case_ui_scrshot_pipeline` 抄一份"缝是纯的、flush 真喂帧、解码器无第三方依赖"。

### 13.3 现在还不通用在哪

诚实列出来，才不会在别处踩：

- ~~面板尺寸是编译期常量~~：已改成 `ui_scrshot_begin(w, h)`，`l0_ui_scrshot_pipeline` 现在会因为
  `ui_scrshot.c` 里再次出现 `UI_SCREEN_*` 或 `ui_tokens.h` 而失败。
- **只支持 RGB565**：`uint16_t` 写死在 `ui_scrshot_feed/row/put_hex` 里。灰度屏或 RGB888 要改采样与 run 编码。
- **单缓冲、不可重入**：同一时刻一帧。要抓动画序列需要环形缓冲或"抓一帧写一帧"。
- ~~与工具链未打通~~：`vibe.py` 现在会在开机日志里自动解码所有 `SHOT` 块，写进
  `out/vibe-<时间>/shots/page-NN.png`，并把**仓库相对路径**列进 `verdict.json` 的 `shots`（见 §13.4）。
- ~~没有基线图对比~~：已有 `check_shot_golden.py` + `goldens/<工程>/`，默认精确比对，
  并接进 `vibe.py --golden` 与 `l0_ui_scrshot_golden`（见 §13.5）。
- **agent 不可发现**：`docs/AI_CONTEXT.json` 没有"能力注册表"字段，AI 不会自动知道"这块板能截图"。
  要么加一个能力块（需改 schema 与生成器），要么在 `demo_ui_kit` 的索引进里登记一行。

### 13.4 已经打通的一环：一条命令把图带回裁决

```powershell
python tools/flashtools/flash_cli/vibe.py --no-spec
```

输出（2026-11-25 17:54 实测）：

```text
shot 0: 180x180 scale=2 -> out/vibe-20261125-175410/shots/page-00.png
shot 1: 180x180 scale=2 -> out/vibe-20261125-175410/shots/page-01.png
shot 2: 180x180 scale=2 -> out/vibe-20261125-175410/shots/page-02.png
shot 3: 180x180 scale=2 -> out/vibe-20261125-175410/shots/page-03.png
boot: clean (43343 bytes captured, no panic markers; 4 capture(s) in out/.../shots)
RESULT: PASS (ok) - loop green end to end
```

`verdict.json` 里多一个 `shots` 数组，元素形如
`{"index": 0, "scale": 2, "rows": 180, "cols": 180, "file": "out/vibe-.../shots/page-00.png", "chars": 9645}`。

三条纪律：

- **图是证据，不是裁决**：坏块只记 `warnings`，不改变 PASS/FAIL。截图不该有能力让硬件闭环变红。
- **路径必须能从仓库根解析**：`shots[].file` 用 `_rel()`，仓库外写成 `<outside-repo>`。
  实现时发现 `vibe.py` 的 `REPO_ROOT` 少算了一级（指到 `tools/`），于是证据落在 `tools/out/`
  而路径又声明成 `out/...`——看着对、实际解析不到。已修正为仓库根并加单测锁住。
- **默认开、可关**：日志里有 `SHOT v1` 就解码，`--no-shots` 关闭；没有截图能力的固件不受影响。

### 13.5 从"证据"到"断言"：基线图

人看图只能发现问题，基线图能让问题**失败**。

```powershell
# 比对（默认精确：0 个像素、0 级色差）
python tools/flashtools/flash_cli/check_shot_golden.py --shots out/vibe-<时间>/shots

# 一条命令里带上比对
python tools/flashtools/flash_cli/vibe.py --golden --no-spec

# 重建基线（会覆盖，属于刻意动作）
python tools/flashtools/flash_cli/check_shot_golden.py --shots <目录> --write-baseline
```

基线按 **板 → 固件集** 两级存放：`goldens/<工程名>/<set>/page-NN.png`。

为什么要第二级：同一块板会烧不同固件，而两个固件的第一张抓帧都叫 `page-00.png`——
kit 模板 tour 出四张，示例页出一张。只按页号存会把示例页跟模板页拿来比。所以
`--set` 选固件集（默认 `default` = kit 模板 tour），`vibe.py --golden --golden-set sample`
选示例页那一套。

```powershell
python tools/flashtools/flash_cli/check_shot_golden.py --shots out/vibe-<时间>/shots --set sample
python tools/flashtools/flash_cli/vibe.py --golden --golden-set sample --no-spec
```

当前入库：`default/` 两页（180×180，kit 模板 tour 的静止页）、`sample/` 一页（360×360）。
`--write-baseline` 写到哪：给了 `--baseline` 就照写的目录（调用者说了算，不再擅自加层），
走默认 `goldens/` 则写进 `<板>/<set>/`——新固件因此不会覆盖别人的页。

**钉哪些页由目录内容决定**：没有基线的页记为 `skipped`。这是刻意的——模板页每 500 ms
让百分比自己往前跳，给它钉基线等于钉住时钟，只会得到随机失败。所以只钉静止页
（LIST、SHAPES），第 1 页与回根页（都是模板页）不钉，门禁 `l0_ui_scrshot_golden`
会检查"没有基线是动画页"。

两个旋钮，默认都关：

| 参数 | 默认 | 用途 |
| --- | --- | --- |
| `--max-pixels N` | 0（精确） | 允许 N 个像素不同（抗噪声） |
| `--max-delta N` | 0（精确） | 单通道差 ≤N 不算不同 |

默认取精确，是因为**渲染是确定性的**，这一点有实测支撑：2026-11-25 17:54 与 18:00
两次独立开机，LIST/SHAPES 两页与基线 `diff=0/32400`。既然能精确，就不要一开始就放宽——
容差应该在被证明必要时才引入，否则它会掩盖真正的位移。

失败时给出差异外框（`box=x..y`），这是唯一能让人/agent 直接定位的线索。实测两种典型回归：

| 人为改动 | 结果 |
| --- | --- |
| 整幅右移 1 px | `diff=863/32400 max_delta=247 box=x0..179 y0..179` |
| 80 个像素蓝色 +4 | `diff=80/32400 max_delta=4 box=x100..109 y40..47`；`--max-delta 4` 时判 ok |

代价：3 张基线共 9.8 KB，解码+比对 **0.30 s**，纯标准库（自己实现了 PNG 读，含五种行滤波）。

**第二个消费者（2026-11-25，示例页）**：这是"可移植"第一次被真机检验——`ui_scrshot.c`
一行没改，`ui_widgets.c`（kit 的屏主人）没链接，`demo_sample_ui.c` 只加了 40 行：
flush 回调里多喂一份、装 sink、开机 900 ms 后 `begin/refresh/finish/emit` 一次。

| 数字 | kit（模板 tour） | 示例页 |
| --- | --- | --- |
| 采样 | scale=2，4 帧 | scale=1，1 帧 |
| 日志量 | 每帧约 22 K 字符 | **39,441 B / 362 行** |
| 串口耗时 | 约 3.3 s/帧 | 约 3.5 s |
| 确定性 | 两页各 `diff=0/32400` | `diff=0/129600`（360×360 全分辨率） |

### 13.6 抓帧抓不到的那一半：flush 对齐看门狗（2026-11-26）

基线图能钉住"送进屏的像素"，但**钉不住"屏怎么显示这些像素"**。实测过的一条鸿沟：
示例页 `GOLDEN PASS diff=0/129600` 的同时，玻璃上有两条竖直红条、条内文字被挤歪。
原因是局部刷新块的**起始列是奇数**，而这屏走 4 线 QSPI、按 32 位字搬运——源地址只有
2 字节对齐时每个像素对错一位。抓帧路径自己会整屏重绘（x1=0），所以**永远复现不出来**。

`ui_scrshot` 因此多了一个不依赖采样的计数器：

```c
/* flush 回调里，每次都报，armed 与否无关 */
ui_scrshot_watch_block(area->x1);          /* 奇数起始列 → 计数 +1 */

ui_scrshot_watch_reset();                  /* 抓帧开始时归零，数字属于这一帧 */
lv_obj_invalidate(lv_scr_act());        /* 强制整屏重绘，x1 恒为 0 */
lv_refr_now(NULL);
liot_trace("[page] shot scale=%d chars=%d odd=%u\n", 1, emitted,
           (unsigned)ui_scrshot_odd_blocks());
```

宿主侧把 `odd=` 变成断言：`check_shot_golden.py` 默认读抓帧目录旁边的 `boot.log`，
**`odd=` 非零就 FAIL**，哪怕每个像素都对——因为屏上看到的东西会跟这张图不一样。
老固件没有这个字段时门禁不判（`None`），但会识别 `flush odd x1=` 那种逐条日志。

| 判据 | 结论 |
| --- | --- |
| `flush alignment: ok  no odd-start block (odd=0)` | 这一帧的每个刷新块都是偶数列起始 |
| `flush alignment: FAIL N block(s) started on an odd column` + 命中的那行日志 | 屏上会出现彩条，改整屏重绘 |

**为什么放在 kit 而不是页面里**：块几何是"所有走局部刷新的页面"的共性风险，不是示例页
的个性 bug；计数器 + 门禁让新页面在**第一次跑基线**时就被抓住，而不是等用户拍屏照。
细节与代价见 [能力卡：写屏对齐](../../../../docs/product/capabilities/lcd-flush-alignment.md)。

## 14. 未验证 / 后续

- **抓帧总耗时**（设备侧）：未测。若要放进交互路径，需要先量出它对动画的影响。
- **连续抓帧的堆碎片影响**：未测。4 帧 tour 已跑过（单次 `malloc` 复用同一个块），
  但长时间反复抓帧未做压力测试。
- **`scale=1` 全分辨率**：未在设备上跑过，只有格式与成本估算。
- **二进制压缩传输**：目前不做。文本行让日志可读、可 grep，代价是体积；若将来需要高帧率，
  可换成 base64 或直接走 USB 批量口。
