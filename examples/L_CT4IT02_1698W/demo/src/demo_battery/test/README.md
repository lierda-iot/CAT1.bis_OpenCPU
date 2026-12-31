# demo_battery 宿主单元测试

`app/inc/battery_core.h` 与 `demo_battery_ui_core.h` 的纯逻辑层单测，跑在**开发机上**
（Unity + 宿主 gcc），不需要固件工具链、不需要模组硬件、不需要 ADC 通道。
`make test` 会编译并运行两个二进制：`demo_battery_core_test`（29 例）与
`demo_battery_ui_core_test`（8 例）。

## 跑法

```bash
cd examples/L_CT4IT02_1698W/demo/src/demo_battery/test
make test          # 编译并运行两个二进制（core + UI core）
make smoke-test    # 两个二进制各跑一条关键用例并校验结果串
make list-tests    # 列出用例名
make clean
```

宿主没有 gcc 时指定：

```bash
make test CC=/path/to/gcc
```

接入 L1 汇总（已登记）：`tests/Makefile` 的 `MODULE_MAP` 含

```makefile
MODULE_MAP += battery_adc:demo/src/demo_battery/test
```

之后 `make -C examples/L_CT4IT02_1698W/tests host-test` 会带上本模块。

> **两类宿主环境限制**（与代码无关，所有宿主测试模块同样受影响）：
>
> 1. 受管主机上 `%TEMP%` 可能不可写，此时 gcc 自己收集临时文件就会失败：
>    `Cannot create temporary file in C:\Users\<用户>\AppData\Local\Temp\: Permission denied`，
>    把 `TMP/TEMP/TMPDIR` 指到一个可写目录即可；
> 2. 若终端防护软件拦截在 `examples/` 下创建可执行文件，链接会报
>    `ld.exe: cannot open output file ...: Permission denied`
>    （同目录写 `.o`、写普通数据文件却正常）。此时把产物目录改到未被拦截的位置：
>
>    ```bash
>    make test OUT_DIR=<可写目录>
>    ```
>
>    命令行变量优先级高于 Makefile 里的 `OUT_DIR := $(HOST_DIR)/out`，
>    因此无需改动本目录的 `Makefile`。
>
> 2026-10-21 实测：这两条会叠加出现——只改 `OUT_DIR` 会把 gcc 临时目录留在
> 被拦的 `%TEMP%`（仍然失败），只改 `TMP` 会把链接产物留在 `examples/`（仍然失败）。
> 可写位置要落在仓库根下（如 `gccout/`）。走自动测试线时无需手工处理：
> `run_autotest.py --level host` 检测到任一类报错会自动重试一次，把 `OUT_DIR`
> 与 `TMP/TEMP/TMPDIR` 一并指向 `gccout/host-test-out/`，并在 `l1_host_unity`
> 步骤里记录（重试仍失败才判红）。

## 用例清单（36 个：core 29 + UI core 7）

