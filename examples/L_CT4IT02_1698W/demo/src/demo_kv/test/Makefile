SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
PROJECT_DIR := $(abspath $(SEAM_DIR)/../../..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/demo_kv_core_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)
CFLAGS += -I$(PROJECT_DIR)/app/inc

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_demo_kv_core.c
CORE_HDR := $(PROJECT_DIR)/app/inc/kv_core.h

.PHONY: test clean list-tests smoke-test

test: $(TARGET)
	@$(TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q 'test_update_in_place_and_noop_write_guard.*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(CORE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_crc8_vector_and_sensitivity" \
		"test_key_validation_rules" \
		"test_layout_and_capacity_math" \
		"test_mount_blank_arena_formats" \
		"test_set_get_blob_roundtrip" \
		"test_typed_u32_i32_and_str" \
		"test_update_in_place_and_noop_write_guard" \
		"test_delete_and_slot_reuse" \
		"test_capacity_exhausted_and_full_table" \
		"test_corrupt_slot_is_reclaimed" \
		"test_compaction_reclaims_dead_slots" \
		"test_remount_persists_data" \
		"test_enumeration_lists_all_keys" \
		"test_invalid_params_rejected"
