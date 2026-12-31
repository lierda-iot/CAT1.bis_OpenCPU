/**
 * @file test_record_card_core.c
 * @brief Host tests for the pure record-card state machine and file helpers.
 */
#include <stdint.h>
#include <string.h>

#include "unity.h"

#include "record_card_core.h"
#include "record_card_ui_model.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void test_initial_state_is_init_and_empty(void)
{
    record_card_core_t core;

    memset(&core, 0xAA, sizeof(core));
    record_card_core_init(&core);
    TEST_ASSERT_EQUAL_INT(RC_STATE_INIT, core.state);
    TEST_ASSERT_FALSE(core.has_data);
    TEST_ASSERT_EQUAL_UINT32(0u, core.fail_code);
}

static void test_init_success_and_failure(void)
{
    record_card_core_t core;

    record_card_core_init(&core);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_INIT_OK));
    TEST_ASSERT_EQUAL_INT(RC_STATE_IDLE, core.state);

    record_card_core_init(&core);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_INIT_FAIL));
    TEST_ASSERT_EQUAL_INT(RC_STATE_ERROR, core.state);
    TEST_ASSERT_FALSE(record_card_core_apply(&core, RC_EV_START));
    TEST_ASSERT_EQUAL_INT(RC_STATE_ERROR, core.state);
}

static void test_record_then_auto_play_cycle(void)
{
    record_card_core_t core;

    record_card_core_init(&core);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_INIT_OK));
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_START));
    TEST_ASSERT_EQUAL_INT(RC_STATE_RECORDING, core.state);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_STOP));
    TEST_ASSERT_EQUAL_INT(RC_STATE_FINALIZING, core.state);
    core.has_data = true;
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_RECORD_DONE));
    TEST_ASSERT_EQUAL_INT(RC_STATE_PLAYING, core.state);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_PLAY_DONE));
    TEST_ASSERT_EQUAL_INT(RC_STATE_IDLE, core.state);
    TEST_ASSERT_TRUE(core.has_data);
}

static void test_empty_finalize_returns_to_idle(void)
{
    record_card_core_t core;

    record_card_core_init(&core);
    (void)record_card_core_apply(&core, RC_EV_INIT_OK);
    (void)record_card_core_apply(&core, RC_EV_START);
    (void)record_card_core_apply(&core, RC_EV_STOP);
    core.has_data = false;
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_RECORD_DONE));
    TEST_ASSERT_EQUAL_INT(RC_STATE_IDLE, core.state);
}

static void test_replay_requires_data(void)
{
    record_card_core_t core;

    record_card_core_init(&core);
    (void)record_card_core_apply(&core, RC_EV_INIT_OK);
    TEST_ASSERT_FALSE(record_card_core_apply(&core, RC_EV_REPLAY));
    TEST_ASSERT_EQUAL_INT(RC_STATE_IDLE, core.state);

    core.has_data = true;
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_REPLAY));
    TEST_ASSERT_EQUAL_INT(RC_STATE_PLAYING, core.state);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_STOP));
    TEST_ASSERT_EQUAL_INT(RC_STATE_IDLE, core.state);
}

static void test_delete_clears_data_and_busy_events_are_ignored(void)
{
    record_card_core_t core;

    record_card_core_init(&core);
    (void)record_card_core_apply(&core, RC_EV_INIT_OK);
    core.has_data = true;
    TEST_ASSERT_FALSE(record_card_core_apply(&core, RC_EV_DELETE));
    TEST_ASSERT_FALSE(core.has_data);
    TEST_ASSERT_FALSE(record_card_core_apply(&core, RC_EV_REPLAY));

    (void)record_card_core_apply(&core, RC_EV_START);
    TEST_ASSERT_FALSE(record_card_core_apply(&core, RC_EV_START));
    TEST_ASSERT_EQUAL_INT(RC_STATE_RECORDING, core.state);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_FAIL));
    TEST_ASSERT_EQUAL_INT(RC_STATE_ERROR, core.state);
    TEST_ASSERT_TRUE(record_card_core_apply(&core, RC_EV_RESET));
    TEST_ASSERT_EQUAL_INT(RC_STATE_IDLE, core.state);
}

