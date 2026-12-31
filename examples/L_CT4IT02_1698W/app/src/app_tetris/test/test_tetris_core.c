/*
 * test_tetris_core.c - host tests for the falling-block rules.
 *
 * These are the failures a game page ships: a piece walks through a wall, a
 * rotation makes it vanish, a cleared row leaves a hole, a spawn above the well
 * is not counted as top-out, the score uses the level after the clear instead
 * of before, a seeded game differs between two runs, or a long tick spins
 * forever. None needs a panel.
 *
 * The phase machine is exercised explicitly: READY has no piece, only PLAYING
 * accepts moves, and DEAD ignores input until restart().
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.1
 */

#include <string.h>

#include "unity.h"

#include "tetris_core.h"

void setUp(void)
{
}

void tearDown(void)
{
}

static void begin(tetris_state_t *state, uint32_t seed)
{
    tetris_init(state, seed);
    TEST_ASSERT_TRUE(tetris_start(state));
    TEST_ASSERT_EQUAL_INT(TETRIS_PLAYING, tetris_phase(state));
}

static unsigned mask_cells(uint16_t mask)
{
    unsigned count = 0u;
    unsigned i;

    for (i = 0u; i < 16u; ++i) {
        if ((mask & (uint16_t)(1u << i)) != 0u) {
            ++count;
        }
    }
    return count;
}

static void fill_row(tetris_state_t *state, unsigned y, unsigned from_x,
                     unsigned to_x, uint8_t value)
{
    unsigned x;

    for (x = from_x; x <= to_x; ++x) {
        state->board[y * TETRIS_W + x] = value;
    }
}

/* READY is the start screen: empty board, no piece, zero score. */
void test_init_is_ready_and_empty(void)
{
    tetris_state_t state;
    unsigned i;

    tetris_init(&state, 12345u);

    TEST_ASSERT_EQUAL_INT(TETRIS_READY, tetris_phase(&state));
    TEST_ASSERT_FALSE(tetris_is_over(&state));
    for (i = 0u; i < TETRIS_CELLS; ++i) {
        TEST_ASSERT_EQUAL_UINT8(0u, state.board[i]);
    }
    TEST_ASSERT_EQUAL_UINT16(1u, state.level);
    TEST_ASSERT_EQUAL_UINT32(0u, state.score);
    TEST_ASSERT_EQUAL_UINT32(0u, state.lines);
    TEST_ASSERT_EQUAL_UINT(0u, tetris_hard_drop(&state));
}

/* A start draws a piece and enters PLAYING; the piece may start at y = -1. */
void test_start_spawns_piece_in_play(void)
{
    tetris_state_t state;
    int8_t cells[4][2];

    tetris_init(&state, 99u);
    TEST_ASSERT_TRUE(tetris_start(&state));
    TEST_ASSERT_EQUAL_INT(TETRIS_PLAYING, tetris_phase(&state));
    TEST_ASSERT_TRUE(tetris_current_cells(&state, cells));
    TEST_ASSERT_TRUE(cells[0][1] <= 0);
}

/* Restart goes back to READY, not straight into a new game. */
void test_restart_returns_to_ready_with_same_seed(void)
{
    tetris_state_t state;
    uint32_t seed;

    begin(&state, 4242u);
    state.phase = TETRIS_DEAD;
    seed = state.seed;

    TEST_ASSERT_TRUE(tetris_restart(&state));
    TEST_ASSERT_EQUAL_INT(TETRIS_READY, tetris_phase(&state));
    TEST_ASSERT_EQUAL_UINT32(seed, state.seed);
    TEST_ASSERT_EQUAL_UINT8(0u, state.board[0]);
    TEST_ASSERT_FALSE(tetris_current_cells(&state, NULL));
}

/* A start is only legal from READY. */
void test_start_is_refused_outside_ready(void)
{
    tetris_state_t state;

    tetris_init(&state, 1u);
    TEST_ASSERT_TRUE(tetris_start(&state));
    TEST_ASSERT_FALSE(tetris_start(&state));
}

