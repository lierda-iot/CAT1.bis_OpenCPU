/*
 * ui_widgets.c - panel bring-up and the six page primitives.
 *
 * The bring-up sequence is the one demo_progress_bar, demo_battery_ui and
 * demo_boot_splash_panel each carried a copy of: the same GC9B72 over QSPI, the
 * same backlight PWM pin, the same two 40-line draw buffers, the same 1 ms
 * LVGL tick. Copying it a fourth time is what this file exists to stop.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_widgets.h"

#include "ui_place.h"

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

/* The panel descriptor lives in the base package; this macro is how every LCD
 * demo pulls it in (same line in demo_progress_bar/demo_battery_ui). */
LIOT_ADD_DISPLAY(liot_gc9b72_dev);

/* Panel wiring, identical in the three existing screen demos. */
#define UI_PANEL_BL_PIN             100
#define UI_PANEL_RST_PIN            78
#define UI_PANEL_RST_DELAY          100
#define UI_PANEL_QSPI_INSTRUCTION   0x32

/* Draw-buffer granularity: 40 lines is what the accepted pages use, and it
 * bounds the RAM a page needs to 360 * 40 * 2 * 2 bytes for both buffers. */
#define UI_DRAW_LINES               40

static liot_lcd_handle_t g_ui_lcd = NULL;
static liot_timer_t g_ui_tick_timer = NULL;
static uint8_t *g_ui_buf0 = NULL;
static uint8_t *g_ui_buf1 = NULL;
static lv_disp_drv_t g_ui_disp_drv;
static lv_disp_draw_buf_t g_ui_draw_buf;

/* Mask bookkeeping. The panel is round, so a flush block that crosses the rim
 * carries pixels nobody will ever see; they are zeroed before the panel write.
 * The counters exist to prove the path runs and to compare the count against
 * the geometry: a full repaint must clip exactly "panel area - disc area"
 * pixels, and that number is asserted in the host test. */
static uint32_t g_ui_mask_clipped = 0u;
static uint32_t g_ui_mask_flushed = 0u;
static bool g_ui_mask_report = false;

static void ui_lcd_event_cb(void)
{
}

static void ui_lvgl_tick_cb(void *ctx)
{
    (void)ctx;
    lv_tick_inc(1u);
}

/* True when the whole block is inside the circle, so nothing has to be masked.
 * The disc is convex, so checking the four corners decides it exactly. */
static bool ui_flush_inside(const lv_area_t *area)
{
    return ui_disc_within(area->x1, area->y1)
        && ui_disc_within(area->x2, area->y1)
        && ui_disc_within(area->x1, area->y2)
        && ui_disc_within(area->x2, area->y2);
}

/* Zero the pixels of this block that fall outside the circle. Rows fully inside
 * the rim are left untouched, which is the common case: a page that stays in
 * the inscribed square pays four corner checks per block and nothing else. */
static void ui_flush_mask(const lv_area_t *area, lv_color_t *color_p)
{
    const int32_t width = lv_area_get_width(area);
    int32_t row;

    for (row = area->y1; row <= area->y2; ++row)
    {
        lv_color_t *line = &color_p[((row - area->y1) * width)];
        int32_t first;
        int32_t last;
        int32_t left;
        int32_t right;

        if (!ui_disc_span(row, &first, &last))
        {
            /* Nothing of this row is visible. */
            memset(line, 0, (size_t)width * sizeof(lv_color_t));
            g_ui_mask_clipped += (uint32_t)width;
            continue;
        }

        left = (first > area->x1) ? first : area->x1;
        right = (last < area->x2) ? last : area->x2;
        if (left > area->x1)
        {
            memset(line, 0,
                   (size_t)(left - area->x1) * sizeof(lv_color_t));
            g_ui_mask_clipped += (uint32_t)(left - area->x1);
        }
        if (right < area->x2)
        {
            memset(&line[right + 1 - area->x1], 0,
                   (size_t)(area->x2 - right) * sizeof(lv_color_t));
            g_ui_mask_clipped += (uint32_t)(area->x2 - right);
        }
    }
}

/* Where the shot encoder sends its text: the log port, one line at a time. */
static void ui_scrshot_line(void *ctx, const char *line)
{
    (void)ctx;
    liot_trace("%s\n", line);
}

/* The panel is fed over 4-lane QSPI in 32-bit words. A dirty box that starts on
 * an odd column, or has an odd width, leaves the source pointer 2-byte aligned
 * and the write shifts every pixel pair: the block shows as a vertical colour
 * bar. Snap outwards so the panel never sees such a box. LVGL calls the
 * rounder before rendering, so the extra column is really repainted. */
