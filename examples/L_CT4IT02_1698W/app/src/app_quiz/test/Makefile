SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/quiz_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_quiz_core.c
CORE_SRC := $(SEAM_DIR)/quiz_core.c
CORE_HDR := $(SEAM_DIR)/quiz_core.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_second_confirm_does_not_double_count

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) $(CORE_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_init_starts_on_first_card_with_no_history" \
		"test_every_card_is_well_formed" \
		"test_select_next_cycles_through_three_options" \
		"test_select_rejects_out_of_range_and_same_option" \
		"test_selection_is_frozen_after_reveal" \
		"test_right_answer_updates_totals_and_streak" \
		"test_wrong_answer_resets_streak_but_keeps_best" \
		"test_second_confirm_does_not_double_count" \
		"test_next_is_refused_while_asking" \
		"test_next_advances_and_wraps_to_first_card" \
		"test_accuracy_is_permille_not_percent" \
		"test_progress_text_writes_index_and_total" \
		"test_serialize_round_trips_all_fields" \
		"test_deserialize_rejects_corrupt_records" \
		"test_deserialize_rejects_impossible_fields" \
		"test_null_calls_are_safe"
