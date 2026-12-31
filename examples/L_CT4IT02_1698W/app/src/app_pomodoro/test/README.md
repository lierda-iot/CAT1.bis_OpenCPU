# pomodoro 宿主测试

`pomodoro_core.c` 是番茄钟的状态机：截止时刻与剩余时间、完成只结算一次、
第 4 次专注后的长休、双向换相、复位、进度点、配置设置/步进、亮度阶梯、
`mm:ss` 格式化，以及掉电记录（16 B，含 CRC16 与亮度字节）的打包与校验。
`pomodoro_ui_model.c` 是计时页的句首大写文案（阶段/状态/一行提示），不依赖 LVGL。
两者都只依赖 `<stdint.h>/<stdbool.h>`（测试自己额外用 `<string.h>`），不碰 LVGL、
不碰 SDK，可在宿主机直接跑：

```powershell
.\build.bat -C examples/L_CT4IT02_1698W/tests host-test MODULE=pomodoro
# 或直接
.\build.bat -C examples/L_CT4IT02_1698W/app/src/app_pomodoro/test test
```

| 目标 | 作用 |
| --- | --- |
| `test` | 跑全部 59 个用例 |
| `smoke-test` | 只跑 `test_poll_finishes_exactly_once`，供门禁快速探活 |
| `list-tests` | 列出用例名，与 `test_pomodoro_core.c` 保持一致 |

用例名必须与 `test/Makefile` 的 `list-tests` 同步：`l0_pomodoro_switch_and_mount`
会同时核对 `list-tests` 与 `RUN_TEST`、模块已登记到 `tests/Makefile` 的
`MODULE_MAP`，以及本 README 存在。

用例分组（每组对应一类真机上看不出来的错）：

| 组 | 用例 | 它挡住的 bug |
| --- | --- | --- |
| 时间模型 | `test_start_sets_deadline_and_keeps_full_minute`、`test_pause_snapshots_and_ignores_late_poll`、`test_remaining_seconds_round_up`、`test_deadline_survives_tick_rollover` | 开始后第一毫秒显示 24:59；暂停期间墙钟偷走区间；32 位 tick 回绕后倒计时变成 49 天 |
| 完成语义 | `test_poll_finishes_exactly_once`、`test_late_poll_records_one_session`、`test_finished_waits_for_start` | 每 100 ms 轮询记成一堆 session；迟到的 poll 顺手跳过一整段 |
| 阶段规则 | `test_fourth_focus_earns_long_break`、`test_long_break_returns_to_focus`、`test_skipped_focus_earns_no_credit`、`test_next_phase_preview_does_not_mutate` | 第 4 次拿到短休；连滑 4 次白拿长休；预览顺手改了状态 |
| 换相与复位 | `test_select_wraps_both_directions`、`test_select_rejected_while_running_or_paused`、`test_select_keeps_completed_count`、`test_reset_keeps_completed_count` | 划错一下丢掉正在跑的 25 分钟；复位把已完成数清零 |
| 显示量 | `test_set_progress_*`、`test_elapsed_permille_endpoints`、`test_format_mmss_boundaries`、`test_format_mmss_rejects_small_buffer` | 新一组没有清零；未完成就切到休息白得点；小缓冲区写出半串数字 |
| 配置与亮度 | `test_set_config_*`、`test_config_step_clamps_each_field`、`test_brightness_*`、`test_cycles_upper_bound_is_ten`、`test_minutes_upper_bound_is_sixty` | 改时长把手上的计时重置；步进越界；亮度档位算错；范围与同类产品不一致 |
| UI 文案 | `test_ui_phase_labels`、`test_ui_run_labels`、`test_ui_hint_ready_running_paused`、`test_ui_hint_finished_names_next_phase`、`test_ui_hint_armed` | 文案大小写回退；到点提示说错下一段；ARMED 提示丢失 |
| UI 安静模式 | `test_ui_info_window_boundary_and_rollover`、`test_ui_show_phase_badge_focus_running`、`test_ui_show_phase_badge_breaks_stay`、`test_ui_show_hint_running`、`test_ui_show_hint_non_running_states`、`test_ui_info_badge_hides_only_focus` | 4 秒窗口边界/回绕；Focus 徽标误留或误隐；休息徽标被隐藏；RUNNING 提示不消失；非 RUNNING 提示被误隐 |
| 掉电记录 | `test_record_roundtrip`、`test_record_bad_crc_is_ignored`、`test_record_foreign_or_old_version_is_ignored`、`test_record_out_of_range_fields_fall_back`、`test_record_running_becomes_paused`、`test_record_remaining_above_total_is_clamped` | 半条记录被当成有效；重启后自己开始倒计时；一条坏字节把配置清零 |

`test_record_bad_crc_is_ignored` 与 `test_record_out_of_range_fields_fall_back`
在测试里自带一份独立的 CRC-16/CCITT-FALSE（`test_crc16`），用来伪造"CRC 正确但内容
离谱"的记录——记录格式因此是对着第二个实现校验的，不是对着自己。
