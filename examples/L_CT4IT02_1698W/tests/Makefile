SHELL := /bin/bash

TEST_ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
MODULE ?= all
MODULE_MAP := watchface:ui/watch_earth_2015/test
MODULE_MAP += baji_photo:app/src/app_baji/test
MODULE_MAP += attitude:app/src/app_attitude/test
MODULE_MAP += lvgl:driver/src/lvgl/test
MODULE_MAP += mp3:app/src/app_mp3/test
MODULE_MAP += salary:app/src/app_salary/test
MODULE_MAP += location:app/src/app_location/test
MODULE_MAP += gnss:demo/src/demo_gnss/test
MODULE_MAP += sc7a20h:demo/src/demo_sc7a20h/test
MODULE_MAP += photo_lfs:demo/src/demo_extflash/test/photo_lfs
MODULE_MAP += extflash:demo/src/demo_extflash/test
MODULE_MAP += xiaozhi:app/src/app_xiaozhi/test
MODULE_MAP += audio_tone:demo/src/demo_audio_es8375/test
MODULE_MAP += battery_adc:demo/src/demo_battery/test
MODULE_MAP += atcmd:demo/src/demo_atcmd/test
MODULE_MAP += splash:app/src/app_boot_splash/test
MODULE_MAP += sleep:demo/src/demo_sleep/test
MODULE_MAP += fota:demo/src/demo_fota/test
MODULE_MAP += pwrkey:demo/src/demo_button/test/pwrkey
MODULE_MAP += pomodoro:app/src/app_pomodoro/test
MODULE_MAP += menu_mode:app/src/common/test
MODULE_MAP += record_card:app/src/app_record_card/test
MODULE_MAP += quiz:app/src/app_quiz/test
MODULE_MAP += tetris:app/src/app_tetris/test
MODULE_MAP += audio_meter:demo/src/demo_audio_es8375/test/meter
MODULE_MAP += ui_core:ui/test
MODULE_MAP += uitouch:ui/test/touch_state
MODULE_MAP += display:driver/src/display/test
MODULE_MAP += touchkey:demo/src/demo_button/test/touchkey
MODULE_MAP += touchtest:demo/src/demo_button/test/touchtest
HOST_MODULES := $(foreach entry,$(MODULE_MAP),$(word 1,$(subst :, ,$(entry))))

.PHONY: host-test host-test-smoke list-tests

host-test:
	@modules="$(MODULE)"; \
	if [ "$$modules" = "all" ]; then \
		modules="$(HOST_MODULES)"; \
	fi; \
	status=0; \
	for module in $$modules; do \
		entry=""; \
		for candidate in $(MODULE_MAP); do \
			name="$${candidate%%:*}"; \
			path="$${candidate#*:}"; \
			if [ "$$name" = "$$module" ]; then entry="$$path"; break; fi; \
		done; \
		if [ -z "$$entry" ]; then \
			echo "unknown module: $$module" >&2; \
			status=2; \
			continue; \
		fi; \
		module_dir="$(TEST_ROOT)/../$$entry"; \
		if [ ! -d "$$module_dir" ]; then \
			echo "missing host test dir: $$module_dir" >&2; \
			status=2; \
			continue; \
		fi; \
		echo "== host-test $$module =="; \
		$(MAKE) -C "$$module_dir" test || status=$$?; \
	done; \
	exit $$status

host-test-smoke:
	@modules="$(MODULE)"; \
	if [ "$$modules" = "all" ]; then \
		modules="$(HOST_MODULES)"; \
	fi; \
	status=0; \
	for module in $$modules; do \
		entry=""; \
		for candidate in $(MODULE_MAP); do \
			name="$${candidate%%:*}"; \
			path="$${candidate#*:}"; \
			if [ "$$name" = "$$module" ]; then entry="$$path"; break; fi; \
		done; \
		if [ -z "$$entry" ]; then \
			echo "unknown module: $$module" >&2; \
			status=2; \
			continue; \
		fi; \
		module_dir="$(TEST_ROOT)/../$$entry"; \
		if [ ! -d "$$module_dir" ]; then \
			echo "missing host test dir: $$module_dir" >&2; \
			status=2; \
			continue; \
		fi; \
		echo "== host-test-smoke $$module =="; \
		$(MAKE) -C "$$module_dir" smoke-test || status=$$?; \
	done; \
	exit $$status

list-tests:
	@for module in $(HOST_MODULES); do \
		echo "$$module"; \
		for candidate in $(MODULE_MAP); do \
			name="$${candidate%%:*}"; \
			path="$${candidate#*:}"; \
			if [ "$$name" = "$$module" ]; then \
				$(MAKE) -C "$(TEST_ROOT)/../$$path" list-tests; \
				break; \
			fi; \
		done; \
	done
