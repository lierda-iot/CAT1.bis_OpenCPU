# AT 校验 spec（at_check.py 输入格式）

`tools/flashtools/flash_cli/at_check.py` 是**通用**的目标机 AT 校验引擎：它不内置任何具体
命令，只按一份 JSON spec 去发命令、收回应、做断言。换模组/换项目时只需新增一份
spec，不改引擎。

## 1. 引擎用法

```bash
# 跑一份 spec（按 port_name 自动探测串口）
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/tone_full.json

# 指定串口
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/tone_smoke.json --port COMx

# 只打印 spec 内容、不碰模组（排障/复核用）
python tools/flashtools/flash_cli/at_check.py --spec tools/flashtools/flash_cli/specs/tone_full.json --list
```

退出码：全部断言通过返回 0，任一失败返回 1。

## 2. 顶层字段

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `name` | 是 | spec 名称，用于日志头 |
| `description` | 否 | 一句话说明 |
| `port_name` | 否 | 按 Windows 描述自动探测（如 `Lierda At Port`）；不填则必须 `--port` |
| `baud` | 否 | 波特率，默认 115200 |
| `ignore_prefixes` | 否 | 从回应里剔除的行前缀（如应用日志 `[tone-1khz]`） |
| `ready` | 否 | AT 就绪探测，见下 |
| `setup` | 否 | 就绪后、正式检查前依次发送的命令列表 |
| `checks` | 是 | 检查项数组，见下 |

`ignore_prefixes` 是关键设计：EC718 的 AT 口同时承载应用日志（`liot_trace`），
判定前必须把日志行过滤掉，否则 `loop=…` 这类行会干扰 `OK`/`+TONEVOL` 的匹配。

## 3. `ready`（就绪探测）

烧录后模组要经过 USB 重新枚举，AT 口可能若干秒才可用。引擎会轮询 `ready.command`
（默认 `AT`）直到回应里出现 `ready.expect`（默认 `["OK"]`），最多 `attempts` 次。

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `command` | `AT` | 就绪探测命令 |
| `expect` | `["OK"]` | 全部子串都出现才算就绪 |
| `timeout_s` | 1.0 | 单次读超时 |
| `attempts` | 40 | 最多轮询次数（间隔 0.5 s） |

## 4. `checks` 检查项

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `name` | — | 检查名（日志 PASS/FAIL 用） |
| `command` | — | 要发送的 AT 命令（空串则只读不写） |
| `expect` | `[]` | 必须**全部**出现的子串（`expect_any=false` 时） |
| `expect_any` | `false` | `true` 时 `expect` 中**任一**出现即通过 |
| `expect_none` | `[]` | 必须**都不**出现的子串（如 `ERROR`） |
| `timeout_s` | 2.0 | 单次读超时 |
| `delay_before_s` | 0.0 | 发送前延时（等待前序状态就绪） |
| `terminators` | `["OK","ERROR","+CME ERROR"]` | 读到这些行即提前结束本次读取 |

判定规则：先按 `expect`/`expect_any` 判定通过，再叠加 `expect_none` 全部不出现。

## 5. 本仓库已有 spec

| 文件 | 用途 |
| --- | --- |
| `specs/identity.json` | 模组身份门禁（ATI/CGMR/CSQ，与内置哪个 demo 无关；`vibe.py` 的通用档） |
| `specs/tone_full.json` | tone demo 全量回归（10 项，会改音量再恢复） |
| `specs/tone_smoke.json` | tone demo 只读冒烟（3 项，不改状态） |
| `specs/at_check_schema.json` | spec 的 JSON Schema（扩展新字段时更新） |

> `vibe.py`（硬件在环一键闭环）默认跑 `tone_full.json`，并会按 boot 日志里
> 有无该 spec 的 `ignore_prefixes` 标记自动判断「spec 是否适用于当前固件」，
> 不适用时跳过该电池并给出警告（`--strict-spec` 可将其升级为 FAIL）。
> 换功能验证时传 `--spec` 指向对应 spec 即可。

## 6. 新增一份 spec 的最小步骤

1. 在 `specs/` 下新建 `<模块>_<场景>.json`；
2. 填 `name`、`port_name`（从 `list_ports.py --lierda-only` 确认描述串）、
   `ignore_prefixes`（该模块的日志前缀）、`ready`（默认即可）；
3. 按「就绪 → 身份 → 关键行为 → 边界」顺序写 `checks`，每条带上明确 `expect`；
4. 跑 `--list` 复核结构，再连真机跑通，记录退出码与耗时进 runbook。

## 7. 与 verify.py / smoke.py 的关系

`verify.py` / `smoke.py` 是本引擎落地前的**具体实现**，行为与本引擎跑
`tone_full.json` / `tone_smoke.json` 一致；引擎稳定后二者可保留为快速别名，也可
改为薄包装指向对应 spec，避免双份逻辑漂移。
