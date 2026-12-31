/*
 * ui_touch.h - the touch panel as a page-level input source.
 *
 * U1/U2 shipped a page stack that could only be driven by the PWRKEY, because
 * ui_panel_begin() brings up the display and nothing else: no LVGL input device
 * was ever registered, so "swipe left/right" was dead code on hardware
 * (measured 2026-11-25: the gesture callback never fired once).
 *
 * This is the missing half. It initialises the same panel the other pages use
 * (BL6178 on I2C1, round active area) and hands the page layer one normalised
 * event stream: TAP / SWIPE_LEFT / SWIPE_RIGHT, decided by ui_swipe.h.
 *
 * Threading: the touch driver calls back on its own task with a small stack, so
 * that callback only pushes samples into a queue. The LVGL input device read_cb
 * runs on the page thread, drains the queue, feeds the swipe rule and calls the
 * page's callback there. No LVGL call happens off the page thread.
 *
 * Ownership: like ui_panel_begin(), this is per image and per page demo. It is
 * called once, after ui_panel_begin(), by the page that owns the display.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_TOUCH_H
#define UI_TOUCH_H

#include <stdbool.h>
#include <stdint.h>

#include "ui_event.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Called on the page thread (from the LVGL read_cb) with one of UI_EV_TAP,
 * UI_EV_SWIPE_LEFT, UI_EV_SWIPE_RIGHT or UI_EV_SWIPE_DOWN. Must not block: it
 * usually just posts to the page's event queue. */
typedef void (*ui_touch_cb_t)(ui_event_t ev, int32_t x, int32_t y);

/* Bring up the touch panel and register the LVGL pointer device.
 * Returns 0 on success, -1 when the panel or its queue cannot be brought up
 * (the page then runs key-only, which is what it did before this file existed).
 * log_prefix tags the failure lines. */
int ui_touch_begin(const char *log_prefix, ui_touch_cb_t cb);

/* ------------------------------------------------------------------------- */
/* Read-only BL6178 firmware/version information                            */
/* ------------------------------------------------------------------------- */

/* Copy of the controller version read after ui_touch_begin() succeeded.
 * "expected" is the firmware blob compiled into this image (bl_fw.h). */
typedef struct {
    bool valid;              /* both live register reads succeeded */
    bool builtin_valid;      /* expected version metadata is available */
    uint8_t fw_main;
    uint8_t fw_argu;
    uint8_t prj_id;
    uint8_t expected_main;
    uint8_t expected_argu;
    uint8_t expected_prj;
} ui_touch_chip_info_t;

/* Read-only query: fetches the live version from g_ui_tp and the expected
 * version from the compiled-in firmware metadata. Returns out->valid. This
 * function never writes the controller or changes touch state; call it only
 * after ui_touch_begin() succeeded. */
bool ui_touch_get_chip_info(ui_touch_chip_info_t *out);

/* ------------------------------------------------------------------------- */
/* Synthetic input (bench builds only)                                       */
/* ------------------------------------------------------------------------- */

/* A scripted point goes through the SAME queue, the same ui_swipe_feed() rule
 * and the same page callback as a finger: the 40 px / 12 px / 600 ms / 400 ms
 * thresholds are exercised, not bypassed. That is the whole point - a gesture
 * that only worked because it skipped the classifier would prove nothing.
 *
 * Sample order is the caller's job, and it matters:
 *   tap    DOWN(x,y), UP(x,y)
 *   slide  DOWN(x0,y0), MOVE(x1,y1), UP(x1,y1)
 * A slide without the MOVE is not a swipe: ui_swipe_feed() fires on a PRESSED
 * sample that crossed 40 px, while the release sample only decides "tap". */
typedef enum {
    UI_TOUCH_INJ_DOWN = 0,
    UI_TOUCH_INJ_MOVE = 1,
    UI_TOUCH_INJ_UP = 2
} ui_touch_inj_t;

/* Queue one synthetic point. Returns false when the feature is compiled out
 * (DEMO_UI_INJECT_EN = 0), before ui_touch_begin(), or when the ring is full;
 * a caller that cannot queue must not pretend it did. */
bool ui_touch_inject(ui_touch_inj_t kind, int32_t x, int32_t y);

/* True when ui_touch_inject() can do anything in this image. */
bool ui_touch_inject_available(void);

#ifdef __cplusplus
}
#endif

#endif /* UI_TOUCH_H */
