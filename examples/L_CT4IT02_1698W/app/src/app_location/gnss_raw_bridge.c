/*
 * Temporary host <-> GNSS transparent bridge for TTFF bench tests.
 *
 * Transport: the separate USB CDC port exposed as L_USBCOM ("Lierda Uart
 * Port"), not the AT port. UART callbacks only copy into lock-free rings; one
 * task owns both drains and the USB/GNSS send calls.
 */

#include "gnss_raw_bridge.h"

#include <stdbool.h>

#include "gnss_service.h"
#include "liot_os.h"
#include "liot_uart2.h"

#define GNSS_BRIDGE_RING_SIZE       4096U
#define GNSS_BRIDGE_RING_MASK       (GNSS_BRIDGE_RING_SIZE - 1U)
#define GNSS_BRIDGE_CHUNK           256U
#define GNSS_BRIDGE_TASK_STACK      4096U
#define GNSS_BRIDGE_POLL_MS         10U
#define GNSS_BRIDGE_OPEN_RETRY_MS   100U

static uint8_t s_to_gnss[GNSS_BRIDGE_RING_SIZE];
static uint8_t s_to_host[GNSS_BRIDGE_RING_SIZE];
static volatile uint32_t s_tg_head;
static volatile uint32_t s_tg_tail;
static volatile uint32_t s_th_head;
static volatile uint32_t s_th_tail;
static liot_task_t s_bridge_task;

static void gnss_bridge_push_to_gnss(const uint8_t *data, size_t size)
{
    uint32_t head = s_tg_head;
    size_t i;

    for (i = 0U; i < size; i++) {
        if ((head - s_tg_tail) >= GNSS_BRIDGE_RING_SIZE) break;
        s_to_gnss[head & GNSS_BRIDGE_RING_MASK] = data[i];
        head++;
    }
    __atomic_store_n(&s_tg_head, head, __ATOMIC_RELEASE);
}

static void gnss_bridge_push_to_host(const uint8_t *data, size_t size)
{
    uint32_t head = s_th_head;
    size_t i;

    for (i = 0U; i < size; i++) {
        if ((head - s_th_tail) >= GNSS_BRIDGE_RING_SIZE) break;
        s_to_host[head & GNSS_BRIDGE_RING_MASK] = data[i];
        head++;
    }
    __atomic_store_n(&s_th_head, head, __ATOMIC_RELEASE);
}

static bool gnss_bridge_pop_to_gnss(uint8_t *out)
{
    uint32_t tail = __atomic_load_n(&s_tg_tail, __ATOMIC_RELAXED);

    if (tail == __atomic_load_n(&s_tg_head, __ATOMIC_ACQUIRE)) return false;
    *out = s_to_gnss[tail & GNSS_BRIDGE_RING_MASK];
    __atomic_store_n(&s_tg_tail, tail + 1U, __ATOMIC_RELEASE);
    return true;
}

static bool gnss_bridge_pop_to_host(uint8_t *out)
{
    uint32_t tail = __atomic_load_n(&s_th_tail, __ATOMIC_RELAXED);

    if (tail == __atomic_load_n(&s_th_head, __ATOMIC_ACQUIRE)) return false;
    *out = s_to_host[tail & GNSS_BRIDGE_RING_MASK];
    __atomic_store_n(&s_th_tail, tail + 1U, __ATOMIC_RELEASE);
    return true;
}

static void gnss_bridge_usb_rx(liot_uart_e port, char *data, uint32_t size, void *arg)
{
    (void)arg;
    if (port != L_USBCOM || data == NULL || size == 0U) return;
    gnss_bridge_push_to_gnss((const uint8_t *)data, (size_t)size);
}

static void gnss_bridge_task(void *arg)
{
    Liot_UartConfig_t cfg = {0};
    uint8_t buf[GNSS_BRIDGE_CHUNK];

    (void)arg;
    cfg.baudrate = L_UART_BR_115200;
    cfg.data_bit = L_UART_DATA_8;
    cfg.stop_bit = L_UART_STOP_1;
    cfg.parity_bit = L_UART_PARITY_NONE;
    cfg.flow_ctrl = L_UART_FC_NONE;
    cfg.tx_way = L_UART_TX_OPAQ;

    for (;;) {
        liot_uart_err_e ret = Liot_UartInit(L_USBCOM, &cfg, gnss_bridge_usb_rx, NULL);

        if (ret == L_UART_SUCCESS || ret == L_UART_ERR_OPEN_REPEAT) break;
        liot_rtos_task_sleep_ms(GNSS_BRIDGE_OPEN_RETRY_MS);
    }

    for (;;) {
        size_t n = 0U;
        size_t off;
        uint8_t byte;

        while (n < sizeof(buf) && gnss_bridge_pop_to_gnss(&byte)) {
            buf[n++] = byte;
        }
        if (n > 0U) {
            off = 0U;
            while (off < n) {
                int sent = gnss_service_send_raw(buf + off, n - off);

                if (sent != 0) break;
                off = n;
            }
        }

        n = 0U;
        while (n < sizeof(buf) && gnss_bridge_pop_to_host(&byte)) {
            buf[n++] = byte;
        }
        if (n > 0U) {
            off = 0U;
            while (off < n) {
                uint32_t sent = Liot_UartSend(L_USBCOM, (unsigned char *)(buf + off),
                                              (unsigned int)(n - off));

                if (sent == 0U) break;
                off += sent;
            }
        }
        liot_rtos_task_sleep_ms(GNSS_BRIDGE_POLL_MS);
    }
}

void gnss_raw_bridge_on_gnss_rx(const uint8_t *data, size_t size)
{
    if (data == NULL || size == 0U) return;
    gnss_bridge_push_to_host(data, size);
}

void gnss_raw_bridge_start(void)
{
    if (s_bridge_task != NULL) return;
    (void)liot_rtos_task_create(&s_bridge_task, GNSS_BRIDGE_TASK_STACK,
                                LIOT_APP_TASK_PRIORITY, "gnss_raw_bridge",
                                gnss_bridge_task, NULL);
}
