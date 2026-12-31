#include <stdio.h>
#include <string.h>
#include "math.h"
#include "lierda_app_main.h"
#include "liot_os.h"
#include "liot_power.h"
#include "liot_gpio2.h"
#include "liot_lcd.h"
#include "liot_sleep.h"
#include "liot_tp.h"
#include "lvgl.h"
#include "lvgl_port.h"

#include "board_display.h"

/* Frame capture for the PC-side comparison (docs: sim/tools/compare_device.py).
 * Off unless a build asks for it; the switch lives in the project Makefile. */
#ifndef LVGL_SCRSHOT_EN
#define LVGL_SCRSHOT_EN 0
#endif
#if LVGL_SCRSHOT_EN
#include "ui_scrshot.h"
#endif

/* Longest the UI loop parks when LVGL has nothing due. It bounds the delay a
 * polled touch read can pick up; the display refresh timer is 16 ms, so anything
 * above that buys nothing. */
#define LVGL_IDLE_MAX_MS 8u

liot_task_t lvgl_task_handle = NULL;
liot_sem_t lvgl_ready_sem = NULL;
liot_timer_t lvgl_tick_timer = NULL;
osMessageQueueId_t touchMsgid = NULL;
static volatile bool g_touch_release_pending = false;

liot_lcd_handle_t lv_lcd = NULL;
liot_tp_handle_t lv_tp = NULL;

#define LVGL_PORT_BACKLIGHT_DEFAULT 80u
#define LVGL_PORT_BACKLIGHT_MIN 10u
#define LVGL_PORT_BACKLIGHT_MAX 100u
static uint8_t s_backlight_percent = LVGL_PORT_BACKLIGHT_DEFAULT;
static bool g_lcd_adopted_from_splash = false;
static bool g_first_flush_logged = false;


uint8_t *lvgl_buf0 = NULL;
uint8_t *lvgl_buf1 = NULL;

static lv_disp_drv_t disp_drv;  
static lv_disp_draw_buf_t draw_buf;
static lv_indev_drv_t indev_drv;
lv_indev_t * indev_touchpad;


LIOT_ADD_DISPLAY(liot_gc9b72_dev); 
LIOT_ADD_TP_DEV(g_liot_tp_bl6178);


static void lvgl_tick_timer_callback(void *ctx)
{
    lv_tick_inc(1);
}

void lvgl_tick_timer_init(void)
{
    liot_rtos_timer_create(&lvgl_tick_timer, LIOT_TimerPeriodic, lvgl_tick_timer_callback, NULL);
    liot_rtos_timer_start(lvgl_tick_timer, 1);
}

static void lcd_event_callback(void) 
{
    // liot_trace("lcd_event_callback");
}

void lcd_disp_init(void)
{
    liot_hal_lcdDev_t *lcdDev = &liot_gc9b72_dev;
    liot_lcd_handle_t adopted = board_display_take_handoff_lcd();

    if (adopted != NULL) {
        lv_lcd = adopted;
        g_lcd_adopted_from_splash = true;
        liot_trace("[lvgl] lcd adopted from boot splash\n");
    } else {
        g_lcd_adopted_from_splash = false;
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
                    .cb = lcd_event_callback,
                },
                .blk.type = LIOT_LCD_BACKLIGHT_PWM,
                .blk.pin = 100,
                .blk.pwm_num = LIOT_PWM_0,
                .rst.pin = 78,
                .rst.delay = 100,
            },
            .lcdDev = lcdDev,
        };

        Liot_AonPowerCtl(true);
        Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
        LiotSleepModeCfg_t mode_cfg = {LIOT_SLEEP_MODE_NORMAL};
        Liot_SleepSetMode(&mode_cfg);

        Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
        Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);

        lv_lcd = board_display_lcd_init(&cfg, "[lvgl]");
    }
    if (lv_lcd == NULL) {
        liot_trace("[lvgl] lcd init failed\n");
        return;
    }

    s_backlight_percent = LVGL_PORT_BACKLIGHT_DEFAULT;
    if (!g_lcd_adopted_from_splash) {
        liot_lcd_set_brightness(
            lv_lcd, board_display_backlight_hw_level(s_backlight_percent));
        liot_lcd_clear_screen(lv_lcd, WHITE);
        liot_lcd_refresh(lv_lcd);
    }
}

