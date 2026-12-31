/**
 * @file app_pomodoro.c
 * @brief The Pomodoro timer's row in the app table.
 */
#include "app_pomodoro.h"

#include "pomodoro_ui.h"

static const app_desc_t g_app_pomodoro_desc = {
    "pomodoro", "Pomodoro", LV_SYMBOL_LOOP, 0xDD6B20,
    NULL, pomodoro_page_enter_async, NULL, false, pomodoro_page_leave,
};

const app_desc_t *app_pomodoro_desc(void) { return &g_app_pomodoro_desc; }