/* Every piece is four cells at every rotation; O never changes shape. */
void test_every_piece_keeps_four_cells_at_every_rotation(void)
{
    uint8_t type;

    for (type = TETRIS_I; type <= TETRIS_L; ++type) {
        uint8_t rot;

        for (rot = 0u; rot < 4u; ++rot) {
            TEST_ASSERT_EQUAL_UINT(4u,
                                   mask_cells(tetris_mask(type, rot)));
        }
        if (type == TETRIS_O) {
            TEST_ASSERT_EQUAL_UINT16(tetris_mask(type, 0u),
                                     tetris_mask(type, 1u));
            TEST_ASSERT_EQUAL_UINT16(tetris_mask(type, 0u),
                                     tetris_mask(type, 2u));
            TEST_ASSERT_EQUAL_UINT16(tetris_mask(type, 0u),
                                     tetris_mask(type, 3u));
        }
    }
    TEST_ASSERT_EQUAL_UINT16(0u, tetris_mask(0u, 0u));
    TEST_ASSERT_EQUAL_UINT16(0u, tetris_mask(9u, 0u));
}

/* Left/right stop at the wall instead of wrapping or disappearing. */
void test_move_stops_at_the_walls(void)
{
    tetris_state_t state;

    begin(&state, 1u);
    state.type = TETRIS_O;
    state.rot = 0u;
    state.x = 0;
    state.y = 0;
    TEST_ASSERT_FALSE(tetris_move(&state, -1));
    TEST_ASSERT_EQUAL_UINT8(0u, state.x);

    TEST_ASSERT_TRUE(tetris_move(&state, 1));
    TEST_ASSERT_EQUAL_UINT8(1u, state.x);

    state.x = (int8_t)(TETRIS_W - 2u);
    TEST_ASSERT_FALSE(tetris_move(&state, 1));
    TEST_ASSERT_EQUAL_UINT8((uint8_t)(TETRIS_W - 2u), state.x);
}

/* A blocked column is fixed by a horizontal kick, not by refusing the turn. */
void test_rotation_kicks_off_a_blocked_column(void)
{
    tetris_state_t state;

    begin(&state, 1u);
    state.type = TETRIS_T;
    state.rot = 0u;
    state.x = 0;
    state.y = 0;
    /* T at rotation 1 wants (2,0); blocking it makes the in-place turn fail,
     * while the -1 kick (cells at x=1..2) is still free. */
    state.board[2u] = 1u;

    TEST_ASSERT_TRUE(tetris_rotate(&state));
    TEST_ASSERT_EQUAL_UINT8(1u, state.rot);
    TEST_ASSERT_EQUAL_INT8(-1, state.x);
}

/* When every kick collides, the piece stays exactly where it was. */
void test_rotation_refuses_when_all_kicks_collide(void)
{
    tetris_state_t state;
    unsigned y;
    unsigned x;

    begin(&state, 1u);
    state.type = TETRIS_T;
    state.rot = 0u;
    state.x = 0;
    state.y = 0;
    /* Fill the whole band the five candidate positions can touch. */
    for (y = 0u; y < 3u; ++y) {
        for (x = 0u; x < 6u; ++x) {
            state.board[y * TETRIS_W + x] = 1u;
        }
    }

    TEST_ASSERT_FALSE(tetris_rotate(&state));
    TEST_ASSERT_EQUAL_UINT8(0u, state.rot);
    TEST_ASSERT_EQUAL_INT8(0, state.x);
}

/* Step-down walks one row and locks when the row below is the floor. */
void test_step_down_walks_then_locks(void)
{
    tetris_state_t state;
    uint8_t before;
    unsigned fallen;

    begin(&state, 7u);
    before = state.y;
    TEST_ASSERT_TRUE(tetris_step_down(&state));
    TEST_ASSERT_EQUAL_UINT8((uint8_t)(before + 1u), state.y);

    fallen = tetris_hard_drop(&state);
    TEST_ASSERT_TRUE(fallen > 0u);
    {
        unsigned x;
        bool landed = false;

        for (x = 0u; x < TETRIS_W; ++x) {
            if (tetris_cell(&state, x, TETRIS_H - 1u) != 0u) {
                landed = true;
                break;
            }
        }
        TEST_ASSERT_TRUE(landed);
    }
}

