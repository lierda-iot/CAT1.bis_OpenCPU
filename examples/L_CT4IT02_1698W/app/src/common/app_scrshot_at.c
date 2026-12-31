/**
 * @file app_scrshot_at.c
 * @brief AT+SCRSHOT - hand the panel to the host as SHOT log lines.
 *
 * @details
 * The PC simulator answers "what does this page look like" in seconds; the device
 * is the reference that says whether the answer was right. Getting a device frame
 * used to be the missing half of that comparison (sim/README.md, P3), because the
 * encoder (ui_scrshot.c) only had demo pages feeding it.
 *
 * This file is the app-mode trigger. The sampling itself is in lvgl.c's flush, so
 * what leaves the device is what the panel was told - not a second render that
 * might differ. Build with LVGL_SCRSHOT_EN=y to mount it; the switch is off by
 * default and the default build has no AT command and no sampling.
 *
 * AT+SCRSHOT        capture at half resolution (scale 2, about 105 KB of log)
 * AT+SCRSHOT=1      capture at full resolution (about 420 KB - slow over 115200)
 *
 * Regression is registered through the customer AT table, the same mechanism the
 * SDK's own app example uses (examples/CT4IT00YP00W_03/src/app_atcmd.c), so it
 * adds a command without taking the built-in ones away.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-28
 * @version 1.0
 */
#include <stdio.h>
#include <string.h>

/* The project Makefile compiles every .c in app/src, so this file must be empty
 * when the switch is off - including its includes, because ui_scrshot.h's directory
 * is only on the include path for LVGL_SCRSHOT_EN=y builds. */
#ifndef LVGL_SCRSHOT_EN
#define LVGL_SCRSHOT_EN 0
#endif

#if LVGL_SCRSHOT_EN

#include "lierda_app_main.h"
#include "liot_at_cmd.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_type.h"
#include "lvgl.h"
#include "ui_scrshot.h"
#include "ui_scrshot_emit.h"
#include "lvgl_port.h"
#include "app_scrshot_at.h"

/* Half resolution by default: the text goes out at 115200 baud, and a full frame
 * costs about 420 KB, which is over half a minute of log for one picture. */
#define APP_SCRSHOT_DEFAULT_SCALE 2

/* Emission pacing. Without it the log path's ring fills after roughly 9 KB -
 * about 64 of the 180 half-resolution rows - and the rest of the frame is
 * dropped on the floor. Measured 2026-12-05 on the mp3 page, which keeps logging
 * while it plays: 64 rows arrived, then nothing, even with the port otherwise
 * idle. Pausing every few rows lets the UART drain, so the cost is a longer
 * capture rather than a truncated one. */
#define APP_SCRSHOT_PACE_LINES 8u
#define APP_SCRSHOT_PACE_MS    40u

static uint32_t s_frame_sum;

static void app_scrshot_sink(void *ctx, const char *line)
{
    static uint32_t lines;
    const char *cursor = line;

    (void)ctx;
    /* One line per call; ui_scrshot.c already keeps them under the log path's line
     * budget (UI_SCRESHOT_RUNS_PER_LINE). */
    liot_trace("%s\n", line);
    while (*cursor != '\0') {
        s_frame_sum += (uint32_t)(unsigned char)*cursor++;
    }
    /* Same envelope as the demo page handlers: the host can stop on one trailer
     * regardless of which build produced the frame. */
    if (strncmp(line, "SHOT END", 8u) == 0) {
        liot_trace("SCRSHOT_V1 END %u\n", (unsigned int)s_frame_sum);
    }
    if ((++lines % APP_SCRSHOT_PACE_LINES) == 0u) {
        liot_rtos_task_sleep_ms(APP_SCRSHOT_PACE_MS);
    }
}

/* Capture only: emission is ui_scrshot_emit.c's job (one implementation, one
 * pacer). Returning a positive char count here would mean this file had emitted
 * the frame synchronously and the async emitter would send a second copy. */
static int app_scrshot_capture(int scale)
{
    lv_obj_t *scr = lv_scr_act();

    (void)scale;   /* the async emitter owns the scale */

    if (scr == NULL) {
        return -1;
    }
    ui_scrshot_attach(app_scrshot_sink, NULL);
    ui_scrshot_watch_reset();
    if (!ui_scrshot_begin((int32_t)lv_disp_get_hor_res(NULL),
                       (int32_t)lv_disp_get_ver_res(NULL))) {
        return -2;
    }
    /* A partial refresh would leave the previous page's pixels in the buffer, so
     * the whole screen is invalidated and drawn now, in this task. */
    lv_obj_invalidate(scr);
    lv_refr_now(NULL);
    if (!ui_scrshot_finish()) {
        ui_scrshot_release_frame();
        return -3;
    }
    return 0;
}

