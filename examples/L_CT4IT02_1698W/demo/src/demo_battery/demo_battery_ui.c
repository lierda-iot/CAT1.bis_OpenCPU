/**
 * @file demo_battery_ui.c
 * @brief LVGL battery/charging view for L_CT4IT02_1698W (360x360 GC9B72)
 *
 * @details
 * This file is a pure *view*: it owns the panel (QSPI/GC9B72), the LVGL objects
 * and the 50 ms refresh timer, and it reads one snapshot per tick through
 * demo_battery_get_status(). It never touches the ADC, never runs a second EMA
 * and never decides the charging state - the battery service owns all of that.
 *
 * Screen: dark background, "BATTERY" title, shell + gradient fill, percentage,
 * a bolt drawn as a polygon on a small canvas (Montserrat has no FontAwesome
 * glyph, so LV_SYMBOL_CHARGE is not available without an extra font asset),
 * state text and voltage.
 *
 * Display ownership: the panel is initialised here, so this demo must not be
 * enabled together with the other LCD/LVGL demos in the same image.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-17
 * @version 1.0
 */

#include "demo_battery_ui.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "lierda_app_main.h"
#include "liot_gpio2.h"
#include "liot_lcd.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_power.h"
#include "liot_sleep.h"

#include "board_display.h"
#include "lvgl.h"

#include "battery_service.h"
#include "battery_core.h"
#include "demo_battery_ui_core.h"

#define DEMO_BAT_UI_LOG_PREFIX           "[bat_ui]"
#define DEMO_BAT_UI_HOR_RES              (360)
#define DEMO_BAT_UI_VER_RES              (360)
#define DEMO_BAT_UI_DRAW_LINES           (40)

/* Palette (RGB888, converted by lv_color_hex). */
#define DEMO_BAT_UI_COLOR_BG             (0x05070C)
#define DEMO_BAT_UI_COLOR_SHELL          (0x0B1220)
#define DEMO_BAT_UI_COLOR_BORDER         (0xD6E9F9)
#define DEMO_BAT_UI_COLOR_FILL_A         (0x22D3EE)
#define DEMO_BAT_UI_COLOR_FILL_B         (0x4ADE80)
#define DEMO_BAT_UI_COLOR_TEXT           (0xF8FAFC)
#define DEMO_BAT_UI_COLOR_MUTED          (0x64748B)
#define DEMO_BAT_UI_COLOR_CHARGING       (0x4ADE80)
#define DEMO_BAT_UI_COLOR_FULL           (0x22D3EE)
#define DEMO_BAT_UI_COLOR_IDLE           (0x94A3B8)
#define DEMO_BAT_UI_COLOR_FAULT          (0xF87171)
#define DEMO_BAT_UI_COLOR_BOLT           (0xFFD166)

/* Geometry (360x360). */
#define DEMO_BAT_UI_SHELL_W              (168)
#define DEMO_BAT_UI_SHELL_H              (84)
#define DEMO_BAT_UI_SHELL_RADIUS         (24)
#define DEMO_BAT_UI_BORDER_W             (4)
#define DEMO_BAT_UI_FILL_H               (70)
#define DEMO_BAT_UI_FILL_MAX_W           (154)
#define DEMO_BAT_UI_FILL_MIN_W           (6)
#define DEMO_BAT_UI_BOLT_GLOW_SIZE       (76)
#define DEMO_BAT_UI_BOLT_CENTER_Y        (-90)

static liot_timer_t g_demo_bat_ui_tick_timer = NULL;
static liot_lcd_handle_t g_demo_bat_ui_lcd = NULL;

static uint8_t *g_demo_bat_ui_buf0 = NULL;
static uint8_t *g_demo_bat_ui_buf1 = NULL;
static lv_disp_drv_t g_demo_bat_ui_disp_drv;
static lv_disp_draw_buf_t g_demo_bat_ui_draw_buf;

static lv_obj_t *g_demo_bat_ui_fill = NULL;
static lv_obj_t *g_demo_bat_ui_bolt = NULL;
static lv_obj_t *g_demo_bat_ui_bolt_glow = NULL;
static lv_obj_t *g_demo_bat_ui_percent_label = NULL;
static lv_obj_t *g_demo_bat_ui_status_label = NULL;
static lv_obj_t *g_demo_bat_ui_volt_label = NULL;
static lv_timer_t *g_demo_bat_ui_timer = NULL;

