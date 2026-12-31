# demo_button_pwrkey 宿主单元测试

`demo_button_pwrkey_core.h` 的纯逻辑单测，跑在**开发机上**（Unity + 宿主 gcc），
不需要固件工具链、不需要模组硬件、不需要按下任何键。

## 跑法

```bash
cd examples/L_CT4IT02_1698W/demo/src/demo_button/test/pwrkey
make test          # 编译并运行全部用例
make smoke-test    # 只校验关键用例（长按、按键开机保持）的结果串
make list-tests    # 列出用例名
make clean
```

宿主没有 gcc 时指定 `make test CC=/path/to/gcc`。

在工程根目录跑（经 `tests/Makefile` 汇总）：

```powershell
.\build.bat -C examples\L_CT4IT02_1698W\tests host-test MODULE=pwrkey
```

## 用例清单（12 个）

| 用例 | 覆盖点 |
| --- | --- |
| `test_short_press` | PRESS→RELEASE 恰好一个短按；连续两轮都能上报 |
| `test_long_press` | PRESS→LONGPRESS 恰好一个长按；重复 LONGPRESS 不再上报 |
| `test_release_after_long_silent` | 长按后的 RELEASE 不得退化成短按；之后状态机可继续用 |
| `test_repeat_ignored` | 阈值前后的 REPEAT 全部静默，且不吞掉本轮短按 |
| `test_boot_hold_ignores_all` | 按键开机保持期间 PRESS/LONGPRESS/REPEAT 全部无动作 |
| `test_boot_hold_release_arms` | 松手后按键立即恢复：短按与长按都生效 |
| `test_stray_and_unknown` | 杂散 RELEASE/LONGPRESS/REPEAT 与未知事件号都不产生动作，且不锁死 |
| `test_null_and_reset` | `NULL` 不崩；`sm_init` 是完整复位（在途按压被遗忘） |
| `test_ring_keeps_newest` | 40 条事件进 32 槽：留下最近 32 条，`seq`/秒数按龄可读，越界取空 |
| `test_ring_wraps_and_clears` | `clear` 清窗口不清总数；清空后新条目的 `seq` 接着总数走 |
| `test_ring_null_safe` | 环指针为 `NULL` 时初始化/记录/清空/读取都不崩（两个任务都会碰到） |
| `test_event_names_round_trip` | 事件名可反解回同一事件（AT 打印与 `AT+PWRKEY` 注入共用这张表） |

## 约定

- 用例只喂事件序列、只断言动作，不碰时间：长短按的计时完全由底包的
  `pwrKeyTask` 定时器给出（长按阈值为 `DEMO_BUTTON_PWRKEY_LONGPRESS_MS`）。
- 事件顺序固定为 PRESS → [LONGPRESS → REPEAT…] → RELEASE，与底包实测一致
  （2026-11-23 反汇编，见 `../docs/demo_button_pwrkey.md`）。
- `boot_hold` 是本 demo 与参考实现的关键差别：只屏蔽"按键开机那一次保持"，
  不影响之后任何一次按压。改这段逻辑前先跑 `test_boot_hold_*` 两条用例。
