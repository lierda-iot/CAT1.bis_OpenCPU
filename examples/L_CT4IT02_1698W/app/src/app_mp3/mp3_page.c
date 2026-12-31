/*
 * mp3_page.c - the MP3 player's LVGL page.
 *
 * Split out of demo/src/demo_mp3/demo_mp3.c in plan stage S4 step 1. The
 * streaming engine, the track table, the audio power-up and the demo thread
 * stay there; this file draws the page and handles its input. The two halves
 * call each other, so both directions are declared in mp3_internal.h.
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "lierda_app_main.h"
#include "liot_log.h"
#include "liot_os.h"
#include "lvgl.h"
#include "gui_guider.h"

#include "mp3_core.h"
#include "mp3_internal.h"
#include "app_menu.h"
#include "app_owner.h"

static void mp3_page_exit(void);
static void mp3_page_exit_timer_cb(lv_timer_t *timer);
static void mp3_page_exit_request(void);


void mp3_update_ui(void)
{
    char cur[12];
    char total[12];
    char text[32];
    uint32_t current_ms;
    uint32_t total_ms = g_mp3.duration_ms;
    const char *state_text = "Stopped";

    if (!g_mp3.ui_ready && g_mp3.screen == NULL) return;

    switch (g_mp3.state) {
    case MP3_STATE_PLAYING: state_text = "Playing"; break;
    case MP3_STATE_PAUSED: state_text = "Paused"; break;
    case MP3_STATE_LOADING: state_text = "Loading"; break;
    case MP3_STATE_ERROR: state_text = "Error"; break;
    default: break;
    }

    current_ms = mp3_core_current_ms(g_mp3.state, g_mp3.play_finished,
                                     g_mp3.duration_ms, g_mp3.pause_started_ms,
                                     g_mp3.started_tick, g_mp3.paused_total_ms,
                                     mp3_now_ms());

    mp3_format_time(cur, sizeof(cur), current_ms);
    if (total_ms != 0U) {
        mp3_format_time(total, sizeof(total), total_ms);
    } else {
        snprintf(total, sizeof(total), "--:--");
    }
    snprintf(text, sizeof(text), "%s / %s", cur, total);

    if (g_mp3.time_label != NULL) lv_label_set_text(g_mp3.time_label, text);
    if (g_mp3.state_label != NULL) lv_label_set_text(g_mp3.state_label, state_text);
    if (g_mp3.play_btn_label != NULL) {
        lv_label_set_text(g_mp3.play_btn_label,
                          (g_mp3.state == MP3_STATE_PLAYING) ? LV_SYMBOL_PAUSE : LV_SYMBOL_PLAY);
    }
    if (g_mp3.bar != NULL && total_ms > 0U) {
        int value = (int)((current_ms * 100U) / total_ms);
        if (value > 100) value = 100;
        lv_bar_set_value(g_mp3.bar, value, LV_ANIM_OFF);
    }
}

static void mp3_ui_timer_cb(lv_timer_t *timer)
{
    (void)timer;
    if (g_mp3.load_done) {
        mp3_service_handle_load_done();
    }
    mp3_update_ui();
}

static void mp3_prev_event_cb(lv_event_t *e)
{
    (void)e;
    mp3_switch_track(-1);
}

static void mp3_next_event_cb(lv_event_t *e)
{
    (void)e;
    mp3_switch_track(1);
}

static void mp3_play_event_cb(lv_event_t *e)
{
    (void)e;

    /* Debounce rapid play/pause toggling that can desync the FIFO state. */
    if (g_mp3.last_toggle_tick != 0U &&
        lv_tick_elaps(g_mp3.last_toggle_tick) < MP3_TOGGLE_MIN_INTERVAL_MS) {
        return;
    }
    g_mp3.last_toggle_tick = lv_tick_get();

    if (g_mp3.state == MP3_STATE_PLAYING) {
        mp3_pause_play();
    } else {
        mp3_start_play();
    }
    mp3_update_ui();
}

static void mp3_delete_timer(lv_timer_t **timer)
{
    if ((timer != NULL) && (*timer != NULL)) {
        lv_timer_del(*timer);
        *timer = NULL;
    }
}