static demo_bat_ui_model_t g_demo_bat_ui_model;
static int g_demo_bat_ui_mv = -1;
static uint32_t g_demo_bat_ui_last_tick;
static uint32_t g_demo_bat_ui_last_seq;

static int g_demo_bat_ui_last_percent = -1;
static int g_demo_bat_ui_last_state = -1;
static int g_demo_bat_ui_last_fill_w = -1;
static int g_demo_bat_ui_last_mv = -1;

LIOT_ADD_DISPLAY(liot_gc9b72_dev);

/* =========================================================================
 * Display bring-up (same panel parameters as the other GC9B72 demos)
 * ========================================================================= */

static void demo_bat_ui_lcd_event_cb(void)
{
}

static void demo_bat_ui_tick_cb(void *ctx)
{
    (void)ctx;
    lv_tick_inc(1u);
}

static int demo_bat_ui_lcd_init(void)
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
                .cb = demo_bat_ui_lcd_event_cb,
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

    g_demo_bat_ui_lcd = board_display_lcd_init(&cfg, DEMO_BAT_UI_LOG_PREFIX);
    if (g_demo_bat_ui_lcd == NULL)
    {
        return -1;
    }

    liot_lcd_set_brightness(g_demo_bat_ui_lcd, 85);
    liot_lcd_clear_screen(g_demo_bat_ui_lcd, BLACK);
    liot_lcd_refresh(g_demo_bat_ui_lcd);
    return 0;
}

static void demo_bat_ui_flush_cb(lv_disp_drv_t *disp_drv,
                                 const lv_area_t *area,
                                 lv_color_t *color_p)
{
    liot_lcd_write(g_demo_bat_ui_lcd,
                   area->x1,
                   area->y1,
                   area->x2,
                   area->y2,
                   (uint8_t *)color_p);
    lv_disp_flush_ready(disp_drv);
}

static int demo_bat_ui_disp_init(void)
{
    lv_disp_drv_init(&g_demo_bat_ui_disp_drv);

    g_demo_bat_ui_buf0 = malloc((size_t)DEMO_BAT_UI_HOR_RES *
                                DEMO_BAT_UI_DRAW_LINES * 2u);
    g_demo_bat_ui_buf1 = malloc((size_t)DEMO_BAT_UI_HOR_RES *
                                DEMO_BAT_UI_DRAW_LINES * 2u);
    if ((g_demo_bat_ui_buf0 == NULL) || (g_demo_bat_ui_buf1 == NULL))
    {
        liot_trace("%s draw buffer alloc failed\n", DEMO_BAT_UI_LOG_PREFIX);
        return -1;
    }

    lv_disp_draw_buf_init(&g_demo_bat_ui_draw_buf,
                          g_demo_bat_ui_buf0,
                          g_demo_bat_ui_buf1,
                          (uint32_t)DEMO_BAT_UI_HOR_RES * DEMO_BAT_UI_DRAW_LINES);

    g_demo_bat_ui_disp_drv.hor_res = DEMO_BAT_UI_HOR_RES;
    g_demo_bat_ui_disp_drv.ver_res = DEMO_BAT_UI_VER_RES;
    g_demo_bat_ui_disp_drv.flush_cb = demo_bat_ui_flush_cb;
    g_demo_bat_ui_disp_drv.draw_buf = &g_demo_bat_ui_draw_buf;
    lv_disp_drv_register(&g_demo_bat_ui_disp_drv);
    return 0;
}

/* =========================================================================
 * UI construction
 * ========================================================================= */

static lv_obj_t *demo_bat_ui_create_label(lv_obj_t *parent,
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
    lv_obj_set_style_text_font(label, font, 0);
    lv_obj_set_style_text_color(label, lv_color_hex(color), 0);
    return label;
}

