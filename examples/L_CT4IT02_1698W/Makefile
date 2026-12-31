CUSTOM_DIR := examples/$(PROJECT)
# Optional assets are scoped to this build, never written over demo defaults.
BOOT_ASSET_TAG ?= default
IOINI := $(TOP)/$(CUSTOM_DIR)/iodriver.ini
DEMO_DIR := $(TOP)/$(CUSTOM_DIR)/demo
USER_DRIVER_DIR := $(TOP)/$(CUSTOM_DIR)/driver
APP_DIR := $(TOP)/$(CUSTOM_DIR)/app
APP_DIR_REL := $(CUSTOM_DIR)/app
BATTERY_SERVICE_DIR_REL := $(CUSTOM_DIR)/services/battery
# The shared UI library: page contract, navigation stack, widgets, tokens,
# capture. It is neither a demo nor a driver - a demo uses it and the product
# shell uses it - so it gets its own root instead of hiding inside demo/src.
UI_DIR := $(TOP)/$(CUSTOM_DIR)/ui
DEMO_LVGL_PHOTO_LFS_DIR := $(DEMO_DIR)/src/demo_extflash
PHOTO_SEED_DIR := $(TOP)/$(CUSTOM_DIR)/assets/photo_seed
DEMO_LVGL_PHOTO_LFS_ASSET_DIR := $(PHOTO_SEED_DIR)
# Add-once helpers for objects and source directories. A path that is added
# twice is not a no-op: a duplicate
# CUSTOM_COBJSTEMP entry is a duplicate symbol at link time, and a duplicate
# CUSTOM_SRC_DIRS entry makes the wildcard compile the same sources twice and
# break the same way. Three blocks used to carry their own $(filter ...) guard
# and four carried their own copy of the LVGL_DIR/GSENSOR_DIR pair; these decide
# in one place instead.
need_obj = $(if $(filter $(1),$(CUSTOM_COBJSTEMP)),,$(eval CUSTOM_COBJSTEMP += $(1)))
need_dir = $(if $(filter $(1),$(CUSTOM_SRC_DIRS)),,$(eval CUSTOM_SRC_DIRS += $(1)))

BAJI_PHOTO_ASSET_DIR := $(APP_DIR)/src/app_baji/assets
APP_BOOT_SPLASH_DIR := $(APP_DIR)/src/app_boot_splash

include $(TOP)/$(CUSTOM_DIR)/config

# Dual-home effective gate. DUAL_EN defaults to y, but only an app build with
# Settings enabled actually compiles both homes and offers the Settings switch;
# demo and SETTINGS=n builds degrade to the legacy single-home mode without error.
_APP_MENU_HOME_DUAL_EFFECTIVE := $(if $(filter y,$(APP_MENU_HOME_DUAL_EN)),$(if $(filter y,$(APP_SETTINGS_EN)),$(if $(filter app,$(BUILD_MODE)),1,0),0),0)
_APP_MENU_MAP_COMPILED := $(if $(filter y,$(APP_MENU_HOME_MAP)),1,$(_APP_MENU_HOME_DUAL_EFFECTIVE))
_APP_MENU_DRAWER_COMPILED := $(if $(filter 1,$(_APP_MENU_HOME_DUAL_EFFECTIVE)),1,$(if $(filter y,$(APP_MENU_HOME_MAP)),0,1))
# Optional NVM persistence is compiled only when explicitly enabled on an
# effective dual-home app build with Settings; otherwise it is a no-op and no
# NVM preference code or strings enter the image.
_APP_MENU_HOME_PERSIST_EFFECTIVE := $(if $(filter y,$(APP_MENU_HOME_PERSIST_EN)),$(_APP_MENU_HOME_DUAL_EFFECTIVE),0)
# Settings and Explore are drawer surfaces; dual mode keeps the drawer compiled
# even when the map is the default home, so they stay available for switching.
_APP_SETTINGS_SURFACE_EN := $(if $(filter app,$(BUILD_MODE)),$(if $(filter y,$(APP_SETTINGS_EN)),$(_APP_MENU_DRAWER_COMPILED),0),0)
_APP_EXPLORE_SURFACE_EN := $(if $(filter app,$(BUILD_MODE)),$(if $(filter y,$(APP_EXPLORE_EN)),$(_APP_MENU_DRAWER_COMPILED),0),0)
# Boot splash is a boot asset, not a menu app: it never consumes a menu slot.
# When it is the only compiled app, user_main keeps it as a standalone display.
ifeq ($(APP_BOOT_SPLASH_EN),1)
override APP_BOOT_SPLASH_EN := y
else ifeq ($(APP_BOOT_SPLASH_EN),0)
override APP_BOOT_SPLASH_EN := n
endif

# Panel rotation is a compile-time board fact (0/90/180/270). The C sources
# also validate it; rejecting, not silently clamping, keeps "changed the switch
# and nothing happened" from looking like a successful build.
ifeq ($(filter $(LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION),0 90 180 270),)
$(error LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION must be one of 0,90,180,270)
endif
CFLAGS_INC += -I $(USER_DRIVER_DIR)/src/display
CFLAGS_DEFS += -DLIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION=$(LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION)
$(call need_obj,$(USER_DRIVER_DIR)/src/display/board_display.o)

# Hardware variant and baseline must agree. The canonical values come from
# tools/pack/hardware-variants.mk (included by config); an omitted MODEM or
# MODEMPKG takes the selected variant's default. V01 remains available only
# for explicit internal hardware work (HW_V02=0).
ifeq ($(LIOT_BOARD_EC718_L_CT4IT02_HW_V02),0)
_LSDK_HW_VARIANT := V01
else ifeq ($(LIOT_BOARD_EC718_L_CT4IT02_HW_V02),1)
_LSDK_HW_VARIANT := V02
else
$(error LIOT_BOARD_EC718_L_CT4IT02_HW_V02 must be 0 or 1)
endif
_LSDK_EXPECTED_MODEM := $(LSDK_HARDWARE_$(_LSDK_HW_VARIANT)_MODEM)
_LSDK_EXPECTED_MODEMPKG := $(LSDK_HARDWARE_$(_LSDK_HW_VARIANT)_MODEMPKG)
ifeq ($(origin MODEM), undefined)
MODEM := $(_LSDK_EXPECTED_MODEM)
endif
ifeq ($(origin MODEMPKG), undefined)
MODEMPKG := $(_LSDK_EXPECTED_MODEMPKG)
endif
ifneq ($(MODEM),$(_LSDK_EXPECTED_MODEM))
$(error Hardware variant $(_LSDK_HW_VARIANT) requires MODEM=$(_LSDK_EXPECTED_MODEM); got MODEM=$(MODEM). Use HW_V02=0 only for V01 NT26F9D0/F9D_A, or omit MODEM for the V02 default)
endif
ifneq ($(MODEMPKG),$(_LSDK_EXPECTED_MODEMPKG))
$(error Hardware variant $(_LSDK_HW_VARIANT) requires MODEMPKG=$(_LSDK_EXPECTED_MODEMPKG); got MODEMPKG=$(MODEMPKG). Use HW_V02=0 only for V01 NT26F9D0/F9D_A, or omit MODEMPKG for the V02 default)
endif
CFLAGS_DEFS += -DLIOT_BOARD_EC718_L_CT4IT02_HW_V02=$(LIOT_BOARD_EC718_L_CT4IT02_HW_V02)

# Board-map builds always contain the record card (default y): its
# ES8375+Speaker hotspot is the only map entry. A caller that explicitly passes
# n is refused instead of silently shipping a hotspot that cannot open the app.
ifeq ($(APP_MENU_HOME_MAP),y)
ifneq ($(filter y,$(APP_RECORD_CARD_EN)),y)
ifeq ($(origin APP_RECORD_CARD_EN),file)
APP_RECORD_CARD_EN := y
else
$(error APP_MENU_HOME_MAP=y requires APP_RECORD_CARD_EN=y; explicit n is not allowed)
endif
endif
endif
ifeq ($(APP_RECORD_CARD_OPUS_EN),y)
ifneq ($(filter y,$(APP_RECORD_CARD_EN)),y)
$(error APP_RECORD_CARD_OPUS_EN=y requires APP_RECORD_CARD_EN=y)
endif
endif

APP_BOOT_SPLASH_MODE ?= gif

# Accept the Windows quick-show command's numeric switch as well as y/n.
ifeq ($(APP_BOOT_SPLASH_EN),1)
override APP_BOOT_SPLASH_EN := y
else ifeq ($(APP_BOOT_SPLASH_EN),0)
override APP_BOOT_SPLASH_EN := n
endif

HWDEMO_AUDIO_ES8375_EN ?= n
# Audio demo shape: tone = 1 kHz tone loop (default); record = mic record/playback (experimental);
# speaker = 30 s 1 kHz left-channel full-scale speaker test.
# Only effective when HWDEMO_AUDIO_ES8375_EN=y.
HWDEMO_AUDIO_MODE ?= tone
# Fallback only; `config` already defaults every HWDEMO_* switch to n.
DEMO_LVGL_PHOTO_LFS_ENABLE_GIF ?= 1
DEMO_LVGL_PHOTO_LFS_ENABLE_JPEG ?= 0
DEMO_LVGL_PHOTO_LFS_ENABLE_PNG ?= 0
DEMO_LVGL_PHOTO_LFS_FORCE_RESEED ?= 0
APP_XIAOZHI_EN ?= n
APP_MISS_EN ?= n
# Binary component SDK. Default off: a clean build does not need the package,
# and enabling an app never silently compiles source-repo components.
LIOT_COMPONENT_EX_EN ?= n
LIOT_COMPONENT_SDK_DIR ?= $(TOP)/components/thirdparty/liot_component_ex
# UI-only source overlay. Default on with GIF and the shipped app_miss/ui source;
# set n to use the precompiled archive unchanged.
LIOT_COMPONENT_UI_OVERLAY_EN ?= y
ifneq ($(filter y,$(APP_MISS_EN)),)
ifneq ($(BUILD_MODE),app)
$(error APP_MISS_EN=y requires BUILD_MODE=app)
endif
ifeq ($(filter y,$(LIOT_COMPONENT_EX_EN)),)
$(error APP_MISS_EN=y requires LIOT_COMPONENT_EX_EN=y and a binary SDK package)
endif
endif

