/*
 * tetris_ui.c - falling-block game page for L_CT4IT02_1698W (360x360).
 *
 * What the page does: a 10x20 well,
 * pieces fall on their own, the player moves and turns them, complete rows
 * clear, and the game ends when the stack reaches the top.
 *
 * Input, adapted to one PWRKEY and a touch panel:
 *
 *   READY                any input starts a game
 *   swipe left / right   move the piece
 *   swipe down           soft drop (up to four rows per gesture)
 *   tap                  rotate clockwise
 *   PWRKEY short press   rotate (the same action without touch)
 *   PWRKEY long press    hard drop
 *   DEAD                 the first input returns to READY; a second starts
 *
 * Why the board is one custom-drawn object instead of 200 widgets: LVGL's heap
 * is 96 KiB on this build, and 200 objects would eat most of it before the
 * first frame. One object with a DRAW_MAIN callback costs no extra objects and
 * redraws only the cells whose colour changed, inside the current clip band.
 *
 * The best score is 12 bytes in the named NVM file "tetris.cfg" and is written
 * only when a run ends with a higher score.
 *
 * The labels are English because the enabled font set is Montserrat; a Chinese
 * subset would be a second page-owned font for a handful of words. The play's
 * content (the game) is language-free; the optimization plan records the gap.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */

#include "tetris_ui.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "lierda_app_main.h"
#include "liot_log.h"
#include "liot_nv.h"
#include "liot_os.h"
#include "liot_power.h"
#include "lvgl.h"

#include "tetris_core.h"
#include "ui_place.h"
#include "ui_tokens.h"
#if defined(SIM_FEATURE_DEMO)
#include "ui_touch.h"
#endif
#include "app_ui_input.h"
#include "ui_widgets.h"

#define TETRIS_LOG_PREFIX          "[tetris]"
#define TETRIS_TASK_SLEEP_MS       (5u)
#define TETRIS_TICK_MS             (50u)
#define TETRIS_BOOT_SETTLE_MS      (200u)
#define TETRIS_QUEUE_DEPTH         (8u)
#define TETRIS_LONGPRESS_MS        (2000)
#define TETRIS_TEXT_LEN            (24u)
#define TETRIS_SEED                (0x5EEDu)
#define TETRIS_NVM_FILE            "tetris.cfg"

/* Symmetric layout for the 360x360 round panel: the well is centred, the three
 * stats share one top row, and NEXT sits at the lower right. The previous
 * right-hand rail made the whole composition lean left even when the well was
 * centred. Every literal is even on purpose: the panel is fed over 4-lane QSPI
 * and a flush block that starts on an odd column (or has an odd width) arrives
 * shifted by one pixel, which shows up as a vertical colour bar. */
#define TETRIS_TITLE_Y             (16)
#define TETRIS_TITLE_W             (120)
#define TETRIS_BOARD_X             (100)
#define TETRIS_BOARD_Y             (64)
#define TETRIS_CELL_W              (16)
#define TETRIS_CELL_H              (12)
#define TETRIS_STAT_Y              (44)
#define TETRIS_STAT_VAL_Y          (43)
#define TETRIS_STAT_SCORE_X        (66)
#define TETRIS_STAT_SCORE_VAL_X    (114)
#define TETRIS_STAT_LINES_X        (158)
#define TETRIS_STAT_LINES_VAL_X    (206)
#define TETRIS_STAT_LEVEL_X        (250)
#define TETRIS_STAT_LEVEL_VAL_X    (270)
#define TETRIS_STAT_CAPTION_W      (48)
#define TETRIS_STAT_VALUE_W        (36)
#define TETRIS_STAT_LEVEL_CAP_W    (20)
#define TETRIS_STAT_LEVEL_VAL_W    (24)
#define TETRIS_NEXT_X              (58)
#define TETRIS_NEXT_Y              (234)
#define TETRIS_NEXT_CELL_PX        (8)
#define TETRIS_NEXT_LABEL_W        (36)
#define TETRIS_HINT_Y              (314)
#define TETRIS_HINT_W              (160)
#define TETRIS_OVERLAY_W           (224)
#define TETRIS_OVERLAY_H           (104)
#define TETRIS_OVERLAY_TEXT_W      (200)

/* Queue codes. The PWRKEY callback runs on a 512-byte stack, so it posts one
 * byte and the page thread does the work. */
