# 应用中心说明：怎么改一个应用的卡片与详情

> 适用：LSDK 应用中心（`examples/L_CT4IT02_1698W` + `lsdk-dsh-app-center`）的应用文案维护

应用名称、摘要、分类、标签与详情页的玩法/预期/依赖/适合，**只在对应的
`docs/store/<app-id>.md` 手写一次**：普通 app/demo 在所属源码目录，
`policy.json.manualIds` 中的 manual/factory 项在工程根 `docs/store/`。卡片的另一份集中文案（插件 `APP_COPY`、
按 id 猜分类的 `CATEGORY_RULES`）已删除；`matrix.json` 的 `title/summary` 只作过渡兜底，
不一致会被 M11 报 warning。设计依据见
内部应用中心说明计划，
格式、M1–M12 与首批映射见
[工具说明](../../examples/L_CT4IT02_1698W/tools/pack/app-center-meta/README.md)。

> **目录名（2026-12-23 起）**：规范位置是各源码目录的 `docs/store/<app-id>.md`。
> 旧 `docs/app-center/` 已全部迁走；SDK 扫描器只认 `docs/store/`，发现旧目录会报 M2 并提示迁移。
> 插件为旧 SDK 布局保留一个发布周期的迁移兼容：只命中旧目录时给 `[DEPRECATED]` warning，
> 新目录优先；同一 ID 同时出现在两处仍按 M4 重复失败。不要手工保留两份。
>
> manual/factory app 没有真实源码目录，说明固定放在工程根 `docs/store/<id>.md`；
> 该位置只对 `policy.json.manualIds` 开放，普通 matrix ID 放在这里仍按 M2 失败。

## 改已有应用（不需要重打固件）

1. 找到说明文件，例如 `demo/src/demo_button/docs/store/demo.button-touchtest.md`；manual app 在工程根 `docs/store/<id>.md`。
   共享源码目录时每个上架 ID 各有一个文件（`app_baji` 同时有 `app.baji.md` 与 `app.watchface.md`）。
2. 只改这一份 md。front-matter 的 `name ≤24`、`summary ≤40`、`tags ≤6`；分类用九个枚举之一。
   `## 玩法` 写 1–5 个 `1. ...` 步骤；`## 预期` 写“未实测”，或写“已实测”并带相对证据链接。
   不要写 `verified/trust/capabilities/sha256/version`，这些机器事实来自打包/验证证据。
3. 跑校验并看失败的文件与行号：
   ```powershell
   python examples/L_CT4IT02_1698W/tools/pack/app-center-meta/scan.py --check
   ```
4. 正式刷新文案优先用 `releasectl.py sync --apply`（会重建 release manifest、
   SHA256SUMS、zip 和 lock）。需要只预览 app-center 侧文案时：
   ```powershell
   node <lsdk-dsh-app-center>/scripts/publish-app-meta.mjs --sdk-root <SDK 根> --catalog dist/offline-apps/release/L_CT4IT02_1698W/catalog
   ```
   不要直接把 `publish-app-meta.mjs --write` 的结果当成正式 release：它不会更新
   release manifest/zip/SHA256SUMS。若在临时目录诊断后写入了元数据，必须再执行
   `releasectl.py sync --apply` 重建 release。目录仍含不在活动清单里的历史 ID 时默认
   失败；确认后用 `--prune-undocumented` 显式移除。应用中心重新加载目录即可看到新卡片
   和详情，已安装的新版插件不需要重装。

## 新打一个包

在 SDK 仓库内运行 `lsdk-dsh-app-center` 的 `scripts/pack-firmware.mjs` 时会自动发现 SDK
根，也可显式加 `--sdk-root <SDK 根>`。打包器把同一份说明写入包内 `app.json`、原样
`introduce.md` 与目录条目；缺说明、重复 ID、非法字段、越界文件或断链都会在写包前失败，
旧 `index.json` 不被写坏。在 SDK 树外且未给 `--sdk-root` 的旧库调用才走旧参数兜底。

## 增减一个上架 ID

- 构建与发布事实只改 `examples/L_CT4IT02_1698W/tools/pack/matrix.json`；
  没有 matrix 行的真实手工项写进 `tools/pack/app-center-meta/policy.json.manualIds`。
- 然后在新 ID 所属的真实源码目录新增 `docs/store/<app-id>.md`。`id`、文件名、上架 ID
  三者必须相同；同一 ID 全仓只能有一份。
- `manualIds` 中的 manual/factory 项没有真实源码目录，说明放在工程根 `docs/store/<id>.md`；普通 matrix ID 不得放工程根。
- `matrix + manualIds` 只定义**活动说明 ID**（都需要 `docs/store` 校验）。是否对外发布
  由 `tools/pack/publish-policy.json` 的 `entries[id].state` 决定：只有 `published`
  进入 `dist/offline-apps/release/L_CT4IT02_1698W/catalog` 和 `release/L_CT4IT02_1698W/lsdk-offline.zip`；`held`/`retired` 保留说明与
  构建配方但不发布。用
  `python examples/L_CT4IT02_1698W/tools/pack/releasectl.py list/hold/publish/sync`
  管理；新活动 ID 未分类时 `check` 和目录构建器 fail-closed。
- 故意不上架的旧 catalog ID 只记在 `policy.json.historical`（`alias` 指向当前项，或
  `retired` + 原因）；不能回流到 matrix/manualIds，也不能继续出现在活动目录里。
  当前 26 个历史 ID 的归属已经收口：18 个别名、8 个退役（含源码保留但无当前 matrix 事实的念念四变体）。

## 为什么不是又一份集中文案

- 源码、说明与 review 在同一个目录、同一个提交里；
- 扫描只读各真实源码目录的 `docs/store/`，同一个源码目录可以承载多个上架 ID，不猜目录名；
- 说明只承载人读文案；能力、哈希、验证状态、版本、发布层级继续由构建/验证/发布事实决定；
- 发布前门禁看 `scan.py --check`，操作与失败样例见工具 README 与自测。
