/**
 * @file board_display_core.h
 * @brief Pure board-display contract for L_CT4IT02_1698W (no SDK headers).
 *
 * Rotation has one compile-time source of truth, injected by the project
 * config/Makefile as -D. Builds that do not define it (host tests, the PC
 * simulator) fall back to 0 so their logical coordinates stay unchanged.
 *
 * The MADCTL values are measured on this board's GC9B72:
 * 90 -> 0x68, 180 -> 0xC8, 270 -> 0xA8. Rotation 0 never writes MADCTL and
 * leaves the driver's native init in place. The GC9A01 table swaps 180/270
 * for this panel, so do not copy it here.
 */
#ifndef BOARD_DISPLAY_CORE_H
#define BOARD_DISPLAY_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifndef LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION
#define LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION 0
#endif

#if (LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION != 0) && \
    (LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION != 90) && \
    (LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION != 180) && \
    (LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION != 270)
#error "LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION must be 0/90/180/270"
#endif

/*
 * Hardware version: 0 = V01 (no backlight enable), 1 = V02.
 * V02 adds module pin 101 (pad 49 = L_GPIO_24 / AGPIO4) as an active-high
 * backlight enable; pin 100 remains the inverted PWM dimmer on both boards.
 */
#ifndef LIOT_BOARD_EC718_L_CT4IT02_HW_V02
#define LIOT_BOARD_EC718_L_CT4IT02_HW_V02 0
#endif

#if (LIOT_BOARD_EC718_L_CT4IT02_HW_V02 != 0) && \
    (LIOT_BOARD_EC718_L_CT4IT02_HW_V02 != 1)
#error "LIOT_BOARD_EC718_L_CT4IT02_HW_V02 must be 0 or 1"
#endif

#define BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN 101
#define BOARD_DISPLAY_V02_BACKLIGHT_EN_DELAY_MS 10u

#define BOARD_DISPLAY_PANEL_WIDTH 360
#define BOARD_DISPLAY_PANEL_HEIGHT 360
#define BOARD_DISPLAY_TOUCH_POINTS_MAX 5u

/** Backlight enable pin for this build, or -1 when the board has none (V01). */
static inline int board_display_backlight_enable_pin(void)
{
#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    return BOARD_DISPLAY_V02_BACKLIGHT_EN_PIN;
#else
    return -1;
#endif
}

/** Delay after enabling the V02 backlight rail, before panel init. */
static inline uint32_t board_display_backlight_enable_delay_ms(void)
{
#if LIOT_BOARD_EC718_L_CT4IT02_HW_V02
    return BOARD_DISPLAY_V02_BACKLIGHT_EN_DELAY_MS;
#else
    return 0u;
#endif
}

/**
 * Convert a visible brightness request into the SDK level for this board's
 * inverted PWM backlight. Larger SDK levels are darker on this panel, so the
 * visible request is complemented and clamped to the brightest safe level
 * (SDK level 10). A visible value of 0 must use the exact-off PWM path instead
 * of calling liot_lcd_set_brightness() with the result of this helper.
 */
static inline uint8_t board_display_backlight_hw_level(uint8_t visible_percent)
{
    uint8_t hw_level;

    if (visible_percent > 100u) {
        visible_percent = 100u;
    }
    hw_level = (uint8_t)(100u - visible_percent);
    if (hw_level < 10u) {
        hw_level = 10u;
    }
    return hw_level;
}

static inline bool board_display_rotation_valid(uint32_t rotation)
{
    return (rotation == 0u) || (rotation == 90u) ||
           (rotation == 180u) || (rotation == 270u);
}

/** Map a rotation to the GC9B72 MADCTL value. Return false for 0/unsupported. */
static inline bool board_display_gc9b72_madctl(uint32_t rotation, uint8_t *madctl)
{
    if (madctl == NULL) {
        return false;
    }
    switch (rotation) {
    case 90u:
        *madctl = 0x68u;
        return true;
    case 180u:
        *madctl = 0xC8u;
        return true;
    case 270u:
        *madctl = 0xA8u;
        return true;
    default:
        return false;
    }
}

/**
 * Map a controller point into the UI coordinate space.
 *
 * Mirror first in the native axes, then swap, matching the board config
 * derivation: 90 swaps and mirrors x, 180 mirrors both, 270 swaps and mirrors
 * y. Rotation 0 leaves the point untouched. width/height are the panel size.
 */
static inline bool board_display_touch_map(uint32_t rotation, int32_t width, int32_t height,
                                           int32_t raw_x, int32_t raw_y,
                                           int32_t *x, int32_t *y)
{
    int32_t px = raw_x;
    int32_t py = raw_y;

    if ((x == NULL) || (y == NULL) || (width <= 0) || (height <= 0) ||
        !board_display_rotation_valid(rotation)) {
        return false;
    }
    if ((rotation == 90u) || (rotation == 180u)) {
        px = width - 1 - px;
    }
    if ((rotation == 180u) || (rotation == 270u)) {
        py = height - 1 - py;
    }
    if ((rotation == 90u) || (rotation == 270u)) {
        int32_t tmp = px;

        px = py;
        py = tmp;
    }
    *x = px;
    *y = py;
    return true;
}

#endif /* BOARD_DISPLAY_CORE_H */
