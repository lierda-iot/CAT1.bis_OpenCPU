/*
 * ui_touch.c - BL6178 touch panel + LVGL pointer device + swipe rule.
 *
 * The panel parameters below are the board's, not this page's: BL6178 on I2C1
 * (module pins 66 SDA / 57 SCL, func 2/3), address 0x2C, reset pin 28 active
 * low, interrupt pin 19 falling edge with pull-up. They match
 * docs/hardware/board-guide.md section 6 and the earlier page bring-up, which
 * is the only page whose touch path was ever exercised on this board.
 *
 * Why the swipe rule is ours and not LVGL's gesture API: LVGL's gesture needs
 * the event to reach an object that opted into gesture bubbling, and on a round
 * panel most of a swipe happens outside any widget. Deciding from the sample
 * stream (ui_swipe.h) keeps the rule visible, testable and independent of which
 * widget happens to be under the finger.
 *
 * @copyright Copyright (c) 2026 Lierda Science & Technology Group Co., Ltd.
 * @date 2026-11-25
 * @version 1.0
 */

#include "ui_touch.h"

#include <stddef.h>
#include <string.h>

#include "Tp_ts.h"
#include "bl6178_info.h"
#include "liot_i2c.h"
#include "liot_log.h"
#include "liot_os.h"
#include "liot_tp.h"
#include "lvgl.h"

#include "ui_swipe.h"
#include "ui_touch_state.h"

#include "board_display.h"

/* The panel part on this board. LIOT_ADD_TP_DEV declares the driver symbol. */
LIOT_ADD_TP_DEV(g_liot_tp_bl6178);

#define UI_TOUCH_SETTLE_MS      (1000u)
#define UI_TOUCH_QUEUE_DEPTH    (4u)
#define UI_TOUCH_RELEASE_HOLD   (2u)   /* READY ticks LVGL needs to see a click */
#define UI_TOUCH_DEFAULT_TAG    "[ui_touch]"
/* Release a press only after this long without a DOWN/MOVE sample. 0 disables
 * the recovery; keep it far above any legitimate long press. */
#ifndef UI_TOUCH_STUCK_MS
#define UI_TOUCH_STUCK_MS       (10000u)
#endif

#if (UI_TOUCH_RELEASE_HOLD < 1u)
#error "UI_TOUCH_RELEASE_HOLD must be at least 1 so a tap has a PR tick"
#endif

/* Synthetic points, for the AT-driven bench loop only. Off by default: an image
 * where anyone with an AT prompt can press the screen is a bench tool, not a
 * product. The switch is DEMO_UI_INJECT_EN (project Makefile, HWDEMO_ATCMD_UI_EN). */
#ifndef DEMO_UI_INJECT_EN
#define DEMO_UI_INJECT_EN       (0)
#endif

#if DEMO_UI_INJECT_EN
/* Bounded ring, single writer (AT task) and single reader (page thread), the
 * same shape the earlier touch ports use. Eight points is two full gestures,
 * which is more than a script needs between two drains of the page timer. */
#define UI_TOUCH_INJ_RING       (8u)
#endif

static liot_tp_handle_t g_ui_tp = NULL;
static osMessageQueueId_t g_ui_tp_queue = NULL;
static lv_indev_drv_t g_ui_touch_drv;
static ui_touch_cb_t g_ui_touch_cb = NULL;
static const char *g_ui_touch_tag = UI_TOUCH_DEFAULT_TAG;
static ui_swipe_t g_ui_swipe = UI_SWIPE_INIT;
static int32_t g_ui_touch_x = 0;
static int32_t g_ui_touch_y = 0;
static ui_touch_state_t g_ui_touch_state = UI_TOUCH_STATE_INIT;

#if DEMO_UI_INJECT_EN
static liot_tp_touch_data_t g_ui_inj[UI_TOUCH_INJ_RING];
static volatile unsigned g_ui_inj_head = 0u;   /* written by the AT task */
static volatile unsigned g_ui_inj_tail = 0u;   /* written by the page thread */
#endif

/* Touch task. Small stack and no LVGL: queue the sample and return. When the
 * queue is full the sample is dropped on purpose - a stale touch is worse than
 * a missing one. */
static void ui_touch_isr_cb(liot_tp_touch_data_t *data, void *ctx)
{
    liot_tp_touch_data_t mapped;

    (void)ctx;

    if ((g_ui_tp_queue == NULL) || (data == NULL) || (data->touch_cnt == 0u))
    {
        return;
    }
    /* Hardware coordinates arrive in the panel's native orientation. Map them
     * once here; injected samples already carry UI coordinates. */
    mapped = *data;
    board_display_touch_map_sample(&mapped);
    if (osMessageQueuePut(g_ui_tp_queue, &mapped, 0u, 0u) != osOK) {
        /* A full queue must not swallow the UP that ends a press. Drop the
         * oldest sample (usually a stale MOVE) and retry only for UP. */
        if (mapped.point[0].event == LIOT_TP_EVT_UP) {
            liot_tp_touch_data_t oldest;

            (void)osMessageQueueGet(g_ui_tp_queue, &oldest, NULL, 0u);
            (void)osMessageQueuePut(g_ui_tp_queue, &mapped, 0u, 0u);
        }
    }
}