| 用例 | 覆盖点 |
| --- | --- |
| `test_default_config_contract` | 曲线 15 点与端点、窗口 4200/3000、漏电门限 5%、EMA 40%、分压比 2/1；曲线必须严格降序 |
| `test_config_validation_rejects_bad_values` | NULL 曲线、点数 <2、分母 0、分子 0、权重 -1/101 拒收；权重 0 与 100 是合法边界 |
| `test_divider_ratio_conversion` | `Vadc 1986 → Vbat 3972`、0/负值返回 0、非法配置返回 0、非 1:1 分压 3/2 |
| `test_percent_curve_matches_golden_samples` | 曲线上 7 个黄金点原样返回；4 个手算插值点（3950→80、3972→81、3625→29、3875→72）；自造曲线验证不依赖默认表 |
| `test_percent_clamps_outside_curve` | 高于表头夹 100%、低于表尾夹 0%、含 INT 极值，不越界 |
| `test_percent_rejects_bad_config` | NULL / 空曲线 / 点数 0 或 1 一律返回 0，不越界访问 |
| `test_level_names_buckets` | `>=80 FULL`、`>=60 HIGH`、`>=40 MID`、`>=20 LOW`、其余 `EMPTY`，含边界值 |
| `test_ema_first_sample_and_weighting` | `previous<0` 视为无样本直接取初值；40% 双向收敛；0% 不更新；100% 直接替换 |
| `test_ema_weight_bounds_and_int_extremes` | 越界权重夹紧；`INT_MIN` 视为无样本；`INT_MAX/INT_MIN` 组合不回绕（内部 64 位 + 夹紧） |
| `test_window_warnings_boundaries` | 等于门限不告警（严格 `>`/`<`）；NULL 配置不崩溃 |
| `test_leak_detection_and_ratio` | `3/3972` 不告警、恰好 5% 不告警、5.025% 告警、25% 告警；`ratio` 出参可为 NULL |
| `test_leak_detection_null_and_zero_vbat` | baseline 0 不告警、vbat 0 不告警且绝不除零、双负值不告警 |
| `test_chg_reset_is_idle` | 上电/重置后 `idle`、累计 0；NULL 不崩溃 |
| `test_chg_usb_insert_and_remove` | 未插恒 `idle`；插入且未满 `charging`；拔出立即 `idle` 且清零 |
| `test_chg_full_requires_hold` | 100% 只保持 297 s 仍 `charging`，满 300 s 才 `full` |
| `test_chg_full_hysteresis` | `full` 下 99/98/97% 不动，掉到 96% 才回 `charging`，回 100% 重新计时 |
| `test_chg_dt_and_percent_clamped` | 单次 dt 最多 5 s；百分比 <0/>100 被夹紧 |
| `test_chg_pins_decode_all_states` | ETA40543 两脚四态；两脚同时有效 → `fault`；来源名 `pin/infer/override/none` |
| `test_chg_pin_filter_requires_two_samples` | 首拍直接采用；单拍毛刺忽略；连续两拍才切换；交替抖动不改稳定值 |
| `test_chg_set_pin_state_clears_hold` | 真实脚置状态时清掉 fallback 的满电累计；NULL 不崩溃 |
| `test_chg_parse_and_names` | `idle/none/off/0`、`charging/on/1`、`full/done/2`、`fault/error/3`；小写名与屏幕文案 |
| `test_chg_parse_set_real_and_force` | `real`/`auto` 清强制；`full,100`、`idle,0`、`fault` 等强制写法 |
| `test_chg_parse_set_rejects_bad` | 空串、`real,50`、`full,`、`101`、`-1`、`5x`、超长名一律拒收 |
| `test_clamp_percent_and_target` | 百分比 0..100 夹紧；目标填充 0..1000‰ |
| `test_model_init_snaps_fill` | 首次初始化直接对齐填充，不播动画 |
| `test_fill_eases_and_stops_at_target` | 每帧 25‰ 缓动、不越界、大 dt 也不超过目标 |
| `test_dt_clamped_and_scaled` | dt 缩放步数，单帧上限 1000 ms，0 ms 仍走一步 |
| `test_pulse_only_while_charging` | 只有 `charging` 推进脉冲，20 步回绕，`full`/`idle` 复位 |
| `test_view_bolt_and_clamp` | `idle`/`fault` 无闪电，`charging`/`full` 有；越界视图值被夹紧 |
| `test_null_guards` | model/view 为 NULL 时不崩溃 |

## 数值溯源

- 分压比 2/1（R128 = R129 = 47K/1%）：`examples/L_CT4IT02_1698W/docs/sch/L_CT4IT02_1698W_SCH_Battery_ADC.md` §3.1/§7；
- 曲线、窗口、漏电门限、EMA 权重：`docs/demo_battery.md` §3 的固定配置表；
- 插值期望值由公式手算写入注释，**不是**从实现里反抄的——实现改动导致插值漂移时用例会红。

## 与固件侧的分工

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 纯逻辑（本目录覆盖） | `app/inc/battery_core.h` | 分压比换算、OCV 插值、分档、EMA、窗口/漏电判定、充电状态机 |
| 纯逻辑（本目录覆盖） | `demo_battery_ui_core.h` | 百分比夹紧、填充缓动、脉冲相位、视图快照 |
| 板级服务（硬件相关） | `services/battery/battery_service.c` | GPIO 使能、ADC 读取、USB 热插拔、状态机推进、`liot_trace` 输出 |
| demo 入口适配 | `demo_battery.c` | 保留 `liot_battery_adc_demo_thread()`，转发到共享服务 |
| 视图层（硬件相关） | `demo_battery_ui.c` | 面板/LVGL 初始化、50 ms 刷新、只读服务快照 |

硬件相关行为（真实 mV 读数、关断基线、量纲）只能在模组上核对，见
`docs/demo_battery.md` §7/§8。
