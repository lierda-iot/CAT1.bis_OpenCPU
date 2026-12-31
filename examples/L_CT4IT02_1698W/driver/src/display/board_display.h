/**
 * @file board_display.h
 * @brief Shared board display bring-up and touch mapping for L_CT4IT02_1698W.
 */
#ifndef BOARD_DISPLAY_H
#define BOARD_DISPLAY_H

#include "board_display_core.h"
#include "liot_lcd.h"
#include "liot_tp.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * Bring up the GC9B72 through the SDK and apply the configured rotation.
 *
 * Calls liot_lcd_init() and, when the compile-time rotation is 90/180/270,
 * writes the panel MADCTL value after init. Returns the LCD handle, or NULL
 * when init fails. A failed rotation write is logged and leaves the panel at
 * its native orientation instead of refusing an otherwise usable display;
 * rotation 0 keeps the legacy path.
 */
liot_lcd_handle_t board_display_lcd_init(liot_lcd_config_t *cfg, const char *log_tag);

/**
 * Same as board_display_lcd_init(), but keep the backlight dark while the
 * panel is initialized: the V02 rail stays low during reset/register init,
 * then PWM is forced to zero before the rail is raised. The boot splash uses
 * this so panel init cannot flash before the first animation frame is written.
 */
liot_lcd_handle_t board_display_lcd_init_dark(liot_lcd_config_t *cfg, const char *log_tag);

/**
 * Hand a panel opened outside LVGL (the boot splash) to the next display init.
 *
 * The boot splash has already powered, rotated and driven the panel. Re-running
 * liot_lcd_init() on the same bus can leave the physical panel on its last raw
 * frame while LVGL keeps rendering a valid but invisible framebuffer. LVGL's
 * display init takes this handle once, skips a second panel init, and continues
 * to use the working handle.
 */
void board_display_handoff_lcd(liot_lcd_handle_t lcd);
liot_lcd_handle_t board_display_take_handoff_lcd(void);

/**
 * Open the V02 backlight power gate after the first frame has been written.
 * Safe to call when no gate is pending; V01 has no gate and treats it as a
 * no-op. Callers must keep PWM at an off level while the gate is closed.
 */
bool board_display_backlight_enable(void);

/**
 * Force the LCD backlight PWM to its exact off duty.
 *
 * This panel's PWM is inverted, so duty 1000/1000 is dark. The SDK brightness
 * helper clamps 100 to 99 (duty 990), which still leaks faint light while the
 * panel contains uninitialised GRAM. Only call after liot_lcd_init() has
 * opened PWM, and before a frame is meant to be visible.
 */
bool board_display_backlight_off(void);

/**
 * Map a hardware touch sample, in place, into the UI coordinate space.
 *
 * Hardware callbacks call this before queueing. Synthetic/injected samples
 * already use UI coordinates and must not be mapped again.
 */
static inline void board_display_touch_map_sample(liot_tp_touch_data_t *sample)
{
    const uint32_t rotation = (uint32_t)LIOT_BOARD_EC718_L_CT4IT02_DISPLAY_ROTATION;
    uint32_t i;

    if ((sample == NULL) || (rotation == 0u)) {
        return;
    }
    for (i = 0u; i < (uint32_t)sample->touch_cnt && i < BOARD_DISPLAY_TOUCH_POINTS_MAX; ++i) {
        int32_t x;
        int32_t y;

        if (board_display_touch_map(rotation, BOARD_DISPLAY_PANEL_WIDTH,
                                    BOARD_DISPLAY_PANEL_HEIGHT,
                                    (int32_t)sample->point[i].x,
                                    (int32_t)sample->point[i].y, &x, &y)) {
            sample->point[i].x = (uint16_t)x;
            sample->point[i].y = (uint16_t)y;
        }
    }
}

#ifdef __cplusplus
}
#endif

#endif /* BOARD_DISPLAY_H */
