#include <stdio.h>
#include <string.h>
#include "math.h"
#include "lierda_app_main.h"
#include "liot_os.h"
#include "liot_gpio2.h"
#include "liot_lcd.h"
#include "liot_sleep.h"
#include "liot_tp.h"
#include "liot_gpio2.h"
#include "lvgl.h"

#include "demo_sc7a20h_core.h"
#include "lcd.h"
#include "sc7a20h.h"
#include "sc7a20h_board.h"
#include "sc7a20h_page_core.h"
#include "pinmap.h"

/* ================= Structure definitions ================= */
/**
 * @brief Shake feature configuration structure
 */
typedef struct {
    uint8_t enable;     // Feature switch (0 = off, 1 = on)
    uint8_t level;      // Sensitivity threshold level (0-128); the actual threshold is level * 32 mg
    uint8_t times;      // Number of shakes required
    uint32_t timeout;   // Shake timeout (ms)
} sc7a20h_shake_config_t;

/**
 * @brief Click feature configuration structure
 */
typedef struct {
    uint8_t enable;     // Feature switch (0 = off, 1 = on)
    uint8_t level;      // Sensitivity threshold level (0-128); the actual threshold is level * 32 mg
    uint8_t times;      // Number of clicks (1-3)
} sc7a20h_click_config_t;

/* This enum defines the shake wake-up and shake interrupt events */
typedef enum {
    SC7A20H_SHAKE_WAKEUP = 0,
    SC7A20H_SHAKE_INTERRUPT,
    SC7A20H_SHAKE_EVENT_DEBUG,
    SC7A20H_SHAKE_EVENT_MAX
} sc7a20h_shake_event_E;

/* =============== Task related =============== */
#define G_SENSOR_TASK_STACK_SIZE 1024

static uint8_t sc7a20h_sensorTaskStack[G_SENSOR_TASK_STACK_SIZE];
static liot_task_t sc7a20h_sensorTaskRef = NULL;
static liot_StaticTask_t sc7a20h_sensorTask;
static liot_timer_t g_shake_timerId = NULL;
static sc7a20h_shake_event_E g_shake_event = SC7A20H_SHAKE_INTERRUPT;
static sc7a20h_shake_config_t g_shake_configs[SC7A20H_SHAKE_EVENT_MAX] = {
    {.level = 40, .enable = 1, .times = 4, .timeout = 700},
    {.level = 25, .enable = 1, .times = 3, .timeout = 500},
    {.level = 20, .enable = 1, .times = 2, .timeout = 1000}
};
static sc7a20h_click_config_t g_click_config = {
    .level = 108, .enable = 0, .times = 2
};
/* =============== External HAL references =============== */
extern const sc7a20h_hal_t g_sc7a20h_hal_liot;
extern bool g_is_fac_aging_test_end;
extern bool g_is_sensor_debug;
/* ================= Device instance ================= */
static sc7a20h_dev_t g_acc_dev;

/* ================= Interrupt flags ================= */
static volatile int g_flag_shake_count = 0;
static volatile bool g_flag_shake = false;
static volatile bool g_flag_click = false;
static volatile bool g_shake_timecb_running = false;
static volatile int16_t g_accel_x = 0;
static volatile int16_t g_accel_y = 0;
static volatile int16_t g_accel_z = 0;

/* Panel geometry and the mapping/filter arithmetic come from the shared seam:
 * the product's attitude page draws the same dot from the same numbers, and
 * two copies of them would drift. Only the sensor itself is local here. */
static lv_obj_t *g_dot_obj = NULL;
static lv_obj_t *g_accel_label = NULL;

static void sc7a20h_lvgl_update_cb(lv_timer_t *timer)
{
    static int filtered_x = SC7A20H_CENTER_X;
    static int filtered_y = SC7A20H_CENTER_Y;
    int16_t accel_x = g_accel_x;
    int16_t accel_y = g_accel_y;
    int16_t accel_z = g_accel_z;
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

    if (g_dot_obj) {
        lv_obj_set_pos(g_dot_obj, filtered_x - SC7A20H_DOT_SIZE / 2, filtered_y - SC7A20H_DOT_SIZE / 2);
    }
    if (g_accel_label) {
        lv_label_set_text_fmt(g_accel_label, "X:%d Y:%d Z:%d", accel_x, accel_y, accel_z);
    }
}

