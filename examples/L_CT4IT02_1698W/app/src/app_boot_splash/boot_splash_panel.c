/**
 * @file boot_splash_panel.c
 * @brief GC9B72 panel layer: power-up/registration, rectangle writes, Flash
 *        full-frame bounce, white fill, backlight and refresh.
 *
 * The two former implementations (the GIF demo's lcd_init and the static-logo
 * port layer) were identical on every setting: QSPI PORT2, command 0x32,
 * 51 MHz, backlight PWM pin100, reset pin78 delay100, AON power-up + 3.3 V +
 * NORMAL sleep + GPIO25/27 high. This file keeps one copy.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-23
 * @version 1.0
 */

#include "boot_splash_panel.h"

#if defined(BOOT_SPLASH_SHOT_EN)
#include "ui_scrshot.h"
#endif

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "lierda_app_main.h"
#include "liot_gpio2.h"
#include "liot_lcd.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"
#include "liot_sleep.h"
#include "liot_tp.h"

#include "board_display.h"

#define DEMO_LOG_PREFIX "[boot-splash]"
#define DEMO_RST_DELAY_MS 100u
#define DEMO_WHITE_BYTE 0xFFu
/* Two 60 Hz panel scans: wait for scan-out after the complete first write. */
#define DEMO_PANEL_SETTLE_MS 33u

#define DEMO_BAND_BUF_BYTES \
    (BOOT_SPLASH_PANEL_WIDTH * BOOT_SPLASH_BAND_ROWS * \
     BOOT_SPLASH_BYTES_PER_PIXEL)

static liot_lcd_handle_t g_splash_lcd = NULL;
static uint32_t g_splash_write_errors = 0u;
static bool g_splash_backlight_started = false;
static uint8_t g_splash_band_buf[DEMO_BAND_BUF_BYTES];

LIOT_ADD_DISPLAY(liot_gc9b72_dev);
LIOT_ADD_TP_DEV(g_liot_tp_bl6178);

static void boot_splash_panel_event_callback(void)
{
}

static bool boot_splash_panel_write_rect(const splash_rect_t *rect,
                                              const uint8_t *data)
{
    if ((rect == NULL) || (data == NULL)) {
        g_splash_write_errors++;
        return false;
    }
    if (!splash_rect_fits(*rect, BOOT_SPLASH_PANEL_WIDTH,
                          BOOT_SPLASH_PANEL_HEIGHT)) {
        g_splash_write_errors++;
        return false;
    }
#if defined(BOOT_SPLASH_SHOT_EN)
    /* The same blocks the panel gets, handed to the shot encoder while it is armed. This is how
     * a page with no LVGL tree and no AT table can still produce evidence: the frame goes out on
     * the boot log, and capture_log --reset picks it up like any other boot line. */
    if (ui_scrshot_armed()) {
        ui_scrshot_feed(rect->x, rect->y, splash_end_x(*rect), splash_end_y(*rect), data,
                     (int32_t)(splash_end_x(*rect) - rect->x + 1)
                     * (int32_t)BOOT_SPLASH_BYTES_PER_PIXEL);
    }
#endif
    if (liot_lcd_write(g_splash_lcd,
                       rect->x,
                       rect->y,
                       splash_end_x(*rect),
                       splash_end_y(*rect),
                       (uint8_t *)data) != LIOT_LCD_OK) {
        g_splash_write_errors++;
        return false;
    }
    return true;
}

bool splash_panel_open(void)
{
    liot_lcd_config_t cfg = {
        .interface = {
            .type = LIOT_LCD_INTERFACE_QSPI,
            .qspi = {
                .num = LIOT_LSPI_PORT2,
                .cmd_line = LIOT_QSPI_DATA_LINE_1,
                .data_line = LIOT_QSPI_DATA_LINE_4,
                .instruction = 0x32,
                .speed = LIOT_LSPI_51MHZ,
                .sync = true,
                .cs = LIOT_LSPI_CS0,
                .cb = boot_splash_panel_event_callback,
            },
            .blk.type = LIOT_LCD_BACKLIGHT_PWM,
            .blk.pin = 100,
            .blk.pwm_num = LIOT_PWM_0,
            .rst.pin = 78,
            .rst.delay = DEMO_RST_DELAY_MS,
        },
        .lcdDev = &liot_gc9b72_dev,
    };
    LiotSleepModeCfg_t mode_cfg = {LIOT_SLEEP_MODE_NORMAL};

    Liot_AonPowerCtl(true);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    Liot_SleepSetMode(&mode_cfg);

    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);

    g_splash_lcd = board_display_lcd_init_dark(&cfg, DEMO_LOG_PREFIX);
    if (g_splash_lcd == NULL) {
        liot_trace(DEMO_LOG_PREFIX " lcd init failed\n");
        return false;
    }

    /* The dark init left exact PWM off (duty 1000/1000); the V02 gate stays
     * closed until splash_panel_brightness() after the first frame. */
    liot_trace(DEMO_LOG_PREFIX " lcd ready 360x360\n");
    return true;
}

