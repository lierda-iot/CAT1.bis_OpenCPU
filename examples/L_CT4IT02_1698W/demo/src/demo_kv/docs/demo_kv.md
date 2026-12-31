# demo_kv —— L_CT4IT02_1698W KV 存储 demo

在 Lierda OpenCPU 的 **NVRAM 保留分区（2 KB，内部 flash）** 上实现一套
定长槽位 KV 表，并提供开机自检任务。

> SDK **没有**原生 KV API，本 demo 是在 `liot_nv.h` 的
> `Liot_nvmRead/Liot_nvmWrite` 之上自建的 KV 层。
> 平台能力、容量、寿命与注意事项见 `demo_kv.c` 文件头注释与
> `components/kernel/lierda_api/liot_nv/liot_nv.h`；实测结论已固化在本文第
> 「存储布局」一节。

## 目录

```
demo_kv/
├── demo_kv_core.h  纯逻辑层：header-only / static inline，只操作 RAM arena，可宿主单测
├── demo_kv.c       固件胶水层：arena <-> 持久区，后端可切，含自检任务
├── docs/demo_kv.md 本文档
└── test/           Unity 宿主单测（14 用例）
```

## 编译

```bash
make all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_KV_EN=y
```

宿主单测：

```bash
cd examples/L_CT4IT02_1698W/demo/src/demo_kv/test && make test
```

## 后端

| 后端 | 宏 | 底层 | 适用 |
| --- | --- | --- | --- |
| NVRAM 保留分区（**默认**） | 无 | `Liot_nvmRead` / `Liot_nvmWrite` | 小配置、低频写 |
| 内部 LittleFS 文件 | `-DDEMO_KV_BACKEND_FS` | `liot_fopen` 系列（文件 `demo_kv.bin`） | 写更频繁、value 更大 |

切换后端不需要改任何调用代码：`demo_kv_init/flush` 内部按宏选后端。

## 存储布局（默认 512 B arena）

```
[0..7]                    头: "LIKV" + version + reserved + crc8 + reserved
[8 .. 8+6*84-1]           6 个定长槽位
槽位: state(1) key_len(1) val_len(2,LE) key(15) value(64) crc8(1)   = 84 B
```

- `state`：`0xFF` FREE（擦除态）/ `0x5A` USED / `0x00` DEAD
- 每槽独立 CRC8（poly 0x07）→ 单槽损坏只丢一个键，可自愈回收
- 定长槽位 → **无碎片**，删除只标记 DEAD，槽位可原地复用

> **为什么默认只有 512 B 而不是占满 2 KB**：硬件实测（2026-10-18）
> `Liot_nvmWrite(data, 2048, 0)` 整分区写入会使模组硬复位，崩溃点在 SDK 内部
> （`apNvramWrite` / `nvramSave2FacAp`，反汇编已排除参数校验与 malloc 失败路径）。
> 512 B 写入可稳定工作，分区其余部分由 read-modify-write 保留。
> 需要更大容量请改用 LittleFS 后端（`-DDEMO_KV_BACKEND_FS`）。

### 容量换挡表

| value 上限 | 槽位大小 | 槽位数（512 B） |
| ---: | ---: | ---: |
| 32 B | 52 B | 9 |
| **64 B（默认）** | **84 B** | **6** |
| 128 B | 148 B | 3 |
| 256 B | 276 B | 1 |

改法：`-DDEMO_KV_VALUE_MAX=32`（`DEMO_KV_KEY_MAX` 同理，默认 15）。

## API

| 函数 | 说明 |
| --- | --- |
| `demo_kv_init()` | 载入持久区镜像并 mount；首次上电自动 format 并落盘 |
| `demo_kv_flush()` | 镜像写回持久区；**无脏数据时是空操作（零擦写）** |
| `demo_kv_set_blob(k,v,len)` | 写二进制（≤ `DEMO_KV_VALUE_MAX`） |
| `demo_kv_get_blob(k,out,cap,&len)` | 读二进制 |
| `demo_kv_remove(k)` | 删除（标记 DEAD） |
| `demo_kv_dump()` | 打印容量/使用/全部键 |
| `demo_kv_set_u32/get_u32/set_i32/get_i32/set_str/get_str` | 类型化便捷接口（core 层，直接传 `&g_kv` 的封装在 demo 内使用） |

错误码：`DEMO_KV_OK / ERR_PARAM / ERR_KEY / ERR_VALUE_LEN / ERR_NOT_FOUND /
ERR_NO_SPACE / ERR_CORRUPT / ERR_NOT_MOUNTED / ERR_BUF_SMALL`。

## 三条磨损保护（重点）

1. **RAM 镜像**：运行时读写全在 512 B RAM 镜像上，只有 `flush()` 触 flash。
2. **批量合并**：一次 `flush()` 把期间所有 `set/del` 合成**一次** `Liot_nvmWrite()`。
   `Liot_nvmWrite` 本身就是"整分区读出-改写-回写"，所以改 1 个键和改 20 个键
   的擦写代价**相同**——务必批量后一次 flush。
3. **同值写入抑制**：`set` 的字节与原记录完全一致 → 不置脏 → `flush()` 空操作。
   典型收益：开机写同一份默认配置，从"每次开机 1 次擦写"降到"仅首次开机 1 次"。

## 自检任务输出

`liot_kv_demo_thread()` 开机 2 s 后跑一遍自检并打印：

```
[demo-kv] demo start backend=nvram-reserved arena=512B
[demo-kv] no-op write guard OK (0 erase cycles)
[demo-kv] flushing...
[demo-kv] flushed ok
[demo-kv] boot_cnt=1
[demo-kv] arena=512B slot=84B slots=6 used=2 dead=0 corrupt=0 free=4 dirty=0
[demo-kv]   boot_cnt         : 4 bytes
[demo-kv]   apn              : 5 bytes
[demo-kv] selftest PASS (fails=0)
[demo-kv] demo done
```

自检项：`boot_cnt` 跨重启累加 → 字符串/blob 往返 → 同值写入抑制 →
删除与槽位复用 → 非法 key/超长 value 拒收 → compact → **一次 flush** → dump。

## 注意事项

1. **NVRAM 保留分区是共享资源**：`examples/demo/src/demo_nvm.c` 也写 offset 0..44。
   不要与它同时开；或用 `-DDEMO_KV_NVRAM_OFFSET=` 错开（需保证 `offset + 512 ≤ 2048`）。
2. **整分区写入会复位模组（硬件实测）**：`size=2048` 的 `Liot_nvmWrite` 不要用；
   本 demo 默认只写 512 B。若必须占用更大区域，先小步验证（如 1 KB）再扩大。
3. **用户不能擦除该分区**：删除靠 DEAD 标记 + `demo_kv_compact()` 重整。
4. **不要在中断/回调里 flush**：`Liot_nvmWrite` 有 flash 操作。
5. **回写途中掉电会丢整个分区**：关键数据请双备份或改走 LittleFS。
6. **首次上电必须落盘一次**：`mount` 触发 format 后 demo 已自动 flush。
6. EC718 平台约束：`liot_trace` 单条日志最多 4 个动态参数（本 demo 已遵守）。
