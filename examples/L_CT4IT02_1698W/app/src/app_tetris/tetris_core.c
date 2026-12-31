/*
 * tetris_core.c - falling-block rules, seeded and panel-free.
 *
 * See tetris_core.h for the contract. The implementation keeps two things
 * apart on purpose: the locked board and the active piece. A dropped piece is
 * copied into the board only when it locks, so a rotation or a move can be
 * rejected without leaving a ghost behind.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#include "tetris_core.h"

#include <string.h>

/* Spawn masks, 4x4, bit (row * 4 + col) with (0,0) at the top-left. Only the
 * spawn rotation is stored; the other three are rotated at run time, which is
 * one table instead of 28 hand-copied shapes. */
static const uint16_t g_tetris_spawn[TETRIS_TYPES + 1u] = {
    0u,      /* index 0 unused: types start at 1 */
    0x00F0u, /* I: row 1, four cells */
    0x0033u, /* O: rows 0-1, two cells each */
    0x0072u, /* T */
    0x003Cu, /* S */
    0x0063u, /* Z */
    0x0071u, /* J */
    0x0074u  /* L */
};

/* Horizontal kick offsets, tried in order when a rotation collides at the
 * current column. This is the same simplified set the reference uses: no SRS
 * vertical/floor kicks, only a nudge left or right. */
static const int8_t g_tetris_kick[5] = { 0, -1, 1, -2, 2 };

static uint32_t tetris_rand(tetris_state_t *state)
{
    uint32_t x = state->rng;

    /* xorshift32: deterministic, no libc dependency, good enough for a bag. */
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    state->rng = (x == 0u) ? 0x12345678u : x;
    return state->rng;
}

static void tetris_refill_bag(tetris_state_t *state)
{
    unsigned i;

    for (i = 0u; i < TETRIS_TYPES; ++i) {
        state->bag[i] = (uint8_t)(TETRIS_I + i);
    }
    for (i = TETRIS_TYPES; i > 1u; --i) {
        unsigned j = (unsigned)(tetris_rand(state) % i);
        uint8_t tmp = state->bag[i - 1u];

        state->bag[i - 1u] = state->bag[j];
        state->bag[j] = tmp;
    }
    state->bag_pos = 0u;
}

static uint8_t tetris_draw(tetris_state_t *state)
{
    if (state->bag_pos >= TETRIS_TYPES) {
        tetris_refill_bag(state);
    }
    return state->bag[state->bag_pos++];
}

uint16_t tetris_mask(uint8_t type, uint8_t rotation)
{
    uint16_t mask;
    unsigned turn;
    unsigned r;
    unsigned c;

    if ((type < TETRIS_I) || (type > TETRIS_L)) {
        return 0u;
    }

    /* O is a 2x2 square: rotating the 4x4 mask would walk it across the grid,
     * which looks like a teleport on screen. Its four rotations are identical. */
    if (type == TETRIS_O) {
        return g_tetris_spawn[TETRIS_O];
    }

    mask = g_tetris_spawn[type];
    for (turn = 0u; turn < (rotation % 4u); ++turn) {
        uint16_t rotated = 0u;

        /* Clockwise: new(row, col) = old(3 - col, row). */
        for (r = 0u; r < 4u; ++r) {
            for (c = 0u; c < 4u; ++c) {
                unsigned src = (3u - c) * 4u + r;

                if ((mask & (uint16_t)(1u << src)) != 0u) {
                    rotated |= (uint16_t)(1u << (r * 4u + c));
                }
            }
        }
        mask = rotated;
    }
    return mask;
}

static bool tetris_fits(const tetris_state_t *state, uint16_t mask,
                        int x, int y)
{
    unsigned r;
    unsigned c;

    for (r = 0u; r < 4u; ++r) {
        for (c = 0u; c < 4u; ++c) {
            int cx;
            int cy;

            if ((mask & (uint16_t)(1u << (r * 4u + c))) == 0u) {
                continue;
            }
            cx = x + (int)c;
            cy = y + (int)r;
            if ((cx < 0) || (cx >= (int)TETRIS_W)
                || (cy >= (int)TETRIS_H)) {
                return false;
            }
            if ((cy >= 0)
                && (state->board[(unsigned)cy * TETRIS_W + (unsigned)cx]
                    != 0u)) {
                return false;
            }
        }
    }
    return true;
}

