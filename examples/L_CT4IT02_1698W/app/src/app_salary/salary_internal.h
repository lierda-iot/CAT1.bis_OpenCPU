#ifndef SALARY_INTERNAL_H
#define SALARY_INTERNAL_H

#include <stdbool.h>
#include <stdint.h>

#include "lvgl.h"
#include "liot_rtc.h"

#include "salary_core_utils.h"

/*
 * Shared state and helpers for the salary module, before it is fully split.
 *
 * Plan stage S4 step 1 moved the RTC, the config file and the pure arithmetic
 * into app/src/services/salary/ (they were the parts with no LVGL in them); the
 * page and the coin audio still live in
 * demo/src/demo_salary_calculator/demo_salary_calculator.c until step 2.
 *
 * Until then the context struct is shared: `salary_diag_log()` prints the view
 * handles, the coin task reads `page_active`, and pretending otherwise would
 * mean changing behaviour in a rename. The next step splits it by owner.
 *
 * Direction note: this header is in app/ and the page still lives in demo/, so
 * the page reaches *down* into app here. That is the intended direction; when
 * step 2 lands the page joins this side and only demo_location's thread stays
 * behind.
 */

#define SALARY_NVM_FILE          "salary_calc.cfg"
#define SALARY_COIN_WAV_PATH     "/extflash/salary/coin_burst.wav"
#define SALARY_COIN_COUNT        18
#define SALARY_TIMEZONE_HOURS    8
#define SALARY_BURST_COIN_COUNT  10
#define SALARY_REENTER_BLOCK_MS  2000
#define SALARY_EXIT_HOLD_MS      1200U
#define SALARY_EXIT_MOVE_LIMIT   12

typedef struct {
    lv_obj_t *settings_scr;
    lv_obj_t *earning_scr;
    lv_obj_t *rtc_label;
    lv_obj_t *salary_ta;
    lv_obj_t *interval_ta;
    lv_obj_t *kb;
    lv_obj_t *start_hour;
    lv_obj_t *start_min;
    lv_obj_t *end_hour;
    lv_obj_t *end_min;
    lv_obj_t *rtc_year;
    lv_obj_t *rtc_mon;
    lv_obj_t *rtc_day;
    lv_obj_t *rtc_hour;
    lv_obj_t *rtc_min;
    lv_obj_t *amount_label;
    lv_obj_t *coin[SALARY_COIN_COUNT];
    lv_timer_t *earning_timer;
    lv_timer_t *first_sound_timer;
    lv_timer_t *exit_timer;
    salary_config_t cfg;
    uint32_t last_sound_level;
    uint32_t last_exit_tick;
    uint32_t exit_press_tick;
    lv_point_t exit_press_point;
    bool exit_press_candidate;
    bool audio_ready;
    bool audio_warmed;
    bool page_active;
    bool page_exiting;
    bool page_del;
    volatile bool audio_playing;
} salary_ui_t;

extern salary_ui_t g_salary;

/* Diagnostics: one line with the stage plus the handles, used on both sides. */
void salary_diag_log(const char *stage);

/* RTC in local time (device time + SALARY_TIMEZONE_HOURS). */
bool rtc_get_local_time(liot_rtc_time_s *tm);
void rtc_local_to_device_time(liot_rtc_time_s *tm);

/* Config file in NVM; load_config() falls back to the defaults. */
void load_config(void);
void save_config(void);

/* Earned so far, in cents, for the given local time. */
uint32_t earned_cent(const liot_rtc_time_s *tm);

/* Play the coin sound once (the audio half still lives in demo/, step 2). */
void play_coin_sound(void);

#endif /* SALARY_INTERNAL_H */
