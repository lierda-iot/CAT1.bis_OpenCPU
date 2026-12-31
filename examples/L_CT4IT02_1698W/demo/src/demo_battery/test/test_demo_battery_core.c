/**
 * @file test_demo_battery_core.c
 * @brief Host unit tests for battery_core.h (Unity)
 *
 * @details
 * Every case is pure numeric work (divider conversion, OCV curve interpolation,
 * level buckets, EMA smoothing, window and leakage warnings) and touches no
 * ADC / GPIO / RTOS, so it runs straight on a developer machine.
 *
 * Where the numbers come from:
 *  - divider 2/1, 47K/47K, Vbat = Vadc * 2: schematic
 *    examples/L_CT4IT02_1698W/docs/sch/L_CT4IT02_1698W_SCH_Battery_ADC.md sections
 *    3.1 and 7;
 *  - curve and window (4200 mV/100% ... 3000 mV/0%, leak threshold 5%, EMA 40%):
 *    match the fixed configuration table in docs/demo_battery.md section 3, which
 *    these cases pin down;
 *  - the interpolated values are hand-computed from the formula (see the comment on
 *    each assertion), not copied back out of the implementation.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-10-20
 * @version 1.0
 */

#include "unity.h"

#include <string.h>

#include "battery_core.h"

/* Hand-made curve, descending mv, to prove that interpolation and end-point
 * clamping do not depend on the default table */
static const demo_bat_ocv_point_t g_test_curve[] =
{
    { 4000, 100 },
    { 3800,  50 },
    { 3400,   0 },
};

static demo_bat_config_t g_cfg;

void setUp(void)
{
    g_cfg = demo_bat_default_config();
}

void tearDown(void)
{
}

/* -------------------------------------------------------------------------
 * Default parameter contract
 * ------------------------------------------------------------------------- */

static void test_default_config_contract(void)
{
    /* The default table has 15 points, ending at 4200/100% and 3000/0% */
    TEST_ASSERT_EQUAL_INT(15, DEMO_BAT_OCV_POINT_NUM_DEFAULT);
    TEST_ASSERT_EQUAL_INT(15, g_cfg.curve_points);
    TEST_ASSERT_EQUAL_INT(4200, g_cfg.curve[0].mv);
    TEST_ASSERT_EQUAL_INT(100, g_cfg.curve[0].percent);
    TEST_ASSERT_EQUAL_INT(3000, g_cfg.curve[14].mv);
    TEST_ASSERT_EQUAL_INT(0, g_cfg.curve[14].percent);

    /* Window, leak threshold, EMA weight: docs/demo_battery.md section 3 fixed table */
    TEST_ASSERT_EQUAL_INT(4200, g_cfg.vbat_max_mv);
    TEST_ASSERT_EQUAL_INT(3000, g_cfg.vbat_min_mv);
    TEST_ASSERT_EQUAL_INT(5, g_cfg.leak_warn_percent);
    TEST_ASSERT_EQUAL_INT(40, g_cfg.ema_weight_percent);
    /* The divider comes from compile switches (config DIV_NUM/DIV_DEN, 3:1 after
     * the re-work); the test only asserts that the defaults use the macros and does
     * not hard-code the ratio */
    TEST_ASSERT_EQUAL_INT(HWDEMO_BATTERY_ADC_DIV_NUM, g_cfg.divider_num);
    TEST_ASSERT_EQUAL_INT(HWDEMO_BATTERY_ADC_DIV_DEN, g_cfg.divider_den);

    /* The curve must be strictly descending; the interpolation relies on it */
    {
        int i;
        for (i = 1; i < g_cfg.curve_points; ++i)
        {
            TEST_ASSERT_TRUE(g_cfg.curve[i - 1].mv > g_cfg.curve[i].mv);
            TEST_ASSERT_TRUE(g_cfg.curve[i - 1].percent >= g_cfg.curve[i].percent);
        }
    }

    TEST_ASSERT_TRUE(demo_bat_config_is_valid(&g_cfg));
}

static void test_config_validation_rejects_bad_values(void)
{
    demo_bat_config_t bad;

    TEST_ASSERT_FALSE(demo_bat_config_is_valid(NULL));

    bad = g_cfg;
    bad.curve = NULL;
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));

    bad = g_cfg;
    bad.curve_points = 1; /* a single point cannot be interpolated */
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));

    bad = g_cfg;
    bad.divider_den = 0; /* divide by zero */
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));

    bad = g_cfg;
    bad.divider_num = 0;
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));

    bad = g_cfg;
    bad.ema_weight_percent = -1;
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));

    bad = g_cfg;
    bad.ema_weight_percent = 101;
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));

    bad = g_cfg;
    bad.ema_weight_percent = 0; /* 0 and 100 are both valid bounds */
    TEST_ASSERT_TRUE(demo_bat_config_is_valid(&bad));
    bad.ema_weight_percent = 100;
    TEST_ASSERT_TRUE(demo_bat_config_is_valid(&bad));

    /* The window is board-configurable (HWDEMO_BATTERY_ADC_WINDOW_*_MV), so a
     * swapped pair must be rejected instead of silently disabling both
     * out-of-window warnings. */
    bad = g_cfg;
    bad.vbat_min_mv = bad.vbat_max_mv;
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));
    bad.vbat_min_mv = bad.vbat_max_mv + 1;
    TEST_ASSERT_FALSE(demo_bat_config_is_valid(&bad));
    bad = g_cfg;
    bad.vbat_min_mv = 2800; /* a widened board window stays valid */
    bad.vbat_max_mv = 4300;
    TEST_ASSERT_TRUE(demo_bat_config_is_valid(&bad));
}

