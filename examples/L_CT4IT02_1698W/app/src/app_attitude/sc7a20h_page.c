#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "lvgl.h"
#include "liot_gpio2.h"
#include "liot_i2c.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_sleep.h"
#include "pinmap.h"
#include "sc7a20h.h"
#include "sc7a20h_board.h"
#include "sc7a20h_page.h"
#include "sc7a20h_page_core.h"
#include "app_menu.h"
#include "gui_guider.h"

/* Panel geometry and the mapping/filter arithmetic live in the shared seam
 * (ui/sc7a20h_page_core.h), because the sensor demo draws the same dot. */
#define SC7A20H_REENTER_BLOCK_MS 2000

extern const sc7a20h_hal_t g_sc7a20h_hal_liot;

static sc7a20h_dev_t g_sc7a20h_page_dev;
static liot_task_t g_sc7a20h_page_task = NULL;
static lv_obj_t *g_sc7a20h_page = NULL;
static lv_obj_t *g_sc7a20h_dot = NULL;
static lv_obj_t *g_sc7a20h_label = NULL;
static lv_timer_t *g_sc7a20h_timer = NULL;
static bool g_sc7a20h_page_del = false;
static uint32_t g_sc7a20h_last_exit_tick = 0;
static volatile bool g_sc7a20h_page_running = false;
static bool g_sc7a20h_page_exiting = false;
static volatile bool g_sc7a20h_sensor_ready = false;
static volatile int16_t g_sc7a20h_accel_x = 0;
static volatile int16_t g_sc7a20h_accel_y = 0;
static volatile int16_t g_sc7a20h_accel_z = 0;

static bool sc7a20h_page_sensor_init(void)
{
    sc7a20h_board_status_t board;
    sc7a20h_err_e err;
    sc7a20h_config_t cfg = {0};

    /* Rail, pin mux, I2C and the probe are the same sequence the sensor demo
     * runs; it lives in driver/src/sc7a20h/sc7a20h_board.c so the two cannot
     * drift. Only the log line stays here: "the page failed" and "the demo
     * failed" are different field reports. */
    board = sc7a20h_board_open(&g_sc7a20h_page_dev);
    if (board.step == SC7A20H_BOARD_ERR_GPIO) {
        liot_trace("SC7A20H page GPIO config failed: %d", board.code);
        return false;
    }
    if (board.step == SC7A20H_BOARD_ERR_I2C) {
        liot_trace("SC7A20H page I2C init failed: %d", board.code);
        return false;
    }
    if (board.step != SC7A20H_BOARD_OK) {
        liot_trace("SC7A20H page sensor init failed: %d", board.code);
        return false;
    }

    cfg.range = SC7A20H_RANGE_4G;
    cfg.odr = SC7A20H_ODR_100HZ;
    cfg.mode = SC7A20H_MODE_HI_PERF;
    cfg.high_pass_filter = false;

    err = sc7a20h_apply_config(&g_sc7a20h_page_dev, &cfg);
    if (err != SC7A20H_OK) {
        liot_trace("SC7A20H page sensor config failed: %d", err);
        return false;
    }

    return true;
}

static void sc7a20h_page_sensor_task(void *argv)
{
    sc7a20h_accel_data_t accel;

    (void)argv;

    g_sc7a20h_sensor_ready = sc7a20h_page_sensor_init();
    while (g_sc7a20h_page_running) {
        if (g_sc7a20h_sensor_ready && sc7a20h_read_accel(&g_sc7a20h_page_dev, &accel) == SC7A20H_OK) {
            g_sc7a20h_accel_x = accel.x;
            g_sc7a20h_accel_y = accel.y;
            g_sc7a20h_accel_z = accel.z;
        }
        liot_rtos_task_sleep_ms(20);
    }

    g_sc7a20h_page_task = NULL;
    liot_rtos_task_delete(NULL);
}

