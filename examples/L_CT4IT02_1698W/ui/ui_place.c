/*
 * ui_place.c - the layout formula, in one place.
 *
 * Everything here is absolute panel pixels and integer maths. The visible square
 * is the inset one from ui_disc.c, so a box that fits can never be cut by the
 * bezel; whether a widget is exactly n rows down is then a number the host test
 * can check, not something to squint at on a screen.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_place.h"

static ui_box_t ui_place_none(void)
{
    ui_box_t empty = {0, 0, 0, 0};

    return empty;
}

ui_box_t ui_place_center(int32_t w, int32_t h)
{
    ui_box_t box;

    if ((w <= 0) || (h <= 0) || (w > (int32_t)UI_SCREEN_W)
        || (h > (int32_t)UI_SCREEN_H))
    {
        return ui_place_none();
    }

    box.x = ((int32_t)UI_SCREEN_W - w) / 2;
    box.y = ((int32_t)UI_SCREEN_H - h) / 2;
    box.w = w;
    box.h = h;
    return box;
}

ui_box_t ui_place_row(int32_t index, int32_t count)
{
    const int32_t row_h = (int32_t)UI_LIST_ROW_H;
    const int32_t gap = (int32_t)UI_SPACE_SM;
    int32_t stack;
    int32_t top;

    if ((count <= 0) || (count > UI_PLACE_ROW_MAX) || (index < 0)
        || (index >= count))
    {
        return ui_place_none();
    }

    stack = (count * row_h) + ((count - 1) * gap);
    if (stack > ((int32_t)UI_SAFE_DIAMETER))
    {
        /* Cannot happen while UI_PLACE_ROW_MAX is derived from the same tokens,
         * but the caller deserves an answer rather than a negative y. */
        return ui_place_none();
    }

    top = ((int32_t)UI_SCREEN_H - stack) / 2;
    {
        ui_box_t box = {ui_disc_inset(), top + (index * (row_h + gap)),
                        (int32_t)UI_SAFE_DIAMETER, row_h};

        return box;
    }
}

int32_t ui_place_pill_radius(int32_t h)
{
    return (h <= 0) ? 0 : (h / 2);
}

int32_t ui_place_ring_width(ui_box_t box, int32_t want)
{
    const int32_t shortest = (box.w < box.h) ? box.w : box.h;
    const int32_t hole = shortest / 2;

    if ((shortest <= 2) || (want <= 0))
    {
        return 0;
    }
    /* Leave at least one pixel of hole: a "ring" with no hole is a disc, and a
     * page asking for one by mistake should get the thinnest legal ring. */
    if (want >= hole)
    {
        return (hole > 1) ? (hole - 1) : 1;
    }
    return want;
}

bool ui_place_fits(ui_box_t box)
{
    if ((box.w <= 0) || (box.h <= 0))
    {
        return false;
    }
    /* The visible area is convex, so the four corners decide the whole box -
     * the same shortcut the flush path uses. */
    return ui_disc_within(box.x, box.y)
        && ui_disc_within(box.x + box.w - 1, box.y)
        && ui_disc_within(box.x, box.y + box.h - 1)
        && ui_disc_within(box.x + box.w - 1, box.y + box.h - 1);
}