static void test_pcm_target_bytes_clamps(void)
{
    TEST_ASSERT_EQUAL_UINT32(32000u, record_card_pcm_target_bytes(0u));
    TEST_ASSERT_EQUAL_UINT32(32000u, record_card_pcm_target_bytes(1u));
    TEST_ASSERT_EQUAL_UINT32(160000u, record_card_pcm_target_bytes(5u));
    TEST_ASSERT_EQUAL_UINT32(320000u, record_card_pcm_target_bytes(10u));
    TEST_ASSERT_EQUAL_UINT32(320000u, record_card_pcm_target_bytes(99u));
}

static void test_opus_free_space_seconds(void)
{
    TEST_ASSERT_EQUAL_UINT32(0u, record_card_opus_seconds_from_free(-1, 1024u, 300u));
    TEST_ASSERT_EQUAL_UINT32(0u, record_card_opus_seconds_from_free(1024, 1024u, 300u));
    TEST_ASSERT_EQUAL_UINT32(1u, record_card_opus_seconds_from_free(1024 + 2100, 1024u, 300u));
    TEST_ASSERT_EQUAL_UINT32(300u, record_card_opus_seconds_from_free(
        1024 + (int32_t)(2100u * 300u), 1024u, 300u));
    TEST_ASSERT_EQUAL_UINT32(300u, record_card_opus_seconds_from_free(
        1024 + (int32_t)(2100u * 900u), 1024u, 900u));
    TEST_ASSERT_EQUAL_UINT32(120u, record_card_opus_seconds_from_free(
        1024 + (int32_t)(2100u * 600u), 1024u, 120u));
}

static void test_format_ms_boundaries(void)
{
    char buf[8];

    record_card_format_ms(buf, sizeof(buf), 0u);
    TEST_ASSERT_EQUAL_STRING("00:00", buf);
    record_card_format_ms(buf, sizeof(buf), 999u);
    TEST_ASSERT_EQUAL_STRING("00:00", buf);
    record_card_format_ms(buf, sizeof(buf), 1000u);
    TEST_ASSERT_EQUAL_STRING("00:01", buf);
    record_card_format_ms(buf, sizeof(buf), 61000u);
    TEST_ASSERT_EQUAL_STRING("01:01", buf);
    record_card_format_ms(buf, sizeof(buf), 300000u);
    TEST_ASSERT_EQUAL_STRING("05:00", buf);
    record_card_format_ms(buf, sizeof(buf), 600000u);
    TEST_ASSERT_EQUAL_STRING("10:00", buf);
    record_card_format_ms(buf, 1u, 12345u);
    TEST_ASSERT_EQUAL_CHAR('\0', buf[0]);
    record_card_format_ms(NULL, 4u, 12345u);
}

static void test_playback_elapsed_clamps(void)
{
    TEST_ASSERT_EQUAL_UINT32(0u,
        record_card_clamp_elapsed_ms(1000u, 1500u, 0u));
    TEST_ASSERT_EQUAL_UINT32(500u,
        record_card_clamp_elapsed_ms(1000u, 1500u, 5000u));
    TEST_ASSERT_EQUAL_UINT32(5000u,
        record_card_clamp_elapsed_ms(1000u, 9000u, 5000u));
    TEST_ASSERT_EQUAL_UINT32(512u,
        record_card_clamp_elapsed_ms(0xFFFFFF00u, 0x00000100u, 1000u));
    TEST_ASSERT_EQUAL_UINT32(400u,
        record_card_clamp_elapsed_ms(0xFFFFFF00u, 0x00000100u, 400u));
}

