---
name: lsdk-dist-sync
display_name_zh: 离线发布目录同步
display_name_en: Offline Dist Sync
description: 在 Lierda OpenCPU SDK 更新后，将 demo/app 离线包与 V01/V02 出厂示例固件同步到 dist/offline-apps：重建离线应用目录和整包 zip，归档出厂固件、构建信息与验证证据，并校验哈希与来源。当用户要求同步或重建 dist/offline-apps、刷新离线应用目录、归档出厂固件时使用。不包含单个应用功能开发、驱动调试、烧录排障或修改固件源码。
description_en: "Sync a Lierda OpenCPU SDK update into dist/offline-apps by rebuilding the offline app catalog and bundle zip and archiving V01/V02 factory-default firmware with metadata and evidence. Use when asked to regenerate or sync dist/offline-apps, refresh the offline catalog, or archive factory firmware. Does not cover app feature development, driver debugging, flashing troubleshooting or firmware source changes."
version: v1.1
license: Apache-2.0
compatibility: "Windows or Linux with Python 3.10+ and Node.js; requires an SDK worktree at the target commit, a sibling app-center checkout with the metadata-aware offline catalog builder, and current artifacts/packages; a V01 or V02 board is needed only for live verification."
---

# LSDK 离线发布目录同步

`dist/offline-apps` 是本地生成的发布目录，不是源码：`dist/` 在 `.gitignore` 内，
**不加入 git、不 `git add`、不提交**。本技能把 SDK 更新后的应用包和出厂默认固件
同步到该目录，并留下可复核的哈希与证据。

## 最短读集（≤4 条，按顺序）

1. 本文件
2. [references/RUNBOOK.md](references/RUNBOOK.md)
3. `examples/L_CT4IT02_1698W/tools/pack/publish-policy.json` 与 `examples/L_CT4IT02_1698W/tools/pack/publish-lock.json`
4. 目标分支的提交记录与 `git status`

禁止先读：`docs/internal/**`。

## 目标布局与输入

`dist/offline-apps/` 下同时管理两类产物，彼此不混放：

> **2026-12-31 起（`L_CT4IT02_1698W`）**：对外发布只允许 V02=`NT26F8D0`/`F8D_A`。
> V01=`NT26F9D0`/`F9D_A` 仅供内部硬件验证，必须显式 `HW_V02=0`，不得进入对外
> publish-policy、release/catalog、离线 zip 或外部 factory 归档。`releasectl.py sync` /
> `release verify` 会读取实际 `.lsdkapp` 的 modem/modemPkg 并拦截 F9D_A。

| 内容 | 位置 | 来源 |
| --- | --- | --- |
| 离线应用目录 | `catalog/` | 仅 `publish-policy.json.entries[state=published]`；包来源 `examples/L_CT4IT02_1698W/artifacts/packages/`，说明来源 `docs/store/*.md` |
| 离线整包 zip | 目录根 | 由 `catalog/` 重新打包，不手改 |
| 出厂默认固件 | `factory-default-<YYMMDD>/` | 当前代码按出厂默认配置重新全编的 V01/V02 整包 |
| 发布说明 | `README.txt` | 说明目录源与出厂固件归档位置 |

`publish-policy.json` 是唯一的对外发布授权：`held`/`retired` 保留 matrix、说明与
构建配方，但默认不构建、不进入 catalog/zip。没有当前代码对应的包时，不要用旧包
冒充新版本；先确认/重编受影响的应用包。出厂版本目录、文件命名、哈希与构建信息
规则见参考手册。

## 工作流

1. **冻结来源**：切到目标发布工作树，记录分支、提交和 `git status`；确认没有别的
   `make` 在写同一个 `gccout/<PROJECT>`；不要带入其他任务的未提交改动。
2. **确认发布白名单**：`releasectl.py list` / `status`；用 `hold` / `publish` /
   `pin` / `yank` 调整 `publish-policy.json`（默认预览，写盘要 `--apply`）。
3. **同步应用包**：`releasectl.py build-plan` 只列 published 的 matrix 项；用其开关
   重编并 `collect.py --collect <id>`，跑 `collect.py --verify`。held 不默认构建。
