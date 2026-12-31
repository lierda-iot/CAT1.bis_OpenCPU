/**
 * @file kv_core.h
 * @brief Pure logic layer of the L_CT4IT02_1698W KV storage (header-only, host-unit-testable)
 *
 * @details
 * This file only implements "a fixed-size slot KV table over an arena (a byte
 * buffer)"; it touches
 * no liot RTOS / NVRAM / flash API, so host unit tests run with Unity; on the firmware side
 * demo_kv.c persists the arena to the NVRAM reserved partition (or an internal LittleFS file).
 *
 * Design points (targeting the hardware constraints of the Lierda OpenCPU NVRAM reserved partition):
 *  1. Fixed-size slots: no fragmentation; a delete only marks DEAD and the slot is reusable in place.
 *  2. RAM mirror + explicit commit: all reads and writes happen on the RAM mirror, and one commit makes
 *     exactly one low-level write (Liot_nvmWrite itself is a whole-partition read-modify-write).
 *  3. Same-value write suppression: when the set bytes exactly match the existing record nothing is
 *     marked dirty and commit is a no-op - the best saver (boot config rewrites cost zero).
 *  4. Per-slot CRC8: a corrupted slot self-heals (is reclaimable) and other keys are unaffected.
 *
 * Arena layout (default 2048-byte NVRAM reserved partition):
 *   [0..7]                      header: magic "LIKV" + version + reserved + crc8 + reserved
 *   [8 .. 8+N*SLOT_SIZE-1]      N fixed-size slots
 *   slot: state(1) key_len(1) val_len(2,LE) key(KEY_MAX) value(VALUE_MAX) crc8(1)
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-10-18
 * @version 1.0
 */

#ifndef KV_CORE_H
#define KV_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* =========================================================================
 * Capacity and layout configuration (overridable at compile time, e.g. -DDEMO_KV_VALUE_MAX=32)
 * ========================================================================= */

#ifndef DEMO_KV_KEY_MAX
#define DEMO_KV_KEY_MAX 15u /**< max key bytes (excluding '\0') */
#endif

#ifndef DEMO_KV_VALUE_MAX
#define DEMO_KV_VALUE_MAX 64u /**< max value bytes */
#endif

#ifndef DEMO_KV_HEADER_SIZE
#define DEMO_KV_HEADER_SIZE 8u /**< arena header size in bytes */
#endif

/** Bytes per slot: state(1) + key_len(1) + val_len(2) + key + value + crc8(1) */
#define DEMO_KV_SLOT_SIZE ((uint32_t)(4u + (uint32_t)DEMO_KV_KEY_MAX + (uint32_t)DEMO_KV_VALUE_MAX + 1u))

/** Field offsets inside a slot */
#define DEMO_KV_SLOT_OFF_STATE 0u
#define DEMO_KV_SLOT_OFF_KLEN 1u
#define DEMO_KV_SLOT_OFF_VLEN 2u
#define DEMO_KV_SLOT_OFF_KEY 4u
#define DEMO_KV_SLOT_OFF_VAL ((uint32_t)(4u + (uint32_t)DEMO_KV_KEY_MAX))
#define DEMO_KV_SLOT_OFF_CRC ((uint32_t)(DEMO_KV_SLOT_SIZE - 1u))

/** Slot states (erased state 0xFF = FREE) */
#define DEMO_KV_SLOT_FREE 0xFFu
#define DEMO_KV_SLOT_USED 0x5Au
#define DEMO_KV_SLOT_DEAD 0x00u

/** Arena header */
#define DEMO_KV_MAGIC0 0x4Cu /* 'L' */
#define DEMO_KV_MAGIC1 0x49u /* 'I' */
#define DEMO_KV_MAGIC2 0x4Bu /* 'K' */
#define DEMO_KV_MAGIC3 0x56u /* 'V' */
#define DEMO_KV_VERSION 0x01u

#define DEMO_KV_HDR_OFF_MAGIC 0u
#define DEMO_KV_HDR_OFF_VER 4u
#define DEMO_KV_HDR_OFF_RSVD 5u
#define DEMO_KV_HDR_OFF_CRC 6u

