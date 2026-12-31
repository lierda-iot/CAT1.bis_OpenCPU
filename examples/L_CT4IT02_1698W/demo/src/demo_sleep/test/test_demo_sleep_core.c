/**
 * @file test_demo_sleep_core.c
 * @brief Host unit tests for demo_sleep_core.h (Unity).
 *
 * @details
 * Pure logic only: mode / seconds validation, state bookkeeping, the boot
 * wake-up decision and status string formatting. No SDK, no module, no
 * cross toolchain - `make test` answers in well under a second.
 *
 * The case set deliberately concentrates on the boot wake-up decision: getting
 * it wrong means the module either never sleeps or never returns from deep
 * sleep, and debugging that on hardware is expensive.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-04
 * @version 1.0
 */

#include <string.h>

#include "unity.h"

#include "demo_sleep_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

/* -------------------------------------------------------------------------
 * Mode enum
 * ------------------------------------------------------------------------- */

static void test_mode_names_and_validity(void)
{
    TEST_ASSERT_EQUAL_STRING("normal", demo_sleep_mode_name(DEMO_SLEEP_MODE_NORMAL));
    TEST_ASSERT_EQUAL_STRING("low", demo_sleep_mode_name(DEMO_SLEEP_MODE_LOW));
    TEST_ASSERT_EQUAL_STRING("deep_low", demo_sleep_mode_name(DEMO_SLEEP_MODE_DEEP_LOW));
    /* Out-of-range values still need a readable name: a log line must never
     * come from a wild pointer. */
    TEST_ASSERT_EQUAL_STRING("invalid", demo_sleep_mode_name(DEMO_SLEEP_MODE_MAX));
    TEST_ASSERT_EQUAL_STRING("invalid", demo_sleep_mode_name((demo_sleep_mode_t)99));

    TEST_ASSERT_TRUE(demo_sleep_mode_valid(DEMO_SLEEP_MODE_NORMAL));
    TEST_ASSERT_TRUE(demo_sleep_mode_valid(DEMO_SLEEP_MODE_LOW));
    TEST_ASSERT_TRUE(demo_sleep_mode_valid(DEMO_SLEEP_MODE_DEEP_LOW));
    TEST_ASSERT_FALSE(demo_sleep_mode_valid(DEMO_SLEEP_MODE_MAX));
    TEST_ASSERT_FALSE(demo_sleep_mode_valid((demo_sleep_mode_t)-1));
}

static void test_mode_parse_boundaries(void)
{
    demo_sleep_mode_t out = DEMO_SLEEP_MODE_MAX;

    TEST_ASSERT_TRUE(demo_sleep_mode_parse(0, &out));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_NORMAL, out);

    TEST_ASSERT_TRUE(demo_sleep_mode_parse(2, &out));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_DEEP_LOW, out);

    /* Out of range: returns false and must not write the out parameter, so a
     * caller does not have to initialise it first. */
    out = DEMO_SLEEP_MODE_DEEP_LOW;
    TEST_ASSERT_FALSE(demo_sleep_mode_parse(3, &out));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_DEEP_LOW, out);

    TEST_ASSERT_FALSE(demo_sleep_mode_parse(-1, &out));
    TEST_ASSERT_FALSE(demo_sleep_mode_parse(100, &out));
    TEST_ASSERT_FALSE(demo_sleep_mode_parse(0, NULL));
}

static void test_mode_is_deep(void)
{
    /* Only DEEP_LOW loses RAM: getting this wrong hands light sleep down as
     * deep sleep. */
    TEST_ASSERT_FALSE(demo_sleep_mode_is_deep(DEMO_SLEEP_MODE_NORMAL));
    TEST_ASSERT_FALSE(demo_sleep_mode_is_deep(DEMO_SLEEP_MODE_LOW));
    TEST_ASSERT_TRUE(demo_sleep_mode_is_deep(DEMO_SLEEP_MODE_DEEP_LOW));
}

/* -------------------------------------------------------------------------
 * Wake timer seconds
 * ------------------------------------------------------------------------- */

