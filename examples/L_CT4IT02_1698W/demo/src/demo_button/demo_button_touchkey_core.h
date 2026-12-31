/**
 * @file demo_button_touchkey_core.h
 * @brief Text formatting for the key monitor page: pure, so the host can test it
 *
 * @details
 * The page draws four kinds of line and nothing else. Keeping the formatting
 * here (header-only, no LVGL, no platform headers) means the awkward part - a
 * millisecond counter turned into `hh:mm:ss.mmm`, a record turned into one line
 * that still fits a 360 px round panel - is covered by host tests instead of by
 * squinting at the panel after every build.
 *
 * The record type comes from `demo_button_pwrkey_core.h`, so the page reads exactly the
 * black box the AT layer reads. One definition of "what was judged", two views.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-27
 * @version 1.0
 */

#ifndef DEMO_BUTTON_TOUCHKEY_CORE_H
#define DEMO_BUTTON_TOUCHKEY_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "demo_button_pwrkey_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Longest line the page draws, including the terminator. 16 px Montserrat fits
 *  about 22 characters in 320 px of usable width; a record line is 27, so the
 *  tail lines are drawn in 14 px (about 26 characters). The buffer is sized for
 *  the wider case so a formatting change fails a test, not the panel. */
#define DEMO_BUTTON_TOUCHKEY_LINE_MAX 40u

/** Records drawn under the counters: the newest three, newest first. */
#define DEMO_BUTTON_TOUCHKEY_TAIL 3u

/** Frame tag of the screenshot envelope; the host tool bounds a capture with
 *  it and refuses a frame whose checksum does not match. Same envelope as the
 *  sound meter page, because both are read back by the same host tool. */
#define DEMO_BUTTON_TOUCHKEY_SHOT_TAG "SCRSHOT_V1"

/** Pixel format written after the dimensions in the announce line. */
#define DEMO_BUTTON_TOUCHKEY_SHOT_FORMAT "RLE6"

/**
 * @brief Format a millisecond uptime as `hh:mm:ss.mmm`.
 *
 * @param ms  Milliseconds since boot (32-bit, wraps after 49.7 days).
 * @param out Destination, at least 13 bytes for the happy path.
 * @param cap Capacity of @p out.
 *
 * @return true when the whole string fit.
 */
static inline bool demo_button_touchkey_fmt_clock(uint32_t ms, char *out, size_t cap)
{
    uint32_t hours = ms / 3600000u;
    int written;

    if ((out == NULL) || (cap == 0u))
    {
        return false;
    }
    if (hours > 99u)
    {
        hours = 99u; /* Stay two digits wide; the panel is not a timer. */
    }
    written = snprintf(out, cap, "%02u:%02u:%02u.%03u",
                       (unsigned)hours,
                       (unsigned)((ms / 60000u) % 60u),
                       (unsigned)((ms / 1000u) % 60u),
                       (unsigned)(ms % 1000u));
    return (written > 0) && ((size_t)written < cap);
}

/**
 * @brief Format one judged record as `#7 release short 00:00:04.181`.
 *
 * @param rec Record to print; must not be NULL.
 * @param out Destination, at least 27 bytes for the happy path.
 * @param cap Capacity of @p out.
 *
 * @return true when the whole string fit.
 */
static inline bool demo_button_touchkey_fmt_record(const demo_button_pwrkey_rec_t *rec,
                                          char *out,
                                          size_t cap)
{
    char clock[16];
    int written;

    if ((rec == NULL) || (out == NULL) || (cap == 0u))
    {
        return false;
    }
    if (!demo_button_touchkey_fmt_clock(rec->uptime_ms, clock, sizeof(clock)))
    {
        return false;
    }
    written = snprintf(out, cap, "#%u %s %s %s",
                       (unsigned)rec->seq,
                       demo_button_pwrkey_ev_name(rec->ev),
                       demo_button_pwrkey_act_name(rec->act),
                       clock);
    return (written > 0) && ((size_t)written < cap);
}

