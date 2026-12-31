# demo_extflash：板载 P25Q64 外部 Flash 演示

> 一句话：**一条开关、一个入口线程、一封日志前缀**，用 `HWDEMO_EXTFLASH_MODE`
> 选 `raw` 擦写或 `fs` LittleFS 文件演示。两种形态编译期二选一。

- 源文件：`examples/L_CT4IT02_1698W/demo/src/demo_extflash/demo_extflash.c`
- 入口线程：`liot_extflash_demo_thread`（栈 10240 B）
- 芯片：板载 P25Q64，8 MB，SPI1
- 宿主测试：同目录 `test/`（模块名 `extflash`）

## 1. 这个 demo 是什么

同一颗 Flash，两种看它的方式：

| 形态 | 做什么 | 适合验证 |
| --- | --- | --- |
| `raw`（默认） | 擦除 / 写 / 读 / 整扇区读-改-写 | SPI 接线、扇区擦除、写读一致性 |
| `fs` | LittleFS 挂载 / 建目录 / 写文件 / 读回 / 目录遍历 | 文件系统层、挂载与掉电后能否重挂 |

两者都走同一个应用层生命周期管理器（`demo_extflash_mgr.c`），因此可以和照片库
（`demo_lvgl_photo_lfs`）、睡眠场景等其他 extflash 使用者同时存在，而不会重复初始化硬件。

## 2. 开关

| 开关 | 默认 | 说明 |
| --- | --- | --- |
| `HWDEMO_EXTFLASH_EN` | `n` | 总开关，`y` 才编译本 demo |
| `HWDEMO_EXTFLASH_MODE` | `raw` | `raw` / `fs`，只接受这两个值，其余构造期报错 |

```powershell
# raw 形态
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_EXTFLASH_EN=y

# fs 形态
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_EXTFLASH_EN=y HWDEMO_EXTFLASH_MODE=fs
```

Linux 用系统 `make`，参数相同。

三条构造期保护（都在 `examples/L_CT4IT02_1698W/Makefile` 的 demo 分支里）：

1. `HWDEMO_EXTFLASH_MODE` 不是 `raw`/`fs` → `$(error)`；
2. `MODE=fs` 且 `HWDEMO_LVGL_PHOTO_LFS_EN=y` → `$(error)`（同一个 LittleFS 窗口）；
3. 旧开关（`HWDEMO_EXTFLASH_P25Q64_EN` / `_LFS_EN`）与新开关同时出现 → `$(error)`。

## 3. 两种形态各做什么

两种形态共享同一段入口：启动延时 2 s → `demo start` → 管理器 init → 取访问锁 →
`flash ready` → 执行形态步骤 → `SUMMARY` → 解锁 + 释放引用 → `demo done`。
形态只负责"测试步骤"本身。

### 3.1 `raw` 形态（默认）

1. `0x000000` 起擦一个 4 KB 扇区；
2. 写 256 B（`buffer[i] = 0x31 + i`，步长 1）；
3. 读回 256 B 并逐字节比对；
4. `0x001000` 起做**整扇区读-改-写**：填 4 KB（`0x51 + i`）→ 擦 → 写 → 读 → 比对；
   再就地改 4 个字节（`0xAA 0xBB 0xCC 0xDD`，偏移 100）→ 擦 → 写 → 读 → 比对。
   第二次比对通过，才说明"整扇区写回"真的发生了，而不是只写补丁。

### 3.2 `fs` 形态

1. 在 `0x010000` 起、`0x200000` 大的窗口上挂载 LittleFS（block 4096 / read 256 / prog 256）；
2. 挂载检查失败时：先打印一条带窗口地址的 `WARN`，**格式化一次**，再重新挂载
   （只试一次，失败就退出，不会反复擦写）；
3. `/flash` 目录不存在则创建（已存在视为成功）；
4. 写 640 B（`buffer[i] = 0x41 + i*3`）到 `/flash/p25q64_basic.bin` → seek 0 → 读回 →
   比对 → close；
5. 遍历 `/flash` 打印目录项；
6. 清理：删文件、删目录、`liot_fdeinit_ext()`，释放缓冲区。

## 4. 文件与职责

| 文件 | 职责 | 什么时候改 |
| --- | --- | --- |
| `demo_extflash.c` | 唯一入口线程 + 两个形态的测试步骤 | 改测试流程 |
| `demo_extflash_config.h` | 板级数字：SPI 口、窗口偏移/大小、种子、延时、日志前缀 | 换板 / 换分区 |
| `demo_extflash_mgr.c/.h` | 电源轨 + SPI pinmux + 引用计数 + 访问锁 | 换硬件引脚 |
| `demo_extflash_core.h` | header-only 纯逻辑：填充模式、tick 回绕 | 加可宿主测的逻辑 |
| `test/` | 上述纯逻辑的主机端单元测试 | 加断言 |

`demo_extflash.c` 从上到下分三段，读代码按段看即可：

