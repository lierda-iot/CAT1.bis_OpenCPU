# 烧录参数、校验与排障（原 SKILL.md 正文）

> 按需读取。入口纪律与一键闭环在 `SKILL.md`；工具对比/ini 模式见
> [`FLASH_TOOLS.md`](FLASH_TOOLS.md)，SOP 全表见 `tools/flashtools/FLASH_USAGE.md`。
> 本文只搬不删。

## 端口模型（核心认知）

重连后确认旧进程退出、重新识别设备；已有构建/素材校验证据且 `.bin`/`.binpkg` SHA256 与记录一致时，直接复用整包下载，不因 USB 断线重编。app-only 须有本次 live AT 与包信息的兼容证据，不为提速跳过校验。

按准备、下载、写入、回读、在线检查摘要反馈，长等待每 30–60 秒报告阶段与已用时；重复 probe 不逐条转述，重试耗尽后报告失败阶段。验证通过立即告知结果；显示任务请用户看屏。

| 端口描述 | 角色 | USB VID:PID |
| --- | --- | --- |
| `Lierda At Port` | AT 命令 + 应用日志（`appLogPort=0` 时） | 3505:0003 |
| `Lierda QDLoade Port` | 下载模式烧录口（厂商拼写；按 `QDLoad` 前缀匹配，`QDLoader` 也认） | 17D1:0001 |
| `Silicon Labs CP210x` | 物理 UART 兜底（最早启动日志只能从这里抓） | — |
| `Lierda Log Port` | 部分工程为 0 字节，勿依赖 | — |

- **一律按端口描述字符串识别，不写死 COM 号**；显式 `--at-port COMx` /
  `--port COMx` 仅在自动探测失败时使用。
- **VID/PID 随批次变**：样本 3505:0003，实测新批次 3505:0000；自动探测拒绝时加
  `--no-vidpid`（按描述识别）。
- **进入下载模式**：从 AT 口发 `AT+ECRST=delay,599`，模组 USB 重枚举出现
  `Lierda QDLoade Port`；pkg2img 已提前到复位前执行，避开 QD probe 窗口期。

## flash.py 常用参数

| 参数 | 说明 |
| --- | --- |
| `--type full\|app` / `--app-only` | 整包 / 仅应用分区（app 依赖包内 `imagedata.json`） |
| `--at-port COMx` / `--port COMx` | 显式指定 AT 口 / QDLoader 口 |
| `--resume-qdl` | 指定当次可见的 `--port <QDL>`，跳过 AT 等待与复位；不与 `--verify` / `--post-check` / `--expect-version` 组合。仅烧应用时需显式确认 `--force` |
| `--erase` | 先擦配置与文件系统分区；**射频校准 NV 永不被擦**；没必要不加 |
| `--retry N` | probe 失败后重进下载模式重试次数（默认 2）；`--resume-qdl` 下在同一 QDL 口重试 probe |
| `--skip-extract` | 仅复用带当前 binpkg SHA256 的缓存；缺失/失配时退出 6，去掉选项重新提取 |
| `--dry-run` | 只打印计划命令序列，不动作 |
| `--verbose` | 实时显示 FlashToolCLI 全部输出 |
| `--ini-mode run\|shared` | per-run ini（默认，不动共享配置）/ 改写共享 ini（旧行为） |
| `--verify` | 三层校验（见下），失败 exit 6 |
| `--post-check` | 烧录后 ATI/AT+CGMR 硬门 + 启动日志抓取，硬门失败 exit 6 |
| `--tonevol-gate` | 把 `AT+TONEVOL?` 从 informational 提升为硬门（仅 tone 包有效） |
| `--expect-version TEXT` | app-only 前置契约：模组 `AT+CGMR` 须包含该文本，否则 exit 2 |
| `--no-vidpid` | 跳过 VID/PID 校验（AT 口为新批次 `3505:0000` 时必加） |
| `--verify-chunk N` | 校验时每端读回字节数（默认 4096） |
| `--post-check-seconds S` | post-check 启动日志抓取时长（默认 15s） |
| `--at-reappear-timeout S` | verify 阶段等 AT 口重现超时（默认 30s） |

## `--verify` 三层校验

1. **本地**：包/镜像 SHA256 + `chkpkgimg`（进下载模式前，零硬件副作用）；
2. **读回**：flashread 首尾比对 + `flash_uuid_rd`；
3. **重启后**：`sysreset` → AT 口重现 → `AT+CGMR` 基线比对。

## `--post-check` 烧录后检查

等 AT 口重现（约 1.6s）→ `ATI`（含 `Lierda`，硬门）→ `AT+CGMR`（版本基线，硬门）
→ `AT+TONEVOL?`（默认 informational，`--tonevol-gate` 才硬门）→
`capture_log.py` 抓 `boot_log_<时间戳>.log`。

## 退出码

| 码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 2 | 参数/契约错误（缺文件、`--expect-version` 不匹配等） |
| 3 | 端口错误（找不到/被占用） |
| 4 | probe 失败（重试后仍进不了下载模式） |
| 5 | 烧录失败 |
| 6 | verify / post-check 硬门失败 |
| 7 | 看门狗/心跳超时 |

烧录判定以本次进程结果、回读和 live AT 为准；历史耗时、UUID 与地址不作为当前设备证据。

## 排障

| 现象 | 原因 | 解决 |
| --- | --- | --- |
| `Failed to detect Lierda QDLoader Port` | 驱动未装 / 充电线 / 固件异常 / 描述拼写不同 | 装驱动、换数据线；按 `QDLoad` 前缀已兼容两种拼写；仍失败用 `list_ports.py` 核对后加 `--port COMx` |
| 自动探测报 AT 口 VID/PID 不匹配 | 新批次 AT 口为 `3505:0000`（样本 `3505:0003`） | 加 `--no-vidpid`；端口仍按描述识别 |
| `FlashToolCLI.exe not found ... run download.py` | 自动解压失败或解压目录被清理 | 重新运行 download.py/flash.py；仍失败用 `tools\7z\7z.exe x -y tools\flashtools\FlashToolCLI_V*.7z -o tools\flashtools` |
| probe 反复失败（exit 4） | QD 窗口期已过 | `--retry N` 加大重试 |
| 端口被占用（exit 3） | 串口工具/其他进程占着 | 关闭占用进程；`list_ports.py` 确认 |
| app 烧录提示缺 `imagedata.json` | 用了非完整包或手动拆分流程 | 用完整 `.binpkg`，让工具自行解包 |
| 烧录后无法启动/行为异常 | 底包与模组不匹配（板卡 V01/V02 用了对方的包） | V01=`NT26F9D0`/`F9D_A`，V02=`NT26F8D0`/`F8D_A`；按匹配版本重编重烧 |
| 启动日志缺前两行 | USB 重枚举期间 PC 未开串口，必然丢失 | 需要最早日志用物理 UART（CP210x）抓 |
| `AT+TONEVOL?` 返回 ERROR | 当前包非 tone 专用构建 | 预期行为；判据只对仅开 `HWDEMO_SOUND_ES8375_EN=y` 的包有效 |
| **烧录 exit 0、`ATI`/`AT+CGMR` 全对，但我的功能不在** | 设备上跑的不是刚编的镜像；身份串对 `BUILD_MODE` 与"链入了哪些 demo"零分辨力 | 抓 boot 日志看 demo 前缀与 `mode=demo`/`mode=app` 行；对 `gccout/<工程>/` 下 `.bin` 做前缀检索确认产物归属 |
