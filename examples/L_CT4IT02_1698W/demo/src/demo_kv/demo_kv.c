/**
 * @file demo_kv.c
 * @brief L_CT4IT02_1698W KV storage demo (persistence layer + self-test task)
 *
 * @details
 * This file is the firmware-side glue layer of kv_core.h; it moves data between the
 * "arena <-> persistent area" and provides a boot self-test task liot_kv_demo_thread().
 *
 * Default backend: NVRAM reserved partition (2 KB, internal flash, Liot_nvmRead / Liot_nvmWrite).
 * Optional backend: internal LittleFS file (define DEMO_KV_BACKEND_FS), suited to larger values
 *          or frequent rewrites - LittleFS has built-in wear leveling, at the cost of mounting a FS.
 *
 * Key constraints (from components/kernel/lierda_api/liot_nv/liot_nv.h):
 *   - The NVRAM reserved partition is 2048 bytes in total; offset + size must not exceed 2048;
 *   - It cannot be erased alone; Liot_nvmWrite rewrites the whole partition
 *     (read-modify-write);
 *   - Erase/write endurance is limited: write on init/config change only, always read the mirror.
 *
 * Hardware-measured constraints (2026-10-18):
 *   - A whole-partition write with offset=0 / size=2048 hard-resets the module (presumably it corrupts
 *     other content; the crash point is apNvramWrite / nvramSave2FacAp inside Liot_nvmWrite);
 *   - Writing a "freshly formatted empty arena" succeeds, an "arena with slot data" crashes;
 *   - Therefore the arena defaults to only 512 bytes (6 slots); the rest of the partition is preserved
 *     by read-modify-write. Use the DEMO_KV_BACKEND_FS (internal LittleFS) backend for more capacity.
 *
 * So the strategy of this demo is: RAM mirror + explicit commit + same-value write suppression.
 * One commit == one Liot_nvmWrite(whole partition) == one erase/write cycle, regardless of how many
 * keys changed this time; a same-value write never marks dirty, so commit degrades to a zero-cost no-op.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-10-18
 * @version 1.0
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "liot_log.h"
#include "liot_nv.h"
#include "liot_os.h"
#include "liot_type.h"

#include "kv_core.h"

#ifdef DEMO_KV_BACKEND_FS
#include "liot_fs_api.h"
#endif

/* =========================================================================
 * Configuration
 * ========================================================================= */

#ifndef DEMO_KV_NVRAM_OFFSET
#define DEMO_KV_NVRAM_OFFSET 0u /**< start offset inside the NVRAM reserved partition */
#endif

#ifndef DEMO_KV_ARENA_SIZE
#define DEMO_KV_ARENA_SIZE 512u /**< 512B: a whole-partition (2048B) write resets the module */
#endif

#ifndef DEMO_KV_BACKEND_FS_PATH
#define DEMO_KV_BACKEND_FS_PATH "demo_kv.bin"
#endif

#define DEMO_KV_LOG_PREFIX "[demo-kv] "

#define DEMO_KV_TRACE(fmt, ...) liot_trace(DEMO_KV_LOG_PREFIX fmt, ##__VA_ARGS__)

/* =========================================================================
 * Internal state
 * ========================================================================= */

static uint8_t g_kv_arena[DEMO_KV_ARENA_SIZE];
static demo_kv_t g_kv;
static bool g_kv_ready = false;

/* =========================================================================
 * Backend: NVRAM reserved partition (internal flash)
 * ========================================================================= */

static bool demo_kv_backend_nvram_load(uint8_t *buf, uint32_t len)
{
    return (Liot_nvmRead((UINT8 *)buf, (UINT32)len, (UINT32)DEMO_KV_NVRAM_OFFSET) == TRUE);
}