static bool ui_touch_point_pressed(const liot_tp_point_t *point)
{
    return (point->event == LIOT_TP_EVT_DOWN) ||
           (point->event == LIOT_TP_EVT_MOVE);
}

/* Apply one sample: remember the point, run the swipe rule, hand the page the
 * classified event. Shared by the hardware queue and the injection ring, so a
 * scripted gesture and a finger cannot drift apart. */
static void ui_touch_apply_sample(const liot_tp_touch_data_t *sample,
                                  uint32_t now_ms)
{
    ui_event_t ev;
    bool pressed;

    if ((sample == NULL) || (sample->touch_cnt == 0u))
    {
        return;
    }

    g_ui_touch_x = (int32_t)sample->point[0].x;
    g_ui_touch_y = (int32_t)sample->point[0].y;
    pressed = ui_touch_point_pressed(&sample->point[0]);
    ui_touch_state_feed(&g_ui_touch_state, pressed, g_ui_touch_x,
                        g_ui_touch_y, now_ms, (uint8_t)UI_TOUCH_RELEASE_HOLD);

    /* Feed every sample: a swipe fires at the distance threshold, before the
     * finger lifts, which is what makes it feel like a page turn. */
    ev = ui_swipe_feed(&g_ui_swipe, pressed, g_ui_touch_x, g_ui_touch_y,
                       now_ms);
    if ((ev != UI_SWIPE_NONE) && (g_ui_touch_cb != NULL))
    {
        g_ui_touch_cb(ev, g_ui_touch_x, g_ui_touch_y);
    }
}

/* LVGL input device read, on the page thread: drain the samples, run the swipe
 * rule and translate the last state into what LVGL wants. */
static void ui_touch_read_cb(lv_indev_drv_t *indev_drv, lv_indev_data_t *data)
{
    liot_tp_touch_data_t sample;
    uint32_t now_ms = lv_tick_get();
    int32_t out_x;
    int32_t out_y;
    bool pr;

    (void)indev_drv;

#if DEMO_UI_INJECT_EN
    /* Scripted points first. While they are in flight the hardware samples of
     * this pass are dropped, so a real finger landing mid-gesture cannot split
     * one scripted swipe into two. */
    if (g_ui_inj_tail != g_ui_inj_head)
    {
        while (g_ui_inj_tail != g_ui_inj_head)
        {
            const unsigned index = g_ui_inj_tail % UI_TOUCH_INJ_RING;
            liot_tp_touch_data_t injected = g_ui_inj[index];
            /* Keep both ring indexes in the same modulo space. The producer
             * already wraps head; letting tail grow without bound makes it
             * miss head after the first wrap and spin here forever (found on
             * the touch test bench after the fourth injected tap). */
            g_ui_inj_tail = (g_ui_inj_tail + 1u) % UI_TOUCH_INJ_RING;
            ui_touch_apply_sample(&injected, now_ms);
        }
        while ((g_ui_tp_queue != NULL) &&
               (osMessageQueueGet(g_ui_tp_queue, &sample, NULL, 0u) == osOK))
        {
            /* a script owns the finger right now: drop the pass */
        }
    }
    else
#endif
    {
        while ((g_ui_tp_queue != NULL) &&
               (osMessageQueueGet(g_ui_tp_queue, &sample, NULL, 0u) == osOK))
        {
            ui_touch_apply_sample(&sample, now_ms);
        }
    }

    pr = ui_touch_state_tick(&g_ui_touch_state, now_ms, UI_TOUCH_STUCK_MS,
                             &out_x, &out_y);
    if (g_ui_touch_state.stuck_fired)
    {
        ui_swipe_reset(&g_ui_swipe);
        liot_trace("%s stuck press released after %u ms\n", g_ui_touch_tag,
                   (unsigned)UI_TOUCH_STUCK_MS);
    }
    data->point.x = (lv_coord_t)out_x;
    data->point.y = (lv_coord_t)out_y;
    data->state = pr ? LV_INDEV_STATE_PR : LV_INDEV_STATE_REL;
}