/* -------------------------------------------------------------------------
 * Divider conversion
 * ------------------------------------------------------------------------- */

static void test_divider_ratio_conversion(void)
{
    /* Explicit 2:1 (old 47K/47K board): vadc 1986 mV => vbat 3972 mV */
    demo_bat_config_t legacy = g_cfg;
    legacy.divider_num = 2;
    legacy.divider_den = 1;

    TEST_ASSERT_EQUAL_INT(3972, demo_bat_vbat_from_vadc(&legacy, 1986));
    TEST_ASSERT_EQUAL_INT(4200, demo_bat_vbat_from_vadc(&legacy, 2100));

    /* Invalid input: 0 mV (branch just opened) and negative values both return 0,
     * never a negative voltage */
    TEST_ASSERT_EQUAL_INT(0, demo_bat_vbat_from_vadc(&legacy, 0));
    TEST_ASSERT_EQUAL_INT(0, demo_bat_vbat_from_vadc(&legacy, -5));

    /* An invalid config returns 0 instead of dividing */
    TEST_ASSERT_EQUAL_INT(0, demo_bat_vbat_from_vadc(NULL, 1000));

    /* Non-integer ratio: 3/2 => 1000 mV * 3 / 2 = 1500 mV */
    {
        demo_bat_config_t cfg = g_cfg;
        cfg.divider_num = 3;
        cfg.divider_den = 2;
        TEST_ASSERT_EQUAL_INT(1500, demo_bat_vbat_from_vadc(&cfg, 1000));
        /* 1001 * 3 = 3003, /2 truncates toward zero => 1501 */
        TEST_ASSERT_EQUAL_INT(1501, demo_bat_vbat_from_vadc(&cfg, 1001));
    }
}

/* 3:1 re-work: the restored multiplier stays consistent with the BYPASS range
 * geometry */
static void test_divider_three_to_one_bypass_geometry(void)
{
    demo_bat_config_t cfg = g_cfg;
    cfg.divider_num = 3;
    cfg.divider_den = 1;

    /* Vbat = Vpin * 3: a 1450 mV pin means a 4350 mV battery */
    TEST_ASSERT_EQUAL_INT(4350, demo_bat_vbat_from_vadc(&cfg, 1450));
    /* The other way round: 4200 mV battery => 1400 mV pin */
    TEST_ASSERT_EQUAL_INT(1400, demo_bat_pin_from_vbat(&cfg, 4200));
    TEST_ASSERT_EQUAL_INT(1600, demo_bat_pin_from_vbat(&cfg, 4800));
    /* 0 and an invalid config both return 0; callers use 0 to mean "cannot
     * compute" */
    TEST_ASSERT_EQUAL_INT(0, demo_bat_pin_from_vbat(&cfg, 0));
    TEST_ASSERT_EQUAL_INT(0, demo_bat_pin_from_vbat(NULL, 4200));

    /* 3:1 fits under the 1.6 V limit; 2:1 overruns it at a 4.2 V battery (the
     * reason the board had to be re-worked) */
    TEST_ASSERT_TRUE(demo_bat_bypass_pin_ok(&cfg, 4200));
    TEST_ASSERT_TRUE(demo_bat_bypass_pin_ok(&cfg, 4800));
    /* 4830/3 = 1610 mV > 1600: the check uses the integer-divided pin value, so the
     * boundary is 4800 */
    TEST_ASSERT_FALSE(demo_bat_bypass_pin_ok(&cfg, 4830));

    cfg.divider_num = 2;
    TEST_ASSERT_EQUAL_INT(2100, demo_bat_pin_from_vbat(&cfg, 4200));
    TEST_ASSERT_FALSE(demo_bat_bypass_pin_ok(&cfg, 4200));
    TEST_ASSERT_TRUE(demo_bat_bypass_pin_ok(&cfg, 3200));
    TEST_ASSERT_FALSE(demo_bat_bypass_pin_ok(&cfg, 3210));
}

/* -------------------------------------------------------------------------
 * OCV curve and percentage
 * ------------------------------------------------------------------------- */