#define TETRIS_KEY_LEFT            (1u)
#define TETRIS_KEY_RIGHT           (2u)
#define TETRIS_KEY_ROTATE          (3u)
#define TETRIS_KEY_DROP            (4u)
#define TETRIS_KEY_SOFT            (5u)

static liot_queue_t g_tetris_queue = NULL;
static tetris_state_t g_tetris_state;
/* True once the one-time bring-up (queue, board, best score, key, timer) ran.
 * The app build calls it on the first entry; the demo build calls it right after
 * the panel comes up. */
static bool g_tetris_prepared = false;

static lv_obj_t *g_tetris_board = NULL;
static lv_obj_t *g_tetris_next = NULL;
static lv_obj_t *g_tetris_score = NULL;
static lv_obj_t *g_tetris_lines = NULL;
static lv_obj_t *g_tetris_level = NULL;
static lv_obj_t *g_tetris_hint = NULL;
static lv_obj_t *g_tetris_overlay = NULL;
static lv_obj_t *g_tetris_overlay_title = NULL;
static lv_obj_t *g_tetris_overlay_line1 = NULL;
static lv_obj_t *g_tetris_overlay_line2 = NULL;

/* Cells last painted, for differential invalidation. Colour values match what
 * the draw callback would paint for the same cell, so "equal" means "nothing to
 * repaint". */
static uint8_t g_tetris_shown[TETRIS_H][TETRIS_W];
static uint32_t g_tetris_best = 0u;
static bool g_tetris_result_handled = false;

static uint32_t g_tetris_last_ms = 0u;
static bool g_tetris_key_latched = false;

static uint32_t tetris_piece_color(uint8_t type)
{
    switch (type) {
    case TETRIS_I:
        return 0x22D3EEu;
    case TETRIS_O:
        return 0xFFD166u;
    case TETRIS_T:
        return 0xA78BFAu;
    case TETRIS_S:
        return 0x4ADE80u;
    case TETRIS_Z:
        return 0xF87171u;
    case TETRIS_J:
        return 0x60A5FAu;
    case TETRIS_L:
        return 0xFB923Cu;
    default:
        return UI_COLOR_SURFACE;
    }
}

static void tetris_best_load(void)
{
    uint8_t buf[TETRIS_BEST_BYTES];
    uint32_t best = 0u;
    int got;

    got = liot_nvm_fread(TETRIS_NVM_FILE, buf, sizeof(buf), 1u);
    if ((got == (int)sizeof(buf))
        && tetris_best_parse(buf, (unsigned)sizeof(buf), &best)) {
        g_tetris_best = best;
        liot_trace("%s best load=%lu\n", TETRIS_LOG_PREFIX,
                   (unsigned long)g_tetris_best);
        return;
    }
    g_tetris_best = 0u;
    liot_trace("%s best fresh\n", TETRIS_LOG_PREFIX);
}

static void tetris_best_save(void)
{
    uint8_t buf[TETRIS_BEST_BYTES];
    unsigned len;
    int wrote;

    len = tetris_best_serialize(g_tetris_best, buf, (unsigned)sizeof(buf));
    if (len == 0u) {
        return;
    }
    wrote = liot_nvm_fwrite(TETRIS_NVM_FILE, buf, (size_t)len, 1u);
    if (wrote <= 0) {
        liot_trace("%s best save failed ret=%d\n", TETRIS_LOG_PREFIX,
                   wrote);
    }
}

static void tetris_cell_area(unsigned x, unsigned y, lv_area_t *area)
{
    lv_area_t board;

    lv_obj_get_coords(g_tetris_board, &board);
    area->x1 = board.x1 + (lv_coord_t)(x * TETRIS_CELL_W);
    area->y1 = board.y1 + (lv_coord_t)(y * TETRIS_CELL_H);
    area->x2 = area->x1 + (lv_coord_t)TETRIS_CELL_W - 1;
    area->y2 = area->y1 + (lv_coord_t)TETRIS_CELL_H - 1;
}

/* The board itself is already even (even origin, even cell), but LVGL may clip
 * or merge a cell with a neighbouring dirty label. Snap outwards before the
 * invalidation so the flush engine never sees an odd start or an odd width. */
static void tetris_invalidate_even(lv_area_t *area)
{
    if (area == NULL) {
        return;
    }
    area->x1 &= ~1;
    area->y1 &= ~1;
    area->x2 |= 1;
    area->y2 |= 1;
    if (area->x1 < 0) {
        area->x1 = 0;
    }
    if (area->y1 < 0) {
        area->y1 = 0;
    }
    if (area->x2 > (lv_coord_t)(UI_SCREEN_W - 1)) {
        area->x2 = (lv_coord_t)(UI_SCREEN_W - 1);
    }
    if (area->y2 > (lv_coord_t)(UI_SCREEN_H - 1)) {
        area->y2 = (lv_coord_t)(UI_SCREEN_H - 1);
    }
}

