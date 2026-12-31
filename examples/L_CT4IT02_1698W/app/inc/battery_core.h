/**
 * @file battery_core.h
 * @brief Pure logic layer for battery ADC sampling on L_CT4IT02_1698W
 *        (header-only, host-testable)
 *
 * @details
 * This file only does the numeric work of "ADC reading -> battery voltage ->
 * percentage/level/warnings", plus the pure logic of "ETA40543 dual status pins /
 * USB VBUS + percentage -> charging state"; it touches no liot RTOS / GPIO / ADC
 * API, so the unit tests can run straight on a host with Unity. The firmware side
 * is handled by demo_battery.c: toggling GPIOs, reading the ADC, USB hotplug and
 * logging.
 *
 * Charging state (since 2026-11-17): ETA40543 STAT/STDBY on this board are wired to
 * PIN54/PIN80 and decode idle/charging/full/fault directly (both active = fault);
 * only when status-pin init fails does the code fall back to the "USB + 100% held
 * for 5 minutes / 96% hysteresis" inference. All the rules live in this file so the
 * host tests can pin them down.
 *
 * Hardware assumptions (schematic: examples/L_CT4IT02_1698W/docs/sch/L_CT4IT02_1698W_SCH_Battery_ADC.md):
 *  - R128 = R129 = 47K/1%, so the tap sees half the battery voltage and
 *    Vbat = Vadc * NUM / DEN;
 *  - the enable signal is raised only while sampling; the divider branch is open
 *    the rest of the time, so the shutdown-state baseline should be close to 0 mV.
 *
 * Design notes:
 *  1. All domain constants (window, OCV curve, leakage threshold, EMA weight,
 *     divider ratio) live in demo_bat_config_t, shared by firmware and tests, so
 *     no magic numbers are scattered around;
 *  2. every function has defined behaviour for invalid input (NULL, out of range,
 *     divide by zero) and does not rely on the caller to guarantee it;
 *  3. the curve is looked up in descending-mv order with piecewise linear
 *     interpolation, clamped outside the end points.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 1.1
 */

#ifndef DEMO_BATTERY_ADC_CORE_H
#define DEMO_BATTERY_ADC_CORE_H

#include <stdbool.h>
#include <stdint.h>

/** One point on the single-cell Li-ion OCV curve */
typedef struct
{
    int mv;
    int percent;
} demo_bat_ocv_point_t;

/** All domain parameters for sampling and conversion (firmware uses the defaults;
 *  tests may override them freely) */
typedef struct
{
    const demo_bat_ocv_point_t *curve; /**< OCV curve, mv must be strictly descending */
    int curve_points;                  /**< Number of curve points, >= 2 */
    int vbat_max_mv;                   /**< Warn above this: divider ratio or wiring suspect */
    int vbat_min_mv;                   /**< Warn below this: battery empty or not connected */
    int leak_warn_percent;             /**< Warn when the shutdown baseline exceeds this % of Vbat */
    int ema_weight_percent;            /**< EMA weight of a new sample (0..100) */
    int divider_num;                   /**< Divider numerator (Vbat = Vadc * NUM / DEN) */
    int divider_den;                   /**< Divider denominator, must be > 0 */
} demo_bat_config_t;

/* =========================================================================
 * Default domain parameters
 * ========================================================================= */

/**
 * Single-cell Li-ion open-circuit voltage estimate. The divider branch closes for
 * only tens of milliseconds at a time and the board is lightly loaded, so the
 * reading is close to OCV. The table is strictly descending by mv;
 * demo_bat_percent_from_mv() piecewise linear interpolation relies on that order.
 */
static const demo_bat_ocv_point_t g_demo_bat_ocv_curve_default[] =
{
    { 4200, 100 },
    { 4100,  92 },
    { 4000,  84 },
    { 3900,  76 },
    { 3850,  68 },
    { 3800,  60 },
    { 3750,  52 },
    { 3700,  44 },
    { 3650,  34 },
    { 3600,  24 },
    { 3550,  16 },
    { 3500,   9 },
    { 3400,   4 },
    { 3300,   1 },
    { 3000,   0 },
};

#define DEMO_BAT_OCV_POINT_NUM_DEFAULT \
    ((int)(sizeof(g_demo_bat_ocv_curve_default) / sizeof(g_demo_bat_ocv_curve_default[0])))

/** Usable single-cell Li-ion window and warning parameters (match
 *  docs/demo_battery.md section 3) */
#define DEMO_BAT_VBAT_MAX_MV_DEFAULT       (4200)
#define DEMO_BAT_VBAT_MIN_MV_DEFAULT       (3000)
#define DEMO_BAT_LEAK_WARN_PERCENT_DEFAULT (5)
#define DEMO_BAT_EMA_WEIGHT_PERCENT_DEFAULT (40)