int lvgl_port_backlight_set(uint8_t percent)
{
    if (lv_lcd == NULL) {
        return -1;
    }
    if (percent < LVGL_PORT_BACKLIGHT_MIN) {
        percent = LVGL_PORT_BACKLIGHT_MIN;
    } else if (percent > LVGL_PORT_BACKLIGHT_MAX) {
        percent = LVGL_PORT_BACKLIGHT_MAX;
    }
    if (liot_lcd_set_brightness(
            lv_lcd, board_display_backlight_hw_level(percent)) != LIOT_LCD_OK) {
        return -1;
    }
    s_backlight_percent = percent;
    return 0;
}

int lvgl_port_backlight_get(uint8_t *percent)
{
    if (percent == NULL || lv_lcd == NULL) {
        return -1;
    }
    *percent = s_backlight_percent;
    return 0;
}

void lvgl_lcd_disp_flush(int16_t x1, int16_t y1, int16_t x2, int16_t y2, uint8_t *buf)
{
    if (g_lcd_adopted_from_splash && !g_first_flush_logged) {
        g_first_flush_logged = true;
        liot_trace("[lvgl] first flush %d,%d-%d,%d\n",
                   (int)x1, (int)y1, (int)x2, (int)y2);
    }
#if LVGL_SCRSHOT_EN
    /* The capture hook sits on the flush, not on a redraw of its own: the pixels
     * sampled here are exactly the ones the panel is about to receive, so a
     * device frame and a host frame can be compared without asking whether the
     * two paths drew the same thing. Off unless the build turns it on. */
    if (ui_scrshot_armed()) {
        ui_scrshot_watch_block((int32_t)x1);
        ui_scrshot_feed((int32_t)x1, (int32_t)y1, (int32_t)x2, (int32_t)y2,
                     buf, ((int32_t)x2 - (int32_t)x1 + 1) * 2);
    }
#endif
    liot_lcd_write(lv_lcd, x1, y1, x2, y2, (uint8_t *)buf);
    // osDelay(1);
    // liot_trace("flush %d %d %d %d", x1, y1, x2, y2);
    // liot_trace("%X %X %X %X %X %X %X %X", buf[0], buf[1], buf[2], buf[3],buf[4], buf[5], buf[6], buf[7]);
    lv_disp_flush_ready(&disp_drv);
    
}

void lvgl_disp_flush(lv_disp_drv_t * disp_drv, const lv_area_t * area, lv_color_t * color_p)
{
    lvgl_lcd_disp_flush(area->x1, area->y1, area->x2, area->y2, (uint8_t *)color_p);
}

void lvgl_disp_init()
{
    lcd_disp_init();
    lv_disp_drv_init(&disp_drv); 

    lvgl_buf0 = malloc(360 * 360 * 2);
    lvgl_buf1 = malloc(360 * 360 * 2);
    if(!lvgl_buf1 || !lvgl_buf0)
    {
        liot_trace("malloc lvgl buf failed");
    }
    lv_disp_draw_buf_init(&draw_buf, lvgl_buf0, lvgl_buf1, 360 * 360);

    disp_drv.hor_res = 360;
    disp_drv.ver_res = 360;

    disp_drv.flush_cb = lvgl_disp_flush;
    disp_drv.draw_buf = &draw_buf;
    disp_drv.full_refresh = 0;
    disp_drv.direct_mode = 1;
    lv_disp_drv_register(&disp_drv);
}

void tp_touch_callback(liot_tp_touch_data_t *data, void *ctx)
{
    liot_tp_touch_data_t stale_data;
    liot_tp_touch_data_t mapped;

    (void)ctx;
    if (data == NULL || touchMsgid == NULL) return;

    /* Keep MOVE as a latest-value sample instead of a FIFO. Feeding LVGL
     * historical coordinates makes short/fast swipes look slow or too short. */
    if (data->touch_cnt == 0) {
        g_touch_release_pending = true;
        return;
    }
    g_touch_release_pending = false;

    /* Map the hardware sample once; synthetic samples placed on this queue by
     * lvgl_port_inject_touch* are already in UI coordinates. */
    mapped = *data;
    board_display_touch_map_sample(&mapped);
    while (osMessageQueueGet(touchMsgid, &stale_data, NULL, 0) == osOK) {}
    osMessageQueuePut(touchMsgid, &mapped, 0, 0);
}

