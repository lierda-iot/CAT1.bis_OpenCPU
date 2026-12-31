/*
 * pomodoro_ui.c - Pomodoro timer page for L_CT4IT02_1698W (360x360 round).
 *
 * One timer with a main screen and a settings screen, one clock:
 *
 *   short PWRKEY press / tap    start, pause, resume, or begin the next phase
 *   PWRKEY hold (2 s)           arm the reset; tap again within 3 s to confirm
 *   swipe left                  next phase (no focus credit)
 *   swipe right                 previous phase (no focus credit)
 *   three-dot menu / swipe down open the settings screen
 *
 * Why the key is taken over: the base package owns a single key and uses a long
 * press for power-off; while this page runs that hold arms "reset", the same
 * trade demo_progress_bar records. Touch is the primary input on this board, so
 * the page also binds the swipe rule; a failed touch bring-up leaves a key-only
 * page rather than no page.
 *
 * The clock is the RTOS tick in milliseconds, sampled every 100 ms. The core
 * stores the deadline, so the sampling rate only decides how often the digits
 * change - it cannot make a phase longer. The page polls, drains the input
 * queue, drives the completion blink and the idle dim, and repaints only when
 * one of the values it shows actually moved.
 *
 * A finished phase stays on screen as Finished (00:00 plus a one-line hint of
 * what the next tap starts) instead of silently sliding into the break: the
 * user has to see that the round ended and starting the break is their choice.
 *
 * Text is English because the enabled font set is Montserrat, which has no CJK
 * glyphs; the optimization plan prices a Chinese subset instead of pretending
 * UTF-8 alone would draw.
 *
 * Display ownership: ui_panel_begin() initialises the panel, so this file must
 * not be enabled together with the other LCD/LVGL demos in one image.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 2.0
 */

#include "pomodoro_ui.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "lierda_app_main.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"
#include "lvgl.h"

#include "pomodoro_core.h"
#include "pomodoro_settings.h"
#include "pomodoro_store.h"
#include "pomodoro_ui_model.h"
#include "app_menu.h"
#include "ui_place.h"
#include "ui_tokens.h"
#if defined(SIM_FEATURE_DEMO)
#include "ui_touch.h"
#endif
#include "app_ui_input.h"
#include "ui_widgets.h"

#define POMODORO_LOG_PREFIX        "[pomodoro]"
#define POMODORO_TICK_MS           (100u)
#define POMODORO_TASK_SLEEP_MS     (5u)
#define POMODORO_BOOT_SETTLE_MS    (200u)
#define POMODORO_QUEUE_DEPTH       (8u)
#define POMODORO_LONGPRESS_MS      (2000)
#define POMODORO_SHOT_SETTLE_MS    (900u)
#define POMODORO_SHOT_SCALE        (2)     /* 180x180 out of 360x360 */
#define POMODORO_LABEL_LEN         (32u)
#define POMODORO_HINT_LEN          (40u)

/* A hold arms the reset; this is how long the arm survives without a confirm.
 * Three seconds is long enough to move a finger from the key to the glass and
 * short enough that an abandoned confirm cannot be triggered by accident. */
#define POMODORO_ARMED_MS          (3000u)

/* Dim only when there is nothing to watch. A running interval keeps the panel
 * at full brightness: the remaining time is the thing the user came for. */
#define POMODORO_IDLE_DIM_MS       (30000u)

/* Quiet running: keep the Focus badge and the one-line hint for a few seconds
 * after starting/resuming, then let them retire while the interval runs. The
 * break badge stays visible because it names a different kind of rest. */
#define POMODORO_INFO_DWELL_MS     (4000u)

/* Three flashes of the backlight when a phase ends: five toggles after the
 * initial dim, 200 ms apart, ending lit. No buzzer exists on this board, and
 * the codec route conflicts with the audio demos, so light is the alert. */
#define POMODORO_BLINK_MS          (200u)
#define POMODORO_BLINK_STEPS       (5u)

/* How often a running interval re-writes its record. Without this the record
 * would still say "started, full phase" and a power cut in the 24th minute
 * would come back to 25:00, throwing the session away. Once a minute bounds the
 * loss to 60 s at 25 writes per pomodoro - far inside both the NVM write budget
 * and the 512 B per-write ceiling. */
#define POMODORO_SAVE_MS           (60000u)

/* Optional on-device evidence. Off by default: ui_scrshot captures the full
 * 360x360 frame (~253 KiB of heap) and then blocks this page while it walks the
 * rows out of the log port, which is seconds at 115200 baud. A timer should not
 * pay that on every boot; build with -DPOMODORO_SHOT_ON_BOOT=1 when a frame
 * is actually needed. The simulator takes its own snapshot and pays nothing. */
#ifndef POMODORO_SHOT_ON_BOOT
#define POMODORO_SHOT_ON_BOOT      (0)
#endif

/* Bench acceptance build. Never part of a product image: the timer starts by
 * itself and every phase is one minute, so a completion, the backlight blink
 * and a reboot-restore can be read out of the log with nobody at the board.
 * The warning in the Makefile is what stops it from shipping by accident. */
#ifndef POMODORO_BENCH
#define POMODORO_BENCH             (0)
#endif

#if POMODORO_BENCH
/* Two minutes, not one: the periodic re-save fires at 60 s, so a bench phase
 * has to outlive one save to prove that a power cut loses a minute rather than
 * the whole phase. A completion still lands inside a 155 s capture. */
#define POMODORO_BENCH_MINUTES     (2u)
#endif

/* Page geometry, relative to the 360x360 panel centre. The ring is 240 px, so
 * every label below sits inside it and inside the 254 px safe square. */
#define POMODORO_RING_SIZE         (240)
#define POMODORO_RING_WIDTH        (10)
#define POMODORO_BADGE_W           (150)
#define POMODORO_BADGE_H           (26)
#define POMODORO_BADGE_DY          (-86)
#define POMODORO_TIME_DY           (-6)
#define POMODORO_STATUS_DY         (44)
#define POMODORO_RING_RANGE        (1000)  /* permille, so 1 s moves the arc */

/* Three menu dots at the top and one dot per pomodoro in the set under the
 * status line. Both are plain LVGL objects: the built-in fonts have no gear or
 * other usable symbol glyph (ui_widgets.h). */
