# 应用中心说明（每个上架项一份）

普通上架项在**它所属的源码目录**里有一份且仅有一份
`docs/store/<app-id>.md`；`policy.json.manualIds` 中的 manual/factory 项没有真实源码目录，
固定放在工程根 `docs/store/<id>.md`。应用中心卡片的名称、摘要、分类、标签，
详情页的玩法 / 预期 / 依赖 / 适合 / 备注，`.lsdkapp` 里的 `app.json` 与
`introduce.md`，以及目录 `index.json` 的 `copy/category/tags`，都由这份
文件生成或刷新。生成物不手改。

> 2026-12-23 起目录统一叫 **`docs/store/`**（应用商店/上架展示资料），不再叫 `docs/app-center/`。
> SDK 扫描器只认 `docs/store/`；旧 `docs/app-center/` 会报 M2 迁移错误。插件在一个发布周期内
> 仍可回退读取旧目录并给 `[DEPRECATED]` warning；同名 ID 两处都有仍是 M4 重复失败。

| 想改什么 | 只改哪里 |
| --- | --- |
| 卡片名称、摘要、分类、标签 | 源码目录的 `docs/store/<id>.md` front-matter |
| 详情页文案 | 同一文件的 `## 玩法 / 预期 / 依赖 / 适合 / 备注` |
| 开关、版本、发布层级 | `tools/pack/matrix.json`（构建/发布事实） |
| 能力、哈希、验证状态 | 打包、验证回执与目录生成链（不能在说明里手填） |

## 写一份说明

1. 复制 [`TEMPLATE.md`](TEMPLATE.md) 到对应位置，文件名改成上架 ID：
   `app/src/<source>/docs/store/<app-id>.md`、`demo/src/<source>/docs/store/<app-id>.md`，
   或 manual/factory app 的工程根 `docs/store/<id>.md`。
2. 填 `id/name/summary/category` 与四个必填小节；`name ≤24`、`summary ≤40`、
   `tags ≤6`。分类只能是：显示与 UI、音频、传感器与输入、电池与电源、
   存储与升级、网络与定位、游戏与演示、应用、其它。
3. `## 玩法` 只写 1–5 个编号步骤，例如 `1. ...`。
4. `## 预期` 必须写“已实测”或“未实测”。写“已实测”时同时给可解析的
   相对证据链接（例如 `[上板记录](../verification-2026-12-20.md)`）；
   没有跑过真机就写“未实测”，不要用肯定句。
5. 不要在 front-matter 写 `verified/trust/capabilities/sha256/version`；
   也不要把技术长文搬进来，长文留在原 `docs/` 并在 `## 备注` 用相对链接引用。

同一源码目录承载多个上架项时，各写一个文件；不要按目录名猜 ID。
例如 `app/src/app_baji/docs/store/app.baji.md` 与 `app.watchface.md`
分别维护，互不覆盖。

## 校验

```powershell
python examples/L_CT4IT02_1698W/tools/pack/app-center-meta/scan.py --check
python examples/L_CT4IT02_1698W/tools/pack/app-center-meta/test_scan.py
```

扫描器只读 `*/src/*/docs/store/*.md`（以及其下的越界文件用于报错），并只为 `manualIds`
额外读取工程根 `docs/store/*.md`；执行 M1–M12，失败退出码 1。
活动说明 ID = matrix 的 `artifacts[].id` +
`policy.json.manualIds`；真正对外发布的 ID 还要通过
`tools/pack/publish-policy.json`（`state=published`；`held` 只保留说明/构建配方），
用 `tools/pack/releasectl.py` 管理；历史 catalog-only ID 的归属只写在
`policy.json.historical`，不能再回到活动清单。

### 状态与门禁

| 编号 | 检查 |
| --- | --- |
| M1 | matrix 项加手工项的说明文件齐全；manual ID 期望工程根 `docs/store/` |
| M2 | 普通项在真实源码目录的 `docs/store/`；仅 manual ID 可用工程根 `docs/store/`，仍拒绝嵌套/越界与遗留 `docs/app-center/` |
| M3 | 文件名、front-matter `id`、上架 ID 一致 |
| M4 | 同一 ID 全仓唯一（共享目录多 ID 合法） |
| M5/M6 | 必填字段、九个分类、名称/摘要/tags 上限 |
| M7 | 四个必填小节齐全，`## 玩法` 1–5 个连续编号步骤 |
| M8 | 禁止机器事实字段 `verified/trust/capabilities/sha256/version` |
| M9 | “已实测”必须有相对证据链接；没写状态为人工复核 warning |
| M10 | 所有相对链接可解析 |
| M11 | matrix `title/summary` 与说明不一致：过渡期 `matrixCopyMode=warn`，迁完改 `fail` |
| M12 | 活动清单缺说明、幽灵说明、历史项仍在上架清单、policy 目标非法都失败 |

M1–M8、M10、M12 失败；M9 与过渡期 M11 是 warning。`--catalog <index.json>`
还会拒绝仍含历史别名/退役 ID/无归属目录项的索引。

## 首批映射（30 份）

`matrix.json` 28 项 + 手工项 `demo.button-touchtest`：

| 源码目录 | 上架 ID |
| --- | --- |
| `app/src/app_baji` | `app.baji`、`app.watchface` |
| `app/src/app_location` | `app.map` |
| `app/src/app_mp3` | `app.mp3`、`app.mp3_headless` |
| `demo/src/demo_battery` | `demo.battery_adc`、`demo.battery_ui` |
| `demo/src/demo_button` | `demo.button`、`demo.keymon`、`demo.button-touchtest` |
| `demo/src/demo_extflash` | `demo.extflash`、`demo.extflash_fs`、`demo.photo_lfs` |
| `demo/src/demo_audio_es8375` | `demo.audio_tone`、`demo.audio_meter` |
| 其余一对一源码目录 | 其余 15 个 matrix ID（见各文件位置） |

2026-12-08 离线目录里 26 个不在 matrix 的旧 ID 已在 `policy.json.historical`
逐项归属：18 个是当前项的旧别名，8 个退役（念念四变体源码保留但当前无
matrix 发布事实；无界面定位、progress-bar、ui-kit、menu-icons 无当前发布项）。
发布/同步时不得沿用旧别名；活动清单只认上面的 29 个 ID。

## 打包与刷新（DSH 插件仓库）

在 SDK 仓库内执行 `node <lsdk-dsh-app-center>/scripts/pack-firmware.mjs ...`
会自动发现 `sdkRoot`，把说明写进 `app.json`、`introduce.md` 与目录条目；
也可显式传 `--sdk-root <SDK 根>`。缺说明、重复 ID、非法字段或断链时在写包前失败，
旧目录不被覆盖。说明存在时 Name/Summary 不再取 CLI 或 matrix 的兜底值。

只改文案、不重打固件：

```powershell
node <lsdk-dsh-app-center>/scripts/publish-app-meta.mjs --sdk-root <SDK 根> --catalog <catalog 目录> --write
```

该命令只刷新 `name/summary/publisher/category/tags/copy`，保留 `versions/url/sha256/verification`
和 `.lsdkapp` 文件不动。目录里还有历史 ID 时默认失败；用 `--prune-undocumented`
明确移除没有说明的旧项（先预览去掉 `--write`）。DSH 面板重新加载目录即可看到新文案，
不需要重装插件或重构固件。