#if defined(LVGL_SCRSHOT_EN) && LVGL_SCRSHOT_EN
/*
 * Bench-only touch injection: put a synthetic sample on the very queue the LVGL
 * indev reads, exactly the way the touch ISR does above.
 *
 * It exists because AT+UI cannot help here: that path feeds ui/ui_touch.c's own
 * ring, which drives the ui_core page stack, while a product page's buttons are
 * LVGL objects fed by this queue. Without this, testing a page like the mp3
 * player on the bench needs a finger.
 *
 * The release goes through g_touch_release_pending for the same reason the ISR
 * uses it: the indev feeds the final pressed coordinate first and defers the
 * RELEASE to the next read, so a fast tap is not swallowed.
 */
bool lvgl_port_inject_touch(int32_t x, int32_t y, bool pressed)
{
    liot_tp_touch_data_t sample;
    liot_tp_touch_data_t stale;

    if (touchMsgid == NULL) {
        return false;
    }
    memset(&sample, 0, sizeof(sample));
    if (!pressed) {
        g_touch_release_pending = true;
        return true;
    }
    sample.touch_cnt = 1;
    sample.point[0].id = 0;
    sample.point[0].event = LIOT_TP_EVT_DOWN;
    sample.point[0].x = (uint16_t)x;
    sample.point[0].y = (uint16_t)y;
    sample.point[0].weight = 1;
    g_touch_release_pending = false;
    while (osMessageQueueGet(touchMsgid, &stale, NULL, 0) == osOK) {}
    return osMessageQueuePut(touchMsgid, &sample, 0, 0) == osOK;
}

/* The same synthetic finger, moved without lifting it. AT+SWIPE needs it: the
 * board map's only exit is an up swipe, and a queue of DOWN samples would read
 * as a series of fresh taps instead of one drag. */
bool lvgl_port_inject_touch_move(int32_t x, int32_t y)
{
    liot_tp_touch_data_t sample;
    liot_tp_touch_data_t stale;

    if (touchMsgid == NULL) {
        return false;
    }
    memset(&sample, 0, sizeof(sample));
    sample.touch_cnt = 1;
    sample.point[0].id = 0;
    sample.point[0].event = LIOT_TP_EVT_MOVE;
    sample.point[0].x = (uint16_t)x;
    sample.point[0].y = (uint16_t)y;
    sample.point[0].weight = 1;
    g_touch_release_pending = false;
    while (osMessageQueueGet(touchMsgid, &stale, NULL, 0) == osOK) {}
    return osMessageQueuePut(touchMsgid, &sample, 0, 0) == osOK;
}
#endif
void lvgl_touchpad_init(void)
{
    liot_tp_config_t tp_cfg = {
        .interface_type = LIOT_TP_IF_I2C,
        .i2c = {
            .num      = 1,
            .sda      = 66,
            .scl      = 57,
            .addr     = (0x2c),
            .scl_func = 3,
            .sda_func = 2,
        },
        .rst = {
            .pin        = 28,
            .delay_ms   = 100,
            .active_low = 1,
        },
        .int_pin = {
            .pin    = 19,
            .signal = L_INT_EDGE_FALL,
            .pull   = LIOT_FORCE_PULL_UP,
        },
        .sensor = &g_liot_tp_bl6178,
        .fw_auto_update = 0,
    };

    touchMsgid = osMessageQueueNew(8, sizeof(liot_tp_touch_data_t), NULL);

    lv_tp = liot_tp_init(&tp_cfg);
    if (!lv_tp) {
        liot_trace("[TP] init failed!");
    }
    liot_trace("[TP] init ok");

    liot_tp_register_int_callback(lv_tp,
                                    tp_touch_callback,
                                    NULL,
                                    NULL, NULL);

    liot_tp_enable_int(lv_tp, true);
    liot_trace("[TP] INT enabled, waiting for touch...");
}

