/*
 * demo_audio_meter_screen.h - AT+SCRSHOT: one trigger, one screenshot frame.
 *
 * Product source: docs/internal/reference/meter-ui-and-binary-screenshot-y2lin.md. The
 * reference document describes a raw binary protocol carried on its own serial
 * channel. This product does not open the opaque USB data channel to application
 * code, so the frame travels on the AT/log channel instead, as the RLE text block
 * the UI kit already emits:
 *
 *     host -> AT       AT+SCRSHOT[=<scale>]
 *     AT   -> host     +SCRSHOT: 1 / OK
 *     host-visible     SCRSHOT_V1 <w> <h> RLE6 <scale>
 *                      SHOT v1 <scale> <rows> <cols>
 *                      SHOT <row> <chunk> <sum4> <runs...>
 *                      SHOT END <rows>
 *                      SCRSHOT_V1 END <sum32>
 *
 * What survives from the reference protocol is what made it worth building: one
 * trigger, a frame the host can bound without guessing, and a checksum that turns
 * a lost line into an error instead of a wrong picture. What changes is the
 * encoding (raw RGB565 -> RLE text) and the scale, because RLE over a flat UI is
 * smaller than raw pixels and the text channel cannot carry raw bytes at all.
 *
 * The page never streams from the AT handler: the handler only raises a request
 * flag, and the page's own timer serves it. LVGL is not thread-safe, and the AT
 * task's context is not documented here.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-26
 * @version 2.0
 */
#ifndef DEMO_AUDIO_METER_SCREEN_H
#define DEMO_AUDIO_METER_SCREEN_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#include "demo_audio_meter_screen_core.h"

#define DEMO_AUDIO_METER_SCREEN_LOG_PREFIX "[meter]"

/**
 * @brief Ask the page to take a screenshot. Called from the AT handler.
 * @param scale requested downscale; out-of-range values fall back to the default
 */
void demo_audio_meter_screen_request(uint32_t scale);

/**
 * @brief Consume the pending request, if any.
 * @param scale where to store the requested scale; may be NULL
 * @return true once per request; the flag clears
 */
bool demo_audio_meter_screen_take_request(uint32_t *scale);

/**
 * @brief Capture and emit one frame: announce, payload block, trailer.
 *
 * Call from the page thread only. The frame buffer is released by
 * ui_scrshot_emit(), so there is nothing to free here.
 *
 * @param scale downscale factor passed to ui_scrshot_emit()
 * @return characters of payload emitted, or 0 when nothing could be captured
 */
uint32_t demo_audio_meter_screen_serve(uint32_t scale);

#ifdef __cplusplus
}
#endif

#endif /* DEMO_AUDIO_METER_SCREEN_H */
