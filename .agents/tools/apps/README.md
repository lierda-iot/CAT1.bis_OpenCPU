# .agents/tools/apps — 应用包归档与编排

三个命令，一个边界：**本目录不打包**。

| 命令 | 作用 |
| --- | --- |
| `python .agents/tools/apps/release_pack.py --archive <binpkg> --app-id <id> --version <x.y.z> [--boot-log <log>] [--boot-marker <text>] [--build-log <log>] [--media <png>]` | 落 `examples/L_CT4IT02_1698W/artifacts/apps/<id>/<ver>/`：镜像 + `app.json` + `receipt.json` + `media/`，并更新入库的清单 |
| `python .agents/tools/apps/release_pack.py --check` | 清单 ↔ 归档逐条比 sha256（`stale`/`orphan`） |
| `python .agents/tools/apps/release_pack.py --pack --target tauri\|dsh\|both --app-center <path> [--dsh-center <path>] [--out dist/offline-<date>]` | 调中心工具打包并校验；`dsh` 额外出离线整包 |

## 边界（为什么这里没有打包器）

两个应用中心已经各自实现了 `.lsdkapp` 打包，产物格式一致（zip：`app.json` + `firmware/app.binpkg`）：

- `lsdk-dsh-app-center`：`lib/pack.js`（与 `lsdk_pack` 工具共用）+ `scripts/pack-firmware.mjs` + `scripts/offline-bundle.mjs`
- `lsdk-app-center`：`lsdk-app-center/tools/pack_app.py` + `lsdk-app-center/tools/check_catalog.py`

本仓库再写一份就是第三份实现、第三次格式漂移的机会。所以这里只做**生产者**（镜像、身份、收据、媒体）
和**编排**（调中心工具、跑两边校验、更新清单）。`.agents/tools/apps/check_policy.py` 是这条边界的门禁，
也注册成了 `check_all` 的 `apps policy` 门。

## 清单入库、包本体不入库

- 入库：首次归档后在工程 apps 子目录生成 index.json（lsdk-app-index/1，几 KB）；尚未归档时没有该文件。
- 忽略：`examples/L_CT4IT02_1698W/artifacts/apps/**`（3 MB/包，且 `.lsdkapp` 因 zip 时间戳不可复现）

设计依据在内部计划（docs/internal/analysis/app-package-archive-and-offline-plan.md）。
