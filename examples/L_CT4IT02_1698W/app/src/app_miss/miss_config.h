#pragma once

/* Build-time endpoint provisioning for app_miss. Default to the same test
 * broker used by the source Miss validation so a normal target build enters
 * the real pairing flow instead of the network-free preview. All values stay
 * overridable with -D; no credentials are committed here. */
#ifndef APP_MISS_BROKER_HOST
#define APP_MISS_BROKER_HOST "mqtt://39.100.94.55"
#endif

#ifndef APP_MISS_BROKER_PORT
#define APP_MISS_BROKER_PORT 51883U
#endif

#ifndef APP_MISS_MQTT_USERNAME
#define APP_MISS_MQTT_USERNAME ""
#endif

#ifndef APP_MISS_MQTT_PASSWORD
#define APP_MISS_MQTT_PASSWORD ""
#endif

#ifndef APP_MISS_DEVICE_ID
#define APP_MISS_DEVICE_ID "AUTO"
#endif

#ifndef APP_MISS_RELATIONSHIP_START_EPOCH
#define APP_MISS_RELATIONSHIP_START_EPOCH 0ULL
#endif
