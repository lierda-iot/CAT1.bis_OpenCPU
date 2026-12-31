/*
 * test_pomodoro_core.c - host tests for the Pomodoro state machine.
 *
 * Every case here stands for a bug that is expensive to find on the glass: a
 * phase that runs long because the deadline was counted down instead of stored,
 * a fourth pomodoro that earns the wrong break, a swipe that silently throws
 * away a running interval, a record whose CRC accepts a torn write.
 *
 * The clock is always a parameter, so no case sleeps and every boundary is
 * reproducible.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 2.0
 */
#include <stdint.h>
#include <string.h>

#include "unity.h"

#include "pomodoro_core.h"
#include "pomodoro_ui_model.h"

#define TEST_MIN_MS    (60000u)
#define TEST_FOCUS_MS  (25u * TEST_MIN_MS)

void setUp(void)
{
}

void tearDown(void)
{
}

/* A config with short phases, so a full cycle is a handful of milliseconds of
 * arithmetic rather than four real pomodoros. */
static void test_config_short(pomodoro_config_t *config)
{
    config->focus_min = 1u;
    config->short_break_min = 1u;
    config->long_break_min = 1u;
    config->cycles = 4u;
    config->brightness = POMODORO_BRIGHTNESS_DEFAULT;
}

/* Advance the clock past the current phase and settle it. The caller starts
 * the phase itself, because "did this transition need a start" is exactly what
 * several cases are about. */
static bool test_settle(pomodoro_state_t *state, uint32_t *now_ms)
{
    *now_ms += state->total_ms;
    return pomodoro_poll(state, *now_ms);
}

/* Independent CRC-16/CCITT-FALSE, used to craft records the core must reject or
 * repair. Keeping it here means the record format is checked against a second
 * implementation rather than against itself. */
static uint16_t test_crc16(const uint8_t *buf, unsigned int len)
{
    uint16_t crc = 0xFFFFu;
    unsigned int i;
    unsigned int bit;

    for (i = 0; i < len; i++) {
        crc = (uint16_t)(crc ^ (uint16_t)((uint16_t)buf[i] << 8));
        for (bit = 0u; bit < 8u; bit++) {
            if ((crc & 0x8000u) != 0u) {
                crc = (uint16_t)((uint16_t)(crc << 1) ^ 0x1021u);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

static void test_reseal(uint8_t *buf)
{
    uint16_t crc = test_crc16(buf, POMODORO_RECORD_BYTES - 2u);

    buf[14] = (uint8_t)(crc & 0xFFu);
    buf[15] = (uint8_t)((crc >> 8) & 0xFFu);
}

void test_init_defaults_are_focus_25(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);

    TEST_ASSERT_EQUAL_UINT(25u, state.config.focus_min);
    TEST_ASSERT_EQUAL_UINT(5u, state.config.short_break_min);
    TEST_ASSERT_EQUAL_UINT(15u, state.config.long_break_min);
    TEST_ASSERT_EQUAL_UINT(4u, state.config.cycles);
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
    TEST_ASSERT_EQUAL_INT(POMODORO_READY, state.run);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS, state.total_ms);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS, state.remain_ms);
    TEST_ASSERT_EQUAL_UINT32(0u, state.deadline_ms);
    TEST_ASSERT_EQUAL_UINT32(0u, state.completed);
}

void test_invalid_config_fields_fall_back_independently(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    /* One bad field must not poison the other three: a zero focus with a sane
     * break is a typo, not a request to zero everything. */
    config.focus_min = 0u;
    config.short_break_min = 7u;
    config.long_break_min = 100u;
    config.cycles = 0u;
    config.brightness = 0u;
    pomodoro_init_with_config(&state, &config);

    TEST_ASSERT_EQUAL_UINT(25u, state.config.focus_min);
    TEST_ASSERT_EQUAL_UINT(7u, state.config.short_break_min);
    TEST_ASSERT_EQUAL_UINT(15u, state.config.long_break_min);
    TEST_ASSERT_EQUAL_UINT(4u, state.config.cycles);
    TEST_ASSERT_EQUAL_UINT(POMODORO_BRIGHTNESS_DEFAULT,
                           state.config.brightness);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS, state.total_ms);
}

void test_start_sets_deadline_and_keeps_full_minute(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);
    TEST_ASSERT_TRUE(pomodoro_start(&state, 1000u));

    TEST_ASSERT_EQUAL_INT(POMODORO_RUNNING, state.run);
    TEST_ASSERT_EQUAL_UINT32(1000u + TEST_FOCUS_MS, state.deadline_ms);
    /* Rounding down would show 24:59 in the first millisecond after start. */
    TEST_ASSERT_EQUAL_UINT(1500u, pomodoro_remaining_sec(&state, 1000u));
    TEST_ASSERT_EQUAL_UINT(1500u, pomodoro_remaining_sec(&state, 1999u));
    TEST_ASSERT_EQUAL_UINT(1499u, pomodoro_remaining_sec(&state, 2000u));
    /* Starting twice is a no-op, not a second interval. */
    TEST_ASSERT_FALSE(pomodoro_start(&state, 9000u));
    TEST_ASSERT_EQUAL_UINT32(1000u + TEST_FOCUS_MS, state.deadline_ms);
}

void test_pause_snapshots_and_ignores_late_poll(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);
    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));
    TEST_ASSERT_TRUE(pomodoro_pause(&state, 5000u));

    TEST_ASSERT_EQUAL_INT(POMODORO_PAUSED, state.run);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS - 5000u, state.remain_ms);
    /* No amount of wall clock moves a paused phase: the snapshot is not
     * derived from `now`. */
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS - 5000u,
                             pomodoro_remaining_ms(&state, 99999999u));
    TEST_ASSERT_FALSE(pomodoro_poll(&state, 99999999u));
    TEST_ASSERT_EQUAL_INT(POMODORO_PAUSED, state.run);
}

