/**
 * @file battery_service.c
 * @brief Shared board battery and charging service for L_CT4IT02_1698W
 *
 * Three sampling sources, all compiled in and switchable at runtime:
 *
 *   vbat (default) - the chip-internal VBAT channel (LIOT_ADC_VBAT_CHANNEL).
 *     The chip divides VBAT with a fixed 6/32 network and the driver multiplies
 *     it back, so the reading already is the battery voltage in mV. External
 *     input range 2.2-4.8 V; no board parts, no switch, no settling.
 *
 *   aio - module pin 96 (net "ADC1" -> LIOT_ADC1_CHANNEL) behind the on-demand
 *     47K/47K divider (docs/sch/L_CT4IT02_1698W_SCH_Battery_ADC.md):
 *       - sampling switch: module pin 25, net "STATUS" == schematic "ADC_CTRL".
 *         High turns on Q101/Q102 and closes the divider branch; low opens the
 *         branch so R128/R129 do not drain the battery.
 *       - R128 = R129 = 47K/1%, so Vadc = Vbat / 2 and Vbat = Vadc * 2.
 *       - C119 (0.1uF) with R128||R129 (~23.5K) gives tau ~= 2.35 ms, so the
 *         firmware waits for the node to settle before sampling.
 *     Note: on the current 47K/47K board this path reads ~41% low. The EC718
 *     internal AIO divider is a low-impedance path (33 kOhm measured) that
 *     loads the 23.5 kOhm source. Root cause and board caveat:
 *     docs/demo_battery.md §9.
 *
 *   bypass - the same pin and the same 47K/47K branch, but the ADC's whole
 *     internal resistor network is skipped (LIOT_ADC_AIO_RESDIV_BYPASS), which is
 *     the mode meant for external dividers. Its analog full scale is only
 *     0-1.6 V, so on the current board the node (2.16 V) exceeds it: the tap reads
 *     1618 mV pinned at full scale, and the demo flags the reading as invalid
 *     instead of reporting a plausible-looking 3.2 V. It exists so a re-worked
 *     board (divider >= 3:1) can be compared against `aio` and `vbat` without a
 *     rebuild; both taps of the external node are sampled in the same cycle and
 *     printed together, so comparing them needs no switching at all.
 *
 * The compile switch HWDEMO_BATTERY_ADC_SRC (examples/L_CT4IT02_1698W/config)
 * only picks the power-on default; `AT+BATSRC=<vbat|aio|bypass>` switches it at
 * runtime so every path can be exercised without a rebuild (demo_battery_at.c).
 *
 * The same task also owns the charging state: USB VBUS (liot_usb hotplug) plus the
 * filtered percentage drive idle/charging/full in battery_core.h, and every
 * sample publishes one demo_bat_status_t snapshot under a critical section. The
 * optional LVGL screen and the AT+CHG command read only that snapshot, so there
 * is exactly one ADC owner, one EMA and one state machine in the image.
 *
 * This file is the glue layer only: it owns the GPIO/ADC/USB/RTOS calls and the log
 * output. Every numeric decision (divider ratio, OCV curve, percentage, EMA,
 * window warnings, source parsing, charging rules) lives in battery_core.h,
 * which is host-testable without any liot_* header (see test/).
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 2.0
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "liot_adc.h"
#include "liot_gpio2.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_usb.h"

#include "pinmap.h"

/*
 * ETA40543 STAT/STDBY are open-drain with no external pull-up on this board.
 * liot_gpio2.h has no pull option, so use the same basePkg pad helpers PWRKEY
 * uses. Symbols verified in components/basePkg/F9D_A/ap_lierda_app.elf
 * (2026-11-17): liot_getpaddr @0x008dd5bc, PAD_setPinPullConfig @0x008e5e24.
 */
extern int liot_getpaddr(int modempin);
extern void PAD_setPinPullConfig(unsigned int pad, unsigned int mode);

#include "battery_service.h"
#include "board_battery_service.h"
#include "battery_core.h"

#define DEMO_LOG_PREFIX                 "[bat_adc]"

/*
 * Power-on default of the runtime-selected source. The project Makefile always
 * defines exactly one selector, so a build without any definition falls back to
 * the VBAT channel (the recommended wiring for this board).
 */
#if defined(HWDEMO_BATTERY_ADC_SRC_AIO)
#define DEMO_BAT_SOURCE_DEFAULT         DEMO_BAT_SOURCE_AIO
#else
#define DEMO_BAT_SOURCE_DEFAULT         DEMO_BAT_SOURCE_VBAT
#endif

/* Wait for the rest of the demo tasks and the power rails before touching the ADC. */
#define DEMO_BOOT_DELAY_MS              (3000U)

/*
 * RC settling (aio source only): tau = (R128 || R129) * C119 = 23.5K * 0.1uF
 * ~= 2.35 ms. 20 ms is more than 8 tau, which is far inside the 1% band.
 */
#define DEMO_SETTLE_DELAY_MS            (20U)

/* C119 discharges through R129 (47K) when the branch opens: tau ~= 4.7 ms. */
#define DEMO_OFF_SETTLE_DELAY_MS        (20U)

#define DEMO_SAMPLE_COUNT               (8U)
#define DEMO_SAMPLE_GAP_MS              (2U)
#define DEMO_BASELINE_SAMPLE_COUNT      (2U)

#define DEMO_MEASURE_PERIOD_MS          (3000U)
/* The status pins run independently of the ADC period: 500 ms poll + two-sample
 * debounce, so a plug change is tracked within about 1 s. */
#define DEMO_CHG_POLL_MS                (500U)

/* Current source; the AT task writes it, the sampling task reads it per cycle. */
static volatile demo_bat_source_e g_demo_bat_source = DEMO_BAT_SOURCE_DEFAULT;
/* Source used by the previous cycle, to detect an AT switch between cycles. */
static demo_bat_source_e g_demo_bat_last_source = DEMO_BAT_SOURCE_DEFAULT;