static void tetris_draw_cells(lv_draw_ctx_t *ctx, const lv_area_t *origin,
                              unsigned cols, unsigned rows, unsigned cell_w,
                              unsigned cell_h,
                              const tetris_state_t *state,
                              bool preview)
{
    const lv_area_t *clip = ctx->clip_area;
    lv_draw_rect_dsc_t dsc;
    unsigned x;
    unsigned y;

    lv_draw_rect_dsc_init(&dsc);
    dsc.bg_opa = LV_OPA_COVER;
    dsc.radius = 2;

    for (y = 0u; y < rows; ++y) {
        for (x = 0u; x < cols; ++x) {
            uint8_t type;
            lv_area_t box;

            box.x1 = origin->x1 + (lv_coord_t)(x * cell_w);
            box.y1 = origin->y1 + (lv_coord_t)(y * cell_h);
            box.x2 = box.x1 + (lv_coord_t)cell_w - 1;
            box.y2 = box.y1 + (lv_coord_t)cell_h - 1;

            /* Only touch cells intersecting this refresh band. A full-board
             * redraw is 200 rects; a one-cell move is two. */
            if ((clip != NULL) && (box.y1 > clip->y2)) {
                break;
            }
            if ((clip != NULL) && (box.y2 < clip->y1)) {
                continue;
            }
            if ((clip != NULL)
                && ((box.x1 > clip->x2) || (box.x2 < clip->x1))) {
                continue;
            }

            if (preview) {
                uint16_t mask = tetris_mask(state->next, 0u);

                type = ((mask & (uint16_t)(1u << (y * 4u + x))) != 0u)
                           ? state->next : 0u;
            } else {
                type = tetris_cell(state, x, y);
            }

            if (type == 0u) {
                dsc.bg_color = lv_color_hex(0x111827u);
            } else {
                dsc.bg_color = lv_color_hex(tetris_piece_color(type));
            }
            lv_draw_rect(ctx, &dsc, &box);
        }
    }
}

static void tetris_board_draw_cb(lv_event_t *e)
{
    lv_draw_ctx_t *ctx = lv_event_get_draw_ctx(e);
    lv_obj_t *obj = lv_event_get_target(e);
    lv_area_t coords;

    if (ctx == NULL) {
        return;
    }
    lv_obj_get_coords(obj, &coords);
    tetris_draw_cells(ctx, &coords, TETRIS_W, TETRIS_H,
                      TETRIS_CELL_W, TETRIS_CELL_H,
                      &g_tetris_state, false);
}

static void tetris_next_draw_cb(lv_event_t *e)
{
    lv_draw_ctx_t *ctx = lv_event_get_draw_ctx(e);
    lv_obj_t *obj = lv_event_get_target(e);
    lv_area_t coords;

    if (ctx == NULL) {
        return;
    }
    lv_obj_get_coords(obj, &coords);
    tetris_draw_cells(ctx, &coords, 4u, 4u, TETRIS_NEXT_CELL_PX,
                      TETRIS_NEXT_CELL_PX, &g_tetris_state, true);
}

