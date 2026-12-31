/**
 * @file demo_button_touchtest_core.h
 * @brief Pure geometry and probe rules for the demo_button touch test page
 *
 * @details
 * Adapted from the ui-watch touch test math reference. Kept header-only and
 * free of LVGL / platform headers so every judgement rule (geometry, target
 * positions, dot clamping, hit test, calibration grid, probe verdicts) is
 * covered by host tests instead of by looking at the panel.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-12-17
 * @version 1.0
 */

#ifndef DEMO_BUTTON_TOUCHTEST_CORE_H
#define DEMO_BUTTON_TOUCHTEST_CORE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DEMO_BUTTON_TOUCHTEST_TARGET_COUNT       (5)
#define DEMO_BUTTON_TOUCHTEST_GRID_SIDE          (5)
#define DEMO_BUTTON_TOUCHTEST_GRID_ARROW_COUNT   (2)
#define DEMO_BUTTON_TOUCHTEST_GRID_MAX_POINTS                                \
    (DEMO_BUTTON_TOUCHTEST_GRID_SIDE * DEMO_BUTTON_TOUCHTEST_GRID_SIDE +     \
     DEMO_BUTTON_TOUCHTEST_GRID_ARROW_COUNT)
#define DEMO_BUTTON_TOUCHTEST_GRID_REPEATS       (3)
#define DEMO_BUTTON_TOUCHTEST_CENTERED_TOLERANCE_PX (8)
#define DEMO_BUTTON_TOUCHTEST_FALLBACK_PANEL     (240)
#define DEMO_BUTTON_TOUCHTEST_DIAGONAL_SCALE     (707) /* 1/sqrt(2), integer */
#define DEMO_BUTTON_TOUCHTEST_AXIS_LIMIT         (32000)

typedef struct {
    int32_t x;
    int32_t y;
} demo_button_touchtest_point_t;

typedef struct {
    int32_t width;
    int32_t height;
    int32_t ring_diameter;
    int32_t dot_size;
} demo_button_touchtest_geometry_t;

typedef enum {
    DEMO_BUTTON_TOUCHTEST_VERDICT_MISS = 0,
    DEMO_BUTTON_TOUCHTEST_VERDICT_HIT,
    DEMO_BUTTON_TOUCHTEST_VERDICT_CENTERED,
} demo_button_touchtest_verdict_t;

typedef struct {
    int32_t dx;
    int32_t dy;
    int32_t error;
    demo_button_touchtest_verdict_t verdict;
} demo_button_touchtest_probe_result_t;

static inline int32_t demo_button_touchtest_clamp_int(int32_t value,
                                                       int32_t low,
                                                       int32_t high)
{
    if (value < low) {
        return low;
    }
    if (value > high) {
        return high;
    }
    return value;
}

/* Clamp a coordinate difference before squaring so a corrupted controller
 * sample cannot overflow int32: 2 * 32000^2 still fits. */
static inline int32_t demo_button_touchtest_axis_delta(int32_t a, int32_t b)
{
    int64_t delta = (int64_t)a - (int64_t)b;

    if (delta > (int64_t)DEMO_BUTTON_TOUCHTEST_AXIS_LIMIT) {
        return DEMO_BUTTON_TOUCHTEST_AXIS_LIMIT;
    }
    if (delta < -(int64_t)DEMO_BUTTON_TOUCHTEST_AXIS_LIMIT) {
        return -DEMO_BUTTON_TOUCHTEST_AXIS_LIMIT;
    }
    return (int32_t)delta;
}

/* Floor(sqrt(value)) without overflow: division keeps 46340*46340 inside int32. */
static inline int32_t demo_button_touchtest_isqrt(int32_t value)
{
    int32_t low;
    int32_t high;

    if (value <= 0) {
        return 0;
    }

    low = 0;
    high = 46340;
    while (low < high) {
        int32_t mid = low + (high - low + 1) / 2;

        if (mid <= value / mid) {
            low = mid;
        } else {
            high = mid - 1;
        }
    }
    return low;
}

/* Panel-derived sizes. Non-positive panels fall back to 240x240 so a bad
 * caller cannot produce a zero-size ring or a negative clamp window. */
static inline void demo_button_touchtest_geometry_default(
    int32_t width,
    int32_t height,
    demo_button_touchtest_geometry_t *out)
{
    int32_t short_side;

    if (out == NULL) {
        return;
    }

    if (width <= 0) {
        width = DEMO_BUTTON_TOUCHTEST_FALLBACK_PANEL;
    }
    if (height <= 0) {
        height = DEMO_BUTTON_TOUCHTEST_FALLBACK_PANEL;
    }

    short_side = width < height ? width : height;
    out->width = width;
    out->height = height;
    out->ring_diameter = demo_button_touchtest_clamp_int(short_side / 8, 28, 72);
    out->dot_size = demo_button_touchtest_clamp_int(short_side / 18, 12, 28);
}

