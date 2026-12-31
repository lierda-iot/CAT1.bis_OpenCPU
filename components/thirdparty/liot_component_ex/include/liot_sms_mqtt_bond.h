#pragma once

/* Miss bond core: runtime, policy and storage/callback seams.
 *
 * This header is component-owned. The LVGL page/icon/strings stay in the
 * application lane; the storage and Album-lease adapters are injected by the
 * application so EC718 (NVM) and ESP32 (NVS) can share this runtime. */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "liot_sms_mqtt.h"
#include "liot_sms_mqtt_pair.h"

typedef struct app_bond_runtime liot_bond_t;

typedef enum {
    LIOT_BOND_EVENT_LINK = 0,
    LIOT_BOND_EVENT_PAIR,
    LIOT_BOND_EVENT_QUEUED,
    LIOT_BOND_EVENT_DELIVERED,
    LIOT_BOND_EVENT_PENDING, /* TIMEOUT: retired/unconfirmed; NOT_READY: active. */
    LIOT_BOND_EVENT_RECEIVED,
    LIOT_BOND_EVENT_RATE_LIMIT,
    LIOT_BOND_EVENT_ERROR,
} liot_bond_event_id_t;

typedef struct {
    liot_bond_event_id_t id;
    liot_err_t status;
    liot_sms_state_t link_state;
    liot_sms_pair_state_t pair_state;
    int msg_id;
    uint32_t generation; /* Send notifications are hints; query the snapshot. */
    uint32_t retry_after_ms;
    const char *type;
    const char *from;
    const uint8_t *body;
    size_t body_len;
    bool vibrate;
    bool pair_code_rejected;
    bool pair_code_expired;
    bool dnd;
    bool dnd_summary;
    bool offline_replay;
    uint16_t unread_count;
    uint16_t missed_count;
    char code[7];
    char gid[LIOT_SMS_MQTT_GID_MAX + 1];
    char peer_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1];
} liot_bond_event_t;

typedef void (*liot_bond_event_cb_t)(const liot_bond_event_t *event,
                                      void *user_ctx);

typedef struct {
    bool paired;
    char gid[LIOT_SMS_MQTT_GID_MAX + 1];
    char peer_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1];
    uint8_t secret[LIOT_SMS_MQTT_SECRET_LEN];
    uint64_t dnd_until_epoch;
    uint16_t unread_count;
    uint16_t missed_count;
} liot_sms_mqtt_bond_store_record_t;

/* Application-owned persistence. EC718 uses liot_nv, ESP32 uses NVS; the
 * component never calls a platform storage API directly. clear_pair commits
 * only the unpaired main record: clear credentials/counts and preserve DND.
 * The runtime owns the separate lockout cleanup after that commit. */
typedef struct {
    liot_err_t (*load)(const char *device_id,
                       liot_sms_mqtt_bond_store_record_t *out);
    liot_err_t (*save)(const char *device_id,
                       const liot_sms_mqtt_bond_store_record_t *record);
    liot_err_t (*pair_lock_load)(const char *device_id,
                                 uint8_t *bad_attempts,
                                 uint64_t *lock_until_epoch);
    liot_err_t (*pair_lock_save)(const char *device_id,
                                 uint8_t bad_attempts,
                                 uint64_t lock_until_epoch);
    liot_err_t (*clear_pair)(const char *device_id);
    liot_err_t (*voice_replay_contains)(const char *device_id,
                                        const char *peer_id,
                                        uint32_t clip_id, bool *out);
} liot_sms_mqtt_bond_store_ops_t;

typedef struct {
    const char *broker_host;
    uint16_t broker_port;
    const char *client_id;
    const char *username;
    const char *password;
    const char *device_id;
    const char *display_name; /**< Optional own 1..16 ASCII display name. */
    liot_sms_gender_t gender; /**< Optional own display gender. */
    /* Required: application-owned persistence. */
    const liot_sms_mqtt_bond_store_ops_t *store_ops;
    /* Optional Album MQTT lease. Ownership transfers to runtime on success. */
    liot_cloud_mqtt_session_t *shared_session;
    /* Optional release hook; the component does not include the Album header. */
    void (*release_shared_session)(liot_cloud_mqtt_session_t *session);
    bool auto_reconnect;
    liot_bond_event_cb_t on_event;
    void *user_ctx;
} liot_bond_cfg_t;

typedef struct {
    bool paired;
    char peer_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1];
    liot_sms_state_t link_state;
    liot_sms_pair_state_t pair_state;
    bool dnd;
    uint16_t unread_count;
    uint16_t missed_count;
    uint32_t dnd_remaining_sec;
    bool peer_name_valid;
    char peer_name[LIOT_SMS_MQTT_PEER_NAME_MAX + 1];
    bool peer_gender_valid;
    liot_sms_gender_t peer_gender;
    /* Presence annotations from the current paired peer. Only ONLINE/DND
     * are affirmative; WAITING covers no accepted sample yet. */
    bool peer_presence_valid;
    liot_sms_peer_status_t peer_status;
    liot_sms_clock_state_t peer_clock_state;
    bool peer_online;
    bool peer_stale;
    bool peer_source_valid;
    char peer_source[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1];
    bool peer_ts_valid;
    uint32_t peer_ts;
    uint32_t pair_generation;
} liot_bond_view_t;