/*
 * The judgement window is a *board* property too: a board with no battery fitted
 * (or with the charger rail sitting on the VBAT channel) reads 4.20-4.23 V and
 * would warn every cycle against the 4200 mV ceiling (2026-11-23 measured
 * 4196-4233 mV on L_CT4IT02_1698W without a battery). The project config
 * therefore supplies HWDEMO_BATTERY_ADC_WINDOW_MAX_MV / _MIN_MV, which the
 * Makefile turns into -D; when undefined the single-cell defaults above apply,
 * so the host tests do not depend on build switches.
 */
#ifndef HWDEMO_BATTERY_ADC_WINDOW_MAX_MV
#define DEMO_BAT_VBAT_WINDOW_MAX_MV        (DEMO_BAT_VBAT_MAX_MV_DEFAULT)
#else
#define DEMO_BAT_VBAT_WINDOW_MAX_MV        (HWDEMO_BATTERY_ADC_WINDOW_MAX_MV)
#endif
#ifndef HWDEMO_BATTERY_ADC_WINDOW_MIN_MV
#define DEMO_BAT_VBAT_WINDOW_MIN_MV        (DEMO_BAT_VBAT_MIN_MV_DEFAULT)
#else
#define DEMO_BAT_VBAT_WINDOW_MIN_MV        (HWDEMO_BATTERY_ADC_WINDOW_MIN_MV)
#endif

/*
 * Divider ratio of the external on-demand branch, R1:R2 = NUM:DEN (a board
 * property shared by aio and bypass).
 *
 * Supplied as -D by the Makefile from the config's HWDEMO_BATTERY_ADC_DIV_NUM /
 * HWDEMO_BATTERY_ADC_DIV_DEN; when undefined the old 2:1 (47K/47K) board is
 * assumed, so the host tests do not depend on build switches. Re-working the board
 * (e.g. 3:1) only needs a config change, not a code change.
 */
#ifndef HWDEMO_BATTERY_ADC_DIV_NUM
#define HWDEMO_BATTERY_ADC_DIV_NUM (2)
#endif
#ifndef HWDEMO_BATTERY_ADC_DIV_DEN
#define HWDEMO_BATTERY_ADC_DIV_DEN (1)
#endif

#define DEMO_BAT_DIVIDER_NUM_DEFAULT       (HWDEMO_BATTERY_ADC_DIV_NUM)
#define DEMO_BAT_DIVIDER_DEN_DEFAULT       (HWDEMO_BATTERY_ADC_DIV_DEN)

/** Analog full scale of the BYPASS tap (internal network skipped): 0-1.6 V,
 *  above which it distorts */
#define DEMO_BAT_BYPASS_FULL_SCALE_MV      (1600)
/** Margin for the "pinned at full scale" test: 2.5% of full scale, so a normal
 *  1590 mV reading is not mistaken for clipping */
#define DEMO_BAT_BYPASS_CLAMP_MARGIN_MV    (40)

/** Factory/default parameters (used as-is by the firmware; the tests assert their
 *  contracts against the same set) */
static inline demo_bat_config_t demo_bat_default_config(void)
{
    demo_bat_config_t cfg;

    cfg.curve = g_demo_bat_ocv_curve_default;
    cfg.curve_points = DEMO_BAT_OCV_POINT_NUM_DEFAULT;
    cfg.vbat_max_mv = DEMO_BAT_VBAT_WINDOW_MAX_MV;
    cfg.vbat_min_mv = DEMO_BAT_VBAT_WINDOW_MIN_MV;
    cfg.leak_warn_percent = DEMO_BAT_LEAK_WARN_PERCENT_DEFAULT;
    cfg.ema_weight_percent = DEMO_BAT_EMA_WEIGHT_PERCENT_DEFAULT;
    cfg.divider_num = DEMO_BAT_DIVIDER_NUM_DEFAULT;
    cfg.divider_den = DEMO_BAT_DIVIDER_DEN_DEFAULT;
    return cfg;
}

/* =========================================================================
 * Configuration validation
 * ========================================================================= */

/** Whether the parameters are usable (curve searchable, divider non-zero, weight
 *  within 0..100) */