static void test_timer_sec_bounds(void)
{
    /* 0 = timer unused, a legal configuration */
    TEST_ASSERT_TRUE(demo_sleep_timer_sec_valid(0u));
    TEST_ASSERT_TRUE(demo_sleep_timer_sec_valid(DEMO_SLEEP_TIMER_SEC_MIN));
    TEST_ASSERT_TRUE(demo_sleep_timer_sec_valid(30u));
    TEST_ASSERT_TRUE(demo_sleep_timer_sec_valid(DEMO_SLEEP_TIMER_SEC_MAX));

    /* Anything above the ceiling is rejected: never lock the user out of the board */
    TEST_ASSERT_FALSE(demo_sleep_timer_sec_valid(DEMO_SLEEP_TIMER_SEC_MAX + 1u));
    TEST_ASSERT_FALSE(demo_sleep_timer_sec_valid(0xFFFFFFFFu));
}

/* -------------------------------------------------------------------------
 * Wake source
 * ------------------------------------------------------------------------- */

static void test_wake_source_names_and_validity(void)
{
    TEST_ASSERT_EQUAL_STRING("por", demo_sleep_wake_name(DEMO_SLEEP_WAKE_POR));
    TEST_ASSERT_EQUAL_STRING("rtc", demo_sleep_wake_name(DEMO_SLEEP_WAKE_RTC));
    TEST_ASSERT_EQUAL_STRING("lpuart", demo_sleep_wake_name(DEMO_SLEEP_WAKE_LPUART));
    TEST_ASSERT_EQUAL_STRING("t3412", demo_sleep_wake_name(DEMO_SLEEP_WAKE_T3412));
    TEST_ASSERT_EQUAL_STRING("unknown", demo_sleep_wake_name(DEMO_SLEEP_WAKE_UNKNOWN));
    TEST_ASSERT_EQUAL_STRING("unknown", demo_sleep_wake_name((demo_sleep_wake_src_t)42));

    TEST_ASSERT_TRUE(demo_sleep_wake_src_valid(DEMO_SLEEP_WAKE_POR));
    TEST_ASSERT_TRUE(demo_sleep_wake_src_valid(DEMO_SLEEP_WAKE_UNKNOWN));
    TEST_ASSERT_FALSE(demo_sleep_wake_src_valid(DEMO_SLEEP_WAKE_MAX));
    TEST_ASSERT_FALSE(demo_sleep_wake_src_valid((demo_sleep_wake_src_t)-1));
}

/* -------------------------------------------------------------------------
 * State bookkeeping
 * ------------------------------------------------------------------------- */

static void test_state_init_defaults(void)
{
    demo_sleep_state_t st;

    (void)memset(&st, 0xA5, sizeof(st));
    demo_sleep_state_init(&st);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_NORMAL, st.mode);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_NORMAL, st.prev_mode);
    TEST_ASSERT_EQUAL_UINT32(0u, st.timer_sec);
    TEST_ASSERT_EQUAL_UINT32(0u, st.wake_count);

    demo_sleep_state_init(NULL); /* NULL safe */
}

static void test_state_set_mode_tracks_prev_and_noop(void)
{
    demo_sleep_state_t st;

    demo_sleep_state_init(&st);

    /* Same value: NOOP, and prev_mode must stay untouched */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_NOOP,
                          demo_sleep_state_set_mode(&st, DEMO_SLEEP_MODE_NORMAL));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_NORMAL, st.prev_mode);

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK,
                          demo_sleep_state_set_mode(&st, DEMO_SLEEP_MODE_LOW));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_LOW, st.mode);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_NORMAL, st.prev_mode);

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK,
                          demo_sleep_state_set_mode(&st, DEMO_SLEEP_MODE_DEEP_LOW));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_DEEP_LOW, st.mode);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_LOW, st.prev_mode);

    /* Invalid mode and NULL must leave the value untouched */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM,
                          demo_sleep_state_set_mode(&st, DEMO_SLEEP_MODE_MAX));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_DEEP_LOW, st.mode);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM,
                          demo_sleep_state_set_mode(NULL, DEMO_SLEEP_MODE_LOW));
}

