# 离线发布目录同步操作手册

本文是 `dist/offline-apps/` 的完整操作步骤。所有路径从 SDK 仓库根开始；不要在
`dist/` 下手改目录索引或应用包。

## 0. 目录契约

```text
dist/offline-apps/
  release/                              # 唯一正式对外发布目录
    L_CT4IT02_1698W/                    # 产品型号目录（由 matrix.board 决定）
      catalog/                          # app-center 目录源（工具生成）
        index.json
        apps/...
        media/...
      lsdk-offline.zip                  # catalog 的离线整包（工具生成）
      release-manifest.json
      SHA256SUMS
      README.txt
  history/                              # 旧 release / legacy 根路径备份
    L_CT4IT02_1698W/                    # 该型号的 release.pre-meta-* 备份
  README.txt                            # 导航说明
  factory-default-<YYMMDD>/             # 某日期的 V02 对外出厂固件与证据
    L_CT4IT02_1698W_<MODEM>_01_Factory_Demo_v<X.Y.Z>_<YYMMDD>[_r<N>].binpkg
    ...sha256
    ...build-info.json
    build.log / build-v02.log
    test-report.md / test-report-v02.md
```

旧根 `catalog/` 与 `lsdk-offline.zip` 已由 `migrate-release` 移入
`history/legacy-*`，不再更新。正式入口固定为
`release/L_CT4IT02_1698W/catalog` 或 `release/L_CT4IT02_1698W/lsdk-offline.zip`；
factory-default-* 与旧备份留在 release 外。

`dist/` 已在 `.gitignore`；在仓库根先确认：

```powershell
git check-ignore -v dist/offline-apps      # 应命中 .gitignore 的 dist/
git ls-files dist/offline-apps             # 必须为空
```

不要把 `dist/` 加入暂存区，也不要提交其中的二进制、zip、日志或历史备份。

## 1. 冻结 SDK 来源

```powershell
git branch --show-current
git rev-parse --short HEAD
git status --short
```

- 记录分支、提交和未提交状态；发布构建必须来自目标提交的干净工作树，不要带入
  其他任务的未提交改动。
- 同一 checkout 不要同时跑两个 `all`；它们会互相清理 `gccout/<PROJECT>/`。
  需要并行 V01/V02 时使用两个独立工作树。
- 先确认默认配置仍是本次出厂组合；当前工程重点检查：
  `APP_BAJI_EN`、`APP_RECORD_CARD_EN`、`APP_ATTITUDE_EN`、`APP_LOCATION_EN`、
  `APP_SETTINGS_EN`、`APP_XIAOZHI_EN`、`APP_EXPLORE_EN`、`APP_MENU_HOME_DUAL_EN`、
  `APP_MENU_HOME_MAP`、`APP_MENU_DRAWER_CLOCK_EN` 与 `LVGL_SCRSHOT_EN`。

## 2. 刷新应用包

离线目录只读取 `examples/L_CT4IT02_1698W/artifacts/packages/` 中真实存在的包，
并读取 `examples/L_CT4IT02_1698W/tools/pack/matrix.json` 和源码目录的
`docs/store/*.md`。**SDK 更新后，不能只重打旧 binpkg。**

先看发布白名单（唯一对外发布授权）：

```powershell
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py list
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py board
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py board --html out/release-board.html
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py serve
# Windows 一键启动：在资源管理器双击 examples\L_CT4IT02_1698W\tools\pack\start-release-board.cmd
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py proposal-apply out/release-proposal.json
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py proposal-apply out/release-proposal.json --apply
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py check
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py status
```

`publish-policy.json.entries[id].state=held/retired` 的 ID 保留 matrix、docs/store 和
构建配方，但不默认构建、不进入 catalog/zip。暂停发布用：

`release/` 只包含 `published`；held/retired 不进入 release、catalog 或 zip。不要新建
`release/held`；内部按状态管理用 `board --state held` / `serve` 筛选。

```powershell
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py hold app.quiz --reason "本轮暂不发布"
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py hold app.quiz --reason "本轮暂不发布" --apply
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py publish app.quiz --apply
```

调整 policy 后先 `sync --dry-run` 再 `sync --apply`；不要删 matrix/docs/store。

需要浏览器保存并自动生效时用 `releasectl.py serve`：仅 127.0.0.1 临时本机页，
`保存策略` 只校验并写 policy；`生成新的离线应用包` 再执行 `sync --apply` 重建
catalog/zip/lock；`保存并生效` 保留为一步快捷方式。Ctrl+C 停止。
静态 `board --html` 与下载 proposal 的离线流程仍保留；不要将 serve 暴露到公网。
SDK 更新后新增的活动 ID 会在 `serve` 页面显示为 `unclassified`；为每个新 ID 显式选择
`published` / `held`（held 填原因）后保存策略，再生成离线包；服务端会用同一 proposal
完成分类和同步。`生成` 只消费已有包，不编译源码。

第三方/出厂 manual binpkg 用 `manual-add` 登记（默认 held）：

