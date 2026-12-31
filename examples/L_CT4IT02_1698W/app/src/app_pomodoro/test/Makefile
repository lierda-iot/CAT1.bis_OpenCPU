SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/pomodoro_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_pomodoro_core.c
CORE_SRC := $(SEAM_DIR)/pomodoro_core.c
CORE_HDR := $(SEAM_DIR)/pomodoro_core.h
UI_MODEL_SRC := $(SEAM_DIR)/pomodoro_ui_model.c
UI_MODEL_HDR := $(SEAM_DIR)/pomodoro_ui_model.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_poll_finishes_exactly_once

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(CORE_HDR) \
	$(UI_MODEL_SRC) $(UI_MODEL_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(UI_MODEL_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_init_defaults_are_focus_25" \
		"test_invalid_config_fields_fall_back_independently" \
		"test_start_sets_deadline_and_keeps_full_minute" \
		"test_pause_snapshots_and_ignores_late_poll" \
		"test_toggle_starts_pauses_and_resumes" \
		"test_poll_finishes_exactly_once" \
		"test_poll_ignored_when_not_running" \
		"test_finished_waits_for_start" \
		"test_start_after_finish_installs_next_phase" \
		"test_short_break_follows_first_focus" \
		"test_fourth_focus_earns_long_break" \
		"test_long_break_returns_to_focus" \
		"test_select_wraps_both_directions" \
		"test_select_rejected_while_running_or_paused" \
		"test_select_keeps_completed_count" \
		"test_reset_keeps_completed_count" \
		"test_skipped_focus_earns_no_credit" \
		"test_late_poll_records_one_session" \
		"test_deadline_survives_tick_rollover" \
		"test_remaining_seconds_round_up" \
		"test_elapsed_permille_endpoints" \
		"test_phase_total_ms_follows_config" \
		"test_next_phase_preview_does_not_mutate" \
		"test_format_mmss_boundaries" \
		"test_format_mmss_rejects_small_buffer" \
		"test_labels_are_never_null" \
		"test_null_state_calls_are_safe" \
		"test_record_roundtrip" \
		"test_record_bad_crc_is_ignored" \
		"test_record_foreign_or_old_version_is_ignored" \
		"test_record_out_of_range_fields_fall_back" \
		"test_record_running_becomes_paused" \
		"test_record_remaining_above_total_is_clamped" \
		"test_set_config_ready_relays_phase" \
		"test_set_config_running_keeps_interval" \
		"test_set_config_invalid_fields_fall_back" \
		"test_set_config_cycles_affects_next_break" \
		"test_config_step_clamps_each_field" \
		"test_brightness_level_to_percent" \
		"test_brightness_dim_percent_floor" \
		"test_record_roundtrip_keeps_brightness" \
		"test_record_unset_brightness_uses_default" \
		"test_record_brightness_out_of_range_falls_back" \
		"test_cycles_upper_bound_is_ten" \
		"test_minutes_upper_bound_is_sixty" \
		"test_set_progress_starts_empty" \
		"test_set_progress_full_set_then_resets" \
		"test_set_progress_break_with_nothing_done" \
		"test_ui_phase_labels" \
		"test_ui_run_labels" \
    "test_ui_hint_ready_running_paused" \
    "test_ui_hint_finished_names_next_phase" \
    "test_ui_hint_armed" \
    "test_ui_info_window_boundary_and_rollover" \
    "test_ui_show_phase_badge_focus_running" \
    "test_ui_show_phase_badge_breaks_stay" \
    "test_ui_show_hint_running" \
    "test_ui_show_hint_non_running_states" \
    "test_ui_info_badge_hides_only_focus"
