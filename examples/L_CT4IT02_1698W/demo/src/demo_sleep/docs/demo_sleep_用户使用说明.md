# demo_sleep 用户使用说明

| 项 | 内容 |
| --- | --- |
| 用途 | 把整机电流压到 µA 级，并自己复测 |
| 编译开关 | `HWDEMO_SLEEP_EN=y` |
| 结果 | **SLEEP1 = 55 µA，SLEEP2 = 13 µA** |
| 范围 | 只写已验证功能；未验证项见 §8 |

---

## 1 已验证结果

| 档位 | 进入方式 | RAM | 整机电流 | 唤醒后 |
| --- | --- | --- | --- | --- |
| `low`（SLEEP1） | `AT+SLPTEST=1` | 保持 | **55 µA** | 从睡眠点继续 |
| `deep_low`（SLEEP2） | `AT+SLPTEST=2` | 掉电 | **13 µA** | 等于重启 |

前提（缺一条读数不成立）：`AT+SLPPWR=63` + `AT+CFUN=0` + USB 拔掉 + 在整板电池入口测。

判据（两条同时满足）：

```text
日志：pwr quiesce done steps=6 fail=0
电流：SLEEP1 ≤ 60 µA / SLEEP2 ≤ 13 µA
```

六项外设（音频 / G-sensor / 外部 Flash / LCD / 电池 ADC / 3V3 电轨）**全开也能进 SLEEP2**，实测 12~13 µA。

---

## 2 编译与烧录

```powershell
.\build.bat all PROJECT=L_CT4IT02_1698W MODEM=NT26F8D0 MODEMPKG=F8D_A BUILD_MODE=demo HWDEMO_SLEEP_EN=y APP_RECORD_CARD_EN=n
python tools/flashtools/flash_cli/flash.py gccout/L_CT4IT02_1698W/L_CT4IT02_1698W_NT26F9D0_01.binpkg --verify --post-check
```

`HWDEMO_SLEEP_EN` 打开后**独占外设**，不能与其他外设 demo 同时编译（Makefile 会直接报错）；
当前默认配置 `APP_RECORD_CARD_EN=y` 也占用外设，本 demo 构建要显式带 `APP_RECORD_CARD_EN=n`
（2026-12-21 本机验证：不带会在 Makefile 独占检查处停止）。

---

## 3 四步测量法

上电不自动睡，睡眠全由 AT 驱动。以 SLEEP2 为例：

```text
AT+SLPPWR=63      六项全开，回显 mask=63,...,rail=1
AT+CFUN=0         关射频（55/13 µA 的前提）
AT+SLPTMR=600     10 分钟定时器，够拔 USB 再读数
AT+SLPTEST=2      进 deep_low，然后立刻拔 USB
```

- 拔 USB 后模组入睡、**串口消失是预期现象**，定时器到点自动唤醒并重新枚举端口；
- **拔之前必须确认定时器已 armed**，否则睡下去不醒，只能重新上电。

---

## 4 AT 命令

| 命令 | 作用 | 回显 |
| --- | --- | --- |
| `AT+SLP?` | 读状态 | `+SLP: mode=1,sec=600,wake=0,prev=0` |
| `AT+SLP=<0\|1\|2>` | 设档位：0 normal / 1 low / 2 deep_low | `OK` |
| `AT+SLPTMR?` / `=<0\|1-3600>` | 读/设定时器（0 取消） | `+SLPTMR: 600` |
| `AT+SLPPWR?` / `=<0-63>` | 读/设睡前静默位图（见 §4.1） | `+SLPPWR: mask=63,audio=1,...,rail=1` |
| `AT+SLPTEST=<1\|2>` | 一键进睡（未设定时器时自带 60 s） | `OK` |
| `AT+SLPVOTE?` | 打印睡眠投票表，**不改状态** | 日志若干 + `OK` |
| `AT+SLPQ` | 立即做一次外设关断（不入睡） | `OK` |
| `AT+SLPUART=<0\|1>` | 允许/禁止串口唤醒 | `+SLPUART: 1` |
| `AT+SLPCUTUSB=<0\|1>` | 睡前切 USB，便于测电流 | `+SLPCUTUSB: armed=1,drv=1` |
| `AT+SLPLCD=<0\|1>` | 声明是否装屏（0 跳过 LCD） | `+SLPLCD: present=1` |
| `AT+SLPAON=<0\|1>` | 睡前是否拉低 `L_GPIO_27`（**主 3V3**，历史名 AON）；0=保留，1=拉低（默认构建 cut=1） | `+SLPAON: cut=1` |
| `AT+SLPKEEPAON=<0\|1>` | SLEEP1 时是否保留 **AON_3V3** `L_GPIO_25`（默认 0=旧行为；1=保留，见 §4.2） | `+SLPKEEPAON: keep=0` |

