/*
 * quiz_font.h - this page's 16 px Chinese font.
 *
 * .agents/tools/fonts/build_ui_font.py collects every Chinese character in this
 * directory's sources and cuts a subset out of the full CJK font; the subset is
 * the only glyph data linked into the image (about one page of text, not
 * 566 KB). Digits and Latin fall through to Montserrat 16 through the generated
 * font's own .fallback, so "3/10" needs no second font.
 *
 * If a source gains a character without the font being regenerated, the
 * "ui font unit" gate fails with the exact command:
 *
 *   python .agents/tools/fonts/build_ui_font.py --app quiz
 */
#ifndef QUIZ_FONT_H
#define QUIZ_FONT_H

#include "lvgl.h"

/* The page's 16 px font (CJK subset + Montserrat fallback). */
const lv_font_t *quiz_font_zh(void);

/* Point a label at the page font. */
void quiz_font_apply(lv_obj_t *obj);

#endif /* QUIZ_FONT_H */