static void tetris_render(void)
{
    char text[TETRIS_TEXT_LEN];
    tetris_phase_t phase;
    unsigned x;
    unsigned y;

    if ((g_tetris_board == NULL) || (g_tetris_score == NULL)) {
        return;
    }

    /* Differential: invalidate only the cells whose colour index moved. A
     * rotation changes at most 8 cells; a gravity step changes 8; a line clear
     * changes the rows above it, which is exactly what differs. */
    for (y = 0u; y < TETRIS_H; ++y) {
        for (x = 0u; x < TETRIS_W; ++x) {
            uint8_t target = tetris_cell(&g_tetris_state, x, y);

            if (target != g_tetris_shown[y][x]) {
                lv_area_t area;

                g_tetris_shown[y][x] = target;
                tetris_cell_area(x, y, &area);
                tetris_invalidate_even(&area);
                lv_obj_invalidate_area(g_tetris_board, &area);
            }
        }
    }

    (void)snprintf(text, sizeof(text), "%lu",
                   (unsigned long)g_tetris_state.score);
    lv_label_set_text(g_tetris_score, text);
    (void)snprintf(text, sizeof(text), "%lu",
                   (unsigned long)g_tetris_state.lines);
    lv_label_set_text(g_tetris_lines, text);
    (void)snprintf(text, sizeof(text), "%u", (unsigned)g_tetris_state.level);
    lv_label_set_text(g_tetris_level, text);

    if (g_tetris_next != NULL) {
        lv_obj_invalidate(g_tetris_next);
    }

    phase = tetris_phase(&g_tetris_state);
    if (g_tetris_overlay != NULL) {
        if (phase == TETRIS_READY) {
            lv_obj_clear_flag(g_tetris_overlay, LV_OBJ_FLAG_HIDDEN);
            if (g_tetris_overlay_title != NULL) {
                lv_label_set_text(g_tetris_overlay_title, "TETRIS");
            }
            if (g_tetris_overlay_line1 != NULL) {
                lv_label_set_text(g_tetris_overlay_line1, "TAP TO START");
            }
            if (g_tetris_overlay_line2 != NULL) {
                lv_label_set_text(g_tetris_overlay_line2,
                                  "SWIPE MOVE  SWIPE DOWN  TAP TURN  HOLD DROP");
            }
        } else if (phase == TETRIS_DEAD) {
            lv_obj_clear_flag(g_tetris_overlay, LV_OBJ_FLAG_HIDDEN);
            if (g_tetris_overlay_title != NULL) {
                lv_label_set_text(g_tetris_overlay_title, "GAME OVER");
            }
            if (g_tetris_overlay_line1 != NULL) {
                (void)snprintf(text, sizeof(text), "SCORE %lu",
                               (unsigned long)g_tetris_state.score);
                lv_label_set_text(g_tetris_overlay_line1, text);
            }
            if (g_tetris_overlay_line2 != NULL) {
                (void)snprintf(text, sizeof(text), "LINES %lu  BEST %lu",
                               (unsigned long)g_tetris_state.lines,
                               (unsigned long)g_tetris_best);
                lv_label_set_text(g_tetris_overlay_line2, text);
            }
        } else {
            lv_obj_add_flag(g_tetris_overlay, LV_OBJ_FLAG_HIDDEN);
        }
    }

    if (g_tetris_hint != NULL) {
        if (phase == TETRIS_READY) {
            lv_label_set_text(g_tetris_hint, "TAP TO START");
        } else if (phase == TETRIS_DEAD) {
            lv_label_set_text(g_tetris_hint, "TAP TO RESTART");
        } else {
            /* The footer box is 160 px wide; the full legend lives on the
             * READY overlay. Three words keep this line one row high so it
             * cannot overlap the board. */
            lv_label_set_text(g_tetris_hint, "SWIPE  TAP  DOWN");
        }
    }
}

/* =========================================================================
 * Input
 * ========================================================================= */

/* Runs on pwrKeyTask with a 512-byte stack: queue only, no LVGL. */
static void tetris_pwrkey_cb(liot_pwrkey_statusmode_e status)
{
    uint8_t code;

    if (g_tetris_queue == NULL) {
        return;
    }

    switch (status) {
    case LIOT_PWRKEY_PRESS:
        g_tetris_key_latched = false;
        return;
    case LIOT_PWRKEY_LONGPRESS:
        g_tetris_key_latched = true;
        code = TETRIS_KEY_DROP;
        break;
    case LIOT_PWRKEY_RELEASE:
        if (g_tetris_key_latched) {
            g_tetris_key_latched = false;
            return;
        }
        code = TETRIS_KEY_ROTATE;
        break;
    case LIOT_PWRKEY_REPEAT:
    default:
        return;
    }

    (void)liot_rtos_queue_release(g_tetris_queue, sizeof(code), &code,
                                  LIOT_NO_WAIT);
}

static void tetris_touch_cb(ui_event_t ev, int32_t x, int32_t y)
{
    uint8_t code;

    (void)x;
    (void)y;
    if (g_tetris_queue == NULL) {
        return;
    }

    switch (ev) {
    case UI_EV_SWIPE_LEFT:
        code = TETRIS_KEY_LEFT;
        break;
    case UI_EV_SWIPE_RIGHT:
        code = TETRIS_KEY_RIGHT;
        break;
    case UI_EV_SWIPE_DOWN:
        code = TETRIS_KEY_SOFT;
        break;
    case UI_EV_TAP:
        code = TETRIS_KEY_ROTATE;
        break;
    default:
        return;
    }
    (void)liot_rtos_queue_release(g_tetris_queue, sizeof(code), &code,
                                  LIOT_NO_WAIT);
}