# Button demo knobs (demo/src/demo_button). The C file carries the same
# defaults, so a build that does not go through this Makefile still compiles.
DEMO_BUTTON_PWRKEY_LONGPRESS_MS ?= 2000
DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF ?= 1
DEMO_BUTTON_PWRKEY_INJECT_EN ?= n

# APP_WATCHFACE_EARTH_2015_EN selects the Earth 2015 watchface skin; it defaults
# to y but is only effective when the watchface app itself is enabled.
APP_WATCHFACE_EARTH_2015_EFFECTIVE := 0
ifeq ($(APP_WATCHFACE_EN),y)
ifeq ($(APP_WATCHFACE_EARTH_2015_EN),y)
APP_WATCHFACE_EARTH_2015_EFFECTIVE := 1
endif
else
ifeq ($(APP_WATCHFACE_EARTH_2015_EN),y)
# Stay quiet for the default build (watchface off by default); only flag an
# explicit APP_WATCHFACE_EN=n passed by the user together with EARTH=y.
ifneq ($(filter command line environment,$(origin APP_WATCHFACE_EN)),)
$(warning APP_WATCHFACE_EARTH_2015_EN=y ignored: requires APP_WATCHFACE_EN=y)
endif
endif
endif

CFLAGS_INC += -I $(USER_DRIVER_DIR)/inc

