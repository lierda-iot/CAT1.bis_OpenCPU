SHELL := /bin/bash

HOST_DIR := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
COMMON_DIR := $(abspath $(HOST_DIR)/..)
OUT_DIR := $(HOST_DIR)/out
TARGET := $(OUT_DIR)/test_menu_mode
OWNER_TARGET := $(OUT_DIR)/test_app_owner

CC ?= gcc
CFLAGS ?= -std=c99 -Wall -Wextra -Werror
CFLAGS += -DAPP_MENU_HOME_MAP=0 -DAPP_MENU_MAP_COMPILED=1 \
          -DAPP_MENU_DRAWER_COMPILED=1 -DAPP_MENU_HOME_DUAL_EFFECTIVE=1 \
          -DAPP_MENU_HOME_PERSIST_EFFECTIVE=1 \
          -I$(HOST_DIR)/stubs -I$(COMMON_DIR)
SRC := $(HOST_DIR)/test_menu_mode.c $(COMMON_DIR)/app_menu_mode.c
HDR := $(COMMON_DIR)/app_menu_mode.h $(HOST_DIR)/stubs/liot_nv.h \
       $(HOST_DIR)/stubs/liot_log.h $(HOST_DIR)/stubs/liot_os.h
SCENARIOS := save_load corrupt_crc invalid_version invalid_magic invalid_mode \
             missing_or_short short_record write_failure read_failure

.PHONY: test smoke-test clean list-tests

test: $(TARGET) $(OWNER_TARGET)
	@for s in $(SCENARIOS); do \
		"$(TARGET)" "$$s" || exit 1; \
	done
	@"$(OWNER_TARGET)"

smoke-test: test

$(TARGET): $(SRC) $(HDR)
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $(SRC) -o $@

$(OWNER_TARGET): $(HOST_DIR)/test_app_owner.c $(COMMON_DIR)/app_owner.c \
                 $(COMMON_DIR)/app_owner.h $(HOST_DIR)/stubs/liot_log.h \
                 $(HOST_DIR)/stubs/liot_os.h
	@mkdir -p $(OUT_DIR)
	$(CC) $(CFLAGS) $< $(COMMON_DIR)/app_owner.c -o $@

clean:
	@rm -rf $(OUT_DIR)

list-tests:
	@printf '%s\n' $(SCENARIOS)
