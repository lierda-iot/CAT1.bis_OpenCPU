/**
 * @file demo_button_touchkey.c
 * @brief Key monitor page: owns the panel and mirrors the button black box
 *
 * @details
 * The serial side of this feature is `AT+PWRKEYLOG`; this page is the same data on
 * the panel so a reviewer without a serial tool still sees what the key did.
 * Four line kinds, refreshed from the ring every 200 ms:
 *
 *     KEY LOG
 *     ring 8/32  total 8
 *     long >= 2000 ms
 *     #7 release short 00:00:04.181
 *     #6 press   none  00:00:03.384
 *     #5 release short 00:00:01.001
 *
 * Every line that changes is also traced, so the screen and the log stay in
 * step; a screenshot is only a third view of the same strings.
 *
 * Why this is a separate demo instead of a switch inside `demo_button`:
 * `demo_button` deliberately links no LVGL and owns no panel, and there are
 * already sixteen `lv_init`/`liot_lcd_init` sites in this project. Keeping the
 * key logic panel-free and the panel logic key-free is what keeps that count
 * from growing inside the diagnostic module.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-27
 * @version 1.0
 */

#include "demo_button_touchkey.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "lierda_app_main.h"
#include "liot_gpio2.h"
#include "liot_lcd.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"
#include "liot_sleep.h"

#include "board_display.h"
#include "lvgl.h"
#include "ui_scrshot.h"

#include "demo_button_pwrkey.h"
#include "demo_button_touchkey_core.h"

/* The panel descriptor lives in the base package; every LCD demo pulls it in
 * with this macro (demo_progress_bar_ui.c does the same). */
LIOT_ADD_DISPLAY(liot_gc9b72_dev);

#define DEMO_BUTTON_TOUCHKEY_LOG_PREFIX   "[touchkey]"
#define DEMO_BUTTON_TOUCHKEY_HOR_RES      (360)
#define DEMO_BUTTON_TOUCHKEY_VER_RES      (360)
#define DEMO_BUTTON_TOUCHKEY_DRAW_LINES   (40)
#define DEMO_BUTTON_TOUCHKEY_REFRESH_MS   (200u)
/* Passes of the LVGL loop a capture stays armed for: one full repaint has to
 * reach the flush path before finish() can judge the cover. Measured 2026-11-27:
 * three passes cover the panel on this page, a fourth is headroom. */
#define DEMO_BUTTON_TOUCHKEY_SHOT_PASSES  (4u)

#define DEMO_BUTTON_TOUCHKEY_COLOR_BG     0x101014u
#define DEMO_BUTTON_TOUCHKEY_COLOR_TEXT   0xffffffu
#define DEMO_BUTTON_TOUCHKEY_COLOR_MUTED  0x8a8a94u
#define DEMO_BUTTON_TOUCHKEY_COLOR_ACCENT 0x39d98au

static liot_lcd_handle_t s_lcd = NULL;
static liot_timer_t s_tick_timer = NULL;
static uint8_t *s_buf0 = NULL;
static uint8_t *s_buf1 = NULL;
static lv_disp_drv_t s_disp_drv;
static lv_disp_draw_buf_t s_draw_buf;

static lv_obj_t *s_l_ring = NULL;
static lv_obj_t *s_l_thr = NULL;
static lv_obj_t *s_l_tail[DEMO_BUTTON_TOUCHKEY_TAIL];

static char s_cache_ring[DEMO_BUTTON_TOUCHKEY_LINE_MAX];
static char s_cache_thr[DEMO_BUTTON_TOUCHKEY_LINE_MAX];
static char s_cache_tail[DEMO_BUTTON_TOUCHKEY_TAIL][DEMO_BUTTON_TOUCHKEY_LINE_MAX];

/* Screenshot request: written by the AT task, served by the page task. */
static volatile bool s_shot_request;
static volatile uint32_t s_scrshot_scale_request = 2u;
static uint32_t s_scrshot_scale = 2u;
static uint32_t s_shot_passes;
static uint32_t s_frame_sum;
static uint32_t s_refresh_ms;

/* =========================================================================
 * Panel bring-up (same GC9B72 parameters as the other pages on this board)
 * ========================================================================= */

static void demo_button_touchkey_lcd_event_cb(void)
{
}

static void demo_button_touchkey_tick_cb(void *ctx)
{
    (void)ctx;
    lv_tick_inc(1u);
}

