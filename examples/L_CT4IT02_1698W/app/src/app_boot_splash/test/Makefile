SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/boot_splash_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_boot_splash_core.c
CORE_HDR := $(SEAM_DIR)/boot_splash_core.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_panel_and_frame_constants

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_panel_and_frame_constants" \
		"test_center_exact_320x240" \
		"test_center_full_frame_is_origin" \
		"test_center_rejects_zero_and_oversize" \
		"test_center_odd_difference_floors" \
		"test_rect_fits_edges" \
		"test_rect_bytes_and_endpoints" \
		"test_rect_bytes_rejects_overflow" \
		"test_band_count" \
		"test_band_rows_cover_every_row_once" \
		"test_band_rows_last_partial_and_bounds" \
		"test_gif_period_clamps" \
		"test_gif_pacing_sleep" \
		"test_gif_needs_clear" \
		"test_source_fits_and_fade" \
		"test_boot_stop_rules"
