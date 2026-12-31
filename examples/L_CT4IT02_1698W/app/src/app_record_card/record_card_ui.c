/**
 * @file record_card_ui.c
 * @brief Record card page: one ring, a timer, two touch rows and a 200 ms tick.
 *
 * All audio and file work stays in record_card_service.c. This file only
 * renders a pure view model and runs the local two-step delete guard.
 */
#include "record_card_ui.h"

#include <stdint.h>
#include <string.h>

#if !defined(SIM_FEATURE_DEMO)
#include "app_menu.h"
#endif
#include "liot_log.h"
#include "lvgl.h"
#include "ui_widgets.h"

#include "record_card_service.h"
#include "record_card_ui_model.h"

#define RC_UI_TAG             "[record-card-ui]"
#define RC_UI_TEXT_TICK_MS    (200u)
#define RC_UI_RING_TICK_MS    (100u)
#define RC_MODE_INFO_MS       (3000u)
#define RC_UI_TITLE           "RECORDER"

#define RC_RING_X             4
#define RC_RING_Y             4
#define RC_RING_DIAMETER      352
#define RC_RING_THICKNESS     6
#define RC_RING_CENTER_Y      180
#define RC_TIMER_CENTER_Y     144
#define RC_STATE_CENTER_Y     182
#define RC_METER_CENTER_Y     200
#define RC_METER_SEGMENTS     10u
#define RC_METER_SEG_SIZE     10
#define RC_METER_SEG_GAP      4
#define RC_METER_SPAN         136
#define RC_MAIN_CENTER_Y      252
#define RC_SECONDARY_CENTER_Y 252
#define RC_PRIMARY_DIAMETER   84
#define RC_SECONDARY_DIAMETER 64
#define RC_PLAY_CENTER_X      (-80)
#define RC_DELETE_CENTER_X    80
#define RC_HINT_CENTER_Y      313

static lv_obj_t *s_screen;
static lv_obj_t *s_ring;
static lv_obj_t *s_mode_strip;
static lv_obj_t *s_mode_label;
static lv_obj_t *s_time_label;
static lv_obj_t *s_status_label;
static lv_obj_t *s_hint_label;
static lv_obj_t *s_main_btn;
static lv_obj_t *s_main_label;
static lv_obj_t *s_main_glyph;
static lv_obj_t *s_play_btn;
static lv_obj_t *s_play_label;
static lv_obj_t *s_delete_btn;
static lv_obj_t *s_delete_label;
static lv_obj_t *s_meter[RC_METER_SEGMENTS];
static lv_timer_t *s_text_timer;
static lv_timer_t *s_ring_timer;
static record_card_ui_view_t s_last_view;
static bool s_have_view;
static char s_last_time[8];
static bool s_delete_armed_shown;
static bool s_have_ring;
static bool s_meter_visible_shown;
static uint8_t s_meter_lit_shown;
static uint16_t s_last_ring_permille;
static record_card_ui_tone_t s_last_ring_tone;
static record_card_ui_delete_guard_t s_delete_guard;
static uint32_t s_mode_show_until;
static bool s_mode_armed;
static bool s_mode_visible;