bool splash_panel_write(const splash_rect_t *rect, const uint8_t *data)
{
    return boot_splash_panel_write_rect(rect, data);
}

bool splash_panel_write_ro(const splash_rect_t *rect, const uint8_t *data)
{
    uint32_t bands;
    uint32_t index;
    uint32_t row_bytes;

    if ((rect == NULL) || (data == NULL)) {
        g_splash_write_errors++;
        return false;
    }
    if (!splash_rect_fits(*rect, BOOT_SPLASH_PANEL_WIDTH,
                          BOOT_SPLASH_PANEL_HEIGHT)) {
        g_splash_write_errors++;
        return false;
    }
    if (splash_rect_bytes(rect->w, BOOT_SPLASH_BAND_ROWS) >
        (uint32_t)sizeof(g_splash_band_buf)) {
        g_splash_write_errors++;
        return false;
    }

    bands = splash_band_count(rect->h, BOOT_SPLASH_BAND_ROWS);
    row_bytes = splash_rect_bytes(rect->w, 1u);
    for (index = 0u; index < bands; ++index) {
        uint32_t first = splash_band_first_row(index, BOOT_SPLASH_BAND_ROWS);
        uint32_t rows = splash_band_rows(rect->h, BOOT_SPLASH_BAND_ROWS, index);
        uint32_t bytes = splash_rect_bytes(rect->w, rows);
        splash_rect_t band;

        if ((bytes == 0u) || (bytes > (uint32_t)sizeof(g_splash_band_buf))) {
            g_splash_write_errors++;
            return false;
        }
        memcpy(g_splash_band_buf,
               data + ((first * row_bytes)),
               bytes);

        band.x = rect->x;
        band.y = (uint16_t)(rect->y + first);
        band.w = rect->w;
        band.h = (uint16_t)rows;
        if (!boot_splash_panel_write_rect(&band, g_splash_band_buf)) {
            return false;
        }
    }
    return true;
}

bool splash_panel_fill_white(void)
{
    splash_rect_t full = splash_full_frame();
    uint32_t bands = splash_band_count(full.h, BOOT_SPLASH_BAND_ROWS);
    uint32_t index;

    memset(g_splash_band_buf, DEMO_WHITE_BYTE, sizeof(g_splash_band_buf));
    for (index = 0u; index < bands; ++index) {
        uint32_t first = splash_band_first_row(index, BOOT_SPLASH_BAND_ROWS);
        uint32_t rows = splash_band_rows(full.h, BOOT_SPLASH_BAND_ROWS, index);
        splash_rect_t band;

        band.x = 0u;
        band.y = (uint16_t)first;
        band.w = full.w;
        band.h = (uint16_t)rows;
        if (!boot_splash_panel_write_rect(&band, g_splash_band_buf)) {
            return false;
        }
    }
    return true;
}

void splash_panel_brightness(uint8_t level)
{
    if (g_splash_lcd != NULL) {
        /* Keep the existing raw-level semantics for the first frame. Zero
         * must use the exact off duty, not the SDK's clamped 100 (990). Only
         * open the V02 gate after a positive brightness is programmed. */
        if (level == 0u) {
            (void)board_display_backlight_off();
            return;
        }
        if (!g_splash_backlight_started) {
            /* QSPI sync guarantees the DMA transfer, not panel scan-out. Give
             * the panel two frames to scan the new GRAM before first light. */
            liot_trace(DEMO_LOG_PREFIX " panel settle=%ums\n",
                       (unsigned int)DEMO_PANEL_SETTLE_MS);
            liot_rtos_task_sleep_ms(DEMO_PANEL_SETTLE_MS);
            g_splash_backlight_started = true;
        }
        liot_lcd_set_brightness(
            g_splash_lcd, board_display_backlight_hw_level(level));
        (void)board_display_backlight_enable();
    }
}

void splash_panel_ramp(void)
{
    uint32_t step;

    for (step = 1u; step <= BOOT_SPLASH_FADE_STEPS; ++step) {
        splash_panel_brightness(splash_fade_level(step));
        liot_rtos_task_sleep_ms(splash_fade_step_ms());
    }
}

void splash_panel_refresh(void)
{
    if (g_splash_lcd != NULL) {
        liot_lcd_refresh(g_splash_lcd);
    }
}

void splash_panel_handoff(void)
{
    if (g_splash_lcd != NULL) {
        board_display_handoff_lcd(g_splash_lcd);
    }
}

uint32_t splash_panel_errors(void)
{
    return g_splash_write_errors;
}
