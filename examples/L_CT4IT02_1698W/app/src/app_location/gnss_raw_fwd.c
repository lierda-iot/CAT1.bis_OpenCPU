/*
 * Temporary GNSS raw NMEA forwarder.
 *
 * The UART receive callback only copies bytes into a ring buffer. A separate
 * task assembles NMEA lines and writes each complete line to the application
 * log port, so parsing and log I/O never run in the UART callback.
 */

#include "gnss_raw_fwd.h"

#include <stdbool.h>

#include "liot_log.h"
#include "liot_os.h"

#define GNSS_RAW_FWD_RING_SIZE      4096U
#define GNSS_RAW_FWD_RING_MASK      (GNSS_RAW_FWD_RING_SIZE - 1U)
#define GNSS_RAW_FWD_LINE_MAX       256U
#define GNSS_RAW_FWD_MIN_LINE       6U
#define GNSS_RAW_FWD_TASK_STACK     4096U
#define GNSS_RAW_FWD_POLL_MS        20U

static uint8_t s_ring[GNSS_RAW_FWD_RING_SIZE];
static volatile uint32_t s_head;
static volatile uint32_t s_tail;

static char s_line[GNSS_RAW_FWD_LINE_MAX];
static uint32_t s_line_len;
static bool s_in_line;
static liot_task_t s_task;

void gnss_raw_fwd_push(const uint8_t *data, size_t size)
{
    uint32_t head;
    size_t i;

    if (data == NULL || size == 0U) return;
    head = s_head;
    for (i = 0U; i < size; i++) {
        if ((head - s_tail) >= GNSS_RAW_FWD_RING_SIZE) {
            continue;
        }
        s_ring[head & GNSS_RAW_FWD_RING_MASK] = data[i];
        head++;
    }
    __atomic_store_n(&s_head, head, __ATOMIC_RELEASE);
}

static bool gnss_raw_fwd_pop(uint8_t *byte)
{
    uint32_t tail;

    tail = __atomic_load_n(&s_tail, __ATOMIC_RELAXED);
    if (tail == __atomic_load_n(&s_head, __ATOMIC_ACQUIRE)) return false;
    *byte = s_ring[tail & GNSS_RAW_FWD_RING_MASK];
    __atomic_store_n(&s_tail, tail + 1U, __ATOMIC_RELEASE);
    return true;
}

static void gnss_raw_fwd_consume(uint8_t ch)
{
    if (ch == '$') {
        s_in_line = true;
        s_line_len = 0U;
        s_line[s_line_len++] = '$';
        return;
    }
    if (!s_in_line) return;
    if (ch == '\r' || ch == '\n') {
        if (s_line_len >= GNSS_RAW_FWD_MIN_LINE) {
            s_line[s_line_len] = '\0';
            /* The app log path is compiled out in this build; emit the NMEA
             * line verbatim so a strict parser receives it unchanged. */
            syslogPrintf("%s\r\n", s_line);
        }
        s_in_line = false;
        s_line_len = 0U;
        return;
    }
    if (s_line_len < (GNSS_RAW_FWD_LINE_MAX - 1U)) {
        s_line[s_line_len++] = (char)ch;
    } else {
        s_in_line = false;
        s_line_len = 0U;
    }
}

static void gnss_raw_fwd_task(void *argv)
{
    (void)argv;
    for (;;) {
        uint8_t ch;

        while (gnss_raw_fwd_pop(&ch)) {
            gnss_raw_fwd_consume(ch);
        }
        liot_rtos_task_sleep_ms(GNSS_RAW_FWD_POLL_MS);
    }
}

void gnss_raw_fwd_start(void)
{
    LiotOSStatus_t ret;

    if (s_task != NULL) return;
    ret = liot_rtos_task_create(&s_task, GNSS_RAW_FWD_TASK_STACK,
                                LIOT_APP_TASK_PRIORITY, "gnss_raw_fwd",
                                gnss_raw_fwd_task, NULL);
    if (ret != LIOT_OSI_SUCCESS) {
        s_task = NULL;
    }
}