static void ui_flush_rounder(lv_disp_drv_t *disp_drv, lv_area_t *area)
{
    (void)disp_drv;
    if (area == NULL)
    {
        return;
    }

    area->x1 &= ~1;
    area->y1 &= ~1;
    area->x2 |= 1;
    area->y2 |= 1;

    if (area->x1 < 0)
    {
        area->x1 = 0;
    }
    if (area->y1 < 0)
    {
        area->y1 = 0;
    }
    if (area->x2 > (lv_coord_t)(UI_SCREEN_W - 1))
    {
        area->x2 = (lv_coord_t)(UI_SCREEN_W - 1);
    }
    if (area->y2 > (lv_coord_t)(UI_SCREEN_H - 1))
    {
        area->y2 = (lv_coord_t)(UI_SCREEN_H - 1);
    }
}

static void ui_flush_cb(lv_disp_drv_t *disp_drv, const lv_area_t *area,
                        lv_color_t *color_p)
{
    const int32_t width = lv_area_get_width(area);
    const int32_t height = lv_area_get_height(area);

    /* Audit what the panel is about to receive (after the rounder). With the
     * rounder on, all four bits stay zero; with it off, the counter shows which
     * condition fired instead of leaving the field to guess from a photo. */
    ui_scrshot_watch_area(area->x1, area->y1, area->x2, area->y2);

    g_ui_mask_flushed += (uint32_t)(width * height);
    if (!ui_flush_inside(area))
    {
        ui_flush_mask(area, color_p);
    }

    /* After the mask, so a capture records what the panel actually gets. */
    if (ui_scrshot_armed())
    {
        ui_scrshot_feed(area->x1, area->y1, area->x2, area->y2, color_p,
                     width * (int32_t)sizeof(lv_color_t));
    }

    liot_lcd_write(g_ui_lcd,
                   area->x1,
                   area->y1,
                   area->x2,
                   area->y2,
                   (uint8_t *)color_p);
    lv_disp_flush_ready(disp_drv);

    /* One line per requested repaint, then quiet: the evidence that the mask
     * ran, and the number a test can check against the geometry. */
    if (g_ui_mask_report
        && (g_ui_mask_flushed >= ((uint32_t)UI_SCREEN_W * (uint32_t)UI_SCREEN_H)))
    {
        g_ui_mask_report = false;
        liot_trace("mask full=%u clipped=%u\n",
                   (unsigned int)g_ui_mask_flushed,
                   (unsigned int)g_ui_mask_clipped);
    }
}

static int ui_lcd_init(const char *log_prefix)
{
    liot_hal_lcdDev_t *lcd_dev = &liot_gc9b72_dev;
    liot_lcd_config_t cfg = {
        .interface = {
            .type = LIOT_LCD_INTERFACE_QSPI,
            .qspi = {
                .num = LIOT_LSPI_PORT2,
                .cmd_line = LIOT_QSPI_DATA_LINE_1,
                .data_line = LIOT_QSPI_DATA_LINE_4,
                .instruction = UI_PANEL_QSPI_INSTRUCTION,
                .speed = LIOT_LSPI_51MHZ,
                .sync = true,
                .cs = LIOT_LSPI_CS0,
                .cb = ui_lcd_event_cb,
            },
            .blk.type = LIOT_LCD_BACKLIGHT_PWM,
            .blk.pin = UI_PANEL_BL_PIN,
            .blk.pwm_num = LIOT_PWM_0,
            .rst.pin = UI_PANEL_RST_PIN,
            .rst.delay = UI_PANEL_RST_DELAY,
        },
        .lcdDev = lcd_dev,
    };
    LiotSleepModeCfg_t mode_cfg = {LIOT_SLEEP_MODE_NORMAL};

    Liot_AonPowerCtl(true);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    Liot_SleepSetMode(&mode_cfg);

    /* The two GPIOs are the panel's 3.3 V / data enables; every screen demo
     * drives them high before the panel init. */
    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);

    g_ui_lcd = board_display_lcd_init(&cfg, log_prefix);
    if (g_ui_lcd == NULL)
    {
        liot_trace("%s lcd init failed\n", log_prefix);
        return -1;
    }

    liot_lcd_set_brightness(g_ui_lcd, UI_BACKLIGHT_FULL);
    liot_lcd_clear_screen(g_ui_lcd, BLACK);
    liot_lcd_refresh(g_ui_lcd);
    return 0;
}

