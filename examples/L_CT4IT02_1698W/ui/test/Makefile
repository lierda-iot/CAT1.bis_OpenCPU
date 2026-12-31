SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
SEAM_DIR := $(abspath $(HOST_DIR)/..)
# ui/ sits directly under the project (it used to be demo/src/ui_core), so the
# project is one level up from the seam, not three.
PROJECT_DIR := $(abspath $(SEAM_DIR)/..)
REPO_ROOT := $(abspath $(PROJECT_DIR)/../..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/ui_nav_test
FLOW_TARGET := $(OUT_DIR)/ui_page_flow_test

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror -Wno-unused-parameter
CFLAGS += -DUNITY_USE_COMMAND_LINE_ARGS
CFLAGS += -I$(REPO_ROOT)/components/thirdparty/unity/unity/src
CFLAGS += -I$(SEAM_DIR)
# ui_scrshot.c includes liot_log.h for its refusal traces; the firmware has this directory on its
# include path and links syslogPrintf, and the host test now does the same (fake/syslog_stub.c).
CFLAGS += -I$(REPO_ROOT)/components/kernel/lierda_api/inc

UNITY_SRC := $(REPO_ROOT)/components/thirdparty/unity/unity/src/unity.c
TEST_SRC := $(HOST_DIR)/test_ui_nav.c
NAV_SRC := $(SEAM_DIR)/ui_nav.c
PAGE_SRC := $(SEAM_DIR)/ui_page.c
SWIPE_SRC := $(SEAM_DIR)/ui_swipe.c
DISC_SRC := $(SEAM_DIR)/ui_disc.c
SHOT_SRC := $(SEAM_DIR)/ui_scrshot.c
PLACE_SRC := $(SEAM_DIR)/ui_place.c
HDRS := $(SEAM_DIR)/ui_nav.h $(SEAM_DIR)/ui_page.h $(SEAM_DIR)/ui_swipe.h \
        $(SEAM_DIR)/ui_disc.h $(SEAM_DIR)/ui_scrshot.h $(SEAM_DIR)/ui_place.h $(SEAM_DIR)/ui_tokens.h
FLOW_SRC := $(HOST_DIR)/test_ui_page_flow.c
FAKE_DIR := $(HOST_DIR)/fake
FAKE_SRC := $(FAKE_DIR)/fake_widgets.c
SYSLOG_SRC := $(FAKE_DIR)/syslog_stub.c
FAKE_HDR := $(FAKE_DIR)/ui_widgets.h

.PHONY: test clean list-tests smoke-test

SMOKE_TEST := test_host_calls_exit_before_enter

test: $(TARGET) $(FLOW_TARGET)
	@$(TARGET)
	@$(FLOW_TARGET)

smoke-test: $(TARGET)
	@out="$$($(TARGET))"; \
	echo "$$out"; \
	printf '%s' "$$out" | grep -q '$(SMOKE_TEST).*PASS' && \
		printf '%s' "$$out" | grep -q 'OK' || \
		{ echo "SMOKE FAIL: $(SMOKE_TEST)" >&2; exit 1; }

$(TARGET): $(UNITY_SRC) $(TEST_SRC) $(NAV_SRC) $(PAGE_SRC) $(SWIPE_SRC) $(DISC_SRC) $(SHOT_SRC) $(PLACE_SRC) $(SYSLOG_SRC) $(HDRS)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(UNITY_SRC) $(TEST_SRC) $(NAV_SRC) $(PAGE_SRC) $(SWIPE_SRC) \
		$(DISC_SRC) $(SHOT_SRC) $(PLACE_SRC) $(SYSLOG_SRC) -o $@

# The page flow suite compiles a page against the fake widget layer, so the fake
# directory goes first on the include path: the page's #include "ui_widgets.h"
# then finds the recorder instead of the lvgl implementation.
$(FLOW_TARGET): $(UNITY_SRC) $(FLOW_SRC) $(FAKE_SRC) $(NAV_SRC) $(PAGE_SRC) $(DISC_SRC) $(PLACE_SRC) $(HDRS) $(FAKE_HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) -I$(FAKE_DIR) $(CFLAGS) $(UNITY_SRC) $(FLOW_SRC) $(FAKE_SRC) $(NAV_SRC) \
		$(PAGE_SRC) $(DISC_SRC) $(PLACE_SRC) -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' \
		"test_init_puts_root_on_screen" \
		"test_empty_table_is_not_a_page" \
		"test_select_advances_and_pushes" \
		"test_swipe_left_is_select" \
		"test_select_wraps_on_a_round_screen" \
		"test_back_returns_to_the_page_we_came_from" \
		"test_back_at_root_does_nothing" \
		"test_stack_cap_switches_in_place" \
		"test_long_back_pops_to_root_then_leaves" \
		"test_label_reports_position" \
		"test_idle_is_wrap_safe" \
		"test_host_calls_exit_before_enter" \
		"test_page_takes_first_refusal" \
		"test_leave_exits_the_visible_page" \
		"test_idle_reads_the_last_input" \
		"test_swipe_left_fires_at_the_threshold" \
		"test_swipe_right_fires_at_the_threshold" \
		"test_short_travel_is_a_tap_not_a_swipe" \
		"test_slow_drag_is_not_a_swipe" \
		"test_vertical_drag_is_not_a_swipe" \
		"test_one_swipe_per_press" \
		"test_release_without_press_is_ignored" \
		"test_disc_span_matches_every_pixel" \
		"test_disc_hides_exactly_the_corners" \
		"test_disc_span_is_symmetric" \
		"test_disc_inset_square_is_fully_visible" \
		"test_disc_rejects_off_panel_coordinates" \
		"test_injected_tap_is_down_then_up" \
		"test_injected_slide_needs_the_move_sample" \
		"test_injected_down_then_up_is_not_a_swipe" \
		"test_injected_slide_beyond_the_window_is_ignored"
