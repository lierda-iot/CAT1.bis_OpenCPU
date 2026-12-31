/*
 * quiz_ui.c - "one question a day" page for L_CT4IT02_1698W (360x360).
 *
 * What the page does: the device opens straight onto one science question,
 * three choices, and after the answer it shows the right option plus a one-line
 * explanation. Totals and the best streak survive a reboot.
 *
 * Input model, adapted to this board's hardware - one PWRKEY and a touch panel
 * instead of a directional pad:
 *
 *   tap a row            answer it directly (the row a finger lands on is the
 *                        choice, which is the whole point of a touch screen)
 *   PWRKEY short press   asking: move the highlight; revealed: next card
 *   PWRKEY long press    asking: confirm the highlight; revealed: next card
 *
 * The long press is 2 s (the same value the pomodoro page uses) and takes the
 * key over, so while this page runs a long press no longer powers the module
 * off. That trade is the same one the other panel-owning demos record.
 *
 * Storage: a 22-byte record in the named customer NVM file "quiz.cfg". It is
 * written only when a card is answered or left, never on a timer. The record
 * carries its own magic, version and CRC; a corrupt or truncated file leaves
 * the page on card 1 with zero history instead of restoring a broken score.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */

#include "quiz_ui.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "lierda_app_main.h"
#include "liot_log.h"
#include "liot_nv.h"
#include "liot_os.h"
#include "liot_power.h"
#include "lvgl.h"

#include "quiz_core.h"
#include "quiz_font.h"
#include "ui_place.h"
#include "ui_tokens.h"
#if defined(SIM_FEATURE_DEMO)
#include "ui_touch.h"
#endif
#include "app_ui_input.h"
#include "ui_widgets.h"

#define QUIZ_LOG_PREFIX            "[quiz]"
#define QUIZ_NVM_FILE              "quiz.cfg"
#define QUIZ_TASK_SLEEP_MS         (5u)
#define QUIZ_TICK_MS               (100u)
#define QUIZ_BOOT_SETTLE_MS        (200u)
#define QUIZ_QUEUE_DEPTH           (8u)
#define QUIZ_LONGPRESS_MS          (2000)
#define QUIZ_SHOT_SETTLE_MS        (900u)
#define QUIZ_SHOT_SCALE            (2)
#define QUIZ_TEXT_LEN              (64u)

/* Optional on-device evidence, off by default for the same reason as the
 * pomodoro page: a full 360x360 capture costs ~253 KiB of heap and blocks the
 * page while it walks the rows out of the log port. Build with
 * -DQUIZ_SHOT_ON_BOOT=1 when a frame is actually needed. */
#ifndef QUIZ_SHOT_ON_BOOT
#define QUIZ_SHOT_ON_BOOT          (0)
#endif

/* Page geometry. Every row sits inside the 254 px safe square (x 53..307) except
 * the hint, which is centred where the circle is still 360 px tall. */
#define QUIZ_TITLE_Y               (30)
#define QUIZ_PROGRESS_Y            (50)
#define QUIZ_QUESTION_Y            (74)
#define QUIZ_QUESTION_W            (300)
#define QUIZ_OPTION_X              (40)
#define QUIZ_OPTION_W              (280)
#define QUIZ_OPTION_H              (36)
#define QUIZ_OPTION_FIRST_Y        (150)
#define QUIZ_OPTION_STEP           (42)
#define QUIZ_EXPLAIN_Y             (273)
#define QUIZ_EXPLAIN_W             (320)

/* Queue codes. The PWRKEY callback runs on a 512-byte stack, so it only posts a
 * byte; the page thread translates it. Option rows are 0..2. */
#define QUIZ_KEY_PRIMARY           (0x10u)   /* short: cycle / next */
#define QUIZ_KEY_CONFIRM           (0x11u)   /* long: confirm / next */
#define QUIZ_KEY_NEXT              (0x12u)
#define QUIZ_KEY_OPTION_BASE       (0x20u)   /* 0x20..0x22 */