static void test_state_arm_rejects_and_noops(void)
{
    demo_sleep_state_t st;

    demo_sleep_state_init(&st);

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_NOOP, demo_sleep_state_arm(&st, 0u));

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK, demo_sleep_state_arm(&st, 30u));
    TEST_ASSERT_EQUAL_UINT32(30u, st.timer_sec);

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_NOOP, demo_sleep_state_arm(&st, 30u));

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK, demo_sleep_state_arm(&st, 1u));
    TEST_ASSERT_EQUAL_UINT32(1u, st.timer_sec);

    /* Out of range: reject and keep the old value */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM,
                          demo_sleep_state_arm(&st, DEMO_SLEEP_TIMER_SEC_MAX + 1u));
    TEST_ASSERT_EQUAL_UINT32(1u, st.timer_sec);

    /* Clear the timer */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK, demo_sleep_state_arm(&st, 0u));
    TEST_ASSERT_EQUAL_UINT32(0u, st.timer_sec);

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM, demo_sleep_state_arm(NULL, 1u));
}

static void test_state_note_wake(void)
{
    demo_sleep_state_t st;

    demo_sleep_state_init(&st);
    demo_sleep_state_note_wake(&st);
    demo_sleep_state_note_wake(&st);
    TEST_ASSERT_EQUAL_UINT32(2u, st.wake_count);

    demo_sleep_state_note_wake(NULL); /* NULL safe */
    TEST_ASSERT_EQUAL_UINT32(2u, st.wake_count);
}

/* -------------------------------------------------------------------------
 * Boot decision (the most expensive logic in this demo)
 * ------------------------------------------------------------------------- */

static void test_boot_plan_cold_boot_stays_awake(void)
{
    demo_sleep_boot_in_t in;
    demo_sleep_plan_t plan;

    (void)memset(&in, 0, sizeof(in));
    in.wake_src = DEMO_SLEEP_WAKE_POR;
    in.timer_id = DEMO_SLEEP_TIMER_ID_NONE;
    in.mode = DEMO_SLEEP_MODE_LOW;
    in.boot_autostart_sec = 0u;

    (void)memset(&plan, 0xA5, sizeof(plan));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK, demo_sleep_boot_plan(&in, &plan));

    /* No autostart budget: LOW is configured but must not be entered, otherwise
     * a newcomer loses the serial port on the very first boot. */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_LOW, plan.mode);
    TEST_ASSERT_FALSE(plan.apply_mode);
    TEST_ASSERT_FALSE(plan.arm_timer);
    TEST_ASSERT_EQUAL_UINT32(0u, plan.timer_sec);
    TEST_ASSERT_FALSE(plan.report_wake);
}

static void test_boot_plan_cold_boot_autostart(void)
{
    demo_sleep_boot_in_t in;
    demo_sleep_plan_t plan;

    (void)memset(&in, 0, sizeof(in));
    in.wake_src = DEMO_SLEEP_WAKE_POR;
    in.timer_id = DEMO_SLEEP_TIMER_ID_NONE;
    in.mode = DEMO_SLEEP_MODE_LOW;
    in.boot_autostart_sec = 20u;

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK, demo_sleep_boot_plan(&in, &plan));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_LOW, plan.mode);
    TEST_ASSERT_TRUE(plan.apply_mode);
    TEST_ASSERT_TRUE(plan.arm_timer);
    TEST_ASSERT_EQUAL_UINT32(20u, plan.timer_sec);
    TEST_ASSERT_FALSE(plan.report_wake);
}

