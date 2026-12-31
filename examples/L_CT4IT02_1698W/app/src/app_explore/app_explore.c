/**
 * @file app_explore.c
 * @brief The Explore row in the app table.
 *
 * The page lives in explore_page.c; this file only exposes the descriptor to
 * the menu, following the one-app-one-directory rule.
 */
#include "app_explore.h"

#include "explore_page.h"

static const app_desc_t g_app_explore_desc = {
    "explore", "Explore", LV_SYMBOL_GPS, 0x7A5AC8,
    NULL, explore_page_enter_async, NULL, false, explore_page_leave,
};

const app_desc_t *app_explore_desc(void) { return &g_app_explore_desc; }
