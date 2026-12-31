/**
 * @file test_demo_button_touchtest_core.c
 * @brief Host tests for the Touch Test geometry, hit test, grid and probe rules
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-17
 * @version 1.0
 */

#include "unity.h"

#include <stdint.h>

#include "demo_button_touchtest_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static demo_button_touchtest_geometry_t geometry_360(void)
{
    demo_button_touchtest_geometry_t geometry;

    demo_button_touchtest_geometry_default(360, 360, &geometry);
    return geometry;
}

static void test_geometry_defaults(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();

    TEST_ASSERT_EQUAL_INT32(360, geometry.width);
    TEST_ASSERT_EQUAL_INT32(360, geometry.height);
    TEST_ASSERT_EQUAL_INT32(45, geometry.ring_diameter);
    TEST_ASSERT_EQUAL_INT32(20, geometry.dot_size);
    TEST_ASSERT_EQUAL_INT32(22, demo_button_touchtest_ring_radius(&geometry));
    TEST_ASSERT_EQUAL_INT32(180, demo_button_touchtest_radius(&geometry));
    TEST_ASSERT_EQUAL_INT32(149, demo_button_touchtest_inner_limit(&geometry));
}

static void test_geometry_fallbacks_and_clamps(void)
{
    demo_button_touchtest_geometry_t geometry;

    /* Non-positive axes fall back independently to the 240 panel. */
    demo_button_touchtest_geometry_default(0, -1, &geometry);
    TEST_ASSERT_EQUAL_INT32(240, geometry.width);
    TEST_ASSERT_EQUAL_INT32(240, geometry.height);
    TEST_ASSERT_EQUAL_INT32(30, geometry.ring_diameter);
    TEST_ASSERT_EQUAL_INT32(13, geometry.dot_size);

    /* Small panel clamps ring/dot to their minimums. */
    demo_button_touchtest_geometry_default(100, 100, &geometry);
    TEST_ASSERT_EQUAL_INT32(28, geometry.ring_diameter);
    TEST_ASSERT_EQUAL_INT32(12, geometry.dot_size);
    TEST_ASSERT_EQUAL_INT32(50, demo_button_touchtest_radius(&geometry));
    TEST_ASSERT_EQUAL_INT32(32, demo_button_touchtest_inner_limit(&geometry));

    /* Large panel clamps ring/dot to their maximums. */
    demo_button_touchtest_geometry_default(1000, 1000, &geometry);
    TEST_ASSERT_EQUAL_INT32(72, geometry.ring_diameter);
    TEST_ASSERT_EQUAL_INT32(28, geometry.dot_size);
}

static void test_null_geometry_is_safe(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t targets[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT];
    demo_button_touchtest_point_t point = {1, 2};
    demo_button_touchtest_probe_result_t result;

    demo_button_touchtest_geometry_default(360, 360, NULL);
    demo_button_touchtest_target_positions(NULL, targets);
    demo_button_touchtest_target_positions(&geometry, NULL);
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_radius(NULL));
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_ring_radius(NULL));
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_inner_limit(NULL));
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_distance_from_center(NULL, point));
    TEST_ASSERT_FALSE(demo_button_touchtest_clamp_dot(NULL, point, &point));
    TEST_ASSERT_FALSE(demo_button_touchtest_clamp_dot(&geometry, point, NULL));
    TEST_ASSERT_EQUAL_INT32(-1, demo_button_touchtest_hit_target(NULL, targets, point));
    TEST_ASSERT_EQUAL_INT32(-1, demo_button_touchtest_hit_target(&geometry, NULL, point));
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_grid_positions(NULL, NULL));
    TEST_ASSERT_FALSE(demo_button_touchtest_probe(NULL, point, point, &result));
    TEST_ASSERT_FALSE(demo_button_touchtest_probe(&geometry, point, point, NULL));
}

static void test_target_positions_360(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t targets[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT];
    static const int32_t expected[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT][2] = {
        {180, 180}, {75, 75}, {285, 75}, {75, 285}, {285, 285},
    };
    int32_t i;

    demo_button_touchtest_target_positions(&geometry, targets);
    for (i = 0; i < DEMO_BUTTON_TOUCHTEST_TARGET_COUNT; i++) {
        TEST_ASSERT_EQUAL_INT32(expected[i][0], targets[i].x);
        TEST_ASSERT_EQUAL_INT32(expected[i][1], targets[i].y);
    }
}

