/**
 * @file salary_service.c
 * @brief The salary module's non-UI half: RTC, config file, earned arithmetic.
 *
 * Split out of demo/src/demo_salary_calculator/demo_salary_calculator.c in step 1
 * of plan stage S4. The bodies are the originals, moved with only their linkage
 * changed; the context struct comes with them because salary_diag_log() prints
 * the view handles and the coin task reads page_active, and rewriting that here
 * would be a behaviour change inside a rename.
 *
 * The page, the coin audio and the demo thread stay in demo/ until step 2.
 */
#include "salary_internal.h"

#include <stdint.h>
#include <stdio.h>

#include "liot_log.h"
#include "liot_nv.h"
#include "liot_rtc.h"

/* Weak on purpose: a build without the heap accounting still links, and the log
 * line then reports 0/0 instead of failing. Same declaration the file had. */
extern uint32_t liot_get_free_heap_size(void) __attribute__((weak));
extern uint32_t liot_get_total_heap_size(void) __attribute__((weak));

salary_ui_t g_salary;

void salary_diag_log(const char *stage)
{
    uint32_t free_heap = liot_get_free_heap_size ? liot_get_free_heap_size() : 0;
    uint32_t total_heap = liot_get_total_heap_size ? liot_get_total_heap_size() : 0;
    liot_trace("[salary] %s free_heap=%lu total_heap=%lu settings=%p earning=%p active=%d audio=%d/%d\n",
               stage,
               (unsigned long)free_heap,
               (unsigned long)total_heap,
               g_salary.settings_scr,
               g_salary.earning_scr,
               g_salary.page_active ? 1 : 0,
               g_salary.audio_ready ? 1 : 0,
               g_salary.audio_warmed ? 1 : 0);
}

static salary_time_fields_t salary_to_fields(const liot_rtc_time_s *tm)
{
    salary_time_fields_t f;
    f.tm_year = tm->tm_year;
    f.tm_mon = tm->tm_mon;
    f.tm_mday = tm->tm_mday;
    f.tm_hour = tm->tm_hour;
    f.tm_min = tm->tm_min;
    f.tm_sec = tm->tm_sec;
    return f;
}

static void salary_from_fields(liot_rtc_time_s *tm, const salary_time_fields_t *f)
{
    tm->tm_year = f->tm_year;
    tm->tm_mon = f->tm_mon;
    tm->tm_mday = f->tm_mday;
    tm->tm_hour = f->tm_hour;
    tm->tm_min = f->tm_min;
    tm->tm_sec = f->tm_sec;
}

static void rtc_add_hours(liot_rtc_time_s *tm, int hours)
{
    salary_time_fields_t f = salary_to_fields(tm);
    salary_time_add_hours(&f, hours);
    salary_from_fields(tm, &f);
}

bool rtc_get_local_time(liot_rtc_time_s *tm)
{
    if (liot_rtc_get_time(tm) != LIOT_RTC_SUCCESS) return false;
    rtc_add_hours(tm, SALARY_TIMEZONE_HOURS);
    return true;
}

void rtc_local_to_device_time(liot_rtc_time_s *tm)
{
    rtc_add_hours(tm, -SALARY_TIMEZONE_HOURS);
}

void load_config(void)
{
    int ret = liot_nvm_fread(SALARY_NVM_FILE, &g_salary.cfg, sizeof(g_salary.cfg), 1);
    if (ret <= 0 || !salary_config_is_valid(&g_salary.cfg)) {
        salary_config_init_defaults(&g_salary.cfg);
    }
}

void save_config(void)
{
    salary_config_prepare_save(&g_salary.cfg);
    liot_nvm_fwrite(SALARY_NVM_FILE, &g_salary.cfg, sizeof(g_salary.cfg), 1);
}

uint32_t earned_cent(const liot_rtc_time_s *tm)
{
    salary_time_fields_t f = salary_to_fields(tm);
    return salary_earned_cent(&g_salary.cfg, &f);
}
