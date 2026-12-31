/*
 * @file ui_scrshot_emit.c
 * @brief The single implementation of "emit the captured frame without blocking anyone".
 *
 * Why it is a thread of its own: liot_trace() is syslogPrintf(), which waits when the log
 * ring is full, and the ring only drains while the host reads. A frame is about 105 KB of
 * lines, so whichever thread emitted it could block for ever - and everything that thread
 * owned blocked with it. That is what looked like a dead USB endpoint on 2026-12-07:
 * three replugs, because in app mode the blocked thread was the AT task and in a demo
 * build it was the thread that owns LVGL.
 *
 * With the emitter here, a wedged capture costs one stuck thread and a "+SHOT: busy" to
 * the next request. The AT port keeps answering throughout.
 *
 * Two details that are easy to get wrong, both found by running it more than once:
 *   - the emitter needs 8 KB of stack; at 4 KB the first capture worked and the board
 *     rebooted instead of emitting;
 *   - the handle must be cleared before the thread deletes itself, otherwise the next
 *     liot_rtos_task_create() fails and the second capture reports "cannot start".
 */
#include "ui_scrshot_emit.h"

#include "liot_os.h"
#include "liot_type.h"
#include "ui_scrshot.h"

/* Bigger than it looks necessary: ui_scrshot_emit() formats every line it sends. */
#define UI_SCRESHOT_EMIT_STACK (8u * 1024u)
#define UI_SCRESHOT_EMIT_PRIORITY LIOT_APP_TASK_PRIORITY

static liot_task_t s_emit_task;
static volatile uint8_t s_emit_busy;
static int s_emit_scale;

static void ui_scrshot_emit_task(void *arg)
{
    (void)arg;
    (void)ui_scrshot_emit(s_emit_scale);
    ui_scrshot_release_frame();
    s_emit_busy = 0u;
    s_emit_task = NULL;
    liot_rtos_task_delete(NULL);
}

bool ui_scrshot_emit_async(int scale)
{
    if (s_emit_busy != 0u) {
        return false;
    }
    s_emit_scale = scale;
    s_emit_busy = 1u;
    if (liot_rtos_task_create(&s_emit_task, UI_SCRESHOT_EMIT_STACK, UI_SCRESHOT_EMIT_PRIORITY,
                              "ui_scrshot_emit", ui_scrshot_emit_task, NULL) != LIOT_OSI_SUCCESS) {
        s_emit_busy = 0u;
        s_emit_task = NULL;
        return false;
    }
    return true;
}

bool ui_scrshot_emit_busy(void)
{
    return s_emit_busy != 0u;
}
