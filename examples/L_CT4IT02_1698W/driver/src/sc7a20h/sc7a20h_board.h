#ifndef SC7A20H_BOARD_H
#define SC7A20H_BOARD_H

#include "sc7a20h.h"

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Board bring-up every SC7A20H consumer needs, in one place.
 *
 * The product's attitude page and the sensor demo each used to carry this
 * sequence - 3.3 V rail, sleep mode, the two LDO GPIOs, the I2C pin mux, I2C0,
 * then sc7a20h_init() - as a copy. A copy of a power sequence is the worst
 * kind: the day one side gains a delay or drops a rail, the other keeps
 * "working" until the sensor stops answering on that board only.
 *
 * What is NOT shared is the configuration: the page wants 100 Hz and no
 * high-pass filter, the demo wants 400 Hz, the FIFO, shake and click. Callers
 * still build their own sc7a20h_config_t and call sc7a20h_apply_config().
 */

typedef enum {
    SC7A20H_BOARD_OK = 0,
    SC7A20H_BOARD_ERR_GPIO,
    SC7A20H_BOARD_ERR_I2C,
    SC7A20H_BOARD_ERR_SENSOR,
} sc7a20h_board_err_e;

typedef struct {
    sc7a20h_board_err_e step;   /* SC7A20H_BOARD_OK when the sensor is talking */
    int code;                   /* what that step returned, for the caller's log */
} sc7a20h_board_status_t;

/* Power, mux, open I2C0 and probe the sensor. Does not configure it.
 * The caller owns the log line: it knows whether it is the page or the demo,
 * and those messages are how a field failure is told apart. */
sc7a20h_board_status_t sc7a20h_board_open(sc7a20h_dev_t *dev);

#ifdef __cplusplus
}
#endif

#endif /* SC7A20H_BOARD_H */
