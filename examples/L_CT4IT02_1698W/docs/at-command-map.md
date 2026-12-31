# AT 命令地图（bench / 调测）

> 目的：一条能力只留一个命令名、一个注册点、一个主人。新增命令前先在这页找位置，
> 找不到再加；不要在两个表里各写一份。
>
> 事实截止：2026-12-18。命令表以 `app/src/app_atcmd.c` 与 `demo/src/demo_atcmd/demo_atcmd.c`
> 为准，本文只解释语义与边界。

## 1. 按构建模式

| 命令 | app 模式 | demo 模式 | 说明 |
| --- | --- | --- | --- |
| `AT+SCRSHOT[=<1..4>]` | ✅ | ✅ | **唯一的抓帧命令**；app 抓产品页，demo 由当前页 handler 或 LVGL fallback 抓 |
| `AT+TOUCH=<x>,<y>[,<ms>]` | ✅（`LVGL_SCRSHOT_EN`） | ✅（`LVGL_SCRSHOT_EN`） | 走 `lvgl.c` 的 indev 队列，产品页按钮用 |
| `AT+SWIPE=<x1>,<y1>,<x2>,<y2>[,<ms>]` | ✅（`LVGL_SCRSHOT_EN`） | ❌ | 走 `lvgl.c` 的 indev 队列；demo 目前只注册了 `AT+TOUCH` |
| `AT+UI=<down\|move\|up\|tap\|slide>` | ❌ | ✅（`HWDEMO_ATCMD_UI_EN`） | 走 `ui/ui_touch.c` 的环形队列，demo 触摸页用 |
| `AT+PWRKEYLOG` / `AT+PWRKEY` / `AT+PWRKEYSET` | ❌ | ✅（`HWDEMO_BUTTON_PWRKEY_EN`） | 按键黑匣子回看、注入、阈值 |
| `AT+BATSRC` / `AT+BAT` / `AT+CHG` | ❌ | ✅（`HWDEMO_BATTERY_ADC_EN`） | 电池采样源、状态、充电 |
| `AT+MP3VOL` | ❌ | ✅（MP3 打开） | 0–100 |
| `AT+TONEVOL` | ❌ | ✅（ES8375 打开） | 0–100 |
| `AT+SLP*` | ❌ | ✅（`HWDEMO_SLEEP_EN`） | 休眠进入、投票、引脚、LCD、测试 |
| `AT+DEMOAT` | ❌ | ✅ | 列出本固件实际注册的命令（自省） |

## 2. `AT+SCRSHOT` 的统一信封与载荷

app 与 demo 现在输出同一层信封，工具只需认一组首尾行：

| 行 | 内容 | 说明 |
| --- | --- | --- |
| 信封首行 | `SCRSHOT_V1 <w> <h> RLE6 <scale>` | app 和 demo 都先发这一行 |
| 载荷 | `SHOT v1 <scale> <rows> <cols>` + `SHOT <row> <chunk> <sum4> <runs...>` | `ui_scrshot.c` 的同一个编码器 |
| 载荷结束 | `SHOT END <rows>` | 行数闭合 |
| 信封结束 | `SCRSHOT_V1 END <sum32>` | 对载荷行求和，丢行可检测 |

- `screen_shot.py` 和 `device_capture.py` 都用同一个结束标记 `SCRSHOT_V1 END`，
  不再按 app/demo 分支；`shot.py` 仍可单独解 `SHOT v1` 日志块。
- 响应前缀统一为 `+SCRSHOT:`（`capturing` / `busy` / `(1-4)`）。
- demo 的 handler 选择顺序：`AUDIO_METER` → `TOUCHKEY` → `ATCMD_UI` → `LVGL_SHOT` fallback。
  一个固件只有一个主人，不存在两条抓帧路径同时抢面板。

## 3. 已删除的别名（不要再写）

| 旧名 | 现在 | 原因 |
| --- | --- | --- |
| `AT+SHOT` | `AT+SCRSHOT` | 两个名字同一能力；app/demo 各写一份 |
| `AT+UI=shot` | `AT+SCRSHOT` | `+UI` 只负责注入，抓帧归 `+SCRSHOT` |

旧名没有保留兼容别名：它们都是台架命令，不是产品 AT 接口；留着会让“一条能力一个名字”再次失效。
`l0_atcmd_app_scrshot` 会同时检查 `+SCRSHOT` 注册与 `+SHOT` 已消失。

### 3.1 仍保留的 PWRKEY 兼容别名

| 新名（文档/脚本请用） | 兼容别名 | 说明 |
| --- | --- | --- |
| `AT+PWRKEYLOG` | `AT+KEYLOG` | 事件黑匣子回看；别名保留旧脚本与历史日志 |
| `AT+PWRKEY` | `AT+KEY` | 注入合成按键；默认关闭 |
| `AT+PWRKEYSET` | `AT+KEYSET` | 运行时改长按阈值 |

别名仍注册，但新代码、文档和用例只用 `+PWRKEY*`；等外部脚本迁移完再删除。

## 4. 新增一条 AT 命令的检查单

1. 先判断归属：产品/台架、app/demo、是否需要独占外设；
2. 只在一个表里加一行（app 表或 demo 表），不要两处；
3. handler 文件与表分离（`*_at.c` 注册、`*_atcmd.c` 表）；
4. 用编译开关守住，默认 `n`；
5. 在 `tests/Makefile` 的 `MODULE_MAP` 登记宿主测试（纯逻辑 seam）；
6. 加一条 L0：默认关、表里只有一行、开关关掉时不存在；
7. 更新本页与相关 README，跑 `python .agents/tools/gates/check_all.py`。

## 5. 相关证据

- `app/src/app_atcmd.c`、`demo/src/demo_atcmd/demo_atcmd.c`：唯一注册点；
- `ui/ui_control_at.c`：`+UI` 与 ui_core 的 `+SCRSHOT` handler；
- `sim/tools/device_capture.py`、`tools/flashtools/flash_cli/screen_shot.py`：统一触发与两种载荷；
- `tests/autotest/l0/atcmd.py`：`l0_atcmd_app_scrshot`、`l0_atcmd_app_touch`、`l0_uiat_switch_and_table`。
