/**
 * @file boot_splash.c
 * @brief Single boot-splash entry: GIF playback or a static full frame on the
 *        same panel, with one log prefix.
 *
 * Public contract
 * ---------------
 *   APP_BOOT_SPLASH_EN=y
 *   BOOT_SPLASH_MODE=gif|static   (default: gif)
 *   BOOT_SPLASH_ASSET=<gif or 360x360 RGB565 full frame>
 *   BOOT_ASSET_TAG=<evidence tag>
 *   log prefix: [boot-splash]
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#include "boot_splash_core.h"
#include "boot_splash_panel.h"
#include "app_features.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "liot_log.h"
#include "liot_os.h"
#if defined(BOOT_SPLASH_SHOT_EN)
/* ui_scrshot_emit() writes through a sink, not to the log directly: app_scrshot_at.c and ui_widgets.c
 * each attach their own. Without one it returns -1 and says nothing, which is exactly what the
 * first four attempts looked like. */
static void boot_splash_shot_sink(void *ctx, const char *line)
{
    (void)ctx;
    liot_trace("%s\n", line);
}
#endif

#if defined(BOOT_SPLASH_SHOT_EN)
#include "ui_scrshot.h"
#endif

#ifndef BOOT_SPLASH_MODE_STATIC
#include "boot_splash_gif.h"
#endif

#define BOOT_SPLASH_LOG_PREFIX "[boot-splash]"

/* Last play's numbers, kept as a small read-only diagnostic API. */
static splash_timing_t g_splash_last;
static bool g_splash_played = false;
/* Capture resolution divider: 2 is the size the other device frames use, 1 is a full frame for
 * comparing against the host without any resampling in the way. */
#ifndef BOOT_SPLASH_SHOT_SCALE
#define BOOT_SPLASH_SHOT_SCALE 2
#endif
#ifndef BOOT_ASSET_TAG
#define BOOT_ASSET_TAG "default"
#endif

extern const uint8_t boot_splash_asset_data[];
extern const uint8_t boot_splash_asset_end[];

#ifdef BOOT_SPLASH_MODE_STATIC
static uint32_t boot_splash_asset_size(void)
{
    return (uint32_t)(boot_splash_asset_end - boot_splash_asset_data);
}

static void boot_splash_trace_static_timing(bool reprint,
                                                 const splash_timing_t *tm)
{
    if (reprint) {
        liot_trace(BOOT_SPLASH_LOG_PREFIX " summary boot=%ums lcd=%ums paint=%ums fade=%ums\n",
                   (unsigned int)tm->boot_ms,
                   (unsigned int)tm->lcd_ms,
                   (unsigned int)tm->paint_ms,
                   (unsigned int)tm->fade_ms);
    } else {
        liot_trace(BOOT_SPLASH_LOG_PREFIX " timing boot=%ums lcd=%ums paint=%ums fade=%ums\n",
                   (unsigned int)tm->boot_ms,
                   (unsigned int)tm->lcd_ms,
                   (unsigned int)tm->paint_ms,
                   (unsigned int)tm->fade_ms);
    }
}

#if defined(BOOT_SPLASH_SHOT_EN)
/* Arm before the paint, finish after it, emit on this thread. Emitting here is safe precisely
 * because this thread has nothing else to do afterwards: if the log ring is full the splash
 * stalls, and the AT port stays answered. */
static void boot_splash_shot_emit_later(void)
{
    /* The port that carries these lines only starts listening after the module is up, and the
     * splash paints at 200-500 ms - measured by capturing four boots and getting the same 8
     * lines each time, none of them from before the paint. So the frame is fed during the paint
     * and emitted once the console is listening. */
    liot_rtos_task_sleep_ms(3000);
    ui_scrshot_attach(boot_splash_shot_sink, NULL);
    if (!ui_scrshot_finish()) {
        liot_trace(BOOT_SPLASH_LOG_PREFIX " shot incomplete written=%u\n",
                   (unsigned int)ui_scrshot_written());
        ui_scrshot_release_frame();
        return;
    }
    (void)ui_scrshot_emit(BOOT_SPLASH_SHOT_SCALE);
    ui_scrshot_release_frame();
}
#endif