static inline int32_t demo_button_touchtest_ring_radius(
    const demo_button_touchtest_geometry_t *geometry)
{
    int32_t radius;

    if (geometry == NULL) {
        return 0;
    }

    radius = geometry->ring_diameter / 2;
    return radius > 0 ? radius : 0;
}

static inline int32_t demo_button_touchtest_radius(
    const demo_button_touchtest_geometry_t *geometry)
{
    int32_t radius;

    if (geometry == NULL) {
        return 0;
    }

    radius = (geometry->width < geometry->height ? geometry->width : geometry->height) / 2;
    return radius > 0 ? radius : 0;
}

/* Farthest distance from the centre at which a whole target ring still fits
 * inside the inscribed circle (radius - ring_radius - inset, floored at 0). */
static inline int32_t demo_button_touchtest_inner_limit(
    const demo_button_touchtest_geometry_t *geometry)
{
    int32_t short_side;
    int32_t inset;
    int32_t limit;

    if (geometry == NULL) {
        return 0;
    }

    short_side = geometry->width < geometry->height ? geometry->width : geometry->height;
    inset = demo_button_touchtest_clamp_int(short_side / 40, 4, 10);
    limit = demo_button_touchtest_radius(geometry) -
            demo_button_touchtest_ring_radius(geometry) - inset;
    return limit > 0 ? limit : 0;
}

/* Squared distance from the centre, with each axis clamped against overflow. */
static inline int32_t demo_button_touchtest_distance_from_center(
    const demo_button_touchtest_geometry_t *geometry,
    demo_button_touchtest_point_t point)
{
    int32_t dx;
    int32_t dy;

    if (geometry == NULL) {
        return 0;
    }

    dx = demo_button_touchtest_axis_delta(point.x, geometry->width / 2);
    dy = demo_button_touchtest_axis_delta(point.y, geometry->height / 2);
    return demo_button_touchtest_isqrt(dx * dx + dy * dy);
}

/* out[0] is the panel centre, out[1..4] the four diagonal targets. Every target
 * keeps its whole ring inside the inscribed circle, so a hit never falls on a
 * cut-off bezel area. NULL input or output is a no-op. */
static inline void demo_button_touchtest_target_positions(
    const demo_button_touchtest_geometry_t *geometry,
    demo_button_touchtest_point_t out[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT])
{
    int32_t center_x;
    int32_t center_y;
    int32_t offset;

    if (geometry == NULL || out == NULL) {
        return;
    }

    center_x = geometry->width / 2;
    center_y = geometry->height / 2;

    /* Keep the whole ring inside the inscribed circle, then pull it back to the
     * diagonal so the four targets sit where a round bezel clips first. */
    offset = (int32_t)((int64_t)demo_button_touchtest_inner_limit(geometry) *
                       DEMO_BUTTON_TOUCHTEST_DIAGONAL_SCALE / 1000);

    out[0].x = center_x;
    out[0].y = center_y;
    out[1].x = center_x - offset;
    out[1].y = center_y - offset;
    out[2].x = center_x + offset;
    out[2].y = center_y - offset;
    out[3].x = center_x - offset;
    out[3].y = center_y + offset;
    out[4].x = center_x + offset;
    out[4].y = center_y + offset;
}

/* Top-left corner for the follower dot, kept inside the panel. */
static inline bool demo_button_touchtest_clamp_dot(
    const demo_button_touchtest_geometry_t *geometry,
    demo_button_touchtest_point_t press,
    demo_button_touchtest_point_t *out_top_left)
{
    int32_t dot;
    int32_t max_x;
    int32_t max_y;
    int32_t width;
    int32_t height;

    if (geometry == NULL || out_top_left == NULL) {
        return false;
    }

    dot = geometry->dot_size > 0 ? geometry->dot_size : 1;
    width = geometry->width > 0 ? geometry->width : 0;
    height = geometry->height > 0 ? geometry->height : 0;
    max_x = width - dot;
    max_y = height - dot;
    if (max_x < 0) {
        max_x = 0;
    }
    if (max_y < 0) {
        max_y = 0;
    }

    out_top_left->x = demo_button_touchtest_clamp_int(press.x - dot / 2, 0, max_x);
    out_top_left->y = demo_button_touchtest_clamp_int(press.y - dot / 2, 0, max_y);
    return true;
}

