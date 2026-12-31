/**
 * @file demo_sleep_periph.c
 * @brief Glue layer of the peripheral quiesce: one function per board peripheral.
 *
 * Order matters and is owned by demo_sleep_core.c (`demo_sleep_pwr_plan`): the
 * devices are powered down over their own bus first, and the main 3V3 rail is cut
 * last, so no transaction is in flight when the external 3.3 V load is disconnected.
 *
 * Board facts used here, all from this repository's own demos:
 *   - ES8375 codec on I2C port 0, fed by L_GPIO_27 + L_GPIO_25
 *     (demo_audio_es8375.c, demo_mp3/demo_mp3.c);
 *   - SC7A20H on I2C port 0, SDA 38 / SCL 39 (pinmap.h, sc7a20h_hal_cfg.c);
 *   - external flash on SPI1: MOSI pad 63, MISO pad 62, SCLK pad 49, CS pad
 *     64 = L_GPIO_12, all L_PIN_FUNC_1 while the bus is open, and the flash
 *     itself sits on the same 3.3 V rails (demo_extflash_mgr.c);
 *   - LCD backlight on PWM0 / module pin 100, panel reset module pin 78
 *     (demo_boot_splash/demo_boot_splash_panel.c, demo_lcd/demo_lcd.c);
 *   - battery divider switch on module pin 25 = pad 51 = L_GPIO_26,
 *     high = branch closed (sampling), low = branch open (no leakage) (pinmap.h);
 *   - 3.3 V enables, corrected by the user 2026-12-22 (supersedes the 2026-11-24
 *     mapping): the AON rail LDOAON33_EN is driven by L_GPIO_25 and the main rail
 *     LDO33_EN by L_GPIO_27. The rail step always lowers the AON rail; the main
 *     rail is only lowered when AT+SLPAON=1 asks for it - it stays high by default.
 *
 * NAMING NOTE: DEMO_SLEEP_AON3V3_CUT_DEFAULT, g_aon3v3_cut,
 * demo_sleep_periph_aon3v3_cut() and AT+SLPAON keep their historical names
 * because they are part of the AT contract, but they act on the MAIN 3V3 rail
 * (LDO33_EN / L_GPIO_27). Read them as "ldo33"; AON_3V3 is L_GPIO_25.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-10
 * @version 1.7
 */

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "liot_audio2.h"
#include "liot_adc.h"
#include "liot_external_flash.h"
#include "liot_gpio2.h"
#include "liot_i2c.h"
#include "liot_lcd.h"
#include "liot_os.h"

#include "board_display.h"
#include "liot_pwm.h"
#include "liot_spi.h"

#include "pinmap.h"

#include "demo_sleep_core.h"
#include "demo_sleep_log.h"
#include "demo_sleep_periph.h"
#include "demo_extflash_mgr.h"

#if DEMO_SLEEP_OFF_GSENSOR
#include "sc7a20h.h"

/** Board HAL of the accelerometer, defined in driver/src/sc7a20h/HAL/sc7a20h_hal_cfg.c */
extern const sc7a20h_hal_t g_sc7a20h_hal_liot;
#endif

/* =========================================================================
 * Configuration (overridable from the build command line, see the Makefile)
 *
 * 1 = switch that peripheral off before sleeping, 0 = leave it alone.
 *
 * The rail step is enabled by default: selecting bit 5 cuts the AON rail
 * (L_GPIO_25) that feeds the sensors, touch and the GNSS backup domain; the main
 * rail (L_GPIO_27) remains high unless the separate AT+SLPAON lever is enabled.
 * ========================================================================= */

#ifndef DEMO_SLEEP_OFF_AUDIO
#define DEMO_SLEEP_OFF_AUDIO 1
#endif

#ifndef DEMO_SLEEP_OFF_GSENSOR
#define DEMO_SLEEP_OFF_GSENSOR 1
#endif

#ifndef DEMO_SLEEP_OFF_EXTFLASH
#define DEMO_SLEEP_OFF_EXTFLASH 1
#endif

#ifndef DEMO_SLEEP_OFF_LCD
#define DEMO_SLEEP_OFF_LCD 1
#endif

#ifndef DEMO_SLEEP_OFF_BAT_ADC
#define DEMO_SLEEP_OFF_BAT_ADC 1
#endif

#ifndef DEMO_SLEEP_OFF_RAIL3V3
#define DEMO_SLEEP_OFF_RAIL3V3 1
#endif

/* LDO33_EN (L_GPIO_27) is the MAIN 3.3 V rail enable.
 * The name below keeps the historical "AON" spelling; see the note at the top.
 * DEMO_SLEEP_OFF_LDO33 only seeds the run-time lever, so AT+SLPAON=<0|1> can
 * flip the cut without a rebuild. */
#ifndef DEMO_SLEEP_OFF_LDO33
/* On by default since 2026-11-18. AT+SLPAON=0 still turns the cut off at run
 * time. The older 207/844 uA attribution predates the 2026-12-22 GPIO mapping
 * correction and must be re-measured per rail (see the user guide section 6). */
#define DEMO_SLEEP_OFF_LDO33 1
#endif

/* Compile-time default for the main 3V3 (L_GPIO_27) cut, still only ever performed as part
 * of the rail3v3 step. */
#if DEMO_SLEEP_OFF_RAIL3V3 && DEMO_SLEEP_OFF_LDO33
#define DEMO_SLEEP_AON3V3_CUT_DEFAULT 1
#else
#define DEMO_SLEEP_AON3V3_CUT_DEFAULT 0
#endif

/* Settling delays from demo_extflash_mgr.c (10 ms main rail, 20 ms AON rail). */
#define DEMO_SLEEP_LDO33_STABLE_MS  10u
#define DEMO_SLEEP_AON33_STABLE_MS  20u