static void test_percent_curve_matches_golden_samples(void)
{
    /* Points on the curve must be returned verbatim */
    TEST_ASSERT_EQUAL_INT(100, demo_bat_percent_from_mv(&g_cfg, 4200));
    TEST_ASSERT_EQUAL_INT(92, demo_bat_percent_from_mv(&g_cfg, 4100));
    TEST_ASSERT_EQUAL_INT(76, demo_bat_percent_from_mv(&g_cfg, 3900));
    TEST_ASSERT_EQUAL_INT(68, demo_bat_percent_from_mv(&g_cfg, 3850));
    TEST_ASSERT_EQUAL_INT(24, demo_bat_percent_from_mv(&g_cfg, 3600));
    TEST_ASSERT_EQUAL_INT(9, demo_bat_percent_from_mv(&g_cfg, 3500));
    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(&g_cfg, 3000));

    /* In-segment linear interpolation (hand-computed):
     * 3950: 3900(76)..4000(84), span 100 mV / 8%  => 76 + 50*8/100 = 80
     * 3972: same segment                 => 76 + 72*8/100 = 81
     * 3625: 3600(24)..3650(34), span 50 mV / 10% => 24 + 25*10/50 = 29
     * 3875: 3850(68)..3900(76), span 50 mV / 8%  => 68 + 25*8/50  = 72
     */
    TEST_ASSERT_EQUAL_INT(80, demo_bat_percent_from_mv(&g_cfg, 3950));
    TEST_ASSERT_EQUAL_INT(81, demo_bat_percent_from_mv(&g_cfg, 3972));
    TEST_ASSERT_EQUAL_INT(29, demo_bat_percent_from_mv(&g_cfg, 3625));
    TEST_ASSERT_EQUAL_INT(72, demo_bat_percent_from_mv(&g_cfg, 3875));

    /* Hand-made curve: 4000..3400, 4000=100 / 3800=50 / 3400=0
     * 3900: 3800(50)..4000(100), span 200 mV / 50% => 50 + 100*50/200 = 75
     * 3600: 3400(0)..3800(50),  span 400 mV / 50% => 0  + 200*50/400 = 25
     */
    {
        demo_bat_config_t cfg = g_cfg;
        cfg.curve = g_test_curve;
        cfg.curve_points = (int)(sizeof(g_test_curve) / sizeof(g_test_curve[0]));
        TEST_ASSERT_EQUAL_INT(75, demo_bat_percent_from_mv(&cfg, 3900));
        TEST_ASSERT_EQUAL_INT(25, demo_bat_percent_from_mv(&cfg, 3600));
    }
}

static void test_percent_clamps_outside_curve(void)
{
    /* Above the table head clamps to 100%, below the tail clamps to 0%; never out
     * of range or negative */
    TEST_ASSERT_EQUAL_INT(100, demo_bat_percent_from_mv(&g_cfg, 4300));
    TEST_ASSERT_EQUAL_INT(100, demo_bat_percent_from_mv(&g_cfg, 2147483647));
    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(&g_cfg, 2999));
    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(&g_cfg, 0));
    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(&g_cfg, -2147483647 - 1));
}

static void test_percent_rejects_bad_config(void)
{
    demo_bat_config_t bad;

    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(NULL, 3900));

    bad = g_cfg;
    bad.curve = NULL;
    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(&bad, 3900));

    bad = g_cfg;
    bad.curve_points = 1;
    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(&bad, 3900));

    bad = g_cfg;
    bad.curve_points = 0;
    TEST_ASSERT_EQUAL_INT(0, demo_bat_percent_from_mv(&bad, 3900));
}

static void test_level_names_buckets(void)
{
    /* Buckets match components/driver/battery: >=80 FULL ... <20 EMPTY */
    TEST_ASSERT_EQUAL_STRING("FULL", demo_bat_level_name(100));
    TEST_ASSERT_EQUAL_STRING("FULL", demo_bat_level_name(80));
    TEST_ASSERT_EQUAL_STRING("HIGH", demo_bat_level_name(79));
    TEST_ASSERT_EQUAL_STRING("HIGH", demo_bat_level_name(60));
    TEST_ASSERT_EQUAL_STRING("MID", demo_bat_level_name(59));
    TEST_ASSERT_EQUAL_STRING("MID", demo_bat_level_name(40));
    TEST_ASSERT_EQUAL_STRING("LOW", demo_bat_level_name(39));
    TEST_ASSERT_EQUAL_STRING("LOW", demo_bat_level_name(20));
    TEST_ASSERT_EQUAL_STRING("EMPTY", demo_bat_level_name(19));
    TEST_ASSERT_EQUAL_STRING("EMPTY", demo_bat_level_name(0));
}

/* -------------------------------------------------------------------------
 * EMA smoothing
 * ------------------------------------------------------------------------- */