static void test_header_roundtrip_and_rejects_corruption(void)
{
    uint8_t bytes[RC_FILE_HEADER_BYTES];
    record_card_file_header_t header;
    record_card_file_header_t decoded;

    memset(&header, 0, sizeof(header));
    header.version = RC_FILE_VERSION;
    header.codec = RC_FILE_CODEC_OPUS;
    header.frame_ms = RC_OPUS_FRAME_MS;
    header.sample_rate = RC_SAMPLE_RATE_HZ;
    header.channels = RC_CHANNELS;
    header.bitrate = 16000u;
    header.max_seconds = 300u;
    record_card_header_encode(bytes, &header);
    TEST_ASSERT_TRUE(record_card_header_decode(bytes, &decoded));
    TEST_ASSERT_EQUAL_UINT8(header.version, decoded.version);
    TEST_ASSERT_EQUAL_UINT8(header.codec, decoded.codec);
    TEST_ASSERT_EQUAL_UINT16(header.frame_ms, decoded.frame_ms);
    TEST_ASSERT_EQUAL_UINT32(header.sample_rate, decoded.sample_rate);
    TEST_ASSERT_EQUAL_UINT8(header.channels, decoded.channels);
    TEST_ASSERT_EQUAL_UINT16(header.bitrate, decoded.bitrate);
    TEST_ASSERT_EQUAL_UINT16(header.max_seconds, decoded.max_seconds);

    bytes[0] ^= 0x01u;
    TEST_ASSERT_FALSE(record_card_header_decode(bytes, &decoded));
    record_card_header_encode(bytes, &header);
    bytes[5] = 2u;
    TEST_ASSERT_FALSE(record_card_header_decode(bytes, &decoded));
    record_card_header_encode(bytes, &header);
    bytes[12] = 2u;
    TEST_ASSERT_FALSE(record_card_header_decode(bytes, &decoded));
    record_card_header_encode(bytes, &header);
    bytes[16] = 0u;
    bytes[17] = 0u;
    TEST_ASSERT_FALSE(record_card_header_decode(bytes, &decoded));
}

static void test_footer_roundtrip_and_rejects_corruption(void)
{
    uint8_t bytes[RC_FILE_FOOTER_BYTES];
    record_card_file_footer_t footer;
    record_card_file_footer_t decoded;

    memset(&footer, 0, sizeof(footer));
    footer.frames = 123u;
    footer.samples = 123u * RC_OPUS_FRAME_SAMPLES;
    footer.end_reason = RC_END_USER;
    footer.crc32 = 0x12345678u;
    record_card_footer_encode(bytes, &footer);
    TEST_ASSERT_TRUE(record_card_footer_decode(bytes, &decoded));
    TEST_ASSERT_EQUAL_UINT32(footer.frames, decoded.frames);
    TEST_ASSERT_EQUAL_UINT32(footer.samples, decoded.samples);
    TEST_ASSERT_EQUAL_UINT8(footer.end_reason, decoded.end_reason);
    TEST_ASSERT_EQUAL_UINT32(footer.crc32, decoded.crc32);

    bytes[0] ^= 0x01u;
    TEST_ASSERT_FALSE(record_card_footer_decode(bytes, &decoded));
    record_card_footer_encode(bytes, &footer);
    bytes[8] ^= 0x01u;
    TEST_ASSERT_FALSE(record_card_footer_decode(bytes, &decoded));
    record_card_footer_encode(bytes, &footer);
    bytes[12] = 9u;
    TEST_ASSERT_FALSE(record_card_footer_decode(bytes, &decoded));
}

static void test_crc32_matches_standard_vector(void)
{
    static const uint8_t data[] = { '1', '2', '3', '4', '5', '6', '7', '8', '9' };
    uint32_t crc;

    crc = record_card_crc32_begin();
    crc = record_card_crc32_update(crc, data, 4u);
    crc = record_card_crc32_update(crc, data + 4u, sizeof(data) - 4u);
    crc = record_card_crc32_end(crc);
    TEST_ASSERT_EQUAL_HEX32(0xCBF43926u, crc);
}

static void test_null_safety(void)
{
    uint8_t bytes[RC_FILE_HEADER_BYTES];
    record_card_file_header_t header;

    record_card_core_init(NULL);
    TEST_ASSERT_FALSE(record_card_core_apply(NULL, RC_EV_INIT_OK));
    record_card_header_encode(NULL, &header);
    record_card_header_encode(bytes, NULL);
    TEST_ASSERT_FALSE(record_card_header_decode(NULL, &header));
    TEST_ASSERT_FALSE(record_card_header_decode(bytes, NULL));
    record_card_footer_encode(NULL, NULL);
}

