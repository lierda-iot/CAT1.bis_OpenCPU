SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/../..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_button_pwrkey_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_button_pwrkey_core.c
CORE_HDR := $(SEAM_DIR)/demo_button_pwrkey_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_long_press.*PASS' && \
		printf '%s' "$$out" | grep -q 'test_boot_hold_ignores_all.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_short_press" \
		"test_long_press" \
		"test_release_after_long_silent" \
		"test_repeat_ignored" \
		"test_boot_hold_ignores_all" \
		"test_boot_hold_release_arms" \
		"test_stray_and_unknown" \
		"test_null_and_reset" \
		"test_ring_keeps_newest" \
		"test_ring_wraps_and_clears" \
		"test_ring_null_safe" \
		"test_event_names_round_trip"
