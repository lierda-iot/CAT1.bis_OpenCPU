# 展示 GIF 操作手册

## 先确认当前版本

公开成片：`examples/L_CT4IT02_1698W/docs/showcase/Lierda CAT.1bit.opensdk-app-showcase.gif`。
唯一生成器：`examples/L_CT4IT02_1698W/tools/showcase/build_sdk_showcase.py`（没有
`build_sdk_showcase_v*.py`）。README、源清单和 evidence 在内部归档
`docs/internal/examples/L_CT4IT02_1698W/docs/showcase/v17/`。以当前 README 和源清单为准。

## 改版路径

- **只改文案/标题/页脚/品牌**：改唯一生成器 `build_sdk_showcase.py` 的单一入口或场景覆盖，**不改产品 C 代码**。
  - 页眉品牌只在 `canvas()` 改（当前 `Lierda CAT.1bit OpenCPU SDK`）。
  - 薪资章展示名为 `Pay Day / PAY DAY`，由 `scenes_from_base()` 的 salary 分支覆盖。
  - 封面首张缩略图在 `opening()`，当前为 `boot-05.png`（完整 Lierda Logo）。
  - 页脚：封面/收尾 `SDK SHOWCASE`；流程“从需求到验收”；能力“Vibecoding 能力”。
    不在画面写“内部评审版”或过程版本/叙事。
  - 改后解码 GIF 实际帧检查，不只看源码或哈希。
- **换图/加图**：写入当前内部归档 `docs/internal/examples/L_CT4IT02_1698W/docs/showcase/v17/evidence/`，
  更新源清单的 sha256、bytes、来源类型/标签/日期；删除本版不再引用的图；历史版本归档保持不动。
  保留相册 30 帧 × 100 ms。
- **出新版本**：只改同一个 `build_sdk_showcase.py` 的 `VERSION`、路径常量、场景与输出，
  不新建 `build_sdk_showcase_vN.py`。新版本 README、capture-evidence、manifest、evidence
  放 `docs/internal/.../docs/showcase/vN/`，旧版本快照也留内部归档。若对上一版清单/证据做
  输入锁，遇到继承图内容不同要在生成器中显式覆盖并记录来源，不要改旧版本归档。
- **临时取证**：若用 Settings-only/特性模拟器，备份 `sim/tools/build.py`、
  `sim/shim/sim_shim_appstub.c` 及相关页面源；取完恢复并重建默认模拟器。不要持久化测试开关。
- **Settings 当前事实**：首图 `settings-icon.png` 是当前代码模拟器直出，下拉框显示 `Icon`
  （Volume/Battery 是无硬件占位）；`settings-boardmap.png` 保留真机归档，不得写成现抓。
- **其他边界**：Tank 本板三态用圆形呈现；相册、录音卡、番茄钟、Earth 2015、音量计两态等
  沿用已核对的证据；不再引入 Miss 消息/对讲机。GIF 不写版本号或应用数量。

## 输出与校验

GIF 默认名 `Lierda CAT.1bit.opensdk-app-showcase.gif`，公开树只放这一个 GIF；其他 PNG
（`sdk-app-showcase-*.png` / `vibe-*.png`）和源清单只写内部归档。当前示例：

```powershell
$project = "examples/L_CT4IT02_1698W"
$archive = "docs/internal/examples/L_CT4IT02_1698W/docs/showcase/v17"
$gif = "$project/docs/showcase/Lierda CAT.1bit.opensdk-app-showcase.gif"
$builder = "$project/tools/showcase/build_sdk_showcase.py"
python -B $builder
python -B .agents/skills/lsdk-showcase-gif/scripts/check_showcase_output.py --archive $archive --gif $gif
python -B .agents/skills/lsdk-showcase-gif/scripts/register_showcase_assets.py --gif $gif
git add -- "$gif" "$builder" ".agents/tools/assets/manifest.json"
python -B .agents/tools/build/check_assets.py
python -B .agents/tools/check_docs.py
```

生成需要内部归档；公开 clone 没有 `docs/internal` 时不要伪造证据，按实际写 NOT RUN。只暂存
本任务路径（内部 evidence 不入 git）；不要 `git add -A`。改技能版本同步 `.agents/skills/README.md` 与
`.agents/README.md`，运行 `validate_toolkit.py`、`make_release.py --build`、`--check`。
未取证、未运行或失败的项目如实标注。