static inline bool demo_bat_config_is_valid(const demo_bat_config_t *cfg)
{
    if ((cfg == NULL) || (cfg->curve == NULL) || (cfg->curve_points < 2))
    {
        return false;
    }
    if ((cfg->divider_den <= 0) || (cfg->divider_num <= 0))
    {
        return false;
    }
    if ((cfg->ema_weight_percent < 0) || (cfg->ema_weight_percent > 100))
    {
        return false;
    }
    /* The window is configurable per board now, so a swapped pair (min above
     * max) has to be rejected instead of silently disabling both warnings. */
    if (cfg->vbat_min_mv >= cfg->vbat_max_mv)
    {
        return false;
    }
    return true;
}

/* =========================================================================
 * Voltage conversion and level
 * ========================================================================= */

/**
 * Restore the battery voltage from the ADC pin voltage: Vbat = Vadc * NUM / DEN.
 * Returns 0 on an invalid config or a negative vadc_mv (callers never see a negative
 * voltage; this is defensive only).
 */
static inline int demo_bat_vbat_from_vadc(const demo_bat_config_t *cfg, int vadc_mv)
{
    int64_t scaled;

    if ((!demo_bat_config_is_valid(cfg)) || (vadc_mv <= 0))
    {
        return 0;
    }
    scaled = ((int64_t)vadc_mv * (int64_t)cfg->divider_num) / (int64_t)cfg->divider_den;
    return (int)scaled;
}

/**
 * Battery voltage -> divider node voltage: Vpin = Vbat * DEN / NUM.
 *
 * Used to tell whether the current ratio overruns the BYPASS range (e.g. a 2:1
 * divider with a 4.2 V battery = 2100 mV, above the 1600 mV limit), and to print
 * the "pin voltage at full charge" in the boot log.
 */
static inline int demo_bat_pin_from_vbat(const demo_bat_config_t *cfg, int vbat_mv)
{
    if ((!demo_bat_config_is_valid(cfg)) || (vbat_mv <= 0))
    {
        return 0;
    }
    return (int)(((int64_t)vbat_mv * (int64_t)cfg->divider_den) / (int64_t)cfg->divider_num);
}

/**
 * Whether the pin voltage for `vbat_mv` under the current ratio still fits the
 * 0-1.6 V BYPASS range.
 *
 * Geometry only, no sampling: lets the boot log and a board re-work review spot
 * "divider ratio too small" immediately.
 */
static inline bool demo_bat_bypass_pin_ok(const demo_bat_config_t *cfg, int vbat_mv)
{
    int pin_mv = demo_bat_pin_from_vbat(cfg, vbat_mv);

    if (pin_mv <= 0)
    {
        return false;
    }
    return pin_mv <= DEMO_BAT_BYPASS_FULL_SCALE_MV;
}

/**
 * Battery voltage -> charge percentage: piecewise linear interpolation inside the
 * curve, clamped to 0..100 outside the end points.
 * Returns 0 for an invalid curve and never accesses out of bounds.
 */
static inline int demo_bat_percent_from_mv(const demo_bat_config_t *cfg, int vbat_mv)
{
    int i;
    int percent;

    if ((cfg == NULL) || (cfg->curve == NULL) || (cfg->curve_points < 2))
    {
        return 0;
    }

    if (vbat_mv >= cfg->curve[0].mv)
    {
        percent = cfg->curve[0].percent;
    }
    else
    {
        percent = cfg->curve[cfg->curve_points - 1].percent;
        for (i = 1; i < cfg->curve_points; ++i)
        {
            const demo_bat_ocv_point_t *hi = &cfg->curve[i - 1];
            const demo_bat_ocv_point_t *lo = &cfg->curve[i];
            int span_mv;
            int span_pct;

            if (vbat_mv < lo->mv)
            {
                continue;
            }

            span_mv = hi->mv - lo->mv;
            span_pct = hi->percent - lo->percent;
            if (span_mv <= 0)
            {
                percent = lo->percent;
            }
            else
            {
                percent = lo->percent + ((vbat_mv - lo->mv) * span_pct) / span_mv;
            }
            break;
        }
    }

    if (percent < 0)
    {
        percent = 0;
    }
    else if (percent > 100)
    {
        percent = 100;
    }
    return percent;
}

/**
 * Charge level buckets, keeping the same semantics as components/driver/battery:
 * >=80 FULL, >=60 HIGH, >=40 MID, >=20 LOW, otherwise EMPTY.
 */
static inline const char *demo_bat_level_name(int percent)
{
    if (percent >= 80)
    {
        return "FULL";
    }
    if (percent >= 60)
    {
        return "HIGH";
    }
    if (percent >= 40)
    {
        return "MID";
    }
    if (percent >= 20)
    {
        return "LOW";
    }
    return "EMPTY";
}

/* =========================================================================
 * Smoothing
 * ========================================================================= */

