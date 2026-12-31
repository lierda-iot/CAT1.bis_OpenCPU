# 能力卡：抓帧回传（页面自己证明屏幕上是什么）

> 状态：已验证（2026-11-26，黄金 `GOLDEN PASS diff=0/129600`）
> 适用：任何"我想确认它到底长什么样"的页面——UI 迭代、样式回归、给用户的交付截图。
> 不适用：视频/动画录制（这里只抓整屏静态帧）、需要实时传输的场景。

## 1. 一句话

页面把**送进屏的那份像素**顺手复制一份，编码成若干行文本从日志口回传，宿主机解码成 PNG，
再和黄金图逐像素比对。它是"生成的页面到底长什么样"的唯一客观证据——
编译通过、日志数字正确，都不能代替看一帧。

## 2. 设计要点（为什么不是一个 `screenshot()` 调用）

| 点 | 做法 | 原因 |
| --- | --- | --- |
| 数据来源 | 在 LVGL 的 flush 回调里复制，**和给屏的是同一份像素** | 不重新渲染，不引入第二套绘制路径 |
| 便携性 | `ui_scrshot.c` **不 include `lvgl.h`、不 include 平台头** | 编码器可以在宿主上单测：解码回帧比对，逐字节 |
| 传输 | 文本行走日志口 | 板上没有别的通用回传通道 |
| 完整性 | 每行带 16-bit 颜色和校验；整屏覆盖不全就拒绝输出 | 丢一行会变成"半张图"，静默错图比没有更糟 |

## 3. 线路格式

```
SHOT v1 <scale> <rows> <cols>          /* 头，一次 */
SHOT <y> <runs> <checksum> <hex...>    /* 一行，从左到右的 run */
SHOT END <rows>                        /* 尾 */
```

- 一个 run = **6 个十六进制字符**：count(2) + rgb565(4)，count 上限 255；
- `checksum` 是该行(slice)颜色的 16 位和；
- **一行最多 80 个 run**（≈480 字符 + 行头）——见 §6 第 1 条，这是被传输能力逼出来的常量；
- 一行装不下时**同一 y 续到下一行**（同样的行格式 + 自己那片 checksum），宿主机按 y 拼接。

## 4. 两端的代码

```c
/* 板端：装一个 sink，把每行送到日志口 */
static void shot_sink(void *ctx, const char *line) { (void)ctx; liot_trace("%s\n", line); }
ui_scrshot_attach(shot_sink, NULL);

ui_scrshot_begin(360, 360);                       /* 尺寸是参数，不是板级常量 → 可移植 */
/* flush 回调里： */ if (ui_scrshot_armed()) {
    ui_scrshot_feed(area->x1, area->y1, area->x2, area->y2,
                 (const void *)color_p, lv_area_get_width(area) * 2);
}
if (!ui_scrshot_finish()) { /* 没覆盖满整屏：不是一张图，别 emit */ }
emitted = ui_scrshot_emit(1);                     /* scale=1 全尺寸，2 减半 */
liot_trace("[page] shot scale=%d chars=%d\n", 1, emitted);
```

```powershell
# 宿主机：抓日志 → 解码 → 与黄金比
python tools/flashtools/flash_cli/vibe.py <pkg>            # 烧录 + boot + 抓帧，产物在 out/vibe-*/
python tools/flashtools/flash_cli/check_shot_golden.py `
  --shots out/vibe-*/shots --set sample --max-pixels 0 --max-delta 0
```

黄金图在 `tools/flashtools/flash_cli/goldens/<板>/<set>/page-00.png`；
真的要改 UI 时用 `--write-baseline` 重定基线，**并在提交说明里写清为什么像素变了**。

## 5. 判据

| 现象 | 结论 |
| --- | --- |
| `[page] shot scale=1 chars=53993` | 编码完成，53,993 字符 ≈ 360 行 |
| 日志里 `SHOT v1 ...` + `SHOT END 360` 都在 | 传输完整 |
| `GOLDEN PASS (1 compared, 0 skipped)` | 与基线逐像素一致 |
| `diff=859/129600` 且集中在 y292..304 | 只变了那一带（例：改了一行提示文字），不是整屏崩 |

## 6. 坑

1. **长行会被日志口吃掉尾部**。实测（2026-11-25）：一个 222 run、约 1,360 字符的行回来时
   在 **1,002 字符**处被截断，解码出来是半行。所以 `UI_SCRESHOT_RUNS_PER_LINE = 80`，
   端到端跑通过的行长约 550 字符——**这是实测上限，不是审美**。
2. **复位后最早的两行 boot 日志必丢**（USB 重枚举，2026-10-18 实测）。抓帧要等第一帧
   稳定（本仓库用 `SHOT_DELAY_MS = 900`），不要把帧打印放在最前面。
3. **没覆盖满整屏就不许 emit**：`ui_scrshot_finish()` 返回 false 时输出的是"一张缺块的图"，
   比没有图更危险——它会让人以为布局崩了。
4. **scale=2 会丢 1 px 级细节**（细线、1 px 边框、字形的抗锯齿边），只在字符量实在太多时用。
5. **UI 文案一改，黄金图必须重定基线**，否则门禁红的是"预期内的变化"；反过来，
   **不该变的时候变了**才是信号——这正是它的价值。
6. **抓帧代码不进产品路径**：它在 `flush` 里只多一次 `ui_scrshot_armed()` 判断，
   不 armed 时零拷贝开销；但仍属调试设施，别在正式固件里长期 armed。

## 7. 搬到新页面要做什么

1. 页面的 flush 回调里加那 6 行（armed 判断 + feed），其余不动；
2. 起屏后延时 N ms 再 `begin/finish/emit`（N 要大于首帧冻结时间）；
3. `check_shot_golden.py --set <你的页面>` 建第一张基线；
4. 把 `GOLDEN PASS` 当成"看得见"的证据，写进交付记录——**它是唯一能替代人眼的机械证据**。

## 8. 证据与日期

- 360×360、scale=1：`[sample] shot scale=1 chars=53993`（2026-11-26）；
- 端到端：`GOLDEN PASS (1 compared, 0 skipped)`，`diff=0/129600 max_delta=0`；
- 截断阈值 1,002 字符与 80 run/行：`ui_scrshot.h` 的注释 + 2026-11-25 实测；
- 交付屏图：使用当前构建的屏幕抓取结果，与黄金图同源。