/* A full row clears, the rows above fall, and the score uses the old level. */
void test_single_line_clears_and_scores(void)
{
    tetris_state_t state;

    begin(&state, 3u);
    /* Leave exactly the two columns an O needs. */
    fill_row(&state, TETRIS_H - 1u, 0u, 6u, 1u);
    state.board[(TETRIS_H - 1u) * TETRIS_W + 9u] = 1u;
    state.type = TETRIS_O;
    state.rot = 0u;
    state.x = 7;
    state.y = 0;

    (void)tetris_hard_drop(&state);

    TEST_ASSERT_EQUAL_UINT32(1u, state.lines);
    TEST_ASSERT_EQUAL_UINT32(100u, state.score);
    TEST_ASSERT_EQUAL_UINT16(1u, state.level);
    TEST_ASSERT_EQUAL_UINT8(0u, state.board[(TETRIS_H - 1u) * TETRIS_W]);
    TEST_ASSERT_EQUAL_UINT8(0u, state.board[(TETRIS_H - 1u) * TETRIS_W + 9u]);
}

/* Two rows at once are worth 300 at level 1, not 200. */
void test_two_lines_score_300(void)
{
    tetris_state_t state;

    begin(&state, 3u);
    fill_row(&state, TETRIS_H - 1u, 0u, 6u, 1u);
    state.board[(TETRIS_H - 1u) * TETRIS_W + 9u] = 1u;
    fill_row(&state, TETRIS_H - 2u, 0u, 6u, 1u);
    state.board[(TETRIS_H - 2u) * TETRIS_W + 9u] = 1u;
    state.type = TETRIS_O;
    state.rot = 0u;
    state.x = 7;
    state.y = 0;

    (void)tetris_hard_drop(&state);

    TEST_ASSERT_EQUAL_UINT32(2u, state.lines);
    TEST_ASSERT_EQUAL_UINT32(300u, state.score);
}

/* Level follows every ten lines and speeds gravity up. */
void test_level_up_speeds_gravity(void)
{
    tetris_state_t state;

    begin(&state, 9u);
    TEST_ASSERT_EQUAL_UINT32(800u, tetris_gravity_ms(&state));

    state.lines = 9u;
    state.level = 1u;
    fill_row(&state, TETRIS_H - 1u, 0u, 6u, 1u);
    state.board[(TETRIS_H - 1u) * TETRIS_W + 9u] = 1u;
    state.type = TETRIS_O;
    state.rot = 0u;
    state.x = 7;
    state.y = 0;
    (void)tetris_hard_drop(&state);

    TEST_ASSERT_EQUAL_UINT32(10u, state.lines);
    TEST_ASSERT_EQUAL_UINT16(2u, state.level);
    TEST_ASSERT_EQUAL_UINT32(730u, tetris_gravity_ms(&state));
}

/* The clear that crosses level 2 is paid at level 1 (old-level decision). */
void test_level_boundary_uses_old_level(void)
{
    tetris_state_t state;

    begin(&state, 9u);
    state.lines = 9u;
    state.level = 1u;
    fill_row(&state, TETRIS_H - 1u, 0u, 6u, 1u);
    state.board[(TETRIS_H - 1u) * TETRIS_W + 9u] = 1u;
    state.type = TETRIS_O;
    state.rot = 0u;
    state.x = 7;
    state.y = 0;
    (void)tetris_hard_drop(&state);

    TEST_ASSERT_EQUAL_UINT16(2u, state.level);
    TEST_ASSERT_EQUAL_UINT32(100u, state.score);
}

/* Time below one interval does not move the piece; the rest is one step. */
void test_tick_fires_on_gravity_boundary(void)
{
    tetris_state_t state;
    uint8_t before;

    begin(&state, 11u);
    before = state.y;

    TEST_ASSERT_EQUAL_UINT(0u, tetris_tick(&state, 799u));
    TEST_ASSERT_EQUAL_UINT8(before, state.y);
    TEST_ASSERT_EQUAL_UINT(1u, tetris_tick(&state, 1u));
    TEST_ASSERT_EQUAL_UINT8((uint8_t)(before + 1u), state.y);
}

