SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/board_display_core_test
TARGET_V02 := $(OUT_DIR)/board_display_core_test_v02

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_board_display_core.c
CORE_HDR := $(SEAM_DIR)/board_display_core.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_madctl_table_values

test: $(TARGET)
	@$(TARGET)

test-v02: $(TARGET_V02)
	@$(TARGET_V02)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

$(TARGET_V02): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) -DLIOT_BOARD_EC718_L_CT4IT02_HW_V02=1 $(UNITY_SRC) $(TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_rotation_values_validate" \
		"test_hw_v02_backlight_enable_pin" \
		"test_backlight_hw_level_mapping" \
		"test_madctl_table_values" \
		"test_touch_map_identity" \
		"test_touch_map_180_corners" \
		"test_touch_map_90_corners" \
		"test_touch_map_270_corners" \
		"test_touch_map_rejects_bad_args"
