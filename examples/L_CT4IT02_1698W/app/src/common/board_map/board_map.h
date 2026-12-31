#ifndef BOARD_MAP_H
#define BOARD_MAP_H

#include <stdbool.h>
#include <stdint.h>

#include "lvgl.h"

#include "board_map_config.h"
#include "board_map_core.h"

/** @brief The 9 hotspots, in the order of docs/board-map-menu-plan (section 4). */
extern const board_map_hotspot_t g_board_map_hotspots[];
extern const uint8_t g_board_map_hotspot_count;

/**
 * @brief Put the board map on screen.
 *
 * Builds the screen on first use (and again if the menu deleted it while an app
 * was on show). Returns false when even that allocation failed: the caller
 * falls back to the drawer rather than leaving the panel blank.
 */
bool board_map_show(void);

/** @brief The map screen, or NULL before the first successful board_map_show(). */
lv_obj_t *board_map_screen(void);

#endif
