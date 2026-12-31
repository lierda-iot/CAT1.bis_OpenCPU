/**
 * @file test_ui_touch_state.c
 * @brief Host tests for the pure ui_touch press/release state machine
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-21
 * @version 1.0
 */

#include "unity.h"

#include <string.h>

#include "ui_touch_state.h"

#define TEST_HOLD_MS (2u)
#define TEST_STUCK_MS (10000u)

void setUp(void)
{
}

void tearDown(void)
{
}

static ui_touch_state_t state_new(void)
{
    ui_touch_state_t s = UI_TOUCH_STATE_INIT;

    return s;
}

static bool state_tick(ui_touch_state_t *s, uint32_t now_ms, uint32_t stuck_ms,
                       int32_t *x, int32_t *y)
{
    return ui_touch_state_tick(s, now_ms, stuck_ms, x, y);
}

static void test_idle_no_phantom_press(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;
    uint32_t i;

    for (i = 0; i < 20u; i++) {
        TEST_ASSERT_FALSE(state_tick(&s, i * 10u, TEST_STUCK_MS, &x, &y));
    }
    TEST_ASSERT_FALSE(s.down);
    TEST_ASSERT_FALSE(s.releasing);
}

static void test_hold_quiet_one_press(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;
    uint32_t i;

    ui_touch_state_feed(&s, true, 10, 20, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(10, x);
    TEST_ASSERT_EQUAL_INT32(20, y);

    /* Stationary finger: no samples for 20 ticks must remain PR, never REL. */
    for (i = 1u; i <= 20u; i++) {
        TEST_ASSERT_TRUE(state_tick(&s, i * 10u, TEST_STUCK_MS, &x, &y));
        TEST_ASSERT_EQUAL_INT32(10, x);
        TEST_ASSERT_EQUAL_INT32(20, y);
    }

    ui_touch_state_feed(&s, false, 10, 20, 210u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 210u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 220u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 230u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 240u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(s.stuck_fired);
}

static void test_same_tick_tap(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 30, 40, 0u, TEST_HOLD_MS);
    ui_touch_state_feed(&s, false, 30, 40, 0u, TEST_HOLD_MS);

    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 20u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(30, x);
    TEST_ASSERT_EQUAL_INT32(40, y);
}

static void test_up_starts_release_hold(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 11, 12, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));

    ui_touch_state_feed(&s, false, 11, 12, 20u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 20u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 30u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 40u, TEST_STUCK_MS, &x, &y));
}

