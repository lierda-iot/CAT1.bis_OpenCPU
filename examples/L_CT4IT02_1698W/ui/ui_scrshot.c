/*
 * ui_scrshot.c - frame buffer, coverage bookkeeping and the text encoder.
 *
 * Deliberately dull: copy what the flush path already has, then walk the buffer
 * into hex lines. All the interesting decisions (when to capture, which scale to
 * emit) sit with the caller, which is what keeps this file testable.
 *
 * The panel size is an argument, not a constant: nothing in this file knows what
 * board it is running on, which is what lets the host test use a 64x40 panel
 * instead of a real screen.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.1
 */

#include "liot_log.h"
#include "ui_scrshot.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* One row of text: prefix, then six hex chars per run. At most one run per
 * pixel, so the worst case is six per column. Allocated with the frame, not on
 * the stack: the log task stack has no room for kilobytes. */
#define UI_SCRESHOT_PREFIX_MAX  48

/* Sanity bound on a panel side, so a wrong argument fails instead of asking for
 * a gigabyte. Nothing on this platform comes close. */
#define UI_SCRESHOT_MAX_SIDE    4096

typedef enum {
    UI_SCRESHOT_IDLE = 0,
    UI_SCRESHOT_ARMED,
    UI_SCRESHOT_READY
} ui_scrshot_state_t;

static ui_scrshot_state_t s_state = UI_SCRESHOT_IDLE;
static uint16_t *s_frame = NULL;
static char *s_line = NULL;
/* One packed (run << 16) | colour per run of the row being emitted. Allocated
 * with the frame: a row can carry one run per column. */
static uint32_t *s_runs = NULL;
static int32_t s_w = 0;
static int32_t s_h = 0;
static uint32_t s_pixels = 0u;
static uint32_t s_bytes = 0u;
static uint32_t s_line_len = 0u;
static uint32_t s_written = 0u;
static uint32_t s_odd_blocks = 0u;
static uint8_t s_odd_edges = 0u;
static ui_scrshot_sink_t s_sink = NULL;
static void *s_sink_ctx = NULL;

static const char s_hex[] = "0123456789abcdef";

static void ui_scrshot_put_hex(char *out, uint32_t value, int digits)
{
    int i;

    for (i = digits - 1; i >= 0; --i)
    {
        out[i] = s_hex[value & 0xfu];
        value >>= 4;
    }
}

static int32_t ui_scrshot_clamp(int32_t value, int32_t limit)
{
    if (value < 0)
    {
        return 0;
    }
    if (value > (limit - 1))
    {
        return limit - 1;
    }
    return value;
}

/* Give the frame and the line buffer back. A capture that never got emitted has
 * to release here, or the 253 KiB would leak one failed attempt at a time. */
static void ui_scrshot_release(void)
{
    free(s_frame);
    free(s_line);
    free(s_runs);
    s_frame = NULL;
    s_line = NULL;
    s_runs = NULL;
    s_written = 0u;
    s_state = UI_SCRESHOT_IDLE;
}

void ui_scrshot_attach(ui_scrshot_sink_t sink, void *ctx)
{
    s_sink = sink;
    s_sink_ctx = ctx;
}