static void mp3_page_exit(void)
{
    lv_obj_t *active_scr = lv_scr_act();

    if (!g_mp3.page_active && (g_mp3.screen == NULL)) {
        mp3_at_log("%s exit ignored inactive active=%p", MP3_LOG_PREFIX, active_scr);
        return;
    }

    g_mp3.stop_req = true;
    g_mp3.restart_req = false;
    g_mp3.load_done = false;
    g_mp3.load_ok = false;
    (void)Liot_AudioStop();

    /*
     * Wait for the playback task to self-terminate instead of force-deleting
     * it (avoids double-delete / dangling handle races). If it does not exit,
     * fall through to unload the UI; the task keeps a NULL handle.
     */
    if (g_mp3.play_task != NULL) {
        mp3_at_log("%s exit wait play_task=%p state=%s",
                   MP3_LOG_PREFIX, g_mp3.play_task, mp3_state_name(g_mp3.state));
        if (g_mp3.exit_timer == NULL) {
            g_mp3.exit_timer = lv_timer_create(mp3_page_exit_timer_cb, 200, NULL);
            lv_timer_set_repeat_count(g_mp3.exit_timer, 1);
        }
        return;
    }

    mp3_at_log("%s exit begin active=%p screen=%p menu=%p",
               MP3_LOG_PREFIX, active_scr, g_mp3.screen, guider_ui.mp3);

    g_mp3.page_active = false;
    g_mp3.page_exiting = false;
    g_mp3.exit_started_tick = 0U;
    g_mp3.last_exit_tick = lv_tick_get();
    g_mp3.ui_ready = false;
    mp3_delete_timer(&g_mp3.ui_timer);
    mp3_delete_timer(&g_mp3.exit_timer);
    mp3_set_state(MP3_STATE_STOPPED);

    ui_load_scr_animation(&guider_ui,
                          &guider_ui.mp3,
                          guider_ui.mp3_del,
                          &g_mp3.page_del,
                          setup_scr_mp3,
                          LV_SCR_LOAD_ANIM_FADE_ON,
                          200,
                          0,
                          false,
                          false);

    g_mp3.screen = NULL;
    g_mp3.cover_img = NULL;
    g_mp3.title_label = NULL;
    g_mp3.state_label = NULL;
    g_mp3.time_label = NULL;
    g_mp3.play_btn_label = NULL;
    g_mp3.bar = NULL;
    g_mp3.page_del = true;
    app_owner_release(APP_OWNER_CODEC, "mp3");
    mp3_at_log("%s exit end menu=%p", MP3_LOG_PREFIX, guider_ui.mp3);
}

static void mp3_page_exit_timer_cb(lv_timer_t *timer)
{
    if (g_mp3.exit_timer == timer) {
        g_mp3.exit_timer = NULL;
    }
    lv_timer_del(timer);
    mp3_page_exit();
}

static void mp3_page_exit_request(void)
{
    lv_indev_t *indev;

    if (g_mp3.page_exiting) {
        mp3_at_log("%s exit request ignored", MP3_LOG_PREFIX);
        return;
    }

    mp3_at_log("%s exit request active=%p screen=%p", MP3_LOG_PREFIX, lv_scr_act(), g_mp3.screen);
    g_mp3.page_exiting = true;
    g_mp3.exit_started_tick = mp3_now_ms();
    g_mp3.stop_req = true;
    g_mp3.restart_req = false;
    (void)Liot_AudioStop();

    indev = lv_indev_get_act();
    if (indev != NULL) {
        lv_indev_wait_release(indev);
    }

    if (g_mp3.exit_timer == NULL) {
        g_mp3.exit_timer = lv_timer_create(mp3_page_exit_timer_cb, MP3_EXIT_DELAY_MS, NULL);
        lv_timer_set_repeat_count(g_mp3.exit_timer, 1);
    }
}

static void mp3_page_event_cb(lv_event_t *event)
{
    lv_event_code_t code = lv_event_get_code(event);
    lv_indev_t *indev;
    lv_point_t point;
    int32_t dx;
    int32_t dy;

    if (code == LV_EVENT_PRESSED) {
        g_mp3.exit_press_candidate =
            (lv_event_get_target(event) == lv_event_get_current_target(event));
        if (!g_mp3.exit_press_candidate) return;
        indev = lv_indev_get_act();
        if (indev == NULL) {
            g_mp3.exit_press_candidate = false;
            return;
        }
        lv_indev_get_point(indev, &g_mp3.exit_press_point);
        g_mp3.exit_press_tick = lv_tick_get();
        return;
    }

    if (code == LV_EVENT_PRESSING && g_mp3.exit_press_candidate) {
        indev = lv_indev_get_act();
        if (indev == NULL) return;
        lv_indev_get_point(indev, &point);
        dx = point.x - g_mp3.exit_press_point.x;
        dy = point.y - g_mp3.exit_press_point.y;
        if (dx > MP3_EXIT_MOVE_LIMIT || dx < -MP3_EXIT_MOVE_LIMIT ||
            dy > MP3_EXIT_MOVE_LIMIT || dy < -MP3_EXIT_MOVE_LIMIT) {
            g_mp3.exit_press_candidate = false;
            return;
        }
        /* Long press is not a menu gesture any more (drawer 2026-12-15): the
           only way out is the up swipe. */
        return;
    }

    if (code == LV_EVENT_RELEASED || code == LV_EVENT_PRESS_LOST) {
        g_mp3.exit_press_candidate = false;
    }
}

