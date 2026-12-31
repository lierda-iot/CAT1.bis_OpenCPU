/*
 * pomodoro_settings.c - see pomodoro_settings.h.
 *
 * Six 220x36 rows at y=64..280, a title at the usual top anchor and two hint
 * lines below the rows. The selected row is filled; entering edit changes the
 * row to a raised card with an accent border and the value to accent colour, so
 * the editing state is visible without adding an icon or a second page.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-15
 * @version 1.0
 */
#include "pomodoro_settings.h"

#include <stdio.h>

#include "app_menu.h"
#include "liot_log.h"
#include "app_ui_input.h"
#include "ui_tokens.h"
#include "ui_widgets.h"

#include "pomodoro_ui.h"

#define POMODORO_SETTINGS_LOG_PREFIX   "[pomodoro]"
#define SETTINGS_ROW_COUNT             (6u)
#define SETTINGS_BACK_INDEX            (5u)
#define SETTINGS_BRIGHTNESS_INDEX      (4u)
#define SETTINGS_ROW_W                 (220)
#define SETTINGS_ROW_H                 (36)
#define SETTINGS_ROW_X                 ((UI_SCREEN_W - SETTINGS_ROW_W) / 2)
#define SETTINGS_ROW_Y0                (64)
#define SETTINGS_HINT_Y1               (292)
#define SETTINGS_HINT_Y2               (314)
#define SETTINGS_VALUE_LEN             (16u)

static const char *const s_field_name[SETTINGS_ROW_COUNT] = {
    "Focus", "Short break", "Long break", "Cycles", "Brightness", "Back"
};

static lv_obj_t *s_screen;
static lv_obj_t *s_rows[SETTINGS_ROW_COUNT];
static lv_obj_t *s_names[SETTINGS_ROW_COUNT];
static lv_obj_t *s_values[SETTINGS_ROW_COUNT];
static lv_obj_t *s_hints[2];

static pomodoro_settings_host_t s_host;
static bool s_active;
static bool s_bridge_attached;
static unsigned s_index;
static bool s_editing;
static unsigned s_pending;

static unsigned field_value(const pomodoro_config_t *config, unsigned index)
{
    switch (index) {
    case 0u:
        return config->focus_min;
    case 1u:
        return config->short_break_min;
    case 2u:
        return config->long_break_min;
    case 3u:
        return config->cycles;
    case 4u:
        return config->brightness;
    default:
        return 0u;
    }
}

static void field_set(pomodoro_config_t *config, unsigned index,
                      unsigned value)
{
    switch (index) {
    case 0u:
        config->focus_min = value;
        break;
    case 1u:
        config->short_break_min = value;
        break;
    case 2u:
        config->long_break_min = value;
        break;
    case 3u:
        config->cycles = value;
        break;
    case 4u:
        config->brightness = value;
        break;
    default:
        break;
    }
}

static pomodoro_field_t field_of(unsigned index)
{
    switch (index) {
    case 1u:
        return POMODORO_FIELD_SHORT_BREAK;
    case 2u:
        return POMODORO_FIELD_LONG_BREAK;
    case 3u:
        return POMODORO_FIELD_CYCLES;
    case 4u:
        return POMODORO_FIELD_BRIGHTNESS;
    case 0u:
    default:
        return POMODORO_FIELD_FOCUS;
    }
}

static void setting_value_text(unsigned index, char *text, unsigned size)
{
    unsigned value;

    if ((text == NULL) || (size == 0u)) {
        return;
    }
    text[0] = '\0';
    if ((s_host.state == NULL) || (index == SETTINGS_BACK_INDEX)) {
        return;
    }
    value = s_editing && (index == s_index)
                ? s_pending
                : field_value(&s_host.state->config, index);
    switch (index) {
    case 0u:
    case 1u:
    case 2u:
        (void)snprintf(text, size, "%u min", value);
        break;
    case 3u:
        (void)snprintf(text, size, "%u", value);
        break;
    case 4u:
        (void)snprintf(text, size, "%u/%u", value,
                       POMODORO_MAX_BRIGHTNESS);
        break;
    default:
        break;
    }
}

