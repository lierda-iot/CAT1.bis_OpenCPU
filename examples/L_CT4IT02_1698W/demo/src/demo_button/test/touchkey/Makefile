SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/../..)
BUTTON_DIR := $(SEAM_DIR)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_button_touchkey_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)
CFLAGS += -I$(BUTTON_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_button_touchkey_core.c
CORE_HDR := $(SEAM_DIR)/demo_button_touchkey_core.h
BUTTON_HDR := $(BUTTON_DIR)/demo_button_pwrkey_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_record_line.*PASS' && \
		printf '%s' "$$out" | grep -q 'test_clock_carries.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR) $(BUTTON_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_clock_zero_and_short" \
		"test_clock_carries" \
		"test_record_line" \
		"test_ring_and_threshold_lines" \
		"test_short_buffer_fails" \
		"test_screenshot_envelope" \
		"test_null_arguments"