#define POMODORO_MENU_DOT_SIZE     (8)
#define POMODORO_MENU_GAP          (6)
#define POMODORO_MENU_COUNT        (3u)
#define POMODORO_MENU_CENTER_Y     (38)
#define POMODORO_MENU_HIT_X0       (130)
#define POMODORO_MENU_HIT_Y0       (18)
#define POMODORO_MENU_HIT_W        (100)
#define POMODORO_MENU_HIT_H        (40)

#define POMODORO_PROGRESS_DOT      (8)
#define POMODORO_PROGRESS_GAP      (6)
#define POMODORO_PROGRESS_CENTER_Y (258)

/* Key codes on the queue. The 512-byte pwrKeyTask and the touch callback must
 * not build LVGL values through a call chain, so they post one byte and the
 * page thread translates. The vocabulary lives in pomodoro_ui.h because the
 * settings screen consumes the same queue. */

static liot_queue_t g_pomo_queue = NULL;
static pomodoro_state_t g_pomo_state;
/* True once the one-time bring-up (queue, state, record, key, timer) ran. The
 * app build calls it on the first entry; the demo build calls it right after
 * the panel comes up. */
static bool g_pomo_prepared = false;

static lv_obj_t *g_pomo_ring = NULL;
static lv_obj_t *g_pomo_badge = NULL;
static lv_obj_t *g_pomo_time = NULL;
static lv_obj_t *g_pomo_status = NULL;
static lv_obj_t *g_pomo_hint = NULL;
static lv_obj_t *g_pomo_menu[POMODORO_MENU_COUNT];
static lv_obj_t *g_pomo_menu_hit = NULL;
static lv_obj_t *g_pomo_progress[POMODORO_MAX_CYCLES];
/* The app build's main screen, kept across visits: the state machine keeps
 * counting while another page is on show, so the widgets it paints must stay
 * alive. The demo build also keeps its one screen here. */
static lv_obj_t *pomo_screen = NULL;
/* The main screen's input bridge registers its handlers once; attaching twice
 * would deliver every tap twice. The settings screen has its own flag. */
static bool g_pomodoro_bridge_attached = false;

/* Last values drawn. The page repaints only when one of these moves: a paused
 * or armed timer must not wake LVGL every 100 ms for identical strings. */
typedef struct {
    uint32_t rem_sec;
    uint32_t phase;
    uint32_t run;
    uint32_t progress;
    uint32_t cycles;
    bool armed;
    bool phase_visible;
    bool hint_visible;
} pomo_shown_t;

static pomo_shown_t g_pomo_shown;

static uint32_t g_pomo_last_input_ms = 0u;

/* Page-level confirm state. The core knows nothing about it: "reset" is one
 * command, and asking "are you sure" is the screen's job. A running interval
 * keeps running while armed, so cancelling costs nothing. */
static bool g_pomo_armed = false;
static uint32_t g_pomo_armed_due_ms = 0u;

static bool g_pomo_dimmed = false;

/* Deadline of the current info window. Zero means no window (non-RUNNING).
 * Always paired with pomodoro_ui_info_window_active() so rollover is signed. */
static uint32_t g_pomo_info_due_ms = 0u;

/* Last time the record was written. A running interval re-saves every
 * POMODORO_SAVE_MS so a power cut costs at most a minute, not the whole
 * phase (see the constant's comment). */
static uint32_t g_pomo_last_save_ms = 0u;

/* Completion blink: steps left, current lit state, next step due. */
static unsigned g_pomo_blink_steps = 0u;
static bool g_pomo_blink_on = false;
static uint32_t g_pomo_blink_due_ms = 0u;

#if POMODORO_SHOT_ON_BOOT
static uint32_t g_pomo_shot_due_ms = 0u;
static bool g_pomo_shot_done = false;
#endif

/* Written and read on pwrKeyTask only: a long press already fired the RESET
 * action, so the RELEASE that follows must not also toggle the timer. */
static bool g_pomo_key_latched = false;

/* True in the app build: the shell owns the pointer device, so the settings
 * screen must attach its own input bridge. The demo image already routes touch
 * through ui_touch_begin(). */
static bool g_pomo_use_bridge = false;

/* True while this page owns the PWRKEY callback. The app build acquires it on
 * entry and releases it in pomodoro_page_leave(); the demo build never leaves. */
static bool g_pomo_key_owned = false;

/* Start or clear the 4 s info window. RUNNING gets a fresh window on every
 * start/resume/page return; other states have no window (visibility helpers
 * keep their text anyway). now + dwell can wrap to zero, which would read as
 * "expired" through the signed comparison, so push it one tick past the
 * rollover instead. */
static void pomo_note_info_window(uint32_t now_ms)
{
    uint32_t due;

    if (g_pomo_state.run != POMODORO_RUNNING) {
        g_pomo_info_due_ms = 0u;
        return;
    }
    due = now_ms + POMODORO_INFO_DWELL_MS;
    if (due == 0u) {
        due = 1u;
    }
    g_pomo_info_due_ms = due;
}

/* =========================================================================
 * Drawing
 * ========================================================================= */

static uint32_t pomo_now(void)
{
    return liot_rtos_get_system_tick();
}

static uint32_t pomo_phase_color(pomodoro_phase_t phase)
{
    switch (phase) {
    case POMODORO_PHASE_SHORT_BREAK:
        return UI_COLOR_ACCENT_ALT;
    case POMODORO_PHASE_LONG_BREAK:
        return UI_COLOR_HIGHLIGHT;
    case POMODORO_PHASE_FOCUS:
    default:
        return UI_COLOR_ACCENT;
    }
}

static void pomo_draw_badge(void)
{
    ui_badge_set(g_pomo_badge, pomodoro_ui_phase(g_pomo_state.phase));
    ui_badge_set_color(g_pomo_badge, pomo_phase_color(g_pomo_state.phase));
    lv_obj_set_style_arc_color(g_pomo_ring,
                               lv_color_hex(pomo_phase_color(g_pomo_state.phase)),
                               LV_PART_INDICATOR);
}

