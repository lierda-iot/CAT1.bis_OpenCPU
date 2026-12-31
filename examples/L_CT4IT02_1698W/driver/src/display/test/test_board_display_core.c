/**
 * @file test_board_display_core.c
 * @brief Host tests for the pure rotation/MADCTL/touch contract.
 */

#include "unity.h"

#include "board_display_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_rotation_values_validate(void)
{
    TEST_ASSERT_TRUE(board_display_rotation_valid(0u));
    TEST_ASSERT_TRUE(board_display_rotation_valid(90u));
    TEST_ASSERT_TRUE(board_display_rotation_valid(180u));
    TEST_ASSERT_TRUE(board_display_rotation_valid(270u));
    TEST_ASSERT_FALSE(board_display_rotation_valid(45u));
    TEST_ASSERT_FALSE(board_display_rotation_valid(360u));
}

static void test_hw_v02_backlight_enable_pin(void)
{
#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    TEST_ASSERT_EQUAL_INT(101, board_display_backlight_enable_pin());
    TEST_ASSERT_EQUAL_UINT32(10u, board_display_backlight_enable_delay_ms());
#else
    TEST_ASSERT_EQUAL_INT(-1, board_display_backlight_enable_pin());
    TEST_ASSERT_EQUAL_UINT32(0u, board_display_backlight_enable_delay_ms());
#endif
}

static void test_backlight_hw_level_mapping(void)
{
    TEST_ASSERT_EQUAL_UINT8(90u, board_display_backlight_hw_level(10u));
    TEST_ASSERT_EQUAL_UINT8(75u, board_display_backlight_hw_level(25u));
    TEST_ASSERT_EQUAL_UINT8(50u, board_display_backlight_hw_level(50u));
    TEST_ASSERT_EQUAL_UINT8(25u, board_display_backlight_hw_level(75u));
    TEST_ASSERT_EQUAL_UINT8(20u, board_display_backlight_hw_level(80u));
    TEST_ASSERT_EQUAL_UINT8(10u, board_display_backlight_hw_level(90u));
    TEST_ASSERT_EQUAL_UINT8(10u, board_display_backlight_hw_level(100u));
    TEST_ASSERT_EQUAL_UINT8(10u, board_display_backlight_hw_level(150u));
}

static void test_madctl_table_values(void)
{
    uint8_t madctl = 0u;

    TEST_ASSERT_TRUE(board_display_gc9b72_madctl(90u, &madctl));
    TEST_ASSERT_EQUAL_HEX8(0x68u, madctl);
    TEST_ASSERT_TRUE(board_display_gc9b72_madctl(180u, &madctl));
    TEST_ASSERT_EQUAL_HEX8(0xC8u, madctl);
    TEST_ASSERT_TRUE(board_display_gc9b72_madctl(270u, &madctl));
    TEST_ASSERT_EQUAL_HEX8(0xA8u, madctl);
    TEST_ASSERT_FALSE(board_display_gc9b72_madctl(0u, &madctl));
    TEST_ASSERT_FALSE(board_display_gc9b72_madctl(45u, &madctl));
    TEST_ASSERT_FALSE(board_display_gc9b72_madctl(180u, NULL));
}

static void assert_point(uint32_t rotation, int32_t raw_x, int32_t raw_y,
                         int32_t want_x, int32_t want_y)
{
    int32_t x = -1;
    int32_t y = -1;

    TEST_ASSERT_TRUE(board_display_touch_map(rotation, 360, 360, raw_x, raw_y, &x, &y));
    TEST_ASSERT_EQUAL_INT32(want_x, x);
    TEST_ASSERT_EQUAL_INT32(want_y, y);
}

static void test_touch_map_identity(void)
{
    assert_point(0u, 0, 0, 0, 0);
    assert_point(0u, 359, 359, 359, 359);
}

static void test_touch_map_180_corners(void)
{
    assert_point(180u, 0, 0, 359, 359);
    assert_point(180u, 359, 0, 0, 359);
    assert_point(180u, 0, 359, 359, 0);
    assert_point(180u, 359, 359, 0, 0);
}

static void test_touch_map_90_corners(void)
{
    assert_point(90u, 0, 0, 0, 359);
    assert_point(90u, 359, 0, 0, 0);
    assert_point(90u, 0, 359, 359, 359);
    assert_point(90u, 359, 359, 359, 0);
}

static void test_touch_map_270_corners(void)
{
    assert_point(270u, 0, 0, 359, 0);
    assert_point(270u, 359, 0, 359, 359);
    assert_point(270u, 0, 359, 0, 0);
    assert_point(270u, 359, 359, 0, 359);
}

static void test_touch_map_rejects_bad_args(void)
{
    int32_t x = 7;
    int32_t y = 9;

    TEST_ASSERT_FALSE(board_display_touch_map(180u, 0, 360, 1, 1, &x, &y));
    TEST_ASSERT_FALSE(board_display_touch_map(180u, 360, 360, 1, 1, NULL, &y));
    TEST_ASSERT_FALSE(board_display_touch_map(180u, 360, 360, 1, 1, &x, NULL));
    TEST_ASSERT_FALSE(board_display_touch_map(45u, 360, 360, 1, 1, &x, &y));
    TEST_ASSERT_EQUAL_INT32(7, x);
    TEST_ASSERT_EQUAL_INT32(9, y);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_rotation_values_validate);
    RUN_TEST(test_hw_v02_backlight_enable_pin);
    RUN_TEST(test_backlight_hw_level_mapping);
    RUN_TEST(test_madctl_table_values);
    RUN_TEST(test_touch_map_identity);
    RUN_TEST(test_touch_map_180_corners);
    RUN_TEST(test_touch_map_90_corners);
    RUN_TEST(test_touch_map_270_corners);
    RUN_TEST(test_touch_map_rejects_bad_args);
    return UNITY_END();
}
