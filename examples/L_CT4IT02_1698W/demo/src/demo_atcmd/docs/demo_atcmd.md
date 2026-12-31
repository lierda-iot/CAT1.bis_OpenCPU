# demo_atcmd：demo 统一 AT 命令表

## 作用

OpenCPU SDK 每个固件只有一张 AT 表：再次调用 `liot_atcmd_register()` 会
**整表替换**上一次注册的内容。`demo_atcmd` 是这张表的唯一注册点，把各 demo
的 AT 命令集中到一处，避免“后注册的 demo 把先注册的命令顶掉”。

各命令的 handler 仍留在自己的 demo 文件里（tone / mp3 / battery / sleep），
本模块只负责：

1. 按编译开关拼出一张表；
2. 开机注册一次；
3. 打印已编入命令的启动横幅；
4. 提供只读清单命令 `AT+DEMOAT`。

## 编译开关

`config` 默认值：

```makefile
HWDEMO_ATCMD_EN         ?= y   # 总闸
HWDEMO_ATCMD_TONE_EN    ?= y   # +TONEVOL
HWDEMO_ATCMD_MP3_EN     ?= y   # +MP3VOL
HWDEMO_ATCMD_BAT_EN     ?= y   # +BATSRC / +BAT / +CHG
HWDEMO_ATCMD_SLEEP_EN   ?= y   # +SLP* 十条
```

子开关只在该 demo 本身编入时生效；关掉子开关时，对应 handler 对象、表项、
启动横幅一起消失，demo 功能本身不受影响。

## AT+DEMOAT

只读清单命令，用来确认“这台固件到底编进了哪些 demo AT 命令”。

| 命令 | 回复 | 说明 |
| --- | --- | --- |
| `AT+DEMOAT?` | `+DEMOAT: <N>` | 当前表里的命令条数 |
| `AT+DEMOAT=?` | `+DEMOAT: (0-<N-1>)` | 合法索引范围 |
| `AT+DEMOAT=<i>` | `+DEMOAT: <命令名>` | 按源码表顺序打印第 i 条 |
| 越界/非数字/尾随字符 | `ERROR` | 严格解析 |

示例（battery + tone 构建，共 5 条）：

```text
AT+DEMOAT?
+DEMOAT: 5
OK
AT+DEMOAT=?
+DEMOAT: (0-4)
OK
AT+DEMOAT=1
+DEMOAT: +TONEVOL
OK
AT+DEMOAT=9
ERROR
```

注意：

- 索引按源码表顺序，增删命令会平移；脚本只应按**命令名**匹配。
- 只列 OpenCPU demo 表，不含 `ATI`、`AT+CGMR` 等底包命令。
- 只读，不执行、不使能、不修改任何 demo 状态。
- 总闸开、四个子开关全关时，清单是 `1`（只有 `+DEMOAT` 自己）。

## 启动横幅

`HWDEMO_AUDIO_ES8375_EN=y` + `HWDEMO_BATTERY_ADC_EN=y` 的构建会看到：

```text
[demo-atcmd] table=5
[tone-1khz] AT ready: AT+TONEVOL=<0-100>, AT+TONEVOL?
[bat_adc] AT ready: AT+BATSRC, AT+BAT?, AT+CHG?
```

sleep 的 8 行横幅仍由 `demo_sleep.c` 在 `g_sleep_ready` 之后打印，因为
`+SLP*` 只有到那时才真正可用。

## 无回退约束

- 15 条既有命令的参数、回显、错误分支不变；
- 各 demo 的 AT 对象只在 `HWDEMO_ATCMD_EN=y` 且对应子开关为 `y` 时编译；
- `HWDEMO_ATCMD_EN=n` 时 demo 照常运行，只是没有 demo AT 命令；
- `ATI` / `AT+CGMR` 由底包提供，不受影响。