/** Smallest arena that can hold at least 1 slot */
#define DEMO_KV_ARENA_MIN_SIZE ((uint32_t)(DEMO_KV_HEADER_SIZE + DEMO_KV_SLOT_SIZE))

/* =========================================================================
 * Error codes
 * ========================================================================= */

typedef enum
{
    DEMO_KV_OK = 0,                /**< success */
    DEMO_KV_ERR_PARAM = -1,        /**< invalid parameter (NULL / zero length, etc.) */
    DEMO_KV_ERR_KEY = -2,          /**< invalid key (empty, too long, invalid character) */
    DEMO_KV_ERR_VALUE_LEN = -3,    /**< value exceeds DEMO_KV_VALUE_MAX */
    DEMO_KV_ERR_NOT_FOUND = -4,    /**< key does not exist */
    DEMO_KV_ERR_NO_SPACE = -5,     /**< out of slots */
    DEMO_KV_ERR_CORRUPT = -6,      /**< record CRC validation failed */
    DEMO_KV_ERR_NOT_MOUNTED = -7,  /**< not mounted yet */
    DEMO_KV_ERR_BUF_SMALL = -8     /**< caller buffer smaller than the record length */
} demo_kv_err_e;

/* =========================================================================
 * Runtime context
 * ========================================================================= */

typedef struct
{
    uint8_t *arena;       /**< RAM mirror (full copy of the persistent area) */
    uint32_t arena_size;  /**< arena size in bytes */
    uint32_t slot_count;  /**< total slot count */
    uint32_t used;        /**< number of live records */
    uint32_t dead;        /**< DEAD slot count (reusable / compactable) */
    uint32_t corrupt;     /**< CRC-corrupt slot count (reclaimable) */
    bool dirty;           /**< mirror differs from the persistent area, needs commit */
    bool mounted;         /**< mounted successfully */
} demo_kv_t;

/* =========================================================================
 * Basic utilities
 * ========================================================================= */

/** CRC8 (polynomial 0x07, init 0x00, non-reflected) for the header and single-slot validation */
static inline uint8_t demo_kv_crc8(const uint8_t *data, uint32_t len)
{
    uint8_t crc = 0x00u;
    uint32_t i;
    uint8_t bit;

    if (data == NULL)
    {
        return 0x00u;
    }
    for (i = 0u; i < len; ++i)
    {
        crc ^= data[i];
        for (bit = 0u; bit < 8u; ++bit)
        {
            if ((crc & 0x80u) != 0u)
            {
                crc = (uint8_t)((uint8_t)(crc << 1u) ^ 0x07u);
            }
            else
            {
                crc = (uint8_t)(crc << 1u);
            }
        }
    }
    return crc;
}

/** key validity: 1..KEY_MAX bytes, only [A-Za-z0-9_.-] allowed */
static inline bool demo_kv_key_is_valid(const char *key)
{
    uint32_t i;
    uint32_t n;

    if (key == NULL)
    {
        return false;
    }
    for (n = 0u; key[n] != '\0'; ++n)
    {
        /* only compute the length */
    }
    if ((n == 0u) || (n > (uint32_t)DEMO_KV_KEY_MAX))
    {
        return false;
    }
    for (i = 0u; i < n; ++i)
    {
        char c = key[i];
        bool ok = ((c >= 'a') && (c <= 'z')) ||
                  ((c >= 'A') && (c <= 'Z')) ||
                  ((c >= '0') && (c <= '9')) ||
                  (c == '_') || (c == '.') || (c == '-');
        if (!ok)
        {
            return false;
        }
    }
    return true;
}

/** Number of slots that fit in the given arena size */
static inline uint32_t demo_kv_slot_count_for(uint32_t arena_size)
{
    if (arena_size < DEMO_KV_ARENA_MIN_SIZE)
    {
        return 0u;
    }
    return (uint32_t)((arena_size - (uint32_t)DEMO_KV_HEADER_SIZE) / DEMO_KV_SLOT_SIZE);
}

/** Byte length of key (called once the key has already been validated) */
static inline uint32_t demo_kv_key_len(const char *key)
{
    uint32_t n = 0u;
    while (key[n] != '\0')
    {
        ++n;
    }
    return n;
}

