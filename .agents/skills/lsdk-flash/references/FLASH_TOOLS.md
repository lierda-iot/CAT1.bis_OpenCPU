# LSDK 烧录工具对比与 ini 模式

> `lsdk-flash` 的深度资料。

## 入口边界

| 接口 | 用途与行为 |
| --- | --- |
| `python tools/flashtools/flash_cli/flash.py <pkg>` | 唯一烧录实现；pkg2img 先于下载模式，默认 per-run ini，支持 retry、verify、post-check、版本门、VID/PID 和分阶段退出码。 |
| `python tools/flashtools/flash_cli/vibe.py [pkg] --json` | Agent 硬件闭环；调用 flash.py 后继续抓 boot、跑 AT spec 并生成 verdict。 |
| `python tools/flashtools/download.py <pkg>` / `make burn` | 旧 USB/UART 工作流，保留独立行为，不作为新 Agent 烧录入口。 |

`flash.py --resume-qdl` 只接受当次枚举中按描述识别的显式 `--port <QDL>`，用于设备已在下载模式时恢复。
它跳过 AT 等待与复位，不与 `--verify`、`--post-check` 或 AT 版本门禁组合。全量默认不擦除。

## 何时用哪个

- 日常烧录、烧录后要证据：**flash.py `--verify --post-check`**。
- 自动测试 / CI 内嵌烧录：`flash.py`。L3 不带 `--erase`，probe 失败且仅见一个 QDL 口时才用 `--resume-qdl` 重试一次。
- 维护旧 USB/UART 工作流：`download.py`（`make burn` 仍调用它）。
- 一键"烧录+抓日志"：`tools/flashtools/flash_cli/flash_log_cli.py` 或
  `flash_log_gui.py`（**没有 `make flashlog` / `make gui` 目标**，直接跑脚本）。

## ini 模式（flash.py `--ini-mode`）

- `run`（默认）：每次运行生成 `config_run_<pkg>_<时间戳>.ini`（baseini 骨架 +
  共享 ini 的 `[config]` 键级合并 + `[package_info]` 继承），共享 ini 只读；
  保留最近 10 个 per-run ini；pkg2img 后做 productname 一致性闸口。
- `shared`（旧行为）：原地改写共享 `config_pkg_product_usb.ini`，需要共享配置
  可写。
- 关键事实（实测）：ini 已含正确 `selected_product` 时 pkg2img 对 ini 零写入；
  缺 `selected_product` 会 `PreLoad para fail 1000`（工具不自写，需环境初始化）；
  per-run ini 可直接被 pkg2img 使用，烧录参数（blpath/burnaddr/storage_type/
  bindtype）由工具自带 rgcfgfile 再生，不需预先写对。
- baseini 路径从共享 ini 的 `selected_base_inicfg_rec`（去 @hash）解析。

## binpkg 与镜像要点

- `imagedata.json`：`imageinfo[].type` ∈ {BL, AP, CP, PKGFLXAPP, VIRTUALIMG}
  （无 bindtype 字段，bindtype 在 ini `[pkgflx0]`）；VIRTUALIMG 不可烧；
  PKGFLXAPP 的 addr 为虚拟地址，物理地址 = addr − 0x800000；
  `imageinfo[].hash` 为 SHA256（大写），`ExtractSyncRec.PackageHash` 为整包
  SHA256——`--verify` 层1 的数据源。
- 显式使用 `--skip-extract` 时，flash.py 会在创建 per-run ini 和接触串口前，
  校验缓存记录的 PackageHash 与当前 binpkg 的 SHA256。缓存 hash 缺失、格式错误、
  包大小不符或 hash 不匹配时退出 6；去掉 `--skip-extract` 重新运行 pkg2img。
  无缓存时仍按原流程运行 pkg2img；dry-run 只显示待推导的镜像计划，不改配置或缓存。
- 四个镜像的推导物理地址与 ini burnaddr 完全一致（BL 0x3000 / CP 0x2D000 /
  AP 0x91000 / PKGFLXAPP 0x271000）。