void test_toggle_starts_pauses_and_resumes(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);

    TEST_ASSERT_TRUE(pomodoro_toggle(&state, 0u));
    TEST_ASSERT_EQUAL_INT(POMODORO_RUNNING, state.run);
    TEST_ASSERT_TRUE(pomodoro_toggle(&state, 10000u));
    TEST_ASSERT_EQUAL_INT(POMODORO_PAUSED, state.run);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS - 10000u, state.remain_ms);

    TEST_ASSERT_TRUE(pomodoro_toggle(&state, 20000u));
    TEST_ASSERT_EQUAL_INT(POMODORO_RUNNING, state.run);
    /* Resuming re-arms the deadline from the snapshot, so the paused gap is not
     * charged to the phase. */
    TEST_ASSERT_EQUAL_UINT32(20000u + TEST_FOCUS_MS - 10000u, state.deadline_ms);
}

void test_poll_finishes_exactly_once(void)
{
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    pomodoro_init(&state);
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));

    TEST_ASSERT_FALSE(pomodoro_poll(&state, TEST_FOCUS_MS - 1u));
    TEST_ASSERT_TRUE(pomodoro_poll(&state, TEST_FOCUS_MS));
    TEST_ASSERT_EQUAL_INT(POMODORO_FINISHED, state.run);
    TEST_ASSERT_EQUAL_UINT32(0u, state.remain_ms);
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);

    /* A caller that polls every 100 ms for the next minute must not record 600
     * sessions. */
    for (now_ms = TEST_FOCUS_MS; now_ms < TEST_FOCUS_MS + 60000u; now_ms += 100u) {
        TEST_ASSERT_FALSE(pomodoro_poll(&state, now_ms));
    }
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);
}

void test_poll_ignored_when_not_running(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);
    TEST_ASSERT_FALSE(pomodoro_poll(&state, 0u));
    TEST_ASSERT_EQUAL_INT(POMODORO_READY, state.run);

    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));
    TEST_ASSERT_TRUE(pomodoro_pause(&state, 0u));
    TEST_ASSERT_FALSE(pomodoro_poll(&state, 10u * TEST_FOCUS_MS));
    TEST_ASSERT_EQUAL_INT(POMODORO_PAUSED, state.run);
    TEST_ASSERT_EQUAL_UINT32(0u, state.completed);
}

void test_finished_waits_for_start(void)
{
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    pomodoro_init(&state);
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));

    /* The phase does not slide into the break on its own: FINISHED is a stable
     * state, and the phase on screen is still the one that ended. */
    TEST_ASSERT_EQUAL_INT(POMODORO_FINISHED, state.run);
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_remaining_sec(&state, now_ms));
    TEST_ASSERT_EQUAL_UINT(1000u, pomodoro_elapsed_permille(&state, now_ms));
}

void test_start_after_finish_installs_next_phase(void)
{
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    pomodoro_init(&state);
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));

    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK, state.phase);
    TEST_ASSERT_EQUAL_INT(POMODORO_RUNNING, state.run);
    TEST_ASSERT_EQUAL_UINT32(5u * TEST_MIN_MS, state.total_ms);
    TEST_ASSERT_EQUAL_UINT32(5u * TEST_MIN_MS, state.remain_ms);
}

void test_short_break_follows_first_focus(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK,
                          pomodoro_next_phase(&state));

    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK, state.phase);
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS,
                          pomodoro_next_phase(&state));
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);
}

void test_fourth_focus_earns_long_break(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;
    unsigned session;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    for (session = 1u; session <= 4u; session++) {
        /* Opening a focus: from READY at first, then from the finished break,
         * which is exactly how the page hands over. */
        TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
        TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
        TEST_ASSERT_TRUE(test_settle(&state, &now_ms));       /* focus done */
        TEST_ASSERT_EQUAL_UINT32(session, state.completed);
        if (session < 4u) {
            TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK,
                                  pomodoro_next_phase(&state));
        } else {
            TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK,
                                  pomodoro_next_phase(&state));
        }

        /* The break runs and ends; the next loop opens the focus after it. */
        TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
        TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    }

    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK, state.phase);
    TEST_ASSERT_EQUAL_INT(POMODORO_FINISHED, state.run);
    TEST_ASSERT_EQUAL_UINT32(4u, state.completed);
}

void test_long_break_returns_to_focus(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;
    unsigned session;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    for (session = 0u; session < 4u; session++) {
        TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
        TEST_ASSERT_TRUE(test_settle(&state, &now_ms));       /* focus done */
        TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms)); /* long break #4 */
        TEST_ASSERT_TRUE(test_settle(&state, &now_ms));        /* break done */
    }

    /* The start after the long break opens a fresh set. */
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
    TEST_ASSERT_EQUAL_INT(POMODORO_RUNNING, state.run);
    TEST_ASSERT_EQUAL_UINT32(4u, state.completed);
    /* The fifth pomodoro opens a new set, so the new set's dots are empty. */
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_set_progress(&state));
}

void test_select_wraps_both_directions(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);

    TEST_ASSERT_TRUE(pomodoro_select(&state, 1));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK, state.phase);
    TEST_ASSERT_EQUAL_UINT32(5u * TEST_MIN_MS, state.total_ms);
    TEST_ASSERT_EQUAL_INT(POMODORO_READY, state.run);

    TEST_ASSERT_TRUE(pomodoro_select(&state, 1));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK, state.phase);
    TEST_ASSERT_EQUAL_UINT32(15u * TEST_MIN_MS, state.total_ms);

    TEST_ASSERT_TRUE(pomodoro_select(&state, 1));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);

    TEST_ASSERT_TRUE(pomodoro_select(&state, -1));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK, state.phase);

    /* A zero direction is a caller bug, not "go forward". */
    TEST_ASSERT_FALSE(pomodoro_select(&state, 0));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK, state.phase);
}

void test_select_rejected_while_running_or_paused(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);
    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));
    TEST_ASSERT_FALSE(pomodoro_select(&state, 1));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);

    TEST_ASSERT_TRUE(pomodoro_pause(&state, 1000u));
    TEST_ASSERT_FALSE(pomodoro_select(&state, -1));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS - 1000u, state.remain_ms);
}

