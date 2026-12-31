/*
 * demo_audio_meter_screen.c - see demo_audio_meter_screen.h for the frame shape.
 *
 * Transport: the AT/log channel, through liot_trace(), because the opaque USB
 * data channel is not open to application code on this product. Two consequences
 * are handled here rather than hidden:
 *
 *   1. Every payload line is a separate log line, so the frame is bounded by the
 *      trailer and not by a length prefix.
 *   2. The channel is shared with AT replies and every other task's logging, so
 *      the trailer carries an additive checksum over exactly the lines this file
 *      emits. A foreign line does not break the frame, but a lost payload line
 *      does change the sum - which is the whole point.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 2.0
 */

#include "demo_audio_meter_screen.h"

#include "liot_log.h"

/* ui_widgets.h, not ui_scrshot.h: ui_scrshot_capture() is the widget-level entry point
 * (it owns the repaint), and it is declared there. */
#include "ui_widgets.h"

static volatile bool s_request;
static volatile uint32_t s_request_scale = DEMO_AUDIO_METER_SCREEN_SCALE_DEFAULT;

/* Frame checksum over the payload lines emitted by this file. Written and read on
 * the page thread only, so no lock is needed. */
static uint32_t s_frame_sum;

/* The sink ui_scrshot_emit() calls once per line: fold the line into the frame sum
 * and put it on the wire. The sum covers the line without its newline, which the
 * host reproduces with three lines of Python. */
static void screen_line_sink(void *ctx, const char *line)
{
    (void)ctx;
    if (line == NULL) {
        return;
    }
    s_frame_sum = demo_audio_meter_screen_checksum(line, s_frame_sum);
    liot_trace("%s\n", line);
}

void demo_audio_meter_screen_request(uint32_t scale)
{
    s_request_scale = demo_audio_meter_screen_scale_or_default((int32_t)scale);
    s_request = true;
}

bool demo_audio_meter_screen_take_request(uint32_t *scale)
{
    if (!s_request) {
        return false;
    }
    s_request = false;
    if (scale != NULL) {
        *scale = s_request_scale;
    }
    return true;
}

uint32_t demo_audio_meter_screen_serve(uint32_t scale)
{
    char line[DEMO_AUDIO_METER_SCREEN_ANNOUNCE_MAX];
    size_t len;
    int chars;

    scale = demo_audio_meter_screen_scale_or_default((int32_t)scale);

    /* A previous request that the host abandoned leaves the module armed, and
     * capture() refuses anything but idle. ui_scrshot_emit() releases on its own
     * path, so this only matters after a failure. */
    ui_scrshot_release_frame();

    if (!ui_scrshot_capture()) {
        liot_trace(DEMO_AUDIO_METER_SCREEN_LOG_PREFIX " screen capture failed\n");
        return 0u;
    }

    len = demo_audio_meter_screen_announce(line, sizeof(line),
                                        (int32_t)UI_SCREEN_W,
                                        (int32_t)UI_SCREEN_H, scale);
    if (len == 0u) {
        liot_trace(DEMO_AUDIO_METER_SCREEN_LOG_PREFIX " screen announce failed\n");
        ui_scrshot_release_frame();
        return 0u;
    }
    liot_trace("%s\n", line);

    s_frame_sum = 0u;
    ui_scrshot_attach(screen_line_sink, NULL);
    chars = ui_scrshot_emit((int)scale);
    if (chars < 0) {
        liot_trace(DEMO_AUDIO_METER_SCREEN_LOG_PREFIX " screen emit failed\n");
        ui_scrshot_release_frame();
        return 0u;
    }

    len = demo_audio_meter_screen_trailer(line, sizeof(line), s_frame_sum);
    if (len == 0u) {
        liot_trace(DEMO_AUDIO_METER_SCREEN_LOG_PREFIX " screen trailer failed\n");
        return 0u;
    }
    liot_trace("%s\n", line);

    liot_trace(DEMO_AUDIO_METER_SCREEN_LOG_PREFIX " screen frame chars=%d scale=%u\n",
               chars, (unsigned int)scale);
    return (uint32_t)chars;
}
