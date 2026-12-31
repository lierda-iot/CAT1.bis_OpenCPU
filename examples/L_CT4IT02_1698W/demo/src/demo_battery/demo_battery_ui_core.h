/**
 * @file demo_battery_ui_core.h
 * @brief Pure presentation model for the battery/charging screen (host-testable)
 *
 * @details
 * Everything here is numeric and LVGL-free: percentage clamping, fill easing,
 * bolt pulse phase, and the snapshot copied to the render layer. The firmware
 * glue (demo_battery_ui.c) only translates these values into LVGL object
 * updates, so the animation logic runs identically on target and host.
 *
 * The model is driven by demo_battery_get_status(): the UI never reads ADC,
 * never owns a second EMA, and only maps "100% while the charger still holds
 * STAT low" to FULL for display (see demo_bat_ui_display_chg()).
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 1.0
 */

#ifndef DEMO_BATTERY_UI_CORE_H
#define DEMO_BATTERY_UI_CORE_H

#include <stdbool.h>
#include <stdint.h>

#include "battery_core.h"

/** UI refresh period; also the dt used by the firmware timer. */
#define DEMO_BAT_UI_TICK_MS              (50u)

/** Percentage / fill domains. */
#define DEMO_BAT_UI_PERCENT_MAX          (100)
#define DEMO_BAT_UI_FILL_PERMILLE_MAX    (1000)
#define DEMO_BAT_UI_FILL_STEP_PERMILLE   (25)

/** Pulse: 20 steps x 50 ms = 1 s triangle wave. */
#define DEMO_BAT_UI_PULSE_STEPS          (20)
#define DEMO_BAT_UI_PULSE_STEP_MS        (DEMO_BAT_UI_TICK_MS)

/** Largest dt accepted by one update, so a stalled UI task cannot jump. */
#define DEMO_BAT_UI_MAX_DT_MS            (1000u)

/** Mutable UI model owned by the LVGL task. */
typedef struct
{
    int          percent;         /**< Target percentage, 0..100 */
    int          fill_permille;   /**< Eased fill, 0..1000 */
    int          chg;             /**< demo_bat_chg_state_e */
    unsigned int pulse_phase;     /**< 0..DEMO_BAT_UI_PULSE_STEPS-1 */
    unsigned int pulse_accum_ms;  /**< Pulse time accumulator */
} demo_bat_ui_model_t;

/** Immutable snapshot copied to the render layer. */
typedef struct
{
    int  percent;
    int  fill_permille;
    int  chg;
    bool bolt_visible;
    int  pulse_phase;
} demo_bat_ui_view_t;

static inline int demo_bat_ui_clamp_percent(int percent)
{
    if (percent < 0)
    {
        return 0;
    }
    if (percent > DEMO_BAT_UI_PERCENT_MAX)
    {
        return DEMO_BAT_UI_PERCENT_MAX;
    }
    return percent;
}

static inline int demo_bat_ui_target_permille(int percent)
{
    return demo_bat_ui_clamp_percent(percent) * (DEMO_BAT_UI_FILL_PERMILLE_MAX / 100);
}

/**
 * Display-only charge state.
 *
 * A charger in CV can hold the battery at 100% while STAT stays low and STDBY
 * never asserts, because the system load keeps the charge current above the
 * termination threshold. Showing "CHARGING 100%" in that case looks wrong, so
 * the screen treats 100% + CHARGING as FULL. AT+CHG? deliberately keeps the
 * raw pin state (charging, chrg=1, stdby=0) for diagnostics.
 */
static inline int demo_bat_ui_display_chg(int chg, int percent)
{
    if ((chg == DEMO_BAT_CHG_CHARGING) &&
        (demo_bat_ui_clamp_percent(percent) >= DEMO_BAT_UI_PERCENT_MAX))
    {
        return DEMO_BAT_CHG_FULL;
    }
    return chg;
}

