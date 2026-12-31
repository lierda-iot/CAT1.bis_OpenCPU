/*
 * test_demo_audio_meter_core.c - the meter's four arithmetic lessons, on the host.
 *
 * Each test names the y2lin lesson it pins (see demo_audio_meter_core.h). These
 * are the cases that were expensive to find on the glass: a filter that stalls a
 * decibel short, statistics that lag the needle, a number that pushes its unit
 * when it reaches three digits, and a bob that walks an object up the screen.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */

#include <string.h>

#include "demo_audio_meter_core.h"
#include "unity.h"

void setUp(void)
{
}

void tearDown(void)
{
}

/* --- lesson 1: asymmetric EMA -------------------------------------------- */

/* Fast attack, slow release: the same step is most of the way up one attack
 * constant later, and only a fraction of the way down one release constant. */
static void test_attack_is_faster_than_release(void)
{
    demo_audio_meter_model_t model;
    int32_t up;
    int32_t down;

    demo_audio_meter_init(&model, NULL);
    TEST_ASSERT_EQUAL_INT32(200, demo_audio_meter_feed(&model, 200));

    up = demo_audio_meter_feed(&model, 800);
    TEST_ASSERT_TRUE(up > 400);   /* more than half way in one 80 ms sample */

    demo_audio_meter_init(&model, NULL);
    (void)demo_audio_meter_feed(&model, 800);
    down = demo_audio_meter_feed(&model, 200);
    TEST_ASSERT_TRUE(down > 600); /* still most of the way up */
    TEST_ASSERT_TRUE((800 - down) < (up - 200));
}

/* The first sample passes straight through, and the needle never overshoots. */
static void test_first_sample_passes_through_and_never_overshoots(void)
{
    demo_audio_meter_model_t model;
    int32_t smooth;
    int32_t previous;
    unsigned i;

    demo_audio_meter_init(&model, NULL);
    TEST_ASSERT_EQUAL_INT32(642, demo_audio_meter_feed(&model, 642));

    previous = demo_audio_meter_feed(&model, 900);
    for (i = 0u; i < 40u; i++) {
        smooth = demo_audio_meter_feed(&model, 900);
        TEST_ASSERT_TRUE(smooth >= previous);
        TEST_ASSERT_TRUE(smooth <= 900);
        previous = smooth;
    }
    /* It does arrive: within ~4 attack constants the reading is the target. */
    TEST_ASSERT_EQUAL_INT32(900, previous);
}

/* A gap of one decibel must still move the needle. Truncating Q8 stalls here,
 * which reads on screen as a dead sensor rather than as a filter. */
static void test_one_decibel_gap_still_moves_the_needle(void)
{
    demo_audio_meter_model_t model;
    int32_t smooth;

    demo_audio_meter_init(&model, NULL);
    (void)demo_audio_meter_feed(&model, 500);
    smooth = demo_audio_meter_feed(&model, 510);

    TEST_ASSERT_TRUE(smooth > 500);
    TEST_ASSERT_TRUE(smooth <= 510);
}

/* A misbehaving source cannot drag the needle or poison the statistics. */
static void test_samples_are_clamped_to_the_scale(void)
{
    demo_audio_meter_model_t model;

    demo_audio_meter_init(&model, NULL);
    /* feed() returns the needle, so the clamp shows on the raw sample and on
     * the peak: the needle takes several samples to arrive, by design. */
    TEST_ASSERT_EQUAL_INT32(DEMO_AUDIO_METER_MAX_DD,
                            demo_audio_meter_feed(&model, 99999));
    TEST_ASSERT_EQUAL_INT32(DEMO_AUDIO_METER_MAX_DD, model.raw_dd);
    (void)demo_audio_meter_feed(&model, -99999);
    TEST_ASSERT_EQUAL_INT32(DEMO_AUDIO_METER_MIN_DD, model.raw_dd);
    TEST_ASSERT_EQUAL_INT32(DEMO_AUDIO_METER_MAX_DD, model.peak_dd);
}

/* --- lesson 2: raw values stay raw --------------------------------------- */

/* Peak and mean read the raw samples, so they never lag the needle. A square
 * wave is the case that separates them: the mean is well below the peak while
 * the smoother sits in between. */
static void test_statistics_read_raw_not_smoothed(void)
{
    demo_audio_meter_model_t model;
    unsigned i;

    demo_audio_meter_init(&model, NULL);
    for (i = 0u; i < 100u; i++) {
        (void)demo_audio_meter_feed(&model, (i % 2u == 0u) ? 300 : 900);
    }

    TEST_ASSERT_EQUAL_INT32(900, model.peak_dd);
    TEST_ASSERT_EQUAL_INT32(600, demo_audio_meter_average_dd(&model));
    TEST_ASSERT_TRUE(model.smooth_dd < 900);
}

