# 能力卡：中文字体（全字库公共 + 每页自切子集 + 自动字表 + 两道门禁）

> 状态：已验证（2026-11-26，示例页用自己的字体真机抓帧 `diff=0`）
> 适用：任何要显示中文的页面。页面**不写字符表、不改生成器**：写中文 → 跑一条命令 → 自己的目录里生成字体。
> 不适用：用户自选内容 / 长篇正文 / 任意字（见 §6 档位账：那种需求要么加预算，要么换方案）。

## 1. 一句话

整套 CJK 字库 566,612 B（20,938 字）进不了这块板，所以仓库里**只留一份全字库**做公共资产
（`ui/fonts/lv_font_cjk16_simhei.c`，按字体命名，不按哪个 demo 命名）；**每个要显示中文的页面
自己切一份子集**，放在自己的目录里，字表由 `.agents/tools/fonts/build_ui_font.py` **从该页面的源码自动收集**。

公共的是**全字库 + 生成器 + 两道门禁**；私有的是**子集**——因为字数取决于这个页面写什么，
把它做成"全仓一份"会让每个页面替别的页面付字模钱，也让"这个字体属于谁"说不清。

```text
ui/fonts/lv_font_cjk16_simhei.c   公共：全字库（20,938 字 / 566,612 B / 6.1 MB 源）
demo/src/demo_sample/ui_font_zh16.c            私有：示例的子集（39 字 / 988 B 位图）
demo/src/demo_sample/ui_font.{c,h}             私有：示例的访问器（ui_font_zh() / _apply / _has）
.agents/tools/fonts/build_ui_font.py                    公共：收集 + 切子集 + 漂移检查
```

## 2. 事实（2026-11-26 实测）

| 项 | 值 |
| --- | --- |
| 全字库（公共） | `ui/fonts/lv_font_cjk16_simhei.c`：SimHei 16 px、1 bpp、`U+3000-303F` + `U+4E00-9FFF` = **20,938 字 / 85 段**，位图 **566,612 B**，C 源 6.1 MB。只有 `APP_LOCATION_EN=y` 时才链进固件（约 719 KB），示例页只链自己的 988 B |
| 示例字体（私有） | `demo_sample/ui_font_zh16.c`：**39 字**，位图 **988 B**，源文件 20,522 B，镜像约 **1.9 KB** |
| 字表来源 | **自动**：只扫该页面目录 + `ui_core` 的 `.c/.h` 字符串字面量（含 `"\xe5\xb7\xb2"` 这种 C 转义），**不扫 `test/`**、不扫别的应用 |
| 属性 | `1 bpp`、`line_height 17`、`base_line 3`、回落 `lv_font_montserrat_16`（数字/英文自动走回落） |
| API | 页面自己的 `ui_font.h`：`ui_font_zh()` / `ui_font_zh_apply(obj)` / `ui_font_zh_has(cp)` |
| 镜像余量 | 应用分区 1,867,776 B，示例镜像 1,721,920 B（92.2%），**余 145,856 B** |

## 3. 新页面怎么用（三步）

```bash
# 1) 生成这个页面自己的字体（--app 就是页面目录名，默认 demo_sample）
python .agents/tools/fonts/build_ui_font.py --app demo_weather
#    → demo/src/demo_weather/ui_font_zh16.c/.h + ui_font_zh16_chars.txt
```

```c
/* 2) 用生成的字体；数字/英文由 .fallback 自动接住，不必分两个标签 */
#include "ui_font_zh16.h"

lv_obj_t *title = lv_label_create(scr);
lv_label_set_text(title, "天气 北京 晴 26 度");
lv_obj_set_style_text_font(title, &ui_font_zh16, 0);
```

```make
# 3) 在页面自己的 Makefile 块里挂上（两行，跟着页面开关走，不进 ui_core）
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_weather/ui_font_zh16.o
```

想用 `ui_font_zh_apply()` 这种糖，就把示例的 `ui_font.c/.h` 复制过去改一个符号名——
40 行、零依赖，属于页面自己的便利函数，不进公共层。

第 1 步忘了也不会白屏到无解：`python .agents/tools/fonts/build_ui_font.py --check --app demo_weather`
会失败并打印这条命令。

## 4. 两道门禁（缺一不可，查的是不同的事）

| 门禁 | 命令 | 查什么 | 失败含义 |
| --- | --- | --- | --- |
| 字表漂移 | `build_ui_font.py --check`（`check_all` 的 `ui font unit`） | 重新扫该页面源码 → 与已提交字体逐字节比对 | 页面写了新汉字，字体没重生成 |
| 资产可复现 | `.agents/tools/build/check_assets.py`（清单条目 `ui-font-zh`） | 用提交的字符表重切位图 → 比对 sha256 | 有人手改了生成物，或字符表与产物不一致 |

第一道看"内容对不对"，第二道看"字节能不能复现"。只留一道，另一类错误就会静默通过。

## 5. 加字 / 换字怎么办

