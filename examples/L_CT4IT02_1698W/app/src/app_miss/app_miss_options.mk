# Target app configuration for app_miss. This is independent of how the
# component binaries were built (binary SDK or maintainer source/POC lane).
# Keep every app-visible option here so both lanes cannot drift.

# Optional endpoint overrides. Unset values use the broker defaults in miss_config.h.
ifneq ($(strip $(APP_MISS_BROKER_HOST)),)
CFLAGS_DEFS += -DAPP_MISS_BROKER_HOST='"$(APP_MISS_BROKER_HOST)"'
endif
ifneq ($(strip $(APP_MISS_BROKER_PORT)),)
CFLAGS_DEFS += -DAPP_MISS_BROKER_PORT=$(APP_MISS_BROKER_PORT)
endif
ifneq ($(strip $(APP_MISS_MQTT_USERNAME)),)
CFLAGS_DEFS += -DAPP_MISS_MQTT_USERNAME='"$(APP_MISS_MQTT_USERNAME)"'
endif
ifneq ($(strip $(APP_MISS_MQTT_PASSWORD)),)
CFLAGS_DEFS += -DAPP_MISS_MQTT_PASSWORD='"$(APP_MISS_MQTT_PASSWORD)"'
endif
ifneq ($(strip $(APP_MISS_DEVICE_ID)),)
CFLAGS_DEFS += -DAPP_MISS_DEVICE_ID='"$(APP_MISS_DEVICE_ID)"'
endif
ifneq ($(strip $(APP_MISS_RELATIONSHIP_START_EPOCH)),)
CFLAGS_DEFS += -DAPP_MISS_RELATIONSHIP_START_EPOCH=$(APP_MISS_RELATIONSHIP_START_EPOCH)ULL
endif
