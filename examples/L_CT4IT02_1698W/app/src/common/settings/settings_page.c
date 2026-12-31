/**
 * @file settings_page.c
 * @brief Settings page: device controls and an About subpage.
 *
 * The page is a common system surface. The root view shows brightness, volume
 * and battery; the About view shows the version and identity fields. The two
 * views live in one LVGL screen so the menu's existing page_shown back gesture
 * stays the only exit path. Nothing here initializes the panel, codec or
 * battery task; the adapters report readiness and the page only reads/writes.
 */
#include "settings_page.h"

#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "app_menu.h"
#include "app_menu_gesture.h"
#include "app_menu_mode.h"
#include "liot_log.h"
#include "lvgl.h"
#include "settings_controls.h"
#include "settings_info.h"

#define SETTINGS_BG_COLOR          0x0B1218
#define SETTINGS_CARD_COLOR        0x131C26
#define SETTINGS_CARD_ELEVATED     0x162536
#define SETTINGS_CARD_BORDER       0x2A3B4D
#define SETTINGS_MENU_BORDER       0x3A5878
#define SETTINGS_MENU_FIELD_BG     0x1B2B3D
#define SETTINGS_TEXT_COLOR        0xEAF1F8
#define SETTINGS_MUTED_COLOR       0x9AA9BA
#define SETTINGS_ACCENT_COLOR      0x60A5FA
#define SETTINGS_SLIDER_TRACK      0x2B3644
#define SETTINGS_BUTTON_BG         0x1D2A38
#define SETTINGS_DIVIDER_COLOR     0x243447
#define SETTINGS_GREEN_COLOR       0x53C882
#define SETTINGS_WARNING_COLOR     0xF59E0B
#define SETTINGS_DIM_COLOR         0x6B7280
#define SETTINGS_MIN_BRIGHTNESS    10
#define SETTINGS_LOW_BATTERY_PCT   20
#define SETTINGS_APPLY_DELAY_MS    80
#define SETTINGS_BATTERY_REFRESH_MS 1000

/* The panel is round: keep every child inside a centered 236 px column.
 * At y=48 the circle's chord is about 244 px, leaving a safety margin. */
#define SETTINGS_COLUMN_X          62
#define SETTINGS_COLUMN_W          236
#define SETTINGS_TITLE_Y           18
#define SETTINGS_TITLE_W           150
#define SETTINGS_CARD_PAD          16
#define SETTINGS_CARD_RADIUS       18
#define SETTINGS_CARD_H            62
#define SETTINGS_BATTERY_CARD_Y    184
#define SETTINGS_BATTERY_CARD_H    60
#define SETTINGS_CARD_LABEL_Y      8
#define SETTINGS_SLIDER_OFFSET_Y   30
#define SETTINGS_SLIDER_W          204
#define SETTINGS_SLIDER_H          18
#if APP_MENU_HOME_DUAL_EFFECTIVE
#define SETTINGS_SLIDER_EXT_HIT    12
#else
#define SETTINGS_SLIDER_EXT_HIT    10
#endif
#define SETTINGS_BUTTON_W          132
#define SETTINGS_BUTTON_H          40
#define SETTINGS_BUTTON_Y          252
#define SETTINGS_BUTTON_X          ((360 - SETTINGS_BUTTON_W) / 2)
#if APP_MENU_HOME_DUAL_EFFECTIVE
/* Dual-home root: Menu first, then the existing three cards and About. */
#define SETTINGS_ROOT_BRIGHTNESS_Y 102
#define SETTINGS_ROOT_VOLUME_Y     164
#define SETTINGS_ROOT_BATTERY_Y    226
#define SETTINGS_ROOT_BRIGHTNESS_H 56
#define SETTINGS_ROOT_VOLUME_H     56
#define SETTINGS_ROOT_BATTERY_H    56
#define SETTINGS_ROOT_ABOUT_Y      288
#define SETTINGS_MENU_CARD_Y       48
#define SETTINGS_MENU_CARD_H       46
#define SETTINGS_MENU_LABEL_Y      15
#define SETTINGS_MENU_DROPDOWN_X   74
#define SETTINGS_MENU_DROPDOWN_Y   5
#define SETTINGS_MENU_DROPDOWN_W   146
#define SETTINGS_MENU_DROPDOWN_H   36
#else
#define SETTINGS_ROOT_BRIGHTNESS_Y 48
#define SETTINGS_ROOT_VOLUME_Y     116
#define SETTINGS_ROOT_BATTERY_Y    SETTINGS_BATTERY_CARD_Y
#define SETTINGS_ROOT_BRIGHTNESS_H SETTINGS_CARD_H
#define SETTINGS_ROOT_VOLUME_H     SETTINGS_CARD_H
#define SETTINGS_ROOT_BATTERY_H    SETTINGS_BATTERY_CARD_H
#define SETTINGS_ROOT_ABOUT_Y      SETTINGS_BUTTON_Y
#endif
#define SETTINGS_ABOUT_CARD_Y      46
#define SETTINGS_ABOUT_CARD_H      200
#define SETTINGS_ABOUT_ROW_Y       10
#define SETTINGS_ABOUT_ROW_H       24
#define SETTINGS_ABOUT_VERSION_H   38
#define SETTINGS_ABOUT_LABEL_X     16
#define SETTINGS_ABOUT_LABEL_W     72
#define SETTINGS_ABOUT_VALUE_X     86
#define SETTINGS_ABOUT_VALUE_W     136
#define SETTINGS_ABOUT_DIVIDER_X   16
#define SETTINGS_ABOUT_DIVIDER_W   204
#define SETTINGS_ABOUT_BACK_Y      282
#define SETTINGS_MENU_COUNT        2u
#define SETTINGS_MENU_OPTIONS      "Board map\nOne-cell"

