/**
 * @file app_mp3.c
 * @brief The MP3 player's row in the app table.
 */
#include "app_mp3.h"

static const app_desc_t g_app_mp3_desc = {
    "mp3", "Music", LV_SYMBOL_AUDIO, 0x9B2C2C,
    NULL, mp3_page_enter_async, NULL, false, mp3_page_leave,
};

const app_desc_t *app_mp3_desc(void) { return &g_app_mp3_desc; }