/* true  -> control the switch through Liot_SetPinLevel(module pin)
 * false -> fall back to Liot_GpioSetLevel(gpio) when the pin map rejects the pin */
static bool g_demo_bat_use_direct_pin;
/* The switch is initialized lazily: a vbat-only run never touches module pin 25. */
static bool g_demo_bat_switch_ready;

/* Domain constants: divider ratio, OCV curve, voltage window, warning thresholds. */
static demo_bat_config_t g_demo_bat_cfg;

/* Smoothed battery voltage, -1 while no valid sample has been taken yet. */
static int g_demo_bat_ema_mv = -1;

/* Charging state machine and the exported snapshot: the AT task writes overrides,
 * the sampling task publishes, the UI only reads. */
static demo_bat_chg_ctx_t g_demo_bat_chg;
static demo_bat_status_t g_demo_bat_status = { .mv = -1 };
static volatile bool g_demo_bat_usb_present;
static volatile int g_demo_bat_override_state = -1;
static volatile int g_demo_bat_override_percent = -1;
static volatile uint32_t g_demo_bat_override_until;
static uint32_t g_demo_bat_last_tick;
static bool g_demo_bat_chg_logged;

/* Real status pins: used only when init succeeds; on failure fall back to
 * USB/percentage inference. */
static bool g_demo_bat_chg_pins_ready;
static demo_bat_chg_pin_filter_t g_demo_bat_chg_pin_filter;
static int g_demo_bat_chrg_active = -1;
static int g_demo_bat_stdby_active = -1;
static demo_bat_chg_source_e g_demo_bat_chg_source = DEMO_BAT_CHG_SRC_NONE;

/* A bench override expires after 10 minutes by default, so one AT set does not pin
 * the state forever. */
#define DEMO_BAT_OVERRIDE_TTL_MS        (10u * 60u * 1000u)

demo_bat_source_e demo_bat_source_get(void)
{
    return g_demo_bat_source;
}

void demo_bat_source_set(demo_bat_source_e source)
{
    if (demo_bat_source_is_valid((int)source))
    {
        g_demo_bat_source = source;
    }
}

static int32_t demo_bat_expect_gpio_ok(liot_gpioerr_e ret, const char *step)
{
    if (ret != L_GPIO_ERR_SUCCESS)
    {
        liot_trace("%s %s failed: %ld\n", DEMO_LOG_PREFIX, step, (long)ret);
        return (int32_t)ret;
    }

    return 0;
}

/**
 * @brief Initialize the sampling switch once, on the first aio measurement.
 *
 * Lazy so that a VBAT-only run never touches module pin 25 (a board without the
 * divider branch keeps working until someone asks for the aio source).
 */
static int32_t demo_bat_switch_ensure_ready(void)
{
    liot_gpioerr_e err;

    if (g_demo_bat_switch_ready)
    {
        return 0;
    }

    /*
     * Module pin 25 -> pad 51 -> L_GPIO_26. Use the module pin number everywhere:
     * Liot_SetPinFunc()/Liot_SetPinLevel() resolve module pin -> pad internally.
     * Note this is NOT L_GPIO_25, which drives AON_3V3 on this board (2026-12-22 correction).
     */
    err = Liot_SetPinFunc(BAT_ADC_EN_MODULE_PIN, BAT_ADC_EN_FUNC);
    if (err != L_GPIO_ERR_SUCCESS)
    {
        /* Not fatal: the pad may already be muxed to GPIO by iodriver.ini. */
        liot_trace("%s pinmux module pin %d failed: %ld (continue)\n",
                   DEMO_LOG_PREFIX,
                   BAT_ADC_EN_MODULE_PIN,
                   (long)err);
    }

    err = Liot_GpioInitDirect(BAT_ADC_EN_MODULE_PIN, L_IO_OUTPUT, L_IO_LOW, NULL);
    if (err == L_GPIO_ERR_SUCCESS)
    {
        g_demo_bat_use_direct_pin = true;
        liot_trace("%s switch ready module pin %d (pad %d, gpio %d), idle low\n",
                   DEMO_LOG_PREFIX,
                   BAT_ADC_EN_MODULE_PIN,
                   BAT_ADC_EN_PAD,
                   (int)BAT_ADC_EN_GPIO);
    }
    else
    {
        liot_trace("%s direct gpio init on module pin %d failed: %ld, fallback gpio %d\n",
                   DEMO_LOG_PREFIX,
                   BAT_ADC_EN_MODULE_PIN,
                   (long)err,
                   (int)BAT_ADC_EN_GPIO);

        err = Liot_GpioInit(BAT_ADC_EN_GPIO, L_IO_OUTPUT, L_IO_LOW, NULL);
        if (err != L_GPIO_ERR_SUCCESS)
        {
            liot_trace("%s switch init failed: %ld\n", DEMO_LOG_PREFIX, (long)err);
            return (int32_t)err;
        }
        g_demo_bat_use_direct_pin = false;
    }

    g_demo_bat_switch_ready = true;
    return 0;
}

static int32_t demo_bat_switch_set(liot_gpiolvl_e level)
{
    int32_t ret = demo_bat_switch_ensure_ready();

    if (ret != 0)
    {
        return ret;
    }

    if (g_demo_bat_use_direct_pin)
    {
        return demo_bat_expect_gpio_ok(Liot_SetPinLevel(BAT_ADC_EN_MODULE_PIN, level),
                                       (level == L_IO_HIGH) ? "switch on" : "switch off");
    }

    return demo_bat_expect_gpio_ok(Liot_GpioSetLevel(BAT_ADC_EN_GPIO, level),
                                   (level == L_IO_HIGH) ? "switch on" : "switch off");
}