/* Panel presence. CON300 has no DET pin and liot_lcd.h exposes only writes,
 * so the runtime probe can only notice a failed liot_lcd_init(). The C fallback
 * matches the Makefile default: a panel is fitted unless the board is built
 * with DEMO_SLEEP_LCD_PRESENT=0 or the probe says otherwise. */
#ifndef DEMO_SLEEP_LCD_PRESENT
#define DEMO_SLEEP_LCD_PRESENT 1
#endif

/* Board constants that no header exports */
#define DEMO_SLEEP_GSENSOR_I2C_PORT 0      /**< sc7a20h_hal_cfg.c: SC7A20H_I2C_PORT */
#define DEMO_SLEEP_BACKLIGHT_PIN 100       /**< demo_boot_splash_panel.c: .blk.pin */
#define DEMO_SLEEP_BACKLIGHT_PWM LIOT_PWM_0 /**< demo_boot_splash_panel.c: .blk.pwm_num */
#define DEMO_SLEEP_LCD_RST_PIN 78          /**< demo_boot_splash_panel.c: .rst.pin */
#define DEMO_SLEEP_AON33_GPIO L_GPIO_25      /**< LDOAON33_EN (AON_3V3), corrected 2026-12-22 */
#define DEMO_SLEEP_LDO3V3_GPIO L_GPIO_27     /**< LDO33_EN (main 3V3), corrected 2026-12-22 */
#define DEMO_SLEEP_GSENSOR_SDA_PIN SC7A20H_I2C_SDA_PIN   /**< pinmap.h: pad 38 */
#define DEMO_SLEEP_GSENSOR_SCL_PIN SC7A20H_I2C_SCL_PIN   /**< pinmap.h: pad 39 */
/* SPI1 pads, straight out of demo_extflash_mgr.c. They stay muxed to
 * the SPI controller after the flash driver deinits, so this file has to put
 * them back to a passive state before the 3.3 V rail is cut. */
#define DEMO_SLEEP_SPI1_PORT      LIOT_SPI_PORT1
#define DEMO_SLEEP_SPI1_MOSI_PAD  63
#define DEMO_SLEEP_SPI1_MISO_PAD  62
#define DEMO_SLEEP_SPI1_SCLK_PAD  49
#define DEMO_SLEEP_SPI1_CS_PAD    64
#define DEMO_SLEEP_SPI1_CS_GPIO   L_GPIO_12

#define DEMO_SLEEP_GSENSOR_SDA_FUNC SC7A20H_I2C1_SDA_FUNC
#define DEMO_SLEEP_GSENSOR_SCL_FUNC SC7A20H_I2C1_SCL_FUNC

/** Returned by a step that was compiled out; the mask never enables those bits */
#define DEMO_SLEEP_PWR_RC_NOT_BUILT (-2)

/** Mask built from the compile-time switches above (constant expression).
 *  A board without a panel never asks for the LCD step by default. */
#define DEMO_SLEEP_PWR_CFG_MASK \
    ((DEMO_SLEEP_OFF_AUDIO ? DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_AUDIO) : 0u) | \
     (DEMO_SLEEP_OFF_GSENSOR ? DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_GSENSOR) : 0u) | \
     (DEMO_SLEEP_OFF_EXTFLASH ? DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_EXTFLASH) : 0u) | \
     ((DEMO_SLEEP_OFF_LCD && DEMO_SLEEP_LCD_PRESENT) ? DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_LCD) : 0u) | \
     (DEMO_SLEEP_OFF_BAT_ADC ? DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_BAT_ADC) : 0u) | \
     (DEMO_SLEEP_OFF_RAIL3V3 ? DEMO_SLEEP_PWR_BIT(DEMO_SLEEP_PWR_RAIL3V3) : 0u))

/* AT may update the requested mask while the active phase is running. Keep a
 * snapshot so those devices are still shut down before sleep. */
static unsigned g_demo_sleep_pwr_mask = DEMO_SLEEP_PWR_CFG_MASK;
static unsigned g_demo_sleep_active_mask;
static bool g_audio_init_attempted;

/* Set when the pending sleep is DEEP_LOW: that mode has stricter entry rules than
 * SLEEP1 (see demo_sleep_periph_set_depth()). */
static bool g_deep_target;
static bool g_flash_ready;
/* The vendor ext-flash driver is not idempotent: a second liot_flash_init_ext()
 * after a deinit resets the module (measured 2026-11-19: every cycle after the
 * first one died inside liot_flash_init_ext). The active phase therefore brings
 * the part up at most once per boot and skips it afterwards. */
static bool g_flash_bringup_done;
#if DEMO_SLEEP_OFF_RAIL3V3
static bool g_aon33_off_attempted;
/* No longer compile-time guarded: AT+SLPAON may enable the cut at run time. */
static bool g_ldo33_off_attempted;
#endif
/* Run-time lever for the MAIN 3V3 rail (LDO33_EN / L_GPIO_27) cut. The "aon3v3"
 * spelling is historical (see the note at the top of this file); AT+SLPAON drives
 * it. RAM only - the GPIO is driven by the rail3v3 step inside
 * demo_sleep_periph_suspend(). */
static bool g_aon3v3_cut = (DEMO_SLEEP_AON3V3_CUT_DEFAULT != 0);
/* Run-time lever for keeping AON_3V3 (LDOAON33_EN / L_GPIO_25) high in SLEEP1.
 * AT+SLPKEEPAON drives it. RAM only; DEEP_LOW ignores it. */
static bool g_aon33_keep = false;

#if DEMO_SLEEP_OFF_RAIL3V3
/* Set when the active phase raised the 3.3 V rails, cleared when they are down.
 * It is what makes the quiesce symmetric: whatever the check powered up has to
 * be powered down again, even if the requested mask has no rail step. */
