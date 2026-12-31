/**
 * @file location_page.c
 * @brief The product's Location page: widgets, timers, what the user sees.
 *
 * Split out of demo/src/demo_location/demo_location.c together with the service
 * (app/src/services/location/location_service.c). The page owns only the view
 * and the input handling; everything about the network, the AGNSS assistance
 * and the reverse-geocode request lives behind location_service.h and is read
 * by polling, which is what the old shared context struct did implicitly.
 *
 * The bodies are the originals. The one behavioural shape that changed is that
 * the service now reports "a network result is ready" and "a request finished"
 * through take_* functions that clear the flag on read, instead of two globals
 * the page cleared by hand.
 */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "lvgl.h"
#include "gui_guider.h"
#include "liot_log.h"

#include "app_menu.h"
#include "location_core_utils.h"
#include "location_page.h"
#include "location_service.h"
#ifdef HWDEMO_GNSS_EN
#include "gnss_service.h"
#endif
#include "location_ui_layout.h"
#include "ui_tokens.h"

#define LOCATION_HOLD_MS          1200U
#define LOCATION_MOVE_LIMIT       12
#define LOCATION_FIX_POLL_MS       1000U
#define LOCATION_EXIT_DELAY_MS      300U

extern const lv_font_t lv_font_cjk16_simhei;

typedef struct {
    lv_obj_t *screen;
    lv_obj_t *latitude_label;
    lv_obj_t *longitude_label;
    lv_obj_t *status_label;
    lv_obj_t *status_dot;
    lv_obj_t *description_label;
    lv_obj_t *locate_button;
    lv_timer_t *result_timer;
    lv_timer_t *exit_timer;
    location_fix_t fix;         /* the page's own snapshot, for the labels */
    bool page_active;
    bool page_exiting;
    bool press_candidate;
    bool page_del;
    uint32_t fix_poll_tick;
    uint32_t press_tick;
    lv_point_t press_point;
} location_page_t;

static location_page_t g_location;

static void location_set_status(const char *text, uint32_t dot_color)
{
    if (g_location.status_label == NULL) return;
    lv_label_set_text(g_location.status_label, text);
    if (g_location.status_dot != NULL) {
        lv_obj_set_style_bg_color(g_location.status_dot,
                                  lv_color_hex(dot_color), 0);
    }
}

static void location_set_description(const char *text, uint32_t color)
{
    if (g_location.description_label == NULL) return;
    lv_label_set_text(g_location.description_label, text);
    lv_obj_set_style_text_color(g_location.description_label,
                                lv_color_hex(color), 0);
}

static void location_refresh_fix(void)
{
    char text[48];
    if (!location_service_source_get(&g_location.fix)) {
        g_location.fix.valid = false;
        lv_label_set_text(g_location.latitude_label, "Latitude   --");
        lv_label_set_text(g_location.longitude_label, "Longitude   --");
        return;
    }
    location_format_coordinate(text, sizeof(text), g_location.fix.latitude_e7, 'N', 'S');
    lv_label_set_text_fmt(g_location.latitude_label, "Latitude   %s", text);
    location_format_coordinate(text, sizeof(text), g_location.fix.longitude_e7, 'E', 'W');
    lv_label_set_text_fmt(g_location.longitude_label, "Longitude   %s", text);
}

static void location_update_ready_state(bool update_status)
{
    if (!g_location.locate_button) return;
    if (!location_service_network_ready() || !g_location.fix.valid ||
        location_service_request_active()) {
        lv_obj_add_state(g_location.locate_button, LV_STATE_DISABLED);
    } else {
        lv_obj_clear_state(g_location.locate_button, LV_STATE_DISABLED);
    }
    if (!update_status) return;
    if (!location_service_network_ready()) {
        location_set_status("Connecting network...", UI_COLOR_ACCENT);
    } else if (!g_location.fix.valid) {
        location_set_status("Waiting for GNSS fix...", UI_COLOR_ACCENT);
    } else if (location_service_request_active()) {
        location_set_status("Requesting server...", UI_COLOR_ACCENT);
    } else {
        location_set_status("Ready to locate", UI_COLOR_ACCENT_ALT);
    }
}