static void test_boot_plan_any_wake_stays_awake(void)
{
    /* Every non-POR wake source is treated as "just woke up": back to NORMAL and
     * no automatic sleep. UNKNOWN takes this path too - an extra log line is
     * preferable to sleeping again with nobody noticing. */
    const demo_sleep_wake_src_t srcs[] = {
        DEMO_SLEEP_WAKE_RTC,    DEMO_SLEEP_WAKE_PAD,    DEMO_SLEEP_WAKE_LPUART,
        DEMO_SLEEP_WAKE_LPUSB,  DEMO_SLEEP_WAKE_PWRKEY, DEMO_SLEEP_WAKE_CHARG,
        DEMO_SLEEP_WAKE_T3412,  DEMO_SLEEP_WAKE_UNKNOWN
    };
    size_t i;

    for (i = 0u; i < (sizeof(srcs) / sizeof(srcs[0])); ++i) {
        demo_sleep_boot_in_t in;
        demo_sleep_plan_t plan;

        (void)memset(&in, 0, sizeof(in));
        in.wake_src = srcs[i];
        in.timer_id = 0; /* wake timer id 0 */
        in.mode = DEMO_SLEEP_MODE_DEEP_LOW;
        in.boot_autostart_sec = 30u; /* even with an autostart budget it must not sleep */

        TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_OK, demo_sleep_boot_plan(&in, &plan));
        TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_MODE_NORMAL, plan.mode);
        TEST_ASSERT_FALSE(plan.apply_mode);
        TEST_ASSERT_FALSE(plan.arm_timer);
        TEST_ASSERT_EQUAL_UINT32(0u, plan.timer_sec);
        TEST_ASSERT_TRUE(plan.report_wake);
    }
}

static void test_boot_plan_rejects_bad_input(void)
{
    demo_sleep_boot_in_t in;
    demo_sleep_plan_t plan;

    (void)memset(&in, 0, sizeof(in));
    in.wake_src = DEMO_SLEEP_WAKE_POR;
    in.timer_id = DEMO_SLEEP_TIMER_ID_NONE;
    in.mode = DEMO_SLEEP_MODE_LOW;
    in.boot_autostart_sec = 10u;

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM, demo_sleep_boot_plan(NULL, &plan));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM, demo_sleep_boot_plan(&in, NULL));

    {
        demo_sleep_boot_in_t bad = in;

        bad.wake_src = DEMO_SLEEP_WAKE_MAX;
        TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM, demo_sleep_boot_plan(&bad, &plan));

        bad = in;
        bad.mode = DEMO_SLEEP_MODE_MAX;
        TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM, demo_sleep_boot_plan(&bad, &plan));

        bad = in;
        bad.boot_autostart_sec = DEMO_SLEEP_TIMER_SEC_MAX + 1u;
        TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM, demo_sleep_boot_plan(&bad, &plan));
    }
}

/* -------------------------------------------------------------------------
 * Formatting
 * ------------------------------------------------------------------------- */

static void test_format_status_and_ranges(void)
{
    demo_sleep_state_t st;
    char buf[64];
    int n;

    demo_sleep_state_init(&st);
    (void)demo_sleep_state_set_mode(&st, DEMO_SLEEP_MODE_LOW);
    (void)demo_sleep_state_arm(&st, 30u);
    demo_sleep_state_note_wake(&st);

    n = demo_sleep_format_status(&st, buf, sizeof(buf));
    TEST_ASSERT_TRUE(n > 0);
    TEST_ASSERT_EQUAL_INT((int)strlen(buf), n);
    TEST_ASSERT_EQUAL_STRING("mode=1,sec=30,wake=1,prev=0", buf);

    /* A short buffer must be an error, not a silently truncated success */
    TEST_ASSERT_TRUE(demo_sleep_format_status(&st, buf, 8u) < 0);
    TEST_ASSERT_TRUE(demo_sleep_format_status(NULL, buf, sizeof(buf)) < 0);
    TEST_ASSERT_TRUE(demo_sleep_format_status(&st, NULL, sizeof(buf)) < 0);
    TEST_ASSERT_TRUE(demo_sleep_format_status(&st, buf, 0u) < 0);

    TEST_ASSERT_TRUE(demo_sleep_format_mode_range(buf, sizeof(buf)) > 0);
    TEST_ASSERT_EQUAL_STRING("(0-2)", buf);

    TEST_ASSERT_TRUE(demo_sleep_format_timer_range(buf, sizeof(buf)) > 0);
    TEST_ASSERT_EQUAL_STRING("(0,1-3600)", buf);

    TEST_ASSERT_TRUE(demo_sleep_format_mode_range(NULL, sizeof(buf)) < 0);
    TEST_ASSERT_TRUE(demo_sleep_format_timer_range(buf, 4u) < 0);
}

