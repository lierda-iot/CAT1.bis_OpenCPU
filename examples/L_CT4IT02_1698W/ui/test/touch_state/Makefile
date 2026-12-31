SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/../..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/ui_touch_state_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_ui_touch_state.c
STATE_HDR := $(SEAM_DIR)/ui_touch_state.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_hold_quiet_one_press.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(STATE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_idle_no_phantom_press" \
		"test_hold_quiet_one_press" \
		"test_same_tick_tap" \
		"test_up_starts_release_hold" \
		"test_drag_updates_coordinates" \
		"test_stuck_timeout" \
		"test_stuck_boundary" \
		"test_stuck_disabled" \
		"test_isolated_up_ignored" \
		"test_repeated_up_does_not_extend_hold" \
		"test_two_separate_taps" \
		"test_new_down_during_release" \
		"test_tick_wrap" \
		"test_hold_one_tick" \
		"test_null_safe"