static void test_drag_updates_coordinates(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(1, x);
    TEST_ASSERT_EQUAL_INT32(2, y);

    ui_touch_state_feed(&s, true, 5, 6, 10u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(5, x);
    TEST_ASSERT_EQUAL_INT32(6, y);

    ui_touch_state_feed(&s, true, 7, 8, 20u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 20u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(7, x);
    TEST_ASSERT_EQUAL_INT32(8, y);

    ui_touch_state_feed(&s, false, 9, 10, 30u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 30u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(9, x);
    TEST_ASSERT_EQUAL_INT32(10, y);
    TEST_ASSERT_TRUE(state_tick(&s, 40u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 50u, TEST_STUCK_MS, &x, &y));
}

static void test_stuck_timeout(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 4, 5, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 9999u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(s.stuck_fired);

    TEST_ASSERT_FALSE(state_tick(&s, 10000u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(s.stuck_fired);
    TEST_ASSERT_FALSE(state_tick(&s, 10010u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(s.stuck_fired);

    /* The late UP after a timeout is an isolated UP and must not press. */
    ui_touch_state_feed(&s, false, 4, 5, 10020u, TEST_HOLD_MS);
    TEST_ASSERT_FALSE(state_tick(&s, 10020u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(x == 4 && y == 5);
}

static void test_stuck_boundary(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 9999u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(s.stuck_fired);
    TEST_ASSERT_FALSE(state_tick(&s, 10000u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(s.stuck_fired);
}

static void test_stuck_disabled(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 1000000u, 0u, &x, &y));
    TEST_ASSERT_FALSE(s.stuck_fired);
    TEST_ASSERT_TRUE(s.down != 0u);
}

static void test_isolated_up_ignored(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, false, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_FALSE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    ui_touch_state_feed(&s, false, 1, 2, 10u, TEST_HOLD_MS);
    TEST_ASSERT_FALSE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(s.down);
    TEST_ASSERT_FALSE(s.releasing);
}

static void test_repeated_up_does_not_extend_hold(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    ui_touch_state_feed(&s, false, 1, 2, 10u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));
    ui_touch_state_feed(&s, false, 1, 2, 20u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 20u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 30u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 40u, TEST_STUCK_MS, &x, &y));
}

static void test_two_separate_taps(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    ui_touch_state_feed(&s, false, 1, 2, 10u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 20u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 30u, TEST_STUCK_MS, &x, &y));

    ui_touch_state_feed(&s, true, 9, 8, 50u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 50u, TEST_STUCK_MS, &x, &y));
    ui_touch_state_feed(&s, false, 9, 8, 60u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 60u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 70u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 80u, TEST_STUCK_MS, &x, &y));
}

static void test_new_down_during_release(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    ui_touch_state_feed(&s, false, 1, 2, 10u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 20u, TEST_STUCK_MS, &x, &y));

    /* Re-press inside the hold becomes DOWN immediately, as before the fix. */
    ui_touch_state_feed(&s, true, 30, 40, 25u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 25u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(30, x);
    TEST_ASSERT_EQUAL_INT32(40, y);
    TEST_ASSERT_TRUE(state_tick(&s, 35u, TEST_STUCK_MS, &x, &y));
    ui_touch_state_feed(&s, false, 30, 40, 40u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 40u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(state_tick(&s, 50u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 60u, TEST_STUCK_MS, &x, &y));
}

static void test_tick_wrap(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0xFFFFFFF0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(state_tick(&s, 0xFFFFFFF0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 0x00002700u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_TRUE(s.stuck_fired);
}

static void test_hold_one_tick(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 0;
    int32_t y = 0;

    ui_touch_state_feed(&s, true, 1, 2, 0u, 1u);
    ui_touch_state_feed(&s, false, 1, 2, 0u, 1u);
    TEST_ASSERT_TRUE(state_tick(&s, 0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_FALSE(state_tick(&s, 10u, TEST_STUCK_MS, &x, &y));
}

static void test_null_safe(void)
{
    ui_touch_state_t s = state_new();
    int32_t x = 5;
    int32_t y = 6;

    ui_touch_state_feed(NULL, true, 1, 2, 0u, TEST_HOLD_MS);
    TEST_ASSERT_FALSE(ui_touch_state_tick(NULL, 0u, TEST_STUCK_MS, &x, &y));
    TEST_ASSERT_EQUAL_INT32(5, x);
    TEST_ASSERT_EQUAL_INT32(6, y);

    ui_touch_state_feed(&s, true, 7, 8, 0u, TEST_HOLD_MS);
    TEST_ASSERT_TRUE(ui_touch_state_tick(&s, 0u, TEST_STUCK_MS, NULL, NULL));
}

int main(void)
{
    UNITY_BEGIN();

    RUN_TEST(test_idle_no_phantom_press);
    RUN_TEST(test_hold_quiet_one_press);
    RUN_TEST(test_same_tick_tap);
    RUN_TEST(test_up_starts_release_hold);
    RUN_TEST(test_drag_updates_coordinates);
    RUN_TEST(test_stuck_timeout);
    RUN_TEST(test_stuck_boundary);
    RUN_TEST(test_stuck_disabled);
    RUN_TEST(test_isolated_up_ignored);
    RUN_TEST(test_repeated_up_does_not_extend_hold);
    RUN_TEST(test_two_separate_taps);
    RUN_TEST(test_new_down_during_release);
    RUN_TEST(test_tick_wrap);
    RUN_TEST(test_hold_one_tick);
    RUN_TEST(test_null_safe);

    return UNITY_END();
}
