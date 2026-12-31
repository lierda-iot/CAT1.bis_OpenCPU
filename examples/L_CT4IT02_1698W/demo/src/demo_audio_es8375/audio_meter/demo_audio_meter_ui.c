/*
 * demo_audio_meter_ui.c - the meter page.
 *
 * Product source: docs/internal/reference/meter-ui-and-binary-screenshot-y2lin.md. The four
 * drawing rules from that page are the interesting part of this file, because
 * each one is a bug that was paid for on the reference product:
 *
 *   1. The reading lives in a fixed-width box. ui_metric() centres a label of
 *      natural width, so "9.9" and "99.9" sit at different x and the unit beside
 *      them jumps when the reading gains a digit. Here the label has a fixed
 *      width and right alignment, so only the digits move.
 *   2. The bobbing badge is placed from its creation-time y, never from where it
 *      happens to be. demo_audio_meter_bob_y() takes that base as an argument;
 *      there is no way to write the read-modify-write loop that walks an object
 *      off the screen.
 *   3. The popup is two sibling objects (a shadow and a body). Both are shown
 *      and hidden from one mask, so a "hidden" popup cannot leave its shadow
 *      behind as a stray dark block.
 *   4. The value, the ring, the badge colour and the statistics all come from
 *      one snapshot per tick, so the screen can never show a number that
 *      disagrees with the bar under it.
 *
 * What this page does NOT do, on purpose: it does not measure. The sampler task
 * in demo_audio_meter.c owns the codec and publishes a snapshot; this file only
 * draws it. That split is what makes the arithmetic host-testable.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 1.0
 */

#include "demo_audio_meter_ui.h"

#include <stdio.h>

#include "liot_log.h"
#include "liot_os.h"
#include "lvgl.h"

#include "ui_place.h"
#include "ui_scrshot.h"
#include "ui_tokens.h"
#include "ui_widgets.h"

#include "demo_audio_meter.h"
#include "demo_audio_meter_core.h"
#include "demo_audio_meter_screen.h"

#define DEMO_AUDIO_METER_UI_LOG         DEMO_AUDIO_METER_LOG_PREFIX

/* Layout, in panel pixels. The ring is 220 across inside a 254 px safe circle. */
#define UI_METER_RING_X                 (70)
#define UI_METER_RING_Y                 (52)
#define UI_METER_RING_SIZE              (220)
#define UI_METER_RING_THICKNESS         (12)
#define UI_METER_VALUE_W                (132)
#define UI_METER_VALUE_H                (62)
#define UI_METER_UNIT_W                 (26)
#define UI_METER_BADGE_X                (146)
#define UI_METER_BADGE_Y                (236)
#define UI_METER_BADGE_W                (68)
#define UI_METER_BADGE_H                (22)
#define UI_METER_STATS_Y                (300)
#define UI_METER_STATS_W                (200)
#define UI_METER_STATS_H                (16)

/* The popup: shadow first, body on top, both from one mask. */
#define UI_METER_POP_X                  (52)
#define UI_METER_POP_Y                  (112)
#define UI_METER_POP_W                  (256)
#define UI_METER_POP_H                  (136)
#define UI_METER_POP_SHADOW_DX          (6)
#define UI_METER_POP_SHADOW_DY          (8)
#define UI_METER_POP_SHADOW_GROW        (4)

/* Bobbing: small and slow, anchored at creation. */
#define UI_METER_BOB_AMPLITUDE          (4)
#define UI_METER_BOB_PERIOD_MS          (1600u)

/* The popup opens by itself; this page has no touch input. 50 ms per tick. */
#define UI_METER_POPUP_SHOW_TICK        (160u)
#define UI_METER_POPUP_HIDE_TICK        (240u)
#define UI_METER_POPUP_PERIOD_TICKS     (400u)

static lv_obj_t *s_ring;
static lv_obj_t *s_value;
static lv_obj_t *s_unit;
static lv_obj_t *s_badge;
static lv_obj_t *s_stats;
static lv_obj_t *s_popup_shadow;
static lv_obj_t *s_popup_body;
static lv_obj_t *s_popup_text;

static int32_t s_badge_base_y;
static uint32_t s_ticks;
static int32_t s_last_dd = -1;
static bool s_popup_visible;

/* --- helpers ------------------------------------------------------------- */

