# demo_button_pwrkey：PWRKEY 长按关机 / 短按计数 / 事件黑匣子

更新时间：2026-11-27

## 1. 定位

本板只有底包 PWRKEY 一个用户可见按键。本 demo 接管它，给出两个动作：

| 动作 | 条件 | 行为 |
| --- | --- | --- |
| 短按 | 在长按阈值前松开 | 打一条 `[pwrkey] short press n=<次数>` |
| 长按 | 按住达到阈值（默认 2000 ms） | 打日志后调用 `liot_power_down(LIOT_POWD_NORMAL)` 软关机 |
| 按键开机保持 | 按住键上电 | **不关机**：本次按压周期整体忽略，松手后才恢复 |

逻辑层 `demo_button_pwrkey_core.h` 不依赖任何 `liot_*` 头，可在开发机上直接跑
（见 [test/pwrkey/README.md](../test/pwrkey/README.md)）；`demo_button_pwrkey.c` 只做队列、任务、
注册与日志。

在判定之外，本 demo 还带一个**事件黑匣子**：每条事件连同"判定成什么"和"当时的
运行秒数"进 32 条环形缓冲，`AT+PWRKEYLOG` 可事后回看。它存在的原因很实际——按键
漏判之后，唯一要紧的问题是"刚才到底收到了什么、我们判成了什么"，而那时事件
已经没了。

## 2. 编译

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_BUTTON_PWRKEY_EN=y
```

以上是默认 V02 命令；V01 必须显式传 `LIOT_BOARD_EC718_L_CT4IT02_HW_V02=0`，并改用
`MODEM=NT26F9D0 MODEMPKG=F9D_A`。

四个开关（默认值在工程 `config`，可在命令行覆盖）：

| 开关 | 默认 | 含义 |
| --- | --- | --- |
| `HWDEMO_BUTTON_PWRKEY_EN` | `n` | 是否编入本 demo |
| `DEMO_BUTTON_PWRKEY_LONGPRESS_MS` | `2000` | 长按阈值（ms），合法 1..32767，越界**编译失败** |
| `DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF` | `1` | 1=长按软关机；0=只打日志（上板观测用） |
| `DEMO_BUTTON_PWRKEY_INJECT_EN` | `n` | `y`=允许 `AT+PWRKEY` 合成按键（**只给台架**，等于把软件按键交给任何能发 AT 的人） |

只观测不关机的第一条命令：

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_BUTTON_PWRKEY_EN=y DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF=0
```

要做注入验证，再传 `DEMO_BUTTON_PWRKEY_INJECT_EN=y`。

## 3. 启动日志

```
[pwrkey] demo start long=2000ms poweroff=1 boot_hold=0
```

- `long`：实际生效的阈值，用来确认 make 变量真的进了固件；
- `poweroff`：长按是否关机；
- `boot_hold=1` 表示接管瞬间按键是按下状态（即按键开机），本次按压不会关机。

## 4. 上板验证（三条）

用串口接 `Lierda At Port` 抓日志（抓法见 `lsdk-serial-log` 技能），然后：

| # | 操作 | 期望 |
| --- | --- | --- |
| 1 | 松开后短按一次 | `short press n=1`，不关机 |
| 2 | 按住 3 s 再松手 | 先出现 `long press`（`poweroff=0` 时为 `long press (poweroff disabled)`），松手后**不再**出现 `short press` |
| 3 | 用按键给设备上电并保持 3 s | 不关机；松手后再长按才关机 |

`poweroff=1` 的镜像上，第 2 步的日志到此为止（模块随即断电）。

## 5. 事件黑匣子与注入（AT）

这三个命令加在**已有的** AT 总表里（`demo_atcmd.c` 是唯一注册点），不新开表。

| 命令 | 作用 | 典型回复 |
| --- | --- | --- |
| `AT+PWRKEYLOG?` | 可读条数 / 开机以来总条数 | `+PWRKEYLOG: 12,12` |
| `AT+PWRKEYLOG=<n>` | 第 n 条（0=最旧）：序号,毫秒,事件,动作 | `+PWRKEYLOG: 11,63870,release,short` |
| `AT+PWRKEYLOG=clear` | 清空可读窗口（总数不变） | `+PWRKEYLOG: cleared` |
| `AT+PWRKEYLOG=?` | 下标范围 | `+PWRKEYLOG: (0-31)` |
| `AT+PWRKEY=<ev>` | 注入 `press` / `release` / `long` / `repeat` | `+PWRKEY: press` |
| `AT+PWRKEY?` | 列出可注入的事件名 | `+PWRKEY: press\|release\|long\|repeat` |
| `AT+PWRKEYSET?` | 当前长按阈值 | `+PWRKEYSET: 2000` |
| `AT+PWRKEYSET=<ms>` | 改阈值（1..32767，越界 `ERROR` 且不改） | `+PWRKEYSET: 300` |

设计要点：

- **一条命令一条记录**：单行 AT 回复有固定预算，32 条一次吐出要么截断要么需要
  本 AT 层没有的流式回复，所以用 `AT+PWRKEYLOG?` 拿条数、再按下标取。
