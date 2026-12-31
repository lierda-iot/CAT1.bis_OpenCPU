/**
 * @file test_demo_button_touchkey_core.c
 * @brief Host tests for the key monitor line formatting
 *
 * @details
 * The page itself needs a panel and cannot be tested here. What can be tested
 * is the part that decides whether a reviewer reads `00:00:04.181` or
 * `04.181` - the numbers that used to be a 16-bit field wrapping every 65.5 s.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-27
 * @version 1.0
 */

#include "unity.h"

#include "demo_button_touchkey_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_clock_zero_and_short(void)
{
    char line[DEMO_BUTTON_TOUCHKEY_LINE_MAX];

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_clock(0u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("00:00:00.000", line);

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_clock(999u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("00:00:00.999", line);

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_clock(1000u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("00:00:01.000", line);
}

static void test_clock_carries(void)
{
    char line[DEMO_BUTTON_TOUCHKEY_LINE_MAX];

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_clock(61834u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("00:01:01.834", line);

    /* 22 min 51.875 s: the value actually read off the panel on 2026-11-27. */
    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_clock(1371875u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("00:22:51.875", line);

    /* Hours stay two digits, so 100 h and beyond clamp instead of shifting the
     * column layout. */
    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_clock(360000000u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("99:00:00.000", line);
}

static void test_record_line(void)
{
    demo_button_pwrkey_rec_t rec = {
        .uptime_ms = 4181u,
        .seq = 7u,
        .ev = (uint8_t)DEMO_BUTTON_PWRKEY_EV_RELEASE,
        .act = (uint8_t)DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS,
    };
    char line[DEMO_BUTTON_TOUCHKEY_LINE_MAX];

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_record(&rec, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("#7 release short 00:00:04.181", line);

    rec.ev = (uint8_t)DEMO_BUTTON_PWRKEY_EV_LONGPRESS;
    rec.act = (uint8_t)DEMO_BUTTON_PWRKEY_ACT_NONE;
    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_record(&rec, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("#7 long none 00:00:04.181", line);
}

static void test_ring_and_threshold_lines(void)
{
    char line[DEMO_BUTTON_TOUCHKEY_LINE_MAX];

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_ring(8u, 32u, 8u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("ring 8/32  total 8", line);

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_ring(0u, 32u, 0u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("ring 0/32  total 0", line);

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_threshold(2000u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("long >= 2000 ms", line);
}

static void test_short_buffer_fails(void)
{
    demo_button_pwrkey_rec_t rec = {
        .uptime_ms = 4181u,
        .seq = 7u,
        .ev = (uint8_t)DEMO_BUTTON_PWRKEY_EV_RELEASE,
        .act = (uint8_t)DEMO_BUTTON_PWRKEY_ACT_SHORT_PRESS,
    };
    char line[8];

    /* A truncated line on the panel would look like a real value, so the
     * formatter must refuse rather than clip. */
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_clock(4181u, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_record(&rec, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_ring(8u, 32u, 8u, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_threshold(2000u, line, sizeof(line)));
}

static void test_screenshot_envelope(void)
{
    char line[DEMO_BUTTON_TOUCHKEY_LINE_MAX];
    uint32_t sum = 0u;

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_shot_announce(360, 360, 2u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("SCRSHOT_V1 360 360 RLE6 2", line);

    /* Out-of-range arguments must not produce a frame header the host would
     * then wait on forever. */
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_shot_announce(360, 360, 0u, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_shot_announce(0, 360, 2u, line, sizeof(line)));

    TEST_ASSERT_TRUE(demo_button_touchkey_fmt_shot_trailer(1234u, line, sizeof(line)));
    TEST_ASSERT_EQUAL_STRING("SCRSHOT_V1 END 1234", line);

    sum = demo_button_touchkey_sum_line("AB", sum);
    TEST_ASSERT_EQUAL_UINT32((uint32_t)('A' + 'B'), sum);
    sum = demo_button_touchkey_sum_line(NULL, sum);
    TEST_ASSERT_EQUAL_UINT32((uint32_t)('A' + 'B'), sum);
}

static void test_null_arguments(void)
{
    char line[DEMO_BUTTON_TOUCHKEY_LINE_MAX];

    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_clock(1u, NULL, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_record(NULL, line, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_record(NULL, NULL, 0u));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_ring(1u, 2u, 3u, NULL, sizeof(line)));
    TEST_ASSERT_FALSE(demo_button_touchkey_fmt_threshold(1u, line, 0u));
}

int main(void)
{
    UNITY_BEGIN();

    RUN_TEST(test_clock_zero_and_short);
    RUN_TEST(test_clock_carries);
    RUN_TEST(test_record_line);
    RUN_TEST(test_ring_and_threshold_lines);
    RUN_TEST(test_short_buffer_fails);
    RUN_TEST(test_screenshot_envelope);
    RUN_TEST(test_null_arguments);

    return UNITY_END();
}