/* -------------------------------------------------------------------------
 * Peripheral quiesce plan
 * ------------------------------------------------------------------------- */

static void test_pwr_step_names_and_masks(void)
{
    TEST_ASSERT_EQUAL_STRING("audio", demo_sleep_pwr_step_name(DEMO_SLEEP_PWR_AUDIO));
    TEST_ASSERT_EQUAL_STRING("gsensor", demo_sleep_pwr_step_name(DEMO_SLEEP_PWR_GSENSOR));
    TEST_ASSERT_EQUAL_STRING("extflash", demo_sleep_pwr_step_name(DEMO_SLEEP_PWR_EXTFLASH));
    TEST_ASSERT_EQUAL_STRING("lcd", demo_sleep_pwr_step_name(DEMO_SLEEP_PWR_LCD));
    TEST_ASSERT_EQUAL_STRING("batadc", demo_sleep_pwr_step_name(DEMO_SLEEP_PWR_BAT_ADC));
    TEST_ASSERT_EQUAL_STRING("rail3v3", demo_sleep_pwr_step_name(DEMO_SLEEP_PWR_RAIL3V3));
    TEST_ASSERT_EQUAL_STRING("invalid", demo_sleep_pwr_step_name(DEMO_SLEEP_PWR_MAX));

    TEST_ASSERT_TRUE(demo_sleep_pwr_step_valid(DEMO_SLEEP_PWR_AUDIO));
    TEST_ASSERT_TRUE(demo_sleep_pwr_step_valid(DEMO_SLEEP_PWR_GSENSOR));
    TEST_ASSERT_TRUE(demo_sleep_pwr_step_valid(DEMO_SLEEP_PWR_RAIL3V3));
    TEST_ASSERT_FALSE(demo_sleep_pwr_step_valid(DEMO_SLEEP_PWR_MAX));

    TEST_ASSERT_EQUAL_UINT(6u, (unsigned)DEMO_SLEEP_PWR_MAX);
    TEST_ASSERT_EQUAL_UINT(0x3Fu, DEMO_SLEEP_PWR_ALL_MASK);
    /* The default must never cut the 3.3 V rail: that would also drop the AT port */
    TEST_ASSERT_EQUAL_UINT(DEMO_SLEEP_PWR_ALL_MASK & ~DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_RAIL3V3),
                           DEMO_SLEEP_PWR_DEFAULT_MASK);
    TEST_ASSERT_FALSE(demo_sleep_pwr_mask_has(DEMO_SLEEP_PWR_DEFAULT_MASK,
                                             DEMO_SLEEP_PWR_RAIL3V3));
}

static void test_pwr_mask_validity(void)
{
    TEST_ASSERT_TRUE(demo_sleep_pwr_mask_valid(0u));
    TEST_ASSERT_TRUE(demo_sleep_pwr_mask_valid(DEMO_SLEEP_PWR_ALL_MASK));
    TEST_ASSERT_FALSE(demo_sleep_pwr_mask_valid(DEMO_SLEEP_PWR_ALL_MASK + 1u));
    TEST_ASSERT_FALSE(demo_sleep_pwr_mask_valid(0xFFFFFFFFu));

    TEST_ASSERT_TRUE(demo_sleep_pwr_mask_has(DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_LCD),
                                             DEMO_SLEEP_PWR_LCD));
    TEST_ASSERT_FALSE(demo_sleep_pwr_mask_has(0u, DEMO_SLEEP_PWR_LCD));
    /* An invalid step is never "enabled", even with every bit set */
    TEST_ASSERT_FALSE(demo_sleep_pwr_mask_has(DEMO_SLEEP_PWR_ALL_MASK, DEMO_SLEEP_PWR_MAX));
}

