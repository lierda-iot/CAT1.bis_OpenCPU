#ifndef MP3_INTERNAL_H
#define MP3_INTERNAL_H

#include <stdbool.h>
#include <stdint.h>

#include "lvgl.h"
#include "liot_audio2.h"
#include "liot_os.h"

#include "mp3_service.h"
#include "mp3_core.h"
#include "mp3_page.h"

/*
 * Shared state between the mp3 streaming engine and its page, while the module
 * is being split (plan stage S4, last module).
 *
 * Why one header with both directions: unlike the location and salary modules,
 * these two halves call each other. The playback task calls mp3_update_ui() and
 * mp3_refresh_track_ui() when the state or the track changes; the buttons call
 * mp3_start_play() / mp3_pause_play() / mp3_switch_track(). Until the engine also
 * moves to app/ this header is the only honest place to declare both.
 *
 * Step 1 (this commit) moves the page to app/src/pages/mp3; the engine, the
 * track table, the audio power-up and the demo thread stay in demo/.
 */

#define MP3_LOG_PREFIX              "[demo_mp3]"
#define MP3_BOOT_DELAY_MS           (8000U)
#define MP3_AUDIO_READY_DELAY_MS    (2000U)

#define MP3_COVER_W                 (360U)
#define MP3_COVER_H                 (360U)
#define MP3_UI_UPDATE_MS            (250U)

/* Streaming feed parameters. */
#define MP3_STREAM_CHUNK_SIZE       (4096U)
#define MP3_WAIT_FINISH_TIMEOUT_S   (120)

/* Autokick for the ES8375 cold-start first-play silence workaround. */
#define MP3_AUTOKICK_DELAY_MS       (500U)
#define MP3_AUTOKICK_PAUSE_MS       (80U)

/* Page exit / long-press gesture. */
#define MP3_EXIT_HOLD_MS            (1200U)
#define MP3_EXIT_MOVE_LIMIT         (12)
#define MP3_RESTART_DELAY_MS        (100U)
#define MP3_ERROR_RETRY_MS          (1000U)
#define MP3_REENTER_BLOCK_MS        (2000U)
#define MP3_EXIT_DELAY_MS           (300U)
#define MP3_TOGGLE_MIN_INTERVAL_MS  (100U)

/*
 * All fields shared between the LVGL task (UI timer / touch callbacks) and the
 * playback task are volatile to guarantee cross-task visibility.
 */
typedef struct {
    volatile bool audio_ready;
    volatile bool stop_req;
    volatile bool restart_req;
    volatile bool play_finished;
    volatile bool page_active;
    volatile bool page_exiting;
    volatile bool resume_req;
    volatile bool stream_started;
    volatile bool load_done;
    volatile bool load_ok;
    volatile bool ui_ready;
    volatile bool loop;
    volatile bool autokicked;
    volatile mp3_state_t state;

    volatile uint32_t current_track;
    volatile uint32_t total_bytes;
    volatile uint32_t fed_bytes;
    volatile uint32_t duration_ms;
    volatile uint32_t started_tick;
    volatile uint32_t paused_total_ms;
    volatile uint32_t paused_tick;
    volatile uint32_t pause_started_ms;
    volatile uint32_t last_exit_tick;
    volatile uint32_t exit_started_tick;
    volatile uint32_t last_toggle_tick;

    uint32_t exit_press_tick;
    lv_point_t exit_press_point;
    bool exit_press_candidate;
    bool page_del;

    liot_task_t play_task;
    liot_task_t load_task;

    lv_obj_t *screen;
    lv_obj_t *cover_img;
    lv_obj_t *title_label;
    lv_obj_t *state_label;
    lv_obj_t *time_label;
    lv_obj_t *play_btn_label;
    lv_obj_t *bar;
    lv_timer_t *ui_timer;
    lv_timer_t *exit_timer;

    lv_img_dsc_t cover_dsc;
} demo_mp3_ctx_t;

extern demo_mp3_ctx_t g_mp3;

/* ---- engine side (stays in demo/src/demo_mp3 until step 2) ---------------- */
void mp3_at_log(const char *fmt, ...);
bool mp3_set_embedded_cover_desc(void);
const mp3_track_t *mp3_current_track(void);
uint32_t mp3_now_ms(void);
uint32_t mp3_elapsed_ms(uint32_t start);
void mp3_set_state_from(mp3_state_t state, const char *reason);
/* Both halves set the state; the macro keeps 
eason = __func__ on either side. */
#define mp3_set_state(s) mp3_set_state_from((s), __func__)
void mp3_start_play(void);
void mp3_pause_play(void);
void mp3_request_restart_play(void);
void mp3_switch_track(int delta);
void mp3_start_load_task(void);
void mp3_service_handle_load_done(void);

/* ---- page side (app/src/pages/mp3) --------------------------------------- */
void mp3_update_ui(void);
void mp3_refresh_track_ui(void);

#endif /* MP3_INTERNAL_H */