bool ui_scrshot_begin(int32_t w, int32_t h)
{
    if (s_state != UI_SCRESHOT_IDLE)
    {
        liot_trace("[shot] begin refused: busy state=%d\n", (int)s_state);
        return false;
    }
    if ((w <= 0) || (h <= 0) || (w > UI_SCRESHOT_MAX_SIDE) || (h > UI_SCRESHOT_MAX_SIDE))
    {
        liot_trace("[shot] begin refused: size %d x %d (max %d)\n",
                   (int)w, (int)h, (int)UI_SCRESHOT_MAX_SIDE);
        return false;
    }

    s_pixels = (uint32_t)w * (uint32_t)h;
    s_bytes = s_pixels * 2u;
    s_line_len = (uint32_t)UI_SCRESHOT_PREFIX_MAX + (6u * (uint32_t)w) + 2u;

    s_frame = (uint16_t *)malloc(s_bytes);
    if (s_frame == NULL)
    {
        liot_trace("[shot] begin refused: no frame buffer for %u bytes\n",
                   (unsigned int)s_bytes);
        return false;
    }
    s_line = (char *)malloc(s_line_len);
    if (s_line == NULL)
    {
        liot_trace("[shot] begin refused: no line buffer for %u bytes\n",
                   (unsigned int)s_line_len);
        free(s_frame);
        s_frame = NULL;
        return false;
    }
    s_runs = (uint32_t *)malloc((size_t)w * sizeof(uint32_t));
    if (s_runs == NULL)
    {
        liot_trace("[shot] begin refused: no run table for %d entries\n", (int)w);
        free(s_frame);
        free(s_line);
        s_frame = NULL;
        s_line = NULL;
        return false;
    }

    memset(s_frame, 0, s_bytes);
    s_w = w;
    s_h = h;
    s_written = 0u;
    s_state = UI_SCRESHOT_ARMED;
    return true;
}

void ui_scrshot_release_frame(void)
{
    ui_scrshot_release();
}

bool ui_scrshot_armed(void)
{
    return s_state == UI_SCRESHOT_ARMED;
}

void ui_scrshot_feed(int32_t x1, int32_t y1, int32_t x2, int32_t y2,
                  const void *pixels, int32_t stride_bytes)
{
    int32_t left;
    int32_t right;
    int32_t top;
    int32_t bottom;
    int32_t row;

    if ((s_state != UI_SCRESHOT_ARMED) || (s_frame == NULL) || (pixels == NULL))
    {
        return;
    }

    left = ui_scrshot_clamp(x1, s_w);
    right = ui_scrshot_clamp(x2, s_w);
    top = ui_scrshot_clamp(y1, s_h);
    bottom = ui_scrshot_clamp(y2, s_h);
    if ((left > right) || (top > bottom))
    {
        return;
    }

    for (row = top; row <= bottom; ++row)
    {
        const uint8_t *src = (const uint8_t *)pixels
            + ((row - y1) * stride_bytes)
            + ((left - x1) * (int32_t)sizeof(uint16_t));

        memcpy(&s_frame[(row * s_w) + left], src,
               (size_t)(right - left + 1) * sizeof(uint16_t));
    }
    s_written += (uint32_t)((right - left + 1) * (bottom - top + 1));
}

bool ui_scrshot_finish(void)
{
    if (s_state != UI_SCRESHOT_ARMED)
    {
        return false;
    }
    if (s_written < s_pixels)
    {
        /* Half an image is worse than none: it looks like the UI is broken. */
        ui_scrshot_release();
        return false;
    }
    s_state = UI_SCRESHOT_READY;
    return true;
}

uint32_t ui_scrshot_written(void)
{
    return s_written;
}

void ui_scrshot_watch_block(int32_t x1)
{
    if ((x1 & 1) != 0)
    {
        ++s_odd_blocks;
    }
}

void ui_scrshot_watch_area(int32_t x1, int32_t y1, int32_t x2, int32_t y2)
{
    const int32_t w = x2 - x1 + 1;
    const int32_t h = y2 - y1 + 1;

    if ((x1 & 1) != 0)
    {
        s_odd_edges |= 0x01u;
    }
    if ((w & 1) != 0)
    {
        s_odd_edges |= 0x02u;
    }
    if ((y1 & 1) != 0)
    {
        s_odd_edges |= 0x04u;
    }
    if ((h & 1) != 0)
    {
        s_odd_edges |= 0x08u;
    }
}

uint8_t ui_scrshot_odd_edges(void)
{
    return s_odd_edges;
}

void ui_scrshot_watch_reset(void)
{
    s_odd_blocks = 0u;
    s_odd_edges = 0u;
}