/* A game that is over ignores input and time. */
void test_game_over_ignores_input_and_time(void)
{
    tetris_state_t state;

    begin(&state, 5u);
    state.phase = TETRIS_DEAD;
    TEST_ASSERT_FALSE(tetris_move(&state, 1));
    TEST_ASSERT_FALSE(tetris_rotate(&state));
    TEST_ASSERT_FALSE(tetris_step_down(&state));
    TEST_ASSERT_EQUAL_UINT(0u, tetris_hard_drop(&state));
    TEST_ASSERT_EQUAL_UINT(0u, tetris_tick(&state, 10000u));
    TEST_ASSERT_FALSE(tetris_current_cells(&state, NULL));
}

/* A piece blocked above the well locks out of the board and ends the game. */
void test_locked_cell_above_board_ends_the_game(void)
{
    tetris_state_t state;

    begin(&state, 13u);
    /* O at y=-1 occupies rows -1 and 0; block row 0 so it locks immediately. */
    state.type = TETRIS_O;
    state.rot = 0u;
    state.x = 3;
    state.y = -1;
    state.board[3u] = 1u;
    state.board[4u] = 1u;

    (void)tetris_step_down(&state);

    TEST_ASSERT_TRUE(tetris_is_over(&state));
}

/* I at y=-1 occupies row 0; blocking row 0 makes spawn retry at y=0 (row 1). */
void test_spawn_retries_at_zero_when_above_is_blocked(void)
{
    tetris_state_t state;

    tetris_init(&state, 13u);
    /* Force the first draw to be I: fill the bag slot start() will read. */
    state.bag_pos = 0u;
    state.bag[0] = TETRIS_I;
    /* I's spawn cells are row 1, so at y=-1 they land in row 0. */
    fill_row(&state, 0u, 3u, 6u, 1u);

    TEST_ASSERT_TRUE(tetris_start(&state));
    TEST_ASSERT_EQUAL_INT(TETRIS_PLAYING, tetris_phase(&state));
    TEST_ASSERT_EQUAL_INT8(0, state.y);
}

/* A record must round-trip, including scores above the old 16-bit limit. */
void test_best_record_round_trips(void)
{
    uint8_t buf[TETRIS_BEST_BYTES];
    uint32_t best = 0u;
    const uint32_t values[] = { 0u, 1u, 65535u, 65536u, 0xFFFFFFFFu };
    unsigned i;

    for (i = 0u; i < (unsigned)(sizeof(values) / sizeof(values[0])); ++i) {
        TEST_ASSERT_EQUAL_UINT(TETRIS_BEST_BYTES,
                               tetris_best_serialize(values[i], buf,
                                                          sizeof(buf)));
        best = 0u;
        TEST_ASSERT_TRUE(tetris_best_parse(buf, sizeof(buf), &best));
        TEST_ASSERT_EQUAL_UINT32(values[i], best);
    }
    TEST_ASSERT_EQUAL_UINT(0u, tetris_best_serialize(0u, buf, 5u));
}

/* Bad magic, version, length or CRC must leave the caller's value alone. */
void test_best_record_rejects_corrupt_data(void)
{
    uint8_t good[TETRIS_BEST_BYTES];
    uint8_t bad[TETRIS_BEST_BYTES];
    uint32_t best = 77u;

    TEST_ASSERT_EQUAL_UINT(TETRIS_BEST_BYTES,
                           tetris_best_serialize(1234u, good,
                                                      sizeof(good)));
    TEST_ASSERT_FALSE(tetris_best_parse(good, sizeof(good) - 1u, &best));
    TEST_ASSERT_EQUAL_UINT32(77u, best);

    memcpy(bad, good, sizeof(bad));
    bad[0] = 0u;
    TEST_ASSERT_FALSE(tetris_best_parse(bad, sizeof(bad), &best));

    memcpy(bad, good, sizeof(bad));
    bad[2] = 2u;
    TEST_ASSERT_FALSE(tetris_best_parse(bad, sizeof(bad), &best));

    memcpy(bad, good, sizeof(bad));
    bad[5] ^= 0x01u;
    TEST_ASSERT_FALSE(tetris_best_parse(bad, sizeof(bad), &best));

    TEST_ASSERT_EQUAL_UINT32(77u, best);
    TEST_ASSERT_FALSE(tetris_best_parse(NULL, sizeof(good), &best));
    TEST_ASSERT_FALSE(tetris_best_parse(good, sizeof(good), NULL));
}