void test_select_keeps_completed_count(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);

    /* Looking at another phase is not a reason to lose the session count. */
    TEST_ASSERT_TRUE(pomodoro_select(&state, -1));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK, state.phase);
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);
    TEST_ASSERT_EQUAL_UINT32(1u * TEST_MIN_MS, state.remain_ms);
    TEST_ASSERT_EQUAL_INT(POMODORO_READY, state.run);
}

void test_reset_keeps_completed_count(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));   /* short break */
    TEST_ASSERT_TRUE(pomodoro_pause(&state, now_ms + 10u));

    pomodoro_reset(&state);
    TEST_ASSERT_EQUAL_INT(POMODORO_READY, state.run);
    TEST_ASSERT_EQUAL_UINT32(state.total_ms, state.remain_ms);
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);
}

void test_skipped_focus_earns_no_credit(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    /* Skipping every focus must never earn the long break: otherwise four
     * swipes would manufacture a 15-minute rest. */
    TEST_ASSERT_TRUE(pomodoro_select(&state, 1));        /* short break */
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_UINT32(0u, state.completed);

    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));    /* focus */
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK,
                          pomodoro_next_phase(&state));
}

void test_late_poll_records_one_session(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    /* Ten phases late in one shot: the deadline was fixed at start, so this is
     * one completion, not ten. */
    TEST_ASSERT_TRUE(pomodoro_poll(&state, now_ms + (10u * TEST_MIN_MS)));
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);
    TEST_ASSERT_EQUAL_INT(POMODORO_FINISHED, state.run);
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
}

void test_deadline_survives_tick_rollover(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    const uint32_t before_wrap = 0xFFFFF000u;
    uint32_t deadline;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    TEST_ASSERT_TRUE(pomodoro_start(&state, before_wrap));
    deadline = state.deadline_ms;
    TEST_ASSERT_TRUE(deadline < before_wrap);      /* the tick really wrapped */

    TEST_ASSERT_EQUAL_UINT32(60000u,
                             pomodoro_remaining_ms(&state, before_wrap));
    TEST_ASSERT_EQUAL_UINT32(51808u,
                             pomodoro_remaining_ms(&state, 0x00001000u));
    TEST_ASSERT_FALSE(pomodoro_poll(&state, 0x00001000u));
    TEST_ASSERT_TRUE(pomodoro_poll(&state, deadline));
    TEST_ASSERT_EQUAL_UINT32(1u, state.completed);
}

void test_remaining_seconds_round_up(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    TEST_ASSERT_EQUAL_UINT(60u, pomodoro_remaining_sec(&state, 0u));
    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));
    TEST_ASSERT_EQUAL_UINT(60u, pomodoro_remaining_sec(&state, 1u));
    TEST_ASSERT_EQUAL_UINT(60u, pomodoro_remaining_sec(&state, 999u));
    TEST_ASSERT_EQUAL_UINT(59u, pomodoro_remaining_sec(&state, 1000u));
    TEST_ASSERT_EQUAL_UINT(1u, pomodoro_remaining_sec(&state, 59999u));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_remaining_sec(&state, 60000u));
    /* Beyond the deadline the answer stays 0 rather than wrapping to 49 days. */
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_remaining_sec(&state, 90000u));
}

void test_elapsed_permille_endpoints(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_elapsed_permille(&state, 0u));
    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_elapsed_permille(&state, 0u));
    TEST_ASSERT_EQUAL_UINT(500u, pomodoro_elapsed_permille(&state, 30000u));
    TEST_ASSERT_EQUAL_UINT(1000u,
                           pomodoro_elapsed_permille(&state, 60000u));
}

void test_phase_total_ms_follows_config(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    config.focus_min = 30u;
    config.short_break_min = 10u;
    config.long_break_min = 20u;
    config.cycles = 3u;
    config.brightness = POMODORO_BRIGHTNESS_DEFAULT;
    pomodoro_init_with_config(&state, &config);

    TEST_ASSERT_EQUAL_UINT32(30u * TEST_MIN_MS, state.total_ms);
    TEST_ASSERT_EQUAL_UINT32(10u * TEST_MIN_MS,
                             pomodoro_phase_total_ms(
                                 &state, POMODORO_PHASE_SHORT_BREAK));
    TEST_ASSERT_EQUAL_UINT32(20u * TEST_MIN_MS,
                             pomodoro_phase_total_ms(
                                 &state, POMODORO_PHASE_LONG_BREAK));
}

void test_next_phase_preview_does_not_mutate(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    pomodoro_state_t before;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    before = state;
    (void)pomodoro_next_phase(&state);
    TEST_ASSERT_EQUAL_MEMORY(&before, &state, sizeof(state));
}

void test_format_mmss_boundaries(void)
{
    char buf[POMODORO_MMSS_BUF];

    TEST_ASSERT_EQUAL_UINT(5u, pomodoro_format_mmss(buf, sizeof(buf), 0u));
    TEST_ASSERT_EQUAL_STRING("00:00", buf);

    TEST_ASSERT_EQUAL_UINT(5u, pomodoro_format_mmss(buf, sizeof(buf), 65u));
    TEST_ASSERT_EQUAL_STRING("01:05", buf);

    TEST_ASSERT_EQUAL_UINT(5u, pomodoro_format_mmss(buf, sizeof(buf), 3599u));
    TEST_ASSERT_EQUAL_STRING("59:59", buf);

    TEST_ASSERT_EQUAL_UINT(5u, pomodoro_format_mmss(buf, sizeof(buf), 5999u));
    TEST_ASSERT_EQUAL_STRING("99:59", buf);

    /* The panel prints two digits of minutes; a bigger value clamps instead of
     * wrapping to a small one. */
    TEST_ASSERT_EQUAL_UINT(5u, pomodoro_format_mmss(buf, sizeof(buf), 6000u));
    TEST_ASSERT_EQUAL_STRING("99:59", buf);
}

void test_format_mmss_rejects_small_buffer(void)
{
    char small[5];

    memset(small, 'x', sizeof(small));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_format_mmss(small, sizeof(small), 60u));
    TEST_ASSERT_EQUAL_CHAR('\0', small[0]);

    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_format_mmss(NULL, 6u, 60u));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_format_mmss(NULL, 0u, 60u));
}