static void test_pwr_rail_decision(void)
{
    demo_sleep_pwr_rail_decision_t d;

    /* Baseline SLEEP1, AT+SLPAON=0: cut AON only. */
    d = demo_sleep_pwr_rail_decision(false, false, false);
    TEST_ASSERT_FALSE(d.lower_main_3v3);
    TEST_ASSERT_TRUE(d.lower_aon_3v3);
    TEST_ASSERT_TRUE(d.aon_power_off);

    /* Baseline SLEEP1, AT+SLPAON=1: cut both rails. */
    d = demo_sleep_pwr_rail_decision(true, false, false);
    TEST_ASSERT_TRUE(d.lower_main_3v3);
    TEST_ASSERT_TRUE(d.lower_aon_3v3);
    TEST_ASSERT_TRUE(d.aon_power_off);

    /* keep AON + AT+SLPAON=0: keep both rails. */
    d = demo_sleep_pwr_rail_decision(false, true, false);
    TEST_ASSERT_FALSE(d.lower_main_3v3);
    TEST_ASSERT_FALSE(d.lower_aon_3v3);
    TEST_ASSERT_FALSE(d.aon_power_off);

    /* Target: keep AON_3V3, cut main 3V3. */
    d = demo_sleep_pwr_rail_decision(true, true, false);
    TEST_ASSERT_TRUE(d.lower_main_3v3);
    TEST_ASSERT_FALSE(d.lower_aon_3v3);
    TEST_ASSERT_FALSE(d.aon_power_off);

    /* DEEP_LOW always uses the legacy result, ignoring both runtime levers. */
    d = demo_sleep_pwr_rail_decision(false, false, true);
    TEST_ASSERT_FALSE(d.lower_main_3v3);
    TEST_ASSERT_TRUE(d.lower_aon_3v3);
    TEST_ASSERT_TRUE(d.aon_power_off);

    d = demo_sleep_pwr_rail_decision(true, false, true);
    TEST_ASSERT_FALSE(d.lower_main_3v3);
    TEST_ASSERT_TRUE(d.lower_aon_3v3);
    TEST_ASSERT_TRUE(d.aon_power_off);

    d = demo_sleep_pwr_rail_decision(false, true, true);
    TEST_ASSERT_FALSE(d.lower_main_3v3);
    TEST_ASSERT_TRUE(d.lower_aon_3v3);
    TEST_ASSERT_TRUE(d.aon_power_off);

    d = demo_sleep_pwr_rail_decision(true, true, true);
    TEST_ASSERT_FALSE(d.lower_main_3v3);
    TEST_ASSERT_TRUE(d.lower_aon_3v3);
    TEST_ASSERT_TRUE(d.aon_power_off);
}

static void test_pwr_plan_order(void)
{
    demo_sleep_pwr_step_t steps[DEMO_SLEEP_PWR_MAX];
    int n;

    n = demo_sleep_pwr_plan(DEMO_SLEEP_PWR_ALL_MASK, steps, DEMO_SLEEP_PWR_MAX);
    TEST_ASSERT_EQUAL_INT(6, n);
    /* Devices first, rail last: the rail may not drop while a bus is in use, and
     * the codec releases I2C port 0 before the accelerometer step uses it. */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_AUDIO, steps[0]);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_GSENSOR, steps[1]);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_EXTFLASH, steps[2]);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_LCD, steps[3]);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_BAT_ADC, steps[4]);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_RAIL3V3, steps[5]);
}

static void test_pwr_plan_subsets(void)
{
    demo_sleep_pwr_step_t steps[DEMO_SLEEP_PWR_MAX];
    int n;

    /* Default: five steps, rail untouched */
    n = demo_sleep_pwr_plan(DEMO_SLEEP_PWR_DEFAULT_MASK, steps, DEMO_SLEEP_PWR_MAX);
    TEST_ASSERT_EQUAL_INT(5, n);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_BAT_ADC, steps[4]);

    /* Nothing enabled is legal and means "do not touch the board" */
    TEST_ASSERT_EQUAL_INT(0, demo_sleep_pwr_plan(0u, steps, DEMO_SLEEP_PWR_MAX));

    /* A single high bit keeps the canonical order, not the bit order */
    n = demo_sleep_pwr_plan(DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_RAIL3V3), steps,
                            DEMO_SLEEP_PWR_MAX);
    TEST_ASSERT_EQUAL_INT(1, n);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_RAIL3V3, steps[0]);

    n = demo_sleep_pwr_plan(DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_LCD) |
                                DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_BAT_ADC),
                            steps, DEMO_SLEEP_PWR_MAX);
    TEST_ASSERT_EQUAL_INT(2, n);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_LCD, steps[0]);
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_PWR_BAT_ADC, steps[1]);
}