static inline uint8_t *demo_kv_slot_ptr(demo_kv_t *kv, uint32_t idx)
{
    return &kv->arena[(uint32_t)DEMO_KV_HEADER_SIZE + idx * DEMO_KV_SLOT_SIZE];
}

/* =========================================================================
 * Header / slot parsing
 * ========================================================================= */

static inline bool demo_kv_header_ok(const demo_kv_t *kv)
{
    if ((kv == NULL) || (kv->arena == NULL) || (kv->arena_size < DEMO_KV_ARENA_MIN_SIZE))
    {
        return false;
    }
    if ((kv->arena[DEMO_KV_HDR_OFF_MAGIC + 0u] != DEMO_KV_MAGIC0) ||
        (kv->arena[DEMO_KV_HDR_OFF_MAGIC + 1u] != DEMO_KV_MAGIC1) ||
        (kv->arena[DEMO_KV_HDR_OFF_MAGIC + 2u] != DEMO_KV_MAGIC2) ||
        (kv->arena[DEMO_KV_HDR_OFF_MAGIC + 3u] != DEMO_KV_MAGIC3))
    {
        return false;
    }
    if (kv->arena[DEMO_KV_HDR_OFF_VER] != DEMO_KV_VERSION)
    {
        return false;
    }
    if (kv->arena[DEMO_KV_HDR_OFF_CRC] != demo_kv_crc8(kv->arena, DEMO_KV_HDR_OFF_CRC))
    {
        return false;
    }
    return true;
}

/** Whether the slot holds an intact, usable record */
static inline bool demo_kv_slot_is_live(const uint8_t *slot)
{
    uint32_t klen;
    uint32_t vlen;

    if (slot[DEMO_KV_SLOT_OFF_STATE] != DEMO_KV_SLOT_USED)
    {
        return false;
    }
    klen = (uint32_t)slot[DEMO_KV_SLOT_OFF_KLEN];
    vlen = (uint32_t)slot[DEMO_KV_SLOT_OFF_VLEN] |
           ((uint32_t)slot[DEMO_KV_SLOT_OFF_VLEN + 1u] << 8u);
    if ((klen == 0u) || (klen > (uint32_t)DEMO_KV_KEY_MAX))
    {
        return false;
    }
    if (vlen > (uint32_t)DEMO_KV_VALUE_MAX)
    {
        return false;
    }
    if (slot[DEMO_KV_SLOT_OFF_CRC] != demo_kv_crc8(slot, DEMO_KV_SLOT_OFF_CRC))
    {
        return false;
    }
    return true;
}

/** Recount used / dead / corrupt */
static inline void demo_kv_recount(demo_kv_t *kv)
{
    uint32_t i;

    kv->used = 0u;
    kv->dead = 0u;
    kv->corrupt = 0u;
    for (i = 0u; i < kv->slot_count; ++i)
    {
        uint8_t *slot = demo_kv_slot_ptr(kv, i);
        if (slot[DEMO_KV_SLOT_OFF_STATE] == DEMO_KV_SLOT_FREE)
        {
            continue;
        }
        if (slot[DEMO_KV_SLOT_OFF_STATE] == DEMO_KV_SLOT_DEAD)
        {
            kv->dead++;
            continue;
        }
        if (demo_kv_slot_is_live(slot))
        {
            kv->used++;
        }
        else
        {
            kv->corrupt++;
        }
    }
}

/* =========================================================================
 * Lifecycle
 * ========================================================================= */