static lv_obj_t *mp3_create_btn(lv_obj_t *parent, const char *txt, lv_coord_t x, lv_coord_t y, lv_event_cb_t cb)
{
    lv_obj_t *btn = lv_btn_create(parent);
    lv_obj_set_size(btn, 64, 44);
    lv_obj_set_pos(btn, x, y);
    lv_obj_add_event_cb(btn, cb, LV_EVENT_CLICKED, NULL);
    lv_obj_t *label = lv_label_create(btn);
    lv_label_set_text(label, txt);
    lv_obj_center(label);
    return label;
}

void mp3_refresh_track_ui(void)
{
    if (!g_mp3.ui_ready) return;

    lv_label_set_text(g_mp3.title_label, mp3_current_track()->title);
    if (mp3_set_embedded_cover_desc() && (g_mp3.cover_img != NULL)) {
        lv_img_set_src(g_mp3.cover_img, &g_mp3.cover_dsc);
    }
    g_mp3.total_bytes = mp3_seed_size(mp3_current_track()->mp3_start, mp3_current_track()->mp3_end);
    g_mp3.fed_bytes = 0;
    g_mp3.duration_ms = 0;
    g_mp3.paused_total_ms = 0;
    g_mp3.pause_started_ms = 0;
    lv_bar_set_value(g_mp3.bar, 0, LV_ANIM_OFF);
    mp3_update_ui();
}