static liot_queue_t g_quiz_queue = NULL;
static quiz_state_t g_quiz_state;
/* True once the one-time bring-up (queue, card, key, timer) ran. The app build
 * calls it on the first entry; the demo build calls it after the panel is up. */
static bool g_quiz_prepared = false;

static lv_obj_t *g_quiz_progress = NULL;
static lv_obj_t *g_quiz_question = NULL;
static lv_obj_t *g_quiz_explain = NULL;
static lv_obj_t *g_quiz_hint = NULL;
static lv_obj_t *g_quiz_pill[QUIZ_OPTIONS];
static lv_obj_t *g_quiz_option[QUIZ_OPTIONS];

/* Written and read on pwrKeyTask only: a long press already acted, so the
 * RELEASE that follows must not also count as a short press. */
static bool g_quiz_key_latched = false;

#if QUIZ_SHOT_ON_BOOT
static bool g_quiz_shot_done = false;
static uint32_t g_quiz_shot_due_ms = 0u;
#endif

static int32_t quiz_option_y(unsigned index)
{
    return (int32_t)QUIZ_OPTION_FIRST_Y
           + ((int32_t)index * (int32_t)QUIZ_OPTION_STEP);
}

/* Which row a touch landed on, or -1 for "not a row". Pure arithmetic over the
 * same constants the page draws with, so the hit area cannot drift from the
 * picture without both changing together. */
static int quiz_row_at(int32_t y)
{
    unsigned i;

    for (i = 0u; i < QUIZ_OPTIONS; ++i) {
        int32_t top = quiz_option_y(i);

        if ((y >= top) && (y < (top + (int32_t)QUIZ_OPTION_H))) {
            return (int)i;
        }
    }
    return -1;
}

static void quiz_save(void)
{
    uint8_t buf[QUIZ_SERIAL_BYTES];
    unsigned len;
    int wrote;

    len = quiz_serialize(&g_quiz_state, buf, (unsigned)sizeof(buf));
    if (len == 0u) {
        return;
    }
    wrote = liot_nvm_fwrite(QUIZ_NVM_FILE, buf, (size_t)len, 1u);
    if (wrote <= 0) {
        liot_trace("%s save failed ret=%d\n", QUIZ_LOG_PREFIX, wrote);
    }
}

static void quiz_load(void)
{
    uint8_t buf[QUIZ_SERIAL_BYTES];
    int got;

    got = liot_nvm_fread(QUIZ_NVM_FILE, buf, (size_t)sizeof(buf), 1u);
    if ((got == (int)sizeof(buf))
        && quiz_deserialize(&g_quiz_state, buf, (unsigned)sizeof(buf))) {
        liot_trace("%s restore index=%u answered=%u correct=%u\n",
                   QUIZ_LOG_PREFIX, (unsigned)g_quiz_state.index,
                   (unsigned)g_quiz_state.answered,
                   (unsigned)g_quiz_state.correct);
        return;
    }

    quiz_init(&g_quiz_state);
    liot_trace("%s fresh\n", QUIZ_LOG_PREFIX);
}

static uint32_t quiz_option_color(unsigned index, uint32_t background)
{
    const quiz_card_t *card = quiz_card(&g_quiz_state);

    if (g_quiz_state.revealed == 0u) {
        if (index == g_quiz_state.selected) {
            return UI_COLOR_ACCENT;
        }
        return background;
    }

    if (index == card->answer) {
        return UI_COLOR_ACCENT_ALT;
    }
    if ((index == g_quiz_state.selected) && (g_quiz_state.last_ok == 0u)) {
        return UI_COLOR_WARN;
    }
    return background;
}