uint32_t ui_scrshot_odd_blocks(void)
{
    return s_odd_blocks;
}

/* One row of the sampled image: runs of equal colour, left to right, packed into
 * s_runs as (run << 16) | colour. Returns the run count; the checksum is the
 * caller's business because it is taken per emitted line, not per row. */
static uint32_t ui_scrshot_row(int row, int scale)
{
    uint32_t runs = 0u;
    const int32_t cols = s_w / scale;
    int32_t col = 0;

    while (col < cols)
    {
        const uint16_t color = s_frame[((row * scale) * s_w) + (col * scale)];
        uint32_t run = 1u;

        while (((col + (int32_t)run) < cols)
               && (s_frame[((row * scale) * s_w) + ((col + (int32_t)run) * scale)]
                   == color)
               && (run < 255u))
        {
            ++run;
        }
        s_runs[runs] = (run << 16) | (uint32_t)color;
        ++runs;
        col += (int32_t)run;
    }
    return runs;
}

int ui_scrshot_emit(int scale)
{
    const int32_t cols = s_w / scale;
    const int32_t rows = s_h / scale;
    int written = 0;
    int32_t row;

    if ((s_state != UI_SCRESHOT_READY) || (s_sink == NULL) || (s_line == NULL))
    {
        /* A missing sink made a fully armed capture emit nothing at all, silently - which cost
         * a build-flash-capture cycle on the splash before the reason was visible. */
        liot_trace("[shot] emit refused: state=%d sink=%d line=%d\n", (int)s_state,
                   (s_sink == NULL) ? 0 : 1, (s_line == NULL) ? 0 : 1);
        return -1;
    }
    if ((scale < 1) || (scale > 4) || (cols <= 0) || (rows <= 0))
    {
        return -1;
    }

    written += snprintf(s_line, s_line_len, "SHOT v1 %d %d %d", scale, (int)rows,
                        (int)cols);
    s_sink(s_sink_ctx, s_line);

    for (row = 0; row < rows; ++row)
    {
        const uint32_t runs = ui_scrshot_row(row, scale);
        uint32_t offset = 0u;

        /* A long row goes out as several lines with the same row index: the log
         * path cannot carry an unbounded line, and the decoder joins them. */
        while (offset < runs)
        {
            uint32_t chunk = runs - offset;
            uint16_t sum = 0u;
            uint32_t i;
            int head;

            if (chunk > UI_SCRESHOT_RUNS_PER_LINE)
            {
                chunk = UI_SCRESHOT_RUNS_PER_LINE;
            }
            for (i = 0u; i < chunk; ++i)
            {
                sum = (uint16_t)(sum + (uint16_t)(s_runs[offset + i] & 0xFFFFu));
            }

            head = snprintf(s_line, UI_SCRESHOT_PREFIX_MAX, "SHOT %d %u %04x ", (int)row,
                            (unsigned int)chunk, (unsigned int)sum);
            if (head < 0)
            {
                return -1;
            }
            for (i = 0u; i < chunk; ++i)
            {
                char *out = &s_line[head + (i * 6u)];

                ui_scrshot_put_hex(out, (s_runs[offset + i] >> 16) & 0xFFu, 2);
                ui_scrshot_put_hex(out + 2, s_runs[offset + i] & 0xFFFFu, 4);
            }
            s_line[(int)(head + (chunk * 6u))] = '\0';
            s_sink(s_sink_ctx, s_line);
            written += head + (int)(chunk * 6u);
            offset += chunk;
        }
    }

    (void)snprintf(s_line, s_line_len, "SHOT END %d", (int)rows);
    s_sink(s_sink_ctx, s_line);
    written += (int)strlen(s_line);

    /* The frame is 253 KiB of heap: give it back rather than holding it for the
     * next capture, which may never come. */
    ui_scrshot_release();
    return written;
}