static bool g_rail3v3_raised = false;
#endif
/* Board-level panel presence; a failed LCD init can clear it at run time. */
static bool g_lcd_present = (DEMO_SLEEP_LCD_PRESENT != 0);
static bool g_lcd_ready;
static bool g_bat_ready;
static liot_lcd_handle_t g_lcd;
#if DEMO_SLEEP_OFF_LCD
static bool g_lcd_initialized_once;
#endif
#if DEMO_SLEEP_OFF_GSENSOR
static sc7a20h_dev_t g_sensor;
static bool g_sensor_ready;
static bool g_sensor_bus_ready;
#endif

#define DEMO_SLEEP_FLASH_OWNER "sleep_scenario"
#define DEMO_SLEEP_ACTIVE_MS 3000u

static int demo_sleep_pwr_audio_off(void);

static int demo_sleep_rail_on(void)
{
    if (Liot_AonPowerCtl(true) != L_GPIO_ERR_SUCCESS ||
        Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V) != L_GPIO_ERR_SUCCESS ||
        Liot_GpioInit(DEMO_SLEEP_LDO3V3_GPIO, L_IO_OUTPUT, L_IO_HIGH, NULL) != L_GPIO_ERR_SUCCESS ||
        Liot_GpioInit(DEMO_SLEEP_AON33_GPIO, L_IO_OUTPUT, L_IO_HIGH, NULL) != L_GPIO_ERR_SUCCESS) {
        DEMO_SLEEP_TRACE("active rail enable failed; retaining current GPIO levels\r\n");
        return -1;
    }
#if DEMO_SLEEP_OFF_RAIL3V3
    g_aon33_off_attempted = false;
    g_ldo33_off_attempted = false;
    g_rail3v3_raised = true;
#endif
    liot_rtos_task_sleep_ms(DEMO_SLEEP_AON33_STABLE_MS);
    return 0;
}

static int demo_sleep_audio_run(void)
{
#if DEMO_SLEEP_OFF_AUDIO
    Liot_AudHwConfig_t cfg = {
        .i2cNum = 0, .i2sNum = 0, .paGpioNum = -1,
        .codecType = L_AUD_ES8375, .channel = L_AUD_MONO_RIGHT,
        .role = L_AUD_ROLE_SLAVE, .mode = L_AUD_MODE_I2S,
        .frameSize = L_AUD_FRAMESIZE_16_16, .samples = L_AUD_16K_SAMPLES,
        .callback = NULL, .cbContext = NULL,
    };
    Liot_AudErr_e rc;


    g_audio_init_attempted = true;
    rc = Liot_AudioInit(&cfg);
    if (rc != L_AUD_ERR_SUCCESS) {
        DEMO_SLEEP_TRACE("active audio init rc=%d\r\n", (int)rc);
        return (int)rc ? (int)rc : -1;
    }
    rc = Liot_AudioSetCodecVolume(40);
    DEMO_SLEEP_TRACE("active audio codec volume rc=%d\r\n", (int)rc);
    return (rc == L_AUD_ERR_SUCCESS) ? 0 : -1;
#else
    return 0;
#endif
}

static int demo_sleep_sensor_run(void)
{
#if DEMO_SLEEP_OFF_GSENSOR
    sc7a20h_config_t cfg = {0};
    sc7a20h_accel_data_t accel;
    sc7a20h_err_e rc;


    if (Liot_SetPinFunc(DEMO_SLEEP_GSENSOR_SDA_PIN, DEMO_SLEEP_GSENSOR_SDA_FUNC) != L_GPIO_ERR_SUCCESS ||
        Liot_SetPinFunc(DEMO_SLEEP_GSENSOR_SCL_PIN, DEMO_SLEEP_GSENSOR_SCL_FUNC) != L_GPIO_ERR_SUCCESS ||
        liot_I2cInit(DEMO_SLEEP_GSENSOR_I2C_PORT, LIOT_STANDARD_MODE) != LIOT_I2C_SUCCESS) return -1;
    g_sensor_bus_ready = true;
    rc = sc7a20h_init(&g_sensor, &g_sc7a20h_hal_liot);
    if (rc != SC7A20H_OK) return -1;
    g_sensor_ready = true;
    cfg.range = SC7A20H_RANGE_2G;
    cfg.odr = SC7A20H_ODR_50HZ;
    cfg.mode = SC7A20H_MODE_HI_PERF;
    rc = sc7a20h_apply_config(&g_sensor, &cfg);
    if (rc != SC7A20H_OK) return -1;
    liot_rtos_task_sleep_ms(100);
    rc = sc7a20h_read_accel(&g_sensor, &accel);
    if (rc == SC7A20H_OK) {
        DEMO_SLEEP_TRACE("active gsensor xyz=%d,%d,%d\r\n", accel.x, accel.y, accel.z);
    }
    return (rc == SC7A20H_OK) ? 0 : -1;
#else
    return 0;
#endif
}

static int demo_sleep_flash_run(void)
{

#if DEMO_SLEEP_OFF_EXTFLASH
    static const liot_ext_flash_cfg_t cfg = { .spi_port = 1u, .base_addr = 0u, .total_size = 0x800000u };
    uint8_t sample[16];
    int32_t rc;

    if (g_flash_bringup_done) {
        DEMO_SLEEP_TRACE("active extflash skipped: vendor init is single-shot per boot\r\n");
        return 0;
    }
    rc = demo_extflash_mgr_init(&cfg, DEMO_SLEEP_FLASH_OWNER);

    if (rc != 0) return (int)rc;
    g_flash_bringup_done = true;
    g_flash_ready = true;
    rc = demo_extflash_mgr_lock();
    if (rc != 0) return (int)rc;
    rc = (int32_t)liot_flash_read_ext(sample, 0u, sizeof(sample));
    demo_extflash_mgr_unlock();
    if (rc == 0) DEMO_SLEEP_TRACE("active extflash first=0x%x\r\n", sample[0]);
    return (int)rc;
#else
    return 0;
#endif
}