/**
 * @brief Format the counter line: `ring 8/32  total 8`.
 *
 * @param count    Entries currently readable.
 * @param capacity Ring capacity (DEMO_BUTTON_PWRKEY_RING_CAP).
 * @param total    Lifetime counter.
 * @param out      Destination, at least 24 bytes for the happy path.
 * @param cap      Capacity of @p out.
 *
 * @return true when the whole string fit.
 */
static inline bool demo_button_touchkey_fmt_ring(uint32_t count,
                                        uint32_t capacity,
                                        uint32_t total,
                                        char *out,
                                        size_t cap)
{
    int written;

    if ((out == NULL) || (cap == 0u))
    {
        return false;
    }
    written = snprintf(out, cap, "ring %u/%u  total %u",
                       (unsigned)count, (unsigned)capacity, (unsigned)total);
    return (written > 0) && ((size_t)written < cap);
}

/**
 * @brief Format the threshold line: `long >= 2000 ms`.
 *
 * @param ms  Long-press threshold.
 * @param out Destination, at least 20 bytes for the happy path.
 * @param cap Capacity of @p out.
 *
 * @return true when the whole string fit.
 */
static inline bool demo_button_touchkey_fmt_threshold(uint32_t ms, char *out, size_t cap)
{
    int written;

    if ((out == NULL) || (cap == 0u))
    {
        return false;
    }
    written = snprintf(out, cap, "long >= %u ms", (unsigned)ms);
    return (written > 0) && ((size_t)written < cap);
}

/**
 * @brief Format the screenshot announce line: `SCRSHOT_V1 360 360 RLE6 2`.
 *
 * @param width  Panel width in pixels.
 * @param height Panel height in pixels.
 * @param scale  1 = full panel, 2 = half.
 * @param out    Destination, at least 28 bytes for the happy path.
 * @param cap    Capacity of @p out.
 *
 * @return true when the whole string fit.
 */
static inline bool demo_button_touchkey_fmt_shot_announce(int32_t width,
                                                 int32_t height,
                                                 uint32_t scale,
                                                 char *out,
                                                 size_t cap)
{
    int written;

    if ((out == NULL) || (cap == 0u) || (width <= 0) || (height <= 0) ||
        (scale == 0u) || (scale > 4u))
    {
        return false;
    }
    written = snprintf(out, cap, "%s %d %d %s %u", DEMO_BUTTON_TOUCHKEY_SHOT_TAG,
                       (int)width, (int)height, DEMO_BUTTON_TOUCHKEY_SHOT_FORMAT,
                       (unsigned)scale);
    return (written > 0) && ((size_t)written < cap);
}

/**
 * @brief Format the screenshot trailer: `SCRSHOT_V1 END <sum32>`.
 *
 * @param sum Additive sum over every payload line of the frame.
 * @param out Destination, at least 24 bytes for the happy path.
 * @param cap Capacity of @p out.
 *
 * @return true when the whole string fit.
 */
static inline bool demo_button_touchkey_fmt_shot_trailer(uint32_t sum,
                                                char *out,
                                                size_t cap)
{
    int written;

    if ((out == NULL) || (cap == 0u))
    {
        return false;
    }
    written = snprintf(out, cap, "%s END %u", DEMO_BUTTON_TOUCHKEY_SHOT_TAG,
                       (unsigned)sum);
    return (written > 0) && ((size_t)written < cap);
}

/**
 * @brief Fold one payload line into the frame checksum.
 *
 * @details Additive over the characters without their newline, which is what
 * the host tool reproduces. A lost line changes the sum; a foreign line
 * interleaved into the log does not, because only lines this page emitted pass
 * through here.
 *
 * @param line Line just emitted; may be NULL.
 * @param sum  Running sum.
 *
 * @return The updated sum.
 */
static inline uint32_t demo_button_touchkey_sum_line(const char *line, uint32_t sum)
{
    const unsigned char *cursor = (const unsigned char *)line;

    if (cursor == NULL)
    {
        return sum;
    }
    while (*cursor != 0u)
    {
        sum += (uint32_t)(*cursor);
        ++cursor;
    }
    return sum;
}

#ifdef __cplusplus
}
#endif

#endif /* DEMO_BUTTON_TOUCHKEY_CORE_H */
