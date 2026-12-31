/*
 * ui_swipe.c - the swipe rule, in one function (see ui_swipe.h).
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_swipe.h"

#include <stddef.h>

void ui_swipe_reset(ui_swipe_t *swipe)
{
    if (swipe == NULL)
    {
        return;
    }
    swipe->active = false;
    swipe->consumed = false;
    swipe->x0 = 0;
    swipe->y0 = 0;
    swipe->t0 = 0u;
}

static int32_t ui_swipe_abs(int32_t v)
{
    return (v < 0) ? -v : v;
}

ui_event_t ui_swipe_feed(ui_swipe_t *swipe, bool pressed, int32_t x, int32_t y,
                         uint32_t now_ms)
{
    int32_t dx;
    int32_t dy;
    uint32_t elapsed;

    if (swipe == NULL)
    {
        return UI_SWIPE_NONE;
    }

    if (pressed)
    {
        if (!swipe->active)
        {
            swipe->active = true;
            swipe->consumed = false;
            swipe->x0 = x;
            swipe->y0 = y;
            swipe->t0 = now_ms;
            return UI_SWIPE_NONE;
        }

        if (swipe->consumed)
        {
            return UI_SWIPE_NONE;
        }

        dx = x - swipe->x0;
        dy = y - swipe->y0;
        elapsed = (uint32_t)(now_ms - swipe->t0);

        /* Fire at the threshold, not on release: on a round 360 px screen the
         * finger often leaves the panel edge before it lifts. */
        if ((elapsed <= UI_SWIPE_MAX_MS) &&
            (ui_swipe_abs(dx) >= UI_SWIPE_MIN_PX) &&
            (ui_swipe_abs(dx) > ui_swipe_abs(dy)))
        {
            swipe->consumed = true;
            return (dx < 0) ? UI_EV_SWIPE_LEFT : UI_EV_SWIPE_RIGHT;
        }

        /* Down is a separate event, not a negative horizontal swipe: pages use
         * it for soft drop / pull-down, while up stays unused. */
        if ((elapsed <= UI_SWIPE_MAX_MS) &&
            (dy >= UI_SWIPE_MIN_PX) &&
            (ui_swipe_abs(dy) > ui_swipe_abs(dx)))
        {
            swipe->consumed = true;
            return UI_EV_SWIPE_DOWN;
        }
        return UI_SWIPE_NONE;
    }

    /* Release: a press that never crossed the slop, quickly, is a tap. */
    if (!swipe->active)
    {
        return UI_SWIPE_NONE;
    }

    dx = x - swipe->x0;
    dy = y - swipe->y0;
    elapsed = (uint32_t)(now_ms - swipe->t0);
    swipe->active = false;

    if (swipe->consumed)
    {
        swipe->consumed = false;
        return UI_SWIPE_NONE;
    }

    if ((elapsed <= UI_TAP_MAX_MS) &&
        (ui_swipe_abs(dx) < UI_SWIPE_SLOP_PX) &&
        (ui_swipe_abs(dy) < UI_SWIPE_SLOP_PX))
    {
        return UI_EV_TAP;
    }

    return UI_SWIPE_NONE;
}