static void tetris_finish_if_dead(void)
{
    if ((tetris_phase(&g_tetris_state) == TETRIS_DEAD)
        && !g_tetris_result_handled) {
        g_tetris_result_handled = true;
        if (g_tetris_state.score > g_tetris_best) {
            g_tetris_best = g_tetris_state.score;
            tetris_best_save();
        }
        liot_trace("%s over score=%lu lines=%lu best=%lu\n",
                   TETRIS_LOG_PREFIX,
                   (unsigned long)g_tetris_state.score,
                   (unsigned long)g_tetris_state.lines,
                   (unsigned long)g_tetris_best);
    }
}

static void tetris_apply(uint8_t code)
{
    tetris_phase_t before = tetris_phase(&g_tetris_state);
    bool changed = false;

    if (before == TETRIS_READY) {
        if (tetris_start(&g_tetris_state)) {
            changed = true;
            g_tetris_result_handled = false;
            liot_trace("%s start type=%u next=%u\n", TETRIS_LOG_PREFIX,
                       (unsigned)g_tetris_state.type,
                       (unsigned)g_tetris_state.next);
        }
    } else if (before == TETRIS_DEAD) {
        if (tetris_restart(&g_tetris_state)) {
            changed = true;
            g_tetris_result_handled = false;
            liot_trace("%s ready again\n", TETRIS_LOG_PREFIX);
        }
    } else {
        switch (code) {
        case TETRIS_KEY_LEFT:
            changed = tetris_move(&g_tetris_state, -1);
            if (changed) {
                liot_trace("%s move dir=-1 x=%d\n", TETRIS_LOG_PREFIX,
                           (int)g_tetris_state.x);
            }
            break;
        case TETRIS_KEY_RIGHT:
            changed = tetris_move(&g_tetris_state, 1);
            if (changed) {
                liot_trace("%s move dir=1 x=%d\n", TETRIS_LOG_PREFIX,
                           (int)g_tetris_state.x);
            }
            break;
        case TETRIS_KEY_ROTATE:
            changed = tetris_rotate(&g_tetris_state);
            if (changed) {
                liot_trace("%s rotate rot=%u\n", TETRIS_LOG_PREFIX,
                           (unsigned)g_tetris_state.rot);
            }
            break;
        case TETRIS_KEY_DROP:
            {
                unsigned rows = tetris_hard_drop(&g_tetris_state);

                changed = rows > 0u;
                liot_trace("%s drop rows=%u lines=%lu\n",
                           TETRIS_LOG_PREFIX, rows,
                           (unsigned long)g_tetris_state.lines);
            }
            break;
        case TETRIS_KEY_SOFT:
            {
                unsigned rows = tetris_soft_drop(&g_tetris_state, 4u);

                changed = rows > 0u;
                liot_trace("%s soft rows=%u y=%d\n",
                           TETRIS_LOG_PREFIX, rows,
                           (int)g_tetris_state.y);
            }
            break;
        default:
            return;
        }
    }

    tetris_finish_if_dead();
    if (changed || (tetris_phase(&g_tetris_state) != before)) {
        tetris_render();
    }
}

static void tetris_drain_keys(void)
{
    uint8_t code;

    while (liot_rtos_queue_wait(g_tetris_queue, &code, sizeof(code),
                                LIOT_NO_WAIT) == LIOT_SUCCESS) {
        tetris_apply(code);
    }
}

/* =========================================================================
 * Page bring-up
 * ========================================================================= */

static lv_obj_t *tetris_label(lv_obj_t *parent, int x, int y,
                              const lv_font_t *font, uint32_t color,
                              const char *text)
{
    lv_obj_t *label = lv_label_create(parent);

    if (label != NULL) {
        lv_obj_set_style_text_font(label, font, 0);
        lv_obj_set_style_text_color(label, lv_color_hex(color), 0);
        lv_label_set_text(label, text);
        lv_obj_set_pos(label, x, y);
    }
    return label;
}

/* Fixed-width label. Natural text widths are the main source of odd dirty
 * boxes ("0" is 11 px, "TAP TO START" is 101 px), so every panel value gets an
 * even box instead of letting the glyph advance decide. */
