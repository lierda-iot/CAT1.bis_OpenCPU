/**
 * @file test_demo_kv_core.c
 * @brief Host unit tests for kv_core.h (Unity)
 *
 * @details
 * All cases run only on an in-RAM arena and never touch NVRAM / flash, so the KV table layout,
 * lookup, create/update/delete, wear protection and self-healing are verified on the dev host.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-10-18
 * @version 1.0
 */

#include "unity.h"

#include "kv_core.h"

#define BIG_ARENA_SIZE 2048u
#define SMALL_ARENA_SLOTS 2u
#define SMALL_ARENA_SIZE ((uint32_t)(DEMO_KV_HEADER_SIZE + (SMALL_ARENA_SLOTS * DEMO_KV_SLOT_SIZE)))

static uint8_t g_big[BIG_ARENA_SIZE];
static uint8_t g_small[SMALL_ARENA_SIZE];

void setUp(void)
{
}

void tearDown(void)
{
}

/* -------------------------------------------------------------------------
 * Basic utilities
 * ------------------------------------------------------------------------- */

static void test_crc8_vector_and_sensitivity(void)
{
    /* standard check value of CRC-8 (poly 0x07, init 0x00, non-reflected) over "123456789" is 0xF4 */
    TEST_ASSERT_EQUAL_UINT8(0xF4u, demo_kv_crc8((const uint8_t *)"123456789", 9u));
    TEST_ASSERT_EQUAL_UINT8(0x00u, demo_kv_crc8((const uint8_t *)"\x00\x00\x00\x00", 4u));

    /* a single-bit flip must change the result */
    {
        uint8_t a[2];
        uint8_t b[2];
        a[0] = 0x5Au;
        a[1] = 0x3Cu;
        b[0] = 0x5Au;
        b[1] = 0x3Du;
        TEST_ASSERT_NOT_EQUAL(demo_kv_crc8(a, 2u), demo_kv_crc8(b, 2u));
    }
    TEST_ASSERT_EQUAL_UINT8(0x00u, demo_kv_crc8(NULL, 4u));
}

static void test_key_validation_rules(void)
{
    TEST_ASSERT_TRUE(demo_kv_key_is_valid("a"));
    TEST_ASSERT_TRUE(demo_kv_key_is_valid("apn"));
    TEST_ASSERT_TRUE(demo_kv_key_is_valid("dev.001"));
    TEST_ASSERT_TRUE(demo_kv_key_is_valid("A_b-9"));
    TEST_ASSERT_TRUE(demo_kv_key_is_valid("0123456789abcde")); /* exactly 15 */

    TEST_ASSERT_FALSE(demo_kv_key_is_valid(NULL));
    TEST_ASSERT_FALSE(demo_kv_key_is_valid(""));               /* empty */
    TEST_ASSERT_FALSE(demo_kv_key_is_valid("0123456789abcdef")); /* 16, too long */
    TEST_ASSERT_FALSE(demo_kv_key_is_valid("bad key"));          /* space */
    TEST_ASSERT_FALSE(demo_kv_key_is_valid("bad/key"));          /* path separator */
    TEST_ASSERT_FALSE(demo_kv_key_is_valid("bad:key"));          /* colon */
    TEST_ASSERT_FALSE(demo_kv_key_is_valid("bad=key"));          /* equals sign */
}

static void test_layout_and_capacity_math(void)
{
    /* default config: 8B header + 84B slots; a 2048B arena holds 24 slots (24B reserved) */
    TEST_ASSERT_EQUAL_UINT32(84u, DEMO_KV_SLOT_SIZE);
    TEST_ASSERT_EQUAL_UINT32(24u, demo_kv_slot_count_for(BIG_ARENA_SIZE));
    TEST_ASSERT_EQUAL_UINT32(0u, demo_kv_slot_count_for(DEMO_KV_HEADER_SIZE)); /* no slot fits */
    TEST_ASSERT_EQUAL_UINT32(12u, demo_kv_slot_count_for(1024u));

    /* slot layout offsets are self-consistent */
    TEST_ASSERT_EQUAL_UINT32(DEMO_KV_SLOT_SIZE - 1u, DEMO_KV_SLOT_OFF_CRC);
    TEST_ASSERT_EQUAL_UINT32(19u, DEMO_KV_SLOT_OFF_VAL);
}

/* -------------------------------------------------------------------------
 * Lifecycle
 * ------------------------------------------------------------------------- */