static void demo_sleep_lcd_event(void) {}

static int demo_sleep_lcd_run(void)
{
#if DEMO_SLEEP_OFF_LCD
    LIOT_ADD_DISPLAY(liot_gc9b72_dev);
    liot_lcd_config_t cfg = {
        .interface = {
            .type = LIOT_LCD_INTERFACE_QSPI,
            .qspi = { .num = LIOT_LSPI_PORT2, .cmd_line = LIOT_QSPI_DATA_LINE_1,
                      .data_line = LIOT_QSPI_DATA_LINE_4, .instruction = 0x32,
                      .speed = LIOT_LSPI_51MHZ, .sync = true,
                      .cs = LIOT_LSPI_CS0, .cb = demo_sleep_lcd_event },
            .blk.type = LIOT_LCD_BACKLIGHT_PWM, .blk.pin = DEMO_SLEEP_BACKLIGHT_PIN,
            .blk.pwm_num = DEMO_SLEEP_BACKLIGHT_PWM,
            .rst.pin = DEMO_SLEEP_LCD_RST_PIN, .rst.delay = 100,
        },
        .lcdDev = &liot_gc9b72_dev,
    };
    if (!g_lcd_present) {
        DEMO_SLEEP_TRACE("lcd probe: panel absent, exercise skipped\r\n");
        return 0;
    }
    if (g_lcd_initialized_once) {
        DEMO_SLEEP_TRACE("active lcd skipped: SDK has no deinit for repeat init\r\n");
        return 0;
    }
    g_lcd = board_display_lcd_init(&cfg, "sleep/lcd");
    if (g_lcd == NULL) {
        /* Only software-visible signal of a missing panel. QSPI writes are not
         * acknowledged, so an unplugged panel may still initialise "ok"; the
         * DEMO_SLEEP_LCD_PRESENT=0 build switch is the reliable declaration. */
        g_lcd_present = false;
        DEMO_SLEEP_TRACE("lcd probe: panel absent (init failed)\r\n");
        return 0;
    }
    g_lcd_initialized_once = true;
    g_lcd_ready = true;
    {
        liot_lcd_errcode_e clear_rc = liot_lcd_clear_screen(g_lcd, 0xffffu);
        liot_lcd_errcode_e brightness_rc = liot_lcd_set_brightness(g_lcd, 40u);

        if (clear_rc != LIOT_LCD_OK || brightness_rc != LIOT_LCD_OK) {
            g_lcd_ready = false;
            g_lcd = NULL;
            DEMO_SLEEP_TRACE("active lcd operation clear=%d brightness=%d\r\n",
                             (int)clear_rc, (int)brightness_rc);
            return -1;
        }
    }
    DEMO_SLEEP_TRACE("active lcd white, brightness=40\r\n");
#endif
    return 0;
}

static int demo_sleep_bat_run(void)
{

#if DEMO_SLEEP_OFF_BAT_ADC
    int mv = 0;
    liot_gpioerr_e rc;
    (void)Liot_SetPinFunc(BAT_ADC_EN_MODULE_PIN, BAT_ADC_EN_FUNC);
    rc = Liot_GpioInitDirect(BAT_ADC_EN_MODULE_PIN, L_IO_OUTPUT, L_IO_HIGH, NULL);
    if (rc != L_GPIO_ERR_SUCCESS) {
        rc = Liot_GpioInit(BAT_ADC_EN_GPIO, L_IO_OUTPUT, L_IO_HIGH, NULL);
        if (rc != L_GPIO_ERR_SUCCESS) return -1;
    }
    g_bat_ready = true;
    liot_rtos_task_sleep_ms(20);
    if (liot_adc_get_volt(BAT_ADC_IN_CHANNEL, &mv) != LIOT_ADC_SUCCESS) return -1;
    DEMO_SLEEP_TRACE("active battery adc=%d mV\r\n", mv);
#endif
    return 0;
}

/* Device bits a DEEP_LOW target cannot keep: measured 2026-11-18, each of them
 * (or its quiesce step) keeps the module out of deep sleep. See
 * demo_sleep_periph_set_depth(). */
#define DEMO_SLEEP_PWR_DEEP_SKIP_BITS 0u

static unsigned demo_sleep_pwr_mask_for_target(unsigned mask)
{
    return g_deep_target ? (mask & ~(unsigned)DEMO_SLEEP_PWR_DEEP_SKIP_BITS) : mask;
}

int demo_sleep_periph_exercise(void)
{
    int failed = 0;
    unsigned mask = demo_sleep_pwr_mask_for_target(g_demo_sleep_pwr_mask);

    if (mask != g_demo_sleep_pwr_mask) {
        DEMO_SLEEP_TRACE("deep plan trimmed mask=%u to %u\r\n",
                         g_demo_sleep_pwr_mask, mask);
    }
    g_demo_sleep_active_mask = mask;
    if (mask == 0u) return 0;
    if (demo_sleep_rail_on() != 0) return -1;
    /* Audio must release I2C0 before the accelerometer opens that bus. */
    if (demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_AUDIO)) {
        failed += (demo_sleep_audio_run() != 0);
        if (g_audio_init_attempted) failed += (demo_sleep_pwr_audio_off() != 0);
        if (g_audio_init_attempted) return failed ? failed : -1;
    }
    if (demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_GSENSOR)) failed += (demo_sleep_sensor_run() != 0);
    if (demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_EXTFLASH)) failed += (demo_sleep_flash_run() != 0);
    if (demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_LCD)) failed += (demo_sleep_lcd_run() != 0);
    if (demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_BAT_ADC)) failed += (demo_sleep_bat_run() != 0);
    DEMO_SLEEP_TRACE("active phase devices checked fail=%d, dwell=%u ms\r\n", failed, DEMO_SLEEP_ACTIVE_MS);
    if (failed == 0) liot_rtos_task_sleep_ms(DEMO_SLEEP_ACTIVE_MS);
    return failed;
}