static lv_obj_t *tetris_label_w(lv_obj_t *parent, int x, int y, int width,
                                const lv_font_t *font, uint32_t color,
                                const char *text)
{
    lv_obj_t *label = tetris_label(parent, x, y, font, color, text);

    if (label != NULL) {
        lv_obj_set_width(label, (lv_coord_t)width);
        lv_label_set_long_mode(label, LV_LABEL_LONG_CLIP);
        lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_LEFT, 0);
    }
    return label;
}

static int tetris_build_page(lv_obj_t *scr)
{
    ui_box_t box;

    if (scr == NULL) {
        return -1;
    }

    {
        lv_obj_t *title = ui_title(scr, "TETRIS");

        if (title != NULL) {
            lv_obj_set_width(title, TETRIS_TITLE_W);
            lv_obj_set_style_text_align(title, LV_TEXT_ALIGN_CENTER, 0);
            lv_obj_set_style_text_color(title, lv_color_hex(UI_COLOR_TEXT), 0);
            lv_obj_align(title, LV_ALIGN_TOP_MID, 0, TETRIS_TITLE_Y);
        }
    }

    g_tetris_board = lv_obj_create(scr);
    if (g_tetris_board == NULL) {
        return -1;
    }
    lv_obj_set_pos(g_tetris_board, TETRIS_BOARD_X, TETRIS_BOARD_Y);
    lv_obj_set_size(g_tetris_board, TETRIS_W * TETRIS_CELL_W,
                    TETRIS_H * TETRIS_CELL_H);
    lv_obj_set_style_bg_color(g_tetris_board, lv_color_hex(UI_COLOR_SURFACE), 0);
    lv_obj_set_style_bg_opa(g_tetris_board, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(g_tetris_board, 0, 0);
    lv_obj_set_style_radius(g_tetris_board, 4, 0);
    lv_obj_set_style_pad_all(g_tetris_board, 0, 0);
    lv_obj_add_event_cb(g_tetris_board, tetris_board_draw_cb,
                        LV_EVENT_DRAW_MAIN, NULL);

    g_tetris_next = lv_obj_create(scr);
    if (g_tetris_next == NULL) {
        return -1;
    }
    lv_obj_set_pos(g_tetris_next, TETRIS_NEXT_X, TETRIS_NEXT_Y);
    lv_obj_set_size(g_tetris_next, 4u * TETRIS_NEXT_CELL_PX,
                    4u * TETRIS_NEXT_CELL_PX);
    lv_obj_set_style_bg_color(g_tetris_next, lv_color_hex(UI_COLOR_SURFACE), 0);
    lv_obj_set_style_border_width(g_tetris_next, 0, 0);
    lv_obj_set_style_radius(g_tetris_next, 2, 0);
    lv_obj_set_style_pad_all(g_tetris_next, 0, 0);
    lv_obj_add_event_cb(g_tetris_next, tetris_next_draw_cb,
                        LV_EVENT_DRAW_MAIN, NULL);

    (void)tetris_label_w(scr, TETRIS_NEXT_X, 218,
                         TETRIS_NEXT_LABEL_W, UI_FONT_CAPTION,
                         UI_COLOR_MUTED, "NEXT");

    (void)tetris_label_w(scr, TETRIS_STAT_SCORE_X, TETRIS_STAT_Y,
                         TETRIS_STAT_CAPTION_W, UI_FONT_CAPTION,
                         UI_COLOR_MUTED, "SCORE");
    g_tetris_score = tetris_label_w(scr, TETRIS_STAT_SCORE_VAL_X,
                                    TETRIS_STAT_VAL_Y,
                                    TETRIS_STAT_VALUE_W, UI_FONT_BODY,
                                    UI_COLOR_TEXT, "0");
    (void)tetris_label_w(scr, TETRIS_STAT_LINES_X, TETRIS_STAT_Y,
                         TETRIS_STAT_CAPTION_W, UI_FONT_CAPTION,
                         UI_COLOR_MUTED, "LINES");
    g_tetris_lines = tetris_label_w(scr, TETRIS_STAT_LINES_VAL_X,
                                    TETRIS_STAT_VAL_Y,
                                    TETRIS_STAT_VALUE_W, UI_FONT_BODY,
                                    UI_COLOR_TEXT, "0");
    (void)tetris_label_w(scr, TETRIS_STAT_LEVEL_X, TETRIS_STAT_Y,
                         TETRIS_STAT_LEVEL_CAP_W, UI_FONT_CAPTION,
                         UI_COLOR_MUTED, "LV");
    g_tetris_level = tetris_label_w(scr, TETRIS_STAT_LEVEL_VAL_X,
                                    TETRIS_STAT_VAL_Y,
                                    TETRIS_STAT_LEVEL_VAL_W, UI_FONT_BODY,
                                    UI_COLOR_TEXT, "1");

    g_tetris_hint = ui_hint(scr, "TAP TO START");
    if (g_tetris_hint != NULL) {
        lv_obj_set_width(g_tetris_hint, TETRIS_HINT_W);
        lv_obj_set_style_text_align(g_tetris_hint, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_align(g_tetris_hint, LV_ALIGN_BOTTOM_MID, 0,
                     -(UI_SCREEN_H - TETRIS_HINT_Y - 16));
    }

    /* One card serves both the READY and the DEAD screen; render() only swaps
     * the three lines. Keeping one card avoids hiding two overlapping layers
     * and keeps the object count at four. */
    box = ui_place_center(TETRIS_OVERLAY_W, TETRIS_OVERLAY_H);
    box.y -= 2;
    g_tetris_overlay = ui_card(scr, box);
    if (g_tetris_overlay == NULL) {
        return -1;
    }
    g_tetris_overlay_title = lv_label_create(g_tetris_overlay);
    g_tetris_overlay_line1 = lv_label_create(g_tetris_overlay);
    g_tetris_overlay_line2 = lv_label_create(g_tetris_overlay);
    if ((g_tetris_overlay_title == NULL) || (g_tetris_overlay_line1 == NULL)
        || (g_tetris_overlay_line2 == NULL)) {
        return -1;
    }
    lv_obj_set_width(g_tetris_overlay_title, TETRIS_OVERLAY_TEXT_W);
    lv_obj_set_style_text_align(g_tetris_overlay_title, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_font(g_tetris_overlay_title, UI_FONT_TITLE, 0);
    lv_obj_set_style_text_color(g_tetris_overlay_title,
                                lv_color_hex(UI_COLOR_TEXT), 0);
    lv_label_set_text(g_tetris_overlay_title, "TETRIS");
    lv_obj_align(g_tetris_overlay_title, LV_ALIGN_TOP_MID, 0, 10);

    lv_obj_set_width(g_tetris_overlay_line1, TETRIS_OVERLAY_TEXT_W);
    lv_obj_set_style_text_align(g_tetris_overlay_line1, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_font(g_tetris_overlay_line1, UI_FONT_BODY, 0);
    lv_obj_set_style_text_color(g_tetris_overlay_line1,
                                lv_color_hex(UI_COLOR_HIGHLIGHT), 0);
    lv_label_set_text(g_tetris_overlay_line1, "TAP TO START");
    lv_obj_align(g_tetris_overlay_line1, LV_ALIGN_TOP_MID, 0, 38);

    lv_obj_set_width(g_tetris_overlay_line2, TETRIS_OVERLAY_TEXT_W);
    lv_obj_set_style_text_font(g_tetris_overlay_line2, UI_FONT_CAPTION, 0);
    lv_obj_set_style_text_color(g_tetris_overlay_line2,
                                lv_color_hex(UI_COLOR_MUTED), 0);
    lv_obj_set_style_text_align(g_tetris_overlay_line2, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_text(g_tetris_overlay_line2,
                      "SWIPE MOVE  SWIPE DOWN  TAP TURN  HOLD DROP");
    lv_obj_align(g_tetris_overlay_line2, LV_ALIGN_BOTTOM_MID, 0, -8);

    tetris_render();
    return 0;
}

static void tetris_timer_cb(lv_timer_t *timer)
{
    uint32_t now_ms;
    uint32_t elapsed;
    unsigned fallen;

    (void)timer;
    tetris_drain_keys();
    now_ms = liot_rtos_get_system_tick();
    elapsed = now_ms - g_tetris_last_ms;
    g_tetris_last_ms = now_ms;

    fallen = tetris_tick(&g_tetris_state, elapsed);
    tetris_finish_if_dead();
    if (fallen > 0u) {
        tetris_render();
    }
}

/* Everything the page needs before it can draw or fall: the input queue, the
 * board, the stored best, the key takeover and the LVGL timer. Shared by the demo
 * thread (which owns the panel) and the app entry (where the shell owns it), so
 * neither path carries its own copy of the bring-up order. */
static bool tetris_prepare(void)
{
    if (g_tetris_prepared) {
        return true;
    }

    if (liot_rtos_queue_create(&g_tetris_queue, sizeof(uint8_t),
                               TETRIS_QUEUE_DEPTH) != LIOT_SUCCESS) {
        liot_trace("%s queue create failed\n", TETRIS_LOG_PREFIX);
        return false;
    }

    tetris_init(&g_tetris_state, TETRIS_SEED);
    tetris_best_load();

    {
        uint32_t shut_ret = (uint32_t)liot_pwrkey_shutdown_time_set(
            TETRIS_LONGPRESS_MS);
        uint32_t reg_ret = (uint32_t)liot_pwrkey_callback_register(
            tetris_pwrkey_cb);

        liot_trace("%s keyret shut=%u reg=%u\n", TETRIS_LOG_PREFIX,
                   (unsigned)shut_ret, (unsigned)reg_ret);
        if (reg_ret != (uint32_t)LIOT_POWER_POWD_SUCCESS) {
            (void)liot_pwrkey_callback_register(NULL);
            liot_trace("%s key register failed, stock restored\n",
                       TETRIS_LOG_PREFIX);
            return false;
        }
    }

    g_tetris_last_ms = liot_rtos_get_system_tick();
    {
        lv_timer_t *timer = lv_timer_create(tetris_timer_cb,
                                            TETRIS_TICK_MS, NULL);

        if (timer == NULL) {
            liot_trace("%s lv_timer_create failed\n", TETRIS_LOG_PREFIX);
            return false;
        }
    }

    liot_trace("%s ready phase=ready best=%lu\n", TETRIS_LOG_PREFIX,
               (unsigned long)g_tetris_best);

    g_tetris_prepared = true;
    return true;
}

/* The app build's screen, kept across visits: the board state lives in globals
 * and the timer keeps stepping it, so the widgets it paints must stay alive. */
static lv_obj_t *tetris_screen;
/* The input bridge registers its handlers once per
 * screen; attaching twice would deliver every tap twice. */
static bool g_tetris_bridge_attached = false;

/* App build entry point (app_desc_t.enter): the shell owns the panel and the
 * input device, so the page only builds its own screen once and shows it. */
void tetris_page_enter_async(void)
{
    if (!tetris_prepare()) {
        return;
    }

    if (tetris_screen == NULL || !lv_obj_is_valid(tetris_screen)) {
        tetris_screen = ui_screen_new();
        if (tetris_build_page(tetris_screen) != 0) {
            liot_trace("%s page build failed\n", TETRIS_LOG_PREFIX);
            if (tetris_screen != NULL && lv_obj_is_valid(tetris_screen)) {
                lv_obj_del(tetris_screen);
            }
            tetris_screen = NULL;
            return;
        }
    }

    /* The app build has no touch panel of its own: the shell's pointer
     * device already reports to the screen, so bridge its LVGL events
     * into this page's own event callback (attach once, per screen). */
    if (!g_tetris_bridge_attached) {
        app_ui_input_attach_bridge(tetris_screen, tetris_touch_cb);
        g_tetris_bridge_attached = true;
    }

    if (lv_scr_act() != tetris_screen) {
        /* The poster this replaces is the menu's; it is rebuilt on the way back,
         * so it can go. This screen stays. */
        lv_scr_load_anim(tetris_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, true);
    }
}

#if defined(SIM_FEATURE_DEMO)
/* Simulator demo entry: this image owns the panel, binds the demo touch helper
 * and runs the LVGL loop itself. App builds use the shell's LVGL device only. */
void tetris_service_thread(void *argv)
{
    (void)argv;

    liot_rtos_task_sleep_ms(TETRIS_BOOT_SETTLE_MS);

    /* Panel first: tetris_prepare() creates the LVGL timer, and LVGL has no
     * timer list before lv_init(). In the app build the shell already did it. */
    if (ui_panel_begin(TETRIS_LOG_PREFIX) != 0) {
        liot_trace("%s panel init failed\n", TETRIS_LOG_PREFIX);
        return;
    }

    if (!tetris_prepare()) {
        return;
    }

    if (tetris_build_page(ui_screen_begin()) != 0) {
        liot_trace("%s page build failed\n", TETRIS_LOG_PREFIX);
        return;
    }

    if (ui_touch_begin(TETRIS_LOG_PREFIX, tetris_touch_cb) != 0) {
        liot_trace("%s touch unavailable, key only\n", TETRIS_LOG_PREFIX);
    }

    while (1) {
        lv_task_handler();
        liot_rtos_task_sleep_ms(TETRIS_TASK_SLEEP_MS);
    }
}
#endif /* SIM_FEATURE_DEMO */
