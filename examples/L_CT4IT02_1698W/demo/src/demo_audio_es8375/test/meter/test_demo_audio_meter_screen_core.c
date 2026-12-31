/*
 * test_demo_audio_meter_screen_core.c - the AT+SCRSHOT frame envelope.
 *
 * The envelope is the contract between this firmware and screen_shot.py on the host.
 * Every case here is a way the two could disagree: an announce line the host
 * cannot match, a trailer it cannot find, a checksum that misses a lost line, or
 * a scale the payload encoder would reject while the announce already promised it.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 2.0
 */

#include <string.h>

#include "demo_audio_meter_screen_core.h"
#include "unity.h"

void setUp(void)
{
}

void tearDown(void)
{
}

/* The exact announce line screen_shot.py matches, and the only place the host learns
 * the frame size without decoding it. */
static void test_announce_names_the_frame_and_the_encoding(void)
{
    char buf[DEMO_AUDIO_METER_SCREEN_ANNOUNCE_MAX];
    size_t len = demo_audio_meter_screen_announce(buf, sizeof(buf), 360, 360, 2u);

    TEST_ASSERT_EQUAL_STRING("SCRSHOT_V1 360 360 RLE6 2", buf);
    TEST_ASSERT_EQUAL_UINT(strlen(buf), (unsigned)len);
}

/* A buffer one byte short must be refused, not truncated into something that
 * looks like an announce line. */
static void test_announce_refuses_a_short_buffer(void)
{
    char buf[DEMO_AUDIO_METER_SCREEN_ANNOUNCE_MAX];

    TEST_ASSERT_EQUAL_UINT(0u, (unsigned)demo_audio_meter_screen_announce(buf, 8u,
                                                                      360, 360,
                                                                      2u));
    TEST_ASSERT_EQUAL_STRING("", buf);
    TEST_ASSERT_EQUAL_UINT(0u, (unsigned)demo_audio_meter_screen_announce(NULL,
                                                                      64u, 360,
                                                                      360, 2u));
    /* Zero dimensions and an out-of-range scale are not a frame. */
    TEST_ASSERT_EQUAL_UINT(0u, (unsigned)demo_audio_meter_screen_announce(buf,
                                                                      sizeof(buf),
                                                                      0, 360, 2u));
    TEST_ASSERT_EQUAL_UINT(0u, (unsigned)demo_audio_meter_screen_announce(buf,
                                                                      sizeof(buf),
                                                                      360, 360,
                                                                      9u));
}

static void test_trailer_carries_the_sum(void)
{
    char buf[DEMO_AUDIO_METER_SCREEN_TRAILER_MAX];
    size_t len = demo_audio_meter_screen_trailer(buf, sizeof(buf), 123456u);

    TEST_ASSERT_EQUAL_STRING("SCRSHOT_V1 END 123456", buf);
    TEST_ASSERT_EQUAL_UINT(strlen(buf), (unsigned)len);
    TEST_ASSERT_EQUAL_UINT(0u, (unsigned)demo_audio_meter_screen_trailer(buf, 8u,
                                                                      1u));
    TEST_ASSERT_EQUAL_STRING("", buf);
}

/* The checksum is the sum of the line's characters, accumulated over the frame,
 * and must not saturate on a realistic frame: 60 payload lines of 500 characters
 * at 0xFF would be 15 000, far inside 32 bits. */
static void test_checksum_accumulates_lines(void)
{
    uint32_t sum = 0u;
    uint32_t i;

    sum = demo_audio_meter_screen_checksum("SHOT END 180", sum);
    TEST_ASSERT_EQUAL_UINT32(750u, sum);
    TEST_ASSERT_EQUAL_UINT32(0u, demo_audio_meter_screen_checksum(NULL, 0u));

    for (i = 0u; i < 60u; i++) {
        char line[501];

        memset(line, 0x7f, sizeof(line) - 1u);
        line[sizeof(line) - 1u] = '\0';
        sum = demo_audio_meter_screen_checksum(line, sum);
    }
    TEST_ASSERT_EQUAL_UINT32(750u + 60u * 500u * (uint32_t)0x7f, sum);
}

/* The reason the trailer exists: a payload line that never arrives leaves the
 * total short, and the host must see that instead of decoding a half frame. */
static void test_checksum_notices_a_lost_line(void)
{
    uint32_t clean = 0u;
    uint32_t dirty = 0u;

    clean = demo_audio_meter_screen_checksum("SHOT 1 2 0000 010001", clean);
    clean = demo_audio_meter_screen_checksum("SHOT 2 2 0000 010002", clean);
    clean = demo_audio_meter_screen_checksum("SHOT END 180", clean);

    dirty = demo_audio_meter_screen_checksum("SHOT 1 2 0000 010001", dirty);
    dirty = demo_audio_meter_screen_checksum("SHOT END 180", dirty);

    TEST_ASSERT_TRUE(clean != dirty);
}

/* Whatever the host asks for, the payload encoder must receive a scale it
 * accepts: 0 and out-of-range values fall back instead of failing the frame. */
static void test_scale_falls_back_to_a_usable_value(void)
{
    TEST_ASSERT_EQUAL_UINT32(2u, demo_audio_meter_screen_scale_or_default(0));
    TEST_ASSERT_EQUAL_UINT32(1u, demo_audio_meter_screen_scale_or_default(1));
    TEST_ASSERT_EQUAL_UINT32(4u, demo_audio_meter_screen_scale_or_default(4));
    TEST_ASSERT_EQUAL_UINT32(2u, demo_audio_meter_screen_scale_or_default(5));
    TEST_ASSERT_EQUAL_UINT32(2u, demo_audio_meter_screen_scale_or_default(-3));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_announce_names_the_frame_and_the_encoding);
    RUN_TEST(test_announce_refuses_a_short_buffer);
    RUN_TEST(test_trailer_carries_the_sum);
    RUN_TEST(test_checksum_accumulates_lines);
    RUN_TEST(test_checksum_notices_a_lost_line);
    RUN_TEST(test_scale_falls_back_to_a_usable_value);
    return UNITY_END();
}