static void test_ema_first_sample_and_weighting(void)
{
    /* The first sample (previous < 0 means no valid sample yet) becomes the initial
     * value */
    TEST_ASSERT_EQUAL_INT(3972, demo_bat_ema_apply(-1, 3972, 40));
    TEST_ASSERT_EQUAL_INT(3972, demo_bat_ema_apply(-1, 3972, 0));

    /* prev 4000, sample 3800, weight 40% => 4000 + (3800-4000)*40/100 = 3920 */
    TEST_ASSERT_EQUAL_INT(3920, demo_bat_ema_apply(4000, 3800, 40));

    /* Weight 0% means no update at all; 100% replaces outright */
    TEST_ASSERT_EQUAL_INT(4000, demo_bat_ema_apply(4000, 3800, 0));
    TEST_ASSERT_EQUAL_INT(3800, demo_bat_ema_apply(4000, 3800, 100));

    /* The upward direction converges by weight too: prev 3800, sample 4000, 40%
     * => 3880 */
    TEST_ASSERT_EQUAL_INT(3880, demo_bat_ema_apply(3800, 4000, 40));
}

static void test_ema_weight_bounds_and_int_extremes(void)
{
    /* Out-of-range weights clamp to the bounds, never an out-of-range percentage */
    TEST_ASSERT_EQUAL_INT(4000, demo_bat_ema_apply(4000, 3800, -5));
    TEST_ASSERT_EQUAL_INT(3800, demo_bat_ema_apply(4000, 3800, 150));

    /* INT_MIN is likewise treated as an invalid initial value ("no sample yet") */
    TEST_ASSERT_EQUAL_INT(3500, demo_bat_ema_apply(-2147483647 - 1, 3500, 40));

    /* Extreme samples cannot overflow: at weight 100% the result is the sample
     * itself (including INT_MIN), and the intermediate value is computed in 64 bits
     * and clamped, so signed wraparound never happens */
    TEST_ASSERT_EQUAL_INT(-2147483647 - 1,
                          demo_bat_ema_apply(2147483647, -2147483647 - 1, 100));
    TEST_ASSERT_EQUAL_INT(2147483647, demo_bat_ema_apply(2147483647, 2147483647, 100));
    TEST_ASSERT_EQUAL_INT(2147483647, demo_bat_ema_apply(2147483647, -2147483647 - 1, 0));
}

/* -------------------------------------------------------------------------
 * Warning decisions
 * ------------------------------------------------------------------------- */

static void test_window_warnings_boundaries(void)
{
    /* The boundary itself (equal to the limit) is not out of range: >max and <min
     * are strict comparisons */
    TEST_ASSERT_FALSE(demo_bat_is_over_max(&g_cfg, 4200));
    TEST_ASSERT_TRUE(demo_bat_is_over_max(&g_cfg, 4201));
    TEST_ASSERT_FALSE(demo_bat_is_under_min(&g_cfg, 3000));
    TEST_ASSERT_TRUE(demo_bat_is_under_min(&g_cfg, 2999));

    /* A NULL config raises no warning and does not crash */
    TEST_ASSERT_FALSE(demo_bat_is_over_max(NULL, 5000));
    TEST_ASSERT_FALSE(demo_bat_is_under_min(NULL, 100));
}

static void test_leak_detection_and_ratio(void)
{
    int ratio = -1;

    /* Typical healthy value: baseline 3 mV / vbat 3972 mV => 0%, far below the 5%
     * threshold */
    TEST_ASSERT_FALSE(demo_bat_leak_detected(3, 3972, 5, &ratio));
    TEST_ASSERT_EQUAL_INT(0, ratio);

    /* The threshold is a strict greater-than: baseline 200 / vbat 4000 = exactly 5%
     * => no warning */
    TEST_ASSERT_FALSE(demo_bat_leak_detected(200, 4000, 5, &ratio));
    TEST_ASSERT_EQUAL_INT(5, ratio);

    /* 201/4000 = 5.025% > 5% => warning; the ratio truncates to 5 as an integer */
    TEST_ASSERT_TRUE(demo_bat_leak_detected(201, 4000, 5, &ratio));
    TEST_ASSERT_EQUAL_INT(5, ratio);

    /* Clear leakage: 1000/4000 = 25% */
    TEST_ASSERT_TRUE(demo_bat_leak_detected(1000, 4000, 5, &ratio));
    TEST_ASSERT_EQUAL_INT(25, ratio);

    /* The ratio output may be NULL */
    TEST_ASSERT_TRUE(demo_bat_leak_detected(1000, 4000, 5, NULL));
}

static void test_leak_detection_null_and_zero_vbat(void)
{
    int ratio = -1;

    /* baseline 0 (the branch really is open) raises no warning */
    TEST_ASSERT_FALSE(demo_bat_leak_detected(0, 4000, 5, &ratio));
    TEST_ASSERT_EQUAL_INT(0, ratio);

    /* vbat 0 (this sample is untrusted) raises no warning and never divides by
     * zero */
    TEST_ASSERT_FALSE(demo_bat_leak_detected(50, 0, 5, &ratio));
    TEST_ASSERT_EQUAL_INT(0, ratio);

    /* Both negative: likewise judged "no leak" */
    TEST_ASSERT_FALSE(demo_bat_leak_detected(-10, -10, 5, &ratio));
    TEST_ASSERT_EQUAL_INT(0, ratio);
}