static void location_result_timer(lv_timer_t *timer)
{
    uint32_t now = lv_tick_get();
    int network_result = 0;
    int request_result = 0;
    char description[LOCATION_DESC_SIZE];
    (void)timer;

    if ((now - g_location.fix_poll_tick) >= LOCATION_FIX_POLL_MS) {
        bool was_valid = g_location.fix.valid;
        int32_t old_latitude = g_location.fix.latitude_e7;
        int32_t old_longitude = g_location.fix.longitude_e7;
        g_location.fix_poll_tick = now;
        location_refresh_fix();
        if (!was_valid && g_location.fix.valid) {
            liot_trace("%s GNSS fix acquired lat_e7=%ld lon_e7=%ld\n",
                       LOCATION_LOG_PREFIX, (long)g_location.fix.latitude_e7,
                       (long)g_location.fix.longitude_e7);
        } else if (g_location.fix.valid &&
                   (old_latitude != g_location.fix.latitude_e7 ||
                    old_longitude != g_location.fix.longitude_e7)) {
            liot_trace("%s GNSS fix updated lat_e7=%ld lon_e7=%ld\n",
                       LOCATION_LOG_PREFIX, (long)g_location.fix.latitude_e7,
                       (long)g_location.fix.longitude_e7);
        }
        location_update_ready_state(true);
    }
    if (location_service_take_network_result(&network_result)) {
        if (g_location.page_active) {
            if (network_result == 0) {
                location_update_ready_state(true);
            } else {
                location_set_status("Network unavailable", UI_COLOR_WARN);
            }
        }
    }
    if (!location_service_take_result(&request_result, description,
                                      sizeof(description))) {
        return;
    }
    if (!g_location.page_active) return;
    if (request_result == 0) {
        location_set_status("Located", UI_COLOR_ACCENT_ALT);
        location_set_description(description, UI_COLOR_TEXT);
    } else if (request_result <= -10 && request_result >= -16) {
        location_set_status("Network unavailable", UI_COLOR_WARN);
        location_set_description("Check SIM and mobile network", UI_COLOR_WARN);
    } else {
        location_set_status("Request failed", UI_COLOR_WARN);
        location_set_description("No location description", UI_COLOR_WARN);
    }
    location_update_ready_state(false);
}

static void location_locate_clicked(lv_event_t *event)
{
    (void)event;
    location_refresh_fix();
    if (location_service_request_active() ||
        !location_service_network_ready() || !g_location.fix.valid) {
        location_update_ready_state(true);
        return;
    }
    lv_obj_add_state(g_location.locate_button, LV_STATE_DISABLED);
    location_set_status("Requesting server...", UI_COLOR_ACCENT);
    location_set_description("Waiting for server response", UI_COLOR_MUTED_STRONG);
    if (location_service_request_start() != 0) {
        lv_obj_clear_state(g_location.locate_button, LV_STATE_DISABLED);
        location_set_status("Cannot start request", UI_COLOR_WARN);
    }
}

static void location_page_exit(void)
{
    lv_obj_t *old_screen = g_location.screen;

    if (!g_location.page_active || old_screen == NULL) return;
    liot_trace("%s exit begin screen=%p menu=%p request=%d\n",
               LOCATION_LOG_PREFIX, old_screen, guider_ui.positioning,
               location_service_request_active() ? 1 : 0);
    g_location.page_active = false;
    g_location.page_exiting = false;
    location_service_generation_bump();
#if defined(HWDEMO_GNSS_EN) && (!defined(APP_GNSS_RAW_FWD_EN) || APP_GNSS_RAW_FWD_EN == 0)
    gnss_service_release();
#endif
    if (g_location.result_timer != NULL) {
        lv_timer_del(g_location.result_timer);
        g_location.result_timer = NULL;
    }
    if (g_location.exit_timer != NULL) {
        lv_timer_del(g_location.exit_timer);
        g_location.exit_timer = NULL;
    }
    ui_load_scr_animation(&guider_ui, &guider_ui.positioning,
                          guider_ui.positioning_del, &g_location.page_del,
                          setup_scr_positioning, LV_SCR_LOAD_ANIM_FADE_ON,
                          200, 0, false, false);
    if (old_screen != guider_ui.positioning) lv_obj_del_delayed(old_screen, 800);
    g_location.screen = NULL;
    g_location.latitude_label = NULL;
    g_location.longitude_label = NULL;
    g_location.status_label = NULL;
    g_location.status_dot = NULL;
    g_location.description_label = NULL;
    g_location.locate_button = NULL;
    g_location.page_del = true;
    liot_trace("%s exit end menu=%p\n", LOCATION_LOG_PREFIX, guider_ui.positioning);
}

static void location_exit_timer_cb(lv_timer_t *timer)
{
    if (g_location.exit_timer == timer) g_location.exit_timer = NULL;
    lv_timer_del(timer);
    location_page_exit();
}

