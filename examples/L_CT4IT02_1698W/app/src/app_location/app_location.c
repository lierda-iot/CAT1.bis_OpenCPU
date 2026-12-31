/**
 * @file app_location.c
 * @brief The location app's row in the app table.
 */
#include "app_location.h"

static const app_desc_t g_app_location_desc = {
    "location", "Location", LV_SYMBOL_GPS, 0xC05621,
    NULL, location_page_enter_async, NULL, false, location_page_stop,
};

const app_desc_t *app_location_desc(void) { return &g_app_location_desc; }
