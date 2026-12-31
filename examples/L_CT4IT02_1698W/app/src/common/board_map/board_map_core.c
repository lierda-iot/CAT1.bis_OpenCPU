#include <stddef.h>

#include "board_map_core.h"

#define BOARD_MAP_CENTRE_X 180
#define BOARD_MAP_CENTRE_Y 180
#define BOARD_MAP_EDGE_GROW 8

uint8_t board_map_next(uint8_t index, uint8_t count) {
  if (count == 0u) return 0u;
  return (uint8_t)((index + 1u) % count);
}

bool board_map_in_touch_circle(int16_t x, int16_t y) {
  int32_t dx = (int32_t)x - BOARD_MAP_CENTRE_X;
  int32_t dy = (int32_t)y - BOARD_MAP_CENTRE_Y;

  return (dx * dx + dy * dy) <=
         ((int32_t)BOARD_MAP_TOUCH_RADIUS * BOARD_MAP_TOUCH_RADIUS);
}

void board_map_hit_expand(board_map_rect_t *box, int16_t cx, int16_t cy,
                          int16_t min_side) {
  int16_t need;

  if (box == NULL) return;

  if ((box->x1 - box->x0) < min_side) {
    need = (int16_t)(min_side - (box->x1 - box->x0));
    if (need > BOARD_MAP_EDGE_GROW) need = BOARD_MAP_EDGE_GROW;
    if (((box->x0 + box->x1) / 2) < cx) {
      box->x1 = (int16_t)(box->x1 + need);
    } else {
      box->x0 = (int16_t)(box->x0 - need);
    }
  }

  if ((box->y1 - box->y0) < min_side) {
    need = (int16_t)(min_side - (box->y1 - box->y0));
    if (need > BOARD_MAP_EDGE_GROW) need = BOARD_MAP_EDGE_GROW;
    if (((box->y0 + box->y1) / 2) < cy) {
      box->y1 = (int16_t)(box->y1 + need);
    } else {
      box->y0 = (int16_t)(box->y0 - need);
    }
  }
}

void board_map_build_hitboxes(const board_map_hotspot_t *table, uint8_t count,
                              board_map_hitbox_t out[], uint8_t *n_out) {
  uint8_t h;
  uint8_t m;
  uint8_t n = 0u;

  if (n_out != NULL) *n_out = 0u;
  if (table == NULL || out == NULL || n_out == NULL) return;

  for (h = 0; h < count; ++h) {
    for (m = 0; m < table[h].member_count; ++m) {
      if (n >= BOARD_MAP_MAX_TOTAL_MEMBERS) {
        *n_out = n;
        return;
      }
      out[n].hotspot = h;
      out[n].box = table[h].hit[m];
      board_map_hit_expand(&out[n].box, BOARD_MAP_CENTRE_X,
                           BOARD_MAP_CENTRE_Y, 36);
      ++n;
    }
  }

  *n_out = n;
}

int board_map_hit(const board_map_hitbox_t *boxes, uint8_t n, int16_t x,
                  int16_t y) {
  uint8_t i;

  if (boxes == NULL) return -1;
  if (!board_map_in_touch_circle(x, y)) return -1;

  for (i = 0; i < n; ++i) {
    if (x >= boxes[i].box.x0 && x < boxes[i].box.x1 &&
        y >= boxes[i].box.y0 && y < boxes[i].box.y1) {
      return (int)boxes[i].hotspot;
    }
  }

  return -1;
}

void board_map_key_reset(board_map_key_t *key, uint32_t long_ms) {
  if (key == NULL) return;

  key->samples = 0u;
  key->down = 0u;
  key->long_reported = 0u;
  key->pressed_at = 0u;
  key->long_ms = long_ms;
}

board_map_key_event_e board_map_key_feed(board_map_key_t *key, bool down,
                                         uint32_t now_ms) {
  uint8_t level;

  if (key == NULL) return BOARD_MAP_KEY_IDLE;

  level = down ? 1u : 0u;

  if (level == key->down) {
    key->samples = 0u;
  } else if (++key->samples < BOARD_MAP_KEY_DEBOUNCE) {
    return BOARD_MAP_KEY_IDLE;
  } else {
    key->samples = 0u;
    key->down = level;
    if (level != 0u) {
      key->pressed_at = now_ms;
      key->long_reported = 0u;
    } else if (key->long_reported == 0u &&
               (uint32_t)(now_ms - key->pressed_at) < key->long_ms) {
      return BOARD_MAP_KEY_SHORT;
    }
  }

  if (key->down != 0u && key->long_reported == 0u &&
      (uint32_t)(now_ms - key->pressed_at) >= key->long_ms) {
    key->long_reported = 1u;
    return BOARD_MAP_KEY_LONG;
  }

  return BOARD_MAP_KEY_IDLE;
}
