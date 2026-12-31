/*
 * ui_control_at.c - see ui_control_at.h.
 *
 * Deliberately thin: parse, queue, answer. Every decision that could be wrong
 * on a real page (the swipe thresholds, the tap window) stays in ui_swipe.c
 * where the finger already goes, so a scripted gesture proves the product code
 * instead of a parallel copy of it.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */

#include "ui_control_at.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "liot_log.h"
#include "liot_os.h"

#include "ui_scrshot.h"
#include "ui_touch.h"
#include "ui_scrshot_emit.h"
#include "ui_widgets.h"   /* ui_scrshot_capture(): used by pages that call it themselves */

#define UI_CONTROL_LOG_TAG      "[ui-at]"
#define UI_CONTROL_SCALE_MIN    (1)
#define UI_CONTROL_SCALE_MAX    (4)
#define UI_CONTROL_SCALE_DEFAULT (2)
#define UI_CONTROL_WORD_MAX     (12u)
#define UI_CONTROL_POINTS_MAX   (4u)
#define UI_CONTROL_REPLY_MAX    (96u)

/* 0 = no request pending. A frame request waits at most one timer tick before
 * the page thread picks it up, so one word is enough. */
static volatile unsigned int g_ui_scrshot_scale = 0u;

/* Touch requests are queued here and executed by the page thread - see
 * ui_control_at_service(). The AT task used to call ui_touch_inject() itself,
 * which made two tasks write state that the LVGL thread owns. Every port wedge
 * measured on 2026-12-04 followed AT+UI traffic, so the AT task now only parses
 * and enqueues: one writer (AT), one reader (page), no shared touch state. */
#define UI_CONTROL_REQ_MAX      (8u)

typedef struct {
    uint8_t kind;               /* ui_touch_inj_t */
    int32_t x;
    int32_t y;
} ui_control_req_t;

static ui_control_req_t g_ui_req[UI_CONTROL_REQ_MAX];
static volatile unsigned int g_ui_req_head = 0u;   /* AT task */
static volatile unsigned int g_ui_req_tail = 0u;   /* page thread */

static bool ui_control_push(ui_touch_inj_t kind, int x, int y)
{
    const unsigned int next = (g_ui_req_head + 1u) % UI_CONTROL_REQ_MAX;

    if (next == g_ui_req_tail) {
        return false;   /* full: report it, never overwrite a queued point */
    }
    g_ui_req[g_ui_req_head].kind = (uint8_t)kind;
    g_ui_req[g_ui_req_head].x = (int32_t)x;
    g_ui_req[g_ui_req_head].y = (int32_t)y;
    g_ui_req_head = next;
    return true;
}

static bool ui_control_pop(ui_control_req_t *out)
{
    if (g_ui_req_tail == g_ui_req_head) {
        return false;
    }
    *out = g_ui_req[g_ui_req_tail];
    g_ui_req_tail = (g_ui_req_tail + 1u) % UI_CONTROL_REQ_MAX;
    return true;
}

/* ------------------------------------------------------------------------- */
/* Parsing                                                                   */
/* ------------------------------------------------------------------------- */

/* Copy the subcommand word: everything up to the first comma. */
static void ui_control_word(const char *arg, char *out, unsigned int size)
{
    unsigned int i = 0u;

    if ((arg == NULL) || (out == NULL) || (size == 0u))
    {
        return;
    }
    while ((arg[i] != '\0') && (arg[i] != ',') && (i + 1u < size))
    {
        out[i] = arg[i];
        ++i;
    }
    out[i] = '\0';
}

/* Integers after the first comma. Returns how many were parsed, so a subcommand
 * can demand exactly the count it needs instead of silently using zeros. */