static void quiz_render(void)
{
    const quiz_card_t *card = quiz_card(&g_quiz_state);
    char progress[QUIZ_TEXT_LEN];
    char head[QUIZ_TEXT_LEN];
    unsigned i;

    if ((g_quiz_progress == NULL) || (g_quiz_question == NULL)
        || (g_quiz_explain == NULL) || (g_quiz_hint == NULL)) {
        return;
    }

    if (quiz_progress_text(progress, (unsigned)sizeof(progress),
                                &g_quiz_state) != 0u) {
        (void)snprintf(head, sizeof(head), "第 %s 题  连对 %u  最佳 %u",
                       progress, (unsigned)g_quiz_state.streak,
                       (unsigned)g_quiz_state.best);
        lv_label_set_text(g_quiz_progress, head);
    }

    lv_label_set_text(g_quiz_question, card->question);

    for (i = 0u; i < QUIZ_OPTIONS; ++i) {
        uint32_t fill = quiz_option_color(i, UI_COLOR_SURFACE);
        bool dark_text = (fill != UI_COLOR_SURFACE);

        lv_label_set_text(g_quiz_option[i], card->options[i]);
        if (g_quiz_pill[i] != NULL) {
            lv_obj_set_style_bg_color(g_quiz_pill[i], lv_color_hex(fill), 0);
        }
        lv_obj_set_style_text_color(g_quiz_option[i],
                                    lv_color_hex(dark_text ? UI_COLOR_BG
                                                           : UI_COLOR_TEXT),
                                    0);
    }

    if (g_quiz_state.revealed != 0u) {
        lv_label_set_text(g_quiz_explain, card->explain);
        lv_obj_set_style_text_color(
            g_quiz_explain,
            lv_color_hex((g_quiz_state.last_ok != 0u) ? UI_COLOR_ACCENT_ALT
                                                      : UI_COLOR_WARN),
            0);
        lv_label_set_text(g_quiz_hint, "轻点继续  长按也可以");
    } else {
        lv_label_set_text(g_quiz_explain, "");
        lv_label_set_text(g_quiz_hint, "轻点选项作答");
    }
}

/* =========================================================================
 * Input
 * ========================================================================= */

/* Runs on pwrKeyTask with a 512-byte stack: queue only, no log, no LVGL. */
static void quiz_pwrkey_cb(liot_pwrkey_statusmode_e status)
{
    uint8_t code;

    if (g_quiz_queue == NULL) {
        return;
    }

    switch (status) {
    case LIOT_PWRKEY_PRESS:
        g_quiz_key_latched = false;
        return;
    case LIOT_PWRKEY_LONGPRESS:
        g_quiz_key_latched = true;
        code = QUIZ_KEY_CONFIRM;
        break;
    case LIOT_PWRKEY_RELEASE:
        if (g_quiz_key_latched) {
            g_quiz_key_latched = false;
            return;
        }
        code = QUIZ_KEY_PRIMARY;
        break;
    case LIOT_PWRKEY_REPEAT:
    default:
        return;
    }

    (void)liot_rtos_queue_release(g_quiz_queue, sizeof(code), &code,
                                  LIOT_NO_WAIT);
}

/* Runs on the page thread from the app LVGL bridge or the simulator touch helper. A tap answers the
 * row it lands on; anywhere else advances a revealed card. */
static void quiz_touch_cb(ui_event_t ev, int32_t x, int32_t y)
{
    uint8_t code;
    int row;

    (void)x;
    if ((g_quiz_queue == NULL) || (ev != UI_EV_TAP)) {
        return;
    }

    row = quiz_row_at(y);
    if (row >= 0) {
        code = (uint8_t)(QUIZ_KEY_OPTION_BASE + (unsigned)row);
    } else if (g_quiz_state.revealed != 0u) {
        code = QUIZ_KEY_NEXT;
    } else {
        return;
    }
    (void)liot_rtos_queue_release(g_quiz_queue, sizeof(code), &code,
                                  LIOT_NO_WAIT);
}