/** Format the arena (all 0xFF + write the header). Sets dirty; the caller must commit. */
static inline int demo_kv_format(demo_kv_t *kv)
{
    if ((kv == NULL) || (kv->arena == NULL) || (kv->arena_size < DEMO_KV_ARENA_MIN_SIZE))
    {
        return DEMO_KV_ERR_PARAM;
    }
    (void)memset(kv->arena, DEMO_KV_SLOT_FREE, (size_t)kv->arena_size);
    kv->arena[DEMO_KV_HDR_OFF_MAGIC + 0u] = DEMO_KV_MAGIC0;
    kv->arena[DEMO_KV_HDR_OFF_MAGIC + 1u] = DEMO_KV_MAGIC1;
    kv->arena[DEMO_KV_HDR_OFF_MAGIC + 2u] = DEMO_KV_MAGIC2;
    kv->arena[DEMO_KV_HDR_OFF_MAGIC + 3u] = DEMO_KV_MAGIC3;
    kv->arena[DEMO_KV_HDR_OFF_VER] = DEMO_KV_VERSION;
    kv->arena[DEMO_KV_HDR_OFF_RSVD] = 0x00u;
    kv->arena[DEMO_KV_HDR_OFF_CRC] = demo_kv_crc8(kv->arena, DEMO_KV_HDR_OFF_CRC);
    kv->arena[DEMO_KV_HDR_OFF_CRC + 1u] = 0x00u;

    kv->slot_count = demo_kv_slot_count_for(kv->arena_size);
    kv->dirty = true;
    kv->mounted = true;
    demo_kv_recount(kv);
    return DEMO_KV_OK;
}

/**
 * Mount the arena. Auto-formats on an invalid header (did_format marks a first power-on).
 */
static inline int demo_kv_mount(demo_kv_t *kv, uint8_t *arena, uint32_t arena_size, bool *did_format)
{
    if ((kv == NULL) || (arena == NULL) || (arena_size < DEMO_KV_ARENA_MIN_SIZE))
    {
        return DEMO_KV_ERR_PARAM;
    }
    (void)memset(kv, 0, sizeof(*kv));
    kv->arena = arena;
    kv->arena_size = arena_size;
    kv->slot_count = demo_kv_slot_count_for(arena_size);

    if (did_format != NULL)
    {
        *did_format = false;
    }
    if (!demo_kv_header_ok(kv))
    {
        if (did_format != NULL)
        {
            *did_format = true;
        }
        return demo_kv_format(kv);
    }
    kv->dirty = false;
    kv->mounted = true;
    demo_kv_recount(kv);
    return DEMO_KV_OK;
}

/* =========================================================================
 * Lookup / slot allocation
 * ========================================================================= */

/** Find a slot by key; returns DEMO_KV_OK and fills idx when found */
static inline int demo_kv_find(const demo_kv_t *kv, const char *key, uint32_t *idx)
{
    uint32_t i;
    uint32_t klen;

    if ((kv == NULL) || (!kv->mounted) || (!demo_kv_key_is_valid(key)))
    {
        return DEMO_KV_ERR_PARAM;
    }
    klen = demo_kv_key_len(key);
    for (i = 0u; i < kv->slot_count; ++i)
    {
        uint8_t *slot = demo_kv_slot_ptr((demo_kv_t *)kv, i);
        if (!demo_kv_slot_is_live(slot))
        {
            continue;
        }
        if ((uint32_t)slot[DEMO_KV_SLOT_OFF_KLEN] != klen)
        {
            continue;
        }
        if (memcmp(&slot[DEMO_KV_SLOT_OFF_KEY], key, (size_t)klen) == 0)
        {
            if (idx != NULL)
            {
                *idx = i;
            }
            return DEMO_KV_OK;
        }
    }
    return DEMO_KV_ERR_NOT_FOUND;
}

/**
 * Find a writable slot. Priority: FREE > DEAD > CORRUPT (touch programmed bits minimally).
 */
static inline int demo_kv_alloc_slot(demo_kv_t *kv, uint32_t *idx)
{
    uint32_t i;
    uint32_t fallback_dead = kv->slot_count;
    uint32_t fallback_corrupt = kv->slot_count;

    for (i = 0u; i < kv->slot_count; ++i)
    {
        uint8_t *slot = demo_kv_slot_ptr(kv, i);
        uint8_t st = slot[DEMO_KV_SLOT_OFF_STATE];
        if (st == DEMO_KV_SLOT_FREE)
        {
            *idx = i;
            return DEMO_KV_OK;
        }
        if ((st == DEMO_KV_SLOT_DEAD) && (fallback_dead == kv->slot_count))
        {
            fallback_dead = i;
        }
        if ((st != DEMO_KV_SLOT_FREE) && (st != DEMO_KV_SLOT_DEAD) &&
            !demo_kv_slot_is_live(slot) && (fallback_corrupt == kv->slot_count))
        {
            fallback_corrupt = i;
        }
    }
    if (fallback_dead < kv->slot_count)
    {
        *idx = fallback_dead;
        return DEMO_KV_OK;
    }
    if (fallback_corrupt < kv->slot_count)
    {
        *idx = fallback_corrupt;
        return DEMO_KV_OK;
    }
    return DEMO_KV_ERR_NO_SPACE;
}

