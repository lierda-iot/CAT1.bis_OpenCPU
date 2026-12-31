/*
 * demo_audio_meter_screen_core.h - the pure half of the screenshot trigger.
 *
 * The product exposes no opaque USB data channel to application code, so the
 * frame cannot travel as raw bytes. It travels as the existing RLE text block
 * instead, wrapped in two marker lines that tell the host which frame it is
 * looking at and whether all of it arrived:
 *
 *   SCRSHOT_V1 <w> <h> RLE6 <scale>      announce
 *   SHOT v1 <scale> <rows> <cols>               payload (ui_scrshot_emit)
 *   SHOT <row> <chunk> <sum4> <runs...>
 *   SHOT END <rows>
 *   SCRSHOT_V1 END <sum32>               trailer
 *
 * Nothing here touches hardware or the SDK, so every format decision is covered
 * by test_demo_audio_meter_screen_core.c on the host.
 *
 * Product source: docs/internal/reference/meter-ui-and-binary-screenshot-y2lin.md.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 2.0
 */
#ifndef DEMO_AUDIO_METER_SCREEN_CORE_H
#define DEMO_AUDIO_METER_SCREEN_CORE_H

#include <stddef.h>
#include <stdint.h>

/* The tag is the protocol name: it survives the transport change on purpose so
 * a host that speaks it keeps its bearings. */
#define DEMO_AUDIO_METER_SCREEN_TAG "SCRSHOT_V1"

/* Payload encoding, carried in the announce line. RLE6 means the ui_scrshot text
 * block: at most 80 runs per line, each run six hex digits. */
#define DEMO_AUDIO_METER_SCREEN_FORMAT "RLE6"

/* Bounded line buffers: long enough for the largest legal announce line and
 * trailer, short enough to be a stack value. */
#define DEMO_AUDIO_METER_SCREEN_ANNOUNCE_MAX (64u)
#define DEMO_AUDIO_METER_SCREEN_TRAILER_MAX  (48u)

/* ui_scrshot_emit() accepts 1..4: 1 is full resolution, 4 is a 90x90 thumbnail. */
#define DEMO_AUDIO_METER_SCREEN_SCALE_MIN     (1u)
#define DEMO_AUDIO_METER_SCREEN_SCALE_MAX     (4u)
#define DEMO_AUDIO_METER_SCREEN_SCALE_DEFAULT (2u)

/**
 * @brief Build the announce line, without a newline.
 * @param buf   destination, at least DEMO_AUDIO_METER_SCREEN_ANNOUNCE_MAX bytes
 * @param cap   capacity of buf
 * @param w     frame width in pixels
 * @param h     frame height in pixels
 * @param scale downscale factor the payload uses
 * @return characters written, or 0 when the arguments do not fit
 */
size_t demo_audio_meter_screen_announce(char *buf, size_t cap, int32_t w,
                                     int32_t h, uint32_t scale);

/**
 * @brief Build the trailer line, without a newline.
 * @return characters written, or 0 when the arguments do not fit
 */
size_t demo_audio_meter_screen_trailer(char *buf, size_t cap, uint32_t sum);

/**
 * @brief Fold one payload line into the frame checksum.
 *
 * Additive on purpose: the host repeats it in three lines of Python, and a
 * dropped or reordered line still changes the total. The caller passes the line
 * without its newline.
 *
 * @param line NUL-terminated line, may be NULL
 * @param sum  running total
 * @return the new total
 */
uint32_t demo_audio_meter_screen_checksum(const char *line, uint32_t sum);

/**
 * @brief Clamp a requested scale into the range ui_scrshot_emit() accepts.
 * @param value requested scale; 0 or anything out of range means "use default"
 * @return a usable scale
 */
uint32_t demo_audio_meter_screen_scale_or_default(int32_t value);

#endif /* DEMO_AUDIO_METER_SCREEN_CORE_H */