void test_labels_are_never_null(void)
{
    TEST_ASSERT_NOT_NULL(pomodoro_phase_label(POMODORO_PHASE_FOCUS));
    TEST_ASSERT_NOT_NULL(pomodoro_phase_label(POMODORO_PHASE_SHORT_BREAK));
    TEST_ASSERT_NOT_NULL(pomodoro_phase_label(POMODORO_PHASE_LONG_BREAK));
    TEST_ASSERT_EQUAL_STRING("FOCUS",
                             pomodoro_phase_label(POMODORO_PHASE_FOCUS));
    TEST_ASSERT_EQUAL_STRING("SHORT BREAK",
                             pomodoro_phase_label(POMODORO_PHASE_SHORT_BREAK));
    TEST_ASSERT_EQUAL_STRING("LONG BREAK",
                             pomodoro_phase_label(POMODORO_PHASE_LONG_BREAK));

    TEST_ASSERT_EQUAL_STRING("READY",
                             pomodoro_run_label(POMODORO_READY));
    TEST_ASSERT_EQUAL_STRING("RUNNING",
                             pomodoro_run_label(POMODORO_RUNNING));
    TEST_ASSERT_EQUAL_STRING("PAUSED",
                             pomodoro_run_label(POMODORO_PAUSED));
    TEST_ASSERT_EQUAL_STRING("FINISHED",
                             pomodoro_run_label(POMODORO_FINISHED));

    /* An out-of-range enum must not walk off the switch. */
    TEST_ASSERT_NOT_NULL(pomodoro_phase_label((pomodoro_phase_t)9));
    TEST_ASSERT_NOT_NULL(pomodoro_run_label((pomodoro_run_t)9));
}

void test_null_state_calls_are_safe(void)
{
    uint8_t record[POMODORO_RECORD_BYTES];

    pomodoro_init(NULL);
    pomodoro_init_with_config(NULL, NULL);
    pomodoro_config_defaults(NULL);
    pomodoro_reset(NULL);

    TEST_ASSERT_FALSE(pomodoro_start(NULL, 0u));
    TEST_ASSERT_FALSE(pomodoro_pause(NULL, 0u));
    TEST_ASSERT_FALSE(pomodoro_toggle(NULL, 0u));
    TEST_ASSERT_FALSE(pomodoro_select(NULL, 1));
    TEST_ASSERT_FALSE(pomodoro_poll(NULL, 0u));
    TEST_ASSERT_FALSE(pomodoro_is_running(NULL));
    TEST_ASSERT_EQUAL_UINT32(0u, pomodoro_remaining_ms(NULL, 0u));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_remaining_sec(NULL, 0u));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_elapsed_permille(NULL, 0u));
    TEST_ASSERT_EQUAL_UINT32(0u, pomodoro_phase_total_ms(NULL,
                                                             POMODORO_PHASE_FOCUS));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, pomodoro_next_phase(NULL));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_set_progress(NULL));
    TEST_ASSERT_FALSE(pomodoro_set_config(NULL, NULL));
    TEST_ASSERT_FALSE(pomodoro_config_step(NULL, POMODORO_FIELD_FOCUS, 1));
    TEST_ASSERT_EQUAL_UINT(35u, pomodoro_brightness_percent(0u));
    TEST_ASSERT_EQUAL_UINT(12u, pomodoro_dim_percent(0u));

    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_record_pack(NULL, 0u, record,
                                                         sizeof(record)));
    TEST_ASSERT_FALSE(pomodoro_record_unpack(NULL, record, sizeof(record)));
}

void test_record_roundtrip(void)
{
    pomodoro_config_t config;
    pomodoro_state_t saved;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];
    unsigned int len;

    config.focus_min = 30u;
    config.short_break_min = 10u;
    config.long_break_min = 20u;
    config.cycles = 3u;
    config.brightness = POMODORO_BRIGHTNESS_DEFAULT;
    pomodoro_init_with_config(&saved, &config);
    TEST_ASSERT_TRUE(pomodoro_start(&saved, 0u));
    TEST_ASSERT_TRUE(pomodoro_poll(&saved, 30u * TEST_MIN_MS));
    TEST_ASSERT_TRUE(pomodoro_start(&saved, 30u * TEST_MIN_MS));
    TEST_ASSERT_TRUE(pomodoro_pause(&saved, 30u * TEST_MIN_MS + 250000u));

    len = pomodoro_record_pack(&saved, 30u * TEST_MIN_MS + 250000u,
                                    record, sizeof(record));
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES, len);

    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record, len));
    TEST_ASSERT_EQUAL_UINT(30u, restored.config.focus_min);
    TEST_ASSERT_EQUAL_UINT(10u, restored.config.short_break_min);
    TEST_ASSERT_EQUAL_UINT(20u, restored.config.long_break_min);
    TEST_ASSERT_EQUAL_UINT(3u, restored.config.cycles);
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK, restored.phase);
    TEST_ASSERT_EQUAL_INT(POMODORO_PAUSED, restored.run);
    TEST_ASSERT_EQUAL_UINT32(1u, restored.completed);
    TEST_ASSERT_EQUAL_UINT32(350000u, restored.remain_ms);
    TEST_ASSERT_EQUAL_UINT32(600000u, restored.total_ms);
}

void test_record_bad_crc_is_ignored(void)
{
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    pomodoro_init(&state);
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 0u, record,
                                                     sizeof(record)));

    /* One flipped bit in the payload: a torn write must read as "no record",
     * not as "a 3-minute pomodoro". */
    record[6] ^= 0x01u;
    pomodoro_init(&restored);
    TEST_ASSERT_FALSE(pomodoro_record_unpack(&restored, record,
                                                  sizeof(record)));
    TEST_ASSERT_EQUAL_UINT(25u, restored.config.focus_min);
    TEST_ASSERT_EQUAL_INT(POMODORO_READY, restored.run);
}

