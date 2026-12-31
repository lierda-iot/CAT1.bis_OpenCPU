#include <limits.h>

#include "unity.h"
#include "demo_audio_tone_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_volume_boundaries_and_set_get_roundtrip(void)
{
    demo_audio_tone_core_volume_t state = { 100 };

    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_set(&state, 0));
    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_get(&state));

    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_set(&state, 100));
    TEST_ASSERT_EQUAL_INT(100, demo_audio_tone_core_volume_get(&state));
}

static void test_volume_out_of_range_and_updates(void)
{
    demo_audio_tone_core_volume_t state = { 100 };

    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, -1));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, 101));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, 1000));

    /* Rejected set leaves the previous value untouched. */
    TEST_ASSERT_EQUAL_INT(100, demo_audio_tone_core_volume_get(&state));

    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_set(&state, 30));
    TEST_ASSERT_EQUAL_INT(30, demo_audio_tone_core_volume_get(&state));
    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_set(&state, 55));
    TEST_ASSERT_EQUAL_INT(55, demo_audio_tone_core_volume_get(&state));
    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_set(&state, 0));
    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_get(&state));
}

static void test_volume_null_state_rejected(void)
{
    /* Defensive NULL protection in the core seam: a rejected set must not
     * touch any state and a get on a missing state reports -1. Production
     * always passes a non-NULL state; this locks the guard path (the tone
     * README already documents it, the previous test file had no case). */
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(NULL, 50));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_get(NULL));
}

static void test_volume_int_extremes_rejected(void)
{
    demo_audio_tone_core_volume_t state = { 100 };

    /* int extremes must be rejected by the range check, not wrap around. */
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, INT_MIN));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, INT_MAX));

    /* Rejected extremes leave the previous value untouched. */
    TEST_ASSERT_EQUAL_INT(100, demo_audio_tone_core_volume_get(&state));
}

static void test_volume_full_range_sweep(void)
{
    demo_audio_tone_core_volume_t state = { 100 };
    int v;

    /* Every value of the advertised 0..100 range is accepted and read back
     * unchanged; the values just past the upper bound are rejected. */
    for (v = 0; v <= DEMO_AUDIO_TONE_USER_VOLUME_MAX; v++) {
        TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_set(&state, v));
        TEST_ASSERT_EQUAL_INT(v, demo_audio_tone_core_volume_get(&state));
    }
    for (v = DEMO_AUDIO_TONE_USER_VOLUME_MAX + 1;
         v <= DEMO_AUDIO_TONE_USER_VOLUME_MAX + 5; v++) {
        TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, v));
    }
    TEST_ASSERT_EQUAL_INT(DEMO_AUDIO_TONE_USER_VOLUME_MAX,
                          demo_audio_tone_core_volume_get(&state));
}

static void test_volume_rejected_set_preserves_previous(void)
{
    demo_audio_tone_core_volume_t state = { 100 };

    TEST_ASSERT_EQUAL_INT(0, demo_audio_tone_core_volume_set(&state, 42));
    /* A batch of rejected sets (negative, over-range, extreme) must not
     * disturb the accepted value. */
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, -1));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, 101));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, 1000));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, INT_MIN));
    TEST_ASSERT_EQUAL_INT(-1, demo_audio_tone_core_volume_set(&state, INT_MAX));
    TEST_ASSERT_EQUAL_INT(42, demo_audio_tone_core_volume_get(&state));
}

static void test_volume_max_constant_contract(void)
{
    demo_audio_tone_core_volume_t state = { 0 };

    /* The core constant is the single source of truth for the range the AT
     * handler advertises as "+TONEVOL: (0-100)" (closed-loop doc 6.3); the
     * L0 case l0_atcmd_range_bound_matches_core cross-checks the literal. */
    TEST_ASSERT_EQUAL_INT(100, DEMO_AUDIO_TONE_USER_VOLUME_MAX);
    TEST_ASSERT_EQUAL_INT(0,
        demo_audio_tone_core_volume_set(&state, DEMO_AUDIO_TONE_USER_VOLUME_MAX));
    TEST_ASSERT_EQUAL_INT(DEMO_AUDIO_TONE_USER_VOLUME_MAX,
                          demo_audio_tone_core_volume_get(&state));
    TEST_ASSERT_EQUAL_INT(-1,
        demo_audio_tone_core_volume_set(&state, DEMO_AUDIO_TONE_USER_VOLUME_MAX + 1));
}

static void test_volume_default_contract(void)
{
    demo_audio_tone_core_volume_t state = { DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT };

    /* Boot default: the tone must be quiet by default, so the default sits
     * inside the range but strictly below the maximum. Measured on the
     * module 2026-10-21 (volume=50 sw ret=0 codec ret=0), and asserted by
     * the L3 hil_tonevol_matrix step "read default volume". */
    TEST_ASSERT_EQUAL_INT(50, DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT);
    TEST_ASSERT_TRUE(DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT >= 0);
    TEST_ASSERT_TRUE(DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT <= DEMO_AUDIO_TONE_USER_VOLUME_MAX);
    TEST_ASSERT_EQUAL_INT(DEMO_AUDIO_TONE_USER_VOLUME_DEFAULT,
                          demo_audio_tone_core_volume_get(&state));
}

int main(int argc, char **argv)
{
    (void)UnityParseOptions(argc, argv);
    UNITY_BEGIN();
    RUN_TEST(test_volume_boundaries_and_set_get_roundtrip);
    RUN_TEST(test_volume_out_of_range_and_updates);
    RUN_TEST(test_volume_null_state_rejected);
    RUN_TEST(test_volume_int_extremes_rejected);
    RUN_TEST(test_volume_full_range_sweep);
    RUN_TEST(test_volume_rejected_set_preserves_previous);
    RUN_TEST(test_volume_max_constant_contract);
    RUN_TEST(test_volume_default_contract);
    return UNITY_END();
}