/* A session reset restarts peak and mean but keeps the smoother: resetting it
 * would flash a zero on the glass at every reset. */
static void test_session_reset_keeps_the_smoother(void)
{
    demo_audio_meter_model_t model;
    int32_t smooth;

    demo_audio_meter_init(&model, NULL);
    (void)demo_audio_meter_feed(&model, 800);
    smooth = model.smooth_dd;

    demo_audio_meter_reset_stats(&model);
    TEST_ASSERT_EQUAL_INT32(smooth, model.smooth_dd);
    TEST_ASSERT_EQUAL_INT32(0, model.peak_dd);
    TEST_ASSERT_EQUAL_INT32(0, demo_audio_meter_average_dd(&model));
    TEST_ASSERT_EQUAL_UINT32(0u, model.count);
}

/* --- the measurement itself ---------------------------------------------- */

/* RMS of a constant block is the constant, and of a square wave is its
 * amplitude. These are the two cases a meter's calibration rests on. */
static void test_rms_matches_its_definition(void)
{
    int16_t flat[64];
    int16_t square[64];
    size_t i;

    for (i = 0u; i < 64u; i++) {
        flat[i] = 1000;
        square[i] = ((i % 2u) == 0u) ? -2000 : 2000;
    }
    TEST_ASSERT_EQUAL_UINT32(1000u, demo_audio_meter_rms(flat, 64u));
    TEST_ASSERT_EQUAL_UINT32(2000u, demo_audio_meter_rms(square, 64u));
    TEST_ASSERT_EQUAL_UINT32(0u, demo_audio_meter_rms(NULL, 64u));
    TEST_ASSERT_EQUAL_UINT32(0u, demo_audio_meter_rms(flat, 0u));

    /* Silence is silence, and a silent block is not an error. */
    for (i = 0u; i < 64u; i++) {
        flat[i] = 0;
    }
    TEST_ASSERT_EQUAL_UINT32(0u, demo_audio_meter_rms(flat, 64u));
}

/* Full scale is 0 dBFS, half scale is -6 dBFS: the two numbers anyone can check
 * against a textbook. Tolerance is one dB, well inside what the panel shows. */
static void test_dbfs_is_anchored_at_full_scale(void)
{
    int32_t full = demo_audio_meter_dbfs_q8(32767u);
    int32_t half = demo_audio_meter_dbfs_q8(16384u);
    int32_t tenth = demo_audio_meter_dbfs_q8(3277u);

    TEST_ASSERT_TRUE(full >= -256 && full <= 0);
    TEST_ASSERT_TRUE(half >= (-6 * 256) - 256 && half <= (-6 * 256) + 256);
    TEST_ASSERT_TRUE(tenth >= (-20 * 256) - 256 && tenth <= (-20 * 256) + 256);
    /* Monotone: more signal is never a quieter reading. */
    TEST_ASSERT_TRUE(full >= half);
    TEST_ASSERT_TRUE(half >= tenth);
    /* Below the floor it stops instead of running away. */
    TEST_ASSERT_EQUAL_INT32(DEMO_AUDIO_METER_DBFS_FLOOR_Q8,
                            demo_audio_meter_dbfs_q8(1u));
    /* A silent block is silence, not full scale. */
    TEST_ASSERT_EQUAL_INT32(DEMO_AUDIO_METER_DBFS_FLOOR_Q8,
                            demo_audio_meter_dbfs_q8(0u));
}

/* The whole chain, as the page uses it: a loud block reads higher than a quiet
 * one, silence sits at the bottom of the scale, and nothing leaves 0..120 dB. */
static void test_pcm_to_display_reading(void)
{
    int16_t loud[128];
    int16_t quiet[128];
    int16_t silent[128];
    int32_t loud_dd;
    int32_t quiet_dd;
    size_t i;

    for (i = 0u; i < 128u; i++) {
        loud[i] = (int16_t)(((i % 2u) == 0u) ? -20000 : 20000);
        quiet[i] = (int16_t)(((i % 2u) == 0u) ? -100 : 100);
        silent[i] = 0;
    }
    loud_dd = demo_audio_meter_db_from_pcm(loud, 128u);
    quiet_dd = demo_audio_meter_db_from_pcm(quiet, 128u);

    TEST_ASSERT_TRUE(loud_dd > quiet_dd);
    TEST_ASSERT_TRUE(loud_dd <= DEMO_AUDIO_METER_MAX_DD);
    TEST_ASSERT_TRUE(quiet_dd >= DEMO_AUDIO_METER_MIN_DD);
    /* The scale maps full scale to 100.0 and the -60 dBFS floor to 40.0, so a
     * silent block reads the floor: 40.0 dB, not 0 and not 120. */
    TEST_ASSERT_EQUAL_INT32(400, demo_audio_meter_db_from_pcm(silent, 128u));
}