/**
 * Exponential moving average: previous_mv < 0 means no valid sample yet; the first
 * sample becomes the initial value. weight_percent is the 0..100 weight of the new
 * sample (0 = no update at all, 100 = replace outright); out-of-range weights are
 * clamped to the bounds, and previous_mv may be any int (including INT_MIN, which
 * still counts as an invalid initial value).
 */
static inline int demo_bat_ema_apply(int previous_mv, int sample_mv, int weight_percent)
{
    int64_t blended;

    if (weight_percent < 0)
    {
        weight_percent = 0;
    }
    else if (weight_percent > 100)
    {
        weight_percent = 100;
    }

    if (previous_mv < 0)
    {
        return sample_mv;
    }

    /*
     * Computed entirely in 64 bits and clamped to the int range: extremes such as
     * INT_MAX/INT_MIN neither overflow signed arithmetic (UB) nor wrap around into
     * nonsense results.
     */
    blended = (int64_t)previous_mv +
              (((int64_t)sample_mv - (int64_t)previous_mv) * (int64_t)weight_percent) / 100;
    if (blended > (int64_t)INT32_MAX)
    {
        blended = (int64_t)INT32_MAX;
    }
    else if (blended < (int64_t)INT32_MIN)
    {
        blended = (int64_t)INT32_MIN;
    }
    return (int)blended;
}

/* =========================================================================
 * Warning decisions
 * ========================================================================= */

/** Voltage above the window upper bound (divider ratio or wiring suspect) */
static inline bool demo_bat_is_over_max(const demo_bat_config_t *cfg, int vbat_mv)
{
    return (cfg != NULL) && (vbat_mv > cfg->vbat_max_mv);
}

/** Voltage below the window lower bound (battery empty or not connected) */
static inline bool demo_bat_is_under_min(const demo_bat_config_t *cfg, int vbat_mv)
{
    return (cfg != NULL) && (vbat_mv < cfg->vbat_min_mv);
}

/**
 * Shutdown-state leakage test: if the baseline exceeds the given percentage of Vbat
 * the sampling switch is assumed not to open for real.
 *
 * @param[in]  baseline_mv        Baseline reading with the divider branch open (mV)
 * @param[in]  vbat_mv            Battery voltage measured this cycle (mV)
 * @param[in]  leak_warn_percent  Threshold (percentage of Vbat)
 * @param[out] ratio_percent      Baseline as a percentage of Vbat, may be NULL
 *
 * @return true when leakage is detected
 *
 * @note vbat_mv <= 0 is reported as "no leak" outright: that avoids the divide by
 *       zero and never raises a false alarm on an invalid reading (the firmware uses
 *       vbat_mv == 0 to mean this sample is untrusted).
 */
static inline bool demo_bat_leak_detected(int baseline_mv,
                                          int vbat_mv,
                                          int leak_warn_percent,
                                          int *ratio_percent)
{
    int ratio = 0;
    bool leak;

    if (ratio_percent != NULL)
    {
        *ratio_percent = 0;
    }
    if ((baseline_mv <= 0) || (vbat_mv <= 0))
    {
        return false;
    }

    ratio = (int)(((int64_t)baseline_mv * 100) / (int64_t)vbat_mv);
    if (ratio_percent != NULL)
    {
        *ratio_percent = ratio;
    }
    /* Compare by multiplication so the ratio computation cannot lose precision
     * (the threshold itself is a percentage) */
    leak = ((int64_t)baseline_mv * 100) > ((int64_t)vbat_mv * (int64_t)leak_warn_percent);
    return leak;
}

/* =========================================================================
 * Sampling source: compile-time default + runtime switch (AT+BATSRC)
 * ========================================================================= */

/**
 * Sampling source.
 *
 * All three sources are compiled into the firmware and `AT+BATSRC` switches between
 * them at runtime (see demo_battery_at.c); the compile switch
 * `HWDEMO_BATTERY_ADC_SRC` only chooses the power-on default and the fallback used
 * when AT is unavailable.
 *
 * `aio` and `bypass` share **the same external branch** (same PIN25 switch, same
 * PIN96 input, same 2:1 divider); they differ only in the ADC's internal
 * attenuator: `aio` uses the internal divider tap (0-3.3 V, but that tap is a
 * low-impedance path that loads the external source), `bypass` skips the whole
 * internal resistor network (0-1.6 V, intended for external dividers). They are
 * kept side by side precisely so the same node can be compared before and after a
 * board re-work.
 */
typedef enum
{
    DEMO_BAT_SOURCE_VBAT   = 0, /**< On-chip VBAT channel: fixed 6/32, the reading is Vbat */
    DEMO_BAT_SOURCE_AIO    = 1, /**< External branch + internal divider tap: Vbat = Vadc*2 */
    DEMO_BAT_SOURCE_BYPASS = 2  /**< External branch + BYPASS tap (0-1.6 V): Vbat = Vadc*2 */
} demo_bat_source_e;

