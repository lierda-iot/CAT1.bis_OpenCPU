# 快速上屏与按需诊断

适用工程 `L_CT4IT02_1698W`。开机显示只有一个编译开关和一个模式，素材只有两处默认：

| 模式 | 默认素材 | 说明 |
| --- | --- | --- |
| `gif`（工程默认） | `demo_boot_splash/assets/lierda_logo_360.gif` | 固件 `#else` 分支的 `.incbin` 默认资源 |
| `static` | `demo_boot_splash/assets/lierda_logo_360x360.rgb565` | 360×360 RGB565 小端整帧，259200 B |

未提供文件且未指定静态时默认使用 Lierda GIF；明确要求静态时使用默认整帧。Nordic 动画由用户提供
`demo_boot_splash/assets/nordic_logo_360.gif`，不得因品牌名而暗中替换默认素材。旧开机显示模块
的素材路径与开关已全部删除，不再提供别名。

普通请求先完成一次构建和下载；本文件只在需要手动构建、离线检查或诊断异常时查看。

## 构建变量与命令

固件只认四个构建变量：

```text
HWDEMO_BOOT_SPLASH_EN    = 1 | 0        （工程默认 n；Makefile 把 1/0 归一为 y/n）
HWDEMO_BOOT_SPLASH_MODE  = gif | static （工程默认 gif）
BOOT_SPLASH_ASSET        = <GIF 或 259200 B 整帧>  （空 = 该模式默认素材）
BOOT_ASSET_TAG           = <实际嵌入素材文件的 SHA256>
```

`HWDEMO_BOOT_SPLASH_MODE` 只接受这两个值，其他值在 Makefile 里直接 `$(error ...)`。
`BOOT_ASSET_TAG` 是素材文件的哈希：GIF 模式是 GIF 文件的 SHA256，静态模式是 `.rgb565`
整帧的 SHA256（不是来源 PNG 的哈希）。

Windows 构建统一经根目录 `build.bat`；`logo_show.py` 调用
`cmd.exe /d /c .\build.bat all|build ...`，不再自行选择 make/SHELL。

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A BUILD_MODE=demo HWDEMO_BOOT_SPLASH_EN=1 HWDEMO_BOOT_SPLASH_MODE=gif
```

该命令仅构建，标签保持默认 `default`；静态形态把最后一组换成
`HWDEMO_BOOT_SPLASH_EN=1 HWDEMO_BOOT_SPLASH_MODE=static`，再用环境变量
`BOOT_SPLASH_ASSET` / `BOOT_ASSET_TAG` 指定整帧与标签（命令行长度预算 176 B，
仅 4 个标识变量留在命令行上）。

统一入口会传素材 SHA256 标签并做完整载荷验证，不能把手工构建日志当成统一入口的资源
标签证据。`verdict.json` 的 `build_command` 记录统一入口本次实际执行命令，
`build_environment` 记录同时传给构建子进程的变量（开关、模式、标签、素材路径），
复现时需一并应用。除 PROJECT/MODEM/MODEMPKG/BUILD_MODE 四个标识外，显示开关、
模式、素材路径和标签均通过构建子进程环境传递，避免命令行赋值过长。

## 常用命令

```bash
# 默认 Lierda GIF：一次完成必要构建、安装校验，然后请用户看屏
python tools/flashtools/flash_cli/logo_show.py --stage flash --modem NT26F9D0 --modempkg F9D_A --json
# 默认整帧静态：不提供图片时用工程默认 360×360 RGB565
python tools/flashtools/flash_cli/logo_show.py --kind static --stage flash --modem NT26F9D0 --modempkg F9D_A --json
# 只准备素材，不编译、不烧录
python tools/flashtools/flash_cli/logo_show.py <动画.gif> --stage prepare --json
# 离线检查必须按同一素材解析，离线结果不能代表设备身份
python tools/flashtools/flash_cli/logo_show.py --check-bin <应用.bin> --boot-log <启动日志> --json
# 用户要求自动显示验收或需要排障时，才追加日志验证
python tools/flashtools/flash_cli/logo_show.py --stage flash --verify-display --modem NT26F9D0 --modempkg F9D_A --json
```

工具自动选择全量或可信增量构建；无需先跑手动检查。首次 `all` 会清理当前工程的
gccout，后续可信缓存允许同一模式换图增量。源码/配置或已记录产物变化会令缓存失效；
`--clean` 可主动重编。

素材准备规则：

- 静态（默认或用户图片）**总是**复制/生成到 `out/logo-assets/<SHA256>/asset.rgb565`，
  再由 `BOOT_SPLASH_ASSET` 指向这个短路径；整帧必须正好 259200 B。
- 自定义 GIF 原样复制到 `out/logo-assets/<SHA256>/asset.gif`，字节不变、不转码。
- 默认 GIF 不落盘（固件自带），返回默认只需下一次不传素材。
- 目录名是完整 SHA256、文件名固定，路径只含 ASCII，避免中文文件名传进 Make/汇编器。
- 资源选择不写回 config、不覆盖默认素材；标签永远是本次嵌入素材文件的 SHA256。

## 静态整帧与工具

静态素材不是手画的，统一由工具生成（Pillow 解码 PNG/BMP/PPM）：

```text
源图 → 100×60 等比 contain、白底 → 3× 最近邻（300×180）→ 居中贴到白底 360×360 (30,90)
     → 259200 B 小端 RGB565