int ui_touch_begin(const char *log_prefix, ui_touch_cb_t cb)
{
    liot_tp_config_t tp_cfg = {
        .interface_type = LIOT_TP_IF_I2C,
        .i2c = {
            .num = 1,
            .sda = 66,
            .scl = 57,
            .addr = 0x2c,
            .scl_func = 3,
            .sda_func = 2,
        },
        .rst = {
            .pin = 28,
            .delay_ms = 100,
            .active_low = 1,
        },
        .int_pin = {
            .pin = 19,
            .signal = L_INT_EDGE_FALL,
            .pull = LIOT_FORCE_PULL_UP,
        },
        .sensor = &g_liot_tp_bl6178,
        .fw_auto_update = 0,
    };

    if (log_prefix != NULL)
    {
        g_ui_touch_tag = log_prefix;
    }

    memset(&g_ui_touch_state, 0, sizeof(g_ui_touch_state));
    g_ui_touch_x = 0;
    g_ui_touch_y = 0;

    g_ui_tp_queue = osMessageQueueNew(UI_TOUCH_QUEUE_DEPTH,
                                      sizeof(liot_tp_touch_data_t), NULL);
    if (g_ui_tp_queue == NULL)
    {
        liot_trace("%s touch queue failed\n", g_ui_touch_tag);
        return -1;
    }

    /* demo_lcd is the only image on this board whose touch path is known to
     * work (its doc records live `[TP] touch0: evt=..` output, 2026-10-09), and
     * it pins the I2C lines, starts I2C1 and waits a second *before*
     * liot_tp_init. Doing only liot_tp_init on this unit leaves the controller
     * answering chip_id 0x0 and nothing ever arrives (measured 2026-11-25), so
     * the same three steps are repeated here rather than assumed to be inside
     * the driver. */
    Liot_SetPinFunc(66, 2);
    Liot_SetPinFunc(57, 3);
    (void)liot_I2cInit(1, LIOT_STANDARD_MODE);
    liot_rtos_task_sleep_ms(UI_TOUCH_SETTLE_MS);

    /* GPIO reset (pin 28) + INT wake (pin 19), the vendor sequence demo_lcd
     * runs before liot_tp_init. Without it this panel answers chip_id 0x0 and
     * no sample ever arrives (measured 2026-11-25, twice). The handle argument
     * is unused by the current build options, so NULL is passed on purpose:
     * there is no TP handle yet at this point. */
    if (ctp_bl_ts_init(NULL) != 0)
    {
        liot_trace("%s touch reset failed\n", g_ui_touch_tag);
    }

    g_ui_tp = liot_tp_init(&tp_cfg);
    if (g_ui_tp == NULL)
    {
        liot_trace("%s touch init failed\n", g_ui_touch_tag);
        return -1;
    }

    (void)liot_tp_register_int_callback(g_ui_tp, ui_touch_isr_cb, NULL, NULL,
                                        NULL);
    (void)liot_tp_enable_int(g_ui_tp, true);

    g_ui_touch_cb = cb;
    ui_swipe_reset(&g_ui_swipe);

    lv_indev_drv_init(&g_ui_touch_drv);
    g_ui_touch_drv.type = LV_INDEV_TYPE_POINTER;
    g_ui_touch_drv.read_cb = ui_touch_read_cb;
    lv_indev_drv_register(&g_ui_touch_drv);

    liot_trace("%s ready\n", g_ui_touch_tag);
    return 0;
}

bool ui_touch_get_chip_info(ui_touch_chip_info_t *out)
{
    bl6178_builtin_fw_info_t builtin;
    uint8_t fw[3] = {0, 0, 0};

    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    if (g_ui_tp == NULL) {
        return false;
    }

    if (bl6178_get_builtin_fw_info(&builtin) && builtin.valid) {
        out->builtin_valid = true;
        out->expected_main = builtin.fw_main;
        out->expected_argu = builtin.fw_argu;
        out->expected_prj = builtin.prj_id;
    }

    if (!bl6178_read_version(g_ui_tp, fw)) {
        return false;
    }
    out->valid = true;
    out->fw_main = fw[0];
    out->fw_argu = fw[1];
    out->prj_id = fw[2];
    return true;
}

#if DEMO_UI_INJECT_EN
static liot_tp_event_e ui_touch_inj_event(ui_touch_inj_t kind)
{
    switch (kind)
    {
    case UI_TOUCH_INJ_MOVE:
        return LIOT_TP_EVT_MOVE;
    case UI_TOUCH_INJ_UP:
        return LIOT_TP_EVT_UP;
    case UI_TOUCH_INJ_DOWN:
    default:
        return LIOT_TP_EVT_DOWN;
    }
}
#endif

bool ui_touch_inject(ui_touch_inj_t kind, int32_t x, int32_t y)
{
#if DEMO_UI_INJECT_EN
    unsigned next;
    liot_tp_touch_data_t *slot;

    /* Nothing would ever drain the ring before the page brings the device up,
     * so a point queued too early is refused rather than replayed later. */
    if (g_ui_tp_queue == NULL)
    {
        return false;
    }

    next = (g_ui_inj_head + 1u) % UI_TOUCH_INJ_RING;
    if (next == g_ui_inj_tail)
    {
        return false;   /* full: report it, never overwrite a point */
    }

    slot = &g_ui_inj[g_ui_inj_head];
    memset(slot, 0, sizeof(*slot));
    slot->touch_cnt = 1u;
    slot->point[0].event = ui_touch_inj_event(kind);
    slot->point[0].x = (uint16_t)((x < 0) ? 0 : x);
    slot->point[0].y = (uint16_t)((y < 0) ? 0 : y);
    slot->point[0].timestamp_ms = liot_rtos_get_system_tick();
    g_ui_inj_head = next;
    return true;
#else
    (void)kind;
    (void)x;
    (void)y;
    return false;
#endif
}

bool ui_touch_inject_available(void)
{
#if DEMO_UI_INJECT_EN
    return true;
#else
    return false;
#endif
}