参数严格解析：`AT+SLP=1abc`、`AT+SLP=`、`AT+SLP= 1` 一律报错。

十一条命令由 `demo/src/demo_atcmd/demo_atcmd.c` 统一注册；`HWDEMO_ATCMD_EN=n`
或 `HWDEMO_ATCMD_SLEEP_EN=n` 时命令不出现，睡眠功能本身不变。9 行
`[demo-sleep] AT ready: ...` 横幅仍在 `demo_sleep.c` 置好 `g_sleep_ready`
之后打印。

---

### 4.1 `AT+SLPPWR` 使用说明

`AT+SLPPWR=<mask>` 设置的是**睡前外设静默计划**，`mask` 取 0–63 的十进制整数。每一位
对应一项动作：**1 = 睡前执行该关断动作，0 = 跳过该动作**（不主动关闭，保持原状）。命令
只改 RAM 里的计划，不会立即动硬件；下一次睡眠入口（`AT+SLP=1/2`、`AT+SLPTEST`）或
`AT+SLPQ` 立即静默时生效。本工程默认编译参数（六个 `DEMO_SLEEP_OFF_*=1`）下上电计划
为 63；`AT+SLPPWR?` 回显当前生效的 mask。

| 位 | 十进制 | 回显名 | =1 时睡前执行的动作 |
| --- | --- | --- | --- |
| bit0 | 1 | `audio` | 关闭 ES8375 音频 codec |
| bit1 | 2 | `gsensor` | SC7A20H 加速度计掉电并释放 I2C |
| bit2 | 4 | `extflash` | 释放外部 Flash（退出工作状态） |
| bit3 | 8 | `lcd` | LCD 睡眠、背光关闭 |
| bit4 | 16 | `batadc` | 断开电池分压采样开关 |
| bit5 | 32 | `rail` | 关电轨：固定拉低 AON_3V3 `L_GPIO_25`；`AT+SLPAON=1` 时再拉低主 3V3 `L_GPIO_27`（SLEEP2 下主 3V3 保持高，见下）；`AT+SLPKEEPAON=1` 时 SLEEP1 保留 AON_3V3，见 §4.2 |

回显示例（十进制 mask + 各位明文）：

```text
AT+SLPPWR=63
+SLPPWR: mask=63,audio=1,gsensor=1,extflash=1,lcd=1,batadc=1,rail=1
OK
```

常用取值（这里是位图本身的含义；入睡路径的 active phase 与 rail undo 见下文注意点）：

| 需求 | 设置 | 结果 |
| --- | --- | --- |
| 六项全关（测 55/13 µA 的前提） | `AT+SLPPWR=63` | `rail=1`，六项动作全执行 |
| 不关电轨，其余五项照关 | `AT+SLPPWR=31` | `rail=0`，计划中没有 `rail3v3` 步 |
| 保留主 3V3、AON_3V3 仍关 | `AT+SLPAON=0` + `AT+SLPPWR=63`（或 31） | `rail` 只拉低 `L_GPIO_25`，`L_GPIO_27` 保持高 |
| 只把电池分压加进计划 | `AT+SLPPWR=16` | 仅 `batadc=1`；在 32 基础上叠加为 `48` |
| 外设与电轨都不动 | `AT+SLPPWR=0` | 六项全跳过，日志 `pwr quiesce skipped, mask=0` |

**想“不关闭 3V3”时注意：**

- **主 3V3（`L_GPIO_27` / LDO33_EN）由 `AT+SLPAON` 单独控制**：`1`=随 rail 步一起拉低，
  `0`=保持高。本工程默认 `DEMO_SLEEP_OFF_LDO33 ?= 1`，上电 `AT+SLPAON?` 回显
  `+SLPAON: cut=1`；要保留主 3V3 必须显式发 `AT+SLPAON=0`。这只影响 SLEEP1（low）；
  SLEEP2（deep_low）下代码固定保留主 3V3（拉低会不睡，约 7 mA），与 `SLPAON` 无关。