static unsigned int ui_control_numbers(const char *arg, int *out,
                                       unsigned int max)
{
    const char *cursor;
    unsigned int count = 0u;

    if ((arg == NULL) || (out == NULL) || (max == 0u))
    {
        return 0u;
    }
    cursor = strchr(arg, ',');
    if (cursor == NULL)
    {
        return 0u;
    }
    ++cursor;
    while ((count < max) && (*cursor != '\0'))
    {
        char *end = NULL;
        const long value = strtol(cursor, &end, 10);

        if (end == cursor)
        {
            break;
        }
        out[count++] = (int)value;
        cursor = end;
        if (*cursor == ',')
        {
            ++cursor;
        }
        else
        {
            break;
        }
    }
    return count;
}

/* AT+SCRSHOT=<1..4>: a bare number, or nothing for the default. Anything
 * unparsable or out of range falls back to the default: a wrong scale is a
 * cosmetic problem, a wrong reply is a bug report. */
static unsigned int ui_control_scale(const liot_atCommand_Input *input)
{
    const char *cursor = input->arg;
    char *end = NULL;
    long value;

    if (cursor == NULL)
    {
        return (unsigned int)UI_CONTROL_SCALE_DEFAULT;
    }
    if (*cursor == '\0')
    {
        return (unsigned int)UI_CONTROL_SCALE_DEFAULT;
    }
    if ((*cursor < '0') || (*cursor > '9'))
    {
        cursor = strchr(cursor, ',');
        if (cursor == NULL)
        {
            return (unsigned int)UI_CONTROL_SCALE_DEFAULT;
        }
        ++cursor;
    }

    value = strtol(cursor, &end, 10);
    if ((end == cursor) || (value < (long)UI_CONTROL_SCALE_MIN)
        || (value > (long)UI_CONTROL_SCALE_MAX))
    {
        return (unsigned int)UI_CONTROL_SCALE_DEFAULT;
    }
    return (unsigned int)value;
}

/* ------------------------------------------------------------------------- */
/* Touch injection                                                           */
/* ------------------------------------------------------------------------- */

static liot_at_result_enum_type ui_control_point(const liot_atCommand_Input *in,
                                                 ui_touch_inj_t kind,
                                                 const char *label)
{
    int values[2];
    char reply[UI_CONTROL_REPLY_MAX];

    if (ui_control_numbers(in->arg, values, 2u) != 2u)
    {
        (void)snprintf(reply, sizeof(reply), "+UI: syntax %s,<x>,<y>", label);
        return liot_atcmd_reply(in->atHandle, LIOT_AT_ERROR, reply);
    }
    if (!ui_control_push(kind, values[0], values[1]))
    {
        return liot_atcmd_reply(in->atHandle, LIOT_AT_ERROR, "+UI: busy");
    }
    (void)snprintf(reply, sizeof(reply), "+UI: %s queued", label);
    return liot_atcmd_reply(in->atHandle, LIOT_AT_OK, reply);
}

static liot_at_result_enum_type ui_control_tap(const liot_atCommand_Input *in)
{
    int values[2];

    if (ui_control_numbers(in->arg, values, 2u) != 2u)
    {
        return liot_atcmd_reply(in->atHandle, LIOT_AT_ERROR,
                                "+UI: syntax tap,<x>,<y>");
    }
    if (!ui_control_push(UI_TOUCH_INJ_DOWN, values[0], values[1])
        || !ui_control_push(UI_TOUCH_INJ_UP, values[0], values[1]))
    {
        return liot_atcmd_reply(in->atHandle, LIOT_AT_ERROR, "+UI: busy");
    }
    return liot_atcmd_reply(in->atHandle, LIOT_AT_OK, "+UI: tap queued");
}

static liot_at_result_enum_type ui_control_slide(const liot_atCommand_Input *in)
{
    int values[4];

    if (ui_control_numbers(in->arg, values, 4u) != 4u)
    {
        return liot_atcmd_reply(in->atHandle, LIOT_AT_ERROR,
                                "+UI: syntax slide,<x0>,<y0>,<x1>,<y1>");
    }

    /* DOWN, MOVE, UP: without the MOVE the release sample only decides "tap"
     * (ui_swipe.c), so a two-point slide would quietly test nothing. */
    if (!ui_control_push(UI_TOUCH_INJ_DOWN, values[0], values[1])
        || !ui_control_push(UI_TOUCH_INJ_MOVE, values[2], values[3])
        || !ui_control_push(UI_TOUCH_INJ_UP, values[2], values[3]))
    {
        return liot_atcmd_reply(in->atHandle, LIOT_AT_ERROR, "+UI: busy");
    }
    return liot_atcmd_reply(in->atHandle, LIOT_AT_OK, "+UI: slide queued");
}