static void demo_bat_ui_bolt_create(lv_obj_t *parent)
{
    /*
     * Use the LVGL FontAwesome charge glyph instead of a canvas polygon: the
     * glyph is anti-aliased and matches the verified ui-watch screen. A soft
     * halo behind it makes the bolt readable on the near-black background.
     */
    g_demo_bat_ui_bolt_glow = lv_obj_create(parent);
    if (g_demo_bat_ui_bolt_glow != NULL)
    {
        lv_obj_remove_style_all(g_demo_bat_ui_bolt_glow);
        lv_obj_set_size(g_demo_bat_ui_bolt_glow,
                        DEMO_BAT_UI_BOLT_GLOW_SIZE,
                        DEMO_BAT_UI_BOLT_GLOW_SIZE);
        lv_obj_set_style_radius(g_demo_bat_ui_bolt_glow, LV_RADIUS_CIRCLE, 0);
        lv_obj_set_style_bg_color(g_demo_bat_ui_bolt_glow,
                                  lv_color_hex(DEMO_BAT_UI_COLOR_BOLT), 0);
        lv_obj_set_style_bg_opa(g_demo_bat_ui_bolt_glow, 28, 0);
        lv_obj_set_style_border_width(g_demo_bat_ui_bolt_glow, 2, 0);
        lv_obj_set_style_border_color(g_demo_bat_ui_bolt_glow,
                                      lv_color_hex(DEMO_BAT_UI_COLOR_BOLT), 0);
        lv_obj_set_style_border_opa(g_demo_bat_ui_bolt_glow, 110, 0);
        lv_obj_align(g_demo_bat_ui_bolt_glow, LV_ALIGN_CENTER, 0,
                     DEMO_BAT_UI_BOLT_CENTER_Y);
        lv_obj_add_flag(g_demo_bat_ui_bolt_glow, LV_OBJ_FLAG_HIDDEN);
    }

    g_demo_bat_ui_bolt = demo_bat_ui_create_label(parent,
                                                  LV_SYMBOL_CHARGE,
                                                  &lv_font_montserrat_48,
                                                  DEMO_BAT_UI_COLOR_BOLT);
    if (g_demo_bat_ui_bolt != NULL)
    {
        lv_obj_align(g_demo_bat_ui_bolt, LV_ALIGN_CENTER, 0,
                     DEMO_BAT_UI_BOLT_CENTER_Y);
        lv_obj_add_flag(g_demo_bat_ui_bolt, LV_OBJ_FLAG_HIDDEN);
    }
}

