SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/record_card_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_record_card_core.c
CORE_SRC := $(SEAM_DIR)/record_card_core.c
CORE_HDR := $(SEAM_DIR)/record_card_core.h
UI_MODEL_SRC := $(SEAM_DIR)/record_card_ui_model.c
UI_MODEL_HDR := $(SEAM_DIR)/record_card_ui_model.h

.PHONY: test smoke-test clean list-tests

test: $(TARGET)
	@$(TARGET)

smoke-test: test

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(CORE_HDR) \
           $(UI_MODEL_SRC) $(UI_MODEL_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(UI_MODEL_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_initial_state_is_init_and_empty" \
		"test_init_success_and_failure" \
		"test_record_then_auto_play_cycle" \
		"test_empty_finalize_returns_to_idle" \
		"test_replay_requires_data" \
		"test_delete_clears_data_and_busy_events_are_ignored" \
		"test_pcm_target_bytes_clamps" \
		"test_opus_free_space_seconds" \
		"test_format_ms_boundaries" \
		"test_playback_elapsed_clamps" \
		"test_header_roundtrip_and_rejects_corruption" \
		"test_footer_roundtrip_and_rejects_corruption" \
		"test_crc32_matches_standard_vector" \
		"test_null_safety" \
		"test_ui_view_maps_states" \
		"test_delete_guard_two_step_and_timeout"