static void test_dot_clamp(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t press;
    demo_button_touchtest_point_t top_left;

    press.x = 180;
    press.y = 180;
    TEST_ASSERT_TRUE(demo_button_touchtest_clamp_dot(&geometry, press, &top_left));
    TEST_ASSERT_EQUAL_INT32(170, top_left.x);
    TEST_ASSERT_EQUAL_INT32(170, top_left.y);

    press.x = 0;
    press.y = 0;
    TEST_ASSERT_TRUE(demo_button_touchtest_clamp_dot(&geometry, press, &top_left));
    TEST_ASSERT_EQUAL_INT32(0, top_left.x);
    TEST_ASSERT_EQUAL_INT32(0, top_left.y);

    press.x = 359;
    press.y = 359;
    TEST_ASSERT_TRUE(demo_button_touchtest_clamp_dot(&geometry, press, &top_left));
    TEST_ASSERT_EQUAL_INT32(340, top_left.x);
    TEST_ASSERT_EQUAL_INT32(340, top_left.y);

    press.x = 360;
    press.y = -5;
    TEST_ASSERT_TRUE(demo_button_touchtest_clamp_dot(&geometry, press, &top_left));
    TEST_ASSERT_EQUAL_INT32(340, top_left.x);
    TEST_ASSERT_EQUAL_INT32(0, top_left.y);

    /* Degenerate geometry keeps the dot inside the origin instead of underflowing. */
    geometry.width = 0;
    geometry.height = 0;
    geometry.dot_size = 0;
    press.x = 50;
    press.y = 50;
    TEST_ASSERT_TRUE(demo_button_touchtest_clamp_dot(&geometry, press, &top_left));
    TEST_ASSERT_EQUAL_INT32(0, top_left.x);
    TEST_ASSERT_EQUAL_INT32(0, top_left.y);
}

static void test_hit_target_boundaries(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t targets[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT];
    demo_button_touchtest_point_t press;

    demo_button_touchtest_target_positions(&geometry, targets);

    press.x = 180;
    press.y = 180;
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_hit_target(&geometry, targets, press));

    press.x = 85; /* 10 px right of the top-left target */
    press.y = 75;
    TEST_ASSERT_EQUAL_INT32(1, demo_button_touchtest_hit_target(&geometry, targets, press));

    /* Ring radius is 22 px: exactly on it counts, one pixel farther misses. */
    press.x = 97;
    press.y = 75;
    TEST_ASSERT_EQUAL_INT32(1, demo_button_touchtest_hit_target(&geometry, targets, press));

    press.x = 98;
    press.y = 75;
    TEST_ASSERT_EQUAL_INT32(-1, demo_button_touchtest_hit_target(&geometry, targets, press));

    press.x = 180;
    press.y = 202;
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_hit_target(&geometry, targets, press));

    press.x = 285;
    press.y = 75;
    TEST_ASSERT_EQUAL_INT32(2, demo_button_touchtest_hit_target(&geometry, targets, press));

    press.x = 75;
    press.y = 285;
    TEST_ASSERT_EQUAL_INT32(3, demo_button_touchtest_hit_target(&geometry, targets, press));

    press.x = 285;
    press.y = 285;
    TEST_ASSERT_EQUAL_INT32(4, demo_button_touchtest_hit_target(&geometry, targets, press));

    geometry.ring_diameter = 0;
    TEST_ASSERT_EQUAL_INT32(-1, demo_button_touchtest_hit_target(&geometry, targets, press));
}

static void test_distance_from_center(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t point;

    point.x = 180;
    point.y = 180;
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_distance_from_center(&geometry, point));

    point.x = 210;
    point.y = 220;
    TEST_ASSERT_EQUAL_INT32(50, demo_button_touchtest_distance_from_center(&geometry, point));

    point.x = 0;
    point.y = 0;
    TEST_ASSERT_EQUAL_INT32(254, demo_button_touchtest_distance_from_center(&geometry, point));

    /* Extreme samples are clamped per axis; the square never overflows int32. */
    point.x = INT32_MAX;
    point.y = INT32_MIN;
    TEST_ASSERT_EQUAL_INT32(45254, demo_button_touchtest_distance_from_center(&geometry, point));
}

static void test_inner_limit(void)
{
    demo_button_touchtest_geometry_t geometry;

    demo_button_touchtest_geometry_default(360, 360, &geometry);
    TEST_ASSERT_EQUAL_INT32(149, demo_button_touchtest_inner_limit(&geometry));

    demo_button_touchtest_geometry_default(240, 240, &geometry);
    TEST_ASSERT_EQUAL_INT32(99, demo_button_touchtest_inner_limit(&geometry));

    demo_button_touchtest_geometry_default(100, 100, &geometry);
    TEST_ASSERT_EQUAL_INT32(32, demo_button_touchtest_inner_limit(&geometry));

    /* Tiny panel: radius - ring - inset is negative, floored to zero. */
    demo_button_touchtest_geometry_default(20, 20, &geometry);
    TEST_ASSERT_EQUAL_INT32(0, demo_button_touchtest_inner_limit(&geometry));
}

static void test_grid_positions_360(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t points[DEMO_BUTTON_TOUCHTEST_GRID_MAX_POINTS];
    int32_t limit = demo_button_touchtest_inner_limit(&geometry);
    int32_t count;
    int32_t i;

    count = demo_button_touchtest_grid_positions(&geometry, points);
    TEST_ASSERT_EQUAL_INT32(23, count);
    TEST_ASSERT_EQUAL_INT32(120, points[0].x);
    TEST_ASSERT_EQUAL_INT32(60, points[0].y);
    TEST_ASSERT_EQUAL_INT32(240, points[20].x);
    TEST_ASSERT_EQUAL_INT32(300, points[20].y);
    TEST_ASSERT_EQUAL_INT32(68, points[21].x);
    TEST_ASSERT_EQUAL_INT32(217, points[21].y);
    TEST_ASSERT_EQUAL_INT32(292, points[22].x);
    TEST_ASSERT_EQUAL_INT32(217, points[22].y);

    /* Every lattice point is inside the target inner limit. */
    for (i = 0; i < count - DEMO_BUTTON_TOUCHTEST_GRID_ARROW_COUNT; i++) {
        TEST_ASSERT_TRUE(demo_button_touchtest_distance_from_center(&geometry, points[i]) <= limit);
    }
}