/* =========================================================================
 * Steps
 * ========================================================================= */

/**
 * ES8375 codec: deinit the audio driver, which stops the I2S clocks, puts the
 * codec into its own power-down and releases the bus.
 *
 * Its supply is the shared 3.3 V pair (L_GPIO_27 / L_GPIO_25), so with the rail
 * step disabled the codec stays powered - but an idle codec is far cheaper than
 * one that is still clocking. The codec sits on I2C port 0, the same port the
 * accelerometer step uses, hence this step runs first.
 *
 * The scenario owns the codec and tracks whether it was opened successfully.
 */
#if DEMO_SLEEP_OFF_AUDIO
static int demo_sleep_pwr_audio_off(void)
{
    Liot_AudErr_e stop_rc;
    Liot_AudErr_e err;
    if (!g_audio_init_attempted) return 0;
    stop_rc = Liot_AudioStop();
    err = Liot_AudioDeInit();
    DEMO_SLEEP_TRACE("audio stop rc=%d deinit rc=%d\r\n", (int)stop_rc, (int)err);
    if (err == L_AUD_ERR_SUCCESS) {
        g_audio_init_attempted = false;
    }
    return (err == L_AUD_ERR_SUCCESS) ? 0 : -1;
}
#else
static int demo_sleep_pwr_audio_off(void)
{
    return DEMO_SLEEP_PWR_RC_NOT_BUILT;
}
#endif /* DEMO_SLEEP_OFF_AUDIO */

/**
 * SC7A20H: write 0x00 to CTRL1 (all axes off, lowest ODR) and read it back.
 * The driver returns SC7A20H_OK only when the read-back is 0x00, so a missing or
 * unpowered sensor is reported instead of silently "quiesced".
 */
#if DEMO_SLEEP_OFF_GSENSOR
/**
 * Park the accelerometer's I2C pads.
 *
 * Mirror of demo_sleep_spi1_park(): liot_I2cRelease() returns the controller but
 * leaves SDA/SCL muxed to the I2C function, so the pads stay attached to a
 * peripheral the deep-sleep entry still counts as active. Muxing them back to
 * plain GPIO is the part that matters - once they are GPIOs the controller can no
 * longer drive them. The next active phase re-runs demo_sleep_sensor_run(), which
 * re-muxes both pins before liot_I2cInit().
 */
