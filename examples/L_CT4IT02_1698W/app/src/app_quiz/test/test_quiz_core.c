/*
 * test_quiz_core.c - host tests for the question page's state machine.
 *
 * These are the failures the page can actually ship: a tap counts one card
 * twice, a wrong answer still lights the streak, the last card crashes instead
 * of wrapping, a truncated record restores an impossible score, or 1/3 gets
 * printed as 33 instead of 333. None of them needs a panel.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */

#include <string.h>

#include "unity.h"

#include "quiz_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

/* Touch answers a row directly. Selecting the row that is already highlighted
 * is a no-op by design, so the helper checks the outcome instead of demanding
 * a state change. */
static void answer_with(quiz_state_t *state, unsigned option)
{
    (void)quiz_select(state, option);
    TEST_ASSERT_EQUAL_UINT8(option, state->selected);
    TEST_ASSERT_TRUE(quiz_confirm(state));
}

/* A fresh page asks card 1 with option 0 highlighted and no history. */
void test_init_starts_on_first_card_with_no_history(void)
{
    quiz_state_t state;

    quiz_init(&state);

    TEST_ASSERT_EQUAL_UINT16(0u, state.index);
    TEST_ASSERT_EQUAL_UINT8(0u, state.selected);
    TEST_ASSERT_EQUAL_UINT8(0u, state.revealed);
    TEST_ASSERT_EQUAL_UINT8(0u, state.last_ok);
    TEST_ASSERT_EQUAL_UINT16(0u, state.streak);
    TEST_ASSERT_EQUAL_UINT16(0u, state.best);
    TEST_ASSERT_EQUAL_UINT32(0u, state.answered);
    TEST_ASSERT_EQUAL_UINT32(0u, state.correct);
    TEST_ASSERT_EQUAL_UINT(0u, quiz_accuracy_permille(&state));
}

/* Every card is well formed; a bad answer index would make "correct" a lie. */
void test_every_card_is_well_formed(void)
{
    quiz_state_t state;
    unsigned i;

    quiz_init(&state);
    for (i = 0u; i < QUIZ_COUNT; ++i) {
        const quiz_card_t *card;
        unsigned o;

        state.index = (uint16_t)i;
        card = quiz_card(&state);
        TEST_ASSERT_NOT_NULL(card);
        TEST_ASSERT_NOT_NULL(card->question);
        TEST_ASSERT_NOT_NULL(card->explain);
        TEST_ASSERT_TRUE(strlen(card->question) > 0u);
        TEST_ASSERT_TRUE(strlen(card->explain) > 0u);
        TEST_ASSERT_TRUE(card->answer < QUIZ_OPTIONS);
        for (o = 0u; o < QUIZ_OPTIONS; ++o) {
            TEST_ASSERT_NOT_NULL(card->options[o]);
            TEST_ASSERT_TRUE(strlen(card->options[o]) > 0u);
        }
    }
}

/* The key path has no up/down keys: short press cycles 0 -> 1 -> 2 -> 0. */
void test_select_next_cycles_through_three_options(void)
{
    quiz_state_t state;

    quiz_init(&state);
    TEST_ASSERT_TRUE(quiz_select_next(&state));
    TEST_ASSERT_EQUAL_UINT8(1u, state.selected);
    TEST_ASSERT_TRUE(quiz_select_next(&state));
    TEST_ASSERT_EQUAL_UINT8(2u, state.selected);
    TEST_ASSERT_TRUE(quiz_select_next(&state));
    TEST_ASSERT_EQUAL_UINT8(0u, state.selected);
}

/* A touch lands on a row; out-of-range and same-row selections must be no-ops
 * so a stray coordinate cannot move the highlight somewhere invisible. */
void test_select_rejects_out_of_range_and_same_option(void)
{
    quiz_state_t state;

    quiz_init(&state);
    TEST_ASSERT_FALSE(quiz_select(&state, 0u));
    TEST_ASSERT_EQUAL_UINT8(0u, state.selected);
    TEST_ASSERT_FALSE(quiz_select(&state, 3u));
    TEST_ASSERT_EQUAL_UINT8(0u, state.selected);
    TEST_ASSERT_TRUE(quiz_select(&state, 2u));
    TEST_ASSERT_EQUAL_UINT8(2u, state.selected);
}