/**
 * @brief Set up the power rails and, for the aio default, the sampling switch.
 */
static int32_t demo_bat_hw_init(void)
{
    int32_t ret;

    ret = demo_bat_expect_gpio_ok(Liot_AonPowerCtl(true), "Liot_AonPowerCtl");
    if (ret != 0)
    {
        return ret;
    }

    ret = demo_bat_expect_gpio_ok(Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V), "Liot_SetVoltage");
    if (ret != 0)
    {
        return ret;
    }

    if (demo_bat_source_uses_switch(demo_bat_source_get()))
    {
        ret = demo_bat_switch_set(L_IO_LOW);
        if (ret != 0)
        {
            return ret;
        }
    }
    else
    {
        /* Internal VBAT channel: nothing to switch, the chip owns the divider. */
        liot_trace("%s vbat channel ready (internal 6/32, no switch)\n", DEMO_LOG_PREFIX);
    }

    return 0;
}

/**
 * @brief Average several ADC conversions on one channel.
 *
 * Both readers return the calibrated value divided by 1000, i.e. mV: for the AIO
 * channels that is the pin voltage after the selected internal divider, and for
 * the VBAT channel the driver has already restored the 6/32 ratio, so it is the
 * battery voltage directly.
 *
 * @param[in]  channel   Channel to read (AIO1 or VBAT)
 * @param[in]  count     Number of conversions to average (>= 1)
 * @param[out] avg_mv    Average voltage in mV (may be NULL)
 * @param[out] min_mv    Minimum sample in mV (may be NULL)
 * @param[out] max_mv    Maximum sample in mV (may be NULL)
 * @param[out] ok_count  Successful conversion count (may be NULL)
 *
 * @return LIOT_ADC_SUCCESS when at least one conversion succeeded
 */
static liot_adc_errcode_e demo_bat_adc_read_avg(liot_adc_chan_id_e channel,
                                                uint32_t count,
                                                int *avg_mv,
                                                int *min_mv,
                                                int *max_mv,
                                                int *ok_count)
{
    liot_adc_errcode_e ret = LIOT_ADC_SUCCESS;
    liot_adc_errcode_e last_ret = LIOT_ADC_GET_VALUE_ERROR;
    int local_min = 0;
    int local_max = 0;
    int local_ok = 0;
    int32_t sum = 0;
    uint32_t i;

    if (count == 0U)
    {
        count = 1U;
    }

    for (i = 0U; i < count; ++i)
    {
        int sample_mv = 0;

        ret = liot_adc_get_volt(channel, &sample_mv);
        last_ret = ret;

        if (ret == LIOT_ADC_SUCCESS)
        {
            if (local_ok == 0)
            {
                local_min = sample_mv;
                local_max = sample_mv;
            }
            else
            {
                if (sample_mv < local_min)
                {
                    local_min = sample_mv;
                }

                if (sample_mv > local_max)
                {
                    local_max = sample_mv;
                }
            }

            sum += sample_mv;
            ++local_ok;
        }

        if ((i + 1U) < count)
        {
            liot_rtos_task_sleep_ms(DEMO_SAMPLE_GAP_MS);
        }
    }

    if (avg_mv != NULL)
    {
        *avg_mv = (local_ok > 0) ? (int)(sum / local_ok) : 0;
    }

    if (min_mv != NULL)
    {
        *min_mv = local_min;
    }

    if (max_mv != NULL)
    {
        *max_mv = local_max;
    }

    if (ok_count != NULL)
    {
        *ok_count = local_ok;
    }

    return (local_ok > 0) ? LIOT_ADC_SUCCESS : last_ret;
}

/**
 * @brief Average several conversions of one AIO tap (explicit internal attenuator).
 *
 * The AIO pin can be read through two kinds of internal networks: the resistive
 * divider taps (0-3.3 V range, but a low-impedance path that loads the source) and
 * BYPASS (the network is skipped entirely, 0-1.6 V, meant for external dividers).
 * This helper takes the tap explicitly so both can be sampled in the same cycle.
 */
static liot_adc_errcode_e demo_bat_adc_read_tap(liot_adc_chan_id_e channel,
                                                liot_adc_resdiv_e resdiv,
                                                uint32_t count,
                                                int *avg_mv,
                                                int *min_mv,
                                                int *max_mv,
                                                int *ok_count)
{
    liot_adc_errcode_e ret = LIOT_ADC_SUCCESS;
    liot_adc_errcode_e last_ret = LIOT_ADC_GET_VALUE_ERROR;
    int local_min = 0;
    int local_max = 0;
    int local_ok = 0;
    int32_t sum = 0;
    uint32_t i;

    if (count == 0U)
    {
        count = 1U;
    }

    for (i = 0U; i < count; ++i)
    {
        int sample_mv = 0;

        ret = liot_adc_get_volt_raw(channel, resdiv, &sample_mv);
        last_ret = ret;

        if (ret == LIOT_ADC_SUCCESS)
        {
            if (local_ok == 0)
            {
                local_min = sample_mv;
                local_max = sample_mv;
            }
            else
            {
                if (sample_mv < local_min)
                {
                    local_min = sample_mv;
                }

                if (sample_mv > local_max)
                {
                    local_max = sample_mv;
                }
            }

            sum += sample_mv;
            ++local_ok;
        }

        if ((i + 1U) < count)
        {
            liot_rtos_task_sleep_ms(DEMO_SAMPLE_GAP_MS);
        }
    }

    if (avg_mv != NULL)
    {
        *avg_mv = (local_ok > 0) ? (int)(sum / local_ok) : 0;
    }

    if (min_mv != NULL)
    {
        *min_mv = local_min;
    }

    if (max_mv != NULL)
    {
        *max_mv = local_max;
    }

    if (ok_count != NULL)
    {
        *ok_count = local_ok;
    }

    return (local_ok > 0) ? LIOT_ADC_SUCCESS : last_ret;
}