```powershell
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py manual-add --id app.factory --version 1.0.0 --binpkg <V02 binpkg> --docs <app.factory.md> --source-kind factory --variant V02 --board L_CT4IT02_1698W --modem NT26F8D0 --modem-pkg F8D_A --apply
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py manual-verify
```

`manual-assets.json.apps[]` 记录 board/modem/modemPkg 供 builder 使用；`manualIds`/
`publish-policy.json` 仍是活动与发布真源。`L_CT4IT02_1698W` 对外发布只允许
V02=`NT26F8D0`/`F8D_A`；V01=`NT26F9D0`/`F9D_A` 仅保留内部验证，不进入对外
publish-policy/catalog/zip 或外部 factory 归档。第三方可安装 binpkg 走同一 manual 链路。

```powershell
python examples/L_CT4IT02_1698W/tools/pack/collect.py --list
python examples/L_CT4IT02_1698W/tools/pack/collect.py --verify
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py build-plan
```

`build-plan` 只列 `published` 的 matrix 项；对需要更新的条目，用其中的 `BUILD_MODE`
和开关执行 `all`，然后：

```powershell
python examples/L_CT4IT02_1698W/tools/pack/collect.py --collect <id>
```

全部完成后重新跑 `collect.py --verify`；不要跳过 published 失败或缺失的包去偷偷复用旧包。
`--list` 会区分 `core` / `lab` / `folded`，`--collect` 默认拒绝 `folded`。
台架/截图构建不能作为出厂或发布包。

## 3. 重建离线目录与整包

离线目录必须由 app-center 的目录构建器从当前包和 `docs/store` 说明重新生成。
准备一个包含 `scripts/build-offline-catalog.mjs` 的 app-center 工作树（支持
`--publish-policy` 和说明目录 `docs/store/` 的版本，例如同级的
`..\lsdk-dsh-app-center-app-meta`）；如果位置不确定先问，不要猜。

首选 releasectl 一条链路（默认预览；`--apply` 才写 release/L_CT4IT02_1698W/catalog + release zip + lock）：

```powershell
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py sync --dry-run
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py sync --apply
python examples/L_CT4IT02_1698W/tools/pack/releasectl.py status
```

正式重建只用 `releasectl.py sync --apply`：它在 staging 中调用 app-center builder 和
offline-bundle，生成 `release/L_CT4IT02_1698W/catalog`、`release/L_CT4IT02_1698W/lsdk-offline.zip`、manifest/校验和后
原子替换 `release/`。不要把 app-center builder 直接指向 `release/L_CT4IT02_1698W/catalog --replace`，
否则会在 release 内产生 `catalog.pre-meta-*` 备份。

- 需要诊断 builder 时，把 `--out` 指向 `out/` 下的临时目录，不要把临时构建直接写入
  `dist/offline-apps/release`；`--replace` 只用于可丢弃的诊断目录。
- 构建器先在临时目录生成并校验；`missing` 只针对 `published` 条目。任何 published
  `missing` 现在会直接失败（held 缺包不算缺失）：先补齐/构建对应包。
- `sync --apply` 会写 `tools/pack/publish-lock.json`（policyRevision / published 版本 /
  binpkg+lsdkapp 哈希 / zip 哈希）。`status` 对 policy、catalog、lock 三者做漂移检查。
- 说明文件校验失败时，修正对应 `docs/store/*.md` 后重跑；不要手改
  `release/L_CT4IT02_1698W/catalog/index.json` 或 `.lsdkapp`。
- 只改文案而不改固件时，可先运行 app-center 的 `publish-app-meta.mjs` 预览，再
  决定是否加 `--write`；最终仍需保证整包 zip 与目录一致。

### 旧备份清理（可选，默认只读）

`sync --apply` 会把旧 release 保留为 `history/L_CT4IT02_1698W/release.pre-meta-*`；更早版本遗留的
根目录 `catalog.pre-meta-*` 等旧备份也在兼容清理范围内。清理必须显式确认：

```powershell
python examples\L_CT4IT02_1698W\tools\pack\releasectl.py gc --dry-run
python examples\L_CT4IT02_1698W\tools\pack\releasectl.py gc --apply --confirm --keep-last 1
```

`gc` 只处理旧根 `catalog.pre-meta-*`、`lsdk-offline.pre-meta-*.zip`、
`catalog-index.pre-*.json` 以及 `history/L_CT4IT02_1698W/release.pre-meta-*`；永不处理当前 `release/`
或 `factory-default-*`。没有 `--confirm` 不会删除；默认保留最近一份。

## 4. V02 出厂默认固件（对外唯一）

`L_CT4IT02_1698W` 未传模组/硬件版本时默认且唯一对外发布的是 V02=`NT26F8D0`/`F8D_A`。
V01=`NT26F9D0`/`F9D_A` 仅供内部硬件验证，必须显式 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，
不得进入对外发布目录或外部归档。硬件变体真源是
`examples/L_CT4IT02_1698W/tools/pack/hardware-variants.mk`，矛盾的
MODEM/MODEMPKG/HW_V02 组合会在编译前失败。

### 4.1 目标配置

- `BUILD_MODE=app`，默认出厂组合：7 个功能图标、`APP_MENU_HOME_DUAL_EN=y`、
  初始 `APP_MENU_HOME_MAP=n`（Icon 首页）、顶部时钟开启。
