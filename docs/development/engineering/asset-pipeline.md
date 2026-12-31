# 素材与字库管线：真源放哪、怎么转、占多少

> 适用：要给页面加图片、换开机图/GIF、算 flash 预算，或有人问"这个素材哪来的、能不能重生成"时。
> 前置：屏参与帧缓冲见 [display-and-fonts.md](display-and-fonts.md)；字库细节见 [lvgl-chinese-fonts.md](lvgl-chinese-fonts.md)。

**一句话**：屏上的每一个字节要么能从这个仓库重新生成，要么带着一句"为什么不能"。
`.agents/tools/assets/manifest.json` 是记账本，`.agents/tools/build/check_assets.py` 是查账的。

## 1. 四类资产，四条路径

| 你要的 | 真源（谁提供） | 怎么转 | 落在哪 | 实测体积 |
| --- | --- | --- | --- | --- |
| 开机静态整帧 360×360 | 当前 Lierda 源图 `assets/Lierda-logo-en.png`（1116×480；旧 100×60 Nordic 源已删除） | `tools/flashtools/flash_cli/logo_asset.py`：contain → 3× 最近邻 → 居中；**现有 `lierda_logo_360x360.rgb565` 仍是旧 Nordic 帧，待重生成** | `assets/lierda_logo_360x360.rgb565`，`.incbin` 进固件 | **259,200 B** |
| 开机 GIF 动画 | `assets/*.gif` | 不转：设备上的 gif 播放器自己解码 | 直接打包进文件系统/镜像 | 默认派生 `lierda_boot_360x360_30f.gif` **394,837 B**；Nordic 备选 173,676 B（旧 Lierda GIF 与源动画已清理，不再随发布分支提供） |
| 页面里的一张图 | 你的 PNG/BMP/PPM/GIF 帧 | `python .agents/tools/assets/asset.py image …` → LVGL C 数组（RGB565，2 B/px） | `demo/src/<页面>/<名字>.c`，`LV_IMG_DECLARE` 引用 | 96×96 = **18,432 B**；360×360 = 259,200 B |
| 中文/图标字库 | `.ttf`/`.otf`（`.ttc` 也行） | `python .agents/tools/assets/asset.py font …` → `npx lv_font_conv@1.5.2` | `demo/src/<页面>/app_font_16.c` | 子集 124 字形 / 16 px / bpp4 = **8,315 B**（详见 [lvgl-chinese-fonts.md](lvgl-chinese-fonts.md)） |

`docs/internal/samples/` 里不放素材本体；素材跟着用它的页面走，只在 `manifest.json` 里登记一行。

## 2. 当前的账（2026-11-25 实测）

`git ls-files examples/L_CT4IT02_1698W` 里带素材后缀的文件共 **19 个 / 6.64 MB**：

| 类别 | 个数 | 体积 | 能不能重新生成 |
| --- | --- | --- | --- |
| `generated`（有源、可逐字节重生成） | 1 | 259,200 B | ✅ 门禁每次跑一遍 |
| `payload`（设备上直接解码） | 8 | 1,494,159 B | —（本身就是源） |
| `source`（给转换器吃的输入） | 2 | 219,711 B | —（转换器不在仓库时只能留证） |
| `pinned`（无源，只能验哈希） | 8 | 4,986,946 B | ❌ 都写了 gap |

**最贵的三样**：大型内容包数据 1,876,526 B、MicroPython 五张 360×360 帧 5×518,404 B、默认开机 GIF 394,837 B。
一张 360×360 的 RGB565 图恒等于 **259,200 B**——这个数比任何"能不能做"的判断都重要：一颗 4 MB 的 flash 只装得下 15 张。

## 3. 三个真实坑（都是这次记账时发现的）

1. **开机整帧的源图已被更正替换**。旧的 `lierda_logo_100x60.png` 实为 Nordic logo，已从仓库删除；
   `lierda_logo_360x360.rgb565` 仍是它生成的旧帧，现以 `pinned` 留档并标明待重生成。
   当前 Lierda 源图是 `assets/Lierda-logo-en.png`；使用静态开机图前应先重新生成整帧并更新基线。
