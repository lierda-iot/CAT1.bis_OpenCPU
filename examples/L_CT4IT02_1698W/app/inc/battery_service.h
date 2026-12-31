/**
 * @file battery_service.h
 * @brief Public API of the battery service (snapshot + bench override)
 *
 * @details
 * The service owns the ADC sampling, OCV/EMA filtering, level bucketing and the
 * charging state. Charging comes from the ETA40543 STAT/STDBY open-drain pins
 * (PIN54/PIN80); only when those pins cannot be initialized does it fall back
 * to USB VBUS + percentage inference. Consumers (LVGL view, AT command) only
 * read a snapshot; they never touch ADC/GPIO or the raw model.
 *
 * Threading:
 *   - demo_battery_get_status() copies the snapshot under a critical section;
 *   - demo_battery_override_chg()/clear() may be called from the AT task;
 *   - the service task publishes a new snapshot after every sample.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 1.1
 */

#ifndef DEMO_BATTERY_H
#define DEMO_BATTERY_H

#include <stdbool.h>
#include <stdint.h>

#include "battery_core.h"

/** One coherent view of the battery/charger state. */
typedef struct
{
    int                  mv;              /**< Filtered voltage in mV; -1 = no valid sample yet */
    int                  percent;         /**< Filtered percentage, 0..100 */
    demo_bat_chg_state_e chg;             /**< Real state, or the active override */
    demo_bat_chg_source_e chg_source;     /**< pin / infer / override / none */
    int                  chrg_active;     /**< STAT pin active (low), -1 = pins unavailable */
    int                  stdby_active;    /**< STDBY pin active (low), -1 = pins unavailable */
    bool                 usb_present;     /**< VBUS presence; only valid in fallback mode */
    bool                 override_active; /**< True while AT forced a state */
    uint32_t             seq;             /**< Increments on every published sample; 0 = never */
} demo_bat_status_t;

/** Copy the latest snapshot; a NULL argument is ignored. */
void demo_battery_get_status(demo_bat_status_t *out);

/**
 * @brief Force a charging state for bench testing.
 *
 * @param state   DEMO_BAT_CHG_IDLE / CHARGING / FULL / FAULT
 * @param percent -1 keeps the measured percentage, 0..100 overrides the display
 *
 * The override expires after 10 minutes, and is cleared by
 * demo_battery_override_clear() (AT+CHG=real).
 */
void demo_battery_override_chg(demo_bat_chg_state_e state, int percent);

/** Drop any override and return to the real USB-driven state. */
void demo_battery_override_clear(void);

/** Current sampling source selected by AT+BATSRC (runtime state). */
demo_bat_source_e demo_bat_source_get(void);

/** Select the sampling source; invalid values are ignored. */
void demo_bat_source_set(demo_bat_source_e source);

#endif /* DEMO_BATTERY_H */