static void demo_sleep_i2c0_park(void)
{
    int park_rc = 0;

    if (Liot_SetPinFunc(DEMO_SLEEP_GSENSOR_SDA_PIN, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS) {
        park_rc = -2;
    }
    if (Liot_SetPinFunc(DEMO_SLEEP_GSENSOR_SCL_PIN, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS) {
        park_rc = -3;
    }
    DEMO_SLEEP_TRACE("i2c0 parked rc=%d\r\n", park_rc);
}

static int demo_sleep_pwr_gsensor_off(void)
{
    sc7a20h_err_e err;
    int failed = 0;

    if (g_sensor_ready) {
        err = sc7a20h_power_down(&g_sensor);
        if (err != SC7A20H_OK) failed = 1;
        else g_sensor_ready = false;
    }
    if (g_sensor_bus_ready) {
        if (liot_I2cRelease(DEMO_SLEEP_GSENSOR_I2C_PORT) != LIOT_I2C_SUCCESS) {
            failed = 1;
        } else {
            g_sensor_bus_ready = false;
            demo_sleep_i2c0_park();
        }
    }
    return failed;
}
#else
static int demo_sleep_pwr_gsensor_off(void)
{
    return DEMO_SLEEP_PWR_RC_NOT_BUILT;
}
#endif /* DEMO_SLEEP_OFF_GSENSOR */

/**
 * External flash: deinit releases the SPI controller and the chip select, which
 * is the only power lever the SDK exposes for it (there is no deep power-down
 * call in liot_external_flash.h).
 */
#if DEMO_SLEEP_OFF_EXTFLASH
/**
 * Park SPI1: release the controller and drop the four pads back to plain GPIOs.
 *
 * The flash manager deinits the littlefs owner, not the bus. After that the SPI
 * controller is still enabled and CLK/MOSI keep their mux, so when the rail step
 * cuts the 3.3 V rails a few milliseconds later the controller is still driving into a
 * chip whose supply is gone. The current then leaves the pad, crosses the
 * flash's ESD diode to ground and never shows up in a vote counter, because
 * every peripheral did report success.
 *
 * Parking means: release the bus, mux the pads back to L_PIN_FUNC_0 and drive the
 * one pad whose GPIO number is known (CS = L_GPIO_12) as an input. The next
 * active phase re-runs demo_extflash_mgr_init(), which re-muxes all four.
 */
static void demo_sleep_spi1_park(void)
{
    int park_rc = 0;

    /* No liot_spi_release() here: demo_extflash_mgr_deinit() already goes
     * through liot_flash_deinit_ext(), which releases the controller, and a
     * second release resets the module. Muxing the pads is the part that was
     * missing, and it is also the part that matters: once the pads are plain
     * GPIOs the controller cannot drive them any more. */
    if (Liot_SetPinFunc(DEMO_SLEEP_SPI1_MOSI_PAD, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS) {
        park_rc = -2;
    }
    if (Liot_SetPinFunc(DEMO_SLEEP_SPI1_MISO_PAD, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS) {
        park_rc = -3;
    }
    if (Liot_SetPinFunc(DEMO_SLEEP_SPI1_SCLK_PAD, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS) {
        park_rc = -4;
    }
    if (Liot_SetPinFunc(DEMO_SLEEP_SPI1_CS_PAD, L_PIN_FUNC_0) != L_GPIO_ERR_SUCCESS) {
        park_rc = -5;
    }
    if (Liot_GpioInit(DEMO_SLEEP_SPI1_CS_GPIO, L_IO_INPUT, L_IO_LOW, NULL) !=
        L_GPIO_ERR_SUCCESS) {
        park_rc = -6;
    }
    DEMO_SLEEP_TRACE("spi1 parked rc=%d\r\n", park_rc);
}

static int demo_sleep_pwr_extflash_off(void)
{
    int32_t rc;
    if (!g_flash_ready) return 0;
    rc = demo_extflash_mgr_deinit(DEMO_SLEEP_FLASH_OWNER);
    if (rc == 0) g_flash_ready = false;

    /* AON power is dropped by the rail step (demo_sleep_pwr_rail3v3_off), which
     * the plan always runs after this one, so masks without the flash step are
     * covered too. */

    /* Runs before the rail step in the same plan, which is exactly the window
     * this fix is about. */
    demo_sleep_spi1_park();
    return (int)rc;
}
#else
static int demo_sleep_pwr_extflash_off(void)
{
    return DEMO_SLEEP_PWR_RC_NOT_BUILT;
}
#endif /* DEMO_SLEEP_OFF_EXTFLASH */

/**
 * LCD: stop the backlight PWM, hold the backlight pin low and reset the panel.
 *
 * Three actions because they cover different mistakes: disabling the PWM only
 * works when the LCD driver opened the channel, driving the pin low also works
 * after a reflash where nobody initialised the panel, and the reset pin takes
 * the panel's own charge pump and display-on state down even when its 3.3 V rail
 * stays up (reset is module pin 78, from demo_boot_splash_panel.c).
 *
 * The panel reset is the one step with a price: after it the panel needs a full
 * liot_lcd_init() before it shows anything again, which is why the quiesce is
 * documented as "the peripheral is off until someone re-initialises it".
 *
 * When no panel is fitted (DEMO_SLEEP_LCD_PRESENT=0 or a failed probe) none of
 * these actions run: there is no PWM channel to disable and no backlight/reset
 * pin that needs driving low, so touching them would only add GPIO leakage.
 */
#if DEMO_SLEEP_OFF_LCD
static int demo_sleep_pwr_lcd_off(void)
{
    liot_lcd_errcode_e brightness_rc = LIOT_LCD_ERROR;
    liot_lcd_errcode_e sleep_rc = LIOT_LCD_ERROR;
    liot_pwm_errcode_e pwm_rc;
    liot_gpioerr_e bl_mux_rc;
    liot_gpioerr_e rst_mux_rc;
    liot_gpioerr_e gpio_rc;
    liot_gpioerr_e rst_rc;
    bool backlight_off = false;
    bool panel_off = false;

    if (!g_lcd_present) {
        DEMO_SLEEP_TRACE("lcd quiesce skipped, panel absent\r\n");
        return 0;
    }

    if (g_lcd_ready) {
        brightness_rc = liot_lcd_set_brightness(g_lcd, 0u);
        sleep_rc = liot_lcd_sleep_in(g_lcd);
        backlight_off = (brightness_rc == LIOT_LCD_OK);
        panel_off = (sleep_rc == LIOT_LCD_OK);
    }

    pwm_rc = liot_pwm_disable(DEMO_SLEEP_BACKLIGHT_PWM);
    if (pwm_rc == LIOT_PWM_SUCCESS) backlight_off = true;

    bl_mux_rc = Liot_SetPinFunc(DEMO_SLEEP_BACKLIGHT_PIN, L_PIN_FUNC_0);
    rst_mux_rc = Liot_SetPinFunc(DEMO_SLEEP_LCD_RST_PIN, L_PIN_FUNC_0);
    gpio_rc = Liot_GpioInitDirect(DEMO_SLEEP_BACKLIGHT_PIN, L_IO_OUTPUT, L_IO_LOW, NULL);
    rst_rc = Liot_GpioInitDirect(DEMO_SLEEP_LCD_RST_PIN, L_IO_OUTPUT, L_IO_LOW, NULL);
    if (gpio_rc == L_GPIO_ERR_SUCCESS) backlight_off = true;
    if (rst_rc == L_GPIO_ERR_SUCCESS) panel_off = true;

    DEMO_SLEEP_TRACE("lcd quiesce cmd brightness=%d sleep=%d pwm=%d\r\n",
                     (int)brightness_rc, (int)sleep_rc, (int)pwm_rc);
    DEMO_SLEEP_TRACE("lcd quiesce gpio bl_mux=%d rst_mux=%d bl=%d rst=%d\r\n",
                     (int)bl_mux_rc, (int)rst_mux_rc,
                     (int)gpio_rc, (int)rst_rc);
    DEMO_SLEEP_TRACE("lcd off backlight=%d panel=%d\r\n",
                     backlight_off ? 1 : 0, panel_off ? 1 : 0);

    g_lcd_ready = false;
    g_lcd = NULL;
    return (backlight_off && panel_off) ? 0 : -1;
}
#else
static int demo_sleep_pwr_lcd_off(void)
{
    return DEMO_SLEEP_PWR_RC_NOT_BUILT;
}
#endif /* DEMO_SLEEP_OFF_LCD */

/**
 * Battery divider: open the sampling branch.
 *
 * Net "STATUS" (== schematic "ADC_CTRL") feeds the divider through R128/R129,
 * so a closed branch keeps drawing from the battery for as long as it stays
 * closed. The module pin map is tried first and the pad name is the fallback,
 * matching demo_battery_adc.c.
 */
#if DEMO_SLEEP_OFF_BAT_ADC
static int demo_sleep_pwr_bat_adc_off(void)
{
    liot_gpioerr_e err;

    /* Not fatal when iodriver.ini already muxed the pad to GPIO. */
    (void)Liot_SetPinFunc(BAT_ADC_EN_MODULE_PIN, BAT_ADC_EN_FUNC);

    err = Liot_GpioInitDirect(BAT_ADC_EN_MODULE_PIN, L_IO_OUTPUT, L_IO_LOW, NULL);
    if (err != L_GPIO_ERR_SUCCESS) {
        err = Liot_GpioInit(BAT_ADC_EN_GPIO, L_IO_OUTPUT, L_IO_LOW, NULL);
    }
    if (err == L_GPIO_ERR_SUCCESS && g_bat_ready) {
        DEMO_SLEEP_TRACE("battery divider opened after sample\r\n");
        g_bat_ready = false;
    }
    return (err == L_GPIO_ERR_SUCCESS) ? 0 : (int)err;
}
#else
static int demo_sleep_pwr_bat_adc_off(void)
{
    return DEMO_SLEEP_PWR_RC_NOT_BUILT;
}
#endif /* DEMO_SLEEP_OFF_BAT_ADC */

/**
 * Disconnect the external 3.3 V loads. The AON rail (LDOAON33_EN / L_GPIO_25) is
 * always lowered here; the MAIN 3V3 rail (LDO33_EN / L_GPIO_27) is only lowered
 * when the run-time lever AT+SLPAON=1 asks for it, and never for a DEEP_LOW
 * target (see the measurement below). The rail bit must also be present in the
 * requested mask. Cut the AON rail first and the main rail last; restore reverses
 * that order so the LDO settles before the loads are reconnected.
 */
#if DEMO_SLEEP_OFF_RAIL3V3
static int demo_sleep_pwr_rail3v3_off(void)
{
    demo_sleep_pwr_rail_decision_t decision =
        demo_sleep_pwr_rail_decision(g_aon3v3_cut, g_aon33_keep, g_deep_target);
    liot_gpioerr_e err;

    if (decision.lower_aon_3v3) {
        /* A failed init may still have changed the output, so cancellation retries high. */
        g_aon33_off_attempted = true;
        err = Liot_GpioInit(DEMO_SLEEP_AON33_GPIO, L_IO_OUTPUT, L_IO_LOW, NULL);
        if (err != L_GPIO_ERR_SUCCESS) return (int)err;
        DEMO_SLEEP_TRACE("AON33_EN gpio=%d low\r\n", (int)DEMO_SLEEP_AON33_GPIO);
    } else {
        g_aon33_off_attempted = false;
        DEMO_SLEEP_TRACE("AON33_EN gpio=%d kept high (keep=1)\r\n",
                         (int)DEMO_SLEEP_AON33_GPIO);
    }
    if (g_deep_target && g_aon33_keep) {
        DEMO_SLEEP_TRACE("SLPKEEPAON ignored for deep_low\r\n");
    }
    /* DEEP_LOW keeps the main rail (L_GPIO_27) HIGH, cuts AON_3V3 (L_GPIO_25)
     * and still calls the AON power control below. The 2026-11-18 current figures
     * predate the 2026-12-22 control-pin correction and must be re-verified on
     * hardware before they are attributed to either rail again. */
    if (decision.lower_main_3v3) {
        g_ldo33_off_attempted = true;
        err = Liot_GpioInit(DEMO_SLEEP_LDO3V3_GPIO, L_IO_OUTPUT, L_IO_LOW, NULL);
        if (err != L_GPIO_ERR_SUCCESS) return (int)err;
        DEMO_SLEEP_TRACE("LDO33_EN gpio=%d low\r\n", (int)DEMO_SLEEP_LDO3V3_GPIO);
    } else if (g_aon3v3_cut && g_deep_target) {
        /* DEEP_LOW keeps the main rail high; see the note above about the
         * pre-correction measurements. */
        DEMO_SLEEP_TRACE("ldo33 gpio kept for deep_low\r\n");
    }
    /* The active phase powers the AON domain on; nothing else turns it off, and a
     * powered AON domain is current the whole sleep through. Doing it here covers
     * every mask that cuts the rail, including the ones that never touch the
     * external flash. */
    if (decision.aon_power_off) {
        liot_gpioerr_e aon_rc = Liot_AonPowerCtl(false);
        if (aon_rc != L_GPIO_ERR_SUCCESS) {
            DEMO_SLEEP_TRACE("aon power off failed rc=%d\r\n", (int)aon_rc);
        }
    } else {
        DEMO_SLEEP_TRACE("aon power off skipped (keep=1)\r\n");
    }
    g_rail3v3_raised = false;
    return 0;
}
#else
static int demo_sleep_pwr_rail3v3_off(void)
{
    return DEMO_SLEEP_PWR_RC_NOT_BUILT;
}
#endif /* DEMO_SLEEP_OFF_RAIL3V3 */

void demo_sleep_periph_set_depth(bool deep)
{
    g_deep_target = deep;
}

int demo_sleep_periph_restore(void)
{
#if DEMO_SLEEP_OFF_RAIL3V3
    liot_gpioerr_e err;

    g_deep_target = false;

    if (g_ldo33_off_attempted) {
        err = Liot_GpioInit(DEMO_SLEEP_LDO3V3_GPIO, L_IO_OUTPUT, L_IO_HIGH, NULL);
        if (err != L_GPIO_ERR_SUCCESS) return (int)err;
        g_ldo33_off_attempted = false;
        liot_rtos_task_sleep_ms(DEMO_SLEEP_LDO33_STABLE_MS);
        DEMO_SLEEP_TRACE("LDO33_EN gpio=%d high\r\n", (int)DEMO_SLEEP_LDO3V3_GPIO);
    }
    if (g_aon33_off_attempted) {
        err = Liot_GpioInit(DEMO_SLEEP_AON33_GPIO, L_IO_OUTPUT, L_IO_HIGH, NULL);
        if (err != L_GPIO_ERR_SUCCESS) return (int)err;
        g_aon33_off_attempted = false;
        liot_rtos_task_sleep_ms(DEMO_SLEEP_AON33_STABLE_MS);
        DEMO_SLEEP_TRACE("AON33_EN gpio=%d high\r\n", (int)DEMO_SLEEP_AON33_GPIO);
    }
#endif
    return 0;
}

/* =========================================================================
 * Dispatcher and public API
 * ========================================================================= */

static int demo_sleep_periph_run(demo_sleep_pwr_step_t step)
{
    switch (step) {
    case DEMO_SLEEP_PWR_AUDIO:
        return demo_sleep_pwr_audio_off();
    case DEMO_SLEEP_PWR_GSENSOR:
        return demo_sleep_pwr_gsensor_off();
    case DEMO_SLEEP_PWR_EXTFLASH:
        return demo_sleep_pwr_extflash_off();
    case DEMO_SLEEP_PWR_LCD:
        return demo_sleep_pwr_lcd_off();
    case DEMO_SLEEP_PWR_BAT_ADC:
        return demo_sleep_pwr_bat_adc_off();
    case DEMO_SLEEP_PWR_RAIL3V3:
        return demo_sleep_pwr_rail3v3_off();
    default:
        return -1;
    }
}

bool demo_sleep_periph_lcd_present(void)
{
    return g_lcd_present;
}

void demo_sleep_periph_lcd_present_set(bool present)
{
    g_lcd_present = present;
}

bool demo_sleep_periph_aon3v3_cut(void)
{
    return g_aon3v3_cut;
}

void demo_sleep_periph_aon3v3_cut_set(bool cut)
{
    g_aon3v3_cut = cut;
}

bool demo_sleep_periph_aon33_keep(void)
{
    return g_aon33_keep;
}

void demo_sleep_periph_aon33_keep_set(bool keep)
{
    g_aon33_keep = keep;
}

unsigned demo_sleep_periph_mask(void)
{
    return g_demo_sleep_pwr_mask;
}

int demo_sleep_periph_set_mask(unsigned mask)
{
    if (!demo_sleep_pwr_mask_valid(mask)) {
        return (int)DEMO_SLEEP_ERR_PARAM;
    }

    g_demo_sleep_pwr_mask = mask;
    return 0;
}

int demo_sleep_periph_suspend(void)
{
    demo_sleep_pwr_step_t steps[DEMO_SLEEP_PWR_MAX];
    int count;
    int index;
    int failed = 0;
    unsigned mask = demo_sleep_pwr_mask_for_target(
        g_demo_sleep_active_mask ? g_demo_sleep_active_mask : g_demo_sleep_pwr_mask);

    count = demo_sleep_pwr_plan(mask, steps, (size_t)DEMO_SLEEP_PWR_MAX);
    if (count < 0) {
        DEMO_SLEEP_TRACE("pwr plan rejected mask=%u\r\n", mask);
        return count;
    }

    if (count == 0) {
        DEMO_SLEEP_TRACE("pwr quiesce skipped, mask=0\r\n");
        g_demo_sleep_active_mask = 0u;
        return 0;
    }

    /* Capture both enables before quiesce so a second cycle can be compared
     * with the first one. L_GPIO_27 is the main 3V3 rail (LDO33_EN), L_GPIO_25
     * the AON rail (LDOAON33_EN). */
    DEMO_SLEEP_TRACE("rail en before: ldo33=%d aon33=%d\r\n",
                     (int)Liot_GpioGetLevel(DEMO_SLEEP_LDO3V3_GPIO),
                     (int)Liot_GpioGetLevel(DEMO_SLEEP_AON33_GPIO));

    for (index = 0; index < count; ++index) {
        int rc = demo_sleep_periph_run(steps[index]);
        if (rc != 0) {
            failed++;
        }
        DEMO_SLEEP_TRACE("pwr %s off rc=%d\r\n", demo_sleep_pwr_step_name(steps[index]), rc);
    }

    /* Symmetry: the active phase raises the rails for any non-zero mask, but the
     * plan only lowers them when the rail bit is in the mask. A mask without that
     * bit (AT+SLPPWR=31 and friends) would otherwise leave both rails powered for
     * the whole sleep, and the current would no longer match the printed plan. */
#if DEMO_SLEEP_OFF_RAIL3V3
    if (g_rail3v3_raised && !demo_sleep_pwr_mask_has(mask, DEMO_SLEEP_PWR_RAIL3V3)) {
        int undo_rc = demo_sleep_pwr_rail3v3_off();
        DEMO_SLEEP_TRACE("rail undo (no rail bit) rc=%d\r\n", undo_rc);
        if (undo_rc != 0) failed++;
    }
#endif
    /* Pin state after the whole plan: the external flash manager drives the same two
     * enables, so a step can quietly undo the rail decision made above. */
    DEMO_SLEEP_TRACE("rail en after: ldo33=%d aon33=%d\r\n",
                     (int)Liot_GpioGetLevel(DEMO_SLEEP_LDO3V3_GPIO),
                     (int)Liot_GpioGetLevel(DEMO_SLEEP_AON33_GPIO));
    DEMO_SLEEP_TRACE("pwr quiesce done steps=%d fail=%d\r\n", count, failed);
    if (failed == 0) g_demo_sleep_active_mask = 0u;
    return failed;
}