void test_record_foreign_or_old_version_is_ignored(void)
{
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    pomodoro_init(&state);
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 0u, record,
                                                     sizeof(record)));

    /* A record from another application, and one from a newer version of this
     * one: both are "not ours" and must be refused before any field is read. */
    record[0] = 'X';
    test_reseal(record);
    TEST_ASSERT_FALSE(pomodoro_record_unpack(&restored, record,
                                                  sizeof(record)));

    record[0] = (uint8_t)POMODORO_RECORD_MAGIC0;
    record[2] = (uint8_t)(POMODORO_RECORD_VERSION + 1u);
    test_reseal(record);
    TEST_ASSERT_FALSE(pomodoro_record_unpack(&restored, record,
                                                  sizeof(record)));

    /* Too short to be a record at all. */
    TEST_ASSERT_FALSE(pomodoro_record_unpack(&restored, record,
                                                  POMODORO_RECORD_BYTES - 1u));
}

void test_record_out_of_range_fields_fall_back(void)
{
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    pomodoro_init(&state);
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 0u, record,
                                                     sizeof(record)));

    /* A CRC-valid record with nonsense inside: each field falls back on its
     * own, so one bad byte cannot zero the whole configuration. */
    record[5] = 0u;        /* cycles */
    record[6] = 0u;        /* focus_min */
    record[7] = 200u;      /* short_break_min */
    record[8] = 3u;        /* long_break_min: still valid */
    test_reseal(record);

    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record,
                                                 sizeof(record)));
    TEST_ASSERT_EQUAL_UINT(4u, restored.config.cycles);
    TEST_ASSERT_EQUAL_UINT(25u, restored.config.focus_min);
    TEST_ASSERT_EQUAL_UINT(5u, restored.config.short_break_min);
    TEST_ASSERT_EQUAL_UINT(3u, restored.config.long_break_min);
}

void test_record_running_becomes_paused(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));

    /* Saving while running is normal (a power cut can happen mid-phase), but a
     * reboot must never resume counting by itself. */
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 15000u, record,
                                                     sizeof(record)));
    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record,
                                                 sizeof(record)));
    TEST_ASSERT_EQUAL_INT(POMODORO_PAUSED, restored.run);
    TEST_ASSERT_EQUAL_UINT32(45000u, restored.remain_ms);
    TEST_ASSERT_FALSE(pomodoro_is_running(&restored));

    /* The restored pause resumes exactly where it stopped. */
    TEST_ASSERT_TRUE(pomodoro_start(&restored, 1000000u));
    TEST_ASSERT_EQUAL_UINT32(1045000u, restored.deadline_ms);
}

void test_record_remaining_above_total_is_clamped(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 0u, record,
                                                     sizeof(record)));

    /* "2 hours 46 minutes left in a 1-minute phase" is impossible; the value is
     * clamped to the phase instead of producing an impossible countdown. */
    record[12] = 0x0Fu;
    record[13] = 0x27u;    /* 9999 seconds */
    test_reseal(record);

    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record,
                                                 sizeof(record)));
    TEST_ASSERT_EQUAL_UINT32(60000u, restored.remain_ms);
    TEST_ASSERT_EQUAL_UINT(60u, pomodoro_remaining_sec(&restored, 0u));
}

void test_set_config_ready_relays_phase(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    pomodoro_init(&state);
    config = state.config;
    config.focus_min = 2u;

    TEST_ASSERT_TRUE(pomodoro_set_config(&state, &config));
    TEST_ASSERT_EQUAL_UINT(2u, state.config.focus_min);
    TEST_ASSERT_EQUAL_UINT32(2u * TEST_MIN_MS, state.total_ms);
    TEST_ASSERT_EQUAL_UINT32(2u * TEST_MIN_MS, state.remain_ms);
    TEST_ASSERT_EQUAL_INT(POMODORO_READY, state.run);

    /* Confirming the same values again is not a change. */
    TEST_ASSERT_FALSE(pomodoro_set_config(&state, &config));
}

void test_set_config_running_keeps_interval(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t deadline;

    pomodoro_init(&state);
    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));
    deadline = state.deadline_ms;

    config = state.config;
    config.short_break_min = 2u;
    TEST_ASSERT_TRUE(pomodoro_set_config(&state, &config));
    TEST_ASSERT_EQUAL_UINT(2u, state.config.short_break_min);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS, state.total_ms);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS, state.remain_ms);
    TEST_ASSERT_EQUAL_UINT32(deadline, state.deadline_ms);
    TEST_ASSERT_EQUAL_INT(POMODORO_RUNNING, state.run);

    /* The interval that was already running kept its length; the next break
     * opens with the new one. */
    TEST_ASSERT_TRUE(pomodoro_poll(&state, TEST_FOCUS_MS));
    TEST_ASSERT_TRUE(pomodoro_start(&state, TEST_FOCUS_MS));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK, state.phase);
    TEST_ASSERT_EQUAL_UINT32(2u * TEST_MIN_MS, state.total_ms);
    TEST_ASSERT_EQUAL_UINT32(2u * TEST_MIN_MS, state.remain_ms);
}

void test_set_config_invalid_fields_fall_back(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    config.focus_min = 30u;
    config.short_break_min = 10u;
    config.long_break_min = 20u;
    config.cycles = 3u;
    config.brightness = 2u;
    pomodoro_init_with_config(&state, &config);

    config.focus_min = 0u;
    config.short_break_min = 61u;
    config.long_break_min = 0u;
    config.cycles = 11u;
    config.brightness = 0u;
    TEST_ASSERT_TRUE(pomodoro_set_config(&state, &config));

    TEST_ASSERT_EQUAL_UINT(25u, state.config.focus_min);
    TEST_ASSERT_EQUAL_UINT(5u, state.config.short_break_min);
    TEST_ASSERT_EQUAL_UINT(15u, state.config.long_break_min);
    TEST_ASSERT_EQUAL_UINT(4u, state.config.cycles);
    TEST_ASSERT_EQUAL_UINT(POMODORO_BRIGHTNESS_DEFAULT,
                           state.config.brightness);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS, state.total_ms);
    TEST_ASSERT_EQUAL_UINT32(TEST_FOCUS_MS, state.remain_ms);
}