static void demo_button_touchkey_shot_line(void *ctx, const char *line)
{
    (void)ctx;
    if (line != NULL)
    {
        s_frame_sum = demo_button_touchkey_sum_line(line, s_frame_sum);
        liot_trace("%s\n", line);
    }
}

static int demo_button_touchkey_lcd_init(void)
{
    liot_hal_lcdDev_t *lcd_dev = &liot_gc9b72_dev;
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
                .cb = demo_button_touchkey_lcd_event_cb,
            },
            .blk.type = LIOT_LCD_BACKLIGHT_PWM,
            .blk.pin = 100,
            .blk.pwm_num = LIOT_PWM_0,
            .rst.pin = 78,
            .rst.delay = 100,
        },
        .lcdDev = lcd_dev,
    };
    LiotSleepModeCfg_t mode_cfg = {LIOT_SLEEP_MODE_NORMAL};

    Liot_AonPowerCtl(true);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    Liot_SleepSetMode(&mode_cfg);

    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);

    s_lcd = board_display_lcd_init(&cfg, DEMO_BUTTON_TOUCHKEY_LOG_PREFIX);
    if (s_lcd == NULL)
    {
        return -1;
    }

    liot_lcd_set_brightness(s_lcd, 85);
    liot_lcd_clear_screen(s_lcd, BLACK);
    liot_lcd_refresh(s_lcd);
    return 0;
}

static void demo_button_touchkey_flush_cb(lv_disp_drv_t *disp_drv,
                                 const lv_area_t *area,
                                 lv_color_t *color_p)
{
    /* Always, armed or not: the capture gate judges every flush of its frame. */
    ui_scrshot_watch_block(area->x1);
    if (ui_scrshot_armed())
    {
        ui_scrshot_feed(area->x1, area->y1, area->x2, area->y2,
                     (const void *)color_p,
                     (int32_t)lv_area_get_width(area) * 2);
    }

    liot_lcd_write(s_lcd,
                   area->x1,
                   area->y1,
                   area->x2,
                   area->y2,
                   (uint8_t *)color_p);
    lv_disp_flush_ready(disp_drv);
}

static int demo_button_touchkey_disp_init(void)
{
    lv_disp_drv_init(&s_disp_drv);

    s_buf0 = malloc((size_t)DEMO_BUTTON_TOUCHKEY_HOR_RES * DEMO_BUTTON_TOUCHKEY_DRAW_LINES * 2u);
    s_buf1 = malloc((size_t)DEMO_BUTTON_TOUCHKEY_HOR_RES * DEMO_BUTTON_TOUCHKEY_DRAW_LINES * 2u);
    if ((s_buf0 == NULL) || (s_buf1 == NULL))
    {
        liot_trace("%s draw buffer alloc failed\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX);
        return -1;
    }

    lv_disp_draw_buf_init(&s_draw_buf,
                          s_buf0,
                          s_buf1,
                          (uint32_t)DEMO_BUTTON_TOUCHKEY_HOR_RES * DEMO_BUTTON_TOUCHKEY_DRAW_LINES);

    s_disp_drv.hor_res = DEMO_BUTTON_TOUCHKEY_HOR_RES;
    s_disp_drv.ver_res = DEMO_BUTTON_TOUCHKEY_VER_RES;
    s_disp_drv.flush_cb = demo_button_touchkey_flush_cb;
    s_disp_drv.draw_buf = &s_draw_buf;
    lv_disp_drv_register(&s_disp_drv);
    return 0;
}

/* =========================================================================
 * Page
 * ========================================================================= */

static lv_obj_t *demo_button_touchkey_label(lv_obj_t *parent,
                                   const char *text,
                                   const lv_font_t *font,
                                   uint32_t color)
{
    lv_obj_t *label = lv_label_create(parent);

    if (label == NULL)
    {
        return NULL;
    }
    lv_label_set_text(label, text);
    if (font != NULL)
    {
        lv_obj_set_style_text_font(label, font, 0);
    }
    lv_obj_set_style_text_color(label, lv_color_hex(color), 0);
    return label;
}

static void demo_button_touchkey_create(void)
{
    lv_obj_t *scr = lv_scr_act();
    lv_obj_t *title;
    uint32_t i;

    lv_obj_set_style_bg_color(scr, lv_color_hex(DEMO_BUTTON_TOUCHKEY_COLOR_BG), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);

    title = demo_button_touchkey_label(scr, "KEY LOG", &lv_font_montserrat_16,
                              DEMO_BUTTON_TOUCHKEY_COLOR_ACCENT);
    if (title != NULL)
    {
        lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 34);
    }

    s_l_ring = demo_button_touchkey_label(scr, "", &lv_font_montserrat_16,
                                 DEMO_BUTTON_TOUCHKEY_COLOR_TEXT);
    if (s_l_ring != NULL)
    {
        lv_obj_align(s_l_ring, LV_ALIGN_TOP_MID, 0, 70);
    }

    s_l_thr = demo_button_touchkey_label(scr, "", &lv_font_montserrat_14,
                                DEMO_BUTTON_TOUCHKEY_COLOR_MUTED);
    if (s_l_thr != NULL)
    {
        lv_obj_align(s_l_thr, LV_ALIGN_TOP_MID, 0, 100);
    }

    for (i = 0; i < DEMO_BUTTON_TOUCHKEY_TAIL; ++i)
    {
        s_l_tail[i] = demo_button_touchkey_label(scr, "", &lv_font_montserrat_14,
                                        (i == 0u) ? DEMO_BUTTON_TOUCHKEY_COLOR_TEXT
                                                  : DEMO_BUTTON_TOUCHKEY_COLOR_MUTED);
        if (s_l_tail[i] != NULL)
        {
            lv_obj_align(s_l_tail[i], LV_ALIGN_TOP_MID, 0,
                         (lv_coord_t)(140 + (26 * i)));
        }
    }
}