/** Initialise from the first real snapshot (or 0/IDLE while waiting). */
static inline void demo_bat_ui_model_init(demo_bat_ui_model_t *model,
                                          int percent,
                                          int chg)
{
    if (model == NULL)
    {
        return;
    }
    model->percent = demo_bat_ui_clamp_percent(percent);
    model->fill_permille = demo_bat_ui_target_permille(model->percent);
    model->chg = demo_bat_ui_display_chg(chg, model->percent);
    model->pulse_phase = 0u;
    model->pulse_accum_ms = 0u;
}

/** Ease the fill bar towards the target; the step scales with dt. */
static inline void demo_bat_ui_advance_fill(demo_bat_ui_model_t *model,
                                            uint32_t dt_ms)
{
    int target = demo_bat_ui_target_permille(model->percent);
    int steps = (int)(dt_ms / DEMO_BAT_UI_TICK_MS);
    int max_delta;

    if (steps < 1)
    {
        steps = 1;
    }
    max_delta = steps * DEMO_BAT_UI_FILL_STEP_PERMILLE;

    if (model->fill_permille < target)
    {
        model->fill_permille += max_delta;
        if (model->fill_permille > target)
        {
            model->fill_permille = target;
        }
    }
    else if (model->fill_permille > target)
    {
        model->fill_permille -= max_delta;
        if (model->fill_permille < target)
        {
            model->fill_permille = target;
        }
    }
}

static inline void demo_bat_ui_advance_pulse(demo_bat_ui_model_t *model,
                                             uint32_t dt_ms)
{
    if (model->chg != DEMO_BAT_CHG_CHARGING)
    {
        model->pulse_phase = 0u;
        model->pulse_accum_ms = 0u;
        return;
    }

    model->pulse_accum_ms += dt_ms;
    while (model->pulse_accum_ms >= DEMO_BAT_UI_PULSE_STEP_MS)
    {
        model->pulse_accum_ms -= DEMO_BAT_UI_PULSE_STEP_MS;
        model->pulse_phase = (model->pulse_phase + 1u) %
                             (unsigned int)DEMO_BAT_UI_PULSE_STEPS;
    }
}

/**
 * Feed one service snapshot.
 *
 * @param percent  measured percentage, 0..100
 * @param chg      demo_bat_chg_state_e from the service (never a local guess)
 * @param dt_ms    time since the previous update, clamped to DEMO_BAT_UI_MAX_DT_MS
 */
static inline void demo_bat_ui_model_update(demo_bat_ui_model_t *model,
                                            int percent,
                                            int chg,
                                            uint32_t dt_ms)
{
    if (model == NULL)
    {
        return;
    }
    if (dt_ms > DEMO_BAT_UI_MAX_DT_MS)
    {
        dt_ms = DEMO_BAT_UI_MAX_DT_MS;
    }

    model->percent = demo_bat_ui_clamp_percent(percent);
    model->chg = demo_bat_ui_display_chg(chg, model->percent);
    demo_bat_ui_advance_fill(model, dt_ms);
    demo_bat_ui_advance_pulse(model, dt_ms);
}

/** Copy the render snapshot; NULL arguments are ignored. */
static inline void demo_bat_ui_view(const demo_bat_ui_model_t *model,
                                    demo_bat_ui_view_t *view)
{
    if ((model == NULL) || (view == NULL))
    {
        return;
    }

    view->percent = demo_bat_ui_clamp_percent(model->percent);
    view->fill_permille = model->fill_permille;
    if (view->fill_permille < 0)
    {
        view->fill_permille = 0;
    }
    else if (view->fill_permille > DEMO_BAT_UI_FILL_PERMILLE_MAX)
    {
        view->fill_permille = DEMO_BAT_UI_FILL_PERMILLE_MAX;
    }
    view->chg = model->chg;
    view->bolt_visible = (model->chg == DEMO_BAT_CHG_CHARGING) ||
                         (model->chg == DEMO_BAT_CHG_FULL);
    view->pulse_phase = (int)(model->pulse_phase %
                              (unsigned int)DEMO_BAT_UI_PULSE_STEPS);
}

#endif /* DEMO_BATTERY_UI_CORE_H */
