#ifndef BOARD_MAP_CORE_H
#define BOARD_MAP_CORE_H

#include <stdbool.h>
#include <stdint.h>

/* Geometry limits come from docs/board-map-cursor-geometry-2026-12-11.md:
   PWR KEY is the largest outline (10 points), the power group the widest
   hotspot (6 members). */
#define BOARD_MAP_MAX_POINTS 10
#define BOARD_MAP_MAX_MEMBERS 6
#define BOARD_MAP_MAX_TOTAL_MEMBERS 18

/* Touches outside the visible glass are noise: the panel is a 360 circle and
   the four corners have no UI behind them. */
#define BOARD_MAP_TOUCH_RADIUS 178

typedef struct {
  int16_t x0, y0, x1, y1; /* half-open box, 360 screen coordinates */
} board_map_rect_t;

typedef struct {
  uint8_t count;                          /* 3..BOARD_MAP_MAX_POINTS */
  int16_t pt[BOARD_MAP_MAX_POINTS][2];    /* clockwise, already clipped to r<=174 */
} board_map_poly_t;

typedef struct {
  const char *id;        /* stable id, e.g. "gnss" */
  const char *title;     /* short name drawn in the readout card */
  const char *subtitle;  /* what a tap does, or the member list */
  const char *launch_id; /* app_menu_launch() id; NULL = readout only */
  uint8_t member_count;
  board_map_rect_t hit[BOARD_MAP_MAX_MEMBERS];
  board_map_poly_t poly[BOARD_MAP_MAX_MEMBERS];
} board_map_hotspot_t;

typedef struct {
  uint8_t hotspot; /* index into the hotspot table */
  board_map_rect_t box;
} board_map_hitbox_t;

/** @brief Next index with wrap-around; count 0 is treated as 0. */
uint8_t board_map_next(uint8_t index, uint8_t count);

/** @brief True when (x,y) is inside the touch circle (r <= 178). */
bool board_map_in_touch_circle(int16_t x, int16_t y);

/**
 * @brief Grow the side of the box that faces the screen centre.
 *
 * Single-member hotspots such as flash/gnss/gsensor are only 21-30 px tall.
 * The plan allows up to 8 px of growth toward the centre so a finger can land
 * on them without stealing touches from a neighbour.
 */
void board_map_hit_expand(board_map_rect_t *box, int16_t cx, int16_t cy,
                          int16_t min_side);

/** @brief Flatten every member into one hit table. */
void board_map_build_hitboxes(const board_map_hotspot_t *table, uint8_t count,
                              board_map_hitbox_t out[], uint8_t *n_out);

/** @brief Hotspot index under (x,y), or -1. Points outside r<=178 return -1. */
int board_map_hit(const board_map_hitbox_t *boxes, uint8_t n, int16_t x,
                  int16_t y);

/* PWR KEY doubles as a cursor key on the home surface: a short press steps to
   the next hotspot, and a press held to the shutdown threshold is left to the
   base package. The map must not take the key over (the pwrkey callback is a
   single slot and the home surface would lose long-press shutdown), so the level
   is sampled instead. Two equal samples at the page's 30 ms period debounce it. */
#define BOARD_MAP_KEY_DEBOUNCE 2u

typedef struct {
  uint8_t samples;     /* consecutive samples of the raw level */
  uint8_t down;        /* debounced level: 1 while pressed */
  uint8_t long_reported;
  uint32_t pressed_at; /* tick when the debounced press began */
  uint32_t long_ms;    /* threshold owned by liot_pwrkey_shutdown_time_set() */
} board_map_key_t;

typedef enum {
  BOARD_MAP_KEY_IDLE = 0,
  BOARD_MAP_KEY_SHORT, /* released before long_ms: step the cursor once */
  BOARD_MAP_KEY_LONG   /* held past long_ms: the shutdown path owns it */
} board_map_key_event_e;

/** @brief Start (or restart) sampling; long_ms is the page's shutdown threshold. */
void board_map_key_reset(board_map_key_t *key, uint32_t long_ms);

/**
 * @brief Feed one 30 ms sample and report what the press turned out to be.
 *
 * `down` is the raw level (true = pressed) and `now_ms` an lv_tick_get() value.
 * SHORT is reported once, on the release that happens before long_ms; LONG is
 * reported once per press, and the release that follows it reports nothing.
 */
board_map_key_event_e board_map_key_feed(board_map_key_t *key, bool down,
                                         uint32_t now_ms);

#endif
