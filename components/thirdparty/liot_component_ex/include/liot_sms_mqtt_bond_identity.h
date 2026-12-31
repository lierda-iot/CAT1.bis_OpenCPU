#pragma once

/* Portable Bond device identity encoding and resolution.
 *
 * The component owns the IMEI/MAC -> device-id algorithm and client-id
 * construction. A platform only supplies its hardware identity through the
 * callback used by liot_sms_mqtt_bond_identity_resolve(); no platform header
 * is included here. */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "liot_error.h"
#include "liot_sms_mqtt.h"

#ifdef __cplusplus
extern "C" {
#endif

#define LIOT_SMS_MQTT_BOND_IDENTITY_AUTO "AUTO"
#define LIOT_SMS_MQTT_BOND_IDENTITY_DEVICE_ID_LEN 11U
#define LIOT_SMS_MQTT_BOND_IDENTITY_CLIENT_ID_CAP \
    (5U + LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U)

#if LIOT_SMS_MQTT_DEVICE_ID_MAX < LIOT_SMS_MQTT_BOND_IDENTITY_DEVICE_ID_LEN
#error "Bond device identity needs at least 11-byte device ids"
#endif

/* Writes a hardware-derived 11-character device id into out, or clears out[0]
 * and returns false. Implementations normally call one of the two encoders
 * below with the platform IMEI or factory MAC. */
typedef bool (*liot_bond_identity_hardware_fn)(
    char out[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U], void *ctx);

/* Each encoder writes exactly 11 uppercase Base36 [0-9A-Z] characters plus NUL
 * to out[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1], or clears out[0] and returns false. */
bool liot_sms_mqtt_bond_identity_device_id_from_imei(
    const char *imei, char out[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U]);
bool liot_sms_mqtt_bond_identity_device_id_from_mac(
    const uint8_t mac[6], char out[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U]);

/* Resolve the active identity once per caller. configured_id is an explicit
 * device id or LIOT_SMS_MQTT_BOND_IDENTITY_AUTO; empty/invalid ids fail closed.
 * AUTO calls hardware_id; NULL or false hardware resolution returns NOT_READY.
 * On success device_id is the 11-char id and client_id is "miss_" + device_id.
 * On failure both outputs are cleared. No heap, no logs, no raw hardware id in
 * outputs. */
liot_err_t liot_sms_mqtt_bond_identity_resolve(
    const char *configured_id,
    liot_bond_identity_hardware_fn hardware_id,
    void *hardware_ctx,
    char device_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U],
    char client_id[LIOT_SMS_MQTT_BOND_IDENTITY_CLIENT_ID_CAP]);

#ifdef __cplusplus
}
#endif