/**
 * @brief Set a label only when its text changed, and echo the change to the log.
 *
 * @details Two reasons to compare first: LVGL would repaint for nothing every
 * cycle, and the serial mirror is only readable when it prints changes instead
 * of the whole page five times a second.
 */
static void demo_button_touchkey_set_text(lv_obj_t *label, char *cache, const char *text)
{
    if ((label == NULL) || (cache == NULL) || (text == NULL))
    {
        return;
    }
    if (strcmp(cache, text) == 0)
    {
        return;
    }
    (void)snprintf(cache, DEMO_BUTTON_TOUCHKEY_LINE_MAX, "%s", text);
    lv_label_set_text(label, text);
    if (text[0] != '\0')
    {
        liot_trace("%s %s\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX, text);
    }
}

static void demo_button_touchkey_refresh(void)
{
    char line[DEMO_BUTTON_TOUCHKEY_LINE_MAX];
    uint16_t count = demo_button_pwrkey_log_count();
    uint32_t total = demo_button_pwrkey_log_total();
    uint32_t threshold = demo_button_pwrkey_longpress_ms_get();
    uint32_t i;

    if (demo_button_touchkey_fmt_ring((uint32_t)count, (uint32_t)DEMO_BUTTON_PWRKEY_RING_CAP,
                             total, line, sizeof(line)))
    {
        demo_button_touchkey_set_text(s_l_ring, s_cache_ring, line);
    }
    if (demo_button_touchkey_fmt_threshold(threshold, line, sizeof(line)))
    {
        demo_button_touchkey_set_text(s_l_thr, s_cache_thr, line);
    }

    for (i = 0; i < DEMO_BUTTON_TOUCHKEY_TAIL; ++i)
    {
        bool have = (count > i);
        demo_button_pwrkey_rec_t rec;

        if (have)
        {
            have = demo_button_pwrkey_log_peek((uint16_t)(count - 1u - i), &rec);
        }
        if (have && demo_button_touchkey_fmt_record(&rec, line, sizeof(line)))
        {
            demo_button_touchkey_set_text(s_l_tail[i], s_cache_tail[i], line);
        }
        else
        {
            demo_button_touchkey_set_text(s_l_tail[i], s_cache_tail[i], "");
        }
    }
}

/* =========================================================================
 * Screenshot
 * ========================================================================= */

void demo_button_touchkey_screen_request(uint32_t scale)
{
    s_scrshot_scale_request = (scale == 1u) ? 1u : 2u;
    s_shot_request = true;
}

static void demo_button_touchkey_shot_step(void)
{
    if (s_shot_request && (s_shot_passes == 0u))
    {
        s_shot_request = false;
        if (!ui_scrshot_begin((int32_t)DEMO_BUTTON_TOUCHKEY_HOR_RES,
                           (int32_t)DEMO_BUTTON_TOUCHKEY_VER_RES))
        {
            liot_trace("%s shot armed=0 reason=alloc\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX);
            return;
        }
        s_scrshot_scale = s_scrshot_scale_request;
        ui_scrshot_watch_reset();
        lv_obj_invalidate(lv_scr_act());
        s_shot_passes = 1u;
        return;
    }

    if (s_shot_passes == 0u)
    {
        return;
    }

    if (++s_shot_passes < DEMO_BUTTON_TOUCHKEY_SHOT_PASSES)
    {
        return;
    }

    if (ui_scrshot_finish())
    {
        char envelope[48];
        int lines;

        if (!demo_button_touchkey_fmt_shot_announce(DEMO_BUTTON_TOUCHKEY_HOR_RES,
                                          DEMO_BUTTON_TOUCHKEY_VER_RES,
                                          s_scrshot_scale, envelope,
                                          sizeof(envelope)))
        {
            liot_trace("%s shot announce failed\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX);
            ui_scrshot_release_frame();
            s_shot_passes = 0u;
            return;
        }
        liot_trace("%s\n", envelope);
        s_frame_sum = 0u;
        lines = ui_scrshot_emit((int)s_scrshot_scale);

        liot_trace("%s shot scale=%u odd=%u\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX,
                   (unsigned)s_scrshot_scale,
                   (unsigned)ui_scrshot_odd_blocks());
        if (lines < 0)
        {
            liot_trace("%s shot emit failed\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX);
        }
        else if (demo_button_touchkey_fmt_shot_trailer(s_frame_sum, envelope,
                                              sizeof(envelope)))
        {
            liot_trace("%s\n", envelope);
        }
    }
    else
    {
        /* Not an image: a partial cover would decode into a plausible wrong
         * picture, which is worse than no picture. */
        liot_trace("%s shot cover=%u incomplete\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX,
                   (unsigned)ui_scrshot_written());
    }
    ui_scrshot_release_frame();
    s_shot_passes = 0u;
}

liot_at_result_enum_type demo_button_touchkey_screen_atcmd(
    const liot_atCommand_Input *input)
{
    char response[32];
    uint32_t scale = 2u;

    if (input == NULL)
    {
        return LIOT_AT_ERROR;
    }

    switch (input->op)
    {
        case LIOT_AT_CMD_TEST:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                    "+SCRSHOT: (1-4)");

        case LIOT_AT_CMD_READ:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK,
                                    "+SCRSHOT: (1-4)");

        case LIOT_AT_CMD_EXE:
        case LIOT_AT_CMD_SET:
            if ((input->arg != NULL) && (input->arg[0] != '\0'))
            {
                char *end = NULL;
                unsigned long value = strtoul(input->arg, &end, 10);

                if ((end == input->arg) || (*end != '\0'))
                {
                    return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
                }
                scale = (value <= 4ul) ? (uint32_t)value : 2u;
                if (scale == 0u)
                {
                    scale = 2u;
                }
            }
            demo_button_touchkey_screen_request(scale);
            (void)snprintf(response, sizeof(response), "+SCRSHOT: 1");
            return liot_atcmd_reply(input->atHandle, LIOT_AT_OK, response);

        default:
            return liot_atcmd_reply(input->atHandle, LIOT_AT_ERROR, NULL);
    }
}

/* =========================================================================
 * Task
 * ========================================================================= */

void liot_button_touchkey_demo_thread(void *argv)
{
    (void)argv;

    if (demo_button_touchkey_lcd_init() != 0)
    {
        liot_trace("%s lcd init failed\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX);
        return;
    }

    liot_rtos_timer_create(&s_tick_timer,
                           LIOT_TimerPeriodic,
                           demo_button_touchkey_tick_cb,
                           NULL);
    liot_rtos_timer_start(s_tick_timer, 1u);

    lv_init();
    if (demo_button_touchkey_disp_init() != 0)
    {
        liot_trace("%s display init failed\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX);
        return;
    }

    demo_button_touchkey_create();
    demo_button_touchkey_refresh();
    ui_scrshot_attach(demo_button_touchkey_shot_line, NULL);

    liot_trace("%s ready ring=%u\n", DEMO_BUTTON_TOUCHKEY_LOG_PREFIX,
               (unsigned)DEMO_BUTTON_PWRKEY_RING_CAP);

    while (1)
    {
        s_refresh_ms += 5u;
        if (s_refresh_ms >= DEMO_BUTTON_TOUCHKEY_REFRESH_MS)
        {
            s_refresh_ms = 0u;
            demo_button_touchkey_refresh();
        }
        demo_button_touchkey_shot_step();
        lv_task_handler();
        liot_rtos_task_sleep_ms(5u);
    }
}