/* One capture at a time. A frame is ~105 KB of log lines; a second request while
 * the first is still streaming would interleave two frames into one capture. */
static volatile uint8_t s_scrshot_busy;
static int s_scrshot_scale;
/* Runs on the LVGL task, not the AT task. Both halves of the old behaviour were
 * hazards there (2026-12-07, twice on the baji page, each needing a replug):
 *
 *   * the whole frame was emitted from the AT task, so when the host stopped
 *     reading the log ring filled and liot_trace() blocked - the AT task never
 *     returned and the port answered nothing again, which looks exactly like a
 *     dead USB endpoint;
 *   * lv_refr_now() was called from the AT task while the page's own task was
 *     drawing, which is not what LVGL's single-owner rule allows.
 *
 * Drawing happens here because LVGL belongs to this task; the emission is handed to
 * ui_scrshot_emit.c, which owns a throwaway thread for it. */
static void app_scrshot_run_cb(void *arg)
{
    const int scale = (int)(intptr_t)arg;
    int ret;

    ret = app_scrshot_capture(scale);

    if (ret < 0) {
        /* Distinct codes: -1 no screen, -2 no frame buffer, -3 the flushes did not
         * cover the panel. */
        ui_scrshot_release_frame();
        s_scrshot_busy = 0;
        liot_trace("+SCRSHOT: failed %d\n", ret);
        return;
    }
    /* The demo handlers announce the envelope before the payload; app mode now
     * does the same, so one host parser and one trailer work for both. */
    s_frame_sum = 0u;
    liot_trace("SCRSHOT_V1 %d %d RLE6 %d\n",
               (int)lv_disp_get_hor_res(NULL), (int)lv_disp_get_ver_res(NULL),
               scale);
    /* The emitter owns the release once it starts; on refusal the frame is still ours. */
    if (!ui_scrshot_emit_async(scale)) {
        ui_scrshot_release_frame();
        s_scrshot_busy = 0;
        liot_trace("+SCRSHOT: cannot start the emitter\n");
        return;
    }
    /* Hand the busy flag to the emitter: it is the one that knows when the last
     * line left. Keeping our own flag set would make the command answer "busy"
     * for the rest of the boot after one successful capture. */
    s_scrshot_busy = 0;
    liot_trace("+SCRSHOT: started scale %d odd %u\n", scale,
               (unsigned int)ui_scrshot_odd_blocks());
}

liot_at_result_enum_type liot_app_atcmd_SCRSHOT(const liot_atCommand_Input *pAtInputCtx)
{
    CHAR resp_buf[64] = {0};
    int scale = APP_SCRSHOT_DEFAULT_SCALE;

    /* Same range and reply as the demo page handlers (ui_control_at_scrshot,
     * keymon, sound meter): one command, one set of accepted values. */
    if (pAtInputCtx->op == LIOT_AT_CMD_TEST || pAtInputCtx->op == LIOT_AT_CMD_READ) {
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_OK, "+SCRSHOT: (1-4)");
    }

    if (pAtInputCtx->op == LIOT_AT_CMD_SET && pAtInputCtx->arg[0] != '\0') {
        int requested = 0;

        if (sscanf(pAtInputCtx->arg, "%d", &requested) == 1) {
            if (requested < 1 || requested > 4) {
                snprintf((char *)resp_buf, sizeof(resp_buf), "+SCRSHOT: (1-4)");
                return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR, resp_buf);
            }
            scale = requested;
        }
    }

    if (s_scrshot_busy != 0u || ui_scrshot_emit_busy()) {
        snprintf((char *)resp_buf, sizeof(resp_buf), "+SCRSHOT: busy");
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR, resp_buf);
    }

    s_scrshot_busy = 1u;
    s_scrshot_scale = scale;
    /* lv_async_call() allocates from LVGL's heap and appends to its timer list from
     * this task, which is not the LVGL task (see lvgl_port_defer). The slot is the
     * allocation-free hand-over, so a page whose own threads keep LVGL busy cannot
     * turn the request into a "capturing" that never completes. */
    if (!lvgl_port_defer(app_scrshot_run_cb, (void *)(intptr_t)s_scrshot_scale)) {
        s_scrshot_busy = 0u;
        snprintf((char *)resp_buf, sizeof(resp_buf), "+SCRSHOT: no slot");
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR, resp_buf);
    }
    snprintf((char *)resp_buf, sizeof(resp_buf), "+SCRSHOT: capturing");
    return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_OK, resp_buf);
}