static void sc7a20h_lvgl_setup_cb(void *arg)
{
    lv_obj_t *screen;
    lv_obj_t *line_x;
    lv_obj_t *line_y;
    static lv_point_t horizontal_line[] = {{20, SC7A20H_CENTER_Y}, {SC7A20H_SCREEN_W - 20, SC7A20H_CENTER_Y}};
    static lv_point_t vertical_line[] = {{SC7A20H_CENTER_X, 20}, {SC7A20H_CENTER_X, SC7A20H_SCREEN_H - 20}};
    static lv_style_t line_style;
    static lv_style_t dot_style;

    (void)arg;

    screen = lv_obj_create(NULL);
    lv_obj_set_style_bg_color(screen, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(screen, LV_OPA_COVER, 0);

    lv_style_init(&line_style);
    lv_style_set_line_width(&line_style, 2);
    lv_style_set_line_color(&line_style, lv_color_white());
    lv_style_set_line_rounded(&line_style, true);

    line_x = lv_line_create(screen);
    lv_line_set_points(line_x, horizontal_line, 2);
    lv_obj_add_style(line_x, &line_style, 0);

    line_y = lv_line_create(screen);
    lv_line_set_points(line_y, vertical_line, 2);
    lv_obj_add_style(line_y, &line_style, 0);

    lv_style_init(&dot_style);
    lv_style_set_radius(&dot_style, LV_RADIUS_CIRCLE);
    lv_style_set_bg_color(&dot_style, lv_palette_main(LV_PALETTE_RED));
    lv_style_set_bg_opa(&dot_style, LV_OPA_COVER);

    g_dot_obj = lv_obj_create(screen);
    lv_obj_remove_style_all(g_dot_obj);
    lv_obj_add_style(g_dot_obj, &dot_style, 0);
    lv_obj_set_size(g_dot_obj, SC7A20H_DOT_SIZE, SC7A20H_DOT_SIZE);
    lv_obj_set_pos(g_dot_obj, SC7A20H_CENTER_X - SC7A20H_DOT_SIZE / 2, SC7A20H_CENTER_Y - SC7A20H_DOT_SIZE / 2);

    g_accel_label = lv_label_create(screen);
    lv_obj_set_style_text_color(g_accel_label, lv_color_white(), 0);
    lv_obj_align(g_accel_label, LV_ALIGN_BOTTOM_MID, 0, -18);
    lv_label_set_text(g_accel_label, "X:0 Y:0 Z:0");

    lv_scr_load(screen);
    lv_timer_create(sc7a20h_lvgl_update_cb, 30, NULL);
}

static void sc7a20h_lvgl_start(void)
{
    lvgl_init();
    lv_async_call(sc7a20h_lvgl_setup_cb, NULL);
}
/* ================= ISR callbacks (lightweight) ================= */

static void shake_timeout(void *arg)
{
    g_shake_timecb_running = true;
    liot_trace("[SC7A20H] shake: count=%d/%d\n", g_flag_shake_count,
               g_shake_configs[g_shake_event].times);
    if (sc7a20h_demo_shake_hit(g_flag_shake_count,
                               g_shake_configs[g_shake_event].times))
    {
        // ...
    }
    g_flag_shake_count = 0;
    g_shake_timecb_running = false;
    liot_trace("[SC7A20H] shake timer end\n");
}

static void sensor_int1_callback(void *arg) {
    /* Only read and clear the status, no printing */
    sc7a20h_int_status_t status;
    sc7a20h_get_int_status(&g_acc_dev, &status);

    liot_trace("[SC7A20H] click: %d/%d raw=0x%02X\n", status.click_times,
               g_click_config.times, status.raw_status_aoi);
    if (sc7a20h_demo_click_hit(status.click_times, g_click_config.times)) {
        g_flag_click = true;
    }
}

static void sensor_int2_callback(void *arg) {
    sc7a20h_int_status_t status;
    sc7a20h_get_int_status(&g_acc_dev, &status);

    liot_trace("[SC7A20H] shake: high=%d low=%d raw=0x%02X\n",
               status.shake_high, status.shake_low, status.raw_status_aoi);
    if (status.shake_high || status.shake_low) {
        g_flag_shake_count++;
        g_flag_shake = true;
    }
}


void liot_sc7a20h_demo_thread(void *argv)
{
    sc7a20h_err_e err;
    sc7a20h_accel_data_t accel;
    sc7a20h_board_status_t board;

    osDelay(5000);

    sc7a20h_lvgl_start();

    /* Rail, pin mux, I2C and the probe: one shared sequence with the product's
     * attitude page (driver/src/sc7a20h/sc7a20h_board.c). The demo keeps its
     * own reaction to a failure - it deletes itself instead of reporting. */
    board = sc7a20h_board_open(&g_acc_dev);
    if (board.step == SC7A20H_BOARD_ERR_GPIO) {
        liot_trace("[SC7A20H] gpio config fail: %d\n", board.code);
        osDelay(1000);
        liot_rtos_task_delete(NULL);
    }
    if (board.step == SC7A20H_BOARD_ERR_I2C) {
        liot_trace("[SC7A20H] i2c init fail: %d\n", board.code);
        osDelay(1000);
        liot_rtos_task_delete(NULL);
    }
    if (board.step != SC7A20H_BOARD_OK) {
        liot_trace("[SC7A20H] init fail: %d\n", board.code);
        osDelay(1000);
        liot_rtos_task_delete(NULL);
    }

    /* 2. Configure the full parameter set */
    sc7a20h_config_t cfg = {0};
    cfg.range = SC7A20H_RANGE_4G;
    cfg.odr = SC7A20H_ODR_400HZ;
    cfg.mode = SC7A20H_MODE_HI_PERF;
    cfg.high_pass_filter = true;

    /* FIFO configuration */
    cfg.fifo.enable = true;
    cfg.fifo.watermark = 16;

    /* Shake configuration - threshold 500 mg, duration 200 ms, INT2 output */
    cfg.shake.enable = true;
    cfg.shake.int_pin = SC7A20H_INT_PIN_2;
    cfg.shake.threshold_mg = sc7a20h_demo_threshold_mg(
        g_shake_configs[g_shake_event].level);
    cfg.shake.duration_ms = 20;
    cfg.shake.aoi_and_mode = false;
    cfg.shake.detect_mode = true;
    cfg.shake.axis_x_high = true;
    cfg.shake.axis_y_high = true;
    cfg.shake.axis_z_high = true;
    cfg.shake.axis_x_low = true;
    cfg.shake.axis_y_low = true;
    cfg.shake.axis_z_low = true;

    /* Click configuration - double click, threshold 300 mg, INT1 output */
    cfg.click.enable = true;
    cfg.click.int_pin = SC7A20H_INT_PIN_1;
    cfg.click.mode = SC7A20H_CLICK_DOUBLE;
    cfg.click.threshold_mg = 3456;  // 32 * 6c = 3456mg
    cfg.click.axis_x = true;
    cfg.click.axis_y = true;
    cfg.click.axis_z = true;
    cfg.click.time_limit = 0xB2;
    cfg.click.time_latency = 0x04;
    cfg.click.time_window = 0x3;  //click time window: actual duration = (value * 64 + 20) / ODR;

    err = sc7a20h_apply_config(&g_acc_dev, &cfg);
    if (err != SC7A20H_OK) {
        liot_trace("[SC7A20H] config fail: %d\n", err);
        osDelay(1000);
        liot_rtos_task_delete(NULL);
    }

    /* 3. Register the GPIO interrupts */
    liot_wakeup_cfg_t wk_cfg = {
        .wakeup_edge = L_INT_EDGE_RISE,
        .wakeup_pull = LIOT_FORCE_PULL_NONE
    };
    Liot_WakeupIntInit(G_INT1_WKUP, wk_cfg, sensor_int1_callback, NULL);
    Liot_WakeupIntInit(G_INT2_WKUP, wk_cfg, sensor_int2_callback, NULL);

    liot_trace("[SC7A20H] init complete\n");

    /* 4. Main loop */
    while (1) 
    {
        // Check the config parameters; if the app layer changed the global threshold
        // variables, update the driver config (test only, delete later)
        /* 5. Configure the click feature */
    if (cfg.click.threshold_mg !=
        sc7a20h_demo_threshold_mg(g_click_config.level)) {
        cfg.click.threshold_mg =
            sc7a20h_demo_threshold_mg(g_click_config.level);
        sc7a20h_config_click(&g_acc_dev, &cfg.click);
    }

        /* 6. Configure the shake feature */
        if (cfg.shake.threshold_mg !=
            sc7a20h_demo_threshold_mg(g_shake_configs[g_shake_event].level)) {
            cfg.shake.threshold_mg =
                sc7a20h_demo_threshold_mg(g_shake_configs[g_shake_event].level);
            sc7a20h_config_shake(&g_acc_dev, &cfg.shake);
        }

        /* Read the acceleration data */
        if (sc7a20h_read_accel(&g_acc_dev, &accel) == SC7A20H_OK) 
        {
            g_accel_x = accel.x;
            g_accel_y = accel.y;
            g_accel_z = accel.z;
            /* Filtering or attitude calculation can be added here */
            liot_trace("[SC7A20H] X=%d Y=%d Z=%d\n", accel.x, accel.y, accel.z);
        }

        /* Handle the click event */
        if (g_flag_click) 
        {
            g_flag_click = false;
            if(g_click_config.enable) 
            {
                /* Run the single-click business logic */
                liot_trace("[SC7A20H] click detected\n");
            }
        }

        /* Handle the shake event */
        if (g_flag_shake) 
        {
            g_flag_shake = false;
            if (g_shake_configs[g_shake_event].enable) 
            {
                liot_trace("[SC7A20H] shake detected\n");

            } 
            else 
            {
                g_flag_shake_count = 0;
            }
        }
        osDelay(10);
    }

}