2. **`money_background.png` 其实是 JPEG**。文件头是 `FF D8`，`logo_asset.py` 会以
   "unsupported image format JPEG" 拒收。改名不是办法（会否掉所有引用），记账并在清单里写明。
3. **2.6 MB 的 MicroPython 帧和 1.8 MB 的大型内容包数据无法从本仓库重生成**：
   生成器在仓库里，输入不在。这类条目必须写 `gap`——门禁要求这句 gap 至少六个词，
   不许写"未知"糊过去。

## 4. 字库的账（实测，不是估计）

| 事实 | 数字 | 来源 |
| --- | --- | --- |
| `LV_FONT_SIMSUN_16_CJK=1` 但当前 demo 固件里**没有链接** | 0 B | `asset.py report --match simsun` 为空；`lv_font_simsun_16_cjk.o` 被 `--gc-sections` 丢掉 |
| 一旦某页引用内置 CJK 字库，代价 | **+165,544 B** | `arm-none-eabi-size gccout/.../lv_font_simsun_16_cjk.o` |
| 子集方案（124 字形 / 16 px / bpp4） | **8,315 B** | [lvgl-chinese-fonts.md](lvgl-chinese-fonts.md) 的 2026-11-24 实跑 |
| 大字 Montserrat 48（模板页大字用的就是它） | 96,764 B | `asset.py report --match montserrat_48` |

**结论**：想显示中文，"开内置 CJK 字库"是 165 KB 的选择，"子集化"是 8 KB 的选择；
两者相差 20 倍，而子集只覆盖你真正要显示的那几十个字。

## 5. 命令速查

```powershell
# 一张图 → LVGL C 数组（RGB565，打印字节数）
python .agents/tools/assets/asset.py image --src 你的图.png --size 96x96 `
    --name my_icon --out examples/L_CT4IT02_1698W/demo/src/<页面>/my_icon.c

# 中文字库子集（先看命令，不联网）
python .agents/tools/assets/asset.py font --text "温度正常" --size 16 --bpp 4 `
    --out examples/L_CT4IT02_1698W/demo/src/<页面>/app_font_16.c --dry-run

# 这一页/这个字体占了多少 flash（读当次构建的 map）
python .agents/tools/assets/asset.py report --match my_icon app_font_16
python .agents/tools/assets/asset.py report --top 15
```

页面里用图的三行（**本次未在任何页面实际使用，未验证**）：

```c
LV_IMG_DECLARE(my_icon);
lv_obj_t *img = lv_img_create(scr);
lv_img_set_src(img, &my_icon);
```

## 6. 门禁在守什么

`.agents/tools/build/check_assets.py`（`python .agents/tools/gates/check_all.py` 的一环）：

1. 清单里每个文件的**大小 + sha256** 与磁盘一致——改了一个像素也会红，不用等上屏；
2. `generated` 的条目**重新跑一遍生成命令**，逐字节比对——"可复现"从说法变成事实；
3. `git ls-files` 里任何素材后缀的文件都必须在清单里——300 KB 的 blob 不可能悄悄进来；
4. 源文件必须也被 git 跟踪——指向未提交文件的清单在别人的 clone 里等于没写；
5. `pinned` 必须写 gap（少于 6 个词算糊弄）。

## 7. 边界（没做/未验证）

- **页面内图片没有真的上过屏**：管线有单测覆盖字节格式，但没有一页在用，也没有截图。
- **字库子集没有重新跑**：本文引用的 8,315 B 来自 2026-11-24 的实跑记录，`asset.py font` 只验到命令行正确（`--dry-run`）。
  重新生成需要一次网络下载 `lv_font_conv@1.5.2`。
- **GIF 体积没有优化手段**：现有两张 GIF 是源素材，门禁只管它们是否被登记，不管能不能更小。
