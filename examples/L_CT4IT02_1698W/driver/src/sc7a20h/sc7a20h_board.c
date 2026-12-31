/**
 * @file sc7a20h_board.c
 * @brief The board bring-up shared by the attitude page and the sensor demo.
 *
 * The bodies below are the two copies that used to live in
 * app/src/pages/sc7a20h/sc7a20h_page.c and demo/src/demo_sc7a20h/demo_sc7a20h.c,
 * call for call and in the same order. Only the ownership moved: errors are
 * reported to the caller instead of being logged here, because the page and the
 * demo say different things when a step fails and both messages are used in the
 * field.
 */
#include "sc7a20h_board.h"

#include <stddef.h>

#include "liot_gpio2.h"
#include "liot_i2c.h"
#include "liot_sleep.h"
#include "pinmap.h"

extern const sc7a20h_hal_t g_sc7a20h_hal_liot;

sc7a20h_board_status_t sc7a20h_board_open(sc7a20h_dev_t *dev)
{
    sc7a20h_board_status_t status = {SC7A20H_BOARD_OK, 0};
    liot_gpioerr_e gpio_err;
    liot_errcode_i2c_e i2c_err;
    sc7a20h_err_e err;

    if (dev == NULL) {
        status.step = SC7A20H_BOARD_ERR_SENSOR;
        return status;
    }

    /* The 3.3 V domain and the sleep policy come first: the sensor is on that
     * rail, and the two LDO GPIOs (L_GPIO_25/27) enable it on this board. */
    Liot_AonPowerCtl(true);
    Liot_SetVoltage(L_DOMAIN_ALL, L_VOLT_3_30V);
    LiotSleepModeCfg_t mode_cfg = {LIOT_SLEEP_MODE_NORMAL};
    Liot_SleepSetMode(&mode_cfg);
    Liot_GpioInit(L_GPIO_25, L_IO_OUTPUT, L_IO_HIGH, NULL);
    Liot_GpioInit(L_GPIO_27, L_IO_OUTPUT, L_IO_HIGH, NULL);

    /* I2C alternate function, then the controller. */
    gpio_err = Liot_SetPinFunc(SC7A20H_I2C_SDA_PIN, SC7A20H_I2C1_SDA_FUNC);
    gpio_err |= Liot_SetPinFunc(SC7A20H_I2C_SCL_PIN, SC7A20H_I2C1_SCL_FUNC);
    if (gpio_err != L_GPIO_ERR_SUCCESS) {
        status.step = SC7A20H_BOARD_ERR_GPIO;
        status.code = (int)gpio_err;
        return status;
    }

    i2c_err = liot_I2cInit(0, LIOT_STANDARD_MODE);
    if (i2c_err != LIOT_I2C_SUCCESS) {
        status.step = SC7A20H_BOARD_ERR_I2C;
        status.code = (int)i2c_err;
        return status;
    }

    err = sc7a20h_init(dev, &g_sc7a20h_hal_liot);
    if (err != SC7A20H_OK) {
        status.step = SC7A20H_BOARD_ERR_SENSOR;
        status.code = (int)err;
        return status;
    }

    return status;
}
