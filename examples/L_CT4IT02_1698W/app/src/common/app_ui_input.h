/**
 * @file app_ui_input.h
 * @brief App-only bridge from the shell's LVGL input events to page events.
 *
 * The app shell owns the panel and its single LVGL pointer device. Pages inside
 * the shell must not register another touch device; this bridge only translates
 * the CLICKED/GESTURE events that device already produces into the small
 * page-level event vocabulary. Demo images keep their own ui_touch/ui_swipe
 * input path.
 */
#ifndef APP_UI_INPUT_H
#define APP_UI_INPUT_H

#include "lvgl.h"

#include "ui_event.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*app_ui_input_cb_t)(ui_event_t ev, int32_t x, int32_t y);

/**
 * @brief Call @p cb with the page's event stream, sourced from LVGL events.
 *
 * Attach to the page's own screen object. Clicks on a child bubble up to it, so
 * a button keeps its own handler first.
 */
void app_ui_input_attach_bridge(lv_obj_t *screen, app_ui_input_cb_t cb);

#ifdef __cplusplus
}
#endif

#endif /* APP_UI_INPUT_H */