void test_set_config_cycles_affects_next_break(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_SHORT_BREAK,
                          pomodoro_next_phase(&state));

    config = state.config;
    config.cycles = 1u;
    TEST_ASSERT_TRUE(pomodoro_set_config(&state, &config));
    TEST_ASSERT_EQUAL_INT(POMODORO_FINISHED, state.run);
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK,
                          pomodoro_next_phase(&state));
}

void test_config_step_clamps_each_field(void)
{
    pomodoro_config_t config;

    pomodoro_config_defaults(&config);

    config.focus_min = POMODORO_MAX_MINUTES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config, POMODORO_FIELD_FOCUS, 1));
    TEST_ASSERT_TRUE(pomodoro_config_step(&config, POMODORO_FIELD_FOCUS, -1));
    TEST_ASSERT_EQUAL_UINT(POMODORO_MAX_MINUTES - 1u, config.focus_min);
    config.focus_min = POMODORO_MIN_MINUTES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config, POMODORO_FIELD_FOCUS, -1));
    config.focus_min = 0u;
    TEST_ASSERT_TRUE(pomodoro_config_step(&config, POMODORO_FIELD_FOCUS, 1));
    TEST_ASSERT_EQUAL_UINT(POMODORO_MIN_MINUTES, config.focus_min);
    config.focus_min = POMODORO_MAX_MINUTES + 1u;
    TEST_ASSERT_TRUE(pomodoro_config_step(&config, POMODORO_FIELD_FOCUS, -1));
    TEST_ASSERT_EQUAL_UINT(POMODORO_MAX_MINUTES, config.focus_min);

    config.short_break_min = POMODORO_MAX_MINUTES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config,
                                           POMODORO_FIELD_SHORT_BREAK, 1));
    config.short_break_min = POMODORO_MIN_MINUTES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config,
                                           POMODORO_FIELD_SHORT_BREAK, -1));

    config.long_break_min = POMODORO_MAX_MINUTES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config,
                                           POMODORO_FIELD_LONG_BREAK, 1));
    config.long_break_min = POMODORO_MIN_MINUTES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config,
                                           POMODORO_FIELD_LONG_BREAK, -1));

    config.cycles = POMODORO_MAX_CYCLES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config, POMODORO_FIELD_CYCLES, 1));
    config.cycles = POMODORO_MIN_CYCLES;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config, POMODORO_FIELD_CYCLES, -1));

    config.brightness = POMODORO_MAX_BRIGHTNESS;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config,
                                           POMODORO_FIELD_BRIGHTNESS, 1));
    config.brightness = POMODORO_MIN_BRIGHTNESS;
    TEST_ASSERT_FALSE(pomodoro_config_step(&config,
                                           POMODORO_FIELD_BRIGHTNESS, -1));

    TEST_ASSERT_FALSE(pomodoro_config_step(&config, POMODORO_FIELD_FOCUS, 0));
}

void test_brightness_level_to_percent(void)
{
    TEST_ASSERT_EQUAL_UINT(35u, pomodoro_brightness_percent(1u));
    TEST_ASSERT_EQUAL_UINT(45u, pomodoro_brightness_percent(2u));
    TEST_ASSERT_EQUAL_UINT(55u, pomodoro_brightness_percent(3u));
    TEST_ASSERT_EQUAL_UINT(65u, pomodoro_brightness_percent(4u));
    TEST_ASSERT_EQUAL_UINT(75u, pomodoro_brightness_percent(5u));
    TEST_ASSERT_EQUAL_UINT(85u, pomodoro_brightness_percent(6u));
    TEST_ASSERT_EQUAL_UINT(35u, pomodoro_brightness_percent(0u));
    TEST_ASSERT_EQUAL_UINT(85u, pomodoro_brightness_percent(7u));
}

void test_brightness_dim_percent_floor(void)
{
    TEST_ASSERT_EQUAL_UINT(12u, pomodoro_dim_percent(1u));
    TEST_ASSERT_EQUAL_UINT(15u, pomodoro_dim_percent(2u));
    TEST_ASSERT_EQUAL_UINT(19u, pomodoro_dim_percent(3u));
    TEST_ASSERT_EQUAL_UINT(22u, pomodoro_dim_percent(4u));
    TEST_ASSERT_EQUAL_UINT(26u, pomodoro_dim_percent(5u));
    TEST_ASSERT_EQUAL_UINT(30u, pomodoro_dim_percent(6u));
    TEST_ASSERT_EQUAL_UINT(30u, pomodoro_dim_percent(9u));
    TEST_ASSERT_TRUE(pomodoro_dim_percent(1u) >= 10u);
}

void test_record_roundtrip_keeps_brightness(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    config.focus_min = 30u;
    config.short_break_min = 10u;
    config.long_break_min = 20u;
    config.cycles = 3u;
    config.brightness = 3u;
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 0u, record,
                                                sizeof(record)));
    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record,
                                            sizeof(record)));
    TEST_ASSERT_EQUAL_UINT(3u, restored.config.brightness);
    TEST_ASSERT_EQUAL_UINT(30u, restored.config.focus_min);
}

void test_record_unset_brightness_uses_default(void)
{
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    pomodoro_init(&state);
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 0u, record,
                                                sizeof(record)));
    /* A record written before the brightness byte existed kept it at zero. */
    record[9] = 0u;
    test_reseal(record);

    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record,
                                            sizeof(record)));
    TEST_ASSERT_EQUAL_UINT(POMODORO_BRIGHTNESS_DEFAULT,
                           restored.config.brightness);
}

void test_record_brightness_out_of_range_falls_back(void)
{
    pomodoro_state_t state;
    pomodoro_state_t restored;
    uint8_t record[POMODORO_RECORD_BYTES];

    pomodoro_init(&state);
    TEST_ASSERT_EQUAL_UINT(POMODORO_RECORD_BYTES,
                           pomodoro_record_pack(&state, 0u, record,
                                                sizeof(record)));
    record[9] = 7u;
    test_reseal(record);
    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record,
                                            sizeof(record)));
    TEST_ASSERT_EQUAL_UINT(POMODORO_BRIGHTNESS_DEFAULT,
                           restored.config.brightness);

    record[9] = 255u;
    test_reseal(record);
    TEST_ASSERT_TRUE(pomodoro_record_unpack(&restored, record,
                                            sizeof(record)));
    TEST_ASSERT_EQUAL_UINT(POMODORO_BRIGHTNESS_DEFAULT,
                           restored.config.brightness);
}

