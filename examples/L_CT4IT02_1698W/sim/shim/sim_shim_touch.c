/*
 * Touch stand-in plus the input queue the product expects.
 *
 * On the device the panel controller raises an interrupt and the SDK calls the
 * registered callback with a liot_tp_touch_data_t.  Here the samples come from
 * the scenario (--tap) or from the mouse, and are delivered the same way: the
 * registered callback is invoked synchronously from sim_input_deliver(), on the
 * frame loop thread.  ui_touch.c then puts them on a CMSIS message queue and
 * LVGL's indev read_cb pulls them out, so the product's own plumbing is what
 * gets exercised.
 *
 * ctp_bl_ts_init() is stubbed because there is no controller to talk to: the
 * product logs a reset failure on real hardware when the chip is absent, and
 * here the absence is expected.
 */
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cmsis_os2.h"
#include "bl6178_info.h"
#include "liot_i2c.h"
#include "liot_tp.h"
#include "Tp_ts.h"

#include "sim_shim.h"

/* Declared by the product with LIOT_ADD_TP_DEV(g_liot_tp_bl6178). */
liot_tp_sensor_t g_liot_tp_bl6178;

static struct {
    void (*touch_cb)(liot_tp_touch_data_t *data, void *ctx);
    void *touch_ctx;
    void (*gesture_cb)(liot_tp_gesture_data_t *data, void *ctx);
    void *gesture_ctx;
    int int_enabled;
    liot_tp_touch_data_t last;
    int has_last;
} g_tp;

/* ------------------------------------------------------------------- input */

#define SIM_INPUT_QUEUE 64

static struct {
    int x;
    int y;
    int event;
} g_input[SIM_INPUT_QUEUE];
static int g_input_head;
static int g_input_tail;
static int g_input_delivered;

void sim_input_touch(int x, int y, int event)
{
    int next = (g_input_tail + 1) % SIM_INPUT_QUEUE;

    if (next == g_input_head) {
        return;   /* full: drop the sample rather than overwrite the oldest */
    }
    g_input[g_input_tail].x = x;
    g_input[g_input_tail].y = y;
    g_input[g_input_tail].event = event;
    g_input_tail = next;
}

int sim_input_pending(void)
{
    return g_input_head != g_input_tail;
}

int sim_input_delivered(void)
{
    return g_input_delivered;
}

void sim_input_deliver(void)
{
    while (g_input_head != g_input_tail) {
        liot_tp_touch_data_t sample;
        int x = g_input[g_input_head].x;
        int y = g_input[g_input_head].y;
        int event = g_input[g_input_head].event;

        g_input_head = (g_input_head + 1) % SIM_INPUT_QUEUE;

        memset(&sample, 0, sizeof(sample));
        sample.touch_cnt = 1;
        sample.point[0].id = 0;
        sample.point[0].weight = 1;
        sample.point[0].x = (uint16_t)x;
        sample.point[0].y = (uint16_t)y;
        sample.point[0].timestamp_ms = sim_shim_now_ms();
        if (event == 1) {
            /* A release carries the finger's last position, the way the panel
             * reports it.  touch_cnt = 0 here looked harmless and was not: the
             * product drops empty samples (ui_touch.c returns early), so the
             * swipe rule never saw the lift and a tap could never become TAP. */
            sample.point[0].event = LIOT_TP_EVT_UP;
        } else {
            sample.point[0].event = (event == 0) ? LIOT_TP_EVT_DOWN : LIOT_TP_EVT_MOVE;
        }
        g_tp.last = sample;
        g_tp.has_last = 1;
        g_input_delivered++;
        if (g_tp.touch_cb != NULL) {
            g_tp.touch_cb(&sample, g_tp.touch_ctx);
        }
    }
}

int sim_shim_touch_ready(void)
{
    return g_tp.touch_cb != NULL;
}

/* --------------------------------------------------------------- touch API */

liot_tp_handle_t liot_tp_init(liot_tp_config_t *config)
{
    (void)config;
    return (liot_tp_handle_t)&g_tp;
}