/* -------------------------------------------------------------------------
 * Sampling source: names, flags, AT argument parsing (for AT+BATSRC)
 * ------------------------------------------------------------------------- */

static void test_source_name_and_flags(void)
{
    /* The names are the contract for AT replies and logs and must not change
     * silently */
    TEST_ASSERT_EQUAL_STRING("vbat", demo_bat_source_name(DEMO_BAT_SOURCE_VBAT));
    TEST_ASSERT_EQUAL_STRING("aio", demo_bat_source_name(DEMO_BAT_SOURCE_AIO));
    TEST_ASSERT_EQUAL_STRING("bypass", demo_bat_source_name(DEMO_BAT_SOURCE_BYPASS));
    TEST_ASSERT_EQUAL_STRING("unknown", demo_bat_source_name((demo_bat_source_e)7));

    /* Both external sources need the PIN25 switch and the 2/1 restore; the on-chip
     * channel needs neither */
    TEST_ASSERT_FALSE(demo_bat_source_uses_switch(DEMO_BAT_SOURCE_VBAT));
    TEST_ASSERT_TRUE(demo_bat_source_uses_switch(DEMO_BAT_SOURCE_AIO));
    TEST_ASSERT_TRUE(demo_bat_source_uses_switch(DEMO_BAT_SOURCE_BYPASS));
    TEST_ASSERT_FALSE(demo_bat_source_needs_divider(DEMO_BAT_SOURCE_VBAT));
    TEST_ASSERT_TRUE(demo_bat_source_needs_divider(DEMO_BAT_SOURCE_AIO));
    TEST_ASSERT_TRUE(demo_bat_source_needs_divider(DEMO_BAT_SOURCE_BYPASS));

    /* Only bypass uses the "skip the internal resistor network" tap */
    TEST_ASSERT_FALSE(demo_bat_source_uses_bypass(DEMO_BAT_SOURCE_VBAT));
    TEST_ASSERT_FALSE(demo_bat_source_uses_bypass(DEMO_BAT_SOURCE_AIO));
    TEST_ASSERT_TRUE(demo_bat_source_uses_bypass(DEMO_BAT_SOURCE_BYPASS));

    /* Enum range: 0..COUNT-1 is valid */
    TEST_ASSERT_TRUE(demo_bat_source_is_valid(0));
    TEST_ASSERT_TRUE(demo_bat_source_is_valid(1));
    TEST_ASSERT_TRUE(demo_bat_source_is_valid(2));
    TEST_ASSERT_FALSE(demo_bat_source_is_valid(-1));
    TEST_ASSERT_FALSE(demo_bat_source_is_valid(DEMO_BAT_SOURCE_COUNT));
}

/* Same-node comparison: aio and bypass are a pair; the on-chip channel has no
 * peer */
static void test_source_peer_tap_pairing(void)
{
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_BYPASS,
                          demo_bat_source_peer_tap(DEMO_BAT_SOURCE_AIO));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_AIO,
                          demo_bat_source_peer_tap(DEMO_BAT_SOURCE_BYPASS));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_VBAT,
                          demo_bat_source_peer_tap(DEMO_BAT_SOURCE_VBAT));
}

/* BYPASS full scale is 1600 mV; the clamp test leaves a 40 mV margin */
static void test_bypass_clamp_threshold(void)
{
    TEST_ASSERT_FALSE(demo_bat_tap_clamped(0));
    TEST_ASSERT_FALSE(demo_bat_tap_clamped(1263));   /* measured aio value on this board */
    TEST_ASSERT_FALSE(demo_bat_tap_clamped(1559));
    TEST_ASSERT_TRUE(demo_bat_tap_clamped(1560));    /* 1600 - 40 */
    TEST_ASSERT_TRUE(demo_bat_tap_clamped(1600));
    TEST_ASSERT_TRUE(demo_bat_tap_clamped(1618));    /* measured bypass value on this board */
}

