SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/../../audio_meter)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
CORE_TEST := $(OUT_DIR)/demo_audio_meter_core_test
SCREEN_TEST := $(OUT_DIR)/demo_audio_meter_screen_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

.PHONY: test clean list-tests smoke-test

# The case a reviewer should be able to name: the one that would have shipped
# the reference product's bug (a bob that walks off the screen).
SMOKE_TEST := test_bob_never_drifts_off_its_creation_anchor

test: $(CORE_TEST) $(SCREEN_TEST)
	@$(CORE_TEST)
	@$(SCREEN_TEST)

smoke-test: $(CORE_TEST)
	@out="$$($(CORE_TEST))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }

$(CORE_TEST): $(UNITY_SRC) $(HOST_DIR)/test_demo_audio_meter_core.c \
		$(SEAM_DIR)/demo_audio_meter_core.c $(SEAM_DIR)/demo_audio_meter_core.h
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(HOST_DIR)/test_demo_audio_meter_core.c \
		$(SEAM_DIR)/demo_audio_meter_core.c -o $@

$(SCREEN_TEST): $(UNITY_SRC) $(HOST_DIR)/test_demo_audio_meter_screen_core.c \
		$(SEAM_DIR)/demo_audio_meter_screen_core.c \
		$(SEAM_DIR)/demo_audio_meter_screen_core.h
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(HOST_DIR)/test_demo_audio_meter_screen_core.c \
		$(SEAM_DIR)/demo_audio_meter_screen_core.c -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_attack_is_faster_than_release" \
		"test_first_sample_passes_through_and_never_overshoots" \
		"test_one_decibel_gap_still_moves_the_needle" \
		"test_samples_are_clamped_to_the_scale" \
		"test_statistics_read_raw_not_smoothed" \
		"test_session_reset_keeps_the_smoother" \
		"test_rms_matches_its_definition" \
		"test_dbfs_is_anchored_at_full_scale" \
		"test_pcm_to_display_reading" \
		"test_reading_has_a_fixed_width" \
		"test_format_refuses_a_short_buffer" \
		"test_bob_is_pure_and_bounded" \
		"test_bob_never_drifts_off_its_creation_anchor" \
		"test_popup_layers_move_together" \
		"test_alpha_q8_matches_its_definition" \
		"test_zones_split_at_the_documented_thresholds" \
		"test_config_overrides_the_time_constants" \
		"test_null_guards" \
		"test_header_is_the_documented_line" \
		"test_header_refuses_a_short_buffer" \
		"test_trailer_carries_the_sum" \
		"test_checksum_sums_bytes" \
		"test_checksum_notices_an_inserted_line"
