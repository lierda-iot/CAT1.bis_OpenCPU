# flash log 独立包

解压后保留 `flashlog_standalone/tools/flashtools/` 目录结构。Windows 需要供应商
USB 驱动、Python 3.10+ 和 `pyserial`；图形界面另需 `tkinter`。烧录前核对目标板与
`.binpkg`，并确保引擎目录可写，USB ini 已按目标产品初始化。

在 `flashlog_standalone/tools/flashtools/` 下运行：

```powershell
python flash.py --help
python flash_log_cli.py --help
python flash_log_gui.py --help
```

- 烧录并抓日志：`python flash_log_cli.py --pkg <包.binpkg> --type full`。
  CLI 支持 `--topic`、`--seconds`、`--out-dir` 和 `--at-port COMx`。
- 只抓日志：`python flash_log_cli.py --skip-burn --seconds 30`；需要完整启动日志时可加 `--reset`。
- 图形界面：`python flash_log_gui.py`，选择固件包、烧录类型和串口，烧录成功后自动抓日志。
  GUI 默认把日志写到解压包根目录下的 `logs/`。
- 只烧录：`python flash.py <包.binpkg> --verify --post-check`。
  仅更新应用时用 `--type app`，并先核对底包和 SDK 版本。

抓日志工具默认选择 app，沿用旧工作流的行为；日常更新应用推荐直接使用
`flash.py --type app` 的版本检查。全量默认不擦除；`--erase` 会改动额外分区，
须先确认授权。设备已在下载模式时，用当次枚举确认的 QDL 口给
`flash.py <包.binpkg> --port COMx --resume-qdl`。

如果出现 `PreLoad para fail 1000`，检查引擎目录的 USB ini 是否有正确的
`selected_product`。如果工具无法创建临时目录，把解压包移到普通可写目录。
使用 flash.py 的 `--skip-extract` 时，缓存必须带与当前包一致的
`ExtractSyncRec.PackageHash`；否则去掉该选项重新提取。dry-run 不会改写缓存或 INI。
供应商运行文件保持原样。2026-10-16 的真机记录属于旧版独立包；
本版的实机验证需单独记录。

维护者在仓库根运行 `python tools/flashtools/flash_cli/rebuild_flashlog_bundle.py`，
即可把当前入口和帮助文档同步到现有 ZIP，保留相同的引擎与包内固件。