static void tetris_clear_lines(tetris_state_t *state, unsigned *cleared)
{
    int y = (int)TETRIS_H - 1;

    *cleared = 0u;
    while (y >= 0) {
        const uint8_t *row = &state->board[(unsigned)y * TETRIS_W];
        bool full = true;
        unsigned x;

        for (x = 0u; x < TETRIS_W; ++x) {
            if (row[x] == 0u) {
                full = false;
                break;
            }
        }
        if (!full) {
            --y;
            continue;
        }

        /* Move every row above down by one and leave the top row empty. The
         * same y is checked again because the row that just fell into it may
         * also be full. */
        if (y > 0) {
            memmove(&state->board[TETRIS_W],
                    &state->board[0],
                    (size_t)y * TETRIS_W);
        }
        memset(&state->board[0], 0, TETRIS_W);
        ++(*cleared);
        ++state->lines;
    }
}

static bool tetris_spawn(tetris_state_t *state)
{
    state->type = state->next;
    state->next = tetris_draw(state);
    state->rot = 0u;
    state->x = 3;
    state->y = -1;

    if (tetris_fits(state, tetris_mask(state->type, 0u), state->x,
                    state->y)) {
        return true;
    }
    /* The reference spawns one row above the well and retries at row 0; a
     * piece that is blocked both above and at the entry row ends the game. */
    state->y = 0;
    return tetris_fits(state, tetris_mask(state->type, 0u), state->x,
                       state->y);
}

static void tetris_lock(tetris_state_t *state)
{
    static const uint32_t k_score[5] = { 0u, 100u, 300u, 500u, 800u };
    uint16_t mask = tetris_mask(state->type, state->rot);
    unsigned cleared = 0u;
    bool above = false;
    unsigned r;
    unsigned c;

    for (r = 0u; r < 4u; ++r) {
        for (c = 0u; c < 4u; ++c) {
            int cx;
            int cy;

            if ((mask & (uint16_t)(1u << (r * 4u + c))) == 0u) {
                continue;
            }
            cx = (int)state->x + (int)c;
            cy = (int)state->y + (int)r;
            if (cy < 0) {
                /* A locked cell that never entered the well is the second
                 * top-out condition: the stack has reached the spawn area. */
                above = true;
                continue;
            }
            if ((cx >= 0) && (cx < (int)TETRIS_W)
                && (cy < (int)TETRIS_H)) {
                state->board[(unsigned)cy * TETRIS_W + (unsigned)cx]
                    = state->type;
            }
        }
    }

    tetris_clear_lines(state, &cleared);
    if (cleared > 4u) {
        cleared = 4u;
    }
    /* The score table is multiplied by the level *before* the clear, so the
     * line that crosses a 10-line boundary is still paid at the old rate. The
     * reference does the opposite; this is a deliberate product choice, pinned
     * by test_level_boundary_uses_old_level. */
    state->score += k_score[cleared] * (uint32_t)state->level;
    state->level = (uint16_t)(1u + (state->lines / 10u));
    if (state->level > 99u) {
        state->level = 99u;
    }
    state->accum_ms = 0u;

    if (above) {
        state->phase = TETRIS_DEAD;
        return;
    }
    if (!tetris_spawn(state)) {
        state->phase = TETRIS_DEAD;
    }
}

void tetris_init(tetris_state_t *state, uint32_t seed)
{
    if (state == NULL) {
        return;
    }
    memset(state, 0, sizeof(*state));
    state->rng = (seed == 0u) ? 0x9E3779B9u : seed;
    state->seed = state->rng;
    state->level = 1u;
    /* Force the first draw to refill the bag; no piece exists in READY. */
    state->bag_pos = TETRIS_TYPES;
    state->phase = TETRIS_READY;
}

bool tetris_start(tetris_state_t *state)
{
    if ((state == NULL) || (state->phase != TETRIS_READY)) {
        return false;
    }
    state->next = tetris_draw(state);
    if (!tetris_spawn(state)) {
        state->phase = TETRIS_DEAD;
        return false;
    }
    state->phase = TETRIS_PLAYING;
    state->accum_ms = 0u;
    return true;
}