- 不追加 `APP_*_EN=y` 覆盖，不追加 `LVGL_SCRSHOT_EN=y` 或 `HWDEMO_*_EN` 台架开关。
- 默认/对外：不传 MODEM、MODEMPKG、HW_V02，自动使用 V02=`NT26F8D0`/`F8D_A`。
- 内部 V01 验证：必须显式 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`（可同时写
  `MODEM=NT26F9D0 MODEMPKG=F9D_A` 方便阅读）；不得对外发布。

### 4.2 全编命令

```powershell
# 对外 V02（默认；不要同时 all 同一个 checkout）
cmd /c ".\build.bat all PROJECT=L_CT4IT02_1698W BUILD_MODE=app > out\factory-default-build-v02.log 2>&1"

# 内部 V01 验证（仅内部；不对外）
cmd /c ".\build.bat all PROJECT=L_CT4IT02_1698W LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0 BUILD_MODE=app > out\internal-build-v01.log 2>&1"
```

判定：退出码 0，日志开头 `Project is: L_CT4IT02_1698W`，结尾含
`Build end : Time-used ...`，且没有 `error:` / `undefined reference`。记录 FLASH、RAM、
binpkg 大小和 SHA256。默认 V02 产物为（V01 仅内部验证时生成）：

```text
gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F8D0_01.binpkg
gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F9D0_01.binpkg   # 仅内部 V01
```

### 4.3 命名与归档

```text
<PROJECT>_<MODEM>_01_Factory_Demo_v<MAJOR>.<MINOR>.<PATCH>_<YYMMDD>[_r<N>].binpkg
```

- 日期用 Asia/Shanghai 的 `YYMMDD`；版本 `v1.0.0` 首次发布。
- 相同版本、日期、模组/底包但 SHA 不同，必须升版本或加 `_r2` 等后缀；不得覆盖已有
  同名包。
- 同一日期目录写成 `dist/offline-apps/factory-default-<YYMMDD>/`，V01/V02 用
  `MODEM` 段区分。每个包都要有 `.sha256`（`<sha256>  <basename>`）和
  `.build-info.json`；字段至少含 project、version、build_date、hardware、modem、
  modem_pkg、hw_v02、build_mode、source_branch、source_commit、filename、
  size_bytes、sha256、built_local_date、build_log、test_report、sdk_stem。
- 构建日志、烧录/启动日志、自动测试报告（或明确写 `NOT RUN` 的构建记录）放在同一
  目录。出厂的 V01/V02 不能放台架镜像。
- 当前 2026-12-24 基线：`dist/offline-apps/factory-default-20261224/`，V01 为已验证
  生产包，V02 为同提交构建但真机验证 `NOT RUN`；旧版在
  `dist/offline-apps/factory-default-20261219/`。

### 4.4 验证边界

- 烧录用 `python tools/flashtools/flash_cli/flash.py <package> --verify --post-check`，
  端口按 `Lierda At Port` 描述识别；需要 V02 时核对 live `ATI` / `AT+CGMR` 与当次
  boot log，不能把 V01 镜像或 V01 真机结果当作 V02 证据。
- V02 没有可用真机时必须标记 `NOT RUN`；不阻止归档构建包，但不得写成真机通过。
- 同步结束后再跑一次：

```powershell
python .agents/tools/validate_toolkit.py
python .agents/tools/check_links.py
python .agents/tools/contextpack/sync_skill_roots.py --check
```

## 5. 最终核对清单

- [ ] `dist/` 没有被 `git add`，`git ls-files dist/offline-apps` 为空。
- [ ] `release/L_CT4IT02_1698W/catalog/index.json` 可解析，版本数和条目与本次包一致，无缺失来源包。
- [ ] `release/L_CT4IT02_1698W/lsdk-offline.zip` 由新目录重新生成；release-manifest/SHA256SUMS 一致。
- [ ] V01/V02 包名、哈希、大小与 build-info 一致；源提交来自目标发布工作树。
- [ ] V02 真机验证状态如实记录；台架镜像未混入出厂目录。
- [ ] README/验证报告记录了本次日期、版本、提交和已知限制。

## 6. 常见失败

| 现象 | 处理 |
| --- | --- |
| 找不到 `build-offline-catalog.mjs` | 确认 app-center 工作树路径；不要退回到手工复制旧目录 |
| 输出目录已存在，生成器拒绝 | 加 `--replace` 让工具保留旧目录备份 |
| 构建器列出 `missing` | 找到对应 `published` 的 `matrix.json`/manual id，先构建并 `collect` 对应包 |
| 说明文件校验失败 | 修正源码目录 `docs/store/*.md`，不要在 `dist/` 改索引 |
| `all` 出现缺对象/随机失败 | 检查是否有另一个 `make all` 在清同一 `gccout`；等待后完整重编 |
| V02 包被烧到 V01 或反之 | 停止，核对模组/底包/硬件开关与包名；重新烧正确包 |
| 验证后板子运行台架镜像 | 重新烧生产包并 `--post-check`，不要把台架镜像留在设备上 |