static void test_ui_view_maps_states(void)
{
    record_card_status_t status;
    record_card_ui_view_t view;

    memset(&status, 0, sizeof(status));
    status.state = RC_STATE_IDLE;
    status.opus = true;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_STRING("Empty", view.status_text);
    TEST_ASSERT_EQUAL_STRING("Tap to record", view.hint_text);
    TEST_ASSERT_EQUAL_STRING("Record", view.main_text);
    TEST_ASSERT_EQUAL_UINT16(0u, view.ring_permille);
    TEST_ASSERT_EQUAL_UINT8(0u, view.meter_visible);
    TEST_ASSERT_EQUAL_UINT8(0u, view.meter_lit);
    TEST_ASSERT_EQUAL_UINT8(1u, view.main_enabled);
    TEST_ASSERT_EQUAL_UINT8(0u, view.show_secondary);
    TEST_ASSERT_EQUAL_INT(RC_UI_TONE_NORMAL, view.main_tone);
    TEST_ASSERT_EQUAL_INT(RC_UI_GLYPH_DOT, view.main_glyph);

    status.has_data = true;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_STRING("Ready", view.status_text);
    TEST_ASSERT_EQUAL_STRING("Play last or record", view.hint_text);
    TEST_ASSERT_EQUAL_UINT8(1u, view.show_secondary);

    status.state = RC_STATE_RECORDING;
    status.elapsed_ms = 60000u;
    status.max_ms = 300000u;
    status.level = 57u;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_STRING("Recording", view.status_text);
    TEST_ASSERT_EQUAL_STRING("Tap stop to save", view.hint_text);
    TEST_ASSERT_EQUAL_STRING("Stop", view.main_text);
    TEST_ASSERT_EQUAL_UINT16(200u, view.ring_permille);
    TEST_ASSERT_EQUAL_UINT8(1u, view.meter_visible);
    TEST_ASSERT_EQUAL_UINT8(6u, view.meter_lit);
    TEST_ASSERT_EQUAL_INT(RC_UI_TONE_ALERT, view.main_tone);
    TEST_ASSERT_EQUAL_INT(RC_UI_TONE_ACCENT, view.state_tone);
    TEST_ASSERT_EQUAL_INT(RC_UI_TONE_ACCENT, view.ring_tone);
    TEST_ASSERT_EQUAL_INT(RC_UI_GLYPH_SQUARE, view.main_glyph);
    TEST_ASSERT_EQUAL_UINT8(0u, view.show_secondary);
    status.level = 100u;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_UINT16(200u, view.ring_permille);
    TEST_ASSERT_EQUAL_UINT8(10u, view.meter_lit);

    status.state = RC_STATE_PLAYING;
    status.elapsed_ms = 2500u;
    status.total_ms = 5000u;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_UINT16(500u, view.ring_permille);
    TEST_ASSERT_EQUAL_STRING("Tap stop to end", view.hint_text);
    TEST_ASSERT_EQUAL_UINT8(0u, view.meter_visible);
    TEST_ASSERT_EQUAL_INT(RC_UI_TONE_ALT, view.ring_tone);
    TEST_ASSERT_EQUAL_INT(RC_UI_GLYPH_SQUARE, view.main_glyph);

    status.state = RC_STATE_FINALIZING;
    status.elapsed_ms = 120000u;
    status.max_ms = 300000u;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_STRING("Saving", view.status_text);
    TEST_ASSERT_EQUAL_STRING("Saving to card", view.hint_text);
    TEST_ASSERT_EQUAL_STRING("Saving", view.main_text);
    TEST_ASSERT_EQUAL_UINT16(400u, view.ring_permille);
    TEST_ASSERT_EQUAL_UINT8(0u, view.main_enabled);
    TEST_ASSERT_EQUAL_INT(RC_UI_GLYPH_NONE, view.main_glyph);

    status.state = RC_STATE_INIT;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_STRING("Preparing", view.status_text);
    TEST_ASSERT_EQUAL_STRING("Starting audio", view.hint_text);
    TEST_ASSERT_EQUAL_STRING("Wait", view.main_text);
    TEST_ASSERT_EQUAL_UINT8(0u, view.main_enabled);
    TEST_ASSERT_EQUAL_UINT16(0u, view.ring_permille);
    TEST_ASSERT_EQUAL_INT(RC_UI_GLYPH_NONE, view.main_glyph);

    status.state = RC_STATE_ERROR;
    status.last_error = RC_ERR_SPACE;
    record_card_ui_view_from_status(&status, &view);
    TEST_ASSERT_EQUAL_STRING("Error", view.status_text);
    TEST_ASSERT_EQUAL_STRING("Low storage", view.hint_text);
    TEST_ASSERT_EQUAL_STRING("Retry", view.main_text);
    TEST_ASSERT_EQUAL_INT(RC_UI_TONE_ALERT, view.state_tone);
    TEST_ASSERT_EQUAL_INT(RC_UI_TONE_ALERT, view.ring_tone);

    TEST_ASSERT_EQUAL_STRING("Mic busy",
                             record_card_ui_error_text(RC_ERR_AUDIO_BUSY));
    TEST_ASSERT_EQUAL_STRING("Checksum failed",
                             record_card_ui_error_text(RC_ERR_CRC));
}