static void settings_refresh(void)
{
    char text[SETTINGS_VALUE_LEN];
    const char *hint1;
    const char *hint2;
    unsigned i;

    for (i = 0u; i < SETTINGS_ROW_COUNT; i++) {
        bool selected = (i == s_index);
        bool editing = selected && s_editing;
        uint32_t name_color;
        uint32_t value_color;

        if ((s_rows[i] == NULL) || (s_names[i] == NULL)
            || (s_values[i] == NULL)) {
            continue;
        }
        if (editing) {
            lv_obj_set_style_bg_color(
                s_rows[i], lv_color_hex(UI_COLOR_SURFACE_RAISED), 0);
            lv_obj_set_style_border_width(s_rows[i], 2, 0);
            lv_obj_set_style_border_color(
                s_rows[i], lv_color_hex(UI_COLOR_ACCENT), 0);
            name_color = UI_COLOR_TEXT;
            value_color = UI_COLOR_ACCENT;
        } else if (selected) {
            lv_obj_set_style_bg_color(
                s_rows[i], lv_color_hex(UI_COLOR_ACCENT), 0);
            lv_obj_set_style_border_width(s_rows[i], 0, 0);
            name_color = UI_COLOR_BG;
            value_color = UI_COLOR_BG;
        } else {
            lv_obj_set_style_bg_color(
                s_rows[i], lv_color_hex(UI_COLOR_SURFACE), 0);
            lv_obj_set_style_border_width(s_rows[i], 0, 0);
            name_color = UI_COLOR_TEXT;
            value_color = UI_COLOR_MUTED_STRONG;
        }
        lv_obj_set_style_text_color(s_names[i], lv_color_hex(name_color), 0);
        lv_obj_set_style_text_color(s_values[i], lv_color_hex(value_color), 0);
        setting_value_text(i, text, sizeof(text));
        lv_label_set_text(s_values[i], text);
    }

    if (s_editing) {
        hint1 = "Swipe to change";
        hint2 = "Tap to save";
    } else if (s_index == SETTINGS_BACK_INDEX) {
        hint1 = "Tap to go back";
        hint2 = "";
    } else {
        hint1 = "Swipe to select";
        hint2 = "Tap to edit";
    }
    if (s_hints[0] != NULL) {
        lv_label_set_text(s_hints[0], hint1);
    }
    if (s_hints[1] != NULL) {
        lv_label_set_text(s_hints[1], hint2);
    }
}

static void settings_clear_refs(void)
{
    unsigned i;

    s_screen = NULL;
    for (i = 0u; i < SETTINGS_ROW_COUNT; i++) {
        s_rows[i] = NULL;
        s_names[i] = NULL;
        s_values[i] = NULL;
    }
    s_hints[0] = NULL;
    s_hints[1] = NULL;
    s_bridge_attached = false;
}

static bool settings_build(void)
{
    unsigned i;
    unsigned k;
    lv_obj_t *title;

    if ((s_screen != NULL) && lv_obj_is_valid(s_screen)) {
        return true;
    }
    settings_clear_refs();
    s_screen = ui_screen_new();
    if (s_screen == NULL) {
        return false;
    }

    title = ui_title(s_screen, "Settings");
    (void)title;

    for (i = 0u; i < SETTINGS_ROW_COUNT; i++) {
        lv_obj_t *row = lv_obj_create(s_screen);
        lv_obj_t *name = NULL;
        lv_obj_t *value = NULL;

        if (row != NULL) {
            lv_obj_set_pos(row, SETTINGS_ROW_X,
                           SETTINGS_ROW_Y0 + (int)i * SETTINGS_ROW_H);
            lv_obj_set_size(row, SETTINGS_ROW_W, SETTINGS_ROW_H);
            lv_obj_clear_flag(row, LV_OBJ_FLAG_SCROLLABLE);
            lv_obj_clear_flag(row, LV_OBJ_FLAG_CLICKABLE);
            lv_obj_set_style_radius(row, UI_RADIUS_SM, 0);
            lv_obj_set_style_border_width(row, 0, 0);
            lv_obj_set_style_pad_all(row, 0, 0);
            lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);

            name = lv_label_create(row);
            if (name != NULL) {
                lv_obj_set_style_text_font(name, UI_FONT_BODY, 0);
                lv_obj_set_style_text_color(
                    name, lv_color_hex(UI_COLOR_TEXT), 0);
                lv_label_set_text(name, s_field_name[i]);
                lv_obj_align(name, LV_ALIGN_LEFT_MID, 12, 0);
            }
            value = lv_label_create(row);
            if (value != NULL) {
                lv_obj_set_style_text_font(value, UI_FONT_BODY, 0);
                lv_obj_set_style_text_color(
                    value, lv_color_hex(UI_COLOR_MUTED_STRONG), 0);
                lv_label_set_text(value, "");
                lv_obj_align(value, LV_ALIGN_RIGHT_MID, -12, 0);
            }
        }
        s_rows[i] = row;
        s_names[i] = name;
        s_values[i] = value;
        if ((row == NULL) || (name == NULL) || (value == NULL)) {
            lv_obj_del(s_screen);
            settings_clear_refs();
            return false;
        }
    }

    for (k = 0u; k < 2u; k++) {
        lv_obj_t *hint = lv_label_create(s_screen);

        if (hint != NULL) {
            lv_obj_set_style_text_font(hint, UI_FONT_BODY, 0);
            lv_obj_set_style_text_color(hint, lv_color_hex(UI_COLOR_MUTED), 0);
            lv_label_set_text(hint, "");
            lv_obj_align(hint, LV_ALIGN_TOP_MID, 0,
                         (k == 0u) ? SETTINGS_HINT_Y1 : SETTINGS_HINT_Y2);
        }
        s_hints[k] = hint;
        if (hint == NULL) {
            lv_obj_del(s_screen);
            settings_clear_refs();
            return false;
        }
    }
    return true;
}

