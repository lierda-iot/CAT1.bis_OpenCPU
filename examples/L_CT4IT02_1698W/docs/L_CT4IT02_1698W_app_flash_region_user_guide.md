# 应用区扩容从 fs 借：只调 CODE_REGION_ADJUST

> 适用：`L_CT4IT02_1698W`（V01 `NT26F9D0`/`F9D_A`；V02 `NT26F8D0`/`F8D_A`）的 `BUILD_MODE=app` 构建
> 最后核对：2026-12-15（构建脚本、分区表与源码核对；新数值的上板结果**未验证**）

**什么时候读我**：链接时报 `region 'FLASH' overflowed`，或想用内部 `fs` 的空间放应用代码，或想知道
`appsdk`、`fs`、`CODE_REGION_ADJUST` 三者到底谁决定应用能占多大。

## 1. 一句话结论

应用区大小由工程 `config` 里的 **`CODE_REGION_ADJUST`**（[config:8](../config#L8)）调整。它加在
应用 `FLASH` 链接区上，同时把应用看到的 `fs` 起点往后推，**等量**减小可用 `fs`：

- 调大：应用区变大，可用 `fs` 变小。
- 调小：应用区变小，可用 `fs` 变大。

底包 `partition_info.txt` 的 `appsdk` 行是基线，`fs` 行是 `fs` 的终点锚点；**不要把改 `partition_info.txt`
当成项目级调区入口**（见 §6）。

| 想改的量 | 由什么决定 | 在哪改 |
| --- | --- | --- |
| 应用链接上限（能放多大） | `appsdk` 基线 + `CODE_REGION_ADJUST` | 工程 `config` |
| 应用运行期看到的 `fs` 区间 | `fs` 终点 − 应用区终点 | 由上面一项间接决定 |
| 分区表里的名义 `appsdk` / `fs` | 底包生成的分区表 | 底包，不是本项目旋钮 |

## 2. 当前账（F9D_A / F8D_A，未改动时）

| 项 | 值 | 依据 |
| --- | --- | --- |
| `appsdk` 行 | 起点 `0x271000`，大小 `0x2B4000`（约 2.70 MiB） | [partition_info.txt:37](../../../components/basePkg/F9D_A/partition_info.txt#L37) |
| `fs` 行 | 起点 `0x525000`，大小 `0x2B2000`（约 2.70 MiB），终点 `0x7D7000` | [partition_info.txt:23](../../../components/basePkg/F9D_A/partition_info.txt#L23) |
| `CODE_REGION_ADJUST` | `0x1F4000`（2,048,000 B） | [config:8](../config#L8) |
| 应用 `FLASH` 链接区 | `0x2B4000 + 0x1F4000 = 0x4A8000`（4.66 MiB） | [mem_map.h:76](../../../components/kernel/include/mem_map.h#L76) |
| 应用看到的 `fs` | 起点 `0x719000`，大小 `0xBE000` = **778,240 B（760 KiB）** | [mem_map.h:109](../../../components/kernel/include/mem_map.h#L109)；[demo_fota.md:51](../demo/src/demo_fota/docs/demo_fota.md#L51) |

所以现在的真实情况是：**分区表写着 `fs` 2.70 MiB，应用实际只挂了 760 KiB**，其余 2 MB 已经通过
`CODE_REGION_ADJUST` 给了应用代码。`mem_map_chk.h` 的注释也把这条路径称为"把 app 区扩大"。
改这个值前先算清楚这笔账，别把已有的 760 KiB 当成还没动过的 2.70 MiB。

对默认单 APP 构建（`CONFIG_MULTIAPP_SLOTX_FLASH_SIZE=0`，TTS/安全启动头只是应用分区内部切分，
不改变外沿）：

```text
应用链接区长度 = appsdk 大小 - 安全启动头 - TTS + CODE_REGION_ADJUST
应用可见 fs 起点 = appsdk 末尾 + CODE_REGION_ADJUST
应用可见 fs 大小 = fs 大小 - CODE_REGION_ADJUST
```

本项目当前安全启动头与 TTS 均为 0，所以应用链接区就是 `appsdk 大小 + CODE_REGION_ADJUST`。

## 3. 把 fs 让给应用：改 `config` 的 `CODE_REGION_ADJUST`

设要额外让出 `X` 字节给应用：

1. `X` 取 `0x1000`（4 KiB）的整数倍，保持 `fs` 起点对齐。
2. 新值 `CODE_REGION_ADJUST = 旧值 + X`。
3. 确认剩余 `fs` 不低于编译门限：`0x2B2000 - 新值 >= 0x2000`（[mem_map_chk.h:5](../../../components/kernel/include/mem_map_chk.h#L5)）。
   8 KiB 只是编译不报错的下限，**不是产品可用余量**；按业务数据量留足。
4. 只改工程 `config`，不改底包 `partition_info.txt`。

当前允许的最大值与示例：

| 档位 | `CODE_REGION_ADJUST` | 应用链接区 | 应用可见 fs |
| --- | --- | --- | --- |
| 现状 | `0x1F4000` | `0x4A8000`（4.66 MiB） | `0xBE000`（760 KiB） |
| 再让 512 KiB | `0x274000` | `0x528000`（5.16 MiB） | `0x3E000`（248 KiB） |
| 理论最大（fs 只剩 8 KiB） | `0x2B0000` | `0x564000`（5.39 MiB） | `0x2000`（8 KiB） |

例：再让 512 KiB，只把 [config:8](../config#L8) 改为：

```make
CODE_REGION_ADJUST = 0x274000
```

不要一上来取理论最大值；最大档只剩 8 KiB 文件系统，任何要落盘的业务都会失败。

## 4. 编译与核对

改完 `config` 后必须**全量重编**，用 `all` 不要用 `build`：`gccout/<工程>/mem_map.txt` 只依赖
`mem_map.h`（[Makefile.rules:83](../../../rules/Makefile.rules#L83)），不会因 `config` 改变而自动重生成；
`build` 还可能复用旧 `.o` 的编译开关。

```powershell
# V02（默认）：NT26F8D0 + F8D_A
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=app

# V01（必须显式）：NT26F9D0 + F9D_A
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F9D0 MODEMPKG=F9D_A LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0 BUILD_MODE=app
```

Linux 把 `.\build.bat` 换成 `make`。编译后核对：

```powershell
Select-String -Path gccout\L_CT4IT02_1698W\mem_map.txt -Pattern "CONFIG_CODE_REGION_ADJUST|CONFIG_APP_BURN_SIZE|CONFIG_APP_DEFAULT_FS_END_ADDR"
Select-String -Path gccout\L_CT4IT02_1698W\L_CT4IT02_1698W_NT26F8D0.lds -Pattern "FLASH \(rx\)"
(Get-Item gccout\L_CT4IT02_1698W\L_CT4IT02_1698W_NT26F8D0.bin).Length
```

期望：`.lds` 的 `FLASH` 长度等于新 `CODE_REGION_ADJUST + 0x2B4000`；`.bin` 长度不超过该长度；
`mem_map.txt` 里 `CONFIG_APP_DEFAULT_FS_END_ADDR` 仍为 `0x7D7000`。如果 `fs` 被挤到小于 8 KiB，
编译会在 `mem_map_chk.h` 报错，这是预期保护。

## 5. 烧录与数据

`CODE_REGION_ADJUST` 变了，应用看到的 `fs` 起点就跟着移。旧 `fs` 里的文件不再对应新的挂载区，
**改前先备份要保留的文件**；改分区布局后按 [FLASH_USAGE.md:229](../../../tools/flashtools/FLASH_USAGE.md#L229)
的建议做擦除：

```powershell
python tools/flashtools/flash_cli/flash.py gccout\L_CT4IT02_1698W\L_CT4IT02_1698W_NT26F8D0_01.binpkg --erase --verify --post-check
```

`--erase` 是破坏性操作：会擦掉文件系统与系统配置区（射频校准区除外），必须先取得授权。
这种布局变化建议用完整的 `--type full`（默认），不要只用 `--type app`。

上板后怎么确认：先看应用能正常启动；再在应用/日志里打印 `liot_internal_fs_free_size_get()`。
擦除后是空盘，空盘空闲值应对应新的 `fs` 容量（`0x2B2000 - 新 CODE_REGION_ADJUST`，再扣文件系统
自身开销），必要时往 `fs` 写文件核对实际容量。新值的上板结果本文**未验证**，需按此条实测；
仅凭编译通过不能算通过。

## 6. 边界与不要做的事

- **不要改底包 `partition_info.txt` 来给某个项目扩容**。它是底包自动生成的描述（文件头写明由
  `get_partition_info.py` 生成），同一个 `MODEMPKG` 的所有工程共用，且底包 `ap_lierda_app.bin` /
  `ap_bootloader.bin` 不会随它重编。项目扩容走 `CODE_REGION_ADJUST`。
- **`CODE_REGION_ADJUST` 只动 Flash 代码区**，不改 RAM。应用静态 RAM 固定 2 MiB
  （`appsdkRam`），不会因为 Flash 调大而变多。
- 应用区最多只能借到 `fs` 剩余 8 KiB；再大必须换更大 Flash、外挂 Flash 或减功能。
- 仓库里已有脚本硬编码了当前 `fs` 地址，例如 [demo_fota.md:51](../demo/src/demo_fota/docs/demo_fota.md#L51)
  的 `0x719000 0xBE000`。调过 `CODE_REGION_ADJUST` 后这些数字要同步重算，否则擦错区。
- FOTA/OTA 在扩大后的应用区上是否正常**未验证**；使用 FOTA 前需单独实测升级链路。
- 回退时把 `CODE_REGION_ADJUST` 改回原值并全量重编；`fs` 起点会移回原处，旧数据同样不能直接沿用。
