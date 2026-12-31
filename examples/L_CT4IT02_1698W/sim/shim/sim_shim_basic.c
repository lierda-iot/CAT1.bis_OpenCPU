/*
 * Non-display SDK stand-ins: the virtual clock, periodic timers and the GPIO /
 * power calls the UI code makes before it touches the panel.
 *
 * Time is the simulator's own counter, never the wall clock: that is what makes
 * a scenario run reproducible (plan D6).  A timer callback runs inside
 * sim_shim_advance(), i.e. on the frame loop thread, exactly like the 1 ms
 * LVGL tick on the device.
 */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "liot_gpio2.h"
#include "liot_os.h"
#include "liot_power.h"
#include "liot_rtc.h"
#include "liot_sleep.h"

#include "sim_shim.h"

#ifdef SIM_FEATURE_DEMO
#include "sim_demo.h"
#endif

typedef struct sim_timer {
    struct sim_timer *next;
    void (*callback)(void *);
    void *argument;
    uint32_t interval_ms;
    uint32_t due_ms;
    int periodic;
    int active;
} sim_timer_t;

static sim_fb_t *g_fb;
static sim_timer_t *g_timers;
static uint32_t g_now_ms;
static uint32_t g_timer_fires;

void sim_shim_bind(sim_fb_t *fb)
{
    g_fb = fb;
}

sim_fb_t *sim_shim_fb(void)
{
    return g_fb;
}

uint32_t sim_shim_now_ms(void)
{
    return g_now_ms;
}

uint32_t sim_shim_timer_fires(void)
{
    return g_timer_fires;
}

uint32_t liot_rtos_get_system_tick(void)
{
    return g_now_ms;
}

void liot_rtos_task_sleep_ms(uint32 ms)
{
#ifdef SIM_FEATURE_DEMO
    /* In the demo scene one firmware task runs on its own host thread, and its
     * sleeps are the handshake with the frame loop: park here until the loop
     * grants the next slice.  sim_demo_park() returns 0 for every other caller,
     * so the default scenes keep the no-op below. */
    if (sim_demo_park(ms)) {
        return;
    }
#endif
    /* There is no scheduler: a sleeping task would stop the only thread.
     * Callers that need frames keep calling lv_timer_handler() from the loop. */
    (void)ms;
}

void liot_rtos_task_sleep_s(uint32 s)
{
    /* Same reasoning as the millisecond variant: the virtual clock is moved by
     * the frame loop, not by a sleeping task. */
    (void)s;
}

LiotOSStatus_t liot_rtos_timer_create(liot_timer_t *timerRef, liot_timertype_e cyclicalEn,
                                      void (*callBackRoutine)(void *), void *timerArgc)
{
    sim_timer_t *timer;

    if (timerRef == NULL || callBackRoutine == NULL) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    timer = (sim_timer_t *)calloc(1, sizeof(*timer));
    if (timer == NULL) {
        return LIOT_OSI_NO_MEMORY;
    }
    timer->callback = callBackRoutine;
    timer->argument = timerArgc;
    timer->periodic = (cyclicalEn == LIOT_TimerPeriodic);
    timer->next = g_timers;
    g_timers = timer;
    *timerRef = (liot_timer_t)timer;
    return LIOT_OSI_SUCCESS;
}

LiotOSStatus_t liot_rtos_timer_start(liot_timer_t timerRef, uint32 setTime)
{
    sim_timer_t *timer = (sim_timer_t *)timerRef;

    if (timer == NULL) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    timer->interval_ms = (setTime == 0u) ? 1u : (uint32_t)setTime;
    timer->due_ms = g_now_ms + timer->interval_ms;
    timer->active = 1;
    return LIOT_OSI_SUCCESS;
}

LiotOSStatus_t liot_rtos_timer_stop(liot_timer_t timerRef)
{
    sim_timer_t *timer = (sim_timer_t *)timerRef;

    if (timer == NULL) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    timer->active = 0;
    return LIOT_OSI_SUCCESS;
}

LiotOSStatus_t liot_rtos_timer_delete(liot_timer_t timerRef)
{
    sim_timer_t **link = &g_timers;

    while (*link != NULL) {
        if (*link == (sim_timer_t *)timerRef) {
            sim_timer_t *dead = *link;

            *link = dead->next;
            free(dead);
            return LIOT_OSI_SUCCESS;
        }
        link = &(*link)->next;
    }
    return LIOT_OSI_TASK_PARAM_INVALID;
}

void sim_shim_advance(uint32_t ms)
{
    uint32_t step;

    for (step = 0; step < ms; ++step) {
        sim_timer_t *timer;

        g_now_ms++;
        for (timer = g_timers; timer != NULL; timer = timer->next) {
            if (!timer->active || timer->due_ms > g_now_ms) {
                continue;
            }
            timer->callback(timer->argument);
            g_timer_fires++;
            if (timer->periodic) {
                timer->due_ms = g_now_ms + timer->interval_ms;
            } else {
                timer->active = 0;
            }
        }
    }
}