/* =========================================================================
 * Read / write
 * ========================================================================= */

/**
 * Read a value. out/cap is the caller buffer; out_len receives the actual length (may be NULL).
 * Returns DEMO_KV_ERR_BUF_SMALL when cap is smaller than the record length.
 */
static inline int demo_kv_get(const demo_kv_t *kv, const char *key, void *out, uint32_t cap, uint32_t *out_len)
{
    uint32_t idx = 0u;
    uint8_t *slot;
    uint32_t vlen;
    int rc;

    if ((kv == NULL) || (!kv->mounted) || (out == NULL) || (cap == 0u))
    {
        return DEMO_KV_ERR_PARAM;
    }
    if (!demo_kv_key_is_valid(key))
    {
        return DEMO_KV_ERR_KEY;
    }
    rc = demo_kv_find(kv, key, &idx);
    if (rc != DEMO_KV_OK)
    {
        return rc;
    }
    slot = demo_kv_slot_ptr((demo_kv_t *)kv, idx);
    vlen = (uint32_t)slot[DEMO_KV_SLOT_OFF_VLEN] |
           ((uint32_t)slot[DEMO_KV_SLOT_OFF_VLEN + 1u] << 8u);
    if (vlen > cap)
    {
        return DEMO_KV_ERR_BUF_SMALL;
    }
    /* with vlen == 0, memcpy(dst, src, 0) still requires valid pointers, so special-case it here */
    if (vlen > 0u)
    {
        (void)memcpy(out, &slot[DEMO_KV_SLOT_OFF_VAL], (size_t)vlen);
    }
    if (out_len != NULL)
    {
        *out_len = vlen;
    }
    return DEMO_KV_OK;
}

/**
 * Write a value. A same-value write does not mark dirty (the key wear-protection path).
 */
static inline int demo_kv_set(demo_kv_t *kv, const char *key, const void *val, uint32_t len)
{
    uint8_t tmp[DEMO_KV_SLOT_SIZE];
    uint32_t idx = 0u;
    uint32_t klen;
    uint8_t *slot;
    int rc;

    if ((kv == NULL) || (!kv->mounted))
    {
        return DEMO_KV_ERR_NOT_MOUNTED;
    }
    if (!demo_kv_key_is_valid(key))
    {
        return DEMO_KV_ERR_KEY;
    }
    if (len > (uint32_t)DEMO_KV_VALUE_MAX)
    {
        return DEMO_KV_ERR_VALUE_LEN;
    }
    if ((val == NULL) && (len > 0u))
    {
        return DEMO_KV_ERR_PARAM;
    }

    klen = demo_kv_key_len(key);
    (void)memset(tmp, DEMO_KV_SLOT_FREE, sizeof(tmp));
    tmp[DEMO_KV_SLOT_OFF_STATE] = DEMO_KV_SLOT_USED;
    tmp[DEMO_KV_SLOT_OFF_KLEN] = (uint8_t)klen;
    tmp[DEMO_KV_SLOT_OFF_VLEN] = (uint8_t)(len & 0xFFu);
    tmp[DEMO_KV_SLOT_OFF_VLEN + 1u] = (uint8_t)((len >> 8u) & 0xFFu);
    (void)memset(&tmp[DEMO_KV_SLOT_OFF_KEY], 0x00u, (size_t)DEMO_KV_KEY_MAX);
    (void)memcpy(&tmp[DEMO_KV_SLOT_OFF_KEY], key, (size_t)klen);
    (void)memset(&tmp[DEMO_KV_SLOT_OFF_VAL], 0x00u, (size_t)DEMO_KV_VALUE_MAX);
    if (len > 0u)
    {
        (void)memcpy(&tmp[DEMO_KV_SLOT_OFF_VAL], val, (size_t)len);
    }
    tmp[DEMO_KV_SLOT_OFF_CRC] = demo_kv_crc8(tmp, DEMO_KV_SLOT_OFF_CRC);

    rc = demo_kv_find(kv, key, &idx);
    if (rc == DEMO_KV_OK)
    {
        slot = demo_kv_slot_ptr(kv, idx);
        if (memcmp(slot, tmp, sizeof(tmp)) == 0)
        {
            /* same-value write: not marked dirty, commit is a no-op, zero wear */
            return DEMO_KV_OK;
        }
        (void)memcpy(slot, tmp, sizeof(tmp));
        kv->dirty = true;
        demo_kv_recount(kv);
        return DEMO_KV_OK;
    }
    if (rc != DEMO_KV_ERR_NOT_FOUND)
    {
        return rc;
    }

    rc = demo_kv_alloc_slot(kv, &idx);
    if (rc != DEMO_KV_OK)
    {
        return rc;
    }
    slot = demo_kv_slot_ptr(kv, idx);
    (void)memcpy(slot, tmp, sizeof(tmp));
    kv->dirty = true;
    demo_kv_recount(kv);
    return DEMO_KV_OK;
}