liot_at_result_enum_type ui_control_at_ui(const liot_atCommand_Input *input)
{
    char what[UI_CONTROL_WORD_MAX];
    char reply[UI_CONTROL_REPLY_MAX];

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    if ((input->op == LIOT_AT_CMD_READ) || (input->arg == NULL)
        || (input->arg[0] == '\0'))
    {
        (void)snprintf(reply, sizeof(reply),
                       "+UI: inject=%d events=down,move,up,tap,slide",
                       ui_touch_inject_available() ? 1 : 0);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, reply);
    }
    if (input->op == LIOT_AT_CMD_TEST)
    {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                "+UI: (down|move|up|tap|slide)");
    }
    if (!ui_touch_inject_available())
    {
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR,
                                "+UI: injection off");
    }

    (void)ui_control_word(input->arg, what, sizeof(what));
    if (strcmp(what, "down") == 0)
    {
        return ui_control_point(input, UI_TOUCH_INJ_DOWN, "down");
    }
    if (strcmp(what, "move") == 0)
    {
        return ui_control_point(input, UI_TOUCH_INJ_MOVE, "move");
    }
    if (strcmp(what, "up") == 0)
    {
        return ui_control_point(input, UI_TOUCH_INJ_UP, "up");
    }
    if (strcmp(what, "tap") == 0)
    {
        return ui_control_tap(input);
    }
    if (strcmp(what, "slide") == 0)
    {
        return ui_control_slide(input);
    }
    (void)snprintf(reply, sizeof(reply), "+UI: unknown %s", what);
    return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, reply);
}

/* ------------------------------------------------------------------------- */
/* Screenshot                                                                */
/* ------------------------------------------------------------------------- */

liot_at_result_enum_type ui_control_at_scrshot(const liot_atCommand_Input *input)
{
    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }
    switch (input->op)
    {
    case LIOT_AT_CMD_TEST:
    case LIOT_AT_CMD_READ:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+SCRSHOT: (1-4)");
    case LIOT_AT_CMD_EXE:
    case LIOT_AT_CMD_SET:
        g_ui_scrshot_scale = ui_control_scale(input);
        return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, "+SCRSHOT: 1");
    default:
        return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

/* A capture that is armed but waiting for LVGL's own refresh.
 *
 * ui_widgets' ui_scrshot_capture() draws with lv_refr_now(), which is fine when the caller
 * owns its own stack but not when this service is called from a page's LVGL timer: the
 * refresh re-enters LVGL and the page thread never comes back (progress_bar, 2026-12-07 -
 * AT kept answering while the panel froze, and no frame or error line ever appeared).
 *
 * So the request arms the encoder and marks the screen dirty, then lets the normal
 * lv_timer_handler pass draw it. Two service ticks later the flush has fed the buffer and
 * finish() can say whether the panel was covered.
 */
static uint8_t s_shot_pending_ticks;
static int s_shot_pending_scale;

/* Envelope state for the frame currently going out. The emitter calls the sink
 * once per line; the same sink folds the checksum and closes the frame, so the
 * app and every page handler produce one wire format. */
static uint32_t s_shot_sum;
static int s_shot_w;
static int s_shot_h;
static int s_scrshot_scale;

static void ui_control_shot_sink(void *ctx, const char *line)
{
    const char *cursor = line;

    (void)ctx;
    if (line == NULL) {
        return;
    }
    liot_trace("%s\n", line);
    while (*cursor != '\0') {
        s_shot_sum += (uint32_t)(unsigned char)*cursor++;
    }
    if (strncmp(line, "SHOT END", 8u) == 0) {
        liot_trace("SCRSHOT_V1 END %u\n", (unsigned int)s_shot_sum);
    }
}


