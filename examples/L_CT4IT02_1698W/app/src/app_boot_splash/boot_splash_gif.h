/**
 * @file boot_splash_gif.h
 * @brief GIF backend: VPU decoding plus per-frame panel writes; compiled only
 *        in gif mode.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#ifndef BOOT_SPLASH_GIF_H
#define BOOT_SPLASH_GIF_H

#include "boot_splash_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Play the embedded GIF, honoring NETSCAPE loop=0 as an infinite loop; return
 * on failure so the caller can fall back to idle. The panel must already be
 * open and the backlight 0; the caller fills in the boot/LCD timings.
 * start_tick is the boot-phase wall-clock origin. With another app compiled,
 * playback stops after one loop or the boot budget; a standalone splash keeps
 * looping.
 */
void splash_gif_run(splash_timing_t *tm, uint32_t start_tick);

#ifdef __cplusplus
}
#endif

#endif /* BOOT_SPLASH_GIF_H */
