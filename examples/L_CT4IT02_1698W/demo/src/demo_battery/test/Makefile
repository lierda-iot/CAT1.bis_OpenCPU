SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
BATTERY_CORE_DIR := $(PROJECT_DIR)/app/inc
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_battery_core_test
UI_TARGET := $(OUT_DIR)/demo_battery_ui_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(BATTERY_CORE_DIR) -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_battery_core.c
UI_TEST_SRC := $(HOST_DIR)/test_demo_battery_ui_core.c
CORE_HDR := $(BATTERY_CORE_DIR)/battery_core.h
UI_CORE_HDR := $(SEAM_DIR)/demo_battery_ui_core.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_percent_curve_matches_golden_samples
UI_SMOKE_TEST := test_fill_eases_and_stops_at_target

test: $(TARGET) $(UI_TARGET)
	@$(TARGET)
	@$(UI_TARGET)

smoke-test: $(TARGET) $(UI_TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }
	@out="$$($(UI_TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(UI_SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(UI_SMOKE_TEST)" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

$(UI_TARGET): $(UNITY_SRC) $(UI_TEST_SRC) $(CORE_HDR) $(UI_CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(UI_TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_default_config_contract" \
		"test_config_validation_rejects_bad_values" \
		"test_divider_ratio_conversion" \
		"test_percent_curve_matches_golden_samples" \
		"test_percent_clamps_outside_curve" \
		"test_percent_rejects_bad_config" \
		"test_level_names_buckets" \
		"test_ema_first_sample_and_weighting" \
		"test_ema_weight_bounds_and_int_extremes" \
		"test_window_warnings_boundaries" \
		"test_leak_detection_and_ratio" \
		"test_leak_detection_null_and_zero_vbat" \
		"test_chg_reset_is_idle" \
		"test_chg_usb_insert_and_remove" \
		"test_chg_full_requires_hold" \
		"test_chg_full_hysteresis" \
		"test_chg_dt_and_percent_clamped" \
		"test_chg_parse_and_names" \
		"test_chg_parse_set_real_and_force" \
		"test_chg_parse_set_rejects_bad" \
		"test_clamp_percent_and_target" \
		"test_model_init_snaps_fill" \
		"test_fill_eases_and_stops_at_target" \
		"test_dt_clamped_and_scaled" \
		"test_pulse_only_while_charging" \
		"test_view_bolt_and_clamp" \
		"test_null_guards"