static void location_exit_request(void)
{
    lv_indev_t *indev;

    if (g_location.page_exiting) return;
    g_location.page_exiting = true;
    indev = lv_indev_get_act();
    if (indev != NULL) lv_indev_wait_release(indev);
    g_location.exit_timer = lv_timer_create(location_exit_timer_cb,
                                             LOCATION_EXIT_DELAY_MS, NULL);
    lv_timer_set_repeat_count(g_location.exit_timer, 1);
    liot_trace("%s exit request\n", LOCATION_LOG_PREFIX);
}

void location_page_stop(void)
{
    lv_obj_t *old_screen = g_location.screen;

    if (!g_location.page_active || old_screen == NULL) return;
    g_location.page_active = false;
    g_location.page_exiting = false;
    location_service_generation_bump();
#if defined(HWDEMO_GNSS_EN) && (!defined(APP_GNSS_RAW_FWD_EN) || APP_GNSS_RAW_FWD_EN == 0)
    gnss_service_release();
#endif
    if (g_location.result_timer != NULL) {
        lv_timer_del(g_location.result_timer);
        g_location.result_timer = NULL;
    }
    if (g_location.exit_timer != NULL) {
        lv_timer_del(g_location.exit_timer);
        g_location.exit_timer = NULL;
    }
    g_location.screen = NULL;
    g_location.latitude_label = NULL;
    g_location.longitude_label = NULL;
    g_location.status_label = NULL;
    g_location.status_dot = NULL;
    g_location.description_label = NULL;
    g_location.locate_button = NULL;
    g_location.page_del = true;
    /* Called from the page's own gesture handler: delete on the next LVGL
     * handler pass (the animation-based delayed delete did not run on hardware,
     * which leaked the page). */
    lv_obj_del_async(old_screen);
}

static void location_page_event(lv_event_t *event)
{
    lv_event_code_t code = lv_event_get_code(event);
    lv_indev_t *indev;
    lv_point_t point;
    int32_t dx;
    int32_t dy;

    if (code == LV_EVENT_PRESSED) {
        g_location.press_candidate =
            (lv_event_get_target(event) == lv_event_get_current_target(event));
        if (!g_location.press_candidate) return;
        indev = lv_indev_get_act();
        if (indev == NULL) {
            g_location.press_candidate = false;
            return;
        }
        lv_indev_get_point(indev, &g_location.press_point);
        g_location.press_tick = lv_tick_get();
        return;
    }
    if (code == LV_EVENT_PRESSING && g_location.press_candidate) {
        indev = lv_indev_get_act();
        if (indev == NULL) return;
        lv_indev_get_point(indev, &point);
        dx = point.x - g_location.press_point.x;
        dy = point.y - g_location.press_point.y;
        if (dx > LOCATION_MOVE_LIMIT || dx < -LOCATION_MOVE_LIMIT ||
            dy > LOCATION_MOVE_LIMIT || dy < -LOCATION_MOVE_LIMIT) {
            g_location.press_candidate = false;
            return;
        }
        /* Long press is not a menu gesture any more (drawer 2026-12-15): the
           only way out is the up swipe. */
        return;
    }
    if (code == LV_EVENT_RELEASED || code == LV_EVENT_PRESS_LOST) {
        g_location.press_candidate = false;
    }
}