static bool demo_kv_backend_nvram_store(const uint8_t *buf, uint32_t len)
{
    /* Note: Liot_nvmWrite takes UINT8* (not const), so this cast only drops const in the
     * copy sense; it is a whole-partition read-modify-write and never touches the input. */
    return (Liot_nvmWrite((UINT8 *)buf, (UINT32)len, (UINT32)DEMO_KV_NVRAM_OFFSET) == TRUE);
}

/* =========================================================================
 * Backend: internal LittleFS file (optional)
 * ========================================================================= */

#ifdef DEMO_KV_BACKEND_FS

static bool demo_kv_backend_fs_load(uint8_t *buf, uint32_t len)
{
    LFILE fd;
    int rd;

    if (liot_file_exist(DEMO_KV_BACKEND_FS_PATH) != 1)
    {
        (void)memset(buf, DEMO_KV_SLOT_FREE, (size_t)len);
        return true; /* first power-on: let mount do the format */
    }
    fd = liot_fopen(DEMO_KV_BACKEND_FS_PATH, "r");
    if (fd < LIOT_FS_OK)
    {
        return false;
    }
    rd = liot_fread(buf, 1u, (size_t)len, fd);
    (void)liot_fclose(fd);
    if (rd != (int)len)
    {
        return false;
    }
    return true;
}

static bool demo_kv_backend_fs_store(const uint8_t *buf, uint32_t len)
{
    LFILE fd;
    int wr;

    fd = liot_fopen(DEMO_KV_BACKEND_FS_PATH, "wb+");
    if (fd < LIOT_FS_OK)
    {
        return false;
    }
    wr = liot_fwrite(buf, 1u, (size_t)len, fd);
    if (wr != (int)len)
    {
        (void)liot_fclose(fd);
        return false;
    }
    (void)liot_fsync(fd);
    (void)liot_fclose(fd);
    return true;
}

#endif /* DEMO_KV_BACKEND_FS */

/* =========================================================================
 * Public API
 * ========================================================================= */

/* Forward declaration: demo_kv_init() calls demo_kv_flush() on the first power-on path */
int demo_kv_flush(void);

/** Load the mirror from the persistent area and mount it; returns a negative error code on failure */
int demo_kv_init(void)
{
    bool did_format = false;
    int rc;
    bool loaded;

#ifdef DEMO_KV_BACKEND_FS
    loaded = demo_kv_backend_fs_load(g_kv_arena, (uint32_t)sizeof(g_kv_arena));
#else
    loaded = demo_kv_backend_nvram_load(g_kv_arena, (uint32_t)sizeof(g_kv_arena));
#endif

    if (!loaded)
    {
        DEMO_KV_TRACE("backend load failed\r\n");
        return DEMO_KV_ERR_CORRUPT;
    }

    rc = demo_kv_mount(&g_kv, g_kv_arena, (uint32_t)sizeof(g_kv_arena), &did_format);
    if (rc != DEMO_KV_OK)
    {
        DEMO_KV_TRACE("mount failed rc=%d\r\n", rc);
        return rc;
    }

    if (did_format)
    {
        /* first power-on: after formatting the image must be flushed once immediately */
        (void)demo_kv_flush();
    }
    g_kv_ready = true;
    return DEMO_KV_OK;
}

/** Write the mirror back to the persistent area; no-op without dirty data (zero erase/write) */
int demo_kv_flush(void)
{
    bool ok;

    if (!g_kv_ready)
    {
        return DEMO_KV_ERR_NOT_MOUNTED;
    }
    if (!demo_kv_is_dirty(&g_kv))
    {
        return DEMO_KV_OK; /* same-value write / no change: no erase/write cycle produced */
    }

#ifdef DEMO_KV_BACKEND_FS
    ok = demo_kv_backend_fs_store(g_kv_arena, (uint32_t)sizeof(g_kv_arena));
#else
    ok = demo_kv_backend_nvram_store(g_kv_arena, (uint32_t)sizeof(g_kv_arena));
#endif

    if (!ok)
    {
        DEMO_KV_TRACE("backend store failed\r\n");
        return DEMO_KV_ERR_CORRUPT;
    }
    demo_kv_commit_done(&g_kv);
    return DEMO_KV_OK;
}