/* Once the answer is on screen the choice is final: editing it would imply the
 * score can still change. */
void test_selection_is_frozen_after_reveal(void)
{
    quiz_state_t state;

    quiz_init(&state);
    TEST_ASSERT_TRUE(quiz_confirm(&state));
    TEST_ASSERT_FALSE(quiz_select_next(&state));
    TEST_ASSERT_FALSE(quiz_select(&state, 2u));
    TEST_ASSERT_EQUAL_UINT8(0u, state.selected);
}

/* A right answer moves all four counters and remembers the best streak. */
void test_right_answer_updates_totals_and_streak(void)
{
    quiz_state_t state;

    quiz_init(&state);
    state.index = 0u;            /* answer is option 0 */
    answer_with(&state, 0u);

    TEST_ASSERT_EQUAL_UINT8(1u, state.revealed);
    TEST_ASSERT_EQUAL_UINT8(1u, state.last_ok);
    TEST_ASSERT_EQUAL_UINT32(1u, state.answered);
    TEST_ASSERT_EQUAL_UINT32(1u, state.correct);
    TEST_ASSERT_EQUAL_UINT16(1u, state.streak);
    TEST_ASSERT_EQUAL_UINT16(1u, state.best);
}

/* A wrong answer breaks the current streak but never the record. */
void test_wrong_answer_resets_streak_but_keeps_best(void)
{
    quiz_state_t state;

    quiz_init(&state);
    state.index = 0u;            /* answer is option 0 */
    answer_with(&state, 0u);
    TEST_ASSERT_TRUE(quiz_next(&state));
    state.index = 1u;            /* answer is option 1 */
    answer_with(&state, 0u);

    TEST_ASSERT_EQUAL_UINT8(0u, state.last_ok);
    TEST_ASSERT_EQUAL_UINT32(2u, state.answered);
    TEST_ASSERT_EQUAL_UINT32(1u, state.correct);
    TEST_ASSERT_EQUAL_UINT16(0u, state.streak);
    TEST_ASSERT_EQUAL_UINT16(1u, state.best);
}

/* Double taps are common; the same card must not be scored twice. */
void test_second_confirm_does_not_double_count(void)
{
    quiz_state_t state;

    quiz_init(&state);
    TEST_ASSERT_TRUE(quiz_confirm(&state));
    TEST_ASSERT_FALSE(quiz_confirm(&state));
    TEST_ASSERT_EQUAL_UINT32(1u, state.answered);
    TEST_ASSERT_EQUAL_UINT32(1u, state.correct);
    TEST_ASSERT_EQUAL_UINT16(1u, state.streak);
}

/* A tap on "next" before answering must not skip the question. */
void test_next_is_refused_while_asking(void)
{
    quiz_state_t state;

    quiz_init(&state);
    TEST_ASSERT_FALSE(quiz_next(&state));
    TEST_ASSERT_EQUAL_UINT16(0u, state.index);
    TEST_ASSERT_EQUAL_UINT8(0u, state.revealed);
}

/* The bank loops: card 10 goes back to card 1 with a clean asking state. */
void test_next_advances_and_wraps_to_first_card(void)
{
    quiz_state_t state;

    quiz_init(&state);
    state.index = (uint16_t)(QUIZ_COUNT - 1u);
    TEST_ASSERT_TRUE(quiz_confirm(&state));
    TEST_ASSERT_TRUE(quiz_next(&state));

    TEST_ASSERT_EQUAL_UINT16(0u, state.index);
    TEST_ASSERT_EQUAL_UINT8(0u, state.selected);
    TEST_ASSERT_EQUAL_UINT8(0u, state.revealed);
    TEST_ASSERT_EQUAL_UINT8(0u, state.last_ok);
    TEST_ASSERT_EQUAL_UINT32(1u, state.answered);
}

