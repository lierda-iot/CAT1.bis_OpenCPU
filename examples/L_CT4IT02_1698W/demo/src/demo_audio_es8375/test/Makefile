SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_audio_tone_core_test
SPEAKER_TARGET := $(OUT_DIR)/demo_audio_speaker_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_audio_tone_core.c
CORE_HDR := $(SEAM_DIR)/demo_audio_tone_core.h
SPEAKER_TEST_SRC := $(HOST_DIR)/test_demo_audio_speaker_core.c
SPEAKER_CORE_HDR := $(SEAM_DIR)/demo_audio_speaker_core.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_volume_boundaries_and_set_get_roundtrip

test: $(TARGET) $(SPEAKER_TARGET)
	@$(TARGET)
	@$(SPEAKER_TARGET)

smoke-test: $(TARGET) $(SPEAKER_TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }
	@out="$$($(SPEAKER_TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_speaker_pcm_len_accepts_exact_size_only.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: speaker core" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

$(SPEAKER_TARGET): $(UNITY_SRC) $(SPEAKER_TEST_SRC) $(SPEAKER_CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(SPEAKER_TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_volume_boundaries_and_set_get_roundtrip" \
		"test_volume_out_of_range_and_updates" \
		"test_volume_null_state_rejected" \
		"test_volume_int_extremes_rejected" \
		"test_volume_full_range_sweep" \
		"test_volume_rejected_set_preserves_previous" \
		"test_volume_max_constant_contract" \
		"test_volume_default_contract" \
		"test_speaker_pcm_contract_constants" \
		"test_speaker_source_has_exact_output_frame_count" \
		"test_speaker_pcm_len_accepts_exact_size_only" \
		"test_speaker_elapsed_ms_is_wrap_safe"
