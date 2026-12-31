/**
 * @file boot_splash_core.h
 * @brief Pure-logic core for boot_splash (no LVGL, VPU or panel driver;
 *        host-buildable): rectangles, centering, full frame, banding, GIF
 *        pacing and backlight levels.
 *
 * Design constraints
 * ------------------
 * - All arithmetic lives here; the panel, GIF and orchestration layers only
 *   move bytes and emit logs.
 * - Invalid sizes, multiplication overflow and band overruns return 0/false;
 *   callers use that to refuse a display update.
 * - The panel is a GC9B72 360x360 RGB565, little-endian; each constant appears
 *   exactly once in this file.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0 (merged from the former GIF and static-logo cores)
 */

#ifndef BOOT_SPLASH_CORE_H
#define BOOT_SPLASH_CORE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ── Domain constants ───────────────────────────────────────────────── */

/** Panel width in pixels, matching liot_gc9b72_dev.info.width */
#define BOOT_SPLASH_PANEL_WIDTH 360u
/** Panel height in pixels, matching liot_gc9b72_dev.info.height */
#define BOOT_SPLASH_PANEL_HEIGHT 360u
/** Bytes per RGB565 pixel */
#define BOOT_SPLASH_BYTES_PER_PIXEL 2u

/** Rows per liot_lcd_write call: 360 * 30 * 2 = 21600 B */
#define BOOT_SPLASH_BAND_ROWS 30u

/** Target backlight brightness (0-100), matching LVGL_PORT_BACKLIGHT_DEFAULT */
#define BOOT_SPLASH_BRIGHTNESS 80u
/** Total static backlight fade time in milliseconds */
#define BOOT_SPLASH_FADE_MS 300u
/** Number of static backlight fade steps */
#define BOOT_SPLASH_FADE_STEPS 10u

/** GIF start delay in milliseconds; keeps the old demo's 0 ms */
#define BOOT_SPLASH_GIF_BOOT_DELAY_MS 0u
/** Static start delay in milliseconds; keeps the old demo's 200 ms */
#define BOOT_SPLASH_STATIC_BOOT_DELAY_MS 200u
/** Idle sleep period in seconds that keeps the task alive */
#define BOOT_SPLASH_IDLE_SLEEP_S 10u
/** Reprint delay in milliseconds for summary/evidence lines, past USB re-enumeration */
#define BOOT_SPLASH_REPRINT_DELAY_MS 2000u

/** GIF frame-period clamp range and default, in milliseconds */
#define BOOT_SPLASH_MIN_PERIOD_MS 10u
#define BOOT_SPLASH_DEFAULT_PERIOD_MS 40u
#define BOOT_SPLASH_MAX_PERIOD_MS 5000u
/** Hard wall-clock budget for boot-phase GIF playback, in milliseconds */
#define BOOT_SPLASH_BOOT_MAX_MS 3500u

/* ── Basic types ────────────────────────────────────────────────────── */

/** Target rectangle: top-left corner plus width and height, in pixels */
typedef struct {
    uint16_t x;
    uint16_t y;
    uint16_t w;
    uint16_t h;
} splash_rect_t;

/** Per-boot timing breakdown in milliseconds; fields depend on the mode */
typedef struct {
    uint32_t boot_ms;
    uint32_t lcd_ms;
    uint32_t clear_ms;
    uint32_t decopen_ms;
    uint32_t dec1_ms;
    uint32_t write1_ms;
    uint32_t paint_ms;
    uint32_t fade_ms;
} splash_timing_t;

/* ── Rectangles and sizes ───────────────────────────────────────────── */

/** Check whether the source canvas is usable: non-zero and no larger than the panel */
static inline bool splash_source_fits(uint32_t src_w, uint32_t src_h)
{
    if ((src_w == 0u) || (src_h == 0u)) {
        return false;
    }
    return ((src_w <= BOOT_SPLASH_PANEL_WIDTH) &&
            (src_h <= BOOT_SPLASH_PANEL_HEIGHT));
}

/** Check whether the rectangle lies fully inside the panel and has non-zero w/h */
static inline bool splash_rect_fits(splash_rect_t r,
                                    uint32_t panel_w,
                                    uint32_t panel_h)
{
    if ((r.w == 0u) || (r.h == 0u)) {
        return false;
    }
    if (((uint32_t)r.x + r.w > panel_w) || ((uint32_t)r.y + r.h > panel_h)) {
        return false;
    }
    return true;
}

/** Center a source of src_w x src_h on the panel; return a zero rect if invalid */
static inline splash_rect_t splash_center_rect(uint32_t src_w,
                                               uint32_t src_h,
                                               uint32_t panel_w,
                                               uint32_t panel_h)
{
    splash_rect_t out = {0u, 0u, 0u, 0u};

    if ((src_w == 0u) || (src_h == 0u)) {
        return out;
    }
    if ((src_w > panel_w) || (src_h > panel_h)) {
        return out;
    }
    out.x = (uint16_t)((panel_w - src_w) / 2u);
    out.y = (uint16_t)((panel_h - src_h) / 2u);
    out.w = (uint16_t)src_w;
    out.h = (uint16_t)src_h;
    return out;
}

/** Full-frame rectangle: (0,0)-(360,360) */
static inline splash_rect_t splash_full_frame(void)
{
    splash_rect_t r;

    r.x = 0u;
    r.y = 0u;
    r.w = (uint16_t)BOOT_SPLASH_PANEL_WIDTH;
    r.h = (uint16_t)BOOT_SPLASH_PANEL_HEIGHT;
    return r;
}