/*Get the x and y coordinates if the touchpad is pressed*/
static void lvgl_touchpad_get_xy(liot_tp_touch_data_t *data, lv_coord_t * x, lv_coord_t * y)
{
    *x = (lv_coord_t)data->point[0].x;
    *y = (lv_coord_t)data->point[0].y;
}

void lvgl_touchpad_read(lv_indev_drv_t * indev_drv, lv_indev_data_t * data)
{
    static lv_coord_t last_x = 0;
    static lv_coord_t last_y = 0;
    static lv_indev_state_t last_state = LV_INDEV_STATE_REL;
    static bool release_deferred = false;

    liot_tp_touch_data_t tp_data = {0};
    osStatus_t ret;

    if (release_deferred) {
        release_deferred = false;
        last_state = LV_INDEV_STATE_REL;
        data->state = last_state;
        data->point.x = last_x;
        data->point.y = last_y;
        return;
    }

    if (g_touch_release_pending) {
        bool final_sample = false;

        /* A fast swipe can finish between two LVGL reads. Feed its final
         * pressed coordinate first and defer RELEASE until the next read. */
        while (osMessageQueueGet(touchMsgid, &tp_data, NULL, 0) == osOK) {
            if (tp_data.touch_cnt > 0) {
                lvgl_touchpad_get_xy(&tp_data, &last_x, &last_y);
                final_sample = true;
            }
        }
        g_touch_release_pending = false;
        if (final_sample) {
            last_state = LV_INDEV_STATE_PR;
            release_deferred = true;
        } else {
            last_state = LV_INDEV_STATE_REL;
        }
        data->state = last_state;
        data->point.x = last_x;
        data->point.y = last_y;
        return;
    }
    /* Never block here. LVGL calls this on its own read timer, so a sample that
     * arrives a moment later is picked up by the next call anyway; waiting 1 ms
     * only made every poll cost a millisecond, and with the read timer at 5 ms
     * that burned ~20% of the CPU polling an empty queue. */
    ret = osMessageQueueGet(touchMsgid, &tp_data, NULL, 0);
    if (ret == osOK) {
        if (tp_data.touch_cnt > 0 &&
            (tp_data.point[0].event == LIOT_TP_EVT_DOWN ||
             tp_data.point[0].event == LIOT_TP_EVT_MOVE)) {
            lvgl_touchpad_get_xy(&tp_data, &last_x, &last_y);
            last_state = LV_INDEV_STATE_PR;
        } else {
            last_state = LV_INDEV_STATE_REL;
        }
    }
    data->state = last_state;

    // liot_trace("x=%d y=%d data->state %d", last_x, last_y, data->state);

    data->point.x = last_x;
    data->point.y = last_y;
}



void lvgl_index_init()
{
    lvgl_touchpad_init();
    lv_indev_drv_init(&indev_drv);
    indev_drv.type = LV_INDEV_TYPE_POINTER;
    indev_drv.read_cb = lvgl_touchpad_read;
    indev_drv.long_press_time = 600;
    /* The app treats a touch that moved more than LVGL_PORT_GESTURE_LIMIT px as
     * a swipe and swallows the click, so a gesture limit above that leaves a
     * dead band: 33..40 px of travel produced neither a click nor a gesture,
     * which the user sees as a swipe that did nothing. Keep the two thresholds
     * equal; app_menu_gesture.h #errors out if they stop matching. A limit of 0
     * is not "off": lv_indev.c fires as soon as any travel accumulates, which
     * picks the direction from a couple of pixels. */
    indev_drv.gesture_limit = LVGL_PORT_GESTURE_LIMIT;
    indev_drv.gesture_min_velocity = 1;
    indev_touchpad = lv_indev_drv_register(&indev_drv);
}

/* ---------------------------------------------------------------- deferred */
/* LVGL is single-owner and has no lock. A protocol task that calls
 * lv_async_call()/lv_timer_create() appends to the timer list this task walks and
 * takes the node from LVGL's heap, so the two ends mutate the same structure from
 * different threads. A slot below is a plain store: a poster touches no LVGL
 * structure at all, and the LVGL task drains it at the top of its loop. */
#define LVGL_DEFER_SLOTS 4u
static void (*volatile s_defer_fn[LVGL_DEFER_SLOTS])(void *);
static void *volatile s_defer_arg[LVGL_DEFER_SLOTS];
static volatile uint32_t s_defer_pending;