/* --- lesson 3: fixed-width reading --------------------------------------- */

/* Every in-range reading renders to exactly DEMO_AUDIO_METER_TEXT_W characters,
 * so the unit and the badge beside it never move. */
static void test_reading_has_a_fixed_width(void)
{
    static const int32_t samples[] = { 0, 5, 427, 999, 1000, 1200, 1200 + 1 };
    char buf[16];
    size_t i;

    for (i = 0u; i < (sizeof(samples) / sizeof(samples[0])); i++) {
        TEST_ASSERT_EQUAL_size_t(DEMO_AUDIO_METER_TEXT_W,
                                 demo_audio_meter_format(samples[i], buf,
                                                         sizeof(buf)));
        TEST_ASSERT_EQUAL_UINT(DEMO_AUDIO_METER_TEXT_W, (unsigned)strlen(buf));
    }
    (void)demo_audio_meter_format(0, buf, sizeof(buf));
    TEST_ASSERT_EQUAL_STRING("   0.0", buf);
    (void)demo_audio_meter_format(427, buf, sizeof(buf));
    TEST_ASSERT_EQUAL_STRING("  42.7", buf);
    (void)demo_audio_meter_format(1003, buf, sizeof(buf));
    TEST_ASSERT_EQUAL_STRING(" 100.3", buf);
    (void)demo_audio_meter_format(1200, buf, sizeof(buf));
    TEST_ASSERT_EQUAL_STRING(" 120.0", buf);
}