1. **common**：flash 配置、tick 帮助函数、形态标识宏；
2. **shape**：`#ifdef DEMO_EXTFLASH_MODE_FS` 二选一编译，两个分支都只定义
   `static int32_t demo_extflash_run(void)`；
3. **entry**：`liot_extflash_demo_thread`，完全不关心当前是哪种形态。

## 5. 生命周期与共存

厂商 `liot_flash_init_ext()` **不是幂等的**：两个任务同时调用，第二个会在创建 SPI
互斥量时失败并触发看门狗复位。因此所有 extflash 使用者都走管理器：

- **引用计数**：首个使用者初始化硬件，最后一个使用者调 `liot_flash_deinit_ext()`；
- **访问锁**：一次多步操作（整段测试、照片落盘）期间不允许别人插进来；
- 管理器**只管硬件生命周期，不管分区**——窗口是每个使用者自己的事。

`MODE=raw` 只碰 `0x000000` 与 `0x001000`，与照片库（`0x010000` 起）不重叠；
`MODE=fs` 会碰照片库的窗口，所以由第 2 节的构造期检查拦住"同时开"。

## 6. 日志怎么读

统一前缀 `[demo_extflash]`，字段按 `stage=` / `step=` / `mode=` 分组，单行最多 4 个动态
参数（板级规则见 `examples/L_CT4IT02_1698W/AGENTS.md` §3）。

`raw` 形态一次正常运行的骨架：

```text
[demo_extflash] demo start board=L_CT4IT02_1698W chip=P25Q64_8MB mode=raw
[demo_extflash] owner=extflash_raw flash ready refcount=1
[demo_extflash] flash ready total=0x00800000
[demo_extflash] stage=raw step=erase ok offset=0x000000 tick=12
[demo_extflash] stage=raw step=write ok offset=0x000000 size=256 tick=3
[demo_extflash] stage=raw step=read ok offset=0x000000 size=256 tick=2
[demo_extflash] stage=raw step=verify ok offset=0x000000 size=256 tick=0
[demo_extflash] stage=raw raw_basic pass offset=0x000000 size=256 tail=0x30
[demo_extflash] stage=raw raw_rmw pass offset=0x001000 size=4096
[demo_extflash] stage=raw rmw data b0=0xaa b1=0xbb
[demo_extflash] stage=raw rmw data b2=0xcc b3=0xdd
[demo_extflash] SUMMARY mode=raw result=pass total_tick=...
[demo_extflash] demo done
```

`fs` 形态：

```text
[demo_extflash] demo start board=L_CT4IT02_1698W chip=P25Q64_8MB mode=fs
[demo_extflash] stage=fs window base=0x010000 total=0x200000
[demo_extflash] stage=fs step=mount ok free=... tick=...
[demo_extflash] stage=fs file_basic pass size=640 write_tick=... read_tick=...
[demo_extflash] stage=fs dir list path=/flash
[demo_extflash] stage=fs dir entry name=p25q64_basic.bin type=...
[demo_extflash] stage=fs cleanup remove file=/flash/p25q64_basic.bin ret=0
[demo_extflash] SUMMARY mode=fs result=pass total_tick=...
[demo_extflash] demo done
```

判读要点：

| 看到的行 | 含义 |
| --- | --- |
| 有 `demo start`、没有 `flash ready` | 管理器 init 失败，紧跟的 `failed ret=` 是原因 |
| `step=mount FAIL` 后出现 `WARN format` | 该窗口没有可用 LittleFS，正在格式化 |
| `WARN format` 反复出现 | 窗口被别的使用者改了，或硬件不稳 |
| `SUMMARY ... result=fail` | 形态步骤失败，往上找第一条 `FAIL` 行 |
| 只有 `raw_basic pass` 没有 `raw_rmw pass` | 4 KB 堆分配或整扇区写入有问题 |

`result=pass` 加上 `demo done` 才算完整通过；失败时还会额外打印 `demo failed ret=`。

## 7. 旧开关迁移

| 旧 | 新 | 说明 |
| --- | --- | --- |
| `HWDEMO_EXTFLASH_P25Q64_EN=y` | `HWDEMO_EXTFLASH_EN=y`（`MODE` 默认 raw） | 等价，构造期打印弃用告警 |
| `HWDEMO_EXTFLASH_P25Q64_LFS_EN=y` | `HWDEMO_EXTFLASH_EN=y HWDEMO_EXTFLASH_MODE=fs` | 等价，构造期打印弃用告警 |
| 两个旧开关都 `y` | —— | 直接 `$(error)`：一条固件只跑一种形态 |

同时改名（一次性，跟着改即可）：

