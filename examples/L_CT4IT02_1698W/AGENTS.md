# EC718 平台限制与固定约束

范围：`examples/L_CT4IT02_1698W`。标准构建命令、basePkg 门禁、AI 文档与 git 提交规范
以仓库根 `AGENTS.md` 为准，本文件不再重复。

**板级硬件事实**（引脚、电源树、外设章节、共享资源、冲突清单、症状速查）在
[`docs/hardware/board-guide.md`](docs/hardware/board-guide.md)，动引脚/电源/总线前先读它；
入口与证据等级见 [`docs/hardware/README.md`](docs/hardware/README.md)。

**内存 / flash 速查**（2026-12-02 核对；完整账与复跑命令见
[F9D_A 内存图](../../docs/internal/reference/f9d-a-psram-layout-and-2mb-app-ram.md)）：

| 资源 | 实际可用 | 约束 |
| --- | --- | --- |
| 应用静态 RAM | **2 MiB**（`appsdkRam` @`0x0C600000`） | `.data/.bss/stack` 上限；底包定死，应用侧改不了 |
| 动态 RAM | **约 5.08 MiB**（PSRAM 堆） | `liot_rtos_malloc()`；与静态区互不回流 |
| 应用 Flash | 分区约 2.70 MiB（链接上限 4.66 MiB） | 镜像超过 2.70 MiB 会压到 `fs` 分区 |
| 外挂 Flash | 8 MiB（P25Q64） | 大素材放这里，不占 RAM |

## 1. 通用编译说明

本工程板卡有两个硬件版本，模组/底包必须按版本配，**先确认版本再编译**：

| 板卡版本 | 模组 `MODEM` | 底包 `MODEMPKG` | 背光硬件开关 |
| --- | --- | --- | --- |
| V01 | `NT26F9D0` | `F9D_A` | `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`（必须显式传） |
| V02 | `NT26F8D0` | `F8D_A` | `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=1`（默认） |

V02 是当前默认，也是唯一允许对外发布的变体：当前模组 `NT26F8D0` + `MODEMPKG=F8D_A`，
不传 `MODEM`/`MODEMPKG`/`LIOT_BOARD_EC718_L_CT4IT02_HW_V02` 时自动按 V02 构建；
V01 板为 `NT26F9D0` + `F9D_A`，仅用于内部硬件验证，必须在构建命令行显式传
`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，否则会编入 V02 的背光使能路径。
变体与模组的唯一真源是 `tools/pack/hardware-variants.mk`；矛盾组合会在编译前失败。
**`NT26F9D0`/`F9D_A` 包不得进入对外发布目录或离线包。**
版本看板卡/模组丝印或问用户，**确认不了先问，不要照抄示例默认值**
（2026-11-19 实测：按 F9D 编的包烧到 V02 板不匹配，需按 F8D 重编重烧）。
下列命令使用默认 V02，不需要再传 `MODEM`、`MODEMPKG` 或硬件开关。只有内部 V01 验证才写
`LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`（可同时传 `MODEM=NT26F9D0 MODEMPKG=F9D_A` 以便自文档化）：

`BUILD_MODE` 二选一：

```powershell
# Windows：必须先经 build.bat（裸 shell 里 make 不在 PATH）
.\build.bat all PROJECT=L_CT4IT02_1698W BUILD_MODE=app
.\build.bat all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo
```

```bash
# Linux：系统 make
# 应用模式：默认 APP_BAJI_EN=y，可用 APP_*_EN=y 叠加其他应用
make all PROJECT=L_CT4IT02_1698W BUILD_MODE=app

# demo 模式
make all PROJECT=L_CT4IT02_1698W BUILD_MODE=demo
```

`LIOT_LVGL_UI_WATCH_PROFILE`、`GCC_PATH`、`rtk` 包装和 basePkg 门禁见仓库根 `AGENTS.md` §15。

**迭代用 `build`，发布/改开关用 `all`**（2026-11-24 本仓实测，同一份改动各编一次）：

| 目标 | 行为 | 重编 CC | 挂钟 |
| --- | --- | --- | --- |
| `all` | `all: clean build`，先删 `gccout/<工程>` 再全编 | 215 | 506 s |
| `build` | `_build_core` 按 `-MMD` 增量 | 1 | 21.7 s |

两者产物等价（都出 `binpkg`）。**改 `HWDEMO_*_EN` / `APP_*_EN` 这类 `-D` 开关必须 `all`**：
make 不跟踪编译选项，`build` 会把旧 `.o` 直接链接，固件里还是旧行为而 exit 0。
调文案/颜色/尺寸只动 `.c`，用 `build` 就行——这是许愿式迭代快慢的关键。

## 2. 不要依赖 64 位格式化输出

关键业务路径不要依赖 `%lld`、`%llu`、`PRI64`、`PRIu64`、`SCNu64` 等 64 位格式化输出；
时间戳、尺寸、索引和计数优先使用 32 位变量。

## 3. `liot_trace` 单条日志最多 4 个动态参数

字段更多时拆成多条，或先输出摘要再输出分组细节；不要依赖历史上偶尔可通过的 8 参数、
9 参数边界行为。

## 4. 十六进制预览使用保守写法

- 优先用 `0x%x` 打印单个字段。
- 避免批量 `"%02X %02X ..."` 格式；必须打印多字节时拆成多条短日志。

```c
/* 推荐 */
liot_trace("buf_len=%u\n", len);
liot_trace("first4=0x%x 0x%x 0x%x 0x%x\n", b0, b1, b2, b3);

/* 不推荐 */
liot_trace("first8=%02X %02X %02X %02X %02X %02X %02X %02X\n", ...);
```

## 5. 调试日志换行

`LIOT_PRINTF`（[lierda_log.h](driver/inc/lierda_log.h)）已自带 `\r\n`，格式串不要重复
写换行；直接调用 `liot_trace` 时在格式串末尾补 `\n`，避免多条日志粘连。

## 6. 交付前自动测试门禁

改动本工程代码后，按 [tests/autotest/README.md](tests/autotest/README.md) 的
「交付前门禁（Definition of Done）」跑对应的自动测试层级，达到退出码 0 才可交付；
新增 AT 命令 / 编译开关 / 端口模型项必须同步新增 L0 契约用例。

## 7. 代码注释语言：默认英文

**默认英文**。C/H 源码与编译脚本（工程 `Makefile`、`tests/Makefile`、`.mk` 等）里的
注释一律写英文，包括 Doxygen 注释（`@brief` / `@param` / `@return` / `@note`）。

**只有一种例外**：用户在本次任务里**明确要求**注释用中文（例如「注释写中文」
「用中文写注释」）时才写中文。会话语言、提问语言、文档语言都不构成该要求。
改动既有中文注释所在的代码时，顺手把涉及的注释翻成英文，不做与本任务无关的全仓重写。

英文注释约定：

- 用半角标点（`,` `:` `;` `()` `->`），不用 `，：；（）`；保留原有的换行、缩进与
  注释符号位置，不重排段落。
- 标识符、宏名、寄存器名、AT 命令与路径保持原样，只在句子里当名词用。
- 本约束只覆盖**注释**：面向用户的运行日志与 UI 字符串（`liot_trace` / `TEST_ASSERT_*`
  的字符串参数等）按产品需要决定语言，不受此条约束。