/** Delete: mark DEAD (no erase; the slot is reusable and compact can reclaim it back to FREE) */
static inline int demo_kv_del(demo_kv_t *kv, const char *key)
{
    uint32_t idx = 0u;
    uint8_t *slot;
    int rc;

    if ((kv == NULL) || (!kv->mounted))
    {
        return DEMO_KV_ERR_NOT_MOUNTED;
    }
    if (!demo_kv_key_is_valid(key))
    {
        return DEMO_KV_ERR_KEY;
    }
    rc = demo_kv_find(kv, key, &idx);
    if (rc != DEMO_KV_OK)
    {
        return rc;
    }
    slot = demo_kv_slot_ptr(kv, idx);
    (void)memset(slot, DEMO_KV_SLOT_DEAD, sizeof(uint8_t));
    kv->dirty = true;
    demo_kv_recount(kv);
    return DEMO_KV_OK;
}

/** Compact: move live records forward, free trailing slots. No-op without DEAD/CORRUPT. */
static inline int demo_kv_compact(demo_kv_t *kv)
{
    uint32_t r;
    uint32_t w = 0u;

    if ((kv == NULL) || (!kv->mounted))
    {
        return DEMO_KV_ERR_NOT_MOUNTED;
    }
    if ((kv->dead == 0u) && (kv->corrupt == 0u))
    {
        return DEMO_KV_OK;
    }
    for (r = 0u; r < kv->slot_count; ++r)
    {
        uint8_t *src = demo_kv_slot_ptr(kv, r);
        if (!demo_kv_slot_is_live(src))
        {
            continue;
        }
        if (w != r)
        {
            uint8_t *dst = demo_kv_slot_ptr(kv, w);
            (void)memcpy(dst, src, (size_t)DEMO_KV_SLOT_SIZE);
        }
        ++w;
    }
    for (r = w; r < kv->slot_count; ++r)
    {
        uint8_t *slot = demo_kv_slot_ptr(kv, r);
        (void)memset(slot, DEMO_KV_SLOT_FREE, (size_t)DEMO_KV_SLOT_SIZE);
    }
    kv->dirty = true;
    demo_kv_recount(kv);
    return DEMO_KV_OK;
}

/* =========================================================================
 * Iteration
 * ========================================================================= */

/**
 * Enumerate all keys. cursor is initialized to 0 by the caller; each call returns one record,
 * and NOT_FOUND is returned when the walk is done. val_len may be NULL.
 */
