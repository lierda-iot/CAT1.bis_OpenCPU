---
name: lsdk-logo-show
display_name_zh: 开机图片与 GIF 快显
display_name_en: Boot Logo and GIF Quick Show
description: Lierda OpenCPU SDK 开机图片与 GIF 快显，用于 vibe coding：把“开机显示某某 logo / 显示这张图 / 播放 GIF / 下载测试 / show my logo on the LCD”变成素材选择、编译、烧录与显示证据闭环。开机显示只有一个编译开关 HWDEMO_BOOT_SPLASH_EN 和一个模式 HWDEMO_BOOT_SPLASH_MODE=gif|static：未提供素材且未指定静态时默认播放 demo_boot_splash 的 Lierda GIF；显式静态请求使用默认 360×360 RGB565 整帧；提供 GIF 用原始字节（包括 Nordic GIF）；提供 PNG/BMP/PPM 时按 100×60 → 3× 最近邻 → 居中生成整帧。支持隔离自定义素材、完整载荷与资源标签校验、默认素材恢复与防旧构建。不包含触摸、多页面 UI 或动画播放器重构。
description_en: "Boot image/GIF quick show: one switch plus gif|static mode; use the demo defaults when media is omitted, build, flash and ask the user to check the LCD. Supports custom PNG/BMP/PPM/GIF and optional display-log verification. Does not cover touch, multi-page UI or player redesign."
version: v1.10
license: Apache-2.0
compatibility: "Windows SDK build/flash; Python 3.10+; media preparation needs Pillow (PNG/BMP/PPM) and the standard library for GIF; flash/capture requires pyserial; L_CT4IT02_1698W with confirmed MODEM/MODEMPKG and USB ports identified by description"
---

# 开机图片与 GIF 快显

## 最短读集（≤4 条，按顺序）

1. `AGENTS.md`
2. 本文件 `SKILL.md`
3. `references/QUICK_SHOW.md`
4. `docs/development/engineering/asset-pipeline.md`

> 禁止先读：`docs/internal/**`。

**先让画面上屏。** 用户要求开机显示且目标设备信息已确认时，直接运行一次 `logo_show.py --stage flash`，完成必要构建和安装校验后马上请用户看屏。不要先拆成 inspect、prepare、build 等多轮，也不默认运行回归、复位抓日志或自动显示验收。无素材默认 Lierda GIF；不索图、不联网找素材。只要求预览、计划或编译时严格遵守该范围。

## 路由与前置条件

| 用户输入 | 模式 | 素材来源 |
| --- | --- | --- |
| “开机显示 logo / 显示某品牌 logo”，无文件、未指定静态 | `gif` | `demo_boot_splash/assets/lierda_logo_360.gif`（固件默认嵌入资源） |
| “显示静态图片 / 静态 logo”，无文件 | `static` | `demo_boot_splash/assets/lierda_logo_360x360.rgb565`（默认整帧，259200 B） |
| “开机播放 GIF / 动画”，无文件 | `gif` | `demo_boot_splash/assets/lierda_logo_360.gif` |
| 提供 PNG/BMP/PPM | `static` | 用户素材，等比 contain、白底、100×60 → 3× 最近邻 → 居中到 360×360 整帧 |
| 提供 GIF | `gif` | 用户 GIF 原始字节，画布与帧矩形须在 360×360 内 |
| 明确的文件不存在、损坏、格式不支持或 GIF 超屏 | 停在预检错误 | 修正后重试，禁止悄悄换成默认图 |

无素材且未明确要静态时使用 Lierda GIF。明确要求静态时使用默认整帧。品牌名不等于素材；只给 Nordic 等品牌名时先用 Lierda 默认资源，并说明来源。用户提供的文件优先使用；指定文件无效时报告错误，不静默回退。

编译前沿用会话已确认的 PROJECT/MODEM/MODEMPKG，并核对合法组合；本入口支持 `L_CT4IT02_1698W`。缺少无法推导的设备参数时只问该项，不猜型号或端口。

端口按 `Lierda At Port` / `Lierda QDLoade Port` 描述自动识别；多设备时确认目标。`--stage flash` 包含资源准备、编译与下载。

## 最短工作流

```bash
# 默认 Lierda GIF：一次完成必要构建和下载，随后请用户看屏
python tools/flashtools/flash_cli/logo_show.py --stage flash --modem NT26F9D0 --modempkg F9D_A --json
# 明确要求静态时使用仓库默认整帧
python tools/flashtools/flash_cli/logo_show.py --kind static --stage flash --modem NT26F9D0 --modempkg F9D_A --json
# 用户图片只构建，不接触设备
python tools/flashtools/flash_cli/logo_show.py <图片路径> --stage build --modem NT26F9D0 --modempkg F9D_A --json
```

## 单一开关契约

固件只认四个构建变量，没有旧别名：

| 变量 | 取值 | 含义 |
| --- | --- | --- |
| `HWDEMO_BOOT_SPLASH_EN` | `1` / `0`（工程默认 `n`，也接受 `y`/`n`） | 唯一开关 |
| `HWDEMO_BOOT_SPLASH_MODE` | `gif` / `static`（工程默认 `gif`） | 形态二选一 |
| `BOOT_SPLASH_ASSET` | GIF，或 360×360 RGB565 小端整帧（259200 B） | 空值 = 该模式默认素材 |
| `BOOT_ASSET_TAG` | 实际嵌入素材文件的 SHA256 | 日志与产物证据 |

`BOOT_ASSET_TAG` 是**素材文件本身**的哈希（GIF 文件，或整帧 `.rgb565`），不是来源 PNG 的哈希。`logo_show.py` 自动算好并传入，手工构建时可留默认 `default`。