```bash
# 加：在页面源码里直接写新汉字 → 重生成（字表自动跟上，不需要手工维护列表）
python .agents/tools/fonts/build_ui_font.py
# 只想知道现在有哪些字
cat examples/L_CT4IT02_1698W/demo/src/demo_sample/ui_font_zh16_chars.txt
```

**为什么不手工维护字表**：手工列表一定会漏（漏了就是屏上白块），而且每加一句文案要改两处。
自动收集把"字表"变成代码的派生量：页面的文案就是字表的唯一真源。

## 6. 档位账：想要"任意汉字"要花多少

`build_ui_font.py --tier` 提供三档（位图为实测值，镜像≈位图 + 8 B/字 + 16 B/字区段）：

| 档位 | 命令 | 字数 | 位图 | 镜像估计 | 能否进当前余量 145.8 KB |
| --- | --- | --- | --- | --- | --- |
| `ui`（默认） | 无参数 | 39（随该页文案生长） | 988 B | ~1.9 KB | ✓ 几乎免费 |
| `common` | `--tier common` | 3,755（GB2312 一级整级） | 92,818 B | ~163 KB | ✗ 超 17 KB |
| `gb2312` | `--tier gb2312` | 6,763 | 180,630 B | ~291 KB | ✗ 超一倍 |
| 全字库 | — | 20,938 | 566,612 B | > 1 MB | ✗ |

`common` 档**没有 `--limit`**：GB2312 一级按**拼音**排（`啊阿埃挨……`），截前 N 个只会得到
"拼音以 a/ai/an 开头的字"，不是"最常用字"。频序只区分一级/二级，不在一级内部。

**为什么不能靠运行时加载全字库**：LVGL 8.3 的 `lv_font_load()` 会把整份字形位图
`lv_mem_alloc(cur_bmp_size)` 一次性读进 RAM（`components/thirdparty/lvgl/lvgl-8.3.10/src/font/lv_font_loader.c:419`），
566 KB 堆在这块模组上过不去；且当前 `LV_USE_FS_* = 0`、`LV_FONT_FMT_TXT_LARGE = 0`。
"外挂 flash 放字库"这条路卡在 RAM，不是卡在 flash。

## 7. 判据

| 现象 | 结论 |
| --- | --- |
| 屏上出现空白/方块 | 该字不在本页字体里 → 跑 `build_ui_font.py --app <本页>` 重生成 |
| `ui font unit` 门禁红 | 源码有新字未重生成（日志会给命令） |
| `check_assets.py` 的 `ui-font-zh` 红 | 生成物被手改，或字符表与产物不同步 |
| 数字/英文与汉字混排正常 | 回落 `lv_font_montserrat_16` 生效 |
| `build_ui_font.py` 报"outside the source font's ranges" | 该字不在 `U+3000-303F`/`U+4E00-9FFF`（例如全角 `，` `：`）→ 改用 ASCII 标点或换源字库 |
| 别人的页面也出现了你的字 | 扫错范围了：`--app` 指到别人的目录，或把 `ui_core` 里的文案当成页面文案 |

## 8. 坑

1. **输入是 LVGL 8 字库的 C 文件，不是 TTF**：零网络、零 Node、逐字节可复现；代价是只能用仓库里已有的字库。
2. **`\xNN` 转义会骗过肉眼**：扫描器已解析 C 转义；自己写 grep 会漏。
3. **数字与英文不进子集**：走回落，省字模且混排不裂。
4. **字号定死 16 px**（`line_height 17`）：圆屏可视半径 180，行高多 1 px 就要重排版。
5. **全角标点不在源字库范围**：源字库只有 `U+3000-303F` 与 `U+4E00-9FFF`；`，`（U+FF0C）、`：`（U+FF1A）没有字模，用 ASCII 标点。
6. **子集不能进 `ui_core`**：一进公共层，两个页面就会争同一份字形集合，而字数只对其中一个页面成立。
7. **子集头里记着全字库的 sha256**：改了全字库（哪怕只改注释）必须重生成子集并更新资产清单，
   否则 `check_assets.py` 会红。

## 9. 证据与日期

- 示例字体：39 字、位图 988 B、源文件 20,522 B（2026-11-26 生成，`--app demo_sample`）；
- 真机抓帧：`GOLDEN PASS diff=0/129600`、`shot chars=54025 odd=0`（子集从 40 字收到 39 字后像素不变，
  因为被去掉的 `元` 只出现在 `demo_salary_calculator` 的宿主测试里，页面从不显示它）；
- 档位实测：`common`（3,755 字）→ 92,818 B、`gb2312`（6,763）→ 180,630 B 位图；
- 全字库 20,938 字（`glyph_dsc` 里 `.bitmap_index` 条目数，85 个 `range_start`）/ 566,612 B
  由 `lv_font_cjk16_simhei.c` 逐项重数（区间算术会得 21,056，但并非每个码位都有字形，以条目数为准）；
- 相关记录：[capabilities.md](../capabilities.md)、Sample 档案（内部）、
  `demo_sample/docs/demo_sample.md` 的字体小节。