static lv_obj_t *location_label(lv_obj_t *parent, const char *text,
                                const lv_font_t *font, uint32_t color)
{
    lv_obj_t *label = lv_label_create(parent);
    lv_label_set_text(label, text);
    lv_obj_set_style_text_color(label, lv_color_hex(color), 0);
    lv_obj_set_style_text_font(label, font, 0);
    lv_obj_clear_flag(label, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_clear_flag(label, LV_OBJ_FLAG_SCROLLABLE);
    return label;
}

static lv_obj_t *location_shape(lv_obj_t *parent, int32_t w, int32_t h,
                                uint32_t color, int32_t radius)
{
    lv_obj_t *shape = lv_obj_create(parent);

    lv_obj_set_size(shape, (lv_coord_t)w, (lv_coord_t)h);
    lv_obj_clear_flag(shape, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_clear_flag(shape, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_pad_all(shape, 0, 0);
    lv_obj_set_style_border_width(shape, 0, 0);
    lv_obj_set_style_outline_width(shape, 0, 0);
    lv_obj_set_style_shadow_width(shape, 0, 0);
    lv_obj_set_style_bg_color(shape, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(shape, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(shape, (lv_coord_t)radius, 0);
    return shape;
}

/* Child coordinates are relative to the card's content area. The 1 px border
 * makes that origin one pixel inside the card box. */
static void location_card_place(lv_obj_t *obj, int32_t x, int32_t y)
{
    lv_obj_set_pos(obj,
                   (lv_coord_t)(x - LOCATION_UI_CARD_X -
                                LOCATION_UI_CARD_BORDER_W),
                   (lv_coord_t)(y - LOCATION_UI_CARD_Y -
                                LOCATION_UI_CARD_BORDER_W));
}

void location_page_enter(void)
{
    lv_obj_t *button_text;
    lv_obj_t *card;
    lv_obj_t *rule;
    lv_obj_t *title;
    if (g_location.page_active) return;
    memset(&g_location, 0, sizeof(g_location));
    location_service_generation_bump();
    g_location.page_active = true;
#if defined(HWDEMO_GNSS_EN) && (!defined(APP_GNSS_RAW_FWD_EN) || APP_GNSS_RAW_FWD_EN == 0)
    (void)gnss_service_acquire();
#endif
#if !defined(APP_GNSS_RAW_FWD_EN) || APP_GNSS_RAW_FWD_EN == 0
    location_service_start_background();
#endif

    g_location.screen = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(g_location.screen, lv_color_hex(UI_COLOR_BG), 0);
    lv_obj_set_style_bg_opa(g_location.screen, LV_OPA_COVER, 0);
    lv_obj_add_flag(g_location.screen, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(g_location.screen, location_page_event, LV_EVENT_ALL, NULL);

    title = location_label(g_location.screen, "Location",
                           &lv_font_montserrat_16, UI_COLOR_MUTED_STRONG);
    lv_obj_set_size(title, LOCATION_UI_TITLE_W, LOCATION_UI_TITLE_H);
    lv_obj_set_style_text_align(title, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_pos(title, LOCATION_UI_TITLE_X, LOCATION_UI_TITLE_Y);

    card = lv_obj_create(g_location.screen);
    lv_obj_set_size(card, LOCATION_UI_CARD_W, LOCATION_UI_CARD_H);
    lv_obj_set_pos(card, LOCATION_UI_CARD_X, LOCATION_UI_CARD_Y);
    lv_obj_clear_flag(card, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_clear_flag(card, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_pad_all(card, 0, 0);
    lv_obj_set_style_radius(card, UI_RADIUS_LG, 0);
    lv_obj_set_style_outline_width(card, 0, 0);
    lv_obj_set_style_shadow_width(card, 0, 0);
    lv_obj_set_style_bg_color(card, lv_color_hex(UI_COLOR_SURFACE), 0);
    lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(card, LOCATION_UI_CARD_BORDER_W, 0);
    lv_obj_set_style_border_color(card,
                                  lv_color_hex(UI_COLOR_SURFACE_RAISED), 0);
    lv_obj_set_style_border_opa(card, LV_OPA_COVER, 0);

    g_location.status_dot = location_shape(card,
                                           LOCATION_UI_DOT_W,
                                           LOCATION_UI_DOT_H,
                                           UI_COLOR_ACCENT,
                                           LOCATION_UI_DOT_W / 2);
    location_card_place(g_location.status_dot,
                        LOCATION_UI_DOT_X, LOCATION_UI_DOT_Y);

    g_location.status_label = location_label(card, "Starting...",
                                              &lv_font_montserrat_14,
                                              UI_COLOR_MUTED_STRONG);
    lv_obj_set_size(g_location.status_label,
                    LOCATION_UI_STATUS_W, LOCATION_UI_STATUS_H);
    lv_label_set_long_mode(g_location.status_label, LV_LABEL_LONG_DOT);
    location_card_place(g_location.status_label,
                        LOCATION_UI_STATUS_X, LOCATION_UI_STATUS_Y);

    rule = location_shape(card, LOCATION_UI_RULE_W, LOCATION_UI_RULE_H,
                          UI_COLOR_SURFACE_RAISED, 0);
    location_card_place(rule, LOCATION_UI_RULE_X, LOCATION_UI_RULE_TOP_Y);

    g_location.description_label = location_label(card,
                                                  "No server location yet",
                                                  &lv_font_cjk16_simhei,
                                                  UI_COLOR_MUTED_STRONG);
    lv_obj_set_size(g_location.description_label,
                    LOCATION_UI_DESC_W, LOCATION_UI_DESC_H);
    lv_obj_set_style_text_align(g_location.description_label,
                                LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_long_mode(g_location.description_label, LV_LABEL_LONG_DOT);
    location_card_place(g_location.description_label,
                        LOCATION_UI_DESC_X, LOCATION_UI_DESC_Y);

    rule = location_shape(card, LOCATION_UI_RULE_W, LOCATION_UI_RULE_H,
                          UI_COLOR_SURFACE_RAISED, 0);
    location_card_place(rule, LOCATION_UI_RULE_X, LOCATION_UI_RULE_BOTTOM_Y);

    g_location.latitude_label = location_label(card, "Latitude   --",
                                               &lv_font_montserrat_14,
                                               UI_COLOR_MUTED_STRONG);
    lv_obj_set_size(g_location.latitude_label,
                    LOCATION_UI_COORD_W, LOCATION_UI_COORD_H);
    lv_label_set_long_mode(g_location.latitude_label, LV_LABEL_LONG_DOT);
    location_card_place(g_location.latitude_label,
                        LOCATION_UI_LAT_X, LOCATION_UI_LAT_Y);

    g_location.longitude_label = location_label(card, "Longitude   --",
                                                &lv_font_montserrat_14,
                                                UI_COLOR_MUTED_STRONG);
    lv_obj_set_size(g_location.longitude_label,
                    LOCATION_UI_COORD_W, LOCATION_UI_COORD_H);
    lv_label_set_long_mode(g_location.longitude_label, LV_LABEL_LONG_DOT);
    location_card_place(g_location.longitude_label,
                        LOCATION_UI_LON_X, LOCATION_UI_LON_Y);

    g_location.locate_button = lv_btn_create(g_location.screen);
    lv_obj_set_size(g_location.locate_button,
                    LOCATION_UI_BUTTON_W, LOCATION_UI_BUTTON_H);
    lv_obj_set_pos(g_location.locate_button,
                   LOCATION_UI_BUTTON_X, LOCATION_UI_BUTTON_Y);
    lv_obj_clear_flag(g_location.locate_button, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_pad_all(g_location.locate_button, 0, 0);
    lv_obj_set_style_radius(g_location.locate_button,
                            LOCATION_UI_BUTTON_RADIUS, 0);
    lv_obj_set_style_border_width(g_location.locate_button, 0, 0);
    lv_obj_set_style_outline_width(g_location.locate_button, 0, 0);
    lv_obj_set_style_shadow_width(g_location.locate_button, 0, 0);
    lv_obj_set_style_bg_color(g_location.locate_button,
                              lv_color_hex(UI_COLOR_ACCENT), 0);
    lv_obj_set_style_bg_opa(g_location.locate_button, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_color(g_location.locate_button,
                              lv_color_hex(UI_COLOR_ACCENT_SOFT),
                              LV_STATE_PRESSED);
    lv_obj_set_style_bg_color(g_location.locate_button,
                              lv_color_hex(UI_COLOR_SURFACE_RAISED),
                              LV_STATE_DISABLED);
    lv_obj_set_style_bg_opa(g_location.locate_button, LV_OPA_COVER,
                            LV_STATE_DISABLED);
    lv_obj_set_style_color_filter_opa(g_location.locate_button,
                                      LV_OPA_TRANSP, LV_STATE_PRESSED);
    lv_obj_set_style_color_filter_opa(g_location.locate_button,
                                      LV_OPA_TRANSP, LV_STATE_DISABLED);
    lv_obj_set_style_text_color(g_location.locate_button,
                                lv_color_hex(UI_COLOR_BG), 0);
    lv_obj_set_style_text_color(g_location.locate_button,
                                lv_color_hex(UI_COLOR_MUTED_STRONG),
                                LV_STATE_DISABLED);
    lv_obj_set_style_text_font(g_location.locate_button,
                               &lv_font_montserrat_16, 0);
    lv_obj_add_event_cb(g_location.locate_button, location_locate_clicked,
                        LV_EVENT_CLICKED, NULL);
    lv_obj_add_state(g_location.locate_button, LV_STATE_DISABLED);
    button_text = lv_label_create(g_location.locate_button);
    lv_label_set_text(button_text, "Locate");
    lv_obj_center(button_text);

    location_refresh_fix();
    location_update_ready_state(true);
    g_location.result_timer = lv_timer_create(location_result_timer, 100, NULL);
    lv_scr_load_anim(g_location.screen, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
    /* The map menu's back gesture leaves through this page's stop hook. */
    app_menu_page_shown(g_location.screen);
    liot_trace("%s page enter GNSS valid=%d lat_e7=%ld lon_e7=%ld\n",
               LOCATION_LOG_PREFIX, g_location.fix.valid ? 1 : 0,
               (long)g_location.fix.latitude_e7,
               (long)g_location.fix.longitude_e7);
}

static void location_enter_async(void *argument)
{
    (void)argument;
    location_page_enter();
}

void location_page_enter_async(void)
{
    lv_async_call(location_enter_async, NULL);
}