static void test_source_parse_accepts_names_and_indexes(void)
{
    demo_bat_source_e source = (demo_bat_source_e)9;

    /* Names, case-insensitive */
    TEST_ASSERT_TRUE(demo_bat_source_parse("vbat", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_VBAT, source);
    TEST_ASSERT_TRUE(demo_bat_source_parse("AIO", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_AIO, source);
    TEST_ASSERT_TRUE(demo_bat_source_parse("VbAt", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_VBAT, source);
    TEST_ASSERT_TRUE(demo_bat_source_parse("bypass", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_BYPASS, source);
    TEST_ASSERT_TRUE(demo_bat_source_parse("ByPaSs", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_BYPASS, source);

    /* Index form: 0 -> vbat, 1 -> aio, 2 -> bypass */
    TEST_ASSERT_TRUE(demo_bat_source_parse("1", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_AIO, source);
    TEST_ASSERT_TRUE(demo_bat_source_parse("2", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_BYPASS, source);
    TEST_ASSERT_TRUE(demo_bat_source_parse("0", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_VBAT, source);
}

static void test_source_parse_rejects_bad_input(void)
{
    demo_bat_source_e source = DEMO_BAT_SOURCE_AIO;

    /* Invalid input is always rejected and must not modify out (otherwise AT would
     * "succeed" without taking effect) */
    TEST_ASSERT_FALSE(demo_bat_source_parse(NULL, &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_AIO, source);

    TEST_ASSERT_FALSE(demo_bat_source_parse("", &source));
    TEST_ASSERT_FALSE(demo_bat_source_parse("vbatx", &source));
    TEST_ASSERT_FALSE(demo_bat_source_parse("3", &source));
    TEST_ASSERT_FALSE(demo_bat_source_parse("-1", &source));
    TEST_ASSERT_FALSE(demo_bat_source_parse("bypas", &source));
    TEST_ASSERT_FALSE(demo_bat_source_parse(" vb", &source));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_SOURCE_AIO, source);

    /* A NULL out only returns failure, no dereference */
    TEST_ASSERT_FALSE(demo_bat_source_parse("vbat", NULL));
}

/* -------------------------------------------------------------------------
 * Charging state: ETA40543 dual status pin decode + two-sample debounce + fallback
 * inference
 * ------------------------------------------------------------------------- */

static void test_chg_reset_is_idle(void)
{
    demo_bat_chg_ctx_t ctx;

    memset(&ctx, 0xA5, sizeof(ctx));
    demo_bat_chg_reset(&ctx);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_IDLE, ctx.state);
    TEST_ASSERT_EQUAL_UINT32(0u, ctx.full_hold_ms);

    /* NULL is allowed (defensive) and must not crash */
    demo_bat_chg_reset(NULL);
}

static void test_chg_usb_insert_and_remove(void)
{
    demo_bat_chg_ctx_t ctx;

    demo_bat_chg_reset(&ctx);

    /* No USB: IDLE regardless of the percentage */
    demo_bat_chg_update(&ctx, false, 80, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_IDLE, ctx.state);

    /* USB plugged in and not full: CHARGING */
    demo_bat_chg_update(&ctx, true, 42, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);

    /* Unplugging returns to IDLE at once and clears the counter */
    demo_bat_chg_update(&ctx, true, 100, 3000u);
    demo_bat_chg_update(&ctx, false, 100, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_IDLE, ctx.state);
    TEST_ASSERT_EQUAL_UINT32(0u, ctx.full_hold_ms);
}

static void test_chg_full_requires_hold(void)
{
    demo_bat_chg_ctx_t ctx;
    int i;

    demo_bat_chg_reset(&ctx);

    /* 100% but only for 3 seconds: still reported as CHARGING */
    demo_bat_chg_update(&ctx, true, 100, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);
    TEST_ASSERT_EQUAL_UINT32(3000u, ctx.full_hold_ms);

    /* 3 s * 99 = 297 s, still 3 s short of the 5 minutes */
    for (i = 0; i < 98; ++i)
    {
        demo_bat_chg_update(&ctx, true, 100, 3000u);
    }
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);

    /* The 100th update reaches 300 s and reports FULL */
    demo_bat_chg_update(&ctx, true, 100, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, ctx.state);
    TEST_ASSERT_TRUE(ctx.full_hold_ms >= DEMO_BAT_CHG_FULL_HOLD_MS);
}

static void test_chg_full_hysteresis(void)
{
    demo_bat_chg_ctx_t ctx;
    int i;

    demo_bat_chg_reset(&ctx);
    for (i = 0; i < 100; ++i)
    {
        demo_bat_chg_update(&ctx, true, 100, 3000u);
    }
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, ctx.state);

    /* 99/98/97 all stay FULL, so the charger's CV phase does not bounce */
    demo_bat_chg_update(&ctx, true, 99, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, ctx.state);
    demo_bat_chg_update(&ctx, true, 98, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, ctx.state);
    demo_bat_chg_update(&ctx, true, 97, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, ctx.state);

    /* Only at 96 does it return to CHARGING, and the counter restarts */
    demo_bat_chg_update(&ctx, true, 96, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);
    TEST_ASSERT_EQUAL_UINT32(0u, ctx.full_hold_ms);

    /* Going back to 100 means waiting another full 5 minutes */
    demo_bat_chg_update(&ctx, true, 100, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);
}

static void test_chg_dt_and_percent_clamped(void)
{
    demo_bat_chg_ctx_t ctx;

    demo_bat_chg_reset(&ctx);

    /* A dt above the cap counts as 5 s only, it cannot skip 5 minutes at once */
    demo_bat_chg_update(&ctx, true, 100, 1000000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);
    TEST_ASSERT_EQUAL_UINT32(DEMO_BAT_CHG_MAX_DT_MS, ctx.full_hold_ms);

    /* Out-of-range percentages clamp: >100 counts as 100, <0 as 0 */
    demo_bat_chg_reset(&ctx);
    demo_bat_chg_update(&ctx, true, 250, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);

    demo_bat_chg_update(&ctx, true, -50, 3000u);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, ctx.state);
    TEST_ASSERT_EQUAL_UINT32(0u, ctx.full_hold_ms);
}

static void test_chg_pins_decode_all_states(void)
{
    /* ETA40543 STAT/STDBY are active low: both low is a hardware fault, not
     * charging/full */
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_IDLE,
                          demo_bat_chg_from_pins(false, false));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING,
                          demo_bat_chg_from_pins(true, false));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL,
                          demo_bat_chg_from_pins(false, true));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FAULT,
                          demo_bat_chg_from_pins(true, true));

    TEST_ASSERT_EQUAL_STRING("pin", demo_bat_chg_source_name(DEMO_BAT_CHG_SRC_PIN));
    TEST_ASSERT_EQUAL_STRING("infer", demo_bat_chg_source_name(DEMO_BAT_CHG_SRC_INFER));
    TEST_ASSERT_EQUAL_STRING("override",
                             demo_bat_chg_source_name(DEMO_BAT_CHG_SRC_OVERRIDE));
    TEST_ASSERT_EQUAL_STRING("none", demo_bat_chg_source_name(DEMO_BAT_CHG_SRC_NONE));
}