static void sc7a20h_page_update_cb(lv_timer_t *timer)
{
    static int filtered_x = SC7A20H_CENTER_X;
    static int filtered_y = SC7A20H_CENTER_Y;
    int16_t accel_x = g_sc7a20h_accel_x;
    int16_t accel_y = g_sc7a20h_accel_y;
    int16_t accel_z = g_sc7a20h_accel_z;
    int target_x;
    int target_y;

    (void)timer;

    target_x = sc7a20h_map_dot_axis(SC7A20H_CENTER_X, accel_x, SC7A20H_MOVE_RADIUS,
                                    SC7A20H_MAP_RANGE_MG, SC7A20H_DOT_SIZE / 2,
                                    SC7A20H_SCREEN_W - SC7A20H_DOT_SIZE / 2);
    target_y = sc7a20h_map_dot_axis(SC7A20H_CENTER_Y, accel_y, SC7A20H_MOVE_RADIUS,
                                    SC7A20H_MAP_RANGE_MG, SC7A20H_DOT_SIZE / 2,
                                    SC7A20H_SCREEN_H - SC7A20H_DOT_SIZE / 2);

    filtered_x = sc7a20h_filter_axis(filtered_x, target_x);
    filtered_y = sc7a20h_filter_axis(filtered_y, target_y);

    if (g_sc7a20h_dot) {
        lv_obj_set_pos(g_sc7a20h_dot, filtered_x - SC7A20H_DOT_SIZE / 2, filtered_y - SC7A20H_DOT_SIZE / 2);
    }
    if (g_sc7a20h_label) {
        lv_label_set_text_fmt(g_sc7a20h_label, "X:%d Y:%d Z:%d", accel_x, accel_y, accel_z);
    }
}

static void sc7a20h_page_exit(void)
{
    g_sc7a20h_page_running = false;
    g_sc7a20h_last_exit_tick = lv_tick_get();

    if (g_sc7a20h_timer) {
        lv_timer_del(g_sc7a20h_timer);
        g_sc7a20h_timer = NULL;
    }

    ui_load_scr_animation(&guider_ui,
                          &guider_ui.attuition,
                          guider_ui.attuition_del,
                          &g_sc7a20h_page_del,
                          setup_scr_attuition,
                          LV_SCR_LOAD_ANIM_FADE_ON,
                          200,
                          0,
                          false,
                          true);
}

static void sc7a20h_page_exit_async_cb(void *arg)
{
    (void)arg;
    sc7a20h_page_exit();
}

/* Drawer builds call this from the long-press; a map build compiles the caller
 * out, so the function is marked unused there rather than removed twice. */
static void __attribute__((unused)) sc7a20h_page_exit_request(void)
{
    if (g_sc7a20h_page_exiting) {
        return;
    }
    g_sc7a20h_page_exiting = true;
    lv_async_call(sc7a20h_page_exit_async_cb, NULL);
}

static void sc7a20h_page_event_handler(lv_event_t *event)
{
    (void)event;
}