static void quiz_apply(uint8_t code)
{
    bool changed = false;

    if (code == QUIZ_KEY_PRIMARY) {
        if (g_quiz_state.revealed != 0u) {
            changed = quiz_next(&g_quiz_state);
        } else {
            changed = quiz_select_next(&g_quiz_state);
        }
    } else if (code == QUIZ_KEY_CONFIRM) {
        if (g_quiz_state.revealed != 0u) {
            changed = quiz_next(&g_quiz_state);
        } else {
            changed = quiz_confirm(&g_quiz_state);
        }
        if (changed) {
            quiz_save();
        }
    } else if (code == QUIZ_KEY_NEXT) {
        changed = quiz_next(&g_quiz_state);
        if (changed) {
            quiz_save();
        }
    } else if ((code >= QUIZ_KEY_OPTION_BASE)
               && (code < (QUIZ_KEY_OPTION_BASE + QUIZ_OPTIONS))) {
        unsigned option = (unsigned)(code - QUIZ_KEY_OPTION_BASE);

        if (g_quiz_state.revealed != 0u) {
            changed = quiz_next(&g_quiz_state);
        } else {
            (void)quiz_select(&g_quiz_state, option);
            changed = quiz_confirm(&g_quiz_state);
        }
        if (changed) {
            quiz_save();
        }
    } else {
        return;
    }

    if (changed) {
        /* Four dynamic arguments at most: code, index, answered, correct. */
        liot_trace("%s key=%u index=%u answered=%u correct=%u\n",
                   QUIZ_LOG_PREFIX, (unsigned)code,
                   (unsigned)g_quiz_state.index,
                   (unsigned)g_quiz_state.answered,
                   (unsigned)g_quiz_state.correct);
        quiz_render();
    }
}

static void quiz_drain_keys(void)
{
    uint8_t code;

    while (liot_rtos_queue_wait(g_quiz_queue, &code, sizeof(code),
                                LIOT_NO_WAIT) == LIOT_SUCCESS) {
        quiz_apply(code);
    }
}

/* =========================================================================
 * Page bring-up
 * ========================================================================= */

