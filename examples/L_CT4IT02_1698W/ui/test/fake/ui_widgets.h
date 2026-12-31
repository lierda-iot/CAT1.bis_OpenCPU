/*
 * fake/ui_widgets.h - the same widget API a page talks to, backed by a recorder.
 *
 * A page's job is to say what to draw and what to do with input; whether lvgl
 * puts the label at y=40 is not the page's business. Faking the widget layer
 * therefore tests the part that actually goes wrong in a generated page: wrong
 * order, wrong text, wrong value, nothing freed on exit.
 *
 * The fake lives under test/fake/ and is reached by putting that directory first
 * on the include path, so a page compiled here sees this header instead of the
 * real one - no #ifdef in the page, no second copy of the page.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef FAKE_UI_WIDGETS_H
#define FAKE_UI_WIDGETS_H

#include <stdbool.h>
#include <stdint.h>

#include "ui_disc.h"
#include "ui_place.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Opaque to the page, exactly like lv_obj_t; the tests name the same handle. */
typedef struct fake_obj fake_obj;
typedef struct fake_obj lv_obj_t;

typedef enum {
    FAKE_TITLE = 0,   /* ui_title() */
    FAKE_METRIC,      /* ui_metric() */
    FAKE_HINT,        /* ui_hint() */
    FAKE_INDEX,       /* ui_page_index() */
    FAKE_BAR,         /* ui_bar() */
    FAKE_ROW,         /* ui_list_row() */
    FAKE_CARD,        /* ui_card() */
    FAKE_PILL,        /* ui_pill() */
    FAKE_RING,        /* ui_ring() */
    FAKE_BADGE,       /* ui_badge() */
    FAKE_SCREEN       /* ui_screen_begin() */
} fake_kind_t;

/* Panel bring-up and capture are device-only: the fake accepts them and does
 * nothing, so a page that mentions them still compiles. */
int ui_panel_begin(const char *log_prefix);
bool ui_scrshot_capture(void);

lv_obj_t *ui_screen_begin(void);
int ui_screen_reset(void);
void ui_backlight_set(uint8_t percent);

lv_obj_t *ui_title(lv_obj_t *parent, const char *text);
lv_obj_t *ui_metric(lv_obj_t *parent, const char *text);
lv_obj_t *ui_hint(lv_obj_t *parent, const char *text);
lv_obj_t *ui_page_index(lv_obj_t *parent, const char *text);
lv_obj_t *ui_bar(lv_obj_t *parent, int32_t max_value);
void ui_bar_set(lv_obj_t *bar, int32_t value, bool accent_alt);
lv_obj_t *ui_list_row(lv_obj_t *parent, const char *text, bool selected);

lv_obj_t *ui_card(lv_obj_t *parent, ui_box_t box);
lv_obj_t *ui_pill(lv_obj_t *parent, ui_box_t box);
lv_obj_t *ui_ring(lv_obj_t *parent, ui_box_t box, int32_t thickness);
void ui_ring_set(lv_obj_t *ring, int32_t percent);
lv_obj_t *ui_badge(lv_obj_t *parent, ui_box_t box, const char *text);

/* --- recorder ------------------------------------------------------------- */

/* Clear the arena. Every test starts here, so an assertion never depends on the
 * previous test's objects. */
void fake_reset(void);

/* How many objects a page has left alive. Enter/exit symmetry is one number. */
int fake_live_count(void);

/* Last live object of a kind, or NULL. */
const fake_obj *fake_find(fake_kind_t kind);

/* Text a widget was created with (NULL when it had none). */
const char *fake_text(const fake_obj *obj);

/* Declared max of a bar, and the last value pushed into it. */
int32_t fake_bar_max(const fake_obj *bar);
int32_t fake_bar_value(const fake_obj *bar);
bool fake_bar_complete(const fake_obj *bar);

/* Backlight percentage last requested. */
uint8_t fake_backlight(void);

/* Box a shape was created with, thickness asked of a ring, and the percent last
 * pushed into it. */
ui_box_t fake_box(const fake_obj *obj);
int32_t fake_ring_thickness(const fake_obj *obj);
int32_t fake_ring_percent(const fake_obj *obj);

/* How many times the page answered an exit by cleaning the screen. */
int fake_reset_count(void);

#ifdef __cplusplus
}
#endif

#endif /* FAKE_UI_WIDGETS_H */