#define DEMO_BAT_SOURCE_COUNT (3)

/** Sampling source name (shared by logs and AT replies); invalid values fall back
 *  to "unknown" */
static inline const char *demo_bat_source_name(demo_bat_source_e source)
{
    switch (source)
    {
    case DEMO_BAT_SOURCE_VBAT:
        return "vbat";
    case DEMO_BAT_SOURCE_AIO:
        return "aio";
    case DEMO_BAT_SOURCE_BYPASS:
        return "bypass";
    default:
        return "unknown";
    }
}

/** Whether the enum value is in the known range (the AT layer uses it to reject
 *  out-of-range indexes) */
static inline bool demo_bat_source_is_valid(int source)
{
    return (source >= 0) && (source < DEMO_BAT_SOURCE_COUNT);
}

/** Whether this source needs the PIN25 sampling switch driven (both external
 *  branch sources do) */
static inline bool demo_bat_source_uses_switch(demo_bat_source_e source)
{
    return (source == DEMO_BAT_SOURCE_AIO) || (source == DEMO_BAT_SOURCE_BYPASS);
}

/** Whether the reading needs the divider applied (the on-chip channel is already
 *  restored by the driver; do not multiply again) */
static inline bool demo_bat_source_needs_divider(demo_bat_source_e source)
{
    return (source == DEMO_BAT_SOURCE_AIO) || (source == DEMO_BAT_SOURCE_BYPASS);
}

/** Whether this source uses the ADC BYPASS tap (internal resistor network skipped,
 *  only 0-1.6 V of range) */
static inline bool demo_bat_source_uses_bypass(demo_bat_source_e source)
{
    return source == DEMO_BAT_SOURCE_BYPASS;
}

/**
 * The other attenuator tap on the same external branch, for same-node comparison
 * within one cycle.
 *
 * `aio` <-> `bypass`; the on-chip channel has no counterpart and is returned as-is,
 * which callers use to skip the comparison read.
 */
static inline demo_bat_source_e demo_bat_source_peer_tap(demo_bat_source_e source)
{
    if (source == DEMO_BAT_SOURCE_AIO)
    {
        return DEMO_BAT_SOURCE_BYPASS;
    }
    if (source == DEMO_BAT_SOURCE_BYPASS)
    {
        return DEMO_BAT_SOURCE_AIO;
    }
    return source;
}

/**
 * Whether a BYPASS tap reading is pinned at full scale (it is a clamp then, not a
 * measurement).
 *
 * With the 2:1 divider this board's node sits at 2.16 V and the BYPASS tap measures
 * 1618 mV, right at full scale; such a reading is restored to about 3.2 V with pct
 * near 0 and looks like a "low but healthy" battery, so it must be warned about
 * explicitly -- that is more dangerous than getting no reading at all.
 */
static inline bool demo_bat_tap_clamped(int mv)
{
    return mv >= (DEMO_BAT_BYPASS_FULL_SCALE_MV - DEMO_BAT_BYPASS_CLAMP_MARGIN_MV);
}

/** Lower-case a single character, avoiding the locale behaviour of <ctype.h> in the
 *  AT parsing path */
static inline char demo_bat_source_lower(char c)
{
    return ((c >= 'A') && (c <= 'Z')) ? (char)(c - 'A' + 'a') : c;
}

/** Whether text equals expect (already lower case) exactly, case-insensitively */
static inline bool demo_bat_source_text_is(const char *text, const char *expect)
{
    int i = 0;

    if ((text == NULL) || (expect == NULL))
    {
        return false;
    }
    while (expect[i] != '\0')
    {
        if (demo_bat_source_lower(text[i]) != expect[i])
        {
            return false;
        }
        ++i;
    }
    return text[i] == '\0';
}

/**
 * Parse the AT+BATSRC argument: `vbat` / `aio` / `bypass` (case-insensitive) or the
 * index `0` / `1` / `2`.
 *
 * @param[in]  text  Argument text, must not be NULL or empty
 * @param[out] out   Parse result, written only on success
 *
 * @return true on success; false for an invalid argument ("vbatx", "3", "" and the
 *         like are all rejected)
 */