```

```bash
# 重新生成工程默认整帧（这是唯一允许的改法；不要手改 .rgb565）
python tools/flashtools/flash_cli/logo_asset.py <图片路径>
# 校验：尺寸必须正好 259200，内容重算后必须与磁盘一致
python tools/flashtools/flash_cli/logo_asset.py --check --json
python tools/flashtools/flash_cli/logo_asset.py <图片路径> --check --out <整帧> --json
# 看内容摘要（白边、非白包围盒、主色），不写文件
python tools/flashtools/flash_cli/logo_asset.py --stats --json
# 一次性写到别处，供 BOOT_SPLASH_ASSET 使用
python tools/flashtools/flash_cli/logo_asset.py <图片路径> --out out/frame.rgb565
```

默认整帧的黄金哈希（2026-11-23 计算，测试锁定）：

| 对象 | 字节数 | SHA256 |
| --- | --- | --- |
| 旧 100×60 位图 | 12000 | `ec2702ffd62d422bc8ef16affff50e3253f6448a11623802deffd91456004340` |
| 3× 后的 300×180 | 108000 | `0f5706d022b6e9c5a1475458e355ed612ce275ce98ba59a0e58a7ea958ade1a5` |
| 360×360 整帧 | 259200 | `dc5295dc72e39510a3497f6c81dd407f7fd7c444754002727218d66211be18af` |

`logo_asset.py --check` 不带参数时校验的就是第三个哈希；换掉默认图后这个哈希和
`--check` 的期望值都会变，测试里另有“整帧 ↔ 100×60 位图”互推断言保证几何不变。

## 失败时再诊断

### 过程日志：完整留存，摘要反馈

优先保持一个 `logo_show.py` 运行会话，按同一 session ID 轮询；有新的函数执行 cell ID 时先恢复该 cell，再继续轮询其中返回的进程 session ID。二者都不是失败退出码。

需要持续可读的日志时，在启动前建立独立运行目录，在根目录一次运行以下入口，不额外执行 inspect/prepare：

```powershell
New-Item -ItemType Directory -Path out/logo-run -Force | Out-Null
# 文件名用本次时间戳，重试另建文件；python -u 避免 Python 标准输出缓冲
$logoRunLog = 'out/logo-run/run-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.log'
& cmd.exe /d /c "python -u tools/flashtools/flash_cli/logo_show.py --stage flash --modem NT26F9D0 --modempkg F9D_A --json > $logoRunLog 2>&1"
$logoRunExit = $LASTEXITCODE
if ($logoRunExit -ne 0) { throw "logo_show failed: exit $logoRunExit; inspect $logoRunLog" }
```

这里的模组参数仅适用于会话已确认的对应设备。构建仍由统一入口调用 `build.bat`；外层 `cmd` 重定向不会让 PowerShell 将日志转换为 UTF-16。参数和日志路径由 Agent 生成，任意用户文件路径不要拼进 shell 命令。

运行日志实时捕获工具已输出的内容；内层 `build.log`/`flash.log` 仍在对应子进程结束后生成。无新输出时可能仍在预处理或子工具内部工作，不凭空报告“已完成多少”。每 30–60 秒查看同一会话/运行日志，反馈最近变化或仍在等待；不要为了监测再启动任务。`CC`、链接、打包标记与新 `.pp` 文件仅是活动线索，最终成功仍须本次进程结果及产物/安装校验。

用户看到的摘要示例：`编译中｜已用时 5 分钟｜已观察到新的编译输出｜随后打包并下载`。详细源文件名、重复警告、进度条留在日志。只在失败时提取首个有效错误及少量上下文；单行 MSYS 噪音保留记录，不反复报警。

### 丢设备后只恢复失败阶段

如果构建和完整载荷校验已通过，仅因设备缺失、端口占用或下载失败而中断，先确认原进程已退出，读取构建证据并重算应用与整包 SHA256；与记录一致且仍是本次目标素材/模组组合时，直接安装该整包：

```bash
python tools/flashtools/flash_cli/flash.py <已验证的完整.binpkg> --verify --post-check
```

重试另存日志，保留本次退出码与 live ATI/CGMR；旧失败裁决不自动变为成功。不因 USB 重连重复编译；也不为了加速跳过回读、在线检查或使用 `--force`/全擦。

### 素材与显示异常

GIF 预检检查头、全局/局部色表、扩展块、帧矩形、数据块边界和结束符；不实现
VPU 解码器，也不自动降帧/降色/裁切。超出 360×360 时明确报错。透明处置和动画
视觉质量仍须设备上确认。整段 GIF 必须在 `.bin` 中逐字节命中，首尾片段不够。

静态整帧只有两种合法状态：正好 259200 B 并被固件整帧写入，或不合格且启动日志打印
`asset size=<n> expected=259200`。`.bin` 里只有前 12000 B 命中（旧位图大小）**不是**
嵌入成功，`check_logo_in_bin.py` 会按整份素材判定：

```bash
python tools/flashtools/flash_cli/check_logo_in_bin.py gccout/<board>/<board>_<modem>.bin --asset <整帧或 GIF> --json
```

（技能内同名脚本是同一工具的薄封装，参数与退出码一致。）

普通体验通过必要安装校验后立即请用户看屏，不默认额外复位或抓取播放日志。
`installation_verified=true` 与 `visual_confirmation=pending` 分别表示安装已通过、画面待用户确认。
用户确认前不声称已经验证实际画面。以下显示日志规则仅用于可选的 `--verify-display` 或排障。

固件日志前缀统一 `[boot-splash]`，两种形态的通过证据：

| 模式 | 证据行 |
| --- | --- |
| `gif` | `tag=<SHA256>` 之后至少两轮递增 `loop=N frames=N elapsed=Nms write_err=0` |
| `static` | `mode=static frame=360x360 bytes=259200`、`painted=1 bytes=259200 err=0`、`tag=<SHA256>` |

静态日志不再有 `src=` / `rect=` / `margin=` 字段；重印的 `tag=` 行在 USB 重枚举后继续取证。

若选定日志口拿不到这些行，先修日志路由，禁止把离线通过当上屏通过。

`flash.py --verify --post-check` 负责安装、回读和 live ATI/CGMR；统一入口不将
通用身份通过等同显示通过。输出 `hardware_verified=true` 仅来自本次 flash 与
显示裁决均通过，`visual_confirmation=pending` 始终提醒尚需看屏确认观感。

仅当修改了快显工具、构建接入或固件逻辑时运行维护验证；日常换图不跑这些门禁。

## 维护验证

```bash
python -m pytest tools/flashtools/flash_cli/tests -q
python .agents/tools/gates/check_all.py
```

宿主测试覆盖默认 GIF/默认整帧选择、缺失文件、自定义素材隔离与短路径准备、GIF 结构
拒绝、整帧 259200 B 与 SHA256 黄金、12000 B 前缀不算命中、静态 `frame`/`painted`/`tag`
证据、GIF 多轮/停播/错误/旧标签拒绝、单一开关与模式参数、命令行长度预算、缓存失效和
证据脱敏。设备验证须单独记录当次烧录、AT 与显示日志，不复用历史通过记录。
