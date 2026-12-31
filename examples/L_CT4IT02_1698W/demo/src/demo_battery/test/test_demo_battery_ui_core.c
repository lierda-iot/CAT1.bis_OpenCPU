/**
 * @file test_demo_battery_ui_core.c
 * @brief Host tests for demo_battery_ui_core.h (fill easing / pulse / view)
 *
 * @details
 * Pure numeric tests: no LVGL, no ADC, no RTOS. They lock the two behaviours
 * that a screen regression usually breaks first: the fill never overshoots and
 * the pulse only advances while the service reports CHARGING.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 1.0
 */

#include "unity.h"

#include "demo_battery_ui_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_clamp_percent_and_target(void)
{
    TEST_ASSERT_EQUAL_INT(0, demo_bat_ui_clamp_percent(-7));
    TEST_ASSERT_EQUAL_INT(0, demo_bat_ui_clamp_percent(0));
    TEST_ASSERT_EQUAL_INT(42, demo_bat_ui_clamp_percent(42));
    TEST_ASSERT_EQUAL_INT(100, demo_bat_ui_clamp_percent(100));
    TEST_ASSERT_EQUAL_INT(100, demo_bat_ui_clamp_percent(250));

    TEST_ASSERT_EQUAL_INT(0, demo_bat_ui_target_permille(0));
    TEST_ASSERT_EQUAL_INT(500, demo_bat_ui_target_permille(50));
    TEST_ASSERT_EQUAL_INT(1000, demo_bat_ui_target_permille(100));
    TEST_ASSERT_EQUAL_INT(1000, demo_bat_ui_target_permille(101));
}

static void test_model_init_snaps_fill(void)
{
    demo_bat_ui_model_t model;

    demo_bat_ui_model_init(&model, 37, DEMO_BAT_CHG_CHARGING);
    TEST_ASSERT_EQUAL_INT(37, model.percent);
    TEST_ASSERT_EQUAL_INT(370, model.fill_permille);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, model.chg);
    TEST_ASSERT_EQUAL_UINT32(0u, model.pulse_phase);
    TEST_ASSERT_EQUAL_UINT32(0u, model.pulse_accum_ms);

    demo_bat_ui_model_init(&model, 240, DEMO_BAT_CHG_IDLE);
    TEST_ASSERT_EQUAL_INT(100, model.percent);
    TEST_ASSERT_EQUAL_INT(1000, model.fill_permille);
}

static void test_fill_eases_and_stops_at_target(void)
{
    demo_bat_ui_model_t model;

    demo_bat_ui_model_init(&model, 20, DEMO_BAT_CHG_IDLE);
    TEST_ASSERT_EQUAL_INT(200, model.fill_permille);

    demo_bat_ui_model_update(&model, 80, DEMO_BAT_CHG_CHARGING, DEMO_BAT_UI_TICK_MS);
    TEST_ASSERT_EQUAL_INT(225, model.fill_permille);
    TEST_ASSERT_EQUAL_INT(80, model.percent);

    /* 20 steps of 25 permille: 30 steps to go from 225 to 800. */
    {
        int i;
        for (i = 0; i < 23; ++i)
        {
            demo_bat_ui_model_update(&model, 80, DEMO_BAT_CHG_CHARGING,
                                     DEMO_BAT_UI_TICK_MS);
        }
    }
    TEST_ASSERT_EQUAL_INT(800, model.fill_permille);

    /* Never overshoots even with a large dt. */
    demo_bat_ui_model_update(&model, 10, DEMO_BAT_CHG_CHARGING, 1000u);
    TEST_ASSERT_TRUE(model.fill_permille >= 100);
    TEST_ASSERT_TRUE(model.fill_permille < 800);
}

static void test_dt_clamped_and_scaled(void)
{
    demo_bat_ui_model_t model;

    demo_bat_ui_model_init(&model, 0, DEMO_BAT_CHG_IDLE);

    /* One 250 ms frame = 5 steps = 125 permille. */
    demo_bat_ui_model_update(&model, 100, DEMO_BAT_CHG_IDLE, 250u);
    TEST_ASSERT_EQUAL_INT(125, model.fill_permille);

    /* Huge dt is clamped to 1000 ms = 20 steps = 500 permille. */
    demo_bat_ui_model_update(&model, 100, DEMO_BAT_CHG_IDLE, 100000u);
    TEST_ASSERT_EQUAL_INT(625, model.fill_permille);

    demo_bat_ui_model_update(&model, 100, DEMO_BAT_CHG_IDLE, 0u);
    TEST_ASSERT_EQUAL_INT(650, model.fill_permille);
}