static void test_chg_pin_filter_requires_two_samples(void)
{
    demo_bat_chg_pin_filter_t filter;

    memset(&filter, 0xA5, sizeof(filter));
    demo_bat_chg_pin_filter_reset(&filter);
    TEST_ASSERT_FALSE(filter.valid);

    /* The first sample is taken directly, with no extra delay */
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_CHARGING));
    TEST_ASSERT_TRUE(filter.valid);

    /* A single-sample glitch is ignored */
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_FULL));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_CHARGING));

    /* Only two FULL samples in a row take effect */
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_FULL));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_FULL));

    /* Alternating chatter never changes the stable value */
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_IDLE));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_FULL));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_IDLE));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL,
                          demo_bat_chg_pin_filter_step(&filter, DEMO_BAT_CHG_FULL));
}

static void test_chg_set_pin_state_clears_hold(void)
{
    demo_bat_chg_ctx_t ctx;

    demo_bat_chg_reset(&ctx);

    /* First let the fallback accumulate to near full, then switch to the real pins:
     * the counter must be cleared */
    demo_bat_chg_update(&ctx, true, 100, 3000u);
    TEST_ASSERT_EQUAL_UINT32(3000u, ctx.full_hold_ms);

    demo_bat_chg_set_pin_state(&ctx, DEMO_BAT_CHG_FULL);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, ctx.state);
    TEST_ASSERT_EQUAL_UINT32(0u, ctx.full_hold_ms);

    demo_bat_chg_set_pin_state(&ctx, DEMO_BAT_CHG_FAULT);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FAULT, ctx.state);

    demo_bat_chg_set_pin_state(NULL, DEMO_BAT_CHG_IDLE);
}