static inline bool demo_bat_source_parse(const char *text, demo_bat_source_e *out)
{
    if ((text == NULL) || (out == NULL) || (text[0] == '\0'))
    {
        return false;
    }
    if (demo_bat_source_text_is(text, "vbat") || demo_bat_source_text_is(text, "0"))
    {
        *out = DEMO_BAT_SOURCE_VBAT;
        return true;
    }
    if (demo_bat_source_text_is(text, "aio") || demo_bat_source_text_is(text, "1"))
    {
        *out = DEMO_BAT_SOURCE_AIO;
        return true;
    }
    if (demo_bat_source_text_is(text, "bypass") || demo_bat_source_text_is(text, "2"))
    {
        *out = DEMO_BAT_SOURCE_BYPASS;
        return true;
    }
    return false;
}

/* =========================================================================
 * Charging state (real status pins first, pure logic, host-testable)
 *
 * The charging IC on this board is an ETA40543: STAT goes to module PIN54
 * (CHG_STATE) and STDBY to PIN80 (STDBY_STATE). Both are open-drain, active low and
 * have no external pull-up on the board (the internal pull-up must be used), so
 * "charging or not / full or not" is decoded from the two pins instead of guessed
 * from the percentage:
 *
 *   STAT low,  STDBY high -> CHARGING
 *   STAT high, STDBY low  -> FULL
 *   both high             -> IDLE (not charging / not plugged in)
 *   both low              -> FAULT (cannot happen with a working ETA40543)
 *
 * Only when status-pin init fails (the pin is taken by another function, the
 * internal pull-up is unavailable, ...) does the service fall back to USB VBUS +
 * percentage inference, logging a warning that it runs in fallback mode.
 * ========================================================================= */

/** Charging IC status pins: module pin numbers (not L_GPIO ids), active low;
 *  overridable for a board re-work. */
#ifndef DEMO_BAT_CHG_CHRG_PIN
#define DEMO_BAT_CHG_CHRG_PIN         (54)
#endif
#ifndef DEMO_BAT_CHG_STDBY_PIN
#define DEMO_BAT_CHG_STDBY_PIN        (80)
#endif
/** PAD_setPinPullConfig mode 0 = internal pull-up; both pins are open-drain with no
 *  external pull-up on the board. */
#define DEMO_BAT_CHG_PIN_PULL_UP      (0u)

/** Fallback inference: 100% must hold this long before FULL, so the CV phase is not
 *  reported as full early. */
#define DEMO_BAT_CHG_FULL_HOLD_MS     (5u * 60u * 1000u)
/** Fallback inference: percentage hysteresis from FULL back to CHARGING, to stop the
 *  99/100 chatter. */
#define DEMO_BAT_CHG_FULL_EXIT_PCT    (96)
/** Largest dt accepted by one update, so a wake-up from sleep cannot skip 5 minutes
 *  at once. */
#define DEMO_BAT_CHG_MAX_DT_MS        (5000u)

/** Charging state used by the screen/logs. */
typedef enum
{
    DEMO_BAT_CHG_IDLE = 0,   /**< Not charging */
    DEMO_BAT_CHG_CHARGING,   /**< Charging */
    DEMO_BAT_CHG_FULL,       /**< Fully charged */
    DEMO_BAT_CHG_FAULT,      /**< Both status pins active at once: fault */
    DEMO_BAT_CHG_COUNT
} demo_bat_chg_state_e;

/** State origin: AT/logs use it to tell real pins, fallback inference and bench
 *  override apart. */
typedef enum
{
    DEMO_BAT_CHG_SRC_NONE = 0,
    DEMO_BAT_CHG_SRC_PIN,
    DEMO_BAT_CHG_SRC_INFER,
    DEMO_BAT_CHG_SRC_OVERRIDE,
    DEMO_BAT_CHG_SRC_COUNT
} demo_bat_chg_source_e;

/** State machine context: owned by the service; AT/UI only read snapshots. */
typedef struct
{
    demo_bat_chg_state_e state;
    uint32_t             full_hold_ms;
} demo_bat_chg_ctx_t;

/** Two-sample debounce for the real pins: a change is taken only after two equal
 *  reads. */
typedef struct
{
    demo_bat_chg_state_e stable;
    demo_bat_chg_state_e candidate;
    uint8_t              pending;
    bool                 valid;
} demo_bat_chg_pin_filter_t;

/** Stable lower-case AT name (idle/charging/full/fault). */
static inline const char *demo_bat_chg_name(demo_bat_chg_state_e state)
{
    switch (state)
    {
    case DEMO_BAT_CHG_CHARGING:
        return "charging";
    case DEMO_BAT_CHG_FULL:
        return "full";
    case DEMO_BAT_CHG_FAULT:
        return "fault";
    case DEMO_BAT_CHG_IDLE:
    default:
        return "idle";
    }
}