bool lvgl_port_defer(void (*fn)(void *), void *arg)
{
    unsigned int i;

    if (fn == NULL) {
        return false;
    }
    for (i = 0u; i < LVGL_DEFER_SLOTS; ++i) {
        uint32_t bit = 1u << i;

        if ((s_defer_pending & bit) == 0u) {
            s_defer_arg[i] = arg;
            s_defer_fn[i] = fn;
            s_defer_pending |= bit;
            return true;
        }
    }
    return false;
}

static void lvgl_run_deferred(void)
{
    unsigned int i;

    for (i = 0u; i < LVGL_DEFER_SLOTS; ++i) {
        uint32_t bit = 1u << i;

        if ((s_defer_pending & bit) != 0u) {
            void (*fn)(void *) = s_defer_fn[i];
            void *arg = s_defer_arg[i];

            /* Free the slot before the call, so the callback may post again. */
            s_defer_pending &= ~bit;
            if (fn != NULL) {
                fn(arg);
            }
        }
    }
}

void lvgl_task()
{
    uint32_t t_start;

    t_start = lv_tick_get();
    lvgl_tick_timer_init();
    // lv_log_register_print_cb(lv_log_print);
    lv_init();
    lvgl_disp_init();

    {
        UINT8 powerup_reason = LIOT_PWRUP_UNKNOWN;
        liot_power_errcode_e power_ret = liot_get_powerup_reason(&powerup_reason);
        liot_trace("[boot-late] powerup reason=%u ret=%d (wdg=%u panic=%u)",
                   (unsigned int)powerup_reason, (int)power_ret,
                   (unsigned int)LIOT_PWRUP_WDG, (unsigned int)LIOT_PWRUP_PANIC);
    }
    // lv_port_fs_init();
    /* The build owns the first screen (lvgl_port.h): the port must not name a
     * page, or every new page would mean editing a driver. */
    lvgl_port_boot_ui();

    /* Paint the first frame before the codec and touch bring-up: that is what
     * the user waits for, and neither of the two is needed to draw it. On this
     * board the two together hold the screen blank for ~3 s. */
    if (g_lcd_adopted_from_splash) {
        /* Invalidate the whole active screen so the map frame covers the
         * splash. Do not toggle disp_drv.full_refresh here: this driver uses
         * direct_mode with two full buffers, and changing a driver-level
         * refresh property at runtime leaves the refresh state inconsistent. */
        lv_obj_invalidate(lv_scr_act());
    }
    lv_task_handler();
    liot_trace("[boot-late] first frame ms=%u\n",
               (unsigned int)(lv_tick_get() - t_start));

    /* Between the first frame and the touch indev the build may need to do its
     * own bring-up (the audio codec on this board). Asked for, not done here:
     * the port must not know which codecs or pages a product has. */
    lvgl_port_after_first_frame();

    /* The indev only becomes useful once it exists; registering it after the
     * first frame costs nothing visible. */
    lvgl_index_init();

    liot_rtos_semaphore_release(lvgl_ready_sem);
    while(1)
    {
        uint32_t next;

        /* Other threads hand work over here instead of calling into LVGL: the
         * handler below walks the timer list, and a poster appending to it from
         * another task wedges that walk (see lvgl_port_defer). */
        lvgl_run_deferred();
        next = lv_task_handler();
        /* Sleep until LVGL's own next timer is due instead of waking every 1 ms.
         * The 1 ms tick has its own RTOS timer, so nothing on this loop needs
         * that rate. The cap keeps a long idle from turning into a late touch
         * read. */
        if (next == 0u) next = 1u;
        if (next > LVGL_IDLE_MAX_MS) next = LVGL_IDLE_MAX_MS;
        liot_rtos_task_sleep_ms(next);
    }
}

void lvgl_init()
{
    liot_rtos_semaphore_create(&lvgl_ready_sem, 0);
    liot_rtos_task_create(&lvgl_task_handle, 1024 * 50, APP_PRIORITY_HIGH, "lvgl_task", &lvgl_task, NULL);
    liot_rtos_semaphore_wait(lvgl_ready_sem, osWaitForever);
}