void test_cycles_upper_bound_is_ten(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    pomodoro_config_defaults(&config);
    config.cycles = POMODORO_MAX_CYCLES;
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_EQUAL_UINT(POMODORO_MAX_CYCLES, state.config.cycles);

    config.cycles = POMODORO_MAX_CYCLES + 1u;
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_EQUAL_UINT(POMODORO_CYCLES_DEFAULT, state.config.cycles);
}

void test_minutes_upper_bound_is_sixty(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;

    pomodoro_config_defaults(&config);
    config.focus_min = POMODORO_MAX_MINUTES;
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_EQUAL_UINT(POMODORO_MAX_MINUTES, state.config.focus_min);
    TEST_ASSERT_EQUAL_UINT32(POMODORO_MAX_MINUTES * TEST_MIN_MS,
                             state.total_ms);

    config.focus_min = POMODORO_MAX_MINUTES + 1u;
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_EQUAL_UINT(POMODORO_FOCUS_MIN_DEFAULT,
                           state.config.focus_min);
}

void test_set_progress_starts_empty(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_set_progress(&state));

    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_UINT(1u, pomodoro_set_progress(&state));

    /* The break earned by the first focus keeps its dot filled. */
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_EQUAL_UINT(1u, pomodoro_set_progress(&state));
}

void test_set_progress_full_set_then_resets(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;
    unsigned session;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);

    for (session = 1u; session <= 4u; session++) {
        TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
        TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
        TEST_ASSERT_EQUAL_UINT(session, pomodoro_set_progress(&state));
        TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
        if (session < 4u) {
            TEST_ASSERT_EQUAL_UINT(session, pomodoro_set_progress(&state));
            TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
        }
    }

    /* The fourth focus earned the long break; both it and the long break keep
     * the set full. Starting the next focus empties it. */
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_LONG_BREAK, state.phase);
    TEST_ASSERT_EQUAL_UINT(4u, pomodoro_set_progress(&state));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_UINT(4u, pomodoro_set_progress(&state));
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_EQUAL_INT(POMODORO_PHASE_FOCUS, state.phase);
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_set_progress(&state));
}

void test_set_progress_break_with_nothing_done(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_TRUE(pomodoro_select(&state, 1));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_set_progress(&state));
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_UINT(0u, pomodoro_set_progress(&state));
}

void test_ui_phase_labels(void)
{
    TEST_ASSERT_EQUAL_STRING("Focus", pomodoro_ui_phase(POMODORO_PHASE_FOCUS));
    TEST_ASSERT_EQUAL_STRING("Short break",
                             pomodoro_ui_phase(POMODORO_PHASE_SHORT_BREAK));
    TEST_ASSERT_EQUAL_STRING("Long break",
                             pomodoro_ui_phase(POMODORO_PHASE_LONG_BREAK));
    TEST_ASSERT_NOT_NULL(pomodoro_ui_phase((pomodoro_phase_t)9));
}

void test_ui_run_labels(void)
{
    TEST_ASSERT_EQUAL_STRING("Ready", pomodoro_ui_run(POMODORO_READY));
    TEST_ASSERT_EQUAL_STRING("Running", pomodoro_ui_run(POMODORO_RUNNING));
    TEST_ASSERT_EQUAL_STRING("Paused", pomodoro_ui_run(POMODORO_PAUSED));
    TEST_ASSERT_EQUAL_STRING("Finished", pomodoro_ui_run(POMODORO_FINISHED));
    TEST_ASSERT_NOT_NULL(pomodoro_ui_run((pomodoro_run_t)9));
}

void test_ui_hint_ready_running_paused(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);
    TEST_ASSERT_EQUAL_STRING("Tap to start",
                             pomodoro_ui_hint(&state, false));
    TEST_ASSERT_TRUE(pomodoro_start(&state, 0u));
    TEST_ASSERT_EQUAL_STRING("Tap to pause  Hold to reset",
                             pomodoro_ui_hint(&state, false));
    TEST_ASSERT_TRUE(pomodoro_pause(&state, 1000u));
    TEST_ASSERT_EQUAL_STRING("Tap to resume  Hold to reset",
                             pomodoro_ui_hint(&state, false));
}

void test_ui_hint_finished_names_next_phase(void)
{
    pomodoro_config_t config;
    pomodoro_state_t state;
    uint32_t now_ms = 0u;

    test_config_short(&config);
    pomodoro_init_with_config(&state, &config);
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_STRING("Tap to start short break",
                             pomodoro_ui_hint(&state, false));

    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_STRING("Tap to start focus",
                             pomodoro_ui_hint(&state, false));

    /* With a one-pomodoro set the first focus earns the long break. */
    config.cycles = 1u;
    pomodoro_init_with_config(&state, &config);
    now_ms = 0u;
    TEST_ASSERT_TRUE(pomodoro_start(&state, now_ms));
    TEST_ASSERT_TRUE(test_settle(&state, &now_ms));
    TEST_ASSERT_EQUAL_STRING("Tap to start long break",
                             pomodoro_ui_hint(&state, false));
}

void test_ui_hint_armed(void)
{
    pomodoro_state_t state;

    pomodoro_init(&state);
    TEST_ASSERT_EQUAL_STRING("Tap to confirm",
                             pomodoro_ui_hint(&state, true));
    TEST_ASSERT_EQUAL_STRING("Tap to start",
                             pomodoro_ui_hint(NULL, false));
}

