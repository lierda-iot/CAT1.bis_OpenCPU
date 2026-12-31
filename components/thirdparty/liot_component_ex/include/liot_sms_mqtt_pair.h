#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "liot_sms_mqtt.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct liot_sms_mqtt_pair_session liot_sms_mqtt_pair_session_t;
#ifndef LIOT_CLOUD_MQTT_SESSION_TYPE_DEFINED
#define LIOT_CLOUD_MQTT_SESSION_TYPE_DEFINED 1
typedef struct liot_cloud_mqtt_session liot_cloud_mqtt_session_t;
#endif

#define LIOT_SMS_MQTT_PAIR_CODE_LEN 6U
#define LIOT_SMS_MQTT_PAIR_LOCKOUT_SECONDS 600U

typedef enum {
    LIOT_SMS_PAIR_IDLE = 0,
    LIOT_SMS_PAIR_CONNECTING,
    LIOT_SMS_PAIR_OFFER_READY,
    LIOT_SMS_PAIR_WAITING_OFFER,
    LIOT_SMS_PAIR_JOIN_SENT,
    LIOT_SMS_PAIR_AWAIT_CONFIRM,
    LIOT_SMS_PAIR_COMPLETE,
    LIOT_SMS_PAIR_FAILED,
    LIOT_SMS_PAIR_LOCKED,
} liot_sms_pair_state_t;

typedef struct {
    liot_sms_pair_state_t state;
    liot_err_t status;
    char code[LIOT_SMS_MQTT_PAIR_CODE_LEN + 1U];
    char gid[LIOT_SMS_MQTT_GID_MAX + 1];
    char peer_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1];
    uint8_t secret[LIOT_SMS_MQTT_SECRET_LEN]; /* valid only for COMPLETE */
    uint32_t offer_ts;
    bool code_valid; /* The joiner authenticated/decrypted an offer this session. */
    bool bad_code;   /* Invalid pairing code, distinct from transport/timeout errors. */
    bool expired;    /* Pairing TTL elapsed; transport or clock readiness failures are false. */
} liot_sms_mqtt_pair_event_t;

typedef void (*liot_sms_mqtt_pair_cb_t)(
    const liot_sms_mqtt_pair_event_t *event, void *user_ctx);

typedef struct {
    const char *host;
    uint16_t port;
    const char *client_id;
    const char *username;
    const char *password;
    const char *device_id;
    bool auto_reconnect;
    /* Optional borrowed Album owner; caller keeps its lease through close. */
    liot_cloud_mqtt_session_t *shared_session;
    liot_sms_mqtt_pair_cb_t on_event;
    void *user_ctx;
} liot_sms_mqtt_pair_cfg_t;

/* Pair sessions own a temporary MQTT connection. Stop/close from on_event is
 * invalid; copy the COMPLETE secret before returning from the callback. */
liot_err_t liot_sms_mqtt_pair_open(const liot_sms_mqtt_pair_cfg_t *cfg,
                                   liot_sms_mqtt_pair_session_t **out);
liot_err_t liot_sms_mqtt_pair_start(liot_sms_mqtt_pair_session_t *pair);
liot_err_t liot_sms_mqtt_pair_offer(liot_sms_mqtt_pair_session_t *pair);
liot_err_t liot_sms_mqtt_pair_join(
    liot_sms_mqtt_pair_session_t *pair,
    const char code[LIOT_SMS_MQTT_PAIR_CODE_LEN + 1U]);
liot_err_t liot_sms_mqtt_pair_confirm(liot_sms_mqtt_pair_session_t *pair,
                                      bool accept);
liot_err_t liot_sms_mqtt_pair_stop(liot_sms_mqtt_pair_session_t *pair);
void liot_sms_mqtt_pair_close(liot_sms_mqtt_pair_session_t *pair);

#ifdef __cplusplus
}
#endif