static void settings_restore_preview(void)
{
    if (s_host.state == NULL) {
        return;
    }
    if ((s_index == SETTINGS_BRIGHTNESS_INDEX) && (s_host.preview != NULL)) {
        s_host.preview(
            pomodoro_brightness_percent(s_host.state->config.brightness),
            s_host.ctx);
    }
}

static void settings_cancel(void)
{
    if (s_editing) {
        settings_restore_preview();
        s_editing = false;
    }
    settings_refresh();
}

static void settings_confirm(void)
{
    pomodoro_config_t config;
    bool changed;

    if ((!s_editing) || (s_host.state == NULL)) {
        return;
    }
    config = s_host.state->config;
    field_set(&config, s_index, s_pending);
    changed = pomodoro_set_config(s_host.state, &config);
    s_editing = false;
    liot_trace("%s settings field=%u value=%u changed=%u\n",
               POMODORO_SETTINGS_LOG_PREFIX, s_index, s_pending,
               (unsigned int)(changed ? 1u : 0u));
    if (changed && (s_host.commit != NULL)) {
        s_host.commit(s_host.ctx);
    }
    settings_refresh();
}

static void settings_close(void)
{
    settings_restore_preview();
    s_editing = false;
    s_active = false;
    if (s_host.show_main != NULL) {
        s_host.show_main(s_host.ctx);
    }
}

static void settings_step(int direction)
{
    pomodoro_config_t config;

    if (s_host.state == NULL) {
        return;
    }
    if (!s_editing) {
        if (direction > 0) {
            s_index = (s_index + 1u) % SETTINGS_ROW_COUNT;
        } else {
            s_index = (s_index + (SETTINGS_ROW_COUNT - 1u)) % SETTINGS_ROW_COUNT;
        }
        settings_refresh();
        return;
    }

    config = s_host.state->config;
    field_set(&config, s_index, s_pending);
    if (pomodoro_config_step(&config, field_of(s_index), direction)) {
        s_pending = field_value(&config, s_index);
        if ((s_index == SETTINGS_BRIGHTNESS_INDEX)
            && (s_host.preview != NULL)) {
            s_host.preview(pomodoro_brightness_percent(s_pending),
                           s_host.ctx);
        }
        settings_refresh();
    }
}

bool pomodoro_settings_open(const pomodoro_settings_host_t *host,
                            app_ui_input_cb_t bridge_cb)
{
    if (s_active) {
        return true;
    }
    if ((host == NULL) || (host->state == NULL)
        || (host->commit == NULL) || (host->show_main == NULL)) {
        return false;
    }
    if (!settings_build()) {
        liot_trace("%s settings build failed\n",
                   POMODORO_SETTINGS_LOG_PREFIX);
        return false;
    }
    if ((bridge_cb != NULL) && !s_bridge_attached) {
        app_ui_input_attach_bridge(s_screen, bridge_cb);
        s_bridge_attached = true;
    }
    s_host = *host;
    s_index = 0u;
    s_editing = false;
    s_pending = 0u;
    s_active = true;
    settings_refresh();
    lv_scr_load_anim(s_screen, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
    /* The demo build has no app shell; only the app build registers the page
     * with it for the swipe-up leave gesture. */
    if (bridge_cb != NULL) {
        app_menu_page_shown(s_screen);
    }
    liot_trace("%s settings open\n", POMODORO_SETTINGS_LOG_PREFIX);
    return true;
}

bool pomodoro_settings_active(void)
{
    return s_active;
}

void pomodoro_settings_abort(void)
{
    s_active = false;
    s_editing = false;
}

void pomodoro_settings_key(uint8_t code)
{
    if (!s_active || (s_host.state == NULL)) {
        return;
    }
    switch (code) {
    case POMODORO_KEY_TOGGLE:
        if (s_editing) {
            settings_confirm();
        } else if (s_index == SETTINGS_BACK_INDEX) {
            settings_close();
        } else {
            s_pending = field_value(&s_host.state->config, s_index);
            s_editing = true;
            settings_refresh();
        }
        break;
    case POMODORO_KEY_NEXT:
        settings_step(1);
        break;
    case POMODORO_KEY_PREV:
        settings_step(-1);
        break;
    case POMODORO_KEY_RESET:
    case POMODORO_KEY_DOWN:
        if (s_editing) {
            settings_cancel();
        } else {
            settings_close();
        }
        break;
    default:
        break;
    }
}
