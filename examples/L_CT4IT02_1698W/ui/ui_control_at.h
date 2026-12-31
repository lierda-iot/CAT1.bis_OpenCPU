/*
 * ui_control_at.h - the AT side of the bench UI loop: drive the page, take a frame.
 *
 * Two commands, one implementation, for whichever page is compiled into this
 * image:
 *
 *     AT+UI?                      what this build accepts
 *     AT+UI=down,<x>,<y>          one synthetic touch point
 *     AT+UI=move,<x>,<y>
 *     AT+UI=up,<x>,<y>
 *     AT+UI=tap,<x>,<y>           down+up at one point
 *     AT+UI=slide,<x0>,<y0>,<x1>,<y1>   down, move, up - the shape a swipe needs
 *     AT+SCRSHOT[=<1..4>]         one frame through the device's own encoder
 *
 * Threading: the handlers only queue a point or raise a flag. The points are
 * drained by ui_touch.c on the page thread, and the frame is taken by
 * ui_control_at_service() from that same thread, because LVGL is not thread
 * safe. Nothing here touches LVGL.
 *
 * Why AT+UI takes points instead of "swipe_left": the gesture rules live in
 * ui_swipe.c (40 px travel, 12 px slop, 600 ms, 400 ms). An injected point goes
 * through them exactly like a finger, so a script can also prove the negative
 * case - a 30 px drag that must NOT turn the page.
 *
 * Ownership: this file is compiled only when HWDEMO_ATCMD_UI_EN=y (project
 * Makefile), which is a bench build.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-02
 * @version 1.0
 */
#ifndef UI_CONTROL_AT_H
#define UI_CONTROL_AT_H

#include <stdbool.h>

#include "liot_at_cmd.h"

#ifdef __cplusplus
extern "C" {
#endif

/* AT+UI: synthetic touch for the demo touch path. */
liot_at_result_enum_type ui_control_at_ui(const liot_atCommand_Input *input);

/* AT+SCRSHOT: raise a frame request; the page thread serves it. */
liot_at_result_enum_type ui_control_at_scrshot(const liot_atCommand_Input *input);

/* Page thread: serve a pending frame request, if any. Call once per timer tick.
 * Does nothing when no request is pending, so the cost in the steady state is a
 * single load. */
void ui_control_at_service(void);

/* True after ui_control_at_service() armed a frame and before it is emitted.
 * Pages that call the service from their own loop (not an LVGL timer) can use
 * this to force a synchronous refresh, so the flush hook sees the pixels. */
bool ui_control_at_shot_armed(void);

#ifdef __cplusplus
}
#endif

#endif /* UI_CONTROL_AT_H */