static lv_obj_t *ui_meter_box(lv_obj_t *parent, int32_t x, int32_t y, int32_t w,
                              int32_t h)
{
    lv_obj_t *box = lv_obj_create(parent);

    if (box == NULL) {
        return NULL;
    }
    lv_obj_remove_style_all(box);
    lv_obj_set_size(box, w, h);
    lv_obj_set_pos(box, x, y);
    lv_obj_clear_flag(box, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_clear_flag(box, LV_OBJ_FLAG_CLICKABLE);
    return box;
}

/* The popup shadow must be a colour that can be told apart from the page, or the
 * two-layer rule has nothing to show and a leftover layer would be invisible.
 * Derived from the tokens (midpoint of background and surface) instead of a new
 * literal, so a token change keeps the shadow in step. */
#define UI_METER_POP_CHANNEL_AVG(a, b) ((((a) & 0xFFu) + ((b) & 0xFFu)) / 2u)

static uint32_t ui_meter_pop_shadow_rgb(void)
{
    uint32_t bg = UI_COLOR_BG;
    uint32_t surface = UI_COLOR_SURFACE;
    uint32_t r = UI_METER_POP_CHANNEL_AVG((bg >> 16) & 0xFFu,
                                          (surface >> 16) & 0xFFu);
    uint32_t g = UI_METER_POP_CHANNEL_AVG((bg >> 8) & 0xFFu,
                                          (surface >> 8) & 0xFFu);
    uint32_t b = UI_METER_POP_CHANNEL_AVG(bg & 0xFFu, surface & 0xFFu);

    return (r << 16) | (g << 8) | b;
}

/* One mask decides both popup layers: this is the whole "stray block" fix. */
static void ui_meter_popup_apply(bool visible)
{
    uint32_t mask = demo_audio_meter_popup_layers(visible);

    if (!demo_audio_meter_popup_consistent(mask)) {
        /* Cannot happen through this function, and if it ever does the page
         * says so instead of leaving half a popup on the glass. */
        liot_trace(DEMO_AUDIO_METER_UI_LOG " popup mask=0x%x inconsistent\n",
                   (unsigned)mask);
        return;
    }
    if ((mask & DEMO_AUDIO_METER_LAYER_SHADOW) != 0u) {
        lv_obj_clear_flag(s_popup_shadow, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_popup_shadow, LV_OBJ_FLAG_HIDDEN);
    }
    if ((mask & DEMO_AUDIO_METER_LAYER_BODY) != 0u) {
        lv_obj_clear_flag(s_popup_body, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_popup_text, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_popup_body, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_popup_text, LV_OBJ_FLAG_HIDDEN);
    }
    s_popup_visible = visible;
}

static void ui_meter_zone_style(lv_obj_t *badge, demo_audio_meter_zone_t zone,
                                const char **text)
{
    switch (zone) {
    case DEMO_AUDIO_METER_ZONE_LOUD:
        ui_badge_set_color(badge, UI_COLOR_WARN);
        *text = "LOUD";
        break;
    case DEMO_AUDIO_METER_ZONE_NORMAL:
        ui_badge_set_color(badge, UI_COLOR_ACCENT_ALT);
        *text = "OK";
        break;
    case DEMO_AUDIO_METER_ZONE_QUIET:
    default:
        ui_badge_set_color(badge, UI_COLOR_ACCENT);
        *text = "QUIET";
        break;
    }
}

/* --- the screen ---------------------------------------------------------- */

static int ui_meter_build(void)
{
    lv_obj_t *screen = ui_screen_begin();
    lv_obj_t *title;
    lv_obj_t *value_box;
    ui_box_t ring_box = { UI_METER_RING_X, UI_METER_RING_Y, UI_METER_RING_SIZE,
                          UI_METER_RING_SIZE };
    ui_box_t badge_box = { UI_METER_BADGE_X, UI_METER_BADGE_Y, UI_METER_BADGE_W,
                           UI_METER_BADGE_H };
    ui_box_t pop_box = { UI_METER_POP_X, UI_METER_POP_Y, UI_METER_POP_W,
                         UI_METER_POP_H };

    if (screen == NULL) {
        return -1;
    }

    title = ui_title(screen, "SOUND");
    if (title == NULL) {
        return -1;
    }

    s_ring = ui_ring(screen, ring_box, UI_METER_RING_THICKNESS);
    if (s_ring == NULL) {
        return -1;
    }
    ui_ring_set(s_ring, 0);

    /* Rule 1: a fixed-width box, right aligned, so the unit beside it never
     * moves when the reading reaches three digits. */
    value_box = ui_meter_box(screen, 0, 0, UI_METER_VALUE_W + UI_METER_UNIT_W,
                             UI_METER_VALUE_H);
    if (value_box == NULL) {
        return -1;
    }
    lv_obj_align(value_box, LV_ALIGN_CENTER, 0, UI_LAYOUT_BIG_Y);

    s_value = lv_label_create(value_box);
    if (s_value == NULL) {
        return -1;
    }
    lv_obj_set_style_text_font(s_value, UI_FONT_DISPLAY, 0);
    lv_obj_set_style_text_color(s_value, lv_color_hex(UI_COLOR_TEXT), 0);
    lv_obj_set_style_text_align(s_value, LV_TEXT_ALIGN_RIGHT, 0);
    lv_obj_set_size(s_value, UI_METER_VALUE_W, UI_METER_VALUE_H);
    lv_obj_align(s_value, LV_ALIGN_LEFT_MID, 0, 0);
    lv_label_set_text(s_value, "   0.0");

    s_unit = lv_label_create(value_box);
    if (s_unit == NULL) {
        return -1;
    }
    lv_obj_set_style_text_font(s_unit, UI_FONT_BODY, 0);
    lv_obj_set_style_text_color(s_unit, lv_color_hex(UI_COLOR_MUTED), 0);
    lv_obj_align(s_unit, LV_ALIGN_RIGHT_MID, 0, 6);
    lv_label_set_text(s_unit, "dB");

    s_badge = ui_badge(screen, badge_box, "QUIET");
    if (s_badge == NULL) {
        return -1;
    }
    s_badge_base_y = lv_obj_get_y(s_badge);

    s_stats = ui_meter_box(screen, UI_SCREEN_W / 2 - UI_METER_STATS_W / 2,
                           UI_METER_STATS_Y, UI_METER_STATS_W, UI_METER_STATS_H);
    if (s_stats == NULL) {
        return -1;
    }
    {
        lv_obj_t *label = lv_label_create(s_stats);

        if (label == NULL) {
            return -1;
        }
        lv_obj_set_style_text_font(label, UI_FONT_CAPTION, 0);
        lv_obj_set_style_text_color(label, lv_color_hex(UI_COLOR_MUTED), 0);
        lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_size(label, UI_METER_STATS_W, UI_METER_STATS_H);
        lv_label_set_text(label, "peak   0.0  avg   0.0");
    }

    /* Rule 3: shadow and body as siblings, created back to front. */
    {
        ui_box_t shadow_box = {
            UI_METER_POP_X + UI_METER_POP_SHADOW_DX - UI_METER_POP_SHADOW_GROW,
            UI_METER_POP_Y + UI_METER_POP_SHADOW_DY - UI_METER_POP_SHADOW_GROW,
            UI_METER_POP_W + 2 * UI_METER_POP_SHADOW_GROW,
            UI_METER_POP_H + 2 * UI_METER_POP_SHADOW_GROW
        };

        s_popup_shadow = ui_card(screen, shadow_box);
        if (s_popup_shadow == NULL) {
            return -1;
        }
        /* Background-coloured was wrong: an invisible shadow cannot show a */
        /* moved edge, and a stray one would be undetectable. */
        lv_obj_set_style_bg_color(s_popup_shadow,
                                  lv_color_hex(ui_meter_pop_shadow_rgb()), 0);
    }
    s_popup_body = ui_card(screen, pop_box);
    if (s_popup_body == NULL) {
        return -1;
    }
    s_popup_text = lv_label_create(s_popup_body);
    if (s_popup_text == NULL) {
        return -1;
    }
    lv_obj_set_style_text_font(s_popup_text, UI_FONT_BODY, 0);
    lv_obj_set_style_text_color(s_popup_text, lv_color_hex(UI_COLOR_TEXT), 0);
    lv_obj_set_style_text_align(s_popup_text, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_center(s_popup_text);
    lv_label_set_text(s_popup_text, "SESSION\npeak   0.0\navg   0.0\n0 samples");

    ui_meter_popup_apply(false);
    return 0;
}

/* --- one tick ------------------------------------------------------------ */

static void ui_meter_refresh(const demo_audio_meter_status_t *st)
{
    char text[DEMO_AUDIO_METER_TEXT_W + 1];
    char stats[(2 * (DEMO_AUDIO_METER_TEXT_W + 1)) + 16];
    char popup[64];
    char peak[DEMO_AUDIO_METER_TEXT_W + 1];
    char avg[DEMO_AUDIO_METER_TEXT_W + 1];
    const char *zone_text = "QUIET";

    if (st->smooth_dd != s_last_dd) {
        s_last_dd = st->smooth_dd;
        (void)demo_audio_meter_format(st->smooth_dd, text, sizeof(text));
        lv_label_set_text(s_value, text);
        ui_ring_set(s_ring, (st->smooth_dd * 100) / DEMO_AUDIO_METER_MAX_DD);
    }

    ui_meter_zone_style(s_badge, (demo_audio_meter_zone_t)st->zone, &zone_text);
    ui_badge_set(s_badge, zone_text);

    (void)demo_audio_meter_format(st->peak_dd, peak, sizeof(peak));
    (void)demo_audio_meter_format(st->average_dd, avg, sizeof(avg));
    (void)snprintf(stats, sizeof(stats), "peak %s  avg %s", peak, avg);
    lv_label_set_text(lv_obj_get_child(s_stats, 0), stats);

    if (s_popup_visible) {
        (void)snprintf(popup, sizeof(popup), "SESSION\npeak %s\navg %s\n%lu samples",
                       peak, avg, (unsigned long)st->samples);
        lv_label_set_text(s_popup_text, popup);
    }

    /* Rule 2: the badge is placed from its creation-time y every tick. */
    lv_obj_set_y(s_badge,
                 demo_audio_meter_bob_y(s_ticks * DEMO_AUDIO_METER_UI_TICK_MS,
                                        s_badge_base_y, UI_METER_BOB_AMPLITUDE,
                                        UI_METER_BOB_PERIOD_MS));
}

static void ui_meter_timer_cb(lv_timer_t *timer)
{
    demo_audio_meter_status_t st;
    uint32_t phase;
    uint32_t scale;

    (void)timer;
    s_ticks++;

    if (demo_audio_meter_screen_take_request(&scale)) {
        /* Serve the screenshot from this thread: the AT handler only raised the
         * flag, because LVGL is not thread-safe. */
        (void)demo_audio_meter_screen_serve(scale);
    }

    if (!demo_audio_meter_get(&st)) {
        return;
    }
    ui_meter_refresh(&st);

    phase = s_ticks % UI_METER_POPUP_PERIOD_TICKS;
    if ((phase == UI_METER_POPUP_SHOW_TICK) && !s_popup_visible) {
        ui_meter_popup_apply(true);
    } else if ((phase == UI_METER_POPUP_HIDE_TICK) && s_popup_visible) {
        ui_meter_popup_apply(false);
    }
}

/* --- thread -------------------------------------------------------------- */

void liot_audio_meter_demo_thread(void *argument)
{
    lv_timer_t *timer;

    (void)argument;
    liot_trace(DEMO_AUDIO_METER_UI_LOG " demo start\n");

    if (ui_panel_begin(DEMO_AUDIO_METER_UI_LOG) != 0) {
        liot_trace(DEMO_AUDIO_METER_UI_LOG " panel begin failed\n");
        for (;;) {
            liot_rtos_task_sleep_ms(1000);
        }
    }
    ui_backlight_set(UI_BACKLIGHT_FULL);

    if (ui_meter_build() != 0) {
        liot_trace(DEMO_AUDIO_METER_UI_LOG " page build failed\n");
        for (;;) {
            liot_rtos_task_sleep_ms(1000);
        }
    }

    if (!demo_audio_meter_start()) {
        liot_trace(DEMO_AUDIO_METER_UI_LOG " sampler start failed\n");
    }

    timer = lv_timer_create(ui_meter_timer_cb, DEMO_AUDIO_METER_UI_TICK_MS, NULL);
    if (timer == NULL) {
        liot_trace(DEMO_AUDIO_METER_UI_LOG " timer create failed\n");
    }

    for (;;) {
        lv_task_handler();
        liot_rtos_task_sleep_ms(5);
    }
}
