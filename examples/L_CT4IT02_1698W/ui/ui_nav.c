/*
 * ui_nav.c - the pure half of the page stack (see ui_nav.h for the rules).
 *
 * Nothing here includes lvgl.h, logs, or touches hardware: the whole file is
 * arithmetic on a bounded stack, which is what makes it host testable. That is
 * deliberate - "does BACK from page 3 return to page 1, and does the fifth
 * SELECT stop growing the stack" is a question a unit test should answer, not a
 * device.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_nav.h"

#include <stddef.h>
#include <stdio.h>

void ui_nav_init(ui_nav_t *nav, uint8_t count)
{
    uint8_t i;

    if (nav == NULL)
    {
        return;
    }

    nav->count = count;
    nav->depth = (count == 0u) ? 0u : 1u;
    nav->cur = 0u;
    for (i = 0u; i < (uint8_t)UI_NAV_STACK_MAX; i++)
    {
        nav->stack[i] = 0u;
    }
}

uint8_t ui_nav_index(const ui_nav_t *nav)
{
    return (nav == NULL) ? UI_PAGE_NONE : nav->cur;
}

uint8_t ui_nav_depth(const ui_nav_t *nav)
{
    return (nav == NULL) ? 0u : nav->depth;
}

uint8_t ui_nav_peek_next(const ui_nav_t *nav)
{
    if ((nav == NULL) || (nav->count == 0u))
    {
        return UI_PAGE_NONE;
    }
    return (uint8_t)((nav->cur + 1u) % nav->count);
}

ui_nav_action_t ui_nav_handle(ui_nav_t *nav, ui_event_t ev)
{
    uint8_t next;

    if ((nav == NULL) || (nav->count == 0u))
    {
        return UI_NAV_NONE;
    }

    switch (ev)
    {
        case UI_EV_SELECT:
        case UI_EV_SWIPE_LEFT:
            next = ui_nav_peek_next(nav);
            if (nav->depth < (uint8_t)UI_NAV_STACK_MAX)
            {
                nav->stack[nav->depth] = next;
                nav->depth++;
            }
            else
            {
                /* Stack is full: switch in place. Dropping the deepest entry
                 * would silently change where BACK goes; staying at the cap
                 * keeps BACK meaning "the page I came from". */
                nav->stack[nav->depth - 1u] = next;
            }
            nav->cur = next;
            return UI_NAV_SHOW;

        case UI_EV_BACK:
        case UI_EV_SWIPE_RIGHT:
            if (nav->depth <= 1u)
            {
                return UI_NAV_NONE;
            }
            nav->depth--;
            nav->cur = nav->stack[nav->depth - 1u];
            return UI_NAV_SHOW;

        case UI_EV_LONG_BACK:
            if (nav->depth <= 1u)
            {
                return UI_NAV_LEAVE;
            }
            nav->depth = 1u;
            nav->cur = nav->stack[0];
            return UI_NAV_SHOW;

        case UI_EV_TAP:
        default:
            /* A tap means whatever the page says it means. */
            return UI_NAV_NONE;
    }
}

unsigned int ui_nav_label(const ui_nav_t *nav, char *buf, unsigned int size)
{
    unsigned int on_screen;
    unsigned int written;

    if ((nav == NULL) || (buf == NULL) || (nav->count == 0u))
    {
        return 0u;
    }

    on_screen = (unsigned int)nav->cur + 1u;

    /* snprintf is used with a hard bound; the return value is the would-be
     * length, so it has to be checked against the buffer, not trusted. */
    written = (unsigned int)snprintf(buf, (size_t)size, "%u/%u", on_screen,
                                     (unsigned int)nav->count);
    if ((written == 0u) || (written >= size))
    {
        buf[0] = '\0';
        return 0u;
    }
    return written;
}

bool ui_nav_idle_due(uint32_t last_input_ms, uint32_t now_ms,
                     uint32_t timeout_ms)
{
    /* Unsigned subtraction is wrap-safe: it is correct across the tick rollover
     * as long as the timeout is shorter than half the tick range. */
    return (uint32_t)(now_ms - last_input_ms) >= timeout_ms;
}