static void pomo_draw_status(void)
{
    uint32_t color;

    if (g_pomo_armed) {
        lv_label_set_text(g_pomo_status, "Reset?");
        lv_obj_set_style_text_color(g_pomo_status, lv_color_hex(UI_COLOR_WARN), 0);
        return;
    }

    lv_label_set_text(g_pomo_status,
                      pomodoro_ui_run(g_pomo_state.run));
    switch (g_pomo_state.run) {
    case POMODORO_RUNNING:
        color = UI_COLOR_ACCENT;
        break;
    case POMODORO_PAUSED:
        color = UI_COLOR_HIGHLIGHT;
        break;
    case POMODORO_FINISHED:
        color = UI_COLOR_ACCENT_ALT;
        break;
    case POMODORO_READY:
    default:
        color = UI_COLOR_MUTED;
        break;
    }
    lv_obj_set_style_text_color(g_pomo_status, lv_color_hex(color), 0);
}

static void pomo_draw_progress(void)
{
    unsigned cycles = g_pomo_state.config.cycles;
    unsigned filled = pomodoro_set_progress(&g_pomo_state);
    int total;
    int x0;
    unsigned i;
    uint32_t empty = UI_COLOR_SURFACE_RAISED;

    if (cycles < POMODORO_MIN_CYCLES) {
        cycles = POMODORO_MIN_CYCLES;
    } else if (cycles > POMODORO_MAX_CYCLES) {
        cycles = POMODORO_MAX_CYCLES;
    }
    total = (int)cycles * POMODORO_PROGRESS_DOT
            + ((int)cycles - 1) * POMODORO_PROGRESS_GAP;
    x0 = (UI_SCREEN_W - total) / 2;
    for (i = 0u; i < POMODORO_MAX_CYCLES; i++) {
        lv_obj_t *dot = g_pomo_progress[i];

        if (dot == NULL) {
            continue;
        }
        if (i >= cycles) {
            lv_obj_add_flag(dot, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        lv_obj_clear_flag(dot, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_pos(dot,
                       x0 + (int)i * (POMODORO_PROGRESS_DOT
                                      + POMODORO_PROGRESS_GAP),
                       POMODORO_PROGRESS_CENTER_Y
                           - (POMODORO_PROGRESS_DOT / 2));
        lv_obj_set_style_bg_color(
            dot,
            lv_color_hex((i < filled)
                             ? pomo_phase_color(g_pomo_state.phase)
                             : empty),
            0);
    }
}

static void pomo_draw_hint(void)
{
    lv_label_set_text(g_pomo_hint,
                      pomodoro_ui_hint(&g_pomo_state, g_pomo_armed));
}

/* Repaint what changed. `force` is used after the page is built and after every
 * input, where a value may have changed and changed back within one tick. */
static void pomo_render(bool force)
{
    pomo_shown_t next;
    char text[POMODORO_LABEL_LEN];
    unsigned permille;
    uint32_t now_ms;
    bool dwell_elapsed;
    bool old_phase_visible;
    bool old_hint_visible;

    if ((g_pomo_time == NULL) || (g_pomo_status == NULL)) {
        return;
    }

    now_ms = pomo_now();
    dwell_elapsed = !pomodoro_ui_info_window_active(now_ms,
                                                     g_pomo_info_due_ms);
    next.rem_sec = pomodoro_remaining_sec(&g_pomo_state, now_ms);
    next.phase = (uint32_t)g_pomo_state.phase;
    next.run = (uint32_t)g_pomo_state.run;
    next.progress = pomodoro_set_progress(&g_pomo_state);
    next.cycles = g_pomo_state.config.cycles;
    next.armed = g_pomo_armed;
    next.phase_visible = pomodoro_ui_show_phase_badge(
        g_pomo_state.run, g_pomo_state.phase, g_pomo_armed, dwell_elapsed);
    next.hint_visible = pomodoro_ui_show_hint(
        g_pomo_state.run, g_pomo_armed, dwell_elapsed);

    if (!force
        && (next.rem_sec == g_pomo_shown.rem_sec)
        && (next.phase == g_pomo_shown.phase)
        && (next.run == g_pomo_shown.run)
        && (next.progress == g_pomo_shown.progress)
        && (next.cycles == g_pomo_shown.cycles)
        && (next.armed == g_pomo_shown.armed)
        && (next.phase_visible == g_pomo_shown.phase_visible)
        && (next.hint_visible == g_pomo_shown.hint_visible)) {
        return;
    }
    old_phase_visible = g_pomo_shown.phase_visible;
    old_hint_visible = g_pomo_shown.hint_visible;
    g_pomo_shown = next;

    if (pomodoro_format_mmss(text, sizeof(text), next.rem_sec) != 0u) {
        lv_label_set_text(g_pomo_time, text);
    }

    /* A finished interval shows a full ring: "this round is walked" reads
     * better than an empty track that looks like it never started. */
    if (g_pomo_state.run == POMODORO_FINISHED) {
        permille = POMODORO_RING_RANGE;
    } else {
        permille = pomodoro_elapsed_permille(&g_pomo_state, now_ms);
    }
    lv_arc_set_value(g_pomo_ring, (int32_t)permille);

    pomo_draw_badge();
    pomo_draw_status();
    pomo_draw_progress();
    pomo_draw_hint();

    if (force || (next.phase_visible != old_phase_visible)) {
        if (g_pomo_badge != NULL) {
            if (next.phase_visible) {
                lv_obj_clear_flag(g_pomo_badge, LV_OBJ_FLAG_HIDDEN);
            } else {
                lv_obj_add_flag(g_pomo_badge, LV_OBJ_FLAG_HIDDEN);
            }
        }
    }
    if (force || (next.hint_visible != old_hint_visible)) {
        if (g_pomo_hint != NULL) {
            if (next.hint_visible) {
                lv_obj_clear_flag(g_pomo_hint, LV_OBJ_FLAG_HIDDEN);
            } else {
                lv_obj_add_flag(g_pomo_hint, LV_OBJ_FLAG_HIDDEN);
            }
        }
    }
}

/* =========================================================================
 * Persistence
 * ========================================================================= */

static void pomo_save(void)
{
    g_pomo_last_save_ms = pomo_now();
#if POMODORO_PERSIST
    pomodoro_store_save(&g_pomo_state, g_pomo_last_save_ms);
#endif
}

static void pomo_pwrkey_cb(liot_pwrkey_statusmode_e status);
static void pomo_touch_cb(ui_event_t ev, int32_t x, int32_t y);

static unsigned pomo_full_percent(void)
{
    return pomodoro_brightness_percent(g_pomo_state.config.brightness);
}

static unsigned pomo_dim_percent(void)
{
    return pomodoro_dim_percent(g_pomo_state.config.brightness);
}

static void pomo_stop_blink(void)
{
    g_pomo_blink_steps = 0u;
    g_pomo_blink_on = false;
}

/* Settings confirm: write the record, refresh the main page and restore the
 * configured brightness. The settings page has already applied the value to
 * g_pomo_state through pomodoro_set_config(). */
static void pomo_settings_commit(void *ctx)
{
    (void)ctx;
    pomo_save();
    g_pomo_dimmed = false;
    ui_backlight_set((uint8_t)pomo_full_percent());
    g_pomo_last_input_ms = pomo_now();
    pomo_note_info_window(g_pomo_last_input_ms);
    pomo_render(true);
}

static void pomo_settings_preview(unsigned percent, void *ctx)
{
    (void)ctx;
    ui_backlight_set((uint8_t)percent);
}

static void pomo_settings_show_main(void *ctx)
{
    (void)ctx;
    if ((pomo_screen != NULL) && lv_obj_is_valid(pomo_screen)) {
        lv_scr_load_anim(pomo_screen, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
        if (g_pomo_use_bridge) {
            app_menu_page_shown(pomo_screen);
        }
    }
    g_pomo_dimmed = false;
    ui_backlight_set((uint8_t)pomo_full_percent());
    g_pomo_last_input_ms = pomo_now();
    pomo_render(true);
}

static bool pomo_open_settings(uint32_t now_ms)
{
    pomodoro_settings_host_t host;

    host.state = &g_pomo_state;
    host.ctx = NULL;
    host.commit = pomo_settings_commit;
    host.preview = pomo_settings_preview;
    host.show_main = pomo_settings_show_main;
    if (!pomodoro_settings_open(&host,
                                g_pomo_use_bridge ? pomo_touch_cb : NULL)) {
        pomo_render(true);
        return false;
    }
    /* Entering the settings page always cancels a pending reset and any blink
     * that is still in flight: the page now owns the backlight for previews. */
    g_pomo_armed = false;
    pomo_stop_blink();
    g_pomo_dimmed = false;
    ui_backlight_set((uint8_t)pomo_full_percent());
    g_pomo_last_input_ms = now_ms;
    liot_trace("%s settings enter\n", POMODORO_LOG_PREFIX);
    return true;
}

/* The app build takes the single PWRKEY slot on entry and returns it on leave;
 * the map/menu stock handler needs it back for power-off. The demo build
 * acquires it once at boot and never calls the release. */
static bool pomo_key_acquire(void)
{
    uint32_t shut_ret;
    uint32_t reg_ret;

    if (g_pomo_key_owned) {
        return true;
    }
    shut_ret = (uint32_t)liot_pwrkey_shutdown_time_set(POMODORO_LONGPRESS_MS);
    reg_ret = (uint32_t)liot_pwrkey_callback_register(pomo_pwrkey_cb);
    liot_trace("%s keyret shut=%u reg=%u\n", POMODORO_LOG_PREFIX,
               (unsigned int)shut_ret, (unsigned int)reg_ret);
    if (reg_ret != (uint32_t)LIOT_POWER_POWD_SUCCESS) {
        (void)liot_pwrkey_callback_register(NULL);
        liot_trace("%s key register failed, stock restored\n",
                   POMODORO_LOG_PREFIX);
        return false;
    }
    g_pomo_key_owned = true;
    return true;
}

static void pomo_key_release(void)
{
    if (!g_pomo_key_owned) {
        return;
    }
    (void)liot_pwrkey_callback_register(NULL);
    g_pomo_key_owned = false;
    liot_trace("%s key released\n", POMODORO_LOG_PREFIX);
}

/* =========================================================================
 * Input
 * ========================================================================= */

/* Runs on pwrKeyTask with a 512-byte stack: translate and queue only, no log,
 * no allocation, no LVGL (same constraint as demo_button). */
static void pomo_post(uint8_t code)
{
    if (g_pomo_queue == NULL) {
        return;
    }
    (void)liot_rtos_queue_release(g_pomo_queue, sizeof(code), &code,
                                  LIOT_NO_WAIT);
}

static void pomo_pwrkey_cb(liot_pwrkey_statusmode_e status)
{
    uint8_t code;

    if (g_pomo_queue == NULL) {
        return;
    }

    switch (status) {
    case LIOT_PWRKEY_PRESS:
        g_pomo_key_latched = false;
        return;

    case LIOT_PWRKEY_LONGPRESS:
        g_pomo_key_latched = true;
        code = POMODORO_KEY_RESET;
        break;

    case LIOT_PWRKEY_RELEASE:
        if (g_pomo_key_latched) {
            g_pomo_key_latched = false;
            return;
        }
        code = POMODORO_KEY_TOGGLE;
        break;

    case LIOT_PWRKEY_REPEAT:
    default:
        return;
    }

    pomo_post(code);
}

/* Runs on the page thread from the app LVGL bridge or the simulator touch helper. */
static void pomo_touch_cb(ui_event_t ev, int32_t x, int32_t y)
{
    uint8_t code;

    if (g_pomo_queue == NULL) {
        return;
    }

    if (pomodoro_settings_active()) {
        switch (ev) {
        case UI_EV_TAP:
            code = POMODORO_KEY_TOGGLE;
            break;
        case UI_EV_SWIPE_LEFT:
            code = POMODORO_KEY_NEXT;
            break;
        case UI_EV_SWIPE_RIGHT:
            code = POMODORO_KEY_PREV;
            break;
        case UI_EV_SWIPE_DOWN:
            code = POMODORO_KEY_DOWN;
            break;
        default:
            return;
        }
        pomo_post(code);
        return;
    }

    switch (ev) {
    case UI_EV_TAP:
        /* The three-dot menu sits at the top centre. A tap inside its generous
         * hit box opens settings; every other tap keeps the timer's tap. */
        if ((x >= POMODORO_MENU_HIT_X0)
            && (x < POMODORO_MENU_HIT_X0 + POMODORO_MENU_HIT_W)
            && (y >= POMODORO_MENU_HIT_Y0)
            && (y < POMODORO_MENU_HIT_Y0 + POMODORO_MENU_HIT_H)) {
            code = POMODORO_KEY_OPEN;
        } else {
            code = POMODORO_KEY_TOGGLE;
        }
        break;
    case UI_EV_SWIPE_LEFT:
        code = POMODORO_KEY_NEXT;
        break;
    case UI_EV_SWIPE_RIGHT:
        code = POMODORO_KEY_PREV;
        break;
    case UI_EV_SWIPE_DOWN:
        code = POMODORO_KEY_DOWN;
        break;
    default:
        return;
    }

    pomo_post(code);
}

static void pomo_apply(uint8_t code)
{
    uint32_t now_ms = pomo_now();

    if (pomodoro_settings_active()) {
        pomodoro_settings_key(code);
        return;
    }

    /* The first input after an idle dim only wakes the panel. Consuming it is
     * the whole point: otherwise "look at the time" would also pause the
     * timer. */
    if (g_pomo_dimmed) {
        ui_backlight_set((uint8_t)pomo_full_percent());
        g_pomo_dimmed = false;
        g_pomo_last_input_ms = now_ms;
        liot_trace("%s wake\n", POMODORO_LOG_PREFIX);
        return;
    }
    g_pomo_last_input_ms = now_ms;

    if ((code == POMODORO_KEY_OPEN) || (code == POMODORO_KEY_DOWN)) {
        (void)pomo_open_settings(now_ms);
        return;
    }

    if (g_pomo_armed) {
        /* Tap confirms, hold cancels. The armed state is cleared either way, so
         * a second long press can never "confirm" what the first one asked. */
        g_pomo_armed = false;
        if (code == POMODORO_KEY_TOGGLE) {
            pomodoro_reset(&g_pomo_state);
            liot_trace("%s reset rem=%u\n", POMODORO_LOG_PREFIX,
                       pomodoro_remaining_sec(&g_pomo_state, now_ms));
            pomo_save();
        } else {
            liot_trace("%s armed cancelled by=%u\n", POMODORO_LOG_PREFIX,
                       (unsigned int)code);
        }
        pomo_render(true);
        return;
    }

    switch (code) {
    case POMODORO_KEY_TOGGLE:
        if (pomodoro_toggle(&g_pomo_state, now_ms)) {
            pomo_note_info_window(now_ms);
            liot_trace("%s toggle run=%s\n", POMODORO_LOG_PREFIX,
                       pomodoro_run_label(g_pomo_state.run));
            pomo_save();
        }
        break;

    case POMODORO_KEY_RESET:
        g_pomo_armed = true;
        g_pomo_armed_due_ms = now_ms + POMODORO_ARMED_MS;
        liot_trace("%s armed window=%u\n", POMODORO_LOG_PREFIX,
                   (unsigned int)POMODORO_ARMED_MS);
        break;

    case POMODORO_KEY_NEXT:
    case POMODORO_KEY_PREV:
        if (pomodoro_select(&g_pomo_state,
                                 (code == POMODORO_KEY_NEXT) ? 1 : -1)) {
            liot_trace("%s select phase=%s rem=%u\n", POMODORO_LOG_PREFIX,
                       pomodoro_phase_label(g_pomo_state.phase),
                       pomodoro_remaining_sec(&g_pomo_state, now_ms));
            pomo_save();
        } else {
            /* Swiping a running interval changes nothing; say so, because a
             * silent no-op on the glass is indistinguishable from a dead
             * touch panel. */
            liot_trace("%s select ignored run=%s\n", POMODORO_LOG_PREFIX,
                       pomodoro_run_label(g_pomo_state.run));
        }
        break;

    default:
        return;
    }
    pomo_render(true);
}

static void pomo_drain_keys(void)
{
    uint8_t code;

    /* Non-blocking: this runs on the demo task, the same task that pumps
     * lv_task_handler(); a blocking wait here would freeze the display. */
    while (liot_rtos_queue_wait(g_pomo_queue, &code, sizeof(code),
                                LIOT_NO_WAIT) == LIOT_SUCCESS) {
        pomo_apply(code);
    }
}

/* Drop inputs that were queued while another screen owned the panel. Applied
 * on entry, before the first frame, so an old tap cannot toggle the timer. */
static void pomo_flush_keys(void)
{
    uint8_t code;

    while (liot_rtos_queue_wait(g_pomo_queue, &code, sizeof(code),
                                LIOT_NO_WAIT) == LIOT_SUCCESS) {
    }
}

/* =========================================================================
 * Per-second clock, blink, dim and the page timer
 * ========================================================================= */

static void pomo_begin_blink(uint32_t now_ms)
{
    /* Dim first, then five toggles 200 ms apart: lit, dark, lit, dark, lit. */
    g_pomo_blink_steps = POMODORO_BLINK_STEPS;
    g_pomo_blink_on = false;
    g_pomo_blink_due_ms = now_ms + POMODORO_BLINK_MS;
    g_pomo_dimmed = false;
    g_pomo_last_input_ms = now_ms;
    ui_backlight_set((uint8_t)pomo_dim_percent());
}

static void pomo_step_blink(uint32_t now_ms)
{
    if (g_pomo_blink_steps == 0u) {
        return;
    }
    if ((int32_t)(now_ms - g_pomo_blink_due_ms) < 0) {
        return;
    }

    g_pomo_blink_steps--;
    g_pomo_blink_on = !g_pomo_blink_on;
    ui_backlight_set((uint8_t)(g_pomo_blink_on ? pomo_full_percent()
                                               : pomo_dim_percent()));
    g_pomo_blink_due_ms += POMODORO_BLINK_MS;

    if (g_pomo_blink_steps == 0u) {
        ui_backlight_set((uint8_t)pomo_full_percent());
        g_pomo_last_input_ms = now_ms;
        liot_trace("%s blink done\n", POMODORO_LOG_PREFIX);
    }
}

#if POMODORO_SHOT_ON_BOOT
static void pomo_shot(void)
{
    int chars;

    if (!ui_scrshot_capture()) {
        liot_trace("%s shot failed written=%u\n", POMODORO_LOG_PREFIX,
                   (unsigned int)ui_scrshot_written());
        return;
    }
    chars = ui_scrshot_emit(POMODORO_SHOT_SCALE);
    liot_trace("%s shot scale=%d chars=%d\n", POMODORO_LOG_PREFIX,
               POMODORO_SHOT_SCALE, chars);
}
#endif

static void pomo_timer_cb(lv_timer_t *timer)
{
    uint32_t now_ms;
    bool main_current;

    (void)timer;
    now_ms = pomo_now();

    pomo_drain_keys();

    /* The clock keeps running in the background, but drawing, blinking and
     * idle dimming belong to the page only while it is on screen. This is what
     * stops the timer from dimming or flashing somebody else's page. */
    main_current = (pomo_screen != NULL) && lv_obj_is_valid(pomo_screen)
                   && (lv_scr_act() == pomo_screen);

    if (pomodoro_poll(&g_pomo_state, now_ms)) {
        /* Four dynamic arguments is the liot_trace ceiling, so the completion
         * and the hand-over are two lines. */
        liot_trace("%s done phase=%s completed=%u\n", POMODORO_LOG_PREFIX,
                   pomodoro_phase_label(g_pomo_state.phase),
                   (unsigned int)g_pomo_state.completed);
        liot_trace("%s next phase=%s run=%s\n", POMODORO_LOG_PREFIX,
                   pomodoro_phase_label(pomodoro_next_phase(&g_pomo_state)),
                   pomodoro_run_label(g_pomo_state.run));
        /* The phase moved on its own, so an armed reset has nothing left to
         * confirm and must not survive into the next interval. */
        g_pomo_armed = false;
        pomo_save();
        /* Settings page and other apps do not get the blink: the page is not
         * visible, and the shell's screen must not be touched. */
        if (main_current) {
            pomo_begin_blink(now_ms);
        }
    }

    if (main_current) {
        pomo_step_blink(now_ms);
    }

    if (g_pomo_armed && ((int32_t)(now_ms - g_pomo_armed_due_ms) >= 0)) {
        g_pomo_armed = false;
        liot_trace("%s armed timeout\n", POMODORO_LOG_PREFIX);
        if (main_current) {
            pomo_render(true);
        }
    }

    /* A running interval is the only state whose record goes stale with time:
     * everything else is saved at the moment it changes. Re-saving once a
     * minute bounds a power-cut loss to 60 s without touching the timer. */
    if ((g_pomo_state.run == POMODORO_RUNNING)
        && ((int32_t)(now_ms - g_pomo_last_save_ms)
            >= (int32_t)POMODORO_SAVE_MS)) {
        pomo_save();
    }

    /* Nothing to watch and nobody touching: dim. A running interval keeps the
     * panel lit and keeps the idle timer pinned, so a phase that ends after
     * 25 quiet minutes still lands on a readable screen. */
    if (main_current) {
        if ((g_pomo_state.run == POMODORO_RUNNING) || g_pomo_armed
            || (g_pomo_blink_steps > 0u)) {
            g_pomo_last_input_ms = now_ms;
        } else if (!g_pomo_dimmed
                   && ((int32_t)(now_ms - g_pomo_last_input_ms)
                       >= (int32_t)POMODORO_IDLE_DIM_MS)) {
            ui_backlight_set((uint8_t)pomo_dim_percent());
            g_pomo_dimmed = true;
            liot_trace("%s idle dim=%u\n", POMODORO_LOG_PREFIX,
                       (unsigned int)pomo_dim_percent());
        }
    }

#if POMODORO_SHOT_ON_BOOT
    if (!g_pomo_shot_done && (g_pomo_shot_due_ms != 0u)
        && ((int32_t)(now_ms - g_pomo_shot_due_ms) >= 0)) {
        g_pomo_shot_done = true;
        g_pomo_shot_due_ms = 0u;
        pomo_shot();
    }
#endif

    if (main_current) {
        pomo_render(false);
    }
}

/* =========================================================================
 * Page bring-up
 * ========================================================================= */

static lv_obj_t *pomo_make_dot(lv_obj_t *scr, int x, int y, uint32_t color)
{
    ui_box_t box;
    lv_obj_t *dot;

    box.x = x;
    box.y = y;
    box.w = POMODORO_MENU_DOT_SIZE;
    box.h = POMODORO_MENU_DOT_SIZE;
    dot = ui_pill(scr, box);
    if (dot != NULL) {
        lv_obj_clear_flag(dot, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_clear_flag(dot, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_style_bg_color(dot, lv_color_hex(color), 0);
    }
    return dot;
}

static int pomo_build_page(lv_obj_t *scr)
{
    ui_box_t box;
    unsigned i;
    int menu_x0;

    if (scr == NULL) {
        return -1;
    }

    box = ui_place_center(POMODORO_RING_SIZE, POMODORO_RING_SIZE);
    g_pomo_ring = ui_ring(scr, box, POMODORO_RING_WIDTH);
    if (g_pomo_ring != NULL) {
        /* Permille, not percent: at percent resolution a 25-minute phase moves
         * the arc once every 15 s, which reads as a frozen ring. */
        lv_arc_set_range(g_pomo_ring, 0, POMODORO_RING_RANGE);
        lv_arc_set_value(g_pomo_ring, 0);
        /* lv_arc's knob is a draggable dot styled by the theme (blue by
         * default). This ring is an indicator, not a slider, so the dot is
         * hidden instead of being recoloured to a product token. */
        lv_obj_set_style_bg_opa(g_pomo_ring, LV_OPA_TRANSP, LV_PART_KNOB);
    }

    box = ui_place_center(POMODORO_BADGE_W, POMODORO_BADGE_H);
    box.y += POMODORO_BADGE_DY;
    g_pomo_badge = ui_badge(scr, box, "Focus");

    g_pomo_time = lv_label_create(scr);
    if (g_pomo_time != NULL) {
        lv_obj_set_style_text_font(g_pomo_time, UI_FONT_DISPLAY, 0);
        lv_obj_set_style_text_color(g_pomo_time, lv_color_hex(UI_COLOR_TEXT), 0);
        lv_label_set_text(g_pomo_time, "25:00");
        lv_obj_align(g_pomo_time, LV_ALIGN_CENTER, 0, POMODORO_TIME_DY);
    }

    g_pomo_status = lv_label_create(scr);
    if (g_pomo_status != NULL) {
        lv_obj_set_style_text_font(g_pomo_status, UI_FONT_BODY, 0);
        lv_obj_set_style_text_color(g_pomo_status, lv_color_hex(UI_COLOR_MUTED), 0);
        lv_label_set_text(g_pomo_status, "Ready");
        lv_obj_align(g_pomo_status, LV_ALIGN_CENTER, 0, POMODORO_STATUS_DY);
    }

    menu_x0 = (UI_SCREEN_W
               - ((int)POMODORO_MENU_COUNT * POMODORO_MENU_DOT_SIZE
                  + ((int)POMODORO_MENU_COUNT - 1) * POMODORO_MENU_GAP)) / 2;
    for (i = 0u; i < POMODORO_MENU_COUNT; i++) {
        g_pomo_menu[i] = pomo_make_dot(
            scr,
            menu_x0 + (int)i * (POMODORO_MENU_DOT_SIZE + POMODORO_MENU_GAP),
            POMODORO_MENU_CENTER_Y - (POMODORO_MENU_DOT_SIZE / 2),
            UI_COLOR_MUTED);
    }
    g_pomo_menu_hit = lv_obj_create(scr);
    if (g_pomo_menu_hit != NULL) {
        lv_obj_set_pos(g_pomo_menu_hit, POMODORO_MENU_HIT_X0,
                       POMODORO_MENU_HIT_Y0);
        lv_obj_set_size(g_pomo_menu_hit, POMODORO_MENU_HIT_W,
                        POMODORO_MENU_HIT_H);
        lv_obj_clear_flag(g_pomo_menu_hit, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_clear_flag(g_pomo_menu_hit, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_style_bg_opa(g_pomo_menu_hit, LV_OPA_TRANSP, 0);
        lv_obj_set_style_border_width(g_pomo_menu_hit, 0, 0);
    }

    for (i = 0u; i < POMODORO_MAX_CYCLES; i++) {
        g_pomo_progress[i] = pomo_make_dot(
            scr, UI_SCREEN_W / 2,
            POMODORO_PROGRESS_CENTER_Y - (POMODORO_MENU_DOT_SIZE / 2),
            UI_COLOR_SURFACE_RAISED);
        if (g_pomo_progress[i] == NULL) {
            break;
        }
    }

    g_pomo_hint = ui_hint(scr, "Tap to start");

    if ((g_pomo_ring == NULL) || (g_pomo_badge == NULL) || (g_pomo_time == NULL)
        || (g_pomo_status == NULL) || (g_pomo_menu_hit == NULL)
        || (g_pomo_hint == NULL)
        || (g_pomo_menu[0] == NULL) || (g_pomo_menu[1] == NULL)
        || (g_pomo_menu[2] == NULL)
        || (g_pomo_progress[POMODORO_MAX_CYCLES - 1u] == NULL)) {
        return -1;
    }
    pomo_render(true);
    return 0;
}

/* Everything the page needs before it can draw or count: the input queue, the
 * state, the restored record, the key takeover, the clock baselines and the
 * LVGL timer. Shared by the demo thread (which owns the panel) and the app
 * entry (where the shell owns it), so neither path carries its own copy of the
 * bring-up order. */
static bool pomo_prepare(void)
{
    uint32_t now_ms;
    bool restored;

    if (g_pomo_prepared) {
        return true;
    }

    if (liot_rtos_queue_create(&g_pomo_queue, sizeof(uint8_t),
                               POMODORO_QUEUE_DEPTH) != LIOT_SUCCESS) {
        liot_trace("%s queue create failed\n", POMODORO_LOG_PREFIX);
        return false;
    }

    pomodoro_init(&g_pomo_state);
#if POMODORO_BENCH
    {
        /* One minute per phase: a full cycle fits into a log capture instead
         * of an afternoon, and the state machine does not care about the
         * number. */
        pomodoro_config_t bench;

        pomodoro_config_defaults(&bench);
        bench.focus_min = POMODORO_BENCH_MINUTES;
        bench.short_break_min = POMODORO_BENCH_MINUTES;
        bench.long_break_min = POMODORO_BENCH_MINUTES;
        pomodoro_init_with_config(&g_pomo_state, &bench);
    }
#endif

    /* Read the record after the panel is up, for two reasons: the NVM service
     * is certainly running by then, and the read happens after the USB port has
     * settled, so its diagnostics are not the first lines of a port that is
     * still enumerating (the boot capture on this board loses those). */
    restored = false;
#if POMODORO_PERSIST
    restored = pomodoro_store_load(&g_pomo_state);
#endif

#if POMODORO_BENCH
    /* The record carries the configuration that was in force when it was
     * written, and a bench image must not inherit a 25-minute phase from an
     * older record - the whole point is a phase short enough to watch. Keep the
     * restored phase, status and counter, force the bench length. */
    if (restored) {
        g_pomo_state.config.focus_min = POMODORO_BENCH_MINUTES;
        g_pomo_state.config.short_break_min = POMODORO_BENCH_MINUTES;
        g_pomo_state.config.long_break_min = POMODORO_BENCH_MINUTES;
        g_pomo_state.total_ms = pomodoro_phase_total_ms(
            &g_pomo_state, g_pomo_state.phase);
        if (g_pomo_state.remain_ms > g_pomo_state.total_ms) {
            g_pomo_state.remain_ms = g_pomo_state.total_ms;
        }
        liot_trace("%s bench override total=%u rem=%u\n", POMODORO_LOG_PREFIX,
                   (unsigned int)(g_pomo_state.total_ms / POMODORO_MS_TO_SEC),
                   (unsigned int)(g_pomo_state.remain_ms / POMODORO_MS_TO_SEC));
    }
#endif

    now_ms = pomo_now();
    g_pomo_last_input_ms = now_ms;
    g_pomo_last_save_ms = now_ms;
#if POMODORO_SHOT_ON_BOOT
    /* +900 ms: the first flush has landed by then, so the frame is not blank. */
    g_pomo_shot_due_ms = now_ms + POMODORO_SHOT_SETTLE_MS;
    if (g_pomo_shot_due_ms == 0u) {
        g_pomo_shot_due_ms = 1u;
    }
#endif

    {
        lv_timer_t *timer = lv_timer_create(pomo_timer_cb, POMODORO_TICK_MS,
                                            NULL);

        if (timer == NULL) {
            liot_trace("%s lv_timer_create failed\n", POMODORO_LOG_PREFIX);
            return false;
        }
    }

    /* Boot summary, deliberately after every bring-up call: the first lines of
     * a boot capture on this board are lost to USB enumeration, and "did the
     * record load" is exactly the line a bench session needs to see. It is
     * printed BEFORE the bench autostart so `run=` still describes what came out
     * of NVM, not what the bench did next. Four dynamic arguments is the
     * liot_trace ceiling, so it is three lines. */
    liot_trace("%s loaded restored=%u run=%s rem=%u\n", POMODORO_LOG_PREFIX,
               (unsigned int)(restored ? 1 : 0),
               pomodoro_run_label(g_pomo_state.run),
               pomodoro_remaining_sec(&g_pomo_state, pomo_now()));
    liot_trace("%s ready phase=%s total=%u cycles=%u\n", POMODORO_LOG_PREFIX,
               pomodoro_phase_label(g_pomo_state.phase),
               (unsigned int)(g_pomo_state.total_ms / POMODORO_MS_TO_SEC),
               g_pomo_state.config.cycles);
    liot_trace("%s ready persist=%u completed=%u\n", POMODORO_LOG_PREFIX,
               (unsigned int)POMODORO_PERSIST,
               (unsigned int)g_pomo_state.completed);

#if POMODORO_BENCH
    /* Bench build: do exactly what a tap would do - start, resume a restored
     * snapshot, or open the phase after a restored FINISHED. Combined with the
     * 1-minute phases this makes the whole state machine observable from a log
     * with nobody at the board: the `loaded restored=` line above says what came
     * out of NVM, and the transitions that follow say what the timer did. */
    if (pomodoro_toggle(&g_pomo_state, pomo_now())) {
        pomo_save();
        liot_trace("%s bench autostart phase=%s run=%s rem=%u\n",
                   POMODORO_LOG_PREFIX,
                   pomodoro_phase_label(g_pomo_state.phase),
                   pomodoro_run_label(g_pomo_state.run),
                   pomodoro_remaining_sec(&g_pomo_state, pomo_now()));
        pomo_render(true);
    }
#endif

    pomo_note_info_window(pomo_now());
    g_pomo_prepared = true;
    return true;
}

/* App build entry point (app_desc_t.enter): the shell owns the panel and the
 * input device, so the page only builds its own screen once and shows it. */
void pomodoro_page_enter_async(void)
{
    if (!pomo_prepare()) {
        return;
    }
    pomo_note_info_window(pomo_now());
    g_pomo_use_bridge = true;
    (void)pomo_key_acquire();
    pomo_flush_keys();
    if (pomodoro_settings_active()) {
        pomodoro_settings_abort();
    }

    if (pomo_screen == NULL || !lv_obj_is_valid(pomo_screen)) {
        pomo_screen = ui_screen_new();
        if (pomo_build_page(pomo_screen) != 0) {
            liot_trace("%s page build failed\n", POMODORO_LOG_PREFIX);
            if (pomo_screen != NULL && lv_obj_is_valid(pomo_screen)) {
                lv_obj_del(pomo_screen);
            }
            pomo_screen = NULL;
            return;
        }
    }

    /* The app build has no touch panel of its own: the shell's pointer
     * device already reports to the screen, so bridge its LVGL events
     * into this page's own event callback (attach once, per screen). */
    if (!g_pomodoro_bridge_attached) {
        app_ui_input_attach_bridge(pomo_screen, pomo_touch_cb);
        g_pomodoro_bridge_attached = true;
    }

    if (lv_scr_act() != pomo_screen) {
        /* Keep the drawer home screen alive: app_menu caches it in s_drawer_home
         * and reuses it on return. Auto-deleting the old screen here would free
         * the drawer overlay before its deferred delete runs. */
        lv_scr_load_anim(pomo_screen, LV_SCR_LOAD_ANIM_NONE, 0u, 0u, false);
    }
    app_menu_page_shown(pomo_screen);

    g_pomo_armed = false;
    g_pomo_dimmed = false;
    pomo_stop_blink();
    g_pomo_last_input_ms = pomo_now();
    ui_backlight_set((uint8_t)pomo_full_percent());
    pomo_render(true);
}

/* App build leave hook (app_desc_t.leave): stop the page's side effects and
 * give the PWRKEY back to the shell. The timer itself keeps counting in the
 * background; coming back reloads this screen and repaints the current state. */
void pomodoro_page_leave(void)
{
    if (pomodoro_settings_active()) {
        pomodoro_settings_abort();
    }
    g_pomo_armed = false;
    pomo_stop_blink();
    g_pomo_dimmed = false;
    g_pomo_last_input_ms = pomo_now();
    ui_backlight_set((uint8_t)pomo_full_percent());
    pomo_key_release();
}

#if defined(SIM_FEATURE_DEMO)
/* Simulator demo entry: this image owns the panel, binds the demo touch helper
 * and runs the LVGL loop itself. App builds use the shell's LVGL device only. */
void pomodoro_service_thread(void *argv)
{
    (void)argv;

    liot_rtos_task_sleep_ms(POMODORO_BOOT_SETTLE_MS);

    if (ui_panel_begin(POMODORO_LOG_PREFIX) != 0) {
        liot_trace("%s panel init failed\n", POMODORO_LOG_PREFIX);
        return;
    }

    if (!pomo_prepare()) {
        return;
    }
    g_pomo_use_bridge = false;
    (void)pomo_key_acquire();

    pomo_screen = ui_screen_begin();
    if ((pomo_screen == NULL) || (pomo_build_page(pomo_screen) != 0)) {
        liot_trace("%s page build failed\n", POMODORO_LOG_PREFIX);
        return;
    }

    /* Touch is the main input; a failure downgrades to key-only, which is
     * still a working timer, so it is logged and not fatal. */
    if (ui_touch_begin(POMODORO_LOG_PREFIX, pomo_touch_cb) != 0) {
        liot_trace("%s touch unavailable, key only\n", POMODORO_LOG_PREFIX);
    }

    while (1) {
        lv_task_handler();
        liot_rtos_task_sleep_ms(POMODORO_TASK_SLEEP_MS);
    }
}
#endif /* SIM_FEATURE_DEMO */