- `--type app` 通过 imagedata.json 推导 `--imglist pkgflxN`（`--app-method index`，
  默认）；`bindtype` 方式为计划项，未硬件确认。

## 独立打包（分发烧录能力）

最小独立包 = `flash_log_cli.py` + `flash_log_gui.py` + `flash.py` +
`flash_command.py` + `pkgpath.py` + `qdport.py` + `pkgversion.py` +
`capture_log.py` + `line_until.py` + 引擎目录 7 项
（FlashToolCLI.exe、fcelf.exe、config_pkg_product_usb.ini、PrMgrCfg.json、
logging.conf、product_sets/、dist_rel/）。
2026-10-16 的全量真机验证针对当时的独立包；当前入口的验证证据须单独记录。
修改入口后，运行 `python tools/flashtools/flash_cli/rebuild_flashlog_bundle.py` 更新独立包。

## 环境初始化提醒

新分支/新机器首次烧录前，若共享 ini 缺 `selected_product`，需先做环境初始化
（解包供应商 `.7z`、初始化共享 ini 的 selected_product）；pkg2img 不会自写。
跨分支同步烧录脚本时用 `git checkout <branch> -- tools/flashtools/flash_cli` 单目录检出。

## 供应商工具自动解压与手动兜底

仓库发布的是 `FlashToolCLI_V4.1.23_260807.7z`。`download.py` 的
`check_and_extract` 优先用仓库自带的 `tools/7z/7z.exe` 自动解压 `.7z`，兼容旧
`.zip`；正常首次烧录无需手动操作。若自动解压失败，可手动解压到
`tools/flashtools/`：

```powershell
tools\7z\7z.exe x -y tools\flashtools\FlashToolCLI_V4.1.23_260807.7z -o tools\flashtools
```

解压后形状必须是 `tools/flashtools/FlashToolCLI_V*/FlashToolCLI.exe`；flash.py
按 `FlashToolCLI_V*` 目录自动发现，多个目录并存会报歧义（只留一个或 `--tool-dir`）。
这条与 `lsdk-env-setup` 的「首编四前置」同源：缺 exe 不等于仓库缺件。

## 端口识别与 VID/PID 批次差异

- 端口一律按描述字符串匹配：AT 口 `Lierda At Port`；下载口按 `Lierda QDLoad`
  前缀匹配——厂商驱动拼写是 `QDLoade`（无尾 `r`），脚本同时接受 `QDLoader`。
  照抄厂商拼写别"修正"，否则下载口永远检测不到。
- VID/PID 会随模组批次变：黄金样本 AT `3505:0003`、QD `17D1:0001`；
  2026-11-19 实测新批次 AT 口为 `3505:0000`。flash.py 自动探测按双条件校验，
  不匹配会拒绝；加 `--no-vidpid` 跳过（端口仍按描述识别）。显式 `--at-port` /
  `--port` 时只告警不拦截，保 CP210x 兜底。
- 排障速查：

  | 现象 | 真因 | 处置 |
  | --- | --- | --- |
  | `Failed to detect Lierda QDLoader Port`（设备管理器有口） | 描述拼写或 VID/PID 不同 | `list_ports.py` 看实际描述；加 `--port COMx` / `--no-vidpid` |
| `FlashToolCLI.exe not found` | 自动解压失败或工具目录被清理 | 重新运行 download.py/flash.py；仍失败按上节手动 7z 解压 |
  | 烧录后异常 / `ATI` 是另一底包 | 板卡 V01/V02 用错 `MODEM`/`MODEMPKG` | V01=`NT26F9D0`/`F9D_A`，V02=`NT26F8D0`/`F8D_A` |

## 实测耗时（2026-10-18）

`vibe.py` 一键闭环全流程约 90s；身份 spec 3/3 绿，tone spec 在非 tone 固件上
正确判 `spec_not_applicable`。耗时随机器与包体变化，不作为固定判据。