static void test_pwr_plan_rejects(void)
{
    demo_sleep_pwr_step_t steps[DEMO_SLEEP_PWR_MAX];

    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM,
                          demo_sleep_pwr_plan(DEMO_SLEEP_PWR_ALL_MASK + 1u, steps,
                                              DEMO_SLEEP_PWR_MAX));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM,
                          demo_sleep_pwr_plan(DEMO_SLEEP_PWR_ALL_MASK, NULL,
                                              DEMO_SLEEP_PWR_MAX));
    /* Too small a buffer must fail loudly instead of printing a partial plan */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_BUFFER,
                          demo_sleep_pwr_plan(DEMO_SLEEP_PWR_ALL_MASK, steps, 4u));
}

static void test_format_pwr(void)
{
    char buf[DEMO_SLEEP_PWR_TEXT_MAX];
    int n;

    n = demo_sleep_format_pwr(DEMO_SLEEP_PWR_DEFAULT_MASK, buf, sizeof(buf));
    TEST_ASSERT_TRUE(n > 0);
    TEST_ASSERT_EQUAL_INT((int)strlen(buf), n);
    TEST_ASSERT_EQUAL_STRING("mask=31,audio=1,gsensor=1,extflash=1,lcd=1,batadc=1,rail=0",
                             buf);

    n = demo_sleep_format_pwr(DEMO_SLEEP_PWR_ALL_MASK, buf, sizeof(buf));
    TEST_ASSERT_TRUE(n > 0);
    TEST_ASSERT_EQUAL_STRING("mask=63,audio=1,gsensor=1,extflash=1,lcd=1,batadc=1,rail=1",
                             buf);

    n = demo_sleep_format_pwr(0u, buf, sizeof(buf));
    TEST_ASSERT_TRUE(n > 0);
    TEST_ASSERT_EQUAL_STRING("mask=0,audio=0,gsensor=0,extflash=0,lcd=0,batadc=0,rail=0",
                             buf);

    /* Errors, not truncation */
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_BUFFER,
                          demo_sleep_format_pwr(DEMO_SLEEP_PWR_ALL_MASK, buf, 8u));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM,
                          demo_sleep_format_pwr(DEMO_SLEEP_PWR_ALL_MASK + 1u, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM,
                          demo_sleep_format_pwr(0u, NULL, sizeof(buf)));
    TEST_ASSERT_EQUAL_INT(DEMO_SLEEP_ERR_PARAM, demo_sleep_format_pwr(0u, buf, 0u));
}

int main(int argc, char **argv)
{
    (void)UnityParseOptions(argc, argv);
    UNITY_BEGIN();
    RUN_TEST(test_mode_names_and_validity);
    RUN_TEST(test_mode_parse_boundaries);
    RUN_TEST(test_mode_is_deep);
    RUN_TEST(test_timer_sec_bounds);
    RUN_TEST(test_wake_source_names_and_validity);
    RUN_TEST(test_state_init_defaults);
    RUN_TEST(test_state_set_mode_tracks_prev_and_noop);
    RUN_TEST(test_state_arm_rejects_and_noops);
    RUN_TEST(test_state_note_wake);
    RUN_TEST(test_boot_plan_cold_boot_stays_awake);
    RUN_TEST(test_boot_plan_cold_boot_autostart);
    RUN_TEST(test_boot_plan_any_wake_stays_awake);
    RUN_TEST(test_boot_plan_rejects_bad_input);
    RUN_TEST(test_format_status_and_ranges);
    RUN_TEST(test_pwr_step_names_and_masks);
    RUN_TEST(test_pwr_mask_validity);
    RUN_TEST(test_pwr_rail_decision);
    RUN_TEST(test_pwr_plan_order);
    RUN_TEST(test_pwr_plan_subsets);
    RUN_TEST(test_pwr_plan_rejects);
    RUN_TEST(test_format_pwr);
    return UNITY_END();
}
