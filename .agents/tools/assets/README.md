# .agents/tools/assets

素材的记账本与转换器。它回答三个问题，每个问题都带一个数字：

| 问题 | 命令 |
| --- | --- |
| 这张图怎么变成屏上的像素？ | `python .agents/tools/assets/asset.py image --src 图.png --size 96x96 --name sym --out x.c` |
| 中文怎么只嵌我要的那几十个字？ | `python .agents/tools/assets/asset.py font --text "温度正常" --out app_font_16.c --dry-run`（去掉 `--dry-run` 才真的生成） |
| 这一页/这个字库占多少 flash？ | `python .agents/tools/assets/asset.py report --match sym app_font_16` |

## 文件

| 文件 | 作用 |
| --- | --- |
| `asset.py` | `image` / `font` / `report` 三个子命令，纯宿主侧，不碰设备 |
| `manifest.json` | 每个吃 flash 的素材一行：来源、生成命令、实测大小、sha256、以及"为什么不能重生成" |
| `tests/test_asset.py` | 26 个单测：RGB565/RGB565+alpha 打包、生成的 C 头契约、map 解析、门禁的红/绿 |

透明图（例如 1 宫格菜单图标）加 `--alpha`：输出 `LV_IMG_CF_TRUE_COLOR_ALPHA`
（2 B RGB565 + 1 B alpha，3 B/px），保留 PNG 的透明边；`--format raw` 仍只支持 RGB565。

查账的是 `.agents/tools/build/check_assets.py`（`python .agents/tools/gates/check_all.py` 里的一环）：清单里的大小与哈希、
`generated` 条目重新跑一遍生成命令、`git ls-files` 里的素材必须全部登记、源文件必须也在 git 里、
`pinned` 必须写明 gap。

## 记账规则（加素材时照做）

1. 素材跟着用它的页面走：`demo/src/<页面>/` 或 `demo/src/<页面>/assets/`。
2. 能生成就别提交结果；必须提交结果时（体积大、依赖下载），把源也提交，并让生成命令可复跑。
3. 加完跑 `python .agents/tools/build/check_assets.py`，它会告诉你少了哪一行。

口径与实测账单见 [docs/development/engineering/asset-pipeline.md](../../../docs/development/engineering/asset-pipeline.md)。