/* Accuracy is permille: a third must not be rounded away. */
void test_accuracy_is_permille_not_percent(void)
{
    quiz_state_t state;

    quiz_init(&state);
    TEST_ASSERT_EQUAL_UINT(0u, quiz_accuracy_permille(&state));

    state.index = 0u;
    answer_with(&state, 0u);                 /* right */
    TEST_ASSERT_EQUAL_UINT(1000u, quiz_accuracy_permille(&state));

    TEST_ASSERT_TRUE(quiz_next(&state));
    answer_with(&state, 0u);                 /* wrong */
    TEST_ASSERT_TRUE(quiz_next(&state));
    answer_with(&state, 0u);                 /* wrong */
    TEST_ASSERT_EQUAL_UINT(333u, quiz_accuracy_permille(&state));

    state.correct = 2u;
    TEST_ASSERT_EQUAL_UINT(666u, quiz_accuracy_permille(&state));

    state.correct = 10u;
    state.answered = 10u;
    TEST_ASSERT_EQUAL_UINT(1000u, quiz_accuracy_permille(&state));
}

/* The progress label is the one string the page must not compute itself. */
void test_progress_text_writes_index_and_total(void)
{
    quiz_state_t state;
    char buf[8];

    quiz_init(&state);
    TEST_ASSERT_EQUAL_UINT(4u, quiz_progress_text(buf, sizeof(buf), &state));
    TEST_ASSERT_EQUAL_STRING("1/10", buf);

    state.index = (uint16_t)(QUIZ_COUNT - 1u);
    TEST_ASSERT_EQUAL_UINT(5u, quiz_progress_text(buf, sizeof(buf), &state));
    TEST_ASSERT_EQUAL_STRING("10/10", buf);

    TEST_ASSERT_EQUAL_UINT(0u, quiz_progress_text(buf, 4u, &state));
    TEST_ASSERT_EQUAL_STRING("", buf);
    TEST_ASSERT_EQUAL_UINT(0u, quiz_progress_text(NULL, sizeof(buf), &state));
}