LVGL_GENERATED_DIR := $(USER_DRIVER_DIR)/src/lvgl/generated
LVGL_GENERATED_IMAGE_DIR := $(LVGL_GENERATED_DIR)/images
LVGL_IMAGE_OPT_ENABLED := 0
BAJI_PHOTO_ENABLE_BUILTIN_DISPLAY ?= 0
BAJI_PHOTO_LINK_BUILTIN_ASSETS ?= 0
BAJI_PHOTO_ENABLE_GIF_SUPPORT ?= 1
BAJI_PHOTO_ENABLE_JPEG_SUPPORT ?= 1
BAJI_PHOTO_ENABLE_PNG_SUPPORT ?= 0
BAJI_PHOTO_JPEG_MAX_COMPRESSED_SIZE ?= 1048576
BAJI_PHOTO_PNG_MAX_COMPRESSED_SIZE ?= 0
BAJI_PHOTO_PNG_VENDOR_BACKEND_READY ?= 0
BAJI_PHOTO_GIF_PLAYER_GIFD ?= 1
BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS ?= 0
BAJI_PHOTO_HTTP_RAW_RGB565_VERIFY ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_PLAYBACK_META_PERSIST ?= 0
BAJI_PHOTO_ENABLE_STORE_INVENTORY_DIAG ?= 0
BAJI_PHOTO_ENABLE_INDEX_READBACK_DIAG ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_PENDING_REPLY_ATTEMPT_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_ACCEPTED_SENT_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_HTTP_RETRY_COUNT_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_NETWORK_WAIT_STATE_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_DISPLAY_RESULT_STATE_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_NON_RANGE_TASK_CHECKPOINT_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_NON_RANGE_TASK_READY_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_NON_RANGE_TASK_RESTART_PERSIST ?= $(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
BAJI_PHOTO_ENABLE_FLASH_WRITE_DEDUP ?= 1
BAJI_PHOTO_TASK_STATE_CHECKPOINT_BYTES ?= 65536
BAJI_PHOTO_TASK_STATE_CHECKPOINT_PERCENT ?= 5
APP_BUILD_GIT_SHORT ?= $(strip $(shell git rev-parse --short HEAD 2>/dev/null))
APP_BUILD_PROJECT ?= $(PROJECT)
APP_BUILD_MODE ?= $(BUILD_MODE)

ifeq ($(APP_BUILD_GIT_SHORT),)
APP_BUILD_GIT_SHORT := unknown
endif

ifeq ($(APP_BUILD_PROJECT),)
APP_BUILD_PROJECT := unknown
endif

ifeq ($(APP_BUILD_MODE),)
APP_BUILD_MODE := unknown
endif

ifeq ($(BAJI_PHOTO_ENABLE_BUILTIN_DISPLAY),1)
ifeq ($(BAJI_PHOTO_LINK_BUILTIN_ASSETS),0)
$(error BAJI_PHOTO_ENABLE_BUILTIN_DISPLAY=1 requires BAJI_PHOTO_LINK_BUILTIN_ASSETS=1)
endif
endif

ifeq ($(BUILD_LVGL_IMAGE_OPT_ENABLE), y)
LVGL_GENERATED_IMAGE_DIR := $(LVGL_GENERATED_DIR)/images_opt
LVGL_IMAGE_OPT_ENABLED := 1
endif

LVGL_DIR += $(USER_DRIVER_DIR)/src/lvgl	\
			$(LVGL_GENERATED_DIR)	\
			$(LVGL_GENERATED_IMAGE_DIR)	\
			$(LVGL_GENERATED_DIR)/guider_fonts	\
			$(APP_DIR)/src/app_baji

ifeq ($(APP_WATCHFACE_EARTH_2015_EFFECTIVE),1)
LVGL_DIR += $(UI_DIR)/watch_earth_2015
CFLAGS_INC += -I $(UI_DIR)/watch_earth_2015
endif

ifeq ($(BAJI_PHOTO_LINK_BUILTIN_ASSETS),1)
LVGL_DIR += $(BAJI_PHOTO_ASSET_DIR)
endif

CFLAGS_INC += 	 	-I $(USER_DRIVER_DIR)/src/lvgl \
					-I $(LVGL_GENERATED_DIR) \
					-I $(LVGL_GENERATED_IMAGE_DIR)

# The shared UI library's headers, on every build: a page under app/ and a demo
# under demo/ both draw through them, and neither should have to spell out the
# path of the one object it happens to mount.
CFLAGS_INC += -I $(UI_DIR)

# app/src is on the include path so a caller can name an app by directory
# ("app_baji/app_baji.h"), the way it used to name "baji_photo/baji_photo_page.h".
# Every app is one directory under app/src/app_<slug>/ (2026-12-11 layer merge).
CFLAGS_INC += -I $(APP_DIR)/src
# The apps' own directories, so an app's public header can include its private
# ones by bare name without the caller spelling the path. The directories always
# exist; a build that does not enable an app simply never asks for its headers.
CFLAGS_INC += -I $(APP_DIR)/src/app_baji
CFLAGS_INC += -I $(APP_DIR)/src/app_attitude
CFLAGS_INC += -I $(APP_DIR)/src/app_salary
CFLAGS_INC += -I $(APP_DIR)/src/app_location
CFLAGS_INC += -I $(APP_DIR)/src/app_mp3
CFLAGS_INC += -I $(APP_DIR)/src/app_time
CFLAGS_INC += -I $(APP_DIR)/src/common

CFLAGS_INC += 	-I $(APP_DIR)/inc

GSENSOR_DIR += 	$(USER_DRIVER_DIR)/src/sc7a20h \
				$(USER_DRIVER_DIR)/src/sc7a20h/PAL \
				$(USER_DRIVER_DIR)/src/sc7a20h/HAL

CFLAGS_INC += 	-I 	$(USER_DRIVER_DIR)/src/sc7a20h \
				-I 	$(USER_DRIVER_DIR)/src/sc7a20h/PAL \
				-I 	$(USER_DRIVER_DIR)/src/sc7a20h/HAL 


CFLAGS_DEFS += -DLV_LVGL_H_INCLUDE_SIMPLE
CFLAGS_DEFS += -DBUILD_LVGL_IMAGE_OPT_ENABLE=$(LVGL_IMAGE_OPT_ENABLED)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_BUILTIN_DISPLAY=$(BAJI_PHOTO_ENABLE_BUILTIN_DISPLAY)
CFLAGS_DEFS += -DBAJI_PHOTO_LINK_BUILTIN_ASSETS=$(BAJI_PHOTO_LINK_BUILTIN_ASSETS)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_GIF_SUPPORT=$(BAJI_PHOTO_ENABLE_GIF_SUPPORT)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_JPEG_SUPPORT=$(BAJI_PHOTO_ENABLE_JPEG_SUPPORT)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_PNG_SUPPORT=$(BAJI_PHOTO_ENABLE_PNG_SUPPORT)
CFLAGS_DEFS += -DBAJI_PHOTO_JPEG_MAX_COMPRESSED_SIZE=$(BAJI_PHOTO_JPEG_MAX_COMPRESSED_SIZE)
CFLAGS_DEFS += -DBAJI_PHOTO_PNG_MAX_COMPRESSED_SIZE=$(BAJI_PHOTO_PNG_MAX_COMPRESSED_SIZE)
CFLAGS_DEFS += -DBAJI_PHOTO_PNG_VENDOR_BACKEND_READY=$(BAJI_PHOTO_PNG_VENDOR_BACKEND_READY)
CFLAGS_DEFS += -DBAJI_PHOTO_GIF_PLAYER_GIFD=$(BAJI_PHOTO_GIF_PLAYER_GIFD)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS=$(BAJI_PHOTO_ENABLE_DEBUG_FLASH_ARTIFACTS)
CFLAGS_DEFS += -DBAJI_PHOTO_HTTP_RAW_RGB565_VERIFY=$(BAJI_PHOTO_HTTP_RAW_RGB565_VERIFY)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_PLAYBACK_META_PERSIST=$(BAJI_PHOTO_ENABLE_PLAYBACK_META_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_STORE_INVENTORY_DIAG=$(BAJI_PHOTO_ENABLE_STORE_INVENTORY_DIAG)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_INDEX_READBACK_DIAG=$(BAJI_PHOTO_ENABLE_INDEX_READBACK_DIAG)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_PENDING_REPLY_ATTEMPT_PERSIST=$(BAJI_PHOTO_ENABLE_PENDING_REPLY_ATTEMPT_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_ACCEPTED_SENT_PERSIST=$(BAJI_PHOTO_ENABLE_ACCEPTED_SENT_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_HTTP_RETRY_COUNT_PERSIST=$(BAJI_PHOTO_ENABLE_HTTP_RETRY_COUNT_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_NETWORK_WAIT_STATE_PERSIST=$(BAJI_PHOTO_ENABLE_NETWORK_WAIT_STATE_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_DISPLAY_RESULT_STATE_PERSIST=$(BAJI_PHOTO_ENABLE_DISPLAY_RESULT_STATE_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_NON_RANGE_TASK_CHECKPOINT_PERSIST=$(BAJI_PHOTO_ENABLE_NON_RANGE_TASK_CHECKPOINT_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_NON_RANGE_TASK_READY_PERSIST=$(BAJI_PHOTO_ENABLE_NON_RANGE_TASK_READY_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_NON_RANGE_TASK_RESTART_PERSIST=$(BAJI_PHOTO_ENABLE_NON_RANGE_TASK_RESTART_PERSIST)
CFLAGS_DEFS += -DBAJI_PHOTO_ENABLE_FLASH_WRITE_DEDUP=$(BAJI_PHOTO_ENABLE_FLASH_WRITE_DEDUP)
CFLAGS_DEFS += -DBAJI_PHOTO_TASK_STATE_CHECKPOINT_BYTES=$(BAJI_PHOTO_TASK_STATE_CHECKPOINT_BYTES)
CFLAGS_DEFS += -DBAJI_PHOTO_TASK_STATE_CHECKPOINT_PERCENT=$(BAJI_PHOTO_TASK_STATE_CHECKPOINT_PERCENT)
CFLAGS_DEFS += -DAPP_BUILD_GIT_SHORT=\"$(APP_BUILD_GIT_SHORT)\"
CFLAGS_DEFS += -DAPP_BUILD_PROJECT=\"$(APP_BUILD_PROJECT)\"
CFLAGS_DEFS += -DAPP_BUILD_MODE=\"$(APP_BUILD_MODE)\"
CFLAGS_DEFS += -DAPP_WATCHFACE_EN=$(if $(filter y,$(APP_WATCHFACE_EN)),1,0)
CFLAGS_DEFS += -DAPP_WATCHFACE_EARTH_2015_EN=$(APP_WATCHFACE_EARTH_2015_EFFECTIVE)
CFLAGS_DEFS += -DAPP_BAJI_EN=$(if $(filter y,$(APP_BAJI_EN)),1,0)
CFLAGS_DEFS += -DBAJI_PHOTO_CTRL_UNBIND_EN=$(if $(filter y,$(BAJI_PHOTO_CTRL_UNBIND_EN)),1,0)
CFLAGS_DEFS += -DAPP_POSTER_EN=$(if $(filter y,$(APP_POSTER_EN)),1,0)
CFLAGS_DEFS += -DAPP_ATTITUDE_EN=$(if $(filter y,$(APP_ATTITUDE_EN)),1,0)
CFLAGS_DEFS += -DAPP_SALARY_EN=$(if $(filter y,$(APP_SALARY_EN)),1,0)
CFLAGS_DEFS += -DAPP_SETTINGS_EN=$(_APP_SETTINGS_SURFACE_EN)
CFLAGS_DEFS += -DAPP_BOARD_MAP_SETTINGS_ICON_EN=$(if $(filter y,$(APP_BOARD_MAP_SETTINGS_ICON_EN)),1,0)
CFLAGS_DEFS += -DAPP_EXPLORE_EN=$(_APP_EXPLORE_SURFACE_EN)
CFLAGS_DEFS += -DAPP_LOCATION_EN=$(if $(filter y,$(APP_LOCATION_EN)),1,0)
CFLAGS_DEFS += -DAPP_MP3_EN=$(if $(filter y,$(APP_MP3_EN)),1,0)
CFLAGS_DEFS += -DAPP_POMODORO_EN=$(if $(filter y,$(APP_POMODORO_EN)),1,0)
CFLAGS_DEFS += -DAPP_QUIZ_EN=$(if $(filter y,$(APP_QUIZ_EN)),1,0)
CFLAGS_DEFS += -DAPP_TETRIS_EN=$(if $(filter y,$(APP_TETRIS_EN)),1,0)
CFLAGS_DEFS += -DAPP_AI_AGENT_MONITOR_EN=$(if $(filter y,$(APP_AI_AGENT_MONITOR_EN)),1,0)
CFLAGS_DEFS += -DAPP_BOOT_SPLASH_EN=$(if $(filter y,$(APP_BOOT_SPLASH_EN)),1,0)
CFLAGS_DEFS += -DAPP_XIAOZHI_EN=$(if $(filter y,$(APP_XIAOZHI_EN)),1,0)
CFLAGS_DEFS += -DAPP_MISS_EN=$(if $(filter y,$(APP_MISS_EN)),1,0)
CFLAGS_DEFS += -DAPP_RECORD_CARD_EN=$(if $(filter y,$(APP_RECORD_CARD_EN)),1,0)
CFLAGS_DEFS += -DAPP_RECORD_CARD_MAX_SECONDS=$(APP_RECORD_CARD_MAX_SECONDS)
CFLAGS_DEFS += -DAPP_MENU_HOME_MAP=$(if $(filter y,$(APP_MENU_HOME_MAP)),1,0)
CFLAGS_DEFS += -DAPP_MENU_HOME_DUAL_EN=$(if $(filter y,$(APP_MENU_HOME_DUAL_EN)),1,0)
CFLAGS_DEFS += -DAPP_MENU_HOME_DUAL_EFFECTIVE=$(_APP_MENU_HOME_DUAL_EFFECTIVE)
CFLAGS_DEFS += -DAPP_MENU_HOME_PERSIST_EN=$(if $(filter y,$(APP_MENU_HOME_PERSIST_EN)),1,0)
CFLAGS_DEFS += -DAPP_MENU_HOME_PERSIST_EFFECTIVE=$(_APP_MENU_HOME_PERSIST_EFFECTIVE)
CFLAGS_DEFS += -DAPP_MENU_MAP_COMPILED=$(_APP_MENU_MAP_COMPILED)
CFLAGS_DEFS += -DAPP_MENU_DRAWER_COMPILED=$(_APP_MENU_DRAWER_COMPILED)
CFLAGS_DEFS += -DBOARD_MAP_MOTION=$(if $(filter y,$(BOARD_MAP_MOTION)),1,$(if $(filter n,$(BOARD_MAP_MOTION)),0,$(BOARD_MAP_MOTION)))

# One home surface per firmware: APP_MENU_HOME_MAP picks the board map, and the
# one-cell drawer is derived from it. The drawer is not a second knob - asking
# for both would compile a home the user never asked for, so a mismatch fails.
_APP_MENU_ICONS_DERIVED := $(_APP_MENU_DRAWER_COMPILED)
ifneq ($(origin APP_MENU_ICONS_EN),undefined)
_APP_MENU_ICONS_REQUESTED := $(if $(filter y 1,$(APP_MENU_ICONS_EN)),1,$(if $(filter n 0,$(APP_MENU_ICONS_EN)),0,?))
ifneq ($(_APP_MENU_ICONS_REQUESTED),$(_APP_MENU_ICONS_DERIVED))
$(error APP_MENU_ICONS_EN is derived from the compiled homes: drawer=MUST be 1 when compiled (dual or one-cell), 0 only for a map-only single home)
endif
endif
APP_MENU_ICONS_EN := $(_APP_MENU_ICONS_DERIVED)
CFLAGS_DEFS += -DAPP_MENU_ICONS_EN=$(_APP_MENU_ICONS_DERIVED)

# The 128x128 bitmap icons and the ai-robot label are app-drawer features. The
# map and demo images derive both to 0 so they never reference the generated
# icon objects (map=y -> _APP_MENU_ICONS_DERIVED=0). The label switch does not
# depend on the bitmap switch: the legacy symbol tile can show ai-robot too.
_APP_MENU_ICON_BITMAP_EFFECTIVE := $(if $(filter y 1,$(APP_MENU_ICON_BITMAP_EN)),$(if $(filter app,$(BUILD_MODE)),$(_APP_MENU_ICONS_DERIVED),0),0)
CFLAGS_DEFS += -DAPP_MENU_ICON_BITMAP_EN=$(_APP_MENU_ICON_BITMAP_EFFECTIVE)
_APP_MENU_AI_ROBOT_LABEL_EFFECTIVE := $(if $(filter y 1,$(APP_MENU_AI_ROBOT_LABEL_EN)),$(if $(filter app,$(BUILD_MODE)),$(if $(filter y,$(APP_XIAOZHI_EN)),$(_APP_MENU_ICONS_DERIVED),0),0),0)
CFLAGS_DEFS += -DAPP_MENU_AI_ROBOT_LABEL_EN=$(_APP_MENU_AI_ROBOT_LABEL_EFFECTIVE)

# Optional persistent clock at the top of the one-cell drawer. The label/timer
# are compiled out for map-only, demo and APP_MENU_DRAWER_CLOCK_EN=n builds.
_APP_MENU_DRAWER_CLOCK_EFFECTIVE := $(if $(filter y 1,$(APP_MENU_DRAWER_CLOCK_EN)),$(if $(filter app,$(BUILD_MODE)),$(_APP_MENU_DRAWER_COMPILED),0),0)
CFLAGS_DEFS += -DAPP_MENU_DRAWER_CLOCK_EN=$(_APP_MENU_DRAWER_CLOCK_EFFECTIVE)

# The map launches apps only through its five hotspots (baji/record_card/
# xiaozhi/location/attitude). Any other enabled app - including mp3, which is
# deliberately not shown on the map for now - would be compiled in with no way
# to reach it, so refuse the combination instead of shipping a dead app.
ifeq ($(_APP_MENU_MAP_COMPILED),1)
ifeq ($(_APP_MENU_DRAWER_COMPILED),0)
_APP_MAP_UNMAPPED := $(strip $(foreach s,APP_WATCHFACE_EN APP_SALARY_EN APP_POMODORO_EN APP_QUIZ_EN APP_TETRIS_EN APP_MP3_EN APP_MISS_EN APP_AI_AGENT_MONITOR_EN,$(if $(filter y,$($(s))),$(s))))
ifneq ($(_APP_MAP_UNMAPPED),)
$(error APP_MENU_HOME_MAP=y: these apps have no board-map hotspot and would be unreachable: $(_APP_MAP_UNMAPPED))
endif
endif
endif
CFLAGS_INC += 	-I	$(DEMO_DIR)/inc

# Temporary GNSS raw-NMEA bench switch. It is app-only and reads the UART
# owned by the location service, so refuse anything that cannot work instead
# of silently accepting a switch that does nothing.
ifneq ($(filter y,$(APP_GNSS_RAW_FWD_EN)),)
ifneq ($(filter app,$(BUILD_MODE)),app)
$(error APP_GNSS_RAW_FWD_EN=y requires BUILD_MODE=app)
else ifneq ($(filter y,$(APP_LOCATION_EN)),y)
$(error APP_GNSS_RAW_FWD_EN=y requires APP_LOCATION_EN=y)
endif
endif
ifeq ($(APP_GNSS_RAW_AT_EN), y)
ifneq ($(APP_GNSS_RAW_FWD_EN), y)
$(error APP_GNSS_RAW_AT_EN=y requires APP_GNSS_RAW_FWD_EN=y)
endif
endif
ifeq ($(APP_GNSS_RAW_BRIDGE_EN), y)
ifneq ($(APP_GNSS_RAW_FWD_EN), y)
$(error APP_GNSS_RAW_BRIDGE_EN=y requires APP_GNSS_RAW_FWD_EN=y)
endif
endif
ifeq ($(HWDEMO_USBCOM_EN), y)
ifneq ($(filter demo,$(BUILD_MODE)),demo)
$(error HWDEMO_USBCOM_EN=y requires BUILD_MODE=demo)
endif
endif

ifeq ($(BUILD_MODE), app)
# MP3_ENGINE_EN is internal: it mounts the player's engine objects when the
# player page is on, or when the salary calculator (which asks the player whether
# audio is ready) is. It is not a user switch and gates no menu row.
# APP_LOCATION_EN is the single user switch: it mounts the page, services and
# GNSS consumer together. No compatibility alias is kept.
ifeq ($(APP_SALARY_EN),y)
MP3_ENGINE_EN := y
BUILD_THPART_MP3_ENABLE := y
endif
ifeq ($(APP_MP3_EN),y)
MP3_ENGINE_EN := y
BUILD_THPART_MP3_ENABLE := y
endif
ifeq ($(APP_MP3_HEADLESS_EN),y)
MP3_ENGINE_EN := y
BUILD_THPART_MP3_ENABLE := y
CFLAGS_DEFS += -DAPP_MP3_HEADLESS_EN
endif
ifeq ($(strip $(filter y,$(APP_WATCHFACE_EN) $(APP_BAJI_EN) $(APP_ATTITUDE_EN) $(APP_SALARY_EN) $(APP_LOCATION_EN) $(APP_MP3_EN) $(APP_POMODORO_EN) $(APP_QUIZ_EN) $(APP_TETRIS_EN) $(APP_RECORD_CARD_EN) $(APP_BOOT_SPLASH_EN) $(APP_XIAOZHI_EN) $(APP_MISS_EN) $(if $(filter 1,$(_APP_SETTINGS_SURFACE_EN)),y) $(if $(filter 1,$(_APP_EXPLORE_SURFACE_EN)),y) $(APP_AI_AGENT_MONITOR_EN))),)
$(error BUILD_MODE=app requires at least one APP_*_EN=y)
endif
endif

# Run the demo
ifeq ($(BUILD_MODE), demo)

# The board map replaces the app-mode home surface; it has no demo build.
ifeq ($(APP_MENU_HOME_MAP),y)
$(error APP_MENU_HOME_MAP=y is an app-mode home surface: BUILD_MODE=app required)
endif

# Deprecated extflash switches (kept for one release): map them onto the unified
# pair BEFORE any block consumes the new names - the sleep exclusivity check
# further down reads HWDEMO_EXTFLASH_EN, so the mapping has to happen first.
_DEMO_EXTFLASH_OLD_EN := $(strip $(filter y,$(HWDEMO_EXTFLASH_P25Q64_EN) $(HWDEMO_EXTFLASH_P25Q64_LFS_EN)))
ifneq ($(_DEMO_EXTFLASH_OLD_EN),)
ifeq ($(_DEMO_EXTFLASH_OLD_EN),y y)
$(error HWDEMO_EXTFLASH_P25Q64_EN=y and HWDEMO_EXTFLASH_P25Q64_LFS_EN=y: one firmware runs one extflash shape - build HWDEMO_EXTFLASH_MODE=raw and fs separately)
endif
ifeq ($(HWDEMO_EXTFLASH_EN), y)
$(error HWDEMO_EXTFLASH_P25Q64_EN/_LFS_EN are deprecated aliases of HWDEMO_EXTFLASH_EN - set only HWDEMO_EXTFLASH_EN and HWDEMO_EXTFLASH_MODE)
endif
$(warning HWDEMO_EXTFLASH_P25Q64_EN/_LFS_EN are deprecated - use HWDEMO_EXTFLASH_EN=y HWDEMO_EXTFLASH_MODE=raw|fs)
ifeq ($(HWDEMO_EXTFLASH_P25Q64_EN),y)
override HWDEMO_EXTFLASH_MODE := raw
else
override HWDEMO_EXTFLASH_MODE := fs
endif
override HWDEMO_EXTFLASH_EN := y
endif

# Headless MP3 playback is an app bench mode now (APP_MP3_HEADLESS_EN). The demo
# switch went away with the player demo.
ifeq ($(HWDEMO_MP3_STANDALONE_EN),y)
$(error HWDEMO_MP3_STANDALONE_EN has been removed; use APP_MP3_HEADLESS_EN=y)
endif

# The progress-bar page was removed on 2026-12-09. Refuse the old switch loudly
# instead of quietly producing a firmware with no page.
ifneq ($(filter y,$(HWDEMO_PROGRESS_BAR_EN)),)
$(error HWDEMO_PROGRESS_BAR_EN has been removed; choose a retained page demo)
endif
ifeq ($(HWDEMO_AUDIO_ES8375_EN)$(APP_MP3_HEADLESS_EN),y y)
$(error APP_MP3_HEADLESS_EN=y and HWDEMO_AUDIO_ES8375_EN=y both own the ES8375)
endif

CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/0demo_main.o

# The first screen the LVGL port asks for (lvgl_port.h, driver/src/lvgl). A demo
# build has no app shell, so the guider's own setup_ui() answers. Mounted here
# unconditionally and safe to do so: nothing except lvgl.o references
# lvgl_port_boot_ui(), so a demo that never links the port never pulls this
# object out of the archive.
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_ui_boot.o

# Demo-wide AT table: the SDK keeps one table per firmware and
# liot_atcmd_register() replaces it, so this is the only registration point.
# Each HWDEMO_ATCMD_* sub-switch only decides whether that demo's commands are
# listed; turning it off never changes the demo itself.
ifeq ($(HWDEMO_ATCMD_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_atcmd/demo_atcmd.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_atcmd
CFLAGS_DEFS += -DHWDEMO_ATCMD_EN
endif

# Bench UI control over AT: AT+UI injects touch points into the same queue a
# finger feeds, and the shared AT+SCRSHOT owner raises a frame request that the
# page thread serves. Both halves are compiled only here, and the page sees
# DEMO_ATCMD_UI_EN so its hook and its geometry export exist. Off by default.
ifeq ($(HWDEMO_ATCMD_EN), y)
ifeq ($(HWDEMO_ATCMD_UI_EN), y)
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_control_at.o
$(call need_obj,$(UI_DIR)/ui_scrshot_emit.o)
# ui_control_at.c injects through ui_touch.c, which feeds ui_swipe.c: without these two
# the bench link fails with undefined references to ui_touch_inject*. need_obj is the
# add-once helper, so a demo that already mounts them does not get a duplicate
# symbol.
$(call need_obj,$(UI_DIR)/ui_touch.o)
$(call need_obj,$(UI_DIR)/ui_swipe.o)
CFLAGS_DEFS += -DDEMO_ATCMD_UI_EN=1
CFLAGS_DEFS += -DDEMO_UI_INJECT_EN=1
$(warning HWDEMO_ATCMD_UI_EN=y: AT+UI touch injection, bench only)
endif
endif


# extflash lifecycle manager (shared by both extflash demo shapes and the lvgl
# photo library). Compiled unconditionally in demo mode: the photo library and
# the sleep scenario link it even when HWDEMO_EXTFLASH_EN=n.
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_extflash/demo_extflash_mgr.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_extflash


# Start the LCD demo
ifeq ($(HWDEMO_LCD_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_lcd/demo_lcd.o
CFLAGS_DEFS += -DHWDEMO_LCD_EN
endif

# Start the SC7A20H G-sensor demo
ifeq ($(HWDEMO_SC7A20H_EN), y)
CUSTOM_SRC_DIRS += $(GSENSOR_DIR) \
					$(LVGL_DIR)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_sc7a20h/demo_sc7a20h.o
CFLAGS_DEFS += -DHWDEMO_SC7A20H_EN
APP_MENU_NEEDED := y
endif

# Start the GNSS demo
ifeq ($(HWDEMO_GNSS_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_gnss/demo_gnss.o
# The GNSS service moved to app/services in stage S4; the .o above is only
# the demo thread now.
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/gnss_service.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_gnss
CFLAGS_DEFS += -DHWDEMO_GNSS_EN
endif

# Start the KV storage demo (NVRAM reserved partition / internal LittleFS)
ifeq ($(HWDEMO_KV_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_kv/demo_kv.o
CFLAGS_DEFS += -DHWDEMO_KV_EN
endif

# Start the USB CDC raw data port demo (vcom2 / L_USBCOM; no AT or GNSS).
ifeq ($(HWDEMO_USBCOM_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_usbcom/demo_usbcom.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_usbcom
CFLAGS_DEFS += -DHWDEMO_USBCOM_EN
ifeq ($(HWDEMO_USBCOM_DIAG_EN), y)
CFLAGS_DEFS += -DHWDEMO_USBCOM_DIAG_EN=1
endif
endif

# PWRKEY long/short press demo: long press powers the module off, short press
# only logs. It owns no peripheral that the sleep scenario quiesces; the two
# knobs reach the C file as -D so the defaults live in exactly one place.
ifeq ($(HWDEMO_BUTTON_PWRKEY_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_button/demo_button_pwrkey.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_button/demo_button_pwrkey_at.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_button
CFLAGS_DEFS += -DHWDEMO_BUTTON_PWRKEY_EN
CFLAGS_DEFS += -DDEMO_BUTTON_PWRKEY_LONGPRESS_MS=$(DEMO_BUTTON_PWRKEY_LONGPRESS_MS)
CFLAGS_DEFS += -DDEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF=$(DEMO_BUTTON_PWRKEY_LONGPRESS_POWEROFF)
CFLAGS_DEFS += -DDEMO_BUTTON_PWRKEY_INJECT_EN=$(if $(filter y,$(DEMO_BUTTON_PWRKEY_INJECT_EN)),1,0)
endif

# Key monitor page: the same ring the button demo keeps, drawn on the panel.
# It links ui_scrshot.o as well so AT+SCRSHOT can turn the page into a PNG; the
# object is only added when no other page has mounted it, because the same .o
# twice on the link line is a duplicate symbol, not a no-op.
ifeq ($(HWDEMO_BUTTON_TOUCHKEY_EN), y)
# The key monitor prints the button demo's event ring and reads its
# long-press threshold, so it cannot link on its own (measured
# 2026-12-06: HWDEMO_BUTTON_TOUCHKEY_EN=y alone died on demo_button_pwrkey.h).
ifneq ($(HWDEMO_BUTTON_PWRKEY_EN), y)
$(error HWDEMO_BUTTON_TOUCHKEY_EN needs HWDEMO_BUTTON_PWRKEY_EN=y: the key monitor reads the button demo's ring)
endif
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_button/demo_button_touchkey.o
# The page draws through LVGL; mounting the directory is also what lets the
# LVGL_SCRSHOT_EN bench block see a display and register AT+SCRSHOT for it.
$(call need_dir,$(LVGL_DIR))
$(call need_obj,$(UI_DIR)/ui_scrshot.o)
$(call need_obj,$(UI_DIR)/ui_scrshot_emit.o)
CFLAGS_INC += -I $(UI_DIR)
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_button
CFLAGS_DEFS += -DHWDEMO_BUTTON_TOUCHKEY_EN
endif

# Touch test page: owns the panel and the BL6178 touch device. One firmware has
# one panel/touch owner, so refuse known competing screen, touch or sleep demos
# instead of letting two tasks initialise the same hardware. Off by default:
# no object, no symbol and no AT command when the switch is n.
ifeq ($(HWDEMO_BUTTON_TOUCHTEST_EN), y)
ifneq ($(strip $(filter y,$(HWDEMO_LCD_EN) \
        $(HWDEMO_BUTTON_TOUCHKEY_EN) $(HWDEMO_AUDIO_METER_EN) \
        $(HWDEMO_LVGL_PHOTO_LFS_EN) $(HWDEMO_BATTERY_UI_LVGL_EN) \
        $(HWDEMO_SLEEP_EN))),)
$(error HWDEMO_BUTTON_TOUCHTEST_EN=y owns the panel and touch: pick one screen/touch demo)
endif
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_button/demo_button_touchtest.o
$(call need_dir,$(LVGL_DIR))
$(call need_obj,$(UI_DIR)/ui_widgets.o)
$(call need_obj,$(UI_DIR)/ui_disc.o)
$(call need_obj,$(UI_DIR)/ui_place.o)
$(call need_obj,$(UI_DIR)/ui_scrshot.o)
$(call need_obj,$(UI_DIR)/ui_touch.o)
$(call need_obj,$(UI_DIR)/ui_swipe.o)
CFLAGS_INC += -I $(UI_DIR)
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_button
CFLAGS_DEFS += -DHWDEMO_BUTTON_TOUCHTEST_EN
endif

# Start the FOTA2 differential upgrade demo (usage: demo/src/demo_fota/docs/demo_fota.md)
# The default upgrade source is /fota.par in the FS; to change the URL, edit the
# DEMO_FOTA_URL_DEFAULT macro at the top of demo_fota.c, or put /fota.cfg
# in the device FS (higher priority at run time).
ifeq ($(HWDEMO_FOTA_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_fota/demo_fota.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_fota
CFLAGS_DEFS += -DHWDEMO_FOTA_EN
endif


# Audio meter page (demo/src/demo_audio_es8375/audio_meter): measurement core,
# sampler, binary screenshot protocol and page. The page owns the panel AND the
# ES8375 codec, so it is mutually exclusive with the other audio demos (one codec,
# one owner) and with the other panel-owning pages. Off by default.
ifeq ($(HWDEMO_AUDIO_METER_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/audio_meter/demo_audio_meter_core.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/audio_meter/demo_audio_meter_screen_core.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/audio_meter/demo_audio_meter_screen.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/audio_meter/demo_audio_meter_at.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/audio_meter/demo_audio_meter.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/audio_meter/demo_audio_meter_ui.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_audio_es8375/audio_meter
CFLAGS_DEFS += -DHWDEMO_AUDIO_METER_EN
endif

# Shared UI primitives (ui: ui_tokens.h + ui_widgets.c). Compiled
# once when any page that draws through them is on, so the palette and the panel
# bring-up exist in one place instead of in every page. Adding a page to this
# list is how a page opts into the shared look. ui_disc.c rides along because the
# flush path needs the round-panel geometry: a page drawn through ui_widgets.c
# cannot be built without it. ui_place.c is where those pages put things.
ifneq ($(filter y,$(HWDEMO_AUDIO_METER_EN)),)
# Pages built on the shared widgets need LVGL itself; mounting the directory
# here is what also lets LVGL_SCRSHOT_EN see a display in the image (the bench
# capture guard below keys on it).
$(call need_dir,$(LVGL_DIR))
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_widgets.o
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_disc.o
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_place.o
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_scrshot.o
CFLAGS_INC += -I $(UI_DIR)
endif

# Sleep / low-power demo, driven by AT+SLP / AT+SLPTMR.
# Operator guide: demo/src/demo_sleep/docs/. Compile-time behaviour knobs:
# DEMO_SLEEP_AUTOSTART_SEC / DEMO_SLEEP_CLOSE_CFUN / DEMO_SLEEP_UART_WAKEUP /
# DEMO_SLEEP_AON_GPIO / DEMO_SLEEP_REPEAT / DEMO_SLEEP_OFF_<PERIPHERAL>.
ifeq ($(HWDEMO_SLEEP_EN), y)

# The sleep scenario owns these devices for its finite active phase. Their
# standalone demos have infinite tasks and cannot hand ownership back to it.
# The remaining branch-only switches are covered without being listed, and
# adding them would be wrong:
#   * HWDEMO_KV_EN owns no peripheral that sleep quiesces.
ifneq ($(filter y,$(HWDEMO_AUDIO_ES8375_EN) $(APP_MP3_HEADLESS_EN) $(HWDEMO_SC7A20H_EN) $(HWDEMO_EXTFLASH_EN) $(HWDEMO_LVGL_PHOTO_LFS_EN) $(HWDEMO_LCD_EN) $(APP_BOOT_SPLASH_EN) $(HWDEMO_BATTERY_ADC_EN) $(HWDEMO_GNSS_EN) $(APP_RECORD_CARD_EN) $(APP_XIAOZHI_EN) $(APP_POMODORO_EN) $(APP_QUIZ_EN) $(APP_TETRIS_EN) $(APP_AI_AGENT_MONITOR_EN)),)
$(error HWDEMO_SLEEP_EN requires exclusive peripheral ownership; disable other peripheral demos)
endif

# Peripheral quiesce switches (1 = switch the peripheral off before sleeping).
# They are make variables so a current measurement can A/B one peripheral with
# one build.bat argument, and they always reach the C code as -D so the default
# is defined in exactly one place.
DEMO_SLEEP_OFF_AUDIO    ?= 1
DEMO_SLEEP_OFF_GSENSOR  ?= 1
DEMO_SLEEP_OFF_EXTFLASH ?= 1
DEMO_SLEEP_OFF_LCD      ?= 1
DEMO_SLEEP_OFF_BAT_ADC  ?= 1
# The 3.3 V rail is cut by default; pass =0 to keep it powered. Cutting it
# also drops whatever else sits on it (e.g. an AT-port level shifter).
DEMO_SLEEP_OFF_RAIL3V3  ?= 1
# AON_3V3 / LDOAON33_EN (L_GPIO_25 / pad 106) is the upstream 3.3 V LDO enable.
# Its board mapping and the AT-port impact are not verified yet, so keep it
# powered by default. This is only the boot default now: AT+SLPAON=<0|1> flips
# the run-time lever without a rebuild (restored on wake / cancel).
DEMO_SLEEP_OFF_LDO33    ?= 1
# CON300 has no panel-detect pin and the LCD API only writes (no read-ID), so
# a missing QSPI panel cannot be sensed reliably. Declare the board instead:
# =0 drops the LCD bit from the default mask and skips every LCD exercise and
# quiesce action (PWM, backlight/reset GPIO mux included).
DEMO_SLEEP_LCD_PRESENT  ?= 1

CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_sleep/demo_sleep.o
ifeq ($(HWDEMO_ATCMD_EN), y)
ifeq ($(HWDEMO_ATCMD_SLEEP_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_sleep/demo_sleep_at.o
CFLAGS_DEFS += -DDEMO_ATCMD_SLEEP_EN=1
endif
endif
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_sleep/demo_sleep_core.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_sleep/demo_sleep_periph.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_sleep
CFLAGS_DEFS += -DHWDEMO_SLEEP_EN

CFLAGS_DEFS += -DDEMO_SLEEP_OFF_AUDIO=$(DEMO_SLEEP_OFF_AUDIO)
CFLAGS_DEFS += -DDEMO_SLEEP_OFF_GSENSOR=$(DEMO_SLEEP_OFF_GSENSOR)
CFLAGS_DEFS += -DDEMO_SLEEP_OFF_EXTFLASH=$(DEMO_SLEEP_OFF_EXTFLASH)
CFLAGS_DEFS += -DDEMO_SLEEP_OFF_LCD=$(DEMO_SLEEP_OFF_LCD)
CFLAGS_DEFS += -DDEMO_SLEEP_OFF_BAT_ADC=$(DEMO_SLEEP_OFF_BAT_ADC)
CFLAGS_DEFS += -DDEMO_SLEEP_OFF_RAIL3V3=$(DEMO_SLEEP_OFF_RAIL3V3)
CFLAGS_DEFS += -DDEMO_SLEEP_OFF_LDO33=$(DEMO_SLEEP_OFF_LDO33)
CFLAGS_DEFS += -DDEMO_SLEEP_LCD_PRESENT=$(DEMO_SLEEP_LCD_PRESENT)

# The accelerometer is power-managed through its own driver, and those sources
# are otherwise only built by a sensor-using demo. Pull them in here, unless the
# sensor demo already did (never list the same object twice).
ifneq ($(HWDEMO_SC7A20H_EN), y)
ifeq ($(DEMO_SLEEP_OFF_GSENSOR), 1)
CUSTOM_COBJSTEMP += $(USER_DRIVER_DIR)/src/sc7a20h/PAL/sc7a20h.o
CUSTOM_COBJSTEMP += $(USER_DRIVER_DIR)/src/sc7a20h/HAL/sc7a20h_hal_cfg.o
endif
endif

endif

# Start the extflash demo: one entry point, pick one of the two shapes
#   HWDEMO_EXTFLASH_EN=y                          -> raw (erase/write/read/sector RMW)
#   HWDEMO_EXTFLASH_EN=y HWDEMO_EXTFLASH_MODE=fs  -> fs (LittleFS mount/file/directory)
ifeq ($(HWDEMO_EXTFLASH_EN), y)
ifeq ($(filter raw fs,$(HWDEMO_EXTFLASH_MODE)),)
$(error HWDEMO_EXTFLASH_MODE must be raw or fs - got '$(HWDEMO_EXTFLASH_MODE)')
endif
ifeq ($(HWDEMO_EXTFLASH_MODE), fs)
# The fs shape carves a 0x200000 LittleFS window from 0x010000, the same one as the photo library,
# and formats it once if the mount check fails. Enabling both destroys the
# photos at run time, so the build blocks it.
ifeq ($(HWDEMO_LVGL_PHOTO_LFS_EN), y)
$(error HWDEMO_EXTFLASH_MODE=fs and HWDEMO_LVGL_PHOTO_LFS_EN=y mount LittleFS on the same 0x010000 window - use MODE=raw or turn the photo demo off)
endif
CFLAGS_DEFS += -DDEMO_EXTFLASH_MODE_FS
endif
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_extflash/demo_extflash.o
CFLAGS_DEFS += -DHWDEMO_EXTFLASH_EN
endif

# Start the LVGL photo fs demo
ifeq ($(HWDEMO_LVGL_PHOTO_LFS_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_DIR)/demo_lvgl_photo_lfs.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_DIR)/demo_lvgl_photo_lfs_store.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_DIR)/demo_lvgl_photo_lfs_seed.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_DIR)/demo_lvgl_photo_lfs_media.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_DIR)/demo_lvgl_photo_lfs_lvgl_port.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_1_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_2_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_3_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_4_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_5_data.o
ifeq ($(DEMO_LVGL_PHOTO_LFS_ENABLE_GIF),1)
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/baji_gif_seed_5_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/saa_360_360_gif_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/saq_360_360_gif_data.o
endif
ifeq ($(DEMO_LVGL_PHOTO_LFS_ENABLE_JPEG),1)
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_6_360_360_jpg_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_7_360_360_jpg_data.o
CUSTOM_COBJSTEMP += $(DEMO_LVGL_PHOTO_LFS_ASSET_DIR)/landscape_8_360_360_jpg_data.o
endif
CFLAGS_INC += -I $(DEMO_LVGL_PHOTO_LFS_DIR)
CFLAGS_DEFS += -DHWDEMO_LVGL_PHOTO_LFS_EN
CFLAGS_DEFS += -DDEMO_LVGL_PHOTO_LFS_ENABLE_GIF=$(DEMO_LVGL_PHOTO_LFS_ENABLE_GIF)
CFLAGS_DEFS += -DDEMO_LVGL_PHOTO_LFS_ENABLE_JPEG=$(DEMO_LVGL_PHOTO_LFS_ENABLE_JPEG)
CFLAGS_DEFS += -DDEMO_LVGL_PHOTO_LFS_ENABLE_PNG=$(DEMO_LVGL_PHOTO_LFS_ENABLE_PNG)
CFLAGS_DEFS += -DDEMO_LVGL_PHOTO_LFS_FORCE_RESEED=$(DEMO_LVGL_PHOTO_LFS_FORCE_RESEED)
endif

# Battery/charging display (360x360 GC9B72): the battery service samples and
# runs the state machine first, then LVGL renders it read-only.
# The UI reuses the service snapshot and cannot be enabled alone; it is
# mutually exclusive with other LCD/LVGL demos (it owns the panel).
ifeq ($(HWDEMO_BATTERY_UI_LVGL_EN), y)
ifeq ($(HWDEMO_BATTERY_ADC_EN), n)
$(error HWDEMO_BATTERY_UI_LVGL_EN=y requires HWDEMO_BATTERY_ADC_EN=y)
endif
endif

# Battery voltage sampling demo. All three sources are compiled in; this
# switch only selects the power-on default:
#   vbat (default) = on-chip VBAT channel, fixed 6/32 divider, no external components;
#   aio            = external on-demand divider + ADC internal divider (PIN25 STATUS + PIN96 ADC1);
#   bypass         = the same external branch + ADC BYPASS tap (run time only, AT+BATSRC=bypass).
# HWDEMO_BATTERY_ADC_DIV_NUM/DEN is the divider ratio of the external branch
# (2:1 on the old board / 3:1 after the rework).
ifeq ($(HWDEMO_BATTERY_ADC_EN), y)
CUSTOM_COBJSTEMP += $(BATTERY_SERVICE_DIR_REL)/battery_service.o
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_battery/demo_battery.o
ifeq ($(HWDEMO_ATCMD_EN), y)
ifeq ($(HWDEMO_ATCMD_BAT_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_battery/demo_battery_at.o
CFLAGS_DEFS += -DDEMO_ATCMD_BAT_EN=1
endif
endif
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_battery
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_EN
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_DIV_NUM=$(HWDEMO_BATTERY_ADC_DIV_NUM)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_DIV_DEN=$(HWDEMO_BATTERY_ADC_DIV_DEN)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_WINDOW_MAX_MV=$(HWDEMO_BATTERY_ADC_WINDOW_MAX_MV)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_WINDOW_MIN_MV=$(HWDEMO_BATTERY_ADC_WINDOW_MIN_MV)
ifeq ($(HWDEMO_BATTERY_ADC_SRC), aio)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_SRC_AIO
else
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_SRC_VBAT
endif
ifeq ($(HWDEMO_BATTERY_UI_LVGL_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_battery/demo_battery_ui.o
CFLAGS_DEFS += -DHWDEMO_BATTERY_UI_LVGL_EN
endif
endif

# Start the on-board ES8375 audio demo (MP3 is its own parent switch, not part of this either/or)
ifeq ($(HWDEMO_AUDIO_ES8375_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/demo_audio_es8375.o
ifeq ($(HWDEMO_ATCMD_EN), y)
ifeq ($(HWDEMO_ATCMD_TONE_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_audio_es8375/demo_audio_es8375_at.o
CFLAGS_DEFS += -DDEMO_ATCMD_TONE_EN=1
endif
endif
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_audio_es8375
# .incbin is resolved by the assembler, so paths are relative to the
# assembler's -I list (same reason as for the boot splash above).
CFLAGS += -Wa,-I$(TOP)
ifeq ($(filter $(HWDEMO_AUDIO_MODE),tone record speaker),)
$(error HWDEMO_AUDIO_MODE must be tone, record or speaker, got '$(HWDEMO_AUDIO_MODE)')
endif
ifeq ($(HWDEMO_AUDIO_MODE), record)
CFLAGS_DEFS += -DHWDEMO_AUDIO_MODE_RECORD
endif
ifeq ($(HWDEMO_AUDIO_MODE), speaker)
CFLAGS_DEFS += -DHWDEMO_AUDIO_MODE_SPEAKER
endif
CFLAGS_DEFS += -DHWDEMO_AUDIO_ES8375_EN
endif


ifeq ($(APP_MENU_NEEDED), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/app_menu.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/app_menu_mode.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/app_menu_icons.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_time/app_time.o
endif

# Run the app program


# The bench loop for demo builds: the same AT+SCRSHOT / AT+TOUCH handlers the app
# arm uses, so a demo page can be captured and pressed from the host too. Off by
# default; a product build carries neither the commands nor the injector. The
# handlers come from app/src, which is why the .o is mounted by hand here - the
# demo arm does not compile app/src as a directory.
#
# It needs LVGL: the handlers grab the active screen and push samples into the
# indev queue, so mounting them into a demo with no display (the default demo
# builds one: 64 KB, no LVGL_DIR) is a link error, not a feature.
ifeq ($(LVGL_SCRSHOT_EN), y)
ifneq ($(filter $(LVGL_DIR),$(CUSTOM_SRC_DIRS)),)
$(call need_obj,$(UI_DIR)/ui_scrshot.o)
$(call need_obj,$(UI_DIR)/ui_scrshot_emit.o)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/app_scrshot_at.o
CFLAGS_INC += -I $(UI_DIR)
CFLAGS_DEFS += -DLVGL_SCRSHOT_EN=1
$(warning LVGL_SCRSHOT_EN=y: bench AT+SCRSHOT/AT+TOUCH, no customer AT table)
else
CFLAGS_DEFS += -DLVGL_SCRSHOT_EN=0
$(warning LVGL_SCRSHOT_EN=y ignored: this demo has no LVGL_DIR mounted)
endif
else
CFLAGS_DEFS += -DLVGL_SCRSHOT_EN=0
endif

else ifeq ($(BUILD_MODE), app)

# Settings battery display reuses the same battery service snapshot. Mount the
# service once for drawer Settings builds; the app boot starts its task.
ifeq ($(_APP_SETTINGS_SURFACE_EN),1)
$(call need_obj,$(BATTERY_SERVICE_DIR_REL)/battery_service.o)
CFLAGS_DEFS += -DAPP_SETTINGS_BATTERY_EN=1
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_EN
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_DIV_NUM=$(HWDEMO_BATTERY_ADC_DIV_NUM)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_DIV_DEN=$(HWDEMO_BATTERY_ADC_DIV_DEN)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_WINDOW_MAX_MV=$(HWDEMO_BATTERY_ADC_WINDOW_MAX_MV)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_WINDOW_MIN_MV=$(HWDEMO_BATTERY_ADC_WINDOW_MIN_MV)
ifeq ($(HWDEMO_BATTERY_ADC_SRC), aio)
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_SRC_AIO
else
CFLAGS_DEFS += -DHWDEMO_BATTERY_ADC_SRC_VBAT
endif
endif

# .incbin is resolved by the assembler against this list, so every asset path in
# app/src can be repository-relative (the demo arm does the same per block).
CFLAGS += -Wa,-I$(TOP)
CUSTOM_SRC_DIRS += 		$(APP_DIR)/src \
						$(APP_DIR)/src/common \
						$(LVGL_DIR) \
						$(GSENSOR_DIR)

# 128x128 drawer icons are generated C, not part of the common directory's
# wildcard. Mount only the icons whose app is enabled and only when the bitmap
# drawer is effective; map, demo and legacy-symbol builds link none of them.
ifeq ($(_APP_MENU_ICON_BITMAP_EFFECTIVE),1)
CFLAGS_INC += -I $(APP_DIR)/src/common/menu_icons
$(if $(filter y,$(APP_WATCHFACE_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_watch.o))
$(if $(filter y,$(APP_BAJI_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_album.o))
$(if $(filter y,$(APP_RECORD_CARD_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_recorder.o))
$(if $(filter y,$(APP_ATTITUDE_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_gsensor.o))
$(if $(filter y,$(APP_LOCATION_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_gnss.o))
$(if $(filter 1,$(_APP_SETTINGS_SURFACE_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_settings.o))
$(if $(filter y,$(APP_XIAOZHI_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_ai_robot.o))
$(if $(filter 1,$(_APP_EXPLORE_SURFACE_EN)),$(call need_obj,$(APP_DIR_REL)/src/common/menu_icons/menu_icon_explore.o))
endif

# Product apps live under app/src/app_<slug>/ - a subdirectory, so the app/src
# wildcard above does not pick them up and each app is mounted here explicitly.
# app/src itself only holds user_main.c; app/src/common holds the shell (menu,
# boot seam, AT glue, capture) and the six shipped apps are one directory each.
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_time/app_time.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_attitude/sc7a20h_page.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_attitude/app_attitude.o

# Self-drawn apps (pomodoro, quiz, tetris, ...) draw through the shared widgets
# instead of the generated guider screens. Mounted once for whichever of them is
# on; the app shells bring their own panel and input, so ui_touch/ui_swipe stay
# out of an app build.
ifneq ($(strip $(filter y,$(APP_POMODORO_EN) $(APP_QUIZ_EN) $(APP_TETRIS_EN) $(APP_RECORD_CARD_EN) $(APP_BOOT_SPLASH_EN) $(APP_AI_AGENT_MONITOR_EN))),)
$(call need_dir,$(LVGL_DIR))
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_widgets.o
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_disc.o
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_place.o
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_scrshot.o
CFLAGS_INC += -I $(UI_DIR)
endif

# Pomodoro timer (app/src/app_pomodoro): pure state machine, record store and
# one page. The page takes over the PWRKEY (hold = reset) at first entry.
ifeq ($(APP_POMODORO_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_pomodoro/pomodoro_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_pomodoro/pomodoro_ui_model.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_pomodoro/pomodoro_settings.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_pomodoro/pomodoro_ui.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_pomodoro/pomodoro_store.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_pomodoro/app_pomodoro.o
CFLAGS_INC += -I $(APP_DIR)/src/app_pomodoro
CFLAGS_DEFS += -DAPP_POMODORO_EN
# The store object is always mounted and compiles to two no-ops when this is 0,
# so the page links either way and the record stays a one-line decision.
CFLAGS_DEFS += -DPOMODORO_PERSIST=$(if $(filter y,$(APP_POMODORO_PERSIST)),1,0)
# Bench acceptance build: 1/1/1 minutes + autostart. Loud on purpose - an image
# that starts counting by itself must never be mistaken for a product build.
CFLAGS_DEFS += -DPOMODORO_BENCH=$(if $(filter y,$(APP_POMODORO_BENCH)),1,0)
$(if $(filter y,$(APP_POMODORO_BENCH)),$(warning APP_POMODORO_BENCH=y: 1-minute phases and autostart, bench only))
endif

# "One question a day" (app/src/app_quiz): pure core + page + its own Chinese
# subset font. The record lives in the named customer NVM file "quiz.cfg", not
# the 512 B reserved window, so it needs no ownership rule of its own.
ifeq ($(APP_QUIZ_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_quiz/quiz_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_quiz/quiz_ui.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_quiz/app_quiz.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_quiz/quiz_font.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_quiz/ui_font_zh16.o
CFLAGS_INC += -I $(APP_DIR)/src/app_quiz
CFLAGS_DEFS += -DAPP_QUIZ_EN
endif

# Generated app page (.agents/tools/product/new_page.py). Off by default; owns the panel.
ifeq ($(APP_AI_AGENT_MONITOR_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_ai_agent_monitor/ai_agent_monitor_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_ai_agent_monitor/ai_agent_monitor_wire.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_ai_agent_monitor/ai_agent_monitor_usbcom.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_ai_agent_monitor/ai_agent_monitor_ui.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_ai_agent_monitor/app_ai_agent_monitor.o
CFLAGS_INC += -I $(APP_DIR)/src/app_ai_agent_monitor
CFLAGS_DEFS += -DAPP_AI_AGENT_MONITOR_EN
endif

# Board map home surface (app/src/common/board_map): not an app row. Compile it
# when it is the default/only home or when dual-home mode keeps both homes.
ifeq ($(_APP_MENU_MAP_COMPILED),1)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/board_map/board_map_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/board_map/board_map_table.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/board_map/board_map_page.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/board_map/board_map_home.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/board_map/board_map_img.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/board_map/board_map_img_blob.o
CFLAGS_INC += -I $(APP_DIR)/src/common/board_map
# .incbin resolves against the assembler's own -I list, not the compiler cwd.
CFLAGS += -Wa,-I$(TOP)
endif

# Falling-block game (app/src/app_tetris): pure rules + one custom-drawn board.
# The board is one object, so it costs no more LVGL heap than a label.
ifeq ($(APP_TETRIS_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_tetris/tetris_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_tetris/tetris_ui.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_tetris/app_tetris.o
CFLAGS_INC += -I $(APP_DIR)/src/app_tetris
CFLAGS_DEFS += -DAPP_TETRIS_EN
endif

# Record card (app/src/app_record_card): ES8375 capture, a 10 s PSRAM PCM path
# and, with APP_RECORD_CARD_OPUS_EN, a single-slot Opus file in the internal fs.
ifeq ($(APP_RECORD_CARD_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_record_card/record_card_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_record_card/record_card_service.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_record_card/record_card_ui_model.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_record_card/record_card_ui.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_record_card/app_record_card.o
CFLAGS_INC += -I $(APP_DIR)/src/app_record_card
CFLAGS_DEFS += -DAPP_RECORD_CARD_EN
ifeq ($(APP_RECORD_CARD_OPUS_EN), y)
CFLAGS_DEFS += -DAPP_RECORD_CARD_OPUS_EN
BUILD_THPART_OPUS_ENABLE := y
endif
endif

# Boot splash (app/src/app_boot_splash): the asset plays on the raw panel before
# LVGL takes it - user_main calls boot_splash_play_asset(). It never registers a
# menu cell. GIF decodes through the VPU; static frames are pre-built 360x360 RGB565.
# `-Wa,-I$(TOP)` is required: .incbin is resolved by the assembler against its
# own -I list, not the compiler cwd (rules/Makefile runs the sub-make from
# $(TOP)/rules; without this flag the build fails with
# "Error: file not found: examples/...").
ifeq ($(APP_BOOT_SPLASH_EN), y)
CUSTOM_COBJSTEMP += $(APP_BOOT_SPLASH_DIR)/boot_splash.o
CUSTOM_COBJSTEMP += $(APP_BOOT_SPLASH_DIR)/boot_splash_panel.o
CUSTOM_COBJSTEMP += $(APP_BOOT_SPLASH_DIR)/boot_splash_asset.o
# app_boot_splash: the boot asset only; it never registers a menu row.
CFLAGS_INC += -I $(APP_BOOT_SPLASH_DIR)
CFLAGS_DEFS += -DAPP_BOOT_SPLASH_EN
CFLAGS_DEFS += -DBOOT_ASSET_TAG='"$(BOOT_ASSET_TAG)"'
CFLAGS += -Wa,-I$(TOP)
ifeq ($(APP_BOOT_SPLASH_SHOT_EN), y)
# The splash can photograph itself: it feeds the shot encoder from its own write
# path and emits the frame on the boot log, which is the only way a page with no
# LVGL tree gets a device frame. Off by default - it costs about 105 KB of log
# lines during boot.
CUSTOM_COBJSTEMP += $(UI_DIR)/ui_scrshot.o
CFLAGS_DEFS += -DBOOT_SPLASH_SHOT_EN
# 2 is the size the other device frames use; 1 asks for a full frame.
ifneq ($(strip $(BOOT_SPLASH_SHOT_SCALE)),)
CFLAGS_DEFS += -DBOOT_SPLASH_SHOT_SCALE=$(BOOT_SPLASH_SHOT_SCALE)
endif
endif
ifeq ($(APP_BOOT_SPLASH_MODE), static)
CFLAGS_DEFS += -DBOOT_SPLASH_MODE_STATIC
else ifeq ($(APP_BOOT_SPLASH_MODE), gif)
CUSTOM_COBJSTEMP += $(APP_BOOT_SPLASH_DIR)/boot_splash_gif.o
else
$(error APP_BOOT_SPLASH_MODE must be gif or static)
endif
ifneq ($(strip $(BOOT_SPLASH_ASSET)),)
CFLAGS_DEFS += -DBOOT_SPLASH_ASSET='"$(BOOT_SPLASH_ASSET)"'
endif
endif

# Xiaozhi (app/src/app_xiaozhi): the voice assistant. It keeps the demo's thread
# name and topology - the app entry calls liot_audio_es8375_demo_thread(), which
# creates the same 32 KB "xiaozhi_main" task - but it no longer calls lvgl_init()
# (the shell owns the panel) and it claims the codec at entry (app_owner).
ifeq ($(APP_XIAOZHI_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_main.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_identity.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_network.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_ota.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_ws.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_audio_probe.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_opus_probe.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_capture.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_ui.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/src/xiaozhi_portrait_gif.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_xiaozhi/app_xiaozhi.o
$(call need_dir,$(LVGL_DIR))
$(call need_dir,$(GSENSOR_DIR))
CFLAGS_INC += -I $(APP_DIR)/src/app_xiaozhi/inc
CFLAGS_INC += -I $(APP_DIR)/src/app_xiaozhi/src
CFLAGS_DEFS += -DAPP_XIAOZHI_EN
BUILD_THPART_CJSON_ENABLE := y
BUILD_THPART_OPUS_ENABLE := y
endif

# Device-side frame capture for the PC comparison: the flush in lvgl.c hands
# ui_scrshot.c the same pixels it sends to the panel, and AT+SCRSHOT triggers one
# capture (app/src/app_scrshot_at.c). Off by default - a default build has no extra
# AT command, no sampling and byte-identical host baselines.
ifeq ($(LVGL_SCRSHOT_EN), y)
# ui_scrshot.o is already on the list when a page that draws through the shared
# primitives is on: the ui_core block above adds it. The same .o twice is a
# duplicate symbol at link time, not a no-op, so this uses the same guard as the
# keymon block. The emitter is separate: the handler hands it the frame instead
# of writing ~105 KB from the AT task.
$(call need_obj,$(UI_DIR)/ui_scrshot.o)
$(call need_obj,$(UI_DIR)/ui_scrshot_emit.o)
CFLAGS_INC += -I $(UI_DIR)
CFLAGS_DEFS += -DLVGL_SCRSHOT_EN=1
else
CFLAGS_DEFS += -DLVGL_SCRSHOT_EN=0
endif

ifeq ($(HWDEMO_GNSS_EN), y)
CUSTOM_COBJSTEMP += $(DEMO_DIR)/src/demo_gnss/demo_gnss.o
# The GNSS service moved to app/services in stage S4; the .o above is only
# the demo thread now.
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/gnss_service.o
CFLAGS_INC += -I $(DEMO_DIR)/src/demo_gnss
CFLAGS_DEFS += -DHWDEMO_GNSS_EN
endif

# Location app objects. The demo thread that used to drive the page from
# demo/src/demo_location is gone: the page is reached through the menu and the
# services start from app_menu_init().
ifeq ($(APP_LOCATION_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/app_location.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/location_service.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/location_page.o
CUSTOM_COBJSTEMP += $(UI_DIR)/fonts/lv_font_cjk16_simhei.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/location_core_utils.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/gnss_service.o
ifeq ($(APP_GNSS_RAW_FWD_EN), y)
# Temporary bench raw-NMEA forwarder. The location page consumes the same
# service in this image, so it sees real fixes instead of the mock source.
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/gnss_raw_fwd.o
CFLAGS_DEFS += -DAPP_GNSS_RAW_FWD_EN=1
CFLAGS_DEFS += -DAPP_GNSS_RAW_ONLY_EN=1
CFLAGS_DEFS += -DHWDEMO_GNSS_EN
ifeq ($(APP_GNSS_RAW_AT_EN), y)
# Temporary host-to-GNSS AT bridge; opt-in on top of the raw bench build.
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/gnss_raw_at.o
CFLAGS_DEFS += -DAPP_GNSS_RAW_AT_EN=1
endif
ifeq ($(APP_GNSS_RAW_BRIDGE_EN), y)
# Temporary transparent raw bridge on the separate Lierda Uart Port (L_USBCOM).
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_location/gnss_raw_bridge.o
CFLAGS_DEFS += -DAPP_GNSS_RAW_BRIDGE_EN=1
endif
endif
CFLAGS_INC += -I $(APP_DIR)/src/app_location
BUILD_THPART_CJSON_ENABLE := y
endif

# Salary calculator: page + service + its coin sample.
ifeq ($(APP_SALARY_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_salary/app_salary.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_salary/salary_service.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_salary/salary_page.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_salary/salary_coin.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_salary/salary_resources.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_salary/coin_burst_wav.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_salary/salary_core_utils.o
CFLAGS_INC += -I $(APP_DIR)/src/app_salary
CFLAGS_DEFS += -DAPP_SALARY_EN
endif

# Settings system page (common/settings): brightness, volume, battery and About.
ifeq ($(_APP_SETTINGS_SURFACE_EN),1)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/settings/settings_info.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/settings/settings_controls.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/common/settings/settings_page.o
CFLAGS_INC += -I $(APP_DIR)/src/common/settings
endif

# Explore: a drawer-only static QR page (fixed public repository URL).
ifeq ($(_APP_EXPLORE_SURFACE_EN),1)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_explore/app_explore.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_explore/explore_page.o
CFLAGS_INC += -I $(APP_DIR)/src/app_explore
endif

# MP3 engine: mounted by APP_MP3_EN (page + engine) or by APP_SALARY_EN /
# APP_MP3_HEADLESS_EN (engine only - no menu row, no page).
ifeq ($(MP3_ENGINE_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_mp3/mp3_service.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_mp3/demo_mp3_core.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_mp3/demo_mp3_resources.o
CFLAGS_INC += -I $(APP_DIR)/src/app_mp3
CFLAGS_DEFS += -DMP3_ENGINE_EN
BUILD_THPART_MP3_ENABLE := y
ifeq ($(APP_MP3_EN), y)
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_mp3/mp3_page.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_mp3/app_mp3.o
CFLAGS_DEFS += -DAPP_MP3_EN
endif
ifeq ($(HWDEMO_ATCMD_EN), y)
ifeq ($(HWDEMO_ATCMD_MP3_EN), y)
CFLAGS_DEFS += -DDEMO_ATCMD_MP3_EN=1
endif
endif
endif

# Miss: normal builds consume the installed binary SDK.
ifeq ($(APP_MISS_EN),y)
include $(APP_DIR)/src/app_miss/app_miss_options.mk
include $(LIOT_COMPONENT_SDK_DIR)/sdk.mk
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_miss/app_miss.o
CUSTOM_COBJSTEMP += $(APP_DIR_REL)/src/app_miss/miss_platform.o
CFLAGS_INC += -I $(APP_DIR)/src/app_miss
endif

endif

CUSTOM_CSRC = $(foreach dir, $(CUSTOM_SRC_DIRS), $(wildcard $(dir)/*.c))
CUSTOM_COBJSTEMP += $(patsubst $(TOP)/%.c, %.o, $(CUSTOM_CSRC))
CUSTOM_COBJS := $(addprefix $(BUILDDIR)/, $(CUSTOM_COBJSTEMP))

# Protect incremental builds from silently reusing objects made with another
# mode, board, switch set, include path, or custom source list.  The guard is
# deliberately a prerequisite of the normal `build` target: `all` still cleans
# first, while an unchanged `build` remains incremental.
BUILD_INPUT_GUARD_SCRIPT := $(TOP)/.agents/tools/build/build_input_guard.py
BUILD_INPUT_GUARD_TARGET := LSDK_BUILD_INPUT_GUARD
# The Git revision is display metadata. Update its consumers on incremental
# builds without invalidating every object when a commit changes.
BUILD_INPUT_METADATA_DEFS := -DAPP_BUILD_GIT_SHORT=%
BUILD_REVISION_OBJS := $(filter %/app/src/user_main.o %/baji_photo_page.o \
    %/settings_info.o %/demo_lvgl_photo_lfs.o,$(CUSTOM_COBJS))
ifneq ($(BUILD_REVISION_OBJS),)
.PHONY: FORCE_BUILD_REVISION
FORCE_BUILD_REVISION:
$(BUILD_REVISION_OBJS): FORCE_BUILD_REVISION
endif

.PHONY: LSDK_BUILD_INPUT_GUARD
LSDK_BUILD_INPUT_GUARD:
	@$(PYTHON) "$(BUILD_INPUT_GUARD_SCRIPT)" --stamp "$(BUILDDIR)/.lsdk-build-input.json" --build-dir "$(BUILDDIR)"

# .d files are not consumed by this SDK. Always rebuild these tiny units so
# asset/header/flag changes and returning to default cannot reuse stale code.
ifneq ($(filter y,$(APP_BOOT_SPLASH_EN)),)
.PHONY: FORCE_BOOT_ASSET
FORCE_BOOT_ASSET:
$(filter %/boot_splash.o %/boot_splash_panel.o %/boot_splash_asset.o %/boot_splash_gif.o,$(CUSTOM_COBJS)): FORCE_BOOT_ASSET
endif
PP_FILES += $(CUSTOM_COBJS:.o=.pp)

ifeq ($(TOOLCHAIN),GCC)
libusr-y += lib_custom_$(PROJECT).a

.PHONY: FORCE_CUSTOM_ARCHIVE
FORCE_CUSTOM_ARCHIVE:

$(BUILDDIR)/lib/libusr/lib_custom_$(PROJECT).a: $(CUSTOM_COBJS) FORCE_CUSTOM_ARCHIVE
	@mkdir -p $(dir $@)
	$(ECHO) AR $@
	$(Q)rm -f $@
	$(Q)$(AR) -cr $@ $(CUSTOM_COBJS)
endif