/* Same seed, same first pieces: a replay is a test, not a coincidence. */
void test_same_seed_produces_same_pieces(void)
{
    tetris_state_t a;
    tetris_state_t b;
    unsigned i;

    begin(&a, 2026u);
    begin(&b, 2026u);

    TEST_ASSERT_EQUAL_UINT8(a.type, b.type);
    TEST_ASSERT_EQUAL_UINT8(a.next, b.next);
    for (i = 0u; i < 20u; ++i) {
        (void)tetris_hard_drop(&a);
        (void)tetris_hard_drop(&b);
        TEST_ASSERT_EQUAL_UINT8(a.type, b.type);
        TEST_ASSERT_EQUAL_UINT8(a.next, b.next);
        TEST_ASSERT_EQUAL_UINT32(a.score, b.score);
        TEST_ASSERT_EQUAL_UINT32(a.lines, b.lines);
        if (tetris_is_over(&a) || tetris_is_over(&b)) {
            break;
        }
    }
}

/* Cells outside the board are empty, never a wrapped read. */
void test_cell_reports_out_of_range_as_empty(void)
{
    tetris_state_t state;

    begin(&state, 17u);
    TEST_ASSERT_EQUAL_UINT8(0u, tetris_cell(&state, TETRIS_W, 0u));
    TEST_ASSERT_EQUAL_UINT8(0u, tetris_cell(&state, 0u, TETRIS_H));
}

/* A 200-seed sweep: every piece stays legal through moves, turns and drops. */
void test_seeded_fuzz_keeps_pieces_legal(void)
{
    tetris_state_t state;
    unsigned seed;

    for (seed = 1u; seed <= 200u; ++seed) {
        unsigned turn;

        begin(&state, seed);
        for (turn = 0u; turn < 30u; ++turn) {
            int8_t cells[4][2];
            uint8_t next_before;
            unsigned i;
            unsigned j;

            if (tetris_is_over(&state)) {
                break;
            }
            next_before = state.next;
            for (i = 0u; i < 10u; ++i) {
                (void)tetris_move(&state,
                                       ((turn + i) & 1u) != 0u ? 1 : -1);
                (void)tetris_rotate(&state);
                if (tetris_current_cells(&state, cells)) {
                    for (j = 0u; j < 4u; ++j) {
                        TEST_ASSERT_TRUE(cells[j][0] >= 0);
                        TEST_ASSERT_TRUE(cells[j][0] < (int8_t)TETRIS_W);
                        TEST_ASSERT_TRUE(cells[j][1] < (int8_t)TETRIS_H);
                    }
                }
            }
            (void)tetris_hard_drop(&state);
            if (!tetris_is_over(&state)) {
                TEST_ASSERT_EQUAL_UINT8(next_before, state.type);
            }
            for (i = 0u; i < TETRIS_CELLS; ++i) {
                TEST_ASSERT_TRUE(state.board[i] <= 7u);
            }
        }
    }
}

/* Soft drop is a burst of gravity, not a hard drop: four rows per swipe, no
 * score bonus, and the piece stays under player control until it locks. */
void test_soft_drop_moves_up_to_four_rows(void)
{
    tetris_state_t state;
    int8_t before;
    unsigned moved;

    begin(&state, 21u);
    before = state.y;
    moved = tetris_soft_drop(&state, 4u);

    TEST_ASSERT_EQUAL_UINT(4u, moved);
    TEST_ASSERT_EQUAL_INT8((int8_t)(before + 4), state.y);
    TEST_ASSERT_EQUAL_INT(TETRIS_PLAYING, tetris_phase(&state));
}