/** Inclusive end column for liot_lcd_write */
static inline uint16_t splash_end_x(splash_rect_t r)
{
    return (uint16_t)(r.x + r.w - 1u);
}

/** Inclusive end row for liot_lcd_write */
static inline uint16_t splash_end_y(splash_rect_t r)
{
    return (uint16_t)(r.y + r.h - 1u);
}

/** RGB565 byte count for w*h pixels; return 0 if invalid or overflowing */
static inline uint32_t splash_rect_bytes(uint32_t w, uint32_t h)
{
    uint32_t pixels;

    if ((w == 0u) || (h == 0u)) {
        return 0u;
    }
    if (w > (UINT32_MAX / h)) {
        return 0u;
    }
    pixels = w * h;
    if (pixels > (UINT32_MAX / BOOT_SPLASH_BYTES_PER_PIXEL)) {
        return 0u;
    }
    return pixels * BOOT_SPLASH_BYTES_PER_PIXEL;
}

/** Full-frame byte count = 360*360*2 = 259200 */
static inline uint32_t splash_frame_bytes(void)
{
    return splash_rect_bytes(BOOT_SPLASH_PANEL_WIDTH,
                             BOOT_SPLASH_PANEL_HEIGHT);
}

/* ── Banding ────────────────────────────────────────────────────────── */

/** Number of bands needed to cover height with band_rows rows each; 0 if rows=0 */
static inline uint32_t splash_band_count(uint32_t height, uint32_t band_rows)
{
    if ((height == 0u) || (band_rows == 0u)) {
        return 0u;
    }
    return (height + band_rows - 1u) / band_rows;
}

/** Rows in band `index`; return 0 when the index is out of range */
static inline uint32_t splash_band_rows(uint32_t height,
                                        uint32_t band_rows,
                                        uint32_t index)
{
    uint32_t remaining;

    if ((height == 0u) || (band_rows == 0u) ||
        (index >= splash_band_count(height, band_rows))) {
        return 0u;
    }
    remaining = height - (index * band_rows);
    return (remaining < band_rows) ? remaining : band_rows;
}

/** First row of band `index`; the index must already be validated by splash_band_rows */
static inline uint32_t splash_band_first_row(uint32_t index, uint32_t band_rows)
{
    return index * band_rows;
}

/* ── GIF pacing ─────────────────────────────────────────────────────── */

/** GIF canvas byte count; same semantics as rect_bytes, kept separate for tests */
static inline uint32_t splash_gif_canvas_bytes(uint32_t w, uint32_t h)
{
    return splash_rect_bytes(w, h);
}

/** Clamp the GifD duration to [MIN, MAX]; use the default when duration is 0 */
static inline uint32_t splash_gif_period_ms(uint32_t duration)
{
    if (duration == 0u) {
        return BOOT_SPLASH_DEFAULT_PERIOD_MS;
    }
    if (duration < BOOT_SPLASH_MIN_PERIOD_MS) {
        return BOOT_SPLASH_MIN_PERIOD_MS;
    }
    if (duration > BOOT_SPLASH_MAX_PERIOD_MS) {
        return BOOT_SPLASH_MAX_PERIOD_MS;
    }
    return duration;
}

/** True when the boot-phase GIF must stop after its first loop or the deadline. */
static inline bool splash_boot_should_stop(uint32_t loops,
                                           uint32_t elapsed_ms)
{
    return (loops >= 1u) || (elapsed_ms >= BOOT_SPLASH_BOOT_MAX_MS);
}

/** Sleep for this frame = period - measured work of the previous frame; 0 if work >= period */
static inline uint32_t splash_gif_pacing_sleep_ms(uint32_t period_ms,
                                                  uint32_t work_ms)
{
    if (work_ms >= period_ms) {
        return 0u;
    }
    return period_ms - work_ms;
}

/** Whether a non-full-frame source needs a white full-screen clear first */
static inline bool splash_gif_needs_clear(uint32_t src_w,
                                          uint32_t src_h,
                                          uint32_t panel_w,
                                          uint32_t panel_h)
{
    if ((src_w == 0u) || (src_h == 0u)) {
        return false;
    }
    return ((src_w < panel_w) || (src_h < panel_h));
}

/* ── Static backlight ───────────────────────────────────────────────── */

/** Delay between two fade steps in milliseconds */
static inline uint32_t splash_fade_step_ms(void)
{
    if (BOOT_SPLASH_FADE_STEPS == 0u) {
        return 0u;
    }
    return BOOT_SPLASH_FADE_MS / BOOT_SPLASH_FADE_STEPS;
}

/** Brightness at fade step 1..STEPS; the last step is always BRIGHTNESS */
static inline uint8_t splash_fade_level(uint32_t step)
{
    uint32_t level = BOOT_SPLASH_BRIGHTNESS;

    if ((BOOT_SPLASH_FADE_STEPS == 0u) ||
        (step >= BOOT_SPLASH_FADE_STEPS)) {
        return (uint8_t)level;
    }
    return (uint8_t)((level * step) / BOOT_SPLASH_FADE_STEPS);
}

#ifdef __cplusplus
}
#endif

#endif /* BOOT_SPLASH_CORE_H */
