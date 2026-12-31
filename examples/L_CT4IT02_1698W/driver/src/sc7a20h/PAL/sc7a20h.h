#ifndef __SC7A20H_DRIVER_H__
#define __SC7A20H_DRIVER_H__

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ================= Error Code Definition ================= */
typedef enum sc7a20h_err_e
{
    SC7A20H_OK = 0,
    SC7A20H_ERR_BUS,
    SC7A20H_ERR_ID,
    SC7A20H_ERR_PARAM,
    SC7A20H_ERR_TIMEOUT,
    SC7A20H_ERR_NOT_INIT,
} sc7a20h_err_e;

/* ================= Hardware Abstraction Layer Interface ================= */
typedef struct sc7a20h_hal_t
{
    int32_t (*write_reg)(uint8_t addr, const uint8_t *data, uint16_t len);
    int32_t (*read_reg)(uint8_t addr, uint8_t *data, uint16_t len);
    void    (*delay_ms)(uint32_t ms);
    uint32_t (*get_tick_ms)(void);
} sc7a20h_hal_t;

/* ================= Sensor Full-Scale Range ================= */
typedef enum sc7a20h_range_t
{
    SC7A20H_RANGE_2G  = 0x00,
    SC7A20H_RANGE_4G  = 0x10,
    SC7A20H_RANGE_8G  = 0x20,
    SC7A20H_RANGE_16G = 0x30,
} sc7a20h_range_t;

/* ================= Output Data Rate ================= */
typedef enum sc7a20h_odr_t
{
	SC7A20H_ODR_1_56HZ = 0x01,  //all operating modes
    SC7A20H_ODR_12_5HZ = 0x02,
    SC7A20H_ODR_25HZ   = 0x03,
    SC7A20H_ODR_50HZ   = 0x04,
    SC7A20H_ODR_100HZ  = 0x05,
    SC7A20H_ODR_200HZ  = 0x06,
    SC7A20H_ODR_400HZ  = 0x07,
    SC7A20H_ODR_800HZ  = 0x08,
	SC7A20H_ODR_1480HZ = 0x09,  //high-performance mode
	SC7A20H_ODR_2660HZ = 0x0a,
	SC7A20H_ODR_4434HZ = 0x0b,
} sc7a20h_odr_t;

/* ================= Interrupt Pins ================= */
typedef enum sc7a20h_int_pin_t
{
    SC7A20H_INT_PIN_NONE = 0,
    SC7A20H_INT_PIN_1    = 1,
    SC7A20H_INT_PIN_2    = 2,
} sc7a20h_int_pin_t;

/* ================= Click Mode ================= */
typedef enum sc7a20h_click_mode_t
{
    SC7A20H_CLICK_NONE   = 0x00,
    SC7A20H_CLICK_SINGLE = 0x01,
    SC7A20H_CLICK_DOUBLE = 0x02,
    SC7A20H_CLICK_TRIPLE = 0x03,
} sc7a20h_click_mode_t;

/* ================= Operating Mode ================= */
typedef enum sc7a20h_mode_t
{
    // SC7A20H_MODE_POWER_DOWN = 0x00,
    SC7A20H_MODE_NORMAL     = 0x00,
    SC7A20H_MODE_LOW_POWER  = 0x01,
    SC7A20H_MODE_HI_PERF    = 0x02,
	SC7A20H_MODE_HI_PERF_2  = 0x03,
} sc7a20h_mode_t;

/* ================= Click Feature Configuration ================= */
typedef struct sc7a20h_click_cfg_t
{
    bool enable;
    sc7a20h_int_pin_t int_pin;
    sc7a20h_click_mode_t mode;
    uint16_t threshold_mg;      /* physical unit: mg */
    bool axis_x;
    bool axis_y;
    bool axis_z;
    uint8_t time_limit;         /* register value (ODR cycle count) */
    uint8_t time_latency;       /* register value (ODR cycle count) */
    uint8_t time_window;        /* register value (ODR cycle count) */
} sc7a20h_click_cfg_t;

/* ================= Shake/AOI Feature Configuration ================= */
typedef struct sc7a20h_shake_cfg_t
{
    bool enable;
    sc7a20h_int_pin_t int_pin;
    uint16_t threshold_mg;      /* physical unit: mg */
    uint16_t duration_ms;       /* physical unit: ms */
    bool aoi_and_mode;          /* false=OR, true=AND */
    bool detect_mode;           /* false = motion detection, true = position detection */
    bool axis_x_high;
    bool axis_y_high;
    bool axis_z_high;
    bool axis_x_low;
    bool axis_y_low;
    bool axis_z_low;
} sc7a20h_shake_cfg_t;

/* ================= FIFO Configuration ================= */
typedef struct sc7a20h_fifo_cfg_t
{
    bool enable;
    uint8_t watermark;          /* FIFO watermark value */
    bool fifo_mode_bypass;      /* true=Bypass, false=FIFO Mode */
} sc7a20h_fifo_cfg_t;

/* ================= Complete Device Configuration ================= */
typedef struct sc7a20h_config_t
{
    sc7a20h_range_t range;
    sc7a20h_odr_t odr;
    sc7a20h_mode_t mode;
    sc7a20h_click_cfg_t click;
    sc7a20h_shake_cfg_t shake;
    sc7a20h_fifo_cfg_t fifo;
    bool high_pass_filter;      /* high-pass filter enable */
} sc7a20h_config_t;

