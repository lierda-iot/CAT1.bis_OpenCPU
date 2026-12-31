/*
 * tetris_core.h - pure logic for a 10x20 falling-block game.
 *
 * What the page does: pieces fall,
 * left/right move them, rotate turns them, a full row clears and the score
 * climbs until the stack reaches the top. No LVGL, no clock and no random
 * source live here: the caller supplies elapsed milliseconds and a seed, which
 * makes a whole game reproducible in a host test.
 *
 * The board is one byte per cell: 0 = empty, 1..7 = piece type. The active
 * piece is not written into the board until it locks, so "did the piece move"
 * and "is this cell free" stay separate questions.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#ifndef TETRIS_CORE_H
#define TETRIS_CORE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define TETRIS_W               (10u)
#define TETRIS_H               (20u)
#define TETRIS_CELLS           (TETRIS_W * TETRIS_H)
#define TETRIS_TYPES           (7u)

/* Piece types. The order is the order the bag draws them in, which keeps a
 * seeded game reproducible across builds. */
typedef enum {
    TETRIS_I = 1,
    TETRIS_O = 2,
    TETRIS_T = 3,
    TETRIS_S = 4,
    TETRIS_Z = 5,
    TETRIS_J = 6,
    TETRIS_L = 7
} tetris_type_t;

/* READY is the start screen: board empty, no piece, input starts a game.
 * PLAYING is the only phase that accepts moves. DEAD shows the result; the next
 * input returns to READY (it does not start a new game by itself). */
typedef enum {
    TETRIS_READY = 0,
    TETRIS_PLAYING = 1,
    TETRIS_DEAD = 2
} tetris_phase_t;

#define TETRIS_BEST_BYTES      (12u)

typedef struct {
    uint8_t board[TETRIS_CELLS];
    uint8_t type;               /* active piece, TETRIS_I..L */
    uint8_t next;               /* the piece after this one */
    uint8_t rot;                /* 0..3 */
    int8_t x;                   /* left edge of the 4x4 mask */
    int8_t y;                   /* top edge of the 4x4 mask; -1 = above board */
    uint32_t score;
    uint32_t lines;
    uint16_t level;
    uint32_t rng;               /* xorshift state */
    uint32_t accum_ms;          /* gravity accumulator */
    uint32_t seed;              /* restart replays the same seed */
    uint8_t bag[TETRIS_TYPES]; /* 7-bag: every type once per bag */
    uint8_t bag_pos;            /* 0..6, next slot to draw */
    uint8_t phase;              /* tetris_phase_t */
} tetris_state_t;

/* Reset to READY: empty board, zero score, no active piece. The seed is kept
 * for a later restart. Safe on NULL. */
void tetris_init(tetris_state_t *state, uint32_t seed);

/* READY -> PLAYING: draw the first piece and start gravity. Returns false when
 * the state is not READY or the spawn is already blocked (then the state is
 * DEAD). */
bool tetris_start(tetris_state_t *state);

/* DEAD -> READY, keeping the seed. Returns false when not DEAD. */
bool tetris_restart(tetris_state_t *state);

/* Current phase; NULL reads as READY. */
tetris_phase_t tetris_phase(const tetris_state_t *state);

/* Left/right by one cell. Returns true when the piece actually moved. */
bool tetris_move(tetris_state_t *state, int direction);

/* Rotate clockwise. A rotation that would collide (or leave the board) is
 * refused, so the piece never disappears into a wall. */
bool tetris_rotate(tetris_state_t *state);

/* Drop one row, or lock in place when the row below is blocked. Returns true
 * when the board or the piece changed. */
bool tetris_step_down(tetris_state_t *state);

/* Soft drop: consume up to max_rows gravity steps immediately. Stops when the
 * piece locks or the game ends. Returns the rows actually moved (the locking
 * row counts as one). */
unsigned tetris_soft_drop(tetris_state_t *state, unsigned max_rows);

/* Drop to the lowest legal row and lock immediately. Returns the rows fallen. */
unsigned tetris_hard_drop(tetris_state_t *state);

/* Add elapsed time; gravity fires when the accumulator reaches the interval.
 * A game that is over ignores time. Returns the number of rows it fell. */
unsigned tetris_tick(tetris_state_t *state, uint32_t elapsed_ms);

/* Gravity interval for the current level, in milliseconds. */
uint32_t tetris_gravity_ms(const tetris_state_t *state);

/* The cell to draw at (x,y): the locked board with the active piece laid over
 * it. Out-of-range returns 0. */
uint8_t tetris_cell(const tetris_state_t *state, unsigned x,
                         unsigned y);

/* The four-bit row mask of a piece at a rotation, for the "next" preview.
 * Unknown types return 0. */
uint16_t tetris_mask(uint8_t type, uint8_t rotation);

/* The four cells of the active piece in absolute coordinates, for tests and for
 * pages that want a hit test. Returns false outside PLAYING. */
bool tetris_current_cells(const tetris_state_t *state,
                               int8_t out[4][2]);

/* True only in DEAD. Kept as a named predicate because most callers ask that
 * question rather than the three-way phase. */
bool tetris_is_over(const tetris_state_t *state);

/* Serialize the best score into TETRIS_BEST_BYTES (magic, version, u32
 * little-endian, three reserved zero bytes, CRC8). Returns the byte count, or 0
 * for a NULL/short buffer. */
unsigned tetris_best_serialize(uint32_t best, uint8_t *buf, unsigned cap);

/* Parse a record from tetris_best_serialize(). A wrong length, magic,
 * version or CRC leaves *best untouched and returns false; a valid record may
 * carry any uint32 score. */
bool tetris_best_parse(const uint8_t *buf, unsigned len, uint32_t *best);

#ifdef __cplusplus
}
#endif

#endif /* TETRIS_CORE_H */