static void demo_bat_ui_create(void)
{
    lv_obj_t *scr = lv_scr_act();
    lv_obj_t *title = NULL;
    lv_obj_t *shell = NULL;
    lv_obj_t *cap = NULL;

    lv_obj_clear_flag(scr, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_bg_color(scr, lv_color_hex(DEMO_BAT_UI_COLOR_BG), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);

    title = demo_bat_ui_create_label(scr,
                                     "BATTERY",
                                     &lv_font_montserrat_16,
                                     DEMO_BAT_UI_COLOR_MUTED);
    if (title != NULL)
    {
        lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 26);
        lv_obj_set_style_text_letter_space(title, 8, 0);
    }

    demo_bat_ui_bolt_create(scr);

    shell = lv_obj_create(scr);
    if (shell != NULL)
    {
        lv_obj_remove_style_all(shell);
        lv_obj_set_size(shell, DEMO_BAT_UI_SHELL_W, DEMO_BAT_UI_SHELL_H);
        lv_obj_set_style_radius(shell, DEMO_BAT_UI_SHELL_RADIUS, 0);
        lv_obj_set_style_bg_color(shell, lv_color_hex(DEMO_BAT_UI_COLOR_SHELL), 0);
        lv_obj_set_style_bg_opa(shell, LV_OPA_COVER, 0);
        lv_obj_set_style_border_width(shell, DEMO_BAT_UI_BORDER_W, 0);
        lv_obj_set_style_border_color(shell, lv_color_hex(DEMO_BAT_UI_COLOR_BORDER), 0);
        lv_obj_set_style_border_opa(shell, LV_OPA_COVER, 0);
        lv_obj_set_style_pad_all(shell, 0, 0);
        lv_obj_align(shell, LV_ALIGN_CENTER, 0, 0);

        cap = lv_obj_create(scr);
        if (cap != NULL)
        {
            lv_obj_remove_style_all(cap);
            lv_obj_set_size(cap, 10, 30);
            lv_obj_set_style_radius(cap, 3, 0);
            lv_obj_set_style_bg_color(cap, lv_color_hex(DEMO_BAT_UI_COLOR_BORDER), 0);
            lv_obj_set_style_bg_opa(cap, LV_OPA_COVER, 0);
            lv_obj_align_to(cap, shell, LV_ALIGN_OUT_RIGHT_MID, 2, 0);
        }

        g_demo_bat_ui_fill = lv_obj_create(shell);
        if (g_demo_bat_ui_fill != NULL)
        {
            lv_obj_remove_style_all(g_demo_bat_ui_fill);
            lv_obj_set_height(g_demo_bat_ui_fill, DEMO_BAT_UI_FILL_H);
            lv_obj_set_width(g_demo_bat_ui_fill, 0);
            lv_obj_set_style_radius(g_demo_bat_ui_fill,
                                    DEMO_BAT_UI_SHELL_RADIUS - 6, 0);
            lv_obj_set_style_bg_color(g_demo_bat_ui_fill,
                                      lv_color_hex(DEMO_BAT_UI_COLOR_FILL_A), 0);
            lv_obj_set_style_bg_grad_color(g_demo_bat_ui_fill,
                                           lv_color_hex(DEMO_BAT_UI_COLOR_FILL_B), 0);
            lv_obj_set_style_bg_grad_dir(g_demo_bat_ui_fill, LV_GRAD_DIR_HOR, 0);
            lv_obj_set_style_bg_opa(g_demo_bat_ui_fill, LV_OPA_COVER, 0);
            lv_obj_align(g_demo_bat_ui_fill, LV_ALIGN_LEFT_MID, 7, 0);
            lv_obj_add_flag(g_demo_bat_ui_fill, LV_OBJ_FLAG_HIDDEN);
        }

        g_demo_bat_ui_percent_label =
            demo_bat_ui_create_label(shell,
                                     "--",
                                     &lv_font_montserrat_48,
                                     DEMO_BAT_UI_COLOR_TEXT);
        if (g_demo_bat_ui_percent_label != NULL)
        {
            lv_obj_align(g_demo_bat_ui_percent_label, LV_ALIGN_CENTER, 0, 0);
        }
    }

    g_demo_bat_ui_status_label =
        demo_bat_ui_create_label(scr,
                                 "SYNCING",
                                 &lv_font_montserrat_16,
                                 DEMO_BAT_UI_COLOR_IDLE);
    if (g_demo_bat_ui_status_label != NULL)
    {
        lv_obj_align(g_demo_bat_ui_status_label, LV_ALIGN_CENTER, 0, 66);
        lv_obj_set_style_text_letter_space(g_demo_bat_ui_status_label, 2, 0);
    }

    g_demo_bat_ui_volt_label =
        demo_bat_ui_create_label(scr, "-- V", &lv_font_montserrat_14,
                                 DEMO_BAT_UI_COLOR_MUTED);
    if (g_demo_bat_ui_volt_label != NULL)
    {
        lv_obj_align(g_demo_bat_ui_volt_label, LV_ALIGN_CENTER, 0, 98);
    }
}

/* =========================================================================
 * View update
 * ========================================================================= */

static uint32_t demo_bat_ui_state_color(int chg)
{
    if (chg == DEMO_BAT_CHG_CHARGING)
    {
        return DEMO_BAT_UI_COLOR_CHARGING;
    }
    if (chg == DEMO_BAT_CHG_FULL)
    {
        return DEMO_BAT_UI_COLOR_FULL;
    }
    if (chg == DEMO_BAT_CHG_FAULT)
    {
        return DEMO_BAT_UI_COLOR_FAULT;
    }
    return DEMO_BAT_UI_COLOR_IDLE;
}