/* ================= Interrupt Status ================= */
typedef struct sc7a20h_int_status_t
{
    bool shake_event;
    bool shake_low;
    bool shake_high;
    bool data_ready;
	uint8_t click_times;
    uint8_t raw_status_aoi;
    uint8_t raw_status_click;
} sc7a20h_int_status_t;

/* ================= Acceleration Data ================= */
typedef struct sc7a20h_accel_data_t
{
    int16_t x;
    int16_t y;
    int16_t z;
    uint32_t timestamp_ms;
} sc7a20h_accel_data_t;

/* ================= Device Handle ================= */
typedef struct sc7a20h_dev_t
{
    sc7a20h_hal_t		hal;
    sc7a20h_config_t	cfg;
    
    /* shadow registers (avoid frequent RMW read operations) */
    uint8_t shadow_ctrl1;       /* 0x20 */
    uint8_t shadow_ctrl2;       /* 0x21 */
    uint8_t shadow_ctrl4;       /* 0x23 */
    uint8_t shadow_int1_ctrl;   /* 0x22 */
    uint8_t shadow_int2_ctrl;   /* 0x25 */
    uint8_t shadow_fifo_ctrl;   /* 0x2E */
    
    bool is_init;
    uint32_t init_tick;
} sc7a20h_dev_t;


/* ================= Core API ================= */

/**
 * @brief Check whether the device is an SC7A20H sensor
 * @param dev Device handle
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_check(sc7a20h_dev_t *dev);

/**
 * @brief Initialize the device
 * @param dev Device handle
 * @param hal HAL operation function pointers
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_init(sc7a20h_dev_t *dev, const sc7a20h_hal_t *hal);

/**
 * @brief Enter low power mode
 * @param dev Device handle
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_power_down(sc7a20h_dev_t *dev);

/**
 * @brief Software reset the device
 * @param dev Device handle
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_soft_reset(sc7a20h_dev_t *dev);

/**
 * @brief Set the operating mode
 * @param dev Device handle
 * @param mode Operating mode
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_mode_set(sc7a20h_dev_t *dev, sc7a20h_mode_t mode);

/**
 * @brief Apply the complete configuration
 * @param dev Device handle
 * @param cfg Complete configuration pointer
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_apply_config(sc7a20h_dev_t *dev, const sc7a20h_config_t *cfg);

/**
 * @brief Configure the Click feature alone (does not affect other features)
 * @param dev Device handle
 * @param cfg Click configuration pointer
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_config_click(sc7a20h_dev_t *dev, const sc7a20h_click_cfg_t *cfg);

/**
 * @brief Configure the Shake feature alone (does not affect other features)
 * @param dev Device handle
 * @param cfg Shake configuration pointer
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_config_shake(sc7a20h_dev_t *dev, const sc7a20h_shake_cfg_t *cfg);

/**
 * @brief Dynamically adjust the Click threshold (unit: mg, does not affect other settings)
 * @param dev Device handle
 * @param mg Click threshold (unit: mg)
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_set_click_threshold(sc7a20h_dev_t *dev, uint16_t mg);

/**
 * @brief Dynamically adjust the Shake threshold (unit: mg, does not affect other settings)
 * @param dev Device handle
 * @param mg Shake threshold (unit: mg)
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_set_shake_threshold(sc7a20h_dev_t *dev, uint16_t mg);

/**
 * @brief Dynamically adjust the Shake duration (unit: ms)
 * @param dev Device handle
 * @param ms Shake duration (unit: ms)
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_set_shake_duration(sc7a20h_dev_t *dev, uint16_t ms);

/**
 * @brief Set the full-scale range
 * @param dev Device handle
 * @param range Full-scale range
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_set_range(sc7a20h_dev_t *dev, sc7a20h_range_t range);

/**
 * @brief Set the ODR
 * @param dev Device handle
 * @param odr ODR value
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_odr_set(sc7a20h_dev_t *dev, sc7a20h_odr_t odr);

/**
 * @brief Read the acceleration data
 * @param dev Device handle
 * @param data Acceleration data pointer
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_read_accel(sc7a20h_dev_t *dev, sc7a20h_accel_data_t *data);

/**
 * @brief Read and clear the interrupt status
 * @param dev Device handle
 * @param status Interrupt status pointer
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_get_int_status(sc7a20h_dev_t *dev, sc7a20h_int_status_t *status);

/**
 * @brief Read FIFO data
 * @param dev Device handle
 * @param data_buf Data buffer (array of structs)
 * @param max_len Maximum number of samples to read
 * @return Number of samples actually read
 */
uint8_t sc7a20h_read_fifo(sc7a20h_dev_t *dev, sc7a20h_accel_data_t *data_buf, uint8_t max_len);

/**
 * @brief Enter low power mode
 * @param dev Device handle
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_enter_low_power(sc7a20h_dev_t *dev);

/**
 * @brief Wake up the device
 * @param dev Device handle
 * @return SC7A20H_OK on success; otherwise an SC7A20H_ERR_XXX error code
 */
sc7a20h_err_e sc7a20h_wakeup(sc7a20h_dev_t *dev);

/**
 * @brief Get the device status
 * @param dev Device handle
 * @return true if the device is ready; false if the device is not ready
 */
bool sc7a20h_is_ready(sc7a20h_dev_t *dev);

#ifdef __cplusplus
}
#endif

#endif /* __SC7A20H_DRIVER_H__ */