- **注入与真实按键同一条路径**：`AT+PWRKEY` 只是往回调用的那个队列里投一个字节，
  判定仍在 demo 任务里做，所以黑匣子不可能与页面实际看到的结果不一致。
- **注入默认关闭**：`DEMO_BUTTON_PWRKEY_INJECT_EN=n`（默认）时 `AT+PWRKEY=press` 返回 `ERROR`，
  命令存在但拒绝执行；发布构建不会被软件按键打开。
- **阈值可运行时改**：`AT+PWRKEYSET` 直接调 `liot_pwrkey_shutdown_time_set()`，
  改一次不用重编（本仓一次 `all` 约 506 s）。

黑匣子的判据（`DEMO_BUTTON_PWRKEY_RING_CAP` = 32）：

```text
短按一次        AT+PWRKEYLOG? -> +PWRKEYLOG: 2,2
                AT+PWRKEYLOG=0 -> press, none       (按下时还没有动作)
                AT+PWRKEYLOG=1 -> release, short
再按键 20 次    AT+PWRKEYLOG? -> +PWRKEYLOG: 32,42        (满环后仍报总数)
```

旧脚本仍可用兼容别名 `AT+KEYLOG` / `AT+KEY` / `AT+KEYSET`，但新文档、用例和脚本只写
`+PWRKEY*`；别名会在外部脚本迁移完后删除。

## 6. 平台事实（2026-11-23 实测）

以下结论来自对 `components/basePkg/F9D_A/ap_lierda_app.elf` 的反汇编，改本 demo
前值得一看：

- `liot_pwrkey_callback_register()` 是**单槽覆盖式**注册，传 `NULL` 恢复底包原生
  回调——所以"回滚"只需一行，也意味着注册晚了会被底包覆盖（本 demo 先等 200 ms）。
- 底包原生回调在长按（事件值 2）时执行硬关机。我们接管后这条路径**不再触发**，
  关机只能由本 demo 发起。
- 长按阈值在底包里是**有符号 16 位**（`strh` 写、`ldrsh` 读），所以合法范围
  1..32767；>32767 会变成负数 tick，因此代码里用 `#error` 在编译期挡住，
  `AT+PWRKEYSET` 在运行期再挡一次。
- 回调跑在**512 B 栈**的 `pwrKeyTask` 上，回调内不能打日志、不能分配、不能阻塞；
  本 demo 的回调只做一次队列投递。
- 事件顺序固定：PRESS → [LONGPRESS → REPEAT(每 500 ms)] → RELEASE，RELEASE 永远
  最后到达——因此状态机不需要自己计时，REPEAT 直接丢弃（但黑匣子会记下它）。
- `liot_power_down()` 发出请求后**立即返回 0**，返回值不代表关机成败；本 demo 用
  一次性闩锁防止关机过程中重复调用。
- 时间戳来自 `liot_rtos_get_running_time()`。**注意单位**：`liot_os.h` 的注释写的是
  "seconds"，实测每 1000 计数/秒（2026-11-27 上板：两次注入间隔 5 s，计数差 6002），
  即毫秒。字段因此用 32 位保存——16 位会在 65.5 s 处回绕，dump 读起来像噪声。

## 7. 排障

| 现象 | 先查 |
| --- | --- |
| 完全没有 `[pwrkey]` 日志 | `HWDEMO_BUTTON_PWRKEY_EN=y` 是否生效（看编译命令）；`boot_hold` 那行有没有打出来 |
| 有启动日志但按键无反应 | 底包初始化是否晚于注册（把 `DEMO_BUTTON_PWRKEY_BOOT_SETTLE_MS` 调大）；串口是否被 `uniLogFlushOut()` 冲掉 |
| 长按 500 ms 就关机 | 回调没接管成功（走的是底包原生关机），检查 `register failed` 日志 |
| 编译报 `DEMO_BUTTON_PWRKEY_LONGPRESS_MS must stay within 1..32767` | 阈值越界，改小到 32767 以内 |
| 按键开机就关机 | `boot_hold` 采样失败（接管时键已松开），看启动日志里的 `boot_hold=` 值 |
| `AT+PWRKEYLOG?` 一直是 `0,0` | demo 还没启动（队列没建）或事件没进判定循环；先看启动日志 |
| `AT+PWRKEY=press` 返回 `ERROR` | `DEMO_BUTTON_PWRKEY_INJECT_EN=y` 没编进去（改 `-D` 必须 `all` 重编） |

## 8. 不做的事

- **不新开 AT 表**：本工程已有 4 张 AT 表互相整表替换，再加一张会互相覆盖；
  本 demo 的三个命令加在 `demo_atcmd.c` 的总表里，用 `#if defined(HWDEMO_BUTTON_PWRKEY_EN)` 圈住。
- 不提供 deinit：demo 生命周期 = 本次上电；
- 不做双击/组合键：PWRKEY 只有一个电平；
- 不做软件按键的量产路径：`AT+PWRKEY` 只是台架工具，默认关；
- 不改 `iodriver.ini` / `pinmap.h` / `default.ini`：PWRKEY 是模组专用 pin，去抖与
  上拉由底包按 `pwrKeyMode=0` 处理，本 demo 不再叠第二层去抖。
