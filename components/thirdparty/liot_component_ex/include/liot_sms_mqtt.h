/**
 * @file liot_sms_mqtt.h
 * @brief Small-message service over MQTT (Short Message Service over MQTT).
 *
 * This component carries small, latency-tolerant JSON messages between two
 * paired devices. It is not a carrier SMS stack, not an audio/streaming
 * transport and not a shared MQTT session layer.
 *
 * Build switch: LIOT_SMS_MQTT_ENABLE (default 0). When 0 the component is not
 * compiled and adds no objects, symbols, tasks or heap.
 */

#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "liot_error.h"

#ifdef __cplusplus
extern "C" {
#endif

#define LIOT_SMS_MQTT_VERSION_MAJOR 0
#define LIOT_SMS_MQTT_VERSION_MINOR 2
#define LIOT_SMS_MQTT_VERSION_PATCH 0

/* Used when cfg.keepalive_s is zero; applications may configure a lane value. */
#define LIOT_SMS_MQTT_DEFAULT_KEEPALIVE_S 60U
#define LIOT_SMS_MQTT_GID_MAX 16
#define LIOT_SMS_MQTT_DEVICE_ID_MAX 12
#define LIOT_SMS_MQTT_PEER_NAME_MAX 16
#define LIOT_SMS_MQTT_PAYLOAD_MAX 256
#define LIOT_SMS_MQTT_SECRET_LEN 32
#define LIOT_SMS_MQTT_BODY_MAX 70

typedef struct liot_sms_mqtt liot_sms_mqtt_t;
#ifndef LIOT_CLOUD_MQTT_SESSION_TYPE_DEFINED
#define LIOT_CLOUD_MQTT_SESSION_TYPE_DEFINED 1
typedef struct liot_cloud_mqtt_session liot_cloud_mqtt_session_t;
#endif

typedef enum {
    LIOT_SMS_STATE_IDLE = 0,
    LIOT_SMS_STATE_CONNECTING,
    LIOT_SMS_STATE_READY,
    LIOT_SMS_STATE_OFFLINE,
    LIOT_SMS_STATE_ERROR,
} liot_sms_state_t;

/** Borrowed during the callback only; body may be NULL when body_len is 0. */
typedef struct {
    const char *type;
    const char *from;
    const uint8_t *body;
    size_t body_len;
    uint32_t ts;
} liot_sms_message_t;

typedef enum {
    LIOT_SMS_GENDER_UNSPECIFIED = 0,
    LIOT_SMS_GENDER_FEMALE,
    LIOT_SMS_GENDER_MALE,
} liot_sms_gender_t;

typedef enum {
    LIOT_SMS_CLOCK_UNKNOWN = 0,
    LIOT_SMS_CLOCK_VALID,
    LIOT_SMS_CLOCK_UNCALIBRATED, /* local epoch is unset/invalid */
} liot_sms_clock_state_t;

/* Presence judgments for the current paired/expected peer. Only ONLINE and
 * DND are affirmative; all other states must not be rendered as online. */
typedef enum {
    LIOT_SMS_PEER_STATUS_WAITING = 0, /* no sample from the current peer */
    LIOT_SMS_PEER_STATUS_LOCAL_DISCONNECTED, /* local SMS link is not ready */
    LIOT_SMS_PEER_STATUS_OFFLINE, /* fresh sample explicitly says offline */
    LIOT_SMS_PEER_STATUS_STALE, /* sample older than refresh + keepalive */
    LIOT_SMS_PEER_STATUS_FUTURE, /* sample ts is ahead of local clock */
    LIOT_SMS_PEER_STATUS_CLOCK_UNCALIBRATED, /* local clock cannot judge ts */
    LIOT_SMS_PEER_STATUS_DND, /* fresh online sample with DND active */
    LIOT_SMS_PEER_STATUS_ONLINE, /* fresh online sample */
} liot_sms_peer_status_t;

typedef struct {
    bool valid;
    bool online; /* true only for a fresh ONLINE/DND sample */
    bool stale; /* ts older than the presence refresh period plus keepalive */
    bool battery_valid; /* false when a v1 peer omitted the optional battery */
    uint8_t battery;
    bool dnd;
    uint32_t ts;
    bool name_valid;
    char name[LIOT_SMS_MQTT_PEER_NAME_MAX + 1];
    bool gender_valid;
    liot_sms_gender_t gender;
    /* Annotations for the accepted sample. name/gender are the last known
     * profile from a fresh current-peer sample and survive offline/stale. */
    liot_sms_peer_status_t status;
    liot_sms_clock_state_t clock_state;
    bool source_valid;
    char source[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1];
    uint32_t pairing_generation;
} liot_sms_peer_presence_t;

typedef enum {
    LIOT_SMS_RESULT_DELIVERED = 0,
    LIOT_SMS_RESULT_REMOTE_TIMEOUT,
    LIOT_SMS_RESULT_LOCAL_FAILED,
    LIOT_SMS_RESULT_RETRYING,
    /* Terminal: at least one native publish was attempted, delivery unknown. */
    LIOT_SMS_RESULT_UNCONFIRMED,
} liot_sms_result_t;

typedef struct {
    uint32_t accepted;
    uint32_t sig_attempts;
    uint32_t sig_native_failures;
    uint32_t delivered;
    uint32_t unconfirmed;
    uint32_t local_failed;
    uint32_t ack_attempts;
    uint32_t ack_native_failures;
    uint32_t ack_expired;
    uint32_t ack_outbox_drops;
    uint32_t ack_coalesced;
    uint32_t ack_late;
    uint32_t ack_rejected;
    uint32_t ingress_invalid_drops;
    uint32_t ingress_queue_drops;
    uint32_t ingress_deferred_drops;
    uint32_t ingress_lock_drops;
    uint32_t ack_overflow_drops;
    uint32_t informational_ignored;
    uint8_t pending;
    uint8_t pending_peak;
    uint8_t ack_outbox;
    uint8_t ack_outbox_peak;
    uint8_t ack_overflow;
    uint8_t ack_overflow_peak;
} liot_sms_mqtt_stats_t;

typedef void (*liot_sms_message_cb_t)(const liot_sms_message_t *message,
                                     void *user_ctx);
typedef void (*liot_sms_ack_cb_t)(int msg_id, bool ok, void *user_ctx);
/** RETRYING is progress; DELIVERED/LOCAL_FAILED/UNCONFIRMED are terminal.
 * REMOTE_TIMEOUT is retained for source compatibility and is no longer emitted. */
typedef void (*liot_sms_result_cb_t)(int msg_id, liot_sms_result_t result,
                                     void *user_ctx);
typedef void (*liot_sms_state_cb_t)(liot_sms_state_t state, void *user_ctx);

typedef struct {
    const char *host;
    uint16_t port;
    const char *client_id; /**< Stable, unique MQTT identity for this session. */
    const char *username;
    const char *password;
    const char *gid;       /**< 1..16 chars, relationship id */
    const char *device_id; /**< 1..12 chars */
    /** Optional expected member device id. NULL keeps unspecified-peer
     * behavior (any valid non-self member token is accepted). */
    const char *peer_id;
    /** Optional caller tag copied to accepted peer samples. */
    uint32_t pairing_generation;
    const char *display_name; /**< Optional 1..16 ASCII display name. */
    liot_sms_gender_t gender; /**< Optional display gender. */
    uint16_t keepalive_s;
    bool auto_reconnect;
    /* Optional borrowed Album owner. The caller holds the lease until this
     * SMS object is fully closed; NULL preserves standalone transport mode. */
    liot_cloud_mqtt_session_t *shared_session;
    liot_sms_message_cb_t on_message;
    liot_sms_ack_cb_t on_ack;
    liot_sms_state_cb_t on_state;
    void *user_ctx;
    liot_sms_result_cb_t on_result; /**< Detailed result; replaces on_ack if set. */
    /** Republish member presence at short intervals after subscriptions become
     *  ready. This covers brokers without retained-message support where a
     *  late peer subscription would otherwise miss the first presence. */
    bool presence_resend_after_subscribe;
} liot_sms_mqtt_cfg_t;

/**
 * Open copies every string in cfg. Callbacks run on the component worker and
 * must not block; calling stop/close from a callback is invalid.
 */
liot_err_t liot_sms_mqtt_open(const liot_sms_mqtt_cfg_t *cfg,
                              liot_sms_mqtt_t **out);
liot_err_t liot_sms_mqtt_start(liot_sms_mqtt_t *sms);
liot_err_t liot_sms_mqtt_stop(liot_sms_mqtt_t *sms);
void liot_sms_mqtt_close(liot_sms_mqtt_t *sms);

/** Queue a signed signal (up to eight). A successful return only reserves a
 * task, with a 60 s lifetime starting here and at most three publish calls.
 * A native call in progress can delay retirement by its remaining wait.
 * Contention/full capacity returns NOT_READY without accepting a task.
 * Legacy on_ack fires once at retirement; only delivery maps to true.
 * body is binary and limited to BODY_MAX. */
liot_err_t liot_sms_mqtt_send(liot_sms_mqtt_t *sms, const char *type,
                              const void *body, size_t len, int *msg_id);
/** Expedite an active attempted signal with its original payload/msg_id/n.
 * Never resets the 60 s lifetime or three-call budget. Retired/exhausted tasks
 * return INVALID_STATE. An ACK may retire it before the worker handles retry. */
liot_err_t liot_sms_mqtt_retry(liot_sms_mqtt_t *sms, int msg_id);
liot_err_t liot_sms_mqtt_set_presence(liot_sms_mqtt_t *sms, bool online,
                                      uint8_t battery, bool dnd);
/** Normalize a display name by trimming outer spaces; false when empty or
 * outside the 16-byte display whitelist. out is cleared on failure. */
bool liot_sms_mqtt_peer_name_normalize(const char *name, char *out,
                                       size_t out_size);
/** Update the retained member display name; an empty name clears it. */
liot_err_t liot_sms_mqtt_set_display_name(liot_sms_mqtt_t *sms,
                                          const char *name);
/** Update the retained member display gender. */
liot_err_t liot_sms_mqtt_set_gender(liot_sms_mqtt_t *sms,
                                    liot_sms_gender_t gender);
/** A different secret requires stop first; the same secret is idempotent. */
liot_err_t liot_sms_mqtt_set_secret(
    liot_sms_mqtt_t *sms, const uint8_t secret[LIOT_SMS_MQTT_SECRET_LEN]);
/** Counters survive stop/start; occupancy is cleared by stop. */
liot_err_t liot_sms_mqtt_get_stats(const liot_sms_mqtt_t *sms,
                                   liot_sms_mqtt_stats_t *out);
liot_err_t liot_sms_mqtt_peer_presence(const liot_sms_mqtt_t *sms,
                                       liot_sms_peer_presence_t *out);
liot_sms_state_t liot_sms_mqtt_state(const liot_sms_mqtt_t *sms);

#ifdef __cplusplus
}
#endif
