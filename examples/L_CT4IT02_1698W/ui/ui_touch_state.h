/**
 * @file ui_touch_state.h
 * @brief Pure press/release state machine for the ui_touch input layer
 *
 * @details
 * The controller sends DOWN/MOVE/UP samples, but a stationary finger produces no
 * new samples. The state therefore keeps DOWN across read callbacks and only
 * starts the LVGL release hold after a real UP sample. Header-only and free of
 * LVGL, RTOS and I/O so the host can test every transition.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-21
 * @version 1.0
 */

#ifndef UI_TOUCH_STATE_H
#define UI_TOUCH_STATE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint8_t  down;          /* last sample was DOWN/MOVE */
    uint8_t  releasing;     /* real UP seen; hold PR before REL */
    uint8_t  hold_left;     /* PR ticks still owed by the release hold */
    uint32_t last_ms;       /* timestamp of the last DOWN/MOVE sample */
    int32_t  x;             /* last reported coordinate */
    int32_t  y;
    bool     stuck_fired;   /* this tick released a stuck press by timeout */
} ui_touch_state_t;

#define UI_TOUCH_STATE_INIT { 0u, 0u, 0u, 0u, 0, 0, false }

/**
 * @brief Feed one input sample (hardware queue and injection ring both use this).
 *
 * pressed=true is DOWN/MOVE, pressed=false is a real UP. A new press during the
 * release hold becomes DOWN immediately, matching the pre-fix LVGL timing (no
 * extra gap tick). An UP while IDLE or already releasing is ignored.
 */
static inline void ui_touch_state_feed(ui_touch_state_t *s, bool pressed,
                                       int32_t x, int32_t y,
                                       uint32_t now_ms, uint8_t hold)
{
    if (s == NULL) {
        return;
    }

    if (pressed) {
        s->down = 1u;
        s->releasing = 0u;
        s->hold_left = 0u;
        s->last_ms = now_ms;
        s->x = x;
        s->y = y;
        return;
    }

    /* A real UP only ends an active press. Repeated/isolated UP samples do not
     * restart the hold or manufacture a new press. */
    if (s->down != 0u) {
        s->down = 0u;
        s->releasing = 1u;
        s->hold_left = hold;
        s->x = x;
        s->y = y;
    }
}

/**
 * @brief Produce the LVGL pointer state for one read callback.
 *
 * @return true to report PR, false to report REL. The x and y outputs receive
 *         the coordinate for this tick. stuck_ms==0 disables the timeout. When the timeout
 *         fires, stuck_fired is true for this tick only and the caller should
 *         reset the swipe classifier and log once.
 */
static inline bool ui_touch_state_tick(ui_touch_state_t *s, uint32_t now_ms,
                                       uint32_t stuck_ms,
                                       int32_t *x, int32_t *y)
{
    bool pr = false;

    if (s == NULL) {
        return false;
    }

    s->stuck_fired = false;

    if (s->down != 0u) {
        if ((stuck_ms != 0u) &&
            ((uint32_t)(now_ms - s->last_ms) >= stuck_ms)) {
            s->down = 0u;
            s->releasing = 0u;
            s->hold_left = 0u;
            s->stuck_fired = true;
        } else {
            pr = true;
        }
    } else if (s->releasing != 0u) {
        if (s->hold_left > 0u) {
            s->hold_left--;
            pr = true;
        } else {
            s->releasing = 0u;
        }
    }

    if (x != NULL) {
        *x = s->x;
    }
    if (y != NULL) {
        *y = s->y;
    }
    return pr;
}

#ifdef __cplusplus
}
#endif

#endif /* UI_TOUCH_STATE_H */