int demo_kv_set_blob(const char *key, const void *val, uint32_t len)
{
    if (!g_kv_ready)
    {
        return DEMO_KV_ERR_NOT_MOUNTED;
    }
    return demo_kv_set(&g_kv, key, val, len);
}

int demo_kv_get_blob(const char *key, void *out, uint32_t cap, uint32_t *out_len)
{
    if (!g_kv_ready)
    {
        return DEMO_KV_ERR_NOT_MOUNTED;
    }
    return demo_kv_get(&g_kv, key, out, cap, out_len);
}

int demo_kv_remove(const char *key)
{
    if (!g_kv_ready)
    {
        return DEMO_KV_ERR_NOT_MOUNTED;
    }
    return demo_kv_del(&g_kv, key);
}

/** Print capacity / usage / all keys */
void demo_kv_dump(void)
{
    uint32_t cursor = 0u;
    char key[DEMO_KV_KEY_MAX + 1u];
    uint32_t vlen = 0u;

    if (!g_kv_ready)
    {
        DEMO_KV_TRACE("not mounted\r\n");
        return;
    }
    /* EC718 platform limit: one liot_trace log line takes at most 4 dynamic
     * arguments; split it when there are more fields */
    DEMO_KV_TRACE("arena=%luB slot=%luB slots=%lu used=%lu\r\n",
                  (unsigned long)g_kv.arena_size,
                  (unsigned long)DEMO_KV_SLOT_SIZE,
                  (unsigned long)g_kv.slot_count,
                  (unsigned long)g_kv.used);
    DEMO_KV_TRACE("dead=%lu corrupt=%lu free=%lu dirty=%d\r\n",
                  (unsigned long)g_kv.dead,
                  (unsigned long)g_kv.corrupt,
                  (unsigned long)demo_kv_free_slots(&g_kv),
                  (int)demo_kv_is_dirty(&g_kv));

    while (demo_kv_next(&g_kv, &cursor, key, (uint32_t)sizeof(key), &vlen) == DEMO_KV_OK)
    {
        DEMO_KV_TRACE("  %-16s : %lu bytes\r\n", key, (unsigned long)vlen);
    }
}

/* =========================================================================
 * Self-test task
 * ========================================================================= */