static void demo_bat_ui_update_view(const demo_bat_ui_view_t *view,
                                    int mv,
                                    bool valid)
{
    int fill_w = (DEMO_BAT_UI_FILL_MAX_W * view->fill_permille) /
                 DEMO_BAT_UI_FILL_PERMILLE_MAX;
    char text[24];
    lv_opa_t bolt_opa;
    int triangle;

    if (g_demo_bat_ui_fill != NULL)
    {
        if ((fill_w < DEMO_BAT_UI_FILL_MIN_W) || !valid)
        {
            lv_obj_add_flag(g_demo_bat_ui_fill, LV_OBJ_FLAG_HIDDEN);
            g_demo_bat_ui_last_fill_w = -1;
        }
        else
        {
            lv_obj_clear_flag(g_demo_bat_ui_fill, LV_OBJ_FLAG_HIDDEN);
            if (fill_w != g_demo_bat_ui_last_fill_w)
            {
                lv_obj_set_width(g_demo_bat_ui_fill, fill_w);
                g_demo_bat_ui_last_fill_w = fill_w;
            }
        }
    }

    if (g_demo_bat_ui_percent_label != NULL)
    {
        if (!valid)
        {
            if (g_demo_bat_ui_last_percent != -1)
            {
                lv_label_set_text(g_demo_bat_ui_percent_label, "--");
                g_demo_bat_ui_last_percent = -1;
            }
        }
        else if (view->percent != g_demo_bat_ui_last_percent)
        {
            (void)snprintf(text, sizeof(text), "%d%%", view->percent);
            lv_label_set_text(g_demo_bat_ui_percent_label, text);
            g_demo_bat_ui_last_percent = view->percent;
        }
    }

    if (g_demo_bat_ui_status_label != NULL)
    {
        int state = valid ? view->chg : -1;

        if (state != g_demo_bat_ui_last_state)
        {
            if (!valid)
            {
                lv_label_set_text(g_demo_bat_ui_status_label, "SYNCING");
                lv_obj_set_style_text_color(g_demo_bat_ui_status_label,
                                            lv_color_hex(DEMO_BAT_UI_COLOR_IDLE), 0);
            }
            else
            {
                lv_label_set_text(g_demo_bat_ui_status_label,
                                  demo_bat_chg_text((demo_bat_chg_state_e)state));
                lv_obj_set_style_text_color(g_demo_bat_ui_status_label,
                                            lv_color_hex(demo_bat_ui_state_color(state)), 0);
            }
            g_demo_bat_ui_last_state = state;
        }
    }

    if (g_demo_bat_ui_bolt != NULL)
    {
        bool show_bolt = valid && view->bolt_visible;

        if (!show_bolt)
        {
            lv_obj_add_flag(g_demo_bat_ui_bolt, LV_OBJ_FLAG_HIDDEN);
            if (g_demo_bat_ui_bolt_glow != NULL)
            {
                lv_obj_add_flag(g_demo_bat_ui_bolt_glow, LV_OBJ_FLAG_HIDDEN);
            }
        }
        else
        {
            lv_obj_clear_flag(g_demo_bat_ui_bolt, LV_OBJ_FLAG_HIDDEN);
            if (g_demo_bat_ui_bolt_glow != NULL)
            {
                lv_obj_clear_flag(g_demo_bat_ui_bolt_glow, LV_OBJ_FLAG_HIDDEN);
            }

            if (view->chg == DEMO_BAT_CHG_CHARGING)
            {
                /* Triangle wave 0..10: bolt 128..248, halo 20..50. */
                triangle = (view->pulse_phase <= (DEMO_BAT_UI_PULSE_STEPS / 2)) ?
                           view->pulse_phase :
                           (DEMO_BAT_UI_PULSE_STEPS - view->pulse_phase);
                bolt_opa = (lv_opa_t)(128 + (triangle * 12));
                if (g_demo_bat_ui_bolt_glow != NULL)
                {
                    lv_obj_set_style_bg_opa(g_demo_bat_ui_bolt_glow,
                                            (lv_opa_t)(20 + (triangle * 3)), 0);
                    lv_obj_set_style_border_opa(g_demo_bat_ui_bolt_glow,
                                                (lv_opa_t)(80 + (triangle * 8)), 0);
                }
            }
            else
            {
                /* FULL keeps the bolt steady and bright. */
                bolt_opa = LV_OPA_COVER;
                if (g_demo_bat_ui_bolt_glow != NULL)
                {
                    lv_obj_set_style_bg_opa(g_demo_bat_ui_bolt_glow, 28, 0);
                    lv_obj_set_style_border_opa(g_demo_bat_ui_bolt_glow, 110, 0);
                }
            }
            lv_obj_set_style_text_opa(g_demo_bat_ui_bolt, bolt_opa, 0);
        }
    }

    if (g_demo_bat_ui_volt_label != NULL)
    {
        int shown_mv = valid ? mv : -1;

        if (shown_mv != g_demo_bat_ui_last_mv)
        {
            if (shown_mv >= 0)
            {
                (void)snprintf(text, sizeof(text), "%d.%02d V",
                               shown_mv / 1000,
                               (shown_mv % 1000) / 10);
            }
            else
            {
                (void)snprintf(text, sizeof(text), "-- V");
            }
            lv_label_set_text(g_demo_bat_ui_volt_label, text);
            g_demo_bat_ui_last_mv = shown_mv;
        }
    }
}