void test_ui_info_window_boundary_and_rollover(void)
{
    TEST_ASSERT_TRUE(pomodoro_ui_info_window_active(0u, 1u));
    TEST_ASSERT_TRUE(pomodoro_ui_info_window_active(999u, 1000u));
    TEST_ASSERT_FALSE(pomodoro_ui_info_window_active(1000u, 1000u));
    TEST_ASSERT_FALSE(pomodoro_ui_info_window_active(1001u, 1000u));
    TEST_ASSERT_FALSE(pomodoro_ui_info_window_active(0u, 0u));
    TEST_ASSERT_TRUE(pomodoro_ui_info_window_active(0xFFFFFFF6u, 10u));
}

void test_ui_show_phase_badge_focus_running(void)
{
    TEST_ASSERT_TRUE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_FOCUS, false, false));
    TEST_ASSERT_FALSE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_FOCUS, false, true));
    TEST_ASSERT_TRUE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_FOCUS, true, true));
}

void test_ui_show_phase_badge_breaks_stay(void)
{
    TEST_ASSERT_TRUE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_SHORT_BREAK, false, true));
    TEST_ASSERT_TRUE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_LONG_BREAK, false, true));
}

void test_ui_show_hint_running(void)
{
    TEST_ASSERT_TRUE(pomodoro_ui_show_hint(POMODORO_RUNNING, false, false));
    TEST_ASSERT_FALSE(pomodoro_ui_show_hint(POMODORO_RUNNING, false, true));
    TEST_ASSERT_TRUE(pomodoro_ui_show_hint(POMODORO_RUNNING, true, true));
}

void test_ui_show_hint_non_running_states(void)
{
    TEST_ASSERT_TRUE(pomodoro_ui_show_hint(POMODORO_READY, false, true));
    TEST_ASSERT_TRUE(pomodoro_ui_show_hint(POMODORO_PAUSED, false, true));
    TEST_ASSERT_TRUE(pomodoro_ui_show_hint(POMODORO_FINISHED, false, true));
}

void test_ui_info_badge_hides_only_focus(void)
{
    TEST_ASSERT_FALSE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_FOCUS, false, true));
    TEST_ASSERT_TRUE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_SHORT_BREAK, false, true));
    TEST_ASSERT_TRUE(pomodoro_ui_show_phase_badge(
        POMODORO_RUNNING, POMODORO_PHASE_LONG_BREAK, false, true));
    TEST_ASSERT_FALSE(pomodoro_ui_show_hint(POMODORO_RUNNING, false, true));
}

int main(void)
{
    UNITY_BEGIN();

    RUN_TEST(test_init_defaults_are_focus_25);
    RUN_TEST(test_invalid_config_fields_fall_back_independently);
    RUN_TEST(test_start_sets_deadline_and_keeps_full_minute);
    RUN_TEST(test_pause_snapshots_and_ignores_late_poll);
    RUN_TEST(test_toggle_starts_pauses_and_resumes);
    RUN_TEST(test_poll_finishes_exactly_once);
    RUN_TEST(test_poll_ignored_when_not_running);
    RUN_TEST(test_finished_waits_for_start);
    RUN_TEST(test_start_after_finish_installs_next_phase);
    RUN_TEST(test_short_break_follows_first_focus);
    RUN_TEST(test_fourth_focus_earns_long_break);
    RUN_TEST(test_long_break_returns_to_focus);
    RUN_TEST(test_select_wraps_both_directions);
    RUN_TEST(test_select_rejected_while_running_or_paused);
    RUN_TEST(test_select_keeps_completed_count);
    RUN_TEST(test_reset_keeps_completed_count);
    RUN_TEST(test_skipped_focus_earns_no_credit);
    RUN_TEST(test_late_poll_records_one_session);
    RUN_TEST(test_deadline_survives_tick_rollover);
    RUN_TEST(test_remaining_seconds_round_up);
    RUN_TEST(test_elapsed_permille_endpoints);
    RUN_TEST(test_phase_total_ms_follows_config);
    RUN_TEST(test_next_phase_preview_does_not_mutate);
    RUN_TEST(test_format_mmss_boundaries);
    RUN_TEST(test_format_mmss_rejects_small_buffer);
    RUN_TEST(test_labels_are_never_null);
    RUN_TEST(test_null_state_calls_are_safe);
    RUN_TEST(test_record_roundtrip);
    RUN_TEST(test_record_bad_crc_is_ignored);
    RUN_TEST(test_record_foreign_or_old_version_is_ignored);
    RUN_TEST(test_record_out_of_range_fields_fall_back);
    RUN_TEST(test_record_running_becomes_paused);
    RUN_TEST(test_record_remaining_above_total_is_clamped);
    RUN_TEST(test_set_config_ready_relays_phase);
    RUN_TEST(test_set_config_running_keeps_interval);
    RUN_TEST(test_set_config_invalid_fields_fall_back);
    RUN_TEST(test_set_config_cycles_affects_next_break);
    RUN_TEST(test_config_step_clamps_each_field);
    RUN_TEST(test_brightness_level_to_percent);
    RUN_TEST(test_brightness_dim_percent_floor);
    RUN_TEST(test_record_roundtrip_keeps_brightness);
    RUN_TEST(test_record_unset_brightness_uses_default);
    RUN_TEST(test_record_brightness_out_of_range_falls_back);
    RUN_TEST(test_cycles_upper_bound_is_ten);
    RUN_TEST(test_minutes_upper_bound_is_sixty);
    RUN_TEST(test_set_progress_starts_empty);
    RUN_TEST(test_set_progress_full_set_then_resets);
    RUN_TEST(test_set_progress_break_with_nothing_done);
    RUN_TEST(test_ui_phase_labels);
    RUN_TEST(test_ui_run_labels);
    RUN_TEST(test_ui_hint_ready_running_paused);
    RUN_TEST(test_ui_hint_finished_names_next_phase);
    RUN_TEST(test_ui_hint_armed);
    RUN_TEST(test_ui_info_window_boundary_and_rollover);
    RUN_TEST(test_ui_show_phase_badge_focus_running);
    RUN_TEST(test_ui_show_phase_badge_breaks_stay);
    RUN_TEST(test_ui_show_hint_running);
    RUN_TEST(test_ui_show_hint_non_running_states);
    RUN_TEST(test_ui_info_badge_hides_only_focus);

    return UNITY_END();
}
