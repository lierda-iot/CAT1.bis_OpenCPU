/*
 * ui_scrshot.h - what the panel shows, as bytes a host can turn into a PNG.
 *
 * The point is not "screenshot" as a feature but as the feedback loop for a
 * generated page: a page can compile, link, boot and log the right numbers while
 * still looking wrong, and nothing but looking at it closes that gap.
 *
 * Shape of the thing: this module owns a frame buffer, the flush path feeds it
 * the same pixels it sends to the panel, and emit() walks it into text lines a
 * host tool decodes back into an image. No lvgl.h and no platform headers here,
 * so the encoder and its format are testable on the host - the test decodes what
 * emit() produced and compares it against the frame, byte for byte.
 *
 * Format (one line per row, hex; the log port is text so text it is):
 *
 *   SHOT v1 <scale> <rows> <cols>          header, once
 *   SHOT <y> <runs> <checksum> <hex...>    one row, runs left to right
 *   SHOT END <rows>                        trailer
 *
 * A run is six hex chars: count (2) then rgb565 (4), count capped at 255. The
 * checksum is the 16-bit sum of that row's colours, so a dropped line is caught
 * instead of silently corrupting the image.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */
#ifndef UI_SCRESHOT_H
#define UI_SCRESHOT_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Runs per emitted line. The device log path drops the tail of very long lines,
 * which shows up as a capture that decodes to a half row (measured 2026-11-25: a
 * 222-run row, about 1,360 characters, came back cut at 1,002). Lines this
 * pipeline has carried end to end are around 550 characters, so 80 runs (480
 * characters plus the header) stays under that. A row that needs more continues
 * on the next line with the same row index and a checksum for its own slice; the
 * host decoder concatenates them, so the line format is unchanged. Part of the
 * contract because the tests and the tools both need to know it. */
#define UI_SCRESHOT_RUNS_PER_LINE 80u

/* Emit goes through a sink rather than liot_trace() so the host test can collect
 * the lines. The device installs a one-line adapter over the log port. */
typedef void (*ui_scrshot_sink_t)(void *ctx, const char *line);

/* Where the lines go. Without a sink emit() produces nothing and says so. */
void ui_scrshot_attach(ui_scrshot_sink_t sink, void *ctx);

/* Allocate the frame and arm sampling for a panel of w x h pixels. The size is
 * an argument rather than a board constant so this file stays portable and the
 * host test can use a 64x40 panel. False when the size is impossible or the
 * buffers cannot be had, in which case nothing else here does anything. */
bool ui_scrshot_begin(int32_t w, int32_t h);

/* True while the flush path should hand over pixels. */
bool ui_scrshot_armed(void);

/* Copy one flushed block. Coordinates are panel pixels, pixels is the block's
 * top-left corner, stride_bytes its line stride (lvgl pads to the area width). */
void ui_scrshot_feed(int32_t x1, int32_t y1, int32_t x2, int32_t y2,
                  const void *pixels, int32_t stride_bytes);

/* Disarm and report whether the whole panel was covered. A partial cover is not
 * an image, so the caller must not emit it. */
bool ui_scrshot_finish(void);

/* Pixels collected so far, for the log line. */
uint32_t ui_scrshot_written(void);

/* Alignment watchdog: a flushed block that starts on an odd column.
 *
 * Panels driven over 4-lane QSPI are fed 32-bit words, so a block whose first
 * pixel lands on an odd column leaves the source pointer only 2-byte aligned and
 * the write shifts every pixel pair by one: the block shows swapped colours with
 * its text slid sideways, as a hard-edged vertical bar, while the rest of the
 * page stays correct. Nothing here can repair the data afterwards (the panel has
 * no read-back), so the kit makes the hazard measurable instead: every page's
 * flush reports its block, the capture line carries the count, and the host gate
 * fails a capture that still had one. Measured 2026-11-26 on a GC9B72 360x360
 * panel: two red vertical bars over the SEEN line, gone once every repaint
 * started at column 0.
 *
 * The watch is independent of sampling: call it on every flush, armed or not,
 * or the count only describes the capture frame. */
void ui_scrshot_watch_block(int32_t x1);

/* Four-condition alignment audit for one flush area: odd x1, odd width, odd y1
 * and odd height each set one bit. The panel's 4-lane QSPI path needs all four
 * even; the old watch_block() only sees x1. */
void ui_scrshot_watch_area(int32_t x1, int32_t y1, int32_t x2, int32_t y2);

/* Bitmask of the conditions seen since the last reset:
 * bit0 x1 odd, bit1 width odd, bit2 y1 odd, bit3 height odd. */
uint8_t ui_scrshot_odd_edges(void);

/* Odd blocks seen since the last reset. Reset it when a capture starts so the
 * number belongs to that frame. */
void ui_scrshot_watch_reset(void);
uint32_t ui_scrshot_odd_blocks(void);

/* Scale at which emit() samples: 1 = full panel, 2 = half. Chosen by the caller
 * because the transport, not the encoder, decides how much text is affordable. */
int ui_scrshot_emit(int scale);

/* Hand the frame buffer back and return the module to idle. emit() already does
 * this on every successful path, so the caller only needs it to recover from a
 * request it abandoned: capture() refuses anything but IDLE, and one abandoned
 * request would otherwise wedge every later one. Idempotent. */
void ui_scrshot_release_frame(void);

#ifdef __cplusplus
}
#endif

#endif /* UI_SCRESHOT_H */
