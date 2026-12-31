#include "unity.h"

#include <string.h>

#include "location_core_utils.h"
#include "location_ui_layout.h"
#include "ui_disc.h"

void setUp(void)
{
}

void tearDown(void)
{
}

void test_coordinate_positive_negative_direction(void)
{
    char buf[64];
    location_format_coordinate(buf, sizeof(buf), 302741500, 'N', 'S');
    TEST_ASSERT_EQUAL_STRING("30.2741500 N", buf);
    location_format_coordinate(buf, sizeof(buf), -302741500, 'N', 'S');
    TEST_ASSERT_EQUAL_STRING("30.2741500 S", buf);
    location_format_coordinate(buf, sizeof(buf), 1201551000, 'E', 'W');
    TEST_ASSERT_EQUAL_STRING("120.1551000 E", buf);
    location_format_coordinate(buf, sizeof(buf), -1201551000, 'E', 'W');
    TEST_ASSERT_EQUAL_STRING("120.1551000 W", buf);
}

void test_compact_format_no_space_negative(void)
{
    char buf[64];
    location_format_coordinate_compact(buf, sizeof(buf), 1201551000);
    TEST_ASSERT_EQUAL_STRING("120.1551000", buf);
    location_format_coordinate_compact(buf, sizeof(buf), -1201551000);
    TEST_ASSERT_EQUAL_STRING("-120.1551000", buf);
    location_format_coordinate_compact(buf, sizeof(buf), 0);
    TEST_ASSERT_EQUAL_STRING("0.0000000", buf);
}

void test_boundary_and_truncation(void)
{
    char buf[64];
    location_format_coordinate(buf, sizeof(buf), INT32_MIN, 'N', 'S');
    TEST_ASSERT_EQUAL_STRING("214.7483648 S", buf);
    location_format_coordinate(buf, sizeof(buf), -9999999, 'N', 'S');
    TEST_ASSERT_EQUAL_STRING("0.9999999 S", buf);
}

static void assert_box_inside_disc(int32_t x, int32_t y, int32_t w, int32_t h)
{
    TEST_ASSERT_TRUE(w > 0);
    TEST_ASSERT_TRUE(h > 0);
    TEST_ASSERT_TRUE(ui_disc_within(x, y));
    TEST_ASSERT_TRUE(ui_disc_within(x + w - 1, y));
    TEST_ASSERT_TRUE(ui_disc_within(x, y + h - 1));
    TEST_ASSERT_TRUE(ui_disc_within(x + w - 1, y + h - 1));
}

void test_ui_layout_inside_round_panel(void)
{
    assert_box_inside_disc(LOCATION_UI_TITLE_X, LOCATION_UI_TITLE_Y,
                           LOCATION_UI_TITLE_W, LOCATION_UI_TITLE_H);
    assert_box_inside_disc(LOCATION_UI_CARD_X, LOCATION_UI_CARD_Y,
                           LOCATION_UI_CARD_W, LOCATION_UI_CARD_H);
    assert_box_inside_disc(LOCATION_UI_BUTTON_X, LOCATION_UI_BUTTON_Y,
                           LOCATION_UI_BUTTON_W, LOCATION_UI_BUTTON_H);
    assert_box_inside_disc(LOCATION_UI_DESC_X, LOCATION_UI_DESC_Y,
                           LOCATION_UI_DESC_W, LOCATION_UI_DESC_H);
    assert_box_inside_disc(LOCATION_UI_STATUS_X, LOCATION_UI_STATUS_Y,
                           LOCATION_UI_STATUS_W, LOCATION_UI_STATUS_H);
    assert_box_inside_disc(LOCATION_UI_LAT_X, LOCATION_UI_LAT_Y,
                           LOCATION_UI_COORD_W, LOCATION_UI_COORD_H);
    assert_box_inside_disc(LOCATION_UI_LON_X, LOCATION_UI_LON_Y,
                           LOCATION_UI_COORD_W, LOCATION_UI_COORD_H);
}

void test_ui_layout_spacing_and_touch_target(void)
{
    TEST_ASSERT_EQUAL_INT(14, LOCATION_UI_BUTTON_Y -
                            (LOCATION_UI_CARD_Y + LOCATION_UI_CARD_H));
    TEST_ASSERT_EQUAL_INT(5, LOCATION_UI_RULE_TOP_Y -
                            (LOCATION_UI_STATUS_Y + LOCATION_UI_STATUS_H));
    TEST_ASSERT_EQUAL_INT(6, LOCATION_UI_DESC_Y -
                            (LOCATION_UI_RULE_TOP_Y + LOCATION_UI_RULE_H));
    TEST_ASSERT_EQUAL_INT(5, LOCATION_UI_RULE_BOTTOM_Y -
                            (LOCATION_UI_DESC_Y + LOCATION_UI_DESC_H));
    TEST_ASSERT_EQUAL_INT(5, LOCATION_UI_LAT_Y -
                            (LOCATION_UI_RULE_BOTTOM_Y + LOCATION_UI_RULE_H));
    TEST_ASSERT_EQUAL_INT(1, LOCATION_UI_LON_Y -
                            (LOCATION_UI_LAT_Y + LOCATION_UI_COORD_H));
    TEST_ASSERT_EQUAL_INT(9, (LOCATION_UI_CARD_Y + LOCATION_UI_CARD_H) -
                            (LOCATION_UI_LON_Y + LOCATION_UI_COORD_H));
    TEST_ASSERT_TRUE(LOCATION_UI_BUTTON_W >= 44);
    TEST_ASSERT_TRUE(LOCATION_UI_BUTTON_H >= 44);
    TEST_ASSERT_EQUAL_INT(LOCATION_UI_DOT_Y + LOCATION_UI_DOT_H / 2,
                          LOCATION_UI_STATUS_Y +
                          LOCATION_UI_STATUS_H / 2 - 1);
}

int main(int argc, char **argv)
{
    (void)UnityParseOptions(argc, argv);
    UNITY_BEGIN();
    RUN_TEST(test_coordinate_positive_negative_direction);
    RUN_TEST(test_compact_format_no_space_negative);
    RUN_TEST(test_boundary_and_truncation);
    RUN_TEST(test_ui_layout_inside_round_panel);
    RUN_TEST(test_ui_layout_spacing_and_touch_target);
    return UNITY_END();
}
