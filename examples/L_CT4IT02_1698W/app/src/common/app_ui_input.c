/**
 * @file app_ui_input.c
 * @brief LVGL-event to ui_event_t bridge owned by the app shell.
 */
#include "app_ui_input.h"

#include "lvgl.h"

typedef struct {
    app_ui_input_cb_t cb;
} app_ui_input_bridge_t;

static void app_ui_input_bridge_event(lv_event_t *event) {
    lv_event_code_t code = lv_event_get_code(event);
    const app_ui_input_bridge_t *bridge =
        (const app_ui_input_bridge_t *)lv_event_get_user_data(event);
    lv_indev_t *indev = lv_indev_get_act();
    lv_point_t point = {0, 0};

    if (bridge == NULL || bridge->cb == NULL) return;
    if (indev != NULL) lv_indev_get_point(indev, &point);

    if (code == LV_EVENT_CLICKED) {
        bridge->cb(UI_EV_TAP, (int32_t)point.x, (int32_t)point.y);
        return;
    }
    if (code != LV_EVENT_GESTURE || indev == NULL) return;

    switch (lv_indev_get_gesture_dir(indev)) {
    case LV_DIR_LEFT:
        bridge->cb(UI_EV_SWIPE_LEFT, (int32_t)point.x, (int32_t)point.y);
        break;
    case LV_DIR_RIGHT:
        bridge->cb(UI_EV_SWIPE_RIGHT, (int32_t)point.x, (int32_t)point.y);
        break;
    case LV_DIR_BOTTOM:
        bridge->cb(UI_EV_SWIPE_DOWN, (int32_t)point.x, (int32_t)point.y);
        break;
    default:
        /* Up is the shell's back gesture, not a page-level event. */
        break;
    }
}

void app_ui_input_attach_bridge(lv_obj_t *screen, app_ui_input_cb_t cb) {
    /* The callback and its payload have to outlive the screen: one static bridge
     * per page. A page attaches once, on the screen it keeps for its lifetime.
     * Eight slots cover the self-drawn apps and multi-screen pages (including
     * the pomodoro settings screen); the count is still fixed at build time. */
    static app_ui_input_bridge_t bridges[8];
    static unsigned int used;

    if (screen == NULL || cb == NULL) return;
    if (used >= (unsigned int)(sizeof(bridges) / sizeof(bridges[0]))) return;

    bridges[used].cb = cb;
    lv_obj_add_event_cb(screen, app_ui_input_bridge_event, LV_EVENT_CLICKED,
                        &bridges[used]);
    lv_obj_add_event_cb(screen, app_ui_input_bridge_event, LV_EVENT_GESTURE,
                        &bridges[used]);
    ++used;
}