static void test_pulse_only_while_charging(void)
{
    demo_bat_ui_model_t model;

    demo_bat_ui_model_init(&model, 50, DEMO_BAT_CHG_IDLE);
    demo_bat_ui_model_update(&model, 50, DEMO_BAT_CHG_IDLE, 500u);
    TEST_ASSERT_EQUAL_UINT32(0u, model.pulse_phase);

    demo_bat_ui_model_update(&model, 50, DEMO_BAT_CHG_CHARGING, 500u);
    TEST_ASSERT_EQUAL_UINT32(10u, model.pulse_phase);

    /* Wraps every 20 steps. */
    demo_bat_ui_model_update(&model, 50, DEMO_BAT_CHG_CHARGING, 1000u);
    TEST_ASSERT_EQUAL_UINT32(10u, model.pulse_phase);
    TEST_ASSERT_EQUAL_UINT32(0u, model.pulse_accum_ms);

    /* FULL stops the pulse and resets it. */
    demo_bat_ui_model_update(&model, 100, DEMO_BAT_CHG_FULL, 50u);
    TEST_ASSERT_EQUAL_UINT32(0u, model.pulse_phase);
}

static void test_view_bolt_and_clamp(void)
{
    demo_bat_ui_model_t model;
    demo_bat_ui_view_t view;

    demo_bat_ui_model_init(&model, 100, DEMO_BAT_CHG_IDLE);
    demo_bat_ui_view(&model, &view);
    TEST_ASSERT_EQUAL_INT(100, view.percent);
    TEST_ASSERT_EQUAL_INT(1000, view.fill_permille);
    TEST_ASSERT_FALSE(view.bolt_visible);
    TEST_ASSERT_EQUAL_INT(0, view.pulse_phase);

    model.chg = DEMO_BAT_CHG_CHARGING;
    demo_bat_ui_view(&model, &view);
    TEST_ASSERT_TRUE(view.bolt_visible);

    model.chg = DEMO_BAT_CHG_FULL;
    demo_bat_ui_view(&model, &view);
    TEST_ASSERT_TRUE(view.bolt_visible);

    /* FAULT is not a charging state: show the text but no bolt. */
    model.chg = DEMO_BAT_CHG_FAULT;
    demo_bat_ui_view(&model, &view);
    TEST_ASSERT_FALSE(view.bolt_visible);

    /* Out-of-range model values are clamped by the view, not trusted. */
    model.percent = 999;
    model.fill_permille = 5000;
    demo_bat_ui_view(&model, &view);
    TEST_ASSERT_EQUAL_INT(100, view.percent);
    TEST_ASSERT_EQUAL_INT(1000, view.fill_permille);
}

static void test_100_percent_charging_displays_full(void)
{
    demo_bat_ui_model_t model;
    demo_bat_ui_view_t view;

    /* CV can hold 100% while STAT is still low: show FULL, not CHARGING. */
    demo_bat_ui_model_init(&model, 100, DEMO_BAT_CHG_CHARGING);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, model.chg);

    /* 99% is still a genuine charging state. */
    demo_bat_ui_model_update(&model, 99, DEMO_BAT_CHG_CHARGING, 50u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, model.chg);

    demo_bat_ui_model_update(&model, 100, DEMO_BAT_CHG_CHARGING, 50u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, model.chg);

    demo_bat_ui_view(&model, &view);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, view.chg);
    TEST_ASSERT_TRUE(view.bolt_visible);
    TEST_ASSERT_EQUAL_INT(0, view.pulse_phase);
}

static void test_null_guards(void)
{
    demo_bat_ui_model_t model;
    demo_bat_ui_view_t view;

    demo_bat_ui_model_init(NULL, 50, DEMO_BAT_CHG_IDLE);
    demo_bat_ui_model_update(NULL, 50, DEMO_BAT_CHG_IDLE, 50u);
    demo_bat_ui_view(NULL, &view);
    demo_bat_ui_view(&model, NULL);

    demo_bat_ui_model_init(&model, 50, DEMO_BAT_CHG_IDLE);
    demo_bat_ui_view(&model, &view);
    TEST_ASSERT_EQUAL_INT(500, view.fill_permille);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_clamp_percent_and_target);
    RUN_TEST(test_model_init_snaps_fill);
    RUN_TEST(test_fill_eases_and_stops_at_target);
    RUN_TEST(test_dt_clamped_and_scaled);
    RUN_TEST(test_pulse_only_while_charging);
    RUN_TEST(test_view_bolt_and_clamp);
    RUN_TEST(test_100_percent_charging_displays_full);
    RUN_TEST(test_null_guards);
    return UNITY_END();
}