static int ui_disp_init(const char *log_prefix)
{
    lv_disp_drv_init(&g_ui_disp_drv);

    g_ui_buf0 = malloc((size_t)UI_SCREEN_W * UI_DRAW_LINES * 2u);
    g_ui_buf1 = malloc((size_t)UI_SCREEN_W * UI_DRAW_LINES * 2u);
    if ((g_ui_buf0 == NULL) || (g_ui_buf1 == NULL))
    {
        liot_trace("%s draw buffer alloc failed\n", log_prefix);
        return -1;
    }

    lv_disp_draw_buf_init(&g_ui_draw_buf, g_ui_buf0, g_ui_buf1,
                          (uint32_t)UI_SCREEN_W * UI_DRAW_LINES);

    g_ui_disp_drv.hor_res = UI_SCREEN_W;
    g_ui_disp_drv.ver_res = UI_SCREEN_H;
    g_ui_disp_drv.rounder_cb = ui_flush_rounder;
    g_ui_disp_drv.flush_cb = ui_flush_cb;
    g_ui_disp_drv.draw_buf = &g_ui_draw_buf;
    lv_disp_drv_register(&g_ui_disp_drv);
    return 0;
}

int ui_panel_begin(const char *log_prefix)
{
    const char *tag = (log_prefix != NULL) ? log_prefix : "[ui]";

    if (ui_lcd_init(tag) != 0)
    {
        return -1;
    }

    /* 1 ms LVGL tick, on its own periodic timer, exactly as the accepted pages
     * do it: the page thread owns lv_task_handler() and must not also own the
     * tick, or a slow frame would stretch the tick. */
    liot_rtos_timer_create(&g_ui_tick_timer, LIOT_TimerPeriodic,
                           ui_lvgl_tick_cb, NULL);
    liot_rtos_timer_start(g_ui_tick_timer, 1u);

    lv_init();
    if (ui_disp_init(tag) != 0)
    {
        return -1;
    }
    ui_scrshot_attach(ui_scrshot_line, NULL);
    return 0;
}

