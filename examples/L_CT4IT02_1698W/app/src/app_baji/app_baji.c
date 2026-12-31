/**
 * @file app_baji.c
 * @brief The photo frame's row in the app table.
 *
 * The page itself is baji_photo_page.c; this file only holds what the menu
 * needs from the app: the descriptor and the long-press sync action.
 */
#include "app_baji.h"

#include "liot_log.h"
#include "lvgl.h"

/* Long press on the poster asks the phone for a sync. The menu has already
   filtered the "did the finger move / was this a reset" cases before calling
   this, so the action is just the request. */
static void app_baji_long_press(lv_event_t *event) {
  (void)event;
  liot_trace("[menu] baji long press sync");
  (void)baji_photo_request_sync();
}

static const app_desc_t g_app_baji_desc = {
    "baji",        "Photos",          LV_SYMBOL_IMAGE, 0xB7791F,
    NULL,          baji_photo_page_enter_async, app_baji_long_press, false,
    baji_photo_page_leave,
};

const app_desc_t *app_baji_desc(void) { return &g_app_baji_desc; }
