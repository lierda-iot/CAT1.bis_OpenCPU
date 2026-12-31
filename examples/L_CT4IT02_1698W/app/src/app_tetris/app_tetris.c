/**
 * @file app_tetris.c
 * @brief The falling-block game's row in the app table.
 */
#include "app_tetris.h"

#include "tetris_ui.h"

static const app_desc_t g_app_tetris_desc = {
    "tetris", "Tetris", LV_SYMBOL_LIST, 0x4C51BF,
    NULL, tetris_page_enter_async, NULL, false,
};

const app_desc_t *app_tetris_desc(void) { return &g_app_tetris_desc; }