/**
 * @brief Report one measurement.
 *
 * EC718 constraint: liot_trace takes at most 4 dynamic arguments per call. The
 * vbat source prints its own extra lines instead of the baseline/tap cross-check
 * of the external sources, so both keep the historical field order.
 */
static void demo_bat_report(demo_bat_source_e source,
                            int vbat_mv,
                            int vbat_filtered_mv,
                            int vadc_mv,
                            int sample_min_mv,
                            int sample_max_mv,
                            int baseline_mv,
                            int aio_mv,
                            int bypass_mv,
                            int percent,
                            int adc_ret,
                            int peer_ret)
{
    liot_trace("%s vbat=%dmV filtered=%dmV pct=%d%%\n",
               DEMO_LOG_PREFIX,
               vbat_mv,
               vbat_filtered_mv,
               percent);
    liot_trace("%s level=%s vadc=%dmV\n",
               DEMO_LOG_PREFIX,
               demo_bat_level_name(percent),
               vadc_mv);

    if (demo_bat_source_uses_switch(source))
    {
        liot_trace("%s spread=[%d,%d]mV baseline=%dmV\n",
                   DEMO_LOG_PREFIX,
                   sample_min_mv,
                   sample_max_mv,
                   baseline_mv);
        /* Both taps of the same node in one cycle: the whole point of having
         * aio and bypass side by side is comparing them without changing the source. */
        liot_trace("%s taps aio=%dmV bypass=%dmV\n",
                   DEMO_LOG_PREFIX,
                   aio_mv,
                   bypass_mv);
        liot_trace("%s ret=%d peer_ret=%d\n",
                   DEMO_LOG_PREFIX,
                   adc_ret,
                   peer_ret);
    }
    else
    {
        liot_trace("%s spread=[%d,%d]mV source=vbat_ch\n",
                   DEMO_LOG_PREFIX,
                   sample_min_mv,
                   sample_max_mv);
        liot_trace("%s ret=%d window=%d-%dmV\n",
                   DEMO_LOG_PREFIX,
                   adc_ret,
                   g_demo_bat_cfg.vbat_min_mv,
                   g_demo_bat_cfg.vbat_max_mv);
    }
}

/**
 * @brief Warn when the reading leaves the expected window (and, for aio, when the
 *        sampling switch leaks).
 */
static void demo_bat_warn(demo_bat_source_e source, int vbat_mv, int baseline_mv)
{
    int ratio = 0;

    if (demo_bat_is_over_max(&g_demo_bat_cfg, vbat_mv))
    {
        liot_trace("%s warning: vbat=%dmV above %dmV\n",
                   DEMO_LOG_PREFIX,
                   vbat_mv,
                   g_demo_bat_cfg.vbat_max_mv);
        if (demo_bat_source_needs_divider(source))
        {
            liot_trace("%s check divider ratio %d/%d\n",
                       DEMO_LOG_PREFIX,
                       g_demo_bat_cfg.divider_num,
                       g_demo_bat_cfg.divider_den);
        }
        else
        {
            liot_trace("%s check supply wiring (VBAT channel, 2.2-4.8V)\n", DEMO_LOG_PREFIX);
        }
    }
    else if (demo_bat_is_under_min(&g_demo_bat_cfg, vbat_mv))
    {
        liot_trace("%s warning: vbat=%dmV below %dmV, battery likely empty or disconnected\n",
                   DEMO_LOG_PREFIX,
                   vbat_mv,
                   g_demo_bat_cfg.vbat_min_mv);
    }

    if (demo_bat_source_uses_switch(source) &&
        demo_bat_leak_detected(baseline_mv, vbat_mv, g_demo_bat_cfg.leak_warn_percent, &ratio))
    {
        liot_trace("%s warning: baseline=%dmV is %d%% of vbat\n",
                   DEMO_LOG_PREFIX,
                   baseline_mv,
                   ratio);
        liot_trace("%s sampling switch may not open (leakage)\n", DEMO_LOG_PREFIX);
    }
}

/* =========================================================================
 * Charging state: USB VBUS (real input) + filtered percentage
 * ========================================================================= */

/** The hotplug callback only records the VBUS state; the state machine runs in the
 *  sampling task, so no decision is made in interrupt context. */
static int demo_bat_usb_hotplug_cb(liot_usb_hotplug_e state, void *ctx)
{
    (void)ctx;
    g_demo_bat_usb_present = (state == LIOT_USB_HOTPLUG_IN);
    return 0;
}

/**
 * @brief Open the USB driver and read the initial VBUS state (fallback only, when
 *        the status pins are unavailable).
 *
 * The charging state normally comes from the ETA40543 STAT/STDBY pins; this function
 * is not called on the normal path, because USB doubles as the AT/log port and
 * enabling it directly was measured to block the service task and trip the watchdog.
 * If the driver fails to open, only a warning is logged; CHARGING is never faked.
 */
static void demo_bat_usb_init(void)
{
    liot_usb_errcode_e ret = LIOT_USB_SUCCESS;

    /*
     * Do not enable unconditionally: USB doubles as the AT/log port and a repeated
     * enable blocks and trips the watchdog. When it is already enabled, only bind
     * the callback/read the state; open it only when it really is disabled.
     */
    if (!liot_usb_drv_is_enabled())
    {
        ret = liot_usb_drv_enable();
    }

    if (ret != LIOT_USB_SUCCESS)
    {
        liot_trace("%s usb enable failed ret=%d\n", DEMO_LOG_PREFIX, (int)ret);
    }

    (void)liot_usb_bind_hotplug_cb(demo_bat_usb_hotplug_cb);
    g_demo_bat_usb_present = (liot_usb_get_hotplug_state() == LIOT_USB_HOTPLUG_IN);
    liot_trace("%s usb=%d enabled=%d\n",
               DEMO_LOG_PREFIX,
               g_demo_bat_usb_present ? 1 : 0,
               liot_usb_drv_is_enabled() ? 1 : 0);
}