/* The handlers only. The customer AT table that registers them lives in
 * app/src/app_atcmd.c, the app mode's single registration point.
 *
 * AT+TOUCH=<x>,<y>[,<hold_ms>] - tap the panel by hand, from the host.
 *
 * The bench needs this to drive a product page without a finger: AT+UI feeds
 * ui/ui_touch.c's ring, which only the ui_core page stack reads, while a
 * product page's buttons are LVGL objects fed by the indev queue. The injector
 * lives in lvgl.c (lvgl_port_inject_touch), so what the page sees is exactly what
 * the touch ISR would have produced.
 *
 * Default hold is one short press; raise it to test a long-press path.
 */
#define APP_TOUCH_DEFAULT_HOLD_MS 80

liot_at_result_enum_type liot_app_atcmd_TOUCH(const liot_atCommand_Input *pAtInputCtx)
{
    CHAR resp_buf[64] = {0};
    int x = 0;
    int y = 0;
    int hold_ms = APP_TOUCH_DEFAULT_HOLD_MS;
    int fields;

    if (pAtInputCtx->op != LIOT_AT_CMD_SET || pAtInputCtx->arg[0] == '\0') {
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR, "+TOUCH: x,y[,hold_ms]");
    }
    fields = sscanf(pAtInputCtx->arg, "%d,%d,%d", &x, &y, &hold_ms);
    if (fields < 2 || x < 0 || y < 0 || x > 400 || y > 400 ||
        hold_ms < 1 || hold_ms > 5000) {
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR, "+TOUCH: x,y[,hold_ms]");
    }
    if (!lvgl_port_inject_touch(x, y, true)) {
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR, "+TOUCH: no indev");
    }
    liot_rtos_task_sleep_ms((uint32_t)hold_ms);
    (void)lvgl_port_inject_touch(x, y, false);
    snprintf((char *)resp_buf, sizeof(resp_buf), "+TOUCH: %d,%d hold %d ms", x, y, hold_ms);
    return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_OK, resp_buf);
}


/*
 * AT+SWIPE=x1,y1,x2,y2[,ms] - drag from one point to another.
 *
 * The board map's only exit is an up swipe, and AT+TOUCH can only tap: without
 * a move event the bench cannot leave an app page at all. The injector's move
 * sample is the one the touch ISR produces between DOWN and UP, so what the page
 * sees is a real drag, not a burst of taps.
 */
#define APP_SWIPE_STEPS 8

liot_at_result_enum_type liot_app_atcmd_SWIPE(const liot_atCommand_Input *pAtInputCtx)
{
    CHAR resp_buf[80] = {0};
    int x1 = 0;
    int y1 = 0;
    int x2 = 0;
    int y2 = 0;
    int duration_ms = 120;
    int fields;
    int step;

    if (pAtInputCtx->op != LIOT_AT_CMD_SET || pAtInputCtx->arg[0] == '\0') {
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR,
                                "+SWIPE: x1,y1,x2,y2[,ms]");
    }
    fields = sscanf(pAtInputCtx->arg, "%d,%d,%d,%d,%d",
                    &x1, &y1, &x2, &y2, &duration_ms);
    if (fields < 4 || x1 < 0 || y1 < 0 || x2 < 0 || y2 < 0 ||
        x1 > 400 || y1 > 400 || x2 > 400 || y2 > 400 ||
        duration_ms < 40 || duration_ms > 2000) {
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR,
                                "+SWIPE: x1,y1,x2,y2[,ms]");
    }
    if (!lvgl_port_inject_touch(x1, y1, true)) {
        return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_ERROR, "+SWIPE: no indev");
    }
    for (step = 1; step <= APP_SWIPE_STEPS; ++step) {
        int x = x1 + (x2 - x1) * step / APP_SWIPE_STEPS;
        int y = y1 + (y2 - y1) * step / APP_SWIPE_STEPS;

        if (step < APP_SWIPE_STEPS) {
            liot_rtos_task_sleep_ms((uint32_t)(duration_ms / APP_SWIPE_STEPS));
        }
        (void)lvgl_port_inject_touch_move(x, y);
    }
    (void)lvgl_port_inject_touch(x2, y2, false);
    snprintf((char *)resp_buf, sizeof(resp_buf), "+SWIPE: %d,%d -> %d,%d %d ms",
             x1, y1, x2, y2, duration_ms);
    return liot_atcmd_reply(pAtInputCtx->atHandle, LIOT_AT_OK, resp_buf);
}

#endif /* LVGL_SCRSHOT_EN */
