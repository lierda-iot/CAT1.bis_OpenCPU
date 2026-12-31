/*
 * The demo scene: one firmware demo task, run on one host thread.
 *
 * Part of the optional build (tools/build.py --feature demo).  Nothing here is
 * compiled into the default simulator, which is what keeps build/sim.exe - and
 * the four scenes it already serves - unchanged.
 *
 * Shape (plan A'):
 *   - the frame loop keeps the panel, the clock, present() and --snapshot;
 *   - this one thread runs the demo's own liot_*_demo_thread(), which owns LVGL:
 *     it calls lv_init(), builds the page and pumps lv_task_handler() itself;
 *   - the two threads do not run at the same time.  liot_rtos_task_sleep_ms()
 *     parks this thread and sim_demo_step() resumes it for exactly one slice,
 *     so frames are reproducible and a snapshot cannot catch a half-drawn page.
 *
 * The handshake counts parks, it does not poll a flag: "parked" stays true while
 * the demo thread has not been scheduled yet, so waiting for the level would
 * return before the slice ran.  sim_demo_step() waits for the next park instead.
 *
 * If the demo thread ever runs for more than SIM_DEMO_SLICE_TIMEOUT_MS without
 * sleeping, the handshake is abandoned and the scene keeps running free: a
 * frozen window would hide the bug the scene exists to show, and the fallback
 * says so on stderr.
 */
#include <stdio.h>
#include <string.h>

#include <SDL_mutex.h>
#include <SDL_thread.h>

#include "pomodoro_ui.h"
#include "quiz_ui.h"
#include "tetris_ui.h"
#include "demo_audio_meter_ui.h"
#include "demo_battery_ui.h"

/* demo_button_touchkey ships no header; 0demo_main.c declares the thread the same way. */
void liot_button_touchkey_demo_thread(void *argv);
void boot_splash_service_thread(void *argv);
void record_card_service_thread(void *argv);

#include "sim_demo.h"

#define SIM_DEMO_SLICE_TIMEOUT_MS 2000

typedef struct {
    const char *name;
    void (*entry)(void *);
    const char *source;
} sim_demo_entry_t;

/* The registry is the single source of truth for --demo and for the help text:
 * a name that is not here is refused, instead of starting an empty scene. */
static const sim_demo_entry_t g_demos[] = {
    /* A single-page product: one timer, one key, touch for skip. It is the demo
     * that exercises the PWRKEY press/hold distinction and a 1 s redraw path,
     * both of which the other two pages leave untested. */
    { "pomodoro", pomodoro_service_thread,
      "app/src/app_pomodoro/pomodoro_ui.c" },
    /* A content page: a Chinese question bank, one tap answers, and the record
     * is written to a named NVM file. It is the demo that exercises the
     * per-page CJK subset font and the NVM read/write path. */
    { "quiz", quiz_service_thread,
      "app/src/app_quiz/quiz_ui.c" },
    /* A real-time page: gravity, input and a custom-drawn 10x20 board. It is
     * the demo that proves the scene can drive a page faster than once a second
     * without per-cell widgets. */
    { "tetris", tetris_service_thread,
      "app/src/app_tetris/tetris_ui.c" },
    /* A level bar driven by a microphone sampler: the page that exercises a
     * high-rate producer feeding a slower widget. The audio call is stubbed, so
     * the bar sits at zero - the page still has to build and paint. */
    { "audio_meter", liot_audio_meter_demo_thread,
      "demo/src/demo_audio_es8375/audio_meter/demo_audio_meter_ui.c" },
    /* The battery gauge: a static page redrawn from one status snapshot. It is the
     * demo that draws a full panel with custom objects (shell, fill, bolt) rather
     * than stock widgets, and the value it shows is fixed by a stub. */
    { "battery_ui", liot_battery_ui_demo_thread,
      "demo/src/demo_battery/demo_battery_ui.c" },
    /* The key monitor: a text ring of button events, drawn with plain labels. It is
     * the page that proves the scene can host a list-style page, and it depends on
     * the button demo because that is where the events come from. */
    /* Direct-write splash: it paints one full frame through liot_lcd_write in its
     * static mode, so the host path is covered without a VPU. */
    { "boot_splash", boot_splash_service_thread,
      "app/src/app_boot_splash/boot_splash.c" },
    { "keymon", liot_button_touchkey_demo_thread,
      "demo/src/demo_button/demo_button_touchkey.c" },
    /* Record card: the host branch supplies a deterministic service status,
     * while the real LVGL page and its button/timer path stay compiled. */
    { "record_card", record_card_service_thread,
      "app/src/app_record_card/record_card_ui.c" },
};

