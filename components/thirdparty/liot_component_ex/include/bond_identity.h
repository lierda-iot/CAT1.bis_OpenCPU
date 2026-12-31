#pragma once

/* EC718/platform Bond identity port compatibility API.
 *
 * The encoding/resolution algorithm lives in the component's
 * liot_sms_mqtt_bond_identity.c; this port header keeps the legacy symbols for
 * the app adapter and tests while the platform port supplies the hardware
 * lookup (EC718 IMEI or ESP32 MAC). */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "liot_error.h"
#include "liot_sms_mqtt.h"
#include "liot_sms_mqtt_bond_identity.h"

#define BOND_IDENTITY_AUTO LIOT_SMS_MQTT_BOND_IDENTITY_AUTO
#define BOND_IDENTITY_DEVICE_ID_LEN LIOT_SMS_MQTT_BOND_IDENTITY_DEVICE_ID_LEN
#define BOND_IDENTITY_CLIENT_ID_CAP LIOT_SMS_MQTT_BOND_IDENTITY_CLIENT_ID_CAP

/* Each wrapper forwards to the component encoder. */
bool bond_identity_device_id_from_imei(
    const char *imei, char out[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U]);
bool bond_identity_device_id_from_mac(
    const uint8_t mac[6], char out[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U]);

/* Resolve using the platform hardware identity. Configured id / AUTO and
 * fail-closed semantics match liot_sms_mqtt_bond_identity_resolve(). */
liot_err_t bond_identity_resolve(
    const char *configured_id,
    char device_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U],
    char client_id[BOND_IDENTITY_CLIENT_ID_CAP]);