/* Near the floor the burst stops at the lock and counts the locking row. */
void test_soft_drop_locks_when_the_piece_cannot_move(void)
{
    tetris_state_t state;
    unsigned moved;

    begin(&state, 22u);
    state.type = TETRIS_O;
    state.rot = 0u;
    state.x = 7;
    state.y = 17;
    moved = tetris_soft_drop(&state, 4u);

    TEST_ASSERT_EQUAL_UINT(2u, moved);
    TEST_ASSERT_TRUE(tetris_cell(&state, 7u, TETRIS_H - 1u) != 0u
                     || tetris_cell(&state, 8u, TETRIS_H - 1u) != 0u);
}

/* Outside PLAYING there is nothing to drop. */
void test_soft_drop_is_refused_outside_playing(void)
{
    tetris_state_t state;

    tetris_init(&state, 23u);
    TEST_ASSERT_EQUAL_UINT(0u, tetris_soft_drop(&state, 4u));
    TEST_ASSERT_EQUAL_UINT(0u, tetris_soft_drop(&state, 0u));
}

/* The UI calls these on bring-up failure; NULL is not a crash. */
void test_null_calls_are_safe(void)
{
    tetris_init(NULL, 1u);
    TEST_ASSERT_FALSE(tetris_start(NULL));
    TEST_ASSERT_FALSE(tetris_restart(NULL));
    TEST_ASSERT_EQUAL_INT(TETRIS_READY, tetris_phase(NULL));
    TEST_ASSERT_FALSE(tetris_move(NULL, 1));
    TEST_ASSERT_FALSE(tetris_rotate(NULL));
    TEST_ASSERT_FALSE(tetris_step_down(NULL));
    TEST_ASSERT_EQUAL_UINT(0u, tetris_soft_drop(NULL, 4u));
    TEST_ASSERT_EQUAL_UINT(0u, tetris_hard_drop(NULL));
    TEST_ASSERT_EQUAL_UINT(0u, tetris_tick(NULL, 1000u));
    TEST_ASSERT_EQUAL_UINT32(800u, tetris_gravity_ms(NULL));
    TEST_ASSERT_EQUAL_UINT8(0u, tetris_cell(NULL, 0u, 0u));
    TEST_ASSERT_FALSE(tetris_current_cells(NULL, NULL));
    TEST_ASSERT_FALSE(tetris_is_over(NULL));
    TEST_ASSERT_EQUAL_UINT(0u, tetris_best_serialize(0u, NULL, 0u));
    TEST_ASSERT_FALSE(tetris_best_parse(NULL, 0u, NULL));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_init_is_ready_and_empty);
    RUN_TEST(test_start_spawns_piece_in_play);
    RUN_TEST(test_restart_returns_to_ready_with_same_seed);
    RUN_TEST(test_start_is_refused_outside_ready);
    RUN_TEST(test_every_piece_keeps_four_cells_at_every_rotation);
    RUN_TEST(test_move_stops_at_the_walls);
    RUN_TEST(test_rotation_kicks_off_a_blocked_column);
    RUN_TEST(test_rotation_refuses_when_all_kicks_collide);
    RUN_TEST(test_step_down_walks_then_locks);
    RUN_TEST(test_soft_drop_moves_up_to_four_rows);
    RUN_TEST(test_soft_drop_locks_when_the_piece_cannot_move);
    RUN_TEST(test_soft_drop_is_refused_outside_playing);
    RUN_TEST(test_single_line_clears_and_scores);
    RUN_TEST(test_two_lines_score_300);
    RUN_TEST(test_level_up_speeds_gravity);
    RUN_TEST(test_level_boundary_uses_old_level);
    RUN_TEST(test_tick_fires_on_gravity_boundary);
    RUN_TEST(test_game_over_ignores_input_and_time);
    RUN_TEST(test_locked_cell_above_board_ends_the_game);
    RUN_TEST(test_spawn_retries_at_zero_when_above_is_blocked);
    RUN_TEST(test_best_record_round_trips);
    RUN_TEST(test_best_record_rejects_corrupt_data);
    RUN_TEST(test_same_seed_produces_same_pieces);
    RUN_TEST(test_cell_reports_out_of_range_as_empty);
    RUN_TEST(test_seeded_fuzz_keeps_pieces_legal);
    RUN_TEST(test_null_calls_are_safe);
    return UNITY_END();
}