bool tetris_restart(tetris_state_t *state)
{
    uint32_t seed;

    if ((state == NULL) || (state->phase != TETRIS_DEAD)) {
        return false;
    }
    seed = state->seed;
    tetris_init(state, seed);
    return true;
}

tetris_phase_t tetris_phase(const tetris_state_t *state)
{
    if (state == NULL) {
        return TETRIS_READY;
    }
    return (tetris_phase_t)state->phase;
}

bool tetris_move(tetris_state_t *state, int direction)
{
    int target;

    if ((state == NULL) || (state->phase != TETRIS_PLAYING)
        || (direction == 0)) {
        return false;
    }
    target = (int)state->x + ((direction < 0) ? -1 : 1);
    if (!tetris_fits(state, tetris_mask(state->type, state->rot), target,
                     state->y)) {
        return false;
    }
    state->x = (int8_t)target;
    return true;
}

bool tetris_rotate(tetris_state_t *state)
{
    uint8_t next_rot;
    unsigned i;

    if ((state == NULL) || (state->phase != TETRIS_PLAYING)) {
        return false;
    }
    next_rot = (uint8_t)((state->rot + 1u) % 4u);
    for (i = 0u; i < 5u; ++i) {
        int target_x = (int)state->x + (int)g_tetris_kick[i];

        if (tetris_fits(state, tetris_mask(state->type, next_rot),
                        target_x, state->y)) {
            state->x = (int8_t)target_x;
            state->rot = next_rot;
            return true;
        }
    }
    return false;
}

bool tetris_step_down(tetris_state_t *state)
{
    if ((state == NULL) || (state->phase != TETRIS_PLAYING)) {
        return false;
    }
    if (tetris_fits(state, tetris_mask(state->type, state->rot), state->x,
                    (int)state->y + 1)) {
        state->y = (int8_t)(state->y + 1);
        return true;
    }
    tetris_lock(state);
    return true;
}

unsigned tetris_soft_drop(tetris_state_t *state, unsigned max_rows)
{
    unsigned moved = 0u;

    if ((state == NULL) || (state->phase != TETRIS_PLAYING)) {
        return 0u;
    }
    while (moved < max_rows) {
        if (tetris_fits(state, tetris_mask(state->type, state->rot),
                        state->x, (int)state->y + 1)) {
            state->y = (int8_t)(state->y + 1);
            ++moved;
            continue;
        }
        tetris_lock(state);
        ++moved;
        break;
    }
    return moved;
}

unsigned tetris_hard_drop(tetris_state_t *state)
{
    unsigned fallen = 0u;

    if ((state == NULL) || (state->phase != TETRIS_PLAYING)) {
        return 0u;
    }
    while (tetris_fits(state, tetris_mask(state->type, state->rot),
                       state->x, (int)state->y + 1)) {
        state->y = (int8_t)(state->y + 1);
        ++fallen;
    }
    tetris_lock(state);
    return fallen;
}

uint32_t tetris_gravity_ms(const tetris_state_t *state)
{
    uint32_t level;
    int32_t interval;

    if (state == NULL) {
        return 800u;
    }
    level = (state->level == 0u) ? 1u : state->level;
    /* 800 ms at level 1, 70 ms faster per level, never below 120 ms. */
    interval = 800 - ((int32_t)level - 1) * 70;
    if (interval < 120) {
        interval = 120;
    }
    return (uint32_t)interval;
}

unsigned tetris_tick(tetris_state_t *state, uint32_t elapsed_ms)
{
    unsigned fallen = 0u;
    uint32_t interval;
    uint32_t guard = 0u;

    if ((state == NULL) || (state->phase != TETRIS_PLAYING)) {
        return 0u;
    }

    interval = tetris_gravity_ms(state);
    state->accum_ms += elapsed_ms;

    while ((state->accum_ms >= interval)
           && (state->phase == TETRIS_PLAYING)) {
        state->accum_ms -= interval;
        (void)tetris_step_down(state);
        ++fallen;
        interval = tetris_gravity_ms(state);

        /* A pathological elapsed value must not spin the page thread. */
        if (++guard > 1000u) {
            state->accum_ms = 0u;
            break;
        }
    }
    return fallen;
}

