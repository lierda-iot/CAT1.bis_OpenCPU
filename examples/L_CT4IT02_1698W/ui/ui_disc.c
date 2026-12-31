/*
 * ui_disc.c - round-panel geometry, in integers only.
 *
 * The circle has the same diameter as the panel is wide, which is what the
 * bezel does on this board. Everything is computed in doubled coordinates so
 * the centre of a pixel lands on an integer and the span is symmetric.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_disc.h"

#include <stddef.h>

#include "ui_tokens.h"

/* The circle is as wide as the panel: the bezel cuts the corners of the square
 * and nothing else. Kept as its own name because the arithmetic reads better
 * with D than with UI_SCREEN_W repeated. */
#define UI_DISC_D     ((int32_t)UI_SCREEN_W)
#define UI_DISC_D2    (UI_DISC_D * UI_DISC_D)

/* Doubled distance from the pixel centre to the panel centre, for one axis.
 * row 0..D-1 maps to -(D-1)..(D-1) in steps of 2. */
static int32_t ui_disc_axis(int32_t i)
{
    return (2 * i) + 1 - UI_DISC_D;
}

/* Floor square root, no libm: the flush path must not pull in a float library
 * for one number per row. 16 iterations worst case for 32-bit input. */
static uint32_t ui_disc_sqrt(uint32_t value)
{
    uint32_t root = 0u;
    uint32_t bit = 1u << 30;

    while (bit > value)
    {
        bit >>= 2;
    }
    while (bit != 0u)
    {
        if (value >= (root + bit))
        {
            value -= root + bit;
            root = (root >> 1) + bit;
        }
        else
        {
            root >>= 1;
        }
        bit >>= 2;
    }
    return root;
}

bool ui_disc_within(int32_t x, int32_t y)
{
    const int32_t dx = ui_disc_axis(x);
    const int32_t dy = ui_disc_axis(y);

    if ((x < 0) || (y < 0) || (x >= (int32_t)UI_SCREEN_W)
        || (y >= (int32_t)UI_SCREEN_H))
    {
        return false;
    }
    return ((dx * dx) + (dy * dy)) <= UI_DISC_D2;
}

bool ui_disc_span(int32_t y, int32_t *first, int32_t *last)
{
    int32_t dy;
    int32_t room;
    int32_t reach;
    int32_t lo;
    int32_t hi;

    if ((first == NULL) || (last == NULL) || (y < 0)
        || (y >= (int32_t)UI_SCREEN_H))
    {
        return false;
    }

    dy = ui_disc_axis(y);
    room = UI_DISC_D2 - (dy * dy);
    if (room < 0)
    {
        /* The row misses the circle entirely (possible on a wider panel). */
        return false;
    }

    /* |2x + 1 - D| <= reach keeps the pixel centre inside the circle. */
    reach = (int32_t)ui_disc_sqrt((uint32_t)room);
    lo = (UI_DISC_D - reach) >> 1;          /* ceil((D - 1 - reach) / 2) */
    hi = (UI_DISC_D - 1 + reach) >> 1;      /* floor((D - 1 + reach) / 2) */

    if (lo < 0)
    {
        lo = 0;
    }
    if (hi > ((int32_t)UI_SCREEN_W - 1))
    {
        hi = (int32_t)UI_SCREEN_W - 1;
    }
    if (lo > hi)
    {
        return false;
    }

    *first = lo;
    *last = hi;
    return true;
}

int32_t ui_disc_inset(void)
{
    /* The inscribed square takes the same margin on both sides. */
    return ((int32_t)UI_SCREEN_W - (int32_t)UI_SAFE_DIAMETER) / 2;
}