/** State origin name (pin/infer/override/none). */
static inline const char *demo_bat_chg_source_name(demo_bat_chg_source_e source)
{
    switch (source)
    {
    case DEMO_BAT_CHG_SRC_PIN:
        return "pin";
    case DEMO_BAT_CHG_SRC_INFER:
        return "infer";
    case DEMO_BAT_CHG_SRC_OVERRIDE:
        return "override";
    case DEMO_BAT_CHG_SRC_NONE:
    default:
        return "none";
    }
}

/** Screen text. */
static inline const char *demo_bat_chg_text(demo_bat_chg_state_e state)
{
    switch (state)
    {
    case DEMO_BAT_CHG_CHARGING:
        return "CHARGING";
    case DEMO_BAT_CHG_FULL:
        return "FULL";
    case DEMO_BAT_CHG_FAULT:
        return "CHARGE FAULT";
    case DEMO_BAT_CHG_IDLE:
    default:
        return "NOT CHARGING";
    }
}

static inline bool demo_bat_chg_state_is_valid(int state)
{
    return (state >= 0) && (state < (int)DEMO_BAT_CHG_COUNT);
}

/** Power-on/re-initialization: no charger, no accumulated time. */
static inline void demo_bat_chg_reset(demo_bat_chg_ctx_t *ctx)
{
    if (ctx == NULL)
    {
        return;
    }
    ctx->state = DEMO_BAT_CHG_IDLE;
    ctx->full_hold_ms = 0u;
}

/** Two open-drain status pins -> charging state (the inputs are already converted
 *  to active). */
static inline demo_bat_chg_state_e demo_bat_chg_from_pins(bool chrg_active,
                                                          bool stdby_active)
{
    if (chrg_active && stdby_active)
    {
        return DEMO_BAT_CHG_FAULT;
    }
    if (chrg_active)
    {
        return DEMO_BAT_CHG_CHARGING;
    }
    if (stdby_active)
    {
        return DEMO_BAT_CHG_FULL;
    }
    return DEMO_BAT_CHG_IDLE;
}

/** Reset the two-sample debouncer (called on re-init / when the pins become
 *  usable). */
static inline void demo_bat_chg_pin_filter_reset(demo_bat_chg_pin_filter_t *filter)
{
    if (filter == NULL)
    {
        return;
    }
    filter->stable = DEMO_BAT_CHG_IDLE;
    filter->candidate = DEMO_BAT_CHG_IDLE;
    filter->pending = 0u;
    filter->valid = false;
}

/**
 * Two-sample debounce: the first value is taken directly; afterwards a new value
 * must appear twice in a row before it replaces stable.
 * Returns the current stable state.
 */
static inline demo_bat_chg_state_e demo_bat_chg_pin_filter_step(
    demo_bat_chg_pin_filter_t *filter,
    demo_bat_chg_state_e raw)
{
    if (filter == NULL)
    {
        return raw;
    }
    if (!filter->valid)
    {
        filter->stable = raw;
        filter->candidate = raw;
        filter->pending = 0u;
        filter->valid = true;
        return filter->stable;
    }
    if (raw == filter->stable)
    {
        filter->candidate = raw;
        filter->pending = 0u;
        return filter->stable;
    }
    if ((filter->pending != 0u) && (raw == filter->candidate))
    {
        filter->stable = raw;
        filter->pending = 0u;
    }
    else
    {
        filter->candidate = raw;
        filter->pending = 1u;
    }
    return filter->stable;
}

/** Set the state straight from the real pins; clear the fallback full-hold counter
 *  so the two rule sets are never mixed. */
static inline void demo_bat_chg_set_pin_state(demo_bat_chg_ctx_t *ctx,
                                              demo_bat_chg_state_e state)
{
    if (ctx == NULL)
    {
        return;
    }
    ctx->state = state;
    ctx->full_hold_ms = 0u;
}

/**
 * Advance the fallback state machine (used only when the real status pins are
 * unavailable).
 *
 * Rules (in order):
 *  1. USB unplugged -> IDLE, the counter is cleared;
 *  2. currently FULL: only drop back to CHARGING once the percentage is <=96,
 *     otherwise stay FULL;
 *  3. USB present and 100%: after 5 minutes of accumulated time -> FULL, otherwise
 *     CHARGING;
 *  4. anything else -> CHARGING.
 *
 * percent is clamped to 0..100 and dt is clamped to DEMO_BAT_CHG_MAX_DT_MS.
 */
