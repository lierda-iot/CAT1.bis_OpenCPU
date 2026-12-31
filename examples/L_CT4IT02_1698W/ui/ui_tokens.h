/*
 * ui_tokens.h - the single definition of this board's look.
 *
 * Every page used to carry its own palette, its own spacing and its own idea of
 * where a title sits. Three pages had already converged on the same six colours
 * (the earliest page prototypes, measured 2026-11-25), so
 * this header records the look that exists instead of proposing a new one: the
 * colour a page draws is a reference from now on, not a copy.
 *
 * Rules that keep it honest:
 *   - no LVGL dependency: the tokens are plain integers, so a host test can
 *     include this header without a display;
 *   - a page that includes this header must not write a raw 0xRRGGBB literal
 *     (the l0 case "l0_ui_tokens_no_raw_hex" enforces it);
 *   - the round panel only shows the inscribed circle: layout inside
 *     UI_SAFE_DIAMETER, not inside the full square.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_TOKENS_H
#define UI_TOKENS_H

/* =========================================================================
 * Geometry
 * ========================================================================= */

/* Panel: 360x360 GC9B72 over QSPI. */
#define UI_SCREEN_W                 360
#define UI_SCREEN_H                 360

/* The visible area is a circle, so the usable box is the inscribed square.
 * 360 / sqrt(2) = 254.5; rounding down keeps a margin off the bezel. */
#define UI_SAFE_DIAMETER            254
#define UI_SAFE_RADIUS              (UI_SAFE_DIAMETER / 2)

/* =========================================================================
 * Palette (RGB888; converted with lv_color_hex)
 *
 * Measured from the pages that already passed on hardware, so a restyle changes
 * one line here and every page that references it follows.
 * ========================================================================= */

#define UI_COLOR_BG                 0x05070Cu  /* page background */
#define UI_COLOR_SURFACE            0x0B1220u  /* card / bar track / shell */
#define UI_COLOR_SURFACE_RAISED     0x263449u  /* touchable controls on the dark page */
#define UI_COLOR_ACCENT             0x22D3EEu  /* primary progress, cyan */
#define UI_COLOR_ACCENT_SOFT        0x6AC5D8u  /* calmer cyan for the recorder */
#define UI_COLOR_ACCENT_ALT         0x4ADE80u  /* complete / charging, green */
#define UI_COLOR_TEXT               0xF8FAFCu  /* primary text */
#define UI_COLOR_MUTED              0x64748Bu  /* secondary text, hints */
#define UI_COLOR_MUTED_STRONG       0xAAB6BDu  /* secondary text with more contrast */
#define UI_COLOR_RING_TRACK         0x140F22u  /* dark track for the edge ring */
#define UI_COLOR_METER_OFF          0x1D1733u  /* unlit level-meter segment */
#define UI_COLOR_WARN               0xF87171u  /* fault */
#define UI_COLOR_ALERT              0xFF866Bu  /* stop / destructive confirmation */
#define UI_COLOR_HIGHLIGHT          0xFFD166u  /* attention mark (bolt, badge) */

/* =========================================================================
 * Spacing and radii (4-pixel grid)
 * ========================================================================= */

#define UI_SPACE_XS                 4
#define UI_SPACE_SM                 8
#define UI_SPACE_MD                 12
#define UI_SPACE_LG                 16
#define UI_SPACE_XL                 24

#define UI_RADIUS_SM                8
#define UI_RADIUS_MD                16
#define UI_RADIUS_LG                24

/* =========================================================================
 * Widget metrics (the shapes already accepted on screen)
 * ========================================================================= */

#define UI_BAR_W                    280
#define UI_BAR_H                    28
#define UI_LIST_ROW_W               300
#define UI_LIST_ROW_H               44

/* Vertical anchors, measured from the edge they align to. The progress page
 * that passed hardware acceptance uses exactly these offsets: title 30 px below
 * the top, number 30 px above the centre, bar 70 px below it, hint 34 px above
 * the bottom. */
#define UI_LAYOUT_TITLE_Y           30
#define UI_LAYOUT_BIG_Y             (-30)
#define UI_LAYOUT_BAR_Y             70
#define UI_LAYOUT_HINT_Y            (-34)
/* The page index sits under the title, not on the hint line: the hint line
 * belongs to the page, and two labels on one anchor print on top of each
 * other (seen on the panel 2026-11-25). */
#define UI_LAYOUT_INDEX_Y           (UI_LAYOUT_TITLE_Y + 20)

/* =========================================================================
 * Backlight
 *
 * The panel driver takes a percentage and inverts the PWM internally, so a page
 * never touches a raw duty value: ask for "brighter" as a bigger number.
 * 85 is what demo_progress_bar ships; the dex page uses 90.
 * ========================================================================= */

#define UI_BACKLIGHT_FULL           85
#define UI_BACKLIGHT_DIM            30

#endif /* UI_TOKENS_H */