/* ---------------------------------------------------------------- GPIO/power */

liot_gpioerr_e Liot_GpioInit(liot_gpio_e gpio, liot_gpiodir_e mode, liot_gpiolvl_e level,
                             liot_intcb_t *intcb)
{
    (void)gpio;
    (void)mode;
    (void)level;
    (void)intcb;
    return L_GPIO_ERR_SUCCESS;
}

liot_gpioerr_e Liot_GpioInitDirect(int modempin, liot_gpiodir_e mode, liot_gpiolvl_e level,
                                   liot_intcb_t *intcb)
{
    (void)modempin;
    (void)mode;
    (void)level;
    (void)intcb;
    return L_GPIO_ERR_SUCCESS;
}


/* demo_lcd arms a GPIO interrupt and never disarms it; the host has no interrupts to give, so
 * the call only has to succeed for the page to finish its setup. The declaration takes no
 * arguments (components/kernel/lierda_api/liot_gpio2/liot_gpio2.h). */
liot_gpioerr_e Liot_GpioIntEnable(void)
{
    return L_GPIO_ERR_SUCCESS;
}

liot_gpioerr_e Liot_SetPinFunc(int modempin, liot_pinfunc_e func_sel)
{
    (void)modempin;
    (void)func_sel;
    return L_GPIO_ERR_SUCCESS;
}

liot_gpioerr_e Liot_GpioWrite(liot_gpio_e gpio, liot_gpiolvl_e level)
{
    (void)gpio;
    (void)level;
    return L_GPIO_ERR_SUCCESS;
}

liot_gpioerr_e Liot_AonPowerCtl(bool enable)
{
    (void)enable;
    return L_GPIO_ERR_SUCCESS;
}

liot_gpioerr_e Liot_SetVoltage(liot_powerdomain_e domain, liot_volt_e volt)
{
    (void)domain;
    (void)volt;
    return L_GPIO_ERR_SUCCESS;
}

liot_sleep_errcode_e Liot_SleepSetMode(LiotSleepModeCfg_t *cfg)
{
    (void)cfg;
    return (liot_sleep_errcode_e)LIOT_SUCCESS;
}

/* A host process has no reset reason to report; lvgl.c logs it and moves on. */
liot_power_errcode_e liot_get_powerup_reason(UINT8 *reason)
{
    if (reason != NULL) {
        *reason = LIOT_PWRUP_UNKNOWN;
    }
    return (liot_power_errcode_e)LIOT_SUCCESS;
}

/* ---------------------------------------------------------- tasks and sems */

LiotOSStatus_t liot_rtos_semaphore_create(liot_sem_t *semaRef, uint32 initialCount)
{
    uint32_t *counter;

    if (semaRef == NULL) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    counter = (uint32_t *)calloc(1, sizeof(*counter));
    if (counter == NULL) {
        return LIOT_OSI_NO_MEMORY;
    }
    *counter = (uint32_t)initialCount;
    *semaRef = (liot_sem_t)counter;
    return LIOT_OSI_SUCCESS;
}

LiotOSStatus_t liot_rtos_semaphore_wait(liot_sem_t semaRef, uint32 timeout)
{
    (void)timeout;   /* nothing to block on: the host runs one thread */
    if (semaRef == NULL) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    if (*(uint32_t *)semaRef == 0u) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    (*(uint32_t *)semaRef)--;
    return LIOT_OSI_SUCCESS;
}

LiotOSStatus_t liot_rtos_semaphore_release(liot_sem_t semaRef)
{
    if (semaRef == NULL) {
        return LIOT_OSI_TASK_PARAM_INVALID;
    }
    (*(uint32_t *)semaRef)++;
    return LIOT_OSI_SUCCESS;
}

/* Tasks are recorded, not started: the simulator drives the product's main
 * loop on the frame thread instead of spawning one (plan D3).  lvgl.c's
 * lvgl_task() body is called directly by the app scene, and lvgl_init() - the
 * only function that would wait on a spawned task - is not used. */
LiotOSStatus_t liot_rtos_task_create(liot_task_t *taskRef, uint32 stackSize, uint8 priority,
                                     char *taskName, void (*taskStart)(void *), void *argv, ...)
{
    (void)stackSize;
    (void)priority;
    (void)taskName;
    (void)taskStart;
    (void)argv;
    if (taskRef != NULL) {
        *taskRef = NULL;
    }
    return LIOT_OSI_SUCCESS;
}

/* Nothing was started, so there is nothing to stop; the attitude page calls this
 * on its way out. */
LiotOSStatus_t liot_rtos_task_delete(liot_task_t taskRef)
{
    (void)taskRef;
    return LIOT_OSI_SUCCESS;
}

