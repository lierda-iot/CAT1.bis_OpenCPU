#ifndef BOARD_MAP_PAGE_H
#define BOARD_MAP_PAGE_H

#include <stdbool.h>

#include "lvgl.h"

/** @brief Build the map screen once; true when it exists afterwards. */
bool board_map_page_create(void);

/** @brief Current screen, or NULL when never built / already deleted. */
lv_obj_t *board_map_page_screen(void);

#endif
