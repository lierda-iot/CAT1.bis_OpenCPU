SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_sleep_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_sleep_core.c
CORE_SRC := $(SEAM_DIR)/demo_sleep_core.c
CORE_HDR := $(SEAM_DIR)/demo_sleep_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

# Fast smoke run: only the decisive cases (boot wake-up plan + status string)
# must report PASS, and the suite must end with OK.
smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_boot_plan_any_wake_stays_awake.*PASS' && \
		printf '%s' "$$out" | grep -q 'test_format_status_and_ranges.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL" >&2; exit 1; }

# core.c is compiled here too: the day the seam starts including any liot_*.h
# header, this build fails instead of the mistake reaching the firmware.
$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_mode_names_and_validity" \
		"test_mode_parse_boundaries" \
		"test_mode_is_deep" \
		"test_timer_sec_bounds" \
		"test_wake_source_names_and_validity" \
		"test_state_init_defaults" \
		"test_state_set_mode_tracks_prev_and_noop" \
		"test_state_arm_rejects_and_noops" \
		"test_state_note_wake" \
		"test_boot_plan_cold_boot_stays_awake" \
		"test_boot_plan_cold_boot_autostart" \
		"test_boot_plan_any_wake_stays_awake" \
		"test_boot_plan_rejects_bad_input" \
		"test_format_status_and_ranges" \
		"test_pwr_step_names_and_masks" \
		"test_pwr_mask_validity" \
		"test_pwr_rail_decision" \
		"test_pwr_plan_order" \
		"test_pwr_plan_subsets" \
		"test_pwr_plan_rejects" \
		"test_format_pwr"