#define LIOT_BOND_SEND_RECORD_MAX 8U

typedef enum {
    LIOT_BOND_SEND_SENDING = 0,
    LIOT_BOND_SEND_DELIVERED,
    LIOT_BOND_SEND_LOCAL_FAILED,
    LIOT_BOND_SEND_UNCONFIRMED,
} liot_bond_send_state_t;

typedef enum {
    LIOT_BOND_SEND_READY = 0,
    /* Compatibility values only: the default policy has neither a send
     * interval nor an hourly window and never returns these blocks. */
    LIOT_BOND_SEND_COOLDOWN,
    LIOT_BOND_SEND_HOURLY_LIMIT,
    LIOT_BOND_SEND_FULL,
    LIOT_BOND_SEND_UNAVAILABLE,
    LIOT_BOND_SEND_BUSY,
} liot_bond_send_block_t;

typedef struct {
    uint32_t generation;
    uint32_t order;
    int msg_id;
    liot_bond_send_state_t state;
    liot_err_t status;
    char type[17];
} liot_bond_send_record_t;

/* RAM-only metadata, newest acceptance first. Active records are never evicted.
 * Ordinary page closes retain these records; successful stop/unpair clears them.
 * UNCONFIRMED is terminal: an attempted delivery may have reached the peer. */
typedef struct {
    uint32_t generation;
    uint32_t retry_after_ms;
    liot_bond_send_block_t send_block;
    uint8_t count;
    liot_bond_send_record_t records[LIOT_BOND_SEND_RECORD_MAX];
} liot_bond_send_snapshot_t;

typedef struct {
    liot_bond_event_t event;
    char type_storage[17];
    char from_storage[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1];
    uint8_t body_storage[LIOT_SMS_MQTT_BODY_MAX];
} liot_bond_event_storage_t;

/* Runtime-only event dispatch accounting. Persisted Bond state is unchanged.
 * pending == enqueued - consumed - dropped always holds for queue mode.
 * unsupported media/type frames are rejected before ordinary receive counts
 * and notifications, so they never enter this queue. */
typedef struct {
    uint32_t enqueued;
    uint32_t coalesced;
    uint32_t dropped;
    uint32_t rejected;
    uint32_t consumed;
    uint32_t callbacks;
    uint32_t unsupported_media;
    uint32_t unsupported_types;
    uint8_t pending;
    uint8_t peak;
} liot_bond_event_stats_t;

/* Runtime callbacks run on component workers and must not block or call
 * start/stop/close. After a COMPLETE callback, callback-mode clients call
 * liot_bond_start from their own task to reap pair and start SMS; poll-mode
 * clients start an asynchronous handoff when they consume the COMPLETE event.
 * A later PAIR event with a non-OK status reports handoff failure. */
liot_err_t liot_bond_open(const liot_bond_cfg_t *cfg,
                                   liot_bond_t **out);
liot_err_t liot_bond_start(liot_bond_t *runtime);
liot_err_t liot_bond_start_background(liot_bond_t *runtime);
liot_err_t liot_bond_stop(liot_bond_t *runtime);
bool liot_bond_is_paired(liot_bond_t *runtime);
liot_err_t liot_bond_peer_presence(
    liot_bond_t *runtime, liot_sms_peer_presence_t *out);
liot_err_t liot_bond_get_view(liot_bond_t *runtime,
                                       liot_bond_view_t *out);
/* Zero-wait read with owned storage; NOT_READY leaves out unchanged. */
liot_err_t liot_bond_get_sends(liot_bond_t *runtime,
                              liot_bond_send_snapshot_t *out);
/* Zero-wait read with owned storage; NOT_READY leaves out unchanged. */
liot_err_t liot_bond_get_event_stats(liot_bond_t *runtime,
                                     liot_bond_event_stats_t *out);
/* Valid only when cfg.on_event is NULL. Pointer fields are borrowed from the
 * runtime's bounded queue and must be consumed before the next poll. Polling
 * returns NOT_READY until a background cancellation result is collected. */
liot_err_t liot_bond_poll_event(liot_bond_t *runtime,
                                         liot_bond_event_storage_t *out);
void liot_bond_close(liot_bond_t *runtime);
liot_err_t liot_bond_close_checked(liot_bond_t *runtime);
liot_err_t liot_bond_pair_offer(liot_bond_t *runtime);
liot_err_t liot_bond_pair_join(liot_bond_t *runtime,
    const char code[LIOT_SMS_MQTT_PAIR_CODE_LEN + 1U]);
