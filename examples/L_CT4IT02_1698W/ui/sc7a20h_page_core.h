#ifndef SC7A20H_PAGE_CORE_H
#define SC7A20H_PAGE_CORE_H

#include <stdint.h>

/*
 * Pure SC7A20H attitude mapping/filter logic and the geometry it draws into.
 * Header-only on purpose: the production call sites pass their filter state
 * explicitly, keeping behaviour identical without lvgl/liot dependencies.
 *
 * Two call sites share this: the product page (app/src/pages/sc7a20h) and the
 * sensor demo (demo/src/demo_sc7a20h). They used to carry their own copies of
 * these macros and of the arithmetic below, which is exactly the kind of pair
 * that drifts - one threshold changed on one side reads as "the demo and the
 * page disagree about the same sensor".
 */

/* Panel geometry. The dot travels in a circle of MOVE_RADIUS px around the
 * centre; an acceleration of MAP_RANGE_MG maps to that full radius. */
#define SC7A20H_SCREEN_W 360
#define SC7A20H_SCREEN_H 360
#define SC7A20H_CENTER_X (SC7A20H_SCREEN_W / 2)
#define SC7A20H_CENTER_Y (SC7A20H_SCREEN_H / 2)
#define SC7A20H_DOT_SIZE 18
#define SC7A20H_MOVE_RADIUS 130
#define SC7A20H_MAP_RANGE_MG 500

static inline int sc7a20h_clamp_int(int value, int min_value, int max_value)
{
    if (value < min_value) {
        return min_value;
    }
    if (value > max_value) {
        return max_value;
    }
    return value;
}

static inline int sc7a20h_map_dot_axis(int center, int16_t accel,
                                       int radius, int range,
                                       int min_pos, int max_pos)
{
    return sc7a20h_clamp_int(center + accel * radius / range, min_pos, max_pos);
}

static inline int sc7a20h_filter_axis(int prev, int target)
{
    return (prev * 3 + target) / 4;
}

#endif /* SC7A20H_PAGE_CORE_H */
