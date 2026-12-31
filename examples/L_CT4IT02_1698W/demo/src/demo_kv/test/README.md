# demo_kv 宿主单元测试

`demo_kv_core.h` 的纯逻辑层单测，跑在**开发机上**（Unity + 宿主 gcc），
不需要固件工具链、不需要模组硬件。

## 跑法

```bash
cd examples/L_CT4IT02_1698W/demo/src/demo_kv/test
make test          # 编译并运行全部用例
make smoke-test    # 只跑关键用例（同值写入抑制）并校验结果串
make list-tests    # 列出用例名
make clean
```

宿主没有 gcc 时指定：

```bash
make test CC=/path/to/gcc
```

接入 L1 汇总（可选）：在 `examples/L_CT4IT02_1698W/tests/Makefile` 的
`MODULE_MAP` 增加一行

```makefile
MODULE_MAP += kv:demo/src/demo_kv/test
```

之后 `make -C examples/L_CT4IT02_1698W/tests host-test` 会带上本模块。

## 用例清单（14 个）

| 用例 | 覆盖点 |
| --- | --- |
| `test_crc8_vector_and_sensitivity` | CRC8 标准向量 `"123456789"→0xF4`、全零、单比特翻转敏感性、NULL |
| `test_key_validation_rules` | key 长度 1..15、字符集 `[A-Za-z0-9_.-]`、空格/斜杠/冒号/等号拒收 |
| `test_layout_and_capacity_math` | 槽位 84 B、2 KB arena → 24 槽、1 KB → 12 槽、字段偏移自洽 |
| `test_mount_blank_arena_formats` | 擦除态（全 0xFF）arena 自动格式化；非法参数 |
| `test_set_get_blob_roundtrip` | blob 写入/读回、缓冲区过小、不存在的 key、零长度 value |
| `test_typed_u32_i32_and_str` | u32/i32（含负数）/str 往返；超长 value、非法 key 拒收 |
| `test_update_in_place_and_noop_write_guard` | 原地更新不增槽位；**同值写入不置脏** |
| `test_delete_and_slot_reuse` | 删除→DEAD；FREE 充足时 DEAD 不复用；**2 槽小 arena 表满后必须复用 DEAD** |
| `test_capacity_exhausted_and_full_table` | 写满 24 槽 → `NO_SPACE`；删一个后可再写 |
| `test_corrupt_slot_is_reclaimed` | 人为打坏 CRC → 该键读不到；表满时损坏槽位被回收 |
| `test_compaction_reclaims_dead_slots` | compact 前移存活记录、DEAD 归零；无 DEAD 时是空操作且不置脏 |
| `test_remount_persists_data` | 模拟断电重启：重新 mount 不触发 format，数据完好 |
| `test_enumeration_lists_all_keys` | 枚举只列出存活键，已删除键不出现 |
| `test_invalid_params_rejected` | NULL/零长度/未 mount 等非法参数全部返回对应错误码 |

## 约定

- arena 是测试内的静态数组（`g_big` 2048 B / `g_small` 176 B），**不触碰真实 NVRAM**。
- `demo_kv_mount()` 的 `did_format` 出参用于区分"首次上电"与"正常重启"，
  单测里用全 0xFF 模拟擦除态、用保留原内容模拟重启。
- 槽位分配优先级 `FREE > DEAD > CORRUPT`，单测对该优先级有显式断言；
  若日后改优先级，相关用例会红。

## 硬件在环结果（2026-10-18）

宿主单测之外，已在 L_CT4IT02_1698W 模组上实跑：自检 `PASS (fails=0)`、
`boot_cnt` 跨 `AT+ECRST` 复位精确递增、30 s 无复位。过程中修了两个只有真机
才能暴露的问题（任务栈 4096→10240；NVRAM arena 2048→512 B），
原因与实测记录见 `../docs/demo_kv.md` 的「存储布局」一节。