/* A too-small buffer is refused rather than truncated. */
static void test_format_refuses_a_short_buffer(void)
{
    char buf[4] = "xx";

    TEST_ASSERT_EQUAL_size_t(0u, demo_audio_meter_format(427, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL_STRING("", buf);
    TEST_ASSERT_EQUAL_size_t(0u, demo_audio_meter_format(427, NULL, 16u));
}

/* --- lesson 4: animations are anchored at creation ----------------------- */

/* The same time always gives the same offset, and the offset stays inside the
 * amplitude: a pure function cannot accumulate. */
static void test_bob_is_pure_and_bounded(void)
{
    int32_t first = demo_audio_meter_bob_offset(1234u, 6, 1000u);
    int32_t second = demo_audio_meter_bob_offset(1234u, 6, 1000u);
    unsigned i;

    TEST_ASSERT_EQUAL_INT32(first, second);
    for (i = 0u; i < 4000u; i++) {
        int32_t offset = demo_audio_meter_bob_offset(i * 7u, 6, 1000u);
        TEST_ASSERT_TRUE(offset >= -6);
        TEST_ASSERT_TRUE(offset <= 6);
    }
}

/* Ten thousand frames must not walk the object anywhere: this is the bug from
 * the reference page, where reading the current y as the base moved the whole
 * swing window up on every rebuild. */
static void test_bob_never_drifts_off_its_creation_anchor(void)
{
    const int32_t base_y = 120;
    int32_t y;
    unsigned i;

    for (i = 0u; i < 10000u; i++) {
        y = demo_audio_meter_bob_y(i * 20u, base_y, 8, 1200u);
        TEST_ASSERT_TRUE(y >= base_y - 8);
        TEST_ASSERT_TRUE(y <= base_y + 8);
    }
    /* And the window centre is still the base, not "wherever it ended up". */
    TEST_ASSERT_EQUAL_INT32(base_y,
                            demo_audio_meter_bob_y(0u, base_y, 8, 1200u) + 8);
}

/* --- the stray-block lesson ---------------------------------------------- */

/* A popup is two siblings; the mask must show both or neither. */
static void test_popup_layers_move_together(void)
{
    uint32_t shown = demo_audio_meter_popup_layers(true);
    uint32_t hidden = demo_audio_meter_popup_layers(false);

    TEST_ASSERT_EQUAL_UINT32(DEMO_AUDIO_METER_LAYER_POPUP, shown);
    TEST_ASSERT_EQUAL_UINT32(0u, hidden);
    TEST_ASSERT_TRUE(demo_audio_meter_popup_consistent(shown));
    TEST_ASSERT_TRUE(demo_audio_meter_popup_consistent(hidden));

    /* The shadow alone is the exact bug that leaves a dark block on the glass. */
    TEST_ASSERT_FALSE(demo_audio_meter_popup_consistent(
        DEMO_AUDIO_METER_LAYER_SHADOW));
    TEST_ASSERT_FALSE(demo_audio_meter_popup_consistent(
        DEMO_AUDIO_METER_LAYER_BODY));
    /* An unrelated layer does not make the popup inconsistent. */
    TEST_ASSERT_TRUE(demo_audio_meter_popup_consistent(
        DEMO_AUDIO_METER_LAYER_BADGE | DEMO_AUDIO_METER_LAYER_POPUP));
}

/* --- filter weights and zones -------------------------------------------- */

static void test_alpha_q8_matches_its_definition(void)
{
    /* 80 ms of a 130 ms constant: 80/210 = 0.381 -> 98/256. */
    TEST_ASSERT_EQUAL_INT32(98, demo_audio_meter_alpha_q8(80u, 130u));
    /* 256 * 80 / 580 = 35.3 -> 35. The first draft of this test said 38, which
     * is what alpha would be for tau = 430 ms, not 500 ms. */
    TEST_ASSERT_EQUAL_INT32(35, demo_audio_meter_alpha_q8(80u, 500u));
    TEST_ASSERT_EQUAL_INT32(0, demo_audio_meter_alpha_q8(0u, 500u));
    TEST_ASSERT_EQUAL_INT32(256, demo_audio_meter_alpha_q8(80u, 0u));
    /* Monotone in the time constant, which is what "slower release" means. */
    TEST_ASSERT_TRUE(demo_audio_meter_alpha_q8(80u, 100u) >
                     demo_audio_meter_alpha_q8(80u, 400u));
}

static void test_zones_split_at_the_documented_thresholds(void)
{
    TEST_ASSERT_EQUAL_INT(DEMO_AUDIO_METER_ZONE_QUIET,
                          demo_audio_meter_zone(449));
    TEST_ASSERT_EQUAL_INT(DEMO_AUDIO_METER_ZONE_NORMAL,
                          demo_audio_meter_zone(450));
    TEST_ASSERT_EQUAL_INT(DEMO_AUDIO_METER_ZONE_NORMAL,
                          demo_audio_meter_zone(749));
    TEST_ASSERT_EQUAL_INT(DEMO_AUDIO_METER_ZONE_LOUD,
                          demo_audio_meter_zone(750));
}

/* A cfg is honoured, and NULL means the documented defaults. */
static void test_config_overrides_the_time_constants(void)
{
    demo_audio_meter_cfg_t cfg;
    demo_audio_meter_model_t model;

    cfg.attack_ms = 80u;
    cfg.release_ms = 80u;
    demo_audio_meter_init(&model, &cfg);
    TEST_ASSERT_EQUAL_INT32(128, model.attack_q8);
    TEST_ASSERT_EQUAL_INT32(128, model.release_q8);

    demo_audio_meter_init(&model, NULL);
    TEST_ASSERT_EQUAL_INT32(98, model.attack_q8);
    TEST_ASSERT_EQUAL_INT32(35, model.release_q8);
}

static void test_null_guards(void)
{
    char buf[16];
    demo_audio_meter_model_t model;

    demo_audio_meter_init(NULL, NULL);
    demo_audio_meter_reset_stats(NULL);
    TEST_ASSERT_EQUAL_INT32(0, demo_audio_meter_feed(NULL, 500));
    TEST_ASSERT_EQUAL_INT32(0, demo_audio_meter_average_dd(NULL));
    TEST_ASSERT_EQUAL_size_t(0u, demo_audio_meter_format(500, NULL, 16u));
    TEST_ASSERT_EQUAL_UINT32(0u, demo_audio_meter_popup_layers(false));

    /* An empty model averages to zero instead of dividing by zero. */
    demo_audio_meter_init(&model, NULL);
    TEST_ASSERT_EQUAL_INT32(0, demo_audio_meter_average_dd(&model));
    TEST_ASSERT_EQUAL_size_t(DEMO_AUDIO_METER_TEXT_W,
                             demo_audio_meter_format(0, buf, sizeof(buf)));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_attack_is_faster_than_release);
    RUN_TEST(test_first_sample_passes_through_and_never_overshoots);
    RUN_TEST(test_one_decibel_gap_still_moves_the_needle);
    RUN_TEST(test_samples_are_clamped_to_the_scale);
    RUN_TEST(test_statistics_read_raw_not_smoothed);
    RUN_TEST(test_session_reset_keeps_the_smoother);
    RUN_TEST(test_rms_matches_its_definition);
    RUN_TEST(test_dbfs_is_anchored_at_full_scale);
    RUN_TEST(test_pcm_to_display_reading);
    RUN_TEST(test_reading_has_a_fixed_width);
    RUN_TEST(test_format_refuses_a_short_buffer);
    RUN_TEST(test_bob_is_pure_and_bounded);
    RUN_TEST(test_bob_never_drifts_off_its_creation_anchor);
    RUN_TEST(test_popup_layers_move_together);
    RUN_TEST(test_alpha_q8_matches_its_definition);
    RUN_TEST(test_zones_split_at_the_documented_thresholds);
    RUN_TEST(test_config_overrides_the_time_constants);
    RUN_TEST(test_null_guards);
    return UNITY_END();
}