static inline int demo_kv_next(demo_kv_t *kv, uint32_t *cursor, char *key_out, uint32_t key_cap, uint32_t *val_len)
{
    if ((kv == NULL) || (!kv->mounted) || (cursor == NULL) || (key_out == NULL) || (key_cap == 0u))
    {
        return DEMO_KV_ERR_PARAM;
    }
    while (*cursor < kv->slot_count)
    {
        uint8_t *slot = demo_kv_slot_ptr(kv, *cursor);
        uint32_t i = *cursor;
        *cursor = i + 1u;
        if (!demo_kv_slot_is_live(slot))
        {
            continue;
        }
        {
            uint32_t klen = (uint32_t)slot[DEMO_KV_SLOT_OFF_KLEN];
            if ((klen + 1u) > key_cap)
            {
                return DEMO_KV_ERR_BUF_SMALL;
            }
            (void)memcpy(key_out, &slot[DEMO_KV_SLOT_OFF_KEY], (size_t)klen);
            key_out[klen] = '\0';
            if (val_len != NULL)
            {
                *val_len = (uint32_t)slot[DEMO_KV_SLOT_OFF_VLEN] |
                           ((uint32_t)slot[DEMO_KV_SLOT_OFF_VLEN + 1u] << 8u);
            }
            return DEMO_KV_OK;
        }
    }
    return DEMO_KV_ERR_NOT_FOUND;
}

/* =========================================================================
 * Commit (mirror -> persistent area)
 * ========================================================================= */

static inline bool demo_kv_is_dirty(const demo_kv_t *kv)
{
    return (kv != NULL) && kv->dirty;
}

/** Called by the caller after the low-level write completes, clears the dirty flag */
static inline void demo_kv_commit_done(demo_kv_t *kv)
{
    if (kv != NULL)
    {
        kv->dirty = false;
    }
}

static inline uint32_t demo_kv_free_slots(const demo_kv_t *kv)
{
    if ((kv == NULL) || (!kv->mounted))
    {
        return 0u;
    }
    return kv->slot_count - kv->used;
}

/* =========================================================================
 * Typed convenience interfaces
 * ========================================================================= */

static inline int demo_kv_set_u32(demo_kv_t *kv, const char *key, uint32_t v)
{
    uint8_t b[4];
    b[0] = (uint8_t)(v & 0xFFu);
    b[1] = (uint8_t)((v >> 8u) & 0xFFu);
    b[2] = (uint8_t)((v >> 16u) & 0xFFu);
    b[3] = (uint8_t)((v >> 24u) & 0xFFu);
    return demo_kv_set(kv, key, b, 4u);
}

static inline int demo_kv_get_u32(const demo_kv_t *kv, const char *key, uint32_t *out)
{
    uint8_t b[4];
    uint32_t n = 0u;
    int rc;

    if (out == NULL)
    {
        return DEMO_KV_ERR_PARAM;
    }
    rc = demo_kv_get(kv, key, b, 4u, &n);
    if (rc != DEMO_KV_OK)
    {
        return rc;
    }
    if (n != 4u)
    {
        return DEMO_KV_ERR_CORRUPT;
    }
    *out = ((uint32_t)b[0]) | ((uint32_t)b[1] << 8u) | ((uint32_t)b[2] << 16u) | ((uint32_t)b[3] << 24u);
    return DEMO_KV_OK;
}

static inline int demo_kv_set_i32(demo_kv_t *kv, const char *key, int32_t v)
{
    return demo_kv_set_u32(kv, key, (uint32_t)v);
}

static inline int demo_kv_get_i32(const demo_kv_t *kv, const char *key, int32_t *out)
{
    uint32_t u = 0u;
    int rc;

    if (out == NULL)
    {
        return DEMO_KV_ERR_PARAM;
    }
    rc = demo_kv_get_u32(kv, key, &u);
    if (rc != DEMO_KV_OK)
    {
        return rc;
    }
    *out = (int32_t)u;
    return DEMO_KV_OK;
}

/** Strings are stored without the trailing '\0'; reads append it automatically */
static inline int demo_kv_set_str(demo_kv_t *kv, const char *key, const char *s)
{
    uint32_t n;

    if (s == NULL)
    {
        return DEMO_KV_ERR_PARAM;
    }
    for (n = 0u; s[n] != '\0'; ++n)
    {
        /* compute the length */
    }
    return demo_kv_set(kv, key, s, n);
}

static inline int demo_kv_get_str(const demo_kv_t *kv, const char *key, char *out, uint32_t cap)
{
    uint32_t n = 0u;
    int rc;

    rc = demo_kv_get(kv, key, out, (cap > 0u) ? (cap - 1u) : 0u, &n);
    if (rc != DEMO_KV_OK)
    {
        return rc;
    }
    out[n] = '\0';
    return DEMO_KV_OK;
}

#endif /* KV_CORE_H */