static void mp3_create_page(void)
{
    lv_obj_t *cover;
    lv_obj_t *cover_title;
    bool cover_ok = mp3_set_embedded_cover_desc();

    g_mp3.screen = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(g_mp3.screen, lv_color_hex(0x10141F), 0);
    lv_obj_set_style_bg_opa(g_mp3.screen, LV_OPA_COVER, 0);
    lv_obj_add_flag(g_mp3.screen, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(g_mp3.screen, mp3_page_event_cb, LV_EVENT_ALL, NULL);

    g_mp3.cover_img = lv_img_create(g_mp3.screen);
    lv_obj_set_pos(g_mp3.cover_img, 0, 0);
    if (cover_ok) {
        lv_img_set_src(g_mp3.cover_img, &g_mp3.cover_dsc);
    }

    g_mp3.title_label = lv_label_create(g_mp3.screen);
    lv_label_set_text(g_mp3.title_label, mp3_current_track()->title);
    lv_obj_set_style_text_color(g_mp3.title_label, lv_color_white(), 0);
    lv_obj_set_style_text_font(g_mp3.title_label, &lv_font_DAIMENG_28, 0);
    lv_obj_align(g_mp3.title_label, LV_ALIGN_TOP_MID, 0, 14);

    if (!cover_ok) {
        cover = lv_obj_create(g_mp3.screen);
        lv_obj_set_size(cover, 220, 170);
        lv_obj_align(cover, LV_ALIGN_TOP_MID, 0, 52);
        lv_obj_set_style_radius(cover, 18, 0);
        lv_obj_set_style_bg_color(cover, lv_color_hex(0xF7B267), 0);
        lv_obj_set_style_bg_grad_color(cover, lv_color_hex(0x522B5B), 0);
        lv_obj_set_style_bg_grad_dir(cover, LV_GRAD_DIR_VER, 0);
        lv_obj_set_style_border_width(cover, 0, 0);

        cover_title = lv_label_create(cover);
        lv_label_set_text_fmt(cover_title, "MP3\n%s", mp3_current_track()->title);
        lv_obj_set_style_text_align(cover_title, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_color(cover_title, lv_color_white(), 0);
        lv_obj_set_style_text_font(cover_title, &lv_font_montserratMedium_23, 0);
        lv_obj_center(cover_title);
    }

    g_mp3.state_label = lv_label_create(g_mp3.screen);
    lv_label_set_text(g_mp3.state_label, "Loading");
    lv_obj_set_style_text_color(g_mp3.state_label, lv_color_hex(0xD8DEE9), 0);
    lv_obj_align(g_mp3.state_label, LV_ALIGN_TOP_MID, 0, 202);

    g_mp3.bar = lv_bar_create(g_mp3.screen);
    lv_obj_set_size(g_mp3.bar, 240, 12);
    lv_obj_align(g_mp3.bar, LV_ALIGN_TOP_MID, 0, 230);
    lv_bar_set_range(g_mp3.bar, 0, 100);
    lv_bar_set_value(g_mp3.bar, 0, LV_ANIM_OFF);

    g_mp3.time_label = lv_label_create(g_mp3.screen);
    lv_label_set_text(g_mp3.time_label, "00:00 / --:--");
    lv_obj_set_style_text_color(g_mp3.time_label, lv_color_hex(0xD8DEE9), 0);
    lv_obj_set_style_text_font(g_mp3.time_label, &lv_font_montserratMedium_18, 0);
    lv_obj_align(g_mp3.time_label, LV_ALIGN_TOP_MID, 0, 248);

    mp3_create_btn(g_mp3.screen, LV_SYMBOL_PREV, 68, 272, mp3_prev_event_cb);
    g_mp3.play_btn_label = mp3_create_btn(g_mp3.screen, LV_SYMBOL_PLAY, 148, 272, mp3_play_event_cb);
    mp3_create_btn(g_mp3.screen, LV_SYMBOL_NEXT, 228, 272, mp3_next_event_cb);

    lv_scr_load_anim(g_mp3.screen, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
    guider_ui.mp3_del = true;
    g_mp3.page_del = false;
    /* The map menu's back gesture leaves through mp3_page_leave(). */
    app_menu_page_shown(g_mp3.screen);
    if (g_mp3.ui_timer != NULL) lv_timer_del(g_mp3.ui_timer);
    g_mp3.ui_timer = lv_timer_create(mp3_ui_timer_cb, MP3_UI_UPDATE_MS, NULL);
    g_mp3.ui_ready = true;
    mp3_update_ui();
}

/* Map-mode exit: stop the audio and drop the page, without loading the drawer
 * poster (the menu shows the map right after this returns). The engine's play
 * task keeps its own state; it sees stop_req and unwinds, and every UI update is
 * already guarded by ui_ready/screen. */
void mp3_page_leave(void)
{
    lv_obj_t *scr = g_mp3.screen;

    if (!g_mp3.page_active && (scr == NULL)) {
        mp3_at_log("%s leave ignored inactive", MP3_LOG_PREFIX);
        return;
    }
    g_mp3.stop_req = true;
    g_mp3.restart_req = false;
    g_mp3.load_done = false;
    g_mp3.load_ok = false;
    (void)Liot_AudioStop();

    g_mp3.page_active = false;
    g_mp3.page_exiting = false;
    g_mp3.exit_started_tick = 0U;
    g_mp3.last_exit_tick = lv_tick_get();
    g_mp3.ui_ready = false;
    mp3_delete_timer(&g_mp3.ui_timer);
    mp3_delete_timer(&g_mp3.exit_timer);
    mp3_set_state(MP3_STATE_STOPPED);

    g_mp3.screen = NULL;
    g_mp3.cover_img = NULL;
    g_mp3.title_label = NULL;
    g_mp3.state_label = NULL;
    g_mp3.time_label = NULL;
    g_mp3.play_btn_label = NULL;
    g_mp3.bar = NULL;
    g_mp3.page_del = true;
    /* Next LVGL handler pass (the animation-based delayed delete did not run on
       hardware, which leaked the page). */
    if (scr != NULL) lv_obj_del_async(scr);
    app_owner_release(APP_OWNER_CODEC, "mp3");
    mp3_at_log("%s leave (map home)", MP3_LOG_PREFIX);
}

void mp3_page_enter(void)
{
    if (g_mp3.page_active) {
        mp3_at_log("%s enter ignored active", MP3_LOG_PREFIX);
        return;
    }
    if ((g_mp3.last_exit_tick != 0U) && (lv_tick_elaps(g_mp3.last_exit_tick) < MP3_REENTER_BLOCK_MS)) {
        mp3_at_log("%s enter ignored guard", MP3_LOG_PREFIX);
        return;
    }
    /* One ES8375, two audio apps: the same arbitration xiaozhi uses keeps the
       player from opening the codec under the assistant (or the reverse). */
    if (!app_owner_claim(APP_OWNER_CODEC, "mp3")) {
        mp3_at_log("%s codec busy, page not entered", MP3_LOG_PREFIX);
        app_menu_go_home();
        return;
    }

    mp3_at_log("%s enter begin", MP3_LOG_PREFIX);
    g_mp3.page_active = true;
    g_mp3.page_exiting = false;
    g_mp3.stop_req = false;
    g_mp3.restart_req = false;
    g_mp3.play_finished = false;
    g_mp3.load_done = false;
    g_mp3.load_ok = false;
    mp3_delete_timer(&g_mp3.ui_timer);
    mp3_delete_timer(&g_mp3.exit_timer);

    mp3_create_page();
    mp3_set_state(MP3_STATE_LOADING);
    mp3_update_ui();
    mp3_start_load_task();
    mp3_at_log("%s enter end", MP3_LOG_PREFIX);
}

static void mp3_page_enter_cb(void *arg)
{
    (void)arg;
    mp3_page_enter();
}

void mp3_page_enter_async(void)
{
    lv_async_call(mp3_page_enter_cb, NULL);
}
