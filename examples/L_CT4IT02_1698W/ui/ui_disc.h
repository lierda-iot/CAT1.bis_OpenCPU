/*
 * ui_disc.h - the panel is round, so "is this pixel visible" is arithmetic.
 *
 * The panel is a UI_SCREEN_W x UI_SCREEN_H square with a circle inscribed in
 * it. Until now a page avoided the rim by staying inside the inscribed square
 * (UI_SAFE_DIAMETER), which costs the whole corner area and cannot express
 * anything that should bleed to the edge. This module answers the question the
 * flush path actually needs:
 *
 *   ui_disc_span()    which columns of row y are inside the circle. One call
 *                     per row, used when a flush block crosses the rim.
 *   ui_disc_within()  is this single pixel inside. This is the definition; the
 *                     host test walks every pixel of the panel and proves the
 *                     span agrees with it, so the fast path cannot drift.
 *   ui_disc_inset()   how far the largest fully visible square sits from the
 *                     edge (53 px), derived from the tokens rather than typed
 *                     in twice.
 *
 * Pure arithmetic on purpose: no lvgl.h, no panel, no logging. Both functions
 * are total - they answer for any coordinate, in range or not.
 *
 * Pixel convention: a pixel is inside when its centre satisfies
 *   (2x + 1 - D)^2 + (2y + 1 - D)^2 <= D^2
 * where D is the circle diameter. Doubling keeps it in integers, and using the
 * pixel centre rather than its corner makes the two answers symmetric about the
 * middle of the screen (a corner-based test is off by one on one side).
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_DISC_H
#define UI_DISC_H

#include <stdbool.h>
#include <stdint.h>

/* The disc is the panel: the geometry is defined by the screen tokens, so a
 * caller that asks where the visible circle is gets the size with it. */
#include "ui_tokens.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Visible columns of row y, endpoints included. False when y is off the panel
 * or the row has no visible column at all (then first/last are untouched). */
bool ui_disc_span(int32_t y, int32_t *first, int32_t *last);

/* True when the pixel is inside the visible circle. */
bool ui_disc_within(int32_t x, int32_t y);

/* Inset from the panel edge to the largest square that fits the circle. */
int32_t ui_disc_inset(void);

#ifdef __cplusplus
}
#endif

#endif /* UI_DISC_H */
