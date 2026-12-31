# AT 黄金样本与 spec 格式

> `lsdk-at-check` 的深度资料。样本来源：`tools/flashtools/flash_cli/specs/identity.json`
> 与 2026-11-23 的 L_CT4IT02_1698W + NT26F9D0 / F9D_A 实测（底包升到上游
> V0107 Patch05 之后）。

## 身份与版本黄金样本

| 命令 | 期望回显 | 说明 |
| --- | --- | --- |
| `ATI` | `Lierda` / `NT26F9D0` / `Revision: V1.7.5.0` / `CustRevision: appV01` | 厂商 + 模组型号 + SDK 版本 + 应用版本（2026-11-23 实测；旧底包曾输出单行 `Lierda, F9D_A F9D_A_V0101`） |
| `AT+CGMR` | `F9D_A_V0101-1.7.5.0_appV01` | 固件版本号（flash.py `--expect-version` 的比对对象）；2026-11-23 实测 |
| `AT+TONEVOL?` | `+TONEVOL: 50` | 默认音量；仅 tone 专用包注册。2026-10-21 实测（`DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT` 由 100 下调为 50） |
| `AT+TONEVOL=?` | `+TONEVOL: (0-100)` | 取值范围（量程上限未变） |

## TONEVOL 八步矩阵（tone_full.json 全量）

| 步 | 命令 | 期望 | 意图 |
| --- | --- | --- | --- |
| 1 | `AT+TONEVOL?` | `+TONEVOL: 50` | 默认值（2026-10-21 实测） |
| 2 | `AT+TONEVOL=?` | `+TONEVOL: (0-100)` | 范围查询 |
| 3 | `AT+TONEVOL=30` | `+TONEVOL: 30` + `OK` | 设置生效 |
| 4 | `AT+TONEVOL?` | `+TONEVOL: 30` | 读回确认 |
| 5 | `AT+TONEVOL=101` | `ERROR` | 越界拒绝 |
| 6 | `AT+TONEVOL?` | `+TONEVOL: 30` | **越界后原值保持** |
| 7 | `AT+TONEVOL=50` | `+TONEVOL: 50` + `OK` | 恢复默认（默认值本身仍是合法赋值） |
| 8 | `AT+TONEVOL?` | `+TONEVOL: 50` | 终态确认 |

佐证：设置时应用日志出现 `[tone-1khz] AT volume set=30`。

## spec JSON 格式（at_check.py）

```json
{
  "name": "可读名称",
  "description": "用途与适用固件",
  "port_name": "Lierda At Port",
  "baud": 115200,
  "ignore_prefixes": ["[tone-1khz]"],
  "ready": { "command": "AT", "expect": ["OK"], "timeout_s": 1.0, "attempts": 40 },
  "checks": [
    { "name": "步骤名", "command": "ATI", "expect": ["Lierda", "F9D_A"] },
    { "name": "越界步", "command": "AT+TONEVOL=101", "expect": ["ERROR"] }
  ]
}
```

字段要点：

- `port_name`：按描述匹配端口，**不要写 COM 号**；
- `ignore_prefixes`：忽略应用日志前缀行，避免与 AT 回显混淆；
- `ready`：开抓后的就绪探测（命令 + 期望 + 超时 + 尝试次数）；
- `checks[].expect`：期望**包含**的子串列表，全部命中才算通过；
- schema 定义见 `tools/flashtools/flash_cli/specs/at_check_schema.json`；
  `--list` 可离线预检 spec 内容。

## 新增验证的纪律

1. 新功能/新 AT 命令 → 新增一个 spec 文件，不改 `at_check.py`；
2. 断言必须溯源实测黄金样本（闭环文档章节或新的实测记录），**不接受推演断言**；
3. 会改变状态的步骤（如设置音量）必须在 spec 内恢复默认值；
4. 跨固件变体的判据差异（如 TONEVOL 仅 tone 包注册）写进 spec 的
   `description`，并在引用处注明边界。