liot_err_t liot_bond_pair_confirm(liot_bond_t *runtime,
                                           bool accept);
/* End the temporary exchange and discard its queued UI events. Invalid-code
 * counters/lockout survive. INVALID_STATE means pairing already committed;
 * callers must re-read the view instead of presenting an unpaired screen. */
liot_err_t liot_bond_pair_cancel(liot_bond_t *runtime);
/* A successful background request must be collected via result() before a
 * new operation or close. NOT_READY means it is still running; the operation's
 * result is returned through out. */
liot_err_t liot_bond_pair_cancel_background(liot_bond_t *runtime);
liot_err_t liot_bond_pair_cancel_result(liot_bond_t *runtime, liot_err_t *out);
/* Enqueue without waiting for network or a contended mutex. NO_MEM means all
 * eight metadata records are active; NOT_READY may carry a policy retry delay.
 * Acceptance creates a snapshot record; notifications are only refresh hints. */
liot_err_t liot_bond_send(liot_bond_t *runtime,
                                   const char *type, int *msg_id,
                                   uint32_t *retry_after_ms);
/* Same acceptance path with an explicit reason for rejected taps. */
liot_err_t liot_bond_send_ex(liot_bond_t *runtime,
                            const char *type, int *msg_id,
                            uint32_t *retry_after_ms,
                            liot_bond_send_block_t *block);
/* Same acceptance path with one bounded binary body. The body is copied by
 * the underlying SMS queue before this function returns. */
/* expected_generation=0 accepts the current runtime generation. Otherwise,
 * acceptance requires that generation; out_generation changes only on success. */
liot_err_t liot_bond_send_body_generation_ex(
    liot_bond_t *runtime,
    const char *type,
    const void *body,
    size_t body_len,
    int *msg_id,
    uint32_t expected_generation,
    uint32_t *out_generation,
    uint32_t *retry_after_ms,
    liot_bond_send_block_t *block);
liot_err_t liot_bond_send_body_ex(liot_bond_t *runtime,
                                  const char *type,
                                  const void *body,
                                  size_t body_len,
                                  int *msg_id,
                                  uint32_t *retry_after_ms,
                                  liot_bond_send_block_t *block);
#define LIOT_BOND_MEDIA_NONCE_SIZE 12U
#define LIOT_BOND_MEDIA_TAG_SIZE 16U
#define LIOT_BOND_MEDIA_FRAME_MAX 512U
liot_err_t liot_bond_media_encrypt_frame(
    liot_bond_t *runtime, const void *aad, size_t aad_len,
    const uint8_t *plaintext, size_t length,
    uint8_t nonce[LIOT_BOND_MEDIA_NONCE_SIZE], uint8_t *ciphertext,
    uint8_t tag[LIOT_BOND_MEDIA_TAG_SIZE]);
liot_err_t liot_bond_media_decrypt_frame(
    liot_bond_t *runtime, const void *aad, size_t aad_len,
    const uint8_t nonce[LIOT_BOND_MEDIA_NONCE_SIZE],
    const uint8_t *ciphertext, size_t length,
    const uint8_t tag[LIOT_BOND_MEDIA_TAG_SIZE], uint8_t *plaintext);
/* Compatibility API for an active core job; UI actions should send a new job. */
liot_err_t liot_bond_retry(liot_bond_t *runtime,
                                    int msg_id, uint32_t *retry_after_ms);
liot_err_t liot_bond_set_dnd(liot_bond_t *runtime,
                                      uint32_t duration_sec);
liot_err_t liot_bond_set_presence(liot_bond_t *runtime,
                                           uint8_t battery, bool dnd);
/** Update the own retained display name; empty clears it. */
liot_err_t liot_bond_set_display_name(liot_bond_t *runtime,
                                      const char *name);
/** Update the own retained display gender. */
liot_err_t liot_bond_set_gender(liot_bond_t *runtime,
                                liot_sms_gender_t gender);
liot_err_t liot_bond_take_counts(liot_bond_t *runtime,
                                          uint16_t *unread,
                                          uint16_t *missed);
/* Persist the latest DND and unread/missed snapshot outside MQTT callbacks. */
liot_err_t liot_bond_flush_state(liot_bond_t *runtime);
/* Run unpair on the handoff worker. NOT_READY means another handoff is in
 * flight; INVALID_STATE means there is no pairing to remove. Never blocks on
 * stop or NVS. Successful requests must be collected with unpair_result(). */
liot_err_t liot_bond_unpair_background(liot_bond_t *runtime);
/* NOT_READY while running; INVALID_STATE when nothing is pending; OK with out
 * set to the liot_bond_unpair() result. */
liot_err_t liot_bond_unpair_result(liot_bond_t *runtime, liot_err_t *out);
liot_err_t liot_bond_unpair(liot_bond_t *runtime);
