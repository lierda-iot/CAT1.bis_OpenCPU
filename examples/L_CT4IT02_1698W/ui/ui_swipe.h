/*
 * ui_swipe.h - turning a touch sample stream into TAP / SWIPE_LEFT /
 * SWIPE_RIGHT / SWIPE_DOWN.
 *
 * This is pure arithmetic on coordinates and timestamps: no lvgl.h, no driver,
 * no queue. It lives on its own because the interesting cases - a swipe that is
 * too short, too slow, mostly vertical, or that starts on the edge of a round
 * panel - are exactly the ones a person cannot reproduce on demand, and a host
 * test can.
 *
 * The rules are deliberately simple (there is no gesture library here):
 *   - a horizontal move of at least UI_SWIPE_MIN_PX, faster than
 *     UI_SWIPE_MAX_MS, and more horizontal than vertical, is a swipe, and it
 *     fires as soon as the distance is crossed (feedback must not wait for the
 *     finger to lift);
 *   - a downward move of at least UI_SWIPE_MIN_PX, faster than UI_SWIPE_MAX_MS,
 *     and more vertical than horizontal, is SWIPE_DOWN (page-level soft drop);
 *   - a press that lifts without ever crossing the slop inside UI_TAP_MAX_MS is
 *     a tap;
 *   - everything else is nothing. A slow drag is not a swipe: on a watch that is
 *     how a person scrolls, and treating it as navigation would make the page
 *     jump while the finger is still down.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_SWIPE_H
#define UI_SWIPE_H

#include <stdbool.h>
#include <stdint.h>

#include "ui_event.h"

#ifdef __cplusplus
extern "C" {
#endif

#define UI_SWIPE_MIN_PX     (40)     /* travel that counts as a swipe */
#define UI_SWIPE_SLOP_PX    (12)     /* travel still treated as a tap */
#define UI_SWIPE_MAX_MS     (600u)   /* a slower drag is a drag, not a swipe */
#define UI_TAP_MAX_MS       (400u)   /* press-and-lift that stays a tap */

typedef struct {
    bool active;        /* a press is in progress */
    bool consumed;      /* this press already produced a swipe */
    int32_t x0;
    int32_t y0;
    uint32_t t0;
} ui_swipe_t;

#define UI_SWIPE_INIT { false, false, 0, 0, 0u }

void ui_swipe_reset(ui_swipe_t *swipe);

/* Feed one sample. pressed is the driver's state for this sample; x/y are panel
 * coordinates. Returns the event this sample completed, or UI_SWIPE_NONE when
 * nothing fired yet. UI_SWIPE_NONE is a value outside the page vocabulary, so a
 * caller that checks for real events cannot accidentally post "nothing". */
#define UI_SWIPE_NONE       ((ui_event_t)0xFF)

ui_event_t ui_swipe_feed(ui_swipe_t *swipe, bool pressed, int32_t x, int32_t y,
                         uint32_t now_ms);

#ifdef __cplusplus
}
#endif

#endif /* UI_SWIPE_H */