static void boot_splash_static(void)
{
    splash_timing_t tm = {0};
    splash_rect_t frame = splash_full_frame();
#if defined(BOOT_SPLASH_SHOT_EN)
    const bool shot_armed = ui_scrshot_begin((int32_t)BOOT_SPLASH_PANEL_WIDTH,
                                          (int32_t)BOOT_SPLASH_PANEL_HEIGHT);

    /* One line, because the silent failure mode is indistinguishable from "no frame asked for":
     * ui_scrshot_begin() refuses when it is not idle, when the size is out of range, or when one of
     * its three allocations fails - and at boot a failing malloc is the one worth ruling out. */
    liot_trace(BOOT_SPLASH_LOG_PREFIX " shot_armed=%d\n", (int)(shot_armed ? 1 : 0));
#endif
    uint32_t expected = splash_frame_bytes();
    uint32_t asset_bytes = boot_splash_asset_size();
    uint32_t t_start = liot_rtos_get_system_tick();
    uint32_t t_boot;
    uint32_t t_lcd;
    uint32_t t_paint;
    uint32_t t_shown;
    bool painted = false;
    uint32_t bytes_written = 0u;

    liot_trace(BOOT_SPLASH_LOG_PREFIX " demo start mode=static\n");
    liot_rtos_task_sleep_ms(BOOT_SPLASH_STATIC_BOOT_DELAY_MS);
    t_boot = liot_rtos_get_system_tick();
    tm.boot_ms = t_boot - t_start;

    if (!splash_panel_open()) {
        return;
    }
    t_lcd = liot_rtos_get_system_tick();
    tm.lcd_ms = t_lcd - t_boot;

    if (asset_bytes != expected) {
        liot_trace(BOOT_SPLASH_LOG_PREFIX " asset size=%u expected=%u\n",
                   (unsigned int)asset_bytes,
                   (unsigned int)expected);
        return;
    }

    liot_trace(BOOT_SPLASH_LOG_PREFIX " mode=static frame=%dx%d bytes=%u\n",
               (int)frame.w, (int)frame.h, (unsigned int)expected);

    painted = splash_panel_write_ro(&frame, boot_splash_asset_data);
    if (painted) {
        bytes_written = expected;
    }
    splash_panel_refresh();
#if defined(BOOT_SPLASH_SHOT_EN)
    /* The paint is done, so the encoder has the whole panel; emit before the ramp so the frame
     * shows the splash as drawn, not mid-fade. */
    if (shot_armed) {
        boot_splash_shot_emit_later();
    } else {
        ui_scrshot_release_frame();
    }
#endif
    t_paint = liot_rtos_get_system_tick();
    tm.paint_ms = t_paint - t_lcd;

    splash_panel_ramp();
    t_shown = liot_rtos_get_system_tick();
    tm.fade_ms = t_shown - t_paint;
    g_splash_last = tm;

    liot_trace(BOOT_SPLASH_LOG_PREFIX " painted=%d bytes=%u err=%u\n",
               (int)(painted ? 1 : 0),
               (unsigned int)bytes_written,
               (unsigned int)splash_panel_errors());
    if (!painted) {
        liot_trace(BOOT_SPLASH_LOG_PREFIX " paint failed\n");
    }
    boot_splash_trace_static_timing(false, &tm);

    liot_rtos_task_sleep_ms(BOOT_SPLASH_REPRINT_DELAY_MS);
    liot_trace(BOOT_SPLASH_LOG_PREFIX " mode=static tag=" BOOT_ASSET_TAG "\n");
    liot_trace(BOOT_SPLASH_LOG_PREFIX " painted=%d bytes=%u err=%u\n",
               (int)(painted ? 1 : 0),
               (unsigned int)bytes_written,
               (unsigned int)splash_panel_errors());
    boot_splash_trace_static_timing(true, &tm);
    liot_trace(BOOT_SPLASH_LOG_PREFIX " heap free=%u min=%u\n",
               (unsigned int)liot_xPortGetFreeHeapSize(),
               (unsigned int)liot_xPortGetMinimumEverFreeHeapSize());
}
#endif /* BOOT_SPLASH_MODE_STATIC */

