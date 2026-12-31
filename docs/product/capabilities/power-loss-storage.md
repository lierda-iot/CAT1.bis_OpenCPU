# 能力卡：断电保存（NVRAM 512 B 窗口 + 定长槽 KV）

> 状态：已验证（2026-11-26，两次独立开机读到同一状态）
> 适用："下次开机还在"的少量状态：进度、收藏、设置、光标位置、已读标记。
> 不适用：大块数据、高频写（每秒级）、需要事务/多记录的日志（见 §6）。

## 1. 一句话

SDK **没有** KV API，只有 `Liot_nvmRead/Liot_nvmWrite` 两个裸读写；把它包成"定长槽 + CRC8 +
脏数据抑制"的小表就是本仓库的 [`demo_kv`](../../../examples/L_CT4IT02_1698W/demo/src/demo_kv/docs/demo_kv.md)，
而**页面只需要复用它的 core 引擎**（`demo_kv_core.h`，header-only、可宿主单测），
不必把 demo 的全局实例拖进来。

## 2. 硬约束（先记住这三条，再谈设计）

| 约束 | 值 | 出处 |
| --- | --- | --- |
| NVRAM 保留分区 | 2 KB | `liot_nv.h` |
| **单次写上限** | **512 B**；`Liot_nvmWrite(data, 2048, 0)` 会让模组**硬复位**（2026-10-18 实测，反汇编已排除参数校验与 malloc 失败路径） | `demo_kv.md`「存储布局」 |
| 槽位格式 | 84 B = state(1) + key_len(1) + val_len(2) + key(15) + **value(64)** + crc8(1) | `demo_kv.md` |
| 默认容量 | 512 B arena = 头 8 B + **6 槽**，即 6 个 ≤64 B 的值 | 同上 |

**所以"多存一点"不是加大 arena，而是换后端**（`-DDEMO_KV_BACKEND_FS` 走内部 LittleFS），
或者压 value（容量换挡表：32 B 值 → 9 槽）。

## 3. 示例页怎么用它（一个真实布局）

想存的是 1025 只的"已见"位图 = **129 B**，但单值上限 64 B：

```
129 B 位图  →  3 个 43 B 的槽 (seen0/seen1/seen2)  +  1 个 4 B 的游标槽 (idx)  =  4 / 6 槽
```

43×3 是同尺寸切分（导出就是一段 `memcpy`），并且用**编译期断言**把"切分必须刚好覆盖 129 B"
和"每块必须 ≤ 单值上限"钉死——布局错了编不过，而不是运行期发现少存一位：

```c
#if (DEMO_SAMPLE_SEEN_CHUNK * DEMO_SAMPLE_SEEN_CHUNKS) != DEMO_SAMPLE_SEEN_BLOB
#error "seen chunking must cover exactly DEMO_SAMPLE_SEEN_BLOB"
#endif
#if DEMO_SAMPLE_SEEN_CHUNK > DEMO_KV_VALUE_MAX
#error "a seen chunk must fit one KV value"
#endif
```

## 4. 最小用法

```c
static uint8_t g_arena[512];          /* 页面自己的镜像，和 demo_kv 的全局实例无关 */
static demo_kv_t g_kv;

/* 1) 开机：读窗口 → mount（首次上电会自动 format） */
if (!Liot_nvmRead(g_arena, sizeof(g_arena), 0)) { /* 用 RAM 里的空表继续跑 */ }
demo_kv_mount(&g_kv, g_arena, sizeof(g_arena), &did_format);   /* did_format=1 是首启正常 */

/* 2) 读 */
demo_kv_get(&g_kv, "seen0", buf, 43, &len);
demo_kv_get_u32(&g_kv, "idx", &cursor);

/* 3) 写：set 只改 RAM，flush 才落盘 */
demo_kv_set(&g_kv, "seen0", buf, 43);
demo_kv_set_u32(&g_kv, "idx", (uint32_t)state->index);
if (demo_kv_is_dirty(&g_kv)) {                       /* 同值写会被抑制，这里通常是 false */
    Liot_nvmWrite(g_arena, sizeof(g_arena), 0);      /* 一次写满 512 B，不拆 */
    demo_kv_commit_done(&g_kv);
}
```

要点：**一次写满整个 512 B 窗口**（read-modify-write），不要按槽写 84 B——
写次数少、不会踩到"部分写"的中间态。

## 5. 判据与日志

| 日志 | 含义 |
| --- | --- |
| `[sample] store load seen=2 index=0` | 读到 2 只已见、光标在第 0 只 |
| `[sample] store load stored=1 formatted=0` | `stored=1` 有存档；`formatted=1` 说明这块是**首次上电**，属正常 |
| `[sample] store save seen=3 index=0 bytes=512` | 真写了一次 512 B |
| 没有 `store save` 行 | 大概率是"没变化"，`demo_kv_set` 抑制了写，**不是保存失败** |

`liot_trace` 最多 4 个动态参数，所以 load 拆成两行打——这不是啰嗦，是平台限制。

## 6. 坑

1. **别把 arena 开到 2 KB**：整分区写会让模组硬复位（§2）。512 B 是实测能稳定写的大小，
   其余部分靠 read-modify-write 保住。
2. **首启 `formatted=1` 不是错误**：新分区没有任何键，空集合就是正确答案；页面要能带着
   空表继续跑，而不是弹错误。
3. **"没有 save 日志"≠"没保存"**：同值写被抑制，省的是擦写寿命，不是功能。
4. **`Liot_nvmWrite` 会阻塞调用者**（具体毫秒数**没测**，别指望它异步）；不要在 LVGL 刷新
   回调或触摸中断里直接写，放到"用户动作结束"的定点点上。
5. **value 上限 64 B 是硬墙**：超了必须拆槽（示例就这么干的），拆槽时用编译期断言钉住总长。
6. **CRC8 是每槽独立的**：一个槽坏只丢一个键，其余自愈回收；别自己再加全局校验盖掉这个特性。

## 7. 搬到新页面要做什么

1. `#include "demo_kv_core.h"`，自己声明 512 B arena 与 `demo_kv_t`（不要复用 demo 的全局实例）；
2. 画一张"键 → 值大小"表，确认每个值 ≤64 B，超出就拆；
3. 两个入口：`load()`（开机一次，失败就带着空状态跑）、`save()`（动作定点点，脏了才写）；
4. 宿主测试：`demo_kv_core.h` 是纯 RAM 逻辑，可以像 `demo_kv/test` 那样 14 条用例全覆盖；
5. 真机验证：连续两次开机看 `store load` 的 `seen=` 是否一致（这是唯一能证明"真的断电保存"的证据）。

## 8. 证据与日期

- NVRAM 512 B 上限与 2048 B 复位：2026-10-18 实测（`demo_kv.md`）；
- 示例存档跨两次独立开机一致：`store load seen=2`（2026-11-25）；
- 页面链路：`demo_sample_store.c` 188 行，load/save 各一条路径，镜像成本可忽略（4 个槽 + 512 B RAM）。