/* Index of the nearest target whose ring contains the press, or -1. */
static inline int32_t demo_button_touchtest_hit_target(
    const demo_button_touchtest_geometry_t *geometry,
    const demo_button_touchtest_point_t targets[DEMO_BUTTON_TOUCHTEST_TARGET_COUNT],
    demo_button_touchtest_point_t press)
{
    int32_t ring_radius;
    int32_t ring_squared;
    int32_t best_index;
    int32_t best_squared;
    int32_t index;

    if (geometry == NULL || targets == NULL) {
        return -1;
    }

    ring_radius = demo_button_touchtest_ring_radius(geometry);
    if (ring_radius <= 0) {
        return -1;
    }
    ring_squared = ring_radius * ring_radius;

    best_index = -1;
    best_squared = ring_squared + 1;
    for (index = 0; index < DEMO_BUTTON_TOUCHTEST_TARGET_COUNT; index++) {
        int32_t dx = demo_button_touchtest_axis_delta(press.x, targets[index].x);
        int32_t dy = demo_button_touchtest_axis_delta(press.y, targets[index].y);
        int32_t squared = dx * dx + dy * dy;

        if (squared <= ring_squared && squared < best_squared) {
            best_squared = squared;
            best_index = index;
        }
    }
    return best_index;
}

/* Calibration grid: 5x5 lattice filtered to points inside inner_limit, then the
 * two Bond send-arrow centres scaled from the 360 layout. The page shows one
 * point at a time, so neighbouring rings may overlap without ambiguity. */
static inline int32_t demo_button_touchtest_grid_positions(
    const demo_button_touchtest_geometry_t *geometry,
    demo_button_touchtest_point_t out[DEMO_BUTTON_TOUCHTEST_GRID_MAX_POINTS])
{
    const int32_t half = DEMO_BUTTON_TOUCHTEST_GRID_SIDE / 2;
    int32_t center_x;
    int32_t center_y;
    int32_t step;
    int32_t limit;
    int32_t arrow_x;
    int32_t arrow_y;
    int32_t row;
    int32_t col;
    int32_t count = 0;

    if (geometry == NULL || out == NULL) {
        return 0;
    }

    center_x = geometry->width / 2;
    center_y = geometry->height / 2;
    /* 360 panel: pitch 60, so x/y in {60,120,180,240,300}. */
    step = (geometry->width < geometry->height ? geometry->width : geometry->height) / 6;
    limit = demo_button_touchtest_inner_limit(geometry);

    for (row = -half; row <= half; row++) {
        for (col = -half; col <= half; col++) {
            demo_button_touchtest_point_t point;

            point.x = center_x + col * step;
            point.y = center_y + row * step;

            if (demo_button_touchtest_distance_from_center(geometry, point) <= limit) {
                out[count++] = point;
            }
        }
    }

    /* Bond send-arrow centres on the 360 layout, scaled for other panels so the
     * row keeps its place relative to the bezel. */
    arrow_x = (int32_t)((int64_t)geometry->width * 68 / 360);
    arrow_y = (int32_t)((int64_t)geometry->height * 217 / 360);
    out[count].x = arrow_x;
    out[count].y = arrow_y;
    count++;
    out[count].x = geometry->width - arrow_x;
    out[count].y = arrow_y;
    count++;
    return count;
}

/* Signed offset, error and verdict of one press against one target. */
static inline bool demo_button_touchtest_probe(
    const demo_button_touchtest_geometry_t *geometry,
    demo_button_touchtest_point_t target,
    demo_button_touchtest_point_t press,
    demo_button_touchtest_probe_result_t *out)
{
    int32_t error;

    if (geometry == NULL || out == NULL) {
        return false;
    }

    out->dx = demo_button_touchtest_axis_delta(press.x, target.x);
    out->dy = demo_button_touchtest_axis_delta(press.y, target.y);
    error = demo_button_touchtest_isqrt(out->dx * out->dx + out->dy * out->dy);
    out->error = error;
    if (error <= DEMO_BUTTON_TOUCHTEST_CENTERED_TOLERANCE_PX) {
        out->verdict = DEMO_BUTTON_TOUCHTEST_VERDICT_CENTERED;
    } else if (error <= demo_button_touchtest_ring_radius(geometry)) {
        out->verdict = DEMO_BUTTON_TOUCHTEST_VERDICT_HIT;
    } else {
        out->verdict = DEMO_BUTTON_TOUCHTEST_VERDICT_MISS;
    }
    return true;
}

#ifdef __cplusplus
}
#endif

#endif /* DEMO_BUTTON_TOUCHTEST_CORE_H */