static void test_delete_guard_two_step_and_timeout(void)
{
    record_card_ui_delete_guard_t guard;

    record_card_ui_delete_guard_reset(&guard);
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_active(&guard, 1000u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_click(&guard, 1000u));
    TEST_ASSERT_TRUE(record_card_ui_delete_guard_active(&guard, 1001u));
    TEST_ASSERT_TRUE(record_card_ui_delete_guard_click(&guard, 1002u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_active(&guard, 1003u));

    TEST_ASSERT_FALSE(record_card_ui_delete_guard_click(&guard, 3000u));
    TEST_ASSERT_TRUE(record_card_ui_delete_guard_cancel(&guard, 3001u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_cancel(&guard, 3002u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_active(&guard, 3003u));

    TEST_ASSERT_FALSE(record_card_ui_delete_guard_click(&guard, 4000u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_sync(&guard, 4001u, false));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_active(&guard, 4002u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_click(&guard, 5000u));
    TEST_ASSERT_TRUE(record_card_ui_delete_guard_sync(&guard, 5001u, true));

    record_card_ui_delete_guard_reset(&guard);
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_click(&guard, 2000u));
    TEST_ASSERT_TRUE(record_card_ui_delete_guard_active(
        &guard, 2000u + RC_UI_DELETE_WINDOW_MS - 1u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_active(
        &guard, 2000u + RC_UI_DELETE_WINDOW_MS));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_click(
        &guard, 2000u + RC_UI_DELETE_WINDOW_MS + 1u));
    TEST_ASSERT_TRUE(record_card_ui_delete_guard_active(
        &guard, 2000u + RC_UI_DELETE_WINDOW_MS + 2u));

    record_card_ui_delete_guard_reset(&guard);
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_active(&guard, 1000u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_click(NULL, 1000u));
    record_card_ui_delete_guard_reset(NULL);
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_active(NULL, 1000u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_cancel(NULL, 1000u));
    TEST_ASSERT_FALSE(record_card_ui_delete_guard_sync(NULL, 1000u, true));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_initial_state_is_init_and_empty);
    RUN_TEST(test_init_success_and_failure);
    RUN_TEST(test_record_then_auto_play_cycle);
    RUN_TEST(test_empty_finalize_returns_to_idle);
    RUN_TEST(test_replay_requires_data);
    RUN_TEST(test_delete_clears_data_and_busy_events_are_ignored);
    RUN_TEST(test_pcm_target_bytes_clamps);
    RUN_TEST(test_opus_free_space_seconds);
    RUN_TEST(test_format_ms_boundaries);
    RUN_TEST(test_playback_elapsed_clamps);
    RUN_TEST(test_header_roundtrip_and_rejects_corruption);
    RUN_TEST(test_footer_roundtrip_and_rejects_corruption);
    RUN_TEST(test_crc32_matches_standard_vector);
    RUN_TEST(test_null_safety);
    RUN_TEST(test_ui_view_maps_states);
    RUN_TEST(test_delete_guard_two_step_and_timeout);
    return UNITY_END();
}