static int quiz_build_page(lv_obj_t *scr)
{
    ui_box_t box;
    unsigned i;

    if (scr == NULL) {
        return -1;
    }

    {
        lv_obj_t *title = ui_title(scr, "每日一问");
        quiz_font_apply(title);
    }

    g_quiz_progress = lv_label_create(scr);
    g_quiz_question = lv_label_create(scr);
    g_quiz_explain = lv_label_create(scr);
    g_quiz_hint = ui_hint(scr, "轻点选项作答");

    if ((g_quiz_progress == NULL) || (g_quiz_question == NULL)
        || (g_quiz_explain == NULL) || (g_quiz_hint == NULL)) {
        return -1;
    }

    quiz_font_apply(g_quiz_progress);
    quiz_font_apply(g_quiz_question);
    quiz_font_apply(g_quiz_explain);
    quiz_font_apply(g_quiz_hint);

    /* The shared hint anchor (-34) leaves room for two lines of explanation
     * above it; nudge it down so the longest explanation and the hint never
     * share a pixel row. */
    lv_obj_align(g_quiz_hint, LV_ALIGN_BOTTOM_MID, 0, -18);

    lv_obj_set_style_text_color(g_quiz_progress, lv_color_hex(UI_COLOR_MUTED), 0);
    lv_obj_align(g_quiz_progress, LV_ALIGN_TOP_MID, 0, QUIZ_PROGRESS_Y);

    lv_obj_set_width(g_quiz_question, QUIZ_QUESTION_W);
    lv_label_set_long_mode(g_quiz_question, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_align(g_quiz_question, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(g_quiz_question, lv_color_hex(UI_COLOR_TEXT), 0);
    lv_obj_align(g_quiz_question, LV_ALIGN_TOP_MID, 0, QUIZ_QUESTION_Y);

    for (i = 0u; i < QUIZ_OPTIONS; ++i) {
        box.x = QUIZ_OPTION_X;
        box.y = quiz_option_y(i);
        box.w = QUIZ_OPTION_W;
        box.h = QUIZ_OPTION_H;

        g_quiz_pill[i] = ui_pill(scr, box);
        g_quiz_option[i] = lv_label_create(scr);
        if ((g_quiz_pill[i] == NULL) || (g_quiz_option[i] == NULL)) {
            return -1;
        }
        quiz_font_apply(g_quiz_option[i]);
        lv_obj_set_width(g_quiz_option[i], QUIZ_OPTION_W - 16);
        lv_obj_set_style_text_align(g_quiz_option[i], LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_pos(g_quiz_option[i], QUIZ_OPTION_X + 8,
                       quiz_option_y(i) + 8);
    }

    lv_obj_set_width(g_quiz_explain, QUIZ_EXPLAIN_W);
    lv_label_set_long_mode(g_quiz_explain, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_align(g_quiz_explain, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(g_quiz_explain, LV_ALIGN_TOP_MID, 0, QUIZ_EXPLAIN_Y);

    quiz_render();
    return 0;
}

#if QUIZ_SHOT_ON_BOOT
static void quiz_shot(void)
{
    int chars;

    if (!ui_scrshot_capture()) {
        liot_trace("%s shot failed written=%u\n", QUIZ_LOG_PREFIX,
                   (unsigned)ui_scrshot_written());
        return;
    }
    chars = ui_scrshot_emit(QUIZ_SHOT_SCALE);
    liot_trace("%s shot scale=%d chars=%d\n", QUIZ_LOG_PREFIX,
               QUIZ_SHOT_SCALE, chars);
}
#endif

static void quiz_timer_cb(lv_timer_t *timer)
{
    (void)timer;
    quiz_drain_keys();
#if QUIZ_SHOT_ON_BOOT
    if (!g_quiz_shot_done && (g_quiz_shot_due_ms != 0u)
        && ((uint32_t)(liot_rtos_get_system_tick() - g_quiz_shot_due_ms)
            < 0x80000000u)) {
        g_quiz_shot_done = true;
        g_quiz_shot_due_ms = 0u;
        quiz_shot();
    }
#endif
}

/* Everything the page needs before it can draw or answer: the input queue, the
 * loaded card set, the key takeover, the shot timing and the LVGL timer. Shared
 * by the demo thread (which owns the panel) and the app entry (where the shell
 * owns it), so neither path carries its own copy of the bring-up order. */
static bool quiz_prepare(void)
{
    if (g_quiz_prepared) {
        return true;
    }

    if (liot_rtos_queue_create(&g_quiz_queue, sizeof(uint8_t),
                               QUIZ_QUEUE_DEPTH) != LIOT_SUCCESS) {
        liot_trace("%s queue create failed\n", QUIZ_LOG_PREFIX);
        return false;
    }

    quiz_load();

    {
        uint32_t shut_ret = (uint32_t)liot_pwrkey_shutdown_time_set(
            QUIZ_LONGPRESS_MS);
        uint32_t reg_ret = (uint32_t)liot_pwrkey_callback_register(
            quiz_pwrkey_cb);

        liot_trace("%s keyret shut=%u reg=%u\n", QUIZ_LOG_PREFIX,
                   (unsigned)shut_ret, (unsigned)reg_ret);
        if (reg_ret != (uint32_t)LIOT_POWER_POWD_SUCCESS) {
            (void)liot_pwrkey_callback_register(NULL);
            liot_trace("%s key register failed, stock restored\n",
                       QUIZ_LOG_PREFIX);
            return false;
        }
    }

#if QUIZ_SHOT_ON_BOOT
    /* +900 ms: the first flush has landed by then, so the frame is not blank. */
    g_quiz_shot_due_ms = liot_rtos_get_system_tick()
                         + (uint32_t)QUIZ_SHOT_SETTLE_MS;
    if (g_quiz_shot_due_ms == 0u) {
        g_quiz_shot_due_ms = 1u;
    }
#endif

    {
        lv_timer_t *timer = lv_timer_create(quiz_timer_cb, QUIZ_TICK_MS,
                                            NULL);

        if (timer == NULL) {
            liot_trace("%s lv_timer_create failed\n", QUIZ_LOG_PREFIX);
            return false;
        }
    }

    liot_trace("%s ready index=%u answered=%u best=%u\n",
               QUIZ_LOG_PREFIX, (unsigned)g_quiz_state.index,
               (unsigned)g_quiz_state.answered, (unsigned)g_quiz_state.best);

    g_quiz_prepared = true;
    return true;
}

/* The app build's screen, kept across visits: the card set and the answer state
 * live in globals, so the widgets they paint must stay alive. */
static lv_obj_t *quiz_screen;
/* The input bridge registers its handlers once per
 * screen; attaching twice would deliver every tap twice. */
static bool g_quiz_bridge_attached = false;

/* App build entry point (app_desc_t.enter): the shell owns the panel and the
 * input device, so the page only builds its own screen once and shows it. */
void quiz_page_enter_async(void)
{
    if (!quiz_prepare()) {
        return;
    }

    if (quiz_screen == NULL || !lv_obj_is_valid(quiz_screen)) {
        quiz_screen = ui_screen_new();
        if (quiz_build_page(quiz_screen) != 0) {
            liot_trace("%s page build failed\n", QUIZ_LOG_PREFIX);
            if (quiz_screen != NULL && lv_obj_is_valid(quiz_screen)) {
                lv_obj_del(quiz_screen);
            }
            quiz_screen = NULL;
            return;
        }
    }

    /* The app build has no touch panel of its own: the shell's pointer
     * device already reports to the screen, so bridge its LVGL events
     * into this page's own event callback (attach once, per screen). */
    if (!g_quiz_bridge_attached) {
        app_ui_input_attach_bridge(quiz_screen, quiz_touch_cb);
        g_quiz_bridge_attached = true;
    }

    if (lv_scr_act() != quiz_screen) {
        /* The poster this replaces is the menu's; it is rebuilt on the way back,
         * so it can go. This screen stays. */
        lv_scr_load_anim(quiz_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, true);
    }
}

#if defined(SIM_FEATURE_DEMO)
/* Simulator demo entry: this image owns the panel, binds the demo touch helper
 * and runs the LVGL loop itself. App builds use the shell's LVGL device only. */
void quiz_service_thread(void *argv)
{
    (void)argv;

    liot_rtos_task_sleep_ms(QUIZ_BOOT_SETTLE_MS);

    /* Panel first: quiz_prepare() creates the LVGL timer, and LVGL has no timer
     * list before lv_init(). In the app build the shell has already done this,
     * which is why the entry point below can prepare straight away. */
    if (ui_panel_begin(QUIZ_LOG_PREFIX) != 0) {
        liot_trace("%s panel init failed\n", QUIZ_LOG_PREFIX);
        return;
    }

    if (!quiz_prepare()) {
        return;
    }

    if (quiz_build_page(ui_screen_begin()) != 0) {
        liot_trace("%s page build failed\n", QUIZ_LOG_PREFIX);
        return;
    }

    /* Touch is the primary input; a failure downgrades to key-only, which still
     * answers every card, so it is logged and not fatal. */
    if (ui_touch_begin(QUIZ_LOG_PREFIX, quiz_touch_cb) != 0) {
        liot_trace("%s touch unavailable, key only\n", QUIZ_LOG_PREFIX);
    }

    while (1) {
        lv_task_handler();
        liot_rtos_task_sleep_ms(QUIZ_TASK_SLEEP_MS);
    }
}
#endif /* SIM_FEATURE_DEMO */
