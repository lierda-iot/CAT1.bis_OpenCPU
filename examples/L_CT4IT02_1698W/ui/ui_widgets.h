/*
 * ui_widgets.h - the six primitives a page needs, and the panel bring-up that
 * every screen demo used to copy.
 *
 * The point is not abstraction for its own sake: it is that "add a page" should
 * be about the page. Before this header a new screen demo started with ~120
 * lines of identical panel/QSPI/LVGL-display boilerplate plus its own palette;
 * now the boilerplate is ui_panel_begin() and the palette is ui_tokens.h.
 *
 * Everything here wraps existing LVGL and base-package calls. No new widget is
 * invented and lv_conf.h is untouched.
 *
 * Ownership: ui_panel_begin() initialises the panel, so a page that calls it
 * owns the display and must not be enabled together with another screen demo in
 * the same image (the Makefile sleep/peripheral rules and the L0 wiring cases
 * are the current guard; a page-stack contract is U2 of the UI plan).
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_WIDGETS_H
#define UI_WIDGETS_H

#include <stdbool.h>
#include <stdint.h>

#include "lvgl.h"

#include "ui_disc.h"
#include "ui_place.h"
#include "ui_scrshot.h"
#include "ui_tokens.h"

/* Fonts: the enabled set is Montserrat 12/14/16/48 (lv_conf.h). These macros
 * exist so a page says "title" instead of "montserrat_16" and a font change is
 * one edit. The CJK ladder lands here later; the names already read as roles. */
#define UI_FONT_TITLE               (&lv_font_montserrat_16)
#define UI_FONT_BODY                (&lv_font_montserrat_14)
#define UI_FONT_CAPTION             (&lv_font_montserrat_12)
#define UI_FONT_DISPLAY             (&lv_font_montserrat_48)

#ifdef __cplusplus
extern "C" {
#endif

/* Bring the panel and the LVGL display up (QSPI, backlight PWM, draw buffers,
 * tick timer). Call once from the page thread, before any widget call.
 * Returns 0 on success, -1 when a buffer allocation or the panel init fails.
 * The log prefix is the page's own tag so a bring-up failure
 * still says which page it came from. */
int ui_panel_begin(const char *log_prefix);

/* Paint the active screen with the background token and return it. */
lv_obj_t *ui_screen_begin(void);

/* Create a new screen painted exactly like ui_screen_begin()'s one, for a page
 * that lives inside the app shell: there the generated menu owns the active
 * screen, so a self-drawn page cannot draw on it. The caller owns the object
 * and is responsible for loading it (lv_scr_load_anim) and for keeping its
 * widget pointers valid while it is off screen. */
lv_obj_t *ui_screen_new(void);

/* Delete every child of the active screen. Pages call this from exit() so the
 * object count comes back to where it was before enter(). Returns 0 on success,
 * -1 when there is no active screen. */
int ui_screen_reset(void);

/* Repaint the screen and hand the pixels to ui_scrshot.c. True when the whole panel
 * was captured; a partial cover is rejected rather than emitted as half an
 * image. Costs one full repaint, so it is an on-demand action only. */
bool ui_scrshot_capture(void);

/* Backlight percentage, 0..100 (the driver inverts the PWM, so 100 is the
 * brightest). ui_panel_begin() leaves it at UI_BACKLIGHT_FULL. */
void ui_backlight_set(uint8_t percent);

/* Page furniture. Each returns the created object (NULL on allocation failure),
 * already aligned to its token anchor. */
lv_obj_t *ui_title(lv_obj_t *parent, const char *text);
lv_obj_t *ui_metric(lv_obj_t *parent, const char *text);
lv_obj_t *ui_hint(lv_obj_t *parent, const char *text);
/* Page index ("1/3"): a caption under the title. It gets its own widget
 * because the host, not the page, owns this text - and because the hint
 * line is the page's. */
lv_obj_t *ui_page_index(lv_obj_t *parent, const char *text);

/* Rounded bar with the surface track and the accent fill.
 * max_value is the range top (typically 100). */
/* Shapes a page can put under or around its text. Positions come from
 * ui_place.c (absolute panel pixels), so these take a box rather than creating a
 * layout of their own, and the round-panel mask in ui_flush_cb clips them like
 * anything else.
 *
 * There is deliberately no glyph icon: the built-in Montserrat fonts carry only
 * 24 of the 0xF0xx symbol codepoints (measured 2026-11-25), so LV_SYMBOL_* would
 * draw nothing on this board. ui_badge() is the shape-based alternative. */
lv_obj_t *ui_card(lv_obj_t *parent, ui_box_t box);
lv_obj_t *ui_pill(lv_obj_t *parent, ui_box_t box);
lv_obj_t *ui_ring(lv_obj_t *parent, ui_box_t box, int32_t thickness);
void ui_ring_set(lv_obj_t *ring, int32_t percent);
void ui_ring_set_permille(lv_obj_t *ring, int32_t permille);
/* Colour the indicator arc without writing a raw colour in the page. */
void ui_ring_set_color(lv_obj_t *ring, uint32_t rgb);
lv_obj_t *ui_badge(lv_obj_t *parent, ui_box_t box, const char *text);

/* Update a badge that is already on screen. ui_badge() creates one with fixed
 * text and colour, which is enough for a static tag but not for a live chip -
 * a status label whose word and colour change while the page runs. Both keep the
 * label centred and leave the box where it was. */
void ui_badge_set(lv_obj_t *badge, const char *text);
void ui_badge_set_color(lv_obj_t *badge, uint32_t rgb);

lv_obj_t *ui_bar(lv_obj_t *parent, int32_t max_value);

/* Set the bar value; accent_alt switches the fill to the "complete" green. */
void ui_bar_set(lv_obj_t *bar, int32_t value, bool accent_alt);

/* One selectable row for a list page (text left, optional highlight fill). */
lv_obj_t *ui_list_row(lv_obj_t *parent, const char *text, bool selected);

/* The round-panel geometry a page needs (ui_disc_inset(), ui_disc_span(),
 * ui_disc_within()) comes with this header: a page that draws through the
 * widgets above is already living inside the circle. */

#ifdef __cplusplus
}
#endif

#endif /* UI_WIDGETS_H */