static void test_grid_positions_240(void)
{
    demo_button_touchtest_geometry_t geometry;
    demo_button_touchtest_point_t points[DEMO_BUTTON_TOUCHTEST_GRID_MAX_POINTS];
    int32_t count;

    demo_button_touchtest_geometry_default(240, 240, &geometry);
    count = demo_button_touchtest_grid_positions(&geometry, points);
    TEST_ASSERT_EQUAL_INT32(23, count);
    TEST_ASSERT_EQUAL_INT32(45, points[21].x);
    TEST_ASSERT_EQUAL_INT32(144, points[21].y);
    TEST_ASSERT_EQUAL_INT32(195, points[22].x);
    TEST_ASSERT_EQUAL_INT32(144, points[22].y);
}

static void test_probe_verdicts(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t target;
    demo_button_touchtest_point_t press;
    demo_button_touchtest_probe_result_t result;

    target.x = 180;
    target.y = 180;

    press.x = 180;
    press.y = 180;
    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(0, result.dx);
    TEST_ASSERT_EQUAL_INT32(0, result.dy);
    TEST_ASSERT_EQUAL_INT32(0, result.error);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_VERDICT_CENTERED,
                          (int)result.verdict);

    /* Tolerance is inclusive at 8 px. */
    press.x = 188;
    press.y = 180;
    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(8, result.dx);
    TEST_ASSERT_EQUAL_INT32(0, result.dy);
    TEST_ASSERT_EQUAL_INT32(8, result.error);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_VERDICT_CENTERED,
                          (int)result.verdict);

    press.x = 189;
    press.y = 180;
    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(9, result.dx);
    TEST_ASSERT_EQUAL_INT32(9, result.error);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_VERDICT_HIT,
                          (int)result.verdict);

    /* Ring radius is inclusive at 22 px, miss at 23 px. */
    press.x = 202;
    press.y = 180;
    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(22, result.error);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_VERDICT_HIT,
                          (int)result.verdict);

    press.x = 203;
    press.y = 180;
    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(23, result.error);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_VERDICT_MISS,
                          (int)result.verdict);

    /* Signed offsets keep direction: left/up is negative. */
    press.x = 170;
    press.y = 190;
    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(-10, result.dx);
    TEST_ASSERT_EQUAL_INT32(10, result.dy);
    TEST_ASSERT_EQUAL_INT32(14, result.error);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_VERDICT_HIT,
                          (int)result.verdict);

    /* Distance uses floor(sqrt), so a diagonal of 10/10 is 14, not 15. */
    press.x = 190;
    press.y = 170;
    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(10, result.dx);
    TEST_ASSERT_EQUAL_INT32(-10, result.dy);
    TEST_ASSERT_EQUAL_INT32(14, result.error);
}

static void test_probe_extreme_press_does_not_overflow(void)
{
    demo_button_touchtest_geometry_t geometry = geometry_360();
    demo_button_touchtest_point_t target = {0, 0};
    demo_button_touchtest_point_t press = {INT32_MAX, INT32_MAX};
    demo_button_touchtest_probe_result_t result;

    TEST_ASSERT_TRUE(demo_button_touchtest_probe(&geometry, target, press, &result));
    TEST_ASSERT_EQUAL_INT32(DEMO_BUTTON_TOUCHTEST_AXIS_LIMIT, result.dx);
    TEST_ASSERT_EQUAL_INT32(DEMO_BUTTON_TOUCHTEST_AXIS_LIMIT, result.dy);
    TEST_ASSERT_EQUAL_INT32(45254, result.error);
    TEST_ASSERT_EQUAL_INT((int)DEMO_BUTTON_TOUCHTEST_VERDICT_MISS,
                          (int)result.verdict);
}

int main(void)
{
    UNITY_BEGIN();

    RUN_TEST(test_geometry_defaults);
    RUN_TEST(test_geometry_fallbacks_and_clamps);
    RUN_TEST(test_null_geometry_is_safe);
    RUN_TEST(test_target_positions_360);
    RUN_TEST(test_dot_clamp);
    RUN_TEST(test_hit_target_boundaries);
    RUN_TEST(test_distance_from_center);
    RUN_TEST(test_inner_limit);
    RUN_TEST(test_grid_positions_360);
    RUN_TEST(test_grid_positions_240);
    RUN_TEST(test_probe_verdicts);
    RUN_TEST(test_probe_extreme_press_does_not_overflow);

    return UNITY_END();
}