static void demo_bat_ui_timer_cb(lv_timer_t *timer)
{
    demo_bat_status_t status;
    demo_bat_ui_view_t view;
    uint32_t now;
    uint32_t dt;
    bool valid;

    (void)timer;

    now = liot_rtos_get_system_tick();
    dt = now - g_demo_bat_ui_last_tick;
    g_demo_bat_ui_last_tick = now;

    demo_battery_get_status(&status);
    valid = (status.seq != 0u);

    if (valid)
    {
        if (status.seq != g_demo_bat_ui_last_seq)
        {
            g_demo_bat_ui_last_seq = status.seq;
            g_demo_bat_ui_mv = status.mv;
        }
        demo_bat_ui_model_update(&g_demo_bat_ui_model,
                                 status.percent,
                                 (int)status.chg,
                                 dt);
    }

    demo_bat_ui_view(&g_demo_bat_ui_model, &view);
    demo_bat_ui_update_view(&view, g_demo_bat_ui_mv, valid);
}

/* =========================================================================
 * Public entry
 * ========================================================================= */

void liot_battery_ui_demo_thread(void *argv)
{
    demo_bat_status_t status;
    demo_bat_ui_view_t view;
    int percent = 0;
    int chg = DEMO_BAT_CHG_IDLE;

    (void)argv;

    liot_trace("%s start\n", DEMO_BAT_UI_LOG_PREFIX);

    if (demo_bat_ui_lcd_init() != 0)
    {
        liot_trace("%s lcd init failed, demo stopped\n", DEMO_BAT_UI_LOG_PREFIX);
        return;
    }

    liot_rtos_timer_create(&g_demo_bat_ui_tick_timer,
                           LIOT_TimerPeriodic,
                           demo_bat_ui_tick_cb,
                           NULL);
    liot_rtos_timer_start(g_demo_bat_ui_tick_timer, 1u);

    lv_init();
    if (demo_bat_ui_disp_init() != 0)
    {
        liot_trace("%s display buffer init failed, demo stopped\n",
                   DEMO_BAT_UI_LOG_PREFIX);
        return;
    }

    /* The service may not have published its first sample yet; SYNCING is honest. */
    demo_battery_get_status(&status);
    if (status.seq != 0u)
    {
        percent = status.percent;
        chg = (int)status.chg;
        g_demo_bat_ui_mv = status.mv;
        g_demo_bat_ui_last_seq = status.seq;
    }
    demo_bat_ui_model_init(&g_demo_bat_ui_model, percent, chg);

    demo_bat_ui_create();
    g_demo_bat_ui_timer = lv_timer_create(demo_bat_ui_timer_cb,
                                          DEMO_BAT_UI_TICK_MS,
                                          NULL);
    if (g_demo_bat_ui_timer == NULL)
    {
        liot_trace("%s lv_timer_create failed\n", DEMO_BAT_UI_LOG_PREFIX);
        return;
    }

    g_demo_bat_ui_last_tick = liot_rtos_get_system_tick();
    demo_bat_ui_view(&g_demo_bat_ui_model, &view);
    demo_bat_ui_update_view(&view, g_demo_bat_ui_mv, status.seq != 0u);

    liot_trace("%s ready\n", DEMO_BAT_UI_LOG_PREFIX);

    while (1)
    {
        lv_task_handler();
        liot_rtos_task_sleep_ms(5u);
    }
}
