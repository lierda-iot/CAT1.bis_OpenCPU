SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_fota_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_fota_core.c
CORE_HDR := $(SEAM_DIR)/demo_fota_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_scheme_supported_matrix.*PASS' && \
		printf '%s' "$$out" | grep -q 'test_delta_name_conflict.*PASS' && \
		printf '%s' "$$out" | grep -q 'test_space_verdict_real_board.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_scheme_supported_matrix" \
		"test_file_url_split" \
		"test_pick_url_single_line" \
		"test_pick_url_no_trailing_newline" \
		"test_pick_url_trims_whitespace" \
		"test_pick_url_skips_comments_and_blank_lines" \
		"test_pick_url_empty_and_null" \
		"test_pick_url_rejects_bad_scheme" \
		"test_pick_url_rejects_too_long" \
		"test_delta_name_conflict" \
		"test_space_verdict_boundaries" \
		"test_space_verdict_real_board"
