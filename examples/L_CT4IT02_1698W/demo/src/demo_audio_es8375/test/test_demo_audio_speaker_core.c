#include <limits.h>

#include "unity.h"
#include "demo_audio_speaker_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_speaker_pcm_contract_constants(void)
{
    TEST_ASSERT_EQUAL_UINT32(44100u, DEMO_AUDIO_SPEAKER_SOURCE_RATE_HZ);
    TEST_ASSERT_EQUAL_UINT32(24u, DEMO_AUDIO_SPEAKER_SOURCE_BITS_PER_SAMPLE);
    TEST_ASSERT_EQUAL_UINT32(2u, DEMO_AUDIO_SPEAKER_SOURCE_CHANNELS);
    TEST_ASSERT_EQUAL_UINT32(1323000u, DEMO_AUDIO_SPEAKER_SOURCE_FRAMES);

    TEST_ASSERT_EQUAL_UINT32(16000u, DEMO_AUDIO_SPEAKER_SAMPLE_RATE_HZ);
    TEST_ASSERT_EQUAL_UINT32(16u, DEMO_AUDIO_SPEAKER_BITS_PER_SAMPLE);
    TEST_ASSERT_EQUAL_UINT32(1u, DEMO_AUDIO_SPEAKER_CHANNELS);
    TEST_ASSERT_EQUAL_UINT32(30000u, DEMO_AUDIO_SPEAKER_DURATION_MS);
    TEST_ASSERT_EQUAL_UINT32(480000u, DEMO_AUDIO_SPEAKER_FRAMES);
    TEST_ASSERT_EQUAL_UINT32(960000u, DEMO_AUDIO_SPEAKER_PCM_BYTES);

    TEST_ASSERT_EQUAL_UINT32(30000u,
        DEMO_AUDIO_SPEAKER_FRAMES * 1000u / DEMO_AUDIO_SPEAKER_SAMPLE_RATE_HZ);
    TEST_ASSERT_EQUAL_UINT32(DEMO_AUDIO_SPEAKER_PCM_BYTES,
        DEMO_AUDIO_SPEAKER_FRAMES * DEMO_AUDIO_SPEAKER_BYTES_PER_SAMPLE *
        DEMO_AUDIO_SPEAKER_CHANNELS);
}

static void test_speaker_source_has_exact_output_frame_count(void)
{
    TEST_ASSERT_EQUAL_UINT64(
        (unsigned long long)DEMO_AUDIO_SPEAKER_SOURCE_FRAMES *
            DEMO_AUDIO_SPEAKER_SAMPLE_RATE_HZ,
        (unsigned long long)DEMO_AUDIO_SPEAKER_FRAMES *
            DEMO_AUDIO_SPEAKER_SOURCE_RATE_HZ);
}

static void test_speaker_pcm_len_accepts_exact_size_only(void)
{
    TEST_ASSERT_TRUE(demo_audio_speaker_pcm_len_valid(
        (int)DEMO_AUDIO_SPEAKER_PCM_BYTES));
    TEST_ASSERT_FALSE(demo_audio_speaker_pcm_len_valid(0));
    TEST_ASSERT_FALSE(demo_audio_speaker_pcm_len_valid(-1));
    TEST_ASSERT_FALSE(demo_audio_speaker_pcm_len_valid(
        (int)DEMO_AUDIO_SPEAKER_PCM_BYTES - 2));
    TEST_ASSERT_FALSE(demo_audio_speaker_pcm_len_valid(
        (int)DEMO_AUDIO_SPEAKER_PCM_BYTES - 1));
    TEST_ASSERT_FALSE(demo_audio_speaker_pcm_len_valid(
        (int)DEMO_AUDIO_SPEAKER_PCM_BYTES + 1));
    TEST_ASSERT_FALSE(demo_audio_speaker_pcm_len_valid(INT_MAX));
    TEST_ASSERT_FALSE(demo_audio_speaker_pcm_len_valid(INT_MIN));
}

static void test_speaker_elapsed_ms_is_wrap_safe(void)
{
    TEST_ASSERT_EQUAL_UINT32(30000u,
        demo_audio_speaker_elapsed_ms(1000u, 31000u));
    TEST_ASSERT_EQUAL_UINT32(0u, demo_audio_speaker_elapsed_ms(7u, 7u));
    TEST_ASSERT_EQUAL_UINT32(1500u,
        demo_audio_speaker_elapsed_ms(UINT32_MAX - 999u, 500u));
}

int main(int argc, char **argv)
{
    (void)UnityParseOptions(argc, argv);
    UNITY_BEGIN();
    RUN_TEST(test_speaker_pcm_contract_constants);
    RUN_TEST(test_speaker_source_has_exact_output_frame_count);
    RUN_TEST(test_speaker_pcm_len_accepts_exact_size_only);
    RUN_TEST(test_speaker_elapsed_ms_is_wrap_safe);
    return UNITY_END();
}
