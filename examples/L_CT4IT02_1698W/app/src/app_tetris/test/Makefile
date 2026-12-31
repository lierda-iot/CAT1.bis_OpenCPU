SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/tetris_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_tetris_core.c
CORE_SRC := $(SEAM_DIR)/tetris_core.c
CORE_HDR := $(SEAM_DIR)/tetris_core.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_single_line_clears_and_scores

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
		"test_init_is_ready_and_empty" \
		"test_start_spawns_piece_in_play" \
		"test_restart_returns_to_ready_with_same_seed" \
		"test_start_is_refused_outside_ready" \
		"test_every_piece_keeps_four_cells_at_every_rotation" \
		"test_move_stops_at_the_walls" \
		"test_rotation_kicks_off_a_blocked_column" \
		"test_rotation_refuses_when_all_kicks_collide" \
		"test_step_down_walks_then_locks" \
		"test_soft_drop_moves_up_to_four_rows" \
		"test_soft_drop_locks_when_the_piece_cannot_move" \
		"test_soft_drop_is_refused_outside_playing" \
		"test_single_line_clears_and_scores" \
		"test_two_lines_score_300" \
		"test_level_up_speeds_gravity" \
		"test_level_boundary_uses_old_level" \
		"test_tick_fires_on_gravity_boundary" \
		"test_game_over_ignores_input_and_time" \
		"test_locked_cell_above_board_ends_the_game" \
		"test_spawn_retries_at_zero_when_above_is_blocked" \
		"test_best_record_round_trips" \
		"test_best_record_rejects_corrupt_data" \
		"test_same_seed_produces_same_pieces" \
		"test_cell_reports_out_of_range_as_empty" \
		"test_seeded_fuzz_keeps_pieces_legal" \
		"test_null_calls_are_safe"