liot_errcode_tp_e liot_tp_deinit(liot_tp_handle_t handle)
{
    (void)handle;
    g_tp.touch_cb = NULL;
    g_tp.int_enabled = 0;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_register_int_callback(liot_tp_handle_t handle,
                                                void (*touch_cb)(liot_tp_touch_data_t *data, void *ctx),
                                                void (*gesture_cb)(liot_tp_gesture_data_t *data, void *ctx),
                                                void *touch_ctx, void *gesture_ctx)
{
    (void)handle;
    g_tp.touch_cb = touch_cb;
    g_tp.touch_ctx = touch_ctx;
    g_tp.gesture_cb = gesture_cb;
    g_tp.gesture_ctx = gesture_ctx;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_enable_int(liot_tp_handle_t handle, int enable)
{
    (void)handle;
    g_tp.int_enabled = enable;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_read_touch(liot_tp_handle_t handle, liot_tp_touch_data_t *data)
{
    (void)handle;
    if (data == NULL) {
        return LIOT_TP_ERR_PARAM;
    }
    if (!g_tp.has_last) {
        memset(data, 0, sizeof(*data));
        return LIOT_TP_SUCCESS;
    }
    *data = g_tp.last;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_read_gesture(liot_tp_handle_t handle, liot_tp_gesture_data_t *data)
{
    (void)handle;
    if (data == NULL) {
        return LIOT_TP_ERR_PARAM;
    }
    memset(data, 0, sizeof(*data));
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_set_threshold(liot_tp_handle_t handle, uint8_t threshold)
{
    (void)handle;
    (void)threshold;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_sleep(liot_tp_handle_t handle)
{
    (void)handle;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_wakeup(liot_tp_handle_t handle)
{
    (void)handle;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_reset(liot_tp_handle_t handle)
{
    (void)handle;
    return LIOT_TP_SUCCESS;
}

liot_errcode_tp_e liot_tp_hard_reset(liot_tp_handle_t handle)
{
    (void)handle;
    return LIOT_TP_SUCCESS;
}

/* The controller the product resets before liot_tp_init(); absent by design. */
int ctp_bl_ts_init(liot_tp_handle_t handle)
{
    (void)handle;
    return 0;
}

/* The host has no BL6178 controller or built-in firmware blob.  Report the
 * same unavailable outcome the product's read-only helper returns on a failed
 * I2C probe, without dragging the vendor driver into the simulator build. */
bool bl6178_get_builtin_fw_info(bl6178_builtin_fw_info_t *out)
{
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
    }
    return false;
}

bool bl6178_read_version(liot_tp_handle_t handle, uint8_t fw[3])
{
    (void)handle;
    if (fw != NULL) {
        fw[0] = 0;
        fw[1] = 0;
        fw[2] = 0;
    }
    return false;
}

/* ------------------------------------------------------------------- I2C */

liot_errcode_i2c_e liot_I2cInit(liot_i2c_channel_e i2c_no, liot_i2c_mode_e Mode)
{
    (void)i2c_no;
    (void)Mode;
    return LIOT_I2C_SUCCESS;
}

/* The attitude page reads the accelerometer over I2C.  There is no sensor on the
 * host, so a read leaves the buffer untouched and reports failure: the page then
 * keeps its last drawn values, which is what a deterministic scene needs.  A
 * silent success would hand it uninitialised bytes and make frames depend on the
 * allocator. */
liot_errcode_i2c_e liot_I2cRead(liot_i2c_channel_e i2c_no, uint8_t slave, uint8_t addr,
                                uint8_t *buf, uint32_t length)
{
    (void)i2c_no;
    (void)slave;
    (void)addr;
    (void)buf;
    (void)length;
    return LIOT_I2C_READ_ERR;
}

liot_errcode_i2c_e liot_I2cWrite(liot_i2c_channel_e i2c_no, uint8_t slave, uint8_t addr,
                                 uint8_t *data, uint32_t length)
{
    (void)i2c_no;
    (void)slave;
    (void)addr;
    (void)data;
    (void)length;
    return LIOT_I2C_WRITE_ERR;
}

/* ------------------------------------------------------- CMSIS message queue */

typedef struct {
    uint8_t *storage;
    uint32_t capacity;
    uint32_t msg_size;
    uint32_t head;
    uint32_t tail;
    uint32_t count;
} sim_queue_t;

osMessageQueueId_t osMessageQueueNew(uint32_t msg_count, uint32_t msg_size,
                                     const osMessageQueueAttr_t *attr)
{
    sim_queue_t *queue;

    (void)attr;
    if (msg_count == 0u || msg_size == 0u) {
        return NULL;
    }
    queue = (sim_queue_t *)calloc(1, sizeof(*queue));
    if (queue == NULL) {
        return NULL;
    }
    queue->storage = (uint8_t *)calloc(msg_count, msg_size);
    if (queue->storage == NULL) {
        free(queue);
        return NULL;
    }
    queue->capacity = msg_count;
    queue->msg_size = msg_size;
    return (osMessageQueueId_t)queue;
}

osStatus_t osMessageQueuePut(osMessageQueueId_t mq_id, const void *msg_ptr, uint8_t msg_prio,
                             uint32_t timeout)
{
    sim_queue_t *queue = (sim_queue_t *)mq_id;

    (void)msg_prio;
    (void)timeout;   /* no blocking: the only caller is the sample path */
    if (queue == NULL || msg_ptr == NULL) {
        return osErrorParameter;
    }
    if (queue->count == queue->capacity) {
        return osErrorResource;
    }
    memcpy(queue->storage + (size_t)queue->tail * queue->msg_size, msg_ptr, queue->msg_size);
    queue->tail = (queue->tail + 1u) % queue->capacity;
    queue->count++;
    return osOK;
}

osStatus_t osMessageQueueGet(osMessageQueueId_t mq_id, void *msg_ptr, uint8_t *msg_prio,
                             uint32_t timeout)
{
    sim_queue_t *queue = (sim_queue_t *)mq_id;

    (void)timeout;
    if (queue == NULL || msg_ptr == NULL) {
        return osErrorParameter;
    }
    if (queue->count == 0u) {
        return osErrorResource;
    }
    memcpy(msg_ptr, queue->storage + (size_t)queue->head * queue->msg_size, queue->msg_size);
    queue->head = (queue->head + 1u) % queue->capacity;
    queue->count--;
    if (msg_prio != NULL) {
        *msg_prio = 0u;
    }
    return osOK;
}

uint32_t osMessageQueueGetCount(osMessageQueueId_t mq_id)
{
    sim_queue_t *queue = (sim_queue_t *)mq_id;

    return (queue != NULL) ? queue->count : 0u;
}