static int demo_kv_selftest(void)
{
    uint32_t boot = 0u;
    uint32_t n = 0u;
    char s[32];
    uint8_t blob[8];
    int rc;
    int fails = 0;

    /* 1) boot counter: verify persistence across restarts */
    rc = demo_kv_get_u32(&g_kv, "boot_cnt", &boot);
    if (rc == DEMO_KV_OK)
    {
        boot++;
    }
    else if (rc == DEMO_KV_ERR_NOT_FOUND)
    {
        boot = 1u;
    }
    else
    {
        DEMO_KV_TRACE("boot_cnt read rc=%d\r\n", rc);
        fails++;
    }
    if (demo_kv_set_u32(&g_kv, "boot_cnt", boot) != DEMO_KV_OK)
    {
        fails++;
    }

    /* 2) string round-trip */
    if (demo_kv_set_str(&g_kv, "apn", "cmnet") != DEMO_KV_OK)
    {
        fails++;
    }
    (void)memset(s, 0, sizeof(s));
    if ((demo_kv_get_str(&g_kv, "apn", s, (uint32_t)sizeof(s)) != DEMO_KV_OK) ||
        (strcmp(s, "cmnet") != 0))
    {
        DEMO_KV_TRACE("apn mismatch: %s\r\n", s);
        fails++;
    }

    /* 3) blob round-trip */
    for (n = 0u; n < sizeof(blob); ++n)
    {
        blob[n] = (uint8_t)(0xA0u + n);
    }
    if (demo_kv_set(&g_kv, "token", blob, (uint32_t)sizeof(blob)) != DEMO_KV_OK)
    {
        fails++;
    }
    {
        uint8_t rb[8];
        uint32_t rlen = 0u;
        (void)memset(rb, 0, sizeof(rb));
        if ((demo_kv_get(&g_kv, "token", rb, (uint32_t)sizeof(rb), &rlen) != DEMO_KV_OK) ||
            (rlen != sizeof(blob)) || (memcmp(rb, blob, sizeof(blob)) != 0))
        {
            DEMO_KV_TRACE("token mismatch\r\n");
            fails++;
        }
    }

    /* 4) same-value write suppression: writing the same value must not mark dirty */
    demo_kv_commit_done(&g_kv);
    (void)demo_kv_set_u32(&g_kv, "boot_cnt", boot);
    if (demo_kv_is_dirty(&g_kv))
    {
        DEMO_KV_TRACE("no-op write guard FAILED\r\n");
        fails++;
    }
    else
    {
        DEMO_KV_TRACE("no-op write guard OK (0 erase cycles)\r\n");
    }

    /* 5) delete + slot reuse */
    if (demo_kv_del(&g_kv, "token") != DEMO_KV_OK)
    {
        fails++;
    }
    if (demo_kv_get(&g_kv, "token", s, (uint32_t)sizeof(s), &n) != DEMO_KV_ERR_NOT_FOUND)
    {
        DEMO_KV_TRACE("delete failed\r\n");
        fails++;
    }

    /* 6) out-of-range and invalid parameters */
    if (demo_kv_set(&g_kv, "toolongkey_overflow", blob, 4u) != DEMO_KV_ERR_KEY)
    {
        fails++;
    }
    if (demo_kv_set(&g_kv, "bad key", blob, 4u) != DEMO_KV_ERR_KEY)
    {
        fails++;
    }
    {
        uint8_t big[DEMO_KV_VALUE_MAX + 1u];
        (void)memset(big, 0x11, sizeof(big));
        if (demo_kv_set(&g_kv, "apn", big, (uint32_t)sizeof(big)) != DEMO_KV_ERR_VALUE_LEN)
        {
            fails++;
        }
    }

    /* 7) compact reclaim */
    (void)demo_kv_compact(&g_kv);

    /* flush once (all the changes above are merged into one erase/write cycle) */
    DEMO_KV_TRACE("flushing...\r\n");
    if (demo_kv_flush() != DEMO_KV_OK)
    {
        fails++;
    }
    DEMO_KV_TRACE("flushed ok\r\n");

    DEMO_KV_TRACE("boot_cnt=%lu\r\n", (unsigned long)boot);
    return fails;
}

void liot_kv_demo_thread(void *argv)
{
    int fails;

    (void)argv;

    liot_rtos_task_sleep_ms(2000);

    DEMO_KV_TRACE("demo start backend=%s arena=%uB\r\n",
#ifdef DEMO_KV_BACKEND_FS
                  "internal-littlefs",
#else
                  "nvram-reserved",
#endif
                  (unsigned int)sizeof(g_kv_arena));

    if (demo_kv_init() != DEMO_KV_OK)
    {
        DEMO_KV_TRACE("init failed\r\n");
        liot_rtos_task_delete(NULL);
        return;
    }

    fails = demo_kv_selftest();
    demo_kv_dump();

#ifdef DEMO_KV_BACKEND_FS
    {
        int free_bytes = liot_internal_fs_free_size_get();
        DEMO_KV_TRACE("internal fs free=%d bytes\r\n", free_bytes);
    }
#endif

    DEMO_KV_TRACE("selftest %s (fails=%d)\r\n", (fails == 0) ? "PASS" : "FAIL", fails);
    DEMO_KV_TRACE("demo done\r\n");

    liot_rtos_task_delete(NULL);
}