static void test_mount_blank_arena_formats(void)
{
    demo_kv_t kv;
    bool did_format = false;
    int rc;

    (void)memset(g_big, 0xFFu, sizeof(g_big)); /* simulate erased flash */

    rc = demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, &did_format);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, rc);
    TEST_ASSERT_TRUE(did_format);
    TEST_ASSERT_TRUE(kv.mounted);
    TEST_ASSERT_EQUAL_UINT32(24u, kv.slot_count);
    TEST_ASSERT_EQUAL_UINT32(0u, kv.used);
    TEST_ASSERT_TRUE(demo_kv_header_ok(&kv));
    TEST_ASSERT_TRUE(kv.dirty); /* the first power-on must flush once */

    /* invalid parameters */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_mount(&kv, NULL, BIG_ARENA_SIZE, NULL));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_mount(&kv, g_big, 4u, NULL));
}

/* -------------------------------------------------------------------------
 * Create / update / delete / query
 * ------------------------------------------------------------------------- */

static void test_set_get_blob_roundtrip(void)
{
    demo_kv_t kv;
    uint8_t val[DEMO_KV_VALUE_MAX];
    uint8_t out[DEMO_KV_VALUE_MAX];
    uint32_t n = 0u;
    uint32_t i;

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, NULL));

    for (i = 0u; i < sizeof(val); ++i)
    {
        val[i] = (uint8_t)(0xA0u + i);
    }
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set(&kv, "token", val, (uint32_t)sizeof(val)));
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);

    (void)memset(out, 0x00u, sizeof(out));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get(&kv, "token", out, (uint32_t)sizeof(out), &n));
    TEST_ASSERT_EQUAL_UINT32(DEMO_KV_VALUE_MAX, n);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(val, out, DEMO_KV_VALUE_MAX);

    /* buffer too small */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_BUF_SMALL, demo_kv_get(&kv, "token", out, 8u, &n));

    /* key does not exist */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NOT_FOUND, demo_kv_get(&kv, "nope", out, sizeof(out), &n));

    /* an empty value (length 0) is also a valid record */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set(&kv, "empty", NULL, 0u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get(&kv, "empty", out, sizeof(out), &n));
    TEST_ASSERT_EQUAL_UINT32(0u, n);
}

static void test_typed_u32_i32_and_str(void)
{
    demo_kv_t kv;
    uint32_t u = 0u;
    int32_t i32 = 0;
    char s[32];

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, NULL));

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "boot_cnt", 0xDEADBEEFu));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&kv, "boot_cnt", &u));
    TEST_ASSERT_EQUAL_UINT32(0xDEADBEEFu, u);

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_i32(&kv, "tz_offset", -480));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_i32(&kv, "tz_offset", &i32));
    TEST_ASSERT_EQUAL_INT32(-480, i32);

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_str(&kv, "apn", "cmnet"));
    (void)memset(s, 0, sizeof(s));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_str(&kv, "apn", s, (uint32_t)sizeof(s)));
    TEST_ASSERT_EQUAL_STRING("cmnet", s);

    /* an over-long value must be rejected */
    {
        uint8_t big[DEMO_KV_VALUE_MAX + 1u];
        (void)memset(big, 0x11u, sizeof(big));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_VALUE_LEN, demo_kv_set(&kv, "apn", big, (uint32_t)sizeof(big)));
    }

    /* an invalid key must be rejected */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_KEY, demo_kv_set(&kv, "bad key", "x", 1u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_KEY, demo_kv_get(&kv, "bad key", s, sizeof(s), NULL));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_KEY, demo_kv_del(&kv, "bad key"));
}

static void test_update_in_place_and_noop_write_guard(void)
{
    demo_kv_t kv;
    uint32_t u = 0u;

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, NULL));

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "cnt", 7u));
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);
    demo_kv_commit_done(&kv); /* simulate an already flushed image */

    /* change to a different value -> marks dirty, slot count unchanged (in-place update) */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "cnt", 8u));
    TEST_ASSERT_TRUE(demo_kv_is_dirty(&kv));
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&kv, "cnt", &u));
    TEST_ASSERT_EQUAL_UINT32(8u, u);
    demo_kv_commit_done(&kv);

    /* writing exactly the same value -> not marked dirty (core wear-protection path) */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "cnt", 8u));
    TEST_ASSERT_FALSE(demo_kv_is_dirty(&kv));
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);
}