void sc7a20h_page_enter(void)
{
    LiotOSStatus_t task_ret;
    lv_obj_t *line_x;
    lv_obj_t *line_y;
    static lv_point_t horizontal_line[] = {{20, SC7A20H_CENTER_Y}, {SC7A20H_SCREEN_W - 20, SC7A20H_CENTER_Y}};
    static lv_point_t vertical_line[] = {{SC7A20H_CENTER_X, 20}, {SC7A20H_CENTER_X, SC7A20H_SCREEN_H - 20}};
    static lv_style_t line_style;
    static lv_style_t dot_style;
    static bool style_ready = false;

    if (g_sc7a20h_page_running) {
        return;
    }
    if (g_sc7a20h_last_exit_tick != 0 && lv_tick_elaps(g_sc7a20h_last_exit_tick) < SC7A20H_REENTER_BLOCK_MS) {
        return;
    }

    g_sc7a20h_page_exiting = false;
    g_sc7a20h_page_running = true;
    g_sc7a20h_sensor_ready = false;
    g_sc7a20h_accel_x = 0;
    g_sc7a20h_accel_y = 0;
    g_sc7a20h_accel_z = 0;

    /* Start the sensor owner before allocating the LVGL page. A failed task
     * create must not leave a screen that cannot receive sensor samples. */
    task_ret = liot_rtos_task_create(&g_sc7a20h_page_task,
                                     10240,
                                     LIOT_APP_TASK_PRIORITY,
                                     "sc7a20h_page_sensor",
                                     sc7a20h_page_sensor_task,
                                     NULL);
    liot_trace("[attitude] sensor task create ret=%d handle=%p\n",
               (int)task_ret, g_sc7a20h_page_task);
    if (task_ret != LIOT_OSI_SUCCESS) {
        g_sc7a20h_page_task = NULL;
        g_sc7a20h_page_running = false;
        return;
    }

    if (!style_ready) {
        lv_style_init(&line_style);
        lv_style_set_line_width(&line_style, 2);
        lv_style_set_line_color(&line_style, lv_color_white());
        lv_style_set_line_rounded(&line_style, true);

        lv_style_init(&dot_style);
        lv_style_set_radius(&dot_style, LV_RADIUS_CIRCLE);
        lv_style_set_bg_color(&dot_style, lv_palette_main(LV_PALETTE_RED));
        lv_style_set_bg_opa(&dot_style, LV_OPA_COVER);
        style_ready = true;
    }

    g_sc7a20h_page = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(g_sc7a20h_page, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(g_sc7a20h_page, LV_OPA_COVER, 0);
    lv_obj_add_event_cb(g_sc7a20h_page, sc7a20h_page_event_handler, LV_EVENT_ALL, NULL);

    line_x = lv_line_create(g_sc7a20h_page);
    lv_line_set_points(line_x, horizontal_line, 2);
    lv_obj_add_style(line_x, &line_style, 0);

    line_y = lv_line_create(g_sc7a20h_page);
    lv_line_set_points(line_y, vertical_line, 2);
    lv_obj_add_style(line_y, &line_style, 0);

    g_sc7a20h_dot = lv_obj_create(g_sc7a20h_page);
    lv_obj_remove_style_all(g_sc7a20h_dot);
    lv_obj_add_style(g_sc7a20h_dot, &dot_style, 0);
    lv_obj_set_size(g_sc7a20h_dot, SC7A20H_DOT_SIZE, SC7A20H_DOT_SIZE);
    lv_obj_set_pos(g_sc7a20h_dot, SC7A20H_CENTER_X - SC7A20H_DOT_SIZE / 2, SC7A20H_CENTER_Y - SC7A20H_DOT_SIZE / 2);

    g_sc7a20h_label = lv_label_create(g_sc7a20h_page);
    lv_obj_set_style_text_color(g_sc7a20h_label, lv_color_white(), 0);
    lv_obj_align(g_sc7a20h_label, LV_ALIGN_BOTTOM_MID, 0, -18);
    lv_label_set_text(g_sc7a20h_label, "X:0 Y:0 Z:0");

    g_sc7a20h_timer = lv_timer_create(sc7a20h_page_update_cb, 30, NULL);

#if APP_MENU_HOME_MAP
    /* Keep the map screen alive: coming back to it must not rebuild the page. */
    lv_scr_load_anim(g_sc7a20h_page, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
#else
    lv_scr_load_anim(g_sc7a20h_page, LV_SCR_LOAD_ANIM_NONE, 0, 0, false);
#endif
    guider_ui.attuition_del = true;
    g_sc7a20h_page_del = false;
    /* The map menu's back gesture leaves through this page's stop hook. */
    app_menu_page_shown(g_sc7a20h_page);
}

void sc7a20h_page_stop(void)
{
    g_sc7a20h_page_running = false;
    g_sc7a20h_page_exiting = false;

    if (g_sc7a20h_timer != NULL) {
        lv_timer_del(g_sc7a20h_timer);
        g_sc7a20h_timer = NULL;
    }
    if (g_sc7a20h_page != NULL) {
        /* Called from the page's own gesture handler: delete on the next LVGL
         * handler pass (the animation-based delayed delete did not run on
         * hardware, which leaked the page). */
        lv_obj_del_async(g_sc7a20h_page);
        g_sc7a20h_page = NULL;
        g_sc7a20h_dot = NULL;
        g_sc7a20h_label = NULL;
    }
}

static void sc7a20h_page_enter_async_cb(void *arg)
{
    (void)arg;
    sc7a20h_page_enter();
}

void sc7a20h_page_enter_async(void)
{
    lv_async_call(sc7a20h_page_enter_async_cb, NULL);
}
