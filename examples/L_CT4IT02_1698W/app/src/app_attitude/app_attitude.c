/**
 * @file app_attitude.c
 * @brief The attitude app's row in the app table.
 */
#include "app_attitude.h"

static const app_desc_t g_app_attitude_desc = {
    "attitude", "Attitude", LV_SYMBOL_REFRESH, 0x2F855A,
    NULL, sc7a20h_page_enter_async, NULL, false, sc7a20h_page_stop,
};

const app_desc_t *app_attitude_desc(void) { return &g_app_attitude_desc; }