static lv_obj_t *rc_make_round_button(lv_obj_t *parent, const char *text,
                                      int32_t diameter, int32_t x, int32_t y,
                                      uint32_t bg_color, uint32_t text_color,
                                      const lv_font_t *font,
                                      lv_event_cb_t callback)
{
    lv_obj_t *button = lv_btn_create(parent);
    lv_obj_t *label;

    if (button == NULL) return NULL;
    lv_obj_set_size(button, (lv_coord_t)diameter, (lv_coord_t)diameter);
    lv_obj_align(button, LV_ALIGN_CENTER, (lv_coord_t)x, (lv_coord_t)y);
    lv_obj_set_style_bg_color(button, lv_color_hex(bg_color), 0);
    lv_obj_set_style_bg_opa(button, LV_OPA_COVER, 0);
    lv_obj_set_style_bg_opa(button, LV_OPA_80, LV_STATE_PRESSED);
    lv_obj_set_style_radius(button, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_border_width(button, 0, 0);
    lv_obj_set_style_shadow_width(button, 0, 0);
    lv_obj_set_style_pad_all(button, 0, 0);
    if (callback != NULL) {
        lv_obj_add_event_cb(button, callback, LV_EVENT_CLICKED, NULL);
    }
    label = lv_label_create(button);
    if (label != NULL) {
        lv_label_set_text(label, text);
        lv_obj_set_style_text_font(label, font, 0);
        lv_obj_set_style_text_color(label, lv_color_hex(text_color), 0);
        lv_obj_center(label);
    }
    return button;
}

static lv_obj_t *rc_make_mode_pill(lv_obj_t *parent, lv_obj_t **label_out)
{
    lv_obj_t *pill = lv_obj_create(parent);
    lv_obj_t *dot;
    lv_obj_t *label;

    if (pill == NULL) return NULL;
    lv_obj_set_size(pill, 140, 18);
    lv_obj_align(pill, LV_ALIGN_CENTER, 0, -120);
    lv_obj_set_style_bg_color(pill, lv_color_hex(UI_COLOR_SURFACE), 0);
    lv_obj_set_style_bg_opa(pill, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(pill, lv_color_hex(UI_COLOR_RING_TRACK), 0);
    lv_obj_set_style_border_width(pill, 1, 0);
    lv_obj_set_style_radius(pill, 9, 0);
    lv_obj_set_style_shadow_width(pill, 0, 0);
    lv_obj_set_style_pad_all(pill, 0, 0);
    lv_obj_clear_flag(pill, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
    dot = lv_obj_create(pill);
    if (dot != NULL) {
        lv_obj_set_size(dot, 6, 6);
        lv_obj_align(dot, LV_ALIGN_LEFT_MID, 10, 0);
        lv_obj_set_style_radius(dot, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_border_width(dot, 0, 0);
        lv_obj_set_style_pad_all(dot, 0, 0);
        lv_obj_set_style_bg_opa(dot, LV_OPA_COVER, 0);
        lv_obj_set_style_bg_color(dot, lv_color_hex(UI_COLOR_ACCENT_SOFT), 0);
        lv_obj_clear_flag(dot,
                          LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
    }
    label = lv_label_create(pill);
    if (label != NULL) {
        lv_label_set_text(label, "");
        lv_obj_set_style_text_font(label, UI_FONT_CAPTION, 0);
        lv_obj_set_style_text_color(label, lv_color_hex(UI_COLOR_MUTED_STRONG), 0);
        lv_obj_align(label, LV_ALIGN_CENTER, 6, 0);
    }
    if (label_out != NULL) *label_out = label;
    return pill;
}

static void rc_set_visible(lv_obj_t *obj, bool visible)
{
    if (obj == NULL) return;
    if (visible) lv_obj_clear_flag(obj, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(obj, LV_OBJ_FLAG_HIDDEN);
}

static void rc_arm_mode_info(void)
{
    s_mode_armed = true;
    s_mode_visible = false;
    s_mode_show_until = 0u;
    rc_set_visible(s_mode_strip, false);
    rc_set_visible(s_hint_label, false);
}

static void rc_set_main_enabled(bool enabled)
{
    if (s_main_btn == NULL) return;
    if (enabled) lv_obj_clear_state(s_main_btn, LV_STATE_DISABLED);
    else lv_obj_add_state(s_main_btn, LV_STATE_DISABLED);
}

static void rc_set_text(lv_obj_t *label, const char *text)
{
    if (label != NULL && text != NULL) {
        lv_label_set_text(label, text);
    }
}

static uint32_t rc_tone_color(record_card_ui_tone_t tone)
{
    switch (tone) {
    case RC_UI_TONE_ACCENT: return UI_COLOR_ACCENT_SOFT;
    case RC_UI_TONE_ALT:    return UI_COLOR_ACCENT_ALT;
    case RC_UI_TONE_ALERT:  return UI_COLOR_ALERT;
    case RC_UI_TONE_NORMAL:
    default:                return UI_COLOR_MUTED_STRONG;
    }
}

static uint32_t rc_main_background(record_card_ui_tone_t tone)
{
    switch (tone) {
    case RC_UI_TONE_ACCENT: return UI_COLOR_ACCENT_SOFT;
    case RC_UI_TONE_ALT:    return UI_COLOR_ACCENT_ALT;
    case RC_UI_TONE_ALERT:  return UI_COLOR_ALERT;
    case RC_UI_TONE_NORMAL:
    default:                return UI_COLOR_SURFACE_RAISED;
    }
}

static uint32_t rc_main_foreground(record_card_ui_tone_t tone)
{
    switch (tone) {
    case RC_UI_TONE_ACCENT:
    case RC_UI_TONE_ALT:
    case RC_UI_TONE_ALERT:  return UI_COLOR_BG;
    case RC_UI_TONE_NORMAL:
    default:                return UI_COLOR_MUTED_STRONG;
    }
}

static void rc_style_main_button(const record_card_ui_view_t *view)
{
    if (s_main_btn != NULL) {
        lv_obj_set_style_bg_color(s_main_btn,
                                  lv_color_hex(rc_main_background(view->main_tone)),
                                  0);
    }
    if (s_main_label != NULL) {
        lv_obj_set_style_text_color(s_main_label,
                                    lv_color_hex(rc_main_foreground(view->main_tone)),
                                    0);
    }
    if (s_main_glyph != NULL) {
        if (view->main_glyph == RC_UI_GLYPH_NONE) {
            rc_set_visible(s_main_glyph, false);
            rc_set_visible(s_main_label, true);
        } else {
            rc_set_visible(s_main_label, false);
            rc_set_visible(s_main_glyph, true);
            if (view->main_glyph == RC_UI_GLYPH_DOT) {
                lv_obj_set_size(s_main_glyph, 22, 22);
                lv_obj_set_style_radius(s_main_glyph, LV_RADIUS_CIRCLE, 0);
                lv_obj_set_style_bg_color(s_main_glyph,
                                          lv_color_hex(UI_COLOR_ALERT), 0);
            } else {
                lv_obj_set_size(s_main_glyph, 20, 20);
                lv_obj_set_style_radius(s_main_glyph, 2, 0);
                lv_obj_set_style_bg_color(s_main_glyph,
                                          lv_color_hex(UI_COLOR_TEXT), 0);
            }
            lv_obj_center(s_main_glyph);
        }
    }
}

static void rc_style_secondary_buttons(bool armed)
{
    if (s_play_label != NULL) {
        lv_obj_set_style_text_color(s_play_label,
                                    lv_color_hex(UI_COLOR_ACCENT_SOFT), 0);
    }
    if (s_delete_label != NULL) {
        lv_label_set_text(s_delete_label, armed ? "Sure?" : LV_SYMBOL_TRASH);
        lv_obj_set_style_text_font(s_delete_label,
                                   armed ? UI_FONT_CAPTION : UI_FONT_TITLE, 0);
        lv_obj_set_style_text_color(s_delete_label,
                                    lv_color_hex(armed ? UI_COLOR_ALERT
                                                        : UI_COLOR_MUTED_STRONG), 0);
    }
}

static bool rc_meter_segment_on(unsigned index, uint8_t lit)
{
    int distance = (int)(index * 2u) - (int)(RC_METER_SEGMENTS - 1u);
    int rank;

    if (distance < 0) distance = -distance;
    rank = distance / 2;
    return rank < (((int)lit + 1) / 2);
}

static void rc_refresh_meter(const record_card_ui_view_t *view)
{
    bool visible = (view->meter_visible != 0u);
    unsigned i;

    if (visible != s_meter_visible_shown) {
        for (i = 0u; i < RC_METER_SEGMENTS; ++i) {
            rc_set_visible(s_meter[i], visible);
        }
        s_meter_visible_shown = visible;
        s_meter_lit_shown = 255u;
    }
    if (visible && s_meter_lit_shown != view->meter_lit) {
        for (i = 0u; i < RC_METER_SEGMENTS; ++i) {
            bool on = rc_meter_segment_on(i, view->meter_lit);
            if (s_meter[i] != NULL) {
                lv_obj_set_style_bg_color(
                    s_meter[i],
                    lv_color_hex(on ? UI_COLOR_ACCENT_SOFT : UI_COLOR_METER_OFF),
                    0);
            }
        }
        s_meter_lit_shown = view->meter_lit;
    }
}

static bool rc_view_changed(const record_card_ui_view_t *view)
{
    if (!s_have_view) return true;
    return (view->status_text != s_last_view.status_text ||
            view->hint_text != s_last_view.hint_text ||
            view->main_text != s_last_view.main_text ||
            view->mode_text != s_last_view.mode_text ||
            view->main_enabled != s_last_view.main_enabled ||
            view->show_secondary != s_last_view.show_secondary ||
            view->main_glyph != s_last_view.main_glyph ||
            view->main_tone != s_last_view.main_tone ||
            view->state_tone != s_last_view.state_tone);
}

static bool rc_delete_guard_cancel_if_active(void)
{
    if (!record_card_ui_delete_guard_cancel(&s_delete_guard,
                                             (uint32_t)lv_tick_get())) {
        return false;
    }
    liot_trace(RC_UI_TAG " delete cancel\n");
    return true;
}

static void rc_refresh(void)
{
    record_card_status_t status;
    record_card_ui_view_t view;
    char time_text[8];
    bool armed;
    uint32_t now;

    if (s_screen == NULL || !lv_obj_is_valid(s_screen)) return;

    record_card_service_get_status(&status);
    record_card_ui_view_from_status(&status, &view);
    now = (uint32_t)lv_tick_get();
    armed = record_card_ui_delete_guard_sync(
        &s_delete_guard, now,
        status.state == RC_STATE_IDLE && status.has_data);

    if (rc_view_changed(&view)) {
        rc_set_text(s_status_label, view.status_text);
        rc_set_text(s_hint_label, view.hint_text);
        rc_set_text(s_main_label, view.main_text);
        rc_set_text(s_mode_label, view.mode_text);
        if (s_status_label != NULL) {
            lv_obj_set_style_text_color(s_status_label,
                                        lv_color_hex(rc_tone_color(view.state_tone)),
                                        0);
        }
        rc_set_main_enabled(view.main_enabled != 0u);
        rc_style_main_button(&view);
        rc_set_visible(s_play_btn, view.show_secondary != 0u);
        rc_set_visible(s_delete_btn, view.show_secondary != 0u);
        s_last_view = view;
        s_have_view = true;
    }

    if (s_mode_armed && s_mode_strip != NULL &&
        status.state != RC_STATE_INIT &&
        view.mode_text != NULL && view.mode_text[0] != '\0') {
        s_mode_armed = false;
        s_mode_visible = true;
        s_mode_show_until = now + RC_MODE_INFO_MS;
        rc_set_visible(s_mode_strip, true);
    }
    if (s_mode_visible && (int32_t)(now - s_mode_show_until) >= 0) {
        s_mode_visible = false;
        rc_set_visible(s_mode_strip, false);
    }
    rc_set_visible(s_hint_label,
                   s_mode_visible || status.state == RC_STATE_ERROR);

    record_card_format_ms(time_text, sizeof(time_text), status.elapsed_ms);
    if (strcmp(time_text, s_last_time) != 0) {
        rc_set_text(s_time_label, time_text);
        (void)memcpy(s_last_time, time_text, sizeof(time_text));
    }

    rc_refresh_meter(&view);

    if (armed != s_delete_armed_shown) {
        rc_style_secondary_buttons(armed);
        s_delete_armed_shown = armed;
    }
    s_last_view = view;
}

static void rc_refresh_ring(void)
{
    record_card_status_t status;
    record_card_ui_view_t view;
    if (s_screen == NULL || !lv_obj_is_valid(s_screen) || s_ring == NULL) return;

    record_card_service_get_status(&status);
    record_card_ui_view_from_status(&status, &view);
    if (!s_have_ring || view.ring_permille != s_last_ring_permille) {
        ui_ring_set_permille(s_ring, (int32_t)view.ring_permille);
        s_last_ring_permille = view.ring_permille;
    }
    if (!s_have_ring || view.ring_tone != s_last_ring_tone) {
        ui_ring_set_color(s_ring, rc_tone_color(view.ring_tone));
        s_last_ring_tone = view.ring_tone;
    }
    s_have_ring = true;
}

static void rc_text_tick(lv_timer_t *timer)
{
    (void)timer;
    rc_refresh();
}

static void rc_ring_tick(lv_timer_t *timer)
{
    (void)timer;
    rc_refresh_ring();
}

static void rc_main_clicked(lv_event_t *event)
{
    record_card_status_t status;

    (void)event;
    if (rc_delete_guard_cancel_if_active()) {
        rc_refresh();
        return;
    }
    record_card_service_get_status(&status);
    switch (status.state) {
    case RC_STATE_IDLE:
        record_card_service_start();
        break;
    case RC_STATE_RECORDING:
    case RC_STATE_PLAYING:
        record_card_service_stop();
        break;
    case RC_STATE_ERROR:
        if (!record_card_service_retry()) {
            liot_trace(RC_UI_TAG " retry declined\n");
        }
        break;
    default:
        break;
    }
}

static void rc_play_clicked(lv_event_t *event)
{
    record_card_status_t status;

    (void)event;
    if (rc_delete_guard_cancel_if_active()) {
        rc_refresh();
        return;
    }
    record_card_service_get_status(&status);
    if (status.state == RC_STATE_IDLE && status.has_data) {
        record_card_service_replay();
    }
}

static void rc_delete_clicked(lv_event_t *event)
{
    record_card_status_t status;
    uint32_t now;

    (void)event;
    record_card_service_get_status(&status);
    if (status.state != RC_STATE_IDLE || !status.has_data) return;

    now = (uint32_t)lv_tick_get();
    if (record_card_ui_delete_guard_click(&s_delete_guard, now)) {
        liot_trace(RC_UI_TAG " delete tap confirm\n");
        record_card_service_delete();
    } else {
        liot_trace(RC_UI_TAG " delete tap arm\n");
    }
    rc_refresh();
}

static void rc_screen_clicked(lv_event_t *event)
{
    if (lv_event_get_target(event) != s_screen) return;
    if (rc_delete_guard_cancel_if_active()) {
        rc_refresh();
    }
}

static void rc_free_page(void)
{
    lv_obj_t *screen = s_screen;

    if (s_text_timer != NULL) {
        lv_timer_del(s_text_timer);
        s_text_timer = NULL;
    }
    if (s_ring_timer != NULL) {
        lv_timer_del(s_ring_timer);
        s_ring_timer = NULL;
    }
    s_screen = NULL;
    s_ring = NULL;
    s_mode_strip = NULL;
    s_mode_label = NULL;
    s_time_label = NULL;
    s_status_label = NULL;
    s_hint_label = NULL;
    s_main_btn = NULL;
    s_main_label = NULL;
    s_main_glyph = NULL;
    s_play_btn = NULL;
    s_play_label = NULL;
    s_delete_btn = NULL;
    s_delete_label = NULL;
    {
        unsigned i;
        for (i = 0u; i < RC_METER_SEGMENTS; ++i) s_meter[i] = NULL;
    }
    s_have_view = false;
    s_have_ring = false;
    s_mode_armed = false;
    s_mode_visible = false;
    s_mode_show_until = 0u;
    s_meter_visible_shown = false;
    s_meter_lit_shown = 255u;
    s_delete_armed_shown = false;
    s_last_time[0] = '\0';
    record_card_ui_delete_guard_reset(&s_delete_guard);
    if (screen != NULL && lv_obj_is_valid(screen)) {
        lv_obj_del_async(screen);
    }
}

static bool rc_build_page(void)
{
    s_screen = ui_screen_new();
    if (s_screen == NULL) return false;
    lv_obj_add_flag(s_screen, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(s_screen, rc_screen_clicked, LV_EVENT_CLICKED, NULL);

    {
        ui_box_t box = {
            RC_RING_X, RC_RING_Y, RC_RING_DIAMETER, RC_RING_DIAMETER
        };
        s_ring = ui_ring(s_screen, box, RC_RING_THICKNESS);
        if (s_ring == NULL) return false;
    }

    (void)ui_title(s_screen, RC_UI_TITLE);

    s_mode_strip = NULL;
    s_mode_label = NULL;
    s_mode_strip = rc_make_mode_pill(s_screen, &s_mode_label);
    if (s_mode_strip == NULL) {
        return false;
    }

    s_time_label = lv_label_create(s_screen);
    if (s_time_label != NULL) {
        lv_label_set_text(s_time_label, "00:00");
        lv_obj_set_style_text_font(s_time_label, UI_FONT_DISPLAY, 0);
        lv_obj_set_style_text_color(s_time_label, lv_color_hex(UI_COLOR_TEXT), 0);
        lv_obj_align(s_time_label, LV_ALIGN_CENTER, 0,
                     (lv_coord_t)(RC_TIMER_CENTER_Y - UI_SCREEN_H / 2));
    }

    s_status_label = lv_label_create(s_screen);
    if (s_status_label != NULL) {
        lv_label_set_text(s_status_label, "PREPARING");
        lv_obj_set_style_text_font(s_status_label, UI_FONT_BODY, 0);
        lv_obj_set_style_text_color(s_status_label,
                                    lv_color_hex(UI_COLOR_MUTED_STRONG), 0);
        lv_obj_align(s_status_label, LV_ALIGN_CENTER, 0,
                     (lv_coord_t)(RC_STATE_CENTER_Y - UI_SCREEN_H / 2));
    }

    {
        unsigned i;
        for (i = 0u; i < RC_METER_SEGMENTS; ++i) {
            int32_t x = -(RC_METER_SPAN / 2) +
                        (int32_t)i * (RC_METER_SEG_SIZE + RC_METER_SEG_GAP) +
                        RC_METER_SEG_SIZE / 2;
            lv_obj_t *segment = lv_obj_create(s_screen);
            if (segment == NULL) return false;
            lv_obj_set_size(segment, RC_METER_SEG_SIZE, RC_METER_SEG_SIZE);
            lv_obj_align(segment, LV_ALIGN_CENTER, (lv_coord_t)x,
                         (lv_coord_t)(RC_METER_CENTER_Y - UI_SCREEN_H / 2));
            lv_obj_set_style_radius(segment, 0, 0);
            lv_obj_set_style_border_width(segment, 0, 0);
            lv_obj_set_style_pad_all(segment, 0, 0);
            lv_obj_set_style_bg_opa(segment, LV_OPA_COVER, 0);
            lv_obj_set_style_bg_color(segment,
                                      lv_color_hex(UI_COLOR_METER_OFF), 0);
            lv_obj_clear_flag(segment,
                              LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
            rc_set_visible(segment, false);
            s_meter[i] = segment;
        }
    }

    s_hint_label = lv_label_create(s_screen);
    if (s_hint_label != NULL) {
        lv_label_set_text(s_hint_label, "STARTING AUDIO");
        lv_obj_set_style_text_font(s_hint_label, UI_FONT_CAPTION, 0);
        lv_obj_set_style_text_color(s_hint_label,
                                    lv_color_hex(UI_COLOR_MUTED_STRONG), 0);
        lv_obj_align(s_hint_label, LV_ALIGN_CENTER, 0,
                     (lv_coord_t)(RC_HINT_CENTER_Y - UI_SCREEN_H / 2));
    }

    s_main_btn = rc_make_round_button(
        s_screen, "WAIT", RC_PRIMARY_DIAMETER, 0,
        RC_MAIN_CENTER_Y - UI_SCREEN_H / 2, UI_COLOR_SURFACE_RAISED,
        UI_COLOR_MUTED_STRONG, UI_FONT_BODY, rc_main_clicked);
    s_main_label = (s_main_btn != NULL) ? lv_obj_get_child(s_main_btn, 0) : NULL;
    s_main_glyph = (s_main_btn != NULL) ? lv_obj_create(s_main_btn) : NULL;
    if (s_main_glyph != NULL) {
        lv_obj_set_size(s_main_glyph, 22, 22);
        lv_obj_set_style_radius(s_main_glyph, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_border_width(s_main_glyph, 0, 0);
        lv_obj_set_style_pad_all(s_main_glyph, 0, 0);
        lv_obj_set_style_bg_opa(s_main_glyph, LV_OPA_COVER, 0);
        lv_obj_set_style_bg_color(s_main_glyph,
                                  lv_color_hex(UI_COLOR_ALERT), 0);
        lv_obj_clear_flag(s_main_glyph,
                          LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_center(s_main_glyph);
        rc_set_visible(s_main_glyph, false);
    }
    s_play_btn = rc_make_round_button(
        s_screen, LV_SYMBOL_PLAY, RC_SECONDARY_DIAMETER, RC_PLAY_CENTER_X,
        RC_SECONDARY_CENTER_Y - UI_SCREEN_H / 2, UI_COLOR_SURFACE_RAISED,
        UI_COLOR_ACCENT_SOFT, UI_FONT_TITLE, rc_play_clicked);
    s_play_label = (s_play_btn != NULL) ? lv_obj_get_child(s_play_btn, 0) : NULL;
    s_delete_btn = rc_make_round_button(
        s_screen, LV_SYMBOL_TRASH, RC_SECONDARY_DIAMETER, RC_DELETE_CENTER_X,
        RC_SECONDARY_CENTER_Y - UI_SCREEN_H / 2, UI_COLOR_SURFACE_RAISED,
        UI_COLOR_MUTED_STRONG, UI_FONT_TITLE, rc_delete_clicked);
    s_delete_label = (s_delete_btn != NULL)
        ? lv_obj_get_child(s_delete_btn, 0) : NULL;

    if (s_mode_strip == NULL || s_mode_label == NULL ||
        s_time_label == NULL || s_status_label == NULL ||
        s_hint_label == NULL || s_main_btn == NULL || s_play_btn == NULL ||
        s_delete_btn == NULL || s_main_glyph == NULL) {
        return false;
    }

    s_have_view = false;
    s_have_ring = false;
    s_meter_visible_shown = false;
    s_meter_lit_shown = 255u;
    s_delete_armed_shown = false;
    s_last_time[0] = '\0';
    record_card_ui_delete_guard_reset(&s_delete_guard);
    rc_set_visible(s_play_btn, false);
    rc_set_visible(s_delete_btn, false);
    rc_set_main_enabled(false);
    rc_style_secondary_buttons(false);
    rc_arm_mode_info();
    rc_refresh();
    rc_refresh_ring();

    s_text_timer = lv_timer_create(rc_text_tick, RC_UI_TEXT_TICK_MS, NULL);
    s_ring_timer = lv_timer_create(rc_ring_tick, RC_UI_RING_TICK_MS, NULL);
    return s_text_timer != NULL && s_ring_timer != NULL;
}

#if defined(SIM_FEATURE_DEMO)
bool record_card_ui_sim_build(void)
{
    if (!rc_build_page()) {
        rc_free_page();
        return false;
    }
    lv_scr_load_anim(s_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, true);
    return true;
}
#else
void record_card_page_enter_async(void)
{
    if (!record_card_service_enter()) {
        liot_trace(RC_UI_TAG " enter declined\n");
        app_menu_go_home();
        return;
    }
    if (s_screen != NULL && lv_obj_is_valid(s_screen)) {
        rc_arm_mode_info();
        lv_scr_load_anim(s_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);
        app_menu_page_shown(s_screen);
        rc_refresh();
        return;
    }
    if (!rc_build_page()) {
        liot_trace(RC_UI_TAG " page build failed\n");
        app_menu_go_home();
        return;
    }
    /* Keep the drawer home screen alive. The drawer overlay is deleted
     * asynchronously after the tap, so auto-deleting its parent here would let
     * LVGL's deferred delete run on freed memory (same rule as app_menu_show). */
    lv_scr_load_anim(s_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);
    app_menu_page_shown(s_screen);
    liot_trace(RC_UI_TAG " page shown\n");
}

void record_card_page_leave(void)
{
    record_card_service_leave();
    rc_free_page();
    liot_trace(RC_UI_TAG " page left\n");
}
#endif