/* A record must round-trip byte for byte and restore every counter. */
void test_serialize_round_trips_all_fields(void)
{
    quiz_state_t state;
    quiz_state_t restored;
    uint8_t buf[QUIZ_SERIAL_BYTES];

    quiz_init(&state);
    state.index = 3u;
    state.selected = 2u;
    state.revealed = 1u;
    state.last_ok = 1u;
    state.streak = 4u;
    state.best = 6u;
    state.answered = 9u;
    state.correct = 7u;

    TEST_ASSERT_EQUAL_UINT(QUIZ_SERIAL_BYTES,
                           quiz_serialize(&state, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL_UINT(0u, quiz_serialize(&state, buf, 5u));

    quiz_init(&restored);
    TEST_ASSERT_TRUE(quiz_deserialize(&restored, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL_UINT16(state.index, restored.index);
    TEST_ASSERT_EQUAL_UINT8(state.selected, restored.selected);
    TEST_ASSERT_EQUAL_UINT8(state.revealed, restored.revealed);
    TEST_ASSERT_EQUAL_UINT8(state.last_ok, restored.last_ok);
    TEST_ASSERT_EQUAL_UINT16(state.streak, restored.streak);
    TEST_ASSERT_EQUAL_UINT16(state.best, restored.best);
    TEST_ASSERT_EQUAL_UINT32(state.answered, restored.answered);
    TEST_ASSERT_EQUAL_UINT32(state.correct, restored.correct);
}

/* A bad magic, version, length or checksum must leave the state untouched. */
void test_deserialize_rejects_corrupt_records(void)
{
    quiz_state_t state;
    quiz_state_t target;
    uint8_t good[QUIZ_SERIAL_BYTES];
    uint8_t bad[QUIZ_SERIAL_BYTES];

    quiz_init(&state);
    state.answered = 3u;
    state.correct = 2u;
    state.streak = 1u;
    state.best = 2u;
    TEST_ASSERT_EQUAL_UINT(QUIZ_SERIAL_BYTES,
                           quiz_serialize(&state, good, sizeof(good)));

    quiz_init(&target);
    TEST_ASSERT_FALSE(quiz_deserialize(&target, good,
                                            QUIZ_SERIAL_BYTES - 1u));
    TEST_ASSERT_EQUAL_UINT32(0u, target.answered);

    memcpy(bad, good, sizeof(bad));
    bad[0] = 0x00u;
    TEST_ASSERT_FALSE(quiz_deserialize(&target, bad, sizeof(bad)));

    memcpy(bad, good, sizeof(bad));
    bad[2] = 0x02u;
    TEST_ASSERT_FALSE(quiz_deserialize(&target, bad, sizeof(bad)));

    memcpy(bad, good, sizeof(bad));
    bad[12] ^= 0x01u;             /* answered */
    TEST_ASSERT_FALSE(quiz_deserialize(&target, bad, sizeof(bad)));

    TEST_ASSERT_EQUAL_UINT32(0u, target.answered);
}

/* A checksum-valid record can still be nonsense; range checks catch it. */
void test_deserialize_rejects_impossible_fields(void)
{
    quiz_state_t state;
    quiz_state_t target;
    uint8_t buf[QUIZ_SERIAL_BYTES];

    quiz_init(&state);
    state.index = (uint16_t)QUIZ_COUNT;   /* past the last card */
    TEST_ASSERT_EQUAL_UINT(QUIZ_SERIAL_BYTES,
                           quiz_serialize(&state, buf, sizeof(buf)));
    quiz_init(&target);
    TEST_ASSERT_FALSE(quiz_deserialize(&target, buf, sizeof(buf)));

    quiz_init(&state);
    state.answered = 1u;
    state.correct = 2u;                        /* more right than answered */
    TEST_ASSERT_EQUAL_UINT(QUIZ_SERIAL_BYTES,
                           quiz_serialize(&state, buf, sizeof(buf)));
    TEST_ASSERT_FALSE(quiz_deserialize(&target, buf, sizeof(buf)));

    quiz_init(&state);
    state.answered = 5u;
    state.streak = 3u;
    state.best = 2u;                           /* best below current streak */
    TEST_ASSERT_EQUAL_UINT(QUIZ_SERIAL_BYTES,
                           quiz_serialize(&state, buf, sizeof(buf)));
    TEST_ASSERT_FALSE(quiz_deserialize(&target, buf, sizeof(buf)));
}

/* The UI calls these on bring-up failure; NULL is not a crash. */
void test_null_calls_are_safe(void)
{
    quiz_state_t state;

    quiz_init(NULL);
    TEST_ASSERT_NOT_NULL(quiz_card(NULL));
    TEST_ASSERT_FALSE(quiz_select_next(NULL));
    TEST_ASSERT_FALSE(quiz_select(NULL, 0u));
    TEST_ASSERT_FALSE(quiz_confirm(NULL));
    TEST_ASSERT_FALSE(quiz_next(NULL));
    TEST_ASSERT_EQUAL_UINT(0u, quiz_accuracy_permille(NULL));
    TEST_ASSERT_EQUAL_UINT(0u, quiz_progress_text(NULL, 8u, &state));
    TEST_ASSERT_EQUAL_UINT(0u, quiz_serialize(NULL, NULL, 0u));
    TEST_ASSERT_FALSE(quiz_deserialize(NULL, NULL, 0u));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_init_starts_on_first_card_with_no_history);
    RUN_TEST(test_every_card_is_well_formed);
    RUN_TEST(test_select_next_cycles_through_three_options);
    RUN_TEST(test_select_rejects_out_of_range_and_same_option);
    RUN_TEST(test_selection_is_frozen_after_reveal);
    RUN_TEST(test_right_answer_updates_totals_and_streak);
    RUN_TEST(test_wrong_answer_resets_streak_but_keeps_best);
    RUN_TEST(test_second_confirm_does_not_double_count);
    RUN_TEST(test_next_is_refused_while_asking);
    RUN_TEST(test_next_advances_and_wraps_to_first_card);
    RUN_TEST(test_accuracy_is_permille_not_percent);
    RUN_TEST(test_progress_text_writes_index_and_total);
    RUN_TEST(test_serialize_round_trips_all_fields);
    RUN_TEST(test_deserialize_rejects_corrupt_records);
    RUN_TEST(test_deserialize_rejects_impossible_fields);
    RUN_TEST(test_null_calls_are_safe);
    return UNITY_END();
}
