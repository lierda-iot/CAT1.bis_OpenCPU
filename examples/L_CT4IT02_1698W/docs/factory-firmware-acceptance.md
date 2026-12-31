# V02 出厂候选：构建、验收和发布

`app.factory` 是整机固件。当前 V02 预设（1.0.3 候选）为 Board map 默认首页、双首页、Opus 16 kHz 最长 300 秒，及开机专用的 30 帧 / 3 秒 Lierda GIF（394,837 B）。动画不进入抽屉，仍是七项。已发布的 1.0.0、1.0.1 和 1.0.2 保留原始固件和容器哈希，原版仍可发布同步和回退；1.0.3 需完成本文件验收并登记后才对外提供。

在 SDK 根目录执行：

```powershell
$factory = '.agents/tools/build/build_factory.py'
$pack = 'examples/L_CT4IT02_1698W/tools/pack/releasectl.py'
python -B $factory --json
python -B $factory --build
```

发布前先运行文档一致性预检（只读，不改任何文件）：

```powershell
python -B examples/L_CT4IT02_1698W/tools/pack/check_release_docs.py
```

第一条只检查预设并输出计划。实际构建使用项目和模组参数、受控开关及独立短目录；`out/factory-v02/<run>/build-info.json` 记录包路径、SHA-256、应用容量、有效输入与链接入口。目录还保存实际版本的 `factory-v02.json` 和构建日志。构建器会离线确认包内应用载荷等于 BIN 和 ELF 重放的内容，载荷位于 `appsdk` 分区内。调试可用 `--allow-dirty`；结果只供诊断，不用于登记或发布。已有相同版本的不同包时选新版本号重建；不要覆盖旧包。

需要登记新候选时，`--build --apply --confirm` 会调用 `releasectl.py manual-add --upgrade-factory`。也可对现有干净候选使用命令预览，再明确登记：

```powershell
# 设置这些变量为本次候选 build-info.json 中的值。
python -B $pack manual-add --upgrade-factory --id app.factory --version $version `
    --binpkg $candidate --expected-sha256 $firmwareSha `
    --docs examples/L_CT4IT02_1698W/docs/store/app.factory.md `
    --source-kind factory --variant V02 --board L_CT4IT02_1698W `
    --modem NT26F8D0 --modem-pkg F8D_A
```

预览通过后给上面命令加 `--apply`，再执行 `python -B $pack manual-verify`。登记保留上一包和现有发布 pin；若已发布而未 pin，先确认并 pin 当前实际服务的版本。登记不替换 catalog、离线 zip 或设备固件。

验收时用 V02 和同一候选 SHA-256 取得现有 `lsdk-receipt/1`。构建模式显式设为 `app`，把本次构建日志、原始开机日志、其烧录验收戳和本次 AT 日志交给 `release_pack.py`（分别为 `--build-log`、`--boot-log`、`--verified-json` 和 `--at-log`），传入 `--boot-marker "[map] screen built hotspots=9"`。回执需要有 `build`、`size`、`flash`、`identity`、`boot-marker`、`at-ui` 六项通过。保留包含 GIF 完整一轮、无写屏错误、随后进入默认首页的原始日志，并用物理触摸核对真实画面。

先取得正确的回执，再把这个版本导入已验证目录。同版本、同固件哈希的重复导入不会更新目录中已有的回执摘要。已有错误回执时，按目录维护流程修复，或使用新的候选版本。

在已验证目录所引用的 `receipt.json` **同一目录**保留原样的 `build-info.json`、`factory-v02.json` 和本轮用于出回执的 `boot.log`、`verified.json`，并保存检查报告、日志或图像。另写 `factory-acceptance.json`：

| 字段 | 含义 |
| --- | --- |
| `schema` / `appId` / `version` | `lsdk-factory-acceptance/1` / `app.factory` / 本次候选版本 |
| `board` / `variant` / `modem` / `modemPkg` / `hwV02` / `buildMode` | `L_CT4IT02_1698W` / `V02` / `NT26F8D0` / `F8D_A` / 数字 `1` / `app` |
| `defaultHome` | 必须等于快照（当前候选为 `board-map`） |
| `firmwareSha256` / `presetSha256` / `receiptSha256` / `buildInfoSha256` | 候选固件及三份同目录记录的 SHA-256，采用小写十六进制 |
| `bootLogSha256` / `flashStampSha256` | 同一轮原始 `boot.log` 和 `verified.json` 的 SHA-256 |
| `checks` | 每项键对应 `{"status":"pass","evidence":"report.md","evidenceSha256":"…"}`；路径相对于回执目录，报告可由多项共用 |

必需的检查名及动作：

- `baji`：离线照片、翻页和轮播；测试账号绑定并在离页后完成同步。
- `record_card`：Opus 16 kHz、最长 300 秒，录音、文件收尾、可听回放、自动播放、重播、停止、时间环、重启恢复、二次确认删除及空间不足的处理。另回归普通 PCM 10 秒构建。
- `attitude`、`location`、`xiaozhi`、`explore`、`settings`：实触进入和离开；分别确认传感器变化、定位与网络降级、可听语音交互、原二维码、亮度/音量/电量/About。
- `dual-home`：Board map 热点、抽屉七项及顺序，双向切换，重启回本包默认首页。
- `audio-handoff`：Recorder 与 Ai-Robot 双向交接、快速退出重进、播放中退出、忙时保留可操作界面。
- `persistence`：在测试板按正式无擦除流程升级与回退，核对照片、绑定及已支持持久化的设置。确认候选 Opus 文件重启后可读，回退到 PCM 版本时仍按该版本支持的行为验收。

同一设备实测证据齐全后，用现有发布流程选中该版本，再运行 `python -B $pack sync` 预览。缺证据、错版本、错误首页或改过任一相关文件会阻止发布。正式同步前确认保留原 catalog/离线 zip 与可回退的 V02 包；复验后才执行正式发布。诊断固件的截图和触摸注入证据属于诊断包，不能续用到生产哈希。