#define SIM_DEMO_COUNT ((int)(sizeof(g_demos) / sizeof(g_demos[0])))

static SDL_Thread *g_thread;
static SDL_mutex *g_lock;
static SDL_cond *g_cond;
static SDL_TLSID g_tls;      /* non-NULL inside the demo thread only */
static unsigned long long g_park_seq;  /* ++ by the demo thread on every park */
static int g_tls_ready;
static int g_grant;         /* the main thread handed one slice over */
static int g_parked;        /* the demo thread is waiting to be resumed */
static int g_done;          /* the demo thread returned (or failed early) */
static int g_freerun;       /* the handshake timed out; both threads now run free */
static const sim_demo_entry_t *g_current;
static long g_steps;

int sim_demo_available(const char *name)
{
    int i;
    if (name == NULL) {
        return 0;
    }
    for (i = 0; i < SIM_DEMO_COUNT; ++i) {
        if (strcmp(g_demos[i].name, name) == 0) {
            return 1;
        }
    }
    return 0;
}

const char *sim_demo_names(void)
{
    static char names[256];
    size_t used = 0;
    int i;

    names[0] = '\0';
    for (i = 0; i < SIM_DEMO_COUNT; ++i) {
        int wrote = snprintf(names + used, sizeof(names) - used, "%s%s",
                             (i == 0) ? "" : ", ", g_demos[i].name);
        if (wrote <= 0 || (size_t)wrote >= sizeof(names) - used) {
            break;
        }
        used += (size_t)wrote;
    }
    return names;
}

void sim_demo_list(void)
{
    size_t i;

    printf("demo scene: %d page(s)\n", SIM_DEMO_COUNT);
    for (i = 0; i < SIM_DEMO_COUNT; ++i) {
        printf("  %-14s %s\n", g_demos[i].name, g_demos[i].source);
    }
}

const char *sim_demo_source(const char *name)
{
    int i;
    for (i = 0; i < SIM_DEMO_COUNT; ++i) {
        if (strcmp(g_demos[i].name, name) == 0) {
            return g_demos[i].source;
        }
    }
    return NULL;
}

static int demo_is_this_thread(void)
{
    /* A thread-local marker, not a thread id: on Windows SDL_GetThreadID() reports the
     * handle from _beginthreadex while SDL_ThreadID() reports GetCurrentThreadId(), so
     * comparing them says "different thread" for the demo thread itself. */
    return g_tls_ready && SDL_TLSGet(g_tls) != NULL;
}

/* Called from the shim's liot_rtos_task_sleep_ms().  Returns 1 when the call was
 * consumed (demo thread), 0 when the caller should treat it as a device sleep. */
int sim_demo_park(uint32_t ms)
{
    (void)ms;
    if (g_thread == NULL || !demo_is_this_thread()) {
        return 0;
    }
    SDL_LockMutex(g_lock);
    if (g_freerun) {
        SDL_UnlockMutex(g_lock);
        return 1;
    }
    g_parked = 1;
    g_park_seq++;
    SDL_CondSignal(g_cond);
    while (!g_grant) {
        SDL_CondWait(g_cond, g_lock);
    }
    g_grant = 0;
    g_parked = 0;
    SDL_UnlockMutex(g_lock);
    return 1;
}

