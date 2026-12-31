/*
 * ui_place.h - where things go, as arithmetic.
 *
 * A page that positions widgets by hand carries a formula: "row i is at
 * i * (height + gap) - something". Every page invents its own, none of them
 * centre properly, and none of them can be checked without a screen. This file
 * is that formula once, in integers, inside the visible circle:
 *
 *   ui_place_row()     one row of a vertical stack of `count` rows
 *   ui_place_center()  a box of a given size, centred
 *   ui_place_fits()    does this box stay inside the visible circle
 *
 * Boxes are absolute panel pixels, so a page can hand them straight to
 * lv_obj_set_pos() without adding its own offsets back in. All of it is pure: no
 * lvgl, no panel, no logging, so the host test can check every case.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_PLACE_H
#define UI_PLACE_H

#include <stdbool.h>
#include <stdint.h>

#include "ui_disc.h"
#include "ui_tokens.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    int32_t x;
    int32_t y;
    int32_t w;
    int32_t h;
} ui_box_t;

/* Most rows a stack can hold inside the visible square. Derived, not guessed:
 * the host test walks one past it and proves the row does not fit. */
#define UI_PLACE_ROW_MAX \
    ((int32_t)(((int32_t)UI_SAFE_DIAMETER + UI_SPACE_SM) \
               / ((int32_t)UI_LIST_ROW_H + UI_SPACE_SM)))

/* Row `index` of a stack of `count`, evenly spaced and centred in the visible
 * square. Returns a zero box when the stack cannot fit; ui_place_fits() says so. */
ui_box_t ui_place_row(int32_t index, int32_t count);

/* A box of that size in the middle of the visible square. */
ui_box_t ui_place_center(int32_t w, int32_t h);

/* Corner radius of a pill of that height: a pill is a rectangle whose ends are
 * half-circles, so the radius is half the height and never more. */
int32_t ui_place_pill_radius(int32_t h);

/* Ring thickness, clamped so the inner circle keeps a hole: the panel draws
 * nothing sensible when the walls meet in the middle. */
int32_t ui_place_ring_width(ui_box_t box, int32_t want);

/* True when the box is non-empty and nowhere crosses the visible circle. */
bool ui_place_fits(ui_box_t box);

#ifdef __cplusplus
}
#endif

#endif /* UI_PLACE_H */