static void test_chg_parse_and_names(void)
{
    demo_bat_chg_state_e state = DEMO_BAT_CHG_FULL;

    TEST_ASSERT_TRUE(demo_bat_chg_parse("idle", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_IDLE, state);
    TEST_ASSERT_TRUE(demo_bat_chg_parse("NONE", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_IDLE, state);
    TEST_ASSERT_TRUE(demo_bat_chg_parse("charging", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, state);
    TEST_ASSERT_TRUE(demo_bat_chg_parse("On", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, state);
    TEST_ASSERT_TRUE(demo_bat_chg_parse("full", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, state);
    TEST_ASSERT_TRUE(demo_bat_chg_parse("done", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, state);
    TEST_ASSERT_TRUE(demo_bat_chg_parse("2", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, state);

    TEST_ASSERT_TRUE(demo_bat_chg_parse("fault", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FAULT, state);
    TEST_ASSERT_TRUE(demo_bat_chg_parse("3", &state));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FAULT, state);

    TEST_ASSERT_FALSE(demo_bat_chg_parse("", &state));
    TEST_ASSERT_FALSE(demo_bat_chg_parse("real", &state));
    TEST_ASSERT_FALSE(demo_bat_chg_parse("4", &state));
    TEST_ASSERT_FALSE(demo_bat_chg_parse("charg", &state));
    TEST_ASSERT_FALSE(demo_bat_chg_parse(NULL, &state));
    TEST_ASSERT_FALSE(demo_bat_chg_parse("full", NULL));

    TEST_ASSERT_EQUAL_STRING("idle", demo_bat_chg_name(DEMO_BAT_CHG_IDLE));
    TEST_ASSERT_EQUAL_STRING("charging", demo_bat_chg_name(DEMO_BAT_CHG_CHARGING));
    TEST_ASSERT_EQUAL_STRING("full", demo_bat_chg_name(DEMO_BAT_CHG_FULL));
    TEST_ASSERT_EQUAL_STRING("fault", demo_bat_chg_name(DEMO_BAT_CHG_FAULT));
    TEST_ASSERT_EQUAL_STRING("NOT CHARGING", demo_bat_chg_text(DEMO_BAT_CHG_IDLE));
    TEST_ASSERT_EQUAL_STRING("CHARGING", demo_bat_chg_text(DEMO_BAT_CHG_CHARGING));
    TEST_ASSERT_EQUAL_STRING("FULL", demo_bat_chg_text(DEMO_BAT_CHG_FULL));
    TEST_ASSERT_EQUAL_STRING("CHARGE FAULT", demo_bat_chg_text(DEMO_BAT_CHG_FAULT));
}

static void test_chg_parse_set_real_and_force(void)
{
    bool real = false;
    demo_bat_chg_state_e state = DEMO_BAT_CHG_IDLE;
    int percent = -1;

    /* real / auto: clears the override, no percentage allowed */
    TEST_ASSERT_TRUE(demo_bat_chg_parse_set("real", &real, &state, &percent));
    TEST_ASSERT_TRUE(real);
    TEST_ASSERT_EQUAL_INT(-1, percent);

    TEST_ASSERT_TRUE(demo_bat_chg_parse_set("auto", &real, &state, &percent));
    TEST_ASSERT_TRUE(real);

    /* Forced state plus an optional percentage */
    TEST_ASSERT_TRUE(demo_bat_chg_parse_set("charging", &real, &state, &percent));
    TEST_ASSERT_FALSE(real);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_CHARGING, state);
    TEST_ASSERT_EQUAL_INT(-1, percent);

    TEST_ASSERT_TRUE(demo_bat_chg_parse_set("full,100", &real, &state, &percent));
    TEST_ASSERT_FALSE(real);
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FULL, state);
    TEST_ASSERT_EQUAL_INT(100, percent);

    TEST_ASSERT_TRUE(demo_bat_chg_parse_set("idle,0", &real, &state, &percent));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_IDLE, state);
    TEST_ASSERT_EQUAL_INT(0, percent);

    /* The bench can force fault too, to check the screen/AT fault text */
    TEST_ASSERT_TRUE(demo_bat_chg_parse_set("fault", &real, &state, &percent));
    TEST_ASSERT_EQUAL_INT(DEMO_BAT_CHG_FAULT, state);
}

static void test_chg_parse_set_rejects_bad(void)
{
    bool real = false;
    demo_bat_chg_state_e state = DEMO_BAT_CHG_IDLE;
    int percent = -1;

    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("real,50", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("full,", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("full,101", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("full,-1", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("full,5x", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("bogus", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set("verylongmodename", &real, &state, &percent));
    TEST_ASSERT_FALSE(demo_bat_chg_parse_set(NULL, &real, &state, &percent));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_default_config_contract);
    RUN_TEST(test_config_validation_rejects_bad_values);
    RUN_TEST(test_divider_ratio_conversion);
    RUN_TEST(test_divider_three_to_one_bypass_geometry);
    RUN_TEST(test_percent_curve_matches_golden_samples);
    RUN_TEST(test_percent_clamps_outside_curve);
    RUN_TEST(test_percent_rejects_bad_config);
    RUN_TEST(test_level_names_buckets);
    RUN_TEST(test_ema_first_sample_and_weighting);
    RUN_TEST(test_ema_weight_bounds_and_int_extremes);
    RUN_TEST(test_window_warnings_boundaries);
    RUN_TEST(test_leak_detection_and_ratio);
    RUN_TEST(test_leak_detection_null_and_zero_vbat);
    RUN_TEST(test_source_name_and_flags);
    RUN_TEST(test_source_parse_accepts_names_and_indexes);
    RUN_TEST(test_source_parse_rejects_bad_input);
    RUN_TEST(test_source_peer_tap_pairing);
    RUN_TEST(test_bypass_clamp_threshold);
    RUN_TEST(test_chg_reset_is_idle);
    RUN_TEST(test_chg_usb_insert_and_remove);
    RUN_TEST(test_chg_full_requires_hold);
    RUN_TEST(test_chg_full_hysteresis);
    RUN_TEST(test_chg_dt_and_percent_clamped);
    RUN_TEST(test_chg_pins_decode_all_states);
    RUN_TEST(test_chg_pin_filter_requires_two_samples);
    RUN_TEST(test_chg_set_pin_state_clears_hold);
    RUN_TEST(test_chg_parse_and_names);
    RUN_TEST(test_chg_parse_set_real_and_force);
    RUN_TEST(test_chg_parse_set_rejects_bad);
    return UNITY_END();
}