/* Finish the capture that has been waiting for LVGL's refresh, then hand the frame to the
 * emitter. One place, because both the "next tick" and the "new request arrived" paths end
 * here. */
static void ui_scrshot_finish_pending(void);

/* Runs inside lv_timer_handler, after timers - the point where LVGL is not mid-refresh.
 * The flush for the invalidated screen may already have run in this pass or be about to, so
 * completion is judged by coverage and retried for a few passes rather than assumed. */
static void ui_scrshot_finish_cb(void *arg)
{
    const uint32_t wanted = (uint32_t)UI_SCREEN_W * (uint32_t)UI_SCREEN_H;

    (void)arg;
    if ((ui_scrshot_written() < wanted) && (s_shot_pending_ticks < 4u)) {
        s_shot_pending_ticks++;
        lv_async_call(ui_scrshot_finish_cb, NULL);
        return;
    }
    ui_scrshot_finish_pending();
}

static void ui_scrshot_finish_pending(void)
{
    if (!ui_scrshot_finish())
    {
        ui_scrshot_release_frame();
        liot_trace("%s shot failed written=%u\n", UI_CONTROL_LOG_TAG,
                   (unsigned int)ui_scrshot_written());
        return;
    }
    /* Same envelope as app mode and the page-specific handlers: announce, then
     * let the sink checksum the SHOT lines and emit the trailer. */
    s_shot_sum = 0u;
    s_scrshot_scale = s_shot_pending_scale;
    s_shot_w = (int)UI_SCREEN_W;
    s_shot_h = (int)UI_SCREEN_H;
    liot_trace("SCRSHOT_V1 %d %d RLE6 %d\n", s_shot_w, s_shot_h, s_scrshot_scale);
    ui_scrshot_attach(ui_control_shot_sink, NULL);
    /* The emitter owns the release once it starts; on refusal the frame is still ours. */
    if (!ui_scrshot_emit_async(s_shot_pending_scale))
    {
        ui_scrshot_release_frame();
        liot_trace("%s shot cannot start the emitter\n", UI_CONTROL_LOG_TAG);
    }
}

bool ui_control_at_shot_armed(void)
{
    return ui_scrshot_armed();
}

void ui_control_at_service(void)
{
    ui_control_req_t req;

    /* Page thread only: the queued points become real touch samples here, so
     * the AT task never writes state the LVGL thread owns. Draining before the
     * frame keeps the order a script wrote (down, move, up, then the shot). */
    while (ui_control_pop(&req))
    {
        (void)ui_touch_inject((ui_touch_inj_t)req.kind, req.x, req.y);
    }

    if (g_ui_scrshot_scale == 0u)
    {
        return;
    }
    const unsigned int scale = g_ui_scrshot_scale;
    g_ui_scrshot_scale = 0u;

    if (ui_scrshot_emit_busy())
    {
        liot_trace("%s shot busy: the previous frame is still going out\n",
                   UI_CONTROL_LOG_TAG);
        return;
    }

    lv_obj_t *scr = lv_scr_act();

    if (scr == NULL)
    {
        liot_trace("%s shot failed: no active screen\n", UI_CONTROL_LOG_TAG);
        return;
    }
    if (!ui_scrshot_begin((int32_t)UI_SCREEN_W, (int32_t)UI_SCREEN_H))
    {
        liot_trace("%s shot failed: cannot arm the encoder\n", UI_CONTROL_LOG_TAG);
        return;
    }

    /* Mark the screen dirty and let LVGL draw it, then finish from an async hop: calling
     * lv_refr_now() here re-enters LVGL, because this service runs from a page's timer
     * callback, and waiting for the demo's next tick does not work either - progress_bar
     * only calls this service when something asks, so there is no "next tick". */
    s_shot_pending_scale = (int)scale;
    s_shot_pending_ticks = 0u;
    lv_obj_invalidate(scr);
    lv_async_call(ui_scrshot_finish_cb, NULL);
}