/* osDelay(): the virtual clock only moves when the frame loop advances it, so a
 * delay is a no-op that reports success. */
osStatus_t osDelay(uint32_t ticks)
{
    (void)ticks;
    return osOK;
}

/* CMSIS kernel tick: the same millisecond clock every other shim call reads. */
uint32_t osKernelGetTickCount(void)
{
    return sim_shim_now_ms();
}

/* --------------------------------------------------------------------- nvm */

/*
 * The salary page keeps its records in NVM.  The host has no flash, so a read
 * finds nothing and returns 0 bytes: the page then starts from its defaults,
 * which is what a scenario expects.  Writes accept nothing for the same reason,
 * and neither pretends to have stored data it cannot hold.
 */
int liot_nvm_fread(const char *config_file_name, void *buffer, size_t size, size_t num)
{
    (void)config_file_name;
    (void)buffer;
    (void)size;
    (void)num;
    return 0;
}

int liot_nvm_fwrite(const char *config_file_name, void *buffer, size_t size, size_t num)
{
    (void)config_file_name;
    (void)buffer;
    (void)size;
    (void)num;
    return 0;
}

/* --------------------------------------------------------------------- rtc */

/*
 * A fixed wall clock that only moves with the virtual one.  The salary page
 * stamps its records with the date, so a real host clock would make every run
 * differ; a frozen date plus elapsed milliseconds keeps runs comparable while
 * still letting the page see time pass.
 */
#define SIM_RTC_EPOCH_SECONDS (30u + 8u * 60u + 10u * 3600u + 27u * 86400u)

liot_errcode_rtc_e liot_rtc_get_time(liot_rtc_time_s *tm)
{
    uint32_t elapsed;
    uint32_t total;

    if (tm == NULL) {
        return LIOT_RTC_INVALID_PARAM_ERR;
    }
    elapsed = sim_shim_now_ms() / 1000u;
    total = SIM_RTC_EPOCH_SECONDS + elapsed;
    tm->tm_sec = (int)(total % 60u);
    tm->tm_min = (int)((total / 60u) % 60u);
    tm->tm_hour = (int)((total / 3600u) % 24u);
    tm->tm_mday = 27;
    tm->tm_mon = 11;
    tm->tm_year = 2026;
    tm->tm_wday = 5;
    return LIOT_RTC_SUCCESS;
}

/* The page also sets the time when the user edits it; the host keeps the value
 * nowhere, because nothing in a scenario depends on it persisting. */
liot_errcode_rtc_e liot_rtc_set_time(liot_rtc_time_s *tm)
{
    if (tm == NULL) {
        return LIOT_RTC_INVALID_PARAM_ERR;
    }
    return LIOT_RTC_SUCCESS;
}

/* ------------------------------------------------------------------- memory */
/* The host has one heap and no idea how much of it the firmware would see.  These
 * three answer with a fixed, plausible budget instead of zeros: a page that prints
 * "heap total=0 free=0" looks like a broken build, while "total=512 KB free=384 KB"
 * is what a reader expects to see and what a layout decision would be based on.
 * The free figure is derived from the panel buffers the simulator really allocated,
 * so a --size change moves it. */
#define SIM_HEAP_TOTAL_BYTES (512u * 1024u)

size_t liot_xPortGetTotalHeapSize(void)
{
    return (size_t)SIM_HEAP_TOTAL_BYTES;
}

size_t liot_xPortGetFreeHeapSize(void)
{
    size_t used = 0u;

    if (g_fb != NULL) {
        used = (size_t)g_fb->width * (size_t)g_fb->height * sizeof(uint16_t) * 2u;
    }
    return (used < (size_t)SIM_HEAP_TOTAL_BYTES) ? ((size_t)SIM_HEAP_TOTAL_BYTES - used)
                                                 : 0u;
}

size_t liot_xPortGetMinimumEverFreeHeapSize(void)
{
    /* Nothing here consumes the heap over time, so the low-water mark is whatever is
     * free now - reported as such rather than invented. */
    return liot_xPortGetFreeHeapSize();
}

void *liot_rtos_malloc(size_t size)
{
    return malloc(size);
}

void liot_rtos_free(void *ptr)
{
    free(ptr);
}

/* Critical sections on the host: the simulator runs the app on one thread, so
 * "stop the world" is a no-op. The button demo takes a section around its ring
 * writes and reads the running clock, so the three calls have to exist or that page
 * cannot link.
 *
 * The clock is the shim's own millisecond counter, not clock(): a scenario's output
 * must depend on the frame count alone (the header explains why the wall clock is
 * never consulted). */
void liot_rtos_enter_critical(void)
{
}

void liot_rtos_exit_critical(void)
{
}

uint32_t liot_rtos_get_running_time(void)
{
    return (uint32_t)sim_shim_now_ms();
}