static bool demo_bat_chg_pad_is_valid(int pad)
{
    return (pad >= 0) && (pad != 0xff) && (pad <= 72);
}

/**
 * @brief Initialize the two open-drain ETA40543 status pins (PIN54/PIN80).
 *
 * Same steps as the EC718 battery port used by ui-watch: mux to GPIO -> input ->
 * enable the internal pull-up per pad. There is no external pull-up on the board and
 * a floating level must never be taken for a charging state, so any failing step
 * returns false and lets the service use the fallback inference.
 */
static bool demo_bat_chg_pins_init(void)
{
    int chrg_pad;
    int stdby_pad;

    if ((Liot_SetPinFunc(DEMO_BAT_CHG_CHRG_PIN, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS) ||
        (Liot_SetPinFunc(DEMO_BAT_CHG_STDBY_PIN, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS))
    {
        liot_trace("%s chg pins mux failed (%d/%d)\n",
                   DEMO_LOG_PREFIX, DEMO_BAT_CHG_CHRG_PIN, DEMO_BAT_CHG_STDBY_PIN);
        return false;
    }
    if ((Liot_GpioInitDirect(DEMO_BAT_CHG_CHRG_PIN, L_IO_INPUT, L_IO_LOW, NULL) !=
         L_GPIO_ERR_SUCCESS) ||
        (Liot_GpioInitDirect(DEMO_BAT_CHG_STDBY_PIN, L_IO_INPUT, L_IO_LOW, NULL) !=
         L_GPIO_ERR_SUCCESS))
    {
        liot_trace("%s chg pins input init failed (%d/%d)\n",
                   DEMO_LOG_PREFIX, DEMO_BAT_CHG_CHRG_PIN, DEMO_BAT_CHG_STDBY_PIN);
        return false;
    }

    chrg_pad = liot_getpaddr(DEMO_BAT_CHG_CHRG_PIN);
    stdby_pad = liot_getpaddr(DEMO_BAT_CHG_STDBY_PIN);
    if (!demo_bat_chg_pad_is_valid(chrg_pad) || !demo_bat_chg_pad_is_valid(stdby_pad))
    {
        liot_trace("%s chg pins pad lookup failed (pad=%d/%d)\n",
                   DEMO_LOG_PREFIX, chrg_pad, stdby_pad);
        return false;
    }

    PAD_setPinPullConfig((unsigned int)chrg_pad, DEMO_BAT_CHG_PIN_PULL_UP);
    PAD_setPinPullConfig((unsigned int)stdby_pad, DEMO_BAT_CHG_PIN_PULL_UP);
    liot_trace("%s chg pins ready chrg=%d/pad=%d\n",
               DEMO_LOG_PREFIX,
               DEMO_BAT_CHG_CHRG_PIN,
               chrg_pad);
    liot_trace("%s chg pins ready stdby=%d/pad=%d pullup=1\n",
               DEMO_LOG_PREFIX,
               DEMO_BAT_CHG_STDBY_PIN,
               stdby_pad);
    return true;
}

/** Read both status pins and advance the two-sample debounce; the result is written
 *  back into the state machine context. */
static void demo_bat_chg_poll_pins(void)
{
    liot_gpiolvl_e chrg_level = Liot_GetPinLevel(DEMO_BAT_CHG_CHRG_PIN);
    liot_gpiolvl_e stdby_level = Liot_GetPinLevel(DEMO_BAT_CHG_STDBY_PIN);
    bool chrg_active = (chrg_level == L_IO_LOW);
    bool stdby_active = (stdby_level == L_IO_LOW);
    demo_bat_chg_state_e raw;
    demo_bat_chg_state_e stable;

    g_demo_bat_chrg_active = chrg_active ? 1 : 0;
    g_demo_bat_stdby_active = stdby_active ? 1 : 0;

    raw = demo_bat_chg_from_pins(chrg_active, stdby_active);
    stable = demo_bat_chg_pin_filter_step(&g_demo_bat_chg_pin_filter, raw);
    demo_bat_chg_set_pin_state(&g_demo_bat_chg, stable);
}

/** Advance the charging state and publish a snapshot; log only when the state or
 *  origin changes. */
static void demo_bat_publish_status(int mv, int percent)
{
    demo_bat_status_t next;
    uint32_t now;
    uint32_t dt;
    demo_bat_chg_state_e previous;
    demo_bat_chg_source_e previous_source;

    now = liot_rtos_get_system_tick();
    dt = (g_demo_bat_last_tick == 0u) ? DEMO_MEASURE_PERIOD_MS
                                      : (now - g_demo_bat_last_tick);
    g_demo_bat_last_tick = now;

    previous = g_demo_bat_chg.state;
    previous_source = g_demo_bat_chg_source;

    if (g_demo_bat_chg_pins_ready)
    {
        demo_bat_chg_poll_pins();
        g_demo_bat_chg_source = DEMO_BAT_CHG_SRC_PIN;
    }
    else
    {
        demo_bat_chg_update(&g_demo_bat_chg, g_demo_bat_usb_present, percent, dt);
        g_demo_bat_chg_source = DEMO_BAT_CHG_SRC_INFER;
    }

    next.mv = mv;
    next.percent = percent;
    next.chg = g_demo_bat_chg.state;
    next.chg_source = g_demo_bat_chg_source;
    next.chrg_active = g_demo_bat_chg_pins_ready ? g_demo_bat_chrg_active : -1;
    next.stdby_active = g_demo_bat_chg_pins_ready ? g_demo_bat_stdby_active : -1;
    next.usb_present = g_demo_bat_usb_present;
    next.override_active = false;
    next.seq = g_demo_bat_status.seq + 1u;

    liot_rtos_enter_critical();
    g_demo_bat_status = next;
    liot_rtos_exit_critical();

    if (!g_demo_bat_chg_logged || (previous != g_demo_bat_chg.state) ||
        (previous_source != g_demo_bat_chg_source))
    {
        g_demo_bat_chg_logged = true;
        if (g_demo_bat_chg_source == DEMO_BAT_CHG_SRC_PIN)
        {
            liot_trace("%s chg=%s src=pin\n",
                       DEMO_LOG_PREFIX,
                       demo_bat_chg_name(g_demo_bat_chg.state));
        }
        else
        {
            liot_trace("%s chg=%s src=%s usb=%d\n",
                       DEMO_LOG_PREFIX,
                       demo_bat_chg_name(g_demo_bat_chg.state),
                       demo_bat_chg_source_name(g_demo_bat_chg_source),
                       g_demo_bat_usb_present ? 1 : 0);
        }
        if (g_demo_bat_chg_pins_ready)
        {
            liot_trace("%s chrg=%d stdby=%d\n",
                       DEMO_LOG_PREFIX,
                       g_demo_bat_chrg_active,
                       g_demo_bat_stdby_active);
        }
    }
}

void demo_battery_get_status(demo_bat_status_t *out)
{
    if (out == NULL)
    {
        return;
    }

    liot_rtos_enter_critical();
    *out = g_demo_bat_status;

    if (g_demo_bat_override_state >= 0)
    {
        uint32_t now = liot_rtos_get_system_tick();
        bool expired = (g_demo_bat_override_until != 0u) &&
                       ((int32_t)(now - g_demo_bat_override_until) >= 0);

        if (expired)
        {
            g_demo_bat_override_state = -1;
            g_demo_bat_override_percent = -1;
            g_demo_bat_override_until = 0u;
        }
        else
        {
            out->chg = (demo_bat_chg_state_e)g_demo_bat_override_state;
            out->chg_source = DEMO_BAT_CHG_SRC_OVERRIDE;
            if (g_demo_bat_override_percent >= 0)
            {
                out->percent = g_demo_bat_override_percent;
            }
            out->override_active = true;
        }
    }
    liot_rtos_exit_critical();
}

void demo_battery_override_chg(demo_bat_chg_state_e state, int percent)
{
    if (!demo_bat_chg_state_is_valid((int)state))
    {
        return;
    }
    if (percent < -1)
    {
        percent = -1;
    }
    else if (percent > 100)
    {
        percent = 100;
    }

    liot_rtos_enter_critical();
    g_demo_bat_override_state = (int)state;
    g_demo_bat_override_percent = percent;
    g_demo_bat_override_until = liot_rtos_get_system_tick() + DEMO_BAT_OVERRIDE_TTL_MS;
    liot_rtos_exit_critical();
}

void demo_battery_override_clear(void)
{
    liot_rtos_enter_critical();
    g_demo_bat_override_state = -1;
    g_demo_bat_override_percent = -1;
    g_demo_bat_override_until = 0u;
    liot_rtos_exit_critical();
}

/** @brief Sample the chip-internal VBAT channel: the value is Vbat already. */
static void demo_bat_measure_vbat(demo_bat_source_e source)
{
    liot_adc_errcode_e adc_ret;
    int vbat_mv = 0;
    int sample_min_mv = 0;
    int sample_max_mv = 0;
    int ok_count = 0;
    int percent;

    adc_ret = demo_bat_adc_read_avg(LIOT_ADC_VBAT_CHANNEL,
                                    DEMO_SAMPLE_COUNT,
                                    &vbat_mv,
                                    &sample_min_mv,
                                    &sample_max_mv,
                                    &ok_count);
    if ((adc_ret != LIOT_ADC_SUCCESS) || (ok_count == 0))
    {
        liot_trace("%s sample failed ret=%d ok=%d\n",
                   DEMO_LOG_PREFIX,
                   (int)adc_ret,
                   ok_count);
        return;
    }

    percent = demo_bat_percent_from_mv(&g_demo_bat_cfg, vbat_mv);
    g_demo_bat_ema_mv = demo_bat_ema_apply(g_demo_bat_ema_mv,
                                           vbat_mv,
                                           g_demo_bat_cfg.ema_weight_percent);

    demo_bat_report(source, vbat_mv, g_demo_bat_ema_mv, vbat_mv,
                    sample_min_mv, sample_max_mv, 0, 0, 0, percent, (int)adc_ret, 0);
    demo_bat_warn(source, vbat_mv, 0);

    /* Use the filtered percentage for the state, so the screen digits do not jump
     * with a single sample. */
    demo_bat_publish_status(g_demo_bat_ema_mv,
                            demo_bat_percent_from_mv(&g_demo_bat_cfg, g_demo_bat_ema_mv));
}

/**
 * @brief Sample an external source: baseline with the branch open, enable, settle,
 *        read the selected tap plus the other tap of the same node, then reopen.
 *
 * `aio` and `bypass` share the board circuit and differ only in the internal
 * attenuator, so one implementation serves both: the source picks which tap drives
 * vbat/pct, and the other tap is read in the same cycle for comparison.
 */
static void demo_bat_measure_external(demo_bat_source_e source)
{
    liot_adc_errcode_e adc_ret;
    liot_adc_errcode_e peer_ret;
    demo_bat_source_e peer = demo_bat_source_peer_tap(source);
    liot_adc_resdiv_e primary_div = demo_bat_source_uses_bypass(source)
                                        ? LIOT_ADC_AIO_RESDIV_BYPASS
                                        : LIOT_ADC_AIO_RESDIV_RATIO_1;
    liot_adc_resdiv_e peer_div = demo_bat_source_uses_bypass(peer)
                                     ? LIOT_ADC_AIO_RESDIV_BYPASS
                                     : LIOT_ADC_AIO_RESDIV_RATIO_1;
    int baseline_mv = 0;
    int vadc_mv = 0;
    int sample_min_mv = 0;
    int sample_max_mv = 0;
    int ok_count = 0;
    int aio_mv = 0;
    int bypass_mv = 0;
    int peer_mv = 0;
    int vbat_mv;
    int percent;
    int32_t switch_ret;

    /* 1. Baseline with the branch open: proves the PMOS really disconnects. */
    switch_ret = demo_bat_switch_set(L_IO_LOW);
    if (switch_ret != 0)
    {
        liot_trace("%s sampling switch unavailable, external source skipped\n", DEMO_LOG_PREFIX);
        return;
    }

    liot_rtos_task_sleep_ms(DEMO_OFF_SETTLE_DELAY_MS);
    (void)demo_bat_adc_read_tap(BAT_ADC_IN_CHANNEL,
                                primary_div,
                                DEMO_BASELINE_SAMPLE_COUNT,
                                &baseline_mv,
                                NULL,
                                NULL,
                                NULL);

    /* 2. Close the divider branch and let the RC node settle. */
    switch_ret = demo_bat_switch_set(L_IO_HIGH);
    if (switch_ret != 0)
    {
        return;
    }

    liot_rtos_task_sleep_ms(DEMO_SETTLE_DELAY_MS);

    adc_ret = demo_bat_adc_read_tap(BAT_ADC_IN_CHANNEL,
                                    primary_div,
                                    DEMO_SAMPLE_COUNT,
                                    &vadc_mv,
                                    &sample_min_mv,
                                    &sample_max_mv,
                                    &ok_count);

    /* 3. Same node, other attenuator. Changing the tap re-loads the node, so let
     *    C119 settle again before sampling (tau ~= 2.35 ms, 20 ms is ample). */
    liot_rtos_task_sleep_ms(DEMO_SETTLE_DELAY_MS);
    peer_ret = demo_bat_adc_read_tap(BAT_ADC_IN_CHANNEL,
                                     peer_div,
                                     DEMO_BASELINE_SAMPLE_COUNT,
                                     &peer_mv,
                                     NULL,
                                     NULL,
                                     NULL);

    /* 4. Always reopen the branch: no static divider current while idle. */
    (void)demo_bat_switch_set(L_IO_LOW);

    if ((adc_ret != LIOT_ADC_SUCCESS) || (ok_count == 0))
    {
        liot_trace("%s sample failed ret=%d ok=%d baseline=%dmV\n",
                   DEMO_LOG_PREFIX,
                   (int)adc_ret,
                   ok_count,
                   baseline_mv);
        return;
    }

    if (demo_bat_source_uses_bypass(source))
    {
        bypass_mv = vadc_mv;
        aio_mv = peer_mv;
    }
    else
    {
        aio_mv = vadc_mv;
        bypass_mv = peer_mv;
    }

    vbat_mv = demo_bat_vbat_from_vadc(&g_demo_bat_cfg, vadc_mv);
    percent = demo_bat_percent_from_mv(&g_demo_bat_cfg, vbat_mv);
    g_demo_bat_ema_mv = demo_bat_ema_apply(g_demo_bat_ema_mv,
                                           vbat_mv,
                                           g_demo_bat_cfg.ema_weight_percent);

    demo_bat_report(source, vbat_mv, g_demo_bat_ema_mv, vadc_mv,
                    sample_min_mv, sample_max_mv, baseline_mv, aio_mv, bypass_mv,
                    percent, (int)adc_ret, (int)peer_ret);
    demo_bat_warn(source, vbat_mv, baseline_mv);

    /* A pin voltage pinned at the tap's full scale is a clamp, not a measurement. */
    if (demo_bat_source_uses_bypass(source) && demo_bat_tap_clamped(vadc_mv))
    {
        liot_trace("%s warning: bypass tap=%dmV at %dmV full scale\n",
                   DEMO_LOG_PREFIX,
                   vadc_mv,
                   DEMO_BAT_BYPASS_FULL_SCALE_MV);
        liot_trace("%s reading invalid: external divider must keep pin <=1600mV\n",
                   DEMO_LOG_PREFIX);
    }

    /* Cross-check the configured divider against the chip-internal VBAT channel:
     * on a 3:1 board bypass*3 must equal vbat_ch within a few tens of mV; a 2:1
     * board (or a stale -D) shows up as a large delta instead. */
    if (demo_bat_source_uses_bypass(source))
    {
        int ch_vbat_mv = 0;

        if (demo_bat_adc_read_avg(LIOT_ADC_VBAT_CHANNEL, DEMO_BASELINE_SAMPLE_COUNT,
                                  &ch_vbat_mv, NULL, NULL, NULL) == LIOT_ADC_SUCCESS)
        {
            liot_trace("%s crosscheck vbat_ch=%dmV bypass_div=%d delta=%dmV\n",
                       DEMO_LOG_PREFIX,
                       ch_vbat_mv,
                       g_demo_bat_cfg.divider_num,
                       vbat_mv - ch_vbat_mv);
        }
    }

    /* A bypass reading pinned at full scale is invalid: do not publish it to the
     * UI/AT. */
    if (!(demo_bat_source_uses_bypass(source) && demo_bat_tap_clamped(vadc_mv)))
    {
        demo_bat_publish_status(g_demo_bat_ema_mv,
                                demo_bat_percent_from_mv(&g_demo_bat_cfg, g_demo_bat_ema_mv));
    }
}

/**
 * @brief One measurement cycle.
 *
 * Re-reads the source each cycle so `AT+BATSRC` takes effect on the next block;
 * on a switch the EMA is reset (the two sources have different offsets) and an
 * open sampling branch is guaranteed when going back to the internal channel.
 */
static void demo_bat_measure_once(void)
{
    demo_bat_source_e source = demo_bat_source_get();

    if (source != g_demo_bat_last_source)
    {
        liot_trace("%s source switched: %s -> %s\n",
                   DEMO_LOG_PREFIX,
                   demo_bat_source_name(g_demo_bat_last_source),
                   demo_bat_source_name(source));
        g_demo_bat_ema_mv = -1;
        g_demo_bat_last_source = source;

        if (!demo_bat_source_uses_switch(source))
        {
            /* Leave the divider branch open; ignore failures on boards without it. */
            (void)demo_bat_switch_set(L_IO_LOW);
        }
    }

    if (demo_bat_source_uses_switch(source))
    {
        demo_bat_measure_external(source);
    }
    else
    {
        demo_bat_measure_vbat(source);
    }
}

/**
 * @brief Shared battery sampling and charging service thread.
 *
 * Initializes the rails (and the switch when the aio source is selected), registers
 * the AT command, then samples the current source every DEMO_MEASURE_PERIOD_MS.
 */
void board_battery_service_thread(void *argv)
{
    demo_bat_source_e source;
    int i;

    (void)argv;

    g_demo_bat_cfg = demo_bat_default_config();

    liot_rtos_task_sleep_ms(DEMO_BOOT_DELAY_MS);

    source = demo_bat_source_get();

    /* EC718 constraint: at most 4 dynamic arguments per liot_trace call. */
    liot_trace("%s demo start board=L_CT4IT02_1698W source=%s\n",
               DEMO_LOG_PREFIX,
               demo_bat_source_name(source));

    if (demo_bat_source_uses_switch(source))
    {
        liot_trace("%s en_pin=PIN%d en_pad=%d en_gpio=%d\n",
                   DEMO_LOG_PREFIX,
                   BAT_ADC_EN_MODULE_PIN,
                   BAT_ADC_EN_PAD,
                   (int)BAT_ADC_EN_GPIO);
        liot_trace("%s divider=%d/%d\n",
                   DEMO_LOG_PREFIX,
                   g_demo_bat_cfg.divider_num,
                   g_demo_bat_cfg.divider_den);
        /* Geometry check: with this ratio, does a full battery still fit BYPASS's 1.6 V? */
        liot_trace("%s pin@%dmV=%dmV bypass_limit=%dmV\n",
                   DEMO_LOG_PREFIX,
                   g_demo_bat_cfg.vbat_max_mv,
                   demo_bat_pin_from_vbat(&g_demo_bat_cfg, g_demo_bat_cfg.vbat_max_mv),
                   DEMO_BAT_BYPASS_FULL_SCALE_MV);
        if (!demo_bat_bypass_pin_ok(&g_demo_bat_cfg, g_demo_bat_cfg.vbat_max_mv))
        {
            int need_num = (g_demo_bat_cfg.vbat_max_mv + DEMO_BAT_BYPASS_FULL_SCALE_MV - 1)
                           / DEMO_BAT_BYPASS_FULL_SCALE_MV;
            liot_trace("%s warning: divider too small for bypass, need >= %d:1\n",
                       DEMO_LOG_PREFIX,
                       need_num);
        }
        liot_trace("%s adc_pin=PIN%d channel=%d curve=%d\n",
                   DEMO_LOG_PREFIX,
                   BAT_ADC_IN_MODULE_PIN,
                   (int)BAT_ADC_IN_CHANNEL,
                   g_demo_bat_cfg.curve_points);
    }
    else
    {
        liot_trace("%s channel=VBAT divider=6/32 window=%d-%dmV\n",
                   DEMO_LOG_PREFIX,
                   g_demo_bat_cfg.vbat_min_mv,
                   g_demo_bat_cfg.vbat_max_mv);
        liot_trace("%s curve=%d period=%dms\n",
                   DEMO_LOG_PREFIX,
                   g_demo_bat_cfg.curve_points,
                   DEMO_MEASURE_PERIOD_MS);
    }

    if (demo_bat_hw_init() != 0)
    {
        liot_trace("%s hardware init failed, demo stopped\n", DEMO_LOG_PREFIX);
        liot_rtos_task_delete(NULL);
        return;
    }

    demo_bat_chg_reset(&g_demo_bat_chg);
    demo_bat_chg_pin_filter_reset(&g_demo_bat_chg_pin_filter);
    /*
     * Real status pins first. Do not open the USB driver while they are usable: USB
     * doubles as the AT/log port, on some base packages liot_usb_drv_enable() blocks
     * and trips the watchdog, and VBUS inference is not needed here anyway. USB is
     * enabled as a fallback only when status-pin init fails.
     */
    g_demo_bat_chg_pins_ready = demo_bat_chg_pins_init();
    if (g_demo_bat_chg_pins_ready)
    {
        liot_trace("%s usb skipped (chg pins ready)\n", DEMO_LOG_PREFIX);
    }
    else
    {
        liot_trace("%s warning: chg pins unavailable, fallback to USB/percent\n",
                   DEMO_LOG_PREFIX);
        demo_bat_usb_init();
    }
    g_demo_bat_last_tick = liot_rtos_get_system_tick();

    while (1)
    {
        demo_bat_measure_once();
        /* The ADC still samples every 3 s; between two samples the status pins keep
         * polling every 500 ms, so a plug change or charge-complete transition does
         * not have to wait for the next ADC period. */
        for (i = 0; i < (int)(DEMO_MEASURE_PERIOD_MS / DEMO_CHG_POLL_MS); ++i)
        {
            liot_rtos_task_sleep_ms(DEMO_CHG_POLL_MS);
            if (g_demo_bat_chg_pins_ready)
            {
                demo_bat_publish_status(g_demo_bat_status.mv,
                                        g_demo_bat_status.percent);
            }
        }
    }
}
