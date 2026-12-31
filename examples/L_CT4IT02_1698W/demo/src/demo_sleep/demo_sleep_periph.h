/**
 * @file demo_sleep_periph.h
 * @brief Peripheral quiesce: switch the board peripherals off before sleeping.
 *
 * Why this exists
 * ---------------
 * The module can reach a few microamps on its own, but the board around it
 * cannot: the audio codec keeps its I2S clocks running, the accelerometer keeps
 * sampling, the external flash stays in standby, the LCD panel and its backlight
 * burn milliamps and the battery divider keeps a 94 kOhm branch closed. Those
 * parts are fed from rails that a normal (non-deep) sleep does not touch, so the
 * only way to a low whole-board current is to switch them off explicitly, right
 * before the module goes down.
 *
 * Restore boundary
 * ----------------
 * The rail restore helper only raises an enable this module lowered: the AON rail
 * (L_GPIO_25) always, the main 3V3 rail (L_GPIO_27) only when the AT+SLPAON lever
 * asked for its cut. It does not reinitialize the backlight, SPI/I2C buses, or
 * peripheral devices; those remain owned by their normal initializers.
 *
 * Every step is a real hardware action taken from this board's own facts
 * (driver/inc/pinmap.h, driver/src/sc7a20h, demo_boot_splash/demo_boot_splash_panel.c,
 * demo_extflash/demo_extflash_mgr.c, demo_audio_es8375); no
 * register value is invented here.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-10
 * @version 1.5
 */

#ifndef DEMO_SLEEP_PERIPH_H
#define DEMO_SLEEP_PERIPH_H

#include <stdbool.h>
#include <stddef.h>

#include "demo_sleep_core.h"

/**
 * @brief Mask currently in force (one bit per demo_sleep_pwr_step_t).
 *
 * Starts as the compile-time default built from DEMO_SLEEP_OFF_<NAME> and can be
 * changed at run time with AT+SLPPWR=<mask>, which is how a current measurement
 * isolates one peripheral without a rebuild.
 */
unsigned demo_sleep_periph_mask(void);

/**
 * @brief Replace the mask.
 * @param[in] mask Bits to enable; must not contain a bit >= DEMO_SLEEP_PWR_MAX
 * @return 0 on success, DEMO_SLEEP_ERR_PARAM on an out-of-range mask
 *
 * Takes effect on the next suspend; it never touches the hardware by itself, so
 * an AT command can never switch a peripheral off behind the caller's back.
 */
int demo_sleep_periph_set_mask(unsigned mask);

/**
 * @brief Whether the demo currently treats an LCD panel as fitted.
 *
 * Starts from DEMO_SLEEP_LCD_PRESENT, may be cleared by a failed LCD probe,
 * and is what AT+SLPLCD? reports.
 */
bool demo_sleep_periph_lcd_present(void);

/**
 * @brief Declare panel presence at run time.
 * @param[in] present true = panel fitted, false = no panel
 *
 * RAM only: it never initialises or powers down the panel. Set it before
 * AT+SLP=1 so the active phase and the quiesce plan agree.
 */
void demo_sleep_periph_lcd_present_set(bool present);

/**
 * @brief Whether the MAIN 3V3 rail (LDO33_EN / L_GPIO_27) cut is requested.
 *
 * The "aon3v3" spelling is historical and part of the AT contract: the lever
 * really lowers LDO33_EN. Starts from DEMO_SLEEP_OFF_LDO33 (the project Makefile
 * defaults it to 1, so the main rail cut is on by default) and can be flipped
 * at run time with AT+SLPAON=<0|1>.
 * This is a RAM lever only: the GPIO is driven by the rail3v3 step on the demo
 * thread during demo_sleep_periph_suspend(), never from the AT context. It has
 * no effect when DEMO_SLEEP_OFF_RAIL3V3=0 or when the rail step does not run.
 */
bool demo_sleep_periph_aon3v3_cut(void);

/**
 * @brief Request or cancel the main 3V3 (LDO33_EN / L_GPIO_27) cut on the next
 *        suspend.
 * @param[in] cut true = lower L_GPIO_27 with the AON rail, false = keep it high
 *
 * RAM only, no hardware access. Takes effect on the next quiesce; the wake /
 * cancel path restores the pin if this step lowered it.
 */
void demo_sleep_periph_aon3v3_cut_set(bool cut);

/**
 * @brief Whether AT+SLPKEEPAON asks to keep AON_3V3 high during SLEEP1.
 *
 * AON_3V3 is LDOAON33_EN (L_GPIO_25), separate from the main 3V3 rail that
 * AT+SLPAON controls. Starts false and is RAM only, so a reboot resets it.
 */
bool demo_sleep_periph_aon33_keep(void);

/**
 * @brief Request or cancel keeping AON_3V3 (LDOAON33_EN / L_GPIO_25) high.
 * @param[in] keep true = skip lowering GPIO25 and skip Liot_AonPowerCtl(false)
 *
 * RAM only, no hardware access. Takes effect on the next SLEEP1 rail step
 * (including the rail undo path). DEEP_LOW ignores the lever.
 */
void demo_sleep_periph_aon33_keep_set(bool keep);

/**
 * @brief Run the enabled steps in canonical order.
 * @return Number of steps that reported a failure (0 = all steps fine),
 *         or a negative demo_sleep_rc_t when the mask cannot be expanded
 *
 * Must be called from the demo thread, right before the sleep mode is applied:
 * it blocks on I2C/GPIO/SPI work and it is not re-entrant.
 */
/**
 * Declare the depth the next sleep targets.
 *
 * DEEP_LOW has two entry rules SLEEP1 does not: the audio self-test must not have
 * run, and the external AON 3.3 V rail must stay up. Both are measured facts, see
 * the phase report; the demo thread calls this once per suspend.
 */
void demo_sleep_periph_set_depth(bool deep);

int demo_sleep_periph_suspend(void);

/**
 * @brief Raise the rail enables again if the sleep rail step lowered them.
 * @return 0 on success/no-op, or the GPIO error returned by the SDK
 *
 * Called after sleep1 wake, when sleep entry is cancelled, or when switching
 * back to normal mode. It does not reinitialize the external devices.
 */
int demo_sleep_periph_restore(void);

/* Bring up the enabled board devices and perform one observable I/O cycle.
 * Called only by the sleep demo task before its normal quiesce sequence. */
int demo_sleep_periph_exercise(void);

#endif /* DEMO_SLEEP_PERIPH_H */