4. **重建离线目录与整包**：`releasectl.py sync --dry-run` 先看 `+`/`-`/`~`；确认后
   `sync --apply` 调 app-center 目录构建器（带 `--publish-policy`）+ offline-bundle，
   并写 `publish-lock.json`。catalog ID 必须等于 policy.published。
5. **生成 V01/V02 出厂固件**：按参考手册分别全编 V01（`NT26F9D0`/`F9D_A`）
   和 V02（`NT26F8D0`/`F8D_A` + `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1`），
   不追加台架或应用开关。两份构建串行执行，或使用各自独立工作树。
6. **归档与验证**：把整包、`.sha256`、`.build-info.json`、构建日志和验证记录放入
   `dist/offline-apps/factory-default-<YYMMDD>/`；核对包哈希、来源提交和真机/未验证
   状态。V02 没有真机结果时必须写 `NOT RUN`，不能沿用 V01 真机结论。
7. **确认不入库**：`git check-ignore -v dist/offline-apps` 命中忽略规则，
   `git ls-files dist/offline-apps` 为空；提交时只提交技能/源码等非 `dist/` 文件。

完整命令、目录结构、命名规则、备份策略与验证清单见
[references/RUNBOOK.md](references/RUNBOOK.md)。

## 硬性规则

- **目录源只由工具生成**：目录与 zip 不手改；每次以当前包和说明重新生成，旧目录
  由 app-center 工具保留备份，不静默删除。
- **发布只认白名单**：只有 `publish-policy.json` 中 `state=published` 的 ID 能进入
  catalog/zip；新活动 ID 未分类时 fail-closed，不能因 `matrix` 有行就自动发布。
- **出厂固件只从当前目标提交全量编译**：`all` 全清全编；V01/V02 使用各自
  `MODEM`/`MODEMPKG`/硬件开关，不能互相交叉或复用旧镜像。
- **文件名不得覆盖不同内容**：同版本、同日期、同模组但 SHA 不同时，必须升版本或
  追加 `_rN`；已有包不能原地覆盖。
- **证据跟随包**：至少保存 `.sha256`、`.build-info.json`、构建日志和测试/构建状态；
  没有执行的验证明确写 `NOT RUN`。
- **`dist/` 永远不进入 git 版本**；`release.json`、技能清单等跟踪文件不包含
  `dist/offline-apps` 下的二进制。

## Agent 契约（跨客户端通用）

- **缺参先问**：目标 `PROJECT`、板卡版本（V01/V02）、版本号/日期或 app-center
  工作树位置未确认时先问；不要套用示例日期或默认硬件。
- **机器出口**：`releasectl.py check/status/sync` 退出码、`publish-lock.json`、
  `catalog/index.json`、`.sha256` 与 `.build-info.json`；缺文件/哈希不符/缺当前包
  即失败，不靠口头“已同步”。
- **假信号**：把旧 `catalog/` 复制到 `dist/`、只重打 zip 不重新打包、或仅用
  `Build end` 而不核对当前提交/产物哈希，都会让旧固件看起来像新发布。
- **卡住上报**：给「已排除项 + 下一步命令 + 需要用户提供的唯一信息」；找不到
  app-center 或目标提交/硬件未确认时停下，不猜测路径或伪造验证。
- 通用约定见 `.agents/AGENT_CONTRACT.md`。

## 相关

- 本技能完整操作手册：[references/RUNBOOK.md](references/RUNBOOK.md)
- 发布白名单/人工管理入口：`examples/L_CT4IT02_1698W/tools/pack/publish-policy.json`、
  `examples/L_CT4IT02_1698W/tools/pack/releasectl.py`、`publish-lock.json`。
- 出厂默认默认配置与构建：`examples/L_CT4IT02_1698W/config`、
  `examples/L_CT4IT02_1698W/Makefile`；出厂固件更新步骤见本技能参考手册。
- 离线目录说明：`dist/offline-apps/README.txt`（本地生成）；应用说明来源为
  各源码目录的 `docs/store/*.md`。
