/*
 * demo_audio_meter_screen_core.c - the frame envelope, with no device dependency.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 2.0
 */

#include "demo_audio_meter_screen_core.h"

#include <stdio.h>

size_t demo_audio_meter_screen_announce(char *buf, size_t cap, int32_t w,
                                     int32_t h, uint32_t scale)
{
    int written;

    if ((buf == NULL) || (cap == 0u) || (w <= 0) || (h <= 0) ||
        (scale < DEMO_AUDIO_METER_SCREEN_SCALE_MIN) ||
        (scale > DEMO_AUDIO_METER_SCREEN_SCALE_MAX)) {
        return 0u;
    }

    /* %d and %u only: this platform must not depend on 64-bit format support. */
    written = snprintf(buf, cap, "%s %d %d %s %u", DEMO_AUDIO_METER_SCREEN_TAG,
                       (int)w, (int)h, DEMO_AUDIO_METER_SCREEN_FORMAT,
                       (unsigned int)scale);
    if ((written < 0) || ((size_t)written >= cap)) {
        if (cap > 0u) {
            buf[0] = '\0';
        }
        return 0u;
    }
    return (size_t)written;
}

size_t demo_audio_meter_screen_trailer(char *buf, size_t cap, uint32_t sum)
{
    int written;

    if ((buf == NULL) || (cap == 0u)) {
        return 0u;
    }

    written = snprintf(buf, cap, "%s END %u", DEMO_AUDIO_METER_SCREEN_TAG,
                       (unsigned int)sum);
    if ((written < 0) || ((size_t)written >= cap)) {
        if (cap > 0u) {
            buf[0] = '\0';
        }
        return 0u;
    }
    return (size_t)written;
}

uint32_t demo_audio_meter_screen_checksum(const char *line, uint32_t sum)
{
    const unsigned char *cursor = (const unsigned char *)line;

    if (cursor == NULL) {
        return sum;
    }
    while (*cursor != 0u) {
        sum += (uint32_t)(*cursor);
        ++cursor;
    }
    return sum;
}

uint32_t demo_audio_meter_screen_scale_or_default(int32_t value)
{
    if ((value < (int32_t)DEMO_AUDIO_METER_SCREEN_SCALE_MIN) ||
        (value > (int32_t)DEMO_AUDIO_METER_SCREEN_SCALE_MAX)) {
        return DEMO_AUDIO_METER_SCREEN_SCALE_DEFAULT;
    }
    return (uint32_t)value;
}
