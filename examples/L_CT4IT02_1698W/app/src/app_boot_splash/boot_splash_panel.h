/**
 * @file boot_splash_panel.h
 * @brief The single panel layer for boot_splash: GC9B72 power-up, rectangle
 *        writes, Flash full-frame writes, white fill, backlight, refresh and
 *        error counting. All liot_lcd_* calls are confined here.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#ifndef BOOT_SPLASH_PANEL_H
#define BOOT_SPLASH_PANEL_H

#include <stdbool.h>
#include <stdint.h>

#include "boot_splash_core.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Power, register and initialize the panel; backlight is set to 0. Return false on failure. */
bool splash_panel_open(void);

/** Write one rectangle from RAM; inclusive end coordinates are derived internally. */
bool splash_panel_write(const splash_rect_t *rect, const uint8_t *data);

/**
 * Write one rectangle from Flash: copy 30 rows at a time through a 21600 B
 * static buffer, so the 259200 B frame never lands on the stack and the driver
 * does not need to read Flash directly.
 */
bool splash_panel_write_ro(const splash_rect_t *rect, const uint8_t *data);

/** Fill the whole screen white (RGB565 0xFFFF) for non-full-frame GIF clears. */
bool splash_panel_fill_white(void);

/** Set the backlight brightness directly (0-100). */
void splash_panel_brightness(uint8_t level);

/** Fade from 0 to 90 over 300 ms in 10 steps, using the core constants. */
void splash_panel_ramp(void);

/** Explicit refresh for the static path; the GIF path does not need it. */
void splash_panel_refresh(void);

/** Hand the already-driven panel handle to LVGL for the first UI frame. */
void splash_panel_handoff(void);

/** Total number of failed panel writes. */
uint32_t splash_panel_errors(void);

#ifdef __cplusplus
}
#endif

#endif /* BOOT_SPLASH_PANEL_H */