- **`AT+SLPPWR=31` 不等于 3V3 不断**：mask 非 0 时 active phase 会先打开两路电轨，
  `suspend` 末尾发现本轮打开过电轨而计划里没有 bit5，会补执行 `rail undo`：仍拉低
  AON_3V3；`AT+SLPAON=1` 时还会拉低主 3V3（SLEEP2 下主 3V3 保持高，见上）。
  因此“保留主 3V3”请同时设 `AT+SLPAON=0`。
  同理，入睡路径里只选某一个外设位（如 `16`）也会走 active phase 和 rail undo。
- **要让两路 3V3 都不动**用 `AT+SLPPWR=0`（此时也不关任何外设）；外设仍耗电，不能用于
  55/13 µA 的验收测量，只适合保留电轨的对照测试。若想两路 3V3 都保留但仍静默五个
  外设，用 `AT+SLPKEEPAON=1` + `AT+SLPAON=0`（见 §4.2）。
- 每次改完用 `AT+SLPPWR?` 核对 `mask` 与各位回显；`AT+SLPQ` 可按当前 mask 立即静默一次
  而不入睡，日志 `pwr quiesce done steps=<N> fail=0` 的 N 是本轮实际执行的计划步数
  （rail undo 单独打印 `rail undo (no rail bit)`，不计入 N）。

---

### 4.2 `AT+SLPKEEPAON` 使用说明（保留 AON_3V3）

`AT+SLPKEEPAON=<0|1>` 控制 rail3v3 步是否保留 **AON_3V3**（`L_GPIO_25` /
`LDOAON33_EN`）：

- `0`（默认，上电值）：旧行为，rail 步固定拉低 `L_GPIO_25` 并调用 `Liot_AonPowerCtl(false)`；
- `1`：仅 **SLEEP1（low）** 生效：`rail3v3` 步跳过拉低 `L_GPIO_25` 和
  `Liot_AonPowerCtl(false)`；主 3V3（`L_GPIO_27`）仍完全由 `AT+SLPAON` 控制
  （`1`=关，`0`=保留）。

命令只记录 RAM 标志，不直接操作硬件；下一次 rail 步生效。读/设/范围回显：
`AT+SLPKEEPAON?` → `+SLPKEEPAON: keep=0`；`AT+SLPKEEPAON=1` →
`+SLPKEEPAON: keep=1`；`AT+SLPKEEPAON=?` → `+SLPKEEPAON: (0,1)`。非法参数
（如 2、abc、`=`、多参数）返回 `ERROR` 且不改原值。

**目标组合：AON_3V3 保持 + 主 3V3 关断 + 其余五项照关（SLEEP1）**

```text
AT+SLPKEEPAON=1
AT+SLPPWR=63
AT+SLPAON=1
AT+SLPTMR=600
AT+SLPTEST=1
```

预期日志（按源码路径，**新组合尚未上板实测**）：

```text
[demo-sleep] pwr quiesce done steps=6 fail=0
[demo-sleep] rail en after: ldo33=0 aon33=1
```

- `ldo33=0`：主 3V3 `L_GPIO_27` 被拉低；`aon33=1`：AON_3V3 `L_GPIO_25` 保持高。
- 设 `AT+SLPPWR=31`（无 bit5）时，active phase 后的 `rail undo` 也会按 `keep=1` 跳过
  AON，同样得到 `ldo33=0 aon33=1`（`pwr quiesce done steps=5 fail=0`）。
- 若同时 `AT+SLPAON=0`，主 3V3 也保持，即两路 3V3 都保留、其余五项照关。
- `AT+SLPPWR=0` 时没有 active phase / rail 步，本命令不改变任何电轨，日志
  `pwr quiesce skipped, mask=0`。
- **只对 SLEEP1（low）有效**。SLEEP2（deep_low）下忽略 `keep=1`，仍按旧行为关
  AON_3V3、保持主 3V3 并调用 `Liot_AonPowerCtl(false)`，日志含
  `SLPKEEPAON ignored for deep_low`；deep_low 的 13 µA 前提不变。
- `keep` 是 RAM 状态：SLEEP1 唤醒后仍保持（`AT+SLPKEEPAON?` 仍回 `keep=1`）；重启或
  SLEEP2 唤醒（掉 RAM）后回默认 `0`，需要重新发送。