## 默认只做三项

统一入口会检查素材和模组组合，只编译开机显示模块，确认产物是本次构建且包含完整素材与标签，然后通过 `flash.py --verify --post-check` 安装并核对 live AT。通过后立即请用户看屏；此时报告“已安装，画面待用户确认”，不声称视觉验证通过。

不要额外单跑 inspect/prepare、全量 autotest、`check_all.py`、clean rebuild、复位抓日志或 `--verify-display`。只有必要检查失败、显示异常或用户明确要求时才追加对应诊断。不要为了减少步骤跳过新鲜产物、完整素材或安装校验。

统一入口自动选择可信增量构建或必要的全量构建，并在安装前验证本次产物。只有用户要求强制重编或确有缓存/资源校验故障时才加 `--clean`。

设备断线或下载失败后重连，不重新跑包含构建的整个入口：核对上次构建证据中的模组、底包、素材标签和完整载荷校验，重新比对 `.bin`/`.binpkg` 的 SHA256 与记录一致，再直接用 `flash.py <已验证整包> --verify --post-check` 重试安装。产物、来源或校验记录不完整时才重新构建；不因重连而全清。已有下载会话仍在运行时先轮询，不并发重试。工具自身重试耗尽后报告失败阶段，等待连接等条件变化再试，不连续复位碰运气。

Windows 构建统一经仓库根 `build.bat`，不直接启动 make。两种形态互斥由工具自动设置。

```powershell
# 默认 GIF，只编译；用户已验证的 Windows 入口
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A BUILD_MODE=demo HWDEMO_BOOT_SPLASH_EN=1 HWDEMO_BOOT_SPLASH_MODE=gif
```

普通体验优先用统一入口。禁止全擦、直接调用 ROM 命令或猜偏移；烧录沿用整包版本检查。

## 判据与输出

按“素材确认 → 编译 → 打包与资源校验 → 下载 → 在线校验 → 请看屏幕”反馈实际阶段。阶段变化立即报告，长等待每 30–60 秒报告一次阶段、已用时和可观察变化；不逐条播报源文件、LVGL 动画/时间线组件名或重复警告，不把编译既有库说成安装软件。编译计数只表示观察到的工作量，不换算百分比或预计剩余时间。

`logo_show.py` 的阶段日志目前在子进程结束后落盘；运行中优先读取同一工具会话的输出，或在启动时捕获统一入口的完整 stdout/stderr 到独立运行日志。不能因 `build.log` 尚未生成就判失败或重启构建；`build_progress.py` 只适用于已有持续写入的日志，观察结果不能代替本次进程退出码与资源校验。执行细节见[快显工作流](references/QUICK_SHOW.md)。

`--json` 输出阶段、`mode`、素材来源、载荷校验和安装结果；`installation_verified=true` 后立即请用户确认屏幕效果。失败日志与重试日志分别保留，不把旧 `verdict.json` 的失败结果当作重试成功的证据。

| 阶段或信号 | 可以声称什么 |
| --- | --- |
| 构建产物完整且素材/标签匹配 | 可继续安装 |
| 安装与 live AT 校验通过 | 已下载，请用户看屏；视觉效果待确认 |
| 用户要求自动诊断后，显示日志通过 | 可报告对应显示写入/循环证据通过 |

固件日志前缀统一为 `[boot-splash]`，两种形态的通过证据不同：

| 模式 | 必须出现的行 |
| --- | --- |
| `gif` | `tag=<素材 SHA256>` 之后至少两轮递增 `loop=N ... write_err=0` |
| `static` | `mode=static frame=360x360 bytes=259200`、`painted=1 bytes=259200 err=0`、`tag=<素材 SHA256>` |

GIF 结构有效不代表硬件一定支持；安装后由用户快速确认实际画面。只有用户要求自动验收或确认异常时才抓日志。离线日志、旧截图和端口枚举不能证明当前设备状态。

退出码：0 = 请求阶段通过；1 = 构建/烧录子步骤失败；2 = 参数/素材/文件或校验错误。按 `stage` 与 `error` 定位失败，不以 0 混同“已上屏”。

## 排障与测试边界

- 用户素材错误：报告具体失败，不回退默认；JPEG、GIF 超屏等不支持情况须显式转换，不能改后缀冒充。
- 旧图：核对完整载荷和 tag；`--clean` 重编，禁止只看某个中间文件已写出。整帧是 259200 B，只有前 12000 B 命中不算嵌入成功。
- 无 `[boot-splash]`：检查 `HWDEMO_BOOT_SPLASH_EN`、`HWDEMO_BOOT_SPLASH_MODE`、当次固件和日志端口；`demo start` 缺失不代表失败。
- `asset size=<n> expected=259200`：整帧尺寸不对，用 `logo_asset.py` 重生成并重编，不要手改 `.rgb565`。
- GIF 有一轮无后续：延长抓取，检查 restart/decode/write 错误；不得只凭首帧判通过。
- 模组串口缺失：`python tools/flashtools/flash_cli/list_ports.py`；端口被占用时释放后重试。

普通换图只跑统一入口的必要素材、产物和安装检查，随即请用户看屏。不跑无关回归；维护工具或固件接入时再跑针对性测试与仓库门禁。

卡住时报告：已排除项和证据、下一步可执行命令、真正缺失的一项信息；缺图片不是阻塞项。

需要完整过程日志、恢复下载、处理复杂素材或显示异常时再读[快显工作流](references/QUICK_SHOW.md)。
