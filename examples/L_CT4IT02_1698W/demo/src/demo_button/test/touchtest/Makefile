SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/../..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_button_touchtest_core_test
VERSION_TARGET := $(OUT_DIR)/demo_button_touchtest_version_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_button_touchtest_core.c
CORE_HDR := $(SEAM_DIR)/demo_button_touchtest_core.h
VERSION_TEST_SRC := $(HOST_DIR)/test_demo_button_touchtest_version_core.c
VERSION_HDR := $(SEAM_DIR)/demo_button_touchtest_version_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET) $(VERSION_TARGET)
	@$(TARGET)
	@$(VERSION_TARGET)

smoke-test: $(TARGET) $(VERSION_TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_geometry_defaults.*PASS' && \
		printf '%s' "$$out" | grep -q 'test_probe_verdicts.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL" >&2; exit 1; }
	@out2="$$($(VERSION_TARGET))"; \
	echo "$$out2"; \
	printf '%s' "$$out2" | grep -q 'test_latest_match.*PASS' && \
		printf '%s' "$$out2" | grep -q 'OK' || \
		{ echo "VERSION SMOKE FAIL" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

$(VERSION_TARGET): $(UNITY_SRC) $(VERSION_TEST_SRC) $(VERSION_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(VERSION_TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_geometry_defaults" \
		"test_geometry_fallbacks_and_clamps" \
		"test_null_geometry_is_safe" \
		"test_target_positions_360" \
		"test_dot_clamp" \
		"test_hit_target_boundaries" \
		"test_distance_from_center" \
		"test_inner_limit" \
		"test_grid_positions_360" \
		"test_grid_positions_240" \
		"test_probe_verdicts" \
		"test_probe_extreme_press_does_not_overflow" \
		"test_latest_match" \
		"test_argu_and_main_and_prj_mismatch" \
		"test_unavailable_states" \
		"test_null_arguments_are_safe" \
		"test_short_buffer_never_truncates" \
		"test_expected_is_not_hardcoded" \
		"test_verdict_names"