- 新组合（AON_3V3 常开）的电流**未实测**，不能套用 §6 的 55/13 µA 结论；要测需按 §6
  的电池入口、`AT+CFUN=0`、拔 USB 条件另测。

---

## 5 看日志判断是否真睡

```text
[demo-sleep] active phase devices checked fail=0, dwell=3000 ms
[demo-sleep] pwr quiesce done steps=6 fail=0
[demo-sleep] rail en after: ldo33=0 aon33=0
[demo-sleep] entering sleep in 100 ms
```

1. `steps=6 fail=0` → 六项外设全部关断成功；
2. `ldo33=0 aon33=0` → SLEEP1（low）下两路电轨都已断（ldo33 = 主 3V3，aon33 = AON_3V3）。
   SLEEP2（deep_low）下主 3V3 固定保持高，正常会看到 `rail en after: ldo33=1 aon33=0`
   （可能伴随 `ldo33 gpio kept for deep_low`）；使用 `AT+SLPKEEPAON=1` 的 SLEEP1 则应为
   `ldo33=0 aon33=1`（见 §4.2）；
3. 之后串口消失 → 已入睡，用电流表确认。

---

## 6 电流读数判读

下表是 2026-11-18 在 V01 上实测的**结论值**（电池入口测，`AT+CFUN=0`，拔 USB）：

| 读数 | 含义 |
| --- | --- |
| **12~13 µA** | 真进了 deep_low |
| **55~60 µA** | SLEEP1（RAM 保持） |
| **~230 µA** | 想深睡被降级：漏调 `Liot_AonPowerCtl(false)`（回退 SLEEP1） |
| **~207 µA** | 旧读数：拉低 `L_GPIO_25` 可省的电轨漏电；按 2026-12-22 更正 `L_GPIO_25` = AON_3V3，原“主 3V3 常开”归因作废，待复测 |
| **~7 mA** | **根本没睡**，先查 `AT+SLPVOTE?` |

只有这张表里的数是实测过的；中间的调试过程读数（关某项前后各是多少）不进文档，
需要时自己用 `AT+SLPPWR=<mask>` 改计划复测（注意 §4.1：入睡路径任意非 0 mask 都会在
末尾补 rail undo）。**2026-12-22 引脚更正后**：与单路 `L_GPIO_25/27` 归因有关的旧
读数不再可靠，两路电轨的电流需要按新映射重新测量。

**两根电轨的正确叫法（2026-12-22 用户更正，取代 2026-11-24 的相反记录）**：
`L_GPIO_25` = `LDOAON33_EN` = **AON_3V3**，`L_GPIO_27` = `LDO33_EN` = **主 3V3**。
`AT+SLPAON` 是历史名，仍保留兼容，但它实际控制主 3V3（`L_GPIO_27`）；rail3v3 步固定
拉低 `L_GPIO_25`（AON_3V3），`AT+SLPAON=1` 才额外拉低 `L_GPIO_27`（主 3V3；
SLEEP2 下主 3V3 固定保持高）。`AT+SLPKEEPAON=1` 保留的是 `L_GPIO_25`（AON_3V3）。

---

## 7 常见问题

**设了 `AT+SLP=2` 还是 55 µA？** 依次查：`AT+CFUN` 是否已 0 → 定时器族是否 ID2~ID5 → mask 是否为 0（全跳过，AON 电源没关）→ 是否有任务持有 wakelock。`AT+SLPVOTE?` 会指出卡在哪一步。

**端口没了就是睡了吗？** 不一定。USB 被切也会丢端口：7 mA 说明没睡，55 µA 才是 SLEEP1。

**唤醒后电流降不下来？** 看 `wake recovery incomplete timer=.. rail=.. mode=..` 或 `rail restore after wake failed rc=..`，说明电轨没恢复。

---

## 8 不在本说明范围

- **联网待机电流未测**：55/13 µA 都是 `AT+CFUN=0`（不可寻呼）下的数；
- **eDRX / PSM 不可用**：当前底包未编译 `AT+CPSMS` / `AT+CEDRXS`，OpenCPU 的 PSM API 是空壳；
- 外部 Flash 初始化偶发复位已修（每 boot 只初始化一次，唤醒后先回 NORMAL 再恢复 USB）；SLEEP2 掉 RAM 需自行落 NVM；触摸面板未处理。

功耗设计的完整理论与实测表属内部过程文档（未随本分支发布）。