static lv_obj_t *s_screen;
static lv_obj_t *s_root;
static lv_obj_t *s_about;
#if APP_MENU_HOME_DUAL_EFFECTIVE
static lv_obj_t *s_menu_dropdown;
static bool s_menu_dropdown_syncing;
static lv_point_t s_menu_list_press;
static bool s_menu_list_swipe_exit;
#endif
static lv_obj_t *s_brightness_slider;
static lv_obj_t *s_brightness_value;
static lv_obj_t *s_volume_slider;
static lv_obj_t *s_volume_value;
static lv_obj_t *s_battery_led;
static lv_obj_t *s_battery_bar;
static lv_obj_t *s_battery_status;
static lv_obj_t *s_info_values[SETTINGS_INFO_FIELD_COUNT];
static lv_timer_t *s_apply_timer;
static lv_timer_t *s_battery_timer;
static bool s_pending_brightness;
static bool s_pending_volume;
static int s_pending_brightness_value;
static int s_pending_volume_value;

static void settings_refresh_controls(void);
static void settings_refresh_battery(void);
static void settings_show_view(unsigned int view);

static void settings_label_set_text(lv_obj_t *label, const char *text)
{
    if (label != NULL && text != NULL) {
        lv_label_set_text(label, text);
    }
}

static lv_obj_t *settings_create_label(lv_obj_t *parent, const char *text,
                                       lv_coord_t x, lv_coord_t y)
{
    lv_obj_t *label = lv_label_create(parent);

    if (label == NULL) {
        return NULL;
    }
    lv_obj_set_style_text_color(label, lv_color_hex(SETTINGS_TEXT_COLOR), 0);
    lv_label_set_text(label, text);
    lv_obj_set_pos(label, x, y);
    return label;
}

static lv_obj_t *settings_create_value_label(lv_obj_t *parent,
                                             lv_coord_t x, lv_coord_t y,
                                             lv_coord_t width,
                                             lv_text_align_t align)
{
    lv_obj_t *label = lv_label_create(parent);

    if (label == NULL) {
        return NULL;
    }
    lv_obj_set_style_text_color(label, lv_color_hex(SETTINGS_TEXT_COLOR), 0);
    lv_obj_set_pos(label, x, y);
    lv_obj_set_width(label, width);
    lv_label_set_long_mode(label, LV_LABEL_LONG_DOT);
    lv_obj_set_style_text_align(label, align, 0);
    return label;
}