lv_obj_t *ui_screen_begin(void)
{
    lv_obj_t *scr = lv_scr_act();

    if (scr == NULL)
    {
        return NULL;
    }
    lv_obj_set_style_bg_color(scr, lv_color_hex(UI_COLOR_BG), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
    return scr;
}

lv_obj_t *ui_screen_new(void)
{
    lv_obj_t *scr = lv_obj_create(NULL);

    if (scr == NULL)
    {
        return NULL;
    }
    /* Same two lines ui_screen_begin() applies, so a page drawn on its own
     * screen is pixel-identical to the same page drawn on the active one. */
    lv_obj_set_style_bg_color(scr, lv_color_hex(UI_COLOR_BG), 0);
    lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
    return scr;
}

int ui_screen_reset(void)
{
    lv_obj_t *scr = lv_scr_act();

    if (scr == NULL)
    {
        return -1;
    }

    /* lv_obj_clean() frees the children and their styles; the screen itself
     * stays, so the next page does not have to create one. */
    lv_obj_clean(scr);

    /* A new page means a new full repaint: restart the mask counters and ask
     * the flush path to report once it has covered the whole panel. */
    g_ui_mask_clipped = 0u;
    g_ui_mask_flushed = 0u;
    g_ui_mask_report = true;
    return 0;
}

bool ui_scrshot_capture(void)
{
    lv_obj_t *scr = lv_scr_act();

    if (scr == NULL)
    {
        return false;
    }
    if (!ui_scrshot_begin((int32_t)UI_SCREEN_W, (int32_t)UI_SCREEN_H))
    {
        return false;
    }

    /* A partial refresh would leave last page's pixels in the buffer, so the
     * whole screen is invalidated and drawn now, in this task. */
    lv_obj_invalidate(scr);
    lv_refr_now(NULL);
    return ui_scrshot_finish();
}

void ui_backlight_set(uint8_t percent)
{
    if (g_ui_lcd == NULL)
    {
        return;
    }
    if (percent > 100u)
    {
        percent = 100u;
    }
    (void)liot_lcd_set_brightness(g_ui_lcd, percent);
}

static lv_obj_t *ui_label(lv_obj_t *parent, const char *text,
                          const lv_font_t *font, uint32_t color)
{
    lv_obj_t *label;

    if (parent == NULL)
    {
        return NULL;
    }
    label = lv_label_create(parent);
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

lv_obj_t *ui_title(lv_obj_t *parent, const char *text)
{
    lv_obj_t *label = ui_label(parent, text, UI_FONT_TITLE, UI_COLOR_MUTED);

    if (label != NULL)
    {
        lv_obj_align(label, LV_ALIGN_TOP_MID, 0, UI_LAYOUT_TITLE_Y);
    }
    return label;
}

lv_obj_t *ui_metric(lv_obj_t *parent, const char *text)
{
    lv_obj_t *label = ui_label(parent, text, UI_FONT_DISPLAY, UI_COLOR_TEXT);

    if (label != NULL)
    {
        lv_obj_align(label, LV_ALIGN_CENTER, 0, UI_LAYOUT_BIG_Y);
    }
    return label;
}

lv_obj_t *ui_hint(lv_obj_t *parent, const char *text)
{
    lv_obj_t *label = ui_label(parent, text, UI_FONT_BODY, UI_COLOR_MUTED);

    if (label != NULL)
    {
        lv_obj_align(label, LV_ALIGN_BOTTOM_MID, 0, UI_LAYOUT_HINT_Y);
    }
    return label;
}

static lv_obj_t *ui_shape(lv_obj_t *parent, ui_box_t box, uint32_t color,
                           int32_t radius)
{
    lv_obj_t *obj;

    if ((parent == NULL) || (box.w <= 0) || (box.h <= 0))
    {
        return NULL;
    }
    obj = lv_obj_create(parent);
    if (obj == NULL)
    {
        return NULL;
    }
    lv_obj_set_pos(obj, (lv_coord_t)box.x, (lv_coord_t)box.y);
    lv_obj_set_size(obj, (lv_coord_t)box.w, (lv_coord_t)box.h);
    lv_obj_clear_flag(obj, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_style_bg_color(obj, lv_color_hex(color), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_border_width(obj, 0, LV_PART_MAIN);
    lv_obj_set_style_pad_all(obj, 0, LV_PART_MAIN);
    lv_obj_set_style_radius(obj, (lv_coord_t)radius, LV_PART_MAIN);
    return obj;
}

lv_obj_t *ui_card(lv_obj_t *parent, ui_box_t box)
{
    return ui_shape(parent, box, UI_COLOR_SURFACE, UI_RADIUS_MD);
}

lv_obj_t *ui_pill(lv_obj_t *parent, ui_box_t box)
{
    return ui_shape(parent, box, UI_COLOR_ACCENT, ui_place_pill_radius(box.h));
}

lv_obj_t *ui_ring(lv_obj_t *parent, ui_box_t box, int32_t thickness)
{
    lv_obj_t *arc;
    const int32_t width = ui_place_ring_width(box, thickness);

    if ((parent == NULL) || (box.w <= 0) || (box.h <= 0) || (width <= 0))
    {
        return NULL;
    }
    arc = lv_arc_create(parent);
    if (arc == NULL)
    {
        return NULL;
    }
    lv_obj_set_pos(arc, (lv_coord_t)box.x, (lv_coord_t)box.y);
    lv_obj_set_size(arc, (lv_coord_t)box.w, (lv_coord_t)box.h);
    lv_obj_clear_flag(arc, LV_OBJ_FLAG_CLICKABLE);
    lv_arc_set_range(arc, 0, 1000);
    lv_arc_set_bg_angles(arc, 0, 360);
    lv_arc_set_rotation(arc, 270);
    lv_arc_set_angles(arc, 0, 0);
    lv_arc_set_value(arc, 0);
    lv_obj_remove_style(arc, NULL, LV_PART_KNOB);
    lv_obj_set_style_arc_width(arc, (lv_coord_t)width, LV_PART_MAIN);
    lv_obj_set_style_arc_width(arc, (lv_coord_t)width, LV_PART_INDICATOR);
    lv_obj_set_style_arc_color(arc, lv_color_hex(UI_COLOR_RING_TRACK),
                               LV_PART_MAIN);
    lv_obj_set_style_arc_color(arc, lv_color_hex(UI_COLOR_ACCENT),
                               LV_PART_INDICATOR);
    lv_obj_set_style_arc_rounded(arc, false, LV_PART_MAIN);
    lv_obj_set_style_arc_rounded(arc, false, LV_PART_INDICATOR);
    lv_obj_set_style_bg_opa(arc, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_style_border_width(arc, 0, LV_PART_MAIN);
    return arc;
}

void ui_ring_set(lv_obj_t *ring, int32_t percent)
{
    if (percent < 0) percent = 0;
    if (percent > 100) percent = 100;
    ui_ring_set_permille(ring, percent * 10);
}

void ui_ring_set_permille(lv_obj_t *ring, int32_t permille)
{
    if (ring == NULL)
    {
        return;
    }
    lv_arc_set_value(ring,
                     (permille < 0) ? 0 : ((permille > 1000) ? 1000 : permille));
}

void ui_ring_set_color(lv_obj_t *ring, uint32_t rgb)
{
    if (ring == NULL)
    {
        return;
    }
    lv_obj_set_style_arc_color(ring, lv_color_hex(rgb), LV_PART_INDICATOR);
}

lv_obj_t *ui_badge(lv_obj_t *parent, ui_box_t box, const char *text)
{
    lv_obj_t *badge = ui_shape(parent, box, UI_COLOR_ACCENT_ALT,
                               ui_place_pill_radius(box.h));
    lv_obj_t *label;

    if (badge == NULL)
    {
        return NULL;
    }
    label = ui_label(badge, (text == NULL) ? "" : text, UI_FONT_CAPTION,
                     UI_COLOR_BG);
    if (label != NULL)
    {
        lv_obj_center(label);
    }
    return badge;
}

void ui_badge_set(lv_obj_t *badge, const char *text)
{
    lv_obj_t *label;

    if (badge == NULL)
    {
        return;
    }
    label = lv_obj_get_child(badge, 0);
    if (label == NULL)
    {
        return;
    }
    lv_label_set_text(label, (text == NULL) ? "" : text);
    lv_obj_center(label);
}

void ui_badge_set_color(lv_obj_t *badge, uint32_t rgb)
{
    if (badge == NULL)
    {
        return;
    }
    lv_obj_set_style_bg_color(badge, lv_color_hex(rgb), 0);
}

lv_obj_t *ui_page_index(lv_obj_t *parent, const char *text)
{
    lv_obj_t *label = ui_label(parent, text, UI_FONT_CAPTION, UI_COLOR_MUTED);

    if (label != NULL)
    {
        lv_obj_align(label, LV_ALIGN_TOP_MID, 0, UI_LAYOUT_INDEX_Y);
    }
    return label;
}

lv_obj_t *ui_bar(lv_obj_t *parent, int32_t max_value)
{
    lv_obj_t *bar;

    if (parent == NULL)
    {
        return NULL;
    }
    bar = lv_bar_create(parent);
    if (bar == NULL)
    {
        return NULL;
    }
    lv_obj_set_size(bar, UI_BAR_W, UI_BAR_H);
    lv_obj_align(bar, LV_ALIGN_CENTER, 0, UI_LAYOUT_BAR_Y);
    lv_bar_set_range(bar, 0, max_value);
    lv_bar_set_value(bar, 0, LV_ANIM_OFF);
    lv_obj_set_style_bg_color(bar, lv_color_hex(UI_COLOR_SURFACE),
                              LV_PART_MAIN);
    lv_obj_set_style_bg_opa(bar, LV_OPA_COVER, LV_PART_MAIN);
    lv_obj_set_style_radius(bar, LV_RADIUS_CIRCLE, LV_PART_MAIN);
    lv_obj_set_style_bg_color(bar, lv_color_hex(UI_COLOR_ACCENT),
                              LV_PART_INDICATOR);
    lv_obj_set_style_bg_opa(bar, LV_OPA_COVER, LV_PART_INDICATOR);
    lv_obj_set_style_radius(bar, LV_RADIUS_CIRCLE, LV_PART_INDICATOR);
    return bar;
}

void ui_bar_set(lv_obj_t *bar, int32_t value, bool accent_alt)
{
    uint32_t color = accent_alt ? UI_COLOR_ACCENT_ALT : UI_COLOR_ACCENT;

    if (bar == NULL)
    {
        return;
    }
    lv_bar_set_value(bar, value, LV_ANIM_OFF);
    lv_obj_set_style_bg_color(bar, lv_color_hex(color), LV_PART_INDICATOR);
}

lv_obj_t *ui_list_row(lv_obj_t *parent, const char *text, bool selected)
{
    lv_obj_t *row;
    lv_obj_t *label;

    if (parent == NULL)
    {
        return NULL;
    }
    row = lv_obj_create(parent);
    if (row == NULL)
    {
        return NULL;
    }
    lv_obj_set_size(row, UI_LIST_ROW_W, UI_LIST_ROW_H);
    lv_obj_set_style_radius(row, UI_RADIUS_MD, 0);
    lv_obj_set_style_bg_color(row, lv_color_hex(selected ? UI_COLOR_ACCENT
                                                         : UI_COLOR_SURFACE), 0);
    lv_obj_set_style_bg_opa(row, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(row, 0, 0);
    lv_obj_set_style_pad_all(row, UI_SPACE_SM, 0);

    label = ui_label(row, text, UI_FONT_BODY,
                     selected ? UI_COLOR_BG : UI_COLOR_TEXT);
    if (label != NULL)
    {
        lv_obj_align(label, LV_ALIGN_LEFT_MID, UI_SPACE_SM, 0);
    }
    return row;
}
