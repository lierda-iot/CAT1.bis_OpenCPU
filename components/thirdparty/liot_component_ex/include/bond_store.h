#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "liot_error.h"
#include "liot_sms_mqtt_bond.h"
#include "liot_sms_mqtt_bond_store.h"

/* EC718 platform port for the component-owned Bond persistence engine.
 * The record layout, checksum, validation and migration live in
 * liot_sms_mqtt_bond_store.c; this port supplies EC718 liot_nv file I/O and
 * the legacy wrappers still used by the app adapter and tests. */
typedef liot_sms_mqtt_bond_store_record_t bond_store_record_t;

liot_err_t bond_store_load(const char *device_id,
                             bond_store_record_t *out);
liot_err_t bond_store_save(const char *device_id,
                             const bond_store_record_t *record);
liot_err_t bond_store_pair_lock_load(const char *device_id,
                                       uint8_t *bad_attempts,
                                       uint64_t *lock_until_epoch);
liot_err_t bond_store_pair_lock_save(const char *device_id,
                                       uint8_t bad_attempts,
                                       uint64_t lock_until_epoch);
liot_err_t bond_store_clear_pair(const char *device_id);

typedef liot_bond_profile_t bond_store_name_t;

/* Local own display name. This is a separate record from pairing state and is
 * intentionally not removed by bond_store_clear_pair(). */
liot_err_t bond_store_name_load(const char *device_id,
                                bond_store_name_t *out);
liot_err_t bond_store_name_save(const char *device_id,
                                const bond_store_name_t *name);

#if defined(LIOT_BOND_VOICE_ENABLE) && LIOT_BOND_VOICE_ENABLE
#define BOND_STORE_VOICE_REPLAY_WINDOW LIOT_BOND_STORE_VOICE_REPLAY_WINDOW

typedef liot_bond_voice_replay_t bond_store_voice_replay_t;

liot_err_t bond_store_voice_replay_load(
    const char *device_id, const char *peer_id,
    bond_store_voice_replay_t *out);
bool bond_store_voice_replay_contains(
    const bond_store_voice_replay_t *replay, uint32_t clip_id);
liot_err_t bond_store_voice_replay_contains_disk(
    const char *device_id, const char *peer_id, uint32_t clip_id, bool *out);
liot_err_t bond_store_voice_replay_record(
    const char *device_id, bond_store_voice_replay_t *replay,
    uint32_t clip_id);
#endif

const liot_sms_mqtt_bond_store_ops_t *bond_store_ops(void);