static lv_obj_t *settings_create_slider(lv_obj_t *parent,
                                        int min, int max, int value)
{
    lv_obj_t *slider = lv_slider_create(parent);

    if (slider == NULL) {
        return NULL;
    }
    lv_obj_set_size(slider, SETTINGS_SLIDER_W, SETTINGS_SLIDER_H);
    lv_obj_set_pos(slider, SETTINGS_CARD_PAD, SETTINGS_SLIDER_OFFSET_Y);
    lv_slider_set_range(slider, min, max);
    lv_slider_set_value(slider, value, LV_ANIM_OFF);
    lv_obj_set_ext_click_area(slider, SETTINGS_SLIDER_EXT_HIT);
    lv_obj_set_style_bg_opa(slider, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_bg_color(slider, lv_color_hex(SETTINGS_SLIDER_TRACK),
                              LV_PART_MAIN);
    lv_obj_set_style_radius(slider, SETTINGS_SLIDER_H / 2, LV_PART_MAIN);
    lv_obj_set_style_bg_color(slider, lv_color_hex(SETTINGS_ACCENT_COLOR),
                              LV_PART_INDICATOR);
    lv_obj_set_style_radius(slider, SETTINGS_SLIDER_H / 2,
                            LV_PART_INDICATOR);
    lv_obj_set_style_bg_color(slider, lv_color_hex(SETTINGS_TEXT_COLOR),
                              LV_PART_KNOB);
    lv_obj_set_style_radius(slider, LV_RADIUS_CIRCLE, LV_PART_KNOB);
    return slider;
}

static lv_obj_t *settings_create_title(lv_obj_t *parent, const char *text)
{
    lv_obj_t *title = settings_create_label(
        parent, text, SETTINGS_COLUMN_X + (SETTINGS_COLUMN_W - SETTINGS_TITLE_W) / 2,
        SETTINGS_TITLE_Y);

    if (title == NULL) {
        return NULL;
    }
    lv_obj_set_width(title, SETTINGS_TITLE_W);
    lv_obj_set_style_text_align(title, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_font(title, &lv_font_montserrat_16, 0);
    return title;
}

static lv_obj_t *settings_create_card(lv_obj_t *parent, lv_coord_t y,
                                      lv_coord_t height)
{
    lv_obj_t *card = lv_obj_create(parent);

    if (card == NULL) {
        return NULL;
    }
    lv_obj_remove_style_all(card);
    lv_obj_set_pos(card, SETTINGS_COLUMN_X, y);
    lv_obj_set_size(card, SETTINGS_COLUMN_W, height);
    lv_obj_clear_flag(card, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(card, LV_OBJ_FLAG_GESTURE_BUBBLE | LV_OBJ_FLAG_EVENT_BUBBLE);
    lv_obj_set_style_bg_color(card, lv_color_hex(SETTINGS_CARD_COLOR), 0);
    lv_obj_set_style_bg_opa(card, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(card, lv_color_hex(SETTINGS_CARD_BORDER), 0);
    lv_obj_set_style_border_width(card, 1, 0);
    lv_obj_set_style_border_opa(card, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(card, SETTINGS_CARD_RADIUS, 0);
    lv_obj_set_style_pad_all(card, 0, 0);
    return card;
}

static lv_obj_t *settings_create_battery_led(lv_obj_t *parent)
{
    lv_obj_t *led = lv_obj_create(parent);

    if (led == NULL) {
        return NULL;
    }
    lv_obj_remove_style_all(led);
    lv_obj_set_pos(led, SETTINGS_CARD_PAD, 11);
    lv_obj_set_size(led, 12, 12);
    lv_obj_clear_flag(led, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(led, LV_OBJ_FLAG_GESTURE_BUBBLE | LV_OBJ_FLAG_EVENT_BUBBLE);
    lv_obj_set_style_radius(led, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(led, lv_color_hex(SETTINGS_GREEN_COLOR), 0);
    lv_obj_set_style_bg_opa(led, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(led, lv_color_hex(0x1E6F50), 0);
    lv_obj_set_style_border_width(led, 2, 0);
    lv_obj_set_style_border_opa(led, LV_OPA_COVER, 0);
    return led;
}

static void settings_apply_pending(void)
{
    if (s_pending_brightness) {
        s_pending_brightness = false;
        if (settings_controls_brightness_set(
                (uint8_t)s_pending_brightness_value) != 0) {
            liot_trace("[settings] brightness set failed=%d\n",
                       s_pending_brightness_value);
        }
    }
    if (s_pending_volume) {
        s_pending_volume = false;
        if (settings_controls_volume_set(s_pending_volume_value) != 0) {
            liot_trace("[settings] volume set failed=%d\n",
                       s_pending_volume_value);
        }
    }
}

static void settings_apply_timer_cb(lv_timer_t *timer)
{
    (void)timer;
    settings_apply_pending();
    if (s_apply_timer != NULL) {
        lv_timer_pause(s_apply_timer);
    }
}

static void settings_schedule_apply(void)
{
    if (s_apply_timer == NULL) {
        return;
    }
    lv_timer_reset(s_apply_timer);
    lv_timer_resume(s_apply_timer);
}

static void settings_slider_event_cb(lv_event_t *event)
{
    lv_event_code_t code = lv_event_get_code(event);
    lv_obj_t *slider = lv_event_get_target(event);
    intptr_t which = (intptr_t)lv_event_get_user_data(event);
    int value = (int)lv_slider_get_value(slider);

    if (code == LV_EVENT_VALUE_CHANGED) {
        if (which == 1) {
            if (s_brightness_value != NULL) {
                lv_label_set_text_fmt(s_brightness_value, "%d%%", value);
            }
            s_pending_brightness_value = value;
            s_pending_brightness = true;
        } else {
            if (s_volume_value != NULL) {
                lv_label_set_text_fmt(s_volume_value, "%d%%", value);
            }
            s_pending_volume_value = value;
            s_pending_volume = true;
        }
        settings_schedule_apply();
    } else if (code == LV_EVENT_RELEASED) {
        settings_apply_pending();
        if (s_apply_timer != NULL) {
            lv_timer_pause(s_apply_timer);
        }
    }
}

static void settings_battery_timer_cb(lv_timer_t *timer)
{
    (void)timer;
    settings_refresh_battery();
}

static void settings_refresh_battery(void)
{
    settings_battery_status_t status;
    int color;

    memset(&status, 0, sizeof(status));
    settings_controls_battery_get(&status);
    if (!status.available) {
        color = SETTINGS_DIM_COLOR;
    } else if (status.state != NULL && strcmp(status.state, "Fault") == 0) {
        color = SETTINGS_DIM_COLOR;
    } else if (status.percent < SETTINGS_LOW_BATTERY_PCT) {
        color = SETTINGS_WARNING_COLOR;
    } else {
        color = SETTINGS_GREEN_COLOR;
    }

    if (s_battery_bar != NULL) {
        lv_bar_set_value(s_battery_bar,
                         status.available ? (int32_t)status.percent : 0,
                         LV_ANIM_OFF);
        lv_obj_set_style_bg_color(s_battery_bar, lv_color_hex(color),
                                  LV_PART_INDICATOR);
    }
    if (s_battery_led != NULL) {
        lv_obj_set_style_bg_color(s_battery_led, lv_color_hex(color), 0);
    }
    if (s_battery_status != NULL) {
        const char *state = status.state != NULL ? status.state : "Unavailable";

        if (status.available) {
            lv_label_set_text_fmt(s_battery_status, "%d%%  %s",
                                  status.percent, state);
        } else {
            lv_label_set_text_fmt(s_battery_status, "--  %s", state);
        }
    }
}

static void settings_refresh_controls(void)
{
    uint8_t brightness = 0;
    bool has_brightness =
        settings_controls_brightness_get(&brightness) == 0;

    if (s_brightness_slider != NULL) {
        if (has_brightness) {
            lv_slider_set_value(s_brightness_slider, (int32_t)brightness,
                                LV_ANIM_OFF);
            lv_obj_clear_state(s_brightness_slider, LV_STATE_DISABLED);
            if (s_brightness_value != NULL) {
                lv_obj_set_style_text_color(
                    s_brightness_value, lv_color_hex(SETTINGS_TEXT_COLOR), 0);
                lv_label_set_text_fmt(s_brightness_value, "%u%%",
                                      (unsigned int)brightness);
            }
        } else {
            lv_obj_add_state(s_brightness_slider, LV_STATE_DISABLED);
            if (s_brightness_value != NULL) {
                lv_obj_set_style_text_color(
                    s_brightness_value, lv_color_hex(SETTINGS_DIM_COLOR), 0);
                lv_label_set_text(s_brightness_value, "Unavailable");
            }
        }
    }

    if (s_volume_slider != NULL) {
        if (settings_controls_volume_available()) {
            int volume = settings_controls_volume_get();

            if (volume < 0) {
                volume = 0;
            } else if (volume > 100) {
                volume = 100;
            }
            lv_slider_set_value(s_volume_slider, (int32_t)volume,
                                LV_ANIM_OFF);
            lv_obj_clear_state(s_volume_slider, LV_STATE_DISABLED);
            if (s_volume_value != NULL) {
                lv_obj_set_style_text_color(
                    s_volume_value, lv_color_hex(SETTINGS_TEXT_COLOR), 0);
                lv_label_set_text_fmt(s_volume_value, "%d%%", volume);
            }
        } else {
            lv_obj_add_state(s_volume_slider, LV_STATE_DISABLED);
            if (s_volume_value != NULL) {
                lv_obj_set_style_text_color(
                    s_volume_value, lv_color_hex(SETTINGS_DIM_COLOR), 0);
                lv_label_set_text(s_volume_value, "Unavailable");
            }
        }
    }

    settings_refresh_battery();
}

static void settings_refresh_info(void)
{
    static const char *const labels[SETTINGS_INFO_FIELD_COUNT] = {
        "Project", "Version", "Module", "Product ID", "Build", "Serial",
        "IMEI",
    };
    settings_info_t info;
    const char *values[SETTINGS_INFO_FIELD_COUNT];
    unsigned int i;

    (void)labels;
    memset(&info, 0, sizeof(info));
    settings_info_load(&info);
    values[0] = info.project;
    values[1] = info.version;
    values[2] = info.module;
    values[3] = info.product_id;
    values[4] = info.build;
    values[5] = info.serial;
    values[6] = info.imei;
    for (i = 0; i < SETTINGS_INFO_FIELD_COUNT; ++i) {
        settings_label_set_text(s_info_values[i], values[i]);
    }
}

static void settings_show_about(bool show)
{
    if (s_root == NULL || s_about == NULL) {
        return;
    }
    settings_show_view(show ? 1u : 0u);
}

static void settings_about_open_cb(lv_event_t *event)
{
    if (lv_event_get_code(event) != LV_EVENT_CLICKED) {
        return;
    }
    lv_event_stop_bubbling(event);
    settings_show_about(true);
}

static void settings_about_back_cb(lv_event_t *event)
{
    if (lv_event_get_code(event) != LV_EVENT_CLICKED) {
        return;
    }
    lv_event_stop_bubbling(event);
    settings_show_about(false);
}

#if APP_MENU_HOME_DUAL_EFFECTIVE
static app_menu_home_mode_t settings_menu_mode_from_index(uint16_t index)
{
    return (index == 0u) ? APP_MENU_HOME_MODE_MAP : APP_MENU_HOME_MODE_ONECELL;
}
#endif

static void settings_refresh_menu_dropdown(void)
{
#if APP_MENU_HOME_DUAL_EFFECTIVE
    static const app_menu_home_mode_t modes[SETTINGS_MENU_COUNT] = {
        APP_MENU_HOME_MODE_MAP, APP_MENU_HOME_MODE_ONECELL,
    };
    app_menu_home_mode_t current = app_menu_home_mode_get();
    uint16_t selected = 0u;
    uint16_t i;

    if (s_menu_dropdown == NULL) {
        return;
    }
    for (i = 0u; i < SETTINGS_MENU_COUNT; ++i) {
        if (modes[i] == current) {
            selected = i;
            break;
        }
    }
    if (lv_dropdown_get_selected(s_menu_dropdown) != selected) {
        s_menu_dropdown_syncing = true;
        lv_dropdown_set_selected(s_menu_dropdown, selected);
        s_menu_dropdown_syncing = false;
    }
#endif
}

#if APP_MENU_HOME_DUAL_EFFECTIVE
static void settings_menu_dropdown_event_cb(lv_event_t *event)
{
    app_menu_home_mode_t mode;
    uint16_t index;

    if (lv_event_get_code(event) != LV_EVENT_VALUE_CHANGED ||
        s_menu_dropdown_syncing || s_menu_dropdown == NULL) {
        return;
    }
    if (s_menu_list_swipe_exit) {
        /* The same release can select an option before the screen's back
         * handler sees its upward travel. This press is an exit gesture: do
         * not change or save the mode, put the display back, and let the
         * original back handler finish the exit. */
        s_menu_list_swipe_exit = false;
        settings_refresh_menu_dropdown();
        return;
    }
    index = lv_dropdown_get_selected(s_menu_dropdown);
    if (index >= SETTINGS_MENU_COUNT) {
        settings_refresh_menu_dropdown();
        return;
    }
    mode = settings_menu_mode_from_index(index);
    if (!app_menu_home_mode_available(mode) ||
        !app_menu_home_mode_set(mode)) {
        liot_trace("[settings] home mode set failed %d", (int)mode);
        settings_refresh_menu_dropdown();
        return;
    }
    settings_refresh_menu_dropdown();
    liot_trace("[settings] home mode selected=%s stay=1",
               mode == APP_MENU_HOME_MODE_MAP ? "map" : "onecell");
}

/* The dropdown list is a screen-level child and the Settings back handler also
 * watches upward travel on it. Keep the original bubbling and exit path; this
 * preprocess callback only records whether the current list press will exit,
 * so VALUE_CHANGED can ignore the release-sourced selection of that gesture. */
static void settings_menu_list_guard_cb(lv_event_t *event)
{
    lv_event_code_t code = lv_event_get_code(event);
    lv_indev_t *indev = lv_indev_get_act();
    lv_point_t point;
    lv_coord_t dx;
    lv_coord_t dy;
    bool far_enough;

    if (code != LV_EVENT_PRESSED && code != LV_EVENT_PRESSING &&
        code != LV_EVENT_RELEASED && code != LV_EVENT_PRESS_LOST) {
        return;
    }
    if (code == LV_EVENT_PRESS_LOST) {
        s_menu_list_swipe_exit = false;
        return;
    }
    if (indev == NULL) {
        return;
    }
    lv_indev_get_point(indev, &point);
    if (code == LV_EVENT_PRESSED) {
        s_menu_list_press = point;
        s_menu_list_swipe_exit = false;
        return;
    }
    dx = LV_ABS(point.x - s_menu_list_press.x);
    dy = LV_ABS(point.y - s_menu_list_press.y);
    far_enough = (dx >= APP_MENU_SWIPE_LIMIT || dy >= APP_MENU_SWIPE_LIMIT);
    s_menu_list_swipe_exit =
        far_enough &&
        app_menu_gesture_dir_from_travel(s_menu_list_press, point) == LV_DIR_TOP;
}
#endif

static void settings_menu_dropdown_close(void)
{
#if APP_MENU_HOME_DUAL_EFFECTIVE
    if (s_menu_dropdown != NULL && lv_dropdown_is_open(s_menu_dropdown)) {
        lv_dropdown_close(s_menu_dropdown);
    }
#endif
}

static void settings_show_view(unsigned int view)
{
    lv_obj_t *views[2] = {s_root, s_about};
    unsigned int i;

    if (s_screen == NULL) return;
    settings_menu_dropdown_close();
    for (i = 0; i < 2u; ++i) {
        if (views[i] == NULL) continue;
        if (i == view) {
            lv_obj_clear_flag(views[i], LV_OBJ_FLAG_HIDDEN);
            lv_obj_move_foreground(views[i]);
        } else {
            lv_obj_add_flag(views[i], LV_OBJ_FLAG_HIDDEN);
        }
    }
    if (view == 1u) settings_refresh_info();
    if (view == 0u) settings_refresh_menu_dropdown();
}

static lv_obj_t *settings_create_button(lv_obj_t *parent, const char *text,
                                        lv_coord_t x, lv_coord_t y,
                                        lv_coord_t w, lv_coord_t h,
                                        lv_event_cb_t cb)
{
    lv_obj_t *btn = lv_btn_create(parent);
    lv_obj_t *label;

    if (btn == NULL) {
        return NULL;
    }
    lv_obj_set_pos(btn, x, y);
    lv_obj_set_size(btn, w, h);
    lv_obj_set_style_radius(btn, h / 2, 0);
    lv_obj_set_style_bg_color(btn, lv_color_hex(SETTINGS_BUTTON_BG), 0);
    lv_obj_set_style_bg_color(btn, lv_color_hex(SETTINGS_ACCENT_COLOR),
                              LV_STATE_PRESSED);
    lv_obj_set_style_border_color(btn, lv_color_hex(SETTINGS_CARD_BORDER), 0);
    lv_obj_set_style_border_color(btn, lv_color_hex(SETTINGS_ACCENT_COLOR),
                                  LV_STATE_PRESSED);
    lv_obj_set_style_border_width(btn, 1, 0);
    lv_obj_set_style_border_opa(btn, LV_OPA_COVER, 0);
    lv_obj_clear_flag(btn, LV_OBJ_FLAG_EVENT_BUBBLE);
    lv_obj_add_event_cb(btn, cb, LV_EVENT_CLICKED, NULL);
    label = lv_label_create(btn);
    if (label != NULL) {
        lv_obj_set_style_text_color(label, lv_color_hex(SETTINGS_TEXT_COLOR), 0);
        lv_obj_set_style_text_font(label, &lv_font_montserrat_16, 0);
        lv_label_set_text(label, text);
        lv_obj_center(label);
    }
    return btn;
}

#if APP_MENU_HOME_DUAL_EFFECTIVE
static void settings_build_menu_card(lv_obj_t *parent)
{
    lv_obj_t *card;
    lv_obj_t *label;
    lv_obj_t *dropdown;
    lv_obj_t *list;

    card = settings_create_card(parent, SETTINGS_MENU_CARD_Y,
                                SETTINGS_MENU_CARD_H);
    if (card == NULL) {
        return;
    }
    lv_obj_set_style_bg_color(card, lv_color_hex(SETTINGS_CARD_ELEVATED), 0);
    lv_obj_set_style_border_color(card, lv_color_hex(SETTINGS_MENU_BORDER), 0);
    label = settings_create_label(card, "Menu", SETTINGS_CARD_PAD,
                                  SETTINGS_MENU_LABEL_Y);
    if (label != NULL) {
        lv_obj_set_style_text_color(label, lv_color_hex(SETTINGS_MUTED_COLOR),
                                    0);
    }
    dropdown = lv_dropdown_create(card);
    if (dropdown == NULL) {
        return;
    }
    s_menu_dropdown = dropdown;
    lv_obj_set_pos(dropdown, SETTINGS_MENU_DROPDOWN_X, SETTINGS_MENU_DROPDOWN_Y);
    lv_obj_set_size(dropdown, SETTINGS_MENU_DROPDOWN_W,
                    SETTINGS_MENU_DROPDOWN_H);
    lv_obj_set_style_bg_color(dropdown, lv_color_hex(SETTINGS_MENU_FIELD_BG),
                              LV_PART_MAIN);
    lv_obj_set_style_bg_opa(dropdown, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_border_color(dropdown,
                                  lv_color_hex(SETTINGS_MENU_BORDER),
                                  LV_PART_MAIN);
    lv_obj_set_style_border_width(dropdown, 1, LV_PART_MAIN);
    lv_obj_set_style_border_opa(dropdown, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_radius(dropdown, 12, LV_PART_MAIN);
    lv_obj_set_style_pad_top(dropdown, 5, LV_PART_MAIN);
    lv_obj_set_style_pad_bottom(dropdown, 5, LV_PART_MAIN);
    lv_obj_set_style_pad_left(dropdown, 10, LV_PART_MAIN);
    lv_obj_set_style_pad_right(dropdown, 8, LV_PART_MAIN);
    lv_obj_set_style_shadow_width(dropdown, 0, LV_PART_MAIN);
    lv_obj_set_style_text_color(dropdown, lv_color_hex(SETTINGS_TEXT_COLOR),
                                LV_PART_MAIN);
    lv_obj_set_style_text_color(dropdown, lv_color_hex(SETTINGS_ACCENT_COLOR),
                                LV_PART_INDICATOR);
    lv_obj_set_style_text_font(dropdown, &lv_font_montserrat_16, LV_PART_MAIN);
    lv_dropdown_set_dir(dropdown, LV_DIR_BOTTOM);
    lv_dropdown_set_options_static(dropdown, SETTINGS_MENU_OPTIONS);
    lv_obj_add_event_cb(dropdown, settings_menu_dropdown_event_cb,
                        LV_EVENT_VALUE_CHANGED, NULL);
    list = lv_dropdown_get_list(dropdown);
    if (list != NULL) {
        lv_obj_set_style_bg_color(list, lv_color_hex(SETTINGS_CARD_COLOR),
                                  LV_PART_MAIN);
        lv_obj_set_style_bg_opa(list, LV_OPA_COVER, LV_PART_MAIN);
        lv_obj_set_style_border_color(list,
                                      lv_color_hex(SETTINGS_MENU_BORDER),
                                      LV_PART_MAIN);
        lv_obj_set_style_border_width(list, 1, LV_PART_MAIN);
        lv_obj_set_style_border_opa(list, LV_OPA_COVER, LV_PART_MAIN);
        lv_obj_set_style_radius(list, 12, LV_PART_MAIN);
        lv_obj_set_style_text_color(list,
                                    lv_color_hex(SETTINGS_TEXT_COLOR),
                                    LV_PART_MAIN);
        lv_obj_set_style_text_font(list, &lv_font_montserrat_16, LV_PART_MAIN);
        lv_obj_set_style_shadow_width(list, 0, LV_PART_MAIN);
        lv_obj_set_style_bg_color(list, lv_color_hex(SETTINGS_MENU_BORDER),
                                  LV_PART_SELECTED);
        lv_obj_set_style_bg_opa(list, LV_OPA_COVER, LV_PART_SELECTED);
        lv_obj_set_style_text_color(list, lv_color_hex(SETTINGS_TEXT_COLOR),
                                    LV_PART_SELECTED);
        lv_obj_add_event_cb(list, settings_menu_list_guard_cb,
                            LV_EVENT_ALL | LV_EVENT_PREPROCESS, NULL);
    }
    settings_refresh_menu_dropdown();
}
#endif

static void settings_build_root(void)
{
    lv_obj_t *section;
    lv_obj_t *btn;
    lv_obj_t *card;
    uint8_t brightness = 0;
    int brightness_value = 80;
    int volume_value = settings_controls_volume_get();

    s_root = lv_obj_create(s_screen);
    if (s_root == NULL) {
        return;
    }
    lv_obj_remove_style_all(s_root);
    lv_obj_set_size(s_root, 360, 360);
    lv_obj_set_pos(s_root, 0, 0);
    lv_obj_clear_flag(s_root, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(s_root, LV_OBJ_FLAG_GESTURE_BUBBLE | LV_OBJ_FLAG_EVENT_BUBBLE);

    (void)settings_create_title(s_root, "Settings");

#if APP_MENU_HOME_DUAL_EFFECTIVE
    settings_build_menu_card(s_root);
#endif

    /* Brightness card */
    card = settings_create_card(s_root, SETTINGS_ROOT_BRIGHTNESS_Y,
                                SETTINGS_ROOT_BRIGHTNESS_H);
    if (card == NULL) {
        return;
    }
    section = settings_create_label(card, "Brightness", SETTINGS_CARD_PAD,
                                    SETTINGS_CARD_LABEL_Y);
    if (section != NULL) {
        lv_obj_set_style_text_color(section, lv_color_hex(SETTINGS_MUTED_COLOR),
                                    0);
    }
    s_brightness_value = settings_create_value_label(
        card, SETTINGS_CARD_PAD, SETTINGS_CARD_LABEL_Y, SETTINGS_SLIDER_W,
        LV_TEXT_ALIGN_RIGHT);
    if (settings_controls_brightness_get(&brightness) == 0) {
        brightness_value = (int)brightness;
    }
    s_brightness_slider = settings_create_slider(
        card, SETTINGS_MIN_BRIGHTNESS, 100, brightness_value);
    if (s_brightness_slider != NULL) {
        lv_obj_add_event_cb(s_brightness_slider, settings_slider_event_cb,
                            LV_EVENT_ALL, (void *)(intptr_t)1);
    }

    /* Volume card */
    card = settings_create_card(s_root, SETTINGS_ROOT_VOLUME_Y,
                                SETTINGS_ROOT_VOLUME_H);
    if (card == NULL) {
        return;
    }
    section = settings_create_label(card, "Volume", SETTINGS_CARD_PAD,
                                    SETTINGS_CARD_LABEL_Y);
    if (section != NULL) {
        lv_obj_set_style_text_color(section, lv_color_hex(SETTINGS_MUTED_COLOR),
                                    0);
    }
    s_volume_value = settings_create_value_label(
        card, SETTINGS_CARD_PAD, SETTINGS_CARD_LABEL_Y, SETTINGS_SLIDER_W,
        LV_TEXT_ALIGN_RIGHT);
    if (volume_value < 0) {
        volume_value = 0;
    } else if (volume_value > 100) {
        volume_value = 100;
    }
    s_volume_slider =
        settings_create_slider(card, 0, 100, volume_value);
    if (s_volume_slider != NULL) {
        lv_obj_add_event_cb(s_volume_slider, settings_slider_event_cb,
                            LV_EVENT_ALL, (void *)(intptr_t)2);
    }

    /* Battery card: a small green LED and a green bar, both driven by the
     * existing read-only snapshot refresh. */
    card = settings_create_card(s_root, SETTINGS_ROOT_BATTERY_Y,
                                SETTINGS_ROOT_BATTERY_H);
    if (card == NULL) {
        return;
    }
    s_battery_led = settings_create_battery_led(card);
    section = settings_create_label(card, "Battery", 34, SETTINGS_CARD_LABEL_Y);
    if (section != NULL) {
        lv_obj_set_style_text_color(section, lv_color_hex(SETTINGS_MUTED_COLOR),
                                    0);
    }
    s_battery_status = settings_create_value_label(
        card, 90, SETTINGS_CARD_LABEL_Y,
        SETTINGS_COLUMN_W - 90 - SETTINGS_CARD_PAD, LV_TEXT_ALIGN_RIGHT);
    s_battery_bar = lv_bar_create(card);
    if (s_battery_bar != NULL) {
        lv_obj_set_size(s_battery_bar, SETTINGS_SLIDER_W, 9);
        lv_obj_set_pos(s_battery_bar, SETTINGS_CARD_PAD, 33);
        lv_bar_set_range(s_battery_bar, 0, 100);
        lv_bar_set_value(s_battery_bar, 0, LV_ANIM_OFF);
        lv_obj_set_style_bg_color(s_battery_bar,
                                  lv_color_hex(SETTINGS_SLIDER_TRACK),
                                  LV_PART_MAIN);
        lv_obj_set_style_bg_color(s_battery_bar,
                                  lv_color_hex(SETTINGS_GREEN_COLOR),
                                  LV_PART_INDICATOR);
        lv_obj_set_style_radius(s_battery_bar, 4, LV_PART_MAIN);
        lv_obj_set_style_radius(s_battery_bar, 5, LV_PART_INDICATOR);
    }

    /* About pill inside the round safe column. */
    btn = settings_create_button(s_root, "About", SETTINGS_BUTTON_X,
                                 SETTINGS_ROOT_ABOUT_Y, SETTINGS_BUTTON_W,
                                 SETTINGS_BUTTON_H, settings_about_open_cb);
    (void)btn;

    settings_refresh_controls();
    settings_refresh_menu_dropdown();
}

static void settings_about_divider(lv_obj_t *card, lv_coord_t y)
{
    lv_obj_t *line = lv_obj_create(card);

    if (line == NULL) {
        return;
    }
    lv_obj_remove_style_all(line);
    lv_obj_set_pos(line, SETTINGS_ABOUT_DIVIDER_X, y);
    lv_obj_set_size(line, SETTINGS_ABOUT_DIVIDER_W, 1);
    lv_obj_clear_flag(line, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(line, LV_OBJ_FLAG_GESTURE_BUBBLE | LV_OBJ_FLAG_EVENT_BUBBLE);
    lv_obj_set_style_bg_color(line, lv_color_hex(SETTINGS_DIVIDER_COLOR), 0);
    lv_obj_set_style_bg_opa(line, LV_OPA_COVER, 0);
}

static void settings_build_about(void)
{
    static const char *const labels[SETTINGS_INFO_FIELD_COUNT] = {
        "Project", "Version", "Module", "Product ID", "Build", "Serial",
        "IMEI",
    };
    lv_obj_t *back;
    lv_obj_t *card;
    lv_coord_t y = SETTINGS_ABOUT_ROW_Y;
    unsigned int i;

    s_about = lv_obj_create(s_screen);
    if (s_about == NULL) {
        return;
    }
    lv_obj_remove_style_all(s_about);
    lv_obj_set_size(s_about, 360, 360);
    lv_obj_set_pos(s_about, 0, 0);
    lv_obj_set_style_bg_color(s_about, lv_color_hex(SETTINGS_BG_COLOR), 0);
    lv_obj_set_style_bg_opa(s_about, LV_OPA_COVER, 0);
    lv_obj_clear_flag(s_about, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(s_about, LV_OBJ_FLAG_GESTURE_BUBBLE | LV_OBJ_FLAG_EVENT_BUBBLE);
    lv_obj_add_flag(s_about, LV_OBJ_FLAG_HIDDEN);

    (void)settings_create_title(s_about, "About");
    back = settings_create_button(s_about, "Back", SETTINGS_BUTTON_X,
                                  SETTINGS_ABOUT_BACK_Y, SETTINGS_BUTTON_W,
                                  SETTINGS_BUTTON_H, settings_about_back_cb);
    (void)back;

    card = settings_create_card(s_about, SETTINGS_ABOUT_CARD_Y,
                                SETTINGS_ABOUT_CARD_H);
    if (card == NULL) {
        return;
    }
    for (i = 0; i < SETTINGS_INFO_FIELD_COUNT; ++i) {
        lv_coord_t row_height =
            (i == 1u) ? SETTINGS_ABOUT_VERSION_H : SETTINGS_ABOUT_ROW_H;
        lv_obj_t *label = settings_create_label(
            card, labels[i], SETTINGS_ABOUT_LABEL_X, y);

        if (label != NULL) {
            lv_obj_set_style_text_color(label, lv_color_hex(SETTINGS_MUTED_COLOR),
                                        0);
        }
        s_info_values[i] = settings_create_value_label(
            card, SETTINGS_ABOUT_VALUE_X, y, SETTINGS_ABOUT_VALUE_W,
            LV_TEXT_ALIGN_LEFT);
        if (i == 1u && s_info_values[i] != NULL) {
            lv_label_set_long_mode(s_info_values[i], LV_LABEL_LONG_WRAP);
            lv_obj_set_height(s_info_values[i], SETTINGS_ABOUT_VERSION_H);
        }
        y += row_height;
        if (i + 1u < SETTINGS_INFO_FIELD_COUNT) {
            settings_about_divider(card, y - 4);
        }
    }
    settings_refresh_info();
}

static void settings_page_build(void)
{
    s_screen = lv_obj_create(NULL);
    if (s_screen == NULL) {
        return;
    }
    lv_obj_set_size(s_screen, 360, 360);
    lv_obj_set_style_bg_color(s_screen, lv_color_hex(SETTINGS_BG_COLOR), 0);
    lv_obj_set_style_bg_opa(s_screen, LV_OPA_COVER, 0);
    lv_obj_clear_flag(s_screen, LV_OBJ_FLAG_SCROLLABLE);

    settings_build_root();
    settings_build_about();

    s_apply_timer = lv_timer_create(settings_apply_timer_cb,
                                    SETTINGS_APPLY_DELAY_MS, NULL);
    if (s_apply_timer != NULL) {
        lv_timer_pause(s_apply_timer);
    }
    s_battery_timer = lv_timer_create(settings_battery_timer_cb,
                                      SETTINGS_BATTERY_REFRESH_MS, NULL);

    lv_scr_load_anim(s_screen, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
    app_menu_page_shown(s_screen);
    liot_trace("[settings] page shown\n");
}

void settings_page_enter(void)
{
    if (s_screen != NULL) {
        lv_scr_load_anim(s_screen, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
        settings_refresh_controls();
        settings_refresh_info();
        settings_refresh_menu_dropdown();
        app_menu_page_shown(s_screen);
        return;
    }
    settings_page_build();
}

static void settings_page_enter_async_cb(void *arg)
{
    (void)arg;
    settings_page_enter();
}

void settings_page_enter_async(void)
{
    (void)lv_async_call(settings_page_enter_async_cb, NULL);
}

void settings_page_leave(void)
{
    lv_obj_t *scr = s_screen;

    settings_menu_dropdown_close();
    settings_apply_pending();
    if (s_apply_timer != NULL) {
        lv_timer_del(s_apply_timer);
        s_apply_timer = NULL;
    }
    if (s_battery_timer != NULL) {
        lv_timer_del(s_battery_timer);
        s_battery_timer = NULL;
    }
    s_screen = NULL;
    s_root = NULL;
    s_about = NULL;
#if APP_MENU_HOME_DUAL_EFFECTIVE
    s_menu_dropdown = NULL;
    s_menu_dropdown_syncing = false;
    s_menu_list_swipe_exit = false;
#endif
    s_brightness_slider = NULL;
    s_brightness_value = NULL;
    s_volume_slider = NULL;
    s_volume_value = NULL;
    s_battery_led = NULL;
    s_battery_bar = NULL;
    s_battery_status = NULL;
    s_pending_brightness = false;
    s_pending_volume = false;
    memset(s_info_values, 0, sizeof(s_info_values));
    if (scr != NULL) {
        lv_obj_del_async(scr);
    }
    liot_trace("[settings] leave\n");
}