uint8_t tetris_cell(const tetris_state_t *state, unsigned x,
                         unsigned y)
{
    uint16_t mask;
    unsigned r;
    unsigned c;

    if ((state == NULL) || (x >= TETRIS_W) || (y >= TETRIS_H)) {
        return 0u;
    }
    if ((state->phase == TETRIS_PLAYING)
        && (state->type >= TETRIS_I)
        && (state->type <= TETRIS_L)) {
        mask = tetris_mask(state->type, state->rot);
        for (r = 0u; r < 4u; ++r) {
            for (c = 0u; c < 4u; ++c) {
                if ((mask & (uint16_t)(1u << (r * 4u + c))) == 0u) {
                    continue;
                }
                if (((unsigned)((int)state->x + (int)c) == x)
                    && ((unsigned)((int)state->y + (int)r) == y)) {
                    return state->type;
                }
            }
        }
    }
    return state->board[y * TETRIS_W + x];
}

bool tetris_current_cells(const tetris_state_t *state,
                               int8_t out[4][2])
{
    uint16_t mask;
    unsigned used = 0u;
    unsigned r;
    unsigned c;

    if ((state == NULL) || (out == NULL)
        || (state->phase != TETRIS_PLAYING)) {
        return false;
    }
    mask = tetris_mask(state->type, state->rot);
    for (r = 0u; r < 4u; ++r) {
        for (c = 0u; c < 4u; ++c) {
            if ((mask & (uint16_t)(1u << (r * 4u + c))) == 0u) {
                continue;
            }
            out[used][0] = (int8_t)((int)state->x + (int)c);
            out[used][1] = (int8_t)((int)state->y + (int)r);
            ++used;
        }
    }
    return used == 4u;
}

bool tetris_is_over(const tetris_state_t *state)
{
    return (state != NULL) && (state->phase == TETRIS_DEAD);
}

static unsigned char tetris_crc8(const uint8_t *data, unsigned len)
{
    uint8_t crc = 0u;
    unsigned i;
    unsigned bit;

    for (i = 0u; i < len; ++i) {
        crc ^= data[i];
        for (bit = 0u; bit < 8u; ++bit) {
            if ((crc & 0x80u) != 0u) {
                crc = (uint8_t)((uint8_t)(crc << 1) ^ 0x07u);
            } else {
                crc = (uint8_t)(crc << 1);
            }
        }
    }
    return crc;
}

unsigned tetris_best_serialize(uint32_t best, uint8_t *buf, unsigned cap)
{
    unsigned i;

    if ((buf == NULL) || (cap < TETRIS_BEST_BYTES)) {
        return 0u;
    }
    buf[0] = 0x54u;                        /* 'T' */
    buf[1] = 0x58u;                        /* 'X' */
    buf[2] = 1u;                           /* version */
    buf[3] = (uint8_t)(best & 0xFFu);
    buf[4] = (uint8_t)((best >> 8) & 0xFFu);
    buf[5] = (uint8_t)((best >> 16) & 0xFFu);
    buf[6] = (uint8_t)((best >> 24) & 0xFFu);
    for (i = 7u; i < 11u; ++i) {
        buf[i] = 0u;                       /* reserved, must be zero */
    }
    buf[11] = tetris_crc8(buf, 11u);
    return TETRIS_BEST_BYTES;
}

bool tetris_best_parse(const uint8_t *buf, unsigned len, uint32_t *best)
{
    uint32_t value;

    if ((buf == NULL) || (best == NULL) || (len != TETRIS_BEST_BYTES)) {
        return false;
    }
    if ((buf[0] != 0x54u) || (buf[1] != 0x58u) || (buf[2] != 1u)) {
        return false;
    }
    if (buf[11] != tetris_crc8(buf, 11u)) {
        return false;
    }
    value = (uint32_t)buf[3] | ((uint32_t)buf[4] << 8)
            | ((uint32_t)buf[5] << 16) | ((uint32_t)buf[6] << 24);
    *best = value;
    return true;
}