static void test_delete_and_slot_reuse(void)
{
    demo_kv_t kv;
    uint32_t u = 0u;

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, NULL));

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "a", 1u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_del(&kv, "a"));
    TEST_ASSERT_EQUAL_UINT32(0u, kv.used);
    TEST_ASSERT_EQUAL_UINT32(1u, kv.dead);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NOT_FOUND, demo_kv_get_u32(&kv, "a", &u));

    /* write the same key again: allocation priority is FREE > DEAD > CORRUPT, so with
     * 23 FREE slots left the DEAD slot is not reused (dead stays 1). */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "a", 2u));
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);
    TEST_ASSERT_EQUAL_UINT32(1u, kv.dead);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&kv, "a", &u));
    TEST_ASSERT_EQUAL_UINT32(2u, u);

    /* delete a key that does not exist */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NOT_FOUND, demo_kv_del(&kv, "ghost"));

    /* small arena: when full, a DEAD slot must be reused (otherwise writes never succeed) */
    {
        demo_kv_t k2;
        (void)memset(g_small, 0xFFu, sizeof(g_small));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&k2, g_small, SMALL_ARENA_SIZE, NULL));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&k2, "x", 1u));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&k2, "y", 2u));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NO_SPACE, demo_kv_set_u32(&k2, "z", 3u));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_del(&k2, "x"));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&k2, "z", 3u));
        TEST_ASSERT_EQUAL_UINT32(2u, k2.used);
        TEST_ASSERT_EQUAL_UINT32(0u, k2.dead);
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&k2, "z", &u));
        TEST_ASSERT_EQUAL_UINT32(3u, u);
    }
}

static void test_capacity_exhausted_and_full_table(void)
{
    demo_kv_t kv;
    char key[DEMO_KV_KEY_MAX + 1u];
    uint32_t i;
    uint32_t u = 0u;

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, NULL));

    for (i = 0u; i < 24u; ++i)
    {
        /* k0 .. k23 */
        (void)memset(key, 0, sizeof(key));
        key[0] = 'k';
        {
            uint32_t v = i;
            uint32_t pos = 1u;
            char tmp[8];
            uint32_t tp = 0u;
            if (v == 0u)
            {
                tmp[tp++] = '0';
            }
            while (v > 0u)
            {
                tmp[tp++] = (char)('0' + (v % 10u));
                v /= 10u;
            }
            while (tp > 0u)
            {
                key[pos++] = tmp[--tp];
            }
            key[pos] = '\0';
        }
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, key, i * 3u));
    }
    TEST_ASSERT_EQUAL_UINT32(24u, kv.used);
    TEST_ASSERT_EQUAL_UINT32(0u, demo_kv_free_slots(&kv));

    /* table full */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NO_SPACE, demo_kv_set_u32(&kv, "overflow", 1u));

    /* after deleting one, writes succeed again */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_del(&kv, "k23"));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "overflow", 99u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&kv, "overflow", &u));
    TEST_ASSERT_EQUAL_UINT32(99u, u);
}

static void test_corrupt_slot_is_reclaimed(void)
{
    demo_kv_t kv;
    uint8_t *slot0;
    uint32_t u = 0u;

    (void)memset(g_small, 0xFFu, sizeof(g_small));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_small, SMALL_ARENA_SIZE, NULL));
    TEST_ASSERT_EQUAL_UINT32(SMALL_ARENA_SLOTS, kv.slot_count);

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "a", 0x11111111u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "b", 0x22222222u));
    TEST_ASSERT_EQUAL_UINT32(2u, kv.used);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NO_SPACE, demo_kv_set_u32(&kv, "c", 3u));

    /* deliberately corrupt the value area of slot0 -> CRC mismatch */
    slot0 = &g_small[DEMO_KV_HEADER_SIZE];
    slot0[DEMO_KV_SLOT_OFF_VAL] ^= 0xFFu;
    demo_kv_recount(&kv);
    TEST_ASSERT_EQUAL_UINT32(1u, kv.corrupt);
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NOT_FOUND, demo_kv_get_u32(&kv, "a", &u));

    /* the table is full with no FREE/DEAD slots, so only the corrupted slot can be reclaimed */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "c", 0x33333333u));
    TEST_ASSERT_EQUAL_UINT32(2u, kv.used);
    TEST_ASSERT_EQUAL_UINT32(0u, kv.corrupt);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&kv, "c", &u));
    TEST_ASSERT_EQUAL_UINT32(0x33333333u, u);
}

static void test_compaction_reclaims_dead_slots(void)
{
    demo_kv_t kv;
    uint32_t u = 0u;

    (void)memset(g_small, 0xFFu, sizeof(g_small));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_small, SMALL_ARENA_SIZE, NULL));

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "a", 1u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "b", 2u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_del(&kv, "a"));
    TEST_ASSERT_EQUAL_UINT32(1u, kv.dead);
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_compact(&kv));
    TEST_ASSERT_EQUAL_UINT32(0u, kv.dead);
    TEST_ASSERT_EQUAL_UINT32(1u, kv.used);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&kv, "b", &u));
    TEST_ASSERT_EQUAL_UINT32(2u, u);

    /* without DEAD/CORRUPT, compact is a no-op and must not mark dirty */
    demo_kv_commit_done(&kv);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_compact(&kv));
    TEST_ASSERT_FALSE(demo_kv_is_dirty(&kv));
}

