#pragma once

/* Portable Bond persistence engine: identity-independent record codecs,
 * validation, migration and high-level load/save operations.
 *
 * Platform code supplies raw blob I/O through liot_bond_store_backend_t. The
 * backend owns the platform naming policy (EC718 files, ESP NVS namespace/keys,
 * new-platform stores); the component owns record layout, checksums, legacy
 * migration and the clear_pair/profile/voice-replay semantics. */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "liot_error.h"
#include "liot_sms_mqtt_bond.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    LIOT_BOND_STORE_RECORD_PAIR = 0,
    LIOT_BOND_STORE_RECORD_PAIR_LOCK,
    LIOT_BOND_STORE_RECORD_PROFILE,
    LIOT_BOND_STORE_RECORD_VOICE_REPLAY,
} liot_bond_store_record_kind_t;

typedef struct {
    /* Read the stored blob for one logical record. The backend must map kind,
     * device_id and peer_id to its own file/key and store naming. Return
     * NOT_FOUND when no record exists; OK plus *bytes_read when the blob was
     * read; FAIL on I/O failure. The engine validates the contents and length. */
    liot_err_t (*read)(void *ctx,
                       liot_bond_store_record_kind_t kind,
                       const char *device_id,
                       const char *peer_id,
                       void *buffer,
                       size_t buffer_size,
                       size_t *bytes_read);
    /* Persist exactly bytes for one logical record. */
    liot_err_t (*write)(void *ctx,
                        liot_bond_store_record_kind_t kind,
                        const char *device_id,
                        const char *peer_id,
                        const void *buffer,
                        size_t bytes);
    void *ctx;
} liot_bond_store_backend_t;

typedef struct {
    char name[LIOT_SMS_MQTT_PEER_NAME_MAX + 1U];
    bool prompt_done;
    liot_sms_gender_t gender;
} liot_bond_profile_t;

/* Set the profile name with the same display rule used by every platform:
 * an empty string clears the name; non-empty text is trimmed and must fit the
 * 16-byte display whitelist (whitespace-only text is invalid). On failure the
 * previous profile name is left unchanged. */
liot_err_t liot_bond_profile_set_name(liot_bond_profile_t *profile,
                                     const char *text);
/* True only when the first pairing prompt should be offered. */
bool liot_bond_profile_should_prompt(const liot_bond_profile_t *profile);

#if defined(LIOT_BOND_VOICE_ENABLE) && LIOT_BOND_VOICE_ENABLE
#define LIOT_BOND_STORE_VOICE_REPLAY_WINDOW 32U

typedef struct {
    char peer_id[LIOT_SMS_MQTT_DEVICE_ID_MAX + 1U];
    uint32_t clip_ids[LIOT_BOND_STORE_VOICE_REPLAY_WINDOW];
    uint8_t count;
    uint8_t next;
} liot_bond_voice_replay_t;
#endif

liot_err_t liot_bond_store_pair_load(
    const liot_bond_store_backend_t *backend, const char *device_id,
    liot_sms_mqtt_bond_store_record_t *out);
liot_err_t liot_bond_store_pair_save(
    const liot_bond_store_backend_t *backend, const char *device_id,
    const liot_sms_mqtt_bond_store_record_t *record);
liot_err_t liot_bond_store_lock_load(
    const liot_bond_store_backend_t *backend, const char *device_id,
    uint8_t *bad_attempts, uint64_t *lock_until_epoch);
liot_err_t liot_bond_store_lock_save(
    const liot_bond_store_backend_t *backend, const char *device_id,
    uint8_t bad_attempts, uint64_t lock_until_epoch);
liot_err_t liot_bond_store_clear_pair(
    const liot_bond_store_backend_t *backend, const char *device_id);

/* The own-profile record is separate from pairing and is never removed by
 * liot_bond_store_clear_pair(). */
liot_err_t liot_bond_store_profile_load(
    const liot_bond_store_backend_t *backend, const char *device_id,
    liot_bond_profile_t *out);
liot_err_t liot_bond_store_profile_save(
    const liot_bond_store_backend_t *backend, const char *device_id,
    const liot_bond_profile_t *profile);

#if defined(LIOT_BOND_VOICE_ENABLE) && LIOT_BOND_VOICE_ENABLE
liot_err_t liot_bond_store_voice_replay_load(
    const liot_bond_store_backend_t *backend, const char *device_id,
    const char *peer_id, liot_bond_voice_replay_t *out);
bool liot_bond_store_voice_replay_contains(
    const liot_bond_voice_replay_t *replay, uint32_t clip_id);
liot_err_t liot_bond_store_voice_replay_contains_disk(
    const liot_bond_store_backend_t *backend, const char *device_id,
    const char *peer_id, uint32_t clip_id, bool *out);
liot_err_t liot_bond_store_voice_replay_record(
    const liot_bond_store_backend_t *backend, const char *device_id,
    liot_bond_voice_replay_t *replay, uint32_t clip_id);
#endif

#ifdef __cplusplus
}
#endif