static inline void demo_bat_chg_update(demo_bat_chg_ctx_t *ctx,
                                       bool usb_present,
                                       int percent,
                                       uint32_t dt_ms)
{
    if (ctx == NULL)
    {
        return;
    }
    if (dt_ms > DEMO_BAT_CHG_MAX_DT_MS)
    {
        dt_ms = DEMO_BAT_CHG_MAX_DT_MS;
    }
    if (percent < 0)
    {
        percent = 0;
    }
    else if (percent > 100)
    {
        percent = 100;
    }

    if (!usb_present)
    {
        ctx->state = DEMO_BAT_CHG_IDLE;
        ctx->full_hold_ms = 0u;
        return;
    }

    if (ctx->state == DEMO_BAT_CHG_FULL)
    {
        if (percent <= DEMO_BAT_CHG_FULL_EXIT_PCT)
        {
            ctx->state = DEMO_BAT_CHG_CHARGING;
            ctx->full_hold_ms = 0u;
        }
        return;
    }

    if (percent >= 100)
    {
        if (ctx->full_hold_ms > (UINT32_MAX - dt_ms))
        {
            ctx->full_hold_ms = UINT32_MAX;
        }
        else
        {
            ctx->full_hold_ms += dt_ms;
        }
        ctx->state = (ctx->full_hold_ms >= DEMO_BAT_CHG_FULL_HOLD_MS)
                         ? DEMO_BAT_CHG_FULL
                         : DEMO_BAT_CHG_CHARGING;
    }
    else
    {
        ctx->state = DEMO_BAT_CHG_CHARGING;
        ctx->full_hold_ms = 0u;
    }
}

/** Parse `idle|none|off|0`, `charging|on|1`, `full|done|2`, `fault|error|3`
 *  (case-insensitive). */
static inline bool demo_bat_chg_parse(const char *text, demo_bat_chg_state_e *out)
{
    if ((text == NULL) || (out == NULL) || (text[0] == '\0'))
    {
        return false;
    }
    if (demo_bat_source_text_is(text, "idle") || demo_bat_source_text_is(text, "none") ||
        demo_bat_source_text_is(text, "off") || demo_bat_source_text_is(text, "0"))
    {
        *out = DEMO_BAT_CHG_IDLE;
        return true;
    }
    if (demo_bat_source_text_is(text, "charging") || demo_bat_source_text_is(text, "on") ||
        demo_bat_source_text_is(text, "1"))
    {
        *out = DEMO_BAT_CHG_CHARGING;
        return true;
    }
    if (demo_bat_source_text_is(text, "full") || demo_bat_source_text_is(text, "done") ||
        demo_bat_source_text_is(text, "2"))
    {
        *out = DEMO_BAT_CHG_FULL;
        return true;
    }
    if (demo_bat_source_text_is(text, "fault") || demo_bat_source_text_is(text, "error") ||
        demo_bat_source_text_is(text, "3"))
    {
        *out = DEMO_BAT_CHG_FAULT;
        return true;
    }
    return false;
}

/**
 * Parse `AT+CHG=<real|idle|charging|full>[,<percent>]`.
 *
 * `real` (and the old `auto` spelling) means clear the override and go back to the
 * real input; a percentage is not accepted in that case. Any other value sets a
 * bench override. No output parameter is modified on failure.
 */
static inline bool demo_bat_chg_parse_set(const char *text,
                                          bool *real_out,
                                          demo_bat_chg_state_e *state_out,
                                          int *percent_out)
{
    char word[16];
    int len = 0;
    int percent = -1;

    if ((text == NULL) || (real_out == NULL) || (state_out == NULL) ||
        (percent_out == NULL) || (text[0] == '\0'))
    {
        return false;
    }

    while ((text[len] != '\0') && (text[len] != ','))
    {
        if (len >= (int)(sizeof(word) - 1))
        {
            return false;
        }
        word[len] = text[len];
        ++len;
    }
    word[len] = '\0';

    if (demo_bat_source_text_is(word, "real") || demo_bat_source_text_is(word, "auto"))
    {
        if (text[len] == ',')
        {
            return false;
        }
        *real_out = true;
        *state_out = DEMO_BAT_CHG_IDLE;
        *percent_out = -1;
        return true;
    }

    if (!demo_bat_chg_parse(word, state_out))
    {
        return false;
    }

    if (text[len] == ',')
    {
        const char *cursor = &text[len + 1];

        if (cursor[0] == '\0')
        {
            return false;
        }
        percent = 0;
        while (cursor[0] != '\0')
        {
            if ((cursor[0] < '0') || (cursor[0] > '9'))
            {
                return false;
            }
            percent = (percent * 10) + (int)(cursor[0] - '0');
            if (percent > 100)
            {
                return false;
            }
            ++cursor;
        }
    }

    *real_out = false;
    *percent_out = percent;
    return true;
}

#endif /* DEMO_BATTERY_ADC_CORE_H */