/* ---------------------------------------------------------------------------
 * Entry points
 *
 * Two of them, one asset:
 *   boot_splash_play_asset()      show the material on the raw panel. Called
 *                                 once, before LVGL owns the panel: by user_main
 *                                 in an app build (the plan's "asset before the
 *                                 first frame") and by the demo task below.
 *   boot_splash_service_thread()  demo build: play, then idle, exactly as before.
 *
 * Boot splash is a boot asset only; it never registers a menu page.
 * ------------------------------------------------------------------------- */

void boot_splash_play_asset(void)
{
#ifndef BOOT_SPLASH_MODE_STATIC
    splash_timing_t tm = {0};
    uint32_t t_start = liot_rtos_get_system_tick();
    uint32_t t_boot;

    liot_trace(BOOT_SPLASH_LOG_PREFIX " demo start mode=gif\n");
    liot_rtos_task_sleep_ms(BOOT_SPLASH_GIF_BOOT_DELAY_MS);
    t_boot = liot_rtos_get_system_tick();
    tm.boot_ms = t_boot - t_start;

    if (!splash_panel_open()) {
        return;
    }
    tm.lcd_ms = liot_rtos_get_system_tick() - t_boot;
    splash_gif_run(&tm, t_start);
    g_splash_last = tm;
#if !APP_BOOT_SPLASH_STANDALONE
    liot_trace(BOOT_SPLASH_LOG_PREFIX " handoff modes=gif\n");
    splash_panel_handoff();
#endif
#else
    boot_splash_static();
#if !APP_BOOT_SPLASH_STANDALONE
    liot_trace(BOOT_SPLASH_LOG_PREFIX " handoff modes=static\n");
    splash_panel_handoff();
#else
    /* Standalone splash: no app/menu will take the panel, so keep the last
     * painted frame and let the low-priority task sleep. */
    for (;;) {
        liot_rtos_task_sleep_s(BOOT_SPLASH_IDLE_SLEEP_S);
    }
#endif
#endif
    g_splash_played = true;
}

void boot_splash_service_thread(void *argv)
{
    (void)argv;

    boot_splash_play_asset();

    while (1) {
        liot_rtos_task_sleep_s(BOOT_SPLASH_IDLE_SLEEP_S);
    }
}

/* ------------------------------------------------------ observability API */

const uint8_t *boot_splash_asset_bytes(uint32_t *size)
{
    if (size != NULL) {
        *size = (uint32_t)(boot_splash_asset_end - boot_splash_asset_data);
    }
    return boot_splash_asset_data;
}

const char *boot_splash_asset_tag(void) { return BOOT_ASSET_TAG; }

bool boot_splash_played(void) { return g_splash_played; }

/* "<mode> boot=<n> lcd=<n> paint=<n> fade=<n> ms" - the four phases the demo
 * prints, so the page shows the same numbers in one format. */
void boot_splash_last_summary(char *out, unsigned int cap)
{
    if (out == NULL || cap == 0u) return;
#ifdef BOOT_SPLASH_MODE_STATIC
    (void)snprintf(out, cap, "static boot=%u lcd=%u paint=%u fade=%u ms",
                   (unsigned int)g_splash_last.boot_ms,
                   (unsigned int)g_splash_last.lcd_ms,
                   (unsigned int)g_splash_last.paint_ms,
                   (unsigned int)g_splash_last.fade_ms);
#else
    (void)snprintf(out, cap, "gif boot=%u lcd=%u paint=%u fade=%u ms",
                   (unsigned int)g_splash_last.boot_ms,
                   (unsigned int)g_splash_last.lcd_ms,
                   (unsigned int)g_splash_last.paint_ms,
                   (unsigned int)g_splash_last.fade_ms);
#endif
}