static int demo_thread_main(void *unused)
{
    (void)unused;

    SDL_TLSSet(g_tls, (void *)1, NULL);
    SDL_LockMutex(g_lock);
    g_parked = 1;
    g_park_seq++;
    SDL_CondSignal(g_cond);
    while (!g_grant && !g_done) {
        SDL_CondWait(g_cond, g_lock);
    }
    g_grant = 0;
    g_parked = 0;
    SDL_UnlockMutex(g_lock);

    g_current->entry(NULL);

    SDL_LockMutex(g_lock);
    g_done = 1;
    g_park_seq++;
    SDL_CondSignal(g_cond);
    SDL_UnlockMutex(g_lock);
    return 0;
}

int sim_demo_start(const char *name)
{
    int i;

    if (!sim_demo_available(name)) {
        fprintf(stderr, "unknown demo '%s' (this build has: %s)\n",
                (name != NULL) ? name : "(null)", sim_demo_names());
        return -1;
    }
    if (g_thread != NULL) {
        fprintf(stderr, "a demo is already running ('%s')\n", g_current->name);
        return -1;
    }
    for (i = 0; i < SIM_DEMO_COUNT; ++i) {
        if (strcmp(g_demos[i].name, name) == 0) {
            g_current = &g_demos[i];
            break;
        }
    }
    g_lock = SDL_CreateMutex();
    g_cond = SDL_CreateCond();
    g_tls = SDL_TLSCreate();
    g_tls_ready = (g_tls != 0);
    if (g_lock == NULL || g_cond == NULL || !g_tls_ready) {
        fprintf(stderr, "cannot allocate the demo handshake\n");
        return -1;
    }
    g_grant = 0;
    g_parked = 0;
    g_done = 0;
    g_freerun = 0;
    g_steps = 0;
    g_thread = SDL_CreateThread(demo_thread_main, "sim-demo", NULL);
    if (g_thread == NULL) {
        fprintf(stderr, "cannot create the demo thread: %s\n", SDL_GetError());
        return -1;
    }
    return 0;
}

int sim_demo_step(void)
{
    unsigned long long want;

    if (g_thread == NULL) {
        return 0;
    }
    SDL_LockMutex(g_lock);
    if (g_done) {
        SDL_UnlockMutex(g_lock);
        return 0;
    }
    if (g_freerun) {
        SDL_UnlockMutex(g_lock);
        return 1;
    }
    want = g_park_seq + 1;
    g_grant = 1;
    SDL_CondSignal(g_cond);
    /* Wait for the slice to end: the demo thread parks in liot_rtos_task_sleep_ms()
     * or returns from its entry, and both bump the sequence number. */
    while (g_park_seq < want && !g_done) {
        if (SDL_CondWaitTimeout(g_cond, g_lock, SIM_DEMO_SLICE_TIMEOUT_MS) ==
            SDL_MUTEX_TIMEDOUT) {
            g_freerun = 1;
            SDL_UnlockMutex(g_lock);
            fprintf(stderr, "[demo] a slice exceeded %d ms (waiting on input?); "
                            "running without the frame handshake\n",
                    SIM_DEMO_SLICE_TIMEOUT_MS);
            return 1;
        }
    }
    g_steps++;
    SDL_UnlockMutex(g_lock);
    return 0;
}

int sim_demo_running(void)
{
    return g_thread != NULL && !g_done;
}

int sim_demo_freerun(void)
{
    return g_freerun;
}

long sim_demo_steps(void)
{
    return g_steps;
}

const char *sim_demo_current(void)
{
    return (g_current != NULL) ? g_current->name : "";
}

void sim_demo_stop(void)
{
    if (g_thread == NULL) {
        return;
    }
    SDL_LockMutex(g_lock);
    g_done = 1;
    g_grant = 1;
    SDL_CondSignal(g_cond);
    SDL_UnlockMutex(g_lock);
    /* The demo's loop never returns: joining would wait forever.  Detaching lets the
     * process exit take the thread with it, which is what a firmware task looks like. */
    SDL_DetachThread(g_thread);
    g_thread = NULL;
    SDL_DestroyCond(g_cond);
    SDL_DestroyMutex(g_lock);
    g_cond = NULL;
    g_lock = NULL;
}