| 旧 | 新 |
| --- | --- |
| 线程 `liot_extflash_p25q64_demo_thread` / `liot_extflash_p25q64_lfs_demo_thread` | `liot_extflash_demo_thread` |
| 日志前缀 `[p25q64_raw]` / `[p25q64_lfs]` | `[demo_extflash]` |
| 目录 `demo/src/demo_extflash_p25q64{,_lfs}/` | `demo/src/demo_extflash/` |
| 模块名 `extflash_p25q64` | `extflash` |
| `demo_extflash_p25q64_mgr_*` | `demo_extflash_mgr_*` |
| 头文件 `demo_extflash_p25q64_core.h` | `demo_extflash_core.h` |
| 逐段 `rmw_*_tick=` 字段 | 由 `stage=raw step=* ok tick=` 承担 |

`demo_sleep` 与 `demo_lvgl_photo_lfs` 引用的是管理器，已随本次改名同步；它们自身的开关不变。

## 8. 测试

```sh
# 纯逻辑宿主测试（填充模式 / tick 回绕）
make -C examples/L_CT4IT02_1698W/demo/src/demo_extflash/test test
make -C examples/L_CT4IT02_1698W/tests host-test MODULE=extflash

# 分层自动测试（L0 契约 + L1 宿主 + L2 产物自检）
python examples/L_CT4IT02_1698W/tests/autotest/run_autotest.py --level static
```

L0 契约用例覆盖：开关默认值、Makefile 挂载块、单入口与外设归属、core seam 登记、
宿主测试登记、日志参数预算、Flash 窗口互斥（fs 与照片库不得同开）。

## 9. 常见问题

- **构建报 `both mount LittleFS on the same window`**：`MODE=fs` 与照片库不能同开，
  改 `MODE=raw` 或关掉 `HWDEMO_LVGL_PHOTO_LFS_EN`。
- **构建报 `deprecated aliases`**：旧开关与新开关不能混用，只留 `HWDEMO_EXTFLASH_EN`
  + `HWDEMO_EXTFLASH_MODE`。
- **`fs` 形态每次都格式化**：先确认上一次是不是被别的使用者（照片库 / 睡眠场景）动过
  同一窗口；反复格式化会加速磨损。
- **和 vendor 示例重名**：`examples/demo/src/demo_extflash.c`（vendor 树，开关
  `EXDEMO_EXTFLASH_EN`）里也有个 `liot_extflash_demo_thread`，那是另一棵工程树，
  不参与本工程链接；引用时请带路径区分。
- **想改窗口或换板**：只改 `demo_extflash_config.h`；引脚在 `demo_extflash_mgr.c`。

## 10. 实测记录

### 10.1 2026-11-23，V01 板（`NT26F9D0` / `F9D_A`），`raw` 形态

```powershell
# 1) 构建（.map 里应能看到 demo_extflash.o 与 demo_extflash_mgr.o）
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_EXTFLASH_EN=y

# 2) 烧录 + 三层校验 + 烧后检查
python tools/flashtools/flash_cli/flash.py gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F9D0_01.binpkg --verify --post-check

# 3) 复位抓 28 s 启动日志
python tools/flashtools/flash_cli/capture_log.py --reset --seconds 28 --out out\extflash_boot_raw.log
```

结果（原文摘录，共 26 行）：

```text
[demo_extflash] demo start board=L_CT4IT02_1698W chip=P25Q64_8MB mode=raw
[extflash_mgr] owner=extflash_raw flash ready refcount=1
[demo_extflash] flash ready total=0x00800000
[demo_extflash] stage=raw step=erase ok offset=0x000000 tick=19
[demo_extflash] stage=raw raw_basic pass offset=0x000000 size=256 tail=0x30
[demo_extflash] stage=raw raw_rmw pass offset=0x001000 size=4096
[demo_extflash] stage=raw rmw data b0=0xaa b1=0xbb
[demo_extflash] stage=raw rmw data b2=0xcc b3=0xdd
[demo_extflash] SUMMARY mode=raw result=pass total_tick=160
[extflash_mgr] owner=extflash_raw last owner deinit, refcount=0
[demo_extflash] demo done
```

判读：`tail=0x30` 是 `0x31 + 255` 的回绕值，说明 256 B 写读一致；RMW 两次擦写后
四个补丁字节仍是 `aa bb cc dd`，说明整扇区回写生效；`refcount` 从 1 回到 0，
管理器最后一次释放即 `deinit`，没有残留。

产物侧交叉核对：`.bin` 里存在 `stage=raw` / `raw_basic pass` / `raw_rmw pass`，
**不存在** `stage=fs`；镜像确实只链入 raw 形态。

### 10.2 `fs` 形态

本轮**未上板**：`MODE=fs` 会挂载并在异常时 format `0x010000` 起的照片库窗口，
属于破坏性操作，需先确认该窗口没有需要保留的照片数据（或先备份）。验证步骤相同，
把第 1 步换成 `HWDEMO_EXTFLASH_MODE=fs`，日志应出现 `stage=fs window base=0x010000`
与 `stage=fs file_basic pass`。`fs` 的纯逻辑（填充模式）已由宿测覆盖。