static void test_remount_persists_data(void)
{
    demo_kv_t kv1;
    demo_kv_t kv2;
    bool did_format = false;
    uint32_t u = 0u;

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv1, g_big, BIG_ARENA_SIZE, &did_format));
    TEST_ASSERT_TRUE(did_format);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv1, "boot_cnt", 42u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_str(&kv1, "apn", "cmiot"));
    demo_kv_commit_done(&kv1); /* simulate flush: the mirror already matches the persistent area */

    /* power-loss restart: the arena content is unchanged, remounting must not trigger a format */
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv2, g_big, BIG_ARENA_SIZE, &did_format));
    TEST_ASSERT_FALSE(did_format);
    TEST_ASSERT_FALSE(kv2.dirty);
    TEST_ASSERT_EQUAL_UINT32(2u, kv2.used);
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_u32(&kv2, "boot_cnt", &u));
    TEST_ASSERT_EQUAL_UINT32(42u, u);
    {
        char s[32];
        (void)memset(s, 0, sizeof(s));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_get_str(&kv2, "apn", s, (uint32_t)sizeof(s)));
        TEST_ASSERT_EQUAL_STRING("cmiot", s);
    }
}

static void test_enumeration_lists_all_keys(void)
{
    demo_kv_t kv;
    uint32_t cursor = 0u;
    char key[DEMO_KV_KEY_MAX + 1u];
    uint32_t vlen = 0u;
    int found_a = 0;
    int found_b = 0;
    int found_c = 0;
    int total = 0;

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, NULL));

    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_u32(&kv, "alpha", 1u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set_str(&kv, "beta", "two"));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_set(&kv, "gamma", "333", 3u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_del(&kv, "beta")); /* must not be enumerated */

    while (demo_kv_next(&kv, &cursor, key, (uint32_t)sizeof(key), &vlen) == DEMO_KV_OK)
    {
        total++;
        if (strcmp(key, "alpha") == 0)
        {
            found_a = 1;
            TEST_ASSERT_EQUAL_UINT32(4u, vlen);
        }
        else if (strcmp(key, "beta") == 0)
        {
            found_b = 1;
        }
        else if (strcmp(key, "gamma") == 0)
        {
            found_c = 1;
            TEST_ASSERT_EQUAL_UINT32(3u, vlen);
        }
    }
    TEST_ASSERT_EQUAL_INT(2, total);
    TEST_ASSERT_EQUAL_INT(1, found_a);
    TEST_ASSERT_EQUAL_INT(0, found_b);
    TEST_ASSERT_EQUAL_INT(1, found_c);
}

static void test_invalid_params_rejected(void)
{
    demo_kv_t kv;
    uint8_t out[8];
    uint32_t n = 0u;

    (void)memset(g_big, 0xFFu, sizeof(g_big));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_OK, demo_kv_mount(&kv, g_big, BIG_ARENA_SIZE, NULL));

    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_get(&kv, "a", NULL, sizeof(out), &n));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_get(&kv, "a", out, 0u, &n));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_set(&kv, "a", NULL, 4u));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_get_u32(&kv, "a", NULL));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_set_str(&kv, "a", NULL));
    TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_PARAM, demo_kv_next(&kv, NULL, (char *)out, sizeof(out), &n));
    TEST_ASSERT_FALSE(demo_kv_is_dirty(NULL));

    /* unmounted context */
    {
        demo_kv_t empty;
        (void)memset(&empty, 0, sizeof(empty));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NOT_MOUNTED, demo_kv_set(&empty, "a", "x", 1u));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NOT_MOUNTED, demo_kv_del(&empty, "a"));
        TEST_ASSERT_EQUAL_INT(DEMO_KV_ERR_NOT_MOUNTED, demo_kv_compact(&empty));
        TEST_ASSERT_EQUAL_UINT32(0u, demo_kv_free_slots(&empty));
    }
}

int main(int argc, char **argv)
{
    (void)UnityParseOptions(argc, argv);
    UNITY_BEGIN();
    RUN_TEST(test_crc8_vector_and_sensitivity);
    RUN_TEST(test_key_validation_rules);
    RUN_TEST(test_layout_and_capacity_math);
    RUN_TEST(test_mount_blank_arena_formats);
    RUN_TEST(test_set_get_blob_roundtrip);
    RUN_TEST(test_typed_u32_i32_and_str);
    RUN_TEST(test_update_in_place_and_noop_write_guard);
    RUN_TEST(test_delete_and_slot_reuse);
    RUN_TEST(test_capacity_exhausted_and_full_table);
    RUN_TEST(test_corrupt_slot_is_reclaimed);
    RUN_TEST(test_compaction_reclaims_dead_slots);
    RUN_TEST(test_remount_persists_data);
    RUN_TEST(test_enumeration_lists_all_keys);
    RUN_TEST(test_invalid_params_rejected);
    return UNITY_END();
}
