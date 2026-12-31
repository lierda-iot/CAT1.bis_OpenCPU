/**
 * @file test_boot_splash_core.c
 * @brief Host unit tests (Unity) for boot_splash_core.h: rectangles,
 *        centering, full frame, banding, GIF pacing and backlight.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#include "unity.h"

#include <stdint.h>

#include "boot_splash_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_panel_and_frame_constants(void)
{
    splash_rect_t full = splash_full_frame();

    TEST_ASSERT_EQUAL_UINT32(360u, BOOT_SPLASH_PANEL_WIDTH);
    TEST_ASSERT_EQUAL_UINT32(360u, BOOT_SPLASH_PANEL_HEIGHT);
    TEST_ASSERT_EQUAL_UINT32(2u, BOOT_SPLASH_BYTES_PER_PIXEL);
    TEST_ASSERT_EQUAL_UINT32(30u, BOOT_SPLASH_BAND_ROWS);
    TEST_ASSERT_EQUAL_UINT32(259200u, splash_frame_bytes());
    TEST_ASSERT_EQUAL_UINT16(0u, full.x);
    TEST_ASSERT_EQUAL_UINT16(0u, full.y);
    TEST_ASSERT_EQUAL_UINT16(360u, full.w);
    TEST_ASSERT_EQUAL_UINT16(360u, full.h);
}

static void test_center_exact_320x240(void)
{
    splash_rect_t r = splash_center_rect(320u, 240u, 360u, 360u);

    TEST_ASSERT_EQUAL_UINT16(20u, r.x);
    TEST_ASSERT_EQUAL_UINT16(60u, r.y);
    TEST_ASSERT_EQUAL_UINT16(320u, r.w);
    TEST_ASSERT_EQUAL_UINT16(240u, r.h);
    TEST_ASSERT_EQUAL_UINT16(339u, splash_end_x(r));
    TEST_ASSERT_EQUAL_UINT16(299u, splash_end_y(r));
}

static void test_center_full_frame_is_origin(void)
{
    splash_rect_t r = splash_center_rect(360u, 360u, 360u, 360u);

    TEST_ASSERT_EQUAL_UINT16(0u, r.x);
    TEST_ASSERT_EQUAL_UINT16(0u, r.y);
    TEST_ASSERT_EQUAL_UINT16(360u, r.w);
    TEST_ASSERT_EQUAL_UINT16(360u, r.h);
}

static void test_center_rejects_zero_and_oversize(void)
{
    splash_rect_t r;

    r = splash_center_rect(0u, 240u, 360u, 360u);
    TEST_ASSERT_EQUAL_UINT16(0u, r.w);
    r = splash_center_rect(320u, 0u, 360u, 360u);
    TEST_ASSERT_EQUAL_UINT16(0u, r.h);
    r = splash_center_rect(361u, 360u, 360u, 360u);
    TEST_ASSERT_EQUAL_UINT16(0u, r.w);
    r = splash_center_rect(360u, 361u, 360u, 360u);
    TEST_ASSERT_EQUAL_UINT16(0u, r.h);
}

static void test_center_odd_difference_floors(void)
{
    splash_rect_t r = splash_center_rect(101u, 61u, 360u, 360u);

    TEST_ASSERT_EQUAL_UINT16(129u, r.x);
    TEST_ASSERT_EQUAL_UINT16(149u, r.y);
    TEST_ASSERT_EQUAL_UINT16(101u, r.w);
    TEST_ASSERT_EQUAL_UINT16(61u, r.h);
}

static void test_rect_fits_edges(void)
{
    splash_rect_t r = {0u, 0u, 360u, 360u};

    TEST_ASSERT_TRUE(splash_rect_fits(r, 360u, 360u));
    r.x = 329u;
    r.w = 31u;
    TEST_ASSERT_TRUE(splash_rect_fits(r, 360u, 360u));
    r.x = 330u;
    TEST_ASSERT_FALSE(splash_rect_fits(r, 360u, 360u));
    r.x = 0u;
    r.y = 330u;
    r.w = 360u;
    r.h = 31u;
    TEST_ASSERT_FALSE(splash_rect_fits(r, 360u, 360u));
    r.y = 0u;
    r.h = 0u;
    TEST_ASSERT_FALSE(splash_rect_fits(r, 360u, 360u));
}

static void test_rect_bytes_and_endpoints(void)
{
    splash_rect_t r = splash_center_rect(300u, 180u, 360u, 360u);

    TEST_ASSERT_EQUAL_UINT32(108000u, splash_rect_bytes(300u, 180u));
    TEST_ASSERT_EQUAL_UINT32(21600u, splash_rect_bytes(360u, 30u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_rect_bytes(0u, 180u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_rect_bytes(300u, 0u));
    TEST_ASSERT_EQUAL_UINT16(329u, splash_end_x(r));
    TEST_ASSERT_EQUAL_UINT16(269u, splash_end_y(r));
}

static void test_rect_bytes_rejects_overflow(void)
{
    TEST_ASSERT_EQUAL_UINT32(0u, splash_rect_bytes(UINT32_MAX, 2u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_rect_bytes(65536u, 65536u));
}

static void test_band_count(void)
{
    TEST_ASSERT_EQUAL_UINT32(12u, splash_band_count(360u, 30u));
    TEST_ASSERT_EQUAL_UINT32(11u, splash_band_count(301u, 30u));
    TEST_ASSERT_EQUAL_UINT32(1u, splash_band_count(1u, 30u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_band_count(0u, 30u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_band_count(360u, 0u));
}

static void test_band_rows_cover_every_row_once(void)
{
    uint32_t count = splash_band_count(360u, 30u);
    uint32_t index;
    uint32_t total = 0u;

    TEST_ASSERT_EQUAL_UINT32(12u, count);
    for (index = 0u; index < count; ++index) {
        uint32_t rows = splash_band_rows(360u, 30u, index);

        TEST_ASSERT_EQUAL_UINT32(30u, rows);
        TEST_ASSERT_EQUAL_UINT32(index * 30u,
                                 splash_band_first_row(index, 30u));
        total += rows;
    }
    TEST_ASSERT_EQUAL_UINT32(360u, total);
}

static void test_band_rows_last_partial_and_bounds(void)
{
    TEST_ASSERT_EQUAL_UINT32(1u, splash_band_rows(301u, 30u, 10u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_band_rows(360u, 30u, 12u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_band_rows(360u, 30u, 99u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_band_rows(0u, 30u, 0u));
}

static void test_gif_period_clamps(void)
{
    TEST_ASSERT_EQUAL_UINT32(40u, splash_gif_period_ms(0u));
    TEST_ASSERT_EQUAL_UINT32(10u, splash_gif_period_ms(1u));
    TEST_ASSERT_EQUAL_UINT32(10u, splash_gif_period_ms(9u));
    TEST_ASSERT_EQUAL_UINT32(10u, splash_gif_period_ms(10u));
    TEST_ASSERT_EQUAL_UINT32(40u, splash_gif_period_ms(40u));
    TEST_ASSERT_EQUAL_UINT32(5000u, splash_gif_period_ms(5000u));
    TEST_ASSERT_EQUAL_UINT32(5000u, splash_gif_period_ms(5001u));
}

static void test_gif_pacing_sleep(void)
{
    TEST_ASSERT_EQUAL_UINT32(40u, splash_gif_pacing_sleep_ms(40u, 0u));
    TEST_ASSERT_EQUAL_UINT32(25u, splash_gif_pacing_sleep_ms(40u, 15u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_gif_pacing_sleep_ms(40u, 40u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_gif_pacing_sleep_ms(40u, 50u));
}

static void test_gif_needs_clear(void)
{
    TEST_ASSERT_FALSE(splash_gif_needs_clear(360u, 360u, 360u, 360u));
    TEST_ASSERT_TRUE(splash_gif_needs_clear(320u, 240u, 360u, 360u));
    TEST_ASSERT_TRUE(splash_gif_needs_clear(360u, 240u, 360u, 360u));
    TEST_ASSERT_FALSE(splash_gif_needs_clear(0u, 240u, 360u, 360u));
}

static void test_source_fits_and_fade(void)
{
    TEST_ASSERT_TRUE(splash_source_fits(360u, 360u));
    TEST_ASSERT_TRUE(splash_source_fits(320u, 240u));
    TEST_ASSERT_FALSE(splash_source_fits(361u, 360u));
    TEST_ASSERT_FALSE(splash_source_fits(360u, 361u));
    TEST_ASSERT_FALSE(splash_source_fits(0u, 0u));

    TEST_ASSERT_EQUAL_UINT32(30u, splash_fade_step_ms());
    TEST_ASSERT_EQUAL_UINT8(8u, splash_fade_level(1u));
    TEST_ASSERT_EQUAL_UINT8(40u, splash_fade_level(5u));
    TEST_ASSERT_EQUAL_UINT8(72u, splash_fade_level(9u));
    TEST_ASSERT_EQUAL_UINT8(80u, splash_fade_level(10u));
    TEST_ASSERT_EQUAL_UINT8(80u, splash_fade_level(99u));
    TEST_ASSERT_EQUAL_UINT32(259200u, splash_gif_canvas_bytes(360u, 360u));
    TEST_ASSERT_EQUAL_UINT32(0u, splash_gif_canvas_bytes(0u, 360u));
}

static void test_boot_stop_rules(void)
{
    TEST_ASSERT_EQUAL_UINT32(3500u, BOOT_SPLASH_BOOT_MAX_MS);
    TEST_ASSERT_FALSE(splash_boot_should_stop(0u, 0u));
    TEST_ASSERT_FALSE(splash_boot_should_stop(0u,
                                              BOOT_SPLASH_BOOT_MAX_MS - 1u));
    TEST_ASSERT_TRUE(splash_boot_should_stop(0u,
                                             BOOT_SPLASH_BOOT_MAX_MS));
    TEST_ASSERT_TRUE(splash_boot_should_stop(1u, 0u));
    TEST_ASSERT_TRUE(splash_boot_should_stop(1u,
                                             BOOT_SPLASH_BOOT_MAX_MS));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_panel_and_frame_constants);
    RUN_TEST(test_center_exact_320x240);
    RUN_TEST(test_center_full_frame_is_origin);
    RUN_TEST(test_center_rejects_zero_and_oversize);
    RUN_TEST(test_center_odd_difference_floors);
    RUN_TEST(test_rect_fits_edges);
    RUN_TEST(test_rect_bytes_and_endpoints);
    RUN_TEST(test_rect_bytes_rejects_overflow);
    RUN_TEST(test_band_count);
    RUN_TEST(test_band_rows_cover_every_row_once);
    RUN_TEST(test_band_rows_last_partial_and_bounds);
    RUN_TEST(test_gif_period_clamps);
    RUN_TEST(test_gif_pacing_sleep);
    RUN_TEST(test_gif_needs_clear);
    RUN_TEST(test_source_fits_and_fade);
    RUN_TEST(test_boot_stop_rules);
    return UNITY_END();
}
