#include "sc7a20h.h"
#include "sc7a20h_def.h"
#include "liot_i2c.h"
#include "liot_gpio2.h"
#include "lierda_log.h"
#include "pinmap.h"

/* ================= Local hardware configuration ================= */
#define SC7A20H_I2C_PORT		0
#define SC7A20H_I2C_ADDR		SC7A20H_IIC_ADDRESS

/* Printing every register read/write floods the log at a 10 ms rate; keep this 0
 * for routine debugging, set it to 1 only when troubleshooting */
#define SC7A20H_I2C_TRACE_ENABLE	0

/* ================= HAL interface implementation ================= */

/**
 * @brief Write a SC7A20H register
 * @param addr Register address
 * @param data Pointer to the data to write
 * @param len Length of the data to write
 * @return int32_t 0 on success, -1 on failure
 */
int32_t sc7a20h_write_reg(uint8_t addr, const uint8_t *data, uint16_t len) {
    liot_errcode_i2c_e err = liot_I2cWrite(SC7A20H_I2C_PORT, 
                                            SC7A20H_I2C_ADDR, 
                                            addr, 
                                            (uint8_t*)data, 
                                            len);
    if (SC7A20H_I2C_TRACE_ENABLE && err == LIOT_I2C_SUCCESS && data != NULL && len > 0) {
        LIOT_PRINTF(UNILOG_LIOT_OPEN, P_INFO, "[SC7A20H] W 0x%02X <- 0x%02X", addr, data[0]);
    }
    if (err != LIOT_I2C_SUCCESS) {
        LIOT_PRINTF(UNILOG_LIOT_OPEN, P_ERROR, "[SC7A20H] I2C write fail: reg=0x%02X err=%d", addr, err);
    }
    return (err == LIOT_I2C_SUCCESS) ? 0 : -1;
}

/**
 * @brief Read a SC7A20H register
 * @param addr Register address
 * @param data Buffer that receives the read data
 * @param len Number of bytes to read
 * @return int32_t 0 on success, -1 on failure
 */
static int32_t sc7a20h_read_reg(uint8_t addr, uint8_t *data, uint16_t len) {
    liot_errcode_i2c_e err = liot_I2cRead(SC7A20H_I2C_PORT, 
                                           SC7A20H_I2C_ADDR, 
                                           addr, 
                                           data, 
                                           len);
    if (SC7A20H_I2C_TRACE_ENABLE && err == LIOT_I2C_SUCCESS && data != NULL && len > 0) {
        LIOT_PRINTF(UNILOG_LIOT_OPEN, P_INFO, "[SC7A20H] R 0x%02X -> 0x%02X", addr, data[0]);
    }
    if (err != LIOT_I2C_SUCCESS) {
        LIOT_PRINTF(UNILOG_LIOT_OPEN, P_ERROR, "[SC7A20H] I2C read fail: reg=0x%02X err=%d", addr, err);
    }
    return (err == LIOT_I2C_SUCCESS) ? 0 : -1;
}

/**
 * @brief Delay for the given number of milliseconds
 * @param ms Delay in milliseconds
 */
static void sc7a20h_delay_ms(uint32_t ms) {
    osDelay(ms);
}

/**
 * @brief Get the current timestamp in milliseconds
 * @return uint32_t Current timestamp in milliseconds
 */
static uint32_t sc7a20h_get_tick_ms(void) {
    return osKernelGetTickCount();
}

/* ================= Exported HAL instance ================= */
const sc7a20h_hal_t g_sc7a20h_hal_liot = {
    .write_reg = sc7a20h_write_reg,
    .read_reg = sc7a20h_read_reg,
    .delay_ms = sc7a20h_delay_ms,
    .get_tick_ms = sc7a20h_get_tick_ms,
};
